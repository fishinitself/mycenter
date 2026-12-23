"""Object sources (rules.md, Sources: SRC-3, SRC-7, SRC-9): what uses a connection to find objects, and gives them in
one form to every consumer (the Tasks window, the lists, ...). A consumer builds its own items from these objects.

An object: {id, kind, key, title, url, where, status, category, type, assignee, author, created, updated, comments,
last: {who, text, when, url} | None, raw, inst}. `id` names the connection ("jira@host:KEY"), since two Jiras may have
the same key. Kinds move here one at a time (gap G12)."""
import abc, re, urllib.parse

from ..settings import config as cfgmod
from ..services import connections


def adf_text(node):
    """The text of an Atlassian document (Jira Cloud comments)."""
    if isinstance(node, dict):
        return (node.get("text") or "") + " ".join(adf_text(c) for c in node.get("content") or [])
    return ""


def jira_plain(s):
    """Jira's wiki markup as plain text."""
    return " ".join(re.sub(r"\[~[^\]]*\]|\{[a-z]+(:[^}]*)?\}|<[^>]+>|[*_`#>]+", " ", s or "").split())


class IssueSource(abc.ABC):
    """What every source of issues gives: query (the source's own way to ask: JQL, GitHub's search, a Linear filter)
    returns objects in the form above; issue turns one raw issue into that form."""
    kind = ""

    @abc.abstractmethod
    def query(self, *a, **kw):
        """[object] the source finds."""

    @abc.abstractmethod
    def issue(self, *a):
        """One raw issue in the form above."""

class JiraIssues(IssueSource):
    kind = "jira"
    FIELDS = "summary,status,issuetype,updated,created,assignee,reporter"

    def query(self, inst, jql, limit=100, conversation=False, extra=(), lenient=False):
        """The issues a JQL finds; with conversation, also their comments (count and the last one). Extra fields (an
        instance's custom field, such as its sprints) are in the object's raw issue. lenient: a key in the JQL that
        does not exist is no error."""
        fields = ",".join([self.FIELDS] + (["comment"] if conversation else []) + [f for f in extra if f])
        return [self.issue(inst, i) for i in connections.jira.search(inst, jql, fields, limit, **({"lenient": True} if lenient else {}))]

    def issue(self, inst, i):
        f, base = i.get("fields") or {}, inst["url"].rstrip("/")
        url = f"{base}/browse/{i['key']}"
        cm = f.get("comment")
        last = ((cm or {}).get("comments") or [None])[-1]
        body = (last or {}).get("body") or ""
        if isinstance(body, dict):  # Jira Cloud: a document (ADF), not text
            body = adf_text(body)
        status = f.get("status") or {}
        host = urllib.parse.urlsplit(base).hostname or base
        return {"id": f"jira@{host}:{i['key']}", "kind": "issue", "key": i["key"], "title": f.get("summary") or "", "url": url,
                "where": cfgmod.inst_id(inst), "status": status.get("name") or "",
                "category": (status.get("statusCategory") or {}).get("key"), "type": (f.get("issuetype") or {}).get("name"),
                "assignee": connections.jira.user_id(f.get("assignee")) or None,
                "author": connections.jira.user_id(f.get("reporter")) or None,
                "created": f.get("created"), "updated": f.get("updated"),
                "comments": None if cm is None else cm.get("total", len(cm.get("comments") or [])),
                "last": {"who": (last.get("author") or {}).get("displayName") or "", "text": jira_plain(body)[:300],
                         "when": last.get("created"), "url": f"{url}?focusedCommentId={last.get('id')}"} if last else None,
                "raw": i, "inst": inst}


class GitHubIssues(IssueSource):
    """Issues and pull requests GitHub's search finds."""
    kind = "github"
    FIELDS = ("__typename number title url updatedAt createdAt state author{login} repository{nameWithOwner name} "
              "labels(first:3){ nodes{ name } } assignees(first:10){ nodes{ login } }")
    CONVERSATION = " comments(last:5){ totalCount nodes{ author{login} body createdAt url } }"

    def query(self, q, limit=100, conversation=False):
        """What a GitHub search finds (q as GitHub's search writes it); with conversation, also the comments."""
        f = self.FIELDS + (self.CONVERSATION if conversation else "")
        gql = ("query($q:String!, $n:Int!){ search(query:$q, type:ISSUE, first:$n){ nodes{ "
               f"... on Issue {{ {f} }} ... on PullRequest {{ {f} }} }} }} }}")
        nodes = connections.github.graphql(gql, q=q, n=min(limit, 100)).get("search", {}).get("nodes") or []
        return [self.issue(n) for n in nodes if n and n.get("url")]

    def issue(self, n):
        repo, cm = n["repository"], n.get("comments")
        last = ((cm or {}).get("nodes") or [None])[-1]
        people = [x["login"] for x in (n.get("assignees") or {}).get("nodes") or [] if x]
        return {"id": f"github:{repo['nameWithOwner']}#{n['number']}", "kind": "pr" if n.get("__typename") == "PullRequest" else "issue",
                "key": f"{repo['name']}#{n['number']}", "title": n.get("title") or "", "url": n["url"], "where": repo["nameWithOwner"],
                "status": (n.get("state") or "").title(), "category": "new" if n.get("state") == "OPEN" else "done",
                "type": ", ".join(x["name"] for x in (n.get("labels") or {}).get("nodes") or []),
                "assignee": people[0] if people else None, "author": (n.get("author") or {}).get("login"),
                "created": n.get("createdAt"), "updated": n.get("updatedAt"),
                "comments": None if cm is None else cm.get("totalCount", 0),
                "last": {"who": (last.get("author") or {}).get("login") or "", "text": jira_plain(last.get("body"))[:300],
                         "when": last.get("createdAt"), "url": last.get("url")} if last else None,
                "raw": n, "inst": None}


class LinearIssues(IssueSource):
    """Issues of a Linear workspace: by a filter (Linear's IssueFilter), a saved view, or a text search (within the
    view or the filter when one is given)."""
    kind = "linear"
    STATE = {"backlog": "new", "unstarted": "new", "triage": "new", "started": "indeterminate", "completed": "done", "canceled": "done"}
    FIELDS = ("identifier title url createdAt updatedAt state { name type } team { key } labels(first: 3) { nodes { name } } "
              "assignee { name } creator { name }")
    CONVERSATION = " comments(last: 1) { nodes { body createdAt url user { name } } }"
    SEARCH = "query($t: String!, $n: Int, $f: IssueFilter) { searchIssues(term: $t, first: $n, filter: $f) { nodes { %s } } }"
    FILTER = "query($n: Int, $f: IssueFilter) { r: issues(first: $n, filter: $f, orderBy: updatedAt) { nodes { %s } } }"
    VIEW = "query($id: String!, $n: Int) { v: customView(id: $id) { r: issues(first: $n, orderBy: updatedAt) { nodes { %s } } } }"
    VIEW_FILTER = "query($id: String!) { v: customView(id: $id) { filterData } }"

    def query(self, w, filt=None, text=None, view=None, limit=30, conversation=False):
        """The issues of workspace w (its config) a filter, a view or a text search finds."""
        call, key, n = connections.linear.call, cfgmod.secret(w.get("api_key")), min(int(limit), 100)
        f = self.FIELDS + (self.CONVERSATION if conversation else "")
        if view and not text:
            nodes = (((call(key, self.VIEW % f, {"id": view, "n": n}).get("v") or {}).get("r") or {}).get("nodes")) or []
        elif text:
            if view:  # the words search within the view: its filter as it is now in Linear
                filt = (call(key, self.VIEW_FILTER, {"id": view}).get("v") or {}).get("filterData") or None
            nodes = ((call(key, self.SEARCH % f, {"t": text, "n": n, "f": filt}).get("searchIssues") or {}).get("nodes")) or []
        else:
            nodes = ((call(key, self.FILTER % f, {"n": n, "f": filt}).get("r") or {}).get("nodes")) or []
        return [self.issue(w, i) for i in nodes]

    def issue(self, w, i):
        st, cm = i.get("state") or {}, i.get("comments")
        last = ((cm or {}).get("nodes") or [None])[-1]
        return {"id": f"linear@{w.get('name') or 'Linear'}:{i['identifier']}", "kind": "issue", "key": i["identifier"],
                "title": i.get("title") or "", "url": i["url"], "where": w.get("name") or (i.get("team") or {}).get("key") or "Linear",
                "status": st.get("name") or "", "category": self.STATE.get(st.get("type"), "new"),
                "type": ", ".join(x["name"] for x in (i.get("labels") or {}).get("nodes") or []),
                "assignee": (i.get("assignee") or {}).get("name"), "author": (i.get("creator") or {}).get("name"),
                "created": i.get("createdAt"), "updated": i.get("updatedAt"), "comments": None,  # Linear gives no count
                "last": {"who": (last.get("user") or {}).get("name") or "", "text": jira_plain(last.get("body"))[:300],
                         "when": last.get("createdAt"), "url": last.get("url")} if last else None,
                "raw": i, "inst": w}


class PullRequests:
    """Open pull requests, as each service's search gives them: the facts mycenter/sources/prs.py builds its cards and the
    turn from (reviews, checks, threads, merge state), so not the issue form above."""
    kind = "pulls"
    GITHUB = """query($q:String!){ search(query:$q, type:ISSUE, first:30){ nodes{ ... on PullRequest {
  id number title url isDraft headRefName createdAt updatedAt mergeable mergeStateStatus reviewDecision
  author{login} repository{nameWithOwner name owner{login}}
  commits(last:1){nodes{commit{oid committedDate statusCheckRollup{state}}}}
  comments(last:20){totalCount nodes{author{login __typename} body createdAt}}
  reviews(last:20){nodes{author{login __typename} body submittedAt}}
  reviewThreads(first:50){nodes{isResolved comments(last:10){nodes{author{login __typename} body createdAt}}}}
  latestOpinionatedReviews(first:10){nodes{author{login} state submittedAt}}
  reviewRequests(first:10){nodes{requestedReviewer{... on User{login} ... on Team{name}}}}
}}}}"""

    def bitbucket(self, role):
        """The open pull requests where I have the role (AUTHOR, REVIEWER, PARTICIPANT), from Bitbucket's dashboard."""
        return connections.bitbucket.paged(f"/rest/api/1.0/dashboard/pull-requests?role={role}&state=OPEN", cap=300)

    def bitbucket_find(self, where, params, cap):
        """The pull requests a Bitbucket list's own filters find (lists.bb_query): where is None for the dashboard of
        mine, or (project, repo) for one repository's."""
        q = lambda x: urllib.parse.quote(x, safe="")
        path = f"/rest/api/1.0/projects/{q(where[0])}/repos/{q(where[1])}/pull-requests" if where else "/rest/api/1.0/dashboard/pull-requests"
        return connections.bitbucket.paged(path + "?" + urllib.parse.urlencode(params), cap=cap)

    def github(self, q):
        """The pull requests a GitHub search finds (q as GitHub's search writes it)."""
        return [n for n in connections.github.graphql(self.GITHUB, q=q)["search"]["nodes"] if n]

    def gitlab(self, conn, role, me):
        """The open merge requests of a GitLab where I have the role ("author": mine; "reviewer": I am a reviewer)."""
        return connections.gitlab.get(conn, gl_mrs(role, me)) or []

    ONE = "query($o:String!,$r:String!,$n:Int!){ repository(owner:$o, name:$r){ pullRequest(number:$n){ title state headRefName author{login} } } }"

    def one(self, url):
        """A pull request by its link, open or not (CARD-23, CARD-12): {title, state (OPEN, MERGED, DECLINED or CLOSED),
        branch, author}, or None for a link of no service the board knows."""
        m = re.match(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", url)
        if m:
            p = (connections.github.graphql(self.ONE, o=m[1], r=m[2], n=int(m[3])).get("repository") or {}).get("pullRequest")
            return p and {"title": p["title"], "state": p["state"], "branch": p.get("headRefName"), "author": (p.get("author") or {}).get("login")}
        for gt in cfgmod.sources("gitea"):  # a Gitea or Forgejo pull request: <server>/<owner>/<repo>/pulls/<index>
            base = connections.gitea.base(gt)
            m = re.match(re.escape(base) + r"/([^/]+)/([^/]+)/pulls/(\d+)$", url) if base else None
            if m:
                d = connections.gitea.get(gt, connections.Gitea.pull(m[1], m[2], m[3]))
                return {"title": d["title"], "state": "MERGED" if d.get("merged") else "OPEN" if d.get("state") == "open" else "CLOSED",
                        "branch": (d.get("head") or {}).get("ref"), "author": (d.get("user") or {}).get("login")}
        for gl in cfgmod.sources("gitlab"):  # a merge request: <server>/<group/project>/-/merge_requests/<iid>
            base = connections.gitlab.base(gl)
            m = re.match(re.escape(base) + r"/(.+?)/-/merge_requests/(\d+)", url)
            if m:
                d = connections.gitlab.get(gl, f"/api/v4/projects/{urllib.parse.quote(m[1], safe='')}/merge_requests/{m[2]}")
                return {"title": d["title"], "state": {"opened": "OPEN", "merged": "MERGED", "closed": "CLOSED"}.get(d.get("state"), "OPEN"),
                        "branch": d.get("source_branch"), "author": (d.get("author") or {}).get("username")}
        bb, m = connections.bitbucket.conf(), re.search(r"/projects/([^/]+)/repos/([^/]+)/pull-requests/(\d+)", url)
        if m and bb and url.startswith(bb["url"].rstrip("/") + "/"):
            d = connections.bitbucket.get(f"/rest/api/1.0/projects/{m[1]}/repos/{m[2]}/pull-requests/{m[3]}")
            return {"title": d["title"], "state": d["state"], "branch": (d.get("fromRef") or {}).get("displayId"),
                    "author": ((d.get("author") or {}).get("user") or {}).get("name")}
        return None

gl_mrs, gl_mr, gl_discussions, gl_branch_mrs = (connections.GitLab.mrs, connections.GitLab.mr, connections.GitLab.discussions,
                                                connections.GitLab.branch_mrs)  # the merge requests' requests (DEMO-12)


jira, github, linear = JiraIssues(), GitHubIssues(), LinearIssues()
KINDS: dict[str, IssueSource] = {k.kind: k for k in (jira, github, linear)}
pulls = PullRequests()
