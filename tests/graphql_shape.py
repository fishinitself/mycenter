"""DEMO-12 for a GraphQL source (Linear): a query of the board read against the source's published schema, and an
answer checked against what the query asks of it there. No GraphQL library: the schema's types are read as
"Type.field" -> its type ("[Issue!]!", "String"), and a query's selections are walked with them."""
import re

SCALARS = {"String": {"str"}, "ID": {"str"}, "DateTime": {"str"}, "DateTimeOrDuration": {"str"}, "TimelessDate": {"str"},
           "JSON": {"dict", "list", "str"}, "JSONObject": {"dict"}, "Boolean": {"bool"}, "Int": {"int"}, "Float": {"int", "float"}}


def _strip(sdl):
    """The schema without its descriptions and comments."""
    sdl = re.sub(r'"""[\s\S]*?"""', "", sdl)
    sdl = re.sub(r'"(?:[^"\\\n]|\\.)*"', "", sdl)
    return re.sub(r"#[^\n]*", "", sdl)


def fields(sdl):
    """{"Type.field": "type ref"} of every object, interface and input type; {"Union": [members]} for unions under
    the key "|Union"; enum names under "!Enum"."""
    sdl = _strip(sdl)
    out = {}
    for m in re.finditer(r"\b(type|interface|input)\s+(\w+)[^{]*\{", sdl):
        i, depth, j = m.end(), 1, m.end()
        while depth and j < len(sdl):
            depth += {"{": 1, "}": -1}.get(sdl[j], 0)
            j += 1
        body = sdl[i:j - 1]
        body = _flat_args(body)
        for f in re.finditer(r"(\w+)\s*(?:\([^)]*\))?\s*:\s*([\w\[\]!]+)", body):
            out[f"{m[2]}.{f[1]}"] = f[2]
    for m in re.finditer(r"\bunion\s+(\w+)\s*=\s*([\w\s|]+)", sdl):
        out["|" + m[1]] = [x.strip() for x in m[2].split("|") if x.strip()]
    for m in re.finditer(r"\benum\s+(\w+)\s*\{", sdl):
        out["!" + m[1]] = True
    return out


def _flat_args(body):
    """Arguments may hold parentheses of their own (default values): make each field's (...) one flat run."""
    out, depth = [], 0
    for ch in body:
        if ch == "(":
            depth += 1
            out.append("(" if depth == 1 else " ")
        elif ch == ")":
            depth -= 1
            out.append(")" if depth == 0 else " ")
        else:
            out.append(ch if depth == 0 or ch not in "{}:" else " ")
    return "".join(out)


def base(ref):
    return re.sub(r"[\[\]!]", "", ref)


def _tokens(q):
    q = re.sub(r"#[^\n]*", "", q)
    return re.findall(r"\.\.\.|[{}():,]|\$?\w+|\"(?:[^\"\\]|\\.)*\"|\[|\]|!", q)


def selections(query):
    """The query's selection tree: [(alias or name, field, [children], on-type or None)]; arguments are skipped."""
    toks = _tokens(query)
    i = 0
    while toks[i] != "{":  # "query($a: T!)": the operation's head
        i += 1

    def block(i):
        out = []
        i += 1  # "{"
        while toks[i] != "}":
            if toks[i] == "...":
                on = toks[i + 2]  # ... on Type { ... }
                kids, i = block(i + 3)
                out.append((None, None, kids, on))
                continue
            name, field = toks[i], toks[i]
            i += 1
            if i < len(toks) and toks[i] == ":":
                field = toks[i + 1]
                i += 2
            if toks[i] == "(":
                depth = 0
                while True:
                    depth += {"(": 1, ")": -1}.get(toks[i], 0)
                    i += 1
                    if depth == 0:
                        break
            kids = []
            if toks[i] == "{":
                kids, i = block(i)
            out.append((name, field, kids, None))
        return out, i + 1
    return block(i)[0]


def check_query(query, schema, root="Query"):
    """The fields the query asks that the schema has not: ["Type.field", ...]."""
    bad = []

    def walk(sel, typ):
        for name, field, kids, on in sel:
            if on:
                walk(kids, on)
                continue
            ref = schema.get(f"{typ}.{field}")
            if ref is None:
                bad.append(f"{typ}.{field}")
                continue
            if kids:
                walk(kids, base(ref))
    walk(selections(query), root)
    return bad


def check_answer(data, query, schema, root="Query"):
    """Where an answer (its "data") differs from what the schema says the query gives: ["path: why", ...]. A field the
    query did not ask, a value of the wrong type, a null where the schema says it cannot be."""
    bad = []

    def kinds(ref):
        b = base(ref)
        return SCALARS.get(b) or ({"str"} if schema.get("!" + b) else {"dict"})

    def value(v, ref, kids, path):
        if v is None:
            if ref.endswith("!"):
                bad.append(f"{path}: null where the schema says {ref}")
            return
        inner = ref.rstrip("!")
        if inner.startswith("["):
            if not isinstance(v, list):
                bad.append(f"{path}: not a list ({ref})")
                return
            for k, x in enumerate(v):
                value(x, inner[1:-1], kids, f"{path}[{k}]")
            return
        t = type(v).__name__
        if t not in kinds(ref):
            bad.append(f"{path}: {t}, the schema says {ref}")
            return
        if kids:
            obj(v, kids, base(ref), path)

    def obj(d, sel, typ, path):
        asked = {}
        for name, field, kids, on in sel:
            if on:
                for n2, f2, k2, _ in kids:
                    asked[n2] = (f2, k2, on)
            else:
                asked[name] = (field, kids, typ)
        for k, v in d.items():
            if k == "__typename":
                continue
            if k not in asked:
                bad.append(f"{path}.{k}: not asked")
                continue
            field, kids, owner = asked[k]
            ref = schema.get(f"{owner}.{field}")
            if ref is None:
                bad.append(f"{path}.{k}: not in the schema")
                continue
            value(v, ref, kids, f"{path}.{k}")
    obj(data, selections(query), root, "data")
    return bad
