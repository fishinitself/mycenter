"""SRC-12 (#280): where a source's text may go: one rule per source, one check on every way out."""
import json, os, tempfile, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter import agents
from mycenter.agents import textgate
from mycenter.sessions import actions
from mycenter.settings import config, i18n

ORG, OTHER = "00000000-0000-4000-8000-00000000000a", "00000000-0000-4000-8000-00000000000b"


def conf(text_to=None, **kw):
    c = dict(config.get())
    c.pop("text_to", None)
    if text_to is not None:
        c["text_to"] = text_to
    c.update(kw)
    return c


class Account(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        textgate._acct.update(key=None, val=None)

    def write(self, acc):
        with open(os.path.join(self.d, ".claude.json"), "w") as f:
            json.dump({"oauthAccount": acc} if acc is not None else {}, f)
        st = os.stat(os.path.join(self.d, ".claude.json"))
        os.utime(os.path.join(self.d, ".claude.json"), (st.st_atime, st.st_mtime + 1))

    def test_read_fresh_from_claude_codes_config(self):
        """The organization of the account signed in, from Claude Code's own config folder; a new sign-in is seen;
        an API key or no sign-in fits no organization."""
        env = {"CLAUDE_CONFIG_DIR": self.d}
        with mock.patch.dict(os.environ, env), mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            os.environ.pop("ANTHROPIC_API_KEY")
            self.write({"organizationUuid": ORG, "organizationName": "Organization X"})
            self.assertEqual(textgate.claude_account(), {"org": ORG, "org_name": "Organization X"})
            self.write({"organizationUuid": OTHER})
            self.assertEqual(textgate.claude_account()["org"], OTHER)
            self.write(None)
            self.assertIsNone(textgate.claude_account())
            self.write({"organizationUuid": ORG})
            with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x"}):
                self.assertIsNone(textgate.claude_account())


class Rule(unittest.TestCase):
    def check(self, text_to, agent, about, acc={"org": ORG, "org_name": "X"}):
        with mock.patch.object(config, "get", return_value=conf(text_to)), mock.patch.object(textgate, "claude_account", return_value=acc):
            return textgate.why_not(agent, about)

    def test_no_rule_no_limit(self):
        for agent in ("claude", "codex"):
            self.assertIsNone(self.check(None, agent, {"src": "mail"}))
            self.assertIsNone(self.check(None, agent, "jira"))
        self.assertIsNone(self.check(None, "codex", {"src": "teams"}), "#280: Teams has no rule of its own either")

    def test_teams_as_its_organization_wants(self):
        """TEAMS-7 as a rule the user sets: only Claude, only an organization set; none set yet: no model."""
        unset = {"teams": {"agents": ["claude"], "claude_org": ""}}
        self.assertEqual(self.check(unset, "codex", {"kind": "Teams chat"})[0], "tg_agent")
        self.assertEqual(self.check(unset, "claude", {"src": "teams"})[0], "tg_noorg")
        rule = {"teams": {"agents": ["claude"], "claude_org": ORG}}
        self.assertIsNone(self.check(rule, "claude", {"src": "teams"}))
        self.assertEqual(self.check(rule, "claude", {"src": "teams"}, {"org": OTHER, "org_name": ""})[0], "tg_org")
        self.assertEqual(self.check(rule, "claude", {"src": "teams"}, None)[0], "tg_account")
        self.assertEqual(self.check(rule, None, {"src": "teams"})[0], "tg_agent", "a caller the board cannot tell gets nothing limited")

    def test_any_source_can_have_one(self):
        rule = {"slack": {"agents": ["codex"]}}
        self.assertEqual(self.check(rule, "claude", {"src": "slack"}), ("tg_agent", {"src": "Slack", "agents": "Codex"}))
        self.assertIsNone(self.check(rule, "codex", {"src": "slack"}))
        self.assertIsNone(self.check(rule, "claude", {"src": "jira"}))

    def test_every_refusal_is_worded(self):
        for code in ("tg_agent", "tg_noorg", "tg_org", "tg_account"):
            for lang in ("ru", "en", "id", "el"):
                got = i18n.UserError(code, src="Teams", agents="Claude").render(lang)
                self.assertIn("Teams", got)
                self.assertNotIn("{", got)


class Settings(unittest.TestCase):
    def test_the_sources_and_the_account(self):
        """SRC-12: Settings → Sources gets the sources set up, by the name their rule takes (both mail sources are
        "mail"), with any rule's source, and the Claude account's organization; behind the token (a POST)."""
        from mycenter.board import configure
        c = conf({"linear": {"agents": ["claude"]}}, gmail=[{"user": "a"}], exchange={"user": "b", "ews_url": "https://x"}, teams=[{"tenant": "t"}])
        with mock.patch.object(config, "get", return_value=c), mock.patch.object(textgate, "claude_account", return_value={"org": ORG, "org_name": "X"}):
            got = configure.text_to_info()
        srcs = [s["src"] for s in got["sources"]]
        self.assertEqual([x for x in srcs if x in ("mail", "teams", "linear")], ["linear", "mail", "teams"])
        self.assertEqual(srcs.count("mail"), 1)
        self.assertEqual(got["account"]["org"], ORG)
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "server.py"), encoding="utf-8") as f:
            srv = f.read()
        self.assertNotIn("text_to_info", srv[:srv.index("def do_POST")], "only on a POST, behind the token")


class WaysOut(unittest.TestCase):
    """SRC-12: every way a source's text leaves the board asks the rule."""

    def setUp(self):
        self.p = [mock.patch.object(config, "get", return_value=conf({"slack": {"agents": ["claude"]}}, codex={"on": True}, agent="codex")),
                  mock.patch.object(textgate, "claude_account", return_value=None),
                  mock.patch.object(agents.codex, "on", return_value=True)]  # CI has no codex on its PATH
        for p in self.p:
            p.start()
        actions.update_state(lambda st: st.pop("text_from", None))

    def tearDown(self):
        for p in self.p:
            p.stop()

    def test_a_new_session_goes_to_an_agent_allowed(self):
        """The agent for new work (Codex here) may not get Slack's text: the new session is Claude's, and marked."""
        from mycenter.board import asks
        self.assertIs(asks.new_agent({"src": "slack"}), agents.claude)
        self.assertIs(asks.new_agent({"src": "jira"}), agents.codex)
        with mock.patch.object(config, "get", return_value=conf({"slack": {"agents": ["gemini"]}})):
            with self.assertRaises(i18n.UserError) as x:
                asks.new_agent({"src": "slack"})
            self.assertEqual(x.exception.code, "tg_agent")

    def test_marked_sessions_keep_it(self):
        """A session that took Slack's text: its recaps and close note go only to a helper Slack allows."""
        textgate.mark("s1", {"src": "slack"})
        textgate.mark("s2", {"src": "jira"})  # no rule: nothing to remember
        self.assertEqual(actions.load_state().get("text_from"), {"s1": ["slack"]})
        self.assertTrue(textgate.session_ok("claude", "s1"))
        self.assertFalse(textgate.session_ok("codex", "s1"))
        self.assertTrue(textgate.session_ok("codex", "s2"))
        from mycenter.board import recaps
        asked = []
        ask = lambda text, *a, **k: (asked.append(text), ('{"items": []}', 0.0))[1]
        with mock.patch.object(agents.codex, "helper", return_value=mock.Mock(ask=ask)), mock.patch.object(agents.codex, "tail", return_value="words"):
            recaps._recap([("s1", {"agent": "codex", "path": "/x", "first": "", "name": "n", "sig": 1})], "m", ask=ask)
            self.assertEqual(asked, [])
            self.assertIsNone(recaps.for_close({"agent": "codex", "entry": {"id": "s1"}}, None, ask=ask))

    def test_the_tools_leave_it_out(self):
        """What waits for me, asked from a Codex session, leaves Slack's items out and says how many."""
        from mycenter.board import mcptools
        top = [{"kind": "list", "obj": {"src": "slack", "title": "from slack", "key": "#c"}},
               {"kind": "list", "obj": {"src": "jira", "title": "from jira", "key": "ABC-1"}}]
        out = mcptools.waits_for_me([], top, 0, "codex")
        self.assertNotIn("from slack", out)
        self.assertIn("from jira", out)
        self.assertIn("Also 1 item(s)", out)
        self.assertIn("from slack", mcptools.waits_for_me([], top, 0, "claude"))
        self.assertNotIn("from slack", mcptools.waits_for_me([], top, 0, None))
