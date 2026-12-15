# Calculation method

Follow these definitions exactly. They are what make two runs on the same file give the same answer.

## 1. Read the file

- **Response code:** use the original network code when there is one, not the simplified code. Keep codes as text, and restore a lost leading zero (5 becomes 05).
- **Approved:** from the status column. Without one, only code 00 is approved. Ask before counting 08, 10, 11, 85 or 87 as declines, because they usually mean approved or partly approved.
- **Leave out** rows that aren't payment attempts: refunds, reversals, voids, captures, chargebacks, settlements. Leave out rows whose status is neither approved nor declined. Report how many of each.
- **Amounts:** use one currency. If there are several, use a converted column, or leave money out and say so.
- **Dates:** if day and month could be swapped, ask.
- **Several columns for one role:** compare them. If they disagree, ask which to use.

## 2. Link reattempts

- A **payment** is the same card, merchant and amount (and currency).
- Go through attempts in time order. An attempt is a **reattempt** when the previous attempt on the same payment was declined and no more than 30 days earlier. After an approval, the next attempt starts a new payment.
- Everything else is a **first attempt**. An unbroken run of one first attempt and its reattempts is a **chain**.
- No unique card value: use the order ID, and say that network limits can't be checked. Neither one: use all attempts, and say that retries may inflate the rates. Never link on the last four digits alone. A masked number may be used with a warning, because cards can share one.

**Measure decline rates on first attempts only**, unless they can't be identified.

## 3. Find the problems

**Segments to compare:** all payments; each value of country, brand, acquirer, merchant, issuer or BIN, channel and transaction type; and these pairs: country and brand, country and acquirer, country and merchant, country and channel, country and transaction type, brand and acquirer, merchant and acquirer, merchant and brand, issuer and acquirer. Also country, brand and acquirer together.

**Windows:** for each segment, every run of 2 or more consecutive days with at least 40 payments.

**Baseline:** all the segment's days before the window, needing at least 7 days and 100 payments. If that isn't available, use the days after it and say so.

**Signal strength:**
- Window rate minus baseline rate, divided by the standard error of the difference between two proportions (using the pooled rate).
- Skip windows where the rate rose by less than 3 percentage points.
- Then divide by a noise factor for the segment, so naturally jumpy segments need a stronger signal. For each day where the expected number of declines (payments times the segment's overall rate) is 2 or more, take the squared gap between actual and expected declines, divided by payments times rate times (1 minus rate). Take the median of those values (the upper one if there are two in the middle) and divide it by 0.455. If there are fewer than 10 such days, or the result is below 1, use 1. The noise factor is the square root.
- For segments that include an issuer or BIN, subtract 1 from the strength. There are many of them, so chance finds more.

**Choose:** take the strongest window of all. If two tie, take the one with more dimensions. Record it, remove its payments, and search again. Stop when nothing reaches 4, or after 10 findings. Removing payments means that impacts can be added together.

**Confidence:**
- **Solid:** strength of 5 or more, or 4 or more when a single response code rose sharply. Sharply means that the code's own share of payments rose with a strength of 5 or more (no noise factor) and it accounts for at least 15 excess declines.
- **Lead:** everything else from 4 up. Chance alone produces one or two in most files.

## 4. Size each finding

- **Excess declines:** declines in the window, minus the baseline rate times the window's payments.
- **Value:** excess declines times the average declined amount in the window. Call it "value of extra declined attempts", not lost sales.
- **Codes that rose:** for each code, its share of all payments in the window against its share in the baseline.
- **Still going on?** Look at the last 3 days of the file. Add earlier days, up to 7, until there are 60 payments.
  - **Ongoing:** at least 3 points above the baseline, with a strength of 2 or more.
  - **Ended:** at least 60 payments, strength against the baseline below 1, and clearly below the window's own rate (strength of minus 1.65 or lower).
  - **Unclear:** anything else.
- Say the volume is low when a segment has under 30 payments a day.

## 5. Reattempt results

- **First-attempt approval:** approved first attempts out of all first attempts.
- **Final approval:** chains that end approved, out of all chains.
- **Recovered:** chains that started declined, were tried again and ended approved, out of those tried again. Also give it by first code and by try number. Late tries describe the hardest payments, so 0% there isn't proof that nobody should retry that often.

## 6. Network rules

Count only declines with a two-character network code. 3DS failures and fraud-tool codes never reached the network. A "payment" is as in section 2.

| Network | Count a reattempt when | Level |
|---|---|---|
| Visa | an earlier decline in its chain was category 1 | breaks a rule |
| Visa | it is more than the 20th reattempt on the payment within 30 days | breaks a rule |
| Visa | it is the 16th to 20th | warning: some acquirers still enforce the older limit of 15 |
| Mastercard | an earlier decline on the payment in the last 30 days had advice code 03 or 21 | breaks a rule |
| Mastercard | an earlier decline in its chain was 04, 14, 15, 41, 43 or 54 | breaks a rule, unless the customer gave a new expiry date |
| Mastercard | the payment already had 10 declines in the 24 hours before it | breaks a rule |
| Mastercard | the payment already had 35 declines in the 30 days before it | breaks a rule |
| Mastercard | it came sooner than the previous decline's advice code 24 to 30 allows | warning |
| Mastercard | it came within 72 hours of advice code 02 | advice only |
| Both | the previous decline was Visa 1A or Mastercard 65, and it had no 3DS | wasted |

The 24-hour rule needs the time of day. One reattempt can break several rules, so don't add the counts.

## 7. Follow-up checks for a code

Compare the declines with approved payments on the same network, in the same segment and dates. Something is a **likely factor** only when all of these hold:
- at least 5 declines have it
- its share among declines is at least 1.3 times its share among approvals
- the chance of seeing that many by luck is under 1 in 5,000. Use the approved share as the expected rate (add 1 to both the count and the total, so it's never zero), with a Poisson distribution for small numbers
- when comparing many values, such as merchants or BINs, multiply that chance by the number of values and require under 1 in 1,000

**What to check for each code** is listed in the code library. The less obvious ones:
- **Address check (AVS):** only for cards issued in the US and Canada, and UK account-to-account payments. For other UK cards it's a last, weak hint. Ignore it elsewhere.
- **21, 94 and advice code 44:** look for an approval or reversal on the same payment within a day before suggesting a retry.
- **84:** how old is the earlier approval, and did a capture or reversal come first?
- **N5:** how long since the first try, and how many tries?

**Code 05 breakdown:** put each decline in the first group that fits, using only groups that are likely factors: CVV failed, card expired, 3DS failed, PIN failed, address mismatch, CVV not checked, no 3DS. Then a more specific decline on the same card in the last 7 days. What is left is most likely lack of funds or suspected fraud. That is a conclusion by elimination, and weaker when checks are missing.
