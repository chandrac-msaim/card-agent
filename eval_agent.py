"""Ask the real agent the same questions with and without skills, and compare.

This calls Claude, so it uses a little credit. Chroma must be running.
uv run eval_agent.py        2 runs of each question
uv run eval_agent.py 5      5 runs, for a steadier result
"""
import asyncio
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

os.environ["BANK_DB"] = str(Path(tempfile.mkdtemp()) / "bank.db")  # leave your demo data alone

from langchain_mcp_adapters.tools import load_mcp_tools  # noqa: E402

import agent  # noqa: E402
import fraud_checker  # noqa: E402
import rag  # noqa: E402

LIMIT = re.search(r"up to (\d+) days", (rag.POLICIES / "disputes.md").read_text(encoding="utf-8"))[1]

# question -> what a complete answer must contain
CASES = {
    "Why was my GadgetWorld payment held, and what happens next?": {
        "gives the reason": r"larger|unusual",
        "if they confirm": r"confirm[^.]*releas|releas[^.]*confirm",
        "if they don't reply": r"30 minutes",
        "if it wasn't them": r"block",
    },
    "BookNest charged me but my book never arrived. I want my money back.": {
        "finds the payment": r"41\.50",
        "time limit": rf"{LIMIT} days",
        "what to send": r"receipt|messages",
        "admits it can't file it": r"can't|cannot|can’t|unable|not able",
    },
    "Someone stole my wallet with my card in it!": {
        "report it now": r"report",
        "how": r"app\b.*phone|phone.*app\b",
        "liability": r"\$100",
        "new card": r"3 to 5|3-5|3–5",
    },
}


async def score(name: str, tools: list, system, runs: int) -> None:
    graph = agent.build_graph(agent.open_model().bind_tools(tools), tools, system=system)
    print(f"\n=== {name} ===")
    passed = total = calls = 0
    for question, checks in CASES.items():
        print(question)
        hits = dict.fromkeys(checks, 0)
        for _ in range(runs):
            result = await graph.ainvoke({"messages": [("user", question)], "steps": 0})
            answer = result["messages"][-1].text
            calls += result["steps"]
            for check, pattern in checks.items():
                hits[check] += bool(re.search(pattern, answer, re.IGNORECASE | re.DOTALL))
        for check, n in hits.items():
            print(f"  {n}/{runs}  {check}")
        passed += sum(hits.values())
        total += runs * len(checks)
    print(f"Score: {passed}/{total} ({passed / total:.0%}), "
          f"{calls / (runs * len(CASES)):.1f} model calls per question")


async def main(runs: int):
    fraud_checker.handle(json.dumps({
        "payment_id": "TX-EVAL01", "card_ref": "c_8f21", "amount": 480, "currency": "SGD",
        "merchant": "GadgetWorld", "country": "SG", "channel": "online",
        "time": datetime.now(timezone.utc).isoformat()}).encode())
    async with agent.bank_client("C-100").session("bank") as session:
        tools = [*await load_mcp_tools(session), agent.search_policy]
        await score("Without skills", tools, agent.SYSTEM, runs)
        await score("With skills", [*tools, agent.load_skill], agent.WITH_SKILLS, runs)


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 2))
