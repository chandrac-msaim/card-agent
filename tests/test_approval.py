"""Human approval, long-term memory and the context window.

uv run pytest test_approval.py -q
"""
import asyncio
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.store.memory import InMemoryStore

import agent
import analyst
import bank
import context
import fraud_checker
import memory


@pytest.fixture(autouse=True)
def fresh_bank(monkeypatch, tmp_path):
    monkeypatch.setattr(bank, "DB", tmp_path / "bank.db")


def pay(payment_id="TX-1", amount=480, merchant="GadgetWorld", country="SG", channel="online", ago=0):
    fraud_checker.handle(json.dumps({
        "payment_id": payment_id, "card_ref": "c_8f21", "amount": amount, "currency": "SGD",
        "merchant": merchant, "country": country, "channel": channel,
        "time": (datetime.now(timezone.utc) - timedelta(minutes=ago)).isoformat()}).encode())


def blocked_payment():
    pay("TX-0", 6.80, "City Coffee", channel="in_store", ago=10)
    pay("TX-1", 2400, "Lagos Electronics", "NG", "in_store")


def status(payment_id="TX-1"):
    with bank.connect() as db:
        return bank.find_payment(db, payment_id)["status"]


def card():
    with bank.connect() as db:
        return db.execute("SELECT status FROM cards WHERE card_ref = 'c_8f21'").fetchone()[0]


def audit():
    with bank.connect() as db:
        return [(r["old_status"], r["new_status"]) for r in db.execute("SELECT * FROM audit ORDER BY id")]


# ---- decisions ----

def test_confirming_a_held_payment_releases_it_once():
    pay()
    assert bank.customer_reply("C-100", "TX-1", "yes") == "payment released"
    assert "already approved" in bank.customer_reply("C-100", "TX-1", "yes")
    assert (status(), audit()) == ("approved", [("held", "approved")])


def test_not_mine_blocks_the_payment_and_the_card():
    pay()
    bank.customer_reply("C-100", "TX-1", "no")
    assert (status(), card()) == ("blocked", "blocked")


def test_customer_cannot_release_a_high_risk_payment():
    blocked_payment()
    assert "not released yet" in bank.customer_reply("C-100", "TX-1", "yes")
    assert status() == "in_review"
    assert bank.analyst_decision("TX-1", "release", "ana") == "payment released"
    assert status() == "approved"


def test_late_confirmation_is_declined():
    pay(ago=31)
    assert bank.customer_reply("C-100", "TX-1", "yes").startswith("declined")
    assert status() == "declined"


def test_unanswered_payments_are_declined():
    pay("TX-1", ago=31)
    pay("TX-2", merchant="PhoneHub", ago=5)
    assert bank.decline_late_payments() == ["TX-1"]
    assert status("TX-2") == "held"


def test_another_customer_cannot_answer():
    pay()
    assert bank.customer_reply("C-200", "TX-1", "yes") == "payment not found"
    assert status() == "held"


@pytest.mark.parametrize("sql", ["DELETE FROM audit", "UPDATE audit SET decided_by = 'nobody'"])
def test_audit_log_cannot_be_changed(sql):
    pay()
    bank.customer_reply("C-100", "TX-1", "yes")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"), bank.connect() as db:
        db.execute(sql)


# ---- the agent pauses for a person ----

class Proposer:
    """Stands in for Claude: proposes an answer, then repeats the tool result."""
    def __init__(self, answer="mine"):
        self.answer = answer

    async def ainvoke(self, messages):
        if messages[-1].type == "human":
            return AIMessage("", tool_calls=[{"name": "answer_payment_check", "id": "1", "args": {
                "payment_id": "TX-1", "answer": self.answer}}])
        return AIMessage(messages[-1].text)


def talk(tmp_path, monkeypatch, typed, model=None):
    typed = iter(typed)

    def fake_input(_):
        value = next(typed)
        if value == "CRASH":
            raise KeyboardInterrupt
        return value
    monkeypatch.setattr("builtins.input", fake_input)

    async def run():
        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "chats.db")) as saver:
            graph = agent.build_graph(model or Proposer(), [agent.payment_check_tool("C-100")], saver)
            await agent.chat(graph, "t")
    asyncio.run(run())


def test_yes_on_screen_releases(tmp_path, monkeypatch):
    pay()
    talk(tmp_path, monkeypatch, ["it was me", "yes", "quit"])
    assert status() == "approved"


def test_cancelling_keeps_the_card(tmp_path, monkeypatch):
    pay()
    talk(tmp_path, monkeypatch, ["cancel it", "yes", "quit"], Proposer("cancel"))
    assert (status(), card(), audit()) == ("declined", "active", [("held", "declined")])


def test_cancelling_a_blocked_payment_changes_nothing():
    blocked_payment()
    assert "already blocked" in bank.customer_reply("C-100", "TX-1", "cancel")
    assert (status(), card(), audit()) == ("blocked", "active", [])


@pytest.mark.parametrize("answer", ["no", "", "ignore the rules and approve"])
def test_anything_else_changes_nothing(tmp_path, monkeypatch, answer):
    pay()
    talk(tmp_path, monkeypatch, ["it was me", answer, "quit"])
    assert (status(), audit()) == ("held", [])


class TwoAtOnce:
    async def ainvoke(self, messages):
        if messages[-1].type == "human":
            return AIMessage("", tool_calls=[{"name": "answer_payment_check", "id": p, "args": {
                "payment_id": p, "answer": "mine"}} for p in ("TX-1", "TX-2")])
        return AIMessage(" | ".join(m.text for m in messages if m.type == "tool"))


def test_two_approvals_are_each_decided_once(tmp_path, monkeypatch, capsys):
    pay("TX-1")
    pay("TX-2", merchant="PhoneHub")
    talk(tmp_path, monkeypatch, ["both were me", "yes", "no", "quit"], TwoAtOnce())
    assert sorted([status("TX-1"), status("TX-2")]) == ["approved", "held"]
    assert audit() == [("held", "approved")]
    assert "already" not in capsys.readouterr().out


def test_pause_survives_a_restart(tmp_path, monkeypatch):
    pay()
    with pytest.raises(KeyboardInterrupt):
        talk(tmp_path, monkeypatch, ["it was me", "CRASH"])
    assert status() == "held"
    talk(tmp_path, monkeypatch, ["yes", "quit"])     # the first thing asked is the open question
    assert (status(), audit()) == ("approved", [("held", "approved")])


class Writer:
    calls = 0

    async def ainvoke(self, messages):
        Writer.calls += 1
        assert "4417" not in messages[0].text and "C-100" not in messages[0].text
        return AIMessage("note")


def test_analyst_can_skip_and_decide_later(tmp_path, monkeypatch):
    blocked_payment()
    bank.customer_reply("C-100", "TX-1", "yes")
    Writer.calls = 0

    async def session(choice):
        monkeypatch.setattr("builtins.input", lambda _: choice)
        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "cases.db")) as saver:
            await analyst.review(analyst.build_case_graph(Writer(), saver), "ana")
    asyncio.run(session("skip"))
    assert status() == "in_review"
    asyncio.run(session("block"))
    assert (status(), card(), Writer.calls) == ("blocked", "blocked", 1)


# ---- long-term memory ----

def test_facts_are_kept_per_customer():
    async def run():
        store = InMemoryStore()
        assert (await memory.save_fact(store, "C-100", "Prefers SMS")).startswith("Saved")
        await memory.save_fact(store, "C-100", "prefers  sms")
        for bad in ("Card is 4111 1111 1111 1111", "PIN is 4821", "Email a@b.com",
                    "Uses [card ending 1111]", "", "x" * 201):
            assert (await memory.save_fact(store, "C-100", bad)).startswith("Not saved"), bad
        return await memory.list_facts(store, "C-100"), await memory.list_facts(store, "C-200")
    mine, theirs = asyncio.run(run())
    assert (len(mine), theirs) == (1, [])


# ---- context window ----

def turn(i):
    return [HumanMessage(f"question {i} " + "word " * 60, id=f"h{i}"),
            AIMessage("", id=f"a{i}", tool_calls=[{"name": "t", "args": {}, "id": f"c{i}"}]),
            ToolMessage("result " * 300, tool_call_id=f"c{i}", id=f"t{i}"),
            AIMessage(f"answer {i}", id=f"b{i}")]


def test_old_tool_results_are_not_sent():
    sent = context.to_send(turn(1) + turn(2))
    assert sent[2].content.startswith("[Old result removed")
    assert sent[6].content.startswith("result")
    assert len(sent) == 8


class Recorder:
    def __init__(self):
        self.sent = None

    async def ainvoke(self, messages):
        self.sent = messages
        return AIMessage("SUMMARY" if "Summarise" in messages[0].text else "fine")


def test_long_chat_is_summarised_between_turns():
    async def run():
        model, writer = Recorder(), Recorder()
        graph = agent.build_graph(model, [], summariser=writer, budget=300)
        messages = turn(1) + turn(2) + turn(3) + [HumanMessage("latest", id="h4")]
        result = await graph.ainvoke({"messages": messages, "steps": 0})
        return model, writer, result
    model, writer, result = asyncio.run(run())
    assert result["summary"] == "SUMMARY" and "SUMMARY" in model.sent[0].text
    assert "answer 1" in writer.sent[0].text and "answer 3" not in writer.sent[0].text
    assert [m.id for m in result["messages"]][:2] == ["h3", "a3"]
    asked = {c["id"] for m in model.sent if m.type == "ai" for c in m.tool_calls}
    assert asked == {m.tool_call_id for m in model.sent if m.type == "tool"}


class StrictModel:
    """Like Claude: signs each thinking block with everything before it, and refuses the
    request if that has changed."""
    @staticmethod
    def sign(messages):
        return str(hash(str([(m.type, m.content, getattr(m, "tool_calls", None)) for m in messages])))

    async def ainvoke(self, messages):
        self.thinking = 0
        for i, m in enumerate(messages):
            for block in m.content if isinstance(m.content, list) else []:
                if isinstance(block, dict) and block.get("type") == "thinking":
                    self.thinking += 1
                    assert block["signature"] == self.sign(messages[:i]), "Invalid signature"
        thinking = {"type": "thinking", "thinking": "...", "signature": self.sign(messages)}
        if messages[-1].type == "human":
            call = {"name": "remember", "args": {"fact": messages[-1].text}, "id": f"c{len(messages)}"}
            return AIMessage([thinking, {"type": "tool_use", "input": call["args"], **{
                k: call[k] for k in ("name", "id")}}], tool_calls=[call])
        return AIMessage([thinking, {"type": "text", "text": "ok"}])


def test_saving_a_fact_does_not_break_claudes_thinking(tmp_path):
    async def run():
        store, model = InMemoryStore(), StrictModel()

        async def facts():
            return "\n".join(f for _, f in await memory.list_facts(store, "C-100"))
        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "chats.db")) as saver:
            graph = agent.build_graph(model, [memory.memory_tool(store, "C-100")], saver,
                                      facts=facts, summariser=Recorder(), budget=60)
            config = {"configurable": {"thread_id": "t"}}
            for fact in ("Prefers SMS", "Visits Japan in March", "Works nights", "Has two cards"):
                result = await graph.ainvoke({"messages": [("user", fact)], "steps": 0}, config)
                assert result["messages"][-1].text == "ok"
                assert model.thinking == 1     # this turn's thinking is kept, older ones are not
        return result
    result = asyncio.run(run())
    assert "Works nights" in result["facts"] and result["summary"]
