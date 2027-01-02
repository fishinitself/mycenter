"""ASG-24 (#781): an assignment's life is one table of moves (assignments.MOVES), and only step() moves it.

The board's own operations are played in random orders on a small world (two sessions, live or gone, prompts that show
up or not, a clipboard that takes a text, refuses it or says nothing, sends that go or are lost), and after every
operation what must always hold is checked: each move in every history is in the table, a settled assignment never
moves again, the clipboard's store, the sessions' cards, queues and typings agree with the states."""
import ast, os, random, unittest

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.sessions import assignments as A, core

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "mycenter", "sessions", "assignments.py")
T0 = 1_800_000_000.0
TEXTS = ["Fix the build", "Review it", "/model", "Go on"]


def check(st, tc, where):
    """What always holds, after every operation."""
    lst = st.get("assignments", [])
    byid = {a["id"]: a for a in lst}
    for a in lst:
        h = a["history"]
        tc.assertEqual(a["state"], h[-1][0], f"{where}: state is its history's last")
        tc.assertIn(h[0][0], set(A.INITIAL.values()) | {A.SENT}, f"{where}: starts where a hand-over starts")
        for (s0, _), (s1, _) in zip(h, h[1:]):
            tc.assertIn(s1, {to for (fr, _), to in A.MOVES.items() if fr == s0}, f"{where}: {s0} -> {s1} is not in the table")
        settled = [k for k, (s, _) in enumerate(h) if s in A.SETTLED]
        tc.assertTrue(not settled or settled[0] == len(h) - 1, f"{where}: a settled one moved again: {h}")
    copying = set(st.get("copying") or {})
    tc.assertEqual(copying, {a["id"] for a in lst if a["state"] == A.COPYING and a["id"] in copying},
                   f"{where}: the clipboard's store holds copying ones only")
    tc.assertTrue(all(a["id"] in copying for a in lst if a["state"] == A.COPYING), f"{where}: a copying one lost its text")
    for sid, card in (st.get("stranded") or {}).items():
        tc.assertTrue(card, f"{where}: an empty card is dropped")
        asgs = [x.get("asg") for x in card if x.get("asg")]
        tc.assertEqual(len(asgs), len(set(asgs)), f"{where}: one entry on the card per assignment")
        for aid in asgs:
            tc.assertIn(byid[aid]["state"], (A.FAILED, A.UNSURE), f"{where}: a card holds a task that is {byid[aid]['state']}")
    for sid, q in (st.get("pending") or {}).items():
        for x in q:
            if x.get("asg") in byid:
                tc.assertEqual(byid[x["asg"]]["state"], A.QUEUED, f"{where}: a queued entry's assignment moved on")
    for t in (st.get("typing") or {}).values():
        if t.get("asg") in byid:
            tc.assertEqual(byid[t["asg"]]["state"], A.QUEUED, f"{where}: the one being typed moved on")


class World:
    """Two sessions and what they said: prompts (ts, key), busy or not, a mark of a turn; alive or closed."""

    def __init__(self, rnd):
        self.rnd, self.now, self.st = rnd, T0, {}
        self.said = {"s1": [], "s2": []}
        self.status = {"s1": "idle", "s2": "idle"}
        self.alive = {"s1": True, "s2": True}
        self.mark = {"s1": None, "s2": None}

    def entry(self, sid):
        p = self.said[sid]
        return {"id": sid, "prompts": [[ts, k] for ts, k in p], "last_prompt_ts": p[-1][0] if p else None,
                **({"turn_mark": {"mark": "✅", "since": self.mark[sid]}} if self.mark[sid] else {})}

    def live(self):
        return {sid: {"status": self.status[sid], "entry": self.entry(sid)} for sid in self.said if self.alive[sid]}

    def mine(self, states=None):
        return [a for a in self.st.get("assignments", []) if states is None or a["state"] in states]

    def op(self):
        r, st, now = self.rnd, self.st, self.now
        sid, text = r.choice(["s1", "s2"]), r.choice(TEXTS)
        kind = r.choice(["make", "make", "copied", "type", "clear", "strand", "advance", "advance", "say", "turn", "close",
                         "claim", "found", "send", "reconcile", "tick"])
        if kind == "make":
            path = r.choice(["tab", "app", "paste", "codex", "resume"])
            a = A.make(st, sid, r.choice(["claude", "codex"]), path, text, row="r" + str(r.randint(1, 3)), now=now,
                       prompt0=self.said[sid][-1][0] if self.said[sid] else None)
            if path in ("tab", "app") and not any(x.get("asg") == a["id"] for x in st.get("pending", {}).get(sid, [])):
                st.setdefault("pending", {}).setdefault(sid, []).append(A.entry(text, a["id"]))
            return f"make {path} {text!r} in {sid}"
        if kind == "copied":
            c = self.mine([A.COPYING])
            if c:
                a = r.choice(c)
                A.copied(st, a["id"], r.random() < 0.5, now)
            return "copied"
        if kind == "type":
            q = st.get("pending", {}).get(sid) or []
            if q:
                said = q[0]["text"]  # reserve takes it off this very list
                eid = A.reserve(st, sid, said, now)
                if eid and r.random() < 0.8:
                    ok = r.random() < 0.7
                    A.done_typing(st, sid, ok, now, eid)
                    if ok and not A.is_cmd(said) and r.random() < 0.6:
                        self.said[sid].append((now + 1, core.prompt_key(said)))
            return f"type in {sid}"
        if kind == "clear":
            A.settle(st, sid, A.take_queue(st, sid), "cleared", now)
            return f"clear {sid}"
        if kind == "strand":  # actions: its session went away before the queue was typed; the texts go on its card
            gone = A.take_queue(st, sid)
            moved = A.settle(st, sid, gone, "stranded", now)
            card = st.setdefault("stranded", {}).setdefault(sid, [])
            for a in moved:
                x = next(x for x in gone if x.get("asg") == a["id"])
                card.append({"id": "c" + a["id"], "text": x["text"], "at": now, "asg": a["id"]})
            if not card:
                st["stranded"].pop(sid)
            return f"strand {sid}"
        if kind == "advance":
            A.advance(st, self.live(), now, closed=lambda s: None if self.alive[s] else self.entry(s))
            return "advance"
        if kind == "say":  # the session's log gets a prompt: one of the texts (handed or the user's own)
            self.said[sid].append((now, core.prompt_key(text)))
            return f"say {text!r} in {sid}"
        if kind == "turn":
            self.status[sid] = r.choice(["busy", "idle", "waiting"])
            if r.random() < 0.3:
                self.mark[sid] = now
            return f"{sid} {self.status[sid]}"
        if kind == "close":
            self.alive[sid] = not self.alive[sid]
            return f"{sid} alive={self.alive[sid]}"
        if kind == "claim":
            need = [a for a in self.mine() if A.needs(st, a, now) and not a.get("claim")]
            if need:
                a = r.choice(need)
                tok = "t" + a["id"]
                if A.claim(st, a["id"], now, tok) is not None:
                    (A.release if r.random() < 0.5 else A.give_back)(st, a["id"], tok)
            return "claim"
        if kind == "found":
            u = self.mine([A.UNSURE])
            if u:
                a = r.choice(u)
                A.found(st, a["id"], self.entry(a["sid"]), now)
            return "found"
        if kind == "send":  # ASG-20: a send written down, then the board stops before it records it
            A.outbox(st, sid, text, r.choice(["codex", "resume"]), "codex", {"prompt0": None}, now=now)
            for t in st["outbox"].values():
                t["lease"] = None
                t["at"] = now - A.CLAIM_AGE - 1
            if r.random() < 0.5:
                self.said[sid].append((now + 1, core.prompt_key(text)))
            return f"send {text!r} to {sid}"
        if kind == "reconcile":
            A.reconcile(st, lambda s: self.entry(s), now + A.HOLD + 1)
            return "reconcile"
        self.now += r.choice([1, 5, A.QUIET + 1, A.HOLD + 1])
        return "tick"


class Moves(unittest.TestCase):
    def test_the_table(self):
        """ASG-24: every move goes from a state to a state, a settled one never moves, and step refuses what the table
        has not (the assignment as it was)."""
        states = {A.QUEUED, A.DELIVERED, A.SENT, A.COPYING, A.COPIED, A.CANCELLED, A.FAILED, A.WORKING, A.DONE, A.UNSURE}
        for (fr, ev), to in A.MOVES.items():
            self.assertIn(fr, states)
            self.assertIn(to, states)
            self.assertNotIn(fr, A.SETTLED, f"{fr} is settled and has a move on {ev}")
        self.assertTrue(set(A.INITIAL.values()) | {A.SENT} <= states)
        a = {"state": A.DONE, "history": [[A.DONE, 1]]}
        with self.assertRaises(ValueError):
            A.step(a, "arrived", 2)
        self.assertEqual(a, {"state": A.DONE, "history": [[A.DONE, 1]]})
        b = {"state": A.SENT, "history": [[A.SENT, 1]]}
        self.assertEqual(A.step(b, "arrived", 2), A.WORKING)
        self.assertEqual(b["history"], [[A.SENT, 1], [A.WORKING, 2]])

    def test_only_step_moves(self):
        """ASG-24: nothing but step() writes an assignment's state or history, in the board's whole code."""
        root = os.path.join(HERE, "..", "mycenter")
        bad = []
        for d, _, fs in os.walk(root):
            for f in fs:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(d, f)
                with open(path, encoding="utf-8") as fh:
                    tree = ast.parse(fh.read())
                allowed = set()
                if os.path.samefile(path, SRC):
                    step = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "step")
                    allowed = {id(n) for n in ast.walk(step)}
                for n in ast.walk(tree):
                    if id(n) in allowed:
                        continue
                    if isinstance(n, (ast.Assign, ast.AugAssign)):
                        for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                            if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) and t.slice.value == "state" \
                                    and isinstance(t.value, ast.Name) and t.value.id in ("a", "asg", "x", "same"):
                                bad.append(f"{f}:{n.lineno}")
                    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "append" \
                            and isinstance(n.func.value, ast.Subscript) and isinstance(n.func.value.slice, ast.Constant) \
                            and n.func.value.slice.value == "history":
                        bad.append(f"{f}:{n.lineno}")
        self.assertEqual(bad, [], "an assignment's state is written outside step()")

    def test_random_lives(self):
        """ASG-24: the board's operations in random orders keep what always holds (check), seed by seed."""
        seen = set()
        for seed in range(int(os.environ.get("MC_MOVES_SEEDS", "300"))):
            w, log = World(random.Random(seed)), []
            for n in range(80):
                log.append(w.op())
                try:
                    check(w.st, self, f"seed {seed}, op {n} ({log[-1]})")
                except AssertionError as e:
                    raise AssertionError(f"{e}\nops: {log[-12:]}") from None
            for a in w.st.get("assignments", []):
                seen |= {(s0, s1) for (s0, _), (s1, _) in zip(a["history"], a["history"][1:])}
        # the random lives reach every move of the table, or the check above proves little
        moves = {(fr, to) for (fr, _), to in A.MOVES.items()}
        self.assertEqual(moves - seen, set(), "moves the random lives never made")


class Closed(unittest.TestCase):
    def test_a_closed_session_keeps_its_mark(self):
        """ASG-25 (#818): a working task whose session closed takes the mark its own turn ended with, from the closed
        session's log; with no log, or a later turn's mark, it is not known."""
        log = {"prompts": [[T0 + 60, core.prompt_key("A")]], "turn_mark": {"mark": "👉", "since": T0 + 120}}
        for closed, want in ((lambda s: log, "👉"), (None, None), (lambda s: None, None),
                             (lambda s: dict(log, prompts=log["prompts"] + [[T0 + 100, core.prompt_key("B")]]), None)):
            st = {}
            a = A.make(st, "s1", "claude", "codex", "A", now=T0)
            A.advance(st, {"s1": {"status": "busy", "entry": {"prompts": log["prompts"]}}}, T0 + 70)
            self.assertEqual(a["state"], A.WORKING)
            A.advance(st, {}, T0 + 200, closed=closed)
            self.assertEqual((a["state"], a.get("mark")), (A.DONE, want))


class Page(unittest.TestCase):
    def test_the_page_gets_no_bookkeeping(self):
        """#818: what the page is sent of an assignment holds none of the board's bookkeeping: its text, the hash of
        it, a move's claim (the task moved and its neighbours) or the prompt before it; also while it moves."""
        st = {}
        a = A.make(st, "s1", "claude", "tab", "Secret task text", now=T0)
        a["claim"] = {"item": {"text": "Secret task text"}, "token": "t"}
        a["prompt0"] = "the prompt before"
        got = A.recent(st, T0 + 1)[0]
        self.assertFalse(set(A.INTERNAL) & set(got), got)
        self.assertNotIn("Secret task text", repr(got))
        self.assertEqual((got["id"], got["sid"], got["state"]), (a["id"], "s1", a["state"]))


class Turns(unittest.TestCase):
    def test_copying_after_a_long_stop(self):
        """ASG-23a (#791): a paste the page never answered about, with the board stopped for days, is unsure at the
        next look (on the session's card), not copying for ever."""
        st = {}
        a = A.make(st, "s1", "claude", "paste", "Fix it", now=T0)
        A.advance(st, {}, T0 + 3 * 86400)
        self.assertEqual(a["state"], A.UNSURE)
        self.assertNotIn("copying", st)
        self.assertEqual([x["asg"] for x in st["stranded"]["s1"]], [a["id"]])

    def test_a_later_turns_mark_is_not_its_own(self):
        """ASG-25 (#792): a task's mark is the one of its own turn, made before the session's next prompt: a later
        prompt's ✅ is not its; its turn ended there, its mark not known. Live and closed alike."""
        e = lambda *prompts, mark=None: {"prompts": [[ts, core.prompt_key(t)] for ts, t in prompts],
                                         **({"turn_mark": {"mark": "✅", "since": mark}} if mark else {})}
        for live in (True, False):
            st = {}
            a = A.make(st, "s1", "claude", "codex", "A", now=T0)
            log = e((T0 + 60, "A"), (T0 + 120, "B"), mark=T0 + 180)  # A taken, B sent, B's turn ended with ✅
            sess = {"s1": {"status": "idle", "entry": log}} if live else {}
            A.advance(st, sess, T0 + 240, closed=None if live else (lambda s: log))
            if live:  # arrived on the first look; the next sees B's prompt after it
                A.advance(st, sess, T0 + 241)
            self.assertEqual((a["state"], a.get("mark")), (A.DONE, None), "live" if live else "closed")
        # its own mark, before the next prompt, is its
        st = {}
        a = A.make(st, "s1", "claude", "codex", "A", now=T0)
        log = e((T0 + 60, "A"), (T0 + 200, "B"), mark=T0 + 150)
        A.advance(st, {}, T0 + 240, closed=lambda s: log)
        self.assertEqual((a["state"], a["mark"]), (A.DONE, "✅"))
        self.assertEqual(A.mark_of(log, T0 + 60), "✅")
        self.assertIsNone(A.mark_of(log, T0 + 200))


if __name__ == "__main__":
    unittest.main()
