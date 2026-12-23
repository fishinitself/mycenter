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
    def __init__(self, sc, now, approved=None):
        self.sc, self.now = sc, now
        self.g = sc.get("github", {})
        self.me = self.g.get("me", "you")
        self.actions = Actions(sc, now, self.me, approved)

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
            return (json.dumps({"login": self.me}) if "{login}" in args else self.me) + "\n", 0
        if args[:1] == ["api"] and ("/actions/" in " ".join(args) or "/check-runs/" in " ".join(args) or re.fullmatch(r"repos/[^/?]+/[^/?]+", args[1] if len(args) > 1 else "")):
            return self.actions.run(args)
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
                url = f"https://github.com/{p['repo']}/actions/runs/" if p else ""
                ctx = ([{"__typename": "CheckRun", "name": p["failing"], "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": True,
                         "detailsUrl": url + "6100000001"}] if p and p.get("failing") else []) + \
                    [{"__typename": "CheckRun", "name": c["name"], "status": "COMPLETED", "conclusion": c["conclusion"], "isRequired": False,
                      "detailsUrl": url + str(6100000002 + i)} for i, c in enumerate((p or {}).get("other_checks", []))]
                data = {"node": {"commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": ctx}}}}]}}}
            elif "viewer" in q and "repositories(" in q:  # the choices: the demo has no repositories or projects to offer
                data = {"viewer": {"repositories": {"nodes": []}}}
            elif "viewer" in q and "projectsV2(" in q:
                data = {"viewer": {"login": self.me, "projectsV2": {"nodes": []}, "organizations": {"nodes": []}}}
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


class Actions:
    """DEMO-8, DEMO-12: the scenario's GitHub Actions ("actions"): each branch's runs of one repository, newest first; a
    "prev" is the conclusion of the run before it of the same workflow; a "waiting" one waits in its "environment" for
    the "approve" users until one of them approves it (CI-7, CI-10; kept in the world's file, as GitHub keeps it). The
    answers have the recorded real ones' shape (tests/recorded/github), as the adapter's --jq projections give them."""

    def __init__(self, sc, now, me, approved=None):
        self.a, self.now, self.me = sc.get("actions", {}), now, me
        self.repo = self.a.get("repo", "acme/none")
        self.approved_file = approved
        self.approved = set()
        if approved and os.path.exists(approved):
            with open(approved, encoding="utf-8") as f:
                self.approved = set(json.load(f))

    def all(self):
        out, n = [], 7_000_000_000
        for k, (br, chain) in enumerate(self.a.get("runs", {}).items()):
            for i, r in enumerate(chain):
                if r.get("prev"):
                    n += 1
                    out.append(self.one(n, br, r, k, i, prev=True))
            for i, r in enumerate(chain):
                n += 1
                out.append(self.one(n, br, r, k, i))
        return sorted(out, key=lambda r: -r["id"])

    def one(self, rid, br, r, k, i, prev=False):
        t0 = self.now - 3600 * (k + 1) - 600 * i - (86400 if prev else 0)
        waits = not prev and r.get("status") == "waiting"
        status = "waiting" if waits and rid not in self.approved else "queued" if waits else "completed"
        who = r.get("by") or "you"
        return {"id": rid, "name": r["name"], "path": ".github/workflows/" + r["workflow"], "head_branch": br, "status": status,
                "conclusion": None if status != "completed" else (r["prev"] if prev else r.get("conclusion", "success")),
                "event": "workflow_dispatch" if r.get("environment") else "push",
                "html_url": f"https://github.com/{self.repo}/actions/runs/{rid}", "run_started_at": gh_time(t0),
                "created_at": gh_time(t0), "updated_at": gh_time(t0 + 120), "actor": {"login": who}, "triggering_actor": {"login": who},
                "head_commit": {"author": {"email": f"1000001+{r.get('author') or who}@users.noreply.github.com", "name": r.get("author") or who}},
                "_env": r.get("environment"), "_approvers": r.get("approve", [])}

    def runs(self, path):
        u = urllib.parse.urlsplit(path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        got = self.all()
        wf = re.search(r"/actions/workflows/([^/]+)/runs$", u.path)
        if wf:
            got = [r for r in got if r["path"].endswith("/" + urllib.parse.unquote(wf[1]))]
        if "actor" in q:
            got = [r for r in got if r["actor"]["login"] == q["actor"]]
        if "branch" in q:
            got = [r for r in got if r["head_branch"] == q["branch"]]
        if "status" in q:
            got = [r for r in got if r["status"] == q["status"]]
        got = got[:int(q.get("per_page", 30))]
        return {"workflow_runs": [{k: v for k, v in r.items() if not k.startswith("_")} for r in got]}

    def pending(self, rid):
        r = next((x for x in self.all() if x["id"] == rid), None)
        if not r or r["status"] != "waiting":
            return []
        return [{"environment": {"id": 9001, "name": r["_env"]}, "current_user_can_approve": self.me in r["_approvers"]}]

    def details_of(self, path):
        """CI-11: a failed run's jobs, a job's annotations, a job's log (job id: the run's id * 10 + 1)."""
        m = re.search(r"/actions/runs/(\d+)/jobs", path)
        if m:
            r = next((x for x in self.all() if x["id"] == int(m[1])), None)
            jobs = [{"id": r["id"] * 10 + 1, "name": "test", "conclusion": r["conclusion"],
                     "html_url": f"{r['html_url']}/job/{r['id'] * 10 + 1}",
                     "steps": [{"name": "Set up job", "conclusion": "success"}, {"name": "Run tests", "conclusion": r["conclusion"]}]}] if r else []
            return {"jobs": jobs}
        m = re.search(r"/check-runs/(\d+)/annotations", path)
        if m:
            return [{"annotation_level": "failure", "message": "Process completed with exit code 1.", "path": ".github", "start_line": 1}]
        m = re.search(r"/actions/jobs/(\d+)/logs", path)
        if m:
            t = gh_time(self.now - 3600).replace("Z", ".0000000Z")
            return "\n".join(f"{t} {x}" for x in ("##[group]Run tests", "npm test", "FAIL src/retry.test.ts",
                                                    "  ● retries a timeout three times", "    expected 3 calls, got 1",
                                                    "##[error]Process completed with exit code 1.")) + "\n"
        return None

    def run(self, args):
        path = next((a for a in args[1:] if not a.startswith("-") and "/" in a), "")
        got = self.details_of(path) if path.startswith(f"repos/{self.repo}/") else None
        if got is not None:
            return (got if isinstance(got, str) else json.dumps(got) + "\n"), 0
        if re.fullmatch(r"repos/[^/?]+/[^/?]+", path):  # any repository of the demo: its default branch
            return json.dumps({"default_branch": self.a.get("default", "main") if path == "repos/" + self.repo else "main"}) + "\n", 0
        if not path.startswith(f"repos/{self.repo}/"):
            return json.dumps({"workflow_runs": []}) + "\n", 0  # another repository: no runs
        m = re.search(r"/actions/runs/(\d+)/pending_deployments$", path)
        if m and "POST" in args:  # CI-10: the user's approval of the environments they may approve
            pend = [p for p in self.pending(int(m[1])) if p["current_user_can_approve"]]
            if not pend:
                return "", 1
            self.approved.add(int(m[1]))
            if self.approved_file:
                with open(self.approved_file, "w", encoding="utf-8") as f:
                    json.dump(sorted(self.approved), f)
            return json.dumps([{"id": int(m[1]) + 1}]) + "\n", 0  # the deployment it lets go on
        if m:
            return json.dumps(self.pending(int(m[1]))) + "\n", 0
        return json.dumps(self.runs(path)) + "\n", 0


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

    def failed(self, bid):
        """A finished failed build of the scenario by its id, or None (CI-11: only those have details)."""
        return next((b for b in self.all() if b["id"] == bid and b["state"] == "finished" and b["status"] == "FAILURE"), None)

    def run(self, args):
        if args[:2] == ["run", "log"] and len(args) > 2:  # CI-11: the end of a failed build's log
            b = self.failed(int(args[2])) if args[2].isdigit() else None
            if not b:
                return "", 1
            name = b["buildType"]["name"]
            return "\n".join(["[08:01:12] : Step 1/1: run (Command Line)", "[08:01:13] :  [Step 1/1] Running tests",
                              "[08:01:40] :  [Step 1/1] RefundServiceTest > refundTwiceReturnsSameResult FAILED",
                              "[08:01:40] :  [Step 1/1]     expected: 409 but was: 200",
                              "[08:01:41] :  [Step 1/1] Tests failed: 3 (3 new), passed: 120",
                              f"[08:01:41] : Process exited with code 1 ({name})"]) + "\n", 0
        if args[:1] != ["api"] or len(args) < 2:
            return "", 1
        path = args[1]
        m = re.search(r"/app/rest/(problemOccurrences|testOccurrences)\?locator=build:\(id:(\d+)\)", path)
        if m:
            b, tree = self.failed(int(m[2])), fields_tree(urllib.parse.parse_qs(urllib.parse.urlsplit(path).query).get("fields", ["x"])[0])
            if m[1] == "problemOccurrences":
                got = [{"type": "TC_FAILED_TESTS", "details": "Tests failed: 3 (3 new), passed: 120"}] if b else []
                return json.dumps(project({"problemOccurrence": got}, tree)), 0
            got = [{"name": f"com.acme.refunds.RefundServiceTest.{n}", "details": f"expected: 409 but was: 200\n\tat RefundServiceTest.{n}"}
                   for n in ("refundTwiceReturnsSameResult", "refundWithSameKeyIsIdempotent", "partialRefundTwice")] if b else []
            return json.dumps(project({"testOccurrence": got}, tree)), 0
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

    def run(self, args, text=""):
        """args: as the board gives them; text: the prompt, which the board sends on stdin (SEC-5)."""
        if "note about the whole session" not in text:
            return json.dumps({"is_error": True, "result": ""}), 1
        first = re.search(r"Its first prompt: (.*)", text)
        steps = re.findall(r"^- (.*) \(next then: (.*)\)$", text, re.M)
        task = re.split(r"(?<=[.!?])\s", first[1] if first else "")[0][:120]  # its first sentence
        note = {"task": task, "done": [d for d, _ in steps][-5:], "left": steps[-1][1] if steps else ""}
        return json.dumps({"result": json.dumps(note), "total_cost_usd": 0}), 0


# AG-9 (#462): the models the demo's agents tell, in the shapes the real ones give (Claude Code's initialize answer,
# Codex's model/list)
EFF = ["low", "medium", "high", "xhigh", "max"]
CLAUDE_MODELS = [{"value": "default", "displayName": "Default (recommended)", "supportsEffort": True, "supportedEffortLevels": EFF},
                 *({"value": v, "displayName": n, "supportsEffort": True, "supportedEffortLevels": EFF}
                   for v, n in (("opus", "Opus"), ("sonnet", "Sonnet"), ("fable", "Fable"), ("haiku", "Haiku"))),
                 {"value": "claude-haiku-4-5", "displayName": "Haiku 4.5", "overflow": True}]
CODEX_MODELS = [{"model": "gpt-demo-pro", "displayName": "gpt-demo-pro", "isDefault": True, "defaultReasoningEffort": "medium",
                 "supportedReasoningEfforts": [{"reasoningEffort": e} for e in ("low", "medium", "high", "xhigh")]},
                {"model": "gpt-demo-mini", "displayName": "gpt-demo-mini", "defaultReasoningEffort": "low",
                 "supportedReasoningEfforts": [{"reasoningEffort": e} for e in ("low", "medium")]}]


def claude_stream():
    """AG-9 (#462): claude -p in stream-json: the initialize request gets the models; nothing else is answered."""
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("type") == "control_request" and (m.get("request") or {}).get("subtype") == "initialize":
            sys.stdout.write(json.dumps({"type": "control_response", "response": {"subtype": "success", "request_id": m.get("request_id"),
                                                                                  "response": {"models": CLAUDE_MODELS}}}) + "\n")
            sys.stdout.flush()
    return 0


def codex_threads(world, change=None):
    """The scenario's threads (root/codex/threads.json); `change(threads)` edits them in place first."""
    p = os.path.join(os.path.dirname(world), "codex", "threads.json")
    with open(p, encoding="utf-8") as f:
        threads = json.load(f)
    if change:
        change(threads)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(sorted(threads, key=lambda x: -x["updatedAt"]), f)
    return threads


def codex(world):
    """DEMO-13: Codex's app-server on stdio: the scenario's threads (thread/list) and their names (thread/name/set,
    CX-21), in the shape a real one gives (tests/recorded/codex/thread_list.json, CX-22)."""
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if "id" not in m:
            continue
        p, res = m.get("params") or {}, None
        if m.get("method") == "thread/list":
            res = {"data": codex_threads(world), "nextCursor": None}
        elif m.get("method") == "thread/name/set":
            codex_threads(world, lambda ts: [t.update(name=p.get("name")) for t in ts if t["id"] == p.get("threadId")])
            res = {}
        elif m.get("method") == "initialize":
            res = {"userAgent": "demo"}
        elif m.get("method") == "model/list":  # AG-9 (#462)
            res = {"data": CODEX_MODELS, "nextCursor": None}
        out = {"jsonrpc": "2.0", "id": m["id"], **({"result": res} if res is not None else {"error": {"message": "the demo's Codex only lists"}})}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()
    return 0


def codex_queue(world, argv):
    """DEMO-13, CX-8: `codex queue --thread <id> --message <text>`: the thread's holder (its desktop app) runs the text:
    a turn starts in its history, as Codex writes one."""
    a = dict(zip(argv[::2], argv[1::2]))
    sid, text, now = a.get("--thread"), a.get("--message") or "", time.time()
    hit = [t for t in codex_threads(world) if t["id"] == sid]
    if not hit:
        sys.stderr.write("no such thread\n")
        return 1
    iso = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now))
    with open(hit[0]["path"], "a", encoding="utf-8") as f:
        for r in ({"timestamp": iso, "type": "event_msg", "payload": {"type": "task_started"}},
                  {"timestamp": iso, "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    codex_threads(world, lambda ts: [t.update(updatedAt=int(now)) for t in ts if t["id"] == sid])
    return 0


def codex_exec(text):
    """DEMO-13, CX-13: Codex's helper (codex exec --json): a recap of each session in the prompt, from its first prompt
    and the last thing Codex said, as its events on stdout. Asks no model."""
    items = []
    for i, part in enumerate(re.split(r"^=== Session \d+$", text, flags=re.M)[1:], 1):
        first = re.search(r"Its first prompt: (.*)", part)
        said = re.findall(r"^Codex: (.*)$", part, re.M)
        task = re.split(r"(?<=[.!?])\s", first[1] if first else "")[0][:120]
        items.append({"id": i, "task": task, "done": (said[-1] if said else task)[:120], "next": "", "waits": "none"})
    for ev in ({"type": "thread.started"}, {"type": "turn.started"},
               {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps({"items": items})}},
               {"type": "turn.completed", "usage": {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}}):
        sys.stdout.write(json.dumps(ev) + "\n")
    return 0 if items else 1


def main(argv):
    if argv[:1] == ["claude"] and "stream-json" in argv:
        return claude_stream()
    if argv[:2] == ["codex", "app-server"]:
        return codex(os.environ["MYCENTER_DEMO_WORLD"])
    if argv[:2] == ["codex", "queue"]:
        return codex_queue(os.environ["MYCENTER_DEMO_WORLD"], argv[2:])
    if argv[:2] == ["codex", "exec"]:
        return codex_exec(sys.stdin.read())
    with open(os.environ["MYCENTER_DEMO_WORLD"], encoding="utf-8") as f:
        w = json.load(f)
    with open(w["scenario"], encoding="utf-8") as f:
        sc = json.load(f)
    tool = GH(sc, w["now"], os.path.join(os.path.dirname(os.environ["MYCENTER_DEMO_WORLD"]), "gh-approved.json")) if argv[0] == "gh" else Claude() if argv[0] == "claude" else TC(sc, w["now"], w["mock"], os.path.join(os.path.dirname(os.environ["MYCENTER_DEMO_WORLD"]), "tc-approved.json"))
    out, code = tool.run(argv[1:], sys.stdin.read()) if isinstance(tool, Claude) else tool.run(argv[1:])
    sys.stdout.write(out)
    if code:
        sys.stderr.write(f"{argv[0]} (MY CENTER demo): no answer for {' '.join(argv[1:3])[:80]}\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
