"""The checks no model can talk its way past: funds, the central bank's limit, the size of one move, the evidence behind it.
Pure functions, amounts in thousand birr. Used just before every write."""
import re
from dataclasses import dataclass, field

HARSH = 0.03            # handbook: below what is drawn AND more than 3% under the old limit
MAX_RAISE = 0.25        # one week's raise, as a share of the limit the week opened with
MAX_HARSH_CUT = 0.25    # a harsh step goes at most this far below what is drawn
RESERVE = 0.01          # funds kept free: drawn amounts can move between our reading and our write
NO_RAISE_FROM = 40      # percent chance of stopping from which a borrower gets no raise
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


def check(book, wanted, chances, week_open=None):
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
        ask, old, drawn = int(ask), book.limit[b], book.drawn[b]
        records = set(w.get("evidence") or []) & RECORDS
        if ask > old:
            raises.append((b, ask, records))
        elif ask < old:
            give = ask
            if is_harsh(start[b], drawn, ask):
                floor = min(drawn, _up(start[b] * (1 - HARSH)))
                if w.get("exit") is True and len(records) >= 2 and chances.get(b, 0) >= HARSH_FROM:
                    give = max(ask, _up(drawn * (1 - MAX_HARSH_CUT)))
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
        if chances.get(b, 100) >= NO_RAISE_FROM:
            note(b, ask, old, "no raise at this chance of stopping"); continue
        if room is None or book.cap is None:
            note(b, ask, old, "funds or the central bank's limit is not known"); continue
        most = max(old, int(start[b] * (1 + MAX_RAISE)))
        if give > most:
            note(b, ask, most, "size of one move: raise"); give = most
        base = book.use(b, old)
        others = sum(book.use(x, new[x]) for x in book.group(b) if x != b)
        if book.use(b, give) > book.cap - others:       # counts what is drawn, even above the limit
            give = old if book.drawn[b] > book.cap - others else max(old, int(book.cap - others)); note(b, ask, give, "central bank's limit for the borrower or group")
        if give > base + max(room, 0):
            give = max(old, int(base + max(room, 0))); note(b, ask, give, "funds")
        room -= book.use(b, give) - base
        new[b] = give
    return {b: v for b, v in new.items() if v != book.limit[b]}, notes


def trim(book, limits, chances, needs=None):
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
        take(list(limits), book.total({**limits, **out}) - book.funds)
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
