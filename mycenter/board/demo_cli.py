"""DEMO-8: the demo's stand-ins for the gh and teamcity command line tools, which the board runs for GitHub and TeamCity.

    python3 demo_cli.py gh|teamcity ARGS...

The world (the scenario, its moment, the demo's server) is the JSON file named by MYCENTER_DEMO_WORLD, which bin/demo.py
writes; the board finds these tools by the "cli" of its config, as it finds the real ones. They answer the calls the
board makes, in the real tools' shapes; anything else is an error, as an unknown call is for the real ones."""
import hashlib, json, os, re, sys, time, urllib.parse

if __package__ in (None, ""):  # run as a script by the board
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from mycenter.board.demo import when  # noqa: E402


def gh_time(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class GH:
    def __init__(self, sc, now):
        self.sc, self.now = sc, now
        self.g = sc.get("github", {})
        self.me = self.g.get("me", "you")

    def t(self, rel):
        return when(rel, self.now)

    def node(self, p):
        owner, name = p["repo"].split("/")
        sha = hashlib.sha1(f"{p['repo']}#{p['number']}".encode()).hexdigest()
        return {"id": f"PR_demo_{p['number']}", "number": p["number"], "title": p["title"],
                "url": f"https://github.com/{p['repo']}/pull/{p['number']}", "isDraft": False, "headRefName": p["branch"],
                "createdAt": gh_time(self.t(p["created"])), "updatedAt": gh_time(self.t(p["updated"])),
                "mergeable": "MERGEABLE", "mergeStateStatus": "BLOCKED" if p.get("checks") == "FAILURE" else "CLEAN",
                "reviewDecision": p.get("decision") or ("REVIEW_REQUIRED" if p.get("requested") else None),
                "author": {"login": p["author"]}, "repository": {"nameWithOwner": p["repo"], "name": name, "owner": {"login": owner}},
                "commits": {"nodes": [{"commit": {"oid": sha, "committedDate": gh_time(self.t(p["updated"])),
                                                  "statusCheckRollup": {"state": p.get("checks", "SUCCESS")}}}]},
                "comments": {"totalCount": len(p.get("comments", [])), "nodes": [
                    {"author": {"login": c["who"], "__typename": "User"}, "body": c["text"], "createdAt": gh_time(self.t(c["at"]))}
                    for c in p.get("comments", [])]},
                "reviews": {"nodes": []}, "reviewThreads": {"nodes": []},
                "latestOpinionatedReviews": {"nodes": [{"author": {"login": r["who"]}, "state": r["state"], "submittedAt": gh_time(self.t(r["at"]))}
                                                       for r in p.get("reviews", [])]},
                "reviewRequests": {"nodes": [{"requestedReviewer": {"login": x}} for x in p.get("requested", [])]}}

    def search(self, q):
        prs = self.g.get("prs", [])
        if "is:issue" in q:
            return []
        if re.search(r"(?<!-)author:@me", q):
            return [p for p in prs if p["author"] == self.me]
        if "review-requested:@me" in q:
            return [p for p in prs if self.me in p.get("requested", [])]
        if "reviewed-by:@me" in q:
            return [p for p in prs if p["author"] != self.me and any(r["who"] == self.me for r in p.get("reviews", []))]
        return []

    def find(self, owner, repo, number):
        return next((p for p in self.g.get("prs", []) if p["repo"] == f"{owner}/{repo}" and str(p["number"]) == str(number)), None)

    def run(self, args):
        """-> (stdout, exit code)."""
        if args[:2] == ["api", "user"]:
            return self.me + "\n", 0
        if args[:2] == ["auth", "status"]:  # gh is logged in, as the world's user
            return f"github.com\n  ✓ Logged in to github.com account {self.me} (keyring)\n", 0
        if args[:2] == ["api", "rate_limit"]:
            return str(int(self.now) + 3600) + "\n", 0
        if args[:2] == ["api", "graphql"]:
            v = {}
            for flag, kv in zip(args[2::2], args[3::2]):
                k, _, x = kv.partition("=")
                v[k] = int(x) if flag == "-F" and x.lstrip("-").isdigit() else x
            q = v.get("query", "")
            if "search(" in q:
                data = {"search": {"nodes": [self.node(p) for p in self.search(v.get("q", ""))]}}
            elif "repository(" in q and "pullRequest(" in q:
                p = self.find(v.get("o"), v.get("r"), v.get("n"))
                data = {"repository": {"pullRequest": p and {"title": p["title"], "state": "OPEN", "headRefName": p["branch"],
                                                             "author": {"login": p["author"]}}}}
            elif "node(" in q:
                p = next((p for p in self.g.get("prs", []) if f"PR_demo_{p['number']}" == v.get("id")), None)
                ctx = [{"__typename": "CheckRun", "name": p["failing"], "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": True}] \
                    if p and p.get("failing") else []
                data = {"node": {"commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": ctx}}}}]}}}
            elif "viewer" in q:
                data = {"viewer": {"login": self.me}}
            else:
                data = {}
            return json.dumps({"data": data}), 0
        if args[:2] == ["pr", "list"]:
            r, head = args[args.index("-R") + 1], args[args.index("--head") + 1]
            return json.dumps([{"number": p["number"], "url": f"https://github.com/{p['repo']}/pull/{p['number']}", "state": "OPEN",
                                "title": p["title"]} for p in self.g.get("prs", []) if p["repo"] == r and p["branch"] == head]), 0
        return "", 1


def conf_id(project, name):
    """A configuration's id as TeamCity makes it from its project and name: "[1.0] Compile & UT" in Acme / Payments is
    Acme_Payments_10CompileUT (bin/record.py gives the real server the same)."""
    return "Acme_" + re.sub(r"\W+", "", project) + "_" + re.sub(r"[^A-Za-z0-9]+", "", name)


def tc_time(t):
    return time.strftime("%Y%m%dT%H%M%S+0000", time.gmtime(t))


def fields_tree(spec):
    """TeamCity's fields= ("build(id,buildType(name))") as {name: subtree or None}."""
    out: dict = {}
    stack: list = []
    name, cur = "", out
    for ch in spec:
        if ch == "(":
            cur[name] = {}
            stack.append(cur)
            cur, name = cur[name], ""
        elif ch == ")":
            if name:
                cur[name] = None
            cur, name = stack.pop(), ""
        elif ch == ",":
            if name:
                cur[name] = None
            name = ""
        else:
            name += ch
    if name:
        cur[name] = None
    return out


def project(x, tree):
    """Only the fields asked for, as TeamCity answers: a field it has no value for is left out."""
    if tree is None:
        return x
    if isinstance(x, list):
        return [project(v, tree) for v in x]
    if not isinstance(x, dict):
        return x
    out = {}
    for k, sub in tree.items():
        if k in x and x[k] is not None:
            out[k] = project(x[k], sub)
    return out


class TC:
    """DEMO-8, DEMO-12: the scenario's TeamCity: its "builds" are each branch's chain, newest first; an entry's "by" started
    it, its "author" made the head commit, its "prev" is the state of the build before it on that branch; a queued one
    with "approve" waits for those users' approval until one of them approves it (CI-7, CI-10; kept in the world's
    approved file, as the real one keeps it). The answers have the recorded real ones' shape (tests/recorded/teamcity)."""

    def __init__(self, sc, now, mock, approved=None):
        self.sc, self.now, self.base = sc, now, mock.rstrip("/") + "/tc"
        self.t = sc.get("teamcity", {})
        self.proj = self.t.get("project", "Demo")
        self.approved_file = approved
        self.approved = set()
        if approved and os.path.exists(approved):
            with open(approved, encoding="utf-8") as f:
                self.approved = set(json.load(f))

    def all(self):
        out, n = [], 9000
        for k, (br, chain) in enumerate(self.t.get("builds", {}).items()):
            ids = {}
            for i, b in enumerate(chain):  # the builds before: lower ids
                if b.get("prev"):
                    n += 1
                    out.append(self.one(n, br, b, b["prev"], "finished", None, k, i, {}, prev=True))
            for i, b in enumerate(chain):
                n += 1
                ids[i] = n
            for i, b in enumerate(chain):
                out.append(self.one(ids[i], br, b, b.get("status"), b.get("state", "finished"), [ids[d] for d in b.get("deps", [])], k, i, ids))
        return sorted(out, key=lambda b: -b["id"])

    def one(self, bid, br, b, status, state, deps, k, i, ids, prev=False):
        bt = conf_id(self.proj, b["name"])
        start = self.now - 3600 * (k + 1) - 600 * i - (86400 if prev else 0)
        default = br == self.t.get("default")
        author = None if prev else b.get("author")
        waits = state == "queued" and b.get("approve")
        return {"id": bid, "number": str(120 + k * 10 + i - (5 if prev else 0)) if state != "queued" else None,
                "status": status or "SUCCESS" if state != "queued" else None, "state": state,  # a queued one has neither
                "buildTypeId": bt, "webUrl": f"{self.base}/buildConfiguration/{bt}/{bid}", "composite": False,
                "branchName": br, "defaultBranch": True if default else None,
                "queuedDate": tc_time(start - 60), "startDate": tc_time(start) if state != "queued" else None,
                "finishDate": tc_time(start + 300) if state == "finished" else None,
                "statusText": ("Tests failed: 3 (3 new), passed: 120" if status == "FAILURE" else "Tests passed: 123")
                if state == "finished" else "Running" if state == "running" else None, "buildType": {"name": b["name"], "projectName": "Acme / " + self.proj},
                "triggered": {"type": "user", "user": {"username": b["by"]}} if b.get("by") and not prev else {"type": "user"},
                "lastChanges": {"change": [{"username": author}]} if author else None,
                "snapshot-dependencies": {"build": [{"id": d} for d in (deps or [])]},
                "approvalInfo": {"status": "approved" if bid in self.approved else "waitingForApproval",
                                 "canBeApprovedByCurrentUser": bid not in self.approved and "you" in b["approve"]} if waits else None}

    def builds(self, loc):
        got = self.all()
        user = re.search(r"user:\(username:([^)]*)\)", loc)
        br = re.search(r"branch:\(name:([^)]*)\)", loc)
        bt = re.search(r"buildType:\(id:([^)]*)\)", loc)
        if user:
            got = [b for b in got if (b.get("triggered") or {}).get("user", {}).get("username") == user[1]]
        if br:
            got = [b for b in got if b["branchName"] == br[1]]
        if "branch:(default:true)" in loc:
            got = [b for b in got if b.get("defaultBranch")]
        if bt:
            got = [b for b in got if b["buildTypeId"] == bt[1]]
        count = re.search(r"count:(\d+)", loc)
        return got[:int(count[1])] if count else got

    def approve(self, bid):
        """POST .../approve as the user "you": the real one's answer, or its refusal once it is approved."""
        b = next((x for x in self.all() if x["id"] == bid), None)
        if not b or not (b.get("approvalInfo") or {}).get("canBeApprovedByCurrentUser"):
            return "", 1
        self.approved.add(bid)
        if self.approved_file:
            with open(self.approved_file, "w", encoding="utf-8") as f:
                json.dump(sorted(self.approved), f)
        return json.dumps({"canBeApprovedByCurrentUser": False, "configurationValid": True, "status": "approved",
                           "timeoutTimestamp": tc_time(self.now + 6 * 3600)}), 0

    def run(self, args):
        if args[:1] != ["api"] or len(args) < 2:
            return "", 1
        path = args[1]
        m = re.fullmatch(r"/app/rest/buildQueue/id:(\d+)/approve", path)
        if m:
            return self.approve(int(m[1])) if "POST" in args[2:] else ("", 1)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
        if path.startswith("/app/rest/server"):
            return json.dumps({"version": "2025.11 (build 199999)"}), 0
        if path.startswith("/app/rest/users/current"):
            me = {"name": "You", "username": "you"}
            return json.dumps(project(me, fields_tree(q["fields"][0])) if "fields" in q else me), 0
        if path.startswith("/app/rest/buildQueue") and "locator" in q:
            tree = fields_tree(q.get("fields", ["build(id)"])[0])
            count = re.search(r"count:(\d+)", q["locator"][0])
            got = [b for b in self.all() if b["state"] == "queued"]
            return json.dumps(project({"build": got[:int(count[1])] if count else got}, tree)), 0
        if path.startswith("/app/rest/builds") and "locator" in q:
            tree = fields_tree(q.get("fields", ["build(id)"])[0])
            return json.dumps(project({"build": self.builds(q["locator"][0])}, tree)), 0
        return "", 1


class Claude:
    """DEMO-4: the demo's stand-in for claude -p: it asks no model. The note on closing a session (S-17) is made from
    what the board sends: the task, the recaps in time and what was next after the last; any other call has no answer."""

    def run(self, args):
        text = args[-1] if args else ""
        if "note about the whole session" not in text:
            return json.dumps({"is_error": True, "result": ""}), 1
        first = re.search(r"Its first prompt: (.*)", text)
        steps = re.findall(r"^- (.*) \(next then: (.*)\)$", text, re.M)
        task = re.split(r"(?<=[.!?])\s", first[1] if first else "")[0][:120]  # its first sentence
        note = {"task": task, "done": [d for d, _ in steps][-5:], "left": steps[-1][1] if steps else ""}
        return json.dumps({"result": json.dumps(note), "total_cost_usd": 0}), 0


def main(argv):
    with open(os.environ["MYCENTER_DEMO_WORLD"], encoding="utf-8") as f:
        w = json.load(f)
    with open(w["scenario"], encoding="utf-8") as f:
        sc = json.load(f)
    tool = GH(sc, w["now"]) if argv[0] == "gh" else Claude() if argv[0] == "claude" else TC(sc, w["now"], w["mock"], os.path.join(os.path.dirname(os.environ["MYCENTER_DEMO_WORLD"]), "tc-approved.json"))
    out, code = tool.run(argv[1:])
    sys.stdout.write(out)
    if code:
        sys.stderr.write(f"{argv[0]} (MY CENTER demo): no answer for {' '.join(argv[1:3])[:80]}\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
