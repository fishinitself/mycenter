"""MCP-8 (#112): the board's settings as typed tools for Claude, one capability at a time, GitHub pull requests first.

A tool's JSON schema is the contract: the types, what null means, the values a registry allows (filled from the
registries when the list is asked for), and the board checks each call against it. The tools and the CLI (mcconfig.py)
run the same functions (configure.do_*); every write goes through confgate and its history, no secret goes in or out
(CFG-4). A write tool (WRITES) asks the user's permission outside the configure and onboard skills."""
import json, re

from mycenter.settings import config, confgate

GH_DEFAULTS = {"author_query": "is:pr is:open author:@me archived:false",
               "review_query": "is:pr is:open review-requested:@me archived:false",
               "reviewed_query": "is:pr is:open reviewed-by:@me -author:@me archived:false",
               "interval": 180}
WRITES = ("github_prs_apply", "bitbucket_prs_apply", "config_undo")
REF = r"^(keychain:[^\s]+|\$[A-Za-z_][A-Za-z0-9_]*)$"  # CFG-4: a secret goes in as a reference, never as its value
SAMPLE = 3


def _q(what):
    return {"type": ["string", "null"], "description": f"A GitHub search for {what}; null: back to the default "
                                                      f"(github_prs_read shows it); \"\": none."}


GH_FIELDS = {
    "on": {"type": "boolean", "description": "true: pull requests from GitHub on (it makes the prs section if there is none, "
                                             "so Bitbucket's come too when Bitbucket is connected); false: GitHub's off "
                                             "(prs.github false), Bitbucket's untouched. Setting a field below turns it on too."},
    "author_query": _q("my pull requests"),
    "review_query": _q("pull requests waiting for my review"),
    "reviewed_query": _q("pull requests I reviewed that are still open (they come back when they wait for me again)"),
    "interval": {"type": ["integer", "null"], "minimum": 60,
                 "description": "Seconds between GitHub reads (GitHub's GraphQL budget is shared with all gh use); null: the default."},
}


BB_FIELDS = {
    "on": {"type": "boolean", "description": "true: pull requests from Bitbucket on (it makes the prs section if there is none, so "
                                             "GitHub's come too when gh is set up); false: Bitbucket's off (prs.bitbucket false), "
                                             "the connection kept for branch links."},
    "url": {"type": "string", "description": "The Bitbucket Server/Data Center address, e.g. https://bitbucket.example.com"},
    "user": {"type": "string", "description": "The login, or an environment $VARIABLE that holds it."},
    "password_ref": {"type": "string", "pattern": REF,
                     "description": "Where the personal access token is: keychain:NAME (the user stores it with one command "
                                    "outside the chat) or $VARIABLE. Never the token itself."},
}


def tools():
    """The tools, with the values of their registries as of now."""
    from . import configure
    obj = lambda props, req=(): {"type": "object", "properties": props, "required": list(req), "additionalProperties": False}
    return [
        {"name": "github_prs_read", "inputSchema": obj({"since": {"type": "number", "description": "An apply's saved_at: then status.fresh says whether the PRs were read with that change yet."}}),
         "description": "GitHub pull requests on the board: whether they are on, the searches in use and their defaults, the gh login, "
                        "what the last read reported. Call it first when the user asks about GitHub PRs on the board."},
        {"name": "github_prs_preview", "inputSchema": obj(GH_FIELDS),
         "description": "What a change of GitHub PRs would do, nothing saved: the merge patch, the Radar rows that would leave "
                        "and come, and what each search finds now (count, first titles). Show it to the user before apply."},
        {"name": "github_prs_apply", "inputSchema": obj({**GH_FIELDS,
                                                          "base_version": {"type": "string", "description": "The version github_prs_read gave: refused if the config changed since."},
                                                          "why": {"type": "string", "description": "The reason in the user's words; the history shows it."}},
                                                         ["base_version", "why"]),
         "description": "Write a change of GitHub PRs: one change in the config's history (config_undo takes it back). Returns its "
                        "id and saved_at; then github_prs_read with since=saved_at shows the first read with it."},
        {"name": "github_prs_test", "inputSchema": obj({}),
         "description": "Check GitHub PRs now: gh's login, and what each search in use finds (count, first titles, or the error)."},
        {"name": "bitbucket_prs_read", "inputSchema": obj({"since": {"type": "number", "description": "An apply's saved_at: then status.fresh says whether the PRs were read with that change yet."}}),
         "description": "Bitbucket pull requests on the board: the connection (address, login, where the token is), whether PRs "
                        "from it are on, what the last read reported. Call it first when the user asks about Bitbucket on the board."},
        {"name": "bitbucket_prs_preview", "inputSchema": obj(BB_FIELDS),
         "description": "What a change of Bitbucket would do, nothing saved: the merge patch, the Radar rows that would leave and "
                        "come, and with a new address, login or token, a check of that connection with how many PRs it finds."},
        {"name": "bitbucket_prs_apply", "inputSchema": obj({**BB_FIELDS,
                                                             "base_version": {"type": "string", "description": "The version bitbucket_prs_read gave: refused if the config changed since."},
                                                             "why": {"type": "string", "description": "The reason in the user's words; the history shows it."}},
                                                            ["base_version", "why"]),
         "description": "Write a change of Bitbucket: one change in the config's history (config_undo takes it back). Returns its id "
                        "and saved_at; then bitbucket_prs_read with since=saved_at shows the first read with it."},
        {"name": "bitbucket_prs_test", "inputSchema": obj({}),
         "description": "Check Bitbucket now with the saved config: the server, the login, how many open PRs are mine and wait for my review."},
        {"name": "source_test", "inputSchema": obj({"kind": {"type": "string", "enum": configure.test_kinds()},
                                                     "url": {"type": "string", "description": "Which instance, when there are several."}}, ["kind"]),
         "description": "Check a source's connection with the saved config, as Settings' Check does."},
        {"name": "board_explain", "inputSchema": obj({"source": {"type": "string", "enum": sorted(configure.EXPLAINERS)},
                                                       "text": {"type": "string", "description": "A key, a URL, or a part of the title, sender or text."}}, ["source", "text"]),
         "description": "Why an item is where it is on the board: its facts, the rule that decided, and the settings that would move it."},
        {"name": "config_undo", "inputSchema": obj({"change_id": {"type": "string", "description": "The id an apply returned, or one from the history."}}, ["change_id"]),
         "description": "Take back one change of the config and only it; later changes stay. Refused when a later change touched the same setting."},
    ]


def _type_ok(v, t):
    ts = t if isinstance(t, list) else [t]
    return any({"string": isinstance(v, str), "number": isinstance(v, (int, float)) and not isinstance(v, bool),
                "integer": isinstance(v, int) and not isinstance(v, bool), "boolean": isinstance(v, bool),
                "null": v is None, "object": isinstance(v, dict)}[x] for x in ts)


def check(schema, args):
    """The problems of a call's arguments against the tool's schema: [text]."""
    if not isinstance(args, dict):
        return ["the arguments must be an object"]
    props, bad = schema.get("properties") or {}, []
    bad += [f"{k} is required" for k in schema.get("required") or [] if k not in args]
    for k, v in args.items():
        p = props.get(k)
        if p is None:
            bad.append(f"{k} is not an argument of this tool (it takes {', '.join(props) or 'none'})")
        elif not _type_ok(v, p["type"]):
            bad.append(f"{k} must be {p['type'] if isinstance(p['type'], str) else ' or '.join(p['type'])}")
        elif "enum" in p and v not in p["enum"]:
            bad.append(f"{k} must be one of {', '.join(p['enum'])}")
        elif "pattern" in p and isinstance(v, str) and not re.search(p["pattern"], v):
            bad.append(f"{k} must match {p['pattern']}" + (": a reference, not the secret itself" if p["pattern"] == REF else ""))
        elif "minimum" in p and isinstance(v, (int, float)) and v < p["minimum"]:
            bad.append(f"{k} must be at least {p['minimum']}")
    return bad


def _gh_now():
    prs = config.user_config().get("prs")
    gh = prs.get("github") if isinstance(prs, dict) else None
    return prs, gh


def _patch(a):
    """The merge patch of GitHub PR fields: on false turns GitHub's off; any other field (or on true) writes them on."""
    fields = {k: a[k] for k in ("author_query", "review_query", "reviewed_query", "interval") if k in a}
    if a.get("on") is False:
        if fields:
            raise confgate.Refused("on false takes no other field: GitHub PRs off keep no searches")
        return {"prs": {"github": False}}
    if "on" not in a and not fields:
        raise confgate.Refused("nothing to change: give on, or a field")
    prs, gh = _gh_now()
    if isinstance(prs, dict) and isinstance(gh, dict) and not fields and a.get("on"):
        return {}  # on already
    return {"prs": {"github": fields}}


def _found(queries):
    from mycenter.sources import objects
    out = {}
    for k, q in queries.items():
        if not q:
            out[k] = {"none": True}
            continue
        try:
            got = objects.github.query(q, 30)
            out[k] = {"count": len(got), "titles": [f"{o.get('key')} {o.get('title')}" for o in got[:SAMPLE]]}
        except Exception as e:
            out[k] = {"error": config.err_text(e)[:300]}
    return out


def _in_use(gh):
    gh = gh if isinstance(gh, dict) else {}
    return {k: gh.get(k, GH_DEFAULTS[k]) for k in ("author_query", "review_query", "reviewed_query")}


def read(a):
    from mycenter.services import connections
    from mycenter.sources import feed, prs as prsmod
    cfg = config.user_config()
    prs, gh = _gh_now()
    try:
        login = connections.github.login()
    except Exception as e:
        login = {"error": config.err_text(e)[:300]}
    st = feed.status(a.get("since")).get("prs") or {}
    section = "absent" if "prs" not in cfg else "off" if prs in (None, False) else "on"
    return {"version": confgate.version(cfg), "on": bool(prsmod.enabled() and gh is not False and connections.github.cli(config.source("github") or {})),
            "prs_section": section, "github": gh,
            "in_use": {**_in_use(gh), "interval": gh.get("interval", GH_DEFAULTS["interval"]) if isinstance(gh, dict) else GH_DEFAULTS["interval"]},
            "defaults": GH_DEFAULTS, "login": login,
            "status": {k: st.get(k) for k in ("enabled", "errors", "polled", "fresh") if k in st}}


def preview_(a):
    from . import preview
    patch = _patch(a)
    _, gh = _gh_now()
    new = (patch.get("prs") or {}).get("github") if patch else {}
    out = {"patch": patch, "board": preview.board_diff(patch) if patch else {"note": "nothing changes"}}
    if new is not False:  # what the searches in use after the change find now
        after = {**(gh if isinstance(gh, dict) else {}), **{k: v for k, v in (new or {}).items() if v is not None}}
        for k, v in (new or {}).items():
            if v is None:
                after.pop(k, None)  # null: back to the default
        out["found"] = _found(_in_use(after))
    return out


def apply(a):
    from . import configure
    patch = _patch({k: v for k, v in a.items() if k not in ("base_version", "why")})
    if not patch:
        return {"note": "nothing changes: GitHub PRs are on already", "version": confgate.version()}
    r = configure.do_patch(patch, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "saved_at": r["saved_at"], "patch": patch,
            "next": "github_prs_read with since=saved_at: status.fresh true once the PRs were read with this change"}


def test(a):
    from mycenter.services import connections
    _, gh = _gh_now()
    r = connections.github.test(config.source("github") or {})
    return {"login": r, "found": _found(_in_use(gh)) if r.get("ok") else {}}


# ---------------------------------------------------------------- Bitbucket

def _bb_conn_patch(a):
    m = {"url": "url", "user": "user", "password_ref": "password"}
    return {m[k]: a[k].rstrip("/") if k == "url" else a[k] for k in m if k in a}


def _bb_patch(a):
    """The merge patch of Bitbucket fields: the connection's, and on (prs.bitbucket false or not)."""
    conn, p = _bb_conn_patch(a), {}
    if conn:
        p["bitbucket"] = conn
    prs = config.user_config().get("prs")
    if a.get("on") is False:
        p["prs"] = {"bitbucket": False}
    elif a.get("on") is True and not (isinstance(prs, dict) and prs.get("bitbucket") is not False):
        p["prs"] = {"bitbucket": None}  # null: on (and the prs section made when there was none)
    if not a:
        raise confgate.Refused("nothing to change: give on, or a field")
    return p


def _bb_found(conf):
    """The connection's check and how many open PRs are mine and wait for my review: a login that fails says so."""
    from mycenter.services import connections
    r = connections.bitbucket.test(conf)
    if not r.get("ok"):
        return {"connection": r}
    out = {"connection": r}
    try:
        for role, k in (("AUTHOR", "mine"), ("REVIEWER", "reviews")):
            out[k] = connections.bitbucket.open_prs(conf, role)
    except Exception as e:
        out["login"] = {"ok": False, "detail": config.err_text(e)[:300]}
    return out


def bb_read(a):
    from mycenter.sources import feed, prs as prsmod
    cfg = config.user_config()
    bb, prs = cfg.get("bitbucket") if isinstance(cfg.get("bitbucket"), dict) else None, cfg.get("prs")
    st = feed.status(a.get("since")).get("prs") or {}
    pw = (bb or {}).get("password")
    return {"version": confgate.version(cfg),
            "connection": {"url": (bb or {}).get("url"), "user": (bb or {}).get("user"),
                           "password_ref": pw if isinstance(pw, str) and re.search(REF, pw) else ("a value kept in config.json: offer to move it to keychain:NAME" if pw else None)} if bb else None,
            "on": bool(bb and bb.get("url") and prsmod.enabled() and not (isinstance(prs, dict) and prs.get("bitbucket") is False)),
            "prs_section": "absent" if "prs" not in cfg else "off" if prs in (None, False) else "on",
            "status": {k: st.get(k) for k in ("enabled", "errors", "polled", "fresh") if k in st}}


def bb_preview(a):
    from . import preview
    patch = _bb_patch(a)
    out = {"patch": patch, "board": preview.board_diff(patch) if patch else {"note": "nothing changes"}}
    if "bitbucket" in patch:  # the new connection, checked before it is written
        conf = {**(config.user_config().get("bitbucket") or {}), **patch["bitbucket"]}
        out["check"] = _bb_found(conf)  # a reference is read where the request is made (config.auth_header)
    return out


def bb_apply(a):
    from . import configure
    patch = _bb_patch({k: v for k, v in a.items() if k not in ("base_version", "why")})
    if not patch:
        return {"note": "nothing changes: Bitbucket PRs are on already", "version": confgate.version()}
    r = configure.do_patch(patch, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "saved_at": r["saved_at"], "patch": patch,
            "next": "bitbucket_prs_read with since=saved_at: status.fresh true once the PRs were read with this change"}


def bb_test(a):
    from mycenter.services import connections
    conf = connections.bitbucket.conf()
    return _bb_found(conf) if conf else {"connection": {"ok": False, "detail": "no Bitbucket in the config: bitbucket_prs_apply with url, user and password_ref"}}


def call(name, args):
    """A tool call: its answer (a dict), or {error} for arguments the schema refuses, a refusal or a conflict."""
    from . import configure
    t = next((x for x in tools() if x["name"] == name), None)
    if not t:
        return {"error": f"unknown tool {name!r}"}
    bad = check(t["inputSchema"], args)
    if bad:
        return {"error": "; ".join(bad)}
    try:
        if name == "github_prs_read":
            return read(args)
        if name == "github_prs_preview":
            return preview_(args)
        if name == "github_prs_apply":
            return apply(args)
        if name == "github_prs_test":
            return test(args)
        if name.startswith("bitbucket_prs_"):
            return {"read": bb_read, "preview": bb_preview, "apply": bb_apply, "test": bb_test}[name[len("bitbucket_prs_"):]](args)
        if name == "source_test":
            return configure.do_test(args["kind"], args.get("url"))
        if name == "board_explain":
            return configure.do_explain(args["source"], args["text"])
        if name == "config_undo":
            return configure.do_undo(args["change_id"])
    except (confgate.Refused, confgate.Conflict, config.Unreadable) as e:
        return {"error": str(e)}
    return {"error": f"unknown tool {name!r}"}


def text(name, args):
    """The answer as the tool gives it to the session: JSON, secrets hidden."""
    return json.dumps(confgate.scrub(call(name, args)), ensure_ascii=False, indent=1)
