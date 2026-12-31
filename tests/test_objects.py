"""rules.md, Sources: object sources (SRC-3, SRC-7, SRC-9; ARCH-6: objects are found in one place). The Tasks window and the lists ask the same query of one
object source and get objects in one form; gap G12 shrinks as kinds move to mycenter/sources/objects.py."""
import os, re, sys, tempfile, unittest
from unittest import mock

TMP = tempfile.mkdtemp()
os.environ.setdefault("MYCENTER_HOME", os.path.join(TMP, "data"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# a search made outside the object sources: Jira's, GitHub's (issues and pull requests), Linear's issues, Bitbucket's
# pull requests
QUERY = re.compile(r"jira_search\(|connections\.jira\.search\(|type:ISSUE|issues\(first|dashboard/pull-requests")
NOT_YET = set()  # consumers that still run their own searches
FORM = {"id", "kind", "key", "title", "url", "where", "status", "category", "type", "assignee", "author", "created", "updated",
        "comments", "last"}

ISSUE = {"key": "PROJ-1", "fields": {"summary": "Fix login", "status": {"name": "In Progress", "statusCategory": {"key": "indeterminate"}},
                                     "issuetype": {"name": "Bug"}, "updated": "2026-11-27T10:00:00.000+0000",
                                     "created": "2026-11-20T10:00:00.000+0000", "assignee": {"name": "ann", "displayName": "Ann"},
                                     "reporter": {"name": "bob", "displayName": "Bob"},
                                     "comment": {"total": 1, "comments": [{"id": "7", "author": {"displayName": "Bob"},
                                                                           "body": "can you check?", "created": "2026-11-27T09:00:00.000+0000"}]}}}
INST = {"url": "https://jira.example.com", "user": "u", "password": "p"}


def code_files():
    """(name, path) of every module: server.py and the rest at the top, and mycenter/ with its subpackages."""
    out = [(f, os.path.join(ROOT, f)) for f in sorted(os.listdir(ROOT)) if f.endswith(".py")]
    for d, _, fs in sorted(os.walk(os.path.join(ROOT, "mycenter"))):
        out += [(f, os.path.join(d, f)) for f in sorted(fs) if f.endswith(".py")]
    assert len(out) > 30, out  # the scan sees the modules (it did not after they moved into subpackages)
    return out


def queriers():
    out = set()
    for f, path in code_files():
        if f not in ("objects.py", "actions.py", "demo_mock.py") and "/services/kinds/" not in path.replace(os.sep, "/"):  # demo_mock serves those paths (DEMO-6), asks none
            if QUERY.search(open(path, encoding="utf-8").read()):
                out.add(f)
    return out


class OneQuery(unittest.TestCase):
    """SRC-9: consumers ask the object sources; they do not query a service themselves."""

    def test_no_new_queriers(self):
        self.assertEqual(queriers() - NOT_YET, set(), "ask mycenter.sources.objects instead")

    def test_list_shrinks(self):
        self.assertEqual(NOT_YET - queriers(), set(), "these ask mycenter.sources.objects now: take them out of NOT_YET")


class JiraIssues(unittest.TestCase):
    """SRC-7: one form for every object; the Tasks window and a list get the same issue from one query."""

    def query(self):
        from mycenter.services import connections
        from mycenter.sources import objects
        with mock.patch.object(connections.jira, "search", lambda inst, jql, fields, limit=100: [ISSUE]):
            return objects.KINDS["jira"].query(INST, "assignee = currentUser()", 10)

    def test_form(self):
        o = self.query()[0]
        self.assertEqual(set(o) - {"raw", "inst"}, FORM)
        self.assertEqual((o["id"], o["kind"], o["key"], o["title"]), ("jira@jira.example.com:PROJ-1", "issue", "PROJ-1", "Fix login"))
        self.assertEqual((o["status"], o["category"], o["type"], o["assignee"], o["author"]), ("In Progress", "indeterminate", "Bug", "ann", "bob"))
        self.assertEqual((o["comments"], o["last"]["who"], o["last"]["text"]), (1, "Bob", "can you check?"))
        self.assertEqual(o["url"], "https://jira.example.com/browse/PROJ-1")

    def test_tasks_and_lists_ask_the_same_query(self):
        from mycenter.sources import lists, objects, tasks
        asked = []

        def query(inst, q, limit=100, conversation=False):
            asked.append(q)
            return [objects.KINDS["jira"].issue(inst, ISSUE)]
        with mock.patch.object(objects.KINDS["jira"], "query", query), mock.patch.object(tasks.cfgmod, "jira_named", lambda n: INST), \
                mock.patch.object(lists.cfgmod, "sources", lambda k, c=None: [INST]):
            t = tasks._jira({"source": "jira", "instance": "jira.example.com", "show": "custom", "query": "project = PROJ"}, 10)
            item = lists.jira({"title": "x", "match": {"jira": "project = PROJ"}})
        self.assertEqual(len(asked), 2)
        t = t["issues"]
        self.assertEqual((t[0]["key"], t[0]["summary"], t[0]["status"]), ("PROJ-1", "Fix login", "In Progress"))
        self.assertEqual((item[0]["key"], item[0]["title"], item[0]["comments"]), ("PROJ-1", "Fix login", 1))



NODE = {"__typename": "Issue", "number": 5, "title": "Crash on start", "url": "https://github.com/acme/app/issues/5", "state": "OPEN",
        "updatedAt": "2026-11-27T10:00:00Z", "createdAt": "2026-11-20T10:00:00Z", "author": {"login": "bob"},
        "repository": {"nameWithOwner": "acme/app", "name": "app"}, "labels": {"nodes": [{"name": "bug"}]},
        "assignees": {"nodes": [{"login": "ann"}]},
        "comments": {"totalCount": 2, "nodes": [{"author": {"login": "bob"}, "body": "any news?", "createdAt": "2026-11-27T09:00:00Z",
                                                  "url": "https://github.com/acme/app/issues/5#c2"}]}}


class GitHubIssues(unittest.TestCase):
    """SRC-7, SRC-9 for GitHub issues."""

    def test_form_and_both_consumers(self):
        from mycenter.services import connections
        from mycenter.sources import lists, objects, tasks
        asked = []

        def gql(query, timeout=60, **v):
            asked.append(("comments(" in query, v["q"]))
            return {"search": {"nodes": [NODE, None]}}
        with mock.patch.object(connections.github, "graphql", gql), mock.patch.object(connections.github, "cli", lambda conf=None: "gh"):
            o = objects.github.query("is:issue repo:acme/app", 10, conversation=True)[0]
            t = tasks._github({"source": "github", "show": "mine"}, 10)["issues"][0]
            item = lists._github_search({"limit": 10}, "repo:acme/app")[0]
        self.assertEqual(set(o) - {"raw", "inst"}, FORM)
        self.assertEqual((o["id"], o["kind"], o["key"], o["assignee"], o["author"], o["type"]),
                         ("github:acme/app#5", "issue", "app#5", "ann", "bob", "bug"))
        self.assertEqual((o["comments"], o["last"]["text"]), (2, "any news?"))
        self.assertEqual([c for c, _ in asked], [True, False, True])  # the Tasks window does not ask for comments
        self.assertEqual((t["key"], t["summary"], t["category"], t["repo"], t["slug"]), ("app#5", "Crash on start", "new", "acme/app", "issue-5"))
        self.assertEqual((item["id"], item["comments"], item["_raw"]["number"]), ("gh:https://github.com/acme/app/issues/5", 2, 5))


class OnePullRequest(unittest.TestCase):
    """CARD-23: a pull request by its link, open or not: GitHub by GraphQL, Bitbucket by REST, any other link none; the
    titles cache looks up only links, one at a time, leaving out one that fails."""

    def test_one(self):
        from mycenter.services import connections
        from mycenter.sources import objects, titles
        seen = []
        gql = lambda q, **v: seen.append(v) or {"repository": {"pullRequest": {"title": "Fix", "state": "MERGED", "headRefName": "feat/x", "author": {"login": "ann"}}}}
        bb = {"url": "https://bb.example.com"}
        with mock.patch.object(connections.github, "graphql", gql), mock.patch.object(connections.bitbucket, "conf", lambda: bb), \
                mock.patch.object(connections.bitbucket, "get", lambda path: {"title": "BB " + path, "state": "DECLINED", "fromRef": {"displayId": "b"}, "author": {"user": {"name": "bob"}}}):
            self.assertEqual(objects.pulls.one("https://github.com/o/r/pull/12"), {"title": "Fix", "state": "MERGED", "branch": "feat/x", "author": "ann"})
            self.assertEqual(seen, [{"o": "o", "r": "r", "n": 12}])
            self.assertEqual(objects.pulls.one("https://bb.example.com/projects/P/repos/R/pull-requests/7/overview"),
                             {"title": "BB /rest/api/1.0/projects/P/repos/R/pull-requests/7", "state": "DECLINED", "branch": "b", "author": "bob"})
            self.assertIsNone(objects.pulls.one("https://elsewhere.example.com/projects/P/repos/R/pull-requests/7"))
        one = lambda u: {"title": u[-1], "state": "OPEN"} if u.endswith("1") else (_ for _ in ()).throw(RuntimeError("down"))
        with mock.patch.object(objects.pulls, "one", one):
            self.assertEqual(titles.fetch_prs(["https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2"]),
                             {"https://github.com/o/r/pull/1": {"title": "1", "state": "OPEN"}})


class TitlesMissing(unittest.TestCase):
    """CARD-23: a key the tracker answered it has not is missing; one a tracker could not be asked about is not."""

    def test_missing_or_failed(self):
        from mycenter.sources import titles
        import threading
        def run(fetch):
            titles._cache.clear(); titles._want.clear(); titles._busy[0] = False
            with mock.patch.object(titles, "fetch", fetch), mock.patch.object(threading, "Thread", lambda target, daemon: mock.Mock(start=target)):
                titles.get(["ABC-1", "ABC-2"])
            return titles.missing(["ABC-1", "ABC-2"]), titles.get(["ABC-1", "ABC-2"])
        self.assertEqual(run(lambda ks: {"ABC-1": {"title": "t", "status": "Open", "done": False}})[0], {"ABC-2"})
        def down(ks):
            raise OSError("down")
        self.assertEqual(run(down), (set(), {}))


class LinearIssues(unittest.TestCase):
    """SRC-7, SRC-9 for Linear issues."""

    def test_form_and_both_consumers(self):
        from mycenter.services import connections
        from mycenter.sources import linear, lists, objects, tasks
        node = {"identifier": "ENG-1", "title": "Slow start", "url": "https://linear.app/a/issue/ENG-1", "createdAt": "2026-11-20T10:00:00Z",
                "updatedAt": "2026-11-27T10:00:00Z", "state": {"name": "In Progress", "type": "started"}, "team": {"key": "ENG"},
                "labels": {"nodes": [{"name": "perf"}]}, "assignee": {"name": "ann"}, "creator": {"name": "bob"},
                "comments": {"nodes": [{"body": "**any** news?", "createdAt": "2026-11-27T09:00:00Z", "url": "c", "user": {"name": "bob"}}]}}
        asked = []

        def call(key, q, v=None):
            asked.append(("comments(" in q, v))
            return {"r": {"nodes": [node]}}
        ws = [{"name": "Acme", "api_key": "k"}]
        with mock.patch.object(connections.linear, "call", call), mock.patch.object(linear, "workspaces", lambda: ws), \
                mock.patch.object(objects.cfgmod, "secret", lambda r: r):
            o = objects.linear.query(ws[0], filt={"team": {"key": {"eq": "ENG"}}}, conversation=True)[0]
            t = tasks._linear({"source": "linear", "show": "mine"}, 10)["issues"][0]
            item = lists.linear({"match": {"linear_filter": {"team": {"key": {"eq": "ENG"}}}}})[0]
        self.assertEqual(set(o) - {"raw", "inst"}, FORM)
        self.assertEqual((o["id"], o["category"], o["type"], o["assignee"], o["author"], o["comments"]),
                         ("linear@Acme:ENG-1", "indeterminate", "perf", "ann", "bob", None))
        self.assertEqual(o["last"]["text"], "any news?")
        self.assertEqual([c for c, _ in asked], [True, False, True])  # the Tasks window does not ask for comments
        self.assertEqual((t["key"], t["category"], t["status"]), ("ENG-1", "indeterminate", "In Progress"))
        self.assertEqual((item["id"], item["where"], item["last"]["who"]), ("linear:ENG-1", "Acme", "bob"))


if __name__ == "__main__":
    unittest.main()
