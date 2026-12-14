"""rules.md, Security and privacy (SEC-*): what goes to the model, secrets off the command line, no shell, the
repository's secret scan. The local server's checks (SEC-9) are in test_server.py, the recaps' tail (SEC-3) in
test_recaps.py."""
import ast, os, re, unittest
from unittest import mock

from home import ROOT  # first: the test home, before mycenter reads it
from mycenter.board import checks
from mycenter.services import connections
from mycenter.sessions import terminals


def sources(*dirs, files=()):
    """(relative path, text) of the board's Python code."""
    out = [(f, os.path.join(ROOT, f)) for f in files]
    for d in dirs:
        for base, _, fs in os.walk(os.path.join(ROOT, d)):
            out += [(os.path.relpath(os.path.join(base, f), ROOT), os.path.join(base, f)) for f in fs if f.endswith(".py")]
    texts = []
    for rel, p in sorted(out):
        with open(p, encoding="utf-8") as f:
            texts.append((rel, f.read()))
    return texts


class ModelCalls(unittest.TestCase):
    """SEC-2: every call to the model is one of five named ones, with no tools and no session kept."""

    def test_no_tools_and_nothing_kept(self):
        a = connections.claude.args("hello", "haiku")
        self.assertEqual(a[a.index("--tools") + 1], "")
        self.assertIn("--no-session-persistence", a)

    def test_the_calls_are_the_named_ones(self):
        """Each use of claude.ask names its purpose with a literal, and the purposes are the five of the rule."""
        purposes, unnamed = set(), []
        for rel, text in sources("mycenter", files=("server.py",)):
            tree = ast.parse(text)
            for n in ast.walk(tree):
                use = isinstance(n, ast.Attribute) and n.attr == "ask" and isinstance(n.value, ast.Attribute) and n.value.attr == "claude"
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


class Repository(unittest.TestCase):
    """SEC-12: gitleaks scans every pull request and, weekly, the whole history."""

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
