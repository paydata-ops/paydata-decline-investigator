#!/usr/bin/env python3
"""Find and size card-payment decline problems in a CSV file.

Runs locally with the Python standard library only. Reads one CSV and the bundled
code list (references/codes.json), prints JSON.
It makes no network calls and writes no files.

  profile FILE                  what is in the file, and data-quality warnings
  scan FILE                     find windows where a segment declined more than before
  retries FILE                  reattempts: what they recover, and which break network rules
  checks FILE [--code 05]       run the follow-up checks for each decline code (CVV, 3DS, PIN, retries...)
  code 59 --brand visa          look up one code (add --mac 03 for a Mastercard advice code)
  compare FILE --where country=DE --where brand=Visa --from 2026-11-12 [--to ...] [--by merchant]

Column names are guessed; correct them with --map field=column_name.
Fields: date code approved amount currency brand country merchant route issuer
        channel type threeds order count card masked mac raw cvv avs pin expiry funding
        product eci mcountry
card = a unique value per card (token or hash). masked = 123456***7890. mac = Mastercard merchant
advice code. raw = the original network response code, when the provider shows a simplified one.
mcountry = the merchant's country.
"""
import argparse
import csv
import json
import math
import os
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta

from code_checks import Checker, iso2, threeds_state

ALIASES = {
    "date": "txn_time transaction_date_time transaction_datetime transaction_time auth_time txn_datetime date txn_date transaction_date created created_at created_utc timestamp datetime auth_date authorization_date",
    "code": "response_code code decline_code auth_response_code refusal_reason_code reason_code",
    "approved": "approved is_approved status result outcome auth_status transaction_status",
    "amount": "amount amount_usd amount_eur txn_amount transaction_amount value total_amount",
    "currency": "currency currency_code ccy",
    "brand": "card_brand brand scheme card_scheme network card_network card_type_brand payment_method",
    "country": "issuer_country card_country cardholder_country bin_country issuing_country country",
    "merchant": "merchant_id merchant mid merchant_name merchant_account card_acceptor_id caid",
    "route": "acquirer_route route acquirer acquirer_name processor gateway psp acquirer_id",
    "issuer": "issuer issuer_name issuing_bank bin card_bin iin",
    "channel": "channel entry_mode pos_entry_mode shopper_interaction",
    "type": "transaction_type txn_type payment_type initiator mit_cit recurring",
    "threeds": "three_ds 3ds threeds three_ds_status 3ds_status three_d_secure",
    "order": "order_id order merchant_reference order_reference invoice_id",
    "card": "card_token card_hash card_fingerprint card_id fingerprint token pan_hash pan_token par payment_account_reference hashed_pan unique_card unique_card_id card_unique_id card_unique_value unique_card_value card_key hashed_card",
    "masked": "masked_pan masked_card card_masked masked_card_number pan_masked truncated_pan card_mask",
    "raw": "original_response_code orig_response_code raw_response_code issuer_response_code network_response_code scheme_response_code network_decline_code iso_response_code original_code",
    "cvv": "cvv_result cvv2_result cvc_result cvv_response cvv cvv2 cvc cvc2",
    "avs": "avs_result avs_response avs avs_code",
    "pin": "pin_result pin_verification pin_status pin",
    "expiry": "expiry_date expiry expiration_date exp_date card_expiry card_expiry_date",
    "funding": "funding card_funding funding_type debit_credit card_type card_product",
    "product": "product_code installments instalments installment_plan program",
    "eci": "eci eci_indicator",
    "mcountry": "merchant_country mcc_country acceptor_country store_country",
    "mac": "merchant_advice_code mac advice_code mastercard_advice_code merchant_advice",
    "count": "txn_count transaction_count count transactions",
}
# fallback for headers that don't match a known name, confirmed by looking at the values
FUZZY = {
    "date": (r"(tra?n?sa?c?t?i?o?n?|txn|trx|auth\w*|creat\w*|payment|process\w*).*(date|time)|(date|time).*(transaction|txn|trx|auth)", r".*\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}.*|\d{8}"),
    "order": (r"(order|invoice).*(ref|id|no|num)|merchant_ref", r"\S{3,}"),
    "raw": (r"^(orig|original|raw|issuer|scheme|network|iso|bank|host)_.*(resp|response|reason|decline|refusal)", r"[0-9A-Z]{1,2}( ?[:-].*)?"),
    "mac": (r"(advice|(^|_)mac(_|$))", r"\d{1,2}( ?[:-].*)?"),
    "card": (r"(card|pan)_?.*(uniq|hash|token|finger|surrogate|key)|(uniq|hash|token|surrogate).*(card|pan)", r"\S{6,}"),
    "cvv": (r"(^|_)(cvv2?|cvc2?|cid|csc|security_code)(_|$)", r"\D.*|[01]"),
    "avs": (r"(^|_)(avs|address_(check|verif\w*))(_|$)", r".*"),
    "pin": (r"(^|_)pin(_|$)", r"\D.*|[01]"),
    "expiry": (r"(^|_)(exp|expiry|expiration)(_|$)", r"[\d/ -]{4,10}"),
    "threeds": (r"(3ds?|3d_secure|three_?ds?|threed)(_|$).*(status|result|outcome|auth)?", r"\D.*|[01]"),
    "eci": (r"(^|_)eci(_|$)", r"\d{1,2}"),
    "funding": (r"funding|debit_credit|credit_debit", r".*"),
    "product": (r"instal", r".*"),
}
MASK = r"\d{4,8}[^0-9A-Za-z]*[*xX#.\u2022]{2,}[^0-9A-Za-z]*\d{0,4}"
EXTRA = ["threeds", "raw", "cvv", "avs", "pin", "expiry", "funding", "product", "eci", "mcountry", "masked"]
NOT_A_PAYMENT = re.compile(r"refund|revers|\bvoid|chargeback|^capture$|^settle|^completion$", re.I)
DIMS = ["country", "brand", "route", "merchant", "issuer", "channel", "type"]
COMBOS = [(d,) for d in DIMS] + [
    ("country", "brand"), ("country", "route"), ("country", "merchant"), ("brand", "route"),
    ("merchant", "route"), ("merchant", "brand"), ("issuer", "route"), ("country", "type"),
    ("country", "channel"), ("country", "brand", "route")]
YES = {"1", "true", "yes", "y", "approved", "approve", "authorized", "authorised", "captured",
       "settled", "success", "successful", "succeeded", "paid", "accepted"}
NO = {"0", "false", "no", "n", "declined", "decline", "refused", "failed", "failure", "rejected",
      "denied", "blocked", "unsuccessful"}
APPROVED_CODES = {"0", "00", "000"}
MAYBE_APPROVED = {"08", "10", "11", "85", "87"}
CODES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "references", "codes.json"),
                       encoding="utf-8"))
ABOUT_EARLIER_STEPS = {("visa", c) for c in ("N5", "94", "21", "N8")} | {("mastercard", c) for c in ("84", "94")}
VISA_LIMIT, MC_DAY_LIMIT, MC_MONTH_LIMIT = 20, 10, 35


def stop(msg):
    print(json.dumps({"error": msg}, indent=1, ensure_ascii=False))
    sys.exit(1)


def luhn(s):
    total = 0
    for i, ch in enumerate(reversed(s)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def network(brand):
    b = brand.lower()
    if "visa" in b:
        return "visa"
    if "master" in b or "maestro" in b or b == "mc":
        return "mastercard"
    return None


def visa_category(code):
    """1-4 for a code that came from the network, None for a PSP, 3DS or fraud-tool code."""
    if code in CODES["visa"]:
        return CODES["visa"][code]["category"]
    return "4" if is_network_code(code) else None


def is_network_code(code):
    return bool(re.fullmatch(r"[0-9A-Z]{2}", code))


def clean_code(v):
    """'05 : Do not honor' -> '05', '5' -> '05'."""
    v = v.strip().upper()
    m = re.match(r"([0-9A-Z]{2}) ?[:-]|([0-9A-Z_]+) ?:", v)
    v = (m[1] or m[2]) if m else v
    return "0" + v if re.fullmatch(r"\d", v) and v != "0" else v


def describe(net, code, mac=None):
    """What we know about a code, ready to quote."""
    entry = CODES[net].get(code)
    out = {"network": net, "code": code}
    if entry:
        out.update({k: v for k, v in entry.items() if v is not None and k not in ("category", "never_retry_same_details", "checks")})
        if not entry["note"]:
            out["note_missing"] = "No detailed note for this code. Say so; don't guess."
    elif is_network_code(code):
        out["unknown"] = "Not in the code list. Check the acquirer's documentation; don't guess."
    else:
        out["unknown"] = "Not a network response code: set by the PSP, 3DS or a fraud tool. Check that provider's documentation."
        return out
    if net == "visa":
        c = visa_category(code)
        out["visa_category"] = (entry or {}).get("category_note", c)
        out["retry"] = (entry or {}).get("retry") or CODES["visa_categories"][c]["retry"]
    elif entry and entry["never_retry_same_details"]:
        out["retry"] = "Never with the same card number and expiry date"
    if net == "mastercard":
        if mac:
            m = CODES["mastercard_advice"].get(mac)
            out["advice_code"] = {"mac": mac, **({k: v for k, v in m.items() if v not in (None, 0)} if m else
                                                 {"unknown": "Not in the advice code list."})}
            if m and not m["note"]:
                out["advice_code"]["note_missing"] = "No detailed note. Say so; don't guess."
        else:
            out["advice_code"] = "Not given. With Mastercard it decides whether to retry, so ask for it."
    return out


def code_guide(rows, codes):
    """Explain each listed code once per network it appears on in these rows."""
    pairs = {(network(r.get("brand", "")), r["code"]) for r in rows if r["bad"] and r["code"] in codes}
    if not any("brand" in r for r in rows[:1]):
        pairs = {(n, c) for c in codes for n in ("visa", "mastercard") if c in CODES[n]}
    return [describe(n, c) for n, c in sorted((p for p in pairs if p[0]), key=lambda x: (x[1], x[0]))
            if is_network_code(c)]


def clock(v):
    """Seconds since midnight and UTC offset in seconds, or None when there is no time of day."""
    m = re.search(r"(?<!\d)(\d{1,2}):(\d\d)(?::(\d\d))?(?:\.\d+)?\s*([AaPp][Mm])?\s*(Z|[+-]\d\d:?\d\d)?\s*$", v)
    if not m:
        return None
    h = int(m[1])
    if m[4]:
        h = h % 12 + (12 if m[4].lower() == "pm" else 0)
    off = 0
    if m[5] and m[5] != "Z":
        d = m[5].replace(":", "")
        off = (int(d[1:3]) * 3600 + int(d[3:5]) * 60) * (-1 if d[0] == "-" else 1)
    return h * 3600 + int(m[2]) * 60 + int(m[3] or 0) - off


def check_card_numbers(header, rows):
    """Refuse files holding full card numbers. Values are never printed."""
    for i, col in enumerate(header):
        seen = hits = 0
        for r in rows[:2000]:
            v = re.sub(r"[ -]", "", r[i]) if i < len(r) else ""
            if not v:
                continue
            seen += 1
            hits += bool(re.fullmatch(r"[2-6]\d{12,18}", v)) and luhn(v)
        # about 1 in 10 random long IDs passes the check digit by chance
        if hits >= 3 and hits / seen > 0.3:
            stop(f"Column '{col}' appears to hold full card numbers. Stopped. Ask the user to remove "
                 "that column, or cut it to the first 6-8 digits (BIN), and share the file again.")


def parse_dates(values, fmt):
    if fmt:
        formats = [fmt]
    else:
        formats = ["ISO", "%d/%m/%Y", "%m/%d/%Y", "%d.%m.%Y", "%d-%m-%Y", "%m-%d-%Y"]

    def conv(v, f):
        v = v.strip()
        if f == "ISO":
            if re.match(r"\d{4}-\d\d-\d\d", v):
                return date.fromisoformat(v[:10])
            if re.match(r"\d{4}/\d\d/\d\d", v):
                return date.fromisoformat(v[:10].replace("/", "-"))
            if re.fullmatch(r"\d{8}", v):
                return datetime.strptime(v, "%Y%m%d").date()
            raise ValueError
        return datetime.strptime(v if fmt else re.split(r"[ T]", v)[0], f).date()

    uniq = set(values)
    fits = []
    for f in formats:
        out, bad = {}, 0
        for v in uniq:
            try:
                out[v] = conv(v, f)
            except ValueError:
                bad += 1
                if bad > max(1 if len(uniq) >= 20 else 0, 0.02 * len(uniq)):
                    break
        else:
            fits.append((f, out))
            if f == "ISO":
                break
    if not fits:
        stop("Could not read the dates. Pass --date-format, for example --date-format '%d %b %Y'.")
    if len(fits) > 1 and fits[0][1] != fits[1][1]:
        stop("Dates could be day/month or month/day. Ask the user which, then pass "
             "--date-format '%d/%m/%Y' or '%m/%d/%Y'.")
    return fits[0][1]


def number(v):
    v = re.sub(r"[^\d.,\-]", "", v)
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", v):
        v = v.replace(",", "")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+,\d+", v):
        v = v.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d+,\d{1,2}", v):
        v = v.replace(",", ".")
    return float(v)


class Data:
    def __init__(self, a):
        self.warnings = []
        for enc in ("utf-8-sig", "cp1252"):
            try:
                with open(a.file, newline="", encoding=enc) as f:
                    text = f.read()
                break
            except UnicodeDecodeError:
                continue
            except OSError as e:
                stop(f"Could not open the file: {e.strerror}")
        first = text.split("\n", 1)[0]
        sep = max(",;\t|", key=first.count)
        table = [r for r in csv.reader(text.splitlines(), delimiter=sep) if any(c.strip() for c in r)]
        if len(table) < 2:
            stop("The file has no data rows.")
        header, rows = [h.strip() for h in table[0]], table[1:]
        check_card_numbers(header, rows)

        norm = {re.sub(r"[^a-z0-9]+", "_", h.lower()).strip("_"): i for i, h in reversed(list(enumerate(header)))}
        col = {}
        for field, names in ALIASES.items():
            for n in names.split():
                if n in norm and norm[n] not in col.values():
                    col[field] = norm[n]
                    break
        self.find_columns(norm, col, rows)
        for m in a.map or []:
            field, _, name = m.partition("=")
            if field not in ALIASES:
                stop(f"Unknown field '{field}'. Use one of: {', '.join(ALIASES)}")
            if name == "":
                col.pop(field, None)
            elif name in header:
                col[field] = header.index(name)
            else:
                stop(f"No column called '{name}'. Columns: {', '.join(header)}")
        if "raw" in col and "code" not in col:
            col["code"] = col.pop("raw")
        mask_only = "card" not in col and "masked" in col
        if mask_only:
            col["card"] = col["masked"]
            self.warnings.append("Only a masked card number was found. Different cards can share one, so some payments may be "
                                 "wrongly linked as reattempts. A unique value per card fixes this.")
        self.review_columns(header, rows, norm, col, {m.partition("=")[0] for m in a.map or []})
        self.columns = {f: header[i] for f, i in col.items()}
        self.unmapped = [h for i, h in enumerate(header) if i not in col.values()]
        if "date" not in col:
            stop(f"No date column found. Pass --map date=COLUMN. Columns: {', '.join(header)}")
        if "approved" not in col and "code" not in col:
            stop(f"No approved/status or response-code column found. Use --map. Columns: {', '.join(header)}")

        short = [r for r in rows if len(r) != len(header)]
        if short:
            rows = [r for r in rows if len(r) == len(header)]
            self.warnings.append(f"{len(short)} rows skipped: wrong number of columns.")
        get = lambda r, f: r[col[f]].strip() if f in col else ""
        dates = parse_dates([get(r, "date") for r in rows if get(r, "date")], a.date_format)
        ok = {x.lower() for x in a.approved_value or []}
        ok_codes = APPROVED_CODES | {x for x in a.approved_code or []}
        self.rows, unknown, bad_amt, no_date, padded = [], defaultdict(int), 0, 0, 0
        maybe, not_paid, self.other = defaultdict(int), defaultdict(int), []
        self.simplified = defaultdict(int)
        ccy = defaultdict(int)
        for r in rows:
            d = dates.get(get(r, "date"))
            if d is None:
                no_date += 1
                continue
            code = clean_code(get(r, "code"))
            padded += bool(re.fullmatch(r"[1-9]", get(r, "code")))
            shown, raw = code, clean_code(get(r, "raw"))
            if raw:
                code = raw
            mac = clean_code(get(r, "mac"))
            if "type" in col and NOT_A_PAYMENT.search(get(r, "type")):
                not_paid[get(r, "type")] += 1
                self.other.append({"undo": bool(re.search(r"refund|revers|void", get(r, "type"), re.I)), "day": d, "card": get(r, "card"), "order": get(r, "order"), "sec": clock(get(r, "date"))})
                continue
            if "approved" in col:
                s = get(r, "approved").lower()
                if s in ok or (not ok and s in YES):
                    appr = True
                elif ok or s in NO:
                    appr = False
                else:
                    unknown[get(r, "approved") or "(blank)"] += 1
                    continue
            elif code:
                appr = code in ok_codes
                if not appr and code in MAYBE_APPROVED:
                    maybe[code] += 1
            else:
                unknown["(blank code)"] += 1
                continue
            try:
                amt = number(get(r, "amount")) if "amount" in col else 0.0
            except ValueError:
                amt, bad_amt = 0.0, bad_amt + 1
            try:
                n = int(float(get(r, "count"))) if "count" in col else 1
            except ValueError:
                stop("The count column holds something that is not a number. Fix it or pass --map count=")
            if n <= 0:
                continue
            ccy[get(r, "currency") or "(blank)"] += n
            rec = {f: get(r, f) or "(blank)" for f in DIMS + EXTRA if f in col}
            if self.bin_from_mask:
                rec["issuer"] = re.match(r"\d*", get(r, "masked"))[0][:8] or "(blank)"
            if not appr and raw and raw != shown:
                self.simplified[(shown or "(blank)", raw)] += n
            rec.update(day=d, code=code or "(blank)", bad=0 if appr else n, n=n, amt=amt, order=get(r, "order"),
                       card=get(r, "card"), mac=mac, ccy=get(r, "currency"), sec=clock(get(r, "date")))
            self.rows.append(rec)
        if not self.rows:
            stop("No usable rows. Status values not recognised: " + ", ".join(list(unknown)[:10]) +
                 ". Pass --approved-value VALUE for each value that means approved.")
        if no_date:
            self.warnings.append(f"{no_date} rows skipped: unreadable date.")
        if unknown:
            self.warnings.append("Rows skipped because the status is neither approved nor declined: " +
                                 ", ".join(f"{k} ({v})" for k, v in sorted(unknown.items(), key=lambda x: -x[1])[:8]) +
                                 ". Use --approved-value if any of these means approved.")
        if padded:
            self.warnings.append(f"{padded} response codes had lost a leading zero (5 instead of 05). Restored.")
        if maybe:
            self.warnings.append("Counted as declines, but these codes usually mean approved or partly approved: " +
                                 ", ".join(f"{k} ({v})" for k, v in maybe.items()) +
                                 ". Ask the user, then pass --approved-code CODE for each that counts as approved.")
        if bad_amt:
            self.warnings.append(f"{bad_amt} rows have an unreadable amount, counted as 0.")
        self.dims = [d for d in DIMS if d in col or d == "issuer" and self.bin_from_mask]
        self.start = min(r["day"] for r in self.rows)
        self.end = max(r["day"] for r in self.rows)
        self.ndays = (self.end - self.start).days + 1
        if self.ndays > 400:
            stop(f"The file covers {self.ndays} days. Cut it to the last 400 days or fewer (90 is plenty).")
        for r in self.rows:
            r["i"] = (r["day"] - self.start).days
        declined = sum(r["bad"] for r in self.rows)
        if declined in (0, sum(r["n"] for r in self.rows)):
            self.warnings.append("Every row is " + ("declined" if declined else "approved") + ". Approval rates and "
                                 "changes can't be measured: ask for an export with both approved and declined payments.")
        self.has_amount = "amount" in col
        self.currencies = dict(sorted(ccy.items(), key=lambda x: -x[1])) if "currency" in col else {}
        self.value_ok = self.has_amount and len(self.currencies) <= 1
        self.has_code = "code" in col
        self.has_mac = "mac" in col
        self.link_attempts("count" in col)
        if not self.has_amount:
            self.warnings.append("No amount column: money impact can't be sized.")
        elif len(self.currencies) > 1:
            self.warnings.append("More than one currency: money impact is left out, because adding currencies "
                                 "together is meaningless. Convert amounts to one currency and run again.")
        if not_paid:
            self.warnings.append("Left out of the rates because they aren't payment attempts: " +
                                 ", ".join(f"{k} ({v})" for k, v in sorted(not_paid.items(), key=lambda x: -x[1])) + ".")
        zero = sum(r["amt"] == 0 for r in self.rows) if self.has_amount else 0
        if zero > 0.005 * len(self.rows):
            self.warnings.append(f"{zero} attempts have a zero amount, probably card checks rather than purchases. They are included.")
        self.questions = []
        fives = sum(r["bad"] for r in self.rows if r["code"] == "05")
        if self.has_code and "raw" not in col and fives:
            self.questions.append(
                f"Code 05 makes up {pct(fives / max(1, declined))}% of declines. Some providers put rarer codes under 05 to keep things simple. "
                "Is there another column with the original network response code, or can the provider add it?")
        if not self.has_code:
            self.warnings.append("No response-code column: causes can't be diagnosed, only located.")
        daily = [0] * self.ndays
        for r in self.rows:
            daily[r["i"]] += r["n"]
        if self.ndays >= 7:
            typical = sorted(daily)[len(daily) // 2]
            if daily[-1] < 0.5 * typical:
                self.warnings.append(f"The last day ({self.end}) has {daily[-1]} payments against a typical "
                                     f"{typical}: probably a partial day.")
            gaps = [str(self.start + timedelta(i)) for i, x in enumerate(daily) if x == 0]
            if gaps:
                self.warnings.append("Days with no payments at all: " + ", ".join(gaps[:10]))

    def find_columns(self, norm, col, rows):
        """Second pass for headers that didn't match a known name, checked against the values."""
        sample = rows[:3000]
        def values(i):
            return [r[i].strip() for r in sample if i < len(r) and r[i].strip()]
        def fits(i, pattern, share=0.8, least=3):
            v = values(i)
            return len(v) >= least and sum(bool(re.fullmatch(pattern, x, re.I)) for x in v) >= share * len(v)
        free = [(h, i) for h, i in norm.items() if i not in col.values()]
        for f in ("raw", "mac"):                # a right name with the wrong content is worse than none
            if f in col and values(col[f]) and not fits(col[f], r"[0-9A-Z]{1,3}( ?[:-].*)?", 0.6, 1):
                col.pop(f)
        if "card" in col and fits(col["card"], MASK):
            col.setdefault("masked", col["card"])
            col.pop("card")
        if "masked" not in col:
            col.update({"masked": i for h, i in free if fits(i, MASK)})
        for f, (name, value) in FUZZY.items():
            if f in col:
                continue
            for h, i in norm.items():
                if i in col.values() or not re.search(name, h) or re.search(r"(^|_)(date|time|text|desc\w*|message|type)(_|$)", h) and f not in ("expiry", "date"):
                    continue
                if f == "expiry" and re.search(r"auth|session|offer", h) or not fits(i, value):
                    continue
                if f == "card" and len(set(values(i))) < max(2, 0.05 * len(values(i))):
                    continue
                col[f] = i
                break

    def review_columns(self, header, rows, norm, col, chosen):
        """Report duplicates, empty columns and rival columns, so a wide file isn't misread."""
        cells = list(zip(*[r for r in rows if len(r) == len(header)])) or [()] * len(header)
        used = {i: f for f, i in col.items()}
        empty, constant, same, seen = [], {}, [], {}
        for i, c in enumerate(cells):
            vals = set(c)
            if vals <= {""}:
                empty.append(header[i])
            elif len(vals) == 1 and len(c) > 1:
                constant[header[i]] = next(iter(vals))[:40]
            elif c in seen:
                same.append(f"{header[i]} = {header[seen[c]]}")
            else:
                seen[c] = i
        rivals = []
        for f in ("date", "code", "approved", "amount", "currency", "country", "brand"):
            if f not in col or f in chosen:
                continue
            for n in ALIASES[f].split():
                i = norm.get(n)
                if i is None or i in used or not any(cells[i]):
                    continue
                agree = sum(x == y for x, y in zip(cells[i], cells[col[f]])) / max(1, len(rows))
                if agree < 0.995:
                    rivals.append({"field": f, "used": header[col[f]], "also_found": header[i], "same_in_pct": pct(agree)})
        if "currency" in col and "amount" in col and len(set(cells[col["currency"]]) - {""}) > 1:
            converted = re.compile(r"(amount|amt|value).*(usd|eur|gbp|base|converted)|(usd|eur|gbp|base|converted).*(amount|amt|value)")
            names = [i for n, i in norm.items() if converted.search(n)]
            if "amount" not in chosen and col["amount"] not in names and names:
                col["amount"] = names[0]
            if col["amount"] in names:
                self.warnings.append(f"Several currencies: amounts come from the converted column '{header[col['amount']]}'.")
                rivals = [x for x in rivals if x["field"] not in ("amount", "currency")]
                col.pop("currency")
        self.bin_from_mask = "issuer" not in col and "masked" in col and \
            sum(bool(re.match(r"\d{6}", x)) for x in cells[col["masked"]]) > 0.8 * sum(bool(x) for x in cells[col["masked"]])
        self.column_review = {k: v for k, v in (("empty", empty), ("same_value_in_every_row", constant), ("duplicates", same),
                                                ("more_than_one_candidate", rivals)) if v}
        if "card" in col and "masked" in col and col["card"] != col["masked"]:
            by = defaultdict(set)
            for m, c in zip(cells[col["masked"]], cells[col["card"]]):
                if m and c:
                    by[m].add(c)
            shared = sum(len(v) > 1 for v in by.values())
            self.column_review["masked_numbers_shared_by_several_cards"] = f"{shared} of {len(by)}"
        if rivals:
            self.warnings.append("More than one column could be " + ", ".join(sorted({x["field"] for x in rivals})) +
                                 ". See more_than_one_candidate, and confirm the choice with the user if the values differ a lot.")

    def link_attempts(self, aggregated):
        """Mark each row as a first attempt or a reattempt after a decline.

        A reattempt is another try on the same card, merchant and amount within 30 days of a
        declined one, with no approval in between. Without a card token, the order ID is used."""
        self.retry_key, self.retry_note = None, None
        self.has_time = sum(r["sec"] is not None for r in self.rows) > 0.9 * len(self.rows) and \
            len({r["sec"] for r in self.rows}) > 1
        for r in self.rows + self.other:
            r["retry"], r["chain"], r["prev"], r["step"] = False, None, None, 0
            r["t"] = (r["day"] - self.start).days * 86400 + ((r["sec"] or 0) if self.has_time else 0)
        cards = {r["card"] for r in self.rows if r["card"]}
        orders = {r["order"] for r in self.rows if r["order"]}
        if aggregated:
            self.retry_note = "The file is a summary, not one row per attempt, so reattempts can't be seen."
        elif len(cards) > 1 and all(re.fullmatch(r"[*xX]*\d{1,4}", c) for c in cards):
            self.retry_note = "The card column holds only the last 4 digits, which many cards share. A card token or hash is needed."
        elif len(cards) > 1:
            self.retry_key = "card"
        elif len(orders) > 1:
            self.retry_key = "order"
            self.retry_note = ("No card token, so reattempts are linked by order ID. Retries under a new order ID are "
                               "missed, and the network limits can't be checked.")
        else:
            self.retry_note = "No card token or order ID, so reattempts can't be checked. Ask for a hashed card token."
        if not self.retry_key:
            self.warnings.append(self.retry_note)
            return
        groups = defaultdict(list)
        for pos, r in enumerate(self.rows):
            if r[self.retry_key]:
                same = (r["card"], r.get("merchant"), round(r["amt"], 2), r["ccy"]) if self.retry_key == "card" \
                    else (r["order"], r.get("merchant"))
                groups[same].append((r["t"], pos, r))
        self.unlinked = sum(not r[self.retry_key] for r in self.rows)
        self.groups = []
        for g in groups.values():
            g = [x[2] for x in sorted(g, key=lambda x: x[:2])]
            self.groups.append(g)
            chain = None
            for r in g:
                if chain and not chain[-1]["bad"] or chain and r["t"] - chain[-1]["t"] > 30 * 86400:
                    chain = None
                if chain:
                    r["retry"], r["prev"] = True, chain[-1]
                    chain.append(r)
                else:
                    chain = [r]
                r["chain"], r["step"] = chain, len(chain) - 1
        if self.unlinked:
            self.warnings.append(f"{self.unlinked} rows have no {self.retry_key} value, so they are treated as first attempts.")
        if "merchant" not in self.dims:
            self.warnings.append("No merchant column: reattempts are matched on card and amount only.")

    def day(self, i):
        return str(self.start + timedelta(i))


def pct(x):
    return round(100 * x, 1)


def zscore(n, d, n0, d0):
    p = (d + d0) / (n + n0)
    var = p * (1 - p) * (1 / n + 1 / n0)
    return (d / n - d0 / n0) / math.sqrt(var) if var > 0 else 0.0


def noise(ns, ds):
    """How much jumpier than pure chance this segment's daily rate is (1 = pure chance)."""
    n, d = sum(ns), sum(ds)
    p = d / n if n else 0
    if not 0 < p < 1:
        return 1.0
    terms = sorted((b - a * p) ** 2 / (a * p * (1 - p)) for a, b in zip(ns, ds) if a * p >= 2)
    return max(1.0, terms[len(terms) // 2] / 0.455) if len(terms) >= 10 else 1.0


def best_window(ns, ds, min_n):
    """Strongest run of 2+ days whose decline rate is above the days before it."""
    T = len(ns)
    cn, cd = [0], [0]
    for a, b in zip(ns, ds):
        cn.append(cn[-1] + a)
        cd.append(cd[-1] + b)
    if cn[-1] < 2 * min_n:
        return None
    phi, best = math.sqrt(noise(ns, ds)), None
    for s in range(T - 1):
        for e in range(s + 2, T + 1):
            n, d = cn[e] - cn[s], cd[e] - cd[s]
            if n < min_n:
                continue
            if s >= 7 and cn[s] >= 100:
                n0, d0, side = cn[s], cd[s], "before"
            elif T - e >= 7 and cn[T] - cn[e] >= 100:
                n0, d0, side = cn[T] - cn[e], cd[T] - cd[e], "after"
            else:
                continue
            if d / n - d0 / n0 < 0.03:
                continue
            z = zscore(n, d, n0, d0) / phi
            if best is None or z > best[0]:
                best = (z, s, e, side)
    return best


def strict(b, k):
    """BIN and bank segments are many and small, so they need a stronger signal to count."""
    return (b[0] - 1, *b[1:]) if b and "issuer" in k[0] else b


def tally(rows):
    n = sum(r["n"] for r in rows)
    return n, sum(r["bad"] for r in rows)


def split(rows, s, e, side):
    win = [r for r in rows if s <= r["i"] < e]
    base = [r for r in rows if (r["i"] < s if side == "before" else r["i"] >= e)]
    return win, base


def measure(data, rows, s, e, side):
    win, base = split(rows, s, e, side)
    (n, d), (n0, d0) = tally(win), tally(base)
    if not n or not n0:
        return None
    p0 = d0 / n0
    excess = d - p0 * n
    out = {"payments": n, "declines": d, "decline_rate_pct": pct(d / n), "baseline_rate_pct": pct(p0),
           "excess_declines": round(excess, 1), "z": round(zscore(n, d, n0, d0), 1)}
    if data.value_ok:
        avg = sum(r["amt"] for r in win if r["bad"]) / d if d else 0
        out["avg_declined_amount"] = round(avg, 2)
        out["excess_declined_value"] = round(max(0, excess) * avg)
    return out


def code_shift(rows, s, e, side, top=5):
    win, base = split(rows, s, e, side)
    n, n0 = tally(win)[0], tally(base)[0]
    a, b = defaultdict(int), defaultdict(int)
    for r in win:
        a[r["code"]] += r["bad"]
    for r in base:
        b[r["code"]] += r["bad"]
    out = [{"code": c, "pct_of_payments_now": pct(a[c] / n), "pct_of_payments_baseline": pct(b[c] / n0),
            "excess_declines": round(a[c] - b[c] / n0 * n, 1), "z": round(zscore(n, a[c], n0, b[c]), 1)} for c in set(a) | set(b) if a[c] or b[c]]
    return sorted(out, key=lambda x: -x["excess_declines"])[:top]


def breakdown(data, rows, dim, s, e, side, top=6):
    groups = defaultdict(list)
    for r in rows:
        groups[r[dim]].append(r)
    out = []
    for v, g in groups.items():
        m = measure(data, g, s, e, side)
        if m:
            out.append({dim: v, **m})
    return sorted(out, key=lambda x: -x["excess_declines"])[:top]


def active(data, rows, s, side, e):
    """Is the segment still elevated? Uses the last 3 days, or up to 7 when payments are few."""
    win, base = split(rows, s, e, side)
    if side == "after" or not base:
        return {"status": "ended" if side == "after" else "unknown"}
    for days in range(3, 8):
        n, d = tally([r for r in rows if r["i"] >= data.ndays - days])
        if n >= 60:
            break
    if not n:
        return {"status": "unclear", "why": "no payments in the last 7 days"}
    (n0, d0), (nw, dw) = tally(base), tally(win)
    diff, z = d / n - d0 / n0, zscore(n, d, n0, d0)
    # "ended" needs proof: enough payments, and clearly better than the bad period, not just quiet
    better = nw and zscore(n, d, nw, dw) <= -1.65
    status = "ongoing" if z >= 2 and diff >= 0.03 else "ended" if n >= 60 and z < 1 and better else "unclear"
    return {"status": status, "last_days_checked": days, "payments": n, "decline_rate_pct": pct(d / n)}


def threeds_shift(data, rows, s, e, side):
    """3DS outcomes in the window against the baseline, on the same payments as the decline rate."""
    if "threeds" not in data.columns:
        return None
    win, base = split(rows, s, e, side)
    out = {"measured_on": data.basis}
    for name, part in (("now", win), ("baseline", base)):
        n = tally(part)[0]
        c = defaultdict(int)
        for r in part:
            c[r["threeds"]] += r["n"]
        out[name] = {"pct_of_payments": {k: pct(v / n) for k, v in sorted(c.items(), key=lambda x: -x[1])[:6]}} if n else None
        hard = {k: v for k, v in c.items() if "challenge" in k.lower() and not re.search(r"\b(no|without|not)\b", k.lower())}
        if n and hard:
            t = sum(hard.values())
            out[name].update(challenged_pct=pct(t / n), challenges_passed_pct=pct(
                sum(v for k, v in hard.items() if threeds_state(k) == "ok") / t))
    return out


def retry_check(data, where, s, e, side):
    """The same segment with reattempts included, to show how much they change the picture."""
    if not data.retry_key:
        return {"possible": False, "why": data.retry_note}
    rows = [r for r in data.rows if all(r[k] == v for k, v in where.items())]
    win, base = split(rows, s, e, side)
    out = {"possible": True}
    for name, part in (("in_window", win), ("baseline", base)):
        n, d = tally(part)
        again = sum(r["n"] for r in part if r["retry"])
        out[name] = {"attempts": n, "reattempts": again, "reattempts_pct": pct(again / n) if n else None,
                     "decline_rate_all_attempts_pct": pct(d / n) if n else None}
    return out


def who(rows, data):
    c = defaultdict(int)
    for r in rows:
        c[r.get("merchant", "(no merchant column)")] += 1
    return [{"merchant": k, "reattempts": v} for k, v in sorted(c.items(), key=lambda x: -x[1])[:5]]


def retries(data):
    if not data.retry_key:
        return {"possible": False, "why": data.retry_note, "warnings": data.warnings}
    chains = list({id(r["chain"]): r["chain"] for r in data.rows if r["chain"]}.values())
    started = [c for c in chains if c[0]["bad"]]
    tried = [c for c in started if len(c) > 1]
    won = [c for c in tried if not c[-1]["bad"]]
    again = [r for r in data.rows if r["retry"]]
    out = {"possible": True, "matched_on": "card, merchant and amount" if data.retry_key == "card" else "order ID",
           "time_of_day_available": data.has_time, "warnings": data.warnings,
           "summary": {
               "attempts": len(data.rows), "reattempts": len(again), "reattempts_pct": pct(len(again) / len(data.rows)),
               "payments": len(chains), "first_attempt_approval_pct": pct(1 - len(started) / len(chains)),
               "final_approval_pct": pct(sum(not c[-1]["bad"] for c in chains) / len(chains)),
               "attempt_level_approval_pct": pct(sum(not r["bad"] for r in data.rows) / len(data.rows)),
               "declined_first_time": len(started), "tried_again": len(tried), "recovered": len(won),
               "recovered_pct_of_tried_again": pct(len(won) / len(tried)) if tried else None,
               "most_attempts_on_one_payment": max(len(c) for c in chains)}}
    if data.value_ok:
        out["summary"]["recovered_value"] = round(sum(c[-1]["amt"] for c in won))
    per = defaultdict(list)
    for r in data.rows:
        per[r.get("merchant", "(no merchant column)")].append(r)
    out["by_merchant"] = []
    for m, g in per.items():
        x, days = [r for r in g if r["retry"]], defaultdict(int)
        for r in x:
            days[r["i"]] += 1
        if x:
            busy = max(days, key=days.get)
            out["by_merchant"].append({
                "merchant": m, "attempts": len(g), "reattempts": len(x), "reattempts_pct": pct(len(x) / len(g)),
                "approved_pct_of_reattempts": pct(sum(not r["bad"] for r in x) / len(x)),
                "most_attempts_on_one_payment": max(r["step"] + 1 for r in x),
                "busiest_day": data.day(busy), "reattempts_that_day": days[busy]})
    out["by_merchant"] = sorted(out["by_merchant"], key=lambda x: -x["reattempts_pct"])[:10]
    step = defaultdict(lambda: [0, 0])
    for c in tried:
        for k, r in enumerate(c[1:], 1):
            b = str(k) if k <= 5 else "6-10" if k <= 10 else "11-20" if k <= 20 else "21+"
            step[b][0] += 1
            step[b][1] += not r["bad"]
    out["approval_by_reattempt_number"] = [{"reattempt": b, "tries": step[b][0], "approved_pct": pct(step[b][1] / step[b][0])}
                                           for b in ("1", "2", "3", "4", "5", "6-10", "11-20", "21+") if b in step]
    if data.has_code:
        by = defaultdict(list)
        for c in started:
            by[(c[0].get("brand", "(all)"), c[0]["code"])].append(c)
        out["recovery_by_first_code"] = []
        for (b, code), cs in sorted(by.items(), key=lambda x: -len(x[1]))[:25]:
            t = [c for c in cs if len(c) > 1]
            w = sum(not c[-1]["bad"] for c in t)
            out["recovery_by_first_code"].append({"brand": b, "code": code, "declined": len(cs), "tried_again": len(t),
                                                  "recovered": w, "recovered_pct_of_tried_again": pct(w / len(t)) if t else None})
    out["rule_checks"] = rule_checks(data)
    out["notes"] = ["A reattempt is another try on the same card, merchant and amount within 30 days of a decline, with no "
                    "approval in between. Two separate purchases of the same amount can look like one.",
                    "Reattempts near the start of the file may be missing their first try, and recent declines may still be retried.",
                    "Approval rates for later tries describe the payments that were still failing by then, usually the hardest ones. A 0% on a "
                    "late try may come from a retry loop on hopeless cards, so it isn't proof that nobody should retry that many times.",
                    "Another try for a different amount is treated as a new payment.",
                    "Only declines with a network response code count towards the rules. 3DS and fraud-tool codes don't."]
    return out


def rule_checks(data):
    """Reattempts that break, or come close to breaking, Visa and Mastercard rules."""
    if data.retry_key != "card":
        return {"checked": False, "why": data.retry_note}
    if "brand" not in data.dims:
        return {"checked": False, "why": "No card brand column, so it isn't known whose rules apply. Pass --map brand=COLUMN."}
    if not data.has_code:
        return {"checked": False, "why": "No response-code column."}
    day, hits, done = 86400, defaultdict(list), []

    def add(rid, net, what, why, level="breaks a network rule"):
        h = hits[rid]
        item = {"rule": what, "network": net, "level": level, "reattempts": len(h),
                "cards": len({r["card"] for r in h}), "why_it_matters": why}
        if h:
            item["approved_anyway"] = sum(not r["bad"] for r in h)
            if data.value_ok:
                item["value_attempted"] = round(sum(r["amt"] for r in h))
            item["merchants"] = who(h, data)
        done.append(item)

    sent3ds = lambda r: r.get("threeds", "").lower() not in ("(blank)", "n/a", "na", "none", "no", "false", "0", "not enrolled")
    fee21 = 0
    for g in data.groups:
        net = network(g[0].get("brand", ""))
        if not net:
            continue
        past, n_retry, counted = [], [], []
        for r in g:
            declined_before = [x for x in past if r["t"] - x["t"] <= 30 * day]
            p = r["prev"]
            if p and is_network_code(p["code"]):
                gap = r["t"] - p["t"]
                code, mac = p["code"], p["mac"]
                if net == "visa":
                    if any(visa_category(x["code"]) == "1" for x in r["chain"][:r["step"]]):
                        hits["v1"].append(r)
                    n_retry = [t for t in n_retry if r["t"] - t <= 30 * day] + [r["t"]]
                    if len(n_retry) > VISA_LIMIT:
                        hits["v20"].append(r)
                    elif len(n_retry) > 15:
                        hits["v15"].append(r)
                else:
                    if any(CODES["mastercard"].get(x["code"], {}).get("never_retry_same_details")
                           for x in r["chain"][:r["step"]]):
                        hits["mhard"].append(r)
                    adv = CODES["mastercard_advice"].get(mac)
                    # without a time of day, count a gap as short only if it must be short
                    longest = gap if data.has_time else gap + day
                    if adv and adv["rule"] == "wait" and longest < adv["wait_hours"] * 3600:
                        hits["mearly"].append(r)
                    if mac == "05" and is_network_code(code):
                        hits["m05"].append(r)
                    if mac == "42":
                        hits["m42"].append(r)
                    if mac == "44" and data.has_time and gap < 3600:
                        hits["m44"].append(r)
                    if adv and adv["rule"] == "wait_suggested" and longest < adv["wait_hours"] * 3600:
                        hits["m02"].append(r)
                if "threeds" in data.columns and (code == "1A" if net == "visa" else code == "65") and not sent3ds(r):
                    hits["sca"].append(r)
            if net == "mastercard":
                if any(x["mac"] in ("03", "21") for x in declined_before):
                    hits["m03"].append(r)
                    fee21 += bool(r["bad"]) and r["mac"] in ("03", "21")
                if data.has_time and sum(r["t"] - x["t"] <= day for x in past) >= MC_DAY_LIMIT:
                    hits["m10"].append(r)
                if len(declined_before) >= MC_MONTH_LIMIT:
                    hits["m35"].append(r)
            if r["bad"] and is_network_code(r["code"]):
                past.append(r)
    add("v1", "Visa", "Tried again after a category 1 decline (issuer will never approve)",
        "Visa never allows another try on the same card. Each one can be charged.")
    add("v20", "Visa", f"More than {VISA_LIMIT} reattempts in 30 days",
        "Visa's limit for categories 2, 3 and 4. Each extra one can be charged.")
    add("v15", "Visa", "Reattempts 16 to 20 in 30 days",
        "Inside Visa's current limit of 20, but some acquirers still enforce the older limit of 15.", "warning")
    if data.has_mac:
        add("m03", "Mastercard", "Tried again within 30 days of advice code 03 or 21 (do not try again, payment cancelled)",
            "Charged when the new try is declined with 03 or 21 again.")
        if hits["m03"]:
            done[-1]["declined_again_with_03_or_21"] = fee21
        add("mearly", "Mastercard", "Tried again sooner than advice codes 24 to 30 said",
            "The wait is Mastercard's estimate of when it could succeed, so early tries are mostly wasted.", "warning")
        add("m02", "Mastercard", "Tried again within 72 hours of advice code 02",
            "72 hours is PayPal's and Solidgate's suggestion, not a Mastercard deadline.", "advice")
        add("m05", "Mastercard", "Tried again for the same amount after advice code 05 (negotiated value not approved)",
            "The issuer refused that amount or those terms, so the same request will normally fail again.", "wasted")
        add("m42", "Mastercard", "Tried again after advice code 42 (sanctions score)",
            "A compliance decline shouldn't be retried automatically. Send it to compliance review.", "warning")
        if data.has_time:
            add("m44", "Mastercard", "Tried again within an hour of advice code 44 (processing in progress)",
                "The first payment may still go through, so a quick retry risks a double charge.", "warning")
    add("mhard", "Mastercard", "Tried again after 04, 14, 15, 41, 43 or 54",
        "Mastercard doesn't allow another try with the same number and expiry date. If the customer gave a new "
        "expiry date, it's allowed, and this file can't show that.")
    if data.has_time:
        add("m10", "Mastercard", f"Attempts after {MC_DAY_LIMIT} declines in 24 hours", "Each one can be charged.")
    add("m35", "Mastercard", f"Attempts after {MC_MONTH_LIMIT} declines in 30 days", "Each one can be charged.")
    if "threeds" in data.columns:
        add("sca", "Both", "Authentication was requested (Visa 1A, Mastercard 65) but the next try had no 3DS",
            "The issuer asked for 3DS, so the same request without it will normally fail again.", "wasted")
    skipped = []
    if not data.has_mac:
        skipped.append("Mastercard advice codes: the file has no advice code column. Ask the acquirer to include it.")
    if not data.has_time:
        skipped.append("Mastercard 10 in 24 hours: the file has dates but no times.")
    if "threeds" not in data.columns:
        skipped.append("Retrying 1A or 65 without 3DS: the file has no 3DS column.")
    other = sorted({r["brand"] for r in data.rows if r["retry"] and not network(r["brand"])})
    if other:
        skipped.append("No rules included for: " + ", ".join(other))
    return {"checked": True, "broken_rules": [x for x in done if x["reattempts"]],
            "passed": [f"{x['network']}: {x['rule']}" for x in done if not x["reattempts"]], "not_checked": skipped,
            "note": "One reattempt can break more than one rule, so don't add the counts together. Fees vary by acquirer."}


def scan(data, a):
    if data.ndays < 10:
        stop(f"The file covers {data.ndays} days. The scan needs at least 10 to know what normal looks like; "
             "use compare instead, or ask for a longer export.")
    combos = [c for c in COMBOS if all(d in data.dims for d in c)] + [()]
    T = data.ndays
    ns, ds = defaultdict(lambda: [0] * T), defaultdict(lambda: [0] * T)
    keys = [[(c, tuple(r[d] for d in c)) for c in combos] for r in data.measured]
    for r, ks in zip(data.measured, keys):
        for k in ks:
            ns[k][r["i"]] += r["n"]
            ds[k][r["i"]] += r["bad"]
    alive = [True] * len(data.measured)
    cache = {k: strict(best_window(ns[k], ds[k], a.min_payments), k) for k in ns}
    found = []
    while len(found) < a.top:
        cand = [(b[0], k) for k, b in cache.items() if b and b[0] >= a.min_z]
        if not cand:
            break
        z, k = max(cand, key=lambda x: (x[0], len(x[1][0]), x[1]))
        _, s, e, side = cache[k]
        combo, vals = k
        where = dict(zip(combo, vals))
        rows = [r for r, al in zip(data.measured, alive) if al and all(r[d] == v for d, v in where.items())]
        m = measure(data, rows, s, e, side)
        m["z"] = round(z, 1)
        per_day = m["payments"] / (e - s)
        f = {"segment": where or "ALL PAYMENTS", "from": data.day(s), "to": data.day(e - 1), **m,
             "payments_per_day": round(per_day, 1),
             "meets_volume_rule": per_day >= a.min_daily,
             "baseline_is": f"days {side} the window",
             "now": active(data, rows, s, side, e)}
        if data.has_code:
            f["codes_that_rose"] = code_shift(rows, s, e, side)
            top = {c["code"] for c in f["codes_that_rose"] if c["excess_declines"] > 0 and c["z"] >= 2}
            f["code_guide"] = code_guide([r for r in rows if s <= r["i"] < e], top)
            if data.has_mac:
                f["mastercard_advice_codes"] = advice_mix([r for r in rows if s <= r["i"] < e])
        f["reattempt_check"] = retry_check(data, where, s, e, side)
        if "threeds" in data.columns:
            f["threeds_shift"] = threeds_shift(data, rows, s, e, side)
        sharp = data.has_code and any(c["z"] >= 5 and c["excess_declines"] >= 15 for c in f["codes_that_rose"])
        f["confidence"] = "solid" if z >= a.solid_z or sharp else "lead"
        # Who is inside it
        for d in data.dims:
            if d not in where and len({r[d] for r in rows}) > 1:
                f.setdefault("inside_by", {})[d] = breakdown(data, rows, d, s, e, side)
        if f["now"]["status"] == "ended" and side == "before" and "merchant" in data.dims and "merchant" not in where:
            still = []
            for mer in {r["merchant"] for r in rows}:
                g = [r for r in rows if r["merchant"] == mer]
                st = active(data, g, s, side, e)
                if st["status"] == "ongoing":
                    still.append({"merchant": mer, **st})
            f["merchants_still_elevated"] = still
        # Does it spread beyond the segment? Relax one condition at a time.
        for d in where:
            rest = {x: v for x, v in where.items() if x != d}
            sib = [r for r, al in zip(data.measured, alive) if al and r[d] != where[d]
                   and all(r[x] == v for x, v in rest.items())]
            f.setdefault("same_window_elsewhere", {})["other " + d] = breakdown(data, sib, d, s, e, side, 5)
        found.append(f)
        hit = set()
        for i, r in enumerate(data.measured):
            if alive[i] and s <= r["i"] < e and all(r[d] == v for d, v in where.items()):
                alive[i] = False
                for kk in keys[i]:
                    ns[kk][r["i"]] -= r["n"]
                    ds[kk][r["i"]] -= r["bad"]
                    hit.add(kk)
        for kk in hit:
            cache[kk] = strict(best_window(ns[kk], ds[kk], a.min_payments), kk)
    order = {"ongoing": 0, "unclear": 1, "unknown": 1, "ended": 2}
    found.sort(key=lambda f: (f["confidence"] != "solid", order[f["now"]["status"]], -f.get("excess_declined_value", f["excess_declines"])))
    reattempts = {"possible": False, "why": data.retry_note}
    if data.retry_key:
        full = retries(data)
        reattempts = {k: full[k] for k in ("possible", "matched_on", "summary", "by_merchant", "rule_checks")}
    return {"columns_used": data.columns, "measured_on": data.basis, "ask_the_user": data.questions,
            "period": [str(data.start), str(data.end)], "warnings": data.warnings,
            "segments_scanned": len(cache), "dimensions_scanned": [" x ".join(c) or "all" for c in combos],
            "thresholds": {"min_z": a.min_z, "solid_z": a.solid_z, "min_payments_in_window": a.min_payments, "min_daily": a.min_daily},
            "list_cut_off": len(found) >= a.top, "findings": found, "reattempts": reattempts,
            "note": "Each finding excludes payments already counted in a stronger finding, so impacts can be added. "
                    "excess_declined_value is the value of extra declined attempts, not confirmed lost sales."}


def advice_mix(rows, top=8):
    """Mastercard declines by response code and advice code."""
    c, total = defaultdict(int), 0
    for r in rows:
        if r["bad"] and network(r.get("brand", "")) == "mastercard" and is_network_code(r["code"]):
            c[(r["code"], r["mac"] or "(none)")] += r["bad"]
            total += r["bad"]
    return [{"code": k, "mac": m, "declines": v, "share_pct": pct(v / total),
             "advice": CODES["mastercard_advice"].get(m, {}).get("meaning", "No advice given" if m == "(none)" else "Unknown advice code")}
            for (k, m), v in sorted(c.items(), key=lambda x: -x[1])[:top]]


def profile(data):
    n, d = tally(data.rows)
    out = {"columns_used": data.columns, "columns_not_used": data.unmapped, "column_review": data.column_review,
           "ask_the_user": data.questions, "warnings": data.warnings,
           "period": [str(data.start), str(data.end)], "days": data.ndays, "payments": n, "declines": d,
           "approval_rate_pct": pct(1 - d / n)}
    if data.simplified:
        out["original_code_behind_the_simplified_one"] = [
            {"shown": k, "original": v, "declines": c} for (k, v), c in sorted(data.simplified.items(), key=lambda x: -x[1])[:15]]
    if data.currencies:
        out["currencies"] = data.currencies
    if data.value_ok:
        out["declined_value"] = round(sum(r["amt"] for r in data.rows if r["bad"]))
    if data.has_code:
        c, ap = defaultdict(int), defaultdict(int)
        for r in data.rows:
            c[r["code"]] += r["bad"]
            ap[r["code"]] += r["n"] - r["bad"]
        out["decline_codes"] = [{"code": k, "declines": v, "share_pct": pct(v / d)}
                                for k, v in sorted(c.items(), key=lambda x: -x[1])[:20] if v]
        out["code_guide"] = code_guide(data.rows, {x["code"] for x in out["decline_codes"]})
        cats, vt = defaultdict(int), 0
        for r in data.rows:
            if r["bad"] and network(r.get("brand", "")) == "visa":
                k = visa_category(r["code"])
                cats[k or "not a network code"] += r["bad"]
                vt += r["bad"]
        if vt:
            out["visa_categories"] = [{"category": k, "name": CODES["visa_categories"].get(k, {}).get("name", "3DS, fraud tool or PSP code"),
                                       "declines": v, "share_pct": pct(v / vt)} for k, v in sorted(cats.items())]
        if data.has_mac:
            out["mastercard_advice_codes"] = advice_mix(data.rows, 15)
        elif any(network(r.get("brand", "")) == "mastercard" for r in data.rows):
            out["warnings"].append("No Mastercard advice code column. It decides whether a retry is allowed, so ask the "
                                   "acquirer for it, or pass --map mac=COLUMN.")
        mixed = [k for k in c if c[k] and ap[k]]
        if mixed:
            out["warnings"].append("Codes seen on both approved and declined payments: " + ", ".join(mixed[:8]))
    for dim in data.dims:
        g = defaultdict(lambda: [0, 0])
        for r in data.rows:
            g[r[dim]][0] += r["n"]
            g[r[dim]][1] += r["bad"]
        out.setdefault("approval_by", {})[dim] = [
            {dim: k, "payments": v[0], "approval_rate_pct": pct(1 - v[1] / v[0])}
            for k, v in sorted(g.items(), key=lambda x: -x[1][0])[:12]]
    orders = defaultdict(lambda: [0, False])
    for r in data.rows:
        if r["order"]:
            orders[r["order"]][0] += r["n"]
            orders[r["order"]][1] |= r["bad"] == 0
    if orders:
        out["orders"] = {"orders": len(orders), "attempts_per_order": round(sum(v[0] for v in orders.values()) / len(orders), 2),
                         "orders_eventually_approved_pct": pct(sum(v[1] for v in orders.values()) / len(orders))}
    return out


def compare(data, a):
    where = {}
    for w in a.where or []:
        k, _, v = w.partition("=")
        if k not in data.dims + ["code", "threeds"]:
            stop(f"Can't filter on '{k}'. Use one of: {', '.join(data.dims)}, code, threeds")
        if k == "code":
            stop("Filtering on code would hide the approved payments, so rates would be wrong. Codes are in the output anyway.")
        if k == "threeds" and "threeds" not in data.columns:
            stop("The file has no 3DS column.")
        where[k] = v
    rows = [r for r in data.measured if all(r[k] == v for k, v in where.items())]
    if not rows:
        stop(f"No payments match {where}. Check spelling and capital letters.")
    if not a.start:
        stop("Pass --from YYYY-MM-DD, the first day of the period to examine.")
    try:
        s = max(0, (date.fromisoformat(a.start) - data.start).days)
        e = min(data.ndays, (date.fromisoformat(a.end) - data.start).days + 1) if a.end else data.ndays
    except ValueError:
        stop("Write dates as YYYY-MM-DD.")
    if e <= s:
        stop(f"That period is outside the file, which covers {data.start} to {data.end}.")
    m = measure(data, rows, s, e, "before")
    if not m:
        stop("No payments in the period, or none before it to compare with.")
    out = {"segment": where or "ALL PAYMENTS", "from": data.day(s), "to": data.day(e - 1),
           "measured_on": data.basis, **m,
           "payments_per_day": round(m["payments"] / (e - s), 1),
           "meets_volume_rule": m["payments"] / (e - s) >= a.min_daily,
           "now": active(data, rows, s, "before", e), "warnings": data.warnings}
    if data.has_code:
        out["codes_that_rose"] = code_shift(rows, s, e, "before", 8)
        out["code_guide"] = code_guide([r for r in rows if s <= r["i"] < e],
                                       {c["code"] for c in out["codes_that_rose"] if c["excess_declines"] > 0})
        if data.has_mac:
            out["mastercard_advice_codes"] = advice_mix([r for r in rows if s <= r["i"] < e])
    out["reattempt_check"] = retry_check(data, where, s, e, "before")
    if "threeds" in data.columns:
        out["threeds_shift"] = threeds_shift(data, rows, s, e, "before")
    if a.by:
        if a.by not in data.dims + (["threeds"] if "threeds" in data.columns else []):
            stop(f"Can't break down by '{a.by}'. Use one of: {', '.join(data.dims)}")
        out["by_" + a.by] = breakdown(data, rows, a.by, s, e, "before", 25)
    return out


def filters(data, a):
    where = {}
    for w in a.where or []:
        k, _, v = w.partition("=")
        if k not in data.dims:
            stop(f"Can't filter on '{k}'. Use one of: {', '.join(data.dims)}")
        where[k] = v
    try:
        s = date.fromisoformat(a.start) if a.start else data.start
        e = date.fromisoformat(a.end) if a.end else data.end
    except ValueError:
        stop("Write dates as YYYY-MM-DD.")
    return where, s, e


def checks(data, a):
    """Run every follow-up check listed for the codes in this file or segment."""
    if not data.has_code:
        stop("No response-code column, so there are no codes to check.")
    where, s, e = filters(data, a)
    inside = lambda r: s <= r["day"] <= e and all(r[k] == v for k, v in where.items())
    rows, every = [r for r in data.measured if inside(r)], [r for r in data.rows if inside(r)]
    groups = defaultdict(list)
    for r in every:
        net = network(r.get("brand", "")) or ("visa" if "brand" not in data.columns else None)
        # these codes are about what came before, so they mostly appear on reattempts
        if data.basis == "first attempts only" and r["retry"] and not (
                (net, r["code"]) in ABOUT_EARLIER_STEPS or net == "mastercard" and r["mac"] == "44"):
            continue
        if r["bad"] and net and is_network_code(r["code"]):
            groups[(net, r["code"], False)].append(r)
            if net == "mastercard" and CODES["mastercard_advice"].get(r["mac"], {}).get("rule") in ("fix", "no_same", "no_auto", "status_first"):
                groups[(net, r["mac"], True)].append(r)
    want = clean_code(a.code) if a.code else None
    others = defaultdict(int)
    for r in rows:
        if r["bad"] and "brand" in data.columns and not network(r["brand"]) and (not want or r["code"] == want):
            others[r["brand"]] += 1
    few = a.min_declines if want is None else 1
    if want and not any(k[1] == want for k in groups):
        stop(f"No Visa or Mastercard declines with code {want} in this selection.")
    checker = Checker(data, rows, CODES["mastercard_advice"])
    out = {"selection": where or "ALL PAYMENTS", "from": str(s), "to": str(e), "measured_on": data.basis,
           "ask_the_user": data.questions, "warnings": data.warnings, "codes": []}
    if "brand" not in data.columns:
        out["warnings"].append("No card brand column, so codes were read as Visa codes. Pass --map brand=COLUMN.")
    skipped = []
    for (net, code, is_mac), dec in sorted(groups.items(), key=lambda x: -len(x[1])):
        if want and code != want:
            continue
        if len(dec) < few:
            skipped.append(f"{net} {'MAC ' if is_mac else ''}{code} ({len(dec)})")
            continue
        if len(out["codes"]) >= a.top:
            skipped.append(f"{net} {'MAC ' if is_mac else ''}{code} ({len(dec)})")
            continue
        entry = CODES["mastercard_advice" if is_mac else net].get(code) or {"meaning": "Not in the code list", "checks": ["where", "retried"]}
        app = [r for r in rows if not r["bad"] and (network(r.get("brand", "")) == net or "brand" not in data.columns)]
        item = {"network": net, ("mac" if is_mac else "code"): code, "meaning": entry["meaning"], "note": entry.get("note"),
                "next_step": entry.get("next_step"), "declines": len(dec)}
        if len(dec) < 30:
            item["caution"] = "Fewer than 30 declines, so treat the results as hints."
        item.update(checker.run(entry, dec, app, every, by_mac=is_mac, is_05=code == "05" and not is_mac))
        out["codes"].append(item)
    if others:
        out["other_networks_not_checked"] = {"declines": dict(others), "why": "The code library covers Visa and Mastercard only. "
                                             "Counts in this output leave these declines out, so say 'Visa and Mastercard' when quoting them."}
    if skipped:
        out["not_shown"] = {"why": f"fewer than {few} declines, or below the top {a.top}", "codes": skipped}
    out["note"] = ("A likely factor is clearly more common among declined payments than approved ones. It points to a cause but doesn't prove it. "
                   "Many comparisons are made, so one or two can appear by chance.")
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["profile", "scan", "retries", "checks", "compare", "code"])
    p.add_argument("file", help="the CSV file, or the code to look up")
    p.add_argument("--brand", help="for the code command: visa or mastercard")
    p.add_argument("--code", help="for the checks command: one code or advice code only")
    p.add_argument("--avs-countries", default="US,CA", help="issuing countries where issuers act on the address check (UK cards are always a last check)")
    p.add_argument("--min-declines", type=int, default=20, help="for the checks command: skip rarer codes")
    p.add_argument("--mac", help="for the code command: the Mastercard advice code")
    p.add_argument("--map", action="append", metavar="FIELD=COLUMN", help="correct a guessed column (empty COLUMN = ignore)")
    p.add_argument("--date-format")
    p.add_argument("--approved-value", action="append", help="status value that means approved")
    p.add_argument("--approved-code", action="append", help="extra response code that means approved")
    p.add_argument("--min-daily", type=float, default=30, help="payments a day for a finding to count as solid")
    p.add_argument("--min-payments", type=int, default=40, help="fewest payments in a window")
    p.add_argument("--min-z", type=float, default=4.0, help="weakest signal to list")
    p.add_argument("--solid-z", type=float, default=5.0, help="signal strength that counts as solid")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--where", action="append", metavar="FIELD=VALUE")
    p.add_argument("--from", dest="start")
    p.add_argument("--to", dest="end")
    p.add_argument("--by")
    p.add_argument("--all-attempts", action="store_true", help="measure all attempts, not only first ones")
    a = p.parse_args()
    if a.command == "code":
        code = a.file.upper()
        code = "0" + code if re.fullmatch(r"\d", code) else code
        mac = a.mac and a.mac.upper().zfill(2)
        net = network(a.brand or "")
        if a.brand and not net:
            stop(f"Only Visa and Mastercard codes are included, not {a.brand}. Check the acquirer's documentation.")
        print(json.dumps([describe(n, code, mac) for n in ([net] if net else ["visa", "mastercard"])], indent=1, ensure_ascii=False))
        return
    data = Data(a)
    data.avs_countries = {iso2(x) for x in a.avs_countries.split(",") if x.strip()}
    only_first = data.retry_key and not a.all_attempts
    data.measured = [r for r in data.rows if not (only_first and r["retry"])]
    data.basis = "first attempts only" if only_first else "all attempts"
    out = {"retries": lambda: retries(data), "profile": lambda: profile(data), "checks": lambda: checks(data, a), "scan": lambda: scan(data, a), "compare": lambda: compare(data, a)}[a.command]()
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
