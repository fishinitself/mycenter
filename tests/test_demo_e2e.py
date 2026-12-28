"""DEMO-11: the whole demo, end to end: bin/demo.py starts the board, its sources' server and the stand-in sessions;
the board reads every source of the scenario and shows what the scenario means: the cards in their lanes with their
recaps, the Radar's top and its "In work" tail, the pull requests, the feeds, the calendar. Slow (about a minute), so
it runs once; on Windows the demo (sh wrappers, curl, terminals) is not supported."""
import json, os, shutil, signal, socket, subprocess, sys, tempfile, time, unittest, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free_port():
    while True:
        with socket.socket() as a, socket.socket() as b:
            a.bind(("127.0.0.1", 0))
            p = a.getsockname()[1]
            try:
                b.bind(("127.0.0.1", p + 1))
                return p
            except OSError:
                continue


@unittest.skipIf(os.name == "nt" or not shutil.which("git") or not shutil.which("curl"), "the demo needs a POSIX shell, git and curl")
class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.port = free_port()
        env = {k: v for k, v in os.environ.items() if not k.startswith("MYCENTER_")}
        cls.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "bin", "demo.py"), "--port", str(cls.port),
                                     "--dir", os.path.join(cls.dir, "world")], env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, start_new_session=True)
        cls.state = cls.wait(lambda s: cls.ready(s), 120)

    @classmethod
    def tearDownClass(cls):
        os.killpg(cls.proc.pid, signal.SIGTERM)
        try:
            cls.proc.wait(20)
        except subprocess.TimeoutExpired:
            os.killpg(cls.proc.pid, signal.SIGKILL)
        cls.proc.stdout.close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    @classmethod
    def get(cls, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{cls.port}{path}", timeout=10) as r:
            return json.load(r)

    @classmethod
    def ready(cls, s):
        refs = {x["ref"] for x in s["radar"]["top"] + s["radar"].get("work", [])}
        return any("payments-api#318" in r for r in refs) and any("mobile-app#221" in r for r in refs) and \
            any(r.startswith("f:slack") for r in refs) and any(r.startswith("m:") for r in refs) and \
            any(r.startswith("f:lists") for r in refs) and any(r.startswith("f:linear") for r in refs)

    @classmethod
    def wait(cls, ok, secs):
        end, last = time.time() + secs, None
        while time.time() < end:
            try:
                last = cls.get("/api/state")
                if ok(last):
                    return last
            except Exception:
                pass
            time.sleep(2)
        raise AssertionError("the demo did not come up: " + json.dumps((last or {}).get("radar"))[:600])

    def test_the_poll_is_light(self):  # SPD-6b (#613): the polled state carries what the page draws, under a ceiling
        raw = json.dumps(self.state)
        self.assertLess(len(raw), 120_000, "the demo world's polled state grew past its ceiling")
        for s in self.state["live"]:
            self.assertFalse({"turns", "search"} & set(s["entry"]), s["name"])
        for r in self.state["recaps"]:
            self.assertNotIn("earlier", r)
            self.assertIn("n_earlier", r)

    def test_cards(self):  # DEMO-2, REC-5: the sessions in their lanes, each with its recap
        lanes = {s["name"]: s["lane"] for s in self.state["live"]}
        self.assertEqual(lanes["PAY-412 Retry card payments on gateway timeouts"], "busy")
        self.assertEqual(lanes["PAY-405 Idempotency keys for refunds"], "me")
        self.assertEqual(lanes["OPS-77 Nightly reconciliation runs 40 min late"], "wait")  # M-0a (#597): ⏳ waits on a process
        codex = {s["name"]: s for s in self.state["live"] if s.get("agent") == "codex"}
        self.assertEqual({k: s["lane"] for k, s in codex.items()}, {"Flaky checkout test": "me", "Upgrade the HTTP client": "busy"})
        # CX-13: a Codex session whose turn ended gets its recap from Codex's helper (the demo's codex exec; REC-2)
        ended = {s["entry"]["id"] for s in codex.values() if s["lane"] != "busy"}
        st = self.wait(lambda s: ended <= {r.get("sid") for r in s["recaps"]}, 60)
        self.assertTrue(all(r.get("done") for r in st["recaps"] if r.get("sid") in ended))
        with open(os.path.join(self.dir, "world", "ttys.json"), encoding="utf-8") as f:
            own = json.load(f)  # DEMO-3: no terminal of the user's: a Claude session's is one of the demo's own
        self.assertTrue(all(s.get("tty") in own for s in self.state["live"] if s.get("agent", "claude") == "claude"))
        self.assertEqual(len(own), len([s for s in self.state["live"] if s.get("agent", "claude") == "claude"]))

    def test_radar(self):  # DEMO-6..DEMO-10, REC-7: every source but PRs on the top; a PR a session works on (mine, or one it reviews) in "In work"
        refs = lambda s, part: [x["ref"] for x in s["radar"].get(part) or []]
        # a session's branch PRs are read in the background: the ones live sessions work on go to "In work" then
        # the review of mobile-app#221 and the SDK's #47 wait for my OK in their sessions: in work too, those sessions in
        # Your turn say so (#133)
        state = self.wait(lambda s: {"pr:bb:PAY/payments-api#318", "pr:bb:LED/ledger-service#95", "pr:gh:acme/mobile-app#221",
                                     "pr:gh:acme/payments-sdk#47", "pr:gl:acme/platform/infra#3"} <= set(refs(s, "work")), 90)
        top, work = refs(state, "top"), refs(state, "work")
        # every PR but Gitea's is taken by a live session; Gitea's two no session works on are on the top (#223, DEMO-6)
        self.assertEqual(sorted(r for r in top if r.startswith("pr:")), ["pr:gt:acme/runbooks#7", "pr:gt:acme/runbooks#8"])
        for want in (
                     "f:lists:l0:jira:PAY-405", "f:lists:l0:jira:PAY-420"):
            self.assertIn(want, top)
        self.assertTrue(any(r.startswith("m:") for r in top))  # mail to me, never "In work"
        self.assertFalse(any(r.startswith("m:") for r in work))

    def test_pull_requests_and_chains(self):  # DEMO-8: found by the branch, with their build chains
        prs = self.get("/api/prs")
        self.assertEqual(prs["errors"], [])
        self.assertEqual({p["key"] for p in prs["mine"]}, {"bb:PAY/payments-api#318", "bb:PAY/payments-api#320", "gh:acme/payments-sdk#47",
                                                       "gl:acme/platform/infra#3", "gt:acme/runbooks#7"})
        gt = next(p for p in prs["mine"] if p["src"] == "GT")  # #223: Gitea's, a change asked on a line waits for me
        self.assertEqual((gt["category"], [r["code"] for r in gt["reasons"]][:2]), ("me", ["changes", "threads"]))
        pay412 = lambda s: next(x for x in s["live"] if x["name"].startswith("PAY-412"))
        # a session's links (its branch's PRs and build chains) are read in the background: wait for them
        state = self.wait(lambda s: (pay412(s).get("links") or {}).get("prs") and (pay412(s).get("links") or {}).get("tc"), 90)
        links = pay412(state).get("links") or {}
        self.assertIn("payments-api#318", [p["label"] for p in links.get("prs", [])])
        self.assertTrue(links.get("tc"))
        ops81 = lambda s: next(x for x in s["live"] if x["name"].startswith("OPS-81"))  # a GitLab merge request by the branch
        state = self.wait(lambda s: (ops81(s).get("links") or {}).get("prs"), 90)
        self.assertIn("infra!3", [p["label"] for p in (ops81(state).get("links") or {}).get("prs", [])])

    def test_nothing_real(self):  # DEMO-7: every source answered by the demo itself, with no error
        with open(os.path.join(self.dir, "world", "data", "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        mock = f"http://127.0.0.1:{self.port + 1}"
        self.assertTrue(cfg["exchange"]["ews_url"].startswith(mock))
        self.assertEqual(self.get("/api/mail").get("errors") or [], [])
        for k in ("jira", "ical"):
            for x in cfg.get(k) or []:
                self.assertTrue(x["url"].startswith(mock), x)
        self.assertTrue(cfg["bitbucket"]["url"].startswith(mock))
        self.assertTrue(cfg["github"]["cli"].startswith(self.dir))
        for x in cfg.get("gitlab") or []:
            self.assertTrue(x["url"].startswith(mock), x)

    def test_gitlab_list(self):  # #214: a list read with GitLab's own filters: the infra project's incidents, not its chores
        end, keys = time.time() + 90, []
        while time.time() < end:
            d = self.get("/api/feed/lists")  # the incidents list's own (My pull requests has a merge request too: SRC-14)
            gid = next((g for g, t in (d.get("labels") or {}).items() if t == "Infra incidents"), None)
            keys = sorted(i["key"] for i in d.get("items", []) if i.get("src") == "gitlab" and i.get("group") == gid)
            if keys:
                break
            time.sleep(2)
        self.assertEqual(keys, ["infra#12", "infra#14"])

    def test_jenkins_builds(self):  # CI-6, CI-7 on Jenkins: my red branch, my build at its input on main
        rows = lambda: {i["branch"]: (i["group"], i["state"]) for i in self.get("/api/feed/builds").get("items", []) if i.get("src") == "jenkins"}
        end = time.time() + 120
        while time.time() < end and len(rows()) < 2:
            time.sleep(2)
        self.assertEqual(rows(), {"LED-31-partition": ("me", "failed"), "main": ("me", "decide")})

    def test_gitlab_pipelines(self):  # CI-6, CI-7 on GitLab: a failed pipeline of my branch, one at a manual job I may play
        def gl(s=None):
            d = self.get("/api/feed/builds")
            return {i["branch"]: (i["group"], i["state"]) for i in d.get("items", []) if i.get("src") == "gitlab"}
        with open(os.path.join(self.dir, "world", "data", "token"), encoding="utf-8") as f:
            token = f.read().strip()
        end, asked = time.time() + 120, 0.0
        while time.time() < end and len(gl()) < 2:
            if time.time() - asked > 20:  # the first read may come before the board knows the sessions' branches: ↻ (RAD-19)
                req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/refresh", data=b"{}", method="POST",
                                             headers={"X-Token": token, "Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=10).close()
                asked = time.time()
            time.sleep(2)
        d = self.get("/api/feed/builds")
        self.assertEqual(gl(), {"OPS-81-timeout-alert": ("me", "failed"), "main": ("me", "decide")},
                         f"errors: {d.get('errors')}; enabled: {d.get('enabled')}; rows: {[(i.get('src'), i.get('branch')) for i in d.get('items', [])]}")


    def test_gitea_actions(self):  # CI-6 on Gitea Actions (#223): my branch's failed tests wait for me, its build passed
        def gt():
            d = self.get("/api/feed/builds")
            return sorted((i["title"], i["group"], i["state"]) for i in d.get("items", []) if i.get("src") == "gitea")
        with open(os.path.join(self.dir, "world", "data", "token"), encoding="utf-8") as f:
            token = f.read().strip()
        end, asked = time.time() + 120, 0.0
        while time.time() < end and len(gt()) < 2:
            if time.time() - asked > 20:  # the first read may come before the board knows the sessions' branches: ↻ (RAD-19)
                req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/refresh", data=b"{}", method="POST",
                                             headers={"X-Token": token, "Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=10).close()
                asked = time.time()
            time.sleep(2)
        d = self.get("/api/feed/builds")
        self.assertEqual(gt(), [("Build", "done", "passed"), ("Tests", "me", "failed")], f"errors: {d.get('errors')}")

if __name__ == "__main__":
    unittest.main()
