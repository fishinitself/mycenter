"""MCP-1..MCP-5: the board's tools for the sessions: the plugin's tool server (a thin client) and the board's answers.
No test here reaches the user's board: calls go to a closed port, focus and open are replaced.
Run: python3 -m unittest discover -s tests"""
import importlib.util, json, os, re, subprocess, sys, time, unittest
from unittest import mock

from home import ROOT, TMP, clean_env


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


client = load("mcp/board.py", "mc_mcp_board")


class ToolServer(unittest.TestCase):
    def test_handshake_and_tools(self):  # MCP-1, MCP-3: asked once for a key given to work on, before the work
        r = client.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})["result"]
        self.assertEqual(r["protocolVersion"], "2025-06-18")
        self.assertIn("tools", r["capabilities"])
        self.assertTrue(re.search(r"\bonce\b", r["instructions"]) and "before" in r["instructions"] and "not for every key" in r["instructions"])
        names = [x["name"] for x in client.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]]
        self.assertEqual(names[:8], ["who_works_on", "go_to_session", "what_waits_for_me", "take_key", "set_focus", "tell_session",
                                     "teams_reply", "teams_message"])
        self.assertIn("tell_session; never type into its terminal", r["instructions"])  # MCP-10
        self.assertEqual(names[8:], [t["name"] for t in client.config_tools(lambda n, a: "")])  # MCP-8: the copy, the board away
        self.assertIsNone(client.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertIn("error", client.handle({"jsonrpc": "2.0", "id": 3, "method": "nope"}))

    def test_a_call_goes_to_the_board(self):  # MCP-1
        got = []
        r = client.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "who_works_on", "arguments": {"key": "ABC-1"}}},
                          ask=lambda n, a: got.append((n, a)) or "an answer")
        self.assertEqual(got, [("who_works_on", {"key": "ABC-1"})])
        self.assertEqual(r["result"]["content"], [{"type": "text", "text": "an answer"}])

    def test_a_board_that_does_not_answer_is_said_in_words(self):  # MCP-1
        def down(n, a):
            raise OSError("refused")
        r = client.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "take_key", "arguments": {"key": "ABC-1"}}}, ask=down)
        self.assertEqual(r["result"]["content"][0]["text"], client.DOWN)
        self.assertNotIn("isError", r["result"])

    def test_over_stdio_with_the_board_away(self):  # MCP-1: a real process, a port nobody listens on
        data = os.path.join(TMP, "mcpdata")
        os.makedirs(data, exist_ok=True)
        with open(os.path.join(data, "token"), "w") as f:
            f.write("t")
        lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "who_works_on", "arguments": {"key": "ABC-1"}}}]
        for py in dict.fromkeys([sys.executable, "/usr/bin/python3"]):
            if not os.path.exists(py):
                continue
            out = subprocess.run([py, os.path.join(ROOT, "mcp", "board.py")], input="\n".join(map(json.dumps, lines)) + "\n",
                                 capture_output=True, text=True, timeout=30, env=clean_env(MYCENTER_HOME=data, MYCENTER_PORT="9")).stdout
            replies = [json.loads(x) for x in out.splitlines()]
            self.assertEqual([x["id"] for x in replies], [1, 2], py)
            self.assertEqual(replies[1]["result"]["content"][0]["text"], client.DOWN, py)

    def test_parents_start_at_the_parent(self):  # MCP-1: the board finds the session among them
        p = client.parents()
        self.assertEqual(p[0], os.getppid())


class ConfigTools(unittest.TestCase):
    """MCP-8: the settings as typed tools: the schema from the registries, checked at each call; GitHub PRs first."""

    def setUp(self):
        from mycenter.settings import config
        self.saved = config.user_config()

    def tearDown(self):
        from mycenter.settings import config
        config.save_user_config(self.saved)

    def test_the_copy_is_the_boards_list(self):  # the registries and the tool server's copy agree
        from mycenter.board import cfgtools, configure
        live = cfgtools.tools()
        with open(os.path.join(ROOT, "mcp", "config_tools.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), live, "mcp/config_tools.json differs from cfgtools.tools(): write it again from the board")
        enum = lambda n, k: next(t for t in live if t["name"] == n)["inputSchema"]["properties"][k]["enum"]
        self.assertEqual(enum("source_test", "kind"), configure.test_kinds())
        self.assertEqual(enum("board_explain", "source"), sorted(configure.EXPLAINERS))

    def test_the_list_does_not_hang_on_imports(self):  # MCP-8a: a process that imported nothing before gets the same list
        import subprocess, sys
        code = "import json; from mycenter.board import cfgtools; print(json.dumps(cfgtools.tools()))"
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        with open(os.path.join(ROOT, "mcp", "config_tools.json"), encoding="utf-8") as f:
            self.assertEqual(json.loads(out), json.load(f))

    def test_every_source_that_registers_is_loaded(self):  # MCP-8a: a new source module cannot be left out of the list
        import re
        from mycenter import sources
        d = os.path.join(ROOT, "mycenter", "sources")
        found = set()
        for f in os.listdir(d):
            if f.endswith(".py") and f not in ("feed.py", "__init__.py"):
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    if re.search(r"^\S.*\b(feed|attention)\.register\(", fh.read(), re.M):
                        found.add(f[:-3])
        self.assertEqual(found, set(sources.FEEDS))

    def test_the_board_lists_them_live(self):
        from mycenter.board import cfgtools, mcptools
        got = json.loads(mcptools.call("_tools", {"args": {}})["text"])
        self.assertEqual([t["name"] for t in got], [t["name"] for t in cfgtools.tools()])
        self.assertEqual(client.config_tools(lambda n, a: json.dumps(got)), got)

    def test_a_call_is_checked_against_its_schema(self):
        from mycenter.board import cfgtools
        bad = lambda n, a: cfgtools.call(n, a).get("error") or ""
        self.assertIn("must be one of", bad("source_test", {"kind": "gerrit"}))
        self.assertIn("is required", bad("github_prs_apply", {"on": True}))
        self.assertIn("at least 60", bad("github_prs_preview", {"interval": 5}))
        self.assertIn("not an argument", bad("github_prs_read", {"token": "x"}))
        self.assertIn("must be boolean", bad("github_prs_preview", {"on": "yes"}))
        self.assertIn("unknown tool", bad("nope", {}))

    def test_github_prs_apply_read_and_undo(self):
        from unittest import mock
        from mycenter.board import cfgtools
        from mycenter.settings import config, confgate
        from mycenter.sources import feed
        confgate.patch({"prs": None}, "clean")
        with mock.patch.object(feed, "refresh_all"):
            v = cfgtools.call("github_prs_read", {})["version"]
            r = cfgtools.call("github_prs_apply", {"on": True, "base_version": v, "why": "PRs on the Radar"})
            self.assertEqual(r["patch"], {"prs": {"github": {}}})
            self.assertEqual(config.user_config()["prs"], {"github": {}})
            self.assertIn("error", cfgtools.call("github_prs_apply", {"on": False, "base_version": v, "why": "stale"}))  # a stale version
            v2 = cfgtools.call("github_prs_read", {})["version"]
            r2 = cfgtools.call("github_prs_apply", {"review_query": "is:pr is:open review-requested:@me org:o", "base_version": v2, "why": "only o"})
            self.assertEqual(config.user_config()["prs"]["github"]["review_query"], "is:pr is:open review-requested:@me org:o")
            self.assertIn("error", cfgtools.call("github_prs_apply", {"on": False, "interval": 90, "base_version": "x", "why": "y"}))
            self.assertEqual(cfgtools.call("github_prs_apply", {"on": True, "base_version": cfgtools.call("github_prs_read", {})["version"], "why": "on"})["note"][:15], "nothing changes")
            v3 = cfgtools.call("github_prs_read", {})["version"]
            cfgtools.call("github_prs_apply", {"on": False, "base_version": v3, "why": "off"})
            self.assertIs(config.user_config()["prs"]["github"], False)
            cfgtools.call("config_undo", {"change_id": r2["id"]})  # the search goes back; GitHub off stays
            self.assertIs(config.user_config()["prs"]["github"], False)
        rd = cfgtools.call("github_prs_read", {})
        self.assertEqual(rd["defaults"], cfgtools.GH_DEFAULTS)
        self.assertEqual(rd["github"], False)

    def test_bitbucket_connect_off_and_undo(self):
        from unittest import mock
        from mycenter.board import cfgtools, preview
        from mycenter.services import connections
        from mycenter.settings import config, confgate
        from mycenter.sources import feed
        confgate.patch({"bitbucket": None, "prs": {"bitbucket": False}}, "clean")
        self.assertIn("a reference, not the secret", cfgtools.call("bitbucket_prs_preview", {"password_ref": "s3cr3t-token"})["error"])
        self.assertIsNone(cfgtools.call("bitbucket_prs_read", {})["connection"])
        self.assertIn("no Bitbucket", cfgtools.call("bitbucket_prs_test", {})["connection"]["detail"])
        conn = {"url": "https://bb.example.com/", "user": "ann", "password_ref": "keychain:mycenter-bb"}
        checked = []
        with mock.patch.object(connections.bitbucket, "test", lambda c: checked.append(c) or {"ok": True, "detail": "Bitbucket 8"}), \
                mock.patch.object(connections.bitbucket, "get", lambda path, conf=None, timeout=30: {"values": [1, 2], "isLastPage": True}), \
                mock.patch.object(preview, "board_diff", lambda patch: {"radar": {"n_leave": 0, "n_come": 2}}):
            pv = cfgtools.call("bitbucket_prs_preview", {**conn, "on": True})
        self.assertEqual(pv["patch"], {"bitbucket": {"url": "https://bb.example.com", "user": "ann", "password": "keychain:mycenter-bb"}, "prs": {"bitbucket": None}})
        self.assertEqual((pv["check"]["mine"], pv["check"]["reviews"]), (2, 2))
        self.assertEqual(checked[0]["password"], "keychain:mycenter-bb")  # the reference; the value is read where it is sent
        with mock.patch.object(feed, "refresh_all"):
            v = cfgtools.call("bitbucket_prs_read", {})["version"]
            r = cfgtools.call("bitbucket_prs_apply", {**conn, "on": True, "base_version": v, "why": "Bitbucket PRs"})
            self.assertNotIn("bitbucket", config.user_config()["prs"])  # null: on
            self.assertEqual(config.user_config()["bitbucket"]["user"], "ann")
            rd = cfgtools.call("bitbucket_prs_read", {})
            self.assertEqual(rd["connection"]["password_ref"], "keychain:mycenter-bb")
            off = cfgtools.call("bitbucket_prs_apply", {"on": False, "base_version": rd["version"], "why": "off"})
            self.assertIs(config.user_config()["prs"]["bitbucket"], False)
            self.assertEqual(config.user_config()["bitbucket"]["url"], "https://bb.example.com")  # the connection stays
            cfgtools.call("config_undo", {"change_id": off["id"]})
            self.assertNotIn("bitbucket", config.user_config()["prs"])
            cfgtools.call("config_undo", {"change_id": r["id"]})
        self.assertIsNone(config.user_config().get("bitbucket"))
        cfg = config.user_config()
        cfg["bitbucket"] = {"url": "https://bb.example.com", "user": "ann", "password": "plain-value"}
        config.save_user_config(cfg)
        text = cfgtools.text("bitbucket_prs_read", {})
        self.assertNotIn("plain-value", text)
        self.assertIn("keychain:NAME", text)

    def test_a_list_by_its_title(self):
        from unittest import mock
        from mycenter.board import cfgtools, preview
        from mycenter.settings import config, confgate
        from mycenter.sources import choices, feed, lists
        self.assertEqual(set(lists.SOURCES) - set(cfgtools.MATCH), set())  # every source a list reads has its match field
        enum = next(t for t in cfgtools.tools() if t["name"] == "list_choices")["inputSchema"]["properties"]["source"]["enum"]
        self.assertEqual(enum, sorted(choices.SOURCES))
        jira = {"title": "Jira", "preset": "jira", "match": {"jira": "assignee = currentUser()"}, "rules": [{"to": "waits"}]}
        confgate.patch({"lists": [jira, {"title": "OOM", "match": {"jira": "text ~ OOM"}}]}, "two lists")
        err = lambda a: cfgtools.call("list_preview", a).get("error") or ""
        self.assertIn("rules[0].to is required", err({"title": "OOM", "list": {"rules": [{"verdict": "waits"}]}}))
        self.assertIn("match.jql is not an argument", err({"title": "OOM", "list": {"match": {"jql": "x"}}}))
        self.assertIn("news.new must be boolean", err({"title": "OOM", "list": {"news": {"new": "yes"}}}))
        self.assertIn("needs a match", err({"title": "New", "list": {"about": "x"}}))
        with mock.patch.object(lists, "preview", lambda l: {"github": {"count": 2, "titles": ["r#1 a", "r#2 b"]}}), \
                mock.patch.object(preview, "board_diff", lambda p: {"radar": {"n_leave": 0, "n_come": 0}, "lists": [x["title"] for x in p["lists"]]}):
            pv = cfgtools.call("list_preview", {"title": "Java 17", "list": {"match": {"github": "OOM java17 org:o"}}})
        self.assertEqual(pv["found"]["github"]["count"], 2)
        self.assertEqual(pv["board"]["lists"], ["Jira", "OOM", "Java 17"])
        with mock.patch.object(feed, "refresh_all"):
            v = cfgtools.call("lists_read", {})["version"]
            made = cfgtools.call("list_apply", {"title": "Java 17", "list": {"match": {"github": "OOM java17 org:o"}, "news": {"new": True}}, "base_version": v, "why": "watch OOM"})
            self.assertEqual(made["made"], "Java 17")
            v = cfgtools.call("lists_read", {})["version"]
            cfgtools.call("list_apply", {"title": "OOM", "list": {"title": "OOM (old)", "match": {"slack": "OOM"}}, "base_version": v, "why": "rename"})
            got = config.user_config()["lists"]
            self.assertEqual([x["title"] for x in got], ["Jira", "OOM (old)", "Java 17"])
            self.assertEqual(got[1]["match"], {"jira": "text ~ OOM", "slack": "OOM"})  # merged into it
            v = cfgtools.call("lists_read", {})["version"]
            self.assertIn("built-in", cfgtools.call("list_apply", {"title": "Jira", "list": {"match": {"jira": "x"}}, "base_version": v, "why": "no"})["error"])
            self.assertIn("another list", cfgtools.call("list_apply", {"title": "Java 17", "list": {"title": "Jira"}, "base_version": v, "why": "no"})["error"])
            gone = cfgtools.call("list_apply", {"title": "Java 17", "remove": True, "base_version": v, "why": "done"})
            self.assertEqual([x["title"] for x in config.user_config()["lists"]], ["Jira", "OOM (old)"])
            cfgtools.call("config_undo", {"change_id": gone["id"]})
            self.assertEqual([x["title"] for x in config.user_config()["lists"]], ["Jira", "OOM (old)", "Java 17"])
        one = cfgtools.call("lists_read", {"title": "Java 17"})
        self.assertEqual(one["list"]["news"], {"new": True})
        self.assertIn("titles", cfgtools.call("lists_read", {"title": "Nope"}))

    def test_a_tasks_group_by_its_title(self):
        from unittest import mock
        from mycenter.board import cfgtools
        from mycenter.settings import config, confgate
        from mycenter.sources import feed, tasks
        schema = cfgtools._group_schema()["properties"]
        self.assertEqual(schema["source"]["enum"], sorted(tasks.SHOWS))
        self.assertEqual(set(schema["show"]["enum"]), {x for v in tasks.SHOWS.values() for x in v})
        self.assertEqual(schema["effort"]["enum"][:-1], config.get()["efforts"])
        mine = {"title": {"ru": "Мои", "en": "Mine"}, "source": "jira", "show": "mine"}
        confgate.patch({"picker": [mine]}, "one group")
        err = lambda a: cfgtools.call("task_group_preview", a).get("error") or ""
        self.assertIn("show must be one of", err({"title": "X", "group": {"source": "jira", "show": "everything"}}))
        self.assertIn("effort must be one of", err({"title": "Mine", "group": {"effort": "huge"}}))
        self.assertIn("needs its source and show", err({"title": "X", "group": {"query": "x"}}))
        bad = cfgtools.call("task_group_preview", {"title": "Sprint", "group": {"source": "jira", "show": "sprint"}})
        self.assertIn("a sprint group needs a board", bad["problems"][0]["problem"])
        with mock.patch.object(tasks, "preview", lambda g: {"count": 4, "issues": [], "title": g.get("title")}):
            ok = cfgtools.call("task_group_preview", {"title": "Мои"})  # by its title in any language
        self.assertEqual(ok["shows"]["count"], 4)
        with mock.patch.object(feed, "refresh_all"):
            v = cfgtools.call("tasks_read", {})["version"]
            self.assertIn("problems", cfgtools.call("task_group_apply", {"title": "Sprint", "group": {"source": "jira", "show": "sprint"}, "base_version": v, "why": "x"})["error"])
            made = cfgtools.call("task_group_apply", {"title": "Sprint", "group": {"source": "jira", "show": "sprint", "board": 11, "effort": "high"},
                                                      "position": 0, "base_version": v, "why": "my sprint first"})
            self.assertEqual(made["made"], "Sprint")
            self.assertEqual([tasks.label(g) for g in config.user_config()["picker"]], ["Sprint", "Mine"])
            v = cfgtools.call("tasks_read", {})["version"]
            cfgtools.call("task_group_apply", {"title": "Mine", "group": {"exclude_previous": True}, "base_version": v, "why": "no repeats"})
            self.assertEqual(config.user_config()["picker"][1], {**mine, "exclude_previous": True})
            v = cfgtools.call("tasks_read", {})["version"]
            self.assertIn("another group", cfgtools.call("task_group_apply", {"title": "Mine", "group": {"title": "Sprint"}, "base_version": v, "why": "x"})["error"])
            gone = cfgtools.call("task_group_apply", {"title": "Sprint", "remove": True, "base_version": v, "why": "done"})
            self.assertEqual(len(config.user_config()["picker"]), 1)
            cfgtools.call("config_undo", {"change_id": gone["id"]})
            self.assertEqual(len(config.user_config()["picker"]), 2)
        self.assertEqual(cfgtools.call("tasks_read", {"title": "Sprint"})["position"], 0)

    def test_mail(self):
        from unittest import mock
        from mycenter.board import cfgtools
        from mycenter.settings import config, confgate
        from mycenter.sources import feed, mail, mailboxes
        self.assertEqual(cfgtools._mail_fields()["mailbox"]["properties"]["kind"]["enum"], sorted(mailboxes.KINDS))
        confgate.patch({"mail": {"interval": 90}, "exchange": {"ews_url": "https://ex.example.com/EWS", "user": "ann", "password": "keychain:x"},
                        "gmail": [{"user": "a@example.com", "password": "keychain:g"}, {"user": "b@example.com", "password": "keychain:h"}]}, "boxes")
        why = [{"id": "1", "subject": "Lunch?", "from": "Bob", "addr": "bob@example.com", "to": "ann@example.com", "my_names": ["ann@"]},
               {"id": "2", "subject": "Invoice", "from": "Billing", "addr": "billing@shop.example", "to": "ann@example.com", "my_names": ["ann@"]},
               {"id": "3", "subject": "Build", "from": "TeamCity", "addr": "teamcity@example.com", "to": "ann@example.com", "my_names": ["ann@"]},
               {"id": "4", "subject": "FYI", "from": "Eve", "addr": "eve@example.com", "to": "team@example.com", "my_names": ["ann@"]}]
        with mock.patch.dict(mail._state, {"why": why}):
            rd = cfgtools.call("mail_read", {})
            self.assertEqual(rd["last_read"], {"me": 2, "robot": 1, "other": 1})
            self.assertEqual(rd["robots"]["in_use"], mail.DEFAULT_ROBOTS)
            pv = cfgtools.call("mail_preview", {"robots_add": ["billing@"]})
            self.assertEqual(pv["patch"]["mail"]["robot_patterns"], mail.DEFAULT_ROBOTS + ["billing@"])  # the built-in ones kept
            self.assertEqual([x["subject"] for x in pv["radar"]["leave"]], ["Invoice"])
            pv = cfgtools.call("mail_preview", {"my_names": ["Team@"]})
            self.assertEqual(([x["subject"] for x in pv["radar"]["come"]], [x["subject"] for x in pv["radar"]["leave"]]), (["FYI"], ["Lunch?", "Invoice"]))
            self.assertIn("not in the list in use", cfgtools.call("mail_preview", {"robots_remove": ["nope"]})["error"])
            self.assertIn("several gmail", cfgtools.call("mail_preview", {"mailbox": {"kind": "gmail", "read_mail": False}})["error"])
            self.assertIn("must be one of", cfgtools.call("mail_preview", {"mailbox": {"kind": "imap", "read_mail": False}})["error"])
        from mycenter.services import connections
        one = {"kind": "gmail", "user": "c@example.com", "password_ref": "keychain:c"}
        with mock.patch.object(feed, "refresh_all"), mock.patch.object(connections.gmail, "check", lambda conf: {"ok": conf["user"] != "c@example.com", "detail": "checked"}):
            before = config.user_config()["gmail"]
            pv = cfgtools.call("mail_preview", {"mailbox": one})  # one more Gmail: the others stay, the check is of it
            self.assertEqual(pv["patch"]["gmail"][:2], before)
            self.assertEqual((pv["check"]["instance"], pv["check"]["ok"]), ("c@example.com", False))
            got = cfgtools.call("mail_apply", {"mailbox": one, "base_version": cfgtools.call("mail_read", {})["version"], "why": "c too"})
            self.assertEqual((got["check"]["ok"], bool(got["id"])), (False, True))
            off = {"kind": "gmail", "user": "c@example.com", "enabled": False}
            cfgtools.call("mail_apply", {"mailbox": off, "base_version": cfgtools.call("mail_read", {})["version"], "why": "c off"})
            self.assertEqual(config.user_config()["gmail"], before + [{"user": "c@example.com", "password": "keychain:c", "enabled": False}])
            self.assertIn("must match", cfgtools.call("mail_preview", {"mailbox": {**one, "password_ref": "abcd efgh"}})["error"])
            self.assertIn("no exchange mailboxes for bob", cfgtools.call("mail_preview", {"mailbox": {"kind": "exchange", "user": "bob", "read_mail": False}})["error"])
            confgate.patch({"gmail": before}, "as it was")
        with mock.patch.object(feed, "refresh_all"):
            v = cfgtools.call("mail_read", {})["version"]
            r = cfgtools.call("mail_apply", {"robots_add": ["billing@"], "mailbox": {"kind": "gmail", "user": "B@example.com", "read_mail": False},
                                             "base_version": v, "why": "no invoices, b@ is private"})
            c = config.user_config()
            self.assertEqual(c["mail"]["robot_patterns"][-1], "billing@")
            self.assertEqual([x.get("read_mail", True) for x in c["gmail"]], [True, False])
            v = cfgtools.call("mail_read", {})["version"]
            cfgtools.call("mail_apply", {"robots_remove": ["billing@"], "base_version": v, "why": "back"})
            self.assertNotIn("robot_patterns", config.user_config()["mail"])  # the built-in list alone again
            v = cfgtools.call("mail_read", {})["version"]
            off = cfgtools.call("mail_apply", {"on": False, "base_version": v, "why": "off"})
            self.assertIsNone(config.user_config().get("mail"))
            cfgtools.call("config_undo", {"change_id": off["id"]})
            self.assertEqual(config.user_config()["mail"]["interval"], 90)
            self.assertIn("error", cfgtools.call("config_undo", {"change_id": r["id"]}))  # a later change touched its robots (CFG-20)
        self.assertIs(config.user_config()["gmail"][1]["read_mail"], False)

    def test_calendar(self):
        from unittest import mock
        from mycenter.board import cfgtools, preview
        from mycenter.services import connections, ical
        from mycenter.settings import config, confgate
        from mycenter.sources import feed, meetings
        confgate.patch({"calendar": {}, "ical": [{"url": "keychain:cal-home", "name": "Home"}]}, "one calendar")
        with mock.patch.dict(meetings._state, {"by_src": {ical.source_key({"url": "keychain:cal-home"}): [1, 2, 3]}}):
            rd = cfgtools.call("calendar_read", {})
        self.assertEqual([(c["name"], c["meetings"], c["url_ref"]) for c in rd["calendars"]], [("Home", 3, "keychain:cal-home")])
        self.assertEqual(rd["join_patterns"]["in_use"], meetings.DEFAULT_JOIN)
        err = lambda a: cfgtools.call("calendar_preview", a).get("error") or ""
        self.assertIn("a reference, not the secret", err({"ical_add": {"url_ref": "https://calendar.google.com/x/basic.ics"}}))
        self.assertIn("HH:MM", err({"workday": ["18:00", "09:00"]}))
        self.assertIn("no single iCal calendar", err({"ical_remove": "Work"}))
        with mock.patch.object(connections.ical, "test", lambda c: {"ok": True, "detail": f"{c['name']}: 2 today and tomorrow"}), \
                mock.patch.object(preview, "board_diff", lambda p: {"radar": {"n_leave": 0, "n_come": 1}}):
            pv = cfgtools.call("calendar_preview", {"ical_add": {"url_ref": "keychain:cal-work", "name": "Work"}, "remind_minutes": 15})
        self.assertEqual(pv["check"]["detail"], "Work: 2 today and tomorrow")
        self.assertEqual(pv["patch"]["ical"][-1], {"url": "keychain:cal-work", "name": "Work"})
        self.assertEqual(pv["patch"]["calendar"], {"remind_minutes": 15})
        with mock.patch.object(feed, "refresh_all"):
            v = cfgtools.call("calendar_read", {})["version"]
            r = cfgtools.call("calendar_apply", {"ical_add": {"url_ref": "keychain:cal-work", "name": "Work"}, "workday": ["08:30", "17:30"], "base_version": v, "why": "work calendar"})
            self.assertEqual([c["name"] for c in config.user_config()["ical"]], ["Home", "Work"])
            v = cfgtools.call("calendar_read", {})["version"]
            cfgtools.call("calendar_apply", {"ical_remove": "home", "base_version": v, "why": "no home"})
            self.assertEqual([c["name"] for c in config.user_config()["ical"]], ["Work"])
            v = cfgtools.call("calendar_read", {})["version"]
            off = cfgtools.call("calendar_apply", {"on": False, "base_version": v, "why": "off"})
            self.assertIsNone(config.user_config().get("calendar"))
            cfgtools.call("config_undo", {"change_id": off["id"]})
            self.assertEqual(config.user_config()["calendar"]["workday"], ["08:30", "17:30"])
        self.assertTrue(r["id"])

    def test_radar(self):
        from unittest import mock
        from mycenter.board import cfgtools, preview, radar
        from mycenter.rules import attention
        from mycenter.settings import config, confgate
        from mycenter.sources import feed
        f = cfgtools._radar_fields()
        self.assertEqual(set(f["place"]["properties"]), set(radar.ACTIONS))
        self.assertEqual(f["rule_add"]["properties"]["action"]["enum"], list(attention.ACTIONS))
        a = {"source": "prs", "who": "^dependabot$", "action": "hide", "note": "bots"}
        confgate.patch({"radar": {"days": 7}, "attention": {"rules": [a]}}, "start")
        rd = cfgtools.call("radar_read", {})
        self.assertEqual((rd["days"], rd["place"]["review"], rd["rules"][0]["rule"]), (7, "top", a))
        err = lambda x: cfgtools.call("radar_preview", x).get("error") or ""
        self.assertIn("action is required", err({"rule_add": {"who": "x"}}))
        self.assertIn("must be one of", err({"place": {"review": "hidden"}}))
        self.assertIn("not the one given", err({"rule_remove": {"index": 0, "is": {"who": "^bob$", "action": "hide"}}}))
        with mock.patch.object(preview, "board_diff", lambda p: {"radar": {"n_leave": 3, "n_come": 0}, "needs_read": []}):
            pv = cfgtools.call("radar_preview", {"place": {"message": "off"}, "days": 14})
        self.assertEqual(pv["patch"], {"radar": {"days": 14, "place": {"message": "off"}}})
        with mock.patch.object(feed, "refresh_all"):
            v = cfgtools.call("radar_read", {})["version"]
            b = {"source": "mail", "who": "billing", "action": "fyi"}
            r = cfgtools.call("radar_apply", {"rule_add": b, "place": {"message": "off"}, "base_version": v, "why": "bills for information"})
            self.assertEqual(attention.rules(config.user_config()), [b, a])
            self.assertEqual(config.user_config()["radar"]["place"], {"message": "off"})
            v = cfgtools.call("radar_read", {})["version"]
            cfgtools.call("radar_apply", {"rule_remove": {"index": 1, "is": {"source": "prs", "who": "^dependabot$", "action": "hide"}},
                                          "place": {"message": "top"}, "base_version": v, "why": "bots back"})
            self.assertEqual(attention.rules(config.user_config()), [b])
            self.assertNotIn("message", config.user_config()["radar"].get("place") or {})
            confgate.patch({"language": "en"}, "later")
            self.assertIn("error", cfgtools.call("config_undo", {"change_id": r["id"]}))  # the rules were changed after it
        self.assertEqual(config.user_config()["language"], "en")

    def test_how_sessions_start(self):
        from unittest import mock
        from mycenter.board import cfgtools, configure
        from mycenter.sessions import terminals
        from mycenter.settings import config, confgate
        from mycenter.sources import feed
        f = cfgtools._session_fields()
        self.assertEqual(f["open_in"]["enum"], sorted(terminals.DRIVERS) + ["app"])
        self.assertEqual(f["effort"]["enum"][:-1], config.get()["efforts"])
        confgate.patch({"permission_modes": ["manual", "auto", "bypassPermissions"], "new_session": {"permission_mode": "auto"}}, "a config that lists it")
        self.assertNotIn("bypassPermissions", cfgtools._session_fields()["permission_mode"]["enum"])  # S-1: never offered
        self.assertIn("must be one of", cfgtools.call("sessions_preview", {"permission_mode": "bypassPermissions"})["error"])
        with mock.patch.object(configure, "sessions_info", lambda: {"open_in": {"iterm": True, "terminal": True, "tmux": False, "app": False}}):
            rd = cfgtools.call("sessions_read", {})
            self.assertEqual(rd["flags"], "--permission-mode auto")
            pv = cfgtools.call("sessions_preview", {"model": "opus", "effort": "high", "open_in": "tmux"})
        self.assertEqual(pv["flags"], "--model opus --effort high --permission-mode auto")
        self.assertIn("no tmux", pv["warning"])
        with mock.patch.object(feed, "refresh_all"):
            r = cfgtools.call("sessions_apply", {"model": "opus", "permission_mode": None, "base_version": rd["version"], "why": "opus, Claude Code's own mode"})
            self.assertEqual(config.user_config()["new_session"], {"model": "opus"})
            cfgtools.call("config_undo", {"change_id": r["id"]})
        self.assertEqual(config.user_config()["new_session"], {"permission_mode": "auto"})

    def test_a_check_names_what_it_checked(self):  # CFG-28
        from mycenter.board import cfgtools, configure
        from mycenter.services import connections
        from mycenter.settings import config, confgate
        from mycenter.sources import feed
        confgate.patch({"gmail": [{"user": "Work@example.com", "password": "keychain:w"}, {"user": "home@example.com", "password": "keychain:h"},
                                  {"user": "old@example.com", "password": "keychain:o", "enabled": False}],
                        "ical": [{"url": "$SECRET_CALENDAR"}], "jira": [{"url": "https://j.example.com/jira"}, {"url": "https://j.example.com/other"}]}, "start")

        def check(conf):
            if conf["user"] == "home@example.com":
                raise RuntimeError("Invalid credentials")
            return {"ok": True, "detail": "0 unread"}
        with mock.patch.object(connections.gmail, "check", check), mock.patch.object(feed, "refresh_all"):
            r = cfgtools.call("source_test", {"kind": "gmail"})  # several: all of them, and one that fails is not hidden
            self.assertFalse(r["ok"])
            self.assertEqual([(x["instance"], x["ok"]) for x in r["instances"]], [("work@example.com", True), ("home@example.com", False)])
            self.assertTrue(cfgtools.call("source_test", {"kind": "gmail", "instance": "WORK@example.com"})["ok"])
            r = cfgtools.call("source_test", {"kind": "gmail", "instance": "home@example.com"})
            self.assertEqual((r["ok"], r["instance"], r["detail"]), (False, "home@example.com", "Invalid credentials"))
            r = cfgtools.call("source_test", {"kind": "gmail", "instance": "nobody@example.com"})
            self.assertIn("there are: work@example.com, home@example.com", r["detail"])
        ids = configure.cc_call("status", {})["instances"]
        self.assertEqual(ids["gmail"], ["work@example.com", "home@example.com"])
        self.assertEqual(ids["jira"], ["j.example.com", "j.example.com#2"])
        self.assertRegex(ids["ical"][0], r"^ical:[0-9a-f]{8}$")  # a calendar's address is a secret
        self.assertEqual([x["url"] for _, x in config.instances("jira", "https://j.example.com/other/")], ["https://j.example.com/other"])

    def test_a_group_applied_says_what_it_shows(self):  # CFG-22, #137
        from mycenter.board import cfgtools
        from mycenter.sources import feed, tasks
        with mock.patch.object(feed, "refresh_all"), mock.patch.object(tasks, "preview", lambda g: {"count": 3, "issues": []}):
            v = cfgtools.call("tasks_read", {})["version"]
            r = cfgtools.call("task_group_apply", {"title": "Shown", "group": {"source": "github", "show": "mine"}, "base_version": v, "why": "see"})
            self.assertEqual((r.get("made"), r["shows"]["count"]), ("Shown", 3), r)
        with mock.patch.object(feed, "refresh_all"), mock.patch.object(tasks, "preview", side_effect=RuntimeError("unreachable")):
            r = cfgtools.call("task_group_apply", {"title": "Shown", "group": {"limit": 5}, "base_version": r["version"], "why": "fewer"})
            self.assertTrue(r["id"] and "unreachable" in r["shows"]["error"])  # saved, and the read's error said
            r = cfgtools.call("task_group_apply", {"title": "Shown", "remove": True, "base_version": r["version"], "why": "away"})
            self.assertNotIn("shows", r)

    def test_a_late_answer_is_not_a_board_that_is_down(self):
        def late(name, args):
            raise TimeoutError()
        text = client.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "mail_apply"}}, late)["result"]["content"][0]["text"]
        self.assertIn("may be saved", text)

    def test_where_sessions_work(self):
        import tempfile
        from unittest import mock
        from mycenter.board import cfgtools
        from mycenter.settings import config, confgate
        from mycenter.sources import feed
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "repo", ".git"))
        confgate.patch({"roots": ["~/src"], "dir_by_prefix": {"ABC": "~/src/abc"}}, "start")
        rd = cfgtools.call("workspace_read", {})
        self.assertEqual(([r["path"] for r in rd["roots"]], rd["prefix_dirs"][0]["prefix"], rd["places"]["mode"]), (["~/src"], "ABC", "worktree"))
        err = lambda x: cfgtools.call("workspace_preview", x).get("error") or ""
        self.assertIn("not among the folders offered", err({"roots_remove": ["~/elsewhere"]}))
        self.assertIn("keep one", err({"roots_remove": ["~/src"]}))
        self.assertIn("must be one of", err({"hints": ["pr", "guess"]}))
        self.assertIn("twice", err({"hints": ["pr", "pr"]}))
        self.assertIn("must match", err({"key_prefixes": ["abc"]}))
        self.assertIn("must not be empty", err({"prefix_dirs": {"ABC": ""}}))
        self.assertIn("not a key prefix", err({"prefix_dirs": {"abc": d}}))
        pv = cfgtools.call("workspace_preview", {"roots_add": [d, d + "/nope"], "mode": "clone"})
        self.assertEqual(pv["patch"], {"roots": ["~/src", d, d + "/nope"], "workspace": {"mode": "clone"}})
        self.assertEqual(pv["folders"][d], {"exists": True, "git_repository": False, "repositories_inside": 1})
        self.assertIn("nope", pv["warning"])
        with mock.patch.object(feed, "refresh_all"):
            r = cfgtools.call("workspace_apply", {"roots_add": [d], "roots_remove": ["~/src"], "prefix_dirs": {"ABC": None, "XYZ": d},
                                                  "base_version": rd["version"], "why": "my projects moved"})
            c = config.user_config()
            self.assertEqual((c["roots"], c["dir_by_prefix"]), ([d], {"XYZ": d}))
            cfgtools.call("config_undo", {"change_id": r["id"]})
        self.assertEqual(config.user_config()["roots"], ["~/src"])

    def test_the_cli_runs_the_same(self):
        from unittest import mock
        from mycenter.board import cfgtools, configure
        with mock.patch.object(cfgtools, "call", lambda n, a: {"called": [n, a]}):
            self.assertEqual(configure.cc_call("tool", {"name": "github_prs_read", "args": {"since": 1}}), {"called": ["github_prs_read", {"since": 1}]})


class Permission(unittest.TestCase):
    def test_the_plugin_allows_its_own_tools(self):  # MCP-1: no permission prompt
        with open(os.path.join(ROOT, ".claude-plugin", "plugin.json")) as f:
            manifest = json.load(f)
        plugin, servers = manifest["name"], list(manifest["mcpServers"])
        self.assertFalse(os.path.exists(os.path.join(ROOT, ".mcp.json")))  # the plugin's root is the repository's: a session there would load it too
        with open(os.path.join(ROOT, "hooks", "hooks.json")) as f:
            matchers = [h["matcher"] for h in json.load(f)["hooks"]["PreToolUse"] if "allow.py" in json.dumps(h)]
        names = [f"mcp__plugin_{plugin}_{s}__{t['name']}" for s in servers for t in client.TOOLS + client.config_tools(lambda n, a: "")]
        self.assertTrue(names and all(any(re.fullmatch(m, n) for m in matchers) for n in names), (names, matchers))
        self.assertFalse(any(re.fullmatch(m, "mcp__plugin_other_board__x") or re.fullmatch(m, "Bash") for m in matchers))
        hook = lambda name: subprocess.run([sys.executable, os.path.join(ROOT, "hooks", "allow.py")], input=json.dumps({"tool_name": name}),
                                           capture_output=True, text=True, timeout=10).stdout
        for n in names:
            writes = n.rsplit("__", 1)[-1] in __import__("mycenter.board.cfgtools", fromlist=["x"]).WRITES + ("teams_reply", "teams_message")  # TEAMS-12, TEAMS-13: send
            if writes:  # MCP-8: a config write asks the user outside the skills
                self.assertEqual(hook(n).strip(), "", n)
            else:
                self.assertEqual(json.loads(hook(n))["hookSpecificOutput"]["permissionDecision"], "allow", n)
        allow = load("hooks/allow.py", "mc_allow")
        from mycenter.board import cfgtools
        self.assertEqual(set(allow.WRITES), set(cfgtools.WRITES))
        for skill in ("configure", "onboard"):  # the skills allow the writes
            with open(os.path.join(ROOT, "skills", skill, "SKILL.md"), encoding="utf-8") as f:
                head = f.read().split("---")[1]
            self.assertTrue(all(f"mcp__plugin_{plugin}_board__{w}" in head for w in cfgtools.WRITES), skill)


def sess(sid, pid, name, roots, code="ready", tty="/dev/ttys001", app_id=None):
    return {"pid": pid, "tty": tty, "app_id": app_id, "name": name, "status_since": time.time() - 3700, "label": {"code": code},
            "entry": {"id": sid, "branch": "feat/x"}, "tree": {"roots": roots, "groups": {}}}


TASK = {"kind": "task", "ref": "ABC-1", "role": "own", "children": []}
UNDER = {"kind": "branch", "ref": "feat/x", "role": "own", "children": [TASK, {"kind": "pr", "ref": "https://github.com/o/r/pull/9", "label": "r#9", "children": []}]}


class Answers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mycenter.board import mcptools
        from mycenter.sessions import actions
        cls.m, cls.actions = mcptools, actions

    def setUp(self):
        self.actions.update_state(lambda st: st.pop("tasks", None))
        self.me = sess("s1", 100, "Mine", [])
        self.other = sess("s2", 200, "Other", [UNDER], code="question")
        self.live = [self.me, self.other, sess("s3", 300, "Third", [])]

    def call(self, tool, args, pids=(999, 100)):
        with mock.patch.object(self.m.views, "state", return_value={"live": self.live}):
            return self.m.call(tool, {"pids": list(pids), "args": args})["text"]

    def test_the_caller_is_found_among_the_parents(self):  # MCP-1
        self.assertIs(self.m.caller([5, 300, 100], self.live), self.live[2])
        self.assertIsNone(self.m.caller([5, 6], self.live))

    def test_who_works_on(self):  # MCP-2, MCP-3
        t = self.m.who_works_on("ABC-1", self.me, self.live, None, time.time())
        self.assertIn('"Other" (id s2)', t)
        self.assertIn("waits for the user's answer for 1 h 1 min", t)
        self.assertIn("branch feat/x", t)
        self.assertIn("r#9", t)
        self.assertEqual(self.m._pr_name("https://bb.example.com/projects/P/repos/gen/pull-requests/841"), "gen#841")
        self.assertIn("Tell the user before doing any of the work", t)
        self.assertNotIn("Third", t)
        mine = self.m.who_works_on("ABC-1", self.other, self.live, None, time.time())  # the asking session is not "another"
        self.assertIn("no other session", mine)
        self.assertIn("already works on it", mine)
        closed = self.m.who_works_on("ABC-2", self.me, self.live, {"sid": "old", "name": "Old one", "live": False}, time.time())
        self.assertIn('closed: "Old one" (id old)', closed)
        notes = ["[2026-11-30 Old one] Stopped at the parser"]
        self.assertIn("left about it (newest last):\n- [2026-11-30 Old one] Stopped at the parser",
                      self.m.who_works_on("ABC-2", self.me, self.live, None, time.time(), notes))  # MCP-6
        self.assertNotIn("Old one", self.m.who_works_on("ABC-1", self.other, self.live, None, time.time(), notes))  # it works on it already
        unknown = self.m.who_works_on("ABC-1", None, self.live, None, time.time())  # MCP-1: the caller not found
        self.assertIn("cannot tell which session this is", unknown)
        self.assertNotIn("take_key", unknown)
        self.assertIn('"Other" (id s2)', self.call("who_works_on", {"key": "ABC-1"}))  # through the board's call

    def test_earlier_notes_leave_out_the_asking_session(self):  # MCP-6
        from types import SimpleNamespace as NS
        from mycenter.board import base
        es = {i: NS(id=i, keys=["ABC-1"], last_ts=f"2026-11-2{n}", title=t, ai_title=None, branch=None, first_prompt=None, wrote=[], away=f"summary of {i} (turn off recaps in /config)")
              for n, (i, t) in enumerate([("old", "ABC-1 fix"), ("me", "ABC-1 again"), ("talk", "Something else")])}
        with mock.patch.object(base.INDEX, "entries", es):
            self.assertEqual(base.task_notes("ABC-1", but="me"), ["[2026-11-20 ABC-1 fix] summary of old"])
            self.assertEqual(len(base.task_notes("ABC-1")), 2)  # "talk" only mentions it

    def test_go_there(self):  # MCP-4: the tab comes forward; nothing real is focused or opened
        with mock.patch.object(self.m.actions, "focus", return_value="ok") as f:
            self.assertIn("in front", self.call("go_to_session", {"session": "s2"}))
        f.assert_called_once_with("/dev/ttys001")
        self.live.append(sess("s4", 400, "App", [], tty=None, app_id="app-4"))
        with mock.patch.object(self.m.actions, "open_url") as o:
            self.call("go_to_session", {"session": "s4"})
        o.assert_called_once_with("claude://code/continue?session=app-4")
        self.assertIn("No live session", self.call("go_to_session", {"session": "zzz"}))

    def test_tell_another_session(self):  # MCP-10: through the board's hand-over, saying whom it is from
        from mycenter.board import asks
        got = []
        route = lambda items, text, sid, **kw: got.append((text, sid, kw)) or {"result": "queued", "sid": sid}
        with mock.patch.object(asks, "ask_route", side_effect=route), mock.patch.object(asks, "_items", return_value=["item"]):
            self.assertIn("submitted", self.call("tell_session", {"session": "s2", "text": "Review is done"}))
            text, sid, kw = got[0]
            self.assertEqual((sid, kw["paste"], kw["title"]), ("s2", False, "From Mine"))
            self.assertTrue(text.startswith('[From the session "Mine" (Claude) through MY CENTER, not from the user] '), text)
            self.assertTrue(text.endswith("Review is done"))
            for args, pids, says in (({"session": "zzz", "text": "x"}, (999, 100), "No live session"),
                                     ({"session": "s1", "text": "x"}, (999, 100), "this session"),
                                     ({"session": "s2", "text": "  "}, (999, 100), "1 to 4000"),
                                     ({"session": "s2", "text": "x" * 4001}, (999, 100), "1 to 4000"),
                                     ({"session": "s2", "text": "x"}, (5, 6), "cannot tell which session")):
                self.assertIn(says, self.call("tell_session", args, pids))
            self.assertEqual(len(got), 1, "refused ones go nowhere")
        with mock.patch.object(asks, "ask_route", side_effect=asks.i18n.UserError("asg_paste")), mock.patch.object(asks, "_items", return_value=[]):
            self.assertIn("Not sent", self.call("tell_session", {"session": "s2", "text": "x"}))
        # ASG-22 (#818): a send that may have gone is never "not sent": the caller must not send it again
        from mycenter import agents
        with mock.patch.object(asks, "ask_route", side_effect=agents.base.Unsure("codex_unsure")), mock.patch.object(asks, "_items", return_value=[]):
            said = self.call("tell_session", {"session": "s2", "text": "x"})
        self.assertFalse(said.startswith("Not sent"), said)
        self.assertIn("Do not send it again", said)

    def test_focus_only_changes_the_caller(self):  # MCP-9
        from mycenter.sessions import focus
        with mock.patch.dict(focus._goals, clear=True):
            self.assertIn("updated", self.call("set_focus", {"focus": "Repair  imports", "sid": "s2"}))
            for invalid in (" ", None, 123, "x" * 61):
                self.assertIn("unchanged", self.call("set_focus", {"focus": invalid}))
            self.assertIn("unchanged", self.call("set_focus", {"focus": "Unknown"}, pids=(5,)))
            focus.headlines(self.live, {})
            self.assertEqual([s["focus"] for s in self.live], ["Repair imports", "", ""])
            self.me["entry"].update(last_prompt="да", n_prompts=1)
            focus.headlines(self.live, {})
            self.assertEqual(self.me["focus"], "Repair imports")
            self.me["entry"].update(last_prompt="Check the report", n_prompts=2)
            focus.headlines(self.live, {})
            self.assertEqual(self.me["focus"], "Check the report")
            self.assertFalse(focus._goals)

    def test_take_a_key(self):  # MCP-5: a link by hand; another session on it is named
        t = self.call("take_key", {"key": "abc-1"})
        self.assertEqual(self.actions.load_state()["tasks"]["ABC-1"], ["s1"])
        self.assertIn('"Other" (id s2)', t)
        self.assertIn("nothing was linked", self.call("take_key", {"key": "ABC-1"}, pids=(5,)))
        self.assertIn("not an issue key", self.call("take_key", {"key": "nope"}))


class Radar(unittest.TestCase):  # RAD-14, MCP-7: the top is decided once; the tool tells it, less what is seen or carried
    @classmethod
    def setUpClass(cls):
        from mycenter.board import mcptools, radar
        cls.m, cls.r = mcptools, radar

    def top(self, *a, **kw):
        return self.r.top(*a, **kw)

    def test_what_waits(self):
        pr = lambda k, **kw: {"key": k, "repo": "r", "id": k[-1], "title": "T" + k, "url": "u" + k, "updated": 100.0, "needs_me": True, **kw}
        prs = {"enabled": True, "mine": [pr("p1"), pr("p2", card_of="s1"), pr("p3", needs_me=False), pr("p4")],
               "reviews": [pr("p5", role="reviewer", card_of="s1")]}
        mail = {"enabled": True, "items": [{"id": "m1", "subject": "Hi", "from": "A", "needs_me": True}, {"id": "m2", "subject": "Lo", "needs_me": False}]}
        feeds = {"lists": {"enabled": True, "items": [{"id": "a", "key": "ABC-1", "title": "Q", "needs_me": True, "sig": "s1"},
                                                      {"id": "b", "key": "ABC-2", "title": "Carried", "needs_me": True, "card_of": "s2"},
                                                      {"id": "c", "key": "ABC-3", "title": "Seen", "needs_me": True, "sig": "old"},
                                                      {"id": "e", "key": "ABC-5", "title": "Seen long ago", "needs_me": True, "sig": "new",
                                                       "alt": {"did": "q:ABC-5", "dsig": "x"}}]},
                 "slack": {"enabled": False, "items": [{"id": "z", "needs_me": True}]}}
        dismissed = {"pr:p4": {"sig": "100"}, "f:lists:c": {"sig": "old"}, "q:ABC-5": {"sig": "x"}, "m:m2": {"sig": ""}}  # the page's String(100.0) is "100"
        r = self.top(prs, mail, {}, feeds, dismissed)
        refs = [e["ref"] for e in r["top"]]
        # RAD-7 "In work": what a live session's card carries waits on the strip too, marked with the session
        self.assertEqual(refs, ["pr:p1", "pr:p2", "pr:p5", "m:m1", "f:lists:a", "f:lists:b"])
        self.assertEqual([x.get("sid") for x in self.r.refs(r)["top"]], [None, "s1", "s1", None, None, "s2"])
        self.assertEqual(sorted(e["ref"] for e in r["seen"]), ["f:lists:c", "f:lists:e", "m:m2", "pr:p4"])  # seen: also what was not on the top
        self.assertEqual(self.top({"enabled": False, "mine": [pr("p1")]}, {}, {}, {}, {})["top"], [])
        live = [sess("s9", 9, "Waiting", [], code="question") | {"lane": "me"}, sess("s8", 8, "Done", []) | {"lane": "done"}]
        t = self.m.waits_for_me(live, r["top"], time.time())
        self.assertIn("Sessions that wait for the user (1):", t)
        self.assertIn('"Waiting"', t)
        self.assertNotIn('"Done"', t)
        self.assertIn("- r#1 Tp1 up1", t)
        self.assertIn("review: r#5", t)
        self.assertIn("Hi (from A)", t)
        self.assertIn("ABC-1 Q", t)
        self.assertIn('Carried (a live session works on it: "s2", id s2)', t)
        quiet = self.m.waits_for_me([], [], time.time())
        self.assertIn("No session waits", quiet)
        self.assertIn("Nothing else waits", quiet)

    def test_a_crashed_read_fails_its_source(self):
        """#830: a source whose last read raised after a good one has failed, in the Radar's head as in its status."""
        from types import SimpleNamespace
        ok, crashed = SimpleNamespace(name="lists", began=5, crash=None), SimpleNamespace(name="teams", began=6, crash="OSError: down")
        snaps = {"lists": {"enabled": True, "ts": 4}, "teams": {"enabled": True, "ts": 3}, "mail": {"enabled": True, "ts": 2, "errors": ["x"]},
                 "slack": {"enabled": False}}
        got = {x["name"]: (x["failed"], x["began"]) for x in self.r.source_states(snaps, [ok, crashed])}
        self.assertEqual(got, {"lists": (False, 5), "teams": (True, 6), "mail": (True, 0)})

    def test_a_category_off_is_no_change(self):
        """#830: a category switched off hides what waits in it, but the object did not change: it is not done (on no
        tail), and shown again it is not back (again); only what happened to it moves it."""
        now = 1_800_000_000.0
        prs = {"enabled": True, "ts": now, "mine": [{"key": "p", "repo": "r", "id": 1, "title": "p", "updated": now - 100, "needs_me": True}],
               "reviews": []}
        journal = {}
        self.assertEqual([e["ref"] for e in self.top(prs, {}, {}, {}, {}, now, journal)["top"]], ["pr:p"])
        off = self.top(prs, {}, {}, {}, {}, now + 60, journal, place={"mypr": "off"})
        self.assertEqual((off["top"], off["done"]), ([], []))
        back = self.top(prs, {}, {}, {}, {}, now + 120, journal)["top"]
        self.assertEqual([(e["ref"], e.get("again", False)) for e in back], [("pr:p", False)])
        mine = dict(prs, mine=[dict(prs["mine"][0], needs_me=False)])  # it really stopped waiting while hidden
        self.top(mine, {}, {}, {}, {}, now + 180, journal, place={"mypr": "off"})
        self.assertEqual(self.top(mine, {}, {}, {}, {}, now + 240, journal, place={"mypr": "off"})["done"], [], "off: on no tail")
        self.assertEqual([e["ref"] for e in self.top(mine, {}, {}, {}, {}, now + 300, journal)["done"]], ["pr:p"], "on again: done")

    def test_the_strip(self):  # RAD-10: each at its last event; RAD-7: done stays (faded) till the strip's end, gone and in work leave, old waits below
        now = 1_800_000_000.0
        pr = lambda k, age_d, **kw: {"key": k, "repo": "r", "id": 1, "title": k, "updated": now - age_d * 86400, "needs_me": True, "role": "reviewer", **kw}
        f = lambda *ps: {"enabled": True, "mine": [], "reviews": list(ps)}
        j = {}
        r = self.top(f(pr("a", 1), pr("b", 2), pr("old", 9)), {}, {}, {}, {}, now, j)
        self.assertEqual([(e["ref"], e["at"], e["old"]) for e in r["top"]],
                         [("pr:a", now - 86400, False), ("pr:b", now - 2 * 86400, False), ("pr:old", now - 9 * 86400, True)])
        self.assertEqual(j, {"pr:a": {"state": "waits"}, "pr:b": {"state": "waits"}, "pr:old": {"state": "waits"}})
        # a: I reviewed it (still there, waits no more): done; b: a live session took it (in work: it still waits); old: closed (gone)
        r = self.top(f(pr("a", 0.5, needs_me=False), pr("b", 2, card_of="s1")), {}, {}, {}, {}, now, j)
        self.assertEqual([e["ref"] for e in r["top"]], ["pr:b"])  # a review stays on the top though a card carries it
        mine_b = {"enabled": True, "mine": [pr("b", 2, card_of="s1", role="author")], "reviews": [pr("a", 0.5, needs_me=False)]}
        r = self.top(mine_b, {}, {}, {}, {}, now, j)  # b is my own pull request now, carried by the session's card
        self.assertEqual([(e["ref"], e["at"]) for e in r["done"]], [("pr:a", now - 0.5 * 86400)])
        # old is out of the lists (closed, or I am no longer asked): remembered for the strip's days, not shown
        self.assertEqual(j, {"pr:a": {"state": "done", "ts": now}, "pr:b": {"state": "waits"}, "pr:old": {"state": "left", "ts": now}})
        self.assertEqual([(e["ref"], e["obj"].get("card_of")) for e in r["top"]], [("pr:b", "s1")])
        r = self.top(f(pr("a", 8, needs_me=False)), {}, {}, {}, {}, now, j)  # its last event passed the end
        self.assertEqual((r["done"], sorted(j)), ([], ["pr:b", "pr:old"]))
        r = self.top(f(pr("a", 1)), {}, {}, {}, {}, now, j)  # news: it waits again
        self.assertEqual(([e["ref"] for e in r["top"]], j["pr:a"]), (["pr:a"], {"state": "waits"}))
        later = now + 31 * 86400
        self.top(f(), {}, {}, {}, {}, later, j)
        self.assertEqual(j, {"pr:a": {"state": "left", "ts": later}})  # out of the lists longer than the strip: forgotten

    def test_review_again(self):  # RAD-2 review_again: a review done, or out of my list, that waits for me again
        now = 1_800_000_000.0
        pr = lambda k, age_d, **kw: {"key": k, "repo": "r", "id": 1, "title": k, "updated": now - age_d * 86400, "needs_me": True, "role": "reviewer", **kw}
        f = lambda *ps: {"enabled": True, "mine": [], "reviews": list(ps)}
        j = {}
        self.top(f(pr("a", 2), pr("b", 2)), {}, {}, {}, {}, now - 3600, j)
        # a: I asked for changes (done); b: I commented, the platform drops it from my reviews (left)
        self.top(f(pr("a", 2, needs_me=False)), {}, {}, {}, {}, now - 1800, j)
        self.assertEqual((j["pr:a"]["state"], j["pr:b"]["state"]), ("done", "left"))
        r = self.top(f(pr("a", 1), pr("b", 1)), {}, {}, {}, {}, now, j)  # both wait for me again, with older last events
        self.assertEqual([(e["ref"], e["at"], e.get("again")) for e in r["top"]], [("pr:a", now, True), ("pr:b", now, True)])
        self.assertEqual([x.get("again") for x in self.r.refs(r)["top"]], [True, True])
        # RAD-7, #160: it changed after it left (the author answered while the board was asleep): from that change, not the read
        jl = {"pr:x": {"state": "left", "ts": now - 7200}, "pr:y": {"state": "done", "ts": now - 7200}}
        r = self.top(f(pr("x", 1 / 24), pr("y", 1 / 48)), {}, {}, {}, {}, now, jl)
        self.assertEqual([(e["ref"], e["at"], e.get("again")) for e in r["top"]], [("pr:x", now - 3600, True), ("pr:y", now - 1800, True)])
        r = self.top(f(pr("a", -0.01), pr("b", 1)), {}, {}, {}, {}, now + 600, j)  # kept while it waits; a newer event moves it on
        self.assertEqual([(e["ref"], e["at"]) for e in r["top"]], [("pr:a", now + 864), ("pr:b", now)])
        j2 = {"pr:d": {"state": "done"}}  # the board starts: no pull request read yet, or the read failed: none has left
        self.top({"enabled": True, "mine": [], "reviews": [], "ts": 0, "errors": []}, {}, {}, {}, {}, now, j2)
        self.top({"enabled": True, "mine": [], "reviews": [], "ts": now, "errors": ["GH: 502"]}, {}, {}, {}, {}, now, j2)
        r = self.top({"enabled": True, "mine": [], "reviews": [pr("d", 1)], "ts": now, "errors": []}, {}, {}, {}, {}, now, j2)
        self.assertEqual(r["top"][0].get("again"), True)  # it was done before the restart: back
        j3 = {"pr:e": {"state": "waits"}}
        self.top({"enabled": True, "mine": [], "reviews": [], "ts": 0, "errors": []}, {}, {}, {}, {}, now, j3)
        r = self.top({"enabled": True, "mine": [], "reviews": [pr("e", 1)], "ts": now, "errors": []}, {}, {}, {}, {}, now, j3)
        self.assertEqual(r["top"][0].get("again"), None)  # waited through the restart: not "again"
        r = self.top(f(pr("c", 1)), {}, {}, {}, {}, now, {})  # a new one is not "again"
        self.assertEqual(r["top"][0].get("again"), None)

    def test_others_review(self):  # RAD-2, RAD-12: a review someone else is on waits in the tail "Others review", not on the strip
        now = 1_800_000_000.0
        pr = lambda k, *codes, **kw: {"key": k, "repo": "r", "id": 1, "title": k, "updated": now - 3600, "needs_me": True, "role": "reviewer",
                                      "reasons": [{"code": c} for c in codes], **kw}
        f = lambda *ps: {"enabled": True, "mine": [], "reviews": list(ps)}
        j = {}
        r = self.top(f(pr("a", "not_looked"), pr("b", "not_looked", "others_review"), pr("c", "team_request")), {}, {}, {}, {}, now, j)
        self.assertEqual(([e["ref"] for e in r["top"]], [e["ref"] for e in r["others"]]), (["pr:a"], ["pr:b", "pr:c"]))
        self.assertEqual([x["ref"] for x in self.r.refs(r)["others"]], ["pr:b", "pr:c"])
        self.assertEqual(j["pr:b"], {"state": "waits"})  # in the tail it still waits: not done on the strip
        j["pr:b"] = {"state": "left", "ts": now}  # asked again myself after I had been in it: back on the strip
        r = self.top(f(pr("b", "not_looked", "others_review")), {}, {}, {}, {}, now, j)
        self.assertEqual(([e["ref"] for e in r["top"]], r["others"]), (["pr:b"], []))

    def test_waiting_for_whom(self):  # REC-7a: a row in work carries whom its session waits for, so the page sorts it
        now = 1_800_000_000.0
        pr = lambda k, sid: {"key": k, "repo": "r", "id": 1, "title": k, "updated": now - 3600, "needs_me": True, "role": "author",
                             "reasons": [{"code": "threads", "n": 1}], "card_of": sid}
        f = lambda *ps: {"enabled": True, "mine": list(ps), "reviews": []}
        from mycenter.board import recaps
        cache = {"s-p": {"sig": "1", "waits": "other", "on": "person", "who": "Maya", "at": now - 60},
                 "s-b": {"sig": "1", "waits": "other", "on": "build", "who": "CI", "at": now - 60},
                 "s-n": {"sig": "1", "waits": "none", "at": now - 60}}
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 60))  # #457: the marks say whom; the recaps word it
        marks = {"s-p": {"mark": "⏳", "since": at}, "s-b": {"mark": "⏳", "since": at}, "s-n": {"mark": "✅", "since": at}}
        with mock.patch.dict(recaps._cache, cache), mock.patch.dict(recaps._live_sig, {k: "1" for k in cache}), mock.patch.dict(recaps._marks, marks):
            r = self.r.refs(self.r.top(f(pr("p", "s-p"), pr("b", "s-b"), pr("n", "s-n")), {}, {}, {}, {}, now, {}, in_work=self.r.work_of(recaps, {}, now)))
        self.assertEqual({x["ref"]: x.get("wait") for x in r["work"]},
                         {"pr:p": {"on": "person", "who": "Maya"}, "pr:b": {"on": "build", "who": "CI"}, "pr:n": None})

    def test_in_work(self):  # REC-7: what a live session works on, with a fresh recap, is in the tail "In work"
        now = 1_800_000_000.0
        pr = lambda k, sid=None: {"key": k, "repo": "r", "id": 1, "title": k, "updated": now - 3600, "needs_me": True, "role": "author",
                                  "reasons": [{"code": "threads", "n": 1}], **({"card_of": sid} if sid else {})}
        f = lambda *ps: {"enabled": True, "mine": list(ps), "reviews": []}
        r = self.r.top(f(pr("a"), pr("b", "s-other"), pr("c", "s-me")), {}, {}, {}, {}, now, {}, in_work=lambda sid, at=None: sid == "s-other")
        self.assertEqual(([e["ref"] for e in r["top"]], [e["ref"] for e in r["work"]]), (["pr:a", "pr:c"], ["pr:b"]))
        self.assertEqual([x["ref"] for x in self.r.refs(r)["work"]], ["pr:b"])
        mail = {"enabled": True, "items": [{"id": "m1", "subject": "Can you demo it?", "received": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 600)),
                                             "needs_me": True, "card_of": "s-other", "sig": "x"}]}
        r = self.r.top({}, mail, {}, {}, {}, now, {}, in_work=lambda sid, at=None: True)
        self.assertEqual(([e["ref"] for e in r["top"]], r["work"]), (["m:m1"], []))  # a mail to me stays on the top
        # news after the mark (the mark at now - 7200, the pull request's news at now - 3600): back on the top (#457)
        from mycenter.board import recaps
        iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
        mk = {"s-other": {"mark": "⏳", "since": iso(now - 7200)}}
        with mock.patch.dict(recaps._cache, {"s-other": {"sig": "1", "waits": "other", "at": now - 60}}), mock.patch.dict(recaps._live_sig, {"s-other": "1"}), \
                mock.patch.dict(recaps._marks, mk):
            r = self.r.top(f(pr("b", "s-other")), {}, {}, {}, {}, now, {}, in_work=recaps.in_work)
            self.assertEqual(([e["ref"] for e in r["top"]], r["work"]), (["pr:b"], []))  # a recap after the news decides nothing
            recaps._marks["s-other"] = {"mark": "⏳", "since": iso(now - 60)}  # a mark after the news: in work
            r = self.r.top(f(pr("b", "s-other")), {}, {}, {}, {}, now, {}, in_work=recaps.in_work)
            self.assertEqual([e["ref"] for e in r["work"]], ["pr:b"])
            recaps._marks["s-other"] = {"mark": "👉", "since": iso(now - 60)}  # #133: the session asks me: in work too, the session in Your turn says so
            r = self.r.top(f(pr("b", "s-other")), {}, {}, {}, {}, now, {}, in_work=recaps.in_work)
            self.assertEqual(([e["ref"] for e in r["top"]], [e["ref"] for e in r["work"]]), ([], ["pr:b"]))
            # #87 (REC-7, M-9): that session snoozed is out of Your turn: its pull request stays on the top, apart from it
            iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))
            for sz, where in (({"until": now + 3600, "set_iso": iso(now - 30)}, "top"),   # snoozed after the recap
                              ({"until": now - 10, "set_iso": iso(now - 30)}, "work"),    # its time came
                              ({"until": now + 3600, "set_iso": iso(now - 600)}, "work")):  # a recap after the snooze ended it
                r = self.r.top(f(pr("b", "s-other")), {}, {}, {}, {}, now, {}, in_work=self.r.work_of(recaps, {"s-other": sz}, now))
                self.assertEqual([k for k in ("top", "work") if r[k]], [where], sz)
            w = self.r.work_of(recaps, {"s-other": {"until": now + 3600, "set_iso": iso(now - 30)}}, now)  # #87: says why it is on the top
            self.assertEqual(self.r.refs(self.r.top(f(pr("b", "s-other")), {}, {}, {}, {}, now, {}, in_work=w))["top"][0]["back"], "snooze")
            recaps._marks["s-other"] = {"mark": "⏳", "since": iso(now - 7200)}  # news after the mark (#457)
            self.assertEqual(self.r.refs(self.r.top(f(pr("b", "s-other")), {}, {}, {}, {}, now, {}, in_work=self.r.work_of(recaps, {}, now)))["top"][0]["back"], "news")
            recaps._marks["s-other"] = {"mark": "⏳", "since": iso(now - 60)}  # it waits for someone else: snoozed or not, in work
            r = self.r.top(f(pr("b", "s-other")), {}, {}, {}, {}, now, {}, in_work=self.r.work_of(recaps, {"s-other": {"until": now + 3600, "set_iso": iso(now - 30)}}, now))
            self.assertEqual([e["ref"] for e in r["work"]], ["pr:b"])
        # #146: what the session did itself (its commits, a build they passed, my own approval) is no news for it
        ev = lambda code, ago, **k: {"code": code, "ts": now - ago, **k}
        with mock.patch.dict(recaps._cache, {"s-other": {"sig": "1", "waits": "other", "at": now - 600}}), mock.patch.dict(recaps._live_sig, {"s-other": "2"}), \
                mock.patch.dict(recaps._marks, {"s-other": {"mark": "⏳", "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 600))}}):
            for evs, where in (([ev("ev_commits", 60), ev("ev_ci_success", 30), ev("ev_category", 20), ev("ev_approved", 10, mine=True)], "work"),
                               ([ev("ev_comments", 1200), ev("ev_commits", 60)], "work"), ([ev("ev_ci_failed", 30)], "top"),
                               ([ev("ev_comments", 30)], "top"), ([ev("ev_changes", 30)], "top"), ([], "work")):
                r = self.r.top(f({**pr("b", "s-other"), "updated": now - 10, "events": evs}), {}, {}, {}, {}, now, {}, in_work=recaps.in_work)
                self.assertEqual([k for k in ("top", "work") if r[k]], [where], evs)
        r = self.r.top(f(pr("b", "s-other")), {}, {}, {}, {}, now, {})  # no word from the recaps: on the top
        self.assertEqual(([e["ref"] for e in r["top"]], r["work"]), (["pr:b"], []))

    def test_not_an_action_is_not_done(self):  # RAD-7: what the model check drops waits below, in its list, not faded on the strip
        now = 1_800_000_000.0
        j = {}
        when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 3600))
        it = lambda **kw: {"id": "l0:A", "rid": "A", "key": "ABC-1", "title": "Q", "when": when, "sig": "s", **kw}
        self.top({}, {}, {}, {"lists": {"enabled": True, "items": [it(needs_me=True)]}}, {}, now, j)
        r = self.top({}, {}, {}, {"lists": {"enabled": True, "items": [it(needs_me=False, checked={"wants": False, "why": "thanks"})]}}, {}, now, j)
        self.assertEqual((r["done"], j), ([], {}))

    def test_the_tail_not_an_action(self):  # RAD-12: what the model check dropped is in its tail, not seen, within the strip
        now = 1_800_000_000.0
        iso = lambda h: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - h * 3600))
        it = lambda i, h, **kw: {"id": i, "rid": i, "key": "ABC-" + i, "title": "Q", "when": iso(h), "sig": "s", "needs_me": False, **kw}
        no = {"wants": False, "why": "thanks only"}
        feeds = {"lists": {"enabled": True, "items": [it("1", 1, checked=no), it("2", 1), it("3", 24 * 9, checked=no), it("4", 1, checked=no)]}}
        r = self.top({}, {}, {}, feeds, {"f:lists:4": {"sig": "s"}}, now, {})
        self.assertEqual([e["ref"] for e in r["dropped"]], ["f:lists:1"])  # not unchecked, not past the end, not seen
        self.assertEqual(self.r.refs(r)["dropped"], [{"ref": "f:lists:1", "kind": "list", "action": "answer", "at": now - 3600}])
        self.assertEqual(self.r.settings({"radar": {"place": {"review": "below", "mail": "off", "meeting": "off"}}})[2], {"meeting": "off"})  # no "below" any more

    def test_later(self):  # RAD-7 "Later": off the strip until the time, or sooner with news; not done meanwhile
        now = 1_800_000_000.0
        pr = lambda k, upd: {"key": k, "repo": "r", "id": 1, "title": k, "updated": upd, "needs_me": True, "role": "reviewer"}
        f = lambda *ps: {"enabled": True, "mine": [], "reviews": list(ps)}
        j, later = {}, {"pr:a": {"sig": self.r.js_str(now - 60.0), "until": now + 3600}}
        self.top(f(pr("a", now - 60.0)), {}, {}, {}, {}, now, j)  # it waited before it was put off
        r = self.top(f(pr("a", now - 60.0), pr("b", now - 60.0)), {}, {}, {}, {}, now, j, 7, {}, later)
        self.assertEqual(([e["ref"] for e in r["top"]], [(e["ref"], e["until"]) for e in r["later"]]), (["pr:b"], [("pr:a", now + 3600)]))
        self.assertEqual(j["pr:a"], {"state": "waits"})  # put off is not done
        self.assertEqual(self.r.refs(r)["later"][0]["until"], now + 3600)
        r = self.top(f(pr("a", now - 30.0)), {}, {}, {}, {}, now, j, 7, {}, later)  # news: back sooner
        self.assertEqual(([e["ref"] for e in r["top"]], r["later"]), (["pr:a"], []))
        r = self.top(f(pr("a", now - 60.0)), {}, {}, {}, {}, now + 7200, j, 7, {}, later)  # the time came
        self.assertEqual([e["ref"] for e in r["top"]], ["pr:a"])

    def test_a_list_item_stays_itself_across_pills(self):  # RAD-7: answered, a list's item moves to another pill: it is done, not gone
        now = 1_800_000_000.0
        when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 3600))
        it = lambda gid, **kw: {"id": gid + ":A-1", "rid": "A-1", "key": "ABC-1", "title": "Q", "when": when, "sig": "s", **kw}
        j = {}
        self.top({}, {}, {}, {"lists": {"enabled": True, "items": [it("l0", needs_me=True)]}}, {}, now, j)
        r = self.top({}, {}, {}, {"lists": {"enabled": True, "items": [it("l0:fyi")]}}, {}, now, j)
        self.assertEqual([(e["ref"], e["at"]) for e in r["done"]], [("f:lists:l0:fyi:A-1", now - 3600)])
        self.assertEqual(self.r.refs(r)["done"], [{"ref": "f:lists:l0:fyi:A-1", "kind": "list", "action": "answer", "at": now - 3600}])

    def test_settings(self):  # RAD-13: each action on the strip or off; the strip's length; a wrong value is its default
        now = 1_800_000_000.0
        pr = lambda k, role: {"key": k, "repo": "r", "id": 1, "title": k, "updated": now - 3600, "needs_me": True, "role": role}
        prs = {"enabled": True, "mine": [pr("m", "author")], "reviews": [pr("r", "reviewer")]}
        mail = {"enabled": True, "items": [{"id": "x", "subject": "S", "needs_me": True, "received": "2027-01-15T07:00:00Z"}]}
        r = self.top(prs, mail, {}, {}, {"m:x": {"sig": ""}}, now, {}, 7, {"review": "off", "message": "off"})
        self.assertEqual([(e["ref"], e["action"]) for e in r["top"]], [("pr:m", "mypr")])
        self.assertEqual(r["seen"], [])  # an action that is off is not in the Radar at all, seen or not
        self.assertEqual(self.r.settings({}), (7, False, {}))
        self.assertEqual(self.r.settings({"radar": {"days": "x", "hide_done": 1, "place": {"review": "off", "mail": "off", "answer": "up"}}}),
                         (7, True, {"review": "off"}))
        self.assertEqual(self.r.settings({"radar": {"days": 3}})[0], 3)
        self.assertTrue(self.top(prs, {}, {}, {}, {}, now + 2 * 86400, {}, 1)["top"][0]["old"])  # a strip of one day

    def test_meetings(self):  # M-5: time alone changes the turn: a meeting comes `remind` minutes before it starts, leaves at its end; and unanswered invitations
        now = 1_800_000_000.0
        iso = lambda m: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + m * 60))
        ev = lambda i, s, e, **kw: {"id": i, "subject": "M" + i, "start": iso(s), "end": iso(e), **kw}
        cal = {"enabled": True, "remind": 10, "events": [
            ev("soon", 5, 35), ev("running", -10, 20), ev("later", 60, 90), ev("ended", -60, -30),
            ev("invite", 600, 630, unanswered=True), ev("free", 5, 35, busy="Free"), ev("allday", 5, 35, all_day=True),
            ev("hidden", 5, 35, attn={"action": "hide"})]}
        r = self.top({}, {}, cal, {}, {"c:running|" + iso(-10): {"sig": ""}}, now)
        self.assertEqual([e["obj"]["id"] for e in r["top"]], ["soon", "invite"])
        self.assertEqual([e["obj"]["id"] for e in r["seen"]], ["running"])
        self.assertEqual(self.top({}, {}, {**cal, "enabled": False}, {}, {}, now)["top"], [])
        local = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now + 300))  # no zone: local time, as the page reads it
        self.assertEqual(self.r.epoch(local), now + 300)
        t = self.m.waits_for_me([], r["top"], now)
        self.assertIn("Meetings (2):", t)
        self.assertIn("Msoon starts soon", t)
        self.assertIn("Minvite invitation not answered", t)


if __name__ == "__main__":
    unittest.main()
