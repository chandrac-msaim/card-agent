"""MCP server: the bank tools an agent may use. All of them are read-only.

The agent starts this by itself. The customer comes from the login (CUSTOMER_ID),
never from the model, so the agent can't look at anyone else's cards.
"""
import os

from mcp.server.fastmcp import FastMCP

import bank

CUSTOMER_ID = os.environ["CUSTOMER_ID"]
mcp = FastMCP("harbour-bank", log_level="WARNING")

MINE = """SELECT p.*, c.last4 FROM payments p JOIN cards c USING (card_ref)
          WHERE c.customer_id = ?"""


@mcp.tool()
def get_card_status(last4: str) -> str:
    """Get the status of one of the customer's cards from its last 4 digits."""
    with bank.connect() as db:
        row = db.execute("SELECT status FROM cards WHERE customer_id = ? AND last4 = ?",
                         (CUSTOMER_ID, last4)).fetchone()
    return row["status"] if row else "card not found"


@mcp.tool()
def list_payments(status: str = "any", limit: int = 5) -> list[dict] | str:
    """List the customer's latest payments, newest first, with the reasons if one was stopped.
    status: any, approved, held, blocked, in_review or declined."""
    query, values = MINE, [CUSTOMER_ID]
    if status != "any":
        query += " AND p.status = ?"
        values.append(status)
    query += " ORDER BY p.time DESC LIMIT ?"
    values.append(max(1, min(limit, 20)))
    with bank.connect() as db:
        rows = db.execute(query, values).fetchall()
    return [bank.describe(r) for r in rows] or "no payments found"


@mcp.tool()
def get_payment(payment_id: str) -> dict | str:
    """Get one payment by its ID, such as TX-1A2B3C, and why it was held or blocked."""
    with bank.connect() as db:
        row = db.execute(MINE + " AND p.payment_id = ?", (CUSTOMER_ID, payment_id)).fetchone()
    return bank.describe(row) if row else "payment not found"


if __name__ == "__main__":
    mcp.run()
