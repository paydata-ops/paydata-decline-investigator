---
name: explain-decline
description: Explains a single card decline or response code in plain language - what it means, who declined it, whether it can be retried and what to do next. Use when the user asks "what does decline code 05 mean", "why was this payment declined", "can we retry a 51", asks about a Mastercard merchant advice code, or pastes one declined payment. For patterns across many payments, use investigate-declines instead.
---

# Explain a decline

1. Find the code, the card brand, and where the code came from. The same number can mean different things on Visa and Mastercard, and PSPs such as Stripe or Adyen use their own codes. If the brand is missing and changes the answer, ask, or answer for both.
2. Look it up in `references/codes.md`. Where code can run, this is quicker: `python3 ${CLAUDE_PLUGIN_ROOT}/skills/investigate-declines/scripts/decline_scan.py code 59 --brand visa`, adding `--mac 03` for a Mastercard advice code. If it isn't there, or it's a PSP's own code, search that provider's documentation. If it still can't be found, say so. Never guess a meaning. If the entry says there is no detailed note yet, give the short meaning and say that's all that's known.
3. Answer briefly:
   - **Meaning** in one plain sentence, then what it usually means in practice, from the note
   - **Visa category** (1 to 4), or the **Mastercard advice code**. If a Mastercard advice code wasn't given, ask for it: it decides whether to retry
   - **Who declined it:** the issuer, the network, the acquirer or PSP, 3DS, or the merchant's own fraud rules
   - **Retry?** yes, no, or only after fixing something, with the limit that applies. Ask how many times it has been tried already if that matters
   - **Next step** for the merchant. If the user has a transactions file, offer to run the checks for this code on it instead of listing things to look up
   - What to tell the customer, if asked. Never tell a customer that fraud is suspected; say that the bank declined and they should contact it or use another card.

## Deciding who declined it

- Code 59 came back from the issuer, so the payment had already passed the merchant's own fraud checks.
- Code 1A is the issuer asking for customer authentication. It is an issuer decision, not a 3DS failure.
- Codes 51 and 61 reflect the cardholder's funds or limits, even though the issuer sends them.
- Code 05 is the catch-all. Ask what the other fields say: is there an original response code, what were the CVV, address, 3DS and PIN results, has the card expired, was it retried? Use whatever was pasted before asking. If all of those are clean, the likely reasons are lack of funds or suspected fraud.
- An AVS result matters mainly for cards issued in the US and Canada, so ask for the issuing country first. UK issuers answer the check but rarely decline because of it, so treat it as the last explanation there, except on account-to-account payments.
- Codes 21 and 94, and advice code 44: first ask whether an earlier approval, reversal or pending payment exists. The customer may already have paid.

## Rules

- Network rules and fees change, and acquirers add their own. Give the date on the reference, and tell the user to confirm limits with their acquirer before changing retry settings.
- Say which facts come from the reference and which are judgement.
- Never ask for a full card number. If one is pasted, don't repeat it, and advise the user to remove it.
