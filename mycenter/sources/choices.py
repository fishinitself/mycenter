"""Criteria the user has already prepared in each connected source, to reuse instead of writing a query again: Jira's
favourite filters and boards, GitHub's repositories, projects and their views, Slack's channels, Linear's saved
views, projects and teams. Each is offered as
what a list's "match" (and, for an issue tracker, a Tasks group) would hold, so picking one is enough.

An item: {source, instance, kind, name, detail, match, group?}. A source that cannot answer adds {source, instance,
error} to "errors" and the others still answer."""
import re, urllib.parse

from ..settings import config as cfgmod
from ..services import connections
from . import objects

BOARDS_MAX = 8  # boards of the projects the user works in: each needs a call of its own for its filter


def _jira(out, errors):
    for inst in cfgmod.sources("jira"):
        name = cfgmod.inst_id(inst)
        try:
            for f in connections.jira.get(inst, "/rest/api/2/filter/favourite"):
                if isinstance(f, dict) and f.get("id"):
                    q = f"filter = {f['id']}"
                    out.append({"source": "jira", "instance": name, "kind": "filter", "name": f.get("name") or str(f["id"]),
                                "detail": f.get("jql") or "", "match": {"jira": q, "jira_instance": name},
                                "group": {"source": "jira", "instance": name, "show": "custom", "title": f.get("name") or "", "query": q}})
        except Exception as e:
            errors.append({"source": "jira", "instance": name, "error": cfgmod.err_text(e)})
            continue
        try:
            _jira_boards(inst, name, out)
        except Exception as e:  # Jira without Jira Software has no boards: the filters still count
            errors.append({"source": "jira", "instance": name, "kind": "board", "error": cfgmod.err_text(e)})


def _sprint_field(inst):
    """The id of the Sprint field (Jira Software's custom field: its id differs per instance), or None."""
    for f in connections.jira.get(inst, "/rest/api/2/field"):
        if ((f.get("schema") or {}).get("custom") or "").endswith(":gh-sprint"):
            return f["id"]
    return None


def _board_ids(sprints):
    """The boards of an issue's sprints: Cloud gives objects with boardId, Server a text with rapidViewId=N."""
    out = []
    for sp in sprints if isinstance(sprints, list) else []:
        if isinstance(sp, dict) and (sp.get("boardId") or sp.get("rapidViewId")):
            out.append(int(sp.get("boardId") or sp.get("rapidViewId")))
        elif isinstance(sp, str):
            out += [int(x) for x in re.findall(r"rapidViewId=(\d+)", sp)]
    return out


def _jira_boards(inst, name, out):
    """The boards the user works on: those of the sprints of their latest issues (a board can span several projects,
    so the sprints find it where its projects do not), then the boards of those issues' projects (kanban boards
    have no sprints). Jira has no "my boards", and all boards can be thousands. A board's list is its filter; a scrum
    board's Tasks group is its active sprint."""
    sf = _sprint_field(inst)
    issues = objects.jira.query(inst, "assignee = currentUser() OR reporter = currentUser() ORDER BY updated DESC", 50, extra=[sf])
    ids = list(dict.fromkeys(b for o in issues for b in _board_ids((o["raw"].get("fields") or {}).get(sf)))) if sf else []
    boards = [connections.jira.get(inst, f"/rest/agile/1.0/board/{b}") for b in ids[:BOARDS_MAX]]
    projects = list(dict.fromkeys(o["key"].rsplit("-", 1)[0] for o in issues))  # an issue's key starts with its project's
    for p in [x for x in projects if x][:4]:
        if len(boards) >= BOARDS_MAX:
            break
        d = connections.jira.get(inst, "/rest/agile/1.0/board?" + urllib.parse.urlencode({"projectKeyOrId": p, "maxResults": 5}))
        boards += [dict(b, project=p) for b in d.get("values") or [] if b.get("id") not in {x.get("id") for x in boards}]
    for b in boards[:BOARDS_MAX]:
        conf = connections.jira.get(inst, f"/rest/agile/1.0/board/{b['id']}/configuration")
        fid = (conf.get("filter") or {}).get("id")
        if not fid:
            continue
        q = f"filter = {fid}"
        scrum = b.get("type") == "scrum"
        where = b.get("project") or ((b.get("location") or {}).get("projectKey")) or ""
        out.append({"source": "jira", "instance": name, "kind": "board", "name": b.get("name") or str(b["id"]),
                    "detail": " · ".join(x for x in (b.get("type") or "board", where) if x), "match": {"jira": q, "jira_instance": name},
                    "group": {"source": "jira", "instance": name, "show": "sprint", "board": b["id"], "title": b.get("name") or ""}
                    if scrum else {"source": "jira", "instance": name, "show": "custom", "title": b.get("name") or "", "query": q}})


GH_REPOS = """{ viewer { repositories(first: 15, orderBy: {field: PUSHED_AT, direction: DESC},
  ownerAffiliations: [OWNER, COLLABORATOR, ORGANIZATION_MEMBER]) { nodes { nameWithOwner description isArchived } } } }"""
def _github(out, errors):
    if not connections.github.cli():
        return
    gql = lambda q: connections.github.graphql(q)["viewer"]
    try:
        for r in (gql(GH_REPOS).get("repositories") or {}).get("nodes") or []:
            if r and not r.get("isArchived"):
                out.append({"source": "github", "instance": "", "kind": "repository", "name": r["nameWithOwner"],
                            "detail": r.get("description") or "", "match": {"github": f"repo:{r['nameWithOwner']} is:open"}})
    except Exception as e:
        errors.append({"source": "github", "instance": "", "error": cfgmod.err_text(e)})
        return
    from . import ghprojects
    try:  # projects need gh's read:project scope; the repositories count without them
        projects = ghprojects.mine()
    except Exception as e:
        errors.append({"source": "github", "instance": "", "kind": "project", "error": cfgmod.err_text(e)})
        return
    for p in projects:  # a project, then its saved views (each with its filter): the list follows the view
        ref, name = f"{p['owner']}/{p['number']}", p["title"] or f"{p['owner']}/{p['number']}"
        try:
            _, vs, iterates = ghprojects.views(p["owner"], p["number"])
        except Exception as e:
            errors.append({"source": "github", "instance": ref, "kind": "view", "error": cfgmod.err_text(e)})
            vs, iterates = [], False
        # a Tasks group: my items of its current iteration (like a Jira sprint) when it has iterations, else my open items
        out.append({"source": "github", "instance": "", "kind": "project", "name": name,
                    "detail": f"{ref}, open items" + (", with iterations" if iterates else ""),
                    "match": {"github_project": ref, "github_project_query": "is:open"},
                    "group": {"source": "github", "show": "sprint" if iterates else "project", "project": ref,
                              "title": name + (" · {sprint}" if iterates else "")}})
        for v in vs:
            if (v.get("filter") or "").strip():  # a view without a filter is the whole project, offered above
                out.append({"source": "github", "instance": "", "kind": "view", "name": f"{name} · {v['name']}",
                            "detail": v["filter"], "match": {"github_project": ref, "github_project_view": v["number"]},
                            "group": {"source": "github", "show": "project", "project": ref, "view": v["number"], "title": f"{name} · {v['name']}"}})


def _slack(out, errors):
    """The channels the user is in (users.conversations, which needs the channels:read and groups:read scopes);
    without them Slack says missing_scope and a channel can still be typed as in:#name."""
    from . import slack as sl
    for w in sl.workspaces():
        name = w.get("name") or "Slack"
        try:
            d = connections.slack.call(cfgmod.secret(w.get("token")), "users.conversations", types="public_channel,private_channel",
                        exclude_archived="true", limit=200)
        except Exception as e:
            errors.append({"source": "slack", "instance": name, "error": cfgmod.err_text(e)})
            continue
        for c in d.get("channels") or []:
            if c.get("name"):
                out.append({"source": "slack", "instance": name, "kind": "channel", "name": "#" + c["name"],
                            "detail": ((c.get("purpose") or {}).get("value") or "")[:120], "match": {"slack": f"in:#{c['name']}"}})


LIN_GQL = """{ customViews(first: 50) { nodes { id name description modelName team { key } } }
  favorites(first: 50) { nodes { customView { id } project { id } } }
  projects(first: 30, filter: {state: {nin: ["completed", "canceled"]}}) { nodes { id name description } }
  teams(first: 20) { nodes { key name cyclesEnabled } } }"""
LIN_OPEN = {"state": {"type": {"nin": ["completed", "canceled"]}}}


def _linear(out, errors):
    """Saved views (the list follows the view as it changes in Linear), open projects and teams; the favourite ones
    first. A team's Tasks group is its active cycle."""
    from . import linear as ln
    for w in ln.workspaces():
        name = w.get("name") or ""
        try:
            d = connections.linear.call(cfgmod.secret(w.get("api_key")), LIN_GQL)
        except Exception as e:
            errors.append({"source": "linear", "instance": name, "error": cfgmod.err_text(e)})
            continue
        fav = {(f.get("customView") or f.get("project") or {}).get("id") for f in (d.get("favorites") or {}).get("nodes") or []}
        first = lambda nodes: sorted(nodes, key=lambda x: x.get("id") not in fav)
        on = {"linear_workspace": name} if name else {}
        for v in first((d.get("customViews") or {}).get("nodes") or []):
            if (v.get("modelName") or "Issue") == "Issue":
                out.append({"source": "linear", "instance": name, "kind": "view", "name": v.get("name") or v["id"],
                            "detail": v.get("description") or ((v.get("team") or {}).get("key") or ""), "match": {"linear_view": v["id"], **on}})
        for p in first((d.get("projects") or {}).get("nodes") or []):
            out.append({"source": "linear", "instance": name, "kind": "project", "name": p.get("name") or p["id"],
                        "detail": (p.get("description") or "")[:120], "match": {"linear_filter": {"project": {"id": {"eq": p["id"]}}, **LIN_OPEN}, **on}})
        for t in (d.get("teams") or {}).get("nodes") or []:
            item = {"source": "linear", "instance": name, "kind": "team", "name": t.get("name") or t["key"], "detail": t["key"],
                    "match": {"linear_filter": {"team": {"key": {"eq": t["key"]}}, **LIN_OPEN}, **on}}
            if t.get("cyclesEnabled"):
                item["group"] = {"source": "linear", "instance": name, "show": "sprint", "team": t["key"], "title": t.get("name") or t["key"]}
            out.append(item)


def _gitlab(out, errors):
    """The projects and groups of each connected GitLab that I am a member of, the most active first: each offered as
    a list of its open issues and one of its open merge requests (#214)."""
    import urllib.parse
    for c in cfgmod.sources("gitlab"):
        name = urllib.parse.urlsplit(connections.gitlab.base(c)).netloc
        try:
            projects = connections.gitlab.get(c, "/api/v4/projects?membership=true&order_by=last_activity_at&archived=false&simple=true&per_page=15") or []
            groups = connections.gitlab.get(c, "/api/v4/groups?min_access_level=10&order_by=name&per_page=10") or []
        except Exception as e:
            errors.append({"source": "gitlab", "instance": name, "error": cfgmod.err_text(e)})
            continue
        on = {"gitlab_instance": name} if len(cfgmod.sources("gitlab")) > 1 else {}
        for kind, rows, key in (("project", projects, "path_with_namespace"), ("group", groups, "full_path")):
            for r in rows:
                path = r.get(key) or ""
                for what, q in (("issues", ""), ("merge requests", "&type=merge_requests")):
                    out.append({"source": "gitlab", "instance": name, "kind": kind, "name": f"{path} · {what}",
                                "detail": (r.get("description") or "")[:120],
                                "match": {"gitlab": f"{kind}={urllib.parse.quote(path, safe='/')}{q}", **on}})


SOURCES = {"jira": _jira, "github": _github, "slack": _slack, "linear": _linear, "gitlab": _gitlab}  # MAIL-6: no mail folders or labels


def choices(only=None):
    """{items, errors} of the connected sources, or of one (only: one of SOURCES). Another source (mail among them:
    MAIL-6) answers {unsupported}, not an empty answer that reads as "the user has prepared nothing" (CFG-21)."""
    if only and only not in SOURCES:
        return {"items": [], "errors": [], "unsupported": f"{only} has no criteria to offer; choices come from: {', '.join(SOURCES)}"}
    out, errors = [], []
    for k, f in SOURCES.items():
        if not only or only == k:
            f(out, errors)
    res = {"items": out, "errors": errors}
    if not only:
        from . import lists
        res["presets"] = lists.presets()  # SRC-14: the board's own ready-made lists not there yet (My pull requests)
    return res
