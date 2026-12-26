---
name: dispute-charge
description: The customer made a payment but wants the money back, e.g. wrong amount, charged twice, or goods never arrived.
---
# Help with a dispute

1. Find the payment with `list_payments` (use limit 20). If more than one matches, ask which one.
2. Call `search_policy` for the dispute time limit and what to send.
3. Answer in this order:
   - The payment you found: merchant, amount and date.
   - The time limit. It counts from the statement date, which you can't see, so ask them to check it.
   - What they need to send.
   - How long it usually takes.
4. Say clearly that you can't file the dispute for them in this chat.

If they say they never made the payment, this isn't a dispute. Load `lost-card` instead.
This skill may use a short list, so it can be longer than three sentences.
