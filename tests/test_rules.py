import random

from desk import rules
from desk.rules import Book, HARSH, RESERVE, check, groups_from_owners, is_harsh, trim

TWO = ["file", "statement"]


def book(**k):
    return Book({"B01": 6000, "B02": 5000, "B03": 4000}, {"B01": 5200, "B02": 4000, "B03": 4000}, **{"funds": 20000, "cap": 9000, **k})


def ask(b, limit, **k):
    return {"borrower": b, "limit": limit, "evidence": TWO, **k}


def test_the_briefs_own_example():
    assert not is_harsh(6000, 5200, 5400) and is_harsh(6000, 5200, 5100)
    assert book().use("B01", 5400) == 5400 and book().use("B01", 5100) == 5200


def test_a_harsh_step_is_corrected_to_the_nearest_mild_one():
    new, notes = check(book(), [ask("B01", 5100)], {"B01": 30})
    assert new == {"B01": 5200} and "harsh" in notes[0]["rule"]


def test_an_exit_is_allowed_but_not_all_at_once():
    new, _ = check(book(), [ask("B01", 0, exit=True)], {"B01": 80})
    assert new == {"B01": 3900}


def test_raise_is_cut_to_the_size_of_one_move():
    new, notes = check(book(), [ask("B02", 9000)], {"B02": 5})
    assert new == {"B02": 6250} and notes[0]["rule"] == "size of one move: raise"


def test_two_small_raises_in_one_week_do_not_beat_the_limit_on_one_move():
    b = book(); b.limit["B02"] = 6250
    assert check(b, [ask("B02", 7800)], {"B02": 5}, {"B02": 5000})[0] == {}


def test_funds_stop_a_raise():
    new, notes = check(book(funds=15500), [ask("B02", 6000), ask("B03", 5000)], {"B02": 5, "B03": 5})
    assert new == {"B02": 5469} and notes[-1]["rule"] == "funds"


def test_owners_are_counted_together():
    b = book(cap=9500, groups=groups_from_owners({"B02": ["Ato Abebe  Kebede"], "B03": ["abebe kebede"], "B01": ["Abebe"]}))
    new, notes = check(b, [ask("B02", 6000)], {"B02": 5})
    assert b.group("B02") == {"B02", "B03"} and new == {"B02": 5500} and "central bank" in notes[0]["rule"]


def test_no_raise_without_two_records_known_funds_or_a_fair_chance():
    assert check(book(), [ask("B02", 5500, evidence=None) | {"evidence": ["file"]}], {"B02": 5})[0] == {}
    assert check(book(cap=None), [ask("B02", 5500)], {"B02": 5})[0] == {}
    assert check(book(), [ask("B02", 5500)], {"B02": 70})[0] == {}
    assert check(book(), [ask("B02", 5500)], {})[0] == {}


def test_nonsense_changes_nothing():
    for w in (ask("B99", 5), ask("B01", "lots"), ask("B01", -5), ask("B01", float("nan")), ask("B01", True)):
        assert check(book(), [w], {"B01": 5})[0] == {}


def test_whatever_is_asked_the_limits_hold():
    rnd = random.Random(4)
    for _ in range(3000):
        ids = [f"B{i:02d}" for i in range(1, 11)]
        lim = {b: rnd.randint(500, 8000) for b in ids}
        drawn = {b: rnd.randint(0, int(lim[b] * 1.05)) for b in ids}
        b = Book(lim, drawn, 0, rnd.randint(6000, 12000), [set(rnd.sample(ids, 2))])
        b.funds = b.total() * rnd.uniform(.9, 1.2)
        wanted = [ask(x, rnd.randint(0, 16000), exit=rnd.random() < .3) for x in rnd.sample(ids, 6)]
        ch = {x: rnd.randint(0, 100) for x in ids}
        new, _ = check(b, wanted, ch)
        after = {**lim, **new}
        assert b.total(after) <= max(b.funds * (1 - RESERVE), b.total()) + 1
        for x, v in new.items():
            if v > lim[x]:
                assert sum(b.use(y, after[y]) for y in b.group(x)) <= b.cap and v <= max(lim[x] * 1.25, drawn[x] + lim[x] * .1)
            if is_harsh(lim[x], drawn[x], v):
                assert ch[x] >= 60 and v >= drawn[x] * .75


def test_a_book_that_opens_over_its_funds_gives_back_unused_room_only():
    b = book(funds=14000)                                # 15,000 in use at the start
    out = trim(b, dict(b.limit), {"B01": 20, "B02": 60, "B03": 90})
    assert out == {"B02": 4000} and b.total({**b.limit, **out}) == 14000


def test_the_quarter_in_the_brief_opens_over_its_funds():
    limit = dict(zip([f"B{i:02d}" for i in range(1, 11)], [6256, 5152, 5520, 4232, 4232, 6992, 7544, 6808, 5152, 6256]))
    drawn = dict(zip(limit, [4508, 4508, 1196, 2760, 2760, 5796, 6900, 5796, 4140, 4232]))
    b = Book(limit, drawn, 54655, 20000)
    out = trim(b, limit, {})
    assert b.total() == 58144 and b.total({**limit, **out}) == 54655 and all(v >= drawn[x] for x, v in out.items())


def test_room_nobody_needs_is_taken_back_before_room_that_is_needed():
    b = rules.Book({"B03": 5500, "B04": 4200}, {"B03": 1200, "B04": 2800}, funds=8000, cap=9000)
    assert rules.trim(b, b.limit, {"B03": 5, "B04": 10}, {"B03": 1500, "B04": 7000}) == {"B03": 3800}
    assert rules.trim(b, b.limit, {"B03": 5, "B04": 10}) == {}                                  # sound, and no need known: left alone
    assert rules.trim(b, b.limit, {"B03": 60, "B04": 70}) == {"B04": 2800, "B03": 5200}     # shaky ones: the likeliest to stop first


def test_a_visit_that_was_never_made_is_no_evidence():
    assert rules.held(["file", "visit", "rumour"], None) == ["file"]
    assert rules.held(["file", "visit"], [{"week": 1}]) == ["file", "visit"]


def test_between_forty_and_sixty_five_only_a_trial():
    got, notes = check(book(), [ask("B02", 9000)], {"B02": 50})
    assert got["B02"] == int(book().limit["B02"] * 1.1) and "trial" in notes[0]["rule"]


def test_a_season_the_statement_shows_may_be_funded_in_one_step():
    """Practice run 2: last year's coffee purchases took 12,247 in six weeks; a quarter a week would have missed most of them."""
    big = book(funds=90000, cap=90000)
    assert check(big, [ask("B02", 15000)], {"B02": 20}, season={"B02": 15000})[0] == {"B02": 15000}
    only_file = check(big, [ask("B02", 15000) | {"evidence": ["file", "market"]}], {"B02": 20}, season={"B02": 15000})[0]
    assert only_file["B02"] == int(big.limit["B02"] * 1.25)


def _n(chance, need):
    return {"chance": chance, "need": need, "evidence": ["file", "statement"], "reverse": ""}


def test_the_draft_fits_the_funds_and_feeds_the_season_from_failing_and_idle_room():
    b = rules.Book({"B01": 5000, "B02": 9000, "B03": 8000}, {"B01": 3000, "B02": 8000, "B03": 5000}, 22200, 18000)
    d = {w["borrower"]: w["limit"] for w in rules.draft(b, {"B01": _n(20, 12000), "B02": _n(90, 8000), "B03": _n(5, 5500)}, {"B01": {"soon": 9000}})}
    assert d["B02"] == 8000 and d["B03"] < 8000 and d["B01"] > 7500 and b.total({**b.limit, **d}) <= 22200


def test_the_chair_cannot_hand_room_back_to_a_failing_borrower_or_past_the_funds():
    """Practice, 1 Jan: the chair restored every limit the draft had lowered, while the coffee season was short of money."""
    b = rules.Book({"B01": 5000, "B02": 9000, "B03": 8000}, {"B01": 3000, "B02": 8000, "B03": 5000}, 22200, 18000)
    drafted = [{"borrower": "B02", "limit": 8000}, {"borrower": "B03", "limit": 5600}, {"borrower": "B01", "limit": 8300}]
    plan, notes = rules.merge(b, drafted, [{"borrower": "B02", "limit": 9000}, {"borrower": "B03", "limit": 8000}], {"B01": 20, "B02": 90, "B03": 5})
    assert {w["borrower"]: w["limit"] for w in plan} == {"B01": 8300, "B02": 8000, "B03": 5855} and len(notes) == 2


def test_the_chair_may_change_the_draft_where_it_fits():
    b = rules.Book({"B01": 5000, "B02": 9000, "B03": 8000}, {"B01": 3000, "B02": 8000, "B03": 5000}, 30000, 18000)
    plan, notes = rules.merge(b, [], [{"borrower": "B03", "limit": 9000}], {"B03": 5})
    assert plan == [{"borrower": "B03", "limit": 9000}] and not notes


def test_carrying_is_weighed_by_what_it_saves_against_what_it_risks():
    """Practice run 2: B09 (about 1,300 more, owing 4,900) was worth carrying at 70%; B03 (9,150 more) was not."""
    assert rules.worth_carrying(70, 2395, 4900, 1300) and not rules.worth_carrying(70, 3267, 5336, 9150) and not rules.worth_carrying(95, 3375, 8167, 1)
    b = rules.Book({"B09": 4900}, {"B09": 5000}, 9000, 9000)
    want = [{"borrower": "B09", "limit": 9000, "evidence": ["file", "statement"]}]
    assert rules.check(b, want, {"B09": 70})[0] == {} and rules.check(b, want, {"B09": 70}, carry={"B09"})[0] == {"B09": 5490}


def test_in_the_last_week_a_limit_may_rise_to_what_is_owed():
    b = rules.Book({"B09": 4900}, {"B09": 5200}, 9000, 9000, week=13)
    assert rules.check(b, [{"borrower": "B09", "limit": 5200, "evidence": ["file", "statement"]}], {"B09": 97})[0] == {"B09": 5200}


def test_a_sound_borrowers_season_room_is_not_taken_back_to_mend_the_funds():
    """Practice run 3, weeks 5 and 6."""
    b = rules.Book({"B04": 5242, "B06": 5051, "B03": 5691}, {"B04": 1478, "B06": 7230, "B03": 5691}, 18000, 20000)
    ch = {"B04": 15, "B06": 75, "B03": 25}
    assert trim(b, dict(b.limit), ch, {"B04": 5376}, raising=True) == {} and trim(b, dict(b.limit), ch, {"B04": 5376}, raising=False) == {}


def test_a_sound_borrower_that_repays_keeps_its_limit():
    """Practice run 3: B05 repaid, was cut after every repayment and could no longer buy oil."""
    b = rules.Book({"B05": 5090, "B03": 5691, "B08": 5000}, {"B05": 3821, "B03": 5691, "B08": 4900}, 17000, 20000)
    cut, ch, floor = ask("B05", 3821), {"B05": 15, "B03": 25, "B08": 85}, {"B05": 4500}
    assert rules.keep_room(b, [cut, ask("B08", 4900)], ch, floor)[0] == [ask("B08", 4900)]          # nobody is raised: it keeps all of it
    kept, notes = rules.keep_room(b, [cut, ask("B03", 7000)], ch, floor)
    assert [w["limit"] for w in kept] == [4500, 7000] and notes[0]["given"] == 4500                  # a raise needs it: down to its floor


def test_a_borrower_over_its_limit_is_brought_back_inside_before_its_five_weeks_are_up():
    """Practice run 4, week 6, as it stood."""
    limit = dict(B01=2886, B02=6306, B03=7215, B04=7768, B05=4428, B06=6541, B07=6541, B08=5315, B09=4786, B10=5174)
    drawn = dict(B01=2886, B02=6306, B03=7215, B04=8421, B05=4428, B06=6541, B07=7071, B08=4655, B09=1457, B10=5174)
    ch = dict(B01=45, B02=5, B03=85, B04=50, B05=45, B06=18, B07=35, B08=25, B09=15, B10=15)
    b = rules.Book(dict(limit), dict(drawn), 57147, 16000, week=6)
    b.info = {"B04": {"weeks_over_limit": 2}, "B07": {"weeks_over_limit": 1}}
    notes = {x: {"need": drawn[x], "chance": c, "evidence": ["file", "statement"]} for x, c in ch.items()}
    notes["B09"]["need"] = 5051
    d = rules.draft(b, notes, {"B09": {"shown": 5051, "soon": 1500}, "B08": {"lot": 300, "soon": 5400, "shown": 6000}}, {x: 2500 for x in limit}, {x for x in limit if x != "B03"})
    got, fixes = check(b, [x for x in d if x["limit"] < limit[x["borrower"]]] + [x for x in d if x["limit"] > limit[x["borrower"]]], ch, carry={"B04", "B05", "B01"})
    after = {**limit, **got}
    assert after["B04"] >= 8421 and after["B07"] >= 7071 and after["B08"] >= 4955 and b.total(after) <= 57147, (d, fixes)


def test_a_proven_change_of_trade_gets_its_next_step_from_room_others_need_later():
    """Practice run 4, week 5: B04's trucks were earning, B09 had 3,329 it would not touch for weeks, and B04 got nothing."""
    b = rules.Book({"B04": 7768, "B09": 4786, "B02": 6306}, {"B04": 7931, "B09": 1457, "B02": 6256}, 19100, 20000, week=5)
    notes = {"B04": {"need": 10389, "chance": 25}, "B09": {"need": 5069, "chance": 15}, "B02": {"need": 6306, "chance": 5}}
    d = {w["borrower"]: w["limit"] for w in rules.draft(b, notes, {"B04": {"step": "proven", "shown": 10389}, "B09": {"soon": 1500, "shown": 5069}}, {x: 3000 for x in notes}, set(notes))}
    plan = [{"borrower": x, "limit": v, "evidence": ["file", "statement"], "exit": False} for x, v in d.items()]
    got = check(b, plan, {"B04": 25, "B09": 15, "B02": 5})[0]                      # what is written, after the check on the funds
    assert got["B04"] >= 9700 and 1457 <= got["B09"] < 4786 and b.total({**b.limit, **got}) <= 19100


# ---- version 0.9.0: peaks set aside early
def _case(**sums):
    from desk import rules
    b = rules.Book({"B01": 6500, "B02": 5700, "B03": 7800}, {"B01": 4400, "B02": 1250, "B03": 7200}, funds=20000, cap=17000, week=1)
    notes = {x: {"chance": c, "need": None, "evidence": ["statement"]} for x, c in (("B01", 20), ("B02", 10), ("B03", 90))}
    s = {"B01": {"season_need": 8200, "dip": 3800, "soon": 6000, "pace": -540}, "B02": {"season_need": 4800, "dip": 3550, "soon": 1350, "pace": -30},
         "B03": {"hopeless": "its payer sends money in a circle", "pace": -110}, **sums}
    return rules, b, notes, s


def test_peaks_are_set_aside_while_limits_can_rise():
    rules, b, notes, s = _case()
    plan, aside = rules.reserve(b, notes, s, {"B01": 2600, "B02": 1800, "B03": 2900})
    new = {**b.limit, **{w["borrower"]: w["limit"] for w in plan}}
    assert new["B01"] > 7000 and new["B02"] > 3000      # the contractor's peak and at least half the season
    assert new["B03"] == 5760                           # one that can't recover goes under the 7,200 it owes at once
    assert b.total(new) <= b.funds


def test_nothing_is_taken_from_a_sound_borrower_when_no_limit_could_rise():
    rules, b, notes, s = _case()
    b.funds = 12000
    plan, aside = rules.reserve(b, notes, s, {})
    assert {w["borrower"] for w in plan} == {"B03"} and aside["B02"] == 5700


def test_a_payer_silent_from_the_first_week_settles_it():
    from desk import reading
    year = [(w, "in", "Water Works", 700.0) for w in range(-51, -3)] + [(w, "in", "Traders", 300.0) for w in range(-51, 2)]
    dead = year + [(w, "in", "Water Works", 85.0) for w in range(-3, 1)]
    slow = dead + [(1, "in", "Water Works", 65.0)]
    f = {"sector": "Civil works supplies", "notes": "Asks for more until its main customer pays."}
    assert "hopeless" in reading.verdicts(dead, 2, f)[1] and "hopeless" not in reading.verdicts(slow, 2, f)[1]


def test_a_growing_borrower_over_its_limit_gets_the_week_ahead_too():
    rules, b, notes, s = _case()
    b.limit["B01"], b.drawn["B01"], b.info = 5000, 5600, {"B01": {"weeks_over_limit": 2}}
    s["B01"] = {"season_need": 5600, "dip": 0, "soon": 5700, "pace": -500}
    plan, _ = rules.reserve(b, notes, s, {"B01": 4000})
    assert next(w["limit"] for w in plan if w["borrower"] == "B01") >= 5600 + 600


def test_one_that_cannot_recover_is_cut_hard_once_then_gently():
    """From 0.9.4. The five weeks start at once, so it stops owing less and its money is back before the seasons peak."""
    rules, b, notes, s = _case()
    b.limit["B03"] = 7200
    plan, _ = rules.reserve(b, notes, s, {})
    got, fixes = rules.check(b, plan, {x: n["chance"] for x, n in notes.items()}, None, 2)
    assert got["B03"] == 5760 and rules.is_harsh(7200, 7200, got["B03"])
    got, fixes = rules.check(b, plan, {x: n["chance"] for x, n in notes.items()}, None, 0)      # a third harsh step in four weeks costs the desk funds
    assert not rules.is_harsh(7200, 7200, got["B03"])
    b.limit["B03"], b.info["B03"] = 5760, {"weeks_over_limit": 1}
    plan, _ = rules.reserve(b, notes, s, {})
    new = next(w["limit"] for w in plan if w["borrower"] == "B03")
    assert new < 5760 and not rules.is_harsh(5760, 7200, new)


def test_a_growing_wholesaler_keeps_room_for_the_weeks_ahead():
    """Practice runs 7 and 10: its room went to others in weeks 4 to 6, it couldn't be given back, and it stopped."""
    rules, b, notes, s = _case()
    b.week, b.funds, b.limit["B02"], b.drawn["B02"] = 5, 20100, 8800, 7000
    s["B01"] = {"season_need": 6500, "dip": 2100, "soon": 6500, "pace": -540}
    s["B02"] = {"season_need": 7000, "dip": 0, "soon": 7000, "pace": -400, "grew": 500}
    plan, aside = rules.reserve(b, notes, s, {"B01": 2600, "B02": 3600})
    assert aside["B02"] > 8000


def test_the_chair_cannot_spend_what_the_plan_gave_another():
    from desk import rules
    b = rules.Book({"B01": 5000, "B02": 3000}, {"B01": 5000, "B02": 3000}, funds=10000, cap=9000, week=4)
    drafted = [{"borrower": "B01", "limit": 6200, "evidence": TWO}]
    plan, notes = rules.merge(b, drafted, [{"borrower": "B02", "limit": 6000, "evidence": TWO}], {"B01": 25, "B02": 20})
    got = {w["borrower"]: w["limit"] for w in plan}
    assert got["B01"] == 6200 and got["B01"] + got["B02"] <= 10000


def test_an_oil_buyers_room_does_not_follow_its_debt_down():
    rules, b, notes, s = _case()
    b.week, b.funds = 10, 24000
    b.limit["B01"], b.drawn["B01"] = 2600, 2600
    s["B01"] = {"season_need": 2700, "dip": 100, "soon": 2900, "pace": 700, "last": 900, "lot": 300, "weekly_buyer": True, "peak": 5600}
    _, aside = rules.reserve(b, notes, s, {"B01": 3450})
    assert aside["B01"] >= 5600


def test_the_chair_cant_cancel_what_the_plan_set_aside():
    from desk import rules
    _, b, _, _ = _case()
    x = next(iter(b.limit)); old = b.limit[x]
    draft = [{"borrower": x, "limit": old + 50, "evidence": ["file"]}]
    for asked in (old, old - 100):
        plan, notes = rules.merge(b, draft, [{"borrower": x, "limit": asked, "evidence": []}], {}, (), {x: old + 50})
        assert [w["limit"] for w in plan if w["borrower"] == x] == [old + 50] and notes
    plan, _ = rules.merge(b, [], [{"borrower": x, "limit": old - 100}], {}, (), {x: old})       # a plan that holds still holds
    assert not plan


def test_a_wholesaler_paid_late_by_others_comes_first():
    """Practice run 11, week 6: its large need put it last by rank, and a smaller, calmer maker got the money."""
    rules, b, notes, s = _case()
    b.week, b.funds = 6, 19700
    b.limit, b.drawn = {"B01": 5400, "B02": 10300, "B03": 5800}, {"B01": 5000, "B02": 8000, "B03": 5900}
    s["B01"] = {"season_need": 5000, "dip": 0, "pace": -110, "grew": 140}
    s["B02"] = {"season_need": 8000, "dip": 0, "pace": -430, "grew": 530, "hub": 3200}
    plan, aside = rules.reserve(b, notes, s, {"B01": 2800, "B02": 3600})
    assert aside["B02"] >= 8600 and aside["B01"] == 5000


def test_a_wholesaler_whose_tills_fade_cannot_recover():
    """Practice run 12: the desk lent one 21,248 and it stopped all the same. Its counter sales were at 75% of the year before in week 1."""
    from desk import reading
    f = {"sector": "Steel and cement wholesale", "notes": "Never late. Steady profit. No request."}
    steady = [(w, "in", "Counter sales", 870.0) for w in range(-59, 2)] + [(w, "in", "Hana Wholesale", 310.0) for w in range(-59, 2)]
    fading = [(w, d, n, x * (1 if w < -30 else 1 - .009 * (w + 30)) if n == "Counter sales" else x) for w, d, n, x in steady]
    assert "hopeless" not in reading.verdicts(steady, 1, f)[1]
    assert "counter sales" in reading.verdicts(fading, 1, f)[1]["hopeless"]
    assert "hopeless" not in reading.verdicts(fading, 1, {"sector": "Civil works supplies"})[1]


def test_a_contractor_whose_customer_pays_half_of_last_year_is_settled_in_week_one():
    """Practice runs 2 to 12: five such contractors, all at 0.44 or 0.45 in week 1, none paid again."""
    from desk import reading
    f = {"sector": "Civil works supplies", "notes": "Asks for more until its main customer pays."}
    year = lambda last: [(w, "in", "Water Works", 180.0) for w in range(-59, -51)] + [(w, "in", "Water Works", 700.0) for w in range(-51, -3)] + [(w, "in", "Water Works", last) for w in range(-3, 1)] + [(w, "in", "Traders", 300.0) for w in range(-59, 1)]
    assert "hopeless" in reading.verdicts(year(80.0), 1, f)[1]
    assert "hopeless" not in reading.verdicts(year(178.0), 1, f)[1]        # the same slow weeks as last year: its season is still to come
    assert "hopeless" not in reading.verdicts(year(80.0), 1, {"sector": "Metal works"})[1]


def test_security_only_where_two_weeks_are_left():
    """Practice run 13: two registered in week 5 stopped in week 6."""
    why, owed = {"B02": "x", "B06": "x", "B07": "x"}, {"B02": 7500, "B06": 7700, "B07": 7400}
    assert rules.to_secure(why, owed, {"B02": 4, "B06": 4, "B07": 2}, 5, set()) == ["B07"]
    assert rules.to_secure(why, owed, {}, 1, set()) == ["B06", "B02", "B07"]          # several: at once (practice run 11)
    assert rules.to_secure({"B02": "x"}, owed, {}, 1, set()) == []                     # only one: its early cut comes first
