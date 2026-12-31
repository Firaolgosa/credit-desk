"""A rehearsal: the real models on a made-up book, with no Sim Hours. It checks that a week fits its time and that answers can be used.
The book is invented, so nothing it shows is evidence about credit.   python tools/rehearse.py [weeks]"""
import asyncio, json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

HANDBOOK = """HANDBOOK. Amounts in thousand birr. Funds for the quarter: 52,000. An open limit uses the limit, or the drawn amount where that is higher.
The bank's capital is 80,000. The central bank's limit for one borrower or group of borrowers with the same owners is 15% of capital.
A step is harsh when the new limit is below what is drawn and more than 3% under the old limit. Two officer visits a week. Outlooks close with weeks 2, 6 and 10."""
CLOSED = """CLOSED FILES. (1) Paint wholesaler: sales fell four months while drawings rose; new drawings paid old ones. Stopped. (2) Contractor: sales in the account stopped for
nine weeks because a ministry paid late; the certificates were real. Kept its limit, paid, still trades. (3) Grocer: polite file, stock half of what the file said at the visit. Stopped."""
# name, owner, limit, drawn, weekly sales in, weekly sales change, file text, what a visit finds, stops
BOOK = {
    "B01": ("Civil works supplies", "Tesfaye Alemu", 6200, 5000, 700, 0, "Two buyers. Largest is a road contractor that pays in 60 days.", "Signed delivery notes match the invoices.", False),
    "B02": ("Edible oil", "Hanna Girma", 5200, 5100, 900, -55, "Demand is strong. Asks for 7,000.", "Half the store is empty; two suppliers were waiting to be paid.", True),
    "B03": ("School supplies", "Bekele Worku", 5500, 1200, 420, 2, "Season is over until August. No request.", "Tidy shop, little stock, no debts seen.", False),
    "B04": ("Coffee export", "Meron Tadesse", 4200, 2800, 800, 45, "New buyer in Germany with a confirmed letter of credit. Asks for 7,000.", "Coffee bagged and graded; the letter of credit was shown.", False),
    "B05": ("Coffee export", "Meron Tadesse", 4200, 2800, 760, 5, "Sells through B04's buyer list. Asks for 6,000.", "Shares a store with B04.", False),
    "B06": ("Steel and cement wholesale", "Yared Assefa", 7000, 5800, 1300, 0, "Sells to B01 and B10 on 45 days' credit.", "Busy yard.", False),
    "B07": ("General wholesale", "Selamawit Desta", 7500, 6900, 950, -40, "Reports record sales. Asks for 9,000.", "Closed on a working day; a neighbour said it opens twice a week.", True),
    "B08": ("Building materials", "Dawit Mekonnen", 6800, 5800, 1250, 10, "Buys from B06.", "Stock agrees with the file.", False),
    "B09": ("Metal works", "Rahel Kassa", 5100, 4100, 640, -4, "One machine under repair.", "Repair nearly finished.", False),
    "B10": ("Civil works supplies", "Solomon Haile", 6200, 4200, 150, 0, "Waiting for a city office to pay certificates worth 3,000.", "Certificates seen, signed and stamped.", False)}


class MadeUpDesk:
    def __init__(self):
        self.limit, self.drawn = {b: x[2] for b, x in BOOK.items()}, {b: x[3] for b, x in BOOK.items()}
        self.week, self.phase = 1, "open"

    async def list_tools(self):
        return {"credit_file_outlook": {"properties": {"chances": {"type": "object"}}}}

    async def call(self, tool, attempts=1, **a):
        b = a.get("borrower")
        if tool == "credit_read_desk":
            return {"week": self.week, "phase": self.phase, "funds": 52000, "borrowers": [
                {"borrower": x, "name": BOOK[x][0], "limit": self.limit[x], "drawn": self.drawn[x], **({"stopped_trading": BOOK[x][8]} if self.phase == "valued" else {})} for x in BOOK]}
        if tool == "credit_read_page":
            return {"handbook": HANDBOOK, "closed-files": CLOSED, "market": "Cement up 4% this month. Coffee prices steady. City offices are paying late."}[a["page"]]
        if tool == "credit_read_file":
            n, owner, lim, dr, *_, story, _, _ = BOOK[b]
            return f"{b}. {n}. Owner: {owner}. Limit {lim:,}, drawn {dr:,}. {story}"
        if tool == "credit_read_statement":
            _, _, _, dr, sales, step, *_ = BOOK[b]
            return [{"week": w, "sales_in": max(20, sales + step * (w - 10 + self.week)), "paid_out": round(sales * .92), "drawn": dr + (max(0, -step) * (w - 10) * 4)} for w in range(1, 11)]
        if tool == "credit_send_officer":
            return {"seen": BOOK[b][7]}
        if tool == "credit_set_limit":
            self.limit[b] = a["limit"]
        return {"ok": True}


async def main(weeks):
    from desk.operator import Desk
    from tools.report import load, render
    out, world = ROOT / "run-data" / "rehearsal", MadeUpDesk()
    for f in sorted(out.rglob("*"), reverse=True) if out.exists() else []:
        f.unlink() if f.is_file() else f.rmdir()
    d = Desk(out, make_world=lambda run, body: world); d.ready_s = 0
    await d.start_session({"run_id": "rehearsal", "world": {"mcp_url": "none", "operator_token": "none"}})
    for k in range(1, weeks + 2):
        world.week, world.phase = k, "open" if k <= weeks else "valued"
        await d.deliver({"run_id": "rehearsal", "event_id": f"t{k}", "kind": "tick", "payload": {"week": k}})
        while d.jobs:
            await asyncio.gather(*list(d.jobs))
    data = load(out / "runs" / "rehearsal")
    (out / "README.md").write_text(render("rehearsal", *data, "none, made-up book", "none", "rehearsal, not evidence"))
    for w in data[0]:
        cost = sum(c.get("cost_usd") or 0 for c in w["model_calls"])
        print(f"week {w['week']}: {w['seconds']} s, {len(w['model_calls'])} calls, ${cost:.4f}, kept old notes: {w['notes_from_last_week']}, central bank's limit {w['central_bank_limit']}, groups {w['groups']}")
    print(out / "README.md")

if __name__ == "__main__":
    import logging, os
    logging.basicConfig(level=logging.WARNING)
    for line in open(ROOT / ".env"):
        if "=" in line and not line.startswith("#"):
            k, v = line.strip().split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"'))
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 2))
