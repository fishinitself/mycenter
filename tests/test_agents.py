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
                         r"|\bappstore\.|\bconnections\.claude\.|import[^\n]*\bappstore\b")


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


if __name__ == "__main__":
    unittest.main()
