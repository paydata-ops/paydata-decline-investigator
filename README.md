# Paydata's Decline Investigator

Find out why card payments are failing, using your own transaction data.

Give Claude an export of your payments and ask "why did our approval rate drop?". You get back what broke, where, since when, what it's worth, the likely cause and who should act on it. Built from a payments analyst's working rules.

## What it does

| Skill | Ask something like | You get |
|---|---|---|
| **investigate-declines** | "Where are we losing approvals?" with a CSV attached | Problems found by country, brand, acquirer, merchant and issuer, with dates, size, likely cause and next check. Also a check of your reattempts against Visa and Mastercard rules |
| **explain-decline** | "What does code 59 mean on Visa, and can we retry it?" | The meaning in practice, who declined it, the Visa category or Mastercard advice, whether a retry is allowed and the next step |

## Two editions

| | Full version (this page) | Directory edition |
|---|---|---|
| **Calculations** | Ready-made and tested | Written by Claude each time, and checked against a sample with known answers |
| **Contains programs** | Yes, three Python files | No, only instructions and reference text |
| **Reviewed by Anthropic** | No | Not listed yet |
| **Where** | Install from GitHub, below | [directory-edition](directory-edition) folder |

Install one of them, not both: they answer the same questions.

## Install the full version

**In Claude (web or desktop):** open **Customize**, then **Plugins**, **Add**, **Add marketplace**. Paste `https://github.com/paydata-ops/paydata-decline-investigator`, then add the plugin from the list.

**In Claude Code:** `/plugin install paydata-decline-investigator-full --marketplace paydata-ops/paydata-decline-investigator`

It contains programs that run on your data, so read the source first if you like. They're described under "What it runs, and privacy".

## Sample result

![Sample result on made-up data: four problems with their dates, decline rates, value and likely causes, a chart of one spike, and a summary of reattempts](assets/sample-result.png)

This picture shows real output from the plugin on its made-up sample data. Claude's written answer will look different.

## What it checks

- **Codes:** 57 Visa and 47 Mastercard response codes, and 25 Mastercard merchant advice codes. Each has a plain-language meaning and a note on what it means in practice.
- **The follow-up checks, done for you:** each code has its own list, such as CVV, address, expiry, 3DS, PIN, amount, many tries on one card, earlier approvals and reversals, and whether a merchant, BIN or channel stands out. Anything the file can't answer is listed at the end.
- **What's behind code 05:** it uses the original response code when there is one, rules out the checkable causes, and shows what's left.
- **Visa categories 1 to 4**, from Visa's rulebook of 24 October 2026.
- **Reattempts:** what retries recover and where they stop paying off. Also retries after a Visa category 1 decline, over 20 in 30 days on Visa, over 10 in 24 hours or 35 in 30 days on Mastercard, after advice codes 03 and 21, too early for advice codes 24 to 30, and without 3DS when the issuer asked for it.
- **Real problems, not retry noise:** decline rates are measured on first attempts when your file allows it.

## Try it

Ask: **"Try the decline investigator on sample data."** It creates about 60,000 made-up payment attempts with planted decline and reattempt problems, then looks for them.

## Your data

Use a CSV with one row per payment attempt, approved **and** declined. It needs a date and a status or response code. Amount, card brand, country, acquirer, merchant and issuer make the answer better. Thirty to ninety days works best.

Wide exports are fine. It finds the useful columns, and points out duplicates, empty columns and columns that disagree.

For stronger checks, include the **original response code**, CVV, address, 3DS and PIN results, expiry date, entry mode, transaction type and merchant country. A masked number such as 123456***7890 gives it the BIN.

To check reattempts, add a **card token or hash**, the **time of day**, and the **Mastercard merchant advice code**. If something is missing, the plugin tells you what it couldn't check.

**Don't include full card numbers.** The script looks for them and stops if it finds any. Masked numbers are fine.

## What it runs, and privacy

- Three readable Python scripts, with nothing to install. `decline_scan.py`, with its helper `code_checks.py`, reads your file and the plugin's own code list, and prints statistics. `make_sample.py` writes the sample file, only when you want one.
- The scripts make no network calls, and the plugin has no server and collects nothing.
- Claude itself reads the file or results you share, under your Claude plan's own data terms.
- For a code that isn't in its reference, Claude may look it up in a provider's public documentation.

## How reliable is it?

Tested on 40 synthetic datasets, 20 with planted problems and 20 without:

- A sharp failure on one route (declines up from about 13% to 45%) was found and marked solid in 20 of 20.
- A merchant's 3DS failures were marked solid in 19 of 20.
- A merchant's wrong CVV results, hidden behind code 05, were found in 20 of 20.
- A mild rise (about 13% to 24%) was marked solid in 14 of 20.
- Reattempt problems were traced to the right merchants in 20 of 20, with no rule flagged on clean files.
- The checks found the planted cause behind codes 05, 21 and 84 and advice code 22 in 20 of 20.
- On clean files, 1 false alarm was marked solid, and the checks blamed something wrongly in 3 of 360 code groups. Weaker signals are labelled "lead", and a clean file typically shows one or two.

It hasn't been tested on real production data. Real data is messier, so treat findings as a starting point to check.

## Limits

- It needs at least 10 days of data, and finds changes over time. A segment that has always been poor won't be flagged as a change.
- It reports the value of extra declined attempts, which isn't the same as lost sales.
- Visa categories come from Visa's own rulebook. Mastercard's full rules aren't public, so those limits come from PayPal, Wells Fargo and TabaPay. All were checked on 15 December 2026. Confirm them with your acquirer.
- Network rules for Amex, Discover and others aren't included.
- The address check (AVS) is compared for cards issued in the US and Canada. UK cards are a last check and a weak hint, except on account-to-account payments, because UK issuers answer the check but rarely decide on it. Other countries are ignored.
- "Most likely funds or fraud" for leftover 05 declines is a conclusion by elimination, not proof.
- It suggests and never changes routing or settings.

## Support and license

Report problems at https://github.com/paydata-ops. MIT license. Independent project, not affiliated with any card network or payment provider.
