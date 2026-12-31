"""Lists: what to keep an eye on, beyond what involves me. A list is a query in each source, and what counts as news
about the items it finds: a new item, a new comment, a status change. Its news shows in "Radar", one pill per
list; ✕ on an item hides it until its next news. (What to start working on is the Tasks window: tasks.py.)

Config "lists": [{"title": "OOM on Java 17",
                  "match": {"jira": "<JQL>", "jira_instance": name or host, or "jira_instances": [...] (none: every switched-on one),
                            "github": "<GitHub search>", "github_project": "<owner/number>", "github_project_view": <its view's number>,
                            "github_project_query": "<a project filter: assignee:@me status:Todo ...>",
                            "slack": "<Slack search, in every connected workspace>",
                            "linear": "<Linear text search>", "linear_view": "<a saved view's id>",
                            "linear_filter": {<Linear's IssueFilter>}, "linear_workspace": "<a workspace's name>",
                            "gitlab": "<GitLab's API filters: project=group/name or group=..., type=merge_requests, labels=..., state=opened, search=...>",
                            "gitlab_instance": "<a GitLab's host, when there are several>",
                            "bitbucket": "<Bitbucket's REST filters: role=AUTHOR, or project=KEY&repo=slug; state=...>"},
                  "news": {"new": true, "comments": true, "status": true},   # each on unless false
                  "waits": false,   # also: what waits for me, by each source's own rule (Jira as Jira news, GitHub as GitHub issues;
                                    # a pull request the board reads as the Radar's pull requests, SRC-14)
                  "rules": [{"verdict": "waits", "to": "waits"}, {"verdict": "fyi", "to": "for information"}, ...]}]
Rules (optional) decide where each item goes, the first that matches: conditions as in attention rules (where, who, key,
text, state, older_than, newer_than) plus "verdict" (the source's own judgment: Jira waits | fyi, GitHub waits |
assigned | mine | involved) and "news" (new | comments | status); "to": "waits" (the Radar), "hide", or another
name (for information: off the Radar). Without rules: news is for information, and with "waits" what waits for me goes
to the Radar.
                  "limit": 30, "days": 7}
"days": on a list's first poll, what was created in the last days counts as new (the rest is the starting point).

A feed in the common item format (see issues.py); groups are "l0", "l1", ... with the lists' titles as labels.
What the lists found last time is kept in <data>/lists.json, so a restart brings no false news.
The sources a list can read are one registry (REGISTRY, SRC-13): the tools' schema, the query writer and Settings → Lists
take them from it; tests/test_source_matrix.py holds every source kind of the config to it.
"""
import json, os, re, threading, time

from ..rules import attention, patterns
from . import events, feed, types
from ..settings import i18n
from ..settings import config as cfgmod
from ..settings import confgate
from ..services import connections
from . import objects

KINDS = ("new", "comments", "status")
STATE_PATH = os.path.join(cfgmod.DATA, "lists.json")
_lock = threading.Lock()
_state: dict = {"items": [], "groups": [], "labels": {}, "named": {}, "ts": 0, "errors": []}


def _lang(cfg):
    return cfg.get("language") if cfg.get("language") in ("ru", "en", "id", "el") else "en"


def jira_preset(q):
    """The list that Jira news (the old "questions" section) is now: what involves me in Jira, by its own switches,
    days and instances; Jira news's rule (questions._evaluate) gives each issue its verdict."""
    srcs = q.get("sources") or {}
    parts = (["comment ~ currentUser()"] if srcs.get("mentions", True) else []) + \
            (["assignee = currentUser()"] if srcs.get("assigned", True) or srcs.get("assignments", True) else []) + \
            (["reporter = currentUser()"] if srcs.get("reported", True) else [])
    if not parts:
        return None
    return {"title": "Jira", "preset": "jira",
            "match": {"jira": f"({' OR '.join(parts)}) AND updated >= -{int(q.get('days', 14))}d ORDER BY updated DESC",
                      "jira_instances": list(q.get("instances") or [])},
            "limit": int(q.get("limit", 100)), "interval": int(q.get("interval", 120)),
            "news": {"new": False, "comments": True, "status": True},  # marks new comments and changes as new, as Jira news did
            "rules": [{"verdict": "waits", "to": "waits"}, {"verdict": "fyi", "to": "fyi"},
                      {"to": "hide"}],  # news on what is not for me (I spoke last, someone else was addressed) is not shown
            "jira_rules": {k: q[k] for k in ("sources", "ask_patterns", "bot_patterns", "skip_done") if k in q}}


def github_preset(c):
    """The list that GitHub issues (the old "issues" section) is now: its search, GitHub issues's rule (issues.classify)
    for the verdict, and its groups as pills."""
    from . import issues
    return {"title": "GitHub", "preset": "github", "match": {"github": (c.get("query") or issues.DEFAULT_QUERY).strip()},
            "limit": 50, "interval": int(c.get("interval", 120)),
            "news": {"new": False, "comments": True, "status": True},
            "rules": [{"verdict": "waits", "to": "waits"}, {"verdict": "assigned", "to": "assigned"},
                      {"verdict": "mine", "to": "mine"}, {"verdict": "involved", "to": "involved"}]}


# a preset's pills: its rules aim at codes, and the board names each in its language when it shows them (a name typed in the
# rules is a pill of that name)
PILLS = {"jira": {"fyi": "lp_fyi"}, "github": {"assigned": "lp_assigned", "mine": "lp_mine", "involved": "lp_involved"},
         "prs": {"pr_me": "lp_prMe", "pr_others": "lp_prOthers", "pr_ready": "lp_prReady"}}
# old section, preset, how it reads, whether the section goes (MAIL-6: mail is no list; mail.converted drops the Mail list)
PRESETS = (("questions", "jira", jira_preset, True), ("issues", "github", github_preset, True))


PR_QUERIES = {"bitbucket": "role=AUTHOR", "github": "is:pr is:open author:@me archived:false",
              "gitlab": "type=merge_requests&scope=created_by_me"}  # #470: my open pull requests, in each source's own words


def prs_preset():
    """#470 (SRC-14): the ready-made list of my open pull requests, in every connected source that has them, each by its
    own query; its pills say whom each waits for, as the Radar judges it (PR-1..PR-7): me, the others (reviewers,
    checks), or nobody (ready to merge). None when no such source is connected."""
    m = {}
    for name, q in PR_QUERIES.items():
        try:
            on = REGISTRY[name].connected()
        except Exception:
            on = None
        if on:
            m[name] = q
    return prs_list(m) if m else None


def prs_list(match, lang=None):
    """The list "My pull requests" over these queries (prs_preset; the demo's, DEMO-6)."""
    return {"title": i18n.text("lp_myPrs", lang or _lang(cfgmod.get())), "preset": "prs", "match": dict(match), "interval": 120,
            "news": {"new": False, "comments": True, "status": True},  # a pull request I opened is no news to me
            "rules": [{"verdict": "^pr_(me|incomplete)$", "to": "pr_me"}, {"verdict": "^pr_(review|checks)$", "to": "pr_others"},
                      {"verdict": "^pr_ready$", "to": "pr_ready"}, {"to": "pill"}]}


def presets():
    """The ready-made lists the board offers (Settings → Lists, list_choices) that are not there yet."""
    have = {x.get("preset") for x in lists()}
    p = prs_preset()
    return [p] if p and "prs" not in have else []


@confgate.conversion
def converted(cfg):
    """The config as the board reads it: an old "questions" section becomes the "Jira" list and an old "issues" section the
    "GitHub" list, first among the lists (the settings window shows them so; saving writes them so). Each is left alone
    when its section is absent or off, or its list exists already."""
    ls = cfg.get("lists") if isinstance(cfg.get("lists"), list) else []
    have = {x.get("preset") for x in ls if isinstance(x, dict)}
    add, drop = [], set()
    for section, preset, make, goes in PRESETS:
        c = cfg.get(section)
        if preset in have or c is None or c is False:
            continue
        p = make(c if isinstance(c, dict) else {})
        if goes:
            drop.add(section)
        if p:
            add.append(p)
    coded = [_coded(x) for x in ls]
    if not add and not drop and all(a is b for a, b in zip(coded, ls)):
        return cfg
    ls = coded
    out = {k: v for k, v in cfg.items() if k not in drop}
    out["lists"] = add + list(ls)
    return out


@confgate.conversion
def tails_named(cfg):
    """RAD-21: the built-in lists the config does not name come first, in their order (the Settings window shows them so;
    saving writes them only once changed, _plain_tails)."""
    ls = cfg.get("lists") if isinstance(cfg.get("lists"), list) else []
    named = {x.get("builtin") for x in ls if is_builtin(x)}
    tails = [{"builtin": k} for k in TAILS if k not in named]
    return {**cfg, "lists": tails + list(ls)} if tails else cfg


def _coded(lst):
    """A preset list saved when its pills were names in the language of that day: each such name is its code again, so
    the pill follows the board's language."""
    names = PILLS.get(lst.get("preset")) if isinstance(lst, dict) else None
    rules = lst.get("rules") if names else None
    if not isinstance(rules, list):
        return lst
    back = {i18n.text(k, lang).strip().casefold(): code for code, k in names.items() for lang in i18n.LANGS}
    out = [{**r, "to": back[r["to"].strip().casefold()]} if isinstance(r, dict) and isinstance(r.get("to"), str)
           and r["to"].strip().casefold() in back else r for r in rules]
    return {**lst, "rules": out} if out != rules else lst


def lists():
    """The user's lists the board polls (a built-in list, RAD-21, is filled by the Radar: never polled)."""
    v = confgate.convert(cfgmod.get()).get("lists")  # every old form read, the Mail list gone (mail.converted)
    return [x for x in v if isinstance(x, dict) and not x.get("builtin") and (x.get("title") or "").strip()] if isinstance(v, list) else []


# RAD-21 (#477): the Radar's tails are built-in lists, in this order when the board does not name them
TAILS = ("work", "people", "build", "others", "later", "long", "dropped", "seen")


def is_builtin(x):
    return isinstance(x, dict) and x.get("builtin") in TAILS


@confgate.check
def builtin_problems(cfg):
    """RAD-21: a built-in list is one of the Radar's tails, and its rules never put a row on the strip."""
    out = []
    for i, x in enumerate(cfg.get("lists") or [] if isinstance(cfg.get("lists"), list) else []):
        if not isinstance(x, dict) or "builtin" not in x:
            continue
        if x["builtin"] not in TAILS:
            out.append({"path": f"lists[{i}].builtin", "problem": "one of " + ", ".join(TAILS)})
        for j, r in enumerate(x.get("rules") or [] if isinstance(x.get("rules"), list) else []):
            if isinstance(r, dict) and str(r.get("to") or "").strip() == "waits":
                out.append({"path": f"lists[{i}].rules[{j}].to", "problem": "a built-in list puts rows into pills or hides them, never on the strip"})
    return out


@confgate.plain
def _plain_tails(cfg, old):
    """RAD-21: the built-ins as the board has them by default (first, in order, unchanged) are not written: the config
    names them only once the user changed one (renamed, moved, removed, given rules)."""
    ls = cfg.get("lists")
    n = len(TAILS)
    if not isinstance(ls, list) or ls[:n] != [{"builtin": k} for k in TAILS] or any(is_builtin(x) for x in ls[n:]):
        return cfg
    out = {**cfg, "lists": ls[n:]}
    if not out["lists"] and "lists" not in old:
        out.pop("lists")
    return out


def layout():
    """RAD-21: the Radar's lists in their order: {"builtin": code, "title"?} or {"list": title}; a removed built-in is not."""
    v = confgate.convert(cfgmod.get()).get("lists")
    out = []
    for x in v if isinstance(v, list) else []:
        if is_builtin(x):
            if not x.get("removed"):
                out.append({"builtin": x["builtin"], **({"title": x["title"].strip()} if (x.get("title") or "").strip() else {})})
        elif isinstance(x, dict) and not x.get("builtin") and (x.get("title") or "").strip():
            out.append({"list": x["title"].strip()})
    return out


def _row_item(e):
    """A Radar row's object as a list's rules see it (RAD-21): where, who, key, its title as text, its action as state."""
    o = e.get("obj") or {}
    who = o.get("author") or o.get("who") or o.get("from") or ""
    who = (who.get("name") or who.get("email") or "") if isinstance(who, dict) else str(who)
    return {"title": o.get("title") or o.get("subject") or "", "where": o.get("where") or o.get("repo") or o.get("folder") or "",
            "key": o.get("key") or "", "status": e.get("action") or "", "author": who,
            "updated": o.get("when") or o.get("received") or o.get("start") or ""}


def tail_pills(r):
    """RAD-21: {code: {ref: pill or "hide"}} for the built-in lists with rules, from the Radar's tails r (top() of radar)."""
    v = confgate.convert(cfgmod.get()).get("lists")
    rows = {"work": r.get("work") or [], "people": r.get("work") or [], "build": r.get("work") or [], "others": r.get("others") or [],
            "later": r.get("later") or [], "long": [e for e in r.get("top") or [] if e.get("old")], "dropped": r.get("dropped") or [],
            "seen": r.get("seen") or []}
    out = {}
    for x in v if isinstance(v, list) else []:
        if not is_builtin(x) or x.get("removed") or not x.get("rules"):
            continue
        rules = [q for q in x["rules"] if isinstance(q, dict) and str(q.get("to") or "").strip() != "waits"]  # never to the strip
        compiled, got = compile_rules(rules), {}
        for e in rows[x["builtin"]]:
            to, _ = place({"title": "", "rules": rules}, _row_item(e), {"kind": ""}, None, compiled)
            if to:
                got[e["ref"]] = to
        out[x["builtin"]] = got
    return out


def enabled():
    return bool(lists())


def wants(lst, kind):
    return (lst.get("news") or {}).get(kind, True) is not False


_plain = objects.jira_plain


# ---------------------------------------------------------------- sources: each returns found items
# {id, src, key, title, url, where, status, comments, last: {who, text, when, url} | None, updated, created}

def jira(lst):
    m = lst.get("match") or {}
    jql = (m.get("jira") or "").strip()
    if not jql:
        return []
    names = [m["jira_instance"]] if m.get("jira_instance") else [x for x in m.get("jira_instances") or [] if x]
    insts = [cfgmod.jira_named(n) for n in names] if names else cfgmod.sources("jira")  # none chosen: every switched-on one
    insts = [x for x in insts if x]
    if not insts:
        raise RuntimeError("no Jira instance")
    out = []
    for inst in insts:
        out += _jira_one(lst, inst, jql)
    return out


def _jira_one(lst, inst, jql):
    return [{"id": "jira:" + o["key"], "src": "jira", "key": o["key"], "title": o["title"], "url": o["url"], "where": o["where"],
             "status": o["status"], "comments": o["comments"] or 0, "updated": o["updated"], "created": o["created"], "last": o["last"],
             "_raw": o["raw"], "_inst": inst, "_jira_rules": lst.get("jira_rules")}
            for o in objects.jira.query(inst, jql, int(lst.get("limit") or 30), conversation=True)]


def github(lst):
    """Issues and PRs a GitHub search finds ("github"), and the items of a GitHub project ("github_project": owner/number)
    as its saved view ("github_project_view": its number; the list follows the view) and a filter ("github_project_query",
    GitHub's project filter) show them. A project item's status is its Status field, so moving it between the
    project's columns is news, as a Jira status change is."""
    m = lst.get("match") or {}
    out = _github_project(lst) if (m.get("github_project") or "").strip() else []
    q = (m.get("github") or "").strip()
    if not q:
        return out
    return out + _github_search(lst, q)


def _github_project(lst):
    from . import ghprojects
    m = lst.get("match") or {}
    p = ghprojects.items(m["github_project"], view=m.get("github_project_view"), query=m.get("github_project_query"),
                         limit=min(int(lst.get("limit") or 30), 50))
    where, out = f"{p['title'] or p['owner']} · {p['owner']}/{p['number']}", []
    for it in p["items"]:
        c = it["content"]
        if it["type"] == "DRAFT_ISSUE":  # no repository, no comments, no URL of its own: the project's page
            raw = {"author": c.get("creator"), "assignees": c.get("assignees"), "comments": {"nodes": []}}
            out.append({"id": "ghp:" + it["id"], "src": "github", "key": "draft", "title": c.get("title") or "", "url": p["url"],
                        "where": where, "status": it["status"], "comments": 0, "updated": c.get("updatedAt"), "created": c.get("createdAt"),
                        "last": None, "_raw": raw})
            continue
        repo, cm = c.get("repository") or {}, c.get("comments") or {}
        last = (cm.get("nodes") or [None])[-1]
        out.append({"id": "gh:" + c["url"], "src": "github", "key": f"{repo.get('name')}#{c.get('number')}", "title": c.get("title") or "",
                    "url": c["url"], "where": where, "status": it["status"] or (c.get("state") or "").title(),
                    "comments": cm.get("totalCount", 0), "updated": c.get("updatedAt"), "created": c.get("createdAt"),
                    "last": {"who": (last.get("author") or {}).get("login") or "", "text": _plain(last.get("body"))[:300],
                             "when": last.get("createdAt"), "url": last.get("url")} if last else None, "_raw": c})
    return out


def _github_search(lst, q):
    return [{"id": "gh:" + o["url"], "src": "github", "key": o["key"], "title": o["title"], "url": o["url"], "where": o["where"],
             "status": o["status"], "comments": o["comments"] or 0, "updated": o["updated"], "created": o["created"], "last": o["last"],
             "_raw": o["raw"]}
            for o in objects.github.query(q + " sort:updated-desc", int(lst.get("limit") or 30), conversation=True)]


def slack(lst):
    """Messages Slack's own search finds (search.messages, the user token's search:read), in every connected workspace.
    A message is an item; its news is only "new" (no comments or status)."""
    q = ((lst.get("match") or {}).get("slack") or "").strip()
    if not q:
        return []
    from . import slack as sl
    ws = sl.workspaces()
    if not ws:
        raise RuntimeError("Slack is not connected")
    out = []
    for w in ws:
        token = cfgmod.secret(w.get("token"))
        me = connections.slack.call(token, "auth.test")
        team = me.get("team_id") or ""
        res = connections.slack.call(token, "search.messages", query=q, sort="timestamp", count=min(int(lst.get("limit") or 30), 100))
        for m in (res.get("messages") or {}).get("matches") or []:
            ch = m.get("channel") or {}
            when = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(float(m["ts"])))
            where = ("#" + ch["name"]) if ch.get("name") and not ch.get("is_im") else "DM"
            out.append({"id": f"slack:{team}:{ch.get('id')}:{m['ts']}", "src": "slack", "key": where,
                        "title": sl._plain(token, team, m.get("text"))[:200], "url": m.get("permalink") or "",
                        "where": f"{me.get('team') or 'Slack'} {where}", "status": "", "comments": 0, "updated": when, "created": when,
                        "author": m.get("username") or sl._name(token, team, m.get("user")), "last": None})
    return out


def linear(lst):
    """Issues of every connected Linear workspace (or of "linear_workspace", by its name): those of a saved view
    ("linear_view", its id: the list follows the view as it is changed in Linear), those a filter finds
    ("linear_filter", Linear's IssueFilter, e.g. a project or a team), or those Linear's text search finds ("linear",
    within the view or the filter when one is given). Linear gives no comment count: "comments" is the time of the latest comment,
    which grows with each new one just as a count does."""
    m = lst.get("match") or {}
    q, view, filt = (m.get("linear") or "").strip(), m.get("linear_view"), m.get("linear_filter") or None
    if not (q or view or filt):
        return []
    from . import linear as ln
    ws = [w for w in ln.workspaces() if not m.get("linear_workspace") or (w.get("name") or "") == m["linear_workspace"]]
    if not ws:
        raise RuntimeError(f"Linear {m['linear_workspace']} is not connected" if m.get("linear_workspace") else "Linear is not connected")
    out = []
    for w in ws:
        for o in objects.linear.query(w, filt=filt, text=q or None, view=view, limit=lst.get("limit") or 30, conversation=True):
            out.append({"id": "linear:" + o["key"], "src": "linear", "key": o["key"], "title": o["title"], "url": o["url"], "where": o["where"],
                        "status": o["status"], "comments": _ts(o["last"]["when"]) if o["last"] else 0,
                        "updated": o["updated"], "created": o["created"], "last": o["last"]})
    return out


GL_PARAMS = ("labels", "not[labels]", "state", "search", "in", "assignee_username", "author_username", "reviewer_username",
             "milestone", "scope", "confidential", "iteration_title", "my_reaction_emoji", "draft", "target_branch", "source_branch")


def gl_query(text):
    """A GitLab list's query, written in GitLab's own API filters ("project=acme/infra&type=merge_requests&labels=bug"):
    -> (the request's path, the query it sends). project= or group= says where (none: everything the token sees),
    type= issues (the default) or merge_requests."""
    import urllib.parse
    q = dict(urllib.parse.parse_qsl((text or "").strip().lstrip("?"), keep_blank_values=False))
    kind = "merge_requests" if (q.pop("type", "issues") or "").startswith("merge") else "issues"
    where = f"/projects/{urllib.parse.quote(q.pop('project'), safe='')}" if q.get("project") else \
        f"/groups/{urllib.parse.quote(q.pop('group'), safe='')}" if q.get("group") else ""
    bad = sorted(k for k in q if k not in GL_PARAMS and not k.startswith("labels"))
    if bad:
        raise ValueError("GitLab filters it does not know: " + ", ".join(bad))
    if not where:
        q.setdefault("scope", "all")
    q.setdefault("state", "opened")
    q.update({"order_by": "updated_at", "sort": "desc"})
    return f"/api/v4{where}/{kind}", q


_gl_last: dict = {}  # an item's id -> (its update time, its latest note): read again only when the item changed


def _gl_note(conn, kind, x):
    """The newest note a person wrote on an issue or a merge request (GitLab's own system notes left out), as a list's
    "last": who, the start of the text, when, its link."""
    key, stamp = f"{connections.gitlab.base(conn)}:{kind}:{x.get('project_id')}:{x.get('iid')}", x.get("updated_at")
    hit = _gl_last.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    notes = connections.gitlab.get(conn, f"/api/v4/projects/{x.get('project_id')}/{kind}/{x.get('iid')}/notes?sort=desc&order_by=created_at&per_page=10") or []
    n = next((n for n in notes if not n.get("system")), None)
    last = {"who": (n.get("author") or {}).get("username") or "", "text": _plain(n.get("body"))[:300], "when": n.get("created_at"),
            "url": f"{x.get('web_url')}#note_{n.get('id')}"} if n else None
    _gl_last[key] = (stamp, last)
    return last


def gitlab(lst):
    """Issues or merge requests a GitLab's own filters find ("gitlab": its API's query, see gl_query), on every
    connected GitLab or on "gitlab_instance" (its host). An item's status is its state and its scoped labels (a board's
    column is a label in GitLab, so moving it there is news); its comments, GitLab's count of people's notes."""
    import urllib.parse
    m = lst.get("match") or {}
    text = (m.get("gitlab") or "").strip()
    if not text:
        return []
    path, q = gl_query(text)
    host = lambda c: urllib.parse.urlsplit(connections.gitlab.base(c)).netloc
    conns = [c for c in cfgmod.sources("gitlab") if not m.get("gitlab_instance")
             or m["gitlab_instance"] in (host(c), connections.gitlab.base(c))]
    if not conns:
        raise RuntimeError(f"GitLab {m['gitlab_instance']} is not connected" if m.get("gitlab_instance") else "GitLab is not connected")
    out = []
    for c in conns:
        got = connections.gitlab.get(c, path + "?" + urllib.parse.urlencode({**q, "per_page": min(int(lst.get("limit") or 30), 100)})) or []
        for x in got:
            ref = (x.get("references") or {}).get("full") or ""
            proj, sep = re.split(r"[#!]", ref)[0] if ref else str(x.get("project_id")), "!" if path.endswith("merge_requests") else "#"
            scoped = [lb for lb in x.get("labels") or [] if "::" in lb]
            kind = "merge_requests" if path.endswith("merge_requests") else "issues"
            last = _gl_note(c, kind, x) if x.get("user_notes_count") else None
            out.append({"id": f"gl:{connections.gitlab.base(c)}:{proj}{sep}{x['iid']}", "src": "gitlab", "key": f"{proj.rsplit('/', 1)[-1]}{sep}{x['iid']}",
                        "title": x.get("title") or "", "url": x.get("web_url") or "", "where": proj,
                        "status": " · ".join([(x.get("state") or "").title()] + scoped), "comments": x.get("user_notes_count") or 0,
                        "updated": x.get("updated_at"), "created": x.get("created_at"), "last": last,
                        "author": (x.get("author") or {}).get("username") or ""})
    return out


BB_DASHBOARD = ("role", "state", "participantStatus", "order")  # Bitbucket's dashboard of my pull requests
BB_REPO = ("state", "at", "direction", "filterText", "order")  # a Bitbucket repository's pull requests


def bb_query(text):
    """A Bitbucket list's query, written in Bitbucket's own REST filters (SRC-4, SRC-13): role=AUTHOR (REVIEWER,
    PARTICIPANT) reads the dashboard of my pull requests in that role; project=P&repo=r reads that repository's. state=
    is OPEN unless given (MERGED, DECLINED; ALL too). -> (where: None for the dashboard or (project, repo), the query it
    sends). An unknown filter is an error, not ignored."""
    import urllib.parse
    q = dict(urllib.parse.parse_qsl((text or "").strip().lstrip("?"), keep_blank_values=False))
    proj, repo = q.pop("project", None), q.pop("repo", None)
    if proj or repo:
        if not (proj and repo):
            raise ValueError("a Bitbucket list needs both project= and repo=")
        where, known = (proj, repo), BB_REPO
    elif q.get("role"):
        q["role"] = q["role"].upper()
        if q["role"] not in ("AUTHOR", "REVIEWER", "PARTICIPANT"):
            raise ValueError("Bitbucket's role is AUTHOR, REVIEWER or PARTICIPANT")
        where, known = None, BB_DASHBOARD
    else:
        raise ValueError("a Bitbucket list needs role= or project= and repo=")
    bad = sorted(k for k in q if k not in known)
    if bad:
        raise ValueError("Bitbucket filters it does not know here: " + ", ".join(bad))
    q["state"] = (q.get("state") or "OPEN").upper()
    if q["state"] == "ALL" and known is BB_DASHBOARD:
        q.pop("state")  # the dashboard gives every state when none is asked
    return where, q


def _bb_time(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ms / 1000)) if ms else None


def bitbucket(lst):
    """Pull requests Bitbucket's own filters find ("bitbucket": see bb_query): mine by role from the dashboard, or one
    repository's. Its news: a new one, comments by Bitbucket's count, the state; the last comment is not read (no call
    per item)."""
    text = ((lst.get("match") or {}).get("bitbucket") or "").strip()
    if not text:
        return []
    where, q = bb_query(text)
    if not connections.bitbucket.conf():
        raise RuntimeError("Bitbucket is not connected")
    out = []
    for p in objects.pulls.bitbucket_find(where, q, min(int(lst.get("limit") or 30), 300)):
        repo = (p.get("toRef") or {}).get("repository") or {}
        proj = (repo.get("project") or {}).get("key") or ""
        url = ((p.get("links") or {}).get("self") or [{}])[0].get("href") or ""
        state = (p.get("state") or "").title() + (" · Draft" if p.get("draft") else "")
        out.append({"id": "bb:" + url, "src": "bitbucket", "key": f"{repo.get('slug') or repo.get('name') or ''}#{p.get('id')}",
                    "title": p.get("title") or "", "url": url, "where": f"{proj}/{repo.get('slug') or ''}", "status": state,
                    "comments": (p.get("properties") or {}).get("commentCount") or 0,
                    "updated": _bb_time(p.get("updatedDate")), "created": _bb_time(p.get("createdDate")), "last": None,
                    "author": (((p.get("author") or {}).get("user") or {}).get("displayName")) or ""})
    return out


def _uses(lst, name):
    """The list asks this source: one of its keys is set (a text that is not blank, or any other value)."""
    m = lst.get("match") or {}
    return any((m.get(k).strip() if isinstance(m.get(k), str) else m.get(k)) for k in SOURCE_KEYS.get(name, (name,)))


def preview(lst, n=5):
    """What each source of a list finds now (for "test" in the settings): {source: {count, titles} or {error}}."""
    out = {}
    for name, fn in SOURCES.items():
        if not _uses(lst, name):
            continue
        try:
            found = fn({**lst, "limit": 50})
            out[name] = {"count": len(found), "titles": [f"{x['key']} {x['title']}" for x in found[:n]]}
        except Exception as e:
            out[name] = {"error": cfgmod.err_text(e)}
    return out


# ---------------------------------------------------------------- waits for me: each source's own rule

_jira_eval: dict = {}  # instance url + key -> (updated, evaluation): an issue is read again only when it changed


def _waits_jira(it, lst=None):
    from . import questions
    inst, issue = it["_inst"], it["_raw"]
    rl = it.get("_jira_rules") or questions.jira_rules()  # a Jira news list carries Jira news's own settings
    ask = [re.compile(p, re.I | re.S) for p in questions.ask_patterns((lst or {}).get("ask_patterns"), rl.get("ask_patterns"))]
    bots = [re.compile(p, re.I) for p in (rl.get("bot_patterns") or questions.DEFAULT_BOTS)]
    ck, upd = inst["url"] + "|" + issue["key"], issue["fields"].get("updated")
    if ck in _jira_eval and _jira_eval[ck][0] == upd:
        ev = _jira_eval[ck][1]
    else:
        done = ((issue["fields"].get("status") or {}).get("statusCategory") or {}).get("key") == "done"
        ev = questions._evaluate(inst, issue, questions._myself(inst), rl.get("sources") or {}, ask, bots, done=rl.get("skip_done", True) and done)
        _jira_eval[ck] = (upd, ev)
    if not ev:
        return None
    last = ev.get("last") or {}
    assigned = next((r for r in ev.get("reasons") or [] if r.get("code") == "q_assigned"), None)
    return {"who": last.get("who") or ", ".join((ev["reasons"][0].get("who") or []) if ev["reasons"] else []),
            "text": last.get("text") or ("assigned to you" if assigned else ""),
            "when": last.get("when") or ev.get("since"), "url": f"{it['url']}?focusedCommentId={last['id']}" if last.get("id") else it["url"],
            "why": ev.get("why"), "verdict": "waits" if ev["category"] == "me" else "fyi", "assigned_only": bool(ev.get("assigned_only")),
            "alt": {"did": "q:" + issue["key"], "dsig": last.get("id") or ev.get("since") or ""}}  # how Jira news signed it: a ✕ made there still holds


def _waits_github(it, lst=None):
    from . import issues, questions
    ask = [re.compile(a, re.I) for a in questions.ask_patterns((lst or {}).get("ask_patterns"))]
    group, why = issues.classify(it["_raw"], issues._login(), ask)
    last = it.get("last") or {}
    n = it["_raw"]
    comments = [c for c in (n.get("comments") or {}).get("nodes") or [] if c.get("author")]
    return {**{k: last.get(k) for k in ("who", "text", "when", "url")}, "why": why,
            "verdict": "waits" if group == "me" else group,  # assigned, mine or involved, as GitHub issues groups them
            # how GitHub issues signed it: a ✕ made there still holds (a project's draft has no number: nothing to carry over)
            "alt": {"did": f"f:issues:{(n.get('repository') or {}).get('nameWithOwner') or it['where']}#{n['number']}",
                    "dsig": (comments[-1].get("createdAt") if comments else None) or n.get("updatedAt") or ""} if n.get("number") else None}


def _waits_pr(it, lst=None):
    """SRC-14 (#470): a pull request the board reads for the Radar (mine, or one I review) is judged in a list as the
    Radar judges it (PR-1..PR-7), whatever list it is in: its verdict is "pr_" and its category (pr_me, pr_incomplete,
    pr_checks, pr_review, pr_ready; as a reviewer pr_me, pr_waiting_author, pr_team, pr_bot, pr_done), never "waits":
    what waits for me in it is on the Radar already, from the pull requests. Its row says its reasons as the Radar's."""
    from . import prs
    u = (it.get("url") or "").rstrip("/")
    if not u:
        return None
    snap = prs.snapshot()
    if not snap.get("ts"):
        return None  # not read yet: no judgment rather than a wrong one (rejudge places it once they are read)
    pr = next((p for g in ("mine", "reviews") for p in snap.get(g) or [] if (p.get("url") or "").rstrip("/") == u), None)
    if not pr or not pr.get("category"):
        return None
    who = sorted({w for r in pr.get("reasons") or [] for w in (r.get("who") or []) if isinstance(w, str)})
    return {"verdict": "pr_" + pr["category"], "who": ", ".join(who), "text": "", "when": None, "url": it["url"],
            "why": pr["category"], "pr": {"role": pr.get("role"), "category": pr["category"], "reasons": pr.get("reasons") or [],
                                          "author": pr.get("author") or ""}}


def _waits_github_item(it, lst=None):
    return _waits_pr(it, lst) or _waits_github(it, lst)  # a pull request the board reads, by the pull requests' rule


# ---------------------------------------------------------------- the registry of list sources (SRC-13)

class ListSource:
    """One source a list can read, registered once (SRC-13): its name and label; its query's keys, the first its own
    query language (SRC-4) and the others where it runs, with their schema for the tools; the keys that make a list ask
    it; how it reads; what the query writer is told of its syntax and whether it is connected; and, when it has one,
    its own judgment of what waits for me."""

    def __init__(self, name, label, read, match, syntax, connected, asks=None, waits=None):
        self.name, self.label, self.read, self.match, self.syntax = name, label, read, match, syntax
        self.connected, self.asks, self.waits = connected, tuple(asks or (name,)), waits


REGISTRY: dict = {}


def register(src):
    REGISTRY[src.name] = src
    return src


S, N = {"type": ["string", "null"]}, {"type": "null"}


def _slack_on():
    from . import slack as sl
    return [w.get("name") or "Slack" for w in sl.workspaces()] or None


def _linear_on():
    from . import linear as ln
    return bool(ln.workspaces()) or None


register(ListSource("jira", "Jira", jira, {
    "jira": {**S, "description": "A JQL"}, "jira_instance": {**S, "description": "Which Jira (its name in Sources), when there are several"},
    "jira_instances": {"type": ["array", "null"], "items": {"type": "string"}, "description": "Several Jira instances; [] all"}},
    "JQL. Words go in text ~ \"...\" (or summary ~ for titles); combine with AND/OR; restrict to a project (project in (...)) "
    "only when the request names one or its key prefix is obvious; add ORDER BY updated DESC; no date limit unless asked.",
    lambda: [j.get("url") for j in cfgmod.sources("jira") if j.get("url")] or None, waits=_waits_jira))
register(ListSource("github", "GitHub", github, {
    "github": {**S, "description": "A GitHub search, e.g. OutOfMemoryError org:my-org in:title,body"},
    "github_project": {**S, "description": "A GitHub project: owner/number or its URL"},
    "github_project_view": {"type": ["integer", "string", "null"], "description": "The number of the project's view (…/views/3)"},
    "github_project_query": {**S, "description": "The project's filter, as in its filter bar"}},
    "GitHub issue and pull request search, as in the search box: words or \"exact phrases\", qualifiers such as org:, "
    "repo:, is:issue, is:pr, is:open, label:, in:title,body.",
    lambda: bool(connections.github.cli()) or None, asks=("github", "github_project"), waits=_waits_github_item))
register(ListSource("slack", "Slack", slack, {"slack": {**S, "description": "A Slack search, e.g. OutOfMemoryError in:#incidents"}},
    "Slack search, as in the search box: words or \"exact phrases\", in:#channel, from:@person, during:, after:.", _slack_on))
register(ListSource("linear", "Linear", linear, {
    "linear": {**S, "description": "Words to search Linear issues for"}, "linear_view": {**S, "description": "A Linear saved view's id (list_choices linear)"},
    "linear_filter": {"type": ["object", "null"], "description": "A Linear IssueFilter as JSON"},
    "linear_workspace": {**S, "description": "Which Linear workspace the view or filter belongs to"}},
    "Plain words: Linear's text search over the issues (no qualifiers).", _linear_on, asks=("linear", "linear_view", "linear_filter")))
register(ListSource("gitlab", "GitLab", gitlab, {
    "gitlab": {**S, "description": "GitLab's own API filters: project=group/name or group=..., type=merge_requests (else issues), "
                                   "labels=..., search=..., state=opened, assignee_username=..., joined with &"},
    "gitlab_instance": {**S, "description": "Which GitLab (its host), when there are several"}},
    "GitLab's own API filters as a query string: project=group/name or group=group (none: every project), "
    "type=merge_requests for merge requests (else issues), labels=a,b, search=words, state=opened (the default), "
    "assignee_username=, author_username=, reviewer_username=, target_branch=, joined with &.",
    lambda: [connections.gitlab.base(c) for c in cfgmod.sources("gitlab")] or None, waits=_waits_pr))
register(ListSource("bitbucket", "Bitbucket", bitbucket, {
    "bitbucket": {**S, "description": "Bitbucket's own REST filters: role=AUTHOR (REVIEWER, PARTICIPANT) for my pull requests in that "
                                      "role, or project=KEY&repo=slug for a repository's; state=OPEN (MERGED, DECLINED, ALL), "
                                      "participantStatus=, filterText=, at=, joined with &"}},
    "Bitbucket's own REST filters as a query string, for pull requests only: role=AUTHOR, REVIEWER or PARTICIPANT for the "
    "user's own pull requests in that role (with participantStatus=UNAPPROVED, NEEDS_WORK or APPROVED to narrow it), or "
    "project=KEY&repo=slug for one repository's (with filterText=words, at=refs/heads/branch, direction=INCOMING); "
    "state=OPEN (the default), MERGED, DECLINED or ALL; joined with &.",
    lambda: [connections.bitbucket.conf()["url"]] if connections.bitbucket.conf() else None, waits=_waits_pr))

# derived from the registry, never written by hand (SRC-13): what each source reads, which keys ask it, its judgment
SOURCES = {n: s.read for n, s in REGISTRY.items()}
SOURCE_KEYS = {n: s.asks for n, s in REGISTRY.items()}
WAITS = {n: s.waits for n, s in REGISTRY.items() if s.waits}  # the others: gap G51
MATCH = {k: v for s in REGISTRY.values() for k, v in s.match.items()}


def waits(lst, found):
    """{item id: {verdict, who, text, when, url, why}}: each source's own judgment of the found items (Jira as Jira news,
    GitHub as GitHub issues), when the list asks what waits for me or its rules look at the verdict."""
    if not (lst.get("waits") or any(patterns.vals(r.get("verdict")) for r in lst.get("rules") or [])):
        # SRC-14: a pull request is judged in every list; from what the board read already, nothing fetched
        prs_ = [it for it in found if REGISTRY.get(it["src"]) and REGISTRY[it["src"]].waits in (_waits_pr, _waits_github_item)]
        return {it["id"]: w for it in prs_ if (w := _waits_pr(it, lst))}
    out = {}
    def one(it):
        fn = WAITS.get(it["src"])
        try:
            return it["id"], fn(it, lst) if fn else None
        except Exception:
            return it["id"], None
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as ex:
        for k, w in ex.map(one, found):
            if w:
                out[k] = w
    return out


# ---------------------------------------------------------------- rules: where each item goes

CONDS = ("where", "who", "key", "text", "state", "verdict", "news")


def compile_rules(rs):
    """[(index, conditions, ages, rule)]: the list's rules as attention rules are written, with "to": "waits" (the tiles),
    "hide", or the name of one of the list's pills. A rule with no condition matches everything (a catch-all at the end)."""
    out = []
    for i, r in enumerate(rs or []):
        if not isinstance(r, dict) or not (r.get("to") or "").strip():
            continue
        conds = {k: patterns.rx(r.get(k)) for k in CONDS if patterns.vals(r.get(k))}
        ages = {k: float(r[k]) for k in ("older_than", "newer_than") if isinstance(r.get(k), (int, float))}
        out.append((i, conds, ages, r))
    return out


def view(it, ev, v):
    """What rules look at in an item: where it is, who spoke last, its key, text and state, how old it is, the source's
    verdict (waits, fyi, assigned, ...) and its news (new, comments, status)."""
    who = (v or {}).get("who") or (ev or {}).get("who") or it.get("author") or ""
    text = " ".join(x for x in (it["title"], (v or {}).get("text") or (ev or {}).get("text") or "") if x)
    when = (v or {}).get("when") or (ev or {}).get("when") or it.get("updated")
    return {"where": it.get("where") or "", "who": who, "key": it.get("key") or "", "text": text, "state": it.get("status") or "",
            "verdict": (v or {}).get("verdict") or "", "news": (ev or {}).get("kind") or "", "ts": _ts(when)}


def place(lst, it, ev, v, compiled, now=None):
    """(target, rule index) of an item: "waits", "hide", a pill's name, "" (the list's own pill) or None (not shown).
    Without rules a list does what it did: news goes into its pill, what waits for me (the "waits" switch) into the tiles."""
    if not compiled:
        if lst.get("waits") and (v or {}).get("verdict") == "waits":
            return "waits", None
        return ("" if ev else None), None
    now, vw = now or time.time(), view(it, ev, v)
    for i, conds, ages, r in compiled:
        if any(not rx.search(str(vw.get(k) or "")) for k, rx in conds.items()):
            continue
        if "older_than" in ages and not (vw["ts"] and now - vw["ts"] > ages["older_than"] * 86400):
            continue
        if "newer_than" in ages and not (vw["ts"] and now - vw["ts"] < ages["newer_than"] * 86400):
            continue
        to = r["to"].strip()
        return ("" if to in ("pill", lst.get("title")) else to), i
    return ("" if ev else None), None


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "pill"


# ---------------------------------------------------------------- news

def _load():
    try:
        with cfgmod.read_open(STATE_PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(st):
    tmp = STATE_PATH + ".tmp"
    with cfgmod.private_open(tmp) as f:
        json.dump(st, f)
    os.replace(tmp, STATE_PATH)


def _ts(iso):
    try:
        return time.mktime(time.strptime((iso or "")[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return 0


ITEM_FP = {"comments": events.MORE, "status": events.VALUE}  # a list item's fingerprint for the common diff (SRC-6)


def news(lst, found, known, first):
    """known: {id: {status, comments, event}} from the last poll (updated in place to this one). Returns the items with
    news: each found item with its latest event, {kind, who, text, when, url, was}. first: the list's first poll."""
    days = float(lst.get("days") or 7)
    seen, out = set(), []
    for it in found:
        seen.add(it["id"])
        k = known.get(it["id"])
        ev = k.get("event") if k else None
        if k is None:
            recent = time.time() - _ts(it.get("created")) < days * 86400  # on the first poll: created lately, not just touched
            if wants(lst, "new") and (not first or recent):
                ev = {"kind": "new", "who": it.get("author") or "", "when": it.get("created"), "url": it["url"]}
        else:
            ch = {c["field"]: c for c in events.changes(k, {"status": it["status"], "comments": it["comments"]}, ITEM_FP)}
            if wants(lst, "comments") and "comments" in ch and it.get("last"):
                ev = {"kind": "comments", "who": it["last"]["who"], "text": it["last"]["text"], "when": it["last"]["when"], "url": it["last"]["url"] or it["url"]}
            elif wants(lst, "status") and "status" in ch and it["status"] and k.get("status"):
                ev = {"kind": "status", "was": k["status"], "when": it.get("updated"), "url": it["url"]}
        known[it["id"]] = {"status": it["status"], "comments": it["comments"], "event": ev}
        if ev:
            out.append((it, ev))
    for gone in set(known) - seen:  # no longer matches: forget it
        known.pop(gone)
    return out


def item(gid, lst, it, ev, v=None, target="", rule=None):
    """An item of the feed: its news (ev), the source's verdict (v) and where it goes (target: "waits" puts it into the
    tiles, as Jira news does; otherwise gid is its pill)."""
    news_kind = (ev or {}).get("kind")  # real news (new, comments, status), apart from what the verdict shows
    news_kind = None if news_kind == "found" else news_kind  # only found: no news
    w = v if target == "waits" or (v and not ev) else None  # what to show: the latest word the verdict was about
    if w:
        ev = {"kind": "waits" if target == "waits" else (v.get("verdict") or "fyi"), "who": w.get("who") or "", "text": w.get("text") or "",
              "when": w.get("when") or it.get("updated"), "url": w.get("url")}
    ev = ev or {"kind": "new", "when": it.get("updated"), "url": it["url"]}
    who = ev.get("who") or ""
    said = f"{who}: {ev.get('text') or ''}" if ev.get("text") else (who or it["status"])
    sub = {"new": " · ".join(x for x in ("new", it["status"], who and it["src"] == "slack" and who) if x), "found": it["status"],
           "status": f"{ev.get('was')} → {it['status']}"}.get(ev["kind"], said)
    why = {"list": lst["title"], "source": it["src"], "news": ev["kind"]}
    if v:
        why["verdict"] = {"says": v.get("verdict"), "because": v.get("why")}
    if rule is not None:
        why["rule"] = {"index": rule, **{k: x for k, x in (lst.get("rules") or [])[rule].items() if k != "note"}}
    out = {"id": f"{gid}:{it['id']}", "rid": it["id"], "kind": {"jira": "jira", "github": "issue"}.get(lst.get("preset"), "list"), "key": it["key"], "title": it["title"], "url": ev.get("url") or it["url"],
            "who": who, "when": ev.get("when") or it.get("updated"), "group": gid, "urgent": target == "waits", "sub": sub,
            "sig": f"{ev['kind']}:{ev.get('when') or ''}", "news": ev["kind"], "event": news_kind, "where": it["where"], "src": it["src"], "why": why}
    if v and v.get("verdict"):
        out["verdict"] = v["verdict"]
    if v and v.get("alt"):
        out["alt"] = v["alt"]
    if v and v.get("pr"):
        out["pr"] = v["pr"]  # SRC-14: the page words its row as the Radar's pull requests
    out = types.typed({**out, "id": it["id"]}) | {"id": out["id"]}  # #626: what it is, from the model
    if it["src"] == "github":
        out["repo"] = it["where"]  # "Ask Claude" without a session: a session in a local clone of it
    if target == "waits" and v and v.get("assigned_only"):
        out["opens"] = True  # RAD-8: it only came to me: opening it is its action, and it leaves the top then
    return out


DEFAULT_INTERVAL = 300
_force = threading.Event()  # "poll now" (a Jira notification mail, a config change): every list is due


def arrange(gid, lst, trip, compiled, groups, labels, named):
    """The list's items placed by its rules, in its pills: [(found item, news, verdict)] → feed items; its pills are
    added to groups, labels and named (the poll, and the draft the rules editor shows on the board, both place so)."""
    names = PILLS.get(lst.get("preset")) or {}
    label = lambda to: i18n.text(names[to], _lang(cfgmod.get())) if to in names else to
    def pill(to):  # a pill of the list, after its pills so far
        g = f"{gid}:{slug(to)}"
        if g not in labels:
            groups.insert(groups.index(gid) + 1 + sum(1 for x in groups if x.startswith(gid + ":")), g)
            labels[g] = f"{lst['title'].strip()}: {label(to)}"
            if to in names:
                named[g] = [lst["title"].strip(), to]
        return g
    for _, _, _, r in compiled:  # the pills in the order of the rules that fill them (a pill with nothing in it is not shown)
        if r["to"].strip() not in ("waits", "hide", "pill", lst.get("title")):
            pill(r["to"].strip())
    out = []
    for it, ev, v in trip:
        target, rule = place(lst, it, ev, v, compiled)
        if target == "hide":
            continue
        if target is None:  # RAD-20: no news and no rule for it: in the list's own pill, quiet (never on the Radar)
            out.append({**item(gid, lst, it, {"kind": "found", "when": it.get("updated"), "url": it["url"]}, v, "", None), "quiet": True})
            continue
        g = gid if target in ("", "waits") else pill(target)
        out.append(item(g, lst, it, ev, v, target, rule))
    return out


def interval():
    """The feed wakes as often as its most frequent list wants (each list's "interval", seconds)."""
    return min([max(60, int(x.get("interval") or DEFAULT_INTERVAL)) for x in lists()] or [DEFAULT_INTERVAL])


def poll():
    ls, errors, items, groups, labels = lists(), [], [], [], {}
    named = {}  # a preset's pill -> [list title, code]: the page names it in its own language
    st = _load()
    forced, now = _force.is_set(), time.time()
    _force.clear()
    for i, lst in enumerate(ls):
        gid = f"l{i}"
        groups.append(gid)
        labels[gid] = lst["title"].strip()
        slot = st.setdefault(lst["title"].strip(), {})
        found, failed = [], False
        due = forced or now - (slot.get("polled") or 0) >= max(60, int(lst.get("interval") or DEFAULT_INTERVAL)) - 5
        if not due and _state["ts"]:  # not yet: what it showed stays
            for x in _state["items"] or []:
                if x["group"] == gid or x["group"].startswith(gid + ":"):
                    items.append(x)
                    if x["group"] not in labels:
                        groups.append(x["group"])
                        labels[x["group"]] = (_state["labels"] or {}).get(x["group"], x["group"])
                        if x["group"] in _state["named"]:
                            named[x["group"]] = _state["named"][x["group"]]
            continue
        for name, fn in SOURCES.items():
            try:
                found += fn(lst)
            except Exception as e:
                failed = True
                errors.append(f"{lst['title']}: {name}: {cfgmod.err_text(e)}")
        if failed:  # a source failed: keep what was known, so its items do not look new next time
            prev = [x for x in (_state["items"] or []) if x["group"] == gid or x["group"].startswith(gid + ":")]
            for x in prev:
                if x["group"] not in labels:
                    groups.append(x["group"])
                    labels[x["group"]] = (_state["labels"] or {}).get(x["group"], x["group"])
                    if x["group"] in _state["named"]:
                        named[x["group"]] = _state["named"][x["group"]]
            items += prev
            continue
        known = slot.setdefault("items", {})
        first = not slot.get("polled")
        evs = {it["id"]: ev for it, ev in news(lst, found, known, first)}
        vs, compiled = waits(lst, found), compile_rules(lst.get("rules"))
        with _lock:  # what this poll placed, every item (hidden and not shown too): the rules editor's preview places it again
            _found[lst["title"].strip()] = {"match": lst.get("match") or {}, "items": [(it, evs.get(it["id"]), vs.get(it["id"])) for it in found],
                                            "verdicts": bool(vs) or any(patterns.vals(r.get("verdict")) for r in lst.get("rules") or []),
                                            "ts": time.time()}
        items += arrange(gid, lst, [(it, evs.get(it["id"]), vs.get(it["id"])) for it in found], compiled, groups, labels, named)
        slot["polled"] = time.time()
        slot.setdefault("first", slot["polled"])  # CFG-27: a list that finds nothing for long
        if found:
            slot["found_at"] = slot["polled"]
    for title in set(st) - {x["title"].strip() for x in ls} - {"_seen"}:  # a removed list: forget it
        st.pop(title)
    with _lock:
        for title in set(_found) - {x["title"].strip() for x in ls}:
            _found.pop(title)
    live = {x["id"] for x in items}
    with _lock:  # marks made while this poll ran are kept; what left the lists is forgotten
        merged = {**(_load().get("_seen") or {}), **_seen}
        st["_seen"] = {k: v for k, v in merged.items() if k in live}
    _save(st)
    items.sort(key=lambda x: x.get("when") or "", reverse=True)
    items.sort(key=lambda x: groups.index(x["group"]) if x["group"] in groups else 99)
    with _lock:
        _state.update(items=items, groups=groups, labels=labels, named=named, ts=time.time(), errors=errors)


_seen: dict = {}  # item id -> the news signature last opened; loaded from and kept in <data>/lists.json
_found: dict = {}  # list title -> {match, items: [(found item, news, verdict)], verdicts, ts}: what the last poll of it placed
_verdicting = set()  # titles whose verdicts the preview is asking now


_judging = threading.Lock()  # one rejudge at a time


def rejudge():
    """SRC-14: the pull requests were read again (prs._merge): each list's items are judged and placed again from what
    its last poll found, nothing fetched, so a list never waits its interval to say whom a pull request waits for."""
    with _judging:
        with _lock:
            items, groups = list(_state["items"]), list(_state["groups"])
            labels, named = dict(_state["labels"]), dict(_state["named"])
        changed = False
        for i, lst in enumerate(lists()):
            title, gid = lst["title"].strip(), f"l{i}"
            with _lock:
                got = _found.get(title)
            if not got or not got["items"]:
                continue
            found = [it for it, _, _ in got["items"]]
            if not any(REGISTRY.get(it["src"]) and REGISTRY[it["src"]].waits in (_waits_pr, _waits_github_item) for it in found):
                continue  # no pull request in it: nothing the pull requests decide (a Jira list is not asked again)
            vs = waits(lst, found)
            old = {it["id"]: v for it, _, v in got["items"]}
            say = lambda v: ((v or {}).get("verdict"), (v or {}).get("pr"))
            if all(say(vs.get(k)) == say(old.get(k)) for k in old):
                continue
            trip = [(it, ev, vs.get(it["id"])) for it, ev, _ in got["items"]]
            mine = lambda g: g == gid or g.startswith(gid + ":")
            at = groups.index(gid) if gid in groups else len(groups)
            groups = [g for g in groups if not mine(g)]
            groups.insert(at, gid)
            labels = {k: v for k, v in labels.items() if not mine(k)}
            labels[gid] = title
            named = {k: v for k, v in named.items() if not mine(k)}
            items = [x for x in items if not mine(x["group"])] + arrange(gid, lst, trip, compile_rules(lst.get("rules")), groups, labels, named)
            with _lock:
                if _found.get(title) is got:
                    _found[title] = {**got, "items": trip}
            changed = True
        if changed:
            items.sort(key=lambda x: x.get("when") or "", reverse=True)
            items.sort(key=lambda x: groups.index(x["group"]) if x["group"] in groups else 99)
            with _lock:
                _state.update(items=items, groups=groups, labels=labels, named=named)
        return changed


def placement(lst, rules, draft=False):
    """Where each item of the list's last poll goes under its saved rules ("from") and under the rules being edited
    ("to"): "waits" (the tiles), "" (the list's own pill), a pill's name or code, "hide", or None (not shown). Nothing is
    fetched and nothing is marked: the same items, news and verdicts as the board's. "attn": what a rule for all lists
    does with it (those are checked first). state: "ok", or "unsaved" when the list is new or its queries changed (the
    items are those of the saved queries), or "waiting" before its first poll."""
    title = (lst.get("title") or "").strip()
    with _lock:
        got = _found.get(title)
    saved = next((x for x in lists() if x["title"].strip() == title), None)
    if saved is None:
        return {"state": "unsaved"}
    if got is None:
        return {"state": "waiting"}
    if (lst.get("match") or {}) != got["match"]:
        return {"state": "unsaved"}
    rules = rules if isinstance(rules, list) else []
    trip, pending = got["items"], False
    if not got["verdicts"] and any(patterns.vals(r.get("verdict")) for r in rules if isinstance(r, dict)):
        pending = True  # the saved rules did not ask the source's verdict: it is asked once, in the background, and kept
        with _lock:
            start = title not in _verdicting
            _verdicting.add(title)
        if start:
            def ask():
                try:
                    vs = waits({**saved, "rules": rules}, [it for it, _, _ in trip])
                    with _lock:
                        if _found.get(title) is got:
                            _found[title] = {**got, "items": [(it, ev, vs.get(it["id"])) for it, ev, _ in trip], "verdicts": True}
                finally:
                    with _lock:
                        _verdicting.discard(title)
            threading.Thread(target=ask, daemon=True).start()
    old, new, now = compile_rules(saved.get("rules")), compile_rules(rules), time.time()
    acomp = attention._compiled()
    out = []
    for it, ev, v in trip:
        a, ai = place(saved, it, ev, v, old, now)
        b, bi = place({**saved, "rules": rules}, it, ev, v, new, now)
        at = attention._attn("lists", item("p", saved, it, ev, v, b or "", None), acomp, now) if acomp else None
        out.append({"rid": it["id"], "key": it.get("key") or "", "title": it.get("title") or "", "url": it.get("url") or "", "src": it.get("src"),
                    "from": a, "to": b, "rule": bi, "was_rule": ai, "attn": (at or {}).get("action")})
    res = {"state": "ok", "ts": got["ts"], "items": out, "pending": pending}
    if draft:  # the lists' feed as it would be under these rules: the page shows it on the board until the editor closes
        res["feed"] = _draft(saved, rules, trip)
    return res


def _draft(saved, rules, trip):
    """The snapshot with the saved list's items placed again by the edited rules (every other list as it is)."""
    snap = snapshot()
    i = next((n for n, x in enumerate(lists()) if x["title"].strip() == saved["title"].strip()), None)
    if i is None:
        return snap
    gid = f"l{i}"
    mine = lambda g: g == gid or g.startswith(gid + ":")
    at = snap["groups"].index(gid) if gid in snap["groups"] else len(snap["groups"])  # the list's place among the others
    groups = [g for g in snap["groups"] if not mine(g)]
    groups.insert(at, gid)
    labels = {k: v for k, v in snap["labels"].items() if not mine(k)}
    labels[gid] = saved["title"].strip()
    named = {k: v for k, v in snap["named"].items() if not mine(k)}
    lst = {**saved, "rules": rules}
    placed = arrange(gid, lst, trip, compile_rules(rules), groups, labels, named)
    with _lock:
        placed = [_marked(x) for x in placed]
    items = [x for x in snap["items"] if not mine(x["group"])] + placed
    items.sort(key=lambda x: x.get("when") or "", reverse=True)
    items.sort(key=lambda x: groups.index(x["group"]) if x["group"] in groups else 99)
    return {**snap, "items": items, "groups": groups, "labels": labels, "named": named, "draft": gid}


def _marked(x):
    """An item as opened or not: fresh, real news not opened yet; an item whose action is to open it (opens) leaves the
    top once opened, until its next news (RAD-8). Called under _lock."""
    opened = _seen.get(x["id"]) == x["sig"]
    out = {**x, "fresh": bool(x.get("event")) and not opened}
    if x.get("opens") and x.get("urgent") and opened:
        out["urgent"] = False
    return out


_seen_n = [0]


def seen_version():
    """Changes with every item opened: what is on the Radar's top is decided again."""
    return _seen_n[0]


def seen(item_id, sig):
    """The item was opened: its news (sig) is not new any more."""
    _seen_n[0] += 1
    with _lock:
        if not _seen:
            _seen.update(_load().get("_seen", {}))
        _seen[item_id] = sig or ""
        st = _load()
        st["_seen"] = dict(_seen)
        _save(st)


def snapshot():
    with _lock:
        if not _seen:
            _seen.update(_load().get("_seen", {}))
        # new: real news not opened yet (as Jira news marks new comments); a place a rule gives is not news
        items = [_marked(x) for x in _state["items"]]
        return {"items": items, "groups": list(_state["groups"]), "presets": [x.get("preset") for x in lists() if x.get("preset")], "labels": dict(_state["labels"]),
                "named": dict(_state["named"]), "ts": _state["ts"], "errors": list(_state["errors"]), "enabled": enabled()}


def explain(query, limit=10):
    """Why the lists' items matching query (a key or a part of the title) are where they are: the list, the pill or the
    tiles, the rule that placed it, the source's verdict and its reasons, the news."""
    q = (query or "").strip().lower()
    snap, out = snapshot(), []
    for it in snap["items"]:
        if q and q not in (it.get("key") or "").lower() and q not in (it.get("title") or "").lower():
            continue
        out.append({"key": it["key"], "title": it["title"], "url": it["url"], "where_shown": "the tiles" if it["urgent"] else snap["labels"].get(it["group"], it["group"]),
                    "why": it.get("why")})
        if len(out) >= limit:
            break
    return out or [{"not_found": query, "note": "no item of a list matches; the lists show only what has news or what a rule places"}]


def refresh_soon():
    _force.set()
    FEED.refresh_soon()


def _attn_view(it):
    """How an item of a list looks to the rules for all lists (attention rules): state is the source's verdict ("me" when
    it waits for me, as Jira news and GitHub issues named it), else its news."""
    v = it.get("verdict")
    return {"where": it.get("where") or "", "who": it.get("who"), "key": it.get("key"), "text": f"{it.get('title') or ''} {it.get('sub') or ''}",
            "state": "me" if v == "waits" else (v or it.get("event") or ""), "ts": attention.epoch(it.get("when"))}


def _attn_names(it):
    """A rule for the list's title, or for the feed a preset list replaced, applies to the list's items."""
    return [(it.get("why") or {}).get("list") or ""] + {"jira": ["questions"], "issue": ["issues"]}.get(it.get("kind"), [])


FEED = feed.register(feed.Feed("lists", poll=lambda: poll(), enabled=lambda: enabled(), snapshot=lambda: snapshot(),
                               rules=lambda: {"interval": interval()}, interval=DEFAULT_INTERVAL, minimum=60, generic=True,
                               on_refresh=_force.set))
attention.register("lists", _attn_view)  # after the feed: its generic view is replaced by this one
attention.aliases("lists", _attn_names)
