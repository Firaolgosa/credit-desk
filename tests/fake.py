"""A made-up desk and a made-up model for the tests. Its figures prove nothing about judgement; they only exercise the code."""
import json, re


class FakeDesk:
    IDS = [f"B{i:02d}" for i in range(1, 11)]

    def __init__(self, funds=60000, cap=13000):
        self.limit, self.drawn = {b: 6000 for b in self.IDS}, {b: 5200 for b in self.IDS}
        self.limit["B10"] = self.drawn["B10"] = 1000
        self.funds, self.cap, self.week, self.phase, self.calls, self.polls = funds, cap, 1, "open", [], 0

    async def list_tools(self):
        return {"credit_file_outlook": {"properties": {"outlook": {"type": "object", "additionalProperties": {"type": "number"}}}}}

    async def call(self, tool, attempts=1, **a):
        self.calls.append((tool, a))
        if tool == "credit_read_desk":
            self.polls += 1
            if self.polls == 1:
                return {"status": "preparing"}
            out = {"week": self.week, "phase": self.phase, "funds": self.funds, "central_bank_limit": self.cap,
                   "borrowers": [{"borrower": b, "name": b, "limit": self.limit[b], "drawn": self.drawn[b]} for b in self.IDS]}
            if self.phase == "valued":
                out["borrowers"][1]["stopped_trading"] = True
            return out
        if tool == "credit_read_file":
            return f"{a['borrower']} Trading. Owner: " + ("Abebe Kebede" if a["borrower"] in ("B03", "B04") else f"Owner {a['borrower']}")
        if tool == "credit_read_statement":
            if not 0 <= a["to_week"] - a["from_week"] <= 7 or a["from_week"] < 1 <= a["to_week"]:
                raise AssertionError("the desk refuses more than eight weeks, or a mix of old and new ones")
            return {"rows": [f"{w}|{d}|{who}|{x}" for w in range(a["from_week"], min(a["to_week"], self.week - 1) + 1) for d, who, x in (("in", "Cash sales", 100), ("out", "Wages and rent", 90))]}
        if tool == "credit_set_limit":
            self.limit[a["borrower"]] = a["limit"]
        return {"ok": True, "text": "seen"}

    def made(self, tool):
        return [a for t, a in self.calls if t == tool]


def model(limits=(), chance=10, broken=()):
    seen = []

    async def chat(system, user, budget_s=60):
        role = re.match(r"ROLE: (page reader|analyst|credit analyst|chair)", system).group(1)
        seen.append((role, system, user))
        if any(x in user.split("\n")[0] for x in broken) or role in broken:
            raise RuntimeError("no answer")
        if role == "page reader":
            return {"rules": ["r"], "signs": []}, {"model": "fake"}
        if role == "chair":
            return {"limits": list(limits), "security": [{"borrower": "B01", "reason": "stock is large"}], "chances": {"B02": 70}, "week_note": "n"}, {"model": "fake"}
        b = user.split()[1]
        return {"chance": chance, "kind": "sound", "need": 6000, "why": "w", "evidence": ["file", "statement"], "visit_question": "is the stock there?",
                "owners": ["Abebe Kebede"] if b in ("B03", "B04") else ["Someone Invented"]}, {"model": "fake"}
    chat.seen = seen
    return chat
