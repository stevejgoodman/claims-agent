import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding

from memory_store import store as memory
from memory_store.settings import DIMENSIONS, Memory, namespace


def note(claim_id="CLM-1", customer_id="CUS-1", **values) -> Memory:
    return Memory(
        claim_id=claim_id,
        customer_id=customer_id,
        summary="Laptop stolen from a hotel room.",
        benefit="baggage",
        incident_date="2026-03-02",
        incident_location="Lisbon",
        items=["Laptop"],
        decision="approve",
        payout=420.0,
        section="Policy wording 5",
        reason="Covered theft with a police report.",
    ).model_copy(update={"claim_id": claim_id, "customer_id": customer_id, **values})


@pytest.fixture
def store(tmp_path):
    return memory.open_store(
        DeterministicFakeEmbedding(size=DIMENSIONS), sqlite_file=tmp_path / "m.db"
    )


def test_a_note_holds_the_claim_and_decision_and_no_story():
    text = note().text()
    for kept in ("Laptop", "Lisbon", "2026-03-02", "approve", "$420.00", "wording 5"):
        assert kept in text
    assert not {"story", "documents"} & set(Memory.model_fields)


def test_a_search_finds_the_customers_earlier_claim(store):
    memory.save(store, note("CLM-1"))
    found = memory.search(store, "CUS-1", "CLM-2", note("CLM-1").text())
    assert [(r.claim_id, r.decision, r.payout) for r in found] == [
        ("CLM-1", "approve", 420.0)
    ]
    assert "Lisbon" in found[0].text


def test_a_search_leaves_out_the_claims_own_save(store):
    memory.save(store, note("CLM-1"))
    assert memory.search(store, "CUS-1", "CLM-1", note().text()) == []


def test_a_search_finds_nothing_of_another_customers(store):
    memory.save(store, note("CLM-1", "CUS-1"))
    assert memory.search(store, "CUS-2", "CLM-9", note().text()) == []
    assert namespace("CUS-1") != namespace("CUS-2")


def test_saving_a_claim_twice_keeps_one_note(store):
    memory.save(store, note("CLM-1"))
    memory.save(store, note("CLM-1", payout=500.0))
    memory.save(store, note("CLM-2"))
    found = memory.search(store, "CUS-1", "CLM-3", "laptop")
    assert sorted(r.claim_id for r in found) == ["CLM-1", "CLM-2"]
    assert next(r for r in found if r.claim_id == "CLM-1").payout == 500.0


def test_the_store_is_postgres_with_a_pool(monkeypatch):
    built = {}

    class Fake:
        def __init__(self, pool, index):
            built.update(pool=pool, index=index)

        def setup(self):
            built["setup"] = True

    monkeypatch.setattr(memory, "PostgresStore", Fake)
    memory.open_store(DeterministicFakeEmbedding(size=DIMENSIONS), pool="a pool")  # ty: ignore[invalid-argument-type]
    assert built["pool"] == "a pool"
    assert built["index"]["dims"] == 1536
    assert built["index"]["distance_type"] == "cosine"
    assert built["setup"]


def test_a_search_only_reads_so_the_read_only_memory_role_can_run_it(store):
    """LangGraph refreshes TTLs on a search by default, which is an UPDATE that
    `insureco_memory`, granted SELECT alone, isn't allowed to run."""
    asked = {}
    search = store.search

    def spy(*args, **kwargs):
        asked.update(kwargs)
        return search(*args, **kwargs)

    store.search = spy
    memory.search(store, "CUS-1", "CLM-2", "laptop")
    assert asked["refresh_ttl"] is False
