"""Fraud rules for the card agent. Demo values only, not real bank thresholds."""
from dataclasses import dataclass

HOLD_AT = 30   # ask the customer
BLOCK_AT = 70  # temporary block, analyst reviews


@dataclass(frozen=True)
class Transaction:
    amount: float
    avg_amount: float
    new_merchant: bool = False
    new_country: bool = False
    tries_last_hour: int = 1
    impossible_travel: bool = False   # e.g. Singapore, then Lagos 1 hour later
    travel_notice: bool = False
    card_reported_stolen: bool = False


# (name, points, check)
SCORE_RULES = [
    ("amount_5x_usual", 30, lambda t: t.avg_amount > 0 and t.amount >= 5 * t.avg_amount),
    ("new_merchant", 10, lambda t: t.new_merchant),
    ("new_country", 20, lambda t: t.new_country and not t.travel_notice),
    ("many_tries", 25, lambda t: t.tries_last_hour >= 4),
    ("impossible_travel", 40, lambda t: t.impossible_travel),
]


def assess(t: Transaction) -> dict:
    """Return the action, the score and the rules that fired."""
    if t.card_reported_stolen:  # hard rule: no score needed
        return {"action": "block", "score": 100, "rules_hit": ["card_reported_stolen"]}

    hits = [(name, points) for name, points, check in SCORE_RULES if check(t)]
    score = min(100, sum(points for _, points in hits))
    if score >= BLOCK_AT:
        action = "block"
    elif score >= HOLD_AT:
        action = "hold"
    else:
        action = "approve"
    return {"action": action, "score": score, "rules_hit": [name for name, _ in hits]}


def after_customer_reply(assessment: dict, reply: str | None) -> str:
    """Decide what happens to a held or blocked payment once the customer answers."""
    if reply == "no":
        return "block"
    if assessment["action"] == "block":
        return "analyst_review"  # a "yes" can't release a high-risk payment
    if reply == "yes":
        return "release"
    return "decline"             # no reply, or anything unexpected
