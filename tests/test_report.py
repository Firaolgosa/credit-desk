from tools.report import load, render

from .fake import FakeDesk, model
from .test_desk import RAISE, desk, play


def test_the_report_holds_what_the_run_decided(tmp_path):
    w = FakeDesk(); d = desk(tmp_path, w, model([{**RAISE, "cost_to_others": "B07 waits", "reverse": "sales fall"}]))

    async def before(event):
        w.phase = "valued" if event == "end" else "open"
    play(d, w, [("t1", 1), ("t2", 2), ("end", 13)], before)
    r = render("r1", *load(tmp_path / "runs/r1"), "LINK", "50", "practice")
    assert "| B05 | B05 | 5,200 | 6,000 | 7,500 |" in r                    # the brief's layout: drawn, limit, then each week
    assert "B07 waits" in r and "sales fall" in r and "LINK" in r
    assert "| Checks | B05 | asked 20000, given 10880" in r and "given 7500" in r and "| Chair | B02 | analyst's 10% became 70%" in r
    assert "| B02 | 70% | yes |" in r and "Mean squared error by week filed: week 2" in r


def test_a_run_with_no_weeks_still_gets_a_page():
    assert "Model calls by part: none" in render("r0", [], {}, "l", "s", "graded")
