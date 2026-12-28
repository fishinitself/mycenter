"""TURN-1..TURN-10 (#395, #399): the corpus of Your turn, every stage of it, checked by outcome.

Each step of tests/turn_cases.json goes through what the board runs:
- the agent's own reader: Claude's transcript records through core.Entry.feed; Codex's rollout and its daemon's
  status through the real Codex adapter (the daemon is a stand-in, G46);
- the server: classify, and Later (M-9) as views.state applies it: expect.server;
- the Radar: the real radar.top over the step's pull requests (their events, Seen, Later) with REC-7's work_of:
  each pull request's place, expect.radar.today;
- the page: its own sessionTurn and the words its Your turn row shows (tests/turn_page.js runs static/js): expect.today.

Today must be exactly expect.today. Where it is not expect.target (field by field), where a recap changes the
decision or the Radar (TURN-8: five recap variants beside the step's own), or where an object that waits for my
action is neither the session's action nor on the Radar's top in some variant (TURN-9), the id must be in
known_gaps (G49); a listed gap that passes fails too, so phase 4 of #395 ends when the list is empty. The targets are
checked on their own as well: complete, reachable, the revision of the object as it is, and equal where the corpus
says the facts are the same (groups).

The turn's mark (#401): TURN-11 (the four marks), TURN-12 (only where the instruction reached: the `instructed`
event), TURN-14 (the final answer of the turn, never an earlier one), TURN-15 (the Stop hook's repair, the `stop_hook`
event; a queued message is no repair), TURN-16 (exact output asks nothing), TURN-17 (the words keep identifiers).
Today no mark is read: its cases' misses are gaps of G49 like the others.
"""
import calendar, copy, json, os, re, shutil, subprocess, tempfile, time, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter import agents
from mycenter.board import radar, recaps, views
from mycenter.services import connections
from mycenter.sessions import codexlog, core, marks
from mycenter.settings import config

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ("lane", "primary", "action", "snoozed", "since", "words", "text")
DECISION = ("lane", "primary", "action", "since")  # TURN-8: what no recap may change
PRIMARY = {"question": "question", "asks": "question", "permission": "permission", "status": "question",
           "pr_waits": "pr", "q_waits": "list", "mail_waits": "mail"}
VARIANTS = ("none", "user", "other", "nothing", "stale")


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"


def rel(x):
    return int(x) if float(x).is_integer() else x


def load():
    with open(os.path.join(HERE, "turn_cases.json"), encoding="utf-8") as f:
        corpus = json.load(f)
    return corpus, list(steps(corpus))


def steps(corpus):
    """Every step with the state it has: the one before it, changed by what it names (add_events appends)."""
    for case in corpus["cases"]:
        state = {"agent": case["agent"], "events": [], "registry": None, "daemon": None, "status_since": None,
                 "objects": {}, "user": {}, "recap": None}
        for n, step in enumerate(case["steps"], 1):
            state = copy.deepcopy(state)
            for k, v in step.items():
                if k == "add_events":
                    state["events"] += v
                elif k != "expect":
                    state[k] = v
            yield (case["id"] if len(case["steps"]) == 1 else f"{case['id']}/{n}"), state, step["expect"]


def last_words(events):
    """The session's last words: its last answer, but not a repair the Stop hook asked for (TURN-15: it marks the
    answer before it, which stays the last words, with their time)."""
    out, repair = None, False
    for ev in events:
        if "stop_hook" in ev:
            repair = ev["stop_hook"].startswith(marks.REPAIR_PREFIX) and out is not None
        elif "say" in ev or (ev.get("end") and ev.get("text")):
            said = ev.get("say") or ev.get("text")
            if not repair and not (out and "end" in ev and said == out[0]):  # a completion repeating it keeps its time (#459)
                out = (said, ev["t"])
            repair = False
        elif any(k in ev for k in ("user", "tool", "call", "interrupt")):
            repair = False
    return out


def variant(name, st):
    """TURN-8: the step's facts with another recap: none; one made just now that waits for me, for others, for nothing;
    one from before the session's last words."""
    lw = last_words(st["events"])
    last = lw[1] if lw else -1000
    return {"none": None, "user": {"waits": "user", "next": "Which one?", "at": -1, "cutoff": last},
            "other": {"waits": "other", "on": "person", "who": "a reviewer", "at": -1, "cutoff": last},
            "nothing": {"waits": "none", "at": -1, "cutoff": last},
            "stale": {"waits": "user", "next": "Which one?", "at": last - 60, "cutoff": last - 60}}[name]


def prs_of(st):
    """The step's pull requests with their defaults: one comment of someone else's at their last change, one thread."""
    out = []
    for p in (st["objects"] or {}).get("prs", []):
        out.append({"id": int(p["key"].rsplit("#", 1)[1]), "events": [{"code": "ev_comments", "t": p["updated"]}],
                    "reasons": [{"code": "threads", "n": 1}], **p})
    return out


def eligible(st, p):
    """TURN-9: an object that waits for my action: it needs me, not Seen at this revision (M-9), not put off by its own
    Later (RAD-7). "Others review" (RAD-2) and a category that is off (RAD-13) are not mine either (the corpus has none)."""
    u = st["user"] or {}
    later = (u.get("later") or {}).get(p["key"])  # put off at a revision: a new one ends it (TURN-5)
    put_off = bool(later) and later["revision"] == p["updated"] and later["until"] > 0
    m = expected_mark(st["events"])  # TURN-18 (#455): held by its session's ⏳ ✅ 💡 after its last news: in "In work"
    held = bool(m) and m["mark"] in ("⏳", "👥", "✅", "💡") and m["since"] >= p["updated"]
    return bool(p["needs_me"]) and f"{p['key']}@{rel(p['updated'])}" not in (u.get("seen") or []) and not put_off and not held


def expected_mark(events):
    """TURN-12, TURN-14, TURN-15 read from a case's events: the current turn's final answer (or its repair) and its
    mark, as {mark, words, since, repaired}, or None with no answer of this turn. A prompt, a tool call, an interruption
    or a message the board queued ends the candidate; nothing earlier is looked at; a mark counts only after the
    instruction; a repair keeps the time of the answer it marks."""
    on, cand, asked, orig = False, None, False, None
    for ev in events:
        if "instructed" in ev:
            on = on or marks.TOKEN_ANY in ev["instructed"]
        elif "say" in ev or (ev.get("end") and ev.get("text")):
            orig = orig if asked else None
            asked, cand = False, (ev.get("say") or ev.get("text"), ev["t"])
        elif "stop_hook" in ev:
            if ev["stop_hook"].startswith(marks.REPAIR_PREFIX) and cand and not asked and orig is None:
                asked, orig, cand = True, cand, None
            else:
                asked, orig, cand = False, None, None
        elif any(k in ev for k in ("user", "tool", "call", "interrupt", "start")) or ev.get("end") and ev.get("aborted"):
            asked, orig, cand = False, None, None
    if asked:
        cand, orig = orig, None
    if cand is None:
        return None
    p = marks.parse(cand[0]) if on else None
    if orig and not p:
        cand = orig
    return {"mark": p and p[0], "words": p and p[1], "since": (orig or cand)[1], "repaired": orig is not None}


CLAUDE = {
    "user": lambda ev: {"type": "user", "message": {"role": "user", "content": ev["user"]}},
    "interrupt": lambda ev: {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}},
    "say": lambda ev: {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": ev["say"]}]}},
    "tool": lambda ev: {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": ev["id"], "name": ev["tool"], "input": ev.get("input") or {}}]}},
    "result": lambda ev: {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": ev["result"], "content": ev.get("text", "")}]}},
    # TURN-12: the instruction reached the session (the plugin's SessionStart context with the protocol's token)
    "instructed": lambda ev: {"type": "attachment", "attachment": {"type": "hook_additional_context", "hookName": "SessionStart:startup",
                                                                   "hookEvent": "SessionStart", "content": [ev["instructed"]]}},
    # TURN-15: the Stop hook blocked the stop (a repair's request, or a message the board queued)
    "stop_hook": lambda ev: {"type": "attachment", "attachment": {"type": "hook_blocking_error", "hookName": "Stop", "hookEvent": "Stop",
                                                                  "blockingError": {"blockingError": ev["stop_hook"], "command": "python3 hooks/stop.py"}}},
}
CODEX = {
    "user": lambda ev: {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": ev["user"]}]}},
    "say": lambda ev: {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": ev["say"]}]}},
    "start": lambda ev: {"type": "event_msg", "payload": {"type": "task_started"}},
    "end": lambda ev: {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": ev.get("text")}},
    "call": lambda ev: {"type": "response_item", "payload": {"type": "function_call", "name": ev["call"], "call_id": ev["id"], "arguments": "{}"}},
    "output": lambda ev: {"type": "response_item", "payload": {"type": "function_call_output", "call_id": ev["output"], "output": "ok"}},
}


def records(kinds, events, now):
    for ev in events:
        k = next((k for k in ("raw", *kinds) if k in ev), None)
        if k is None:
            raise AssertionError("an event this agent does not have: %r" % ev)
        yield {**(ev["raw"] if k == "raw" else kinds[k](ev)), "timestamp": iso(now + ev["t"])}


class Turn(unittest.TestCase):
    def setUp(self):
        self.now = float(int(time.time()))
        self.dir = tempfile.mkdtemp(dir=TMP)

    def session(self, sid, st):
        """The live session as the board's state has it: its entry through the agent's reader, its runtime state."""
        if st["agent"] == "claude":
            e = core.Entry(id=sid, path=os.path.join(self.dir, "x.jsonl"))
            rx = core.key_re()
            for rec in records(CLAUDE, st["events"], self.now):
                e.feed(rec, rx)
            reg = st["registry"] or {}
            self.marks = e.marks  # the shadow stays in the index, not in what the board passes on (#403)
            return {"agent": "claude", "entry": e.to_dict(), "status": reg.get("status"), "waiting_for": reg.get("waiting_for")}
        path = os.path.join(self.dir, "rollout-" + re.sub(r"\W", "-", sid) + ".jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for rec in records(CODEX, st["events"], self.now):
                f.write(json.dumps(rec) + "\n")
        thread = {"id": sid, "path": path, "cwd": "/w/app", "originator": "Codex Desktop", "status": st["daemon"] or {"type": "notLoaded"},
                  "updatedAt": self.now + st["status_since"], "createdAt": self.now - 3600, "name": "Thread", "gitInfo": {"branch": "main"}}
        c = copy.deepcopy(config.DEFAULTS)
        c["codex"] = {"on": True, "live_hours": 8}
        agents.codex._cache = (0.0, [], [], False)
        codexlog.LOG.entries.pop(sid, None)
        codexlog.LOG.state.pop(sid, None)
        with mock.patch.object(config, "get", return_value=c), mock.patch.object(connections.codex, "exe", return_value="/bin/codex"), \
                mock.patch.object(connections.codex, "threads", return_value=[thread]), mock.patch.object(codexlog, "cli_ttys", return_value=[]):
            got = agents.codex.live_sessions(None)
        self.assertEqual(len(got), 1, sid)
        self.marks = codexlog.LOG.entries[sid].marks
        return got[0]

    def snooze(self, st):
        sz = (st["user"] or {}).get("snooze")
        return sz and {"until": self.now + sz["until"], "set_iso": iso(self.now + sz["set"])}

    def radar_of(self, sid, st, rc, tm=None):
        """Each pull request's place on the real Radar (RAD-7, REC-7) with this recap: top, work, seen, later, others, off."""
        now, prs = self.now, prs_of(st)
        view = {"enabled": True, "mine": [{**p, "card_of": sid, "updated": now + p["updated"],
                                           "events": [{"code": x["code"], "ts": now + x["t"], "mine": bool(x.get("mine"))} for x in p["events"]]}
                                          for p in prs], "reviews": []}
        u = st["user"] or {}
        dismissed = {"pr:" + s.rsplit("@", 1)[0]: {"sig": radar.js_str(now + float(s.rsplit("@", 1)[1]))} for s in u.get("seen") or []}
        later = {"pr:" + k: {"sig": radar.js_str(now + v["revision"]), "until": now + v["until"]}  # the revision put off, as saved
                 for k, v in (u.get("later") or {}).items()}
        sz = self.snooze(st)
        cache = {sid: {**rc, "at": now + rc["at"]}} if rc else {}
        with mock.patch.dict(recaps._cache, cache, clear=True), mock.patch.dict(recaps._live_sig, {sid: "sig"}, clear=True), \
                mock.patch.dict(recaps._marks, {sid: tm}, clear=True):  # TURN-18 (#455): its mark, as note() keeps it
            r = radar.top(view, {}, {}, {}, dismissed, now, {}, radar.DAYS, {}, later, radar.work_of(recaps, {sid: sz} if sz else {}, now))
        out = {p["key"]: "off" for p in prs}
        for place in ("top", "work", "seen", "later", "others"):
            for e in r[place]:
                if e["ref"].startswith("pr:"):
                    out[e["ref"][3:]] = place
        return out

    def page_input(self, s0, st, rc):
        seen = set((st["user"] or {}).get("seen") or [])  # the page's own filter (ownersIndex): what is seen is not passed
        later = (st["user"] or {}).get("later") or {}  # #457: and one put off by its own Later, as the Radar lists it
        off = lambda p: p["key"] in later and later[p["key"]]["revision"] == p["updated"] and later[p["key"]]["until"] > 0
        prs = [{**p, "updated": self.now + p["updated"]} for p in prs_of(st) if f"{p['key']}@{rel(p['updated'])}" not in seen and not off(p)]
        return {"s0": s0, "prs": prs, "recap": {**rc, "at": self.now + rc["at"], **({"cutoff": iso(self.now + rc["cutoff"])} if rc.get("cutoff") is not None else {})} if rc else None}

    def decision(self, out, rc):
        """The page's answer as the corpus writes it: primary reason, action as kind:ref@revision, since, words' source."""
        mine = out["lane"] == "me"
        primary = PRIMARY.get(out["code"]) if mine or out["snoozed"] else None
        action = None
        if out["sig"]:
            kind, rest = out["sig"].split(":", 1)
            ref, at = rest.rsplit(":", 1)
            action = f"{kind}:{ref}@{rel(round(float(at) - self.now, 3))}"
        words = None
        if mine and primary in ("question", "permission"):
            words = "mark" if out.get("mark") else "permission" if out.get("perm") else "recap" if rc and rc.get("next") and out["text"] == rc["next"] else "message"
        return {"lane": out["lane"], "primary": primary, "action": action, "snoozed": out["snoozed"],
                "since": rel(out["since"] - self.now) if mine else None, "words": words, "text": out["text"]}

    def run_corpus(self, node, all_steps):
        """Every step through the reader, the server, the Radar and the page, with its own recap and the variants:
        {step: (state, expect, {variant: (page decision, Radar places)})}."""
        runs = []
        for sid, st, exp in all_steps:
            s = self.session(sid, st)
            e = s["entry"]
            lw = last_words(st["events"])  # what the page reads is what the events said last
            self.assertEqual((e.get("last_text"), e.get("last_text_ts")), (lw[0], iso(self.now + lw[1])) if lw else (None, None), sid)
            lane, label = core.classify(s)
            sz = self.snooze(st)
            if lane == "me" and views.live_snooze(sz, e, self.now):  # M-9 as views.state applies it
                lane, label = "done", {**label, "snoozed": True}
            self.assertEqual({"lane": lane, "code": label["code"], **({"snoozed": True} if label.get("snoozed") else {})}, exp["server"], sid)
            s0 = {"lane": lane, "label": label, "status_since": self.now + st["status_since"],
                  "entry": {"id": sid, "last_text": e.get("last_text"), "last_text_ts": e.get("last_text_ts"), "turn_mark": e.get("turn_mark")},
                  "snooze": views.live_snooze(sz, e, self.now)}  # M-9: the page gets the session's snooze, as views.state gives it
            for v in ("as-is",) + VARIANTS:
                rc = st["recap"] if v == "as-is" else variant(v, st)
                runs.append((sid, st, exp, v, s0, rc, self.radar_of(sid, st, rc, e.get("turn_mark"))))
        if node is None:  # the server and the Radar alone
            pages = [None] * len(runs)
        else:
            res = subprocess.run([node, os.path.join(HERE, "turn_page.js")], input=json.dumps([self.page_input(r[4], r[1], r[5]) for r in runs]),
                                 capture_output=True, text=True, encoding="utf-8", check=True)
            pages = json.loads(res.stdout)
        by: dict = {}
        for (sid, st, exp, v, s0, rc, rad), out in zip(runs, pages):
            by.setdefault(sid, (st, exp, {}))[2][v] = (out and self.decision(out, rc), rad)
        return by

    def test_the_corpus(self):
        """TURN-1..TURN-9 checked on every step and every recap variant; TURN-10: the gaps listed, strictly both ways."""
        node = shutil.which("node")
        if not node:
            self.skipTest("no node: the page stage needs it (test_server_and_radar runs without)")
        corpus, all_steps = load()
        by = self.run_corpus(node, all_steps)
        found, why = set(), {}
        for sid, (st, exp, vs) in by.items():
            with self.subTest(step=sid):
                today, rad = vs["as-is"]
                self.assertEqual(today, exp["today"], "the page today")
                self.assertEqual(rad, (exp.get("radar") or {}).get("today", {}), "the Radar today")
                tgt, trad = exp["target"], (exp.get("radar") or {}).get("target", {})
                for f in FIELDS:
                    if f == "text" and tgt["text"] is not None and today["text"] is not None and tgt["text"] in today["text"]:
                        continue  # the target's text is what the words must hold
                    if today[f] != tgt[f]:
                        found.add(f"page:{sid}:{f}")
                for k in set(rad) | set(trad):
                    if rad.get(k) != trad.get(k):
                        found.add(f"radar:{sid}:{k}")
                for f in DECISION:  # TURN-8
                    if len({json.dumps(d[f]) for d, _ in vs.values()}) > 1:
                        found.add(f"indep:{sid}:{f}")
                        why[f"indep:{sid}:{f}"] = {v: d[f] for v, (d, _) in vs.items()}
                for p in prs_of(st):
                    if len({r[p["key"]] for _, r in vs.values()}) > 1:  # TURN-8: an object's place, waiting for me or not
                        found.add(f"indep:{sid}:radar:{p['key']}")
                        why[f"indep:{sid}:radar:{p['key']}"] = {v: r[p["key"]] for v, (_, r) in vs.items()}
                    if not eligible(st, p):  # TURN-9, in every variant, both surfaces of the same facts
                        continue
                    act = f"pr:{p['key']}@{rel(p['updated'])}"  # the action for this revision, not an older one
                    lost = [v for v, (d, r) in vs.items() if not (d["lane"] == "me" and d["action"] == act) and r[p["key"]] != "top"]
                    if lost:
                        found.add(f"reach:{sid}:{p['key']}")
                        why[f"reach:{sid}:{p['key']}"] = lost
        gaps = set(corpus["known_gaps"])
        fresh, gone = sorted(found - gaps), sorted(gaps - found)
        self.assertEqual(fresh, [], "G49: new gaps between today and the target (fix them, or list them): " + json.dumps({g: why.get(g) for g in fresh}))
        self.assertEqual(gone, [], "G49: listed gaps that pass now: take them off known_gaps")

    def shadow(self, sid, st):
        """The reader's shadow of the turn's mark, relative times."""
        s = self.session(sid, st)
        self.assertNotIn("marks", s["entry"], "the shadow is not passed on")
        r = marks.result(self.marks)
        return r and {"mark": r["mark"], "words": r["words"], "since": rel(round(calendar.timegm(time.strptime(r["since"][:19], "%Y-%m-%dT%H:%M:%S")) - self.now, 3)) if r["since"] else None, "repaired": r["repaired"]}

    def test_the_shadow(self):
        """TURN-12, TURN-14, TURN-15 (#403): on every step the reader keeps the turn's mark as the case's events say,
        with nothing deciding by it; read in two pieces, through the index's save and load, a Claude transcript gives
        what one pass gives (TURN-14)."""
        _, all_steps = load()
        for sid, st, _ in all_steps:
            with self.subTest(step=sid):
                self.assertEqual(self.shadow(sid, st), expected_mark(st["events"]))
                if st["agent"] != "claude":
                    continue
                recs = list(records(CLAUDE, st["events"], self.now))
                for cut in range(len(recs) + 1):
                    one = core.Entry(id=sid, path="x.jsonl")
                    for r in recs[:cut]:
                        one.feed(r, core.key_re())
                    two = core.Entry(**json.loads(json.dumps(one.to_index())))
                    for r in recs[cut:]:
                        two.feed(r, core.key_re())
                    whole = core.Entry(id=sid, path="x.jsonl")
                    for r in recs:
                        whole.feed(r, core.key_re())
                    self.assertEqual(two.marks, whole.marks, f"cut at {cut}")

    def test_server_and_radar(self):
        """The server's and the Radar's stages with no node: expect.server (asserted while the corpus runs) and each pull
        request's place on the real Radar today."""
        _, all_steps = load()
        for sid, (st, exp, vs) in self.run_corpus(None, all_steps).items():
            self.assertEqual(vs["as-is"][1], (exp.get("radar") or {}).get("today", {}), sid)

    def test_the_targets(self):
        """The targets on their own: complete (TURN-1), the object's revision as it is (TURN-3), Later after all reasons
        (TURN-5), reachable (TURN-9), and the same where the facts are the same (TURN-8: groups)."""
        corpus, all_steps = load()
        target = {sid: exp for sid, _, exp in all_steps}
        for sid, st, exp in all_steps:
            with self.subTest(step=sid):
                t, trad = exp["target"], (exp.get("radar") or {}).get("target", {})
                self.assertEqual(sorted(t), sorted(FIELDS))
                self.assertEqual(sorted(exp["today"]), sorted(FIELDS))
                if t["lane"] == "me":
                    self.assertTrue(t["primary"] and t["since"] is not None and t["text"], "a turn of mine says why, since when, in words")
                    self.assertFalse(t["snoozed"])
                elif t["snoozed"]:
                    self.assertEqual((t["lane"], t["since"], t["text"]), ("done", None, None))
                    self.assertTrue(t["primary"], "a snoozed decision keeps its reasons")
                else:
                    self.assertEqual([t[f] for f in ("primary", "action", "since", "words", "text")], [None] * 5)
                if t["lane"] == "me" and t["primary"] in ("question", "permission"):
                    self.assertTrue(t["words"], "the source of the row's words")
                if t["words"] == "mark":  # TURN-11, TURN-17: the words are the 👉 paragraph of this turn's answer, instructed before it
                    m = expected_mark(st["events"])
                    self.assertTrue(m and m["mark"] == "👉", "a mark counts only in this turn's final answer (or its repair), after the instruction")
                    self.assertIn(t["text"], m["words"], "the words are the marked paragraph's")
                    self.assertEqual(t["since"], m["since"], "since the answer it marks")
                prs = {p["key"]: p for p in prs_of(st)}
                if t["primary"] == "pr" and t["text"] is not None:
                    self.assertIn("#" + t["action"].rsplit("#", 1)[1].split("@")[0], t["text"], "the row names the object")
                if t["action"]:
                    key, at = t["action"][3:].rsplit("@", 1)
                    self.assertTrue(eligible(st, prs[key]), "the action is one that waits for me")
                    self.assertEqual(float(at), prs[key]["updated"], "the action names the object's revision as it is")
                for k, p in prs.items():
                    if eligible(st, p):
                        self.assertTrue((t["lane"] == "me" and t["action"] == f"pr:{k}@{rel(p['updated'])}") or trad.get(k) == "top",
                                        f"{k} waits for me and is nowhere")
                        if t["snoozed"] or t["primary"] != "pr":
                            self.assertEqual(trad.get(k), "top", f"{k} is not the session's action: the Radar's top has it")
        for g in corpus["groups"]:
            ts = [target[s]["target"] for s in g["steps"]]
            for f in g["fields"]:
                self.assertEqual(len({json.dumps(x[f]) for x in ts}), 1, f"{g['steps']}: {f} differs with the same facts")

    def test_steps_are_unique_and_made_up(self):
        """TURN-10: ids are unique; the corpus holds no real ticket key (only the spec's rule ids)."""
        _, all_steps = load()
        ids = [s[0] for s in all_steps]
        self.assertEqual(len(ids), len(set(ids)))
        with open(os.path.join(HERE, "turn_cases.json"), encoding="utf-8") as f:
            text = f.read()
        with open(os.path.join(HERE, "..", "docs", "rules.md"), encoding="utf-8") as f:
            spec = set(re.findall(r"^(?:### )?([A-Z]+-\d+[a-z]?)\.", f.read(), re.M))
        self.assertEqual([k for k in re.findall(r"\b[A-Z]{2,}-\d{2,}\b", text) if k not in spec], [])


if __name__ == "__main__":
    unittest.main()
