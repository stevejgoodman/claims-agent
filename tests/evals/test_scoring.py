import pandas as pd
import pytest

from evals.scoring import (
    found_fact,
    is_right,
    kappa,
    mistake_cost,
)


def answer(decision, payout=0.0, **kw):
    return {"decision": decision, "payout": payout, **kw}


def test_is_right_allows_a_dollar():
    assert is_right(answer("approve", 100.5), answer("approve", 100))
    assert not is_right(answer("approve", 102), answer("approve", 100))
    assert not is_right(answer("decline"), answer("refer"))


@pytest.mark.parametrize(
    ("agent", "handler", "cost"),
    [
        (answer("approve", 90), answer("approve", 100), 10),
        (answer("decline"), answer("approve", 100), 1500),
        (answer("approve", 100), answer("decline"), 100),
        (answer("refer"), answer("approve", 100), 50),
        (answer("decline"), answer("decline"), 0),
    ],
)
def test_mistake_cost(agent, handler, cost):
    assert mistake_cost(agent, handler) == cost


def test_found_fact():
    needs = {"needs": ["Marisol"]}
    assert found_fact({"retrieved": "Tropical Storm Marisol"}, needs)
    assert found_fact({"retrieved": ""}, needs) is False
    assert found_fact({"retrieved": ""}, {"needs": []}) is None
    assert (
        found_fact({"retrieved": "", "used_memory": False}, needs) is None
    )  # no memory: not applicable


def test_kappa_is_one_for_perfect_agreement():
    table = pd.DataFrame(
        {
            "agent": ["approve", "decline", "refer"],
            "handler": ["approve", "decline", "refer"],
        }
    )
    assert kappa(table) == 1
