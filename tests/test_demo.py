"""DEMO-1..DEMO-5: the demo's world, built from demo/scenario.json, is what the board reads as Claude Code's own."""
import json, os, shutil, tempfile, time, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import demo, recaps
from mycenter.sessions import core


class World(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        with open(demo.SCENARIO, encoding="utf-8") as f:
            self.sc = json.load(f)
        self.live = [s for s in self.sc["sessions"] if s.get("live")]
        self.now = time.time()
        self.w = demo.build(self.root, {s["id"]: 90001 + i for i, s in enumerate(self.live)}, now=self.now, home="/home/demo")

    def tearDown(self):
        shutil.rmtree(self.root)

    def sessions(self):
        idx = core.Index()
        idx.entries.clear()
        with mock.patch.object(core, "CLAUDE", self.w["claude"]), mock.patch.object(core, "alive", lambda pid: True), \
                mock.patch.object(core, "_proc", lambda pid: (None, 1)):
            return core.live_sessions(idx)

    def test_the_board_reads_it(self):  # DEMO-2: its sessions, their lanes as the scenario says
        got = {s["entry"]["id"]: (core.classify(s)[0], s["name"], s["entry"].get("color")) for s in self.sessions()}
        want = {s["id"]: ("busy" if s.get("state") == "busy" else None, s["name"], s.get("color")) for s in self.live}
        self.assertEqual(set(got), set(want))
        for sid, (lane, name, color) in want.items():
            self.assertEqual(got[sid][1:], (name, color))
            if lane:
                self.assertEqual(got[sid][0], lane)
        lanes = [v[0] for v in got.values()]
        self.assertIn("me", lanes)  # a question waits for me
        self.assertIn("done", lanes)

    def test_the_working_ones_show_their_step(self):
        want = {s["id"]: s["pending"][0] for s in self.live if s.get("state") == "busy"}
        got = {s["entry"]["id"]: s["entry"].get("pending_tool") for s in self.sessions() if s.get("status") == "busy"}
        self.assertGreater(len(want), 1)  # several at work at once
        self.assertEqual(got, want)

    def test_closed_ones_are_archived(self):  # closed sessions: transcripts, no registry entry
        files = [f for d, _, fs in os.walk(os.path.join(self.w["claude"], "projects")) for f in fs]
        self.assertEqual(len(files), len(self.sc["sessions"]))
        self.assertEqual(len(os.listdir(os.path.join(self.w["claude"], "sessions"))), len(self.live))

    def test_recaps_are_fresh(self):  # DEMO-4: of the sessions' last words, so no model is asked for them
        with open(os.path.join(self.w["data"], "recaps.json"), encoding="utf-8") as f:
            r = json.load(f)
        for s in self.sessions():
            sid = s["entry"]["id"]
            if s.get("status") != "busy":
                self.assertEqual(r["last"][sid]["sig"], recaps.sig_of(s["entry"]), s["name"])
                self.assertFalse(recaps.due(sid, recaps.sig_of(s["entry"]), False, self.now, r["last"]))
        with open(os.path.join(self.w["data"], "config.json"), encoding="utf-8") as f:
            self.assertIs(json.load(f)["radar"]["check"], False)

    def test_times_are_relative(self):
        self.assertEqual(demo.when("-1d2h30m", 100_000), 100_000 - 95_400)
        self.assertEqual(demo.when("+15m", 0), 900)
        with self.assertRaises(ValueError):
            demo.when("yesterday", 0)


class Alive(unittest.TestCase):
    """A live process is live and a gone one is not, on every OS (on Windows without sending it Ctrl+C)."""
    def test_alive(self):
        p = demo.stand_in()
        try:
            self.assertTrue(core.alive(p.pid))
        finally:
            p.terminate()
            p.wait()
        self.assertFalse(core.alive(p.pid))
        self.assertTrue(core.alive(os.getpid()))


class StandIn(unittest.TestCase):
    def test_no_terminal(self):  # DEMO-3: nothing the board does to it reaches a tab of the user's
        p = demo.stand_in()
        try:
            tty, _ = core._proc(p.pid)
            self.assertIsNone(tty)
            self.assertTrue(core.alive(p.pid))
        finally:
            p.terminate()
            p.wait()

    @unittest.skipIf(os.name == "nt", "pseudo-terminals are POSIX")
    def test_a_terminal_of_the_demos_own(self):
        """DEMO-3: with a pseudo-terminal of the demo's own the board takes the stand-in for a terminal session, and
        what it types goes through the demo's driver to the session's history: a prompt makes it work, /rename names
        it; no terminal of the user's is asked (the driver is the demo's for these ttys only)."""
        from mycenter.sessions import terminals
        p = demo.stand_in(pty=True)
        home = tempfile.mkdtemp()
        try:
            for _ in range(50):
                tty, _ = core._proc(p.pid)
                if tty:
                    break
                time.sleep(0.1)
            self.assertEqual(tty, p.tty)
            sid = "d0000002-0000-4000-8000-000000000405"
            os.makedirs(os.path.join(home, "sessions"))
            os.makedirs(os.path.join(home, "projects", "-w-repo"))
            reg, tr = os.path.join(home, "sessions", f"{p.pid}.json"), os.path.join(home, "projects", "-w-repo", sid + ".jsonl")
            with open(reg, "w") as f:
                json.dump({"pid": p.pid, "sessionId": sid, "cwd": "/w/repo", "status": "idle", "name": "PAY-405"}, f)
            open(tr, "w").close()
            ttys = os.path.join(home, "ttys.json")
            with open(ttys, "w") as f:
                json.dump({p.tty: sid}, f)
            with mock.patch.dict(os.environ, {"MYCENTER_DEMO_TTYS": ttys}), mock.patch("mycenter.settings.config.CLAUDE_HOME", home):
                drv = terminals.of_tty(p.tty)
                self.assertIs(drv, terminals.DEMO)
                self.assertEqual(drv.type_line(p.tty, "Leo asks: does the fix make Friday?"), "ok")
                self.assertEqual(drv.type_line(p.tty, "/rename Refunds, once"), "ok")
                self.assertEqual(drv.type_line("/dev/ttys999", "x"), "notfound")
            self.assertIsNot(terminals.of_tty(p.tty), terminals.DEMO)  # outside the demo it is no demo terminal
            with open(reg) as f:
                d = json.load(f)
            self.assertEqual((d["status"], d["name"]), ("busy", "Refunds, once"))
            with open(tr) as f:
                recs = [json.loads(x) for x in f]
            self.assertEqual([(r["type"], r["message"]["content"]) for r in recs], [("user", "Leo asks: does the fix make Friday?")])
        finally:
            p.terminate()
            p.wait()
            os.close(p.master)



class Sources(unittest.TestCase):
    """DEMO-6, DEMO-7: the demo's Jira, Bitbucket and calendar answer in the shapes the board reads; nothing real."""
    @classmethod
    def setUpClass(cls):
        from mycenter.board import demo_mock
        with open(demo.SCENARIO, encoding="utf-8") as f:
            cls.sc = json.load(f)
        cls.now = time.time()
        cls.srv, cls.base = demo_mock.serve(cls.sc, cls.now, 0)  # 0: any free port
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.w = demo_mock.World(cls.sc, cls.now, cls.base)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def get(self, path):
        import urllib.request
        with urllib.request.urlopen(self.base + path, timeout=5) as r:
            return r.read().decode()

    def test_jira(self):
        me = json.loads(self.get("/jira/rest/api/2/myself"))
        self.assertEqual(me["name"], self.sc["jira"]["me"])
        mine = json.loads(self.get("/jira/rest/api/2/search?jql=" + "assignee%20%3D%20currentUser()%20AND%20resolution%20%3D%20Unresolved"))
        keys = [i["key"] for i in mine["issues"]]
        self.assertIn("PAY-420", keys)
        self.assertNotIn("DOCS-19", keys)  # done
        self.assertNotIn("MOB-218", keys)  # not mine
        one = json.loads(self.get("/jira/rest/api/2/issue/PAY-420?fields=comment&expand=changelog"))
        self.assertEqual(one["changelog"]["histories"][0]["items"][0], {"field": "assignee", "to": "you"})
        news = self.w.search("(comment ~ currentUser() OR assignee = currentUser()) AND updated >= -14d")
        self.assertIn("MOB-218", [i["key"] for _, i in news])  # an OR: no filter by assignee

    def test_bitbucket(self):
        mine = json.loads(self.get("/bb/rest/api/1.0/dashboard/pull-requests?role=AUTHOR&state=OPEN&start=0&limit=100"))
        review = json.loads(self.get("/bb/rest/api/1.0/dashboard/pull-requests?role=REVIEWER&state=OPEN&start=0&limit=100"))
        self.assertEqual(sorted(p["id"] for p in mine["values"]), [318, 320])
        self.assertEqual([p["id"] for p in review["values"]], [95])
        p = mine["values"][0]
        self.assertEqual(p["toRef"]["repository"]["project"]["key"], "PAY")
        acts = json.loads(self.get("/bb/rest/api/1.0/projects/PAY/repos/payments-api/pull-requests/318/activities?start=0&limit=100"))
        self.assertEqual(acts["values"][0]["comment"]["author"]["name"], "maya")
        merge = json.loads(self.get("/bb/rest/api/1.0/projects/PAY/repos/payments-api/pull-requests/318/merge"))
        self.assertFalse(merge["canMerge"])
        stats = json.loads(self.get("/bb/rest/build-status/1.0/commits/stats/" + p["fromRef"]["latestCommit"]))
        self.assertTrue(stats["successful"] or stats["inProgress"])

    def test_calendar(self):  # the personal calendar is iCal; the work one is Exchange's
        import datetime as dt
        from mycenter.services import ical
        u = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc)
        evs = ical.events(self.get("/calendar.ics"), u(self.now - 86400), u(self.now + 2 * 86400), "you@acme.example")
        self.assertEqual({e["subject"] for e in evs}, {e["title"] for e in self.sc["calendar"] if e.get("source") == "ical"})

    def test_exchange_calendar(self):  # DEMO-9
        import re
        from mycenter.services import exchange
        a, b = (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + d)) for d in (-86400, 2 * 86400))
        out = self.w.ews(f'<m:FindItem Traversal="Shallow"><m:CalendarView StartDate="{a}" EndDate="{b}"/>'
                         '<m:ParentFolderIds><t:DistinguishedFolderId Id="calendar"/></m:ParentFolderIds></m:FindItem>')
        items = re.findall(r"<t:CalendarItem>(.*?)</t:CalendarItem>", out, re.S)
        self.assertEqual({exchange.field(x, "Subject") for x in items}, {e["title"] for e in self.sc["calendar"] if e.get("source", "exchange") == "exchange"})
        invite = next(x for x in items if exchange.field(x, "Subject") == "Release planning")
        self.assertEqual(exchange.field(invite, "MyResponseType"), "NoResponseReceived")
        iid, ck = exchange.item_id(items[1])
        body = self.w.ews(f'<m:GetItem><m:ItemIds><t:ItemId Id="{iid}" ChangeKey="{ck}"/></m:ItemIds></m:GetItem>')
        self.assertIn("meet.google.com", exchange.field(body, "Location") + exchange.field(body, "Body"))

    def test_slack(self):  # DEMO-10: the board's own Slack source reads it, by MYCENTER_SLACK_API
        import re
        from mycenter.sources import slack
        with mock.patch.dict(os.environ, {"MYCENTER_SLACK_API": self.base + "/slack/api/"}):
            items = slack._poll_workspace({"token": "demo-token", "days": 3}, 0, [re.compile(r"\?")], self.now)
        kinds = sorted(i["why"]["kind"] for i in items if i["group"] == "me")
        self.assertEqual(kinds, ["dm", "mention", "thread"])

    def test_linear(self):  # DEMO-10: the board's own Linear source reads it, by MYCENTER_LINEAR_API
        import re
        from mycenter.sources import linear
        with mock.patch.dict(os.environ, {"MYCENTER_LINEAR_API": self.base + "/linear/graphql"}):
            items = linear._poll_workspace({"api_key": "demo-key", "days": 7}, 0, [re.compile(r"\?")], self.now)
        self.assertEqual(sorted((i["key"], i["group"]) for i in items), [("DES-14", "me"), ("DES-9", "assigned")])

    @unittest.skipUnless(shutil.which("curl"), "curl")
    def test_exchange_mail(self):  # DEMO-9: the board's own Exchange inbox reads it, through curl, with basic auth
        from mycenter.sources import mailboxes
        box = mailboxes.ExchangeBox({"ews_url": self.base + "/ews/exchange.asmx", "auth": "basic", "user": "you", "password": "demo"})
        total, msgs, _ = box.fetch(20)
        self.assertEqual(total, len(self.sc["mail"]))
        leo = next(m for m in msgs if m["from"] == "Leo Novak")
        self.assertIn("you", leo["to"])
        self.assertIn("double refunds", box.bodies([(leo["id"], leo["ck"])])[leo["id"]])
        self.assertEqual(box.my_names(), ["you"])

    def test_nothing_real(self):  # DEMO-7: its own server and its own tools, never the user's gh or teamcity
        cfg = demo.sources("http://127.0.0.1:1", self.sc, "/demo")
        self.assertEqual(cfg["github"]["cli"], os.path.join("/demo", "bin", "gh"))
        self.assertEqual([t["cli"] for t in cfg["teamcity"]], [os.path.join("/demo", "bin", "teamcity")])
        urls = [cfg["bitbucket"]["url"]] + [x["url"] for x in cfg["jira"] + cfg["ical"] + cfg["teamcity"]]
        self.assertTrue(all(x.startswith("http://127.0.0.1:1/") for x in urls), urls)
        for s in self.sc["sessions"]:
            for url in s.get("prs", []):
                self.assertTrue(url.startswith("{bitbucket}/") or "github.com/acme/" in url, url)


class Tools(unittest.TestCase):
    """DEMO-8: the stand-in gh and teamcity answer the board's calls from the scenario."""
    @classmethod
    def setUpClass(cls):
        from mycenter.board import demo_cli
        with open(demo.SCENARIO, encoding="utf-8") as f:
            cls.sc = json.load(f)
        cls.gh, cls.tc = demo_cli.GH(cls.sc, time.time()), demo_cli.TC(cls.sc, time.time(), "http://127.0.0.1:1")

    def test_claude_stand_in(self):
        """DEMO-4: the demo's claude makes the closing note from the recaps it is sent, and answers nothing else."""
        from mycenter.board import demo_cli, recaps
        text = recaps.close_prompt("Review PR 221", [{"done": "Read the diff", "next": "comment"}, {"done": "Posted three findings", "next": "your OK"}], "", "English")
        out, code = demo_cli.Claude().run(["-p", "--model", "haiku"], text)  # SEC-5: the prompt comes on stdin
        note = json.loads(json.loads(out)["result"])
        self.assertEqual((code, note["done"], note["left"]), (0, ["Read the diff", "Posted three findings"], "your OK"))
        self.assertEqual(demo_cli.Claude().run(["-p", "--model", "haiku"], "Recap these sessions")[1], 1)

    def gql(self, query, **v):
        args = ["api", "graphql", "-f", "query=" + query] + [x for k, val in v.items() for x in ("-f", f"{k}={val}")]
        out, code = self.gh.run(args)
        self.assertEqual(code, 0)
        return json.loads(out)["data"]

    def test_gh_searches(self):
        from mycenter.sources import objects
        mine = [n["number"] for n in self.gql(objects.PullRequests.GITHUB, q="is:pr is:open author:@me archived:false")["search"]["nodes"]]
        review = [n["number"] for n in self.gql(objects.PullRequests.GITHUB, q="is:pr is:open review-requested:@me archived:false")["search"]["nodes"]]
        self.assertEqual((mine, review), ([47], [221]))
        self.assertEqual(self.gql(objects.PullRequests.GITHUB, q="is:pr is:open reviewed-by:@me -author:@me")["search"]["nodes"], [])
        self.assertEqual(self.gh.run(["api", "user", "--jq", ".login"]), ("you\n", 0))

    def test_gh_failing_check_and_branch(self):
        from mycenter.sources import prs
        node = self.gql(prs.GQL_REQUIRED, id="PR_demo_47")["node"]
        ctx = node["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"]
        self.assertEqual([c["conclusion"] for c in ctx if c["isRequired"]], ["FAILURE"])
        self.assertEqual([(c["name"], c["conclusion"]) for c in ctx if not c["isRequired"]], [("Build", "FAILURE")])  # CI-9: the Actions run
        out, _ = self.gh.run(["pr", "list", "-R", "acme/mobile-app", "--head", "biometric-login", "--state", "all", "--json", "number"])
        self.assertEqual([p["number"] for p in json.loads(out)], [221])
        self.assertEqual(self.gh.run(["repo", "clone", "x"])[1], 1)  # an unknown call fails, as with the real gh

    def test_teamcity_chain(self):
        from mycenter.sessions import links
        d = json.loads(self.tc.run(["api", links.tc_builds_path("OPS-77-reconcile-index")])[0])
        names = {b["buildType"]["name"]: b for b in d["build"]}
        self.assertEqual(len(names), 3)
        deploy = names["[3.0] Deploy to prod"]
        self.assertEqual([x["id"] for x in deploy["snapshot-dependencies"]["build"]], [names["[2.0] Migration check"]["id"]])
        self.assertIn("2025.11", self.tc.run(["api", "/app/rest/server", "--raw"])[0])

    @unittest.skipUnless(shutil.which("git") and os.name != "nt", "git and a POSIX shell")
    def test_world_with_tools(self):  # the wrappers run, and the sessions' folders are git folders with their origin
        import subprocess
        root = tempfile.mkdtemp()
        try:
            live = [s for s in self.sc["sessions"] if s.get("live")]
            w = demo.build(root, {s["id"]: 91001 + i for i, s in enumerate(live)}, mock="http://127.0.0.1:1")
            out = subprocess.run([os.path.join(root, "bin", "gh"), "api", "user"], capture_output=True, text=True, timeout=60)
            self.assertEqual(out.stdout.strip(), "you")
            cwd = os.path.join(root, self.sc["home"], "payments-api")
            origin = subprocess.run(["git", "-C", cwd, "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()
            self.assertEqual(origin, "http://127.0.0.1:1/bb/scm/pay/payments-api.git")
            with open(os.path.join(w["data"], "config.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["github"]["cli"], os.path.join(root, "bin", "gh"))
        finally:
            shutil.rmtree(root)

if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(os.name == "nt", "the stand-in codex is a POSIX shell script")
class CodexWorld(unittest.TestCase):
    def test_codex_threads(self):
        """DEMO-13: the world's Codex threads reach the board through the provider and its stand-in app-server."""
        import copy
        from mycenter import agents
        from mycenter.services import connections
        from mycenter.services.kinds import codex as kcodex
        from mycenter.sessions import core
        from mycenter.settings import config
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        with open(demo.SCENARIO, encoding="utf-8") as f:
            pids = {s["id"]: 999999 for s in json.load(f)["sessions"] if s.get("live")}
        w = demo.build(root, pids, now=time.time(), mock="http://127.0.0.1:1")
        with open(os.path.join(w["data"], "config.json")) as f:
            self.assertEqual(json.load(f)["codex"], {"on": True})
        srv = kcodex.CodexServer()
        c = copy.deepcopy(config.DEFAULTS)
        c["codex"] = {"on": True, "live_hours": 8}
        with mock.patch.dict(os.environ, {"CODEX_HOME": os.path.join(root, "codex"), "MYCENTER_CODEX_CLI": os.path.join(root, "bin", "codex")}), \
                mock.patch.object(connections, "codex", srv), mock.patch.object(config, "get", return_value=c), \
                mock.patch("mycenter.sessions.codexlog.cli_ttys", return_value=[]):
            agents.codex._cache = (0.0, [], [], False)
            try:
                got = {s["name"]: s for s in agents.codex.live_sessions(None)}
            finally:
                srv.close()
        self.assertEqual(set(got), {"Flaky checkout test", "Upgrade the HTTP client"})
        self.assertEqual(core.classify(got["Flaky checkout test"])[0], "me")  # its last answer asks
        self.assertEqual(core.classify(got["Upgrade the HTTP client"])[0], "busy")
        self.assertTrue(all(s["host"] == "app" and s["link"].startswith("codex://threads/") for s in got.values()))
