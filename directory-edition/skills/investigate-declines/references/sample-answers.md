# Correct answers for the sample file

`sample-payments.txt` beside this file holds made-up, comma-separated payment attempts with problems planted on purpose. These are the right answers when the method is followed.

## Totals

| What | Answer |
|---|---|
| Period | 10 October to 18 November 2026, 40 days |
| Attempts / declined attempts | 2,860 / 583 |
| Reattempts | 166 |
| First attempts / declined first attempts | 2,694 / 448 |
| First-attempt approval | 83.4% |
| Final approval | 84.5% |
| Tried again / recovered | 95 / 31 |
| Hidden behind simplified 05 | 57 (28 declines), 14 (25), 59 (9) |

## Findings

| | Merchant M3 | Germany, Visa, acquirer B |
|---|---|---|
| Window | 10 to 18 November | 12 to 18 November |
| Payments / declines | 127 / 50 | 41 / 27 |
| Rate against baseline | 39.4% against 12.4% | 65.9% against 16.7% |
| Excess declines | 34.3 | 20.2 |
| Value | $1,856 | $899 |
| Strength | 6.1 | 6.5 |
| Codes that rose | 05 | 91 and 96 |
| Status | Ongoing | Ongoing |
| Cause planted | Wrong CVV results behind code 05 | Connection faults on one route |

Germany has the stronger signal, so it is found first. M3's figures leave out the payments already counted under Germany.

**Code 05 at M3 in its window** (all of M3's first attempts): Visa 17 declines, 15 with a CVV mismatch. Mastercard 16 declines, 13 with a CVV mismatch.

## Network rules

| Rule | Reattempts | Merchant |
|---|---|---|
| Visa, after a category 1 decline | 19 | M2 |
| Mastercard, after advice code 03 or 21 | 11 | M2 |
| Mastercard, more than 10 declines in 24 hours | 15 | M4 |
| Mastercard, sooner than the advice code allows | 42 | M4 |
