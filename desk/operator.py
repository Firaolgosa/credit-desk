"""The front door (operator@1.0.0) and the week's work."""
import asyncio, json, logging, os, pathlib, time

from . import parts, reading, rules
from .llm import chat_json, services
from .relay import scrub
from .store import Store
from .world import World, WorldError

log = logging.getLogger("desk")
VERSION = "0.2.0"
OUTLOOK_WEEKS = (2, 6, 10)
VISITS = 2                  # a week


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
        if not run or not world.get("mcp_url") or not (world.get("operator_token") or world.get("token")):
            return {"accepted": False, "message": "run_id, world.mcp_url and world.operator_token are needed"}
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
        return World(w["mcp_url"], w.get("operator_token") or w.get("token"), str(self.root / "run-data" / "logs"), run)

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
            while (todo := self.store.waiting(run)) and not self.store.stopped(run):
                for t in todo[:-1]:                 # a newer week is open: the older one can't be decided any more
                    self.store.tick_state(run, t["event_id"], "superseded")
                t = todo[-1]
                try:
                    await self.week(run, json.loads(t["body"]))
                    self.store.tick_state(run, t["event_id"], "done")
                except Exception as e:
                    log.exception("week failed")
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
        got = await asyncio.gather(*[self.read(run, tool, borrower=b) for b in ids for tool in ("credit_read_file", "credit_read_statement")])
        recs = {b: {"file": got[2 * i], "statement": got[2 * i + 1], "signals": reading.signals(got[2 * i + 1])} for i, b in enumerate(ids)}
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
                    n["evidence"] = rules.held(n["evidence"], self.store.recall(run, b, "visits"))
                    usage.append({"part": f"analyst {b}", **u}); notes[b] = n
                    self.store.keep(run, b, "note", n, week)
                except Exception as e:
                    log.warning("analyst %s: %s", b, e); stale.append(b)
                    if old := self.store.recall(run, b, "note"):
                        notes.setdefault(b, old)
        await asyncio.gather(*[one(b, .6) for b in ids])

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

        # 5. the chair decides; without an answer nothing changes
        history, secured = self.store.recall(run, "desk", "history", []), self.store.recall(run, "desk", "secured", [])
        try:
            plan, u = await parts.allocate(self.chat, book, notes, guide, history[-3:], secured, left()); usage.append({"part": "chair", **u})
        except Exception as e:
            log.warning("chair: %s", e); plan = {"limits": [], "security": [], "chances": {}, "week_note": f"no decision: {e}"[:200]}
        for w in plan["limits"]:
            w["evidence"] = rules.held(w.get("evidence"), self.store.recall(run, str(w.get("borrower")), "visits"))
        chances = {b: round(min(97, max(3, plan["chances"].get(b, notes[b]["chance"])))) for b in notes}

        # 6. checks and writes: cuts first, then a fresh reading, then raises
        moves, fixes = await self.apply(run, book, plan["limits"], chances, opened, {b: n["need"] for b, n in notes.items()})
        for s in plan["security"][:2]:
            b = s.get("borrower")
            if b in book.limit and b not in secured:
                r = await self.do(run, f"security:{b}", "credit_ask_security", borrower=b, reason=str(s.get("reason") or "")[:400])
                s["result"] = r
                if "done" in r:
                    secured.append(b); self.store.keep(run, "desk", "secured", secured, week)
        filed = await self.file_outlook(run, week, chances)
        line = {"week": week, "moves": [{k: m[k] for k in ("borrower", "from", "to")} for m in moves if "done" in m["result"]], "note": plan["week_note"]}
        self.store.keep(run, "desk", "history", (history + [line])[-13:], week)
        self.write(run, f"week-{week:02d}.json", {
            "week": week, "version": VERSION, "names": book.names, "funds": book.funds, "in_use_at_open": book.total(), "central_bank_limit": book.cap, "groups": sorted({tuple(sorted(g)) for g in book.groups}),
            "over_central_bank_limit": rules.over_cap(book), "limits_at_open": book.limit, "drawn_at_open": book.drawn, "notes": notes, "notes_from_last_week": stale, "visits": visits,
            "chair": plan, "corrected_by_checks": fixes, "moves": moves, "chances": chances, "outlook_filed": filed, "model_calls": usage, "seconds": round(time.time() - t0)})

    async def apply(self, run, book, wanted, chances, opened, needs):
        moves, fixes, by = [], [], {w.get("borrower"): w for w in wanted}

        async def send(b, old, new, w):
            r = await self.do(run, f"limit:{book.week}:{b}:{new}", "credit_set_limit", borrower=b, limit=new, reason=str(w.get("reason") or "")[:400])
            moves.append({"borrower": b, "from": old, "to": new, "harsh": rules.is_harsh(opened.get(b, old), book.drawn[b], new),
                          **{k: w.get(k) for k in ("reason", "evidence", "cost_to_others", "reverse")}, "result": r})
        cuts = [w for w in wanted if (rules.number(w.get("limit")) or 0) < book.limit.get(w.get("borrower"), 0)]
        allowed, f = rules.check(book, cuts, chances, opened); fixes += f
        trimmed = rules.trim(book, {**book.limit, **allowed}, chances, needs)
        fixes += [{"borrower": b, "asked": allowed.get(b, book.limit[b]), "given": v, "rule": "over the funds or the central bank's limit: unused room taken back"} for b, v in trimmed.items()]
        for b, v in {**allowed, **trimmed}.items():
            await send(b, book.limit[b], v, by.get(b) or {"reason": "The desk is over its funds or the central bank's limit; this room was unused.", "evidence": ["desk"]})
        rest = [w for w in wanted if w not in cuts]
        if rest:
            _, now = await self.read_book(run)          # a cut may have been refused, or a borrower may have drawn
            if not now:
                return moves, fixes + [{"rule": "no fresh reading, so no raise"}]
            now.funds, now.cap, now.groups, now.week = now.funds or book.funds, now.cap or book.cap, now.groups + book.groups, book.week
            allowed, f = rules.check(now, rest, chances, opened); fixes += f
            for b, v in allowed.items():
                await send(b, now.limit[b], v, by[b])
        return moves, fixes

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
