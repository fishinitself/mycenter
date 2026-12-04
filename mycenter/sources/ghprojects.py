"""GitHub Projects (ProjectV2) through the gh CLI, the GitHub connection: a project's items as one of its saved views
or a filter shows them, with their Status and Iteration; the user's projects and their views, to pick from.

A project is "owner/number" (a user's or an organization's: fishinitself/1), or its URL. Filters are GitHub's own,
as in a view's filter bar (assignee:@me status:"In Progress" iteration:@current -label:bug ...): GitHub applies them
(items(query:)), so a list shows what the project shows. A view's filter is read at each poll, so the list follows
the view as it is changed in GitHub.

Reading projects needs the read:project scope of gh's token (gh auth refresh -s read:project). Every call goes into
the same GraphQL budget as the PR poll (5000 points an hour for all the user runs with gh), so items come 50 at a time
and with their last 3 comments only.
"""
import re

from ..services import connections

CONTENT = """number title url state updatedAt createdAt author{login} repository{nameWithOwner name}
  assignees(first:10){ nodes{ login } } comments(last:3){ totalCount nodes{ author{login} body createdAt url } }"""
ITEMS = """query($o:String!, $n:Int!, $q:String, $f:Int!){ repositoryOwner(login:$o){ ... on ProjectV2Owner { projectV2(number:$n){
  title url closed
  fields(first:30){ nodes{ ... on ProjectV2SingleSelectField { name options { name } }
                          ... on ProjectV2IterationField { name configuration { iterations { title startDate duration } } } } }
  items(first:$f, query:$q){ nodes{ id type isArchived updatedAt
    content{ ... on Issue { %s } ... on PullRequest { %s }
             ... on DraftIssue { title updatedAt createdAt creator{login} assignees(first:10){ nodes{ login } } } }
    fieldValues(first:20){ nodes{
      ... on ProjectV2ItemFieldSingleSelectValue { name field{ ... on ProjectV2FieldCommon { name } } }
      ... on ProjectV2ItemFieldIterationValue { title startDate duration field{ ... on ProjectV2FieldCommon { name } } } } } } } } } } }""" % (CONTENT, CONTENT)
VIEW = """query($o:String!, $n:Int!, $v:Int!){ repositoryOwner(login:$o){ ... on ProjectV2Owner { projectV2(number:$n){
  view(number:$v){ name filter } } } } }"""
VIEWS = """query($o:String!, $n:Int!){ repositoryOwner(login:$o){ ... on ProjectV2Owner { projectV2(number:$n){
  title views(first:20){ nodes{ number name filter layout } }
  fields(first:30){ nodes{ ... on ProjectV2IterationField { name } } } } } } }"""
MINE = """{ viewer { login projectsV2(first:20){ nodes{ number title url closed owner{ ... on User { login } ... on Organization { login } } } }
  organizations(first:10){ nodes{ login projectsV2(first:10, orderBy:{field:UPDATED_AT, direction:DESC}){ nodes{ number title url closed } } } } } }"""


def ref(s):
    """(owner, number) of "owner/number" or of a project's URL (github.com/users|orgs/<owner>/projects/<n>), else None."""
    s = (s or "").strip()
    m = re.search(r"github\.com/(?:users|orgs)/([\w.-]+)/projects/(\d+)", s) or re.fullmatch(r"@?([\w.-]+)/(\d+)", s)
    return (m.group(1), int(m.group(2))) if m else None


def _gql(query, **v):
    try:
        return connections.github.graphql(query, **v)
    except RuntimeError as e:
        if "read:project" in str(e) or "required scopes" in str(e):
            raise RuntimeError("gh: reading projects needs the read:project scope: gh auth refresh -s read:project")
        raise


def _project(d):
    p = ((d.get("repositoryOwner") or {}).get("projectV2"))
    if not p:
        raise RuntimeError("GitHub: no such project, or no access to it")
    return p


def view_filter(owner, number, view):
    v = _project(_gql(VIEW, o=owner, n=number, v=int(view))).get("view")
    if not v:
        raise RuntimeError(f"GitHub: project {owner}/{number} has no view {view}")
    return v.get("filter") or ""


def status_field(fields):
    """The project's status field: the single-select field named Status, else the first single-select field."""
    sel = [f for f in fields if f and "options" in f]
    return next((f for f in sel if (f.get("name") or "").lower() == "status"), sel[0] if sel else None)


def iteration_field(fields):
    return next((f for f in fields if f and "configuration" in f), None)


def items(project, view=None, query=None, limit=50):
    """{title, url, filter, status: {name, options}, iteration, items} of a project, its items as the view's filter (when
    view is given) and the query show them. Each item: {id, type (ISSUE, PULL_REQUEST, DRAFT_ISSUE), status, iteration,
    content (the issue or PR as GitHub's search gives it; a draft's title, dates, creator and assignees)}."""
    r = ref(project)
    if not r:
        raise RuntimeError(f"GitHub: {project!r} is not a project (owner/number, or its URL)")
    owner, number = r
    flt = " ".join(x for x in ((view_filter(owner, number, view) if view else ""), (query or "").strip()) if x)
    p = _project(_gql(ITEMS, o=owner, n=number, q=flt or None, f=max(1, min(int(limit or 50), 50))))
    fields = (p.get("fields") or {}).get("nodes") or []
    sf, itf = status_field(fields), iteration_field(fields)
    out = []
    for it in (p.get("items") or {}).get("nodes") or []:
        if not it or it.get("isArchived"):
            continue
        vals = (it.get("fieldValues") or {}).get("nodes") or []
        by = {((v.get("field") or {}).get("name") or ""): v for v in vals if v}
        st = by.get((sf or {}).get("name") or "", {}).get("name") if sf else None
        itv = by.get((itf or {}).get("name") or "") if itf else None
        out.append({"id": it["id"], "type": it.get("type"), "status": st or "", "content": it.get("content") or {},
                    "iteration": {k: itv.get(k) for k in ("title", "startDate", "duration")} if itv else None})
    return {"title": p.get("title") or "", "url": p.get("url") or "", "filter": flt, "owner": owner, "number": number,
            "status": {"name": (sf or {}).get("name"), "options": [o["name"] for o in (sf or {}).get("options") or []]},
            "iteration": (itf or {}).get("name"), "current": current_iteration(itf), "items": out}


def current_iteration(field, today=None):
    """The iteration running today of a project's iteration field (by its start and length in days), or None."""
    import datetime as dt
    today = today or dt.date.today()
    for it in ((field or {}).get("configuration") or {}).get("iterations") or []:
        try:
            start = dt.date.fromisoformat(it["startDate"])
        except (KeyError, TypeError, ValueError):
            continue
        if start <= today < start + dt.timedelta(days=int(it.get("duration") or 0)):
            return it.get("title")
    return None


def views(owner, number):
    """(title, [view], whether it has an iteration field) of a project."""
    p = _project(_gql(VIEWS, o=owner, n=int(number)))
    iterates = any(f and f.get("name") for f in (p.get("fields") or {}).get("nodes") or [])
    return p.get("title") or "", [v for v in (p.get("views") or {}).get("nodes") or [] if v], iterates


def mine():
    """The projects of the user and of their organizations, open ones only: [{owner, number, title, url}]."""
    d = _gql(MINE).get("viewer") or {}
    out = [{"owner": (p.get("owner") or {}).get("login") or d.get("login"), "number": p["number"], "title": p.get("title") or "", "url": p.get("url")}
           for p in (d.get("projectsV2") or {}).get("nodes") or [] if p and not p.get("closed")]
    for org in (d.get("organizations") or {}).get("nodes") or []:
        out += [{"owner": org["login"], "number": p["number"], "title": p.get("title") or "", "url": p.get("url")}
                for p in (org.get("projectsV2") or {}).get("nodes") or [] if p and not p.get("closed")]
    seen, uniq = set(), []
    for p in out:
        k = (p["owner"], p["number"])
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq
