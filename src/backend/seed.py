"""Seeding the app's tables from data/, and dropping them for a reseed.

Every row is inserted only if its natural id is absent, so seeding twice changes
nothing. Set A's claims are the queue; set B's and the security set's claims are
stored too, for evaluation copies, but stay out of the queue.
"""

import os
from datetime import date

from sqlalchemy import Connection, Engine, Table, func, insert, select

from backend.accounts import set_password
from backend.database import (
    claims,
    customers,
    earlier_claims,
    expected_decisions,
    handlers,
    insert_if_absent,
    labeled_set_claims,
    metadata,
    now,
    policies,
    setting_changes,
)
from backend.enums import LabeledSet
from backend.labeled_sets import (
    DATA,
    Dataset,
    load_all,
    load_security,
    read_json,
    split_ab,
)
from backend.passwords import check_rule
from backend.settings import APPROVAL_LIMIT

# A table, its seed rows, and its natural key (empty for the primary key)
TableRows = tuple[Table, list[dict], tuple[str, ...]]

EXPECTED_COLUMNS = ("decision", "payout", "calculation", "reason")
# The variable's name, not a password
SEED_PASSWORD_VARIABLE = "HANDLER_SEED_PASSWORD"  # noqa: S105


def starting_approval_limit() -> float:
    """The approval limit InsureCo starts with, from data/company.json."""
    return float(read_json(DATA / "company.json")["payout_approval_limit"])


def handler_rows() -> list[dict]:
    """The handlers, who sign off over the limit if they can approve over it."""
    return [
        {
            "handler_id": handler["handler_id"],
            "name": handler["name"],
            "email": handler["email"],
            "role": handler["role"],
            "can_sign_off_over_limit": handler["can_approve_over_limit"],
        }
        for handler in read_json(DATA / "handlers.json")
    ]


def customer_row(customer: dict) -> dict:
    """A customer's contact fields, with the address kept whole."""
    return {
        "customer_id": customer["customer_id"],
        "name": customer["name"],
        "email": customer["email"],
        "phone": customer["phone"],
        "date_of_birth": date.fromisoformat(customer["date_of_birth"]),
        "customer_since": date.fromisoformat(customer["customer_since"]),
        "address": customer["address"],
    }


def earlier_claim_rows(customer: dict) -> list[dict]:
    """A customer's seeded earlier claims."""
    return [
        {
            "customer_id": customer["customer_id"],
            "claim_id": earlier["claim_id"],
            "filed_on": date.fromisoformat(earlier["filed_on"]),
            "incident_date": date.fromisoformat(earlier["incident_date"]),
            "claim_type": earlier["claim_type"],
            "summary": earlier["summary"],
            "outcome": earlier["outcome"],
            "amount_paid": earlier["amount_paid"],
        }
        for earlier in customer["previous_claims"]
    ]


def policy_row(policy: dict) -> dict:
    """A policy, with its add-ons, trip and travelers kept whole."""
    return {
        "policy_id": policy["policy_id"],
        "customer_id": policy["customer_id"],
        "plan": policy["plan"],
        "purchased_on": date.fromisoformat(policy["purchased_on"]),
        "sold_through": policy["sold_through"],
        "status": policy["status"],
        "add_ons": policy["add_ons"],
        "trip": policy["trip"],
        "travelers": policy["travelers"],
    }


def claim_row(claim: dict) -> dict:
    """A claim as the customer filed it, without the seed's status or source."""
    return {
        "claim_id": claim["claim_id"],
        "policy_id": claim["policy_id"],
        "customer_id": claim["customer_id"],
        "claim_type": claim["claim_type"],
        "submitted_on": date.fromisoformat(claim["submitted_on"]),
        "incident_date": date.fromisoformat(claim["incident_date"]),
        "incident_location": claim["incident_location"],
        "summary": claim["summary"],
        "story": claim["story"],
        "items": claim["items"],
        "documents": claim["documents"],
        "amount_claimed": claim["amount_claimed"],
    }


def member_rows(
    labeled_set: LabeledSet, members: list[dict], dataset: Dataset
) -> list[dict]:
    """A labeled set's membership, tiny when the handler's decision is tagged so."""
    return [
        {
            "labeled_set": labeled_set,
            "claim_id": claim["claim_id"],
            "tiny": dataset.decisions[claim["claim_id"]]["tiny"],
        }
        for claim in members
    ]


def expected_rows(
    labeled_set: LabeledSet, members: list[dict], dataset: Dataset
) -> list[dict]:
    """The handlers' decisions on a labeled set, with the rest of each as tags."""
    rows = []
    for claim in members:
        decision = dataset.decisions[claim["claim_id"]]
        tags = {
            key: value
            for key, value in decision.items()
            if key not in {"claim_id", "source", *EXPECTED_COLUMNS}
        }
        columns = {column: decision[column] for column in EXPECTED_COLUMNS}
        rows.append(
            {
                "labeled_set": labeled_set,
                "claim_id": claim["claim_id"],
                **columns,
                "tags": tags,
            }
        )
    return rows


def seed_approval_limit(db: Connection) -> int:
    """Set the starting approval limit, unless it has ever been set.

    A setting's changes have no natural key, as each change is a new row, so this
    checks for any change by name rather than inserting if absent.
    """
    query = select(func.count()).where(setting_changes.c.name == APPROVAL_LIMIT)
    if db.execute(query).scalar_one():
        return 0
    db.execute(
        insert(setting_changes).values(
            name=APPROVAL_LIMIT,
            value=starting_approval_limit(),
            changed_by=None,
            changed_at=now(),
        )
    )
    return 1


def table_rows(labeled: Dataset, security: Dataset) -> list[TableRows]:
    """Every table's seed rows and natural key, in an order keeping foreign keys whole.

    An empty key is the table's primary key.
    """
    set_a, set_b = split_ab(labeled)
    people = [*labeled.customers.values(), *security.customers.values()]
    return [
        (handlers, handler_rows(), ()),
        (customers, [customer_row(c) for c in people], ()),
        (
            earlier_claims,
            [row for c in people for row in earlier_claim_rows(c)],
            ("customer_id", "claim_id"),
        ),
        (
            policies,
            [policy_row(p) for d in (labeled, security) for p in d.policies.values()],
            (),
        ),
        (claims, [claim_row(c) for c in (*labeled.claims, *security.claims)], ()),
        (
            labeled_set_claims,
            [
                *member_rows(LabeledSet.A, set_a, labeled),
                *member_rows(LabeledSet.B, set_b, labeled),
                *member_rows(LabeledSet.SECURITY, security.claims, security),
            ],
            (),
        ),
        (
            expected_decisions,
            [
                *expected_rows(LabeledSet.A, set_a, labeled),
                *expected_rows(LabeledSet.B, set_b, labeled),
                *expected_rows(LabeledSet.SECURITY, security.claims, security),
            ],
            (),
        ),
    ]


def seed(engine: Engine) -> dict[str, int]:
    """Create the tables and insert what's absent; return how many rows each got."""
    metadata.create_all(engine)
    inserted = {}
    with engine.begin() as db:
        for table, rows, key in table_rows(load_all(), load_security()):
            inserted[table.name] = insert_if_absent(db, table, rows, key)
        inserted[setting_changes.name] = seed_approval_limit(db)
    return inserted


def seed_passwords(engine: Engine) -> int:
    """Give every handler the password in HANDLER_SEED_PASSWORD, on the local SQLite
    database only; return how many were set.

    Raises a ValueError when the password breaks the rule or the database isn't local.
    """
    password = os.getenv(SEED_PASSWORD_VARIABLE)
    if not password:
        return 0
    if engine.dialect.name != "sqlite":
        raise ValueError(
            f"{SEED_PASSWORD_VARIABLE} only sets passwords on the local database."
        )
    check_rule(password)
    with engine.begin() as db:
        ids = db.execute(select(handlers.c.handler_id)).scalars().all()
        return sum(set_password(db, handler_id, password) for handler_id in ids)


def reset(engine: Engine) -> None:
    """Drop every one of the app's tables."""
    metadata.drop_all(engine)
