"""server.py, the plugin's hooks and bin/mcconfig.py, run as the user runs them.
Run: python3 -m unittest discover -s tests"""
import json, os, shutil, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request

from home import ROOT, TMP, clean_env, free_port  # first: the test home, before mycenter reads it
from mycenter.settings import config, i18n


class Server(unittest.TestCase):
    """server.py in an empty home: the page, the API, the token check."""

    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.mkdtemp(prefix="mycenter-srv-")
        cls.data = os.path.join(cls.home, "data")
        cls.port = free_port()
        cls.log = open(os.path.join(cls.home, "server.log"), "w")
        cls.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py")], cwd=ROOT, stdout=cls.log,
                                    stderr=subprocess.STDOUT, env=clean_env(HOME=cls.home, USERPROFILE=cls.home,
                                                                            MYCENTER_HOME=cls.data, MYCENTER_PORT=str(cls.port)))
        for _ in range(300):  # ready once the first index is built: /api/version answers before, the rest after
            try:
                cls.get("/api/state")
                break
            except Exception:
                if cls.proc.poll() is not None:
                    break
                time.sleep(0.1)
        with open(os.path.join(cls.data, "token")) as f:
            cls.token = f.read().strip()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(10)
        cls.log.close()
        with open(os.path.join(cls.home, "server.log")) as f:
            out = f.read()
        if "Traceback" in out:
            print("\n--- server.log ---\n" + out)
        shutil.rmtree(cls.home, ignore_errors=True)

    @classmethod
    def get(cls, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{cls.port}{path}", timeout=10) as r:
            body = r.read()
            return json.loads(body) if r.headers.get_content_type() == "application/json" else body.decode()

    def post(self, path, body, token=True, timeout=10):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **({"X-Token": self.token} if token else {})})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def test_refresh_is_one_call_for_every_feed(self):
        t0 = time.time()  # RAD-19: the header's ↻; at: when it was asked, a read begun after it is fresh
        r = self.post("/api/refresh", {})
        self.assertEqual(r["ok"], True)
        self.assertTrue(t0 <= r["at"] <= time.time())
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/refresh", {}, token=False)

    def test_the_board_installs_as_an_app(self):
        """NOTE-3 (#682): the page names its manifest and icon; the manifest is served as one, standalone, from /, and
        each icon it names is a PNG of its size."""
        page = self.get("/")
        self.assertIn('rel="manifest" href="/manifest.webmanifest"', page)
        self.assertIn('rel="icon" type="image/png" href="/images/icon-192.png"', page)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/manifest.webmanifest", timeout=10) as r:
            self.assertEqual(r.headers.get_content_type(), "application/manifest+json")
            m = json.load(r)
        self.assertEqual((m["name"], m["start_url"], m["display"]), ("MY CENTER", "/", "standalone"))
        for icon in m["icons"]:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{icon['src']}", timeout=10) as r:
                self.assertEqual(r.headers.get_content_type(), "image/png")
                body = r.read()
            w, h = int.from_bytes(body[16:20], "big"), int.from_bytes(body[20:24], "big")
            self.assertEqual(f"{w}x{h}", icon["sizes"])

    def test_page(self):
        self.assertIn("MY CENTER", self.get("/"))
        self.assertIn("const I18N", self.get("/js/i18n.js"))
        self.assertIn("--bg", self.get("/css/board.css"))
        self.assertIn("export function fromState", self.get("/js/state/assignments.js"))  # ASG-21: the page's ES modules
        for bad in ("/js/nope.js", "/js/../server.py", "/css/board.txt", "/js/state/../../server.py", "/js/other/x.js"):
            with self.assertRaises(urllib.error.HTTPError):
                self.get(bad)

    def test_version(self):
        v = self.get("/api/version")
        with open(os.path.join(ROOT, ".claude-plugin", "plugin.json")) as f:
            self.assertEqual(v["version"], json.load(f)["version"])
        self.assertEqual(os.path.realpath(v["root"]), os.path.realpath(ROOT))

    def test_state(self):
        st = self.get("/api/state")
        self.assertEqual(st["live"], [])
        self.assertIs(st["check_ask"], False)  # SEC-4: nothing held back, nothing asked

    def test_cc_tools(self):  # Claude's config tools on an empty board
        d = self.post("/api/cc/discover", {}, timeout=30)  # it asks gh whether it is logged in
        self.assertEqual(d["sessions"], 0)
        self.assertIn("gh", d["tools"])
        self.assertFalse(d["configured"]["jira"])
        self.assertEqual(self.post("/api/cc/validate", {}), {"problems": []})
        self.assertEqual(self.post("/api/cc/explain", {"pr": "x"}), {"pr": []})
        self.assertIn("not_found", self.post("/api/cc/explain", {"jira": "ABC-1"})["jira"][0])
        self.assertEqual(self.post("/api/cc/explain", {"mail": "x"}), {"mail": []})
        self.assertTrue(self.get("/api/config")["unconfigured"])
        self.assertEqual(sorted(self.get("/api/config")["feeds"]), ["builds", "linear", "lists", "slack", "teams"])  # Jira news and GitHub issues are lists
        self.assertEqual(self.get("/api/feed/lists")["groups"], [])
        with self.assertRaises(urllib.error.HTTPError):
            self.get("/api/feed/prs")  # not in the common item format
        self.assertIn("cfg_version", self.get("/api/state"))

    def test_history_is_private(self):  # PANE-12
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.post("/api/history", {"q": "hello"}, token=False)
        self.assertEqual(cm.exception.code, 403)
        cm.exception.close()
        for _ in range(50):
            data = self.post("/api/history", {"q": "hello"})
            if not data.get("building"):
                break
            time.sleep(.1)
        self.assertEqual(data["items"], [])

    def test_post_needs_token(self):  # SEC-9: no cross-site requests
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.post("/api/hook/stop", {"sid": "x"}, token=False)
        self.assertEqual(cm.exception.code, 403)
        cm.exception.close()

    def test_host_check_and_headers(self):
        """SEC-9: only 127.0.0.1, only a request whose Host is the board's (no DNS rebinding), no CORS, no-store."""
        def get(host):
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/version", headers={"Host": host})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, r.headers
            except urllib.error.HTTPError as e:
                e.close()
                return e.code, e.headers
        code, h = get(f"127.0.0.1:{self.port}")
        self.assertEqual(code, 200)
        self.assertEqual(h.get("Cache-Control"), "no-store")
        self.assertIsNone(h.get("Access-Control-Allow-Origin"))
        self.assertEqual(get(f"localhost:{self.port}")[0], 200)
        for bad in (f"evil.example:{self.port}", "127.0.0.1", f"127.0.0.1:{self.port + 1}"):
            self.assertEqual(get(bad)[0], 403, bad)
        with self.assertRaises(urllib.error.HTTPError) as cm:  # a POST with the token but another Host
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.port}/api/refresh", data=b"{}",
                                   headers={"Host": "evil.example", "X-Token": self.token}), timeout=10)
        self.assertEqual(cm.exception.code, 403)
        cm.exception.close()
        with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as f:
            self.assertIn('ThreadingHTTPServer(("127.0.0.1", PORT)', f.read())  # never 0.0.0.0

    def test_hook_stop_unknown_session(self):
        self.assertEqual(self.post("/api/hook/stop", {"sid": "no-such-session"}), {"texts": []})

    def test_hook_marks_from_the_board(self):  # TURN-12b (#665): the hooks of any version take the board's words
        from mycenter.sessions import marks
        self.assertEqual(self.post("/api/hook/marks", {})["token"], marks.TOKEN)
        recs = [{"type": "user", "message": {"role": "user", "content": "Go"}},
                {"type": "assistant", "message": {"id": "m", "role": "assistant", "content": [{"type": "text", "text": "Sent.\n\n👥 Waiting for Ann."}]}}]
        self.assertEqual(self.post("/api/hook/mark", {"agent": "claude", "records": recs})["result"]["mark"], "👥")
        self.assertEqual(self.post("/api/hook/mark", {"agent": "codex", "message": "⏳ CI runs."})["result"]["mark"], "⏳")

    def test_server_still_running(self):
        self.assertIsNone(self.proc.poll())


class DroppedConnection(unittest.TestCase):
    """The page going away mid-request (reload, closed tab) is not an error: nothing to answer, nothing to log."""

    def test_send_to_a_closed_page(self):
        import server

        class W:
            def write(self, b):
                raise BrokenPipeError(32, "Broken pipe")
        h = server.H.__new__(server.H)
        h.send_response = h.send_header = h.end_headers = lambda *a: None
        h.wfile, h.close_connection = W(), False
        h._send(200, {"ok": True})  # does not raise
        self.assertTrue(h.close_connection)


class Messages(unittest.TestCase):
    def test_every_language(self):
        for code, m in i18n.MSG.items():
            self.assertEqual(set(m), set(i18n.LANGS), code)


class StopHook(unittest.TestCase):
    """hooks/stop.py prints nothing (lets the session stop) unless the board gives it text."""

    def run_hook(self, **env):
        return subprocess.run([sys.executable, os.path.join(ROOT, "hooks", "stop.py")], capture_output=True, text=True,
                              input=json.dumps({"session_id": "s", "stop_hook_active": False}), timeout=20,
                              env=clean_env(MYCENTER_PORT=str(free_port()), **env))

    def test_terminal_session(self):
        r = self.run_hook()
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_app_session_without_board(self):
        r = self.run_hook(CLAUDE_CODE_ENTRYPOINT="claude-desktop")
        self.assertEqual((r.returncode, r.stdout), (0, ""))


class StartHook(unittest.TestCase):
    def test_autostart_off(self):
        data = os.path.join(TMP, "start")
        os.makedirs(data, exist_ok=True)
        with open(os.path.join(data, "config.json"), "w") as f:
            json.dump({"autostart": False}, f)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "hooks", "start.py")], capture_output=True, text=True,
                           timeout=20, env=clean_env(MYCENTER_HOME=data, MYCENTER_PORT=str(free_port())))
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        with open(os.path.join(data, "hook.json")) as f:
            self.assertEqual(json.load(f)["action"], "autostart off")


class StartHookReplace(unittest.TestCase):
    """A server from an older plugin version is replaced with the same data directory it used, whatever the
    environment of the session whose start hook replaces it."""

    def hook(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("mc_start_hook", os.path.join(ROOT, "hooks", "start.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    def run_replace(self, info, env_home=None):
        from unittest import mock
        m = self.hook()
        up = iter([True, False])  # listening until the old one stops
        with mock.patch.object(m, "in_cache", lambda p: True), mock.patch.object(m, "running", lambda: dict(info)), \
                mock.patch.object(m, "version_of", lambda root: (0, 1, 1) if "old" in root else (0, 1, 2)), \
                mock.patch.object(m, "ROOT", "/cache/mycenter/new"), mock.patch.object(m.os, "kill"), \
                mock.patch.object(m, "listening", lambda: next(up, False)), \
                mock.patch.object(m, "home_of", lambda pid: env_home):
            return m.replace_older()

    def test_keeps_the_home_the_old_server_says(self):
        self.assertEqual(self.run_replace({"root": "/cache/mycenter/old", "pid": 1, "home": "/x/.mycenter_test"}), "/x/.mycenter_test")

    def test_an_older_server_that_does_not_say_it_is_read_from_its_environment(self):
        self.assertEqual(self.run_replace({"root": "/cache/mycenter/old", "pid": 1}, env_home="/x/.mycenter_test"), "/x/.mycenter_test")

    def test_nothing_replaced_for_the_same_or_newer_version(self):
        self.assertIsNone(self.run_replace({"root": "/cache/mycenter/new", "pid": 1, "home": "/x"}))

    def test_spawn_passes_the_home(self):
        from unittest import mock
        m = self.hook()
        home = os.path.join(TMP, "hook-home")
        with mock.patch.object(m.subprocess, "Popen") as po:
            m.spawn(home)
        self.assertEqual(po.call_args.kwargs["env"]["MYCENTER_HOME"], home)
        self.assertTrue(os.path.isfile(os.path.join(home, "server.log")))

    def test_home_of_reads_a_process_environment(self):
        m = self.hook()
        p = subprocess.Popen([sys.executable, "-c", "import time; print('ready', flush=True); time.sleep(5)"],
                             env=clean_env(MYCENTER_HOME="/tmp/mc-home-x"), stdout=subprocess.PIPE, text=True)
        try:
            p.stdout.readline()  # the child runs with its own environment: read before that, Linux shows the parent's
            got = m.home_of(p.pid)
        finally:
            p.kill()
            p.stdout.close()
            p.wait()
        if got is not None:  # where the environment of a process cannot be read, the hook falls back to its own
            self.assertEqual(got, "/tmp/mc-home-x")


class Guard(unittest.TestCase):
    """The plugin's PreToolUse hook keeps tools off the config file, its copy and its history (CFG-4: Claude changes the
    config only through mcconfig.py)."""

    def run_guard(self, tool, **inp):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "hooks", "guard.py")], input=json.dumps({"tool_name": tool, "tool_input": inp}),
                           capture_output=True, text=True, env={**os.environ, "MYCENTER_HOME": config.DATA})
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else None

    def test_guard(self):
        cfg = os.path.join(config.DATA, "config.json")
        self.assertEqual(self.run_guard("Read", file_path=cfg), "deny")
        self.assertEqual(self.run_guard("Edit", file_path=os.path.join(config.DATA, "config-history", "x.json")), "deny")
        self.assertEqual(self.run_guard("Bash", command=f"cat {cfg}"), "deny")
        self.assertEqual(self.run_guard("Grep", pattern="x", path=config.DATA), "deny")
        self.assertIsNone(self.run_guard("Bash", command=f"install -m 600 {cfg} /tmp/copy.json"))
        self.assertIsNone(self.run_guard("Bash", command="python3 bin/mcconfig.py config"))
        self.assertIsNone(self.run_guard("Read", file_path=os.path.join(config.DATA, "server.log")))
        # CX-11: Codex edits through apply_patch, its files named in the patch
        patch = "*** Begin Patch\n*** Update File: {}\n@@\n-a\n+b\n*** End Patch"
        self.assertEqual(self.run_guard("apply_patch", command=patch.format(cfg)), "deny")
        self.assertEqual(self.run_guard("apply_patch", command=patch.replace("Update", "Delete").format(cfg + ".bak")), "deny")
        self.assertIsNone(self.run_guard("apply_patch", command=patch.format(os.path.join(config.DATA, "notes.md"))))
        with open(os.path.join(ROOT, "hooks", "hooks.json")) as f:
            self.assertIn("apply_patch", json.load(f)["hooks"]["PreToolUse"][0]["matcher"].split("|"))


class McConfig(unittest.TestCase):
    """bin/mcconfig.py: the first look and a source's check each take one call."""

    def setUp(self):
        import importlib.util, io
        spec = importlib.util.spec_from_file_location("mcconfig", os.path.join(ROOT, "bin", "mcconfig.py"))
        self.mc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mc)
        self.calls = []
        self.mc.call = lambda path, body=None: self.calls.append((path, body)) or {"path": path}
        self.out = io.StringIO()

    def run_mc(self, *argv):
        from contextlib import redirect_stdout
        with redirect_stdout(self.out):
            self.mc.main(list(argv))
        return json.loads(self.out.getvalue())

    def test_overview_is_status_config_and_discover(self):
        out = self.run_mc("overview")
        self.assertEqual([c[0] for c in self.calls], ["status", "config", "discover"])
        self.assertEqual(out["discover"], {"path": "discover"})

    def test_patch_with_test_checks_the_source(self):
        out = self.run_mc("patch", "--why", "jira", "--base", "v1", "--test", "jira", "--url", "https://j.example.com", '{"jira": []}')
        self.assertEqual(self.calls[0], ("patch", {"patch": {"jira": []}, "why": "jira", "base": "v1"}))
        self.assertEqual(self.calls[1], ("test", {"kind": "jira", "instance": "https://j.example.com"}))
        self.assertEqual(out["test"], {"path": "test"})

    def test_patch_wait_reads_after_the_change(self):  # CFG-22: patch --wait waits for reads begun after the save
        seq = iter([{"prs": {"enabled": True, "fresh": False}, "mail": {"enabled": False, "fresh": False}},
                    {"prs": {"enabled": True, "fresh": True}, "mail": {"enabled": False, "fresh": False}}])
        self.mc.call = lambda path, body=None: self.calls.append((path, body)) or ({"id": "h1", "saved_at": 50.0} if path == "patch" else next(seq))
        from unittest import mock
        with mock.patch.object(self.mc.time, "sleep"):
            out = self.run_mc("patch", "--why", "prs", "--wait", '{"prs": {}}')
        self.assertEqual([c for c in self.calls if c[0] == "status"], [("status", {"since": 50.0})] * 2)
        self.assertEqual((out["after"]["fresh"], out["after"]["waiting"]), (True, []))
        self.mc.call = lambda path, body=None: {"prs": {"enabled": True, "fresh": False}}  # never read again: named, at the end
        t = iter(range(0, 1000, 60))
        self.assertEqual(self.mc.wait_fresh(1.0, timeout=120, sleep=lambda s: None, clock=lambda: next(t)),
                         {"fresh": False, "waiting": ["prs"], "status": {"prs": {"enabled": True, "fresh": False}}})

    def test_draft_previews(self):  # CFG-23: a draft goes to the board as it is, under "draft"
        import io
        self.run_mc("preview-group", '{"source": "jira", "jql": "assignee = currentUser()"}')
        self.out = io.StringIO()
        self.run_mc("preview-query", '{"title": "W", "match": {"github": "is:open"}}')
        self.assertEqual(self.calls, [("preview-group", {"draft": {"source": "jira", "jql": "assignee = currentUser()"}}),
                                      ("preview-query", {"draft": {"title": "W", "match": {"github": "is:open"}}})])

    def test_preview_sends_the_patch(self):  # CFG-25
        self.run_mc("preview", '{"theme": "dawn"}')
        self.assertEqual(self.calls, [("preview", {"patch": {"theme": "dawn"}})])

    def test_patch_without_test_makes_one_call(self):
        self.run_mc("patch", "--why", "x", '{"theme": "dawn"}')
        self.assertEqual([c[0] for c in self.calls], ["patch"])


if __name__ == "__main__":
    unittest.main()
