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
    assert new == {"B02": 5345} and notes[-1]["rule"] == "funds"


def test_owners_are_counted_together():
    b = book(cap=9500, groups=groups_from_owners({"B02": ["Ato Abebe  Kebede"], "B03": ["abebe kebede"], "B01": ["Abebe"]}))
    new, notes = check(b, [ask("B02", 6000)], {"B02": 5})
    assert b.group("B02") == {"B02", "B03"} and new == {"B02": 5500} and "central bank" in notes[0]["rule"]


def test_no_raise_without_two_records_known_funds_or_a_fair_chance():
    assert check(book(), [ask("B02", 5500, evidence=None) | {"evidence": ["file"]}], {"B02": 5})[0] == {}
    assert check(book(cap=None), [ask("B02", 5500)], {"B02": 5})[0] == {}
    assert check(book(), [ask("B02", 5500)], {"B02": 45})[0] == {}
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
                assert sum(b.use(y, after[y]) for y in b.group(x)) <= b.cap and v <= lim[x] * 1.25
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
    assert rules.trim(b, b.limit, {"B03": 5, "B04": 10}) == {"B04": 2800, "B03": 5200}      # no need known: the likeliest to stop first


def test_a_visit_that_was_never_made_is_no_evidence():
    assert rules.held(["file", "visit", "rumour"], None) == ["file"]
    assert rules.held(["file", "visit"], [{"week": 1}]) == ["file", "visit"]
