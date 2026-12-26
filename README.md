# Card Agent

An AI agent for a made-up bank called Harbour Bank. It checks card payments for fraud, explains to customers why a payment was stopped, and helps them sort it out.

The AI never moves money. It can look things up, explain them and suggest a next step. A person confirms, and normal code does the rest.

Everything here is fake: the bank, the customers, the cards, the payments and the policies.

## What it does

Say you try to buy something for $480 at a shop you've never used. The payment gets held. You open the chat and ask why.

```
You: Why was my GadgetWorld payment held?

Agent: It was held because the amount is much larger than usual and it's a shop
you haven't used before. If you confirm it, we release it. If you don't reply
within 30 minutes, we decline it. If it wasn't you, we block the card and send
a replacement. Did you make this payment?

You: Yes, that was me

  >> Confirm that YOU made this payment?
    SGD 480.00 at GadgetWorld, card ending 4417
     Type yes to go ahead, anything else to cancel: yes

Agent: Your GadgetWorld payment has been released.
```

If the payment looks really risky, like Singapore and then Lagos 30 minutes later, your "yes" isn't enough. It goes to a fraud analyst, who makes the final call.

## How it fits together

```mermaid
flowchart TD
    P[Card payments] --> K[(Kafka)]
    D[Policy files] --> K
    K --> F[Fraud checker<br/>plain Python rules]
    K --> I[Policy indexer]
    F --> B[(Bank database)]
    I --> C[(Chroma<br/>vector database)]

    U[Customer] <--> A[Agent<br/>LangGraph + Claude]
    A --> M[MCP bank server<br/>read-only tools]
    M --> B
    A --> C
    A --> S[Skills]
    A <--> L[(Chat history and<br/>long-term memory)]

    A -->|suggests| H{Customer confirms<br/>on screen}
    H -->|lower risk| B
    H -->|high risk| X[Fraud analyst decides]
    X --> B
```

## What's inside

| Part | File | What it's for |
|---|---|---|
| Agent loop | `agent.py` | Claude picks a tool, the code runs it, and it repeats until done |
| RAG | `rag.py` | Finds the right part of the bank's policies |
| Live updates | `publish_policy.py`, `policy_indexer.py` | Change a policy and the agent knows it seconds later |
| Fraud rules | `rules.py`, `fraud_checker.py` | Scores every payment. No AI here |
| MCP server | `bank_server.py` | Bank tools in their own program |
| Skills | `skills/` | Step-by-step playbooks in plain English, loaded only when needed |
| Short-term memory | `chats.db` | Remembers one chat, even after a restart |
| Long-term memory | `memory.py` | Remembers a few facts about a customer across chats |
| Context window | `context.py` | Decides what gets sent to Claude, and keeps it small |
| Privacy | `privacy.py` | Hides card numbers, IDs, emails, phones and PINs |
| Human approval | `agent.py`, `analyst.py` | The agent stops and waits for a person |
| Audit log | `bank.py` | Who decided what, and when |

## Rules I stuck to

- **The AI suggests and people decide.** Claude never sees the final "yes". Code reads it.
- **No reply means no payment.** After 30 minutes, a held payment is declined.
- **The customer comes from the login, not from the AI.** You can't talk the agent into showing you someone else's card.
- **Customers don't see the fraud score.** They get the reason in plain words. Showing the limits would only help fraudsters.
- **Full card numbers aren't kept anywhere.** The agent works with the last 4 digits.

## Results

| Check | Result |
|---|---|
| Automated tests | 64 passing |
| Finding the right policy section | 14 out of 14 questions, looking at the top 5 results |
| Fake personal details reaching the AI or the saved chats | 0 out of 50 |

The policy check is a small one: 20 questions, 6 of which have no answer in the policies. I also picked "top 5" using those same questions, so expect a lower score on new ones.

`eval_agent.py` asks Claude the same questions with and without skills, so you can see whether the skills help.

## Things that went wrong

These taught me more than the parts that worked.

**The agent kept giving the old policy.** A separate program updated the search index, but the running agent never noticed. Both were opening the same database files. Running Chroma as a small server fixed it.

**Saving a memory broke the chat.** I added the new fact to the prompt halfway through a turn. Claude's thinking is tied to the exact prompt it was written for, so the API refused it. Now the prompt stays the same for the whole turn.

**One decision ran twice.** With two approvals waiting, answering the second one ran the first one again. LangGraph restarts a step from the top after a pause. Now each tool call gets its own step. If you've worked with Kafka, you'll know the feeling.

**A distance cutoff looked like a good idea, and wasn't.** I wanted to drop weak search results. Then I measured it. A question we couldn't answer scored closer than one we could, so any useful cutoff would have thrown away good answers.

**The agent tried to block my card on a guess.** I had two payments waiting and said "only the latest one". It assumed the other one was fraud and suggested blocking the card. The approval screen caught it, I said no, and nothing changed. That's why the screen is there.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/), Docker, [Ollama](https://ollama.com) and an Anthropic API key. I built it on Windows.

**1. Set up**

```powershell
uv sync
copy .env.example .env
ollama pull nomic-embed-text
docker compose up -d
```

Put your API key in `.env`.

**2. Create the Kafka topics**

```powershell
docker exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --create --topic policy.updates --partitions 1 --config cleanup.policy=compact
docker exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --create --topic policy.updates.dlq --partitions 1
docker exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --create --topic card.transactions --partitions 3
docker exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --create --topic card.transactions.dlq --partitions 1
```

**3. Start each of these in its own terminal**

```powershell
uv run chroma run --path policy_index --port 8001
uv run policy_indexer.py
uv run fraud_checker.py
uv run agent.py
```

**4. Load the policies and make some payments**

```powershell
uv run publish_policy.py
uv run make_payment.py normal
uv run make_payment.py unusual
uv run make_payment.py fraud
```

**5. Talk to the agent.** Try "Why was my GadgetWorld payment held?" You can also type `/memory`, `/forget 1` or `/context`.

**6. Be the fraud analyst**

```powershell
uv run analyst.py
uv run analyst.py --audit
```

**Run the tests** (these don't use any API credit)

```powershell
uv run pytest -q
```

## What it doesn't do

- **It's a demo, not something a bank could switch on.** The fraud scores and limits are numbers I made up.
- **There's no real login.** The customer is fixed in the code.
- **Masking misses names and home addresses.** It only finds things with a pattern, like card numbers. A real bank would need more than this.
- **Kafka has no security turned on,** because it only runs on my laptop.
- **It's a terminal app** for now.

## What's next

- A simple web chat page
- One command to start everything
- A small machine learning model next to the fraud rules

Built with Python, LangGraph, LangChain, MCP, Claude, Kafka, Chroma and Ollama. I paired with Claude on the code.