"""Task picker: groups of tasks from the issue trackers (Jira, GitHub issues, Linear), shown in the Tasks window.

A group: {"source": "jira" | "github" | "linear", "instance": name or host (Jira, Linear; empty = the first one),
"show": "mine" | "sprint" | "project" | "following" | "created" | "custom", "board" (Jira sprint), "team" (Linear cycle),
"project" (GitHub: a GitHub project, owner/number; "sprint" is its current iteration, "project" its items as "view", a
view's number, and the query show them),
"scope" (GitHub: e.g. "org:my-org" or "repo:me/app"), "query" (custom: JQL or a GitHub search), "title", "limit",
"exclude_previous", "model", "effort"}. What each tracker can show is in SHOWS. An older group, {"jira", "jql",
"board"?}, reads as Jira "custom" (or "sprint" with its board).

Every task: {src, key, url, summary, status, category (new | indeterminate | done, as Jira's), type, updated} and,
for GitHub, repo (owner/name) and slug (issue-N, for folder and branch names).
"""
import threading, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor

from ..settings import config as cfgmod
from ..settings import confgate
from ..services import connections
from . import objects

TTL = 90
_cache = {"ts": 0, "data": None, "cfg": None}
_lock = threading.Lock()
SHOWS = {"jira": ["mine", "sprint", "following", "created", "custom"],
         "github": ["mine", "sprint", "project", "following", "created", "custom"],
         "linear": ["mine", "sprint", "following", "created"]}
JIRA_JQL = {"mine": "assignee = currentUser() AND resolution = Unresolved ORDER BY updated DESC",
            "following": "watcher = currentUser() AND resolution = Unresolved ORDER BY updated DESC",
            "created": "reporter = currentUser() AND resolution = Unresolved ORDER BY updated DESC",
            "sprint": "assignee = currentUser() ORDER BY status, key"}
GH_QUERY = {"mine": "is:issue is:open assignee:@me", "following": "is:issue is:open involves:@me", "created": "is:issue is:open author:@me"}


def normalize(g):
    """A group in the current shape (an older Jira group is read, not rewritten)."""
    if g.get("source"):
        return g
    return {**g, "source": "jira", "instance": g.get("jira"), "show": "sprint" if g.get("board") else "custom", "query": g.get("jql")}


def label(g):
    """A short name of a group for errors."""
    t = g.get("title")
    if t:
        return (t.get("en") or next(iter(t.values()))) if isinstance(t, dict) else t
    g = normalize(g)
    return f"{g['source']} {g.get('show')}"


# ---------------------------------------------------------------- Jira

def _jira_items(inst, jql, limit):
    return [{"src": "jira", "key": o["key"], "url": o["url"], "summary": o["title"], "status": o["status"] or None,
             "category": o["category"], "type": o["type"], "updated": o["updated"]} for o in objects.jira.query(inst, jql, limit)]


def _active_sprint(inst, board):
    sprints = connections.jira.get(inst, f"/rest/agile/1.0/board/{board}/sprint?state=active").get("values", [])
    return max(sprints, key=lambda s: s.get("endDate", "")) if sprints else None


def _jira(g, limit):
    inst = cfgmod.jira_named(g["instance"]) if g.get("instance") else (cfgmod.sources("jira") or [None])[0]
    if not inst:
        raise RuntimeError("no Jira instance")
    show = g.get("show") or "mine"
    jql = (g.get("query") or "").strip() or JIRA_JQL.get(show) or JIRA_JQL["mine"]
    if show == "sprint":
        if not g.get("board"):
            raise RuntimeError("a sprint group needs a board")
        url = f"{inst['url'].rstrip('/')}/secure/RapidBoard.jspa?rapidView={g['board']}"
        sp = _active_sprint(inst, g["board"])
        if not sp:
            return {"url": url, "sprint": "—", "issues": []}
        order = ""
        if " ORDER BY " in jql.upper():
            i = jql.upper().index(" ORDER BY ")
            jql, order = jql[:i], jql[i:]
        return {"url": url, "sprint": sp.get("name") or "", "issues": _jira_items(inst, f"sprint = {sp['id']} AND ({jql}){order}", limit)}
    return {"url": None, "issues": _jira_items(inst, jql, limit), "where": cfgmod.inst_id(inst)}


# ---------------------------------------------------------------- GitHub

PROJECT_MINE = "assignee:@me is:open"  # a project group's items when it names neither a view nor a filter


def _github_project(g, limit):
    """A GitHub project's items: its current iteration ("sprint": mine, or as the query says), or as a view and a query
    show them ("project"). GitHub filters them (ghprojects); drafts have no repository to work in, so they are left out.
    A task's category comes from the order of the Status field's options: the first is new, the last (or a closed item)
    done, the others in progress."""
    from . import ghprojects
    q = (g.get("query") or "").strip()
    if g.get("show") == "sprint":
        q = "iteration:@current " + (q or "assignee:@me")
    elif not q and not g.get("view"):
        q = PROJECT_MINE
    p = ghprojects.items(g.get("project") or "", view=g.get("view") if g.get("show") == "project" else None, query=q, limit=min(limit, 50))
    opts = p["status"]["options"]
    def category(st, state):
        if state in ("CLOSED", "MERGED") or (opts and st == opts[-1]):
            return "done"
        return "new" if not st or (opts and st == opts[0]) else "indeterminate"
    out = []
    for it in p["items"]:
        c = it["content"]
        if it["type"] == "DRAFT_ISSUE" or not c.get("url"):
            continue
        repo = c.get("repository") or {}
        out.append({"src": "github", "key": f"{repo.get('name')}#{c.get('number')}", "url": c["url"], "summary": c.get("title") or "",
                    "status": it["status"] or (c.get("state") or "").title(), "category": category(it["status"], c.get("state")),
                    "type": "PR" if it["type"] == "PULL_REQUEST" else "", "updated": c.get("updatedAt"),
                    "repo": repo.get("nameWithOwner"), "slug": f"issue-{c.get('number')}"})
    return {"url": p["url"], "sprint": (p.get("current") or "—") if g.get("show") == "sprint" else None, "issues": out,
            "where": p["title"] or f"{p['owner']}/{p['number']}"}


def _github(g, limit):
    if g.get("show") in ("sprint", "project"):
        return _github_project(g, limit)
    if not connections.github.cli():
        raise RuntimeError("GitHub (gh) is not set up")
    show = g.get("show") or "mine"
    q = (g.get("query") or "").strip() if show == "custom" else GH_QUERY.get(show, GH_QUERY["mine"])
    if "is:issue" not in q:
        q = "is:issue " + q
    q = " ".join(filter(None, [q, (g.get("scope") or "").strip(), "archived:false sort:updated-desc"]))
    out = [{"src": "github", "key": o["key"], "url": o["url"], "summary": o["title"], "status": o["status"], "category": o["category"],
            "type": o["type"], "updated": o["updated"], "repo": o["where"], "slug": "issue-" + o["key"].rsplit("#", 1)[1]}
           for o in objects.github.query(q, limit)]
    return {"url": None, "issues": out, "where": "GitHub"}


# ---------------------------------------------------------------- Linear

def _linear(g, limit):
    from . import linear
    ws = linear.workspaces()
    w = next((x for x in ws if g.get("instance") in (None, "", x.get("name"))), ws[0] if ws else None)
    if not w:
        raise RuntimeError("no Linear workspace")
    show = g.get("show") or "mine"
    open_only = {"state": {"type": {"nin": ["completed", "canceled"]}}}
    f = {"mine": {"assignee": {"isMe": {"eq": True}}, **open_only}, "following": {"subscribers": {"isMe": {"eq": True}}, **open_only},
         "created": {"creator": {"isMe": {"eq": True}}, **open_only}}.get(show)
    if show == "sprint":
        if not g.get("team"):
            raise RuntimeError("a cycle group needs a team")
        f = {"cycle": {"isActive": {"eq": True}}, "team": {"key": {"eq": g["team"]}}}
    out = [{"src": "linear", "key": o["key"], "url": o["url"], "summary": o["title"], "status": o["status"] or None,
            "category": o["category"], "type": o["type"], "updated": o["updated"]}
           for o in objects.linear.query(w, filt=f or {"assignee": {"isMe": {"eq": True}}, **open_only}, limit=limit)]
    return {"url": None, "issues": out, "where": w.get("name") or "Linear"}


ADAPTERS = {"jira": _jira, "github": _github, "linear": _linear}


def _fill(titles, sprint):
    out = {k: v.replace("{sprint}", sprint) for k, v in titles.items()}
    return out[""] if list(out) == [""] else out


def _group(g0):
    g = normalize(g0)
    got = ADAPTERS[g["source"]](g, g.get("limit", 100))
    title = g.get("title")
    if title:
        titles = title if isinstance(title, dict) else {"": title}  # {"ru": ..., "en": ...} or a plain string
        title = _fill(titles, got.get("sprint") or "")
    return {"title": title, "auto": None if title else {"source": g["source"], "show": g.get("show"), "where": got.get("where"),
                                                      "sprint": got.get("sprint"), "board": g.get("board"), "team": g.get("team")},
            "url": got.get("url"), "issues": got["issues"], "exclude_previous": g.get("exclude_previous"),
            "model": g.get("model"), "effort": g.get("effort")}


def _collect():
    groups_cfg = cfgmod.get()["picker"]
    res = {"groups": [], "errors": []}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(_group, g) for g in groups_cfg]
    seen = set()
    for g, f in zip(groups_cfg, futs):
        try:
            grp = f.result()
        except Exception as e:
            res["errors"].append(f"{label(g)}: {cfgmod.err_text(e)}")
            continue
        if grp.pop("exclude_previous"):
            grp["issues"] = [i for i in grp["issues"] if (i["src"], i["key"]) not in seen]
        seen |= {(i["src"], i["key"]) for i in grp["issues"]}
        res["groups"].append(grp)
    return res


def available():
    """The trackers a group can read, for Settings: each Jira instance, GitHub (through gh), each Linear workspace."""
    from . import linear
    out = [{"source": "jira", "instance": cfgmod.inst_id(j), "label": cfgmod.inst_id(j)} for j in cfgmod.sources("jira")]
    if connections.github.cli():
        out.append({"source": "github", "instance": "", "label": "GitHub"})
    out += [{"source": "linear", "instance": w.get("name") or "", "label": "Linear" + (" · " + w["name"] if w.get("name") else "")}
            for w in linear.workspaces()]
    return out


def preview(g, n=5):
    """What a group shows now, for Settings: how many tasks and the first few."""
    r = _group(g)
    return {"count": len(r["issues"]), "issues": [{"key": i["key"], "summary": i["summary"], "status": i["status"]} for i in r["issues"][:n]],
            "auto": r["auto"], "url": r["url"], "title": r["title"]}


def boards(instance, q=""):
    """Jira boards whose name has q, for choosing a sprint's board by name."""
    inst = cfgmod.jira_named(instance) if instance else (cfgmod.sources("jira") or [None])[0]
    if not inst:
        return []
    d = connections.jira.get(inst, "/rest/agile/1.0/board?" + urllib.parse.urlencode({"maxResults": 30, **({"name": q} if q else {})}))
    return [{"id": b["id"], "name": b.get("name") or str(b["id"])} for b in d.get("values", [])]


def teams(instance):
    """Linear teams of a workspace, for choosing a cycle's team."""
    from . import linear
    ws = linear.workspaces()
    w = next((x for x in ws if instance in (None, "", x.get("name"))), ws[0] if ws else None)
    if not w:
        return []
    d = connections.linear.call(cfgmod.secret(w.get("api_key")), "{ teams { nodes { key name } } }")
    return [{"key": t["key"], "name": t["name"]} for t in d["teams"]["nodes"]]


@confgate.check
def validate(cfg):
    """Problems of the picker groups, as confgate.validate reports them."""
    out = []
    for i, g in enumerate(cfg.get("picker") or [] if isinstance(cfg.get("picker"), list) else []):
        p = f"picker[{i}]"
        if not isinstance(g, dict):
            out.append({"path": p, "problem": "a group is an object"})
            continue
        n = normalize(g)
        if n["source"] not in SHOWS:
            out.append({"path": p + ".source", "problem": "one of " + ", ".join(SHOWS)})
            continue
        if n.get("show") not in SHOWS[n["source"]]:
            out.append({"path": p + ".show", "problem": f"{n['source']} shows one of " + ", ".join(SHOWS[n["source"]])})
        if n.get("show") == "custom" and not (n.get("query") or "").strip():
            out.append({"path": p + ".query", "problem": "a custom group needs its query"})
        if n["source"] == "github" and n.get("show") in ("sprint", "project"):
            from . import ghprojects
            if not ghprojects.ref(n.get("project") or ""):
                out.append({"path": p + ".project", "problem": "a GitHub project group needs its project: owner/number or the project's URL"})
        elif n.get("show") == "sprint" and not (n.get("board") if n["source"] == "jira" else n.get("team")):
            out.append({"path": p, "problem": "a sprint group needs " + ("a board" if n["source"] == "jira" else "a team")})
    return out


def my_tasks(force=False):
    cfg = cfgmod.get()["picker"]
    with _lock:
        if not force and _cache["data"] and _cache["cfg"] == cfg and time.time() - _cache["ts"] < TTL:
            return _cache["data"]
    data = _collect()
    with _lock:
        _cache.update(ts=time.time(), data=data, cfg=cfg)
    return data
