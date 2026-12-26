"""Test the policy search with 20 questions. No LLM calls, so it's free.

uv run eval_rag.py
"""
import rag

# (question, document, section). None means the policies don't have the answer.
CASES = [
    ("I lost my card, how much do I pay?", "lost-stolen", "Your liability"),
    ("Someone used my card before I reported it. Am I responsible?", "lost-stolen", "Your liability"),
    ("When will my new card arrive?", "lost-stolen", "Replacement card"),
    ("My wallet was stolen at midnight, can I still call you?", "lost-stolen", "Reporting"),
    ("Can you unblock my card?", "lost-stolen", "Reporting"),
    ("How long do I have to dispute a payment?", "disputes", "Time limit"),
    ("What documents should I send for a dispute?", "disputes", "What we need"),
    ("When do I get my money back for a wrong charge?", "disputes", "How long it takes"),
    ("Why was my purchase stopped?", "fraud-holds", "Why we hold a payment"),
    ("I said yes to the payment check, what happens now?", "fraud-holds", "If you confirm"),
    ("I missed your message about a payment", "fraud-holds", "If you don't reply"),
    ("I didn't make this purchase!", "fraud-holds", "If it wasn't you"),
    ("I'm flying to Japan next week, what should I do?", "travel", "Travel notice"),
    ("What does it cost to pay in euros?", "travel", "Foreign transaction fee"),
    ("What is the home loan interest rate?", None, None),
    ("How do I open a savings account?", None, None),
    ("Can I raise my credit limit?", None, None),
    ("What is the yearly fee for my card?", None, None),
    ("How do I change my PIN?", None, None),
    ("Do I earn air miles when I spend?", None, None),
]


def run(store):
    """Search every question and record where the right section was found."""
    rows = []
    for question, doc_id, section in CASES:
        results = rag.search(store, question)
        rank = right = None
        for i, (doc, distance) in enumerate(results, start=1):
            if doc.metadata["doc_id"] == doc_id and doc.metadata["source"].endswith(f", {section}"):
                rank, right = i, distance
        rows.append({"question": question, "answerable": doc_id is not None, "rank": rank,
                     "right": right, "best": results[0][1], "top": results[0][0].metadata["source"]})
    return rows


def report(rows):
    yes = [r for r in rows if r["answerable"]]
    no = [r for r in rows if not r["answerable"]]

    print("rank  best   question")
    for r in rows:
        rank = (r["rank"] or "MISS") if r["answerable"] else "-"
        print(f"{rank!s:>4}  {r['best']:.3f}  {r['question']}")
        if r["answerable"] and r["rank"] != 1:
            print(f"             first result was: {r['top']}")

    first = sum(r["rank"] == 1 for r in yes)
    top3 = sum(r["rank"] is not None for r in yes)
    mrr = sum(1 / r["rank"] for r in yes if r["rank"]) / len(yes)
    print(f"\nRight section first:    {first}/{len(yes)}")
    print(f"Right section in top 5: {top3}/{len(yes)}")
    print(f"MRR (1.0 is perfect):   {mrr:.2f}")

    print("\ncutoff  good answers kept  no-answer questions blocked")
    for cutoff in [x / 100 for x in range(20, 56, 5)]:
        kept = sum(r["right"] is not None and r["right"] <= cutoff for r in yes)
        blocked = sum(r["best"] > cutoff for r in no)
        print(f" {cutoff:.2f}        {kept:>2}/{len(yes)}               {blocked}/{len(no)}")


if __name__ == "__main__":
    store = rag.open_store()
    rag.sync(store)
    report(run(store))