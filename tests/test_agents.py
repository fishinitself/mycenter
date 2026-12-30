"""AG-1..AG-4 (#261): the agent layer. The board reaches an agent's sessions only through mycenter/agents; Claude is the
first provider and the board behaves as before."""
import os, re, time, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter import agents
from mycenter.agents import base
from mycenter.sessions import actions, appstore, core

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# AG-4: what only an agent's provider (mycenter/agents) or the sessions' own code (mycenter/sessions) may call
CLAUDE_ONLY = re.compile(r"\bcore\.live_sessions\(|\bactions\.(launch|queue_commands|in_app|app_resume|app_new|_launch)\("
                         r"|\bappstore\.|\bconnections\.claude\.|import[^\n]*\bappstore\b"
                         r"|[\"']/(rename|color|compact|model|effort|exit)\b")  # Claude Code's own commands


class Layer(unittest.TestCase):
    def test_every_session_says_its_agent(self):
        """AG-1: the sessions of every agent, each with its agent; Claude's come from Claude Code's registry as before."""
        live = [{"entry": {"id": "s1"}, "host": "term"}]
        with mock.patch.object(core, "live_sessions", return_value=live) as ls:
            got = agents.live_sessions("idx")
        ls.assert_called_once_with("idx")
        self.assertEqual([(s["entry"]["id"], s["agent"]) for s in got], [("s1", "claude")])
        self.assertIs(agents.of(got[0]), agents.claude)
        self.assertIs(agents.of({"agent": "nobody"}), agents.claude)

    def test_claude_does_what_it_did(self):
        """AG-1: the provider calls the sessions' code it replaced, with the same arguments."""
        c = agents.claude
        with mock.patch.object(actions, "launch", return_value="sid-1") as la:
            self.assertEqual(c.launch("/w", name="n", prompt="p", resume=None, model="opus"), "sid-1")
        la.assert_called_once_with("/w", name="n", prompt="p", resume=None, fork=False, session_id=None, model="opus", effort=None, color=None)
        with mock.patch.object(actions, "queue_commands") as q:
            c.send("s1", ["/compact"])
        q.assert_called_once_with("s1", ["/compact"])
        with mock.patch.object(actions, "in_app", return_value=True):
            self.assertTrue(c.in_app())
        with mock.patch.object(appstore, "forget") as f, mock.patch.object(appstore, "wait_open", return_value=False) as w:
            c.leave("s2")
            self.assertFalse(c.wait_open("s2", 5.0))
        f.assert_called_once_with("s2")
        w.assert_called_once_with("s2", 5.0, timeout=20)

    def test_capabilities_per_host(self):
        """AG-3: what a session allows depends on its agent and its host; every one is a known action."""
        c = agents.claude
        for host in ("term", "app", "other"):
            self.assertLessEqual(c.capabilities(host), base.CAPABILITIES)
        self.assertIn("send", c.capabilities("term"))
        self.assertNotIn("send", c.capabilities("app"))  # S-20: nothing can be typed into an app session
        self.assertIn("leave", c.capabilities("app"))
        self.assertNotIn("close", c.capabilities("other"))
        for host in ("term", "app", "other"):  # AG-3 (#627): a hand-off forks Claude's conversation, wherever it runs
            self.assertIn("handover", c.capabilities(host))
        self.assertIn("handover", c.closed_capabilities())
        self.assertFalse(any("handover" in agents.codex.capabilities(h) for h in ("term", "app")) or "handover" in agents.codex.closed_capabilities())

    def test_the_helper_model_is_apart(self):
        """AG-2: the helper model (recaps, checks, hand-offs) is not the agent that works."""
        from mycenter.services import connections
        self.assertTrue(hasattr(connections.helper, "ask"))
        self.assertFalse(isinstance(connections.helper, base.Agent))

    def test_the_board_reaches_agents_only_through_the_layer(self):
        """ARCH-5, AG-4: no Claude-specific call outside mycenter/agents and mycenter/sessions (main: 38 of them)."""
        bad = []
        for d in ("mycenter/board", "mycenter/sources", "mycenter/rules", "mycenter/settings"):
            for f in sorted(os.listdir(os.path.join(ROOT, d))):
                if f.endswith(".py"):
                    with open(os.path.join(ROOT, d, f), encoding="utf-8") as fh:
                        bad += [f"{d}/{f}: {m.group(0)}" for m in CLAUDE_ONLY.finditer(fh.read())]
        with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as fh:
            bad += [f"server.py: {m.group(0)}" for m in CLAUDE_ONLY.finditer(fh.read())]
        self.assertEqual(bad, [], "reach the agent through mycenter.agents (AG-4)")


class ClaudeActions(unittest.TestCase):
    """AG-7 (#332): what Claude does on its hosts, each through its provider: a name, a color and a model typed into its tab,
    a fork, the tab brought forward, a text for an app session at the end of its turn (the matrix found them untested)."""

    def test_color_model_fork_focus_send_later(self):
        from mycenter.board import asks, sessionops
        term = {"agent": "claude", "entry": {"id": "c1", "cwd": TMP}, "pid": 1, "tty": "/dev/ttys001", "host": "term", "status": "idle", "bg": []}
        app = {"agent": "claude", "entry": {"id": "c2", "cwd": TMP}, "pid": None, "tty": None, "host": "app", "status": "busy", "bg": []}
        with mock.patch.object(agents, "live_sessions", return_value=[term, app]), \
                mock.patch.object(actions, "queue_commands") as q, mock.patch.object(actions, "enqueue") as e, \
                mock.patch.object(actions, "focus", return_value="ok") as foc, \
                mock.patch.dict(asks._stop_hook, {"c2": 1}):
            sessionops.props({"sid": "c1", "name": "Fix", "color": "red", "model": "opus"})
            self.assertEqual(agents.claude.focus(term), "ok")
            r = asks.queue_for_app("c2", "go on")
            self.assertEqual((r.pop("assignment")["state"], r), ("queued", {"result": "queued_app", "sid": "c2"}))  # ASG-1
        self.assertEqual(q.call_args_list[0].args, ("c1", ["/rename Fix", "/color red", "/model opus"]))
        self.assertEqual(e.call_args.args[1:3], ("c2", ["go on"]))  # ASG-15: in the write that records it
        foc.assert_called_once_with("/dev/ttys001")
        with mock.patch.object(actions, "launch", return_value="sid-2") as la:
            agents.claude.launch(TMP, resume="c1", fork=True)
        self.assertTrue(la.call_args.kwargs["fork"])


class Fake(base.Agent):
    """A second agent, as Codex will be: the board must send its sessions' work to it, not to Claude."""
    name, label = "fake", "Fake"

    def __init__(self):
        self.calls = []

    def live_sessions(self, index):
        return [{"entry": {"id": "f1", "cwd": TMP}, "pid": None, "tty": "/dev/ttys099", "host": "term", "status": "idle",
                 "registry_cwd": TMP, "name": "fake one"}]

    def capabilities(self, host):
        return frozenset({"send", "rename"})

    def launch(self, cwd, **kw):
        self.calls.append(("launch", kw.get("resume")))

    def send(self, sid, texts):
        self.calls.append(("send", sid, tuple(texts)))

    def change(self, sid, **kw):
        self.calls.append(("change", sid, kw.get("name")))
        return ["renamed"]

    def leave(self, sid):
        self.calls.append(("leave", sid))


class SecondAgent(unittest.TestCase):
    """AG-1: an operation on a session goes to that session's agent (main: every one went to Claude)."""

    def test_its_sessions_work_goes_to_it(self):
        from mycenter.board import base as bbase, sessionops
        fake = Fake()
        with mock.patch.dict(agents.AGENTS, {"fake": fake}), mock.patch.object(core, "live_sessions", return_value=[]), \
                mock.patch.object(actions, "queue_commands") as claude_q, mock.patch.object(appstore, "forget") as claude_forget:
            live = agents.live_sessions(bbase.INDEX)
            self.assertEqual([(s["entry"]["id"], s["agent"]) for s in live], [("f1", "fake")])
            self.assertIs(bbase.agent_of("f1"), fake)
            self.assertEqual(sessionops.props({"sid": "f1", "name": "new name"}), {"queued": ["renamed"]})
            sessionops.close_in_app("f1")
            bbase.agent_of("f1").send("f1", ["hello"])
        self.assertEqual(fake.calls, [("change", "f1", "new name"), ("leave", "f1"), ("send", "f1", ("hello",))])
        claude_q.assert_not_called()
        claude_forget.assert_not_called()

    def test_the_page_gets_what_each_session_allows(self):
        """AG-3: the state carries each session's capabilities; Claude's agree with what the page does today: Close for a
        tab (close) or an app session (leave), text typed into a tab (send) but not into the app."""
        from mycenter.board import views
        fake = Fake()
        claude_live = [{"entry": {"id": "c1"}, "pid": 1, "tty": "/dev/ttys001", "host": "term", "status": "idle", "registry_cwd": TMP},
                       {"entry": {"id": "c2"}, "pid": None, "tty": None, "host": "app", "status": "idle", "registry_cwd": TMP}]
        with mock.patch.dict(agents.AGENTS, {"fake": fake}), mock.patch.object(core, "live_sessions", return_value=claude_live):
            st = views.state()
        caps = {s["entry"]["id"]: set(s["caps"]) for s in st["live"]}
        self.assertEqual(caps["f1"], {"send", "rename"})
        self.assertTrue({"close", "send"} <= caps["c1"])
        self.assertIn("leave", caps["c2"])
        self.assertNotIn("send", caps["c2"])


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()


class Exceptions(unittest.TestCase):
    """AG-0: what one agent cannot do and another can is named in AG-0's exceptions, with its reason; a capability
    gained or lost changes the spec too."""

    def test_every_gap_is_named(self):
        from mycenter import agents
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "docs", "rules.md"), encoding="utf-8") as f:
            rules = f.read()
        m = re.search(r"\nAG-0\. (.*?)\nAG-1\.", rules, re.S)
        self.assertTrue(m, "AG-0 is in the spec")
        ag0 = " ".join(m.group(1).split())
        words = {"color": "color", "model": "model", "compact": "compact", "send_later": None, "fork": None,
                 "close": "Close all", "leave": None, "handover": "`handoff`"}  # None: a host's way, not the agent's (an app has no tab)
        for host in ("term", "app"):
            gap = agents.claude.capabilities(host) - agents.codex.capabilities(host)
            for cap in sorted(gap):
                self.assertIn(cap, words, f"{host}: Codex cannot {cap}; name it in AG-0's exceptions")
                if words[cap]:
                    self.assertIn(words[cap], ag0, f"{host}: Codex cannot {cap}: AG-0 does not say so")
        for n in ("CX-13", "CX-15", "CX-21"):
            self.assertIn(n, ag0)


class OwnAgent(unittest.TestCase):
    """AG-1, AG-8 (#427): a session keeps its own agent; the agent for new work is only for new work."""

    def test_a_closed_claude_session_resumes_with_claude_while_codex_takes_new_work(self):
        from mycenter.board import base, sessionops
        e = mock.Mock(cwd="/w/repo", title="t", ai_title=None, model=None, effort=None, path="/p", agent=None)
        with mock.patch.object(agents, "default", return_value=agents.codex), \
                mock.patch.object(base, "find_live", return_value=None), \
                mock.patch.dict(base.INDEX.entries, {"c1": e}), \
                mock.patch.object(sessionops.repos, "gone_dir", return_value=None), \
                mock.patch.object(sessionops.actions, "load_state", return_value={}), \
                mock.patch.object(agents.claude, "in_app", return_value=False), \
                mock.patch.object(agents.claude, "launch") as cl, mock.patch.object(agents.codex, "launch") as cx:
            self.assertIs(agents.of({"agent": None}), agents.claude)
            self.assertIs(base.agent_of("c1"), agents.claude)
            sessionops.resume_session("c1")
            sessionops.resume_session("c1", fork=True)
        self.assertEqual(cl.call_count, 2)
        cx.assert_not_called()

    def test_the_header_switch_sets_the_same_setting(self):
        from mycenter.board import configure
        from mycenter.settings import confgate, i18n
        with mock.patch.object(confgate, "patch") as p:
            configure.set_agent("codex")
        p.assert_called_once()
        self.assertEqual(p.call_args[0][0], {"agent": "codex"})
        self.assertEqual(p.call_args[1].get("who"), "settings")
        with mock.patch.object(confgate, "patch") as p, self.assertRaises(i18n.UserError):
            configure.set_agent("nobody")
        p.assert_not_called()


class HandOver(unittest.TestCase):
    """AG-8 (#431): a new session of the agent asked for; only one that is on; else the agent for new work."""

    def call(self, **b):
        from mycenter.board import sessionops
        with mock.patch.object(agents.claude, "launch", return_value="c") as cl, mock.patch.object(agents.codex, "launch", return_value="x") as cx, \
                mock.patch.object(sessionops.actions, "pick_color", return_value="blue"), mock.patch.object(sessionops.base, "used_colors", return_value=[]):
            r = sessionops.new_session({"cwd": "/w/repo", "prompt": "go on", **b})
        return r, cl, cx

    def test_to_the_agent_asked_for(self):
        with mock.patch.object(agents.codex, "on", return_value=True), mock.patch.object(agents, "default", return_value=agents.claude):
            r, cl, cx = self.call(agent="codex")
        self.assertEqual(r, {"sid": "x"})
        cl.assert_not_called()
        self.assertEqual(cx.call_args[0][0], "/w/repo")
        with mock.patch.object(agents, "default", return_value=agents.codex):
            r, cl, cx = self.call(agent="claude")
        self.assertEqual(r, {"sid": "c"})

    def test_not_to_an_agent_that_is_off_or_unknown(self):
        from mycenter.settings import i18n
        for name in ("codex", "nobody"):
            with self.subTest(name), mock.patch.object(agents.codex, "on", return_value=False), self.assertRaises(i18n.UserError):
                self.call(agent=name)

    def test_without_an_agent_the_one_for_new_work(self):
        with mock.patch.object(agents, "default", return_value=agents.claude):
            r, cl, cx = self.call()
        self.assertEqual(r, {"sid": "c"})
        cx.assert_not_called()


class Off(unittest.TestCase):
    """AG-1, CX-1, AG-7 stage "off" (#444): an agent turned off is not on the board, is not read, gets no new work and no
    helper's jobs, and its sessions say so; the last agent on stays on."""

    def cfg(self, **c):
        from mycenter.services import connections
        from mycenter.settings import config
        full = {**config.get(), "agent": "claude", "helper": "claude", **c}
        return [mock.patch.object(config, "get", lambda: full), mock.patch.object(connections.config, "get", lambda: full),
                mock.patch.object(connections.codex, "exe", lambda: "/bin/codex")]

    def run_with(self, patches, fn):
        for p in patches:
            p.start()
        try:
            return fn()
        finally:
            for p in reversed(patches):
                p.stop()

    def test_claude_off(self):
        from mycenter.board import base as bbase, sessionops
        from mycenter.services import connections
        from mycenter.sessions import history
        from mycenter.settings import i18n

        def check():
            self.assertEqual((agents.claude.on(), agents.codex.on()), (False, True))
            self.assertEqual((agents.default(), agents.on_agents()), (agents.codex, [agents.codex]))
            self.assertIs(connections.shared_helper(), connections.codex_cli)  # the helper's jobs go to Codex
            self.assertIsNone(agents.claude.helper())  # no recaps of its conversations
            live = [{"entry": {"id": "c1"}, "pid": 1, "tty": "/dev/ttys001", "host": "term", "status": "idle"}]
            with mock.patch.object(core, "live_sessions", return_value=live):
                self.assertEqual(agents.claude.live_sessions(bbase.INDEX), [])  # not on the board
            ix = core.Index()
            with mock.patch.object(core.glob, "glob", return_value=["/x/projects/p/c1.jsonl"]), mock.patch.object(ix, "update_file") as read:
                ix.scan_all()
            read.assert_not_called()  # its transcripts are not read
            self.assertEqual(list(history.files(None, None)), [])  # nor searched
            from mycenter.board import history as search
            with mock.patch.object(search, "_scanned", 0), mock.patch.object(search, "_scanning", False), \
                    mock.patch.object(search.threading, "Thread") as th:
                search.request({})
            self.assertIsNone(th.call_args.kwargs["args"][1][0])  # search builds without Claude's folder
            with mock.patch.object(agents.codex, "live_sessions", return_value=[]):
                with self.assertRaises(i18n.UserError) as x:  # its closed session says so, never goes to Codex
                    bbase.agent_of("c9")
                self.assertEqual(x.exception.code, "agent_off")
                with self.assertRaises(i18n.UserError) as x:
                    sessionops.new_session({"cwd": TMP, "agent": "claude"})
                self.assertEqual(x.exception.code, "agent_cannot")
        self.run_with(self.cfg(claude={"on": False}, codex={"on": True}), check)
        # the last one on: with Codex off, Claude stays on whatever its switch says
        self.run_with(self.cfg(claude={"on": False}, codex={"on": False}), lambda: self.assertEqual((agents.claude.on(), agents.on_agents()), (True, [agents.claude])))

    def test_codex_off(self):
        from types import SimpleNamespace
        from mycenter.board import base as bbase
        from mycenter.services import connections
        from mycenter.settings import i18n

        def check():
            self.assertFalse(agents.codex.on())
            self.assertEqual((agents.default(), agents.on_agents()), (agents.claude, [agents.claude]))  # agent: codex asked
            self.assertIs(connections.shared_helper(), connections.claude)
            self.assertIsNone(agents.codex.helper())
            self.assertEqual((agents.codex.live_sessions(bbase.INDEX), agents.codex.closed_entries(None)), ([], {}))
            with mock.patch.object(agents, "live_sessions", return_value=[]), \
                    mock.patch.dict(bbase.INDEX.entries, {"t9": SimpleNamespace(agent="codex")}):
                with self.assertRaises(i18n.UserError) as x:  # a closed codex thread says so, never goes to Claude
                    bbase.agent_of("t9")
            self.assertEqual(x.exception.code, "agent_off")
        self.run_with(self.cfg(agent="codex", helper="codex", codex={"on": False}), check)


class Models(unittest.TestCase):
    """AG-9 (#462): each agent tells its own models and the efforts each supports; the board keeps them a day."""

    @unittest.skipIf(os.name == "nt", "a shell stand-in")
    def test_claude_tells_its_models(self):
        """Claude Code's initialize answer: main models first, the overflow ones apart, the default's efforts; asked of a
        real process with no prompt and none of the user's settings (SEC-16)."""
        import stat, sys
        from mycenter.services import connections
        argv = os.path.join(TMP, "claude-argv.json")
        fake = os.path.join(TMP, "fake-claude")
        cli = os.path.join(ROOT, "mycenter", "board", "demo_cli.py")
        with open(fake, "w") as f:
            f.write(f"#!/bin/sh\n\"{sys.executable}\" -c 'import json,sys; json.dump(sys.argv[1:], open(\"{argv}\", \"w\"))' \"$@\"\n"
                    f"exec \"{sys.executable}\" \"{cli}\" claude \"$@\"\n")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        with mock.patch.dict(os.environ, {"MYCENTER_CLAUDE_CLI": fake}):
            raw = connections.claude.models(timeout=20)
            cat = agents.claude.read_models()
        import json
        with open(argv) as f:
            args = json.load(f)
        self.assertEqual(args[args.index("--setting-sources") + 1], "")
        self.assertIn("stream-json", args)
        self.assertEqual(raw[0]["value"], "default")
        self.assertEqual([(m["value"], m["main"]) for m in cat["models"]],
                         [("opus", True), ("sonnet", True), ("fable", True), ("haiku", True), ("claude-haiku-4-5", False)])
        self.assertEqual((cat["efforts"], cat["models"][-1]["efforts"]), (["low", "medium", "high", "xhigh", "max"], []))

    def test_claude_models_shaped(self):
        """Every platform: no claude gives none; the entries become the board's shape, effort only where supported."""
        from mycenter.services import connections
        from mycenter.board import demo_cli
        with mock.patch.dict(os.environ, {"MYCENTER_CLAUDE_CLI": os.path.join(TMP, "none")}):
            self.assertIsNone(agents.claude.read_models())  # no claude: the built-in lists
        with mock.patch.object(connections.claude, "models", return_value=demo_cli.CLAUDE_MODELS):
            cat = agents.claude.read_models()
        self.assertEqual([(m["value"], m["main"]) for m in cat["models"]],
                         [("opus", True), ("sonnet", True), ("fable", True), ("haiku", True), ("claude-haiku-4-5", False)])
        raw = [{"value": "x", "displayName": "X", "supportsEffort": False, "supportedEffortLevels": ["low"]}]
        with mock.patch.object(connections.claude, "models", return_value=raw):  # levels without effort support: none
            self.assertEqual(agents.claude.read_models()["models"][0]["efforts"], [])

    def test_codex_tells_its_models(self):
        """Codex's model/list, page by page: each model's reasoning efforts and default; the default model's for "As in
        Codex"; off, it is not asked."""
        from mycenter.services import connections
        pages = {None: {"data": [{"model": "m1", "displayName": "M one", "isDefault": True, "defaultReasoningEffort": "low",
                                  "supportedReasoningEfforts": [{"reasoningEffort": "low"}, {"reasoningEffort": "ultra"}]}], "nextCursor": "c2"},
                 "c2": {"data": [{"model": "m2", "hidden": True, "supportedReasoningEfforts": []}], "nextCursor": None}}
        call = mock.Mock(side_effect=lambda m, p=None: pages[(p or {}).get("cursor")])
        with mock.patch.object(agents.codex, "on", return_value=True), mock.patch.object(connections.codex, "call", call):
            cat = agents.codex.read_models()
        self.assertEqual([c.args[0] for c in call.call_args_list], ["model/list", "model/list"])
        self.assertEqual(cat, {"models": [{"value": "m1", "name": "M one", "main": True, "efforts": ["low", "ultra"], "effort": "low"},
                                          {"value": "m2", "name": "m2", "main": False, "efforts": [], "effort": None}],
                               "efforts": ["low", "ultra"], "effort": "low"})
        with mock.patch.object(agents.codex, "on", return_value=False), mock.patch.object(connections.codex, "call", call):
            self.assertIsNone(agents.codex.read_models())

    def test_kept_a_day(self):
        from mycenter.agents import base as abase
        a = Fake()
        got = [{"models": [{"value": "x"}], "efforts": [], "effort": None}, None]
        with mock.patch.object(a, "read_models", side_effect=lambda: got[0]) as read:
            self.assertEqual(a.catalog(wait=True), got[0])
            self.assertEqual(a.catalog(wait=True), got[0])
            self.assertEqual(read.call_count, 1)  # fresh: not asked again
            a._catalog["at"] -= abase.CATALOG_TTL + 1
            got[0] = None
            self.assertEqual(a.catalog(wait=True)["models"][0]["value"], "x")  # a failed ask keeps the last list
            self.assertEqual(read.call_count, 2)
            self.assertLess(time.time() - a._catalog["at"], abase.CATALOG_TTL)  # and asks again soon, not at once

    def test_a_cards_menu_offers_claudes_own(self):
        """The models and efforts of a card's menu: the user's lists when set, else Claude's main models and efforts."""
        from mycenter.board import configure
        from mycenter.settings import config
        cat = {"models": [{"value": "opus", "main": True}, {"value": "old", "main": False}], "efforts": ["low", "max"], "effort": None}
        with mock.patch.object(agents.claude, "catalog", return_value=cat):
            with mock.patch.object(config, "user_config", return_value={}):
                self.assertEqual(configure.offered(), {"models": ["opus"], "efforts": ["low", "max"]})
            with mock.patch.object(config, "user_config", return_value={"models": ["sonnet"], "efforts": ["low"]}):
                self.assertEqual(configure.offered(), {})
        with mock.patch.object(agents.claude, "catalog", return_value=None):
            self.assertEqual(configure.offered(), {})
