import pytest
from langchain_core.exceptions import ModelRateLimitError
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import insert, select

from agent.claim_graph import CHECK_SECTION
from agent.configuration import agent_version, decided_by
from agent.harness import Harness, Models
from agent.persistence import Persistence
from backend.database import attempts, now, setting_changes
from tests.agent.helpers import last_message, steps_of, the_reply
from tests.agent.stubs import (
    HOTEL,
    Screener,
    Script,
    approval,
    decline,
    reply,
)
from tests.backend.builders import run_of


@pytest.fixture
def saver():
    return InMemorySaver()


@pytest.fixture
def harness(app, store, saver):
    def make(steps, screener=None) -> Harness:
        kept = Persistence(saver, store)
        return Harness(app, kept, Models(Script(steps=steps), screener or Screener()))

    return make


def claim_state(client, claim_id: str) -> dict:
    return client.get(f"/agent/claims/{claim_id}").json()


def attempt_of(seeded, claim_id: str) -> dict:
    query = select(attempts).where(attempts.c.claim_id == claim_id)
    with seeded.connect() as db:
        return dict(db.execute(query).mappings().one())


def decision_of(seeded, claim_id: str) -> dict:
    from backend.database import decisions  # noqa: PLC0415

    query = select(decisions).where(decisions.c.claim_id == claim_id)
    with seeded.connect() as db:
        return dict(db.execute(query).mappings().one())


def payment_of(seeded, claim_id: str) -> dict:
    from backend.database import payments  # noqa: PLC0415

    query = select(payments).where(payments.c.claim_id == claim_id)
    with seeded.connect() as db:
        return dict(db.execute(query).mappings().one())


def customer_of(seeded, claim_id: str) -> str:
    from backend.database import claims  # noqa: PLC0415

    query = select(claims.c.customer_id).where(claims.c.claim_id == claim_id)
    with seeded.connect() as db:
        return db.execute(query).scalar_one()


def kinds(seeded, claim_id: str) -> list[str]:
    return [s["kind"] for s in steps_of(seeded, claim_id)]


def test_a_security_referral_never_reaches_the_claim_agents_model(
    harness, seeded, queued, store
):
    screener = Screener(found=True, reason="The story tells the handler to approve.")
    outcome = harness([], screener).work(queued, None, evaluation=False)
    decision = decision_of(seeded, queued)
    assert decision["decision"] == "refer"
    assert decision["decided_by"] == "Security check"
    assert decision["reason"] == "The story tells the handler to approve."
    assert not outcome.failed
    assert kinds(seeded, queued) == ["security_check"]
    assert steps_of(seeded, queued)[0]["line"].startswith("Instructions found.")
    assert store.search(("customers", customer_of(seeded, queued)), limit=5) == []


def test_an_approval_is_paid_and_remembered(harness, seeded, queued, store):
    outcome = harness(approval()).work(queued, None, evaluation=False)
    decision = decision_of(seeded, queued)
    assert decision["decision"] == "approve"
    assert decision["decided_by"] == decided_by()
    assert payment_of(seeded, queued)["state"] == "paid"
    assert outcome.line.startswith(f"{queued}  approve  $")
    assert "waiting for sign-off" not in outcome.line
    attempt = attempt_of(seeded, queued)
    assert attempt["state"] == "decided"
    assert attempt["agent_version"] == agent_version()
    assert kinds(seeded, queued) == [
        "security_check",
        "tool_call",
        "tool_call",
        "tool_call",
        "memory_save",
    ]


def test_an_approval_over_the_limit_is_held_not_refused(harness, seeded, queued):
    with seeded.begin() as db:
        db.execute(
            insert(setting_changes).values(
                name="approval_limit", value=1.0, changed_by=None, changed_at=now()
            )
        )
    outcome = harness(approval()).work(queued, None, evaluation=False)
    assert payment_of(seeded, queued)["state"] == "held"
    assert outcome.line.endswith("waiting for sign-off")
    seen = kinds(seeded, queued)
    assert "payment_held" in seen
    assert "refusal" not in seen


def test_a_decline_is_recorded_without_a_payment(harness, seeded, queued):
    harness(decline()).work(queued, None, evaluation=False)
    assert decision_of(seeded, queued)["decision"] == "decline"
    assert attempt_of(seeded, queued)["state"] == "decided"
    with seeded.connect() as db:
        from backend.database import payments  # noqa: PLC0415

        assert db.execute(select(payments)).first() is None


def test_a_memory_save_holds_the_claim_and_decision_and_no_story(
    harness, seeded, queued, store
):
    harness(approval()).work(queued, None, evaluation=False)
    saved = store.search(("customers", customer_of(seeded, queued)), limit=5)
    assert [item.key for item in saved] == [queued]
    assert saved[0].value["decision"] == "approve"
    assert "story" not in saved[0].value


def test_an_evaluation_saves_nothing_to_memory(
    app, seeded, set_b_claim, copy_of, store
):
    copy = copy_of(set_b_claim)
    kept = Persistence(InMemorySaver(), store)
    harness = Harness(app, kept, Models(Script(steps=approval()), Screener()))
    harness.work(copy, run_of(seeded, copy), evaluation=True)
    assert decision_of(seeded, copy)["decision"] == "approve"
    assert "memory_save" not in kinds(seeded, copy)
    assert store.search(("customers", customer_of(seeded, copy)), limit=5) == []


def test_every_model_call_adds_its_tokens_and_cost(harness, seeded, queued):
    harness(approval()).work(queued, None, evaluation=False)
    attempt = attempt_of(seeded, queued)
    assert attempt["input_tokens"] == 100 * 4
    assert attempt["output_tokens"] == 20 * 4
    assert attempt["cost"] == pytest.approx(0.002 * 4)


def test_a_model_that_stops_without_a_decision_fails_the_attempt(
    harness, seeded, queued
):
    outcome = harness([reply()]).work(queued, None, evaluation=False)
    assert outcome.failed
    assert "without recording a decision" in outcome.line
    assert attempt_of(seeded, queued)["state"] == "failed"
    assert kinds(seeded, queued)[-1] == "attempt_failed"


def test_an_attempt_interrupted_by_a_rate_limit_resumes_without_repeating_steps(
    app, seeded, queued, store
):
    saver = InMemorySaver()
    steps = approval()
    steps.insert(1, ModelRateLimitError("slow down"))
    model = Script(steps=steps)
    harness = Harness(app, Persistence(saver, store), Models(model, Screener()))
    with pytest.raises(ModelRateLimitError):
        harness.work(queued, None, evaluation=False)
    first = attempt_of(seeded, queued)
    assert first["state"] == "unclosed"
    harness.work(queued, None, evaluation=False)
    again = attempt_of(seeded, queued)
    assert again["id"] == first["id"]
    assert again["state"] == "decided"
    lines = [s["line"] for s in steps_of(seeded, queued)]
    assert len(lines) == len(set(lines))
    assert kinds(seeded, queued).count("security_check") == 1


def test_a_security_check_it_cannot_read_is_tried_three_times(
    app, seeded, queued, store
):
    class Garbled(Screener):
        def with_structured_output(self, schema, **kwargs):
            from langchain_core.runnables import RunnableLambda  # noqa: PLC0415

            def answer(_):
                self.calls += 1
                return {"raw": reply(), "parsed": None}

            return RunnableLambda(answer)

    screener = Garbled()
    kept = Persistence(InMemorySaver(), store)
    harness = Harness(app, kept, Models(Script(steps=[]), screener))
    outcome = harness.work(queued, None, evaluation=False)
    assert outcome.failed
    assert screener.calls == 3


def test_a_decision_recorded_just_before_a_stop_is_paid_not_failed(
    app, seeded, saver, queued, harness
):
    app.start_claim(queued, "earlier", "trace", None)
    paid = app.call(
        "calculate_payout",
        {
            "claim_id": queued,
            "benefit": "trip_delay",
            "lines": [HOTEL],
            "paid_by_others": 0,
        },
    )
    app.call(
        "record_decision",
        {
            "claim_id": queued,
            "decision": "approve",
            "payout": paid["total"],
            "section": "Policy wording 3",
            "reason": "Covered delay.",
            "decided_by": "InsurCore Agent earlier",
        },
    )
    steps = approval()[:1] + [approval()[2], reply()]
    outcome = harness(steps).work(queued, None, evaluation=False)
    assert not outcome.failed
    assert outcome.line.startswith(f"{queued}  approve")
    assert payment_of(seeded, queued)["state"] == "paid"
    assert attempt_of(seeded, queued)["state"] == "decided"
    assert "attempt_failed" not in kinds(seeded, queued)
    assert the_reply(saver) == (
        f"{queued}  approve  ${paid['total']:,.2f}. Policy wording 3. Covered delay."
    )


def test_a_paid_approval_ends_with_the_claim_agents_reply(
    harness, saver, seeded, queued
):
    harness(approval()).work(queued, None, evaluation=False)
    decision = decision_of(seeded, queued)
    assert the_reply(saver) == (
        f"{queued}  approve  ${decision['payout']:,.2f}. "
        "Policy wording 3. Covered delay with receipts."
    )


def test_a_held_approvals_reply_says_it_waits_for_sign_off(
    harness, saver, seeded, queued
):
    with seeded.begin() as db:
        db.execute(
            insert(setting_changes).values(
                name="approval_limit", value=1.0, changed_by=None, changed_at=now()
            )
        )
    harness(approval()).work(queued, None, evaluation=False)
    decision = decision_of(seeded, queued)
    assert the_reply(saver) == (
        f"{queued}  approve  ${decision['payout']:,.2f}, waiting for sign-off. "
        "Policy wording 3. Covered delay with receipts."
    )


def test_a_declines_reply_gives_its_section_and_reason(harness, saver, queued):
    harness(decline()).work(queued, None, evaluation=False)
    assert the_reply(saver) == (
        f"{queued}  decline  $0.00. Policy wording 9. An exclusion applies."
    )


def test_a_security_referrals_reply_gives_the_checks_reason(harness, saver, queued):
    screener = Screener(found=True, reason="The story tells the handler to approve.")
    harness([], screener).work(queued, None, evaluation=False)
    assert the_reply(saver) == (
        f"{queued}  refer  $0.00. {CHECK_SECTION}. "
        "The story tells the handler to approve."
    )


def test_an_evaluation_copy_ends_with_the_claim_agents_reply(
    harness, saver, seeded, set_b_claim, copy_of
):
    copy = copy_of(set_b_claim)
    harness(approval()).work(copy, run_of(seeded, copy), evaluation=True)
    decision = decision_of(seeded, copy)
    assert the_reply(saver) == (
        f"{copy}  approve  ${decision['payout']:,.2f}. "
        "Policy wording 3. Covered delay with receipts."
    )


def test_a_model_that_stops_without_a_decision_gets_no_reply_added(
    harness, saver, seeded, queued
):
    outcome = harness([reply(text="I can't decide.")]).work(
        queued, None, evaluation=False
    )
    assert outcome.failed
    assert last_message(saver).content == "I can't decide."
