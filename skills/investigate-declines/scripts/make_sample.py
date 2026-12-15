#!/usr/bin/env python3
"""Write a synthetic payments CSV with known problems planted, to try the plugin on.

  make_sample.py OUTPUT.csv           60 days, about 63,000 made-up attempts, with planted problems
  make_sample.py OUTPUT.csv --clean   the same kind of data, with no planted problems

Planted decline problems: Germany + Visa + ACQ_B technical errors (last 7 days), France + M003
3DS failures (last 21 days), Brazil + Mastercard insufficient funds (a 15-day episode that ended).
Planted behind code 05: the provider shows 05 for rarer codes (the original code is in its own
column), M004 has wrong CVV results in the last 10 days, and some stored cards have expired.
Planted rare codes: M009 reuses authorizations that are too old (Mastercard 84), M002 asks for
instalments it isn't enabled for (advice code 22), and Visa 21 follows some reversals.
Planted reattempt problems: M007 retries cards that should never be retried, and M008 has a loop
that retries the same Mastercard payment every hour (Italy, 5 to 7 November).
All card tokens are random text. No real data is used.
"""
import csv
import random
import sys
from datetime import datetime, timedelta

if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
    sys.exit(__doc__)
plant = "--clean" not in sys.argv
seed = next((int(x.split("=")[1]) for x in sys.argv if x.startswith("--seed=")), 42)
random.seed(seed)
END = datetime(2026, 11, 18)
STOP = END + timedelta(days=1)
NORMAL = {"05": 35, "51": 30, "14": 5, "54": 6, "57": 6, "59": 5, "61": 5, "91": 4, "96": 4}
NEVER = {"04", "07", "12", "14", "15", "41", "43", "46", "57", "R0", "R1", "R3"}
MERCHANTS = [f"M{i:03}" for i in range(1, 11)]
# chance that another try works, by the code of the first decline
RECOVERY = {"51": 0.25, "61": 0.2, "05": 0.12, "91": 0.75, "96": 0.75, "54": 0.1, "59": 0.05, "3DS_FAIL": 0.35}


def pick(weights):
    return random.choices(list(weights), list(weights.values()))[0]


def mastercard(code):
    """Online Mastercard declines often carry 79, 82 or 83 and an advice code."""
    if code in ("14", "54"):
        return "79", pick({"01": 50, "03": 50})
    if code == "57":
        return "82", pick({"01": 20, "03": 80})
    if code == "59":
        return "83", pick({"01": 60, "03": 40})
    if code == "51":
        return code, pick({"24": 5, "25": 15, "26": 15, "27": 15, "28": 10, "29": 5, "30": 5, "02": 30})
    if code == "05":
        return code, pick({"": 50, "02": 30, "03": 15, "21": 5})
    return code, "02" if code == "61" else ""


rows = []
HOME = {"M001": "GB", "M002": "DE", "M003": "FR", "M004": "US", "M005": "GB", "M006": "DE", "M007": "US", "M008": "IT",
        "M009": "US", "M010": "GB"}
BUNDLED = {"57", "59", "61", "62", "14"}      # codes the provider shows as a plain 05
last_order = 0


def details(brand, merchant, **fixed):
    """The extra fields that come with a payment."""
    global last_order
    last_order += 1
    months = random.randint(1, 48)
    bin6 = {"Visa": "4", "Mastercard": "5", "Amex": "3", "Discover": "6"}[brand] + f"{random.randint(0, 60):05}"
    d = {"order": f"ORD{last_order:07}", "mask": f"{bin6}******{random.randint(0, 9999):04}",
         "cvv": pick({"M": 88, "P": 10, "N": 2}), "avs": "U",
         "exp": f"{2026 + (10 + months) // 12}-{(10 + months) % 12 + 1:02}", "entry": pick({"Ecommerce": 85, "Contactless": 15}),
         "type": "Authorization", "funding": pick({"Debit": 55, "Credit": 38, "Prepaid": 7}), "inst": "1", "home": HOME[merchant]}
    d.update(fixed)
    return d


def add(when, pay, code, mac, tds, d):
    if when < STOP:
        shown = "05" if code in BUNDLED else code
        rows.append([when, d["order"], d["type"], pay[0], d["mask"], d["exp"], d["funding"], *pay[1:5], d["home"], d["entry"],
                     pay[5], "USD", tds, d["cvv"], d["avs"], d["inst"], shown, code, mac,
                     "Approved" if code == "00" else "Declined"])


for left in range(59, -1, -1):
    for _ in range(random.randint(900, 1100)):
        brand = pick({"Visa": 55, "Mastercard": 35, "Amex": 7, "Discover": 3})
        country = pick({"US": 30, "GB": 15, "DE": 15, "FR": 10, "BR": 10, "IT": 8, "ES": 7, "JP": 5})
        merchant = random.choice(MERCHANTS)
        route = pick({"ACQ_A": 50, "ACQ_B": 35, "ACQ_C": 15})
        europe = country in ("GB", "DE", "FR", "IT", "ES")
        tds = pick({"Frictionless": 70, "Challenge Passed": 25, "Challenge Failed": 5} if europe
                   else {"N/A": 80, "Frictionless": 20})
        rate, mix = 0.13, NORMAL
        if plant:
            if (country, brand, route) == ("DE", "Visa", "ACQ_B") and left <= 6:
                rate, mix = 0.45, {"91": 55, "96": 30, "05": 15}
            if (country, merchant) == ("FR", "M003") and left <= 20:
                tds = pick({"Challenge Failed": 35, "Challenge Passed": 40, "Frictionless": 25})
            if (country, brand) == ("BR", "Mastercard") and 25 <= left <= 39:
                rate, mix = 0.24, {"51": 60, "05": 30, "61": 10}
        code = raw = "3DS_FAIL" if tds == "Challenge Failed" else pick(mix) if random.random() < rate else "00"
        mac = ""
        if brand == "Mastercard" and code not in ("00", "3DS_FAIL"):
            code, mac = mastercard(code)
        when = END - timedelta(days=left) + timedelta(seconds=random.randrange(86400))
        pay = [f"tok_{random.getrandbits(48):012x}", brand, country, merchant, route, round(random.lognormvariate(3.8, 0.9), 2)]
        d = details(brand, merchant)
        if country == "US":                 # the address check only means something for some countries
            d["avs"] = pick({"Y": 72, "Z": 10, "A": 4, "U": 8, "N": 6})
        if plant and merchant == "M004" and left <= 9 and code == "00" and random.random() < 0.12:
            code, d["cvv"] = "05", "N"
        if plant and code == "05" and random.random() < 0.06:
            d["exp"] = f"2026-{random.randint(5, 8):02}"
        add(when, pay, code, mac, tds, d)
        if code == "00":
            continue
        hopeless = raw in NEVER or mac in ("03", "21")
        tries = pick({0: 70, 1: 20, 2: 7, 3: 3}) if not hopeless else 0
        if plant and merchant == "M007" and hopeless:
            tries = 4
        for _ in range(tries):
            when += timedelta(hours=24 * 3 + random.uniform(0, 20)) if mac not in ("28", "29", "30", "27") else timedelta(days=11)
            ok = not hopeless and random.random() < RECOVERY.get(raw, 0.1)
            add(when, pay, "00" if ok else code, "" if ok else mac, "Challenge Passed" if ok and tds == "Challenge Failed" else tds, d)
            if ok:
                break
if plant:
    for day in (5, 6, 7):
        for _ in range(4):
            pay = [f"tok_{random.getrandbits(48):012x}", "Mastercard", "IT", "M008", "ACQ_A", round(random.uniform(20, 90), 2)]
            d = details("Mastercard", "M008")
            for hour in range(18):
                add(datetime(2026, 11, day, hour, random.randrange(60)), pay, "51", "25", "Frictionless", d)

    def rare(brand, merchant):
        when = END - timedelta(days=random.randint(0, 40)) + timedelta(seconds=random.randrange(86400))
        pay = [f"tok_{random.getrandbits(48):012x}", brand, random.choice(["US", "GB", "DE"]), merchant, "ACQ_A", round(random.uniform(20, 150), 2)]
        return when, pay, details(brand, merchant)
    for _ in range(35):                     # an old approval used again after it expired
        when, pay, d = rare("Mastercard", "M009")
        add(when - timedelta(days=random.uniform(9, 16)), pay, "00", "", "Frictionless", d)
        add(when, pay, "84", "", "Frictionless", d)
    for _ in range(45):                     # instalments the merchant isn't enabled for
        when, pay, d = rare("Mastercard", "M002")
        add(when, pay, "05", "22", "Frictionless", {**d, "inst": "6"})
    for _ in range(30):                     # a reversal, then a new message that does nothing
        when, pay, d = rare("Visa", random.choice(MERCHANTS))
        add(when - timedelta(hours=3), pay, "00", "", "Frictionless", d)
        add(when - timedelta(hours=1), pay, "00", "", "Frictionless", {**d, "type": "Reversal"})
        add(when, pay, "21", "", "Frictionless", d)

rows.sort(key=lambda r: r[0])
with open(sys.argv[1], "w", newline="") as f:
    out = csv.writer(f)
    out.writerow(["txn_id", "txn_time", "order_id", "transaction_type", "card_token", "masked_card", "expiry_date", "card_funding",
                  "card_brand", "issuer_country", "merchant_id", "acquirer_route", "merchant_country", "entry_mode", "amount", "currency",
                  "three_ds_status", "cvv_result", "avs_result", "installments", "response_code", "original_response_code",
                  "merchant_advice_code", "status"])
    for i, r in enumerate(rows, 1):
        out.writerow([i, r[0].strftime("%Y-%m-%d %H:%M:%S"), *r[1:]])
print(f"Wrote {len(rows):,} made-up attempts to {sys.argv[1]}" +
      (" with planted problems." if plant else ", with no planted problems."))
