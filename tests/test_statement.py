"""Statements as the real desk gives them (practice run 2, 1 Jan)."""
from desk import reading, rules

IDS = {"mulu business": "B08", "yonas plc": "B02"}


def test_ranges_keep_to_the_desks_rule():
    old, new = reading.ranges(11)
    assert all(z - a <= 7 and z < 1 for a, z in old) and sorted(w for a, z in old for w in range(a, z + 1)) == list(range(-59, 1))
    assert new == [(1, 8), (9, 11)] and reading.ranges(1)[1] == [(1, 1)]


def test_ledger_adds_up_and_marks_our_own_borrowers():
    rs = reading.rows({"rows": ["-59|in|Hamburg|995", "-53|in|Hamburg|5", "0|in|Hamburg|982", "0|out|Mulu Business|566", "1|in|Hamburg|10", "bad row"]})
    t = reading.ledger(rs, 2, IDS).split("\n")
    assert t[1].startswith("in Hamburg | 1000/2 0 0") and t[1].endswith("0 0 0 982 10")
    assert "[B08 on our desk]" in t[2] and t[3].endswith("416 10")


def test_links_show_trade_between_borrowers_and_whether_a_quiet_payer_pays_others():
    y = range(-59, 1)
    rs = {"B02": [(w, "out", "Mulu Business", 566.0) for w in y], "B08": [],
          "B03": [(w, "in", "City Water", 900.0) for w in range(-59, -10)], "B07": [(w, "in", "City Water", 80.0) for w in range(-59, -14)],
          "B06": [(w, "in", "Roads Bureau", 900.0) for w in range(-59, -10)], "B09": [(w, "in", "Roads Bureau", 80.0) for w in y]}
    out = reading.links(rs, IDS, 1)
    assert out["B02"][0].startswith("pays B08 on our desk 566 a week") and out["B08"][0].startswith("is paid by B02")
    assert "NOT PAYING OTHERS EITHER" in out["B03"][0] and "It still pays others" in out["B06"][0]


def test_facts_find_the_season_the_advance_the_circle_and_a_new_payee():
    rs = [(w, "in", "Cash sales", 100.0) for w in range(-59, 2)] + [(w, "out", "Wages", 100.0) for w in range(-59, 2)]
    rs += [(-53, "in", "Hamburg", 995.0), (0, "in", "Hamburg", 982.0), (1, "out", "Delivery vans", 300.0)]
    rs += [(w, "out", "Unions", 2000.0) for w in range(-50, -44)] + [(w, "in", "Hamburg", 2400.0) for w in range(-43, -37)]
    rs += [(w, d, "Mahlet", 700.0) for w in range(-7, 1) for d in ("in", "out")]
    f, n = reading.facts(rs, 1, 3000, 5000)
    t = "\n".join(f)
    assert n["season_need"] == 15000 and "match weeks 2 to 7, 12000 went out to Unions in 6 payments" in t
    assert "995 from Hamburg in week -53 came in. Before this year's: 982 from Hamburg in week 0" in t
    assert "NOTHING, no buyer has paid in advance" in "\n".join(reading.facts([r for r in rs if r[:3] != (0, "in", "Hamburg")], 1, 3000, 5000)[0])
    assert "ONE-OFF: 982 came in from Hamburg in week 0" in t and "CIRCLE: Mahlet" in t and "NEW since the quarter began: 300 went out to Delivery vans" in t


def test_the_real_desk_page():
    one = {"id": "B02", "name": "Yonas PLC", "limit": 8058, "drawn": 6860, "weeks_over_limit": 2, "group": "Desta family", "status": "trading"}
    b = reading.book({"borrowers": [one, {**one, "id": "B09", "name": "Lemlem PLC"}, {**one, "id": "B01", "group": "", "status": "stopped"}],
                      "funds": 69509, "one_borrower_or_group_limit": 17968, "open": True, "unallocated": 688, "week": 1})
    assert (b.funds, b.cap, b.week) == (69509, 17968, 1) and b.groups == [{"B02", "B09"}] and b.gone == {"B01"} and b.info["B02"]["weeks_over_limit"] == 2


def test_a_third_harsh_step_is_held_and_a_closed_borrower_left_alone():
    b = rules.Book({"B01": 1000, "B02": 1000}, {"B01": 1000, "B02": 1000}, 9000, 9000, gone={"B02"})
    want = [{"borrower": x, "limit": 800, "exit": True, "evidence": ["file", "statement"]} for x in ("B01", "B02")]
    assert rules.check(b, want, {"B01": 90, "B02": 90}, harsh_left=1)[0] == {"B01": 800}
    got, notes = rules.check(b, want, {"B01": 90, "B02": 90}, harsh_left=0)
    assert got == {"B01": 970} and "third harsh step" in notes[0]["rule"] and "no longer trading" in notes[1]["rule"]


def test_facts_weigh_a_quiet_payer_by_its_share_and_price_the_season_as_it_is_this_year():
    """Practice run 2, week 7: school supplies got no season money because a payer worth 3% of its income went quiet."""
    rs = [(w, "in", "Shops", 970.0) for w in range(-59, 4)] + [(w, "in", "City Water", 30.0) for w in range(-59, -9)] + [(w, "out", "Goods", 1000.0) for w in range(-59, 4)]
    rs += [(w, "out", "Term stock", 1500.0) for w in (-49, -48, -47)] + [(3, "out", "Term stock", 1800.0)]
    f, n = reading.facts(rs, 4, 4000, 6000)
    t = "\n".join(f)
    assert "It was 3% of all money in over the year" in t and "SEASON UNDER WAY: 1 purchases from Term stock this quarter, 1800 in all, about 1800 each against 1500" in t
    assert 3600 <= n["dip"] <= 3800


def _coffee(extra=()):
    rs = [(w, "in", "Local sales", 160.0) for w in range(-59, 1)] + [(w, "out", "Wages and rent", 180.0) for w in range(-59, 1)]
    return rs + [(w, "out", "Unions", 1900.0) for w in range(-50, -44)] + [(w, "in", "Hamburg", 2300.0) for w in range(-43, -37)] + list(extra)


def test_room_for_less_than_a_whole_lot_is_called_out_and_never_handed_out():
    """Practice run 3, week 3: B03 had room for 1,461 and a coffee lot cost 2,461, so it bought nothing."""
    f, n = reading.facts(_coffee(), 1, 3000, 4500, "Coffee export")
    assert n["lot"] == round(1.05 * 1.3 * 1900) and "TOO LITTLE for one" in "\n".join(f)
    b = rules.Book({"B03": 4500, "B04": 5000}, {"B03": 3000, "B04": 5000}, 12500, 18000)
    note = {"need": 15000, "chance": 20, "evidence": ["file", "statement"]}
    d = {w["borrower"]: w["limit"] for w in rules.draft(b, {"B03": note, "B04": {**note, "need": 5000, "chance": 5}}, {"B03": n}, {"B03": 2200, "B04": 2000})}
    assert d == {"B03": 3000 + 1 * n["lot"]}                                  # money for 1.4 lots: room for one


def test_a_buyer_that_pays_late_is_not_a_circle():
    """Practice run 3: the wholesaler's own frozen buyers left it unpaid and it was called circular."""
    rs = [(w, "in", "Mulu Business", 500.0) for w in range(-59, 4)] + [(2, "out", "Mulu Business", 366.0)]
    f = "\n".join(reading.facts(rs, 4, 7000, 7800, "Steel wholesale", IDS)[0])
    assert "PAID LATE: its buyer Mulu Business on our desk left 366" in f and "CIRCLE" not in f and "NEW since" not in f


def test_one_stalled_call_does_not_close_the_session_under_the_others(monkeypatch):
    """Practice run 4, week 1."""
    import asyncio
    from contextlib import asynccontextmanager
    from desk import world
    opened = []

    class Session:
        def __init__(self, *a): self.open = True
        async def __aenter__(self): opened.append(self); return self
        async def __aexit__(self, *a): self.open = False
        async def initialize(self): pass
        async def call_tool(self, tool, args):
            await asyncio.sleep(60 if tool == "stall" else .3)
            assert self.open, "closed under a running call"
            return "ok"

    @asynccontextmanager
    async def client(self):
        yield None, None, None
    monkeypatch.setattr(world, "ClientSession", Session); monkeypatch.setattr(world.World, "_client", client)
    monkeypatch.setenv("WORLD_CALL_TIMEOUT_S", ".2")

    async def go():
        w = world.World("http://x", "t", "/tmp")
        stalled = asyncio.create_task(w._call_once("stall", {}))
        await asyncio.sleep(.05)
        monkeypatch.setenv("WORLD_CALL_TIMEOUT_S", "5")
        fine = asyncio.create_task(w._call_once("fine", {}))
        got = await asyncio.gather(stalled, fine, return_exceptions=True)
        return got, await w._call_once("fine", {})
    got, later = asyncio.run(go())
    assert isinstance(got[0], TimeoutError) and got[1] == "ok" and later == "ok" and len(opened) == 2


def test_a_weekly_buyer_needs_room_for_the_weeks_shortfall_not_for_the_whole_lot():
    """Practice run 3: B05 bought oil for 1,479 with room for 410 and skipped it with room for 246."""
    rs = [(w, d, who, x) for w in range(-59, 3) for d, who, x in (("in", "Associations", 1450.0), ("in", "Retailers", 330.0), ("out", "Crude oil imports", 1530.0), ("out", "Wages", 323.0), ("out", "Packing", 140.0))]
    room = lambda drawn: reading.facts(rs, 3, drawn, 5773, "Edible oil")
    assert 246 < room(5363)[1]["lot"] < 410
    assert "TOO LITTLE" not in "\n".join(room(5363)[0]) and "TOO LITTLE" in "\n".join(room(5527)[0])


def _builder(week, spent=0, new=0, out="Truck hire and delivery crews"):
    rs = [(w, "in", "Bole Skyline", 900.0 if w < 0 else 0.0) for w in range(-59, 1)] + [(w, "in", "Hana", 380.0) for w in range(-59, week)] + [(w, "out", "Wages", 800.0) for w in range(-59, week)]
    rs = [r for r in rs if r[3]]
    return rs + ([(2, "out", out, spent)] if spent else []) + [(w, "in", "New small customers", new) for w in range(4, week) if new]


def test_a_small_step_settles_whether_a_borrower_can_change_its_trade():
    """Practice run 4: 600 of trucks in week 2 brought 300 a week from week 4, the rest was never given, and B04 stopped in week 8 owing 9,643."""
    f = {"sector": "Building materials", "notes": "Its main customer has slowed down. Asks for more to hire trucks and sell to small builders."}
    see = lambda *a, **k: reading.verdicts(_builder(*a, **k), a[0], f)[1]
    assert see(1)["step"] == "ask" and see(3, 600.0)["step"] == "wait" and see(5, 600.0, 300.0)["step"] == "proven"
    assert "no new customer" in see(8, 600.0)["hopeless"] and "Cash" in see(4, 600.0, out="Cash withdrawn at head office")["hopeless"]
    assert "paid nothing" in reading.verdicts(_builder(5), 5, {"sector": "Civil works", "notes": "Asks until its customer pays."})[1]["hopeless"]


def test_a_circle_is_settled_and_a_silent_season_is_not():
    rs = [(w, d, "Mahlet", 44.0 if w < -40 else 700.0) for w in range(-59, 2) for d in ("in", "out")] + [(w, "in", "Shops", 1400.0 if w < -40 else 750.0) for w in range(-59, 2)]
    assert "takes it back" in reading.verdicts(rs, 2, {}, {})[1]["hopeless"]
    assert "hopeless" not in reading.verdicts(_coffee(), 6, {"sector": "Coffee export"}, {})[1]
