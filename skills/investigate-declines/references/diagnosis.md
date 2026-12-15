# From pattern to likely cause

Two clues together point to a cause: **which codes rose**, and **how wide the problem is**. Neither is enough alone. These are working heuristics, so check each against the user's data.

## Which codes rose

| What rose | Likely cause | Who usually owns it | Next check |
|---|---|---|---|
| 91, 96, timeouts | Issuer, network or acquirer connection fault | Acquirer or processor if limited to one route; the issuer if limited to one bank | Same cards on another route in the same window. Ask the acquirer for incident times |
| 3DS failures | Authentication setup, the bank's challenge page, or a change in who gets challenged | Merchant and 3DS provider if one merchant; the issuer if one bank | Challenge rate and challenge success rate before and after. Recent checkout or 3DS changes |
| 1A on Visa, or 65 on Mastercard online in Europe | Issuer wants customer authentication (a soft decline) | Merchant or PSP | Is the payment sent again with 3DS? Are exemptions being requested too widely? |
| 51, 61, 65 | Funds or card limits | Cardholder. Not a technical fault | Higher amounts, payday timing, retries that are too frequent |
| 14, 54, 15, N7 | Wrong or outdated card details | Merchant | Stored cards not updated, a checkout form change, card testing |
| 14 or N7 on many small amounts | Card testing attack | Merchant fraud team | Attempts per minute, per IP address or per BIN |
| 59, 63, or 83 on Visa | Issuer, or Visa itself for 83, suspects fraud | Merchant with acquirer | Fraud rate, and data sent to the issuer (address, CVV, 3DS) |
| 5C | An issuer rule that blocks a whole card range | The issuer | Split by BIN. One BIN failing on every route confirms it |
| 9G | Cardholders blocking payments in their bank's app | Cardholder | Tell customers to switch the control off |
| 79 on Mastercard | Out-of-date card details | Merchant | Split by advice code: 01 means get new details, 03 means stop |
| 82 on Mastercard | The issuer's policy blocks this type of payment | Issuer, or merchant setup | Split by advice code, merchant category and country |
| 83 on Mastercard | Fraud or security | Merchant with acquirer | Split by advice code: 01 is worth sending again with 3DS, 03 isn't |
| 57, 62, 58 | This type of payment isn't allowed on the card or terminal | Acquirer or merchant setup | Merchant category code, country, recurring flags, card product |
| 03, 12, 13, 30 | Merchant set up wrongly or a malformed message | Acquirer or PSP | Recent release, new merchant ID, amount or currency formatting |
| 04, 07, 41, 43, 46, R0, R1, R3 | Card blocked or closed, or the customer cancelled | Merchant | Stop retrying these |
| 05 alone | Not specific, and it may hide other codes | Depends on the breakdown | Run `checks --code 05`. Original code first, then CVV, expiry, address, 3DS, PIN and retries. What is left is most likely funds or suspected fraud: split it by BIN. One bank: raise it through the acquirer |
| 21 | An unfinished reversal, a timeout or a reference that didn't match | Merchant and processor | Was the original payment approved or reversed? |
| 84 on Mastercard | Messages sent out of order, or an expired authorization | Merchant or PSP | Age of the earlier approval, and any capture or reversal before it |
| 76, 77 on Mastercard | Wrong destination or source account | Merchant or PSP | Account details and field mapping. Mostly payouts and transfers |
| 81 on Mastercard | Debit not allowed as submitted | Acquirer or PSP | Debit routing, entry mode and 3DS |
| Blocked before reaching the issuer | The merchant's or PSP's own fraud rules | Merchant fraud team | Recent rule changes |

Code meanings differ by network: 65, 70, 78, 79, 82 and 83 mean different things on Visa and Mastercard. Check the brand first. The notes for each code are in `codes.json` beside this file.

## How wide it is

| Scope | Points to |
|---|---|
| One route, several brands and merchants | That acquirer or processor |
| One route and one brand | The acquirer's connection to that network |
| One issuer or BIN range, all routes | That bank |
| One country, all routes and brands | Local rule change, a large local issuer, or customer behaviour such as a holiday |
| One merchant, all countries | Merchant change: release, fraud rule, traffic mix, card testing |
| One merchant and one country | Merchant's local setup, often 3DS |
| Everything at once | Own platform or gateway, or a change in how the data was recorded |

## Mistakes to avoid

- **Mix shift.** A falling total can come from more traffic in a segment that always approved less, with nothing broken. If the total fell but no segment did, say it's the mix.
- **Retries.** Ten failed retries on one card look like ten problems. The scan leaves them out when it can identify them; check `measured_on`.
- **Partial last day.** The final day in an export is often incomplete.
- **3DS marked N/A.** This usually means 3DS wasn't used. It doesn't prove that 3DS was down.
- **Timing isn't proof.** A release on the same day is a lead to check, not a confirmed cause.
