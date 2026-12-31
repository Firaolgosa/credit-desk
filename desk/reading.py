"""Turns what the desk's tools return into plain values, and works out what a model should not have to: sums and trends.
The brief names the tools but not their exact output, so names are matched loosely and anything missing stays None."""
import json, re

from .rules import Book, number

BID = re.compile(r"^B\d{1,3}$")
LIMIT = ("limit", "current_limit", "limit_k", "limit_birr_k")
DRAWN = ("drawn", "drawn_now", "drawn_amount", "balance", "outstanding", "owed")
FUNDS = ("funds", "funds_total", "total_funds", "desk_funds", "funds_available_total")
CAP = ("central_bank_limit", "single_borrower_limit", "group_limit", "exposure_limit", "nbe_limit", "large_exposure_limit", "one_borrower_limit")
OVER = re.compile(r"\b(closed|valued|valuation|over|ended|finished|complete)\b", re.I)


def walk(x, key=None):
    yield key, x
    if isinstance(x, dict):
        for k, v in x.items():
            yield from walk(v, k)
    elif isinstance(x, list):
        for v in x:
            yield from walk(v, key)


def pick(d, names):
    low = {str(k).lower(): v for k, v in d.items()}
    return next((number(low[n]) for n in names if n in low and number(low[n]) is not None), None)


def book(raw):
    """A Book from credit_read_desk, or None when it holds no borrowers yet."""
    b = Book({}, {})
    for key, x in walk(raw):
        if isinstance(x, dict):
            bid = next((str(v) for v in [*(x.get(k) for k in ("borrower", "borrower_id", "id", "code")), key] if BID.match(str(v))), None)
            lim, dr = pick(x, LIMIT), pick(x, DRAWN)
            if bid and lim is not None and dr is not None:
                b.limit[bid], b.drawn[bid] = int(lim), int(dr)
                b.names[bid] = str(x.get("name") or x.get("business") or bid)
            elif str(key).lower() == "funds" and b.funds is None:
                b.funds = pick(x, ("total", "funds", "amount", "limit", "quarter"))
            if b.funds is None:
                b.funds = pick(x, FUNDS)
            if b.cap is None:
                b.cap = pick(x, CAP)
            if b.week is None and number(x.get("week")) is not None:
                b.week = int(number(x["week"]))
            if isinstance(x.get("groups"), (list, dict)):
                for g in (x["groups"].values() if isinstance(x["groups"], dict) else x["groups"]):
                    ids = {str(v) for _, v in walk(g) if BID.match(str(v))}
                    if len(ids) > 1:
                        b.groups.append(ids)
    return b if b.limit else None


def is_over(raw, payload):
    """True once the quarter is over. Reads only fields that state a phase, never a borrower's: one that closed doesn't end the quarter."""
    def desk_level(x, key=None):
        if BID.match(str(key)) or isinstance(x, dict) and any(BID.match(str(x.get(k))) for k in ("borrower", "borrower_id", "id", "code")):
            return
        yield key, x
        for k, v in x.items() if isinstance(x, dict) else [(key, v) for v in x] if isinstance(x, list) else []:
            yield from desk_level(v, k)
    for src in (raw, payload):
        for k, v in desk_level(src):
            if k in ("phase", "status", "state", "stage", "event", "kind", "quarter") and isinstance(v, str) and OVER.search(v) \
                    and not re.search(r"\bnot\b", v, re.I):
                return True
            if k in ("valued", "quarter_over", "closed", "is_valued") and v is True:
                return True
    return False


def stopped(raw, ids):
    """Which borrowers stopped trading, from the valued desk: {id: True|False|None}. None means the desk doesn't say."""
    out = {b: None for b in ids}
    for key, x in walk(raw):
        if isinstance(x, dict):
            bid = next((str(v) for v in [*(x.get(k) for k in ("borrower", "borrower_id", "id")), key] if BID.match(str(v))), None)
            if bid in out:
                for k, v in x.items():
                    k = str(k).lower()
                    if k in ("stopped", "stopped_trading", "failed") and isinstance(v, bool):
                        out[bid] = v
                    elif k in ("trading", "still_trading") and isinstance(v, bool):
                        out[bid] = not v
                    elif k in ("status", "state", "outcome") and isinstance(v, str):
                        out[bid] = bool(re.search(r"stopp|fail|closed|insolv|default", v, re.I))
        elif isinstance(x, list) and re.search(r"stopped|failed", str(key), re.I):
            for v in x:
                if str(v) in out:
                    out[str(v)] = True
    if any(out.values()) and None in out.values():       # the desk lists only those that stopped
        out = {b: bool(v) for b, v in out.items()}
    return out


def signals(raw):
    """For each numeric column of the weekly rows: the first four weeks, the last four, and the last one."""
    out = {}
    for key, x in walk(raw):
        if isinstance(x, list) and len(x) >= 4 and all(isinstance(r, dict) for r in x):
            for c in x[0]:
                v = [number(str(r.get(c)).lstrip("-")) for r in x]
                sign = [-1 if str(r.get(c)).startswith("-") else 1 for r in x]
                if c.lower() in ("week", "date", "id") or None in v:
                    continue
                v = [a * s for a, s in zip(v, sign)]
                out[c] = {"first4_avg": round(sum(v[:4]) / 4), "last4_avg": round(sum(v[-4:]) / 4), "last": round(v[-1]), "rows": len(v)}
    return out


def clip(x, n):
    """Compact text of at most n characters. The start holds the headings and the end the newest weeks, so the middle goes."""
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(s) <= n:
        return s
    return s[:n // 3] + f" …[{len(s) - n} characters left out]… " + s[-(n - n // 3):]


def outlook_args(schema, chances):
    """Shape the chances the way this run's credit_file_outlook asks for them."""
    props = (schema or {}).get("properties") or {}
    ids = [p for p in props if BID.match(p)]
    if ids:
        return {b: chances[b] for b in ids if b in chances}
    for name, p in props.items():
        kinds = [p, *(p.get("anyOf") or [])]
        for q in kinds:
            if q.get("type") == "array":
                item = q.get("items") or {}
                item = (schema.get("$defs") or {}).get(str(item.get("$ref", "")).split("/")[-1], item)
                f = item.get("properties") or {}
                b = next((k for k in f if "borrower" in k or k == "id"), "borrower")
                c = next((k for k in f if k != b and f[k].get("type") in ("number", "integer")), "percent")
                return {name: [{b: k, c: v} for k, v in chances.items()]}
            if q.get("type") == "object" or "additionalProperties" in q:
                return {name: dict(chances)}
    if "borrower" in props or "borrower_id" in props:
        return None                                  # one call for each borrower
    return {"chances": dict(chances)}
