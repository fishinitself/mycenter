"""rules.md, Security and privacy (SEC-*): what goes to the model, secrets off the command line, no shell, the
repository's secret scan. The local server's checks (SEC-9) are in test_server.py, the recaps' tail (SEC-3) in
test_recaps.py."""
import ast, json, os, shutil, stat, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request
import re
from unittest import mock

from home import ROOT, clean_env, free_port  # first: the test home, before mycenter reads it
from mycenter.board import checks
from mycenter.services import connections
from mycenter.sessions import terminals
from mycenter.settings import config


def sources(*dirs, files=()):
    """(relative path, text) of the board's Python code."""
    out = [(f, os.path.join(ROOT, f)) for f in files]
    for d in dirs:
        for base, _, fs in os.walk(os.path.join(ROOT, d)):
            out += [(os.path.relpath(os.path.join(base, f), ROOT).replace(os.sep, "/"), os.path.join(base, f)) for f in fs if f.endswith(".py")]
    texts = []
    for rel, p in sorted(out):
        with open(p, encoding="utf-8") as f:
            texts.append((rel, f.read()))
    return texts


class ModelCalls(unittest.TestCase):
    """SEC-2: every call to the model is one of five named ones, with no tools and no session kept."""

    def test_no_tools_and_nothing_kept(self):
        a = connections.claude.args("haiku")
        self.assertEqual(a[a.index("--tools") + 1], "")  # no built-in tools
        self.assertIn("--strict-mcp-config", a)          # and none of the user's MCP servers (no --mcp-config given)
        self.assertNotIn("--mcp-config", a)
        self.assertIn("--no-session-persistence", a)

    def test_the_prompt_on_stdin(self):
        """SEC-5: the prompt is claude's standard input, not an argument: not in ps, nor in an error that names the
        command (a timeout's message does)."""
        prompt = "Mail from Ann: the vault password is hunter2"
        run = mock.Mock(return_value=mock.Mock(returncode=0, stdout='{"result": "ok"}', stderr=""))
        with mock.patch.object(connections.subprocess, "run", run):
            self.assertEqual(connections.claude.ask(prompt, "haiku", 30)[0], "ok")
        args, kw = run.call_args
        self.assertFalse(any("hunter2" in a for a in args[0]))
        self.assertEqual(kw["input"], prompt)
        late = mock.Mock(side_effect=lambda cmd, **kw: (_ for _ in ()).throw(connections.subprocess.TimeoutExpired(cmd, 30)))
        with mock.patch.object(connections.subprocess, "run", late), self.assertRaises(connections.subprocess.TimeoutExpired) as cm:
            connections.claude.ask(prompt, "haiku", 30)
        self.assertNotIn("hunter2", str(cm.exception))

    def test_the_calls_are_the_named_ones(self):
        """Each use of claude.ask names its purpose with a literal, and the purposes are the five of the rule."""
        purposes, unnamed = set(), []
        for rel, text in sources("mycenter", files=("server.py",)):
            tree = ast.parse(text)
            for n in ast.walk(tree):
                use = isinstance(n, ast.Attribute) and n.attr == "ask" and (  # AG-2, CX-13: a helper model, Claude's or Codex's
                    isinstance(n.value, ast.Attribute) and n.value.attr in ("claude", "helper", "codex_cli")
                    or isinstance(n.value, ast.Name) and n.value.id == "helper")
                if not use:
                    continue
                call = next((c for c in ast.walk(tree) if isinstance(c, ast.Call) and n in ast.walk(c)
                             and any(k.arg == "purpose" for k in c.keywords)), None)
                kw = call and next(k for k in call.keywords if k.arg == "purpose")
                if kw and isinstance(kw.value, ast.Constant):
                    purposes.add(kw.value.value)
                elif kw and isinstance(kw.value, ast.Name):  # a parameter's default, as recaps' purpose="recaps"
                    fn = next(f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and n in ast.walk(f))
                    names = [a.arg for a in fn.args.args]
                    d = fn.args.defaults[names.index(kw.value.id) - (len(names) - len(fn.args.defaults))]
                    purposes.add(d.value)
                else:
                    unnamed.append(f"{rel}:{n.lineno}")
        self.assertEqual(unnamed, [], "a call to the model names its purpose (CFG-16)")
        self.assertEqual(purposes, {"recaps", "radar_check", "close_note", "handoff", "lists"},
                         "a new call to the model changes SEC-2 and the privacy text")


class NothingFromTheInternet(unittest.TestCase):
    """SEC-1: the page loads no font, script or style from the internet."""

    def test_page_assets_are_local(self):
        bad = []
        for base, _, fs in os.walk(os.path.join(ROOT, "static")):
            for f in fs:
                if f.endswith((".html", ".js", ".css")):
                    with open(os.path.join(base, f), encoding="utf-8") as fh:
                        text = re.sub(r"url\(\"data:[^\"]*\"\)", "", fh.read())
                    for m in re.finditer(r"(?:src|href)\s*=\s*[\"'](https?:)?//|@import\s+url\(\s*[\"']?https?:|url\(\s*[\"']?https?:", text):
                        bad.append(f"{f}: {m.group(0)}")
        self.assertEqual(bad, [])


class RadarCheckSends(unittest.TestCase):
    """SEC-3: the Radar's check sends a candidate's kind, sender, title and the start of its text, nothing else."""

    def test_only_these_fields_and_the_start(self):
        text = "word " * 400
        p = checks.prompt([{"kind": "message", "from": "Ann", "title": "Release?", "text": text, "url": "https://x/secret-link",
                            "token": "s3cr3t"}], "English")
        self.assertIn("from: Ann", p)
        self.assertIn("title: Release?", p)
        self.assertNotIn("secret-link", p)
        self.assertNotIn("s3cr3t", p)
        self.assertNotIn(("word " * 400).strip(), p)
        self.assertIn(("word " * 400).strip()[:800], p)


class SecretsOffTheCommandLine(unittest.TestCase):
    """SEC-6: Exchange's password reaches curl through its config on standard input, not in its arguments."""

    def test_exchange_password_on_stdin(self):
        run = mock.Mock(return_value=mock.Mock(returncode=0, stdout="<ok/>", stderr=""))
        with mock.patch.object(connections.config, "creds", return_value=("me", "pa$$-word")), \
                mock.patch.object(connections.subprocess, "run", run):
            connections.exchange.call("<b/>", conf={"ews_url": "https://mail.example.com/EWS/Exchange.asmx"})
        args, kw = run.call_args
        self.assertFalse(any("pa$$-word" in a for a in args[0]))
        self.assertIn("pa$$-word", kw["input"])


class NoShell(unittest.TestCase):
    """SEC-10: no shell runs a command; a string for AppleScript is quoted."""

    def test_no_shell_anywhere(self):
        bad = []
        for rel, text in sources("mycenter", "bin", "hooks", files=("server.py",)):
            for n in ast.walk(ast.parse(text)):
                if isinstance(n, ast.keyword) and n.arg == "shell" and not (isinstance(n.value, ast.Constant) and n.value.value is False):
                    bad.append(f"{rel}:{n.value.lineno} shell=")
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and (
                        (n.func.value.id == "os" and n.func.attr in ("system", "popen"))
                        or (n.func.value.id == "subprocess" and n.func.attr in ("getoutput", "getstatusoutput"))):
                    bad.append(f"{rel}:{n.lineno} {n.func.value.id}.{n.func.attr}")
        self.assertEqual(bad, [])

    def test_tmux_text_is_plain_keys(self):
        """A send-keys with text the board did not write has -l: a word like Enter or C-c is typed, not pressed."""
        with open(terminals.__file__, encoding="utf-8") as f:
            calls = re.findall(r'"send-keys", (.*)\)', f.read())
        self.assertTrue(calls)
        for args in calls:
            words = [a.strip() for a in args.split(",")]
            free = [w for w in words if not w.startswith(('"', "*[")) and w != "p"]
            self.assertTrue(not free or '"-l"' in words, args)

    def test_applescript_string_is_quoted(self):
        s = 'say "hi" \\ then" & do shell script "rm -rf ~'
        q = terminals._as(s)
        self.assertTrue(q.startswith('"') and q.endswith('"'))
        inner = q[1:-1]
        self.assertIsNone(re.search(r'(?<!\\)(?:\\\\)*"', inner), "an unescaped quote ends the string early")
        self.assertEqual(inner.replace('\\"', '"').replace("\\\\", "\\"), s)


# Files the board writes outside its data directory, or for the demo's made-up world: (file, function), "*" any.
NOT_DATA = {("mycenter/sessions/actions.py", "_settings_restore"),  # the user's ~/.claude/settings.json: its own rights
            ("mycenter/sessions/terminals.py", "set_color"),        # a terminal's tty
            ("mycenter/board/demo.py", "*"), ("mycenter/board/demo_cli.py", "*")}


def modes(root):
    """{relative path: mode} of what is in root (links left out), root itself as "."."""
    out = {}
    for base, dirs, files in os.walk(root):
        for name in [""] + dirs + files:
            p = os.path.join(base, name) if name else base
            try:
                st = os.lstat(p)
            except FileNotFoundError:  # a file gone while walked (SQLite's -journal comes and goes): nothing to check
                continue
            if not stat.S_ISLNK(st.st_mode):
                out[os.path.relpath(p, root)] = stat.S_IMODE(st.st_mode)
    return out


class DataDirectory(unittest.TestCase):
    """SEC-7: the data directory and every file in it only for the user, copies and backups included."""

    def test_every_write_is_private(self):
        """A file the board writes is opened by config.private_open (or os.open with 0o600 where mycenter is not
        imported: the hooks, the restart's starter), unless it is not the board's data (NOT_DATA)."""
        bad = []
        for rel, text in sources("mycenter", "hooks", files=("server.py",)):
            tree = ast.parse(text)
            funcs = [f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
            for n in ast.walk(tree):
                if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open"):
                    continue
                mode = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "mode"), None)
                if not (isinstance(mode, ast.Constant) and set(str(mode.value)) & set("wax")):
                    continue
                first = n.args[0]
                if isinstance(first, ast.Call) and ast.unparse(first.func) == "os.open" and isinstance(first.args[-1], ast.Constant) \
                        and first.args[-1].value == 0o600:
                    continue
                fn = min((f for f in funcs if f.lineno <= n.lineno <= f.end_lineno), key=lambda f: f.end_lineno - f.lineno, default=None)
                if (rel, "*") in NOT_DATA or (rel, fn and fn.name) in NOT_DATA:
                    continue
                bad.append(f"{rel}:{n.lineno} open({ast.unparse(first)}, {mode.value!r})")
        self.assertEqual(bad, [], "write it with config.private_open")

    @unittest.skipIf(os.name == "nt", "POSIX rights")
    def test_private_open_narrows_and_appends(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "f")
            with open(p, "w") as f:
                f.write("a")
            os.chmod(p, 0o644)
            with config.private_open(p, "a") as f:
                f.write("b")
            self.assertEqual((stat.S_IMODE(os.stat(p).st_mode), open(p).read()), (0o600, "ab"))
            with config.private_open(os.path.join(d, "g"), "wb") as f:
                f.write(b"x")
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(d, "g")).st_mode), 0o600)
        finally:
            shutil.rmtree(d)

    @unittest.skipIf(os.name == "nt", "POSIX rights")
    def test_backup_of_the_config(self):
        """config.json.bak was written with a plain open, 0644, over a config that may hold a password."""
        d = tempfile.mkdtemp()
        path = os.path.join(d, "config.json")
        try:
            with mock.patch.object(config, "PATH", path):  # not the tests' shared config
                config.save_user_config({"a": 1})
                with open(path + ".bak", "w") as f:
                    f.write("{}")
                os.chmod(path + ".bak", 0o644)
                config.save_user_config({"a": 2})
                config.save_user_config({"a": 3})
            self.assertEqual(stat.S_IMODE(os.stat(path + ".bak").st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        finally:
            shutil.rmtree(d)
            config._cache.update(mtime=None, cfg=None)

    @unittest.skipIf(os.name == "nt", "POSIX rights")
    def test_the_board_narrows_and_writes_private(self):
        """A board started on a data directory an older version left 0755/0644 narrows it, and what it writes while it
        runs (the index, the state, the token, the config and its backup and history) is the user's only."""
        home = tempfile.mkdtemp(prefix="mycenter-sec-")
        data, port = os.path.join(home, "data"), free_port()
        os.makedirs(os.path.join(data, "prompts"))
        os.chmod(data, 0o755)
        for name in ("config.json.bak", "index.json", os.path.join("prompts", "old.md")):
            with open(os.path.join(data, name), "w") as f:
                f.write("{}")
            os.chmod(os.path.join(data, name), 0o644)
        outside = os.path.join(home, "outside.txt")  # a link in the data directory is not followed
        with open(outside, "w") as f:
            f.write("x")
        os.chmod(outside, 0o644)
        os.symlink(outside, os.path.join(data, "link"))
        old = os.umask(0o022)
        log = open(os.path.join(home, "server.log"), "w")
        proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py")], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                env=clean_env(HOME=home, USERPROFILE=home, MYCENTER_HOME=data, MYCENTER_PORT=str(port)))
        os.umask(old)
        try:
            for _ in range(300):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=5):
                        break
                except Exception as e:
                    getattr(e, "close", lambda: None)()  # a 503 while the first index is built
                    if proc.poll() is not None:
                        break
                    time.sleep(0.1)
            with open(os.path.join(data, "token")) as f:
                token = f.read().strip()

            def post(path, body):
                req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(),
                                             headers={"Content-Type": "application/json", "X-Token": token})
                try:
                    with urllib.request.urlopen(req, timeout=30) as r:
                        return json.load(r)
                except urllib.error.HTTPError as e:
                    self.fail(f"{path}: {e.code} {e.read().decode()[:300]}")
            for lang in ("en", "ru"):  # the config, its backup and its history
                post("/api/cc/patch", {"patch": {"language": lang}, "why": "test"})
            wide = {p: oct(m) for p, m in modes(data).items() if m & 0o077}
            self.assertEqual(stat.S_IMODE(os.stat(outside).st_mode), 0o644)
            self.assertEqual(wide, {})
            self.assertTrue({"config.json", "config.json.bak", "token", "index.json"} <= set(modes(data)), sorted(modes(data)))
            self.assertTrue(os.listdir(os.path.join(data, "config-history")))
        finally:
            proc.terminate()
            proc.wait(10)
            log.close()
            shutil.rmtree(home, ignore_errors=True)


class Leftovers(unittest.TestCase):
    """SEC-8: what would pile up in the data directory is removed once it is no longer needed: prompts after 3 days,
    a cut-off call's request file after an hour, a cut-off write's .tmp after a day; nothing else, no link."""

    def test_old_leftovers_go_the_rest_stays(self):
        d = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(d, "prompts"))
            now, day = time.time(), 86400
            ages = {"prompts/old.md": 4 * day, "prompts/new.md": 2 * day, "ews-old.xml": 2 * 3600, "ews-new.xml": 600,
                    "config.json.tmp": 2 * day, "index.json.tmp": 60, "config.json": 400 * day, "recaps.json": 9 * day,
                    "prompts/notes.txt": 9 * day}
            for name, age in ages.items():
                p = os.path.join(d, name)
                with open(p, "w") as f:
                    f.write("x")
                os.utime(p, (now - age, now - age))
            if os.name != "nt":
                os.symlink(os.path.join(d, "recaps.json"), os.path.join(d, "prompts", "link.md"))
                os.utime(os.path.join(d, "prompts", "link.md"), (now - 9 * day, now - 9 * day), follow_symlinks=False)
            gone = [g.replace(os.sep, "/") for g in config.clean_leftovers(now, d)]
            self.assertEqual(sorted(gone), sorted(["prompts/old.md", "ews-old.xml", "config.json.tmp"]))
            left = {os.path.relpath(os.path.join(b, f), d).replace(os.sep, "/") for b, _, fs in os.walk(d) for f in fs}
            self.assertEqual(left, set(ages) - set(gone) | ({"prompts/link.md"} if os.name != "nt" else set()))
        finally:
            shutil.rmtree(d)

    def test_housekeeping_cleans(self):
        from mycenter.board import watch
        with mock.patch.object(config, "clean_leftovers", return_value=[]) as clean, \
                mock.patch.object(watch, "activity", return_value=([], {})), \
                mock.patch.object(watch.places, "housekeep", return_value={"removed": [], "kept": []}):
            watch.housekeep_once()
        clean.assert_called_once()


class SettingsHideSecrets(unittest.TestCase):
    """SEC-6: the settings page reads the config with no token (GET), so it gets secrets hidden, as Claude does; what
    it sends back with *** keeps the saved value: Save, a source's Check, the preview."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = mock.patch.object(config, "PATH", os.path.join(self.d, "config.json"))
        self.p.start()
        config._cache.update(mtime=None, cfg=None)
        self.saved = {"jira": [{"url": "https://jira.example.com", "user": "ann", "password": "pa55-word-1"},
                               {"url": "https://jira2.example.com", "user": "ann", "password": "keychain:jira2"}],
                      "ical": [{"url": "https://calendar.example.com/private-abc123/basic.ics", "name": "Home"}]}
        config.save_user_config(self.saved)

    def tearDown(self):
        self.p.stop()
        config._cache.update(mtime=None, cfg=None)
        shutil.rmtree(self.d)

    def test_hidden_on_get_kept_on_save_check_and_preview(self):
        from mycenter.board import configure
        from mycenter.settings import confgate
        view = configure.settings_view()
        text = json.dumps(view)
        self.assertNotIn("pa55-word-1", text)
        self.assertNotIn("private-abc123", text)
        self.assertIn("keychain:jira2", text)  # a reference is no secret: the page shows it
        page = view["config"]
        self.assertEqual(page["jira"][0]["password"], "***")
        self.assertTrue({"path", "board", "defaults"} <= set(view))  # the rest of the view is as it was
        # the connection's Check gets the saved password, not ***
        with mock.patch.object(connections.jira, "test", return_value={"ok": True}) as test, \
                mock.patch.object(configure.feed, "refresh_all"):
            configure.settings_test("jira", page["jira"][0])
        self.assertEqual(test.call_args.args[0]["password"], "pa55-word-1")
        self.assertFalse(configure.settings_test("jira", {"url": "https://new.example.com", "password": "***"})["ok"])
        # the preview reads the saved values too
        draft, _ = confgate.drafted_whole(page)
        self.assertEqual(draft["jira"][0]["password"], "pa55-word-1")
        # Save: what came as *** keeps its value; a new value replaces it
        page["jira"][1]["user"] = "bob"
        page["ical"][0]["name"] = "Family"
        with mock.patch.object(configure.feed, "refresh_all"):
            configure.save_settings({"config": page, "base": view["version"], "why": "test"})
        cfg = config.user_config()
        self.assertEqual((cfg["jira"][0]["password"], cfg["jira"][1]["user"], cfg["ical"][0]["url"]),
                         ("pa55-word-1", "bob", self.saved["ical"][0]["url"]))
        page = configure.settings_view()
        page["config"]["jira"][0]["password"] = "new-pa55-2"
        with mock.patch.object(configure.feed, "refresh_all"):
            configure.save_settings({"config": page["config"], "base": page["version"], "why": "test"})
        self.assertEqual(config.user_config()["jira"][0]["password"], "new-pa55-2")


class OnlyTheUsersClick(unittest.TestCase):
    """SEC-4, SEC-11: the routes that let something go on (an approval, the consent to send other people's text to the
    model) are reached only from the page: no MCP tool or config tool of the board's names them."""

    def test_no_tool_names_the_routes(self):
        bad = []
        for rel, text in sources("mycenter", "hooks", "bin"):
            if rel.startswith("mycenter/board/") and rel.endswith(("demo.py", "demo_cli.py", "demo_mock.py")):
                continue
            for route in ("/api/radar/consent", "/api/builds/approve"):
                if route in text:
                    bad.append(f"{rel}: {route}")
        self.assertEqual(bad, [])


class PrivacyText(unittest.TestCase):
    """SEC-13: the privacy text (README's Privacy, the guide's Security) names every call to the model, and says what
    the local server gives and to whom."""
    NAMES = {"recaps": "recaps", "radar_check": "Radar's check", "close_note": "note on closing", "handoff": "handoff",
             "lists": "list's queries"}

    def section(self, path, head):
        with open(os.path.join(ROOT, path), encoding="utf-8") as f:
            text = f.read()
        part = text.split(head + "\n", 1)[1].split("\n## ", 1)[0]
        return re.sub(r"\s+", " ", part).replace("**", "")  # words, as read: line breaks and bold do not count

    def test_every_model_call_is_named(self):
        from mycenter.services import usage
        self.assertEqual(set(self.NAMES), set(usage.PURPOSES), "a new call to the model: name it in the privacy text")
        for path, head in (("README.md", "## Privacy"), ("docs/guide.md", "## Security")):
            text = self.section(path, head)
            with self.subTest(path):
                self.assertEqual([n for n in self.NAMES.values() if n not in text], [])
                self.assertIn("version", text)  # the daily look at the plugin's version on GitHub
                self.assertIn("127.0.0.1", text)
                self.assertIn("another program", text.lower())  # what the server does not protect against

    def test_the_guide_says_what_each_sends(self):
        text = self.section("docs/guide.md", "## Security")
        for words in ("no tool output", "800 characters", "output included", "GET", "--strict-mcp-config"):
            self.assertIn(words, text)


class Repository(unittest.TestCase):
    """SEC-12: gitleaks scans every pull request and, weekly, the whole history; local files are in .gitignore."""

    @unittest.skipUnless(shutil.which("git") and os.path.isdir(os.path.join(ROOT, ".git")), "a git clone")
    def test_local_files_are_ignored(self):
        local = [".env", ".env.work", ".venv/bin/python", "venv/x", ".claude/settings.local.json", "my.local.json",
                 "server.pem", "deploy.key", "id_rsa", "id_ed25519.pub", ".netrc", "config.json", "config.json.bak",
                 ".idea/workspace.xml", ".vscode/settings.json", "server.log", "index.json.tmp", "node_modules/x/y.js",
                 ".mypy_cache/x", ".ruff_cache/x", "tests/__pycache__/a.pyc"]
        kept = [".env.example", "config.example.json", "tests/recorded/gitlab/approve.json", "demo/scenario.json",
                ".claude-plugin/plugin.json"]
        git = lambda *a: subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True)
        self.assertEqual([p for p in local if git("check-ignore", "-q", "--no-index", p).returncode != 0], [], "add to .gitignore")
        self.assertEqual([p for p in kept if git("check-ignore", "-q", "--no-index", p).returncode == 0], [], "ignored by mistake")
        self.assertEqual(git("ls-files", "-ci", "--exclude-standard").stdout.split(), [], "a committed file .gitignore names")

    def read(self, name):
        with open(os.path.join(ROOT, ".github", "workflows", name), encoding="utf-8") as f:
            return f.read()

    def test_secret_scans(self):
        ci, weekly = self.read("ci.yml"), self.read("secrets.yml")
        self.assertIn("pull_request", ci)
        self.assertIn("gitleaks/gitleaks-action", ci)
        self.assertIn("schedule", weekly)
        self.assertIn("gitleaks/gitleaks-action", weekly)
        self.assertIn("fetch-depth: 0", weekly)  # the whole history, not the last commit


if __name__ == "__main__":
    unittest.main()
