"""What the board knows about its own settings (docs/rules.md CFG-5..CFG-7), for the configure skill.

reference.json lists every setting by path. This module resolves an entry to what the skill needs, from the one place
each part already lives: the default from DEFAULTS, the text from the Configuration table (docs/configuration.md) or from the
Settings label and hint (the en texts of static/js/i18n.js), and the Settings tab it is on. The skill asks for one
section at a time (mcconfig.py schema SECTION), or for the index of sections first."""
import json, os, re

from . import config

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
_cache = {}


def entries():
    """{path: entry} as reference.json has it: path like "jira[].url" ([] = each item of a list)."""
    if "entries" not in _cache:
        with open(os.path.join(HERE, "reference.json"), encoding="utf-8") as f:
            _cache["entries"] = json.load(f)["entries"]
    return _cache["entries"]


def en_texts():
    """{key: text} of the page's English texts (the en block of static/js/i18n.js)."""
    if "en" not in _cache:
        with open(os.path.join(ROOT, "static", "js", "i18n.js"), encoding="utf-8") as f:
            src = f.read()
        block = src[src.index("\n  en: {"):]
        block = block[:block.index("\n  },")]
        _cache["en"] = {k: json.loads('"' + v + '"') for k, v in re.findall(r'\b(\w+): "((?:[^"\\]|\\.)*)"', block)}
    return _cache["en"]


def readme_rows():
    """{key: text} of the Configuration table (docs/configuration.md)."""
    if "readme" not in _cache:
        with open(os.path.join(ROOT, "docs", "configuration.md"), encoding="utf-8") as f:
            _cache["readme"] = dict(re.findall(r"^\| `([a-z_]+)` \| (.*) \|$", f.read(), re.M))
    return _cache["readme"]


def section_of(path):
    return re.split(r"[.\[]", path, maxsplit=1)[0]


def default(path):
    """The default from DEFAULTS, where it has one (not inside lists)."""
    if "[]" in path:
        return None
    v = config.DEFAULTS
    for part in path.split("."):
        if not isinstance(v, dict) or part not in v:
            return None
        v = v[part]
    return v


def resolve(path):
    """One entry as the skill reads it: path, what it does, its Settings tab, its default, and what else is known."""
    e, en = entries()[path], en_texts()
    out = {"path": path}
    what = [readme_rows().get(path) if e.get("readme") else None, e.get("text"), en.get(e.get("label", "")), en.get(e.get("hint", ""))]
    out["what"] = " — ".join(x for x in what if x)
    tab = e.get("tab")
    out["settings"] = "JSON only" if tab == "json" else "Settings → " + en.get("tab_" + tab, tab)
    d = default(path)
    if d is not None:
        out["default"] = d
    for k in ("part_of", "legacy", "values", "required"):
        if e.get(k):
            out[k] = e[k]
    return out


def index():
    """The sections, one line each: the skill's first look before it asks for one section."""
    out = []
    for p, e in entries().items():
        if "." in p or "[]" in p or e.get("part_of") or e.get("legacy"):
            continue
        first = re.split(r"(?<=[.;])\s", resolve(p)["what"], maxsplit=1)[0]
        out.append(p + ": " + first[:140])
    return out


def section(name):
    """Every entry of a section, and the keys described with it (part_of)."""
    return [resolve(p) for p, e in entries().items() if section_of(p) == name or e.get("part_of") == name]


def constrained():
    """{path: entry} of the entries that limit their values or are required (#106: validate and the page read these)."""
    return {p: e for p, e in entries().items() if e.get("values") or e.get("required")}
