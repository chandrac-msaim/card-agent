---
name: held-payment
description: A payment was held, stopped, declined or blocked, or the customer asks why it didn't go through.
---
# Explain a held or blocked payment

1. Find the payment with `list_payments` or `get_payment`.
2. Call `search_policy` for what happens to a held payment. Take every rule and time limit from there.
3. Answer in this order:
   - Which payment: merchant, amount and card ending.
   - Why it was stopped, using only the reasons from the tool.
   - What happens in **each** case: they confirm it, they don't reply, it wasn't them.
4. End by asking whether they made the payment.
5. Once they clearly answer, call `answer_payment_check`: `mine`, `not_mine` or `cancel`.
   The app then asks them to confirm on screen. Afterwards, tell them exactly what happened.

If more than one payment is waiting, treat each one separately. "Only the latest one" tells you
about that payment, not the others. Pass on what you know, then ask about the rest: did they not
make it (we block the card), or do they just want it cancelled (the card keeps working)?
If they leave a held payment unanswered, say that it will be declined by itself.

If the status is `blocked`, also say that our fraud team must check it, even if they confirm it.

Don't mention scores or limits. If they ask how to avoid the checks, say you can't share that.
This skill may use a short list, so it can be longer than three sentences.
