"""DEMO-6, DEMO-9: the demo's sources: one stdlib HTTP server that plays Jira (under /jira), Bitbucket Server (under
/bb), Exchange Web Services (/ews/exchange.asmx: the inbox and the work calendar) and an iCal calendar (/calendar.ics:
a personal one) and GitLab (under /gl: its pipelines, CI-1) for the board, from the scenario's "jira", "bitbucket",
"mail", "calendar" and "gitlab" (demo/scenario.json).

It answers in the shapes the board reads (the same parsers as for the real systems), with the world's times fixed when
it starts. A search is not a JQL engine: it knows the parts the board asks with (my issues, unresolved, a sprint, keys)."""
import calendar, hashlib, html, json, re, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mycenter.board.demo import when


def jira_time(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000+0000", time.gmtime(t))


def ics_time(t):
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(t))


class World:
    """The scenario's sources at one moment (now): what each endpoint answers."""

    def __init__(self, sc, now, base):
        self.sc, self.now, self.base = sc, now, base.rstrip("/")
        self.people = sc.get("people", {})
        self.jira = sc.get("jira", {})
        self.prs = sc.get("bitbucket", {}).get("prs", [])
        self.me = self.jira.get("me", "you")
        self.gl = sc.get("gitlab", {})
        self.played: set = set()
        self.jk = sc.get("jenkins", {})
        self.gt = sc.get("gitea", {})
        self.answered: set = set()  # CI-10: the input steps the user answered (Jenkins keeps it; the demo, while it runs)  # CI-10: the manual jobs the user played (GitLab keeps it; the demo, while it runs)

    def t(self, rel):
        return when(rel, self.now)

    # ---- Jira
    def juser(self, name):
        return name and {"name": name, "key": name, "displayName": self.people.get(name, name),
                         "emailAddress": f"{name}@acme.example", "active": True}

    def issue(self, i, n, fields=None, changelog=False):
        f = {"summary": i["summary"], "issuetype": {"name": i.get("type", "Task")},
             "status": {"name": i["status"], "statusCategory": {"key": i.get("category", "indeterminate")}},
             "created": jira_time(self.t(i["created"])), "updated": jira_time(self.t(i["updated"])),
             "assignee": self.juser(i.get("assignee")), "reporter": self.juser(i.get("reporter")),
             "description": i.get("description", ""), "components": [],
             "comment": {"total": len(i.get("comments", [])), "comments": [
                 {"id": str(n * 100 + k), "author": self.juser(c["who"]), "body": c["text"], "created": jira_time(self.t(c["at"]))}
                 for k, c in enumerate(i.get("comments", []))]}}
        if fields:
            want = set(fields.split(","))
            f = {k: v for k, v in f.items() if k in want}
        out = {"id": str(10000 + n), "key": i["key"], "fields": f}
        if changelog:
            a = i.get("assigned")
            out["changelog"] = {"histories": [{"author": self.juser(a["by"]), "created": jira_time(self.t(a["at"])),
                                               "items": [{"field": "assignee", "to": self.me}]}] if a else []}
        return out

    def search(self, jql):
        q, issues = jql or "", list(enumerate(self.jira.get("issues", [])))
        keys = re.search(r"(?:key|issuekey)\s+in\s*\(([^)]*)\)", q, re.I) or re.search(r"(?:key|issuekey)\s*=\s*\"?([A-Z]+-\d+)", q, re.I)
        if keys:
            want = {k.strip().strip('"') for k in keys.group(1).split(",")}
            issues = [(n, i) for n, i in issues if i["key"] in want]
        where = re.split(r"\s+ORDER\s+BY\s+", q, flags=re.I)[0]
        if re.search(r"\bsprint\s*=", where, re.I):
            issues = [(n, i) for n, i in issues if i.get("sprint")]
        if re.search(r"assignee\s*=\s*currentUser\(\)", where, re.I) and not re.search(r"\bOR\b", where):
            issues = [(n, i) for n, i in issues if i.get("assignee") == self.me]
        if re.search(r"resolution\s*=\s*Unresolved|statusCategory\s*!=\s*Done", where, re.I):
            issues = [(n, i) for n, i in issues if i.get("category") != "done"]
        return sorted(issues, key=lambda x: -self.t(x[1]["updated"]))

    def jira_get(self, path, qs):
        if path == "/rest/api/2/myself":
            return self.juser(self.me)
        if path == "/rest/api/2/serverInfo":
            return {"version": "9.12.0", "deploymentType": "Server"}
        if path == "/rest/api/2/project":
            return [{"id": str(n), "key": k, "name": v} for n, (k, v) in enumerate(self.jira.get("projects", {}).items())]
        if path in ("/rest/api/2/search", "/rest/api/3/search/jql"):
            found = self.search(qs.get("jql", ""))
            return {"startAt": 0, "maxResults": len(found), "total": len(found), "issues": [self.issue(i, n, qs.get("fields")) for n, i in found]}
        m = re.fullmatch(r"/rest/api/2/issue/([A-Z]+-\d+)(/remotelink)?", path)
        if m:
            if m[2]:
                return []
            for n, i in enumerate(self.jira.get("issues", [])):
                if i["key"] == m[1]:
                    return self.issue(i, n, qs.get("fields"), "changelog" in qs.get("expand", ""))
            return None
        if path == "/rest/api/2/user":
            return self.juser(qs.get("username") or qs.get("accountId") or self.me)
        sp = self.jira.get("sprint") or {}
        if path == "/rest/agile/1.0/board":
            return {"values": [{"id": sp.get("board", 1), "name": "Payments", "type": "scrum"}], "isLast": True}
        if re.fullmatch(r"/rest/agile/1.0/board/\d+/configuration", path):  # what offering the board as a choice asks
            return {"id": sp.get("board", 1), "name": "Payments", "filter": {"id": "1"}}
        if re.fullmatch(r"/rest/agile/1.0/board/\d+/sprint", path):
            return {"values": [{"id": sp.get("id", 1), "name": sp.get("name", "Sprint"), "state": "active"}], "isLast": True}
        if path.startswith("/rest/dev-status/"):
            return {"detail": []}
        if path in ("/rest/api/2/filter/favourite", "/rest/api/2/field"):
            return []
        return None

    # ---- Bitbucket
    def buser(self, name):
        return {"name": name, "slug": name, "displayName": self.people.get(name, name), "emailAddress": f"{name}@acme.example"}

    def sha(self, p):
        return hashlib.sha1(f"{p['project']}/{p['repo']}#{p['id']}".encode()).hexdigest()

    def pr(self, p):
        repo = {"slug": p["repo"], "name": p["repo"], "project": {"key": p["project"]}}
        head = self.sha(p)
        return {"id": p["id"], "title": p["title"], "state": "OPEN", "draft": False,
                "createdDate": int(self.t(p["created"]) * 1000), "updatedDate": int(self.t(p["updated"]) * 1000),
                "fromRef": {"id": "refs/heads/" + p["branch"], "displayId": p["branch"], "latestCommit": head, "repository": repo},
                "toRef": {"id": "refs/heads/main", "displayId": "main", "repository": repo},
                "author": {"user": self.buser(p["author"]), "role": "AUTHOR"},
                "reviewers": [{"user": self.buser(r["who"]), "status": r["status"], "role": "REVIEWER",
                               "lastReviewedCommit": head if r["status"] != "UNAPPROVED" else None} for r in p.get("reviewers", [])],
                "properties": {"commentCount": sum(1 + len(c.get("replies", [])) for c in p.get("threads", [])),
                               "openTaskCount": 0, "resolvedTaskCount": 0},  # no mergeResult: Bitbucket's /merge says it
                "links": {"self": [{"href": f"{self.base}/bb/projects/{p['project']}/repos/{p['repo']}/pull-requests/{p['id']}"}]}}

    def find_pr(self, proj, repo, n):
        return next((p for p in self.prs if p["project"] == proj and p["repo"] == repo and str(p["id"]) == str(n)), None)

    def bb_get(self, path, qs):
        if path == "/rest/api/1.0/application-properties":
            return {"version": "8.19.0", "displayName": "Bitbucket"}
        if path == "/rest/api/1.0/dashboard/pull-requests":
            role = qs.get("role", "")
            ps = [p for p in self.prs if (role == "AUTHOR" and p["author"] == self.me) or
                  (role == "REVIEWER" and any(r["who"] == self.me for r in p.get("reviewers", [])))]
            return {"values": [self.pr(p) for p in ps], "isLastPage": True}
        m = re.fullmatch(r"/rest/build-status/1.0/commits/([0-9a-f]+)", path)
        if m:  # CI-9: the head commit's builds, named after the scenario's TeamCity chain of its branch
            p = next((p for p in self.prs if self.sha(p) == m[1]), None)
            c = (p or {}).get("checks", "")
            chain = self.sc.get("teamcity", {}).get("builds", {}).get((p or {}).get("branch"), [])
            st = lambda b: {"running": "INPROGRESS"}.get(b.get("state"), "FAILED" if b.get("status") == "FAILURE" else "SUCCESSFUL")
            vals = [{"key": b["name"], "name": "Acme / Payments / " + b["name"], "state": st(b), "url": f"{self.base}/tc/build/{i}"}
                    for i, b in enumerate(chain)] or ([{"key": "build", "name": "Build", "url": f"{self.base}/tc/build/0",
                                                       "state": {"failed": "FAILED", "inProgress": "INPROGRESS"}.get(c, "SUCCESSFUL")}] if c else [])
            return {"values": vals, "size": len(vals), "isLastPage": True}
        m = re.fullmatch(r"/rest/build-status/1.0/commits/stats/([0-9a-f]+)", path)
        if m:
            p = next((p for p in self.prs if self.sha(p) == m[1]), None)
            c = (p or {}).get("checks", "")
            return {"successful": int(c == "success"), "failed": int(c == "failed"), "inProgress": int(c == "inProgress")}
        m = re.fullmatch(r"/rest/api/1.0/projects/([^/]+)/repos/([^/]+)/pull-requests(?:/(\d+)(?:/(activities|merge))?)?", path)
        if not m:
            return None
        if not m[3]:  # the repository's pull requests (by branch: "at")
            at = qs.get("at", "")
            return {"values": [self.pr(p) for p in self.prs if p["project"] == m[1] and p["repo"] == m[2]
                               and (not at or at.endswith("/" + p["branch"]) or at == p["branch"])], "isLastPage": True}
        p = self.find_pr(m[1], m[2], m[3])
        if not p:
            return None
        if m[4] == "merge":
            v = p.get("vetoes", [])
            return {"canMerge": not v, "conflicted": False, "outcome": "CLEAN", "vetoes": v}
        if m[4] == "activities":
            acts = []
            for k, c in enumerate(p.get("threads", [])):
                ts = int(self.t(c["at"]) * 1000)
                acts.append({"id": k, "action": "COMMENTED", "commentAction": "ADDED", "createdDate": ts, "user": self.buser(c["who"]),
                             "comment": {"id": 500 + k, "text": c["text"], "author": self.buser(c["who"]), "createdDate": ts, "state": "OPEN",
                                         "comments": [{"id": 600 + k * 10 + j, "text": r["text"], "author": self.buser(r["who"]),
                                                       "createdDate": int(self.t(r["at"]) * 1000), "comments": []}
                                                      for j, r in enumerate(c.get("replies", []))]}})
            return {"values": acts, "isLastPage": True}
        return {k: v for k, v in self.pr(p).items() if k != "properties"}  # a pull request's own read has none

    # ---- GitLab (CI-1, CI-7, CI-11): one project's pipelines by branch, newest first; a "prev" is the status of the
    # pipeline before it; a "manual" one waits at its manual jobs until the user plays them (CI-10)
    def gl_time(self, t):
        return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))

    def gl_all(self):
        out, n = [], 9000
        for k, (br, chain) in enumerate(self.gl.get("pipelines", {}).items()):
            for i, p in enumerate(chain):
                if p.get("prev"):
                    n += 1
                    out.append(self.gl_one(n, br, p, k, i, prev=True))
            for i, p in enumerate(chain):
                n += 1
                out.append(self.gl_one(n, br, p, k, i))
        return sorted(out, key=lambda p: -p["id"])

    def gl_one(self, pid, br, p, k, i, prev=False):
        t0 = self.now - 3600 * (k + 1) - 600 * i - (86400 if prev else 0)
        st = p["prev"] if prev else p.get("status", "success")
        if st == "manual" and pid * 10 + 2 in self.played:
            st = "running"
        proj = self.gl.get("project", "acme/none")
        return {"id": pid, "iid": pid - 8900, "project_id": 77, "sha": hashlib.sha1(f"{br}{pid}".encode()).hexdigest(),
                "ref": br, "status": st, "source": "push" if not prev and st != "manual" else "web", "name": None,
                "created_at": self.gl_time(t0), "updated_at": self.gl_time(t0 + 300),
                "web_url": f"{self.base}/gl/{proj}/-/pipelines/{pid}", "_by": p.get("by") or "you",
                "_failed": [] if prev else p.get("failed", []), "_manual": [] if prev else p.get("manual", [])}

    def gl_jobs(self, p, scope):
        proj = self.gl.get("project", "acme/none")
        url = lambda j: f"{self.base}/gl/{proj}/-/jobs/{j}"
        if scope == "manual" and p["status"] == "manual":
            return [{"id": p["id"] * 10 + 2, "name": j["name"], "stage": j.get("stage", "deploy"), "status": "manual",
                     "allow_failure": False, "web_url": url(p["id"] * 10 + 2)} for j in p["_manual"][:1]]
        if scope == "failed" and p["status"] == "failed":
            return [{"id": p["id"] * 10 + 1 + k, "name": j["name"], "stage": j.get("stage", "test"), "status": "failed",
                     "allow_failure": False, "failure_reason": "script_failure", "web_url": url(p["id"] * 10 + 1 + k)}
                    for k, j in enumerate(p["_failed"])]
        return []

    def gl_get(self, path, qs):
        proj = self.gl.get("project", "acme/none")
        if path == "/api/v4/user":
            return {"id": 1, "username": self.me, "name": self.people.get(self.me, self.me)}
        if path == "/api/v4/version":
            return {"version": "18.6.1", "revision": "demo"}
        if path == "/api/v4/merge_requests":  # mine, or those I review (PR-1..PR-8 on GitLab)
            got = [x for x in self.gl.get("mrs", []) if (qs.get("scope") == "created_by_me" and x["author"] == self.me)
                   or (qs.get("reviewer_username") and qs["reviewer_username"] in x.get("reviewers", []))]
            return [self.gl_mr(x) for x in got]
        m = re.fullmatch(r"/api/v4/projects/([^/]+)(/.*)?", path)
        if not m or urllib.parse.unquote(m[1]) not in (proj, "77"):
            return None
        rest, all_ = m[2] or "", self.gl_all()
        if not rest:
            return {"id": 77, "path_with_namespace": proj, "default_branch": self.gl.get("default", "main"),
                    "web_url": f"{self.base}/gl/{proj}",
                    "permissions": {"project_access": {"access_level": self.gl.get("access", 30)}, "group_access": None}}
        m = re.fullmatch(r"/repository/branches/([^/]+)", rest)
        if m:  # the default branch is protected, and Developers may push to it (CI-7: they may play its manual job)
            br = urllib.parse.unquote(m[1])
            return {"name": br, "protected": br == self.gl.get("default", "main"), "developers_can_push": True,
                    "developers_can_merge": True, "default": br == self.gl.get("default", "main"),
                    "web_url": f"{self.base}/gl/{proj}/-/tree/{br}"} if br in self.gl.get("pipelines", {}) else None
        m = re.fullmatch(r"/issues/(\d+)/notes", rest)
        if m:  # the newest notes first, a person's after GitLab's own (#214: a list's comment news)
            i = next((i for i in self.gl.get("issues", []) if str(i["iid"]) == m[1]), None)
            if not i:
                return None
            at = self.gl_time(self.t(i["updated"]))
            return [{"id": 900 + i["iid"] * 10 + k, "system": False, "body": f"Update {k + 1} on: {i['title']}", "author": self.gl_user(i["author"]),
                     "created_at": at, "noteable_iid": i["iid"]} for k in range(i.get("notes", 0))][::-1]
        if rest == "/issues":  # #214: a list's issues by GitLab's own filters (labels, state, search)
            want = [x for x in (qs.get("labels") or "").split(",") if x]
            got = [i for i in self.gl.get("issues", []) if all(w in i.get("labels", []) for w in want)
                   and (qs.get("search") or "").lower() in i["title"].lower() and qs.get("state", "opened") in ("opened", "all")]
            got.sort(key=lambda i: -self.t(i["updated"]))
            return [self.gl_issue(i) for i in got[:int(qs.get("per_page", 20))]]
        m = re.fullmatch(r"/merge_requests/(\d+)/notes", rest)
        if m:  # SRC-14 (#470): a merge request's notes, the newest first, as a list's comment news reads them
            x = next((x for x in self.gl.get("mrs", []) if str(x["iid"]) == m[1]), None)
            if not x:
                return None
            notes = [n for d in self.gl_discussions(x) for n in d["notes"]]
            return sorted(({**n, "noteable_iid": x["iid"]} for n in notes), key=lambda n: n["created_at"], reverse=True)
        m = re.fullmatch(r"/merge_requests(?:/(\d+)(/discussions)?)?", rest)
        if m and not m[1]:  # a branch's merge requests (a session's card)
            return [self.gl_mr(x) for x in self.gl.get("mrs", []) if x["branch"] == qs.get("source_branch", x["branch"])]
        x = next((x for x in self.gl.get("mrs", []) if m and str(x["iid"]) == m[1]), None)
        if m and not x:
            return None
        if m and m[2]:
            return self.gl_discussions(x)
        if m:
            return self.gl_mr(x, one=True)
        if rest == "/pipelines":
            got = all_
            if "username" in qs:
                got = [p for p in got if p["_by"] == qs["username"]]
            if "ref" in qs:
                got = [p for p in got if p["ref"] == qs["ref"]]
            if "status" in qs:
                got = [p for p in got if p["status"] == qs["status"]]
            return [{k: v for k, v in p.items() if not k.startswith("_")} for p in got[:int(qs.get("per_page", 20))]]
        m = re.fullmatch(r"/pipelines/(\d+)/(jobs|test_report)", rest)
        p = next((x for x in all_ if m and x["id"] == int(m[1])), None)
        if m and m[2] == "jobs":
            return self.gl_jobs(p, qs.get("scope[]", "")) if p else []
        if m:
            fails = [{"status": "failed", "name": t["name"], "classname": t.get("class", ""), "system_output": t.get("output", "")}
                     for j in (p or {}).get("_failed", []) for t in j.get("tests", [])]
            return {"total_count": len(fails) + 12, "failed_count": len(fails),
                    "test_suites": [{"name": "unit", "total_count": len(fails) + 12, "failed_count": len(fails), "test_cases": fails}]}
        return None

    def gl_user(self, name):
        return {"id": 100 + sorted(self.people).index(name) if name in self.people else 199, "username": name,
                "name": self.people.get(name, name), "state": "active", "web_url": f"{self.base}/gl/{name}"}

    def gl_mr(self, x, one=False):
        """A merge request as GitLab's list gives it, and with one=True as its own read does (its head pipeline)."""
        proj = self.gl.get("project", "acme/none")
        sha = hashlib.sha1(f"{x['branch']}!{x['iid']}".encode()).hexdigest()
        mr = {"id": 7000 + x["iid"], "iid": x["iid"], "project_id": 77, "title": x["title"], "state": "opened",
              "created_at": self.gl_time(self.t(x["created"])), "updated_at": self.gl_time(self.t(x["updated"])),
              "target_branch": self.gl.get("default", "main"), "source_branch": x["branch"], "author": self.gl_user(x["author"]),
              "reviewers": [self.gl_user(r) for r in x.get("reviewers", [])], "draft": False, "sha": sha,
              "detailed_merge_status": x.get("status", "mergeable"), "has_conflicts": False,
              "user_notes_count": sum(1 + len(t.get("replies", [])) for t in x.get("threads", [])),
              "web_url": f"{self.base}/gl/{proj}/-/merge_requests/{x['iid']}", "references": {"full": f"{proj}!{x['iid']}"}}
        if one:
            ps = [p for p in self.gl_all() if p["ref"] == x["branch"]]
            st = x.get("pipeline") or (ps[0]["status"] if ps else None)
            mr["head_pipeline"] = {"id": ps[0]["id"] if ps else 9900 + x["iid"], "status": st,
                                   "web_url": ps[0]["web_url"] if ps else f"{self.base}/gl/{proj}/-/pipelines/{9900 + x['iid']}"} if st else None
        return mr

    def gl_issue(self, i):
        proj = self.gl.get("project", "acme/none")
        return {"id": 5000 + i["iid"], "iid": i["iid"], "project_id": 77, "title": i["title"], "state": "opened",
                "created_at": self.gl_time(self.t(i["created"])), "updated_at": self.gl_time(self.t(i["updated"])),
                "labels": i.get("labels", []), "author": self.gl_user(i["author"]), "assignees": [], "user_notes_count": i.get("notes", 0),
                "web_url": f"{self.base}/gl/{proj}/-/issues/{i['iid']}", "references": {"full": f"{proj}#{i['iid']}"}}

    def gl_discussions(self, x):
        out = []
        for k, t in enumerate(x.get("threads", [])):
            notes = [{"id": 800 + k * 10 + j, "type": "DiffNote" if t.get("line") else None, "body": n["text"], "author": self.gl_user(n["who"]),
                      "created_at": self.gl_time(self.t(n["at"])), "system": False, "resolvable": bool(t.get("line")),
                      "resolved": False} for j, n in enumerate([t] + t.get("replies", []))]
            out.append({"id": hashlib.sha1(f"{x['iid']}/{k}".encode()).hexdigest(), "individual_note": not t.get("line"), "notes": notes})
        return out

    def gl_trace(self, path):
        m = re.fullmatch(r"/api/v4/projects/[^/]+/jobs/(\d+)/trace", path)
        if not m:
            return None
        p = next((x for x in self.gl_all() if x["id"] == int(m[1]) // 10), None)
        j = ((p or {}).get("_failed") or [{}])[0]
        t = self.gl_time(self.now - 3600).replace(".000Z", ".026123Z")
        lines = (["00O \x1b[0KRunning with gitlab-runner 19.6.2\x1b[0;m", "00O+section_start:1700000000:step_script\r\x1b[0K",
                  "00O+\x1b[0K\x1b[36;1mExecuting \"step_script\" stage of the job script\x1b[0;m\x1b[0;m"]
                 + ["01O " + x for x in j.get("log", ["make test", "FAIL"])]
                 + ["00O section_end:1700000060:step_script\r\x1b[0K", "00O \x1b[31;1mERROR: Job failed: exit status 1\x1b[0;m"])
        return "".join(f"{t} {x}\n" for x in lines)

    def gl_post(self, path):
        """CI-10: playing a manual job the user may play."""
        m = re.fullmatch(r"/api/v4/projects/[^/]+/jobs/(\d+)/play", path)
        if not m or self.gl.get("access", 30) < 30:
            return None
        p = next((x for x in self.gl_all() if x["id"] == int(m[1]) // 10 and x["status"] == "manual"), None)
        if not p:
            return None
        self.played.add(int(m[1]))
        return {"id": int(m[1]), "status": "pending"}

    # ---- Jenkins (CI-1, CI-7, CI-11): the scenario's jobs; a multibranch job's branches each have their builds, newest
    # first, and a "prev" is the result of the build before it; a running build at an "input" waits until it is answered
    def jk_url(self, job, branch=None, n=None):
        from mycenter.sources.ci import jenkins as jk
        p = self.base + "/jk" + jk.job_path(job) + (jk.branch_seg(branch) if branch else "")
        return p + (f"/{n}/" if n else "/")

    def jk_builds(self, job, branch):
        j = self.jk.get("jobs", {}).get(job) or {}
        chain = (j.get("branches") or {}).get(branch, []) if j.get("multibranch") else j.get("builds", [])
        out, n = [], 40 + 10 * sorted(j.get("branches") or {"": 0}).index(branch) if j.get("multibranch") else 40
        for i, b in enumerate(reversed(chain)):
            if b.get("prev"):
                n += 1
                out.append(self.jk_build(job, branch, n, {"result": b["prev"], "by": b.get("by"), "author": b.get("author")}, i + 1, prev=True))
            n += 1
            out.append(self.jk_build(job, branch, n, b, i))
        return sorted(out, key=lambda x: -x["number"])

    def jk_build(self, job, branch, n, b, i, prev=False):
        t0 = (self.now - 3600 * (i + 1) - (86400 if prev else 0)) * 1000
        building = bool(b.get("building"))  # an answered input lets it go on: it still runs
        return {"_class": "org.jenkinsci.plugins.workflow.job.WorkflowRun", "number": n, "url": self.jk_url(job, branch, n),
                "result": None if b.get("building") else b.get("result", "SUCCESS"), "building": building,
                "inProgress": building, "timestamp": int(t0), "duration": 0 if b.get("building") else 240000,
                "displayName": f"#{n}",
                "actions": [{"_class": "hudson.model.CauseAction", "causes": [{"_class": "hudson.model.Cause$UserIdCause",
                                                                               "userId": b.get("by") or "you", "userName": b.get("by") or "you"}]}],
                "changeSets": [],  # a build started by hand with no new commits has none (as the recorded ones)
                "_b": b}

    def jk_find(self, path):
        """(job, branch, build, rest) of a path under /jk."""
        from mycenter.sources.ci import jenkins as jk
        for job, j in self.jk.get("jobs", {}).items():
            base = jk.job_path(job)
            if not path.startswith(base + "/") and path != base:
                continue
            rest, branch = path[len(base):], None
            if j.get("multibranch"):
                for br in j.get("branches", {}):
                    seg = jk.branch_seg(br)
                    if rest.startswith(seg + "/") or rest == seg:
                        rest, branch = rest[len(seg):], br
                        break
            m = re.match(r"/(\d+)(/.*)$", rest)
            if m:
                b = next((x for x in self.jk_builds(job, branch) if x["number"] == int(m[1])), None)
                return job, branch, b, m[2]
            return job, branch, None, rest
        return None, None, None, path

    def jk_get(self, path, qs):
        if path == "/me/api/json":
            return {"_class": "hudson.model.User", "id": self.me}
        if path == "/api/json":
            if "mode" in qs.get("tree", ""):
                return {"_class": "hudson.model.Hudson", "mode": "NORMAL"}
            return {"_class": "hudson.model.Hudson", "jobs": [{"_class": "jenkins.branch.OrganizationFolder", "name": n.split("/")[0]}
                                                              for n in sorted({j.split("/")[0] for j in self.jk.get("jobs", {})})]}
        job, branch, b, rest = self.jk_find(path)
        if not job:
            return None
        j = self.jk["jobs"][job]
        clean = lambda x: {k: v for k, v in x.items() if not k.startswith("_") or k == "_class"}
        if rest == "/api/json" and b is None:
            if "builds[" in qs.get("tree", ""):
                return {"_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob", "builds": [clean(x) for x in self.jk_builds(job, branch)]}
            if j.get("multibranch") and branch is None:
                return {"_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject", "name": job.split("/")[-1],
                        "jobs": [{"_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob", "name": urllib.parse.quote(br, safe="")}
                                 for br in sorted(j.get("branches", {}))]}
            return {"_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob", "name": job.split("/")[-1], "jobs": None}
        if not b:
            return None
        x = b["_b"]
        if rest == "/wfapi/pendingInputActions":
            return [{"id": "Deploy", "proceedText": "Proceed", "message": x["input"],
                     "inputs": [], "proceedUrl": f"/jk{self.jk_url(job, branch, b['number'])[len(self.base) + 3:]}wfapi/inputSubmit?inputId=Deploy",
                     "abortUrl": f"/jk{self.jk_url(job, branch, b['number'])[len(self.base) + 3:]}input/Deploy/abort",
                     "redirectApprovalUrl": f"/jk{self.jk_url(job, branch, b['number'])[len(self.base) + 3:]}input/"}] \
                if b["building"] and x.get("input") and b["number"] * 1000 + 1 not in self.answered else []
        if rest == "/wfapi/describe":
            return {"id": str(b["number"]), "name": b["displayName"], "status": b["result"] or "IN_PROGRESS",
                    "stages": [{"id": str(k), "name": nm, "status": st} for k, (nm, st) in enumerate(x.get("stages", []))]}
        if rest == "/testReport/api/json":
            cases = [{"className": t["class"], "name": t["name"], "status": "FAILED", "errorDetails": t.get("error")} for t in x.get("tests", [])]
            return {"_class": "hudson.tasks.junit.TestResult", "suites": [{"name": "ledger", "cases": cases}]} if cases else None
        return None

    def jk_log(self, path, qs):
        job, branch, b, rest = self.jk_find(path)
        if not b or rest != "/logText/progressiveText":
            return None
        lines = ["Started by user you", "[Pipeline] Start of Pipeline"] + b["_b"].get("log", ["make"]) + \
                ["[Pipeline] }", "[Pipeline] // stage", "[Pipeline] End of Pipeline", "Finished: " + (b["result"] or "SUCCESS")]
        text = "\n".join(lines) + "\n"
        return text[int(qs.get("start") or 0):], len(text)

    def jk_post(self, path):
        """CI-10: answering the input a running build waits at."""
        job, branch, b, rest = self.jk_find(path)
        if not b or not re.fullmatch(r"/input/[^/]+/proceedEmpty", rest) or not b["building"] or not b["_b"].get("input") \
                or b["number"] * 1000 + 1 in self.answered:
            return None
        self.answered.add(b["number"] * 1000 + 1)
        return ""

    # ---- Gitea (#223): its pull requests, their reviews, the comments on their lines and their head's status
    def gt_user(self, name):
        return {"id": 300 + sorted(self.people).index(name) if name in self.people else 399, "login": name, "full_name": self.people.get(name, name),
                "email": f"{name}@acme.example", "avatar_url": f"{self.base}/gt/avatars/{name}", "username": name}

    def gt_sha(self, p):
        return hashlib.sha1(f"gt:{p['repo']}#{p['number']}".encode()).hexdigest()

    def gt_repo(self, p):
        owner, name = p["repo"].split("/")
        return {"id": 41, "name": name, "owner": owner, "full_name": p["repo"]}

    def gt_issue(self, p):
        return {"id": 6000 + p["number"], "number": p["number"], "title": p["title"], "html_url": f"{self.base}/gt/{p['repo']}/pulls/{p['number']}",
                "user": self.gt_user(p["author"]), "state": "open", "comments": 0,
                "created_at": self.gl_time(self.t(p["created"])), "updated_at": self.gl_time(self.t(p["updated"])),
                "repository": self.gt_repo(p), "pull_request": {"merged": False, "merged_at": None, "draft": False,
                                                                 "html_url": f"{self.base}/gt/{p['repo']}/pulls/{p['number']}"}}

    def gt_pull(self, p):
        return {"id": 6000 + p["number"], "number": p["number"], "title": p["title"], "html_url": f"{self.base}/gt/{p['repo']}/pulls/{p['number']}",
                "state": "open", "draft": False, "mergeable": True, "merged": False, "user": self.gt_user(p["author"]),
                "head": {"ref": p["branch"], "sha": self.gt_sha(p), "label": p["branch"]}, "base": {"ref": "main", "label": "main"},
                "requested_reviewers": [self.gt_user(x) for x in p.get("requested", [])], "comments": 0,
                "created_at": self.gl_time(self.t(p["created"])), "updated_at": self.gl_time(self.t(p["updated"]))}

    def gt_find(self, repo, n):
        return next((p for p in self.gt.get("prs", []) if p["repo"] == repo and str(p["number"]) == str(n)), None)

    def gt_run(self, r):
        a = self.gt.get("actions") or {}
        at = self.gl_time(self.t(r["at"]))
        done = r.get("conclusion") is not None
        out = {"id": r["id"], "run_number": r["number"], "display_title": r.get("title", ""), "event": r.get("event", "push"),
               "path": f"{r['workflow']}@refs/heads/{r['branch']}", "head_branch": r["branch"], "head_sha": hashlib.sha1(str(r["id"]).encode()).hexdigest(),
               "status": "completed" if done else r.get("status", "in_progress"), "html_url": f"{self.base}/gt/{a['repo']}/actions/runs/{r['number']}",
               "actor": self.gt_user(r["actor"]), "trigger_actor": self.gt_user(r["actor"]), "run_attempt": 1, "repository_id": 41,
               "created_at": at, "started_at": at, "completed_at": at if done else "1970-01-01T00:00:00Z", "updated_at": at}
        if done:
            out["conclusion"] = r["conclusion"]
        return out

    def gt_actions(self, repo, rest, qs):
        """Gitea Actions (#223): a repository's workflows, its runs (by actor, branch, workflow), a run's jobs, a job's log."""
        a = self.gt.get("actions") or {}
        if not a or repo != a["repo"]:
            return None
        rs = sorted(a.get("runs", []), key=lambda r: -self.t(r["at"]))
        if rest == "":
            return {"id": 41, "name": repo.split("/")[1], "full_name": repo, "default_branch": a.get("default", "main"), "private": True,
                    "html_url": f"{self.base}/gt/{repo}"}
        if rest == "/actions/workflows":
            return {"workflows": [{"id": f, "name": n, "path": f".gitea/workflows/{f}", "state": "active"} for f, n in a.get("workflows", {}).items()],
                    "total_count": len(a.get("workflows", {}))}
        m = re.fullmatch(r"/actions/(?:workflows/([^/]+)/)?runs", rest)
        if m:
            got = [r for r in rs if (not m[1] or r["workflow"] == m[1]) and (not qs.get("branch") or r["branch"] == qs["branch"])
                   and (not qs.get("actor") or r["actor"] == qs["actor"])][:int(qs.get("limit") or 30)]
            return {"workflow_runs": [self.gt_run(r) for r in got], "total_count": len(got)}
        m = re.fullmatch(r"/actions/runs/(\d+)/jobs", rest)
        if m:
            r = next((r for r in rs if str(r["id"]) == m[1]), None)
            if not r:
                return None
            at = self.gl_time(self.t(r["at"]))
            return {"jobs": [{"id": r["id"] * 10, "run_id": r["id"], "name": r.get("job", "build"), "status": "completed", "conclusion": r.get("conclusion"),
                              "html_url": f"{self.base}/gt/{repo}/actions/runs/{r['number']}/jobs/0", "head_branch": r["branch"],
                              "started_at": at, "completed_at": at, "runner_name": "acme-runner",
                              "steps": [{"name": r.get("step", "Build"), "number": 1, "status": "completed", "conclusion": r.get("conclusion"),
                                         "started_at": at, "completed_at": at}]}], "total_count": 1}
        m = re.fullmatch(r"/actions/jobs/(\d+)/logs", rest)
        if m:
            r = next((r for r in rs if str(r["id"] * 10) == m[1]), None)
            return None if not r else "".join(f"{self.gl_time(self.t(r['at']))[:19]}.0000000Z {x}\n" for x in r.get("log", []))
        return None

    def gt_get(self, path, qs):
        m = re.fullmatch(r"/api/v1/repos/([^/]+/[^/]+)((?:/actions/.*)?)", path)
        if m and (m[2] or (self.gt.get("actions") or {}).get("repo") == m[1]):
            return self.gt_actions(m[1], m[2], qs)
        if path == "/api/v1/version":
            return {"version": "1.24.0"}
        if path == "/api/v1/user":
            return self.gt_user(self.me)
        if path == "/api/v1/repos/issues/search":
            prs = self.gt.get("prs", [])
            got = [p for p in prs if (qs.get("created") == "true" and p["author"] == self.me)
                   or (qs.get("review_requested") == "true" and self.me in p.get("requested", []))
                   or (qs.get("reviewed") == "true" and any(r["who"] == self.me for r in p.get("reviews", [])) and p["author"] != self.me)]
            return [self.gt_issue(p) for p in got]
        m = re.fullmatch(r"/api/v1/repos/([^/]+/[^/]+)/(pulls|issues|commits)(?:/([^/]+)(?:/(reviews|comments|status)(?:/(\d+)/(comments))?)?)?", path)
        if not m:
            return None
        repo, what, n, sub, rid = m[1], m[2], m[3], m[4], m[5]
        if what == "pulls" and not n:
            return [self.gt_pull(p) for p in self.gt.get("prs", []) if p["repo"] == repo]
        if what == "commits":
            p = next((p for p in self.gt.get("prs", []) if self.gt_sha(p) == n), None)
            st = (p or {}).get("status", "success")
            return {"state": st, "sha": n, "total_count": 1, "statuses": [{"id": 1, "status": st, "context": "ci/build", "description": "",
                                                                            "target_url": f"{self.base}/gt/{repo}/actions/runs/1"}]}
        p = self.gt_find(repo, n)
        if not p:
            return None
        if what == "issues" and sub == "comments":
            return []
        if sub == "reviews" and not rid:  # a review asked is an entry of its own, as Gitea keeps it
            asked = [{"id": 690 + k, "user": self.gt_user(x), "state": "REQUEST_REVIEW", "body": "", "commit_id": "", "stale": False, "official": True,
                      "dismissed": False, "comments_count": 0, "submitted_at": self.gl_time(self.t(p["created"])), "html_url": ""}
                     for k, x in enumerate(p.get("requested", []))]
            return asked + [{"id": 700 + k, "user": self.gt_user(r["who"]), "state": r["state"], "body": r.get("body", ""), "commit_id": self.gt_sha(p),
                     "stale": False, "official": True, "dismissed": False, "comments_count": len(r.get("comments", [])),
                     "submitted_at": self.gl_time(self.t(r["at"])), "html_url": f"{self.base}/gt/{repo}/pulls/{p['number']}#issuecomment-{700 + k}"}
                    for k, r in enumerate(p.get("reviews", []))]
        if sub == "reviews":
            r = p.get("reviews", [])[int(rid) - 700]
            return [{"id": 800 + j, "body": c["text"], "user": self.gt_user(r["who"]), "path": c["path"], "position": c["line"],
                     "original_position": c["line"], "commit_id": self.gt_sha(p), "pull_request_review_id": int(rid), "resolver": None,
                     "created_at": self.gl_time(self.t(c["at"])), "html_url": f"{self.base}/gt/{repo}/pulls/{p['number']}/files#issuecomment-{800 + j}"}
                    for j, c in enumerate(r.get("comments", []))]
        return self.gt_pull(p)

    # ---- Exchange (EWS): the answers are XML the board reads by its tags
    def mailbox(self, name, addr=None):
        e = html.escape
        return f"<t:Mailbox><t:Name>{e(self.people.get(name, name))}</t:Name><t:EmailAddress>{e(addr or name + '@acme.example')}</t:EmailAddress></t:Mailbox>"

    def ews_time(self, t):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))

    def message(self, k, m, body=False):
        e = html.escape
        names = lambda xs: "; ".join(self.people.get(x, x) for x in xs)
        return (f'<t:Message><t:ItemId Id="mail-{k}" ChangeKey="ck-{k}"/><t:Subject>{e(m["subject"])}</t:Subject>'
                f'<t:DateTimeReceived>{self.ews_time(self.t(m["at"]))}</t:DateTimeReceived>'
                f'<t:From>{self.mailbox(m["from"], m.get("addr"))}</t:From><t:DisplayTo>{e(names(m.get("to", [])))}</t:DisplayTo>'
                f'<t:DisplayCc>{e(names(m.get("cc", [])))}</t:DisplayCc><t:Importance>Normal</t:Importance><t:IsRead>false</t:IsRead>'
                + (f'<t:Body BodyType="Text">{e(m.get("body", ""))}</t:Body>' if body else "") + "</t:Message>")

    def meeting(self, k, c, body=False):
        e, start = html.escape, self.t(c["start"])
        org = c.get("organizer", self.me)
        resp = "Organizer" if org == self.me else "NoResponseReceived" if c.get("invite") else "Accept"
        return (f'<t:CalendarItem><t:ItemId Id="cal-{k}" ChangeKey="ck-{k}"/><t:Subject>{e(c["title"])}</t:Subject>'
                f'<t:Start>{self.ews_time(start)}</t:Start><t:End>{self.ews_time(start + 60 * c.get("minutes", 30))}</t:End>'
                f'<t:Location>{e(c.get("join") or c.get("room", ""))}</t:Location><t:MyResponseType>{resp}</t:MyResponseType>'
                f'<t:IsCancelled>false</t:IsCancelled><t:LegacyFreeBusyStatus>Busy</t:LegacyFreeBusyStatus><t:IsAllDayEvent>false</t:IsAllDayEvent>'
                f'<t:Organizer>{self.mailbox(org)}</t:Organizer>'
                + (f'<t:Body BodyType="Text">{e("Join: " + c["join"] if c.get("join") else "")}</t:Body>' if body else "") + "</t:CalendarItem>")

    def work_calendar(self):
        return [(k, c) for k, c in enumerate(self.sc.get("calendar", [])) if c.get("source", "exchange") == "exchange"]

    def ews(self, body):
        """The answer to an EWS request (its operation and folder decide), wrapped as EWS wraps it."""
        op = (re.search(r"<m:(\w+)[\s>]", body) or [None, "Unknown"])[1]
        if op == "GetFolder":
            inner = "<m:Folders><t:CalendarFolder><t:DisplayName>Calendar</t:DisplayName></t:CalendarFolder></m:Folders>"
        elif op == "ResolveNames":
            inner = f"<m:ResolutionSet><t:Resolution>{self.mailbox(self.me)}</t:Resolution></m:ResolutionSet>"
        elif op == "FindItem" and 'Id="inbox"' in body:
            mails = sorted(enumerate(self.sc.get("mail", [])), key=lambda x: -self.t(x[1]["at"]))
            inner = (f'<m:RootFolder TotalItemsInView="{len(mails)}"><t:Items>' + "".join(self.message(k, m) for k, m in mails)
                     + "</t:Items></m:RootFolder>")
        elif op == "FindItem" and "CalendarView" in body:
            a, b = re.search(r'StartDate="([^"]+)" EndDate="([^"]+)"', body).groups()
            span = [calendar.timegm(time.strptime(x[:19], "%Y-%m-%dT%H:%M:%S")) for x in (a, b)]
            items = [(k, c) for k, c in self.work_calendar() if span[0] <= self.t(c["start"]) < span[1]]
            inner = '<m:RootFolder><t:Items>' + "".join(self.meeting(k, c) for k, c in items) + "</t:Items></m:RootFolder>"
        elif op == "GetItem":
            parts = []
            for iid in re.findall(r'<t:ItemId Id="([^"]+)"', body):
                kind, _, k = iid.partition("-")
                if kind == "mail" and int(k) < len(self.sc.get("mail", [])):
                    parts.append(self.message(int(k), self.sc["mail"][int(k)], body=True))
                elif kind == "cal" and int(k) < len(self.sc.get("calendar", [])):
                    parts.append(self.meeting(int(k), self.sc["calendar"][int(k)], body=True))
            inner = "<m:Items>" + "".join(parts) + "</m:Items>"
        else:
            return (f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><m:{op}Response xmlns:m="m" xmlns:t="t">'
                    f'<m:ResponseMessages><m:{op}ResponseMessage ResponseClass="Error"><m:MessageText>not in the demo</m:MessageText>'
                    f'</m:{op}ResponseMessage></m:ResponseMessages></m:{op}Response></s:Body></s:Envelope>')
        return (f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
                f'<m:{op}Response xmlns:m="http://schemas.microsoft.com/exchange/services/2006/messages" '
                f'xmlns:t="http://schemas.microsoft.com/exchange/services/2006/types"><m:ResponseMessages>'
                f'<m:{op}ResponseMessage ResponseClass="Success"><m:ResponseCode>NoError</m:ResponseCode>{inner}'
                f'</m:{op}ResponseMessage></m:ResponseMessages></m:{op}Response></s:Body></s:Envelope>')

    # ---- Slack (DEMO-10): its Web API methods the board calls, under /slack/api/
    def slack(self, method, q):
        s = self.sc.get("slack", {})
        me, users = s.get("me", "U0YOU"), s.get("users", {})
        ts = lambda rel: f"{self.t(rel):.6f}"
        msg = lambda m: {"type": "message", "user": m["who"], "text": m["text"], "ts": ts(m["at"])}
        link = lambda ch, t: f"{self.base}/slack/archives/{ch}/p{t.replace('.', '')}"
        if method == "auth.test":
            return {"ok": True, "user_id": me, "user": users.get(me, "you"), "team": s.get("team", "Acme"), "team_id": "T0DEMO",
                    "url": self.base + "/slack/"}
        if method == "users.info":
            name = users.get(q.get("user"), q.get("user"))
            return {"ok": True, "user": {"id": q.get("user"), "name": name, "real_name": self.people.get(name, name),
                                         "profile": {"display_name": self.people.get(name, name)}}}
        if method == "conversations.list":
            return {"ok": True, "channels": [{"id": d["id"], "is_im": True, "user": d["with"]} for d in s.get("dms", [])]}
        if method == "conversations.history":
            d = next((d for d in s.get("dms", []) if d["id"] == q.get("channel")), None)
            return {"ok": True, "messages": [msg(m) for m in reversed((d or {}).get("messages", []))]}
        if method == "conversations.replies":
            for c in s.get("channels", []):
                for m in c["messages"]:
                    if c["id"] == q.get("channel") and ts(m["at"]) == q.get("ts"):
                        return {"ok": True, "messages": [msg(m)] + [{**msg(r), "thread_ts": ts(m["at"])} for r in m.get("replies", [])]}
            return {"ok": True, "messages": []}
        if method == "search.messages":
            query, out = q.get("query", ""), []
            for c in s.get("channels", []):
                for m in c["messages"]:
                    hit = (query.startswith(f"<@{me}>") and f"<@{me}>" in m["text"] and m["who"] != me) or \
                          (query.startswith(f"from:<@{me}>") and m["who"] == me)
                    if hit:
                        out.append({**msg(m), "channel": {"id": c["id"], "name": c["name"]}, "permalink": link(c["id"], ts(m["at"]))})
            return {"ok": True, "messages": {"matches": out}}
        return {"ok": False, "error": "unknown_method"}

    # ---- Linear (DEMO-10): its one query, under /linear/graphql
    def linear(self, query):
        lin = self.sc.get("linear", {})
        v = lin.get("viewer", {"id": "lin-you", "name": "You", "displayName": "you"})
        if "notifications" not in query:  # the connection's check: who and which workspace (DEMO-12: only what it asks)
            return {"data": {"viewer": {"name": v["name"]}, "organization": {"name": "Acme"}}}
        url = lambda i: f"{self.base}/linear/acme/issue/{i['identifier']}"
        nodes = []
        for k, n in enumerate(lin.get("notifications", [])):
            i = n["issue"]
            nodes.append({"id": f"notif-{k}", "type": n["type"], "createdAt": jira_time(self.t(n["at"])).replace(".000+0000", ".000Z"),
                          "readAt": None, "archivedAt": None, "snoozedUntilAt": None, "actor": {"name": n.get("actor")},
                          "issue": {"id": i["id"], "identifier": i["identifier"], "title": i["title"], "url": url(i),
                                    "state": {"type": i.get("state", "started")}, "assignee": None, "creator": None,
                                    "comments": {"nodes": [{"body": c["body"], "createdAt": jira_time(self.t(c["at"])).replace(".000+0000", ".000Z"),
                                                            "user": {"id": "lin-" + c["who"].split()[0].lower(), "name": c["who"]}, "botActor": None}
                                                           for c in i.get("comments", [])]}},
                          "comment": n.get("comment") and {"body": n["comment"]["body"], "url": url(i), "user": {"name": n["comment"]["user"]}}})
        assigned = [{"id": a["id"], "identifier": a["identifier"], "title": a["title"], "url": url(a),
                     "updatedAt": jira_time(self.t(a["updated"])).replace(".000+0000", ".000Z"), "state": {"name": a["state"]}}
                    for a in lin.get("assigned", [])]
        return {"data": {"viewer": v, "notifications": {"nodes": nodes}, "issues": {"assignedIssues": {"nodes": assigned}}}}

    # ---- iCal: the personal calendar
    def ics(self):
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//MY CENTER demo//EN"]
        for k, e in enumerate(self.sc.get("calendar", [])):
            if e.get("source", "exchange") != "ical":
                continue
            start = self.t(e["start"])
            org = e.get("organizer", self.me)
            lines += ["BEGIN:VEVENT", f"UID:demo-{k}@acme.example", f"DTSTAMP:{ics_time(self.now)}",
                      f"DTSTART:{ics_time(start)}", f"DTEND:{ics_time(start + 60 * e.get('minutes', 30))}",
                      f"SUMMARY:{e['title']}", f"ORGANIZER;CN={self.people.get(org, org)}:mailto:{org}@acme.example",
                      f"ATTENDEE;CN=You;PARTSTAT={'NEEDS-ACTION' if e.get('invite') else 'ACCEPTED'}:mailto:{self.me}@acme.example"]
            if e.get("join"):
                lines += [f"LOCATION:{e['join']}", f"DESCRIPTION:Join: {e['join']}"]
            lines.append("END:VEVENT")
        return "\r\n".join(lines + ["END:VCALENDAR"]) + "\r\n"


def serve(sc, now, port, host="127.0.0.1"):
    """Start the sources' server in a thread: -> (server, its base URL)."""
    base = f"http://{host}:{port}"
    world = World(sc, now, base)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def answer(self, body, ctype="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            qs = dict(urllib.parse.parse_qsl(u.query))
            if u.path.startswith("/slack/api/"):
                return self.answer(json.dumps(world.slack(u.path[len("/slack/api/"):], qs)).encode())
            if u.path.startswith("/gt/"):
                d = world.gt_get(u.path[3:], qs)
                if isinstance(d, str):  # a job's log is text
                    return self.answer(d.encode(), "text/plain")
                if d is None:
                    self.send_response(404)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"message": "not found"}')
                    return
                return self.answer(json.dumps(d).encode())
            if u.path.startswith("/jk/"):
                jp = u.path[3:]
                log = world.jk_log(jp, qs)
                if log is not None:
                    body = log[0].encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("X-Text-Size", str(log[1]))
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                d = world.jk_get(jp, qs)
                if d is None:
                    self.send_response(404)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(b"<html><body>Not Found</body></html>")
                    return
                body = json.dumps(d).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("X-Jenkins", "2.528.1")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if u.path.startswith("/gl/"):
                gp = u.path[3:]
                trace = world.gl_trace(gp)
                if trace is not None:
                    return self.answer(trace.encode(), "text/plain; charset=utf-8")
                d = world.gl_get(gp, qs)
                if d is None:
                    self.send_response(404)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"message": "404 Not found"}')
                    return
                return self.answer(json.dumps(d).encode())
            if u.path == "/calendar.ics":
                body, ctype = world.ics().encode(), "text/calendar; charset=utf-8"
            else:
                d = world.jira_get(u.path[5:], qs) if u.path.startswith("/jira/") else \
                    world.bb_get(u.path[3:], qs) if u.path.startswith("/bb/") else None
                if d is None:
                    self.send_response(404)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"errorMessages": ["not in the demo"]}')
                    return
                body, ctype = json.dumps(d).encode(), "application/json"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if u.path.startswith("/bb/"):  # Bitbucket names the signed-in user in every answer (#226: who a token is)
                self.send_header("X-AUSERNAME", world.me)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n).decode("utf-8", "replace")
            path = urllib.parse.urlsplit(self.path).path
            if path.startswith("/slack/api/"):
                return self.answer(json.dumps(world.slack(path[len("/slack/api/"):], dict(urllib.parse.parse_qsl(body)))).encode())
            if path.startswith("/jk/"):
                if world.jk_post(path[3:]) is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if path.startswith("/gl/"):
                d = world.gl_post(path[3:])
                if d is None:
                    self.send_response(403)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"message": "403 Forbidden"}')
                    return
                return self.answer(json.dumps(d).encode())
            if path == "/linear/graphql":
                return self.answer(json.dumps(world.linear((json.loads(body or "{}") or {}).get("query", ""))).encode())
            if path != "/ews/exchange.asmx":
                self.send_response(404)
                self.end_headers()
                return
            out = world.ews(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = ThreadingHTTPServer((host, port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, base
