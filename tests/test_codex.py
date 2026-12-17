"""CX-1..CX-7 (#263): Codex's sessions on the board, read only. Nothing here needs the codex command or Codex's own
files: the app-server is a stand-in (a child on stdio, a daemon on a unix socket), the rollouts are written here."""
import base64, copy, hashlib, json, os, shlex, socket, struct, sys, tempfile, threading, time, unittest
from datetime import datetime
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter import agents
from mycenter.services import connections
from mycenter.sessions import codexlog
from mycenter.settings import config, i18n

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


def cfg(on=True, hours=8):
    c = copy.deepcopy(config.DEFAULTS)
    c["codex"] = {"on": on, "live_hours": hours}
    return c


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(dir=TMP)
        agents.codex._cache = (0.0, [], [], False)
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

    def test_the_window_for_app_threads(self):
        """CX-6: the app's threads are asked for since live_hours ago."""
        _, th = self.live([], hours=3)
        since = th.call_args[0][0]
        self.assertAlmostEqual(since, time.time() - 3 * 3600, delta=30)


class ReadOnly(Base):
    def test_what_it_can_do(self):
        """CX-7: go to it, give it a text, start and resume; no rename, color, model, compact or close; no helper model."""
        for host in ("app", "term", "other"):
            self.assertFalse(agents.codex.capabilities(host) & {"rename", "color", "model", "compact", "close", "leave"})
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
            self.assertEqual(r, {"result": "queued", "sid": "t1"})
            q.assert_called_once_with("t1", "go on")
            app.assert_not_called()
            with mock.patch.object(connections.codex, "queue") as q:  # CARD-6: the reply box goes the same way
                self.assertEqual(asks.reply({"sid": "t1", "text": "yes"}), {"result": "queued", "sid": "t1"})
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
        with mock.patch.object(connections.codex, "queue", side_effect=connections.CodexError("no such thread")):
            with self.assertRaises(i18n.UserError) as x:
                agents.codex.send("t1", ["hi"])
        self.assertEqual(x.exception.code, "codex_queue")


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

    def ready(self, plugin=True, trust="trusted", agent="codex"):
        c = cfg(True)
        c["agent"] = agent
        agents.codex._ready = (0.0, False)
        with mock.patch.object(config, "get", return_value=c), mock.patch.object(connections.codex, "exe", return_value="/bin/codex"), \
                mock.patch.object(agents.codex, "plugin_root", return_value="/p/mycenter/0.5.50" if plugin else None), \
                mock.patch.object(connections.codex, "call", return_value=self.hooks(trust)):
            return agents.setup()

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
            self.assertEqual(power.power_off(), 1)
        self.assertEqual(st["power_off"]["sessions"], ["cl1"])
        self.assertEqual([c.args[0]["entry"]["id"] for c in close.call_args_list], ["cl1"])

    def test_close_and_properties(self):
        from mycenter.board import asks, sessionops
        cx, cxa, cl = self.sessions()
        for s in (cx, cxa):
            with mock.patch.object(agents, "live_sessions", return_value=[cx, cxa, cl]), \
                    mock.patch("mycenter.sessions.actions.send_exit") as ex, mock.patch("mycenter.sessions.actions.queue_commands") as q:
                for call in (lambda: sessionops.close_session({"sid": s["entry"]["id"]}),
                             lambda: sessionops.props({"sid": s["entry"]["id"], "name": "x"}),
                             lambda: sessionops.props({"sid": s["entry"]["id"], "compact": True})):
                    with self.assertRaises(i18n.UserError) as x:
                        call()
                    self.assertEqual(x.exception.code, "agent_cannot")
            ex.assert_not_called()
            q.assert_not_called()
        with mock.patch.object(agents, "live_sessions", return_value=[cx, cxa, cl]):
            got = asks._pick([{"sid": "cx1", "live": True}, {"sid": "cl1", "live": True}], None)
        self.assertEqual(got["sid"], "cx1")  # CX-8: a Codex session takes a text now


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
            f.write(f"#!/bin/sh\nexec {sys.executable} {os.path.abspath(__file__)} child \"$@\"\n")
        os.chmod(fake, 0o755)
        os.environ["FAKE_CODEX_THREADS"] = json.dumps(self.threads)
        self.srv = connections.CodexServer()
        self.env = mock.patch.dict(os.environ, {"CODEX_HOME": self.home, "MYCENTER_CODEX_CLI": fake})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.srv.close)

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

    def test_no_codex(self):
        with mock.patch.dict(os.environ, {"MYCENTER_CODEX_CLI": ""}), mock.patch("shutil.which", return_value=None):
            with self.assertRaises(connections.CodexError):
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
