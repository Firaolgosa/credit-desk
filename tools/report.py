"""Writes runs/<run>/README.md from the run's own files.  python tools/report.py RUN_ID [--link URL] [--score N] [--kind practice|graded]"""
import argparse, json, pathlib

a = argparse.ArgumentParser(); a.add_argument("run"); a.add_argument("--link", default="not recorded"); a.add_argument("--score", default="not recorded"); a.add_argument("--kind", default="practice")
a = a.parse_args()
d = pathlib.Path(__file__).resolve().parent.parent / "runs" / a.run
weeks = [json.loads(p.read_text()) for p in sorted(d.glob("week-*.json"))]
end = json.loads((d / "outcome.json").read_text()) if (d / "outcome.json").exists() else {}
cell = lambda x: str(x or "").replace("|", "/").replace("\n", " ")
o = [f"# Run {a.run}", "", f"- Kind: {a.kind}", f"- Link: {a.link}", f"- Score: {a.score}", f"- Version: {', '.join(sorted({w['version'] for w in weeks})) or 'none'}", "", "## Decisions", ""]
for w in weeks:
    o += [f"### Week {w['week']}", "", f"In use {w['in_use_at_open']:,} of {w['funds'] or 0:,}. {cell(w['chair']['week_note'])}", ""]
    if w["moves"]:
        o += ["| Borrower | From | To | Reason | Evidence | Cost to others | Sent |", "|---|---|---|---|---|---|---|"]
        o += [f"| {m['borrower']} | {m['from']:,} | {m['to']:,} | {cell(m['reason'])} | {', '.join(m['evidence'] or [])} | {cell(m['cost_to_others'])} | {'yes' if 'done' in m['result'] else 'refused'} |" for m in w["moves"]] + [""]
    else:
        o += ["No limit changed.", ""]
    o += [f"- Check corrected {f.get('borrower')}: asked {f.get('asked')}, given {f.get('given')} ({f['rule']})" for f in w["corrected_by_checks"]]
    o += [f"- Visit to {b}: chance {v['chance_before']:g} before, {v['chance_after']:g} after" for b, v in w["visits"].items()]
    o += [f"- Records disagreed on {b}: {n['disagree']}" for b, n in w["notes"].items() if n["disagree"]] + [""]
if end:
    f = end["outlooks"]; ws = [k for k in ("2", "6", "10") if f.get(k)]
    o += ["## Outlooks beside what happened", "", "| Borrower | " + " | ".join(f"Week {k}" for k in ws) + " | Stopped |", "|---|" + "---|" * (len(ws) + 1)]
    o += [f"| {b} | " + " | ".join(str(f[k].get(b, "")) for k in ws) + f" | {({True: 'yes', False: 'no'}).get(s, 'not stated')} |" for b, s in end["stopped"].items()]
    o += ["", "Mean squared error by week filed: " + (", ".join(f"week {k}: {v}" for k, v in end["brier"].items()) or "not computed, outcomes not stated")]
(d / "README.md").write_text("\n".join(o) + "\n"); print(d / "README.md")
