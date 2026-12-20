"""TURN-10 (#395, #399): the corpus of Your turn, its server and Radar stages.

Each step of tests/turn_cases.json goes through the agent's own reader: Claude's transcript records through
core.Entry.feed, Codex's rollout and its daemon's status (a stand-in, G46) through the real Codex adapter. Then
classify and Later (M-9) as views.state applies them give expect.server, and the Radar's REC-7 decision gives
expect.radar.today for each pull request that waits for me. The page stage (sessionTurn, TURN-1..TURN-9) runs in
tests/check_page.js from the expect.server this test checked. Where today is not the target (expect.radar.target),
the step's id must be in known_gaps (G49), and a listed gap that passes fails: phase 4 ends when the list is empty.
"""
import copy, json, os, tempfile, time, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter import agents
from mycenter.board import radar, recaps, views
from mycenter.services import connections
from mycenter.sessions import codexlog, core
from mycenter.settings import config

HERE = os.path.dirname(os.path.abspath(__file__))


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % int((t % 1) * 1000)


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
            sid = case["id"] if len(case["steps"]) == 1 else f"{case['id']}/{n}"
            yield sid, case["id"], state, step["expect"]


def last_text(events):
    """The agent's last words the events hold, as the page reads them from the entry (both languages agree on it)."""
    out = None
    for ev in events:
        if "say" in ev or (ev.get("end") and ev.get("text")):
            out = (ev.get("say") or ev.get("text"), ev["t"])
    return out


def claude_records(events, now):
    for ev in events:
        ts = iso(now + ev["t"])
        if "raw" in ev:
            yield {**ev["raw"], "timestamp": ts}
        elif "user" in ev:
            yield {"type": "user", "timestamp": ts, "message": {"role": "user", "content": ev["user"]}}
        elif "interrupt" in ev:
            yield {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}}
        elif "say" in ev:
            yield {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [{"type": "text", "text": ev["say"]}]}}
        elif "tool" in ev:
            yield {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": ev["id"], "name": ev["tool"], "input": ev.get("input") or {}}]}}
        elif "result" in ev:
            yield {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": ev["result"], "content": ev.get("text", "")}]}}
        else:
            raise AssertionError("an event Claude does not have: %r" % ev)


def codex_records(events, now):
    for ev in events:
        ts = iso(now + ev["t"])
        if "raw" in ev:
            yield {**ev["raw"], "timestamp": ts}
        elif "user" in ev:
            yield {"timestamp": ts, "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": ev["user"]}]}}
        elif "say" in ev:
            yield {"timestamp": ts, "type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": ev["say"]}]}}
        elif "start" in ev:
            yield {"timestamp": ts, "type": "event_msg", "payload": {"type": "task_started"}}
        elif "end" in ev:
            yield {"timestamp": ts, "type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": ev.get("text")}}
        elif "call" in ev:
            yield {"timestamp": ts, "type": "response_item", "payload": {"type": "function_call", "name": ev["call"], "call_id": ev["id"], "arguments": "{}"}}
        elif "output" in ev:
            yield {"timestamp": ts, "type": "response_item", "payload": {"type": "function_call_output", "call_id": ev["output"], "output": "ok"}}
        else:
            raise AssertionError("an event Codex does not have: %r" % ev)


class Turn(unittest.TestCase):
    def setUp(self):
        self.now = time.time()
        self.dir = tempfile.mkdtemp(dir=TMP)

    def session(self, sid, st):
        """The live session as the board's state has it: its entry through the agent's reader, its runtime state."""
        if st["agent"] == "claude":
            e = core.Entry(id=sid, path=os.path.join(self.dir, "x.jsonl"))
            rx = core.key_re()
            for rec in claude_records(st["events"], self.now):
                e.feed(rec, rx)
            reg = st["registry"] or {}
            return {"agent": "claude", "entry": e.to_dict(), "status": reg.get("status"), "waiting_for": reg.get("waiting_for")}
        path = os.path.join(self.dir, "rollout-" + sid.replace("/", "-") + ".jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for rec in codex_records(st["events"], self.now):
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
        return got[0]

    def test_server_and_radar(self):
        """TURN-2, TURN-5, TURN-6 (server), TURN-3, TURN-9 (Radar): each step as today's code decides it; the gaps listed."""
        corpus, all_steps = load()
        gaps, found = set(corpus["known_gaps"]), set()
        for sid, case, st, exp in all_steps:
            with self.subTest(step=sid):
                s = self.session(sid, st)
                e = s["entry"]
                lt = last_text(st["events"])  # the page takes the same words from the same events
                self.assertEqual((e.get("last_text"), e.get("last_text_ts")), (lt[0], iso(self.now + lt[1])) if lt else (None, None))
                lane, label = core.classify(s)
                sz = (st["user"] or {}).get("snooze")
                sz = sz and {"until": self.now + sz["until"], "set_iso": iso(self.now + sz["set"])}
                snoozed = False
                if lane == "me" and views.live_snooze(sz, e, self.now):  # M-9 as views.state applies it
                    lane, snoozed = "done", True
                got = {"lane": lane, "code": label["code"], **({"snoozed": True} if snoozed else {})}
                self.assertEqual(got, exp["server"])
                # the Radar: REC-7 with M-9 (#87) as radar.compute asks it, for each pull request that waits for me
                rc = st["recap"]
                cache = {case: {**rc, "at": self.now + rc["at"]}} if rc else {}
                with mock.patch.dict(recaps._cache, cache, clear=True), mock.patch.dict(recaps._live_sig, {case: "sig"}, clear=True):
                    work = radar.work_of(recaps, {case: sz} if sz else {}, self.now)
                    seen = set((st["user"] or {}).get("seen") or [])
                    today = {p["key"]: "off" if work(case, self.now + p["updated"]) else "top"
                             for p in (st["objects"] or {}).get("prs", []) if p["needs_me"] and f"pr:{p['key']}@{p['updated']}" not in seen}
                want = exp.get("radar") or {"today": {}, "target": {}}
                self.assertEqual(today, want["today"])
                for key in set(want["today"]) | set(want["target"]):
                    if want["today"].get(key) != want["target"].get(key):
                        found.add(f"radar:{sid}:{key}")
        listed = {g for g in gaps if g.startswith("radar:")}
        self.assertEqual(sorted(found - listed), [], "G49: new gaps between today and the target (add a case's fix, or list it)")
        self.assertEqual(sorted(listed - found), [], "G49: listed gaps that pass now: take them off known_gaps")

    def test_steps_are_unique_and_made_up(self):
        """TURN-10: ids are unique; the corpus holds no real ticket key (only the made-up acme ones)."""
        corpus, all_steps = load()
        ids = [s[0] for s in all_steps]
        self.assertEqual(len(ids), len(set(ids)))
        import re
        with open(os.path.join(HERE, "turn_cases.json"), encoding="utf-8") as f:
            text = f.read()
        spec = set(re.findall(r"^(?:### )?([A-Z]+(?:-[A-Z]+)?-\d+[a-z]?)\.", open(os.path.join(HERE, "..", "docs", "rules.md"), encoding="utf-8").read(), re.M))
        self.assertEqual([k for k in re.findall(r"\b[A-Z]{2,}-\d{2,}\b", text) if k not in spec], [])


if __name__ == "__main__":
    unittest.main()
