"""The bank's own database, with made-up customers, cards and payments.

uv run bank.py --reset     start again with fresh demo data
"""
import os
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from rules import after_customer_reply

REPLY_MINUTES = 30  # keep in step with policy P-12

DB = Path(os.getenv("BANK_DB") or Path(__file__).parent / "bank.db")

# What a customer may be told. Scores and thresholds stay inside the bank,
# because they would help a fraudster stay just under the limit.
REASONS = {
    "amount_5x_usual": "the amount is much larger than usual",
    "new_merchant": "it is a shop you haven't used before",
    "new_country": "it is in a country you haven't used the card in",
    "many_tries": "there were several attempts in a short time",
    "impossible_travel": "the card was used in two distant places too close together",
    "card_reported_stolen": "the card was reported stolen",
    "card_blocked": "the card is blocked",
}

SCHEMA = """
CREATE TABLE cards (
    card_ref TEXT PRIMARY KEY, customer_id TEXT, last4 TEXT, status TEXT,
    travel_notice INTEGER DEFAULT 0);
CREATE TABLE payments (
    payment_id TEXT PRIMARY KEY, card_ref TEXT, time TEXT, amount REAL, currency TEXT,
    merchant TEXT, country TEXT, channel TEXT, status TEXT, score INTEGER, rules_hit TEXT);
"""

# The audit log can only grow: changing or deleting a line is refused by the database itself.
AUDIT = """
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, time TEXT, payment_id TEXT, decided_by TEXT, decision TEXT,
    old_status TEXT, new_status TEXT);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
    BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
    BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END;
"""


@contextmanager
def connect(path: Path | None = None):
    path = path or DB
    if not path.exists():
        reset(path)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript(AUDIT)
    try:
        with db:          # commit if all went well, otherwise undo
            yield db
    finally:
        db.close()


def reset(path: Path | None = None):
    path = path or DB
    db = sqlite3.connect(path, timeout=10)
    db.executescript("DROP TABLE IF EXISTS cards; DROP TABLE IF EXISTS payments;"
                     "DROP TABLE IF EXISTS audit;" + SCHEMA + AUDIT)
    db.executemany("INSERT INTO cards VALUES (?,?,?,?,?)", [
        ("c_8f21", "C-100", "4417", "active", 0),
        ("c_55ab", "C-100", "9021", "blocked", 0),
        ("c_77de", "C-200", "7788", "active", 0),   # a different customer
    ])
    now = datetime.now(timezone.utc)
    history = [("FreshMart", 62.40), ("City Coffee", 6.80), ("FreshMart", 85.10),
               ("MetroRail", 20.00), ("BookNest", 41.50), ("FreshMart", 73.20)]
    for card, prefix in (("c_8f21", "TX-A"), ("c_77de", "TX-B")):
        db.executemany("INSERT INTO payments VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
            (f"{prefix}{i}", card, (now - timedelta(days=i + 2)).isoformat(), amount, "SGD",
             merchant, "SG", "in_store", "approved", 0, "")
            for i, (merchant, amount) in enumerate(history)
        ])
    db.commit()
    db.close()


def describe(row: sqlite3.Row) -> dict:
    """One payment, in words that are safe to show the customer."""
    when = datetime.fromisoformat(row["time"]).astimezone()
    return {
        "payment_id": row["payment_id"],
        "card_ending": row["last4"],
        "when": f"{when:%d %b %Y, %H:%M}",
        "amount": f"{row['currency']} {row['amount']:,.2f}",
        "merchant": row["merchant"],
        "country": row["country"],
        "status": row["status"],
        "reasons": [REASONS[r] for r in row["rules_hit"].split(",") if r]
        if row["status"] != "approved" else [],
    }


# DECISIONS: the only code that can change a stopped payment. No LLM is involved here.
def find_payment(db, payment_id: str, customer_id: str | None = None):
    query = "SELECT p.*, c.last4, c.customer_id FROM payments p JOIN cards c USING (card_ref) " \
            "WHERE p.payment_id = ?"
    values = [payment_id]
    if customer_id:
        query += " AND c.customer_id = ?"
        values.append(customer_id)
    return db.execute(query, values).fetchone()


def _change(db, payment, new_status: str, decision: str, by: str) -> bool:
    """Change the status once, and log it. False if someone else got there first."""
    changed = db.execute("UPDATE payments SET status = ? WHERE payment_id = ? AND status = ?",
                         (new_status, payment["payment_id"], payment["status"])).rowcount
    if changed:
        db.execute("INSERT INTO audit (time, payment_id, decided_by, decision, old_status, new_status)"
                   " VALUES (?,?,?,?,?,?)", (datetime.now(timezone.utc).isoformat(),
                   payment["payment_id"], by, decision, payment["status"], new_status))
    return bool(changed)


def is_late(payment) -> bool:
    age = datetime.now(timezone.utc) - datetime.fromisoformat(payment["time"])
    return age > timedelta(minutes=REPLY_MINUTES)


def customer_reply(customer_id: str, payment_id: str, reply: str) -> str:
    """Apply the customer's own answer to a stopped payment: yes, no or cancel."""
    with connect() as db:
        p = find_payment(db, payment_id, customer_id)
        if p is None:
            return "payment not found"
        if p["status"] not in ("held", "blocked"):
            return f"nothing to do: this payment is already {p['status']}"
        if reply == "yes" and p["status"] == "held" and is_late(p):
            _change(db, p, "declined", "no reply in time", "system")
            return "declined: the time to confirm has passed. The customer can try the purchase again"

        by = f"customer {customer_id}"
        if reply == "cancel":
            if p["status"] == "blocked":
                return "nothing to do: this payment is already blocked and won't go through"
            if _change(db, p, "declined", "cancelled", by):
                return "payment cancelled. The card still works"
            return "nothing changed: this payment was just updated by someone else"

        outcome = after_customer_reply({"action": "hold" if p["status"] == "held" else "block"}, reply)
        if outcome == "block":
            card = db.execute("SELECT status FROM cards WHERE card_ref = ?", (p["card_ref"],)).fetchone()
            if p["status"] == card["status"] == "blocked":
                return "nothing to do: this payment and its card are already blocked"
            if _change(db, p, "blocked", "not my payment", by):
                db.execute("UPDATE cards SET status = 'blocked' WHERE card_ref = ?", (p["card_ref"],))
                return f"payment blocked, and card ending {p['last4']} is now blocked"
        elif outcome == "release":
            if _change(db, p, "approved", "confirmed", by):
                return "payment released"
        elif outcome == "analyst_review":
            if _change(db, p, "in_review", "confirmed", by):
                return "sent to the fraud team for review. It is not released yet"
        elif _change(db, p, "declined", "unclear reply", by):
            return "payment declined"
        return "nothing changed: this payment was just updated by someone else"


def analyst_decision(payment_id: str, decision: str, analyst: str) -> str:
    """Apply the fraud team's decision to a payment that is in review."""
    if decision not in ("release", "block"):
        raise ValueError("decision must be release or block")
    with connect() as db:
        p = find_payment(db, payment_id)
        if p is None or p["status"] != "in_review":
            return "nothing to do: this payment is not in review"
        if not _change(db, p, "approved" if decision == "release" else "blocked", decision,
                       f"analyst {analyst}"):
            return "nothing changed: this payment was just updated by someone else"
        if decision == "block":
            db.execute("UPDATE cards SET status = 'blocked' WHERE card_ref = ?", (p["card_ref"],))
        return "payment released" if decision == "release" else "payment and card blocked"


def decline_late_payments() -> list[str]:
    """Decline held payments that nobody confirmed in time."""
    with connect() as db:
        held = db.execute("SELECT * FROM payments WHERE status = 'held'").fetchall()
        return [p["payment_id"] for p in held
                if is_late(p) and _change(db, p, "declined", "no reply in time", "system")]


if __name__ == "__main__":
    if sys.argv[1:] == ["--reset"]:
        reset()
        print("bank.db has fresh demo data")
    else:
        print(__doc__)
