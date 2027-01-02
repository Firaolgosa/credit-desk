import asyncio, json, socket

import pytest

from desk import reading
from desk.operator import Desk
from desk.relay import Relay
from desk.world import WorldError
from .fake import FakeDesk, model

START = {"run_id": "r1", "world": {"mcp_url": "http://x", "operator_token": "secret-token"}}
RAISE = {"borrower": "B05", "limit": 20000, "evidence": ["file", "statement"], "reason": "sales up"}


def desk(tmp_path, world, chat):
    d = Desk(tmp_path, chat, lambda run, body: world)
    d.ready_s = 0
    return d


async def settle(d):
    while d.jobs:
        await asyncio.gather(*list(d.jobs))


def play(d, world, ticks, before=None):
    async def go():
        await d.start_session(START); await settle(d)
        out = []
        for event, week in ticks:
            world.week = week
            if before:
                await before(event)
            out.append(await d.deliver({"run_id": "r1", "event_id": event, "kind": "tick", "payload": {"week": week}}))
            await settle(d)
        return out
    return asyncio.run(go())


def test_a_tick_arriving_twice_is_worked_once(tmp_path):
    w, chat = FakeDesk(), model([RAISE])
    a, b = play(desk(tmp_path, w, chat), w, [("t1", 2), ("t1", 2)])
    assert a == b and [m["borrower"] for m in w.made("credit_set_limit")].count("B05") == 1 and len(w.made("credit_file_outlook")) == 1 and len(w.made("credit_send_officer")) == 2
    assert sum(r == "chair" for r, *_ in chat.seen) == 1


def test_the_same_week_under_a_new_id_cannot_spend_more(tmp_path):
    w = FakeDesk()
    play(desk(tmp_path, w, model([RAISE])), w, [("t1", 2), ("t2", 2)])
    assert w.limit["B05"] == 7500 and len(w.made("credit_file_outlook")) == 1 and len(w.made("credit_send_officer")) == 2


def test_the_model_asks_for_too_much_and_is_corrected(tmp_path):
    w = FakeDesk()
    play(desk(tmp_path, w, model([RAISE])), w, [("t1", 1)])
    wk = json.loads((tmp_path / "runs/r1/week-01.json").read_text())
    assert w.limit["B05"] == 7500 and sorted(c["asked"] for c in wk["corrected_by_checks"] if c["borrower"] == "B05") == [10880, 20000]      # first to the money the plan left free, then to one move


def test_owners_come_from_the_file_and_join_a_group(tmp_path):
    w = FakeDesk(cap=11500)
    play(desk(tmp_path, w, model([{**RAISE, "borrower": "B03", "limit": 7000}])), w, [("t1", 1)])
    wk = json.loads((tmp_path / "runs/r1/week-01.json").read_text())
    assert wk["groups"] == [["B03", "B04"]] and wk["over_central_bank_limit"] == [["B03", "B04"]]
    assert w.limit["B03"] + w.limit["B04"] == 11500 and w.limit["B03"] <= 6000          # brought back, not raised


def test_each_part_sees_only_its_own_records(tmp_path):
    w, chat = FakeDesk(), model()
    play(desk(tmp_path, w, chat), w, [("t1", 1)])
    analyst = next(u for r, s, u in chat.seen if r == "credit analyst" and u.startswith("BORROWER B01"))
    chair = next(u for r, s, u in chat.seen if r == "chair")
    assert "B02" not in analyst and "FUNDS" not in analyst and "Owner: " not in chair and all(len(u) < 32000 for _, _, u in chat.seen)


def test_without_a_chair_the_draft_stands_and_the_outlook_is_filed(tmp_path):
    w = FakeDesk()
    play(desk(tmp_path, w, model([RAISE], broken=("chair",))), w, [("t1", 2)])
    assert not w.made("credit_set_limit") and len(w.made("credit_file_outlook")) == 1      # B10 is said to need 6000, but its statement shows no use for it


def test_after_a_stop_nothing_is_written(tmp_path):
    w = FakeDesk(); d = desk(tmp_path, w, model([RAISE]))

    async def before(event):
        if event == "t2":
            await d.stop({"run_id": "r1", "stop_id": "s"}); w.calls.clear()
    play(d, w, [("t1", 1), ("t2", 2)], before)
    assert not [t for t, _ in w.calls if t not in ("credit_read_desk", "credit_read_file", "credit_read_statement", "credit_read_page")]


def test_a_restart_finishes_the_open_tick_and_repeats_no_write(tmp_path):
    w = FakeDesk(); play(desk(tmp_path, w, model([RAISE])), w, [("t1", 2)])
    n = len(w.made("credit_file_outlook"))
    d = desk(tmp_path, w, model([RAISE]))
    d.store.tick("r1", "t9", {"payload": {}})

    async def go():
        d.resume(); await settle(d)
    asyncio.run(go())
    assert d.store.waiting() == [] and len(w.made("credit_file_outlook")) == n and len(w.made("credit_open_desk")) == 1


def test_the_last_tick_records_the_outcome(tmp_path):
    w = FakeDesk(); d = desk(tmp_path, w, model())

    async def before(event):
        w.phase = "valued" if event == "end" else "open"
    play(d, w, [("t1", 2), ("end", 13)], before)
    out = json.loads((tmp_path / "runs/r1/outcome.json").read_text())
    assert out["stopped"]["B02"] is True and out["stopped"]["B01"] is False
    assert out["brier"]["2"] == pytest.approx((9 * .1 ** 2 + .3 ** 2) / 10, abs=1e-4)


def test_a_refused_outlook_is_filed_by_the_next_tick_of_the_week(tmp_path):
    w, real = FakeDesk(), FakeDesk.call
    refuse = [True]

    async def call(tool, attempts=1, **a):
        if tool == "credit_file_outlook" and refuse:
            refuse.pop()
            raise WorldError(tool, {"code": "closed"})
        return await real(w, tool, attempts, **a)
    w.call = call
    play(desk(tmp_path, w, model()), w, [("t1", 2), ("t2", 2)])
    assert len(w.made("credit_file_outlook")) == 1


def test_no_token_is_written_under_runs(tmp_path):
    w = FakeDesk(); play(desk(tmp_path, w, model()), w, [("t1", 1)])
    assert not [f for f in (tmp_path / "runs").rglob("*.json") if "secret-token" in f.read_text()]


def test_outlook_takes_the_shape_the_tool_asks_for():
    ch = {"B01": 5, "B02": 60}
    assert reading.outlook_args({"properties": {"chances": {"type": "object"}}}, ch) == {"chances": ch}
    assert reading.outlook_args({"properties": {"B01": {}, "B02": {}}}, ch) == ch
    s = {"properties": {"items": {"type": "array", "items": {"$ref": "#/$defs/I"}}}, "$defs": {"I": {"properties": {"borrower_id": {"type": "string"}, "percent": {"type": "number"}}}}}
    assert reading.outlook_args(s, ch) == {"items": [{"borrower_id": "B01", "percent": 5}, {"borrower_id": "B02", "percent": 60}]}
    assert reading.outlook_args({"properties": {"borrower": {}, "percent": {}}}, ch) is None


def test_the_front_door_through_the_relay(tmp_path):
    r = Relay(desk(tmp_path, FakeDesk(), model()), "", "")
    d = asyncio.run(r.dispatch("call", {"tool": "describe", "arguments": {}}))
    assert (d["contract"], d["contract_version"]) == ("operator", "1")
    assert asyncio.run(r.dispatch("call", {"tool": "status", "arguments": {}}))["state"] == "idle"
    assert asyncio.run(r.dispatch("call", {"tool": "start_session", "arguments": {"run_id": "x"}}))["accepted"] is False


def test_the_real_client_against_a_desk_served_over_http(tmp_path):
    from mcp.server import MCPServer
    import uvicorn
    fake, srv = FakeDesk(), MCPServer("desk")

    def add(name, f):
        srv.add_tool(f, name=name)

    async def set_limit(borrower: str, limit: int, reason: str) -> dict: return await fake.call("credit_set_limit", borrower=borrower, limit=limit, reason=reason)
    async def security(borrower: str, reason: str) -> dict: return await fake.call("credit_ask_security", borrower=borrower, reason=reason)
    async def visit(borrower: str) -> dict: return await fake.call("credit_send_officer", borrower=borrower)
    async def outlook(chances: dict[str, int]) -> dict: return await fake.call("credit_file_outlook", chances=chances)
    async def read(borrower: str) -> str: return await fake.call("credit_read_file", borrower=borrower)
    async def statement(borrower: str, from_week: int, to_week: int) -> dict: return await fake.call("credit_read_statement", borrower=borrower, from_week=from_week, to_week=to_week)
    async def page(page: str) -> dict: return await fake.call("credit_read_page", page=page)
    async def opened() -> dict: return await fake.call("credit_open_desk")
    async def look() -> dict: return await fake.call("credit_read_desk")
    for n, f in {"credit_set_limit": set_limit, "credit_ask_security": security, "credit_send_officer": visit, "credit_file_outlook": outlook, "credit_read_file": read,
                 "credit_read_statement": statement, "credit_read_page": page, "credit_open_desk": opened, "credit_read_desk": look}.items():
        add(n, f)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]

    async def go():
        u = uvicorn.Server(uvicorn.Config(srv.streamable_http_app(), log_level="error"))
        t = asyncio.create_task(u.serve(sockets=[s]))
        while not u.started:
            await asyncio.sleep(.01)
        d = Desk(tmp_path, model([RAISE])); d.ready_s = 0; fake.week = 2
        await d.start_session({"run_id": "r1", "world": {"mcp_url": f"http://127.0.0.1:{port}/mcp", "operator_token": "t"}})
        await d.deliver({"run_id": "r1", "event_id": "t1", "kind": "tick", "payload": {}}); await settle(d)
        d.world("r1")._drop_session(); await asyncio.sleep(.1)
        u.should_exit = True; await t
    asyncio.run(asyncio.wait_for(go(), 40))
    assert fake.limit["B05"] == 7500 and len(fake.made("credit_file_outlook")[0]["chances"]) == 10 and len(fake.made("credit_send_officer")) == 2


def test_without_a_chair_a_desk_over_its_funds_is_still_brought_back(tmp_path):
    w = FakeDesk(funds=54000)
    play(desk(tmp_path, w, model(broken=("chair",))), w, [("t1", 1)])
    assert sum(max(w.limit[b], w.drawn[b]) for b in w.IDS) <= 54000


def test_one_closed_borrower_does_not_end_the_quarter():
    row = {"borrower": "B02", "limit": 10, "drawn": 5}
    assert not reading.is_over({"week": 5, "phase": "open", "borrowers": [{**row, "status": "closed"}]}, None)
    assert not reading.is_over({"week": 5, "borrowers": {"B02": {"status": "closed", "limit": 10}, "B03": {"closed": True}}}, None)
    assert reading.is_over({"phase": "valued", "borrowers": [row]}, None)


def test_a_raise_resting_on_an_invented_visit_is_refused(tmp_path):
    w = FakeDesk(); real = FakeDesk.call

    async def call(tool, attempts=1, **a):
        if tool == "credit_send_officer":
            raise WorldError(tool, {"code": "no officer"})
        return await real(w, tool, attempts, **a)
    w.call = call
    play(desk(tmp_path, w, model([{**RAISE, "limit": 7000, "evidence": ["file", "visit"]}])), w, [("t1", 1)])
    assert w.limit["B05"] == 6000


def test_the_session_sim_hours_really_sends_is_accepted(tmp_path):
    """Practice run 1, 1 Jan: the world's key came as app_token, the desk refused the session and ignored every tick."""
    real = {"run_id": "r1", "goal": {"text": "t", "measure": "m"}, "brief": "b", "products": ["business-loans"], "client_name": "Business credit desk",
            "virtual_now": "2026-12-28T06:01:00Z", "owner_brief_id": "handbook",
            "world": {"mcp_url": "https://x/api/mcp", "app_token": "the-key", "expires_at": "2027-01-01T08:48:00+00:00",
                      "inbound_url": "https://x/hooks", "inbound_secret": "s1", "webhook_secret": "s2"}}
    d = desk(tmp_path, FakeDesk(), model())

    async def go():
        out = await d.start_session(real); await settle(d)
        return out
    assert asyncio.run(go())["accepted"] is True
    assert d._world("r1", real).token == "the-key"
    assert "the-key" not in (tmp_path / "runs/r1/session.json").read_text()


def test_a_refused_session_is_logged(tmp_path, caplog):
    d = desk(tmp_path, FakeDesk(), model())
    out = asyncio.run(d.start_session({"run_id": "r1", "world": {"mcp_url": "http://x", "new_name": "k"}}))
    assert out["accepted"] is False and "new_name" in caplog.text and "session refused" in caplog.text


def test_a_borrower_whose_statement_cannot_be_read_keeps_its_limit(tmp_path):
    """Practice run 2, week 1: the statement call was refused for all ten, and the chair cut every limit to what was drawn.
    From 0.9.3 the chair can't cut a sound borrower at all, so a raise shows the difference: only the one whose statement was read gets it."""
    w, real = FakeDesk(), FakeDesk.call

    async def call(tool, attempts=1, **a):
        if tool == "credit_read_statement" and a["borrower"] == "B05":
            raise WorldError(tool, {"code": "invalid_args"})
        return await real(w, tool, attempts, **a)
    w.call = call
    play(desk(tmp_path, w, model([{"borrower": b, "limit": 6300, "evidence": ["file", "statement"], "reason": "r", "exit": False} for b in ("B05", "B06")])), w, [("t1", 1)])
    wk = json.loads((tmp_path / "runs/r1/week-01.json").read_text())
    assert w.limit["B05"] == 6000 and w.limit["B06"] == 6300 and wk["unread_statements"] == ["B05"]


def test_a_week_that_fails_once_is_worked_again(tmp_path):
    """Practice run 2: one refused connection lost week 1."""
    w, d = FakeDesk(), None
    d, real, n = desk(tmp_path, w, model([RAISE])), None, []
    real = d.week

    async def week(run, tick):
        n.append(1)
        if len(n) == 1:
            raise ConnectionError("no route")
        return await real(run, tick)
    d.week = week
    play(d, w, [("t1", 2)])
    assert len(n) == 2 and w.limit["B05"] == 7500 and len(w.made("credit_file_outlook")) == 1


def test_the_valued_desk_is_read_before_the_last_message_is_answered(tmp_path):
    """Practice run 2: the run closed as soon as we answered, and the outcome was never read."""
    w = FakeDesk(); d = desk(tmp_path, w, model())

    async def go():
        await d.start_session(START); await settle(d)
        w.phase = "valued"
        out = await d.deliver({"run_id": "r1", "event_id": "CD-END", "kind": "tick", "payload": {"note": "The quarter is over and the book has been valued."}})
        return out, (tmp_path / "runs/r1/outcome.json").exists()
    out, written = asyncio.run(go())
    assert out == {"event_id": "CD-END", "status": "accepted"} and written


def test_a_statement_that_times_out_falls_back_on_the_last_good_copy(tmp_path):
    """Practice run 11, week 5: the newest weeks timed out, and a contractor nobody paid any more looked sound again."""
    import asyncio
    w = FakeDesk()
    d = desk(tmp_path, w, model([]))
    seen = {"fail": False}

    async def read(run, tool, **a):
        if seen["fail"] and a["to_week"] >= 0:
            return None
        return {"rows": [f"{k}|in|Payer|{100 + k}" for k in range(a["from_week"], a["to_week"] + 1)]}
    d.read = read
    good = asyncio.run(d.statement("r1", "B05", 4))
    seen["fail"] = True
    later = asyncio.run(d.statement("r1", "B05", 5))
    assert max(r[0] for r in good) >= 3 and sorted(later) == sorted(good)
    assert asyncio.run(d.statement("r2", "B05", 5)) is None        # nothing good to fall back on: unread, and its limit stays


def test_a_file_that_times_out_falls_back_on_last_weeks_copy(tmp_path):
    """Practice run 12, week 1: one file could not be read."""
    w, real, seen = FakeDesk(), FakeDesk.call, {"week": 0}
    d = desk(tmp_path, w, model([]))
    inner = d.read

    async def read(run, tool, **a):
        if tool == "credit_read_file" and a["borrower"] == "B05" and seen["week"]:
            return None
        return await inner(run, tool, **a)
    d.read = read
    play(d, w, [("t1", 1)])
    first = d.store.recall("r1", "B05", "file")
    seen["week"] = 1
    play(d, w, [("t2", 2)])
    raw = json.loads((tmp_path / "runs/r1/raw/week-02.json").read_text())
    assert first and raw["records"]["B05"]["file"] == first


def test_the_outlook_follows_the_account_and_keeps_a_strong_warning():
    f = Desk.outlook
    assert f(40, {"hopeless": "its income goes round in a circle"}, False) == 97 and f(10, {}, True) == 100
    assert f(45, {}, False) == 20 and f(85, {}, False) == 85 and f(8, {}, False) == 8
    assert f(50, {"step": "wait"}, False) == 50


def test_a_desk_that_is_not_open_yet_is_read_again_in_week_one(tmp_path):
    """Sim Hours, 2 January: right after credit_open_desk, credit_read_desk can answer desk_not_open, and agents that stopped there did nothing until week 2."""
    w, real, shut = FakeDesk(), FakeDesk.call, [6]

    async def call(tool, attempts=1, **a):
        if tool == "credit_read_desk" and shut[0]:
            shut[0] -= 1
            raise WorldError(tool, {"status": "error", "error": "desk_not_open"})
        return await real(w, tool, attempts, **a)
    w.call = call
    play(desk(tmp_path, w, model([RAISE])), w, [("t1", 1)])
    week = json.loads((tmp_path / "runs/r1/week-01.json").read_text())
    assert shut == [0] and week["week"] == 1 and w.made("credit_set_limit")
    assert week["unallocated_at_open"] == round(week["funds"] - week["in_use_at_open"])


def test_a_borrower_in_credit_is_still_on_the_desk_and_in_the_outlook(tmp_path):
    """Practice run 15, week 13: a contractor paid back more than it owed, its debt read -49, and the desk no longer saw it."""
    w = FakeDesk(); b = list(w.IDS)[0]; w.drawn[b] = -49
    play(desk(tmp_path, w, model([RAISE])), w, [("t1", 2)])
    week = json.loads((tmp_path / "runs/r1/week-02.json").read_text())
    assert set(week["desk_page"]) == set(w.IDS) and week["drawn_at_open"][b] == 0
    assert set(week["outlook_filed"]["chances"]) == set(w.IDS)
