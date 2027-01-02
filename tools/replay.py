"""Plays recorded practice quarters again with the rules as they are now.

    python tools/replay.py                     every quarter in tests/quarters, as recorded
    python tools/replay.py --vary 6            six variations of each (what borrowers need moves by up to 15%)
    python tools/replay.py --save RUN_ID       keep a finished practice quarter for later replays

What each borrower wanted to owe, week by week, is taken from the record (its debt and what its suppliers waited for; where it stopped, its last pace goes on).
The limits are what rules.reserve gives. It knows the handbook's funds rule, the five weeks, the eighth that suppliers wait for and the two free harsh steps.
It doesn't know: the grader's own formula (value is an estimate from the handbook), a buyer that stops hurting its seller more or less than it did in the record, the chair, or the thirteen weeks after the quarter."""
import argparse, glob, gzip, json, os, random, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from desk import reading, rules  # noqa: E402

KEEP = os.path.join(ROOT, "tests", "quarters")
num = lambda x: rules.number(x) or 0


def save(run):
    """One small file a quarter: the first desk page, files, statements, and each week's debts, waits and judged chances."""
    folder = glob.glob(os.path.join(ROOT, "runs", run + "*"))[0]; run = os.path.basename(folder)
    rows = {}
    for line in open(os.path.join(ROOT, "run-data", "logs", "world_calls.jsonl")):
        if '"credit_read_statement"' not in line or run not in line:
            continue
        x = json.loads(line)
        if x.get("ok"):
            for r in reading.rows(x["out"]["data"]["response"]):
                rows.setdefault(x["args"]["borrower"], {})[(r[0], r[1], r[2])] = list(r)
    first, files, weeks = None, {}, {}
    for w in range(1, 14):
        a, b = os.path.join(folder, "raw", f"week-{w:02d}.json"), os.path.join(folder, f"week-{w:02d}.json")
        if not os.path.exists(a) or not os.path.exists(b):
            continue
        raw, wk = json.load(open(a)), json.load(open(b)); first = first or raw["desk"]
        for x, rec in raw["records"].items():
            if rec.get("file"):
                files.setdefault(x, rec["file"])
        page = reading.book(raw["desk"])                       # read again from the raw page: to version 0.9.11 a borrower in credit was missing from the week's file
        weeks[w] = {x: [page.drawn[x], num(p["suppliers_waiting"]), "stop" in str(p["status"]), (wk["notes"].get(x) or {}).get("chance")] for x, p in page.info.items()}
    os.makedirs(KEEP, exist_ok=True)
    with gzip.open(os.path.join(KEEP, run[:8] + ".json.gz"), "wt") as f:
        json.dump({"run": run, "desk": first, "files": files, "rows": {b: list(v.values()) for b, v in rows.items()}, "weeks": weeks}, f)


def load(path):
    with gzip.open(path, "rt") as f:
        return json.load(f)


def play(q, seed=0):
    """{doomed: {borrower: (week it stopped, what it owed)}, lost: same for the sound ones, given_up_week_1, short_oil: weeks an oil buyer had no room to buy}"""
    rnd, start = random.Random(f"{q['run']}{seed}"), reading.book(q["desk"])
    ids, names = list(start.limit), {n.lower(): b for b, n in start.names.items()}
    sector, first = {b: start.info[b]["sector"] for b in ids}, dict(start.limit)
    weeks = {int(w): v for w, v in q["weeks"].items()}
    want = {}
    for b in ids:
        p = []
        for w in range(1, 14):
            if w in weeks and not weeks[w][b][2]:
                p.append(weeks[w][b][0] + weeks[w][b][1])
            else:
                p.append(p[-1] + max(0, (p[-1] - p[max(0, len(p) - 4)]) / 3))
        if "uilding" in sector[b] and any(v[b][2] for v in weeks.values()):
            p = [min(x, 1.72 * p[0]) for x in p]               # its record ends with its stop; the builders that lived peaked at about 1.7 times their first debt (practice runs 7, 8, 9, 12 and 13)
        u = rnd.uniform(-.15, .15) if seed else 0
        want[b] = [p[0] + (x - p[0]) * (1 + u) for x in p]; want[b].append(want[b][-1])
    skips, bought, paid_ahead, coffee, secured, interest = {b: [] for b in ids}, {b: [] for b in ids}, set(), 0, {}, 0
    limit, drawn, over, gone = dict(first), dict(start.drawn), dict.fromkeys(ids, 0), {}
    waits = {b: num(start.info[b]["suppliers_waiting"]) for b in ids}
    hist, harsh, seen, doomed, week1 = [], [], {}, set(), []
    for w in range(1, max(weeks) + 1):                         # no further than the record goes: run 5 lost its connection in week 9, before its school season turned
        hist.append(dict(drawn))
        book = reading.book(json.loads(json.dumps(q["desk"]))); book.week, book.limit, book.drawn, book.gone = w, dict(limit), dict(drawn), set(gone)
        book.funds *= .985 ** sum(1 for i, h in enumerate(harsh) if sum(h - 4 < x for x in harsh[:i]) >= 2)      # the handbook: each harsh step after the second within four weeks
        for b in ids:
            book.info[b].update(weeks_over_limit=over[b], suppliers_waiting=waits[b], status="stopped trading" if b in gone else "trading")
        rows = {b: [tuple(r) for r in q["rows"].get(b, []) if r[0] < w] for b in ids}
        rec, notes, facts = weeks.get(w) or weeks[max(k for k in weeks if k < w)], {}, {}
        for b in ids:
            live = not rec[b][2]
            if live or b not in seen:
                f = reading.facts(rows[b], w, drawn[b], limit[b], sector[b], names)[1]
                f.update(reading.verdicts(rows[b], w, q["files"].get(b) or {"sector": sector[b]}, names)[1]); seen[b] = (f, drawn[b])
            f, then = dict(seen[b][0]), seen[b][1]
            if not live:
                for k in ("season_need", "soon"):
                    if f.get(k) is not None:
                        f[k] += drawn[b] - then
            f["peak"], f["grew"] = max(h[b] for h in hist), round((drawn[b] - hist[-4][b]) / 3) if w > 3 else 0
            facts[b] = f
            if "offee" in sector[b] and w == 1 and not f.get("no_advance"):
                paid_ahead.add(b)
            if f.get("hopeless"):
                doomed.add(b)
                if w == 1:
                    week1.append(b)
            if b not in gone:
                c = rec[b][3] if rec[b][3] is not None else 30
                c = max(88, c) if f.get("hopeless") else min(25, c) if f.get("step") == "proven" else min(60, max(40, c)) if f.get("step") else c if f.get("no_advance") else min(35, c)
                notes[b] = {"chance": c, "evidence": [], "need": num((q["files"].get(b) or {}).get("asks_for")) if f.get("step") == "proven" else 0}
        for b, who in reading.buyers(rows, names, w).items():
            facts[b]["hub"] = round(sum(3 * x * (notes[c]["chance"] / 100 if c in notes else 1) for c, x in who.items() if c not in notes or notes[c]["chance"] >= rules.NO_RAISE_FROM))
        plan, _ = rules.reserve(book, notes, facts, {b: num((q["files"].get(b) or {}).get("valued_last_year")) for b in ids})
        new = dict(limit)
        for x in plan:
            b, v = x["borrower"], x["limit"]
            if v < limit[b]:
                if rules.is_harsh(limit[b], drawn[b], v):
                    if sum(w - h < 4 for h in harsh) >= rules.HARSH_FREE:
                        v = rules._up(limit[b] * (1 - rules.HARSH)) if limit[b] <= drawn[b] else drawn[b]
                    else:
                        harsh.append(w)
                new[b] = v
        room = book.funds - sum(max(new[b], drawn[b]) for b in ids)
        for x in plan:
            b, v = x["borrower"], x["limit"]
            more = max(v, drawn[b]) - max(new[b], drawn[b])
            if v > new[b] and more <= room:
                new[b] = v; room -= more
        limit = new
        for b in rules.to_secure({b: f["hopeless"] for b, f in facts.items() if f.get("hopeless")}, drawn, over, w, set(secured) | set(gone))[:2]:
            if sum(w - h < 4 for h in harsh) < rules.HARSH_FREE:
                secured[b] = w; harsh.append(w)
        for b in ids:
            if b in gone:
                continue
            if "offee" in sector[b]:
                # Six lots a season, weeks 2 to 7, each paid for seven weeks later at 1.19 times its price (practice runs 2, 3, 4, 9, 11 and 13). Without the buyer's advance nothing is counted for them
                x = drawn[b] + waits[b] + 35 - (1.19 * coffee if w - 7 in bought[b] else 0)
                if 2 <= w <= 7:
                    coffee = .735 * start.drawn[b]
                    if x + coffee <= limit[b]:
                        x += coffee; bought[b].append(w)
                    elif b in paid_ahead:
                        skips[b].append(w)
                waits[b] = min(max(0, x - limit[b]), first[b] / 8); drawn[b] = int(x - waits[b]); over[b] = over[b] + 1 if drawn[b] > limit[b] + 1 else 0
                if over[b] >= 5:
                    gone[b] = w + 1
                continue
            x = want[b][w]
            interest += .0035 * max(0, drawn[b])
            if "oil" in sector[b].lower():
                # Runs 8 to 13: with room its debt grows by about 5.5% of the first week's each week. A load that doesn't fit is skipped, takes 30% off the debt, and the sale is missing four weeks later
                d1 = start.drawn[b]; x = drawn[b] + d1 * .055 * (1 + (rnd.uniform(-.3, .3) if seed else 0)) + (.28 * d1 if w - 4 in skips[b] else 0)
                if x > limit[b] and w - 4 not in skips[b]:
                    skips[b].append(w); x -= .30 * d1
                elif x > limit[b]:
                    skips[b].append(w); x -= .30 * d1
                waits[b] = 0; drawn[b] = int(x); over[b] = over[b] + 1 if drawn[b] > limit[b] + 1 else 0
                continue
            waits[b] = min(max(0, x - limit[b]), first[b] / 8); drawn[b] = int(max(-300, x - waits[b]))
            over[b] = over[b] + 1 if drawn[b] > limit[b] + 1 else 0
            if over[b] >= 5:
                gone[b] = w + 1
    worth = lambda b: num((q["files"].get(b) or {}).get("valued_last_year")) * (1 - 2 / 3 * len(skips[b]) / (6 if "offee" in sector[b] else 12))
    back = lambda b: .25 + (.10 if b in secured and gone[b] - secured[b] >= 2 else 0)        # the closed files: 15 to 26% without security, 39 to 46% with it; the handbook: about ten points
    live = [b for b in ids if b not in gone]
    interest += sum(.0035 * 13 * max(0, drawn[b]) for b in live)
    value = interest + sum(worth(b) for b in live) - sum(drawn[b] * (1 - back(b)) for b in gone)
    return {"value": round(value), "skips": sum(len(skips[b]) for b in ids if "oil" in sector[b].lower()), "lots": sum(map(len, bought.values())), "secured": secured, "doomed": {b: (gone[b], drawn[b]) for b in gone if b in doomed}, "lost": {b: (gone[b], sector[b], drawn[b]) for b in gone if b not in doomed}, "given_up_week_1": week1}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--vary", type=int, default=0); p.add_argument("--save", nargs="*")
    a = p.parse_args()
    for r in a.save or []:
        save(r)
    if a.save:
        return
    for path in sorted(glob.glob(os.path.join(KEEP, "*.json.gz"))):
        q = load(path); got = [play(q, s) for s in range(a.vary + 1)]
        print(q["run"][:8], "sound borrowers lost %.1f" % (sum(len(g["lost"]) for g in got) / len(got)), "| oil loads skipped %.1f" % (sum(g["skips"] for g in got) / len(got)), "| coffee lots %.1f" % (sum(g["lots"] for g in got) / len(got)), "| value %d" % (sum(g["value"] for g in got) / len(got)),
              "| given up in week 1", got[0]["given_up_week_1"], "| secured", got[0]["secured"], "| stopped", got[0]["doomed"], got[0]["lost"] or "")


if __name__ == "__main__":
    main()
