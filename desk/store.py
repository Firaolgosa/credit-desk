"""What must survive a restart: sessions, ticks worked, writes made, and the desk's memory of this quarter."""
import json, sqlite3, threading, time

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(run TEXT PRIMARY KEY, body TEXT, stopped INT DEFAULT 0, stop_id TEXT);
CREATE TABLE IF NOT EXISTS ticks(run TEXT, event_id TEXT, body TEXT, state TEXT, at REAL, PRIMARY KEY(run, event_id));
CREATE TABLE IF NOT EXISTS writes(key TEXT PRIMARY KEY, run TEXT, tool TEXT, args TEXT, state TEXT, result TEXT, at REAL);
CREATE TABLE IF NOT EXISTS memory(run TEXT, subject TEXT, field TEXT, value TEXT, week INT, PRIMARY KEY(run, subject, field));
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.executescript("PRAGMA journal_mode=WAL;" + SCHEMA)

    def q(self, sql, *a):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, a).fetchall()]

    def _first(self, sql, *a):
        with self.lock:
            return self.db.execute(sql, a).rowcount == 1

    def open(self, run, body):
        return self._first("INSERT OR IGNORE INTO sessions(run, body) VALUES(?,?)", run, json.dumps(body))

    def stop(self, run, stop_id):
        self.q("UPDATE sessions SET stopped=1, stop_id=? WHERE run=?", stop_id, run)

    def stopped(self, run):
        r = self.q("SELECT stopped FROM sessions WHERE run=?", run)
        return bool(r and r[0]["stopped"])

    def tick(self, run, event_id, body):
        """True the first time this tick is seen."""
        return self._first("INSERT OR IGNORE INTO ticks VALUES(?,?,?,'new',?)", run, event_id, json.dumps(body), time.time())

    def tick_state(self, run, event_id, state):
        self.q("UPDATE ticks SET state=? WHERE run=? AND event_id=?", state, run, event_id)

    def waiting(self, run=None):
        return self.q("SELECT * FROM ticks WHERE state='new' AND (? IS NULL OR run=?) ORDER BY at, rowid", run, run)

    def claim(self, key, run, tool, args):
        """True if this write was not made before. A write is recorded before it is sent."""
        return self._first("INSERT OR IGNORE INTO writes VALUES(?,?,?,?,'sent',NULL,?)", key, run, tool, json.dumps(args), time.time())

    def count(self, prefix):
        return self.q("SELECT COUNT(*) n FROM writes WHERE substr(key, 1, ?)=?", len(prefix), prefix)[0]["n"]

    def settle(self, key, state, result):
        self.q("UPDATE writes SET state=?, result=? WHERE key=?", state, json.dumps(result, default=str)[:4000], key)

    def keep(self, run, subject, field, value, week):
        self.q("INSERT OR REPLACE INTO memory VALUES(?,?,?,?,?)", run, subject, field, json.dumps(value, ensure_ascii=False), week)

    def recall(self, run, subject, field, default=None):
        r = self.q("SELECT value FROM memory WHERE run=? AND subject=? AND field=?", run, subject, field)
        return json.loads(r[0]["value"]) if r else default
