"""REL-3 (#485): the board holds no dead code. What nothing in the product reaches goes: a top-level function or
constant of the page's scripts, a CSS class, a message key, an icon, a top-level Python function or class. Code reached
only from the tests is dead too: the tests are not read here."""
import ast, bisect, glob, os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "static")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def js_files():
    return {os.path.relpath(f, ROOT): read(f) for f in sorted(glob.glob(os.path.join(STATIC, "js", "*.js")) +
                                                               glob.glob(os.path.join(STATIC, "js", "state", "*.js")))}  # ASG-21: the modules


HTML = read(os.path.join(STATIC, "index.html"))
DEF = re.compile(r"^(?:async\s+)?function\s+(\w+)|^(?:const|let|var)\s+(\w+)\s*=", re.M)
TOP = re.compile(r"^\S", re.M)


# a use of a name: not a property of something else (x.name), but a spread (...name) is a use
WORD = re.compile(r"(?<![\w$])(?:(?<=\.\.\.)|(?<!\.))([A-Za-z_$][\w$]*)")


def dead_js(files, html):
    """Top-level names of the scripts nothing live uses: a use inside a dead definition does not count."""
    defs, owners = {}, {}
    for f, s in files.items():
        starts = [m.start() for m in TOP.finditer(s)] + [len(s)]
        spans = []
        for m in DEF.finditer(s):
            end = starts[bisect.bisect_right(starts, m.start())]
            name = m.group(1) or m.group(2)
            defs[name] = f
            spans.append((m.start(), end, name))
        owners[f] = spans
    uses = {n: set() for n in defs}  # who uses each name: None is the page itself or code outside any definition
    for f, s in files.items():
        spans, firsts = owners[f], [x[0] for x in owners[f]]
        for m in WORD.finditer(s):
            n = m.group(1)
            if n in uses:
                i = bisect.bisect_right(firsts, m.start()) - 1
                owner = spans[i][2] if i >= 0 and m.start() < spans[i][1] else None
                if owner != n:
                    uses[n].add(owner)
    for m in WORD.finditer(html):
        if m.group(1) in uses:
            uses[m.group(1)].add(None)
    dead = set()
    while True:
        new = {n for n, by in uses.items() if n not in dead and not (by - dead)}
        if not new:
            return sorted(dead)
        dead |= new


def without_messages(s):
    """A script without the messages' dictionary (i18n.js holds it and the functions that use it)."""
    m = re.search(r"const I18N = \{.*?\n\};", s, re.S)
    return s[:m.start()] + s[m.end():] if m else s


def dynamic_prefixes(code):
    """Names the code builds ("lane-" + x, `size-${x}`, t("act_" + x)): what starts with one of them is used."""
    out = set(re.findall(r"[\"'`](?:[^\"'`\n]*\s)?([A-Za-z][\w-]*[-_])[\"'`]", code))  # "card a-" + x too  # "lane-" + x, or a prefix handed on: actionKey: "ara_"
    out |= set(re.findall(r"`[^`]*?([A-Za-z][\w-]*[-_])\$\{", code))
    out |= set(re.findall(r"\bt\(\s*[\"'`]([A-Za-z]\w*)[\"'`]\s*\+", code))  # t("view" + Name)
    out |= set(re.findall(r"[\"'`]([a-z]+)[\"'`]\s*\+\s*\w+(?:\.\w+)*(?:\[0\]\.toUpperCase\(\))?", code))  # "v" + b.dataset.view
    return out


def dead_css(css, code):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    selectors = " ".join(re.findall(r"([^{}]+)\{", css))
    classes = set(re.findall(r"\.(-?[A-Za-z_][\w-]*)", selectors)) - {"5", "md"}
    words = set(re.findall(r"[\w-]+", code))
    pre = dynamic_prefixes(code)
    return sorted(c for c in classes if c not in words and not any(c.startswith(p) for p in pre))


def stray_braces(css):
    """Lines of the stylesheet where a "}" closes nothing."""
    text, depth, out = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group()), css, flags=re.S), 0, []
    for i, c in enumerate(text):
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth < 0:
                out.append(text.count("\n", 0, i) + 1)
                depth = 0
    return out


def dead_keys(keys, code):
    """A key is said when its name is a string somewhere (the page, or the server that sends it), or the code builds it:
    a prefix it starts with ("lbl_" + code), or a suffix put after a key that is said (code + "_me")."""
    pre = dynamic_prefixes(code)
    lit = set(re.findall(r"[\"'`]([A-Za-z_]\w*)[\"'`]", code))
    suf = set(re.findall(r"\+\s*[\"'`](_\w+)[\"'`]", code))
    built = lambda k: any(k.startswith(p) and len(p) < len(k) for p in pre)
    said = lambda k: k in lit or built(k)
    return sorted(k for k in keys if not said(k) and not any(k.endswith(x) and said(k[:-len(x)]) for x in suf))


def i18n_keys(i18n):
    ru = i18n[i18n.index("ru: {"):i18n.index("en: {")]
    return set(re.findall(r"(?<![\w$])([A-Za-z_]\w*): [\"`]", ru))


def icon_keys(util):
    block = util[util.index("const ICONS = {"):]
    block = block[:block.index("};")]
    keys = set(re.findall(r"(?:^|[,{]\s*)([a-z]\w*): `", block, re.M))
    return keys | set(re.findall(r"^ICONS\.(\w+) = ", util, re.M))


def dead_py(texts):
    count = {}
    for t in texts.values():
        for w in re.findall(r"\w+", t):
            count[w] = count.get(w, 0) + 1
    dead = []
    for f, s in texts.items():
        for n in ast.parse(s).body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.decorator_list and not n.name.startswith("__"):
                if count.get(n.name, 0) <= 1:
                    dead.append(f"{f}:{n.lineno} {n.name}")
    return dead


def py_texts():
    paths = glob.glob(os.path.join(ROOT, "mycenter", "**", "*.py"), recursive=True) + [os.path.join(ROOT, "server.py")]
    paths += glob.glob(os.path.join(ROOT, "bin", "*.py")) + glob.glob(os.path.join(ROOT, "hooks", "*.py"))
    return {os.path.relpath(p, ROOT): read(p) for p in paths}


class NoDeadCode(unittest.TestCase):
    def setUp(self):
        self.files = js_files()
        self.code = "\n".join(without_messages(s) for s in self.files.values()) + HTML

    def test_js_names(self):
        """REL-3: every top-level function and constant of the page's scripts is reached from the page."""
        self.assertEqual(dead_js(self.files, HTML), [])

    def test_css_classes(self):
        """REL-3: every class the stylesheets style is one the page sets."""
        css = "".join(read(f) for f in glob.glob(os.path.join(STATIC, "css", "*.css")))
        self.assertEqual(dead_css(css, self.code), [])

    def test_css_parses(self):
        """REL-3: no rule the browser drops: a stray "}" (a body left without its selector) makes it drop the next rule,
        which hides from the class check both the leftover and what it swallows."""
        for f in sorted(glob.glob(os.path.join(STATIC, "css", "*.css"))):
            self.assertEqual(stray_braces(read(f)), [], f)

    def test_message_keys(self):
        """REL-3: every message key is said somewhere, by the page or the server (the languages share one set of keys:
        check_page.js)."""
        jsons = glob.glob(os.path.join(ROOT, "mycenter", "**", "*.json"), recursive=True)  # the settings' reference names labels
        code = self.code + "\n".join(py_texts().values()) + "\n".join(read(f) for f in jsons)
        self.assertEqual(dead_keys(i18n_keys(read(os.path.join(STATIC, "js", "i18n.js"))), code), [])

    def test_icons(self):
        """REL-3: every icon is drawn somewhere."""
        util = read(os.path.join(STATIC, "js", "util.js"))
        code = self.code.replace(util[util.index("const ICONS = {"):util.index("};", util.index("const ICONS = {"))], "")
        self.assertEqual(dead_keys(icon_keys(util), code), [])

    def test_python(self):
        """REL-3: every top-level Python function and class without a decorator is called or named somewhere else."""
        self.assertEqual(dead_py(py_texts()), [])

    def test_the_check_finds_dead_code(self):
        """REL-3: each check finds what it is for, so an empty answer means something."""
        files = {"a.js": "function used() { return 1; }\nfunction gone() { return used(); }\nconst only = () => gone();\n"
                         "function live() { return [...spread()]; }\nfunction spread() { return []; }\n"}
        self.assertEqual(dead_js(files, "<script>live()</script>"), ["gone", "only", "used"])
        self.assertEqual(dead_css(".a { } .b-x { } .c { }", 'el("div", {class: "a"}); x = "b-" + y;'), ["c"])
        self.assertEqual(stray_braces(".a { color: red; }\n  border: 0; }\n/* } */ .b { }"), [2])
        self.assertEqual(dead_keys({"hello", "act_busy", "nope"}, 't("hello"); t("act_" + s)'), ["nope"])
        self.assertEqual(dead_py({"m.py": "def a():\n    return b()\n\n\ndef b():\n    return 1\n\n\ndef c():\n    pass\n", "n.py": "X = a()\n"}),
                         ["m.py:9 c"])


if __name__ == "__main__":
    unittest.main()
