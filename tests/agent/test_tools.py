import json
from typing import Any

import pytest

from agent.app import App, AppError
from agent.tools import claim_tools
from tests.agent.helpers import DECIDED_BY, call, context_for, run_tools, steps_of
from tests.backend.builders import hotel


@pytest.fixture
def claim_id(app: App, queued) -> str:
    app.start_claim(queued, "test@abc", "trace", None)
    return queued


def read(message) -> Any:
    return json.loads(message.content)


def test_the_app_tools_answer_from_the_app(app, claim_id):
    context = context_for(app, claim_id)
    claim, policy, history = run_tools(
        context,
        call("get_claim", "a"),
        call("get_policy", "b"),
        call("get_claim_history", "c"),
    )
    assert read(claim)["claim_id"] == claim_id
    assert read(policy)["policy_id"] == read(claim)["policy_id"]
    assert isinstance(read(history), list)


def test_calculate_payout_and_record_decision_fill_in_the_claim(app, claim_id, seeded):
    context = context_for(app, claim_id)
    (payout,) = run_tools(
        context,
        call(
            "calculate_payout",
            benefit="trip_delay",
            lines=[hotel(90.0)],
            paid_by_others=0,
        ),
    )
    total = read(payout)["total"]
    (recorded,) = run_tools(
        context,
        call(
            "record_decision",
            decision="approve",
            payout=total,
            section="Policy wording 3",
            reason="Covered delay.",
        ),
    )
    decision = read(recorded)["decision"]
    assert decision["payout"] == total
    assert decision["decided_by"] == DECIDED_BY


def test_the_seven_lookups_record_a_lookup_step_with_its_sources(app, claim_id, seeded):
    context = context_for(app, claim_id)
    messages = run_tools(
        context,
        call("lookup_term", "1", term="physician"),
        call("describe_fields", "2", record="claim"),
        call("get_plan", "3", plan="economy"),
        call("get_claim_rules", "4"),
        call("search_reference_data", "5", query="Marisol"),
        call("search_documents", "6", query="passport"),
        call("read_section", "7", document="claims_manual", number=14),
    )
    assert all(m.status == "success" for m in messages)
    lookups = [s for s in steps_of(seeded, claim_id) if s["kind"] == "lookup"]
    assert len(lookups) == 7
    assert all(s["sources"] and s["sources"][0]["file"] for s in lookups)
    assert "lookup_term(term=" in lookups[0]["line"]


def test_an_unknown_term_reaches_the_model_as_an_error(app, claim_id):
    context = context_for(app, claim_id)
    (message,) = run_tools(context, call("lookup_term", term="zeppelin"))
    assert message.status == "error"
    assert "doesn't define" in message.content


def test_an_app_422_reaches_the_model_word_for_word(app, claim_id, seeded):
    context = context_for(app, claim_id)
    with pytest.raises(AppError) as shortfall:
        app.call(
            "record_decision",
            {
                "claim_id": claim_id,
                "decision": "decline",
                "payout": 0,
                "section": "",
                "reason": "No.",
                "decided_by": "x",
            },
        )
    (message,) = run_tools(
        context,
        call("record_decision", decision="decline", payout=0, section="", reason="No."),
    )
    assert message.status == "error"
    assert message.content == shortfall.value.detail
    assert "section 14" in message.content
    assert steps_of(seeded, claim_id)[-1]["error"] == shortfall.value.detail


def test_a_403_is_recorded_as_one_refusal_step(app, claim_id, seeded, monkeypatch):
    context = context_for(app, claim_id)

    def refuse(operation, inputs):
        raise AppError(403, "That claim isn't yours.")

    monkeypatch.setattr(app, "call", refuse)
    (message,) = run_tools(context, call("get_policy"))
    assert message.status == "error"
    assert message.content == "That claim isn't yours."
    recorded = steps_of(seeded, claim_id)
    assert [s["kind"] for s in recorded] == ["refusal"]
    assert (
        recorded[0]["line"] == "get_policy refused by the app: That claim isn't yours."
    )


def test_a_stopped_runs_409_ends_the_work_instead_of_reaching_the_model(
    app, claim_id, monkeypatch
):
    context = context_for(app, claim_id)

    def stopped(operation, inputs):
        raise AppError(409, "Run 3 isn't running, so it can't work claim CLM-1.")

    monkeypatch.setattr(app, "call", stopped)
    with pytest.raises(AppError):
        run_tools(context, call("get_claim"))


def test_a_server_error_is_not_shown_to_the_model(app, claim_id, monkeypatch):
    context = context_for(app, claim_id)

    def broken(operation, inputs):
        raise AppError(500, "boom")

    monkeypatch.setattr(app, "call", broken)
    with pytest.raises(AppError):
        run_tools(context, call("get_claim"))


def test_no_search_memory_in_an_evaluation():
    assert "search_memory" in {t.name for t in claim_tools(evaluation=False)}
    assert "search_memory" not in {t.name for t in claim_tools(evaluation=True)}


def test_the_models_tool_schemas_have_no_claim_customer_or_decider():
    for tool in claim_tools(evaluation=False):
        names = set(tool.args)
        assert not names & {"claim_id", "customer_id", "decided_by", "runtime"}


def test_the_model_never_sees_pay_claim_or_a_harness_operation():
    names = {t.name for t in claim_tools(evaluation=False)}
    assert not names & {"pay_claim", "start_claim", "fail_claim", "record_step"}


def test_the_key_is_read_as_each_request_is_sent(app, claim_id, monkeypatch):
    app.call("get_claim", {"claim_id": claim_id})
    monkeypatch.setenv("CLAIMS_AGENT_API_KEY", "a-wrong-key")
    with pytest.raises(AppError) as refused:
        app.call("get_claim", {"claim_id": claim_id})
    assert refused.value.status == 401


def test_search_memory_looks_in_the_customers_own_memory(
    app, claim_id, seeded, tmp_path
):
    from langchain_core.embeddings import DeterministicFakeEmbedding  # noqa: PLC0415

    from memory_store import store as memory  # noqa: PLC0415
    from memory_store.settings import DIMENSIONS, Memory  # noqa: PLC0415

    store = memory.open_store(
        DeterministicFakeEmbedding(size=DIMENSIONS), sqlite_file=tmp_path / "m.db"
    )
    context = context_for(app, claim_id, store=store)
    memory.save(
        store,
        Memory(
            claim_id="CLM-OLD",
            customer_id=context.customer_id,
            summary="A bag was lost.",
            benefit="baggage",
            incident_date="2026-01-01",
            incident_location="Rome",
            items=["Bag"],
            decision="approve",
            payout=100.0,
            section="Policy wording 5",
            reason="Covered.",
        ),
    )
    (message,) = run_tools(context, call("search_memory", query="bag lost in Rome"))
    assert [r["claim_id"] for r in read(message)] == ["CLM-OLD"]
    assert steps_of(seeded, claim_id)[-1]["kind"] == "memory_search"
