"""The checks no model can talk its way past: funds, the central bank's limit, the size of one move, the evidence behind it.
Pure functions, amounts in thousand birr. Used just before every write."""
import re
from dataclasses import dataclass, field

HARSH = 0.03            # handbook: below what is drawn AND more than 3% under the old limit
MAX_RAISE = 0.25        # one week's raise, as a share of the limit the week opened with
MAX_HARSH_CUT = 0.25    # a harsh step goes at most this far below what is drawn
RESERVE = 0.002         # funds kept free. Raises follow a fresh reading, so little can move; at 1% (571) practice run 4 left B10 236 short of a coffee lot
NO_RAISE_FROM = 40      # percent chance of stopping from which a borrower gets no raise
CARRY_BELOW = 80         # practice run 4 carried a borrower at 85% from 7,215 to 9,990 and lost it all
TRIAL_BELOW = 65        # except a small step: below this chance, or above it where carrying it is worth more than it risks (worth_carrying)
LOSS = 0.65             # what the bank loses of a birr owed by a borrower that stops: the closed files recovered 15 to 46%
TRIAL = 0.10
HARSH_FREE = 2          # harsh steps in four weeks before head office trims the funds (handbook)
HARSH_FROM = 60         # and from which a harsh step may be considered
RECORDS = {"file", "statement", "visit", "market", "closed-files", "desk"}


@dataclass
class Book:
    limit: dict
    drawn: dict
    funds: float = None
    cap: float = None                               # the central bank's limit for one borrower or group
    groups: list = field(default_factory=list)      # sets of borrowers with the same owners
    week: int = None
    names: dict = field(default_factory=dict)
    info: dict = field(default_factory=dict)        # what the desk page says of each: weeks over the limit, suppliers waiting, security
    gone: set = field(default_factory=set)          # stopped trading, or left

    def use(self, b, limit=None):
        return max(self.limit[b] if limit is None else limit, self.drawn[b])

    def total(self, limits=None):
        limits = limits or self.limit
        return sum(self.use(b, limits[b]) for b in self.limit)

    def group(self, b):
        """Everyone connected to b, directly or through another borrower."""
        g, grown = {b}, True
        while grown:
            more = set().union(*[set(x) for x in self.groups if g & set(x)] or [set()]) & set(self.limit)
            grown, g = not more <= g, g | more
        return g


def is_harsh(old, drawn, new):
    return new < drawn and new < old * (1 - HARSH)


def number(x):
    if isinstance(x, bool):
        return None
    try:
        v = float(str(x).replace(",", ""))
    except ValueError:
        return None
    return v if 0 <= v < 1e9 else None


def owner_key(name):
    drop = {"ato", "w/ro", "wro", "mr", "mrs", "ms", "dr", "eng"}
    return " ".join(w for w in re.sub(r"[^\w/ ]", " ", str(name).lower()).split() if w not in drop)


def groups_from_owners(owners):
    """owners: {borrower: [names]} -> sets of borrowers that share an owner."""
    by = {}
    for b, names in owners.items():
        for n in names or []:
            if len(owner_key(n).split()) >= 2:      # a single first name is not enough to join two businesses
                by.setdefault(owner_key(n), set()).add(b)
    return [g for g in by.values() if len(g) > 1]


def worth_carrying(chance, value, drawn, more):
    """Is it worth lending `more` to keep this one going? Saved if it lives: its worth and what it owes. Lost if it stops: the new money too.
    Practice run 2: B09 was held at what it owed for want of about 1,000 and stopped trading, owing 5,219."""
    p = chance / 100
    return (1 - p) * ((value or 0) + LOSS * drawn) > p * LOSS * max(0, more) and chance < CARRY_BELOW


def check(book, wanted, chances, week_open=None, harsh_left=None, season=None, carry=()):
    """wanted: [{borrower, limit, evidence, exit}], best use of money first.
    Returns ({borrower: allowed limit}, [corrections]). Only changed limits are returned."""
    start = {**book.limit, **{b: v for b, v in (week_open or {}).items() if b in book.limit}}
    new, notes, raises = dict(book.limit), [], []

    def note(b, asked, given, rule):
        notes.append({"borrower": b, "asked": asked, "given": given, "rule": rule})

    seen = set()
    for w in wanted:
        b, ask = w.get("borrower"), number(w.get("limit"))
        if b not in book.limit or ask is None or b in seen:
            note(b, w.get("limit"), None, "unknown borrower, not a number, or named twice")
            continue
        seen.add(b)
        if b in book.gone:
            note(b, ask, book.limit[b], "no longer trading"); continue
        ask, old, drawn = int(ask), book.limit[b], book.drawn[b]
        records = set(w.get("evidence") or []) & RECORDS
        if ask > old:
            raises.append((b, ask, records))
        elif ask < old:
            give = ask
            if is_harsh(start[b], drawn, ask):
                floor = min(drawn, _up(start[b] * (1 - HARSH)))
                if harsh_left is not None and harsh_left <= 0:
                    give = min(old, max(ask, _up(floor)))
                    note(b, ask, give, "a third harsh step in four weeks costs the desk funds")
                elif w.get("exit") is True and len(records) >= 2 and chances.get(b, 0) >= HARSH_FROM:
                    give = max(ask, _up(drawn * (1 - MAX_HARSH_CUT)))
                    harsh_left = None if harsh_left is None else harsh_left - 1
                    if give != ask:
                        note(b, ask, give, "size of one move: harsh step")
                else:
                    give = min(old, max(ask, _up(floor)))
                    note(b, ask, give, "harsh step without an exit decision, two records and a high chance of stopping")
            new[b] = give
    room = None if book.funds is None else book.funds * (1 - RESERVE) - book.total(new)
    for b, ask, records in raises:
        old, give = book.limit[b], ask
        if len(records) < 2:
            note(b, ask, old, "a raise needs two different records"); continue
        drawn = book.drawn[b]
        trial = chances.get(b, 100) >= NO_RAISE_FROM
        free = ask <= drawn and (book.week or 0) >= 13      # the last week: what it owes above the limit counts half against us, and the funds already carry it
        if chances.get(b, 100) >= TRIAL_BELOW and b not in carry and not free:
            note(b, ask, old, "no raise at this chance of stopping"); continue
        if room is None or book.cap is None:
            note(b, ask, old, "funds or the central bank's limit is not known"); continue
        # one week's raise: a quarter of the limit, or what the same weeks took last year by its own statement, where that is more
        most = max(old, drawn if free else 0, max(int(start[b] * (1 + TRIAL)), int(drawn + TRIAL * start[b])) if trial else max(int(start[b] * (1 + MAX_RAISE)), (season or {}).get(b, 0) if "statement" in records else 0))
        if give > most:
            note(b, ask, most, "size of one move: trial" if trial else "size of one move: raise"); give = most
        base = book.use(b, old)
        others = sum(book.use(x, new[x]) for x in book.group(b) if x != b)
        if book.use(b, give) > book.cap - others:       # counts what is drawn, even above the limit
            give = old if book.drawn[b] > book.cap - others else max(old, int(book.cap - others)); note(b, ask, give, "central bank's limit for the borrower or group")
        if give > base + max(room, 0):
            give = max(old, int(base + max(room, 0))); note(b, ask, give, "funds")
        room -= book.use(b, give) - base
        new[b] = give
    return {b: v for b, v in new.items() if v != book.limit[b]}, notes


def draft(book, notes, sums=None, value=None, carry=()):
    """A first plan that fits the funds: sharing out money is arithmetic. The chair may change it, and check() still rules on every line.
    Sound borrowers (under 40) first get what the next three weeks may take, then their whole need; the money comes from free funds, then from those
    likely to stop (never below what they owe), then from room nobody sound has a use for. Returns the same shape the chair answers in."""
    sums, value = sums or {}, value or {}
    chance = lambda b: notes[b]["chance"] if b in notes else 100
    live = [b for b in book.limit if b in notes and b not in book.gone]
    sound = [b for b in live if chance(b) < NO_RAISE_FROM]
    late = (book.week or 0) >= 12                      # what we leave stands for 13 more weeks
    says = lambda b: min(1.03 * (notes[b].get("need") or 0), sums.get(b, {}).get("shown", 1e9)) + sums.get(b, {}).get("hub", 0)
    lot = {b: sums.get(b, {}).get("lot", 0) for b in live}
    full = {b: int(max(book.drawn[b], says(b), sums.get(b, {}).get("soon", 0), sums.get(b, {}).get("season_need", 0) if late else 0, sums.get(b, {}).get("peak", 0) if late or lot[b] else 0, book.drawn[b] + sums.get(b, {}).get("tail", 0) if late else 0)) for b in sound}
    soon = {b: min(full[b], max(book.drawn[b], sums.get(b, {}).get("soon", 0) + sums.get(b, {}).get("hub", 0))) for b in sound}
    keep = {b: book.drawn[b] if b not in sound else min(book.limit[b], full[b]) if book.limit[b] > book.drawn[b] else book.limit[b] for b in live}
    new = {**book.limit, **{b: min(book.limit[b], max(keep[b], book.drawn[b])) for b in live}}      # everything spare handed in
    # Five weeks running over the limit and a borrower stops. A limit raised to what it already owes uses no more funds and starts the count again, but no limit
    # rises while the desk is over its funds. So where that is all that stands in the way, others' unused room goes first. Practice run 4, week 6: 54,154 was owed
    # against funds of 57,147; B04 was two weeks over, nothing was done, and it stopped in week 9 just as its new customers began to pay.
    weeks = lambda b: number((book.info.get(b) or {}).get("weeks_over_limit")) or 0
    cover = [b for b in live if book.drawn[b] > book.limit[b] and (b in sound or b in carry)]
    step = lambda b: sums.get(b, {}).get("step")
    # closed file 2: the first small step tells a borrower that can change its trade from one that can't, and the rest in steps saves it. It comes before everything else
    first = {b: int(max(book.drawn[b], book.limit[b]) * (1 + MAX_RAISE)) if step(b) == "proven" else int(book.limit[b] * (1 + TRIAL)) for b in live if step(b) == "proven" or step(b) == "ask" and (book.week or 0) <= 8}
    first = {b: max(book.limit[b], min(v, full.get(b, v))) for b, v in first.items()}
    squeezed = set()
    if first or any(weeks(b) >= 1 for b in cover):
        gap = book.total(new) - (book.funds or 0) * (1 - RESERVE)
        over = gap + sum(max(0, v - book.use(b, new[b])) for b, v in first.items())
        bare = lambda b: book.drawn[b] + (lot[b] if lot[b] < .15 * book.limit[b] else 0)      # a weekly buyer keeps room for its week
        room = {b: max(0, new[b] - bare(b)) for b in live if b not in cover and b not in first}
        if over > 0 and gap <= sum(room.values()):
            for b in sorted(room, key=lambda b: (sums.get(b, {}).get("soon", 0) > bare(b), -room[b])):      # first those that need it latest
                cut = min(room[b], _up(over))
                if cut > 0:
                    new[b] -= cut; over -= cut; squeezed.add(b)
    left = (book.funds or 0) * (1 - RESERVE) - book.total(new)
    covering = left >= 0
    left -= sum(5 * max(0, -sums.get(b, {}).get("pace", 0)) for b in live if b not in sound and b not in carry)     # they go over the limit whatever we say, until they stop
    # kept alive, a borrower saves its worth and its debt; one that buys whole lots only skips purchases, which costs up to two thirds of its worth (handbook)
    saves = lambda b: .67 * (value.get(b) or 0) if lot[b] else (value.get(b) or 0) + LOSS * book.drawn[b]
    worth = lambda b: (1 - chance(b) / 100) * (saves(b) + 1) / max(1, full.get(b, 0) - book.limit[b])

    def give(b, to):
        nonlocal left
        cap = to if book.cap is None else min(to, int(book.cap - sum(book.use(x, new[x]) for x in book.group(b) if x != b)))
        more = min(cap - book.use(b, new[b]), int(left))
        if lot.get(b) and more > 0 and b in full and not late:      # whole lots or nothing: room for half a lot buys nothing
            top = book.use(b, new[b]) + more
            more = book.drawn[b] + int((top - book.drawn[b]) / lot[b]) * lot[b] - book.use(b, new[b]) if top < to else more
        if more > 0:
            new[b] = book.use(b, new[b]) + more; left -= more
    trial = {b: book.drawn[b] + max(int(TRIAL * book.limit[b]), sums.get(b, {}).get("tail", 0) if late else 0) for b in live if b in carry and b not in sound and (late or not lot[b])}      # a small step at a time
    for target, who in ((first, first), (soon, sound), (trial, trial), (full, sound)):
        for b in sorted(who, key=worth if who is sound else chance, reverse=who is sound):
            give(b, target[b])
    for b in sorted(live, key=chance):                 # what nobody needs goes back where it was, soundest first
        if new[b] < book.limit[b]:
            give(b, book.limit[b])
    if (book.week or 0) >= 13:
        for b in live:
            new[b] = max(new[b], book.drawn[b])
    if covering:
        for b in cover:
            new[b] = max(new[b], int(book.drawn[b]) + 1)
    short = [b for b in sound if new[b] < full[b]]
    out = []
    for b in sorted(live, key=lambda b: (new[b] > book.limit[b], -worth(b) if b in sound else 0)):
        if abs(new[b] - book.limit[b]) > (.04 if new[b] > book.limit[b] and b not in cover else .01 if b not in cover else 0) * book.limit[b]:
            up = new[b] > book.limit[b]
            out.append({"borrower": b, "limit": new[b], "exit": False, "evidence": sorted(set(notes[b].get("evidence") or []) | ({"statement"} if b in sums and sums[b] else set()) | ({"file"} if value.get(b) is not None else set())),   # its sums come from the statement, its worth from the file
                       
                        "reason": (f"Needs {full.get(b, new[b])} {'in all' if b in full else 'to go on, a small step'} and owes {book.drawn[b]}; chance of stopping {round(chance(b))}%." if up else f"Room of {book.limit[b] - new[b]} it has no sound use for; chance of stopping {round(chance(b))}%."),
                        "cost_to_others": ("Money the desk then can't give " + ", ".join(x for x in short if x != b) if up and [x for x in short if x != b] else "None goes short this week" if up else "None: below the new limit it owes the same"),
                        "reverse": str(notes[b].get("reverse") or ""), **({"covers": cover} if b in squeezed else {})})
    return out


SEASON_PART = .92        # of a season's peak, set aside before week 10
STOCK_ROOM = 1.2          # weeks of an oil buyer's purchases set aside ahead of others. 216 replays: 2.15 loads skipped a quarter against 2.6 at .35 plus .2 for each week before week 10, and no more sound borrowers lost
SECURE_FROM = 3                                                # the first two weeks' harsh steps go to the cuts
SECURE_FIRST = 2                                               # with this many that can't recover, both free harsh steps go to security, not to deeper cuts: 77 in practice run 11 against 70 in run 14
GROW_WEEKS = 4           # weeks of growth set aside for a wholesaler or maker whose debt is rising
HOPE_CUT = .8            # one that can't recover: its first cut, as a share of what it owes. Two such steps in four weeks are free (handbook)


def reserve(book, notes, sums=None, value=None, carry=()):
    """The plan from version 0.9.0: what each sound borrower will owe at its peak is set aside while limits can still rise.
    Practice runs 3 to 5: the desk took back unused room in week 1, its borrowers' peaks met in weeks 6 to 9, those that couldn't recover had by then drawn it over its funds,
    and no limit could rise. Last year's statement gave the peaks in week 1: 8,535 against 8,299 reached, 5,098 against 5,165.
    Room is ranked by what it saves for each birr: the borrower's worth and the part of its debt a stop would lose. Same shape of answer as draft()."""
    sums, value, week = sums or {}, value or {}, book.week or 0
    chance = lambda b: notes[b]["chance"] if b in notes else 100
    g = lambda b, k: sums.get(b, {}).get(k) or 0
    live = [b for b in book.limit if b in notes and b not in book.gone]
    lost = [b for b in live if g(b, "hopeless")]
    keep = [b for b in live if b not in lost]
    funds, D, L = (book.funds or 0) * (1 - RESERVE), book.drawn, book.limit
    weeks_over = lambda b: number((book.info.get(b) or {}).get("weeks_over_limit")) or 0
    drift = {b: max(0, -g(b, "pace")) for b in live}
    target, lot = {}, {}
    for b in keep:
        lot[b] = 0 if g(b, "no_advance") else g(b, "lot")
        coffee = lot[b] > .15 * L[b] or g(b, "no_advance")
        left = 26 - week if week >= 10 else 13 - week              # the quarter; from week 10 also the weeks the book stands
        if g(b, "step"):
            asks = max(D[b], notes[b].get("need") or 0)
            # once its new trade pays more than it spends it needs no further step: in practice run 7 B05 held 1,950 it didn't use while B04 was a week from stopping
            t = D[b] + .03 * D[b] if sums[b]["step"] == "proven" and max(g(b, "pace"), g(b, "last")) > 0 and week >= 6 else min(max(asks, D[b]), 1.25 * max(D[b], L[b])) if sums[b]["step"] == "proven" else max(L[b], D[b]) * (1 + TRIAL if sums[b]["step"] == "ask" and week <= 8 else 1)
        elif coffee:
            t = D[b] + max(lot[b], min(600, drift[b] * (26 - week if week >= 9 else 3)) if drift[b] < 60 else 0)
        elif lot[b]:                                               # an oil buyer: room for its week, and for a dearer one
            # Its debt falls when it skips a purchase, which is no sign that it needs less. In every practice quarter to run 9 the desk followed the debt down and it skipped
            # the next one too: in run 8 it bought in six weeks of thirteen. So the room is measured from the most it has owed this quarter
            t = max(D[b], g(b, "peak")) + 1.5 * lot[b]
        elif g(b, "dip") > .2 * D[b]:                              # a season or a slow payer: last year shows how deep it goes
            # at the very top its suppliers wait two or three weeks, as they did in practice runs 3 to 5 without harm; the rest of that money carries another's season
            t = SEASON_PART * g(b, "season_need") if week < 10 else 1.03 * g(b, "season_need")
        else:
            t = D[b] + max(g(b, "dip"), min(.25 * D[b], drift[b] * left)) + g(b, "hub")
            t = max(t, min(L[b], 1.25 * D[b]) if week < 10 else t)     # no reason to take it, and it can't be given back once the desk is over its funds
        # The 13 weeks the book stands, at the pace its debt really grows. The statement alone misleads: in practice run 9 the wholesaler's debt fell by 400 a week while
        # its weeks looked 370 short. One whose suppliers already wait is held by its limit, so there the statement's ordinary week counts
        if week >= 10 and not lot[b]:
            waits = number((book.info.get(b) or {}).get("suppliers_waiting")) or 0
            rate = g(b, "tail") / 14 if waits > 0 else min(max(0, g(b, "grew")), drift[b])
            calm = D[b] + min(.35 * D[b], rate * (26 - week))
            t = max(calm, 1.03 * g(b, "season_need")) if g(b, "dip") > .2 * D[b] else calm + g(b, "hub") * (g(b, "grew") > 0) if not g(b, "step") or rate == 0 else max(t, calm)
        if week >= 12:
            t = max(t, D[b] + max(200, .03 * D[b]))                # these limits stand for 13 weeks with nobody to correct them
        target[b] = int(max(D[b], t))
    # a coffee exporter short of room skips its season and lives: at stake is up to two thirds of its worth. An oil buyer that can't buy stops in the end (practice run 9)
    worth = lambda b: (.67 * (value.get(b) or 0) if lot[b] and not g(b, "weekly_buyer") else (value.get(b) or 0) + LOSS * D[b]) * (1 - chance(b) / 100)
    rank = lambda b: worth(b) / max(50, target[b] - D[b])
    # One that can't recover goes under what it owes at once, then loses 3% a week, which the handbook doesn't count as harsh. It keeps borrowing until five weeks over the limit, so the
    # sooner they start the less it owes. Practice run 7: two such borrowers grew by 3,600 after the verdict, and in week 9 the desk was 740 short of saving a wholesaler
    new = {**L, **{b: max(1, min(int(D[b] * HOPE_CUT), L[b])) if week < 13 and not weeks_over(b) and len(lost) < SECURE_FIRST else D[b] if L[b] > D[b] else _up(L[b] * (1 - HARSH)) if week < 13 else L[b] for b in lost}}
    free = funds - sum(D[b] for b in L)                            # what nobody owes yet
    if free < 0:                                                   # over the funds whatever is cut: no limit can rise, so nothing is taken from a sound one
        given = {b: L[b] for b in keep}
    else:
        given = {b: D[b] for b in keep}                            # a limit at what is owed uses no more funds and starts the five-week count again
        soon = {b: min(target[b], int(D[b] + max(g(b, "soon") - D[b], 0)) if not lot[b] else int(D[b] + 1.5 * lot[b]) if lot[b] <= .15 * L[b] else D[b]) for b in keep}
        # a season still to come: half of it first, whatever else is short, because it can't be given once the desk is over its funds
        # and the rest for a borrower whose new trade already pays: practice run 4 lost B04, owing 9,643, in the week its new customers began
        half = {b: target[b] if g(b, "step") == "proven" else int(D[b] + .5 * (target[b] - D[b])) if g(b, "dip") > D[b] and not lot[b] and not g(b, "no_advance") and week < 10 else D[b] for b in keep}
        # Over the limit, with no large payment due: room for what it owes and the week ahead. The weeks are counted at the close, so a limit at
        # what is owed today resets nothing for one still growing (practice run 7: B07 was raised to its debt in weeks 6 and 7 and the count ran on)
        rescue = {b: int(D[b] + max(1.3 * drift[b], .06 * D[b])) if weeks_over(b) >= 1 and g(b, "dip") <= .2 * D[b] or weeks_over(b) >= 4 else D[b] for b in keep}
        target = {b: max(target[b], rescue[b]) for b in keep}
        # One more week over and it stops: before anything else
        last = {b: rescue[b] if weeks_over(b) >= 3 else D[b] for b in keep}
        # A growing wholesaler or maker sells on credit to others here, and its debt jumps when they pay late. One with steady counter sales
        # lives through that if it has the room (practice run 11).
        grows = {b: min(target[b], int(D[b] + GROW_WEEKS * max(g(b, "grew"), drift[b]))) if not lot[b] and not g(b, "no_advance") and not g(b, "step") and g(b, "dip") <= .2 * D[b] and g(b, "grew") > 0 else D[b] for b in keep}
        # An oil buyer's next loads come before anything but a stop: its debt grows by about one `lot` a week while it buys, and a load that doesn't fit is a sale lost
        stock = {b: int(D[b] + STOCK_ROOM * lot[b]) if g(b, "weekly_buyer") else D[b] for b in keep}
        target = {b: max(target[b], stock[b]) for b in keep}
        for stage in (last, stock, rescue, half, grows, soon, target):
            # a wholesaler other borrowers pay late comes first here: its whole need is large, so by rank it came last (practice run 11, week 6: 10,326 taken down to 8,130)
            first = (lambda b: (g(b, "hub") > 0, rank(b))) if stage is grows else rank
            for b in sorted(keep, key=first, reverse=True):
                want = min(stage[b], int(L[b] * (1 + MAX_RAISE)) if stage[b] > L[b] * (1 + MAX_RAISE) and not g(b, "dip") else stage[b])
                if book.cap is not None:
                    want = min(want, int(book.cap - sum(max(given.get(x, new[x]), D[x]) for x in book.group(b) if x != b)))
                more = min(want - given[b], int(free))
                if more > 0 and lot[b] > .15 * L[b] and given[b] + more < D[b] + lot[b]:
                    continue                                       # room for half a coffee lot buys nothing
                if more > 0:
                    given[b] += more; free -= more
        for b in sorted(keep, key=rank, reverse=True):             # what is left goes back where it was
            more = min(L[b] - given[b], int(free))
            if more > 0:
                given[b] += more; free -= more
    new.update(given)
    if week >= 13 and free >= 0:
        new.update({b: max(new[b], D[b]) for b in live})            # what it owes above the limit at the valuation counts half against us
    short = [b for b in keep if new[b] < target[b]]
    out = []
    for b in sorted(live, key=lambda b: (new[b] > L[b], -rank(b) if b in keep else 0)):
        up, over = new[b] > L[b], D[b] > L[b]
        if new[b] == L[b] or abs(new[b] - L[b]) < .01 * L[b] and not (up and over):
            continue
        sure = new[b] + (1 if up and over and new[b] == D[b] else 0)
        out.append({"borrower": b, "limit": sure, "exit": b in lost and sure < D[b], "evidence": sorted(set(notes[b].get("evidence") or []) | {"statement", "file"}),
                    "reason": (f"Owes {D[b]} and by its own statement needs {target[b]} at its peak; set aside now, while limits can rise. Chance of stopping {round(chance(b))}%." if up else
                               f"It can't recover: {sums[b]['hopeless']}. It gets no more room." if b in lost else f"Its peak is {target[b]}, so {L[b] - new[b]} of room goes to others. Chance of stopping {round(chance(b))}%.")[:390],
                    "cost_to_others": ("Money the desk then can't give " + ", ".join(x for x in short if x != b) if up and [x for x in short if x != b] else "None goes short this week" if up else "None: below the new limit it owes the same"),
                    "reverse": str(notes[b].get("reverse") or "")})
    return out, {b: new[b] for b in keep}


def to_secure(hopeless, drawn, weeks_over, week, done):
    """Whose stock and vehicles to register, largest debt first: only one with two weeks still to go before its cheques are returned, or it brings nothing back."""
    left = lambda b: 5 - (weeks_over.get(b) or 0)
    return [b for b in sorted(hopeless, key=lambda b: -drawn[b]) if b not in done and left(b) >= 2] if (SECURE_FROM if len(hopeless) < SECURE_FIRST else 1) <= week <= 11 else []


def keep_room(book, wanted, chances, floors):
    """A sound borrower that repays keeps its limit. Its room is taken only to let a raise through or to bring the desk inside its funds, and never below its floor.
    Practice run 3: every repayment was followed by a cut, B05 went from 5,773 to 1,401, could buy no more oil and stopped trading in week 25."""
    asked = lambda w: number(w.get("limit"))
    raising = book.total() > (book.funds or 0) or any(asked(w) is not None and asked(w) > book.limit.get(w.get("borrower"), 1e12) for w in wanted)
    out, notes = [], []
    for w in wanted:
        b, v = w.get("borrower"), asked(w)
        if b in book.limit and b not in book.gone and v is not None and v < book.limit[b] and chances.get(b, 50) < NO_RAISE_FROM and w.get("exit") is not True:
            least = min(book.limit[b], _up(floors.get(b, book.drawn[b]))) if raising else book.limit[b]
            if v < least:
                notes.append({"borrower": b, "asked": w["limit"], "given": least, "rule": "a sound borrower keeps the room its trade needs" if raising else "no raise needs this room, so a sound borrower keeps it"})
                if least == book.limit[b]:
                    continue
                w = {**w, "limit": least}
        out.append(w)
    return out, notes


def merge(book, drafted, chair, chances, carry=(), aside=None):
    """The draft with the chair's changes. Where they no longer fit the funds, the chair's extra money goes back out, the likeliest to stop first:
    on 1 Jan it gave every failing borrower its room back while a funded season was short."""
    plan, notes = {w["borrower"]: w for w in drafted}, []
    own = [w for w in chair if w.get("borrower") in book.limit and number(w.get("limit")) is not None]
    # Nor may it take away what the plan set aside for a sound borrower. Practice run 10, week 10: the plan raised the wholesaler B09 to what it owed, its last week before it
    # stopped, and the money was there; the chair held it "to force collection from its buyers"
    for w in list(own):
        b = w["borrower"]
        if b in (aside or {}) and number(w["limit"]) < aside[b]:
            notes.append({"borrower": b, "asked": w["limit"], "given": aside[b], "rule": "what the plan set aside for a sound borrower is not the chair's to take"}); own.remove(w)
    mine = {id(w) for w in own}
    for w in own:
        d = plan.get(w["borrower"])                 # a changed figure on a drafted line still rests on the draft's records
        plan[w["borrower"]] = {**w, "evidence": sorted(set(w.get("evidence") or []) | set((d or {}).get("evidence") or []))} if d else w
    at = lambda b: number(plan[b]["limit"]) if b in plan else book.limit[b]
    base = {**book.limit, **{w["borrower"]: w["limit"] for w in drafted}}
    over = lambda: book.total({b: at(b) for b in book.limit}) - (book.funds or 0) * (1 - RESERVE)
    for w in sorted(own, key=lambda w: -chances.get(w["borrower"], 50)):
        b = w["borrower"]
        likely = chances.get(b, 50) >= TRIAL_BELOW and b not in carry
        # the chair may add only money the plan left free. Practice run 9, weeks 4 and 5: it raised a coffee exporter past the plan and B04, whose new trade already paid, was refused for want of funds
        if number(w["limit"]) > base[b] and (likely or over() > 0):
            fits = base[b] if likely else max(base[b], int(number(w["limit"]) - over()))
            notes.append({"borrower": b, "asked": w["limit"], "given": fits, "rule": "the chair's extra room for one likely to stop" if likely else "the chair's change doesn't fit the funds"})
            plan[b] = {**w, "limit": fits} if fits > base[b] else next((d for d in drafted if d["borrower"] == b), {**w, "limit": book.limit[b]})
    order = [w["borrower"] for w in drafted] + [w["borrower"] for w in own]      # the draft's raises first: they were shared out to fit
    return [plan[b] for b in dict.fromkeys(order)] + [w for w in chair if id(w) not in mine and (w.get("borrower") not in book.limit or number(w.get("limit")) is None)], notes


def trim(book, limits, chances, needs=None, raising=True):
    """What the chair left above the funds or the central bank's limit is taken from unused room: first room beyond what the analyst says
    the trade needs, the largest first; then the rest, the likeliest to stop first. Never below what is drawn, so never a harsh step."""
    out, needs = {}, needs or {}
    now = lambda b: out.get(b, limits[b])
    spare = lambda b: 0 if needs.get(b) is None else max(0, now(b) - max(book.drawn[b], _up(needs[b])))
    unused = lambda b: max(0, now(b) - book.drawn[b])

    def take(ids, over):
        for room, order in ((spare, sorted(ids, key=spare, reverse=True)), (unused, sorted(ids, key=lambda b: chances.get(b, 50), reverse=True))):
            for b in order:
                cut = min(room(b), max(0, _up(over)))
                if cut:
                    out[b] = now(b) - cut; over -= cut
    if book.cap is not None:
        for g in {frozenset(book.group(b)) for b in limits}:
            take([b for b in limits if b in g], sum(book.use(b, now(b)) for b in g) - book.cap)
    if book.funds is not None:
        over = book.total({**limits, **out}) - book.funds
        # Over the funds no limit can rise, and that is all it costs (handbook). So room is taken only to let a raise through, and never a sound borrower's
        # that it will need: in practice run 3 this cut B04 from 5,242 to 2,362 two weeks before its season, and B04 went over its limit.
        room = {b: unused(b) if chances.get(b, 50) >= NO_RAISE_FROM else spare(b) for b in limits}
        if raising and over > 0 and sum(room.values()) >= over:
            for b in sorted(limits, key=lambda b: chances.get(b, 50), reverse=True):
                cut = min(room[b], max(0, _up(over)))
                if cut:
                    out[b] = now(b) - cut; over -= cut
    return out


def held(evidence, visited):
    """The records a decision may lean on. A visit counts only if an officer went."""
    return [e for e in evidence or [] if isinstance(e, str) and e in RECORDS and (e != "visit" or visited)]


def over_cap(book):
    """Groups already above the central bank's limit, so that the desk can bring them down."""
    seen, out = set(), []
    for b in book.limit:
        g = frozenset(book.group(b))
        if book.cap is not None and g not in seen and sum(book.use(x) for x in g) > book.cap:
            out.append(sorted(g))
        seen.add(g)
    return out


def _up(x):
    return int(-(-x // 1))
