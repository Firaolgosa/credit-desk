"""Recorded practice quarters played again with today's rules. A change that loses a sound borrower in one of them fails here, before it costs a run."""
import glob, os, sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tools import replay  # noqa: E402

PATHS = sorted(glob.glob(os.path.join(replay.KEEP, "*.json.gz")))
# Who could not recover and shows it in week 1. The builder that takes the money out shows it only after its first money, so it isn't here
WEEK_1 = {"01a2d006": {"B03", "B05"}, "01a2d027": {"B01", "B06", "B10"}, "01a2d046": {"B03"}, "01a2d066": {"B03", "B06"}, "01a2d105": {"B02", "B06", "B07"}, "01a2d123": {"B07"},
          "01a2d140": {"B03"}, "01a2d15d": {"B02", "B09"}, "01a2d528": {"B01", "B09"}, "01a2d548": {"B04", "B08", "B09"}, "01a2d572": {"B02", "B06", "B07"}, "01a2d59a": {"B01", "B09"}}


@pytest.mark.parametrize("path", PATHS, ids=lambda p: os.path.basename(p)[:8])
def test_no_sound_borrower_is_lost(path):
    q = replay.load(path); got, run = replay.play(q), q["run"][:8]
    assert not got["lost"], got["lost"]
    assert got["skips"] <= 5
    assert all(got["doomed"][b][0] - w >= 2 for b, w in got["secured"].items() if b in got["doomed"]), got["secured"]
    if run in WEEK_1:
        assert set(got["given_up_week_1"]) == WEEK_1[run]
    assert all(week <= 9 for week, _ in got["doomed"].values())


def test_the_quarters_are_there():
    assert set(WEEK_1) <= {os.path.basename(p)[:8] for p in PATHS}


def test_the_oil_buyer_mostly_gets_its_loads():
    """Practice run 13 lost no sound borrower and still scored only 63: its oil buyer skipped four loads of twelve. Version 0.9.8 skips 5.5 a quarter in these replays."""
    skips = [replay.play(replay.load(p))["skips"] for p in PATHS]
    assert sum(skips) / len(skips) <= 3.5, skips
