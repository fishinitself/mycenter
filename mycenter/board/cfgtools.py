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
WRITES = ("github_prs_apply", "bitbucket_prs_apply", "list_apply", "task_group_apply", "config_undo")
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


S, N = {"type": ["string", "null"]}, {"type": "null"}
MATCH = {  # a list's queries per source (lists.SOURCES: a test holds each source here)
    "jira": {**S, "description": "A JQL"}, "jira_instance": {**S, "description": "Which Jira (its name in Sources), when there are several"},
    "jira_instances": {"type": ["array", "null"], "items": {"type": "string"}, "description": "Several Jira instances; [] all"},
    "github": {**S, "description": "A GitHub search, e.g. OutOfMemoryError org:my-org in:title,body"},
    "github_project": {**S, "description": "A GitHub project: owner/number or its URL"},
    "github_project_view": {"type": ["integer", "string", "null"], "description": "The number of the project's view (…/views/3)"},
    "github_project_query": {**S, "description": "The project's filter, as in its filter bar"},
    "slack": {**S, "description": "A Slack search, e.g. OutOfMemoryError in:#incidents"},
    "linear": {**S, "description": "Words to search Linear issues for"}, "linear_view": {**S, "description": "A Linear saved view's id (list_choices linear)"},
    "linear_filter": {"type": ["object", "null"], "description": "A Linear IssueFilter as JSON"},
    "linear_workspace": {**S, "description": "Which Linear workspace the view or filter belongs to"}}
NEWS = ("new", "comments", "status")


def _list_schema():
    from mycenter.rules import attention
    rule = {"type": "object", "properties": {
        "to": {"type": "string", "description": "\"waits\" (the Radar), \"hide\", or a pill's name (for information)"},
        "verdict": {"type": ["string", "array"], "description": "The source's own judgment: Jira waits | fyi; GitHub waits | assigned | mine | involved"},
        "news": {"type": ["string", "array"], "description": "The kind of news: " + " | ".join(NEWS)},
        **{k: {"type": ["string", "array"], "description": "A pattern (regex) on the item's " + k} for k in attention.CONDS},
        "older_than": {"type": "number"}, "newer_than": {"type": "number"}, "note": {"type": "string"}},
        "required": ["to"], "additionalProperties": False}
    return {"type": "object", "additionalProperties": False, "description": "A merge patch on the list: a field null removes it; an "
            "object merges; any other value replaces it (rules and lists whole).", "properties": {
        "title": {"type": "string", "description": "A new title (renames the list)"},
        "about": {**S, "description": "What to watch, in the user's words"},
        "match": {"type": "object", "properties": MATCH, "additionalProperties": False},
        "news": {"type": ["object", "null"], "properties": {k: {"type": "boolean"} for k in NEWS}, "additionalProperties": False,
                 "description": "What counts as news: new items, new comments, status changes"},
        "rules": {"type": ["array", "null"], "items": rule, "description": "Where each item goes: the first that matches decides; none: news is for information"},
        "waits": {"type": ["boolean", "null"], "description": "What waits for me (each source's own rule: Jira and GitHub) goes to the Radar"},
        "ask_patterns": {"type": ["array", "null"], "items": {"type": "string"}, "description": "What counts as a question (regex); [] off"},
        "interval": {"type": ["integer", "null"], "minimum": 60, "description": "Seconds between reads"},
        "limit": {"type": ["integer", "null"], "minimum": 1, "description": "How many items a query reads"}}}


def _group_schema():
    from mycenter.sources import tasks
    d = config.get()  # the models and efforts the board offers (config models, efforts)
    st = lambda what: {**S, "description": what}
    return {"type": "object", "additionalProperties": False, "description": "A merge patch on the group: a field null removes it.", "properties": {
        "title": {"type": ["string", "object"], "description": "A new name: a text, or {language: text}; {sprint} in it is the sprint's name"},
        "source": {"type": "string", "enum": sorted(tasks.SHOWS), "description": "Which tracker the group reads"},
        "show": {"type": "string", "enum": sorted({x for v in tasks.SHOWS.values() for x in v}),
                 "description": "; ".join(f"{k}: {', '.join(v)}" for k, v in tasks.SHOWS.items()) + ". mine: my open issues; sprint: a Jira board's "
                                "active sprint, a Linear team's cycle, a GitHub project's iteration; project: a GitHub project's items; custom: its own query"},
        "instance": st("Jira: which instance (its host, as in Sources); Linear: the workspace"),
        "board": {"type": ["integer", "null"], "description": "Jira: the board whose active sprint sprint shows (list_choices jira offers them)"},
        "team": st("Linear: the team key whose cycle sprint shows"), "project": st("GitHub: owner/number or the project's URL"),
        "view": {"type": ["integer", "null"], "description": "GitHub: the project view's number (…/views/3)"},
        "scope": st("GitHub: where to look, e.g. org:my-org"), "query": st("Its own query: JQL, a GitHub search, or a project filter"),
        "limit": {"type": ["integer", "null"], "minimum": 1}, "exclude_previous": {"type": ["boolean", "null"], "description": "Leave out what a group above shows"},
        "model": {"type": ["string", "null"], "enum": d["models"] + [None], "description": "The model of sessions started from it"},
        "effort": {"type": ["string", "null"], "enum": d["efforts"] + [None], "description": "The effort of sessions started from it"}}}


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
        {"name": "lists_read", "inputSchema": obj({"title": {"type": "string", "description": "One list in full; without it, every list in short."}}),
         "description": "The lists (what the user watches beyond what involves them): each with its queries, rules, what it found at "
                        "its last read and since when it finds nothing; one in full with its title."},
        {"name": "list_choices", "inputSchema": obj({"source": {"type": "string", "enum": sorted(choices_sources())}}),
         "description": "What the user already made in the sources (Jira filters and boards, GitHub repositories, projects and views, "
                        "Slack channels, Linear views, projects and teams), each with the match it gives a list. Offer these before writing a query."},
        {"name": "list_preview", "inputSchema": obj({"title": {"type": "string", "description": "The list's title (a new one for a new list)."},
                                                      "list": _list_schema()}, ["title"]),
         "description": "What a list would be, nothing saved: what each of its queries finds now (count, first titles, or the error), where "
                        "its items would go under its rules, and the Radar rows that would leave and come. With the title alone, the saved list checked now."},
        {"name": "list_apply", "inputSchema": obj({"title": {"type": "string", "description": "The list's title; a title not there makes a new list."},
                                                    "list": _list_schema(),
                                                    "remove": {"type": "boolean", "description": "true: remove the list (nothing else with it)"},
                                                    "base_version": {"type": "string", "description": "The version lists_read gave."},
                                                    "why": {"type": "string", "description": "The reason in the user's words."}},
                                                   ["title", "base_version", "why"]),
         "description": "Write one list: the merge patch on it (a new list with a title not there), or its removal; the other lists "
                        "stay as they are. One change in the history (config_undo takes it back)."},
        {"name": "tasks_read", "inputSchema": obj({"title": {"type": "string", "description": "One group in full; without it, every group in short."}}),
         "description": "The groups of the Tasks window (the user's issues, sprints, projects to start sessions from), in their order, "
                        "and the trackers a group can read."},
        {"name": "task_group_preview", "inputSchema": obj({"title": {"type": "string", "description": "The group's title (in any language it has; a new one for a new group)."},
                                                            "group": _group_schema()}, ["title"]),
         "description": "What a group would show, nothing saved: the count and first tasks, its link, and the problems of the draft. With the title alone, the saved group checked now."},
        {"name": "task_group_apply", "inputSchema": obj({"title": {"type": "string", "description": "The group's title; a title not there makes a new group."},
                                                          "group": _group_schema(),
                                                          "position": {"type": "integer", "minimum": 0, "description": "Its place among the groups, 0 first (exclude_previous looks above it)"},
                                                          "remove": {"type": "boolean", "description": "true: remove the group"},
                                                          "base_version": {"type": "string", "description": "The version tasks_read gave."},
                                                          "why": {"type": "string", "description": "The reason in the user's words."}},
                                                         ["title", "base_version", "why"]),
         "description": "Write one group of the Tasks window: the merge patch on it (a new group with a title not there), its place, or "
                        "its removal; the other groups stay. Refused when the group would have a problem. One change in the history."},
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
                "null": v is None, "object": isinstance(v, dict), "array": isinstance(v, list)}[x] for x in ts)


def check(schema, args, at=""):
    """The problems of a call's arguments against the tool's schema: [text]; objects and arrays inside are checked too."""
    if not isinstance(args, dict):
        return [f"{at or 'the arguments'} must be an object"]
    props, bad = schema.get("properties") or {}, []
    bad += [f"{at}{k} is required" for k in schema.get("required") or [] if k not in args]
    for k0, v in args.items():
        p, k = props.get(k0), at + k0
        if p is None:
            if schema.get("additionalProperties", True) is False:
                bad.append(f"{k} is not an argument here (it takes {', '.join(props) or 'none'})")
        elif "type" in p and not _type_ok(v, p["type"]):
            bad.append(f"{k} must be {p['type'] if isinstance(p['type'], str) else ' or '.join(p['type'])}")
        elif "enum" in p and v not in p["enum"]:
            bad.append(f"{k} must be one of {', '.join(str(x) for x in p['enum'] if x is not None)}")
        elif "pattern" in p and isinstance(v, str) and not re.search(p["pattern"], v):
            bad.append(f"{k} must match {p['pattern']}" + (": a reference, not the secret itself" if p["pattern"] == REF else ""))
        elif "minimum" in p and isinstance(v, (int, float)) and v < p["minimum"]:
            bad.append(f"{k} must be at least {p['minimum']}")
        elif isinstance(v, dict) and "properties" in p:
            bad += check(p, v, k + ".")
        elif isinstance(v, list) and isinstance(p.get("items"), dict):
            for i, x in enumerate(v):
                it = p["items"]
                if it.get("type") == "object":
                    bad += check(it, x, f"{k}[{i}].")
                elif "type" in it and not _type_ok(x, it["type"]):
                    bad.append(f"{k}[{i}] must be {it['type']}")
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


# ---------------------------------------------------------------- lists

def choices_sources():
    from mycenter.sources import choices
    return list(choices.SOURCES)


def _lists():
    ls = config.user_config().get("lists")
    return ls if isinstance(ls, list) else []


def _find(title):
    t = (title or "").strip()
    return next((i for i, x in enumerate(_lists()) if isinstance(x, dict) and (x.get("title") or "").strip() == t), None)


def _drafted(a):
    """(the lists after the call, the list after it or None, its index or None, new)."""
    ls, i = [dict(x) if isinstance(x, dict) else x for x in _lists()], _find(a["title"])
    if a.get("remove"):
        if a.get("list"):
            raise confgate.Refused("remove takes no list patch")
        if i is None:
            raise confgate.Refused(f"no list titled {a['title']!r} (lists_read names them)")
        return ls[:i] + ls[i + 1:], None, i, False
    patch = a.get("list") or {}
    if i is None:
        if not (patch.get("match") or {}):
            raise confgate.Refused("a new list needs a match (list_choices offers what the user made in the sources)")
        new = confgate.merge({"title": a["title"].strip()}, patch)
        return ls + [new], new, len(ls), True
    if ls[i].get("preset") and "match" in patch:
        raise confgate.Refused(f"{a['title']!r} is a built-in list: its queries are kept by the board; change its rules or news")
    got = confgate.merge(ls[i], patch)
    if (got.get("title") or "").strip() != a["title"].strip() and _find(got.get("title")) is not None:
        raise confgate.Refused(f"another list is titled {got.get('title')!r}")
    ls[i] = got
    return ls, got, i, False


def lists_read(a):
    from mycenter.sources import lists
    slots, cfg = lists._load(), config.user_config()
    found = {t: v for t, v in lists._found.items()}

    def short(x):
        t = (x.get("title") or "").strip()
        s, f = slots.get(t) or {}, found.get(t) or {}
        return {"title": t, "preset": x.get("preset"), "match": x.get("match"), "rules": len(x.get("rules") or []), "waits": x.get("waits"),
                "last_read": {"items": len(f.get("items") or []), "at": f.get("ts")} if f else None,
                "found_nothing_since": s.get("found_at") or s.get("first") if s and not f.get("items") else None}
    ls = [x for x in _lists() if isinstance(x, dict)]
    if a.get("title"):
        i = _find(a["title"])
        if i is None:
            return {"error": f"no list titled {a['title']!r}", "titles": [x.get("title") for x in ls]}
        return {"version": confgate.version(cfg), "list": confgate.redact(ls[i]), "now": short(ls[i])}
    return {"version": confgate.version(cfg), "lists": [short(x) for x in ls]}


def list_preview(a):
    from mycenter.sources import lists
    from . import preview
    change = bool(a.get("list") or a.get("remove"))
    if change:
        ls, lst, _, new = _drafted(a)
    else:  # the saved list, checked now
        i = _find(a["title"])
        if i is None:
            return {"error": f"no list titled {a['title']!r}: give list with its match to see a new one"}
        ls, lst, new = _lists(), _lists()[i], False
    out = {}
    if lst is not None:
        try:
            out["found"] = lists.preview(lst) or {"error": "the list has no query"}
        except Exception as e:
            out["found"] = {"error": config.err_text(e)[:300]}
        if lst.get("rules") is not None and not new:
            r = lists.placement(lst, lst.get("rules"), draft=True)
            out["placement"] = {"state": r.get("state"), "moves": [x for x in r.get("items") or [] if x.get("from") != x.get("to")][:20]}
    if change:
        out["board"] = preview.board_diff({"lists": ls})
    return out


def list_apply(a):
    from . import configure
    ls, lst, _, new = _drafted(a)
    r = configure.do_patch({"lists": ls}, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "saved_at": r["saved_at"], "made" if new else "removed" if lst is None else "changed": a["title"],
            "next": "list_preview with the title: what it finds now"}


# ---------------------------------------------------------------- Tasks groups

def _groups():
    g = config.user_config().get("picker")
    return g if isinstance(g, list) else []


def _titled(g, title):
    t, x = (title or "").strip(), (g or {}).get("title")
    return bool(t) and (t in [str(v).strip() for v in x.values()] if isinstance(x, dict) else str(x or "").strip() == t)


def _gfind(title):
    return next((i for i, g in enumerate(_groups()) if isinstance(g, dict) and _titled(g, title)), None)


def _gdrafted(a):
    """(the groups after the call, the group after it or None, new)."""
    gs, i = [dict(g) if isinstance(g, dict) else g for g in _groups()], _gfind(a["title"])
    if a.get("remove"):
        if a.get("group") or "position" in a:
            raise confgate.Refused("remove takes nothing else")
        if i is None:
            raise confgate.Refused(f"no group titled {a['title']!r} (tasks_read names them)")
        return gs[:i] + gs[i + 1:], None, False
    patch, new = a.get("group") or {}, i is None
    if new:
        if not patch.get("source") or not patch.get("show"):
            raise confgate.Refused("a new group needs its source and show")
        g = confgate.merge({"title": a["title"].strip()}, patch)
        gs.append(g)
        i = len(gs) - 1
    else:
        g = gs[i] = confgate.merge(gs[i], patch)
        if "title" in patch and any(_titled(x, t) for j, x in enumerate(gs) if j != i
                                    for t in ((patch["title"].values() if isinstance(patch["title"], dict) else [patch["title"]]))):
            raise confgate.Refused("another group has that title")
    if "position" in a:
        gs.insert(min(a["position"], len(gs) - 1), gs.pop(i))
    return gs, g, new


def _gproblems(gs):
    _, problems = confgate.drafted({"picker": gs})
    return [p for p in problems if p["path"].startswith("picker")]


def tasks_read(a):
    from mycenter.sources import tasks
    gs = [g for g in _groups() if isinstance(g, dict)]
    ver = confgate.version()
    if a.get("title"):
        i = _gfind(a["title"])
        if i is None:
            return {"error": f"no group titled {a['title']!r}", "titles": [tasks.label(g) for g in gs]}
        return {"version": ver, "position": i, "group": gs[i], "as_read": tasks.normalize(gs[i])}
    return {"version": ver, "groups": [{"position": i, "title": g.get("title"), "source": tasks.normalize(g)["source"], "show": tasks.normalize(g).get("show")}
                                       for i, g in enumerate(gs)], "trackers": tasks.available()}


def group_preview(a):
    from mycenter.sources import tasks
    if a.get("group"):
        gs, g, _ = _gdrafted(a)
        out = {"problems": _gproblems(gs)}
    else:
        i = _gfind(a["title"])
        if i is None:
            return {"error": f"no group titled {a['title']!r}: give group with its source and show to see a new one"}
        g, out = _groups()[i], {}
    if out.get("problems"):
        return out
    try:
        out["shows"] = tasks.preview(tasks.normalize(g))
    except Exception as e:
        out["shows"] = {"error": config.err_text(e)[:300]}
    return out


def group_apply(a):
    from . import configure
    gs, g, new = _gdrafted(a)
    bad = _gproblems(gs) if g is not None else []
    if bad:
        return {"error": "the group would have problems: " + "; ".join(f"{p['path']}: {p['problem']}" for p in bad)}
    r = configure.do_patch({"picker": gs}, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "made" if new else "removed" if g is None else "changed": a["title"],
            "next": "task_group_preview with the title: what it shows now"}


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
        if name == "lists_read":
            return lists_read(args)
        if name == "list_choices":
            from mycenter.sources import choices
            return choices.choices(args.get("source"))
        if name == "list_preview":
            return list_preview(args)
        if name == "list_apply":
            return list_apply(args)
        if name == "tasks_read":
            return tasks_read(args)
        if name == "task_group_preview":
            return group_preview(args)
        if name == "task_group_apply":
            return group_apply(args)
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
