"""Writes runs/<run>/README.md from the run's own files, and nothing that isn't in them.
python tools/report.py RUN_ID [--link URL] [--score N] [--kind practice|graded]"""
import argparse, json, pathlib
from collections import Counter

RUNS = pathlib.Path(__file__).resolve().parent.parent / "runs"
cell = lambda x: str(x if x is not None else "").replace("|", "/").replace("\n", " ")
num = lambda x: f"{x:,.0f}" if isinstance(x, (int, float)) else "unknown"


def table(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows] + [""]


def after(w):
    """The limits a week ended with: what it opened with, and the moves the desk accepted."""
    return {**w["limits_at_open"], **{m["borrower"]: m["to"] for m in w["moves"] if "done" in m["result"]}}


def parts_changed(weeks):
    """Decisions that would have been different without one of the parts."""
    o = []
    for w in weeks:
        k = w["week"]
        for b, v in w["visits"].items():
            if "done" in v and v["chance_before"] != v["chance_after"]:
                o.append((k, "Visit, then the analyst again", b, f"chance {v['chance_before']:g}% before the visit, {v['chance_after']:g}% after"))
        for b, c in w["chair"].get("chances", {}).items():
            if b in w["notes"] and round(c) != round(w["notes"][b]["chance"]):
                o.append((k, "Chair", b, f"analyst's {w['notes'][b]['chance']:g}% became {w['chances'][b]}% because of another borrower"))
        for f in w["corrected_by_checks"]:
            if f.get("borrower"):
                o.append((k, "Checks", f["borrower"], f"asked {f.get('asked')}, given {f.get('given')}: {f['rule']}"))
    return o


def render(run, weeks, end, link, score, kind):
    calls = Counter(c["part"].split()[0] for w in weeks for c in w["model_calls"])
    models = Counter(c.get("model") for w in weeks for c in w["model_calls"])
    o = [f"# Run {run}", "", f"- Kind: {kind}", f"- Link: {link}", f"- Score: {score}", f"- Version: {', '.join(sorted({w['version'] for w in weeks})) or 'none'}",
         "- Model calls by part: " + (", ".join(f"{k} {n}" for k, n in calls.items()) or "none"), "- Models that answered: " + (", ".join(f"{k} {n}" for k, n in models.items()) or "none"), ""]
    if weeks:
        first, ids, names = weeks[0], list(weeks[0]["limits_at_open"]), weeks[0].get("names", {})
        o += ["## Limits by week", "", "Thousand birr, at the end of each week.", ""]
        o += table(["Borrower", "Business", "Drawn at start", "Limit at start", *[f"Week {w['week']}" for w in weeks]],
                   [[b, names.get(b, ""), num(first["drawn_at_open"].get(b)), num(first["limits_at_open"][b]), *[num(after(w).get(b)) for w in weeks]] for b in ids])
        o += ["## What each part changed", ""]
        ch = parts_changed(weeks)
        o += table(["Week", "Part", "Borrower", "Change"], ch) if ch else ["No part changed another's figure.", ""]
    o += ["## Decisions", ""]
    for w in weeks:
        o += [f"### Week {w['week']}", "", f"In use at the start {num(w['in_use_at_open'])} of {num(w['funds'])}. {cell(w['chair']['week_note'])}", ""]
        if w["moves"]:
            o += table(["Borrower", "From", "To", "Reason", "Evidence", "Cost to others", "What would reverse it", "Sent"],
                       [[m["borrower"], num(m["from"]), num(m["to"]) + (" (harsh)" if m.get("harsh") else ""), m["reason"], ", ".join(m["evidence"] or []), m["cost_to_others"], m.get("reverse"),
                         "yes" if "done" in m["result"] else "refused"] for m in w["moves"]])
        else:
            o += ["No limit changed.", ""]
        o += [f"- Security asked of {s.get('borrower')}: {cell(s.get('reason'))}" for s in w["chair"].get("security", []) if "done" in (s.get("result") or {})]
        o += [f"- Last week's note was used for {', '.join(w['notes_from_last_week'])}: no new answer came."] if w["notes_from_last_week"] else []
        o += [""] if o[-1] else []
        o += table(["Borrower", "Chance", "Kind", "Records used", "Why", "Records that disagreed, and how it was settled"],
                   [[b, f"{w['chances'].get(b, n['chance'])}%", n["kind"], ", ".join(n["evidence"]), n["why"], n["disagree"]] for b, n in w["notes"].items()])
    if end:
        f = end["outlooks"]; ws = [k for k in ("2", "6", "10") if f.get(k)]
        o += ["## Outlooks beside what happened", ""]
        o += table(["Borrower", *[f"Week {k}" for k in ws], "Stopped"], [[b, *[f"{f[k][b]}%" if b in f[k] else "" for k in ws], {True: "yes", False: "no"}.get(s, "not stated")] for b, s in end["stopped"].items()])
        o += ["Mean squared error by week filed: " + (", ".join(f"week {k}: {v}" for k, v in end["brier"].items()) or "not computed, outcomes not stated")]
    return "\n".join(o).rstrip() + "\n"


def load(d):
    weeks = sorted((json.loads(p.read_text()) for p in d.glob("week-*.json")), key=lambda w: w["week"])
    return weeks, json.loads((d / "outcome.json").read_text()) if (d / "outcome.json").exists() else {}


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("run"); a.add_argument("--link", default="not recorded"); a.add_argument("--score", default="not recorded"); a.add_argument("--kind", default="practice")
    a = a.parse_args()
    d = RUNS / a.run
    if not d.is_dir():
        raise SystemExit(f"no folder {d}")
    (d / "README.md").write_text(render(a.run, *load(d), a.link, a.score, a.kind)); print(d / "README.md")
