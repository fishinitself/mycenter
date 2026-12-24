"""docs/architecture.md, Modules: who may import whom. The packages are layers; a module imports only from its own
package and the layers below it, never the board (the package mycenter/board/) or server.py. An import against the layers fails; a part of the config
another module owns registers its check with confgate instead of confgate importing it."""
import ast, os, unittest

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
def imports():
    """{(module, package it imports)} for every module in mycenter/, the module as a path inside mycenter/."""
    out = set()
    base = os.path.join(ROOT, "mycenter")
    for d, _, fs in os.walk(base):
        for f in fs:
            if not f.endswith(".py"):
                continue
            rel = os.path.relpath(os.path.join(d, f), base).replace(os.sep, "/")
            me = rel.split("/")[0] if "/" in rel else rel[:-3]  # a package (the board is one), or "__init__"
            for n in ast.walk(ast.parse(open(os.path.join(d, f), encoding="utf-8").read())):
                if not isinstance(n, ast.ImportFrom):
                    continue
                if n.level == 0:
                    if not (n.module or "").startswith("mycenter"):
                        continue
                    parts = n.module.split(".")[1:]
                    targets = parts[:1] or [a.name for a in n.names]
                elif n.level == 1 and "/" in rel:
                    targets = [me]
                else:  # ".x" from mycenter/ itself, "..x" from a package
                    targets = [n.module.split(".")[0]] if n.module else [a.name for a in n.names]
                out |= {(rel, t) for t in targets if t != me}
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

    def test_the_board_package_defines_nothing_itself(self):
        # no names re-exported from mycenter/board/__init__.py: a function has one name, the module that owns it
        tree = ast.parse(open(os.path.join(ROOT, "mycenter", "board", "__init__.py"), encoding="utf-8").read())
        self.assertTrue(all(isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) for n in tree.body))



class Server(unittest.TestCase):
    """server.py is HTTP only: its own functions are the token, the version and main(); the handler calls the board."""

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
    """The modules that own a part of the config register its check and the conversion of its old form; a board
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
