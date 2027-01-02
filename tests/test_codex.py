"""CX-1..CX-7 (#263): Codex's sessions on the board, read only. Nothing here needs the codex command or Codex's own
files: the app-server is a stand-in (a child on stdio, a daemon on a unix socket), the rollouts are written here."""
import base64, copy, hashlib, json, os, re, shlex, socket, struct, subprocess, sys, tempfile, threading, time, unittest
from datetime import datetime
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter import agents
from mycenter.services import connections
from mycenter.services.kinds import codex as kcodex
from mycenter.sessions import codexlog
from mycenter.settings import config, i18n

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NOW = time.time()
POSIX = os.name != "nt" and hasattr(socket, "AF_UNIX")


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"


def rollout(path, recs):
    with open(path, "w") as f:
        for ts, typ, payload in recs:
            f.write(json.dumps({"timestamp": iso(ts), "type": typ, "payload": payload}) + "\n")


def msg(role, text):
    return ("response_item", {"type": "message", "role": role,
                              "content": [{"type": "input_text" if role == "user" else "output_text", "text": text}]})


def thread(tid, path, cwd="/w/repo", origin="Codex Desktop", status=None, updated=NOW - 60, **kw):
    return {"id": tid, "path": path, "cwd": cwd, "originator": origin, "status": status or {"type": "notLoaded"},
            "updatedAt": updated, "createdAt": updated - 600, "name": "Thread " + tid, "gitInfo": {"branch": "main"}, **kw}


TEAMS_RULE = {"teams": {"agents": ["claude"], "claude_org": ""}}  # TEAMS-7 as an organization sets it (SRC-12)


def cfg(on=True, hours=8):
    c = copy.deepcopy(config.DEFAULTS)
    c["codex"] = {"on": on, "live_hours": hours}
    return c


class TheTestsOwnCodex(unittest.TestCase):
    def test_no_test_reaches_the_real_codex(self):
        """#838: the tests' Codex home and binary are the test home's: neither my daemon's socket (a CODEX_HOME set in my
        shell included) nor the codex on my PATH."""
        server = kcodex.CodexServer()
        self.assertTrue(server.socket_path().startswith(TMP), server.socket_path())
        self.assertTrue(server.exe().startswith(TMP), server.exe())


class UserText(unittest.TestCase):
    def test_a_prompt_with_its_own_tag_is_mine(self):
        """#844: a prompt of mine that opens with a tag (<task>, <project>) is words of mine (a hand-over is confirmed
        by it); the blocks Codex adds are not."""
        said = lambda t: codexlog.user_text({"content": [{"type": "input_text", "text": t}]})
        for t in ("<task>Fix ABC-1</task>", "<project>web</project> run the tests"):
            self.assertEqual(said(t), t)
        for t in ("<environment_context>\n<cwd>/w</cwd>", "<turn_aborted>", "<user_shell_command>ls</user_shell_command>",
                  "<user_instructions>x", "# AGENTS.md instructions for /w"):
            self.assertEqual(said(t), "", t)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(dir=TMP)
        agents.codex._cache = (0.0, [], [], False)
        agents.codex._good, agents.codex._blind = (0.0, []), False
        codexlog.LOG.entries.clear()
        codexlog.LOG.state.clear()

    def write(self, tid, recs):
        p = os.path.join(self.d, f"rollout-x-{tid}.jsonl")
        rollout(p, recs)
        return p

    def live(self, threads, ttys=(), on=True, exe="/bin/codex", hours=8):
        agents.codex._cache = (0.0, [], [], False)
        with mock.patch.object(config, "get", return_value=cfg(on, hours)), \
                mock.patch.object(connections.codex, "exe", return_value=exe), \
                mock.patch.object(connections.codex, "threads", return_value=threads) as th, \
                mock.patch.object(codexlog, "cli_ttys", return_value=list(ttys)):
            got = agents.codex.live_sessions(None)
        return got, th


class Setting(Base):
    def test_off_until_turned_on(self):
        """CX-1: off by default, and nothing without the codex command; on, its sessions say they are Codex's."""
        self.assertFalse(config.DEFAULTS["codex"]["on"])
        p = self.write("t1", [(NOW - 70, *msg("user", "fix ABC-12"))])
        got, th = self.live([thread("t1", p)], on=False)
        self.assertEqual(got, [])
        th.assert_not_called()
        self.assertEqual(self.live([thread("t1", p)], exe=None)[0], [])
        got, _ = self.live([thread("t1", p)])
        self.assertEqual([(s["entry"]["id"], s["agent"]) for s in got], [("t1", "codex")])
        self.assertIn("codex", agents.AGENTS)


class Hidden(Base):
    def test_own_and_subagent_threads(self):
        """CX-3: the board's own threads and subagents' threads are not on the board."""
        p = self.write("t1", [])
        got, _ = self.live([thread("t1", p), thread("t2", p, origin="mycenter-board"),
                            thread("t3", p, agentRole="worker", parentThreadId="t1")])
        self.assertEqual([s["entry"]["id"] for s in got], ["t1"])

    def test_threads_run_for_a_claude_session(self):
        """CX-3 (#429): Codex run from Claude Code (its Codex plugin) is part of that Claude session, not a card."""
        p = self.write("t1", [])
        got, _ = self.live([thread("t1", p, origin="codex-tui"), thread("t2", p, origin="Claude Code",
                                                                         status={"type": "active", "activeFlags": []})],
                           ttys=[(7, "/dev/ttys007", "/w/repo", NOW - 60, "codex")])
        self.assertEqual([s["entry"]["id"] for s in got], ["t1"])


class History(Base):
    def test_what_the_card_shows(self):
        """CX-4: the dialogue and the last answer, not Codex's own context; keys; the tool call that waits."""
        p = self.write("t1", [
            (NOW - 300, "session_meta", {"id": "t1", "cwd": "/w/repo", "originator": "Codex Desktop"}),
            (NOW - 290, *msg("user", "<environment_context><cwd>/w/repo</cwd></environment_context>")),
            (NOW - 280, *msg("user", "Look at ABC-12 please")),
            (NOW - 270, "event_msg", {"type": "task_started"}),
            (NOW - 260, *msg("assistant", "Running the tests now")),
            (NOW - 250, "response_item", {"type": "custom_tool_call", "call_id": "c1", "name": "exec"})])
        e = codexlog.LOG.update("t1", p)
        self.assertEqual((e.first_prompt, e.last_prompt, e.last_text, e.pending_tool), ("Look at ABC-12 please", "Look at ABC-12 please", "Running the tests now", "exec"))
        self.assertIn("ABC-12", e.keys)
        self.assertEqual([t["who"] for t in e.turns], ["you", "claude"])
        for k in ("last_text_ts", "last_prompt_ts", "last_ts"):  # ISO, as the page reads them (a number showed "NaN d")
            self.assertIsInstance(getattr(e, k), str)
            datetime.fromisoformat(getattr(e, k).replace("Z", "+00:00"))
        with open(p, "a") as f:  # only the new lines are read
            for ts, typ, pl in [(NOW - 240, "response_item", {"type": "custom_tool_call_output", "call_id": "c1"}),
                                (NOW - 230, "event_msg", {"type": "task_complete", "last_agent_message": "Done. Shall I push?"})]:
                f.write(json.dumps({"timestamp": iso(ts), "type": typ, "payload": pl}) + "\n")
        e = codexlog.LOG.update("t1", p)
        self.assertEqual((e.pending_tool, e.last_text), (None, "Done. Shall I push?"))
        self.assertFalse(codexlog.LOG.in_turn("t1"))

    def test_subject_before_followup_only_tail(self):
        # CARD-38, CX-4: a restart in a long conversation, then another incremental update.
        from mycenter.sessions import focus
        p = self.write("long", [
            (NOW - 90, *msg("user", "First topic")),
            (NOW - 80, *msg("user", "Check session headings")),
            (NOW - 70, *msg("user", "давай дальше")),
            (NOW - 60, *msg("user", "# AGENTS.md instructions for the workspace")),
            (NOW - 50, "response_item", {"type": "function_call_output", "output": "x" * (codexlog.TAIL + 100)}),
            (NOW - 30, *msg("user", "go on"))])
        log = codexlog.Log()
        e = log.update("long", p)
        self.assertEqual(focus.subject(e.to_dict()), "Check session headings")
        self.assertEqual([x["text"] for x in e.turns], ["go on"])
        with open(p, "a") as f:
            kind, payload = msg("user", "Review dependencies")
            f.write(json.dumps({"type": kind, "payload": payload}) + "\n")
        with mock.patch.object(codexlog, "earlier_subject", side_effect=AssertionError):
            self.assertEqual(focus.subject(log.update("long", p).to_dict()), "Review dependencies")

    def test_a_long_history_from_its_tail(self):
        """CX-4: the start once (where, the first words), then the tail; the middle is not read."""
        pad = "x" * 2000
        recs = [(NOW - 900, "session_meta", {"id": "t1", "cwd": "/w/repo"}), (NOW - 890, *msg("user", "first words"))]
        recs += [(NOW - 800 + i * 0.1, *msg("assistant", f"middle {i} {pad}")) for i in range(700)]
        recs += [(NOW - 10, *msg("assistant", "the last answer"))]
        p = self.write("t1", recs)
        self.assertGreater(os.path.getsize(p), codexlog.TAIL + codexlog.HEAD)
        e = codexlog.LOG.update("t1", p)
        self.assertEqual((e.first_prompt, e.last_text, e.cwd), ("first words", "the last answer", "/w/repo"))
        self.assertLess(len(e.turns), 700)

    def test_the_instruction_between_head_and_tail(self):
        """TURN-12, TURN-18 (#453): the marks instruction of a long thread lies between the head and the tail the first
        look reads (a resume adds it later): it still counts, and the last answer's 👉 puts the session in Your turn."""
        from mycenter.sessions import core, marks
        pad = "x" * 2000
        recs = [(NOW - 900, "session_meta", {"id": "t2", "cwd": "/w/repo"}), (NOW - 890, *msg("user", "first words"))]
        recs += [(NOW - 880 + i * 0.1, *msg("assistant", f"early {i} {pad}")) for i in range(40)]  # past the head
        recs += [(NOW - 800, *msg("assistant", "a quote of mycenter-marks/1 by the agent itself"))]  # the agent's is none
        recs += [(NOW - 700, "response_item", {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": marks.INSTRUCTION}]})]
        recs += [(NOW - 600 + i * 0.1, *msg("assistant", f"middle {i} {pad}")) for i in range(700)]  # the tail starts here
        recs += [(NOW - 20, *msg("user", "publish them")),
                 (NOW - 10, *msg("assistant", "Log in again.\n\n👉 When gh auth status shows a login, say done."))]
        p = self.write("t2", recs)
        with open(p, "rb") as f:
            at = f.read().find(marks.TOKEN.encode() + b"): end")
        self.assertTrue(codexlog.HEAD < at < os.path.getsize(p) - codexlog.TAIL, "the instruction is in the middle")
        e = codexlog.Log().update("t2", p)
        self.assertEqual(core.classify({"status": "idle", "entry": e.to_dict()}),
                         ("me", {"code": "question", "arg": "When gh auth status shows a login, say done."}))
        self.assertFalse(codexlog.instructed_before(p, at - 200), "the agent's own words are no instruction")


class Status(Base):
    def test_from_the_history_and_from_the_daemon(self):
        """CX-5: a started turn with no end works while the file is fresh; CX-2: the daemon's statuses win; the
        classifier words them as for Claude."""
        from mycenter.sessions import core
        started = [(NOW - 100, "event_msg", {"type": "task_started"})]
        p1, p2 = self.write("t1", started), self.write("t2", started)
        old = NOW - codexlog.TURN_STALE - 60
        os.utime(p2, (old, old))
        p3, p4, p5 = (self.write(t, []) for t in ("t3", "t4", "t5"))
        got, _ = self.live([thread("t1", p1), thread("t2", p2),
                            thread("t3", p3, origin="codex-tui", status={"type": "active", "activeFlags": ["waitingOnApproval"]}),
                            thread("t4", p4, origin="codex-tui", cwd="/w/b", status={"type": "active", "activeFlags": ["waitingOnUserInput"]}),
                            thread("t5", p5, origin="codex-tui", cwd="/w/c", status={"type": "active", "activeFlags": []})],
                           ttys=[(11, "/dev/ttys011", "/w/repo", NOW - 50, "codex"), (12, "/dev/ttys012", "/w/b", NOW - 40, "codex"),
                                 (13, "/dev/ttys013", "/w/c", NOW - 30, "codex")])
        by = {s["entry"]["id"]: s for s in got}
        self.assertEqual({k: core.classify(s)[1]["code"] for k, s in by.items()},
                         {"t1": "working", "t2": "ready", "t3": "permission", "t4": "question", "t5": "working"})


    def test_a_long_turn_from_its_tail(self):
        """CX-5, #290: a turn longer than the tail, read on a fresh start, still works (it was "waits for your
        permission (exec)" while a command ran); a call open after the turn's end is no question; char refs decode."""
        from mycenter.sessions import core
        pad = "x" * 2000
        call = lambda i: (NOW - 500 + i * 0.1, "response_item", {"type": "function_call", "name": "exec", "call_id": f"c{i}"})
        out = lambda i: (NOW - 500 + i * 0.1 + 0.05, "response_item", {"type": "function_call_output", "call_id": f"c{i}", "output": pad})
        recs = [(NOW - 900, "session_meta", {"id": "t1", "cwd": "/w/repo"}), (NOW - 600, "event_msg", {"type": "task_started"})]
        for i in range(700):
            recs += [call(i), out(i)]
        recs += [call(700), (NOW - 5, *msg("user", "**two words&#x20;**&#x20;and &#233;"))]
        p1 = self.write("t1", recs)
        self.assertGreater(os.path.getsize(p1), codexlog.TAIL + codexlog.HEAD)
        ended = [r for r in recs[:-2]] + [(NOW - 20, "event_msg", {"type": "task_complete"}), call(800)]
        p2 = self.write("t2", ended)
        got, _ = self.live([thread("t1", p1), thread("t2", p2)])
        by = {s["entry"]["id"]: s for s in got}
        self.assertEqual({k: core.classify(s)[1]["code"] for k, s in by.items()}, {"t1": "working", "t2": "ready"})
        self.assertEqual(codexlog.LOG.entries["t1"].last_prompt, "**two words ** and é")
        self.assertEqual(codexlog._text([{"type": "t", "text": "&#x110000; &amp; &#65;"}], "t"), "&#x110000; &amp; A")


class Where(Base):
    def test_terminals_and_the_app(self):
        """CX-6: a command line session is on the board while its terminal runs (the newest thread of the folder takes
        the newest terminal), and goes to that tab; an app thread opens in the app; an ended command line one goes."""
        ps = [self.write(t, []) for t in ("t1", "t2", "t3", "t4")]
        got, _ = self.live([thread("t1", ps[0], origin="codex-tui", updated=NOW - 10),
                            thread("t2", ps[1], origin="codex-tui", updated=NOW - 20),
                            thread("t3", ps[2], origin="codex-tui", cwd="/w/gone"),
                            thread("t4", ps[3])],
                           ttys=[(7, "/dev/ttys007", "/w/repo", NOW - 900, "codex"), (8, "/dev/ttys008", "/w/repo", NOW - 60, "codex")])
        by = {s["entry"]["id"]: s for s in got}
        self.assertEqual(set(by), {"t1", "t2", "t4"})
        self.assertEqual((by["t1"]["tty"], by["t2"]["tty"], by["t1"]["host"]), ("/dev/ttys008", "/dev/ttys007", "term"))
        self.assertEqual((by["t4"]["host"], by["t4"]["link"], by["t4"]["tty"]), ("app", "codex://threads/t4", None))
        self.assertIsInstance(by["t4"]["entry"]["last_ts"], str)
        with mock.patch("mycenter.sessions.actions.open_url") as o:
            self.assertEqual(agents.codex.focus(by["t4"]), "ok")
        o.assert_called_once_with("codex://threads/t4")
        with mock.patch("mycenter.sessions.actions.focus", return_value="ok") as f:
            agents.codex.focus(by["t1"])
        f.assert_called_once_with("/dev/ttys008")

    def test_cd_and_resume(self):
        """CX-6: `codex -C <dir>` started elsewhere works in <dir>; `codex resume <id>` is that thread's terminal."""
        ps = [self.write(t, []) for t in ("t1", "t2")]
        got, _ = self.live([thread("t1", ps[0], origin="codex-tui", cwd="/w/x", updated=NOW - 10),
                            thread("t2", ps[1], origin="codex-tui", cwd="/w/x", updated=NOW - 20)],
                           ttys=[(7, "/dev/ttys007", "/home", NOW - 30, "codex -C /w/x"), (8, "/dev/ttys008", "/home", NOW - 900, "codex resume t2")])
        self.assertEqual({s["entry"]["id"]: s["tty"] for s in got}, {"t1": "/dev/ttys007", "t2": "/dev/ttys008"})

    def test_a_fork_is_the_new_threads_not_its_parents(self):
        """CX-6a (#812): `codex fork parent` runs a new thread: the id on its command line is the parent's. The child
        gets the terminal; the parent, its own terminal gone, never takes it (and Close never types into it)."""
        ps = [self.write(t, []) for t in ("child", "parent")]
        got, _ = self.live([thread("child", ps[0], origin="codex-tui", cwd="/w/x", updated=NOW - 10, status={"type": "active"}),
                            thread("parent", ps[1], origin="codex-tui", cwd="/w/x", updated=NOW - 20, status={"type": "active"})],
                           ttys=[(1, "/dev/ttys001", "/w/x", NOW - 60, "codex fork parent")])
        self.assertEqual({s["entry"]["id"]: s["tty"] for s in got}.get("child"), "/dev/ttys001")
        self.assertNotEqual({s["entry"]["id"]: s["tty"] for s in got}.get("parent"), "/dev/ttys001")
        got, _ = self.live([thread("parent", ps[1], origin="codex-tui", cwd="/w/x", updated=NOW - 20, status={"type": "active"})],
                           ttys=[(1, "/dev/ttys001", "/w/x", NOW - 60, "codex fork parent")])
        self.assertEqual([s["tty"] for s in got if s["entry"]["id"] == "parent"], [None])

    def test_a_resumed_thread_not_listed_keeps_its_terminal(self):
        """CX-6a (#812): `codex resume absent`, the thread not in the list (cut at its newest, or gone): its terminal is
        still that thread's; a thread of the same folder never takes it by folder."""
        p = self.write("other", [])
        got, _ = self.live([thread("other", p, origin="codex-tui", cwd="/w/x", updated=NOW - 10, status={"type": "active"})],
                           ttys=[(1, "/dev/ttys001", "/w/x", NOW - 60, "codex resume absent")])
        self.assertEqual([s["tty"] for s in got if s["entry"]["id"] == "other"], [None])

    def test_forget_asks_codex_again(self):
        """#857: forget() drops the copy kept for LIST_TTL: the next look asks Codex for its threads (a removal is
        decided on it)."""
        p = self.write("t1", [])
        self.live([thread("t1", p, origin="codex-tui", cwd="/w/a", updated=NOW - 10, status={"type": "active"})])
        with agents.codex._lock:
            agents.codex._cache = (time.time(),) + tuple(agents.codex._cache[1:])
        agents.forget()
        self.assertEqual(agents.codex._cache[0], 0.0)

    def test_a_resumed_thread_works_where_its_terminal_does(self):
        """#857: `codex resume <id> -C /w/b` of a thread begun in /w/a works in /w/b: its row (and housekeeping, which
        keeps the places of live rows) says /w/b, listed or not."""
        p = self.write("t1", [])
        got, _ = self.live([thread("t1", p, origin="codex-tui", cwd="/w/a", updated=NOW - 10, status={"type": "active"})],
                           ttys=[(1, "/dev/ttys001", "/home", NOW - 60, "codex resume t1 -C /w/b")])
        by = {s["entry"]["id"]: s for s in got}
        self.assertEqual((by["t1"]["tty"], by["t1"]["entry"]["cwd"], by["t1"]["registry_cwd"]), ("/dev/ttys001", "/w/b", "/w/b"))
        got, _ = self.live([thread("t1", p, origin="codex-tui", cwd="/w/a", updated=NOW - 10, status={"type": "active"})],
                           ttys=[(1, "/dev/ttys001", "/w/a", NOW - 60, "codex -C /w/a")])
        self.assertEqual([s["entry"]["cwd"] for s in got], ["/w/a"], "found by its folder: the thread's")

    def test_a_list_cut_at_its_budget(self):
        """#851: the list was cut at its budget: a session missing from it is not known to be gone (blind, as when Codex
        does not answer), yet the statuses it gave are now's (no stale mark); a terminal running `codex resume <id>` of a
        thread past the cut keeps its row, from the thread's own file."""
        home = connections.codex.home()
        d = os.path.join(home, "sessions", "2027", "01", "02")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "rollout-2027-01-02T10-00-00-past.jsonl")
        rollout(path, [(NOW - 50000, "session_meta", {"id": "past", "cwd": "/w/old"}), (NOW - 49000, *msg("user", "old work"))])
        self.addCleanup(os.remove, path)
        p = self.write("new", [])
        with mock.patch.object(connections.codex, "complete", False, create=True):
            got, _ = self.live([thread("new", p, origin="codex-tui", cwd="/w/x", updated=NOW - 10, status={"type": "active"})],
                               ttys=[(1, "/dev/ttys001", "/w/old", NOW - 60, "codex resume past")])
            by = {s["entry"]["id"]: s for s in got}
            self.assertEqual(by["past"]["tty"], "/dev/ttys001")
            self.assertEqual(by["past"]["entry"]["cwd"], "/w/old")
            self.assertFalse(any(s.get("stale") for s in got))
        with mock.patch.object(config, "get", return_value=cfg(True, 8)):
            self.assertTrue(agents.codex.blind())
        with mock.patch.object(connections.codex, "complete", True, create=True):
            self.live([])
        with mock.patch.object(config, "get", return_value=cfg(True, 8)):
            self.assertFalse(agents.codex.blind())

    def test_a_named_terminal_is_never_taken_by_folder(self):
        """CX-6a (#789): a newer thread of the folder whose terminal is gone does not take the terminal that runs
        `codex resume <old>`: the old one keeps it, the new one has none (an ended command line session goes)."""
        ps = [self.write(t, []) for t in ("new", "old")]
        got, _ = self.live([thread("new", ps[0], origin="codex-tui", cwd="/w/x", updated=NOW - 10),
                            thread("old", ps[1], origin="codex-tui", cwd="/w/x", updated=NOW - 3000)],
                           ttys=[(1, "/dev/ttys001", "/w/x", NOW - 60, "codex resume old")])
        self.assertEqual({s["entry"]["id"]: s["tty"] for s in got}, {"old": "/dev/ttys001"})

    def test_the_window_for_app_threads(self):
        """CX-6: the app's threads are asked for since live_hours ago."""
        _, th = self.live([], hours=3)
        since = th.call_args[0][0]
        self.assertAlmostEqual(since, time.time() - 3 * 3600, delta=30)


    def test_a_terminal_keeps_its_thread_past_the_window(self):
        """CX-6 (#505): a terminal still running `codex` keeps its thread on the board however long ago the last turn;
        past live_hours an app thread, or one with no terminal, is not on it."""
        ps = [self.write(t, []) for t in ("t1", "t2", "t3")]
        old = time.time() - 20 * 3600
        got, th = self.live([thread("t1", ps[0], origin="codex-tui", updated=old),
                             thread("t2", ps[1], updated=old),
                             thread("t3", ps[2], origin="codex-tui", cwd="/w/gone", updated=old,
                                    status={"type": "active", "activeFlags": ["waitingOnUserInput"]})],
                            ttys=[(7, "/dev/ttys007", "/home", time.time() - 2 * 86400, "codex resume t1")])
        self.assertEqual({s["entry"]["id"]: s["tty"] for s in got}, {"t1": "/dev/ttys007"})
        self.assertLessEqual(th.call_args[0][0], time.time() - 2 * 86400 + 30, "asked back to the oldest terminal")


class ReadOnly(Base):
    def test_what_it_can_do(self):
        """CX-7, CX-21: go to it, give it a text, start and resume, rename, close, its color (the board's, #438); no
        model or compact."""
        for host in ("app", "term", "other"):
            self.assertFalse(agents.codex.capabilities(host) & {"model", "compact"})
            self.assertIn("rename", agents.codex.capabilities(host))
        self.assertIn("close", agents.codex.capabilities("term"))
        self.assertIn("leave", agents.codex.capabilities("app"))
        self.assertTrue({"focus", "send", "new", "resume"} <= agents.codex.capabilities("app"))
        self.assertIn("fork", agents.codex.capabilities("term"))
        self.assertNotIn("fork", agents.codex.capabilities("app"))
        self.assertFalse(agents.codex.helper_reads)
        self.assertTrue(agents.claude.helper_reads)

    def test_the_board_keeps_to_it(self):
        """CX-8, AG-2: Ask on a live Codex session goes to Codex's queue, not Claude's; its turn's end asks no recap;
        no close note."""
        from mycenter.board import asks, base, recaps, sessionops, views
        live = [{"agent": "codex", "entry": {"id": "t1", "cwd": "/w/repo", "last_text": "Shall I go on?"}, "pid": None, "tty": None,
                 "host": "app", "status": "idle", "status_since": NOW - 60, "came": NOW - 600, "registry_cwd": "/w/repo",
                 "name": "Thread", "bg": [], "waiting_for": None, "link": "codex://threads/t1"}]
        with mock.patch.object(agents, "live_sessions", return_value=live):
            with mock.patch.object(connections.codex, "queue") as q, mock.patch.object(asks, "queue_for_app") as app:
                r = asks.ask_route([{"sid": "t1", "live": True, "tty": None}], "go on", sid="t1")
            self.assertEqual((r.pop("assignment")["path"], r), ("codex", {"result": "queued", "sid": "t1"}))  # ASG-2: sent, no word back
            q.assert_called_once_with("t1", "go on")
            app.assert_not_called()
            with mock.patch.object(connections.codex, "queue") as q:  # CARD-6: the reply box goes the same way
                r = asks.reply({"sid": "t1", "text": "yes"})
                self.assertEqual((r.pop("assignment")["state"], r), ("sent", {"result": "queued", "sid": "t1"}))
            q.assert_called_once_with("t1", "yes")
            self.assertEqual(sessionops.close_note({"sid": "t1"}), {})
            with mock.patch.object(recaps, "note") as note:
                st = views.state()
            self.assertEqual(note.call_args[0][0], [])
            self.assertEqual(st["live"][0]["caps"], sorted(agents.codex.capabilities("app")))
            self.assertEqual(st["live"][0]["label"].get("agent"), "codex")  # AG-1: "Codex waits for your answer"
            self.assertIs(base.agent_of("t1"), agents.codex)

    def test_a_text_it_does_not_take(self):
        """CX-8: Codex's refusal comes back in its words."""
        with mock.patch.object(connections.codex, "queue", side_effect=kcodex.CodexError("no such thread")):
            with self.assertRaises(i18n.UserError) as x:
                agents.codex.send("t1", ["hi"])
        self.assertEqual(x.exception.code, "codex_queue")
        import subprocess
        with mock.patch.object(connections.codex, "queue", side_effect=subprocess.TimeoutExpired("codex", 30)):
            with self.assertRaises(agents.base.Unsure) as x:  # ASG-22: it may have taken it: not a refusal
                agents.codex.send("t1", ["hi"])
        self.assertEqual(x.exception.code, "codex_unsure")
        with mock.patch.object(connections.codex, "call", side_effect=kcodex.CodexError("no such thread")):
            with self.assertRaises(i18n.UserError) as x:
                agents.codex.change("t1", name="New")
        self.assertEqual(x.exception.code, "codex_name")  # a name, not a text (#301: the demo's browser check showed it)


class Launch(Base):
    """CX-9: where new and resumed Codex sessions open."""

    def launch(self, where, **kw):
        c = cfg()
        c["codex"]["open_in"] = where
        d = tempfile.mkdtemp(dir=TMP)
        with mock.patch.object(config, "get", return_value=c), mock.patch("mycenter.sessions.actions.open_url") as o, \
                mock.patch("mycenter.sessions.actions.new_tab") as tab, mock.patch.object(connections.codex, "queue") as q:
            r = agents.codex.launch(d, **kw)
        return r, d, o, tab, q

    def test_in_the_app(self):
        r, d, o, tab, q = self.launch("app", prompt="Fix ABC-1 & more")
        self.assertIsNone(r)
        url = o.call_args[0][0]
        self.assertTrue(url.startswith("codex://threads/new?"))
        from urllib.parse import parse_qs, urlparse
        self.assertEqual(parse_qs(urlparse(url).query), {"path": [d], "prompt": ["Fix ABC-1 & more"]})
        tab.assert_not_called()
        r, d, o, tab, q = self.launch("app", resume="t9", prompt="go on")
        self.assertEqual((r, o.call_args[0][0]), ("t9", "codex://threads/t9"))
        q.assert_called_once_with("t9", "go on")
        with self.assertRaises(i18n.UserError):
            self.launch("app", resume="t9", fork=True)

    def test_in_a_tab(self):
        r, d, o, tab, q = self.launch("terminal", prompt="secret plan")
        line = tab.call_args[0][0]
        self.assertIn("codex -C " + shlex.quote(d), line)
        self.assertNotIn("secret plan", line)  # SEC-5: from a private file
        pf = shlex.split(line.rsplit("$(cat ", 1)[1].split(")")[0])[0]
        with open(pf) as f:
            self.assertEqual(f.read(), "secret plan")
        if os.name != "nt":  # POSIX modes
            self.assertEqual(oct(os.stat(pf).st_mode & 0o777), "0o600")
        o.assert_not_called()
        self.assertIn("codex resume t9", self.launch("terminal", resume="t9")[3].call_args[0][0])
        self.assertIn("codex fork t9", self.launch("terminal", resume="t9", fork=True)[3].call_args[0][0])

    def test_a_name_given_while_closed_goes_to_codex(self):
        """CX-21 (#822): resumed under a name given while it was closed (the board's own), the thread is named so in
        Codex's store, which the board reads it back from; never on a fork (a new thread); not reached, it still opens."""
        for where in ("terminal", "app"):
            with mock.patch.object(connections.codex, "call") as call:
                self.launch(where, resume="t9", name="Renamed")
            call.assert_called_once_with("thread/name/set", {"threadId": "t9", "name": "Renamed"})
        with mock.patch.object(connections.codex, "call") as call:
            self.launch("terminal", resume="t9", name="Renamed (fork)", fork=True)
            self.launch("terminal", resume="t9")
        call.assert_not_called()
        with mock.patch.object(connections.codex, "call", side_effect=OSError("no daemon")):
            self.assertIn("codex resume t9", self.launch("terminal", resume="t9", name="Renamed")[3].call_args[0][0])

    def test_new_sessions_settings(self):
        """AG-9 (#438): a new Codex session in a terminal gets codex.new_session (model, effort, sandbox), as Claude's
        get new_session; never on resume or fork, never in the app; nothing dangerous, nothing unknown."""
        def run(ns, where="terminal", **kw):
            c = cfg()
            c["codex"]["open_in"], c["codex"]["new_session"] = where, ns
            d = tempfile.mkdtemp(dir=TMP)
            with mock.patch.object(config, "get", return_value=c), mock.patch("mycenter.sessions.actions.open_url") as o, \
                    mock.patch("mycenter.sessions.actions.new_tab") as tab, mock.patch.object(connections.codex, "queue"):
                agents.codex.launch(d, **kw)
            return tab.call_args[0][0] if tab.call_args else o.call_args[0][0]
        line = run({"model": "gpt-x.1", "effort": "high", "permissions": "workspace-write"}, prompt="p")
        self.assertIn("codex -C", line)
        self.assertEqual(shlex.split(line.split("&& ", 1)[1].split(" \"$(cat")[0])[3:],
                         ["-m", "gpt-x.1", "-c", 'model_reasoning_effort="high"', "-s", "workspace-write"])
        self.assertIn("--approve-for-me", run({"permissions": "auto"}))
        for ns in ({}, {"model": "x; rm -rf ~", "effort": "max", "permissions": "danger-full-access"}):
            with self.subTest(ns=ns):
                args = shlex.split(run(ns).split("&& ", 1)[1])[3:]  # after "codex -C <dir>": the temp dir may hold "-m"
                self.assertEqual(args, [])
        ns = {"model": "gpt-x.1", "effort": "high", "permissions": "read-only"}
        for kw in ({"resume": "t9"}, {"resume": "t9", "fork": True}):
            with self.subTest(kw=kw):
                self.assertNotIn("gpt-x.1", run(ns, **kw))
        self.assertNotIn("gpt-x.1", run(ns, where="app", prompt="p"))

    def test_codex_own_model_is_offered(self):
        """#445: the model Codex starts with, from the top of its config.toml (read only); a profile's is not it."""
        home = tempfile.mkdtemp(dir=TMP)
        with mock.patch.object(connections.codex, "home", return_value=home):
            self.assertIsNone(agents.codex.own_model())
            for text, want in (('model = "gpt-x.2"\nmodel_reasoning_effort = "medium"\n', "gpt-x.2"),
                               ('# model = "old"\n[profiles.fast]\nmodel = "gpt-fast"\n', None),
                               ('approval_policy = "never"\nmodel = "gpt-y"  # mine\n', "gpt-y")):
                with open(os.path.join(home, "config.toml"), "w") as f:
                    f.write(text)
                self.assertEqual(agents.codex.own_model(), want, text)
            from mycenter.board import configure
            self.assertEqual(configure.sessions_info()["agents"]["codex"]["own_model"], "gpt-y")

    def test_dangerous_sandbox_is_refused_by_the_config(self):
        from mycenter.settings import confgate
        for k, v in (("permissions", "danger-full-access"), ("permissions", "bypass"), ("effort", "max")):
            with self.subTest(v):
                probs = confgate.validate({"codex": {"new_session": {k: v}}})
                self.assertTrue(any(p["path"] == "codex.new_session." + k for p in probs), probs)
        self.assertEqual([p for p in confgate.validate({"codex": {"new_session": {"permissions": "auto", "effort": "xhigh"}}})
                          if p["path"].startswith("codex")], [])

    def test_the_config_tools_set_it(self):
        from mycenter.board import cfgtools
        self.assertEqual(cfgtools._sessions_patch({"codex_model": "m1", "codex_permissions": "read-only"}),
                         {"codex": {"new_session": {"model": "m1", "permissions": "read-only"}}})
        props = next(t for t in cfgtools.tools() if t["name"] == "sessions_apply")["inputSchema"]["properties"]
        self.assertNotIn("danger-full-access", props["codex_permissions"]["enum"])

    def test_its_own_terminal(self):
        """AG-6, CX-9 (#299): Codex opens in the terminal its own setting names (iTerm2, Terminal, tmux), not Claude's;
        a value it does not know is its app."""
        for where in ("iterm", "terminal", "tmux"):
            tab = self.launch(where, prompt="p")[3]
            self.assertEqual(tab.call_args[0][1], where)
        self.assertIsNone(self.launch("bogus", prompt="p")[0])
        self.assertEqual(self.launch("bogus", prompt="p")[3].call_count, 0)

    def test_each_agent_says_where_it_can_open(self):
        """AG-6: one list of places for every agent, each its own choice, and the machine says which it has."""
        from mycenter.agents import base
        from mycenter.board import configure
        c = cfg()
        c["open_in"], c["codex"]["open_in"] = "terminal", "tmux"
        with mock.patch.object(config, "get", return_value=c), mock.patch("mycenter.sessions.actions.config", return_value=c), \
                mock.patch.object(agents.codex, "app_installed", return_value=False), mock.patch("shutil.which", return_value="/usr/bin/tmux"):
            info = configure.sessions_info()
            self.assertEqual((agents.claude.open_in(), agents.codex.open_in()), ("terminal", "tmux"))
        for a in agents.AGENTS.values():
            self.assertEqual(a.places, base.PLACES)
        self.assertEqual(set(info["agents"]), set(agents.AGENTS))
        self.assertEqual(info["agents"]["codex"]["open_in"], "tmux")
        self.assertIs(info["agents"]["codex"]["places"]["app"], False)
        self.assertIs(info["agents"]["codex"]["places"]["tmux"], True)
        self.assertEqual(info["open_in"], info["agents"]["claude"]["places"])

    def test_the_agent_for_new_work(self):
        """CX-10: the agent setting; Codex only while it is on; the board's setup sessions stay Claude's."""
        for agent, on, want in (("claude", True, agents.claude), ("codex", True, agents.codex), ("codex", False, agents.claude)):
            c = cfg(on)
            c["agent"] = agent
            with mock.patch.object(config, "get", return_value=c), mock.patch.object(connections.codex, "exe", return_value="/bin/codex"):
                self.assertIs(agents.default(), want)
        self.assertEqual(config.DEFAULTS["agent"], "claude")


class Plugin(Base):
    """CX-11, CX-12: the plugin in Codex, and the setup sessions that go there."""

    def test_one_plugin_for_both(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, ".claude-plugin", "plugin.json")) as f:
            cl = json.load(f)
        with open(os.path.join(root, ".codex-plugin", "plugin.json")) as f:
            cx = json.load(f)
        self.assertEqual((cx["name"], cx["version"]), (cl["name"], cl["version"]))
        self.assertTrue(os.path.isfile(os.path.join(root, cx["skills"], "configure", "SKILL.md")))
        with open(os.path.join(root, cx["mcpServers"])) as f:
            srv = json.load(f)["mcpServers"]["board"]
        # Codex does not put the plugin's folder into an MCP server's arguments: a path from its cwd
        self.assertEqual(srv["cwd"], ".")
        self.assertTrue(os.path.isfile(os.path.join(root, *srv["args"][0].split("/"))))
        self.assertNotIn("${", json.dumps(srv))

    def hooks(self, trust):
        return {"data": [{"cwd": config.DATA, "hooks": [
            {"command": 'python3 "/x/hooks/start.py"', "trustStatus": "trusted"},
            {"command": 'python3 "/x/hooks/guard.py"', "trustStatus": trust, "enabled": True}]}]}

    def ready(self, plugin=True, trust="trusted", agent="codex", on=True, why=False):
        c = cfg(on)
        c["agent"] = agent
        agents.codex._ready = (0.0, None)
        with mock.patch.object(config, "get", return_value=c), mock.patch.object(connections.codex, "exe", return_value="/bin/codex"), \
                mock.patch.object(agents.codex, "plugin_root", return_value="/p/mycenter/0.5.50" if plugin else None), \
                mock.patch.object(connections.codex, "call", return_value=self.hooks(trust)):
            return agents.setup_why() if why else agents.setup()

    def test_the_page_is_told_why(self):
        """CX-12 (#303): when the setup sessions are not the agent for new work's, the page is told what is missing."""
        self.assertIsNone(self.ready(why=True))
        self.assertIsNone(self.ready(agent="claude", plugin=False, why=True))
        self.assertEqual(self.ready(plugin=False, why=True), {"agent": "codex", "code": "no_plugin"})
        self.assertEqual(self.ready(trust="untrusted", why=True), {"agent": "codex", "code": "no_guard"})
        self.assertEqual(self.ready(on=False, why=True), {"agent": "codex", "code": "off"})
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "server.py"), encoding="utf-8") as f:
            self.assertIn('"setup_why": agents.setup_why()', f.read())

    def test_who_sets_the_board_up(self):
        self.assertIs(self.ready(), agents.codex)
        self.assertIs(self.ready(trust="untrusted"), agents.claude)  # the config guard would not run
        self.assertIs(self.ready(plugin=False), agents.claude)
        self.assertIs(self.ready(agent="claude"), agents.claude)

    def test_a_codex_setup_session(self):
        from mycenter.board import configure
        with mock.patch.object(agents, "setup", return_value=agents.codex), \
                mock.patch.object(agents.codex, "plugin_root", return_value="/p/mycenter/0.5.50"), \
                mock.patch.object(agents.codex, "launch", return_value=None) as cx, mock.patch.object(agents.claude, "launch") as cl:
            configure.configure_session("connect Jira", "", "en")
        cl.assert_not_called()
        cwd, kw = cx.call_args[0][0], cx.call_args[1]
        self.assertEqual(cwd, config.DATA)
        self.assertIn("Read " + os.path.join("/p/mycenter/0.5.50", "skills", "configure", "SKILL.md"), kw["prompt"])
        self.assertIn("connect Jira", kw["prompt"])
        self.assertIsNone(kw["model"])  # Claude's model names mean nothing to Codex


class LeftAlone(Base):
    """CX-7, AG-3: Close all, Close and the properties leave a Codex session alone; Ask picks a session that can take
    the text."""

    def sessions(self):
        cx = {"agent": "codex", "entry": {"id": "cx1"}, "tty": "/dev/ttys021", "pid": 21, "host": "term", "status": "idle", "bg": []}
        cxa = {"agent": "codex", "entry": {"id": "cx2"}, "tty": None, "pid": None, "host": "app", "status": "idle", "bg": []}
        cl = {"agent": "claude", "entry": {"id": "cl1"}, "tty": "/dev/ttys022", "pid": 22, "host": "term", "status": "idle", "bg": []}
        return cx, cxa, cl

    def test_close_all(self):
        from mycenter.board import power
        cx, cxa, cl = self.sessions()
        st: dict = {}
        with mock.patch.object(agents, "live_sessions", return_value=[cx, cxa, cl]), \
                mock.patch.multiple(power.actions, load_state=lambda: json.loads(json.dumps(st)), update_state=lambda fn: fn(st),
                                    front=lambda: {}, pending=lambda: {}), \
                mock.patch.object(power, "_close", return_value="ok") as close:
            self.assertEqual(power.power_off(), 3)  # CX-23 (#333): power-on opens Codex's again too
        self.assertEqual(sorted(st["power_off"]["sessions"]), ["cl1", "cx1", "cx2"])
        self.assertEqual(sorted(c.args[0]["entry"]["id"] for c in close.call_args_list), ["cl1", "cx1", "cx2"])

    def test_close_all_and_processes(self):
        """S-19a (#599): Close all waits for a session's background shells unless told to stop them; what closing cut off
        (stopped shells, a wake-up not come) is kept, and Switch on tells the session once it is live."""
        from mycenter.board import power
        now = time.time()
        sh = {"agent": "claude", "entry": {"id": "sh1", "bg_waits": [{"what": "Watch CI", "ts": now - 60}]}, "tty": "/dev/ttys031",
              "pid": 31, "host": "term", "status": "shell", "bg": [{"cmd": "gh run watch", "age": 60}]}
        wk = {"agent": "claude", "entry": {"id": "wk1", "wake": {"what": "check the deploy", "until": now + 600}}, "tty": "/dev/ttys032",
              "pid": 32, "host": "term", "status": "idle", "bg": []}
        for procs, closed in (("wait", ["wk1"]), ("stop", ["sh1", "wk1"])):
            st: dict = {}
            with mock.patch.object(agents, "live_sessions", return_value=[sh, wk]), \
                    mock.patch.multiple(power.actions, load_state=lambda: json.loads(json.dumps(st)), update_state=lambda fn: fn(st),
                                        front=lambda: {}, pending=lambda: {}), \
                    mock.patch.object(power.core, "_epoch", side_effect=lambda ts: ts), \
                    mock.patch.object(power, "_close", return_value="ok") as close:
                power.power_off({"procs": procs})
            self.assertEqual(sorted(c.args[0]["entry"]["id"] for c in close.call_args_list), closed, procs)
            self.assertEqual(st["power_off"]["closing"], [] if procs == "stop" else ["sh1"], procs)
            self.assertEqual(st["power_off"]["cut"], {"wk1": "check the deploy", **({"sh1": "Watch CI"} if procs == "stop" else {})}, procs)
        queued = []
        with mock.patch.object(power.base, "find_live", return_value={"x": 1}), \
                mock.patch.object(power.base, "agent_of", return_value=mock.Mock(send=lambda sid, cmds: queued.append((sid, cmds)))):
            self.assertTrue(power._tell_cut("sh1", "Watch CI", timeout=1))
        self.assertEqual(queued, [("sh1", [power.CUT_NOTE.format("Watch CI")])])
        with open(os.path.join(ROOT, "static", "js", "dialogs.js"), encoding="utf-8") as f:
            groups = re.search(r"function powerGroups[\s\S]*?\n}", f.read()).group(0)
        import subprocess
        g = subprocess.run(["node", "-e", "const Session = {name: s => s.name}, queued = () => [];" + groups + "; console.log(JSON.stringify(powerGroups(" + json.dumps([
            {"name": "a", "power": "close", "lane": "wait", "label": {"arg": "Watch CI"}}, {"name": "b", "power": "close", "lane": "done"},
            {"name": "c", "power": "close", "lane": "busy"}]) + ")))"], capture_output=True, check=True).stdout.decode("utf-8")  # UTF-8 on Windows too
        self.assertEqual(json.loads(g)["proc"], ["a — Watch CI"])

    def test_close_all_says_what_it_does(self):
        """AG-3a (#329): the server says per session what Close all does with it, the page's dialog groups by that one
        answer (it does not look at the tab); an IDE's session, with no tab or app, stays."""
        from mycenter.board import power
        cx, cxa, cl = self.sessions()
        app = {**cl, "entry": {"id": "cl2"}, "tty": None, "pid": None, "host": "app"}
        ide = {**cl, "entry": {"id": "cl3"}, "tty": None, "pid": None, "host": "other"}
        self.assertEqual([power.how(s) for s in (cx, cxa, cl, app, ide)], ["close", "leave", "close", "leave", None])
        with open(os.path.join(ROOT, "static", "js", "dialogs.js"), encoding="utf-8") as f:
            groups = re.search(r"function powerGroups[\s\S]*?\n}", f.read()).group(0)
        self.assertIn("s.power", groups)
        self.assertNotIn(".tty", groups)
        self.assertNotIn(".host", groups)

    def test_close_and_properties(self):
        """CX-21: rename in Codex itself, /exit in a terminal, an app's thread off the board; no compact."""
        from mycenter.board import asks, sessionops
        cx, cxa, cl = self.sessions()
        st: dict = {}
        with mock.patch.object(agents, "live_sessions", return_value=[cx, cxa, cl]), \
                mock.patch("mycenter.sessions.actions.send_exit", return_value="ok") as ex, \
                mock.patch("mycenter.sessions.actions.queue_commands") as q, \
                mock.patch.object(connections.codex, "call", return_value={}) as rpc, \
                mock.patch("mycenter.sessions.actions.update_state", lambda fn: fn(st)):
            for s in (cx, cxa):
                with self.assertRaises(i18n.UserError) as x:
                    sessionops.props({"sid": s["entry"]["id"], "compact": True})
                self.assertEqual(x.exception.code, "agent_cannot")
                sessionops.props({"sid": s["entry"]["id"], "name": "Fix the login"})
                rpc.assert_called_with("thread/name/set", {"threadId": s["entry"]["id"], "name": "Fix the login"})
            sessionops.close_session({"sid": "cx1"})
            ex.assert_called_once_with("/dev/ttys021", stop_background=False)
            sessionops.close_session({"sid": "cx2"})
            self.assertIn("cx2", st["codex_left"])
        q.assert_not_called()  # nothing typed or queued as a text
        with mock.patch.object(agents, "live_sessions", return_value=[cx, cxa, cl]):
            got = asks._pick([{"sid": "cx1", "live": True}, {"sid": "cl1", "live": True}], None)
        self.assertEqual(got["sid"], "cx1")  # CX-8: a Codex session takes a text now


class ClosedThreads(Base):
    """CX-23 (#333): a closed Codex thread, read from Codex's own files, is in the archive and a task's earlier
    sessions, opens again through Codex, and is never forked or handed to Claude's helper."""

    def home(self):
        h = os.path.join(self.d, "codexhome")
        day = os.path.join(h, "sessions", "2026", "12", "19")
        os.makedirs(day)
        os.makedirs(os.path.join(h, "archived_sessions"))
        meta = lambda tid, **kw: (NOW - 900, "session_meta", {"id": tid, "cwd": TMP, "originator": "codex_cli_rs", **kw})
        rollout(os.path.join(day, "rollout-2026-12-19-t1.jsonl"), [meta("t1"), (NOW - 800, *msg("user", "PAY-1: fix the login")),
                                                                     (NOW - 700, *msg("assistant", "Done, the login works."))])
        rollout(os.path.join(h, "archived_sessions", "rollout-2026-12-01-t2.jsonl"), [meta("t2"), (NOW - 600, *msg("user", "Old work"))])
        rollout(os.path.join(day, "rollout-2026-12-19-t3.jsonl"), [meta("t3", parent_thread_id="t1"), (NOW - 500, *msg("user", "sub"))])
        rollout(os.path.join(day, "rollout-2026-12-19-t4.jsonl"), [meta("t4", originator="mycenter_helper"), (NOW - 500, *msg("user", "recap"))])
        # CX-3 (#492): a thread the Codex plugin of Claude Code ran for a Claude session is not one of mine, closed either
        rollout(os.path.join(day, "rollout-2026-12-19-t5.jsonl"), [meta("t5", originator="Claude Code"), (NOW - 500, *msg("user", "review this"))])
        return h

    def test_in_the_archive_and_opened_again(self):
        from mycenter.board import base as bbase, power, sessionops, views
        from mycenter.sessions import core, fit
        home = self.home()
        with mock.patch.object(config, "get", return_value=cfg(True)), mock.patch.object(connections.codex, "exe", return_value="/bin/codex"), \
                mock.patch.dict(os.environ, {"CODEX_HOME": home}):
            got = {}
            for source in core.CLOSED_SOURCES:
                got.update(source(core.key_re()))
            self.assertEqual(sorted(got), ["t1", "t2"])  # not a subagent's, not the board's own (PANE-12's rule), not one run for Claude (#492)
            self.assertEqual({e.agent for e in got.values()}, {"codex"})
            with mock.patch.dict(bbase.INDEX.entries, got), mock.patch.object(agents, "live_sessions", return_value=[]):
                self.assertIs(bbase.agent_of("t1"), agents.codex)
                rows = {r["id"]: r for r in views.archive("", set())}
                self.assertEqual(rows["t1"]["agent"], "codex")
                self.assertNotIn("fork", rows["t1"]["caps"])  # it opens in the ChatGPT app: no fork there (CX-9)
                strong, _ = fit.for_key("PAY-1", [e for e in got.values()], {}, set())
                self.assertEqual([(x["sid"], x.get("agent"), x["handover"]) for x in strong], [("t1", "codex", False)])  # a task's earlier sessions
                with mock.patch.object(agents.codex, "launch") as cx, mock.patch("mycenter.sessions.actions.launch") as cl, \
                        mock.patch("mycenter.sessions.actions.set_transcript_title") as title:
                    sessionops.resume_session("t1")
                cx.assert_called_once()
                self.assertEqual(cx.call_args.kwargs["resume"], "t1")
                cl.assert_not_called()
                title.assert_not_called()  # nothing written into Codex's files
                with self.assertRaises(i18n.UserError) as x:
                    sessionops.handoff_start({"sid": "t1", "key": "PAY-1"}, "en")
                self.assertEqual(x.exception.code, "agent_cannot")  # CX-13: no fork of its conversation to Claude
        self.assertEqual(power.how({"agent": "codex", "entry": {"id": "t9"}, "tty": "/dev/ttys9", "host": "term"}), "close")
        with mock.patch.object(config, "get", return_value=cfg(False)):
            self.assertEqual(agents.codex.closed_entries(core.key_re()), {})  # CX-1: Codex off, none of its threads

    def test_opened_again_in_the_app_it_comes_back(self):
        st = {"codex_left": {"t1": NOW}}
        with mock.patch.object(config, "get", return_value=cfg(True)), mock.patch.object(agents.codex, "in_app", return_value=True), \
                mock.patch("mycenter.sessions.actions.update_state", lambda fn: fn(st)), \
                mock.patch("mycenter.sessions.actions.open_url") as url, mock.patch("mycenter.sessions.ops.step"):
            agents.codex.launch(TMP, resume="t1")
        self.assertEqual(st["codex_left"], {})  # CX-21's "left" ends: the board shows it again
        url.assert_called_once_with("codex://threads/t1")


@unittest.skipUnless(POSIX, "unix sockets and a POSIX shell")
class Server(unittest.TestCase):
    """CX-2: the app-server: the daemon when it runs (live statuses), else a child of the board's own."""

    def setUp(self):
        self.home = tempfile.mkdtemp(dir="/tmp")  # a unix socket's path must be short
        self.addCleanup(lambda: __import__("shutil").rmtree(self.home, ignore_errors=True))
        self.threads = [{"id": "a", "updatedAt": NOW - 10, "status": {"type": "notLoaded"}},
                        {"id": "b", "updatedAt": NOW - 99999, "status": {"type": "notLoaded"}}]
        fake = os.path.join(self.home, "codex")
        with open(fake, "w") as f:
            f.write(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(os.path.abspath(__file__))} child \"$@\"\n")
        os.chmod(fake, 0o755)
        os.environ["FAKE_CODEX_THREADS"] = json.dumps(self.threads)
        self.srv = kcodex.CodexServer()
        self.env = mock.patch.dict(os.environ, {"CODEX_HOME": self.home, "MYCENTER_CODEX_CLI": fake})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.srv.close)

    def test_threads_past_the_budget_say_so(self):
        """#851: 201 threads in the window, pages of 50: 200 come, and the list says it is not complete; a list that
        ends (no cursor, or older than the window) is."""
        rows = [{"id": f"t{i}", "updatedAt": NOW - i} for i in range(201)]
        def pages(method, params):
            at = int(params.get("cursor") or 0)
            return {"data": rows[at:at + params["limit"]], "nextCursor": str(at + params["limit"]) if at + params["limit"] < len(rows) else None}
        with mock.patch.object(self.srv, "call", side_effect=pages):
            self.assertEqual((len(self.srv.threads(NOW - 3600)), self.srv.complete), (200, False))
            self.assertEqual((len(self.srv.threads(NOW - 3600, most=500)), self.srv.complete), (201, True))
            self.assertEqual((len(self.srv.threads(NOW - 60)), self.srv.complete), (61, True), "older than the window: all read")

    def test_a_child_of_its_own_without_the_daemon(self):
        got = self.srv.threads(NOW - 3600)
        self.assertEqual([t["id"] for t in got], ["a"])
        self.assertFalse(self.srv.live)

    def test_the_daemon_when_it_runs(self):
        sock = self.srv.socket_path()
        os.makedirs(os.path.dirname(sock))
        stop = daemon(sock, [{"id": "a", "updatedAt": NOW - 10, "status": {"type": "active", "activeFlags": ["waitingOnApproval"]}}])
        self.addCleanup(stop)
        got = self.srv.threads(NOW - 3600)
        self.assertEqual((got[0]["status"]["activeFlags"], self.srv.live), (["waitingOnApproval"], True))
        stop()  # the daemon went: the board's own child answers
        os.remove(sock)
        got = self.srv.threads(NOW - 3600)
        self.assertEqual(([t["id"] for t in got], self.srv.live), (["a"], False))

    def test_a_dead_daemons_socket(self):
        """A socket left by a crashed daemon is tried once, then not again until it changes: no new child each time."""
        sock = self.srv.socket_path()
        os.makedirs(os.path.dirname(sock))
        dead = socket.socket(getattr(socket, "AF_UNIX"))
        dead.bind(sock)  # bound, never listening: connecting fails
        self.addCleanup(dead.close)
        self.assertEqual([t["id"] for t in self.srv.threads(NOW - 3600)], ["a"])
        child = self.srv.conn
        self.srv.threads(NOW - 3600)
        self.assertIs(self.srv.conn, child)

    def test_a_daemon_that_timed_out_once(self):
        """CX-2a (#688): a daemon that did not answer once (a timeout) is tried again after a while, longer after each
        failure, and its live statuses come back; the board does not stay on its own child for good."""
        sock = self.srv.socket_path()
        os.makedirs(os.path.dirname(sock))
        stop = daemon(sock, [{"id": "a", "updatedAt": NOW - 10, "status": {"type": "active", "activeFlags": ["waitingOnApproval"]}}])
        self.addCleanup(stop)
        real, fails, clock = kcodex._CodexWs, [2], [1000.0]
        def flaky(*a, **k):
            if fails[0]:
                fails[0] -= 1
                raise OSError("timed out")
            return real(*a, **k)
        with mock.patch.object(kcodex, "_CodexWs", flaky), mock.patch.object(time, "time", lambda: clock[0]):
            self.srv.threads(NOW - 3600)
            self.assertFalse(self.srv.live)  # the first try timed out: the board's own child
            clock[0] += 5
            self.srv.threads(NOW - 3600)
            self.assertEqual(fails[0], 1, "tried again before its time")
            clock[0] += 6  # past 10 s: tried again, times out again; the next wait is longer
            self.srv.threads(NOW - 3600)
            self.assertEqual((fails[0], self.srv.live), (0, False))
            clock[0] += 11
            self.srv.threads(NOW - 3600)
            self.assertFalse(self.srv.live, "the second wait is 30 s, not 10")
            clock[0] += 20
            got = self.srv.threads(NOW - 3600)
            self.assertEqual((got[0]["status"]["activeFlags"], self.srv.live), (["waitingOnApproval"], True))

    def test_a_daemon_that_stalls_on_initialize(self):
        """CX-2a (#703): a daemon that takes the connection but does not answer initialize is one that did not answer:
        closed, backed off, and the board's own child answers meanwhile."""
        self.daemon_answers(socket.timeout("no answer"))

    def test_a_daemon_that_garbles_initialize(self):
        """CX-2a (#705): an answer to initialize that is not JSON, or JSON of the wrong shape, is no answer either."""
        self.daemon_answers(ValueError("Expecting value"))
        self.srv.bad = None
        self.daemon_answers(["not", "an", "object"], up=True)
        for answer in ({"jsonrpc": "2.0"}, {"jsonrpc": "2.0", "result": 5}):  # ASG-14: no result object
            self.srv.bad = None
            self.daemon_answers(answer, up=True)

    def daemon_answers(self, answer, up=False):
        sock = self.srv.socket_path()
        if not up:
            os.makedirs(os.path.dirname(sock), exist_ok=True)
            self.addCleanup(daemon(sock, []))
        tries, closed = [], []

        class Stall:
            def __init__(self, *a, **k):
                tries.append(1)

            def send(self, m):
                self.id = m.get("id")

            def recv(self):
                if isinstance(answer, Exception):
                    raise answer
                return {**answer, "id": self.id} if isinstance(answer, dict) else answer

            def close(self):
                closed.append(1)
        with mock.patch.object(kcodex, "_CodexWs", Stall):
            self.assertEqual([t["id"] for t in self.srv.threads(NOW - 3600)], ["a"])
            self.assertEqual((self.srv.live, len(tries), len(closed)), (False, 1, 1))
            self.assertIsNotNone(self.srv.bad, "backed off")
            self.srv.threads(NOW - 3600)
            self.assertEqual(len(tries), 1, "not tried again before its time")

    def test_no_codex(self):
        with mock.patch.dict(os.environ, {"MYCENTER_CODEX_CLI": ""}), mock.patch("shutil.which", return_value=None):
            with self.assertRaises(kcodex.CodexError):
                self.srv.threads(0)


def answer(m, threads):
    if m.get("method") == "initialize":
        return {"jsonrpc": "2.0", "id": m["id"], "result": {"userAgent": "fake"}}
    if m.get("method") == "thread/list":
        return {"jsonrpc": "2.0", "id": m["id"], "result": {"data": threads, "nextCursor": None}}
    if "id" in m:
        return {"jsonrpc": "2.0", "id": m["id"], "error": {"message": "unknown"}}
    return None


def daemon(path, threads):
    """A stand-in for Codex's daemon: WebSocket on a unix socket, the same JSON-RPC."""
    srv = socket.socket(getattr(socket, "AF_UNIX"))
    srv.bind(path)
    srv.listen(4)
    done, conns = threading.Event(), []

    def serve(c):
        try:
            buf = b""
            while b"\r\n\r\n" not in buf:
                buf += c.recv(4096)
            key = next(x.split(b":", 1)[1].strip() for x in buf.split(b"\r\n") if x.lower().startswith(b"sec-websocket-key"))
            acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
            c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + acc + b"\r\n\r\n")
            buf = b""
            while not done.is_set():
                while len(buf) < 2:
                    got = c.recv(65536)
                    if not got:
                        return
                    buf += got
                n, i = buf[1] & 127, 2
                if n == 126:
                    n, i = struct.unpack(">H", buf[2:4])[0], 4
                while len(buf) < i + 4 + n:
                    buf += c.recv(65536)
                mask, data = buf[i:i + 4], buf[i + 4:i + 4 + n]
                buf = buf[i + 4 + n:]
                m = json.loads(bytes(b ^ mask[k % 4] for k, b in enumerate(data)))
                r = answer(m, threads)
                if r:
                    out = json.dumps(r).encode()
                    c.sendall(bytes([0x81]) + (bytes([len(out)]) if len(out) < 126 else bytes([126]) + struct.pack(">H", len(out))) + out)
        except OSError:
            pass
        finally:
            c.close()

    def loop():
        srv.settimeout(0.2)
        while not done.is_set():
            try:
                c, _ = srv.accept()
            except OSError:
                continue
            conns.append(c)
            threading.Thread(target=serve, args=(c,), daemon=True).start()
        srv.close()

    def stop():  # the daemon goes: its connections close
        done.set()
        for c in conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    threading.Thread(target=loop, daemon=True).start()
    return stop


def child():
    """A stand-in for `codex app-server` on stdio."""
    threads = json.loads(os.environ.get("FAKE_CODEX_THREADS") or "[]")
    for line in sys.stdin:
        r = answer(json.loads(line), threads)
        if r:
            sys.stdout.write(json.dumps(r) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        child()
    else:
        unittest.main()


class Helper(Base):
    """CX-13..CX-15: each agent's conversations to its own helper; Codex's helper with nothing of the user's; one gate
    per helper; no Teams text to Codex."""

    def setUp(self):
        super().setUp()
        from mycenter.services import modelgate
        modelgate._states.clear()  # ARCH-21 (#801): the gates as a fresh board has them, whatever ran before

    def test_after_a_closed_gate_elsewhere(self):
        """ARCH-21 (#801): these tests pass after a test of another module that closed the model's gate (its call timed out)."""
        r = subprocess.run([sys.executable, "-m", "unittest", "test_sessions.Handoff.test_run_and_fallback",
                            "test_codex.Helper.test_one_gate_each", "test_codex.Helper.test_recaps_never_mix"],
                           cwd=os.path.dirname(os.path.abspath(__file__)), capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])

    def test_the_command(self):
        """CX-14: nothing kept, nothing of the user's, its tools off, the prompt on stdin."""
        with mock.patch.object(connections.codex, "exe", return_value="/bin/codex"):
            args = connections.codex_cli.args("", "/tmp/x")
        for a in ("--ephemeral", "--ignore-user-config", "--ignore-rules", "--json", 'web_search="disabled"', 'approval_policy="never"',
                  "skills.include_instructions=false"):
            self.assertIn(a, args)
        self.assertEqual(args[args.index("-s") + 1], "read-only")
        self.assertEqual(args[-1], "-")
        for f in ("shell_tool", "unified_exec", "code_mode_host", "plugins", "apps", "browser_use", "computer_use", "multi_agent"):
            self.assertIn(f, [args[i + 1] for i, a in enumerate(args) if a == "--disable"])
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "t", "CODEX_HOME": "/h"}):
            env = connections.codex_cli.env()
        self.assertNotIn("CODEX_THREAD_ID", env)
        self.assertEqual(env["CODEX_HOME"], "/h")

    def fake(self, events, rc=0):
        p = os.path.join(self.d, "codex")
        with open(p, "w") as f:
            f.write("#!/bin/sh\ncat > " + shlex.quote(os.path.join(self.d, "stdin")) + "\n" +
                    "".join("echo " + shlex.quote(json.dumps(e)) + "\n" for e in events) + f"exit {rc}\n")
        os.chmod(p, 0o755)
        return p

    @unittest.skipIf(os.name == "nt", "a shell stand-in")
    def test_an_answer(self):
        ev = [{"type": "thread.started"}, {"type": "item.completed", "item": {"type": "error", "message": "Code Mode is unavailable"}},
              {"type": "item.completed", "item": {"type": "agent_message", "text": '{"items": []}'}},
              {"type": "turn.completed", "usage": {"input_tokens": 8000, "cached_input_tokens": 6000, "output_tokens": 20}}]
        rec = []
        with mock.patch.object(connections.codex, "exe", return_value=self.fake(ev)), \
                mock.patch("mycenter.services.usage.record", lambda p, d: rec.append((p, d))):
            got = connections.codex_cli.ask("secret prompt", "haiku", 30, purpose="recaps")
        self.assertEqual(got, ('{"items": []}', 0.0))
        with open(os.path.join(self.d, "stdin")) as f:
            self.assertEqual(f.read(), "secret prompt")  # SEC-5
        self.assertEqual(rec[0][0], "recaps")
        self.assertEqual(rec[0][1]["usage"], {"input_tokens": 2000, "output_tokens": 20, "cache_read_input_tokens": 6000})
        with self.assertRaises(RuntimeError):
            connections.codex_cli.ask("x", "", 30, fork_of="t1")  # no hand-off: it would write to the user's thread

    @unittest.skipIf(os.name == "nt", "a shell stand-in")
    def test_a_failure_says_why(self):
        ev = [{"type": "turn.failed", "error": {"message": "You've hit your usage limit"}}]
        with mock.patch.object(connections.codex, "exe", return_value=self.fake(ev, rc=1)):
            with self.assertRaises(RuntimeError) as x:
                connections.codex_cli.ask("x", "", 30)
        from mycenter.services import modelgate
        self.assertEqual(modelgate.kind_of(x.exception), "limit")

    def test_whose_helper(self):
        """CX-13: each agent's own; the shared jobs' by the setting, Codex only while on."""
        self.assertIs(agents.claude.helper(), connections.claude)
        for on, helper, want in ((True, "codex", connections.codex_cli), (False, "codex", connections.claude), (True, "claude", connections.claude)):
            c = cfg(on)
            c["helper"] = helper
            with mock.patch.object(config, "get", return_value=c), mock.patch.object(connections.codex, "exe", return_value="/bin/codex"):
                self.assertIs(agents.codex.helper(), connections.codex_cli if on else None)
                self.assertEqual(agents.codex.helper_reads, on)
                self.assertIs(agents.shared_helper(), want)

    def test_one_gate_each(self):
        """CX-14: Codex's limit does not stop Claude's calls; the strip says whose."""
        from mycenter.services import modelgate
        try:
            modelgate.failed(RuntimeError("usage limit reached"), gate="codex")
            self.assertFalse(modelgate.open_(gate="codex"))
            self.assertTrue(modelgate.open_(gate="claude"))
            self.assertEqual(modelgate.status()["agent"], "codex")
        finally:
            modelgate.ok("codex")

    def test_its_tail(self):
        p = self.write("t1", [(NOW - 90, *msg("user", "<environment_context>x</environment_context>")),
                              (NOW - 80, *msg("user", "Fix the README")),
                              (NOW - 70, "response_item", {"type": "function_call", "name": "exec_command", "call_id": "c1"}),
                              (NOW - 60, *msg("assistant", "Fixed it."))])
        from mycenter.sessions import tails
        self.assertEqual(tails.codex(p), "User: Fix the README\n\nCodex did: exec_command\n\nCodex: Fixed it.")

    def test_recaps_never_mix(self):
        """CX-13: a Codex session's recap goes to Codex's helper with its rollout; a Claude one to Claude's, never in one call."""
        from mycenter.board import recaps
        p = self.write("t1", [(NOW - 80, *msg("user", "Fix the README")), (NOW - 60, *msg("assistant", "Fixed it."))])
        saved = dict(recaps._pending)
        recaps._pending.clear()
        recaps._pending.update({"c1": {"sig": "s", "path": "/nope", "first": "a", "name": "A", "agent": "claude"},
                                "t1": {"sig": "s", "path": p, "first": "Fix", "name": "B", "agent": "codex"}})
        asked = {}
        def ask(who):
            def f(text, model, timeout, **kw):
                asked.setdefault(who, []).append(text)
                return json.dumps({"items": [{"id": 1, "task": "T", "done": "D", "next": "N", "waits": "none"}]}), 0.0
            return f
        try:
            with mock.patch.object(config, "get", return_value=cfg(True)), mock.patch.object(connections.codex, "exe", return_value="/bin/codex"), \
                    mock.patch.object(connections.claude, "ask", ask("claude")), mock.patch.object(connections.codex_cli, "ask", ask("codex")), \
                    mock.patch.object(recaps, "_save"):
                recaps.run_once()
                recaps.run_once()
        finally:
            recaps._pending.clear()
            recaps._pending.update(saved)
        self.assertEqual((len(asked["claude"]), len(asked["codex"])), (1, 1))
        self.assertIn("Fixed it.", asked["codex"][0])
        self.assertNotIn("Fixed it.", asked["claude"][0])

    def test_no_teams_to_codex(self):
        """CX-15 (the Codex part of the Teams rule): a Teams item is not queued for a Codex check; one queued before is dropped unasked."""
        from mycenter.board import checks
        teams = {"src": "teams", "kind": "Teams chat", "from": "A", "title": "t", "text": "secret"}
        mail = {"kind": "mail", "from": "B", "title": "m", "text": "hi"}
        from mycenter.agents import textgate
        c = cfg(True)
        c["helper"], c["text_to"] = "codex", TEAMS_RULE
        with mock.patch.object(config, "get", return_value=c):
            self.assertEqual(textgate.why_not("codex", teams), ("tg_agent", {"src": "Teams", "agents": "Claude"}))
            self.assertEqual(textgate.why_not("claude", teams)[0], "tg_noorg")  # SRC-12: Claude, once an organization is set
            self.assertIsNone(textgate.why_not("codex", mail))
        sent = []
        with mock.patch.object(config, "get", return_value=c), mock.patch.object(connections.codex, "exe", return_value="/bin/codex"), \
                mock.patch.dict(checks._pending, {"k1": teams, "k2": mail}, clear=True), mock.patch.dict(checks._cache, {}, clear=True), \
                mock.patch.object(checks, "settings", return_value=(True, "haiku")), mock.patch.object(checks, "_save", lambda: None), \
                mock.patch.object(connections.codex_cli, "ask", lambda text, *a, **k: (sent.append(text), ('{"items": []}', 0.0))[1]):
            checks.run_once()
            self.assertNotIn("k1", checks._pending)
        self.assertEqual(len(sent), 1)
        self.assertNotIn("secret", sent[0])
        self.assertIn("hi", sent[0])

    def test_teams_stays_with_claude_on_ask(self):
        """CX-15: Ask with a Teams item's text refuses a Codex session; a Claude one takes it."""
        from mycenter.board import asks
        cx = [{"agent": "codex", "entry": {"id": "t1"}, "tty": None, "host": "app", "status": "idle", "bg": []}]
        c = cfg(True)
        c["text_to"] = TEAMS_RULE
        with mock.patch.object(agents, "live_sessions", return_value=cx), mock.patch.object(connections.codex, "queue") as q, \
                mock.patch.object(config, "get", return_value=c):
            with self.assertRaises(i18n.UserError) as x:
                asks.ask_route([{"sid": "t1", "live": True, "tty": None}], "from Teams", sid="t1", about={"src": "teams"})
            self.assertEqual(x.exception.code, "tg_agent")
            q.assert_not_called()
            r = asks.ask_route([{"sid": "t1", "live": True, "tty": None}], "mail text", sid="t1")
            self.assertEqual((r.pop("assignment")["state"], r), ("sent", {"result": "queued", "sid": "t1"}))  # ASG-2

    def test_the_check_is_told_the_source(self):
        """CX-15: both callers of the Radar's check say where the item's text came from; a Teams one is not queued for Codex."""
        import inspect
        from mycenter.board import checks, views
        src = inspect.getsource(views)
        self.assertEqual(src.count("checks.verdict("), 2)
        self.assertTrue(all('"src":' in src[m.start():m.start() + 500] for m in re.finditer(r"checks\.verdict\(", src)))
        c = cfg(True)
        c["helper"], c["text_to"] = "codex", TEAMS_RULE
        with mock.patch.object(config, "get", return_value=c), mock.patch.object(connections.codex, "exe", return_value="/bin/codex"), \
                mock.patch.dict(checks._pending, {}, clear=True), mock.patch.object(checks, "consent", return_value="yes"), \
                mock.patch.object(checks, "settings", return_value=(True, "haiku")), mock.patch.object(checks, "_load"):
            checks.verdict("f:teams:1", "s", {"kind": "teams comment", "src": "teams", "text": "secret"})
            checks.verdict("m:1", "", {"kind": "mail", "src": "mail", "text": "hi"})
            self.assertEqual(list(checks._pending), [checks.key("m:1", "")])

    def test_no_hand_off_for_codex(self):
        from mycenter.board import sessionops
        cx = [{"agent": "codex", "entry": {"id": "t1"}, "tty": None, "host": "app", "status": "idle", "bg": []}]
        with mock.patch.object(agents, "live_sessions", return_value=cx):
            with self.assertRaises(i18n.UserError) as x:
                sessionops.handoff_start({"sid": "t1", "key": "ABC-1"}, "en")
        self.assertEqual(x.exception.code, "agent_cannot")

    def test_a_yes_for_each_helper(self):
        """CX-16: Claude's yes does not let the check send anything to Codex; Codex's own answer is kept beside it."""
        from mycenter.board import checks
        st = {"check_consent": "yes"}  # a board from before: one answer, Claude's
        c = cfg(True)
        saved = checks._state["consent"]
        try:
            with mock.patch.object(connections.codex, "exe", return_value="/bin/codex"), \
                    mock.patch("mycenter.sessions.actions.load_state", lambda: st), \
                    mock.patch("mycenter.sessions.actions.update_state", lambda f: f(st)), mock.patch.object(checks, "_wake"):
                checks._state["consent"] = None
                for helper, want in (("claude", "yes"), ("codex", "")):
                    c["helper"] = helper
                    with mock.patch.object(config, "get", return_value=c):
                        self.assertEqual(checks.consent(), want)
                c["helper"] = "codex"
                with mock.patch.object(config, "get", return_value=c):
                    checks.answer(True)
                    self.assertEqual(checks.consent(), "yes")
                self.assertEqual(st, {"check_consent": "yes", "check_consent_by": {"codex": "yes"}})
                checks._state["consent"] = None  # a new board reads both
                c["helper"] = "claude"
                with mock.patch.object(config, "get", return_value=c):
                    self.assertEqual(checks.consent(), "yes")
        finally:
            checks._state["consent"] = saved



class Tools(Base):
    """CX-17: the board's tools in a Codex thread know which session calls them: Codex names its thread in each call."""

    def test_the_tool_server_passes_the_thread(self):
        import importlib.util
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("mcp_board_cx", os.path.join(root, "mcp", "board.py"))
        client = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(client)
        got = []
        ask = lambda name, args, **kw: got.append((name, args, kw)) or "ok"
        meta = {"callId": "c", "x-codex-turn-metadata": {"thread_id": "t1", "session_id": "t1", "turn_id": "u"}}
        client.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "take_key", "arguments": {"key": "ABC-1"}, "_meta": meta}}, ask)
        client.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "take_key", "arguments": {"key": "ABC-1"}}}, ask)
        self.assertEqual(got, [("take_key", {"key": "ABC-1"}, {"session": "t1"}), ("take_key", {"key": "ABC-1"}, {})])

    def test_focus_in_a_codex_thread(self):  # MCP-9, CX-17
        from mycenter.board import mcptools
        from mycenter.sessions import focus
        live = [{"agent": "codex", "entry": {"id": "t1"}}, {"agent": "claude", "pid": 77, "entry": {"id": "c1"}}]
        with mock.patch.object(mcptools.views, "state", return_value={"live": live}), mock.patch.dict(focus._goals, clear=True):
            for sid in ("t1", "unknown"):
                mcptools.call("set_focus", {"session": sid, "pids": [77], "args": {"focus": "Read notes"}})
            focus.headlines(live, {})
            self.assertEqual([s["focus"] for s in live], ["Read notes", ""])
            focus.headlines([], {})
            self.assertFalse(focus._goals)

    def test_take_key_in_a_codex_thread(self):
        from mycenter.board import mcptools, sessionops
        cx = {"agent": "codex", "entry": {"id": "t1", "cwd": "/w"}, "pid": None, "tty": None, "host": "app", "status": "busy",
              "status_since": NOW, "bg": [], "link": "codex://threads/t1", "name": "Fix it"}
        cl = {"agent": "claude", "entry": {"id": "c1"}, "pid": 77, "tty": "/dev/ttys1", "status": "idle", "bg": []}
        self.assertIs(mcptools.caller([1, 2], [cl, cx], "t1"), cx)
        self.assertIs(mcptools.caller([77], [cl, cx], None), cl)
        self.assertIs(mcptools.caller([1], [cl, cx], "c1"), None)  # a name is taken only from another agent's thread
        with mock.patch("mycenter.board.views.state", return_value={"live": [cl, cx]}), mock.patch.object(sessionops, "link") as link:
            r = mcptools.call("take_key", {"pids": [5], "args": {"key": "ABC-1"}, "session": "t1"})
        link.assert_called_once_with({"sid": "t1", "key": "ABC-1"})
        self.assertIn("ABC-1 is now this session's task", r["text"])
        self.assertIn("in the ChatGPT app", mcptools.describe(cx, NOW))


class BothCopies(unittest.TestCase):
    """CX-18: the plugin in Claude Code and in Codex: one board, the newest of both copies, Update for both."""

    def setUp(self):
        self.d = tempfile.mkdtemp(dir=TMP)
        self.claude = os.path.join(self.d, "claude")  # a Claude home
        self.codex = os.path.join(self.d, "codex")  # a CODEX_HOME

    def put(self, home, v):
        root = os.path.join(home, "plugins", "cache", "mycenter", "mycenter", v)
        os.makedirs(os.path.join(root, ".claude-plugin"))
        with open(os.path.join(root, ".claude-plugin", "plugin.json"), "w") as f:
            json.dump({"version": v}, f)
        open(os.path.join(root, "server.py"), "w").close()
        return root

    def hook(self, root):
        import importlib.util
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("start_cx", os.path.join(here, "hooks", "start.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.ROOT, m.CACHE, m.CODEX_CACHE = root, os.path.join(self.claude, "plugins", "cache"), os.path.join(self.codex, "plugins", "cache")
        m.CACHES = (m.CACHE, m.CODEX_CACHE)
        m.PORT, m.DATA = 1, os.path.join(self.d, "data")  # never the user's board
        return m

    def test_the_hook_starts_the_newest_of_both(self):
        mine = self.put(self.claude, "0.5.1")
        theirs = self.put(self.codex, "0.5.2")
        m = self.hook(mine)
        self.assertEqual(m.newest(), theirs)  # a Claude session starts Codex's newer copy
        self.assertEqual(self.hook(theirs).newest(), theirs)
        same = self.put(self.claude, "0.5.2")
        self.assertEqual(self.hook(same).newest(), same)  # a tie: the hook's own
        self.assertEqual(self.hook(theirs).newest(), theirs)
        self.assertEqual(self.hook(self.d).newest(), self.d)  # a checkout runs itself
        self.assertEqual((m.copy_of(mine), m.copy_of(theirs), m.copy_of(self.d)), ("claude", "codex", None))

    def test_an_older_board_from_either_copy_is_replaced(self):
        old = self.put(self.codex, "0.5.1")
        new = self.put(self.claude, "0.5.2")
        m = self.hook(old)  # a Codex session with its old copy: the board from Codex's copy goes, Claude's newer comes
        up = iter([True, False])
        with mock.patch.object(m, "running", lambda: {"root": old, "pid": 4242, "home": "/x/.mc"}), \
                mock.patch.object(m.os, "kill") as kill, mock.patch.object(m, "listening", lambda: next(up, False)):
            self.assertEqual(m.replace_older(m.newest()), "/x/.mc")
        kill.assert_called_once()
        with mock.patch.object(m, "running", lambda: {"root": new, "pid": 4242, "home": "/x/.mc"}), mock.patch.object(m.os, "kill") as kill:
            self.assertIsNone(m.replace_older(m.newest()))  # the newest runs: stays
        kill.assert_not_called()
        gone = os.path.join(self.codex, "plugins", "cache", "mycenter", "mycenter", "0.5.0")  # a folder Codex deleted
        up = iter([True, False])
        with mock.patch.object(m, "running", lambda: {"root": gone, "pid": 4242, "home": "/x/.mc"}), \
                mock.patch.object(m.os, "kill") as kill, mock.patch.object(m, "listening", lambda: next(up, False)):
            self.assertEqual(m.replace_older(m.newest()), "/x/.mc")

    def test_spawn_leaves_the_sessions_variables(self):
        m = self.hook(self.put(self.codex, "0.5.1"))
        env = {"CODEX_THREAD_ID": "t", "CODEX_HOME": self.codex, "CLAUDE_CODE_ENTRYPOINT": "cli", "PATH": "/bin"}
        with mock.patch.dict(os.environ, env), mock.patch.object(m.subprocess, "Popen") as po:
            m.spawn(os.path.join(self.d, "h"), m.ROOT)
        got = po.call_args.kwargs["env"]
        self.assertEqual((got.get("CODEX_HOME"), "CODEX_THREAD_ID" in got, "CLAUDE_CODE_ENTRYPOINT" in got), (self.codex, False, False))
        self.assertEqual(po.call_args.kwargs["cwd"], m.ROOT)

    def test_the_board_sees_both_copies(self):
        from mycenter.board import update
        mine = self.put(self.claude, "0.5.1")
        theirs = self.put(self.codex, "0.5.3")
        self.assertEqual(update.newest_installed(self.claude, self.codex), ("0.5.3", theirs))
        self.assertEqual(update.info_kind(theirs, self.claude, self.codex), "plugin")
        self.assertEqual(update.info_kind(mine, self.claude, self.codex), "plugin")
        self.assertEqual(update.newest_installed(self.claude), ("0.5.1", mine))  # a Claude home alone: that copy

    def toml(self, text):
        os.makedirs(self.codex, exist_ok=True)
        with open(os.path.join(self.codex, "config.toml"), "w") as f:
            f.write(text)

    def test_codex_marketplace(self):
        from mycenter.board import update
        self.assertEqual(update.codex_market(self.codex), {"installed": False, "git": False})
        self.toml('model = "x"\n[marketplaces.mycenter]\nsource_type = "git"\nsource = "https://github.com/fishinitself/mycenter.git"\n'
                  'ref = "release"\n\n[plugins."mycenter@mycenter"]\nenabled = true\n')
        self.assertEqual(update.codex_market(self.codex), {"installed": True, "git": True, "repo": "fishinitself/mycenter", "ref": "release"})
        self.assertEqual(update.channel(self.claude, self.codex), "fishinitself/mycenter@release")  # Claude has none

    def test_update_updates_each_copy(self):
        from mycenter.board import update
        calls = []
        ok = lambda args, **kw: calls.append(args[1:]) or mock.Mock(returncode=0, stdout="", stderr="")
        self.toml('[marketplaces.mycenter]\nsource_type = "git"\nsource = "https://github.com/fishinitself/mycenter.git"\n[plugins."mycenter@mycenter"]\n')
        with mock.patch.object(update, "restart", return_value={"result": "restarting"}), \
                mock.patch.object(connections.codex, "exe", return_value="/bin/codex"):
            update.download(None, ok, self.claude, self.codex)  # Codex only
            self.assertEqual(calls, [["plugin", "marketplace", "upgrade", "mycenter"], ["plugin", "add", "mycenter@mycenter"]])
            os.makedirs(os.path.join(self.claude, "plugins"))
            with open(os.path.join(self.claude, "plugins", "known_marketplaces.json"), "w") as f:
                json.dump({"mycenter": {}}, f)
            self.toml('[marketplaces.mycenter]\nsource_type = "local"\nsource = "/src"\n[plugins."mycenter@mycenter"]\n')
            calls.clear()
            update.download(None, ok, self.claude, self.codex)  # both; a local marketplace has nothing to fetch
            self.assertEqual(calls, [["plugin", "marketplace", "update", "mycenter"], ["plugin", "update", "mycenter@mycenter"],
                                     ["plugin", "add", "mycenter@mycenter"]])
class LoginStart(unittest.TestCase):
    """CX-19: the board starts at login with no agent: a LaunchAgent the setting writes and removes (macOS)."""

    def setUp(self):
        from mycenter.board import login
        self.l = login
        self.home = tempfile.mkdtemp(dir=TMP)
        self.path = login.plist_path(self.home)

    def tearDown(self):
        if os.path.exists(self.l.launcher_path()):
            os.remove(self.l.launcher_path())

    def test_on_and_off(self):
        import plistlib
        self.assertEqual(self.l.sync({"login_start": True}, "linux", self.home), "off")  # macOS only
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.l.sync({}, "darwin", self.home), "off")  # off by default
        self.assertEqual(self.l.sync({"login_start": True}, "darwin", self.home), "on")
        with open(self.path, "rb") as f:
            p = plistlib.load(f)
        self.assertEqual((p["Label"], p["RunAtLoad"], "KeepAlive" in p), ("mycenter.board", True, False))
        self.assertEqual(p["ProgramArguments"], [sys.executable, self.l.launcher_path()])
        self.assertEqual(p["EnvironmentVariables"]["MYCENTER_HOME"], config.DATA)
        self.assertIn("PATH", p["EnvironmentVariables"])
        with mock.patch.object(self.l.os.path, "isdir", lambda d: d != "/nowhere"):
            got = self.l._path(os.pathsep.join(["/my/bin", "/Users/x/.claude/rm-guard/1", "/nowhere", "/my/bin", "/private/tmp/t"])).split(os.pathsep)
        self.assertEqual(got[:2], ["/my/bin", "/opt/homebrew/bin"])  # once; a session's, a temporary and a missing one left out
        self.assertEqual(len(got), 7)
        with open(self.l.launcher_path()) as f:
            compile(f.read(), "launcher", "exec")
        self.assertEqual(self.l.sync({"login_start": False}, "darwin", self.home), "off")
        self.assertFalse(os.path.exists(self.path) or os.path.exists(self.l.launcher_path()))

    def test_another_boards_agent_stays(self):
        import plistlib
        os.makedirs(os.path.dirname(self.path))
        theirs = plistlib.dumps({"Label": "mycenter.board", "EnvironmentVariables": {"MYCENTER_HOME": "/Users/x/.mycenter"}})
        with open(self.path, "wb") as f:
            f.write(theirs)
        self.assertEqual(self.l.sync({}, "darwin", self.home), "other")
        self.assertEqual(self.l.sync({"login_start": True}, "darwin", self.home), "other")
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), theirs)

    def test_the_launcher_runs_the_newest(self):
        d = tempfile.mkdtemp(dir=TMP)
        claude, codex = os.path.join(d, "cc"), os.path.join(d, "cx")
        for cache, v in ((claude, "0.5.7"), (os.path.join(codex, "plugins", "cache"), "0.5.10"), (claude, "0.5.9")):
            root = os.path.join(cache, "mycenter", "mycenter", v)
            os.makedirs(os.path.join(root, "hooks"))
            os.makedirs(os.path.join(root, ".claude-plugin"))
            open(os.path.join(root, "hooks", "start.py"), "w").close()
            with open(os.path.join(root, ".claude-plugin", "plugin.json"), "w") as f:
                json.dump({"version": v}, f)
        ran = []
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_PLUGIN_CACHE_DIR": claude, "CODEX_HOME": codex}), \
                mock.patch.object(os, "execv", lambda exe, args: ran.append(args)):
            exec(compile(self.l.LAUNCHER % None, "launcher", "exec"), {"__name__": "__main__"})
        self.assertEqual(ran[0][1:], [os.path.join(codex, "plugins", "cache", "mycenter", "mycenter", "0.5.10", "hooks", "start.py"), "--login"])

    def test_login_starts_whatever_autostart_says(self):
        import importlib.util
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("start_login", os.path.join(here, "hooks", "start.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.PORT, m.DATA = 1, os.path.join(self.home, "data")
        for argv, started in ((["start.py"], False), (["start.py", "--login"], True)):
            with mock.patch.object(m, "listening", lambda: False), mock.patch.object(m, "autostart", lambda: False), \
                    mock.patch.object(m, "spawn") as sp, mock.patch.object(m.sys, "argv", argv):
                m.main()
            self.assertEqual(sp.called, started)


class ForAgents(unittest.TestCase):
    """CX-20: the docs and the first setup are for both agents."""

    def test_a_first_setup_counts_codex_folders(self):
        from mycenter.board import configure
        from mycenter.sessions import codexlog
        home = tempfile.mkdtemp(dir=TMP)
        repo = os.path.join(home, "work", "app")
        os.makedirs(os.path.join(repo, ".git"))
        day = os.path.join(home, "cx", "sessions", "2026", "12", "18")
        os.makedirs(day)
        metas = [{"cwd": repo, "originator": "codex_cli_rs"}, {"cwd": repo, "originator": "Codex Desktop"},
                 {"cwd": repo, "originator": "mycenter-board"}, {"cwd": repo, "parent_thread_id": "p"}, {"cwd": "/nowhere"},
                 {"cwd": repo, "originator": "Claude Code"}]  # #492: run for a Claude session
        for n, m in enumerate(metas):
            with open(os.path.join(day, f"rollout-2026-12-18T10-00-0{n}-x{n}.jsonl"), "w") as f:
                f.write(json.dumps({"type": "session_meta", "payload": m}) + "\n" + json.dumps({"type": "event_msg"}) + "\n")
        with open(os.path.join(day, "rollout-broken.jsonl"), "w") as f:
            f.write("{not json")
        self.assertEqual(dict(codexlog.past_folders(os.path.join(home, "cx"))), {repo: 2, "/nowhere": 1})
        with mock.patch.object(connections.codex, "home", return_value=os.path.join(home, "cx")), \
                mock.patch.object(configure.base.INDEX, "entries", {}), mock.patch.object(configure.subprocess, "run", side_effect=OSError):
            got = configure.discover()
        self.assertEqual([r["sessions"] for r in got["repositories"] if r["path"].endswith(os.path.join("work", "app"))], [2])
        self.assertIn("codex", got["tools"])

    def test_the_readme_installs_both(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        for words in ("/plugin install mycenter@mycenter", "codex plugin add mycenter@mycenter", "$mycenter:onboard",
                      "codex plugin marketplace upgrade mycenter"):
            self.assertIn(words, readme)
        self.assertNotIn("Run many Claude Code sessions", readme)
class Blind(Base):
    """AG-10 (#766): Codex not answering is no news: its last list stands in, marked stale, and the agent says its
    list is not known; past KEEP the list is empty but still not known; an answer ends it."""

    def test_a_failed_ask_keeps_the_last_list(self):
        t = {"id": "t9", "cwd": "/w", "updatedAt": NOW - 60, "createdAt": NOW - 600, "status": {"type": "active", "activeFlags": []},
             "originator": "Codex Desktop", "name": "Draft"}
        mod = sys.modules["mycenter.agents.codex"]
        answers = [[t], kcodex.CodexError("down"), kcodex.CodexError("down"), [t]]
        def threads(since):
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        clock = [NOW]
        look = lambda: [(s["entry"]["id"], s["status"], bool(s.get("stale"))) for s in agents.codex.live_sessions(None)]
        with mock.patch.object(agents.codex, "on", return_value=True), \
                mock.patch.object(connections.codex, "threads", side_effect=threads), \
                mock.patch.object(mod.codexlog, "cli_ttys", return_value=[]), \
                mock.patch.object(codexlog.LOG, "update", return_value=None), \
                mock.patch.object(mod.time, "time", side_effect=lambda: clock[0]), \
                mock.patch("mycenter.sessions.actions.load_state", lambda: {}):
            self.assertEqual((look(), agents.codex.blind()), ([("t9", "busy", False)], False))
            clock[0] += mod.LIST_TTL + 1
            self.assertEqual((look(), agents.codex.blind(), agents.blind()), ([("t9", "busy", True)], True, frozenset({"codex"})))
            clock[0] += mod.KEEP + 1
            self.assertEqual((look(), agents.codex.blind()), ([], True), "past KEEP: none shown, still not known")
            clock[0] += mod.LIST_TTL + 1
            self.assertEqual((look(), agents.codex.blind()), ([("t9", "busy", False)], False))


class LeftThreads(Base):
    """CX-21: a Codex thread in the ChatGPT app taken off the board stays off until its next turn."""

    def test_left_until_the_next_turn(self):
        t = {"id": "t9", "cwd": "/w", "updatedAt": NOW - 60, "createdAt": NOW - 600, "status": {"type": "notLoaded"},
             "originator": "Codex Desktop", "name": "Draft"}
        st = {"codex_left": {"t9": NOW - 30}}
        with mock.patch.object(agents.codex, "on", return_value=True), \
                mock.patch.object(agents.codex, "_look", return_value=([t], [], False)), \
                mock.patch.object(codexlog.LOG, "update", return_value=None), \
                mock.patch("mycenter.sessions.actions.load_state", lambda: st):
            self.assertEqual(agents.codex.live_sessions(None), [])
            t["updatedAt"] = NOW  # a new turn
            self.assertEqual([s["entry"]["id"] for s in agents.codex.live_sessions(None)], ["t9"])


class Colors(Base):
    """#438: the board keeps a Codex session's color (Codex has none): on its card, its terminal tab and its archive card."""

    def test_the_same_color_as_the_page(self):
        codex = sys.modules["mycenter.agents.codex"]  # the module: agents.codex is its agent
        # the page's colorOf gives these too (browser_smoke.mjs, S-3): the card, the tab and the archive agree
        self.assertEqual([codex.fallback_color(x) for x in ("01a299fe-d811", "01a299fe-d812", "")], ["red", "blue", "red"])
        self.assertEqual(list(codex.FALLBACK), list(config.DEFAULTS["colors"]))

    def test_chosen_on_the_board_and_painted(self):
        from mycenter.board import sessionops
        t = {"id": "t9", "cwd": "/w", "updatedAt": NOW - 60, "createdAt": NOW - 600, "status": {"type": "notLoaded"},
             "originator": "Codex Desktop", "name": "Draft"}
        st: dict = {}
        look = lambda: agents.codex.live_sessions(None)[0]["entry"]["color"]
        with mock.patch.object(agents.codex, "on", return_value=True), \
                mock.patch.object(agents.codex, "_look", return_value=([t], [], False)), \
                mock.patch.object(codexlog.LOG, "update", return_value=None), \
                mock.patch("mycenter.sessions.actions.load_state", lambda: st), \
                mock.patch("mycenter.sessions.actions.update_state", lambda fn: fn(st)):
            self.assertEqual(look(), sys.modules["mycenter.agents.codex"].fallback_color("t9"))
            live = agents.codex.live_sessions(None)
            with mock.patch.object(agents, "live_sessions", return_value=live), \
                    mock.patch("mycenter.sessions.actions.queue_commands") as q:
                sessionops.props({"sid": "t9", "color": "green"})
            q.assert_not_called()  # nothing typed into Codex
            self.assertEqual((st["codex_colors"], look()), ({"t9": "green"}, "green"))
        for host in ("term", "app", "other"):
            self.assertIn("color", agents.codex.capabilities(host))
        from mycenter.sessions import actions
        with mock.patch.object(actions, "set_tab_color") as paint, mock.patch.object(actions, "config", return_value={}):
            actions._tab_colors.clear()
            actions.sync_tab_colors({"t9": {"agent": "codex", "tty": "/dev/ttys031", "entry": {"id": "t9", "color": "green"}}})
        paint.assert_called_once_with("/dev/ttys031", "green")


class ClosedOnAQuestion(Base):
    """CX-24 (#425): a command line thread waiting on a question with no terminal: resume it or take it off."""

    def orphan(self):
        p = self.write("t9", [])
        got, _ = self.live([thread("t9", p, origin="codex-tui", status={"type": "active", "activeFlags": ["waitingOnApproval"]})], ttys=[])
        self.assertEqual(len(got), 1)
        return got[0]

    def test_marked_and_in_your_turn(self):
        from mycenter.sessions import core
        s = self.orphan()
        self.assertTrue(s["orphan"])
        self.assertEqual((s["host"], s["tty"], s["waiting_for"]), ("other", None, None))
        self.assertEqual(core.classify(s), ("me", {"code": "noterm"}))
        self.assertEqual(agents.codex.capabilities("other"), frozenset({"resume", "rename", "leave", "color"}))

    def test_a_terminal_that_answers_is_no_orphan(self):
        p = self.write("t8", [])
        got, _ = self.live([thread("t8", p, origin="codex-tui", status={"type": "active", "activeFlags": ["waitingOnApproval"]})],
                           ttys=[(8, "/dev/ttys008", "/w/repo", NOW - 60, "codex")])
        self.assertNotIn("orphan", got[0])
        self.assertEqual(got[0]["waiting_for"], "permission")

    def test_resume_allowed_and_close_leaves(self):
        from mycenter.board import base as bbase, sessionops
        from mycenter.settings import i18n
        s = self.orphan()
        with mock.patch.object(sessionops, "resume_session") as r, mock.patch.object(sessionops.repos, "gone_dir", return_value=None):
            with mock.patch.object(bbase, "find_live", return_value=s):
                self.assertEqual(sessionops.resume({"sid": "t9"}), {"ok": True})
            r.assert_called_once()
            plain = {k: v for k, v in s.items() if k != "orphan"}
            with mock.patch.object(bbase, "find_live", return_value=plain), self.assertRaises(i18n.UserError):
                sessionops.resume({"sid": "t9"})  # a live session with a terminal is gone to, not resumed
        with mock.patch.object(bbase, "find_live", return_value=s), mock.patch.object(agents.codex, "leave") as lv, \
                mock.patch.object(sessionops, "closed_here"):
            self.assertEqual(sessionops.close_session({"sid": "t9"}), {"result": "ok: app"})
        lv.assert_called_once_with("t9")
