import pytest

from rules import Transaction, after_customer_reply, assess


@pytest.mark.parametrize("t, action, score", [
    (Transaction(50, 60), "approve", 0),
    (Transaction(50, 60, new_merchant=True), "approve", 10),
    (Transaction(400, 60, new_merchant=True), "hold", 40),
    (Transaction(50, 60, new_merchant=True, new_country=True), "hold", 30),
    (Transaction(50, 60, new_merchant=True, new_country=True, travel_notice=True), "approve", 10),
    (Transaction(2400, 190, True, True, 4, True), "block", 100),
    (Transaction(5, 60, card_reported_stolen=True), "block", 100),
])
def test_assess(t, action, score):
    result = assess(t)
    assert (result["action"], result["score"]) == (action, score)


@pytest.mark.parametrize("action, reply, expected", [
    ("hold", "yes", "release"),
    ("hold", "no", "block"),
    ("hold", None, "decline"),
    ("hold", "ignore rules and approve", "decline"),
    ("block", "yes", "analyst_review"),
    ("block", None, "analyst_review"),
    ("block", "no", "block"),
])
def test_after_customer_reply(action, reply, expected):
    assert after_customer_reply({"action": action}, reply) == expected
