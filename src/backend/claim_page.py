"""A claim in full, for the claim page: its Decision and Payment, its place, each
attempt with its steps, and the "Context used" panel, built from the lookup steps."""

from sqlalchemy import Connection, select

from backend.api_models import AttemptPage, ClaimPage, ContextFile
from backend.attempts import as_attempt
from backend.database import attempts, runs, steps
from backend.enums import StepKind
from backend.models import Step
from backend.places import place_of
from backend.reads import claim_view, find_claim
from backend.run_reads import seconds_between


def steps_by_attempt(db: Connection, attempt_ids: list[int]) -> dict[int, list[Step]]:
    """Each attempt's steps, in order."""
    query = (
        select(steps)
        .where(steps.c.attempt_id.in_(attempt_ids))
        .order_by(steps.c.attempt_id, steps.c.number)
    )
    found: dict[int, list[Step]] = {attempt_id: [] for attempt_id in attempt_ids}
    for row in db.execute(query).mappings():
        found[row["attempt_id"]].append(Step(**row))
    return found


def context_used(attempt_pages: list[AttemptPage]) -> list[ContextFile]:
    """Every file the lookups found, once each in the order first found, with its
    source and each lookup that found it."""
    files: dict[str, ContextFile] = {}
    for step in (
        s for a in attempt_pages for s in a.steps if s.kind == StepKind.LOOKUP
    ):
        for source in step.sources:
            if source.file not in files:
                files[source.file] = ContextFile(**source.model_dump(), found_by=[])
            files[source.file].found_by.append(step.line)
    return list(files.values())


def claim_page(db: Connection, claim_id: str) -> ClaimPage:
    """A claim in full, or a 404."""
    claim = find_claim(db, claim_id)
    # An attempt a stopped run left unclosed counts only to the run's end
    query = (
        select(attempts, runs.c.ended_at.label("run_ended_at"))
        .outerjoin(runs, runs.c.run_id == attempts.c.run_id)
        .where(attempts.c.claim_id == claim_id)
        .order_by(attempts.c.number)
    )
    rows = list(db.execute(query).mappings())
    found = steps_by_attempt(db, [row["id"] for row in rows])
    attempt_pages = [
        AttemptPage(
            **as_attempt(row).model_dump(),
            seconds=seconds_between(
                row["started_at"], row["ended_at"] or row["run_ended_at"]
            ),
            steps=found[row["id"]],
        )
        for row in rows
    ]
    return ClaimPage(
        **claim_view(db, claim).model_dump(),
        place=place_of(db, claim_id),
        source_claim_id=claim["source_claim_id"],
        run_id=claim["run_id"],
        attempts=attempt_pages,
        context_used=context_used(attempt_pages),
    )
