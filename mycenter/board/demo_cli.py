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


class TC:
    def __init__(self, sc, now, mock):
        self.sc, self.now, self.base = sc, now, mock.rstrip("/") + "/tc"
        self.t = sc.get("teamcity", {})

    def builds(self, branch):
        out = []
        for k, (br, chain) in enumerate(self.t.get("builds", {}).items()):
            if br != branch:
                continue
            ids = [9000 + k * 10 + i for i in range(len(chain))]
            for i, b in reversed(list(enumerate(chain))):
                bt = "Payments_" + re.sub(r"\W+", "", b["name"])
                out.append({"id": ids[i], "number": f"{120 + k}", "status": b.get("status"), "state": b.get("state", "finished"),
                            "buildTypeId": bt, "webUrl": f"{self.base}/buildConfiguration/{bt}/{ids[i]}", "composite": False,
                            "buildType": {"name": b["name"], "projectName": "Acme / " + self.t.get("project", "Demo")},
                            "snapshot-dependencies": {"build": [{"id": ids[d]} for d in b.get("deps", [])]}})
        return {"build": out}

    def run(self, args):
        if args[:1] != ["api"] or len(args) < 2:
            return "", 1
        path = args[1]
        if path.startswith("/app/rest/server"):
            return json.dumps({"version": "2025.11 (build 199999)"}), 0
        if path.startswith("/app/rest/users/current"):
            return json.dumps({"name": "You", "username": "you"}), 0
        m = re.search(r"locator=([^&]*)", path)
        if path.startswith("/app/rest/builds") and m:
            br = re.search(r"branch:\(name:([^)]*)\)", urllib.parse.unquote(m[1]))
            return json.dumps(self.builds(br[1] if br else "")), 0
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
    tool = GH(sc, w["now"]) if argv[0] == "gh" else Claude() if argv[0] == "claude" else TC(sc, w["now"], w["mock"])
    out, code = tool.run(argv[1:])
    sys.stdout.write(out)
    if code:
        sys.stderr.write(f"{argv[0]} (MY CENTER demo): no answer for {' '.join(argv[1:3])[:80]}\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
