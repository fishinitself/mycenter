"""The reference stays current (docs/rules.md CFG-7): every setting has an entry, every entry says something and points
at what exists, and the skills name only settings, code, files and commands that exist.

The code's own reads of the config are followed too (ConfigReads): inside each function, through a module's functions
that return a part of the config, and into the module's functions a part is passed to. A part handed to a function of
another module is not followed (docs/rules.md, G20)."""
import ast, glob, importlib, os, re, tempfile, unittest

import home  # noqa: F401  (first: the test home, before mycenter reads it)
from home import ROOT
from mycenter.settings import config, confgate, reference

TABS = {"general", "appearance", "sources", "picker", "workspace", "calendar", "mail", "lists", "radar", "helper", "prs", "sessions", "json"}


def code_text():
    """The board's own code, Python and the page's scripts, for "is this key still read anywhere"."""
    files = glob.glob(os.path.join(ROOT, "mycenter", "**", "*.py"), recursive=True) + glob.glob(os.path.join(ROOT, "static", "js", "*.js"))
    out = []
    for f in files:
        with open(f, encoding="utf-8") as fh:
            out.append(fh.read())
    return "\n".join(out)


def mcconfig_commands():
    with open(os.path.join(ROOT, "bin", "mcconfig.py"), encoding="utf-8") as f:
        src = f.read()
    return set(re.findall(r'cmd == "([a-z-]+)"', src)), set(re.findall(r"^  mcconfig\.py ([a-z-]+)", src, re.M))


def resolves(name, entries):
    """A name a skill uses is a setting (a path, or the end of one), code (module.attr), or a file the board uses."""
    flat = {p.replace("[]", ""): p for p in entries}
    if name in flat or any(p.endswith("." + name) for p in flat):
        return "setting"
    mod, _, attr = name.rpartition(".")
    for pkg in ("settings", "services", "rules", "sessions", "sources", "board"):
        try:
            if hasattr(importlib.import_module(f"mycenter.{pkg}.{mod}"), attr):
                return "code"
        except ImportError:
            pass
    with open(os.path.join(ROOT, "docs", "guide.md"), encoding="utf-8") as f:
        files_section = f.read().split("## Files", 1)[1].split("\n## ", 1)[0]
    if f"`{name}`" in files_section or f"/{name}`" in files_section or glob.glob(os.path.join(ROOT, "**", name), recursive=True):
        return "file"
    return None


class _Reads:
    """The config paths one function reads: a small data flow over the ways code gets the config (config.get(),
    user_config(), source("x"), sources("x"), a connection's conf()), through assignments, "or {}", loops, .get("k"),
    ["k"], and the module's functions that return such a part (rets)."""
    CFG, MANY = {"config", "cfgmod"}, {k for k in config.SOURCE_KINDS if k not in ("bitbucket", "github", "exchange")}

    def __init__(self, fn, rets, params=None):
        self.fn, self.rets, self.names = fn, rets, dict((params or {}).get(fn.name) or {})  # params: what callers pass in

    @staticmethod
    def lit(n):
        return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None

    @staticmethod
    def join(p, k):
        return k if p == "" else p + "." + k

    def path(self, e):
        if isinstance(e, ast.BoolOp):
            return next((p for p in map(self.path, e.values) if p is not None), None)
        if isinstance(e, ast.Name):
            return self.names.get(e.id)
        if isinstance(e, ast.Subscript):
            p, k = self.path(e.value), self.lit(e.slice)
            return self.join(p, k) if p is not None and k else None
        if not isinstance(e, ast.Call):
            return None
        if isinstance(e.func, ast.Name):
            return self.rets.get(e.func.id)
        if not isinstance(e.func, ast.Attribute):
            return None
        f, obj, arg = e.func.attr, e.func.value, self.lit(e.args[0]) if e.args else None
        if isinstance(obj, ast.Name) and obj.id in self.CFG:
            if f in ("get", "user_config") and not e.args:
                return ""
            if f in ("source", "sources") and arg:
                return arg + "[]" if f == "sources" and arg in self.MANY else arg
        if f == "conf" and not e.args and getattr(obj, "attr", getattr(obj, "id", None)) in config.SOURCE_KINDS:
            return getattr(obj, "attr", getattr(obj, "id", None))
        if f == "get" and arg:
            p = self.path(obj)
            return self.join(p, arg) if p is not None else None
        return None

    def reads(self):
        for _ in range(4):  # the names, until they settle
            for n in ast.walk(self.fn):
                if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                    p = self.path(n.value)
                    if p is not None:
                        self.names[n.targets[0].id] = p
                elif isinstance(n, (ast.For, ast.comprehension)) and isinstance(n.target, ast.Name):
                    p = self.path(n.iter)
                    if p is not None:
                        self.names[n.target.id] = p if p.endswith("[]") else p + "[]"
        out = []
        for n in ast.walk(self.fn):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and n.args and self.lit(n.args[0]):
                p = self.path(n.func.value)
                if p is not None:
                    out.append((self.join(p, self.lit(n.args[0])), n.lineno))
            elif isinstance(n, ast.Subscript) and self.lit(n.slice):
                p = self.path(n.value)
                if p is not None:
                    out.append((self.join(p, self.lit(n.slice)), n.lineno))
        return out


def _imports(tree, here):
    """{name: module file} for the modules a module imports by name ("from ..sources import objects", "from . import
    fit"), here being its own file."""
    out, pkg = {}, os.path.dirname(here)
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.level:
            base = pkg
            for _ in range(n.level - 1):
                base = os.path.dirname(base)
            if n.module:
                base = os.path.join(base, *n.module.split("."))
            for a in n.names:
                f = os.path.join(base, a.name + ".py")
                if os.path.isfile(f):
                    out[a.asname or a.name] = f
    return out


def _passes(fns, r, imports, params, local):
    """Record what a function passes on: into the module's own functions (local), and into a function of a module it
    imports (params of that module's file)."""
    for x in ast.walk(r.fn):
        if not isinstance(x, ast.Call):
            continue
        if isinstance(x.func, ast.Name) and x.func.id in fns:
            target, names = local.setdefault(x.func.id, {}), [a.arg for a in fns[x.func.id].args.args]
        elif (isinstance(x.func, ast.Attribute) and isinstance(x.func.value, ast.Name) and x.func.value.id in imports
              and x.func.attr in params.get(imports[x.func.value.id], {}).get("", {})):
            f = imports[x.func.value.id]
            target, names = params[f].setdefault(x.func.attr, {}), params[f][""][x.func.attr]
        else:
            continue
        for i, a in enumerate(x.args):
            pth = r.path(a)
            if pth is not None and i < len(names):
                target[names[i]] = pth
        for kw in x.keywords:
            pth = r.path(kw.value)
            if pth is not None and kw.arg:
                target[kw.arg] = pth


def config_reads(src, here=None, params=None):
    """[(path, line)] of the config paths a module reads: also through the module's functions that return a part of the
    config (rets), into the module's functions a part is passed to as an argument, and (with program_reads) into the
    functions of other modules it is passed to (params: {file: {function: {argument: path}}, "": arguments})."""
    tree, rets = ast.parse(src), {}
    fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    params = params if params is not None else {}
    mine = params.setdefault(here, {})
    mine.setdefault("", {name: [a.arg for a in fn.args.args] for name, fn in fns.items()})
    imports = _imports(tree, here) if here else {}
    for _ in range(4):  # until the parts returned and passed on settle
        for n in fns.values():
            r = _Reads(n, rets, mine)
            r.reads()
            for x in ast.walk(n):
                if isinstance(x, ast.Return) and x.value is not None and r.path(x.value) is not None:
                    rets[n.name] = r.path(x.value)
            _passes(fns, r, imports, params, mine)
    out = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out += _Reads(n, rets, mine).reads()
    return [(re.sub(r"(\[\])+", "[]", p), ln) for p, ln in out]


def program_reads(files):
    """CFG-7 over the whole code: config_reads of each module, a part passed into another module's function followed
    there (G20). files: {path: source}; gives {path: [(config path, line)]}."""
    params = {f: {"": {n.name: [a.arg for a in n.args.args] for n in ast.parse(src).body if isinstance(n, ast.FunctionDef)}}
              for f, src in files.items()}
    for _ in range(3):  # a part passed on and on, across modules
        for f, src in files.items():
            config_reads(src, f, params)
    return {f: config_reads(src, f, params) for f, src in files.items()}


def known(path, entries):
    """In the reference, a part that holds entries of it (prs.github holds prs.github.author_query), or a key of a map
    whose keys are free (picker[].title.en)."""
    return (path in entries or any(e.startswith(path + ".") or e.startswith(path + "[]") for e in entries)
            or any(v.get("map") and path.startswith(k + ".") for k, v in entries.items()))


class ConfigReads(unittest.TestCase):
    """docs/rules.md CFG-7: a key the code reads has an entry in the reference, so the configure skill knows it."""

    def test_every_read_is_in_the_reference(self):
        e, bad, files = reference.entries(), [], {}
        for f in sorted(glob.glob(os.path.join(ROOT, "mycenter", "**", "*.py"), recursive=True)):
            with open(f, encoding="utf-8") as fh:
                files[f] = fh.read()
        for f, reads in sorted(program_reads(files).items()):
            for p, ln in reads:
                if not known(p, e):
                    bad.append(f"{os.path.relpath(f, ROOT)}:{ln} {p}")
        self.assertEqual(bad, [], "add them to mycenter/settings/reference.json (and DEFAULTS for a new top-level key)")

    def test_the_scan_catches_a_read(self):
        src = """
def _conf():
    return cfgmod.get().get("mail") or {}

def poll():
    c = _conf()
    n = c.get("new_limit")
    for j in config.sources("jira"):
        u = j["url"]
    m = config.get()["lists"]
    for lst in m:
        q = (lst.get("match") or {}).get("jql")
    x = connections.bitbucket.conf()["token"]
"""
        self.assertEqual(sorted(p for p, _ in config_reads(src)),
                         ["bitbucket.token", "jira[].url", "lists", "lists[].match", "lists[].match.jql", "mail", "mail.new_limit"])
        self.assertFalse(known("mail.new_limit", reference.entries()))
        self.assertTrue(known("prs.github", reference.entries()))
        self.assertTrue(known("picker[].title.en", reference.entries()))  # a map's own keys

    def test_into_a_function_it_is_passed_to(self):
        src = """
def poll():
    for lst in config.get()["lists"]:
        news(lst, 3)

def news(lst, n):
    return lst.get("days"), lst["rules"]
"""
        self.assertEqual(sorted(p for p, _ in config_reads(src)), ["lists", "lists[].days", "lists[].rules"])


    def test_into_another_module(self):  # G20: a part passed into a function of a module it imports is followed there
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "pkg", "sources"))
        a, b = os.path.join(d, "pkg", "board.py"), os.path.join(d, "pkg", "sources", "news.py")
        for f in (a, b):
            open(f, "w").close()
        files = {a: """
from .sources import news

def poll():
    for lst in config.get()["lists"]:
        news.check(lst, limit=3)
""", b: """
def check(lst, limit):
    return lst.get("days"), lst["rules"]
"""}
        got = program_reads(files)
        self.assertEqual(sorted(p for p, _ in got[a]), ["lists"])
        self.assertEqual(sorted(p for p, _ in got[b]), ["lists[].days", "lists[].rules"])


class Reference(unittest.TestCase):
    def setUp(self):
        self.e = reference.entries()

    def test_every_setting_has_an_entry(self):
        keys = set(config.DEFAULTS) | set(config.SOURCE_KINDS) | (confgate.KNOWN - {"$schema"})
        self.assertEqual(sorted(keys - set(self.e)), [], "add them to mycenter/settings/reference.json")

    def test_every_entry_is_a_setting(self):
        tops = {p for p in self.e if reference.section_of(p) == p}
        self.assertEqual(sorted(tops - confgate.KNOWN), [], "a top-level entry the config does not know")
        code = code_text()  # a heuristic: the last part of the path is still named in the code
        last = lambda p: [x for x in re.split(r"[.\[\]]+", p) if x][-1]
        gone = [p for p in self.e if p not in tops and not self.e[p].get("legacy")
                and '"' + last(p) + '"' not in code and "." + last(p) not in code]
        self.assertEqual(gone, [], "no code reads these any more")

    def test_every_entry_says_what_it_is(self):
        en, rows = reference.en_texts(), reference.readme_rows()
        for p, e in self.e.items():
            with self.subTest(p):
                self.assertIn(e.get("tab"), TABS)
                for k in ("label", "hint"):
                    if k in e:
                        self.assertIn(e[k], en, f"{p}: no en text {e[k]}")
                if e.get("readme"):
                    self.assertIn(p, rows, f"{p}: no row in the Configuration table (docs/configuration.md)")
                if e.get("part_of"):
                    self.assertIn(e["part_of"], self.e)
                self.assertTrue(reference.resolve(p)["what"] or e.get("legacy"), f"{p} says nothing")

    def test_the_page_offers_the_reference_values(self):  # #106: a setting's values live in the reference; the page's
        import re                                          # choices are checked against it, not kept as a second truth
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        js = open(os.path.join(root, "static", "js", "settings.js"), encoding="utf-8").read()
        html = open(os.path.join(root, "static", "index.html"), encoding="utf-8").read()
        q = lambda s: re.findall(r'"([^"]*)"', s)
        page = {
            "theme": q(re.search(r"const THEMES = \[([^\]]*)\]", html).group(1)),
            "language": [v for v in q(re.search(r'W\("language".*?options: \[(.*?)\]\]', js).group(1))[::2] if v],
            "open_in": q(re.search(r"const places = \[([^\]]*)\]", js).group(1)),  # AG-6: one table for every agent
            "codex.open_in": q(re.search(r"const places = \[([^\]]*)\]", js).group(1)),
            "exchange.auth": q(re.search(r'W\("auth".*?options: \[(.*?)\]\]', js).group(1))[::2],
            "radar.place.answer": [v for v in q(re.search(r'W\("radar\.place\." \+ a.*?options: \[(.*?)\]\]', js, re.S).group(1))[::2] if v],
        }
        for p, vals in page.items():
            with self.subTest(p):
                self.assertEqual(sorted(vals), sorted(self.e[p]["values"]))

    def test_validate_reads_the_reference(self):  # #106: required keys and values from the reference
        from mycenter.settings import confgate
        got = confgate.validate({"theme": "neon", "language": "ru", "open_in": "app", "radar": {"place": {"review": "side"}},
                                 "exchange": {"ews_url": "u", "auth": "kerberos"}, "jira": [{"user": "x"}], "bitbucket": {"url": "b"}})
        self.assertEqual(sorted(x["path"] for x in got), ["exchange.auth", "jira[0].url", "radar.place.review", "theme"])
        self.assertIn("not one of: aurora", next(x["problem"] for x in got if x["path"] == "theme"))
        self.assertEqual(reference.resolve("open_in")["values"], ["iterm", "terminal", "tmux", "app"])
        self.assertTrue(reference.resolve("jira[].url")["required"])

    def test_the_readme_table_is_the_reference(self):
        rows = reference.readme_rows()
        self.assertEqual(sorted(k for k in rows if not self.e.get(k, {}).get("readme")), [], "a README row the reference does not point at")

    def test_the_english_texts_are_read_whole(self):
        en = reference.en_texts()
        self.assertGreater(len(en), 700)
        self.assertIn("tab_sources", en)
        self.assertEqual(en["tab_sources"], "Sources")

    def test_sections_are_small(self):  # CFG-6: the cheap way: the skill reads one small part
        import json
        self.assertLess(len(json.dumps(reference.index())), 6000)
        for s in reference.index():
            name = s.split(":", 1)[0]
            self.assertLess(len(json.dumps(reference.section(name))), 12000, name)


class SchemaCommand(unittest.TestCase):
    """mcconfig.py schema: the index of sections without one, a section's entries with it, a refusal for no such one."""
    def test_index_section_refusal(self):
        from mycenter.board import configure
        self.assertTrue(any(s.startswith("mail: ") for s in configure.schema(None)["sections"]))
        got = configure.schema("mail")["entries"]
        self.assertIn("mail.unread_limit", [x["path"] for x in got])
        self.assertTrue(all(x["what"] and x["settings"] for x in got if "legacy" not in x))
        with self.assertRaises(confgate.Refused):
            configure.schema("nosuch")


class Skills(unittest.TestCase):
    """The skills name only what exists, and the current form of a setting, not an old one (unless they say it is old);
    CFG-5: their knowledge of the keys is the reference."""

    def skill_lines(self):
        for f in sorted(glob.glob(os.path.join(ROOT, "skills", "*", "SKILL.md"))):
            with open(f, encoding="utf-8") as fh:
                for n, line in enumerate(fh, 1):
                    yield os.path.relpath(f, ROOT), n, line

    def test_names_exist(self):
        e, bad = reference.entries(), []
        for f, n, line in self.skill_lines():
            for name in re.findall(r"`([A-Za-z_][\w\[\]]*(?:\.[\w\[\]]+)+)`", line):
                if name.startswith("${") or "/" in name:
                    continue
                kind = resolves(name, e)
                legacy = kind == "setting" and any(v.get("legacy") for p, v in e.items() if p.replace("[]", "") == name)
                if not kind or (legacy and "old" not in line.lower()):
                    bad.append(f"{f}:{n} `{name}`" + (" is an old form" if kind else ""))
        self.assertEqual(bad, [])

    def test_commands_exist(self):
        dispatched, documented = mcconfig_commands()
        self.assertEqual(dispatched, documented, "bin/mcconfig.py: --help and the commands differ")
        bad = []
        for f, n, line in self.skill_lines():
            named = re.findall(r"mcconfig\.py ([a-z][a-z-]+)", line) + re.findall(r"^- `([a-z][a-z-]+)(?: [^`]*)?`(?: —|[.,]|$)", line)
            bad += [f"{f}:{n} {c}" for c in named if c not in dispatched]
        self.assertEqual(bad, [])

    def test_schema_sections_exist(self):
        bad = []
        for f, n, line in self.skill_lines():
            for name in re.findall(r"schema ([a-z_]+)", line):
                if not reference.section(name):
                    bad.append(f"{f}:{n} schema {name}")
        self.assertEqual(bad, [])

    def test_the_configure_skill_knows_every_command(self):
        dispatched, _ = mcconfig_commands()
        with open(os.path.join(ROOT, "skills", "configure", "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(sorted(c for c in dispatched if f"`{c}" not in text), [])

    def test_onboarding_tells_radar_from_radar(self):
        """RAD-17: guided setup says a feed works from its confirmed state, and names what Radar holds from Radar (MCP-7)."""
        with open(os.path.join(ROOT, "skills", "onboard", "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        head = text.split("---")[1]
        self.assertIn("mcp__plugin_mycenter_board__what_waits_for_me", head)  # the tool is allowed
        part = text.split("## Where a feed stands", 1)[1].split("\n## ", 1)[0]
        for want in ("`waiting`", "`--wait`", "`errors`", "what_waits_for_me", "proves access only"):  # CFG-22: fresh reads
            self.assertIn(want, part)

    def test_one_thing_is_not_a_first_setup(self):
        """CFG-24: a request for one thing is done directly, on an empty board too; RAD-15: no language question when
        the board's language is set."""
        with open(os.path.join(ROOT, "skills", "configure", "SKILL.md"), encoding="utf-8") as f:
            step = f.read().split("1. **Look:**", 1)[1].split("\n2. ", 1)[0]
        self.assertNotIn("has no sources", step)  # an empty board alone no longer sends Claude to onboarding
        for want in ("not by how empty the board is", "A request for one thing", "on an empty board too", "onboard/SKILL.md"):
            self.assertIn(want, step)
        with open(os.path.join(ROOT, "skills", "onboard", "SKILL.md"), encoding="utf-8") as f:
            lang = f.read().split("## 1. Language", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`language` is set already", lang)
        self.assertIn("without asking", lang)

    def test_configure_tells_radar_from_radar(self):
        """RAD-17: after a change, the configure skill too names what Radar holds from Radar (MCP-7)."""
        with open(os.path.join(ROOT, "skills", "configure", "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        head = text.split("---")[1]
        self.assertIn("mcp__plugin_mycenter_board__what_waits_for_me", head)  # the tool is allowed
        part = text.split("6. **Check and tell:**", 1)[1].split("\n## ", 1)[0]
        for want in ("`waiting`", "`--wait`", "`errors`", "what_waits_for_me"):  # CFG-22: reads begun after the change
            self.assertIn(want, part)


if __name__ == "__main__":
    unittest.main()
