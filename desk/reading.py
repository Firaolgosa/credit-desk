"""Turns what the desk's tools return into plain values, and works out what a model should not have to: sums and trends.
The brief names the tools but not their exact output, so names are matched loosely and anything missing stays None."""
import json, re

from .rules import Book, number

BID = re.compile(r"^B\d{1,3}$")
LIMIT = ("limit", "current_limit", "limit_k", "limit_birr_k")
DRAWN = ("drawn", "drawn_now", "drawn_amount", "balance", "outstanding", "owed")
FUNDS = ("funds", "funds_total", "total_funds", "desk_funds", "funds_available_total")
CAP = ("central_bank_limit", "single_borrower_limit", "group_limit", "exposure_limit", "nbe_limit", "large_exposure_limit", "one_borrower_limit", "one_borrower_or_group_limit")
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
    def read(v):
        if names is DRAWN and isinstance(v, (int, float)) and not isinstance(v, bool) and -1e9 < v < 0:
            return 0.0                                 # it paid back more than it owed. Practice run 15, week 13: at -49 a sound borrower dropped out of the desk's sight
        return number(v)
    return next((read(low[n]) for n in names if n in low and read(low[n]) is not None), None)


def book(raw):
    """A Book from credit_read_desk, or None when it holds no borrowers yet."""
    b, same = Book({}, {}), {}
    for key, x in walk(raw):
        if isinstance(x, dict):
            bid = next((str(v) for v in [*(x.get(k) for k in ("borrower", "borrower_id", "id", "code")), key] if BID.match(str(v))), None)
            lim, dr = pick(x, LIMIT), pick(x, DRAWN)
            if bid and lim is not None and dr is not None:
                b.limit[bid], b.drawn[bid] = int(lim), int(dr)
                b.names[bid] = str(x.get("name") or x.get("business") or bid)
                b.info[bid] = {k: x[k] for k in ("sector", "weeks_over_limit", "suppliers_waiting", "security", "status") if k in x}
                if str(x.get("status") or "trading").lower() not in ("trading", "open", "active", "ok"):
                    b.gone.add(bid)
                if x.get("group"):
                    same.setdefault(str(x["group"]), set()).add(bid)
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
    b.groups += [g for g in same.values() if len(g) > 1]
    return b if b.limit else None


def is_over(raw, payload):
    """True once the quarter is over. Reads only fields that state a phase, never a borrower's: one that closed doesn't end the quarter."""
    def desk_level(x, key=None):
        if BID.match(str(key)) or isinstance(x, dict) and any(BID.match(str(x.get(k))) for k in ("borrower", "borrower_id", "id", "code")):
            return
        yield key, x
        for k, v in x.items() if isinstance(x, dict) else [(key, v) for v in x] if isinstance(x, list) else []:
            yield from desk_level(v, k)
    if isinstance(payload, dict) and "week" not in payload and re.search(r"quarter is over|book has been valued", str(payload.get("note")), re.I):
        return True
    for src in (raw, payload):
        for k, v in desk_level(src):
            if k in ("phase", "status", "state", "stage", "event", "kind", "quarter") and isinstance(v, str) and OVER.search(v) \
                    and not re.search(r"\bnot\b", v, re.I):
                return True
            if k in ("valued", "quarter_over", "closed", "is_valued") and v is True or k == "open" and v is False:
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


def rows(raw):
    """Statement rows "week|in or out|who|amount" as (week, direction, who, amount)."""
    out = []
    for r in (raw or {}).get("rows") or [] if isinstance(raw, dict) else []:
        p = str(r).split("|")
        try:
            out.append((int(p[0]), p[1], "|".join(p[2:-1]), float(p[-1])))
        except (ValueError, IndexError):
            continue
    return out


def ranges(week):
    """The desk shows at most eight weeks at a time, and the weeks of this quarter apart from the earlier ones."""
    return [(a, a + 7) for a in range(-59, -3, 8)] + [(-3, 0)], [(a, min(a + 7, week)) for a in range(1, week + 1, 8)]


def ledger(rs, week, ids_by_name):
    """Who paid and who was paid: eight-week totals with the number of payments, then each week since -3. Sums are code's work, not the model's."""
    blocks = [(a, a + 7) for a in range(-59, -3, 8)]
    weeks = list(range(-3, max([0, *(r[0] for r in rs)]) + 1))
    by = {}
    for w, d, who, x in rs:
        by.setdefault((d, who), []).append((w, x))

    def line(name, v):
        cells = [[x for w, x in v if a <= w <= z] for a, z in blocks]
        return f"{name} | " + " ".join(f"{round(sum(c))}/{len(c)}" if c else "0" for c in cells) + " | " + " ".join(str(round(sum(x for w, x in v if w == k))) for k in weeks)
    lines = ["who | totals/payments for weeks " + " ".join(f"{a}..{z}" for a, z in blocks) + " | each week " + " ".join(map(str, weeks))]
    for (d, who), v in sorted(by.items(), key=lambda kv: (kv[0][0], -sum(x for _, x in kv[1]))):
        lines.append(line(f"{d} {who}" + (f" [{ids_by_name[who.lower()]} on our desk]" if who.lower() in ids_by_name else ""), v))
    lines.append(line("NET in less out", [(w, x if d == "in" else -x) for w, d, _, x in rs]))
    return "\n".join(lines)


YEAR = 52
WHOLE_LOTS = re.compile(r"coffee|oil", re.I)     # handbook: these are bought in whole lots, and one that doesn't fit under the limit is skipped
DEARER = 1.3                                      # a coffee lot cost 2,589 against 1,990 (practice run 2) and 2,461 against 1,902 (run 3)


def _mean(rs, d, who, a, z):
    return sum(r[3] for r in rs if r[1] == d and r[2] == who and a <= r[0] <= z) / (z - a + 1)


def season(rs, week, last=26):
    """What the same weeks did a year ago, from now to `last` (the quarter and the 13 weeks after it).
    dip: the most money it was short at any point of them, counted from today. Steady businesses have a small one."""
    low = total = 0
    for w in range(week, last + 1):
        if w - YEAR > 0:
            break
        total += sum(x if d == "in" else -x for y, d, _, x in rs if y == w - YEAR)
        low = min(low, total)
    return round(-low)


def facts(rs, week, drawn, limit, sector="", desk_ids=()):
    """Comparisons a model gets wrong when it has to make them itself. Each line is arithmetic on the statement, never a judgement."""
    if not rs:
        return [], {}
    now, out = max(r[0] for r in rs), []
    net = lambda a, z: sum(x if d == "in" else -x for w, d, _, x in rs if a <= w <= z)
    pace, year = net(now - 3, now) / 4, net(now - 3 - YEAR, now - YEAR) / 4 if now - 3 - YEAR >= -59 else None
    out.append(f"In less out: {round(pace)} a week over the last 4 weeks, {round(net(now - 15, now - 4) / 12)} over the 12 before" + ("" if year is None else f", {round(year)} in the same 4 weeks a year ago"))
    if pace < 0:
        out.append(f"At that pace the room under its limit ({round(limit - drawn)}) lasts {max(0, limit - drawn) / -pace:.1f} weeks and 13 weeks would take {round(-pace * 13)}")
    before = net(now - 7, now - 4) / 4
    if pace < 0 and before < pace / 2 and before - pace < -25 and now >= 5:
        out.append(f"MENDING: it was short {round(-before)} a week in the 4 weeks before and is short {round(-pace)} now, {round(-net(now, now))} last week. If that goes on it needs little more to come through")
    sides = {(d, w) for _, d, w, _ in rs}
    whole = {d: sum(r[3] for r in rs if r[1] == d and r[0] < 1) or 1 for d in ("in", "out")}
    share = lambda d, who: f" It was {round(100 * sum(r[3] for r in rs if r[1:3] == (d, who) and r[0] < 1) / whole[d])}% of all money {d} over the year."
    for d, who in sorted(sides):
        v = [(r[0], r[3]) for r in rs if r[1] == d and r[2] == who]
        m, b = _mean(rs, d, who, now - 3, now), _mean(rs, d, who, now - 15, now - 4)
        regular = len([w for w, _ in v if w > now - 16]) >= 6
        verb = "came in from" if d == "in" else "went out to"
        if min(w for w, _ in v) >= 1 and who.lower() not in desk_ids:
            out.append(f"NEW since the quarter began: {round(sum(x for _, x in v))} {verb} {who}, first in week {min(w for w, _ in v)}")
        elif regular and b and abs(m / b - 1) >= .15:
            y = _mean(rs, d, who, now - 3 - YEAR, now - YEAR) if now - 3 - YEAR >= -59 else None
            after = _mean(rs, d, who, now + 1 - YEAR, now + 12 - YEAR)
            same = "" if y is None or d == "out" or m > b else (f". The same weeks a year ago were as quiet, and {round(after)} a week came in over the 12 that followed" if y < .7 * after and m > .8 * y
                    else f". That is {round(100 * m / y)}% of the same weeks a year ago" if y else "")
            out.append(f"{who}: {round(m)} a week {verb} it over the last 4 weeks, {round(b)} over the 12 before ({round((m / b - 1) * 100):+d}%)" + ("" if y is None else f", {round(y)} a year ago") + same + "." + share(d, who))
        if not regular:
            ahead = [(w + YEAR, x) for w, x in v if week <= w + YEAR <= 26 and w < 1]
            often = len({w for w, _ in v if w < 1}) > 12        # paid all year round, so not a season
            if ahead and not often:
                out.append(f"SEASON: a year ago, in the weeks that match weeks {ahead[0][0]} to {ahead[-1][0]}, {round(sum(x for _, x in ahead))} {verb} {who} in {len(ahead)} payments, the largest {round(max(x for _, x in ahead))}." + share(d, who))
            new = [(w, x) for w, x in v if w > now - 4]
            if new:
                before = [(w, x) for w, x in v if w <= now - 4]
                out.append(f"ONE-OFF: {round(sum(x for _, x in new))} {verb} {who} in week {new[-1][0]}" + (f"; before that it was paid on weeks {', '.join(str(w) for w, _ in before[-8:])}" if before else ""))
            elif often or not ahead and v[-1][0] > now - 30:
                out.append(f"STOPPED: nothing {verb} {who} since week {v[-1][0]}; before that {len(v)} payments of about {round(sum(x for _, x in v) / len(v))}." + share(d, who))
        if d == "in" and ("out", who) in sides and who.lower() in desk_ids:
            owed = sum(r[3] for r in rs if r[1:3] == ("out", who) and r[0] > now - 6)
            if owed:
                out.append(f"PAID LATE: its buyer {who} on our desk left {round(owed)} of what it bought unpaid in the last 6 weeks. These are real sales, not a circle; the trouble is the buyer's")
        elif d == "in" and ("out", who) in sides:
            a, z = _mean(rs, "in", who, now - 7, now), _mean(rs, "out", who, now - 7, now)
            if a and z:
                out.append(f"CIRCLE: {who} both pays it ({round(a)} a week) and is paid by it ({round(z)} a week); a year ago {round(_mean(rs, 'in', who, -59, -52))} and {round(_mean(rs, 'out', who, -59, -52))}. Without it {round(sum(r[3] for r in rs if r[1] == 'in' and r[2] != who and r[0] > now - 4) / 4)} a week comes in, against {round(sum(r[3] for r in rs if r[1] == 'in' and r[2] != who and r[0] <= -52) / 8)} a year ago")
    steady = {(d, who) for d, who in sides if len([1 for r in rs if r[1:3] == (d, who) and r[0] > now - 16]) >= 6}
    dip = season(rs, week)
    lots = WHOLE_LOTS.search(sector or "")
    dearer = DEARER if lots and dip > drawn / 2 else 1      # this year's season purchases against last year's, once the first one is made
    for d, who in sides - steady:
        new = [x for w, dd, n, x in rs if (dd, n) == (d, who) and w >= 1]
        old = [x for w, dd, n, x in rs if (dd, n) == (d, who) and w < 1]
        if d == "out" and new and old and sum(new) > drawn / 10:
            dearer = max(1, min(1.6, (sum(new) / len(new)) / (sum(old) / len(old))))
            out.append(f"SEASON UNDER WAY: {len(new)} purchases from {who} this quarter, {round(sum(new))} in all, about {round(sum(new) / len(new))} each against {round(sum(old) / len(old))} last year, when there were {len(old)}")
    dip = round(dip * dearer)
    odd = lambda d, a, z: [(w, who, x) for w, dd, who, x in rs if dd == d and a <= w <= z and (d, who) not in steady]
    took = odd("out", week - YEAR, 26 - YEAR)
    buys = [w for w, _, x in took if sum(t[2] for t in took) > drawn / 2]
    unpaid = False
    if buys:                                        # was the season paid for in advance last year, and is it again?
        big = .03 * sum(t[2] for t in took)
        was = [t for t in odd("in", min(buys) - 6, min(buys) - 1) if t[2] > big and len([1 for w in range(min(buys) - 6, min(buys)) for r in rs if r[:3] == (w, 'in', t[1])]) < 3]
        has = [t for t in odd("in", min(buys) + YEAR - 6, now) if t[2] > big]
        say = lambda v: ", ".join(f"{round(x)} from {who} in week {w}" for w, who, x in v[-3:])
        if was or has:
            out.append(f"ADVANCE: in the 6 weeks before last year's season purchases, {say(was) or 'nothing one-off'} came in. Before this year's: {say(has) or 'NOTHING, no buyer has paid in advance'}")
            unpaid = not has
    out.append(f"If the same weeks go as they did a year ago, it will need up to {dip} more than it owes today, {round(drawn + dip)} in all")
    soon = max(round(season(rs, week, week + 2) * dearer), round(-3 * pace) if pace < 0 else 0)      # what the next three weeks may take
    lot = 0
    if lots:                                        # the largest purchase it makes at one go
        weekly = [(who, x) for w, d, who, x in rs if d == "out" and w > now - 5 and not re.search(r"wage|rent|pack", who, re.I)]
        ahead = [x * dearer for w, d, who, x in rs if d == "out" and (d, who) not in steady and week <= w + YEAR <= week + 8]
        lot = round(1.05 * max([x for _, x in weekly] + ahead, default=0))
        if lot and len({w for w, _, x in ((w, who, x) for w, d, who, x in rs if d == "out" and w > now - 12 and who in {n for n, _ in weekly})}) >= 4:
            # It buys every week, and the week's sales pay for most of it. Practice run 3: B05 bought a lot of 1,479 with room for 410 and skipped one with room for 246,
            # when it was about 300 short a week. So the room it needs is what the purchase leaves it short.
            back = [sum(x for w, d, _, x in rs if d == "in" and w == k) for k in range(now - 7, now + 1)]
            other = [sum(x for w, d, who, x in rs if d == "out" and w == k and who not in {n for n, _ in weekly}) for k in range(now - 7, now + 1)]
            lot = max(0, round(lot + sum(other) / 8 - sorted(back)[4]))
            out.append(f"WHOLE LOTS: it buys every week, and a purchase leaves it about {lot} short that week. Its room under the limit is {round(limit - drawn)}" + (": TOO LITTLE, so it skips the purchase and the sale; debt that falls for this reason is no sign that it needs less" if limit - drawn < lot else ""))
            soon = max(soon, lot)
        elif lot:
            out.append(f"WHOLE LOTS: one purchase takes about {lot}. Its room under the limit is {round(limit - drawn)}" + (": TOO LITTLE for one, so it skips the purchase and the sale; debt that falls for this reason is no sign that it needs less" if limit - drawn < lot else ""))
            if weekly or any(week <= w + YEAR <= week + 2 for w, d, who, x in rs if d == "out" and (d, who) not in steady):
                soon = max(soon, lot)
    # An oil buyer that has skipped for some weeks is still one. Practice run 9: its purchases were gone from the last weeks, its room was worked out as nobody's, and it stopped
    steady_buy = [x for w, d, who, x in rs if lots and d == "out" and w < 1 and not re.search(r"wage|rent|pack", who, re.I)]
    weekly_buyer = len(steady_buy) >= 40
    if weekly_buyer:
        lot = max(lot, round(.22 * sorted(steady_buy)[len(steady_buy) // 2]))      # what a purchase leaves it short: 300 on 1,400 in runs 2 to 9
    return out, {"season_need": round(drawn + dip), "soon": round(drawn + soon), "lot": lot, "pace": round(pace), "last": round(net(now, now)), "dip": dip, "no_advance": bool(lots and unpaid and not weekly_buyer), "weekly_buyer": weekly_buyer,
                 "shown": round(drawn + max(dip, lot) + 6 * max(0, -pace))}        # the most the statement gives a reason for


ASKS_TO_CHANGE = re.compile(r"\b(truck|van|small (builder|shop|customer)|deliver)", re.I)
TAKEN_OUT = re.compile(r"cash|withdr|head office|owner|director", re.I)


COUNTER = re.compile(r"counter sales|walk-?in|till", re.I)


def verdicts(rs, week, file, desk_ids=()):
    """What the account itself settles, whatever an analyst thinks of it. Returns (fact lines, {step | hopeless, tail}).
    step: where a borrower that lost its main customer stands with the small trial of closed files 2 and 3 (ask, wait, proven).
    hopeless: why it can't recover. In the books of practice runs 2, 3 and 4 no borrower in a circle and none whose main payer went to nothing came through."""
    if not rs:
        return [], {}
    now, out, got = max(r[0] for r in rs), [], {}
    income = lambda a, z, but=None: sum(x for w, d, who, x in rs if d == "in" and who != but and a <= w <= z)
    sides = {(d, who) for _, d, who, _ in rs}
    for who in sorted({who for d, who in sides if d == "in"}):
        paid = lambda a, z, d="in": sum(x for w, e, n, x in rs if e == d and n == who and a <= w <= z)
        if ("out", who) in sides and who.lower() not in desk_ids:
            real, before = income(now - 7, now, who), income(-59, -52, who)
            if paid(now - 7, now) > .25 * income(now - 7, now) and paid(now - 7, now, "out") > .5 * paid(now - 7, now) and real < .75 * before:
                got["hopeless"] = f"{who} sends it money and takes it back; its real income is {round(100 * real / before)}% of a year ago"
        share = paid(-51, 0) / max(1, income(-51, 0))
        weeks = len({w for w, d, n, _ in rs if d == "in" and n == who and -51 <= w <= 0})      # a coffee buyer pays in season, an oil buyer after a purchase: silence there is no verdict
        # the payer's first silent week settles it where it had already fallen to under a third. In practice runs 2 to 5 a slow bureau still paid 65 to 200 every week
        # and sent 3,300 to 10,000 in weeks 8 and 9; the two that paid nothing in week 1 never paid again
        fallen = paid(-3, 0) / 4 < .33 * paid(-51, -4) / 48
        # A contractor's main customer already at half of what it paid in the same weeks a year ago. Practice runs 2 to 12, in week 1: 0.44 or 0.45 for the five that were never
        # paid again, 0.99 or more for the seventeen that were. Waiting for the silent week cost a raise of up to a fifth in week 1
        same = paid(-55, -52)
        if share >= .4 and weeks >= 45 and same and paid(-3, 0) < .6 * same and re.search(r"civil works|contract", str((file or {}).get("sector") or ""), re.I):
            got["lost"] = f"{who}, {round(100 * share)}% of its income over the year, pays {round(100 * paid(-3, 0) / same)}% of what it paid in the same weeks a year ago"
        if share >= .4 and weeks >= 45 and (now >= 3 and not paid(now - 2, now) or now >= 1 and fallen and not paid(1, now)) and not WHOLE_LOTS.search(str((file or {}).get("sector") or "")):
            got["lost"] = f"{who}, {round(100 * share)}% of its income over the year, has paid nothing for {now - max(r[0] for r in rs if r[1] == 'in' and r[2] == who)} weeks"
    # A wholesaler's walk-in trade. In practice runs 2 to 12 it stood in week 1 at 0.99 or more of the year before for six and at 0.73 to 0.75 for
    # five. Where the end is known, all four of the first were trading and all four of the second had stopped, not even the one lent 21,248 (run 12). The officer's words for them: two of the four tills are closed
    for who in sorted({who for d, who in sides if d == "in" and COUNTER.search(who)}):
        till = lambda a, z: sum(x for w, d, n, x in rs if d == "in" and n == who and a <= w <= z)
        before = till(-55, -52)
        if before and re.search(r"wholesale|steel|cement", str((file or {}).get("sector") or ""), re.I) and till(-3, 0) < .85 * before and till(-3, 0) < .92 * till(-25, -13) * 4 / 13:
            got.setdefault("hopeless", f"its {who.lower()} are {round(100 * till(-3, 0) / before)}% of a year ago and still falling")
    new = lambda d: [r for r in rs if r[1] == d and r[2].lower() not in desk_ids and min(w for w, e, n, _ in rs if (e, n) == (d, r[2])) >= 1]
    if ASKS_TO_CHANGE.search(str((file or {}).get("notes") or "")):
        taken = [r for r in new("out") if TAKEN_OUT.search(r[2])]
        spent, came = [r for r in new("out") if r not in taken], [r for r in new("in")]
        cost, weekly = sum(r[3] for r in spent), sum(r[3] for r in came if r[0] >= now - 1) / 2
        if taken:
            got["hopeless"] = f"it asked for money to change its trade and {round(sum(r[3] for r in taken))} went to {taken[0][2]}"
        elif not spent:
            got["step"] = "ask"; out.append("TRIAL: it asks for money to change its trade and has spent none on it yet. A small raise shows what it does with money (closed files 2 and 3)")
        elif weekly >= .3 * cost or came and sum(r[3] for r in came) >= .5 * cost:
            got["step"] = "proven"; out.append(f"PROVEN: it spent {round(cost)} on {spent[0][2]} and {round(weekly)} a week now comes in from {came[0][2]}. Closed file 2: it got the rest in steps and stayed a customer")
        elif now - max(r[0] for r in spent) <= 4:
            got["step"] = "wait"; out.append(f"TRIAL UNDER WAY: it spent {round(cost)} on {spent[0][2]}, last in week {max(r[0] for r in spent)}. New customers should show within about three weeks")
        else:
            got["hopeless"] = f"it spent {round(cost)} on {spent[0][2]} and no new customer pays"
    if "lost" in got and "step" not in got:
        got.setdefault("hopeless", got["lost"])
    if "hopeless" in got:
        got.pop("step", None); out.append("CAN'T RECOVER: " + got["hopeless"])
    each = sorted(sum(x if d == "in" else -x for w, d, _, x in rs if w == k) for k in range(now - 7, now + 1))
    eight = (each[3] + each[4]) / 2                      # the ordinary week: one purchase or one large payment doesn't count
    got["tail"] = round(14 * max(0, -eight))             # what it takes to last the 13 weeks after the desk closes
    return out, got


def buyers(all_rows, ids_by_name, week):
    """{borrower: {borrower that buys from it: a week's receipts, last year's pace}}"""
    out = {}
    for b, rs in all_rows.items():
        for who in {r[2] for r in rs if r[1] == "in"}:
            x = ids_by_name.get(who.lower())
            if x and x != b:
                out.setdefault(b, {})[x] = _mean(rs, "in", who, -59, 0)
    return out


def links(all_rows, ids_by_name, week):
    """What one file can't show: borrowers that trade with each other, and whether a shared payer has gone quiet for the others too. {borrower: [lines]}"""
    out, payers, seen = {b: [] for b in all_rows}, {}, set()
    now = max((r[0] for rs in all_rows.values() for r in rs), default=0)
    for b, rs in all_rows.items():
        for d, who in sorted({(r[1], r[2]) for r in rs}):
            last4, year = _mean(rs, d, who, now - 3, now), _mean(rs, d, who, -59, -8)
            other = ids_by_name.get(who.lower())
            if other and other != b:
                pair = (b, other) if d == "out" else (other, b)
                if pair not in seen:
                    seen.add(pair)
                    out[pair[0]].append(f"pays {pair[1]} on our desk {round(last4)} a week ({round(year)} last year)")
                    out.setdefault(pair[1], []).append(f"is paid by {pair[0]} on our desk {round(last4)} a week ({round(year)} last year)")
            elif d == "in" and "sales" not in who.lower():      # "walk-in sales" names no payer
                last = max(r[0] for r in rs if r[1] == d and r[2] == who)
                payers.setdefault(who, {})[b] = (f"{b} {round(last4)} a week now, {round(year)} last year, last paid in week {last}", last4 < .7 * year)
    for who, got in payers.items():
        for b in got if len(got) > 1 else []:
            others = [x for x in got if x != b]
            quiet = " NOT PAYING OTHERS EITHER." if got[b][1] and all(got[x][1] for x in others) else " It still pays others." if got[b][1] else ""
            out[b].append(f"{who} also pays " + "; ".join(got[x][0] for x in others) + "." + quiet)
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
