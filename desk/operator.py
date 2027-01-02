"""The front door (operator@1.0.0) and the week's work."""
import asyncio, json, logging, os, pathlib, time

from . import parts, reading, rules
from .llm import chat_json, services
from .relay import scrub
from .store import Store
from .world import World, WorldError

log = logging.getLogger("desk")
VERSION = "0.9.12"
STRONG = 70          # a model's chance from here up is acted on even where the account shows nothing
OUTLOOK_WEEKS = (2, 6, 10)
VISITS = 2                  # a week


def world_key(world):
    """Sim Hours sends the key to the run's tools as app_token (practice run 1, 1 Jan)."""
    return next((world[k] for k in ("app_token", "operator_token", "token") if world.get(k)), None)


class Desk:
    def __init__(self, root, chat=chat_json, make_world=None):
        self.root = pathlib.Path(root)
        (self.root / "run-data").mkdir(parents=True, exist_ok=True)
        self.store = Store(str(self.root / "run-data" / "desk.db"))
        self.chat, self.make_world = chat, make_world or self._world
        self.worlds, self.jobs, self.locks, self.sending = {}, set(), {}, set()
        self.week_s = float(os.environ.get("WEEK_BUDGET_S", "100"))      # a practice week is about two real minutes
        self.ready_s = float(os.environ.get("READY_POLL_S", "5"))
        self.at_once = asyncio.Semaphore(int(os.environ.get("ANALYSTS_AT_ONCE", "5")))

    # ---------------------------------------------------------------- front door
    async def describe(self, a):
        return {"contract": "operator", "contract_version": "1", "name": "credit-desk", "version": VERSION,
                "models": [m for m, _, _ in services()]}

    async def start_session(self, a):
        run, world = str(a.get("run_id") or ""), a.get("world") or {}
        if not run or not world.get("mcp_url") or not world_key(world):
            log.error("session refused for run %r: world came with %s", run, sorted(world))     # names only, never values
            return {"accepted": False, "message": "run_id, world.mcp_url and a world token are needed"}
        if self.store.open(run, a):
            self.write(run, "session.json", scrub({**a, "agent_version": VERSION, "models": (await self.describe({}))["models"]}))
            self.spawn(self.open_desk(run))
        return {"accepted": True, "message": "The desk is opening."}

    async def deliver(self, a, wait_s=None):
        run, event = str(a.get("run_id") or self.only_run() or ""), str(a.get("event_id") or "")
        answer = {"event_id": event, "status": "accepted"}      # Sim Hours refuses any other field here (contract check, 30 Dec)
        if not event or not self.store.q("SELECT 1 FROM sessions WHERE run=?", run):
            return {**answer, "status": "ignored"}      # no such session
        if a.get("kind") not in (None, "tick"):
            return {**answer, "status": "ignored"}      # this desk works on ticks
        if reading.is_over(None, a.get("payload")) and not self.store.stopped(run):
            # The run closes as soon as this message is answered (practice run 2), so the valued desk is read before the answer.
            if self.store.tick(run, event, a):
                try:
                    self.review(run, await asyncio.wait_for(self.world(run).call("credit_read_desk", attempts=3), 60))
                except Exception as e:
                    log.error("the valued desk could not be read: %r", e)
                self.store.tick_state(run, event, "done")
            return answer
        if self.store.tick(run, event, a):          # a repeat gets the same answer and starts nothing
            self.spawn(self.work(run))
        return answer

    async def status(self, a):
        run = str(a.get("run_id") or self.only_run() or "")
        busy = [t["event_id"] for t in self.store.waiting(run)]
        return {"state": "stopped" if self.store.stopped(run) else "working" if busy else "idle", "in_flight": busy}

    async def stop(self, a):
        run = str(a.get("run_id") or self.only_run() or "")
        self.store.stop(run, str(a.get("stop_id")))
        return {"stopped": True, "open_actions": 0}

    def only_run(self):
        r = self.store.q("SELECT run FROM sessions ORDER BY rowid DESC LIMIT 1")
        return r[0]["run"] if r else None

    def resume(self):
        """After a restart: ticks taken but not finished are worked now."""
        for run in {t["run"] for t in self.store.waiting()}:
            self.spawn(self.work(run))

    # ---------------------------------------------------------------- plumbing
    def _world(self, run, body):
        w = body["world"]
        return World(w["mcp_url"], world_key(w), str(self.root / "run-data" / "logs"), run)

    def world(self, run):
        if run not in self.worlds:
            self.worlds[run] = self.make_world(run, json.loads(self.store.q("SELECT body FROM sessions WHERE run=?", run)[0]["body"]))
        return self.worlds[run]

    def spawn(self, coro):
        t = asyncio.create_task(coro)
        self.jobs.add(t)
        t.add_done_callback(lambda t: (self.jobs.discard(t), t.cancelled() or not t.exception() or log.error("job failed", exc_info=t.exception())))

    def write(self, run, name, data):
        p = self.root / "runs" / run / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str))

    async def do(self, run, key, tool, **args):
        """Every write goes through here: never after a stop, and never twice under one key."""
        if self.store.stopped(run):
            return {"refused": "the desk was stopped"}
        key = f"{run}:{key}"
        if not self.store.claim(key, run, tool, args):
            old = self.store.q("SELECT state FROM writes WHERE key=?", key)[0]["state"]
            # sent, but this process never heard the outcome: we were restarted. A visit may have been spent, so it isn't sent again.
            if old == "failed" and tool in ("credit_file_outlook", "credit_open_desk"):
                pass                                # refused or unreachable last time: worth another try
            elif old != "sent" or key in self.sending or tool == "credit_send_officer":
                return {"refused": "already done"}
        self.sending.add(key)
        try:
            out = await self.world(run).call(tool, attempts=1 if tool == "credit_send_officer" else 3, **args)
            self.store.settle(key, "done", out)
            return {"done": out}
        except WorldError as e:
            self.store.settle(key, "failed", e.payload)
            return {"refused": str(e.payload)[:500]}

    async def open_desk(self, run):
        return await self.do(run, "open", "credit_open_desk")

    async def read(self, run, tool, **args):
        try:
            return await self.world(run).call(tool, attempts=3, **args)
        except WorldError as e:
            log.warning("%s %s: %s", tool, args, str(e.payload)[:200])
            return None

    async def statement(self, run, b, week):
        """Every row from week -59 to now, or None when the earlier weeks can't be read. The earlier weeks never change, so they are read once."""
        before, now = reading.ranges(week)
        old = self.store.recall(run, b, "rows")
        if old is None:
            got = await asyncio.gather(*[self.read(run, "credit_read_statement", borrower=b, from_week=a, to_week=z) for a, z in before])
            if None in got:
                return None
            old = [r for g in got for r in reading.rows(g)]
            self.store.keep(run, b, "rows", old, week)
        got = await asyncio.gather(*[self.read(run, "credit_read_statement", borrower=b, from_week=a, to_week=z) for a, z in now])
        new = {(r[0], r[1], r[2]): tuple(r) for r in self.store.recall(run, b, "rows_now") or []}
        if None in got:
            # Practice run 11, week 5: this read timed out and the desk went by last year's rows alone. A contractor whose payer had been silent for three weeks looked
            # sound again and was given 1,687 more. What was read in an earlier week still holds; with none, the statement counts as unread
            if week > 1 and not new and not any(g for g in got):
                return None
            log.warning("statement of %s: the newest weeks could not be read, so the last good copy is used", b)
        new.update({(r[0], r[1], r[2]): tuple(r) for g in got for r in reading.rows(g)})
        self.store.keep(run, b, "rows_now", [list(r) for r in new.values()], week)
        return [tuple(r) for r in old] + list(new.values())

    async def read_book(self, run):
        """The desk as numbers. Polls while the books are being prepared."""
        raw = None
        for _ in range(40):
            raw = await self.read(run, "credit_read_desk")
            b = reading.book(raw)
            if b or self.store.stopped(run):
                break
            if isinstance(raw, str) and "B01" in raw:
                try:
                    b = reading.book((await parts.clerk(self.chat, raw, 30))[0])
                except Exception as e:
                    log.warning("clerk: %s", e)
                if b:
                    break
            await asyncio.sleep(self.ready_s)
        if b:
            guide = self.store.recall(run, "desk", "guide", {})
            b.funds = b.funds if b.funds is not None else guide.get("funds")
            b.cap = b.cap if b.cap is not None else guide.get("cap")
            owners = {x: (self.store.recall(run, x, "note") or {}).get("owners", []) for x in b.limit}
            b.groups += rules.groups_from_owners(owners)
        return raw, b

    # ---------------------------------------------------------------- the week
    async def work(self, run):
        async with self.locks.setdefault(run, asyncio.Lock()):
            tries = {}
            while (todo := self.store.waiting(run)) and not self.store.stopped(run):
                for t in todo[:-1]:                 # a newer week is open: the older one can't be decided any more
                    self.store.tick_state(run, t["event_id"], "superseded")
                t = todo[-1]
                try:
                    await self.week(run, json.loads(t["body"]))
                    self.store.tick_state(run, t["event_id"], "done")
                except Exception as e:
                    log.exception("week failed")
                    tries[t["event_id"]] = tries.get(t["event_id"], 0) + 1
                    if tries[t["event_id"]] < 3:        # the week is still open: work it again, no write is repeated
                        await asyncio.sleep(self.ready_s); continue
                    self.store.tick_state(run, t["event_id"], "failed")
                    self.write(run, f"failed-{t['event_id'][:40].replace('/', '_')}.json", {"error": repr(e)})

    async def week(self, run, tick):
        t0, usage = time.time(), []
        left = lambda share=1.0: max(5, (self.week_s - (time.time() - t0)) * share)
        await self.open_desk(run)                   # does nothing if it is open already
        raw, book = await self.read_book(run)
        if reading.is_over(raw, tick.get("payload")):
            return self.review(run, raw)
        if not book:
            raise RuntimeError("the desk's figures could not be read; no limit was changed")
        payload = tick.get("payload") if isinstance(tick.get("payload"), dict) else {}
        week = book.week if book.week is not None else int(rules.number(payload.get("week")) or self.store.recall(run, "desk", "week", 0) + 1)
        book.week, ids = week, list(book.limit)
        opened = self.store.recall(run, "desk", f"open-{week}") or dict(book.limit)
        self.store.keep(run, "desk", f"open-{week}", opened, week)
        self.store.keep(run, "desk", "week", week, week)

        # 1. read, all at once
        market, *pages = await asyncio.gather(*[self.read(run, "credit_read_page", page=p) for p in ("market", "handbook", "closed-files")])
        files = await asyncio.gather(*[self.read(run, "credit_read_file", borrower=b) for b in ids])
        for i, b in enumerate(ids):                     # a file that times out (practice run 12, week 1): the copy of an earlier week, for what a builder asked for is only written there
            if files[i]:
                self.store.keep(run, b, "file", files[i], week)
            else:
                files[i] = self.store.recall(run, b, "file")
        rows = dict(zip(ids, await asyncio.gather(*[self.statement(run, b, week) for b in ids])))
        blind = [b for b in ids if rows[b] is None]
        by_name = {n.lower(): b for b, n in book.names.items()}
        links = reading.links({b: r or [] for b, r in rows.items()}, by_name, week)
        facts = {b: reading.facts(rows[b], week, book.drawn[b], book.limit[b], book.info.get(b, {}).get("sector"), by_name) for b in ids}
        for i, b in enumerate(ids):                     # what the account settles by itself
            lines, v = reading.verdicts(rows[b], week, {"sector": book.info.get(b, {}).get("sector"), **(files[i] if isinstance(files[i], dict) else {})}, by_name)
            facts[b][0].extend(lines); facts[b][1].update(v)
        season = {b: f[1].get("season_need", 0) for b, f in facts.items()}
        drawn = self.store.recall(run, "desk", "drawn", {})
        drawn[str(week)] = dict(book.drawn); self.store.keep(run, "desk", "drawn", drawn, week)
        recs = {b: {"file": files[i], "statement": None if rows[b] is None else reading.ledger(rows[b], week, by_name), "links": links[b], "facts": facts[b][0],
                    "desk": {"limit": book.limit[b], "drawn": book.drawn[b], "drawn_by_week": {w: d.get(b) for w, d in drawn.items()}, **book.info.get(b, {})}} for i, b in enumerate(ids)}
        self.write(run, f"raw/week-{week:02d}.json", {"tick": tick, "desk": raw, "market": market, "pages": pages if week <= 1 else None, "records": recs})

        # 2. the two long pages, once a quarter
        guide = self.store.recall(run, "desk", "guide")
        if guide is None:
            try:
                guide, u = await parts.study_pages(self.chat, *pages, left(.4)); usage.append({"part": "page reader", **u})
                self.store.keep(run, "desk", "guide", guide, week)
                book.funds, book.cap = book.funds if book.funds is not None else guide["funds"], book.cap if book.cap is not None else guide["cap"]
            except Exception as e:
                log.warning("page reader: %s", e); guide = {}

        # 3. one analyst for each borrower; last week's note stands in for one that fails
        notes, stale = {}, []

        async def one(b, share):
            async with self.at_once:
                try:
                    n, u = await parts.analyse(self.chat, b, recs[b], guide, market, self.store.recall(run, b, "note"), self.store.recall(run, b, "visits"), left(share))
                    n["evidence"] = [e for e in rules.held(n["evidence"], self.store.recall(run, b, "visits")) if e != "statement" or b not in blind]
                    usage.append({"part": f"analyst {b}", **u}); notes[b] = n
                    self.store.keep(run, b, "note", n, week)
                except Exception as e:
                    log.warning("analyst %s: %s", b, e); stale.append(b)
                    if old := self.store.recall(run, b, "note"):
                        notes.setdefault(b, old)
        await asyncio.gather(*[one(b, .6) for b in ids if b not in book.gone])
        value = {b: rules.number((f or {}).get("valued_last_year")) for b, f in zip(ids, files) if isinstance(f, dict)}

        # 4. two visits, then the visited borrowers are judged again
        visits = {}
        for b in parts.choose_visits(notes, book, self.store.recall(run, "desk", "last_visit", {}), week, VISITS - self.store.count(f"{run}:visit:{week}:")):
            r = await self.do(run, f"visit:{week}:{b}", "credit_send_officer", borrower=b, question=notes[b]["visit_question"])
            visits[b] = {"question": notes[b]["visit_question"], "chance_before": notes[b]["chance"], **r}
            if "done" in r:
                self.store.keep(run, b, "visits", (self.store.recall(run, b, "visits") or [])[-3:] + [{"week": week, "seen": reading.clip(r["done"], 1200)}], week)
                self.store.keep(run, "desk", "last_visit", {**self.store.recall(run, "desk", "last_visit", {}), b: week}, week)
        await asyncio.gather(*[one(b, .5) for b, v in visits.items() if "done" in v])
        for b in visits:
            visits[b]["chance_after"] = notes[b]["chance"]
        book.groups += rules.groups_from_owners({b: n["owners"] for b, n in notes.items()})

        # what the account settles is not left to a model's opinion
        for b, n in notes.items():
            f = facts[b][1]
            n["analyst_chance"] = n.get("analyst_chance", n["chance"])
            if f.get("hopeless"):
                n.update(chance=max(88, n["chance"]), need=book.drawn[b])
            elif f.get("step") == "proven":
                n.update(chance=min(25, n["chance"]), need=max(n["need"] or 0, rules.number((files[ids.index(b)] or {}).get("asks_for")) or 0)); f["shown"] = max(f.get("shown", 0), n["need"])
            elif f.get("step"):
                n["chance"] = min(60, max(40, n["chance"]))      # open until the trial answers it
            elif book.drawn[b]:
                n["chance"] = min(35, n["chance"])              # its account shows nothing it can't come back from: so far those stopped only where the desk left them short

        # 5. the chair decides; without an answer nothing changes
        history, secured = self.store.recall(run, "desk", "history", []), self.store.recall(run, "desk", "secured", [])
        chance = lambda b: notes[b]["chance"]
        carry = {b for b in notes if rules.worth_carrying(chance(b), value.get(b), book.drawn[b], -facts[b][1].get("pace", 0) * 13)}
        for b, who in reading.buyers({b: r or [] for b, r in rows.items()}, by_name, week).items():
            # closed file 4: a buyer that stops leaves three weeks of deliveries unpaid
            shaky = sum(3 * x * (1 if b2 in book.gone else chance(b2) / 100) for b2, x in who.items() if b2 in notes and chance(b2) >= rules.NO_RAISE_FROM)
            if b in facts and facts[b][1]:
                facts[b][1]["hub"] = round(shaky)
        for b in facts:                                 # the most it has owed this quarter: what its trade takes at the top of its round
            past = drawn.get(str(week - 3)) or {}
            facts[b][1]["grew"] = round((book.drawn[b] - past[b]) / 3) if past.get(b) is not None else 0      # a week, over the last three
            facts[b][1]["peak"] = max([book.drawn[b]] + [d[b] for d in drawn.values() if d.get(b) is not None])
        season = {b: max(season[b], facts[b][1].get("soon", 0), book.drawn[b] + facts[b][1].get("hub", 0), 1.03 * season[b]) for b in facts}
        for b in facts:                                 # an oil buyer's room can come back in one step to where it was
            if facts[b][1].get("weekly_buyer"):
                season[b] = max(season[b], facts[b][1]["peak"] + 1.5 * facts[b][1]["lot"])
        drafted, set_aside = rules.reserve(book, notes, {b: f[1] for b, f in facts.items()}, value, carry)
        try:
            plan, u = await parts.allocate(self.chat, book, notes, guide, history[-3:], secured, left(), links, value, {b: f[1] for b, f in facts.items()}, drafted); usage.append({"part": "chair", **u})
        except Exception as e:
            log.warning("chair: %s", e); plan = {"limits": [], "security": [], "chances": {}, "week_note": f"no chair, the drafted plan stands: {e}"[:200]}
        settled = {b for b, f in facts.items() if f[1].get("hopeless") or f[1].get("step") == "proven"}
        plan["chances"] = {b: c for b, c in plan["chances"].items() if b not in settled}
        # A middling fear doesn't block a raise: of the outlooks from 36 to 69 on accounts that showed nothing wrong, 2 of 14 stopped. A strong one stands, in case a book holds a kind of failure not met so far
        plan["chances"] = {b: c if facts[b][1].get("step") or c >= STRONG else min(35, c) for b, c in plan["chances"].items() if b in facts}
        # a season no buyer has paid an advance for isn't the chair's to fund; the plan gives such an exporter what its ordinary weeks take
        plan["limits"] = [w for w in plan["limits"] if not (facts.get(w.get("borrower"), ([], {}))[1].get("no_advance") and (rules.number(w.get("limit")) or 0) > book.limit[w["borrower"]])]
        raised = {d["borrower"] for d in drafted if facts[d["borrower"]][1].get("step") in ("ask", "proven") and d["limit"] > book.limit[d["borrower"]]}
        # Nor the exit from one that can't recover: practice run 11, week 1, the chair rewrote that line without saying exit, and the cut was refused
        raised |= {d["borrower"] for d in drafted if facts[d["borrower"]][1].get("hopeless")}
        plan["limits"] = [w for w in plan["limits"] if w.get("borrower") not in raised]      # the trial and the steps after it follow the closed files, not the week's mood
        changed = [w.get("borrower") for w in plan["limits"]]
        plan["limits"], over = rules.merge(book, drafted, plan["limits"], {b: plan["chances"].get(b, n["chance"]) for b, n in notes.items()}, carry, set_aside)
        for w in plan["limits"]:
            w["evidence"] = rules.held(w.get("evidence"), self.store.recall(run, str(w.get("borrower")), "visits"))
        unread = [w for w in plan["limits"] if w.get("borrower") in blind]      # practice run 2, week 1: no statement could be read, and every limit was cut
        plan["limits"] = [w for w in plan["limits"] if w not in unread]
        chances = {b: round(min(97, max(3, plan["chances"].get(b, notes[b]["chance"])))) for b in notes}
        chances.update({b: 100 for b in book.gone})
        harsh = self.store.recall(run, "desk", "harsh", [])                      # the week of each harsh step so far

        # 6. checks and writes: cuts first, then a fresh reading, then raises
        floor = {b: max(set_aside.get(b, 0), book.drawn[b]) for b in notes}      # what the plan set aside for a sound borrower is not the chair's to take
        plan["limits"], kept = rules.keep_room(book, plan["limits"], chances, floor)
        moves, fixes = await self.apply(run, book, plan["limits"], chances, opened, floor, rules.HARSH_FREE - sum(week - w < 4 for w in harsh), season, carry)
        fixes += over + [{"borrower": w.get("borrower"), "asked": w.get("limit"), "given": None, "rule": "its statement could not be read, so its limit stays"} for w in unread]
        harsh += [week for m in moves if m["harsh"] and "done" in m["result"]]
        # closed files 1 and 5: security costs a borrower that could live a quarter of its sales, and brings back ten points more from one that can't. Two harsh steps in four weeks are
        # free: with one such borrower the early cut comes first and this waits until week 3, with more of them both steps go here at once. Practice run 13 registered two in week 5 that stopped in week 6, which counts for nothing, and the third never
        hopeless = {b: facts[b][1]["hopeless"] for b in notes if facts[b][1].get("hopeless")}
        over_for = {b: rules.number((book.info.get(b) or {}).get("weeks_over_limit")) for b in hopeless}
        plan["security"] = [{"borrower": b, "reason": f"It can't recover: {hopeless[b]}. Stock and vehicles registered two weeks before it stops bring back about ten points in a hundred more.", "by": "code"}
                            for b in rules.to_secure(hopeless, book.drawn, over_for, week, set(secured) | set(book.gone))]
        for s in plan["security"][:2]:
            b = s.get("borrower")
            if b in book.limit and b not in secured and b not in book.gone and b not in blind:
                if sum(week - w < 4 for w in harsh) >= rules.HARSH_FREE:
                    fixes.append({"borrower": b, "asked": "security", "given": None, "rule": "a third harsh step in four weeks costs the desk funds"}); continue
                r = await self.do(run, f"security:{b}", "credit_ask_security", borrower=b, reason=str(s.get("reason") or "")[:400])
                s["result"] = r
                if "done" in r:
                    secured.append(b); harsh.append(week); self.store.keep(run, "desk", "secured", secured, week)
        self.store.keep(run, "desk", "harsh", harsh, week)
        filed = await self.file_outlook(run, week, {b: self.outlook(c, facts.get(b, ([], {}))[1], b in book.gone) for b, c in chances.items()})
        line = {"week": week, "moves": [{k: m[k] for k in ("borrower", "from", "to")} for m in moves if "done" in m["result"]], "note": plan["week_note"]}
        self.store.keep(run, "desk", "history", (history + [line])[-13:], week)
        self.write(run, f"week-{week:02d}.json", {
            "week": week, "version": VERSION, "names": book.names, "funds": book.funds, "in_use_at_open": book.total(), "unallocated_at_open": round((book.funds or 0) - book.total()), "central_bank_limit": book.cap, "groups": sorted({tuple(sorted(g)) for g in book.groups}),
            "over_central_bank_limit": rules.over_cap(book), "desk_page": book.info, "links": links, "facts": {b: f[0] for b, f in facts.items()}, "unread_statements": blind, "harsh_steps_weeks": harsh, "limits_at_open": book.limit, "drawn_at_open": book.drawn, "notes": notes, "notes_from_last_week": stale, "visits": visits,
            "drafted_by_code": drafted, "worth_carrying": sorted(carry), "changed_by_chair": changed, "chair": plan, "corrected_by_checks": fixes, "moves": moves, "chances": chances, "outlook_filed": filed, "model_calls": usage, "seconds": round(time.time() - t0)})

    async def apply(self, run, book, wanted, chances, opened, needs, harsh_left=None, season=None, carry=()):
        moves, fixes, by = [], [], {w.get("borrower"): w for w in wanted}

        async def send(b, old, new, w):
            r = await self.do(run, f"limit:{book.week}:{b}:{new}", "credit_set_limit", borrower=b, limit=new, reason=str(w.get("reason") or "")[:400])
            moves.append({"borrower": b, "from": old, "to": new, "harsh": rules.is_harsh(opened.get(b, old), book.drawn[b], new),
                          **{k: w.get(k) for k in ("reason", "evidence", "cost_to_others", "reverse")}, "result": r})
        cuts = [w for w in wanted if (rules.number(w.get("limit")) or 0) < book.limit.get(w.get("borrower"), 0)]
        allowed, f = rules.check(book, cuts, chances, opened, harsh_left); fixes += f
        raising = any((rules.number(w.get("limit")) or 0) > book.limit.get(w.get("borrower"), 1e12) for w in wanted)
        trimmed = rules.trim(book, {**book.limit, **allowed}, chances, needs, raising)
        fixes += [{"borrower": b, "asked": allowed.get(b, book.limit[b]), "given": v, "rule": "over the funds or the central bank's limit: unused room taken back"} for b, v in trimmed.items()]
        for b, v in {**allowed, **trimmed}.items():
            await send(b, book.limit[b], v, by.get(b) or {"reason": "The desk is over its funds or the central bank's limit; this room was unused.", "evidence": ["desk"]})
        rest = [w for w in wanted if w not in cuts]
        if rest:
            _, now = await self.read_book(run)          # a cut may have been refused, or a borrower may have drawn
            if not now:
                return moves, fixes + [{"rule": "no fresh reading, so no raise"}]
            now.funds, now.cap, now.groups, now.week = now.funds or book.funds, now.cap or book.cap, now.groups + book.groups, book.week
            allowed, f = rules.check(now, rest, chances, opened, season=season, carry=carry); fixes += f
            for b, v in allowed.items():
                await send(b, now.limit[b], v, by[b])
        return moves, fixes

    @staticmethod
    def outlook(chance, facts, gone):
        """What is filed. In practice runs 3 to 12 all 39 outlooks on borrowers the account had settled against came true, and 15 of 168 on those whose account showed nothing."""
        if gone:
            return 100
        if facts.get("hopeless"):
            return 97
        return chance if facts.get("step") in ("ask", "wait") or chance >= STRONG else min(20, chance)

    async def file_outlook(self, run, week, chances):
        due = next((w for w in OUTLOOK_WEEKS if w == week), None)
        if due is None or not chances:
            return None
        w = self.world(run)
        schema = ((await w.list_tools()) or {}).get("credit_file_outlook")
        args = reading.outlook_args(schema, chances)
        if args is None:
            p = next((k for k in schema["properties"] if k in ("percent", "chance", "probability")), "percent")
            r = {b: await self.do(run, f"outlook:{due}:{b}", "credit_file_outlook", borrower=b, **{p: c}) for b, c in chances.items()}
        else:
            r = await self.do(run, f"outlook:{due}", "credit_file_outlook", **args)
        self.store.keep(run, "desk", f"outlook-{due}", chances, week)
        return {"chances": chances, "result": r}

    def review(self, run, raw):
        """The quarter is over: outlooks beside what happened."""
        filed = {w: self.store.recall(run, "desk", f"outlook-{w}") for w in OUTLOOK_WEEKS}
        ids = sorted({b for f in filed.values() if f for b in f})
        end = reading.stopped(raw, ids)
        brier = {w: round(sum((f[b] / 100 - end[b]) ** 2 for b in f) / len(f), 4) for w, f in filed.items() if f and None not in end.values()}
        self.write(run, "outcome.json", {"version": VERSION, "desk": raw, "stopped": end, "outlooks": filed, "brier": brier})
