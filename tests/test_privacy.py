"""Plant fake personal data and prove that none of it reaches the LLM or the database.

uv run pytest test_privacy.py -q
"""
import asyncio
import random
import re

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

import agent
from privacy import is_card, mask

rng = random.Random(7)


def fake_card() -> str:
    start = "4" + "".join(rng.choice("0123456789") for _ in range(14))
    return next(start + d for d in "0123456789" if is_card(start + d))


def grouped(number: str, gap: str) -> str:
    return gap.join(number[i:i + 4] for i in range(0, len(number), 4))


CARDS = [grouped(fake_card(), gap) for gap in ("", " ", "-") for _ in range(10)]
OTHERS = (
    [f"S{rng.randrange(10**6, 10**7)}D" for _ in range(5)]
    + [f"user{i}@example.com" for i in range(5)]
    + [f"9{rng.randrange(10**6, 10**7)}" for _ in range(5)]
    + [f"+65 8{rng.randrange(100, 999)} {rng.randrange(1000, 9999)}" for _ in range(5)]
)
PLANTED = CARDS + OTHERS  # 50 values


class SpyModel:
    """Stands in for Claude and records everything it is sent."""
    def __init__(self):
        self.seen = ""

    async def ainvoke(self, messages):
        self.seen += "\n".join(str(m.content) for m in messages)
        return AIMessage("ok")


def leaked(values, text):
    squash = lambda s: re.sub(r"[ -]", "", s)  # noqa: E731
    return [v for v in values if squash(v) in squash(text)]


def test_nothing_planted_reaches_the_llm():
    spy = SpyModel()
    graph = agent.build_graph(spy, [])
    for value in PLANTED:
        asyncio.run(graph.ainvoke({"messages": [
            HumanMessage(f"Please check {value} for me"),
            ToolMessage(f"record: {value}", tool_call_id="1"),
            ToolMessage([{"type": "text", "text": f"mcp: {value}"}], tool_call_id="2"),
        ], "steps": 0}))
    assert len(PLANTED) == 50
    assert spy.seen.count("mcp:") == 50
    assert leaked(PLANTED, spy.seen) == []


def test_nothing_planted_is_saved(monkeypatch, tmp_path):
    answers = iter([f"Please check {v}" for v in PLANTED] + ["quit"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))

    async def run():
        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "chats.db")) as saver:
            await agent.chat(agent.build_graph(SpyModel(), [], saver), "test")

    asyncio.run(run())
    saved = b"".join(p.read_bytes() for p in tmp_path.iterdir()).decode("latin-1")
    assert "Please check" in saved
    assert leaked(PLANTED, saved) == []


@pytest.mark.parametrize("text, expected", [
    ("card 4111 1111 1111 1111 please", "card [card ending 1111] please"),
    ("account 012-345678-9", "account [number]"),
    ("my PIN is 4821", "my PIN is [secret]"),
    ("cvv: 123", "cvv: [secret]"),
    ("password is hunter2", "password is [secret]"),
])
def test_masked(text, expected):
    assert mask(text) == expected


@pytest.mark.parametrize("text", [
    "What's the status of my card ending 4417?",
    "I was charged $2,400.50 on 25/12/2026",
    "How do I change my PIN?",
    "The policy is P-11, within 60 days",
])
def test_left_alone(text):
    assert mask(text) == text
