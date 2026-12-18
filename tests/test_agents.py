"""AG-1..AG-4 (#261): the agent layer. The board reaches an agent's sessions only through mycenter/agents; Claude is the
first provider and the board behaves as before."""
import os, re, unittest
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
        self.assertIs(agents.of({"agent": "nobody"}), agents.default())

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

    def test_the_helper_model_is_apart(self):
        """AG-2: the helper model (recaps, checks, hand-offs) is not the agent that works."""
        from mycenter.services import connections
        self.assertTrue(hasattr(connections.helper, "ask"))
        self.assertFalse(isinstance(connections.helper, base.Agent))

    def test_the_board_reaches_agents_only_through_the_layer(self):
        """AG-4: no Claude-specific call outside mycenter/agents and mycenter/sessions (main: 38 of them)."""
        bad = []
        for d in ("mycenter/board", "mycenter/sources", "mycenter/rules", "mycenter/settings"):
            for f in sorted(os.listdir(os.path.join(ROOT, d))):
                if f.endswith(".py"):
                    with open(os.path.join(ROOT, d, f), encoding="utf-8") as fh:
                        bad += [f"{d}/{f}: {m.group(0)}" for m in CLAUDE_ONLY.finditer(fh.read())]
        with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as fh:
            bad += [f"server.py: {m.group(0)}" for m in CLAUDE_ONLY.finditer(fh.read())]
        self.assertEqual(bad, [], "reach the agent through mycenter.agents (AG-4)")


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
                 "close": "Close all", "leave": None}  # None: a host's way, not the agent's (an app has no tab)
        for host in ("term", "app"):
            gap = agents.claude.capabilities(host) - agents.codex.capabilities(host)
            for cap in sorted(gap):
                self.assertIn(cap, words, f"{host}: Codex cannot {cap}; name it in AG-0's exceptions")
                if words[cap]:
                    self.assertIn(words[cap], ag0, f"{host}: Codex cannot {cap}: AG-0 does not say so")
        for n in ("CX-13", "CX-15", "CX-21"):
            self.assertIn(n, ag0)
