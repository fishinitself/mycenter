"""ARCH-1..ARCH-3, ARCH-8 (docs/rules.md, Architecture): who may import whom. The packages are layers; a module imports only from its own
package and the layers below it, never the board (the package mycenter/board/) or server.py. An import against the layers fails; a part of the config
another module owns registers its check with confgate instead of confgate importing it."""
import ast, os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# what each package may import, apart from itself
MAY = {
    "settings": set(),                                   # the config and the texts: nothing below them
    "services": {"settings"},                            # the connections: only the settings they read
    "rules": {"settings"},                               # decisions from facts: no service, no source
    "sessions": {"settings", "services"},
    "sources": {"settings", "services", "rules"},
    "agents": {"settings", "services", "sessions"},       # AG-1: the agents, over the sessions' own code
    "board": {"settings", "services", "rules", "sessions", "sources", "agents"},
}
def import_targets(src, rel):
    """{packages (or "server") a module's source imports}, apart from its own package; rel: its path inside mycenter/."""
    me = rel.split("/")[0] if "/" in rel else rel[:-3]  # a package (the board is one), or "__init__"
    out = set()
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Import):  # ARCH-1: "import mycenter.board", "import server" count as well
            out |= {"server" if x.name.split(".")[0] == "server" else x.name.split(".")[1] for x in n.names
                    if x.name.split(".")[0] == "server" or x.name.startswith("mycenter.")}
            continue
        if not isinstance(n, ast.ImportFrom):
            continue
        if n.level == 0:
            if (n.module or "").split(".")[0] == "server":
                out.add("server")
                continue
            if not (n.module or "").startswith("mycenter"):
                continue
            parts = n.module.split(".")[1:]
            targets = parts[:1] or [x.name for x in n.names]
        elif n.level == 1 and "/" in rel:
            targets = [me]
        else:  # ".x" from mycenter/ itself, "..x" from a package
            targets = [n.module.split(".")[0]] if n.module else [x.name for x in n.names]
        out |= set(targets)
    return out - {me}


def imports():
    """{(module, package it imports)} for every module in mycenter/, the module as a path inside mycenter/."""
    out = set()
    base = os.path.join(ROOT, "mycenter")
    for d, _, fs in os.walk(base):
        for f in fs:
            if f.endswith(".py"):
                rel = os.path.relpath(os.path.join(d, f), base).replace(os.sep, "/")
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    out |= {(rel, t) for t in import_targets(fh.read(), rel)}
    return out


def layer(module):
    return module.split("/")[0] if "/" in module else module[:-3]


def against():
    return {(m, t) for m, t in imports() if t not in MAY.get(layer(m), set())}


class Layers(unittest.TestCase):
    def test_sees_the_modules(self):  # the scan walks the packages; one that saw nothing would pass the rest
        self.assertGreater(len({m for m, _ in imports()}), 20)
        self.assertTrue({"services/connections.py", "sources/prs.py", "board/views.py"} <= {m for m, _ in imports()})

    def test_no_import_against_the_layers(self):
        self.assertEqual(against(), set(), "import only from your package and the layers below (see MAY)")

    def test_nobody_imports_the_board_or_the_server(self):
        self.assertEqual({m for m, t in imports() if t in ("board", "server")}, set())

    def test_the_scan_sees_every_kind_of_import(self):  # ARCH-1: a plain import of the board or the server counts
        src = "import server\nimport mycenter.board.views\nfrom server import H\nfrom ..board import base\nimport os\n"
        self.assertEqual(import_targets(src, "sources/x.py"), {"server", "board"})
        self.assertEqual(import_targets("from . import y\nfrom ..settings import config\n", "sources/x.py"), {"settings"})

    def test_base_imports_no_other_board_module(self):  # ARCH-3: base is under the board's other modules
        with open(os.path.join(ROOT, "mycenter", "board", "base.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        self.assertEqual([ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level == 1], [])

    def test_the_board_package_defines_nothing_itself(self):  # ARCH-3
        # no names re-exported from mycenter/board/__init__.py: a function has one name, the module that owns it
        tree = ast.parse(open(os.path.join(ROOT, "mycenter", "board", "__init__.py"), encoding="utf-8").read())
        self.assertTrue(all(isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) for n in tree.body))



class Server(unittest.TestCase):
    """ARCH-2: server.py is HTTP only: its own functions are the token, the version and main(); the handler calls the board."""

    def test_holds_no_logic(self):
        tree = ast.parse(open(os.path.join(ROOT, "server.py"), encoding="utf-8").read())
        funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        classes = {n.name for n in tree.body if isinstance(n, ast.ClassDef)}
        self.assertEqual(funcs, {"_token", "_version", "main"}, "put the logic in a module of mycenter/board/")
        self.assertEqual(classes, {"H"})

    def test_routes_only_call_the_board(self):
        # a route answers with one call; up to 3 statements leave room for a 404 or the request's language
        tree = ast.parse(open(os.path.join(ROOT, "server.py"), encoding="utf-8").read())
        h = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "H")
        long = [f"{n.lineno}: {ast.unparse(n.test)[:60]}" for f in h.body if isinstance(f, ast.FunctionDef) and f.name.startswith("do_")
                for n in ast.walk(f) if isinstance(n, ast.If) and ("p ==" in ast.unparse(n.test) or "u.path" in ast.unparse(n.test))
                and len(n.body) > 3]
        self.assertEqual(long, [], "put the route's logic in a module of mycenter/board/")


class ConfigChecks(unittest.TestCase):
    """ARCH-1: a lower layer gets what a higher one has by registration. The modules that own a part of the config register its check and the conversion of its old form; a board
    started as server.py starts it has them all."""

    def test_the_board_registers_them(self):
        import json, subprocess, sys, tempfile
        code = ("import importlib, json, pkgutil, sys; sys.path.insert(0, %r); import mycenter.board as b; "
                "[importlib.import_module('mycenter.board.' + m.name) for m in pkgutil.iter_modules(b.__path__)]; "
                "from mycenter.settings import confgate; "
                "print(json.dumps([[f.__module__ for f in confgate.CHECKS], [f.__module__ for f in confgate.CONVERSIONS]]))") % ROOT
        env = {**os.environ, "MYCENTER_HOME": tempfile.mkdtemp()}  # importing the board makes its data directory
        checks, conversions = json.loads(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env,
                                                         check=True).stdout)
        self.assertEqual(sorted(checks), ["mycenter.rules.attention", "mycenter.sources.builds", "mycenter.sources.lists", "mycenter.sources.mail", "mycenter.sources.tasks"])
        self.assertEqual(conversions, ["mycenter.sources.lists", "mycenter.sources.lists", "mycenter.sources.mail"])  # RAD-21: tails_named


if __name__ == "__main__":
    unittest.main()


def py_files():
    """(module as a path inside mycenter/, its source) for every module."""
    base = os.path.join(ROOT, "mycenter")
    for d, _, fs in os.walk(base):
        for f in sorted(fs):
            if f.endswith(".py"):
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    yield os.path.relpath(os.path.join(d, f), base).replace(os.sep, "/"), fh.read()


def data_files():
    """{name: {modules}}: the files and folders under the board's data that each module names (a join of DATA and a
    literal), the module as a path inside mycenter/."""
    out = {}
    for rel, src in py_files():
        for n in ast.walk(ast.parse(src)):
            if isinstance(n, ast.Call) and ast.unparse(n.func) == "os.path.join" and len(n.args) >= 2 \
                    and ast.unparse(n.args[0]).split(".")[-1] == "DATA" and isinstance(n.args[1], ast.Constant):
                out.setdefault(n.args[1].value, set()).add(rel)
    return out


class Data(unittest.TestCase):
    """ARCH-8: one truth for what the board keeps: each file under its data has one module that owns it; state.json is
    read and written only by sessions/actions.py (a change through update_state, under its lock, ASG-18); its records of
    hand-overs are changed only by their model."""

    def test_each_file_has_one_owner(self):
        files = data_files()
        self.assertTrue({"state.json", "config.json", "activity.db", "prompts"} <= set(files), files)  # the scan sees them
        self.assertEqual({k: sorted(v) for k, v in files.items() if len(v) > 1}, {}, "ask the module that owns the file")

    def test_only_actions_touches_state_json(self):
        import re
        bad = [rel + ": " + m for rel, src in py_files() if rel != "sessions/actions.py"
               for m in re.findall(r"\bsave_state\(|actions\.STATE_PATH|\"state\.json\"", src)]
        self.assertEqual(bad, [], "read with actions.load_state(), change with actions.update_state(fn)")

    def test_only_the_model_changes_the_hand_over_records(self):
        import re
        rec = r'"(?:assignments|outbox|typing|stranded|pending)"'
        write = re.compile(r"\b(?:st|s|state)\[" + rec + r"\]\s*(?:=[^=]|\.(?:append|pop|remove|insert|update|clear|extend|setdefault)\(|\[[^\]]+\]\s*=[^=])"
                           r"|\.(?:setdefault|pop)\(" + rec + r"|\.update\((?:assignments|outbox|typing|stranded|pending)=")
        own = ("sessions/assignments.py", "sessions/actions.py", "board/demo.py")  # demo: its scenario's own "pending"
        bad = [f"{rel}:{i}" for rel, src in py_files() if rel not in own
               for i, line in enumerate(src.splitlines(), 1) if write.search(line)]
        self.assertEqual(bad, [], "change them through sessions/assignments.py (ASG-16, ASG-20)")


class Docs(unittest.TestCase):
    """ARCH-16: each document has one job: the spec's Architecture holds the rules, CLAUDE.md and docs/architecture.md
    point to them instead of holding them."""

    def test_the_rules_are_in_the_spec_and_the_others_point_there(self):
        def read(*p):
            with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
                return f.read()
        rules = read("docs", "rules.md")
        self.assertIn("\n## Architecture\n", rules)
        for doc in (("CLAUDE.md",), ("docs", "architecture.md")):
            self.assertIn("ARCH-1..ARCH-", read(*doc), doc)
        self.assertNotIn('are in `CLAUDE.md`, "How the code is organized"', read("docs", "architecture.md"))

    def test_what_comes_next_is_the_roadmap_and_its_items_are_issues(self):
        """ARCH-16 (#739): one page for the direction, docs/ROADMAP.md; no second plan; no work items or history in it
        (those are Issues and git): no checkboxes, no "Done" list, and every step it tracks names its issue."""
        self.assertFalse(os.path.exists(os.path.join(ROOT, "docs", "PLAN.md")), "the plan is docs/ROADMAP.md")
        with open(os.path.join(ROOT, "docs", "ROADMAP.md"), encoding="utf-8") as f:
            roadmap = f.read()
        self.assertNotRegex(roadmap, r"(?m)^\s*[-*] \[[ xX]\]", "a work item goes to Issues")
        self.assertNotRegex(roadmap, r"(?mi)^(#+ *)?done\b|^\s*done:", "what was done is in git and the CHANGELOG")
        self.assertRegex(roadmap, r"#\d+", "the steps it tracks name their issues")
        # ARCH-16 (#799): each part says where it stands, in one of four words, and what is left names its gap or issue
        table = re.search(r"## Where each part stands\n(.*?)\n## ", roadmap, re.S)
        self.assertTrue(table, "the roadmap says where each part stands")
        rows = [r.split("|")[1:-1] for r in table.group(1).splitlines() if r.startswith("| ") and "---" not in r][1:]
        self.assertGreater(len(rows), 5)
        for part, status, left in rows:
            self.assertRegex(status.strip(), r"^(Stable|Beta|Preview|Partial)\b", part)
            if status.strip() in ("Partial", "Preview"):
                self.assertRegex(left, r"#\d+", part + ": what is left names its issue")
        for doc in (("CLAUDE.md",), ("README.md",), ("docs", "rules.md")):
            with open(os.path.join(ROOT, *doc), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("ROADMAP.md", text, doc)
            self.assertNotIn("PLAN.md", text, doc)


def text_opens(src):
    """ARCH-18 (#770): the lines of built-in open() calls in text mode with no encoding (Windows would use its code page)."""
    out = []
    for n in ast.walk(ast.parse(src)):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open"):
            continue
        mode = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "mode"), None)
        binary = isinstance(mode, ast.Constant) and "b" in str(mode.value)
        if not binary and not any(k.arg == "encoding" for k in n.keywords):
            out.append(n.lineno)
    return out


class Encoding(unittest.TestCase):
    """ARCH-18 (#770): the board's files are UTF-8 on every system: no open() in text mode without an encoding;
    private_open writes UTF-8 by itself; read_open reads an older board's file in the Windows code page."""

    def test_the_scan_sees_a_text_open(self):  # a scan that sees nothing would pass the rest
        self.assertEqual(text_opens('open(p)\nopen(p, "w")\nopen(p, "rb")\nopen(p, encoding="utf-8")\nopen(p, mode="wb")\nx.open(p)'), [1, 2])

    def test_no_text_open_without_an_encoding(self):
        bad = []
        files = [os.path.join(ROOT, "server.py")] + [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(ROOT, "mycenter")) for f in fs if f.endswith(".py")]
        for path in files:
            with open(path, encoding="utf-8") as fh:
                bad += [f"{os.path.relpath(path, ROOT)}:{n}" for n in text_opens(fh.read())]
        self.assertEqual(bad, [], "open() in text mode needs encoding=\"utf-8\" (or config.read_open / private_open)")

    def test_written_and_read_as_utf8_whatever_the_system_says(self):
        import locale, tempfile
        from unittest import mock
        from home import TMP  # noqa: F401  the test home
        from mycenter.settings import config
        d = tempfile.mkdtemp(dir=TMP)
        p = os.path.join(d, "s.json")
        with config.private_open(p) as f:
            f.write("✅ — é")
        with open(p, "rb") as f:
            self.assertEqual(f.read(), "✅ — é".encode("utf-8"))
        real = os.fdopen  # this system's default may be UTF-8 already: private_open must say it, not rely on it
        with mock.patch.object(config.os, "fdopen", side_effect=lambda fd, mode, **kw: real(fd, mode, **kw)) as fdopen:
            with config.private_open(p + ".2") as f:
                f.write("x")
            with config.private_open(p + ".2", "wb") as f:
                f.write(b"x")
        self.assertEqual([c.kwargs.get("encoding") for c in fdopen.call_args_list], ["utf-8", None])
        self.assertEqual(config.read_open(p).read(), "✅ — é")
        with open(p, "wb") as f:  # an older board on Windows wrote its code page
            f.write("café — ok".encode("cp1252"))
        with mock.patch.object(locale, "getpreferredencoding", return_value="cp1252"):
            self.assertEqual(config.read_open(p).read(), "café — ok")

