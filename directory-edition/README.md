# Paydata's Decline Investigator

Find out why card payments are failing, using your own transaction data.

Give Claude an export of your payments and ask "why did our approval rate drop?". You get back what broke, where, since when, what it's worth, the likely cause and who should act on it. Built from a payments analyst's working rules.

## What it does

| Skill | Ask something like | You get |
|---|---|---|
| **investigate-declines** | "Where are we losing approvals?" with a CSV attached | Problems by country, brand, acquirer, merchant and issuer, with dates, size, likely cause and next step. Also a check of your reattempts against Visa and Mastercard rules |
| **explain-decline** | "What does code 59 mean on Visa, and can we retry it?" | The meaning in practice, who declined it, the Visa category or Mastercard advice, whether a retry is allowed and the next step |

## Sample result

On the made-up sample that comes with the plugin, it finds two problems that are still running:

| Where | Decline rate | Extra declined value | Likely cause |
|---|---|---|---|
| Merchant M3, since 10 Nov | 12% → 39% | $1,856 | Wrong CVV results, hidden behind code 05 |
| Germany, Visa, acquirer B, since 12 Nov | 17% → 66% | $899 | Codes 91 and 96: connection faults on one route |

It also flags retries at M2 after Visa "never approve" declines, and at M4 past Mastercard's limit of 10 in 24 hours.

## Try it

Ask: **"Try the decline investigator on sample data."**

## What's inside

- **Code library:** 57 Visa and 47 Mastercard response codes and 25 Mastercard merchant advice codes, each with a note on what it means in practice and what to check.
- **Visa categories 1 to 4**, from Visa's rulebook of 24 October 2026, and Mastercard's retry limits.
- **A written calculation method** for finding spikes, sizing them, leaving retries out of the rates and checking network rules.
- **A sample with known answers.** Claude is told to run its calculation on the sample first and compare, before using your data.

## Your data

Use a CSV with one row per payment attempt, approved **and** declined. It needs a date and a status or response code. Amount, card brand, issuing country, acquirer, merchant and BIN make the answer better. Wide exports are fine.

To check reattempts, add a **card token or hash**, the **time of day**, and the **Mastercard merchant advice code**. For stronger checks, include the original response code, and the CVV, address and 3DS results.

**Don't include full card numbers.** Masked numbers are fine.

## Privacy

The plugin is instructions and reference text. It contains no programs, connects to nothing and stores nothing. Claude reads the file you share and does the calculations in your session, under your Claude plan's own data terms. For a code that isn't in the library, Claude may look it up in a provider's public documentation.

[Privacy policy](https://github.com/paydata-ops/paydata-decline-investigator/blob/main/directory-edition/PRIVACY.md)

## How reliable is it?

- Claude writes the calculation fresh each time, so results can vary. The sample check is there to catch mistakes, and Claude should tell you whether it passed.
- A separate analysis written only from the method matched the sample's answers, and matched the full version on four larger synthetic files.
- It hasn't been tested on real production data. Treat findings as a starting point to check.
- "Most likely funds or fraud" for leftover 05 declines is a conclusion by elimination, not proof.
- Visa categories come from Visa's own rulebook. Mastercard's full rules aren't public, so its limits come from PayPal, Wells Fargo and TabaPay. All were checked on 15 December 2026. Confirm them with your acquirer.
- Rules for Amex, Discover and others aren't included.
- It needs code execution to analyse a file, and at least 9 days of data.

## Full version

A version with ready-made, tested calculations is at https://github.com/paydata-ops/paydata-decline-investigator. It includes programs, isn't reviewed by Anthropic, and is installed from GitHub.

## Support and license

Report problems on the GitHub page above. MIT license. Independent project, not affiliated with any card network or payment provider.
