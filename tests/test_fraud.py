"""uv run pytest test_fraud.py -q"""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from langchain_mcp_adapters.tools import load_mcp_tools

import agent
import bank
import fraud_checker

NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def fresh_bank(monkeypatch, tmp_path):
    monkeypatch.setattr(bank, "DB", tmp_path / "bank.db")


def pay(payment_id="TX-1", card="c_8f21", amount=50, merchant="FreshMart", country="SG",
        channel="in_store", ago=0):
    return fraud_checker.handle(json.dumps({
        "payment_id": payment_id, "card_ref": card, "amount": amount, "currency": "SGD",
        "merchant": merchant, "country": country, "channel": channel,
        "time": (NOW - timedelta(minutes=ago)).isoformat()}).encode())


def test_usual_purchase_is_approved():
    assert pay().startswith("approved")


def test_large_purchase_at_a_new_shop_is_held():
    assert pay(amount=480, merchant="GadgetWorld", channel="online").startswith("held")


def test_two_countries_in_minutes_is_blocked():
    pay("TX-1", ago=30)
    assert pay("TX-2", amount=2400, merchant="Lagos Electronics", country="NG").startswith("blocked")


def test_blocked_card_is_always_refused():
    assert "card_blocked" in pay(card="c_55ab", amount=1)


def test_same_message_twice_is_saved_once():
    pay()
    assert pay().startswith("duplicate")


@pytest.mark.parametrize("value", [None, b"not json", b"{}", b'{"payment_id": "TX-1"}'])
def test_broken_message(value):
    with pytest.raises(fraud_checker.BadMessage):
        fraud_checker.handle(value)


def ask_server(customer_id, name, args):
    """Start the real MCP server as one customer and call one tool."""
    pay("TX-MINE", amount=480, merchant="GadgetWorld", channel="online")

    async def run():
        async with agent.bank_client(customer_id).session("bank") as session:
            tools = {t.name: t for t in await load_mcp_tools(session)}
            return str(await tools[name].ainvoke(args))
    return asyncio.run(run())


def test_owner_sees_the_reasons_but_not_the_score():
    answer = ask_server("C-100", "get_payment", {"payment_id": "TX-MINE"})
    assert "much larger than usual" in answer
    assert "score" not in answer


def test_other_customers_see_nothing():
    answer = ask_server("C-200", "get_payment", {"payment_id": "TX-MINE"})
    assert "payment not found" in answer
