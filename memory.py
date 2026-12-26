"""Long-term memory: a few facts per customer, shared by all of their chats."""
import hashlib

from langchain_core.tools import tool
from langgraph.store.base import BaseStore

from privacy import mask

MAX_FACTS = 20


def folder(customer_id: str) -> tuple[str, str]:
    return ("customer_facts", customer_id)


async def list_facts(store: BaseStore, customer_id: str) -> list[tuple[str, str]]:
    """Return (key, fact), oldest first."""
    items = await store.asearch(folder(customer_id), limit=MAX_FACTS)
    return [(i.key, i.value["fact"]) for i in sorted(items, key=lambda i: i.created_at)]


async def save_fact(store: BaseStore, customer_id: str, fact: str) -> str:
    fact = " ".join(fact.split())
    if not fact or len(fact) > 200:
        return "Not saved: a fact must be 1 to 200 characters."
    if mask(fact) != fact or "[" in fact:
        return "Not saved: personal data such as card numbers, PINs or contact details isn't kept."
    if len(await list_facts(store, customer_id)) >= MAX_FACTS:
        return "Not saved: memory is full. The customer can remove facts with /forget."
    # The key comes from the text, so saving the same fact twice keeps one copy
    key = hashlib.sha256(fact.lower().encode()).hexdigest()[:12]
    await store.aput(folder(customer_id), key, {"fact": fact})
    return f"Saved: {fact}"


def memory_tool(store: BaseStore, customer_id: str):
    @tool
    async def remember(fact: str) -> str:
        """Save one lasting fact about the customer for future chats, such as a contact
        preference or a planned trip. Not for passing questions or personal numbers."""
        return await save_fact(store, customer_id, fact)
    return remember
