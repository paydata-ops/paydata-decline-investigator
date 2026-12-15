"""Automatic follow-up checks for each decline code. Used by decline_scan.py.

Each check compares the declined payments with approved ones on the same network. Something is
only called a likely factor when it is clearly more common among the declined payments.
"""
import math
import re
from collections import defaultdict

HOUR, DAY = 3600, 86400
ACCOUNT_TO_ACCOUNT = re.compile(r"\b(aft|oct|a2a|p2p)\b|account (funding|to account|transfer)|money (transfer|send)|funding transaction|\btransfer")


def iso2(v):
    """'USA', '840' or 'United States' -> 'US'. Other values are only upper-cased."""
    v = v.strip().upper()
    for code, names in (("US", ("USA", "840", "UNITED STATES", "UNITED STATES OF AMERICA")), ("CA", ("CAN", "124", "CANADA")),
                        ("GB", ("GBR", "826", "UK", "UNITED KINGDOM", "GREAT BRITAIN"))):
        if v in names:
            return code
    return v


def words(v):
    return re.sub(r"[^a-z0-9]+", " ", v.lower()).strip()


def cvv_state(v):
    w = words(v)
    if w in ("", "blank", "p", "s", "u", "x", "i", "0") or re.search(r"not (processed|checked|provided|sent|present|supplied|supported|submitted)|unavailable|missing|unknown|^none$|^n a$", w):
        return "not checked"
    if w in ("n", "no", "false", "failed", "fail") or re.search(r"no match|not match|mismatch|incorrect|invalid|fail|wrong", w):
        return "failed"
    return "ok" if w in ("m", "y", "yes", "true", "1", "ok", "pass", "passed") or "match" in w else "not checked"


def avs_state(v):
    w = words(v)
    if w == "n" or re.search(r"no match|not match|mismatch|neither|fail", w):
        return "failed"
    if w in ("a", "z", "w", "b", "p", "t") or re.search(r"partial|only", w):
        return "partial match"
    if w in ("y", "x", "d", "m", "f", "yes", "ok", "pass", "passed") or "match" in w:
        return "ok"
    return "not checked"


def threeds_state(v):
    w = words(v)
    if w in ("", "blank", "n a", "na", "none", "no", "false", "0", "7", "07", "00") or re.search(
            r"not (enrolled|authenticated|attempted|used|applicable|performed|present)|no 3ds|non 3ds|without|unavailable", w):
        return "not used"
    if w in ("n", "r") or re.search(r"fail|reject|denied|abandon|timeout|timed out|cancel|error", w):
        return "failed"
    return "ok"


def pin_state(v):
    w = words(v)
    if re.search(r"fail|invalid|incorrect|wrong|exceed|blocked", w):
        return "failed"
    if w in ("", "blank", "n a", "na", "none", "no", "false", "0", "n") or re.search(r"not |no pin|without|bypass", w):
        return "not used"
    return "ok"


def expired(r):
    """True, False, or None when the date can't be read."""
    v = r.get("expiry", "")
    d = re.sub(r"\D", "", v)
    y = m = None
    if re.fullmatch(r"\d{4}-\d\d(-\d\d)?", v):
        y, m = int(d[:4]), int(d[4:6])
    elif re.fullmatch(r"\d{1,2}[/-]\d{4}", v):
        y, m = int(d[-4:]), int(d[:-4])
    elif re.fullmatch(r"\d{1,2}[/-]\d\d", v):
        y, m = 2000 + int(d[-2:]), int(d[:-2])
    elif len(d) == 4 and d == v:            # MMYY or YYMM: usable only when one reading is possible
        a, b = int(d[:2]), int(d[2:])
        if 1 <= a <= 12 and b > 12:
            y, m = 2000 + b, a
        elif 1 <= b <= 12 and a > 12:
            y, m = 2000 + a, b
    if not m or not 1 <= m <= 12:
        return None
    return (y, m) < (r["day"].year, r["day"].month)


def pct(x):
    return round(100 * x, 1)


def by_chance(k, n, b, m):
    """Chance of seeing k or more among n declined payments if they were like the m approved ones (b of them)."""
    if not n or not m:
        return 1.0
    rate = (b + 1) / (m + 1)
    mean = n * rate
    if mean > 60:                       # plenty of cases: normal approximation, with uncertainty on both sides
        p = (k + b) / (n + m)
        sd = math.sqrt(p * (1 - p) * (1 / n + 1 / m)) if 0 < p < 1 else 0
        return 0.5 * math.erfc((k / n - b / m) / sd / math.sqrt(2)) if sd else 1.0
    term = total = math.exp(-mean)
    for x in range(1, k):
        term *= mean / x
        total += term
    return max(0.0, 1 - total)


def factor(label, dec, app, test):
    """How common something is among declined against approved payments."""
    a, b = sum(map(test, dec)), sum(map(test, app))
    pd, pa = a / len(dec), b / len(app) if app else 0
    likely = a >= 5 and by_chance(a, len(dec), b, len(app)) < 0.0002 and pd >= 1.3 * pa
    return {"what": label, "declined_pct": pct(pd), "approved_pct": pct(pa) if app else None, "payments": a,
            "likely_factor": likely}


class Checker:
    def __init__(self, data, rows, names):
        self.data, self.names = data, names
        self.rows = rows
        self.cards = defaultdict(list)
        for r in data.rows:
            if r["card"]:
                self.cards[r["card"]].append(r)
        for g in self.cards.values():
            g.sort(key=lambda r: r["t"])
        self.other = defaultdict(list)
        for r in data.other:
            for k in ("order", "card"):
                if r[k]:
                    self.other[(k, r[k])].append(r)

    def has(self, *f):
        return [x for x in f if x in self.data.columns]

    def need(self, what):
        return {"possible": False, "needs": what}

    def states(self, field, fn, bad, label, dec, app):
        if not self.has(field):
            return self.need(f"a column with the {label}")
        seen = {fn(r.get(field, "")) for r in dec + app}
        if seen <= {"not checked"}:
            return self.need(f"readable {label} values")
        return {"factors": [factor(f"{label}: {b}", dec, app, lambda r, b=b: fn(r.get(field, "")) == b) for b in bad]}

    def cvv(self, dec, app):
        return self.states("cvv", cvv_state, ["failed", "not checked"], "CVV result", dec, app)

    def avs(self, dec, app):
        """Address checks are compared only where issuers act on them: US and Canadian cards, and UK account-to-account
        payments. Other UK cards are a last check: the issuer answers, but rarely decides on it."""
        if not self.has("avs"):
            return self.need("a column with the address check (AVS) result")
        if not self.has("country"):
            return self.need("the card's issuing country, because the address check only applies to some countries")
        d, a = [r for r in dec if self.avs_weight(r) == 2], [r for r in app if self.avs_weight(r) == 2]
        out = {"factors": []}
        if d:
            out = self.states("avs", avs_state, ["failed", "partial match", "not checked"], "address check", d, a)
            out["applies_to"] = f"{len(d)} of {len(dec)} declined payments: cards issued in {' and '.join(sorted(self.data.avs_countries))}" + \
                                (", and UK account-to-account payments" if any(iso2(r["country"]) == "GB" for r in d) and "GB" not in self.data.avs_countries else "")
        else:
            out["result"] = "Doesn't apply: none of these are US or Canadian cards, or UK account-to-account payments."
        uk, uk_ok = [r for r in dec if self.avs_weight(r) == 1], [r for r in app if self.avs_weight(r) == 1]
        if uk:
            f = factor("address check (UK cards): failed", uk, uk_ok, lambda r: avs_state(r["avs"]) == "failed")
            out["last_check_uk"] = {"out_of": len(uk), "failed_pct": f["declined_pct"], "failed_pct_on_approved": f["approved_pct"],
                                    "more_common_on_declines": f["likely_factor"],
                                    "read_as": "Weak hint. UK issuers answer the check but don't normally decide on it. Mention it only if nothing else explains the decline."}
        unclear = sum(words(r["avs"]) == "c" for r in d + uk)
        if unclear:
            out["confirm"] = f"{unclear} have AVS code C. Providers define it differently (no match, or not verified), so ask the acquirer."
        return out

    def avs_weight(self, r):
        """2 = compare normally, 1 = last check only, 0 = ignore."""
        c = iso2(r.get("country", ""))
        if c in self.data.avs_countries:
            return 2
        return 0 if c != "GB" else 2 if ACCOUNT_TO_ACCOUNT.search(words(r.get("type", ""))) else 1

    def pin(self, dec, app):
        return self.states("pin", pin_state, ["failed", "not used"], "PIN result", dec, app)

    def threeds(self, dec, app):
        return self.states("threeds", threeds_state, ["failed", "not used"], "3DS result", dec, app)

    def expiry(self, dec, app):
        if not self.has("expiry"):
            return self.need("the card expiry date")
        if all(expired(r) is None for r in dec):
            return self.need("expiry dates in a clear format such as 2027-05 or 05/27")
        return {"factors": [factor("card already expired", dec, app, lambda r: expired(r) is True)]}

    def cross_border(self, dec, app):
        if len(self.has("country", "mcountry")) < 2:
            return self.need("both the card's country and the merchant's country")
        return {"factors": [factor("card country differs from merchant country", dec, app,
                                   lambda r: r["country"] != r["mcountry"] and "(blank)" not in (r["country"], r["mcountry"]))]}

    def busy(self, r):
        return sum(0 <= r["t"] - x["t"] <= DAY for x in self.cards.get(r["card"], ())) >= 4

    def velocity(self, dec, app):
        if self.data.retry_key != "card":
            return self.need("a unique card value")
        # every attempt counts here, so compare over all attempts, not first ones
        key = {(r.get("brand"), r["code"]) for r in dec}
        every = [r for r in self.all if r["bad"] and (r.get("brand"), r["code"]) in key]
        good = [r for r in self.all if not r["bad"] and r.get("brand") in {b for b, _ in key}]
        return {"measured_on": "all attempts", "factors": [factor("4 or more attempts on the card within 24 hours", every, good, self.busy)]}

    def amount(self, dec, app):
        if not self.data.value_ok or len(app) < 20:
            return self.need("amounts in one currency and enough approved payments")
        s = sorted(r["amt"] for r in app)
        lo, hi = s[len(s) // 10], s[9 * len(s) // 10]
        d = sorted(r["amt"] for r in dec)
        return {"median_declined": d[len(d) // 2], "median_approved": s[len(s) // 2], "factors": [
            factor(f"large amount (over {hi:g}, the top 10% of approved)", dec, app, lambda r: r["amt"] > hi),
            factor(f"small amount (under {lo:g}, the bottom 10% of approved)", dec, app, lambda r: r["amt"] < lo)]}

    def stand_out(self, fields, dec, app, top=4):
        out = []
        for f in fields:
            a, b = defaultdict(int), defaultdict(int)
            for r in dec:
                a[r.get(f, "(blank)")] += 1
            for r in app:
                b[r.get(f, "(blank)")] += 1
            if len(set(a) | set(b)) < 2:
                continue
            for v, k in a.items():
                p = by_chance(k, len(dec), b[v], len(app)) * len(set(a) | set(b))     # many values are compared
                if k >= 5 and p < 0.001 and k / len(dec) >= 1.3 * b[v] / max(1, len(app)):
                    out.append({"what": f"{f}: {v}", "declined_pct": pct(k / len(dec)), "approved_pct": pct(b[v] / max(1, len(app))),
                                "payments": k, "likely_factor": True, "p": p})
        out.sort(key=lambda x: (x.pop("p"), -x["payments"]))
        return out[:top]

    def where(self, dec, app):
        f = self.has("merchant", "route", "country", "issuer") + (["issuer"] if self.data.bin_from_mask else [])
        if not f:
            return self.need("merchant, acquirer, country or BIN columns")
        o = self.stand_out(f, dec, app)
        return {"factors": o} if o else {"result": "Spread evenly. No merchant, route, country or BIN stands out.", "factors": []}

    def setup(self, dec, app):
        f = self.has("channel", "type", "funding", "product", "eci")
        if not f:
            return self.need("entry mode or channel, transaction type, debit/credit or product columns")
        o = self.stand_out(f, dec, app)
        missing = [n for k, n in (("channel", "entry mode"), ("type", "transaction type"), ("funding", "debit/credit"),
                                  ("product", "product or instalments")) if k not in f]
        out = {"factors": o} if o else {"result": "No channel, type or card type stands out.", "factors": []}
        return {**out, "not_in_file": missing} if missing else out

    def clock(self, dec, app):
        if not self.data.has_time:
            return self.need("the time of day")
        tag = lambda r: {"hour": f"{int(r['sec'] or 0) % DAY // HOUR:02}:00"}
        o = self.stand_out(["hour"], [tag(r) for r in dec], [tag(r) for r in app], 3)
        return {"factors": o} if o else {"result": "No hour of the day stands out.", "factors": []}

    def advice(self, dec, app):
        if "mac" not in self.data.columns:
            return self.need("the Mastercard merchant advice code")
        c = defaultdict(int)
        for r in dec:
            c[r["mac"] or "(none)"] += 1
        return {"advice_codes": [{"mac": k, "meaning": self.names.get(k, {}).get("meaning", "none given" if k == "(none)" else "unknown"),
                                  "share_pct": pct(v / len(dec))} for k, v in sorted(c.items(), key=lambda x: -x[1])[:6]]}

    def same_payment(self, r):
        return [x for x in self.cards.get(r["card"], ()) if x is not r and x.get("merchant") == r.get("merchant")
                and abs(x["amt"] - r["amt"]) < 0.005 and x["ccy"] == r["ccy"]]

    def related(self, r):
        return {id(x): x for k in ("order", "card") if r[k] for x in self.other.get((k, r[k]), ())
                if abs(x["t"] - r["t"]) <= 30 * DAY}.values()

    def money_moved(self, dec, app):
        if self.data.retry_key != "card":
            return self.need("a unique card value, to find the original payment")
        before = [r for r in dec if any(not x["bad"] and 0 <= r["t"] - x["t"] <= DAY for x in self.same_payment(r))]
        after = [r for r in dec if any(not x["bad"] and 0 < x["t"] - r["t"] <= DAY for x in self.same_payment(r))]
        paid = {id(r): r for r in before + after}.values()
        undone = sum(any(x["undo"] for x in self.related(r)) for r in paid)
        return {"approved_in_the_24_hours_before": len(before), "approved_in_the_24_hours_after": len(after),
                "of_those_with_a_reversal_void_or_refund": undone if self.data.other else "unknown: the file has no reversal rows",
                "approved_with_no_reversal_seen": len(paid) - undone, "out_of": len(dec),
                "read_as": "Approved with no reversal: the customer has probably paid, so don't retry, and check for a double charge. "
                           "Approved and reversed: confirm the reversal completed before charging again. No approved payment: one clean "
                           "retry is reasonable. Only the processor can confirm the final status."}

    def sequence(self, dec, app):
        if self.data.retry_key != "card" and not self.has("order"):
            return self.need("a unique card value or order ID, to find earlier steps")
        ages, late = [], 0
        for r in dec:
            prior = [x for x in self.cards.get(r["card"], ()) if not x["bad"] and x["t"] < r["t"] and x.get("merchant") == r.get("merchant")
                     and (not r["order"] or x["order"] == r["order"])]
            if prior:
                ages.append((r["t"] - prior[-1]["t"]) / DAY)
                late += ages[-1] > 7
        steps = sum(any(x["t"] < r["t"] for x in self.related(r)) for r in dec)
        ages.sort()
        return {"with_an_earlier_approval": len(ages), "median_days_since_it": round(ages[len(ages) // 2], 1) if ages else None,
                "more_than_7_days_after_it": late, "after_a_capture_reversal_or_refund": steps if self.data.other else None, "out_of": len(dec),
                "read_as": "Old approvals suggest the authorization expired. A capture or reversal before the decline suggests steps sent out "
                           "of order. Validity periods vary, so confirm them with the acquirer."}

    def resubmission(self, dec, app):
        if self.data.retry_key != "card":
            return self.need("a unique card value, to find the earlier tries")
        tries, ages, after_ok, codes = [], [], 0, defaultdict(int)
        for r in dec:
            p = [x for x in self.same_payment(r) if x["t"] < r["t"]]
            if p:
                tries.append(len(p))
                ages.append((r["t"] - p[0]["t"]) / DAY)
                after_ok += not p[-1]["bad"]
                if p[-1]["bad"]:
                    codes[p[-1]["code"]] += 1
        ages.sort()
        return {"had_earlier_tries": len(tries), "no_earlier_try_in_file": len(dec) - len(tries), "out_of": len(dec),
                "median_days_since_first_try": round(ages[len(ages) // 2], 1) if ages else None,
                "longest_days_since_first_try": round(ages[-1], 1) if ages else None,
                "most_tries_before_it": max(tries, default=0), "previous_try_was_approved": after_ok,
                "code_on_the_previous_try": dict(sorted(codes.items(), key=lambda x: -x[1])[:5]),
                "read_as": "A long gap since the first try suggests it was sent after the allowed days. A short gap suggests the original "
                           "payment can't be resubmitted at all. The allowed number of days depends on the transaction type, so confirm it "
                           "with the acquirer. With no earlier try in the file, the first one may be older than the export."}

    def retried(self, dec, app):
        if not self.data.retry_key:
            return self.need("a unique card value or order ID")
        nxt = []
        keys = {(r.get("brand"), r["code"], r["mac"] if self.by_mac else None) for r in dec}
        pool = [r for r in self.all if r["bad"] and (r.get("brand"), r["code"], r["mac"] if self.by_mac else None) in keys]
        for r in pool:
            c = r["chain"]
            if c and len(c) > r["step"] + 1:
                nxt.append((c[r["step"] + 1]["t"] - r["t"], c[r["step"] + 1]))
        gaps = sorted(g for g, _ in nxt)
        out = {"declined_attempts": len(pool), "tried_again_unchanged": len(nxt),
               "approved_pct_on_next_try": pct(sum(not x["bad"] for _, x in nxt) / len(nxt)) if nxt else None}
        if nxt and self.data.has_time:
            out["tried_again_within_an_hour"] = sum(g < HOUR for g in gaps)
            out["median_hours_before_next_try"] = round(gaps[len(gaps) // 2] / HOUR, 1)
        return out

    def later(self, r):
        return [x for x in self.cards.get(r["card"], ()) if not x["bad"] and 0 < x["t"] - r["t"] <= 7 * DAY]

    def later_success(self, dec, app):
        if self.data.retry_key != "card":
            return self.need("a unique card value")
        ok = [(r, self.later(r)) for r in dec]
        ok = [(r, x) for r, x in ok if x]
        return {"card_approved_within_7_days": len(ok), "share_pct": pct(len(ok) / len(dec)),
                "of_those_first_for_a_smaller_amount": sum(x[0]["amt"] < r["amt"] - 0.005 for r, x in ok), "out_of": len(dec)}

    def breakdown_05(self, dec, app, done):
        """Put each 05 in the first bucket the data supports, then look at what is left."""
        likely = {f["what"] for c in done.values() for f in c.get("factors", []) if f["likely_factor"]}
        tests = [("CVV failed", "CVV result: failed", lambda r: cvv_state(r.get("cvv", "")) == "failed"),
                 ("card already expired", "card already expired", lambda r: expired(r) is True),
                 ("3DS failed", "3DS result: failed", lambda r: threeds_state(r.get("threeds", "")) == "failed"),
                 ("PIN failed", "PIN result: failed", lambda r: pin_state(r.get("pin", "")) == "failed"),
                 ("address mismatch", "address check: failed",
                  lambda r: self.avs_weight(r) == 2 and avs_state(r.get("avs", "")) == "failed"),
                 ("CVV not sent or not checked", "CVV result: not checked", lambda r: cvv_state(r.get("cvv", "")) == "not checked"),
                 ("no 3DS", "3DS result: not used", lambda r: threeds_state(r.get("threeds", "")) == "not used")]
        left, out = list(dec), []
        for name, key, test in tests:
            if key in likely:
                hit = [r for r in left if test(r)]
                left = [r for r in left if not test(r)]
                out.append({"bucket": name, "payments": len(hit), "share_pct": pct(len(hit) / len(dec))})
        prior = defaultdict(int)
        rest = []
        for r in left:
            p = [x for x in self.cards.get(r["card"], ()) if x["bad"] and 0 < r["t"] - x["t"] <= 7 * DAY and x["code"] not in ("05", "(blank)")]
            if p:
                prior[p[-1]["code"]] += 1
            else:
                rest.append(r)
        if prior:
            out.append({"bucket": "the card was declined in the last 7 days with a more specific code",
                        "payments": sum(prior.values()), "share_pct": pct(sum(prior.values()) / len(dec)), "codes": dict(prior)})
        if done.get("avs", {}).get("last_check_uk", {}).get("more_common_on_declines"):      # only after everything else
            hit = [r for r in rest if self.avs_weight(r) == 1 and avs_state(r.get("avs", "")) == "failed"]
            rest = [r for r in rest if not (self.avs_weight(r) == 1 and avs_state(r.get("avs", "")) == "failed")]
            if hit:
                out.append({"bucket": "UK address mismatch (last check, weak hint)", "payments": len(hit), "share_pct": pct(len(hit) / len(dec))})
        hi = sorted(r["amt"] for r in app)[9 * len(app) // 10] if self.data.value_ok and len(app) >= 20 else None
        tally = {"funds": 0, "fraud": 0, "no sign either way": 0}
        for r in rest:
            later = self.later(r) if self.data.retry_key == "card" else []
            funds = (later and later[0]["amt"] < r["amt"] - 0.005) or (hi is not None and r["amt"] > hi)
            fraud = self.data.retry_key == "card" and self.busy(r) or (
                len(self.has("country", "mcountry")) == 2 and "card country differs from merchant country" in likely and r["country"] != r["mcountry"])
            tally["no sign either way" if bool(funds) == bool(fraud) else "funds" if funds else "fraud"] += 1
        tested = [n for n in ("cvv", "expiry", "threeds", "pin", "avs") if done.get(n, {}).get("possible", True)]
        not_tested = [n for n in ("cvv", "expiry", "threeds", "pin", "avs") if n not in tested]
        return {"explained": out, "left_over": len(rest), "left_over_pct": pct(len(rest) / len(dec)),
                "left_over_value": round(sum(r["amt"] for r in rest)) if self.data.value_ok else None,
                "left_over_signs": tally, "checked": tested, "could_not_check": not_tested,
                "read_as": "What is left over is most likely lack of funds or suspected fraud. That is a conclusion by elimination, not proof, "
                           "and it is weaker when checks are missing. 'funds' means a large amount or a later approval for less. 'fraud' "
                           "means many tries in a day or an unusual cross-border pattern."}

    def run(self, entry, dec, app, all_rows, by_mac=False, is_05=False):
        self.all, self.by_mac = all_rows, by_mac
        done = {name: getattr(self, name)(dec, app) for name in entry["checks"]}
        out = {"likely_factors": [f for c in done.values() for f in c.get("factors", []) if f["likely_factor"]]}
        if is_05:
            out["breakdown_of_05"] = self.breakdown_05(dec, app, done)
        out["checks"] = {k: v for k, v in done.items() if v.get("possible", True)}
        missing = {k: v["needs"] for k, v in done.items() if not v.get("possible", True)}
        if missing:
            out["could_not_check"] = missing
        return out
