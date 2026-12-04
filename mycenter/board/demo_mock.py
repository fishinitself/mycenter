"""DEMO-6: the demo's sources: one stdlib HTTP server that plays Jira (under /jira), Bitbucket Server (under /bb) and an
iCal calendar (/calendar.ics) for the board, from the scenario's "jira", "bitbucket" and "calendar" (demo/scenario.json).

It answers in the shapes the board reads (the same parsers as for the real systems), with the world's times fixed when
it starts. A search is not a JQL engine: it knows the parts the board asks with (my issues, unresolved, a sprint, keys)."""
import hashlib, json, re, threading, time, urllib.parse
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
            return {"total": len(found), "isLast": True, "issues": [self.issue(i, n, qs.get("fields")) for n, i in found]}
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
                               "openTaskCount": 0, "mergeResult": {"outcome": "CLEAN"}},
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
            return {"canMerge": not v, "conflicted": False, "vetoes": v}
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
        return self.pr(p)

    # ---- iCal
    def ics(self):
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//MY CENTER demo//EN"]
        for k, e in enumerate(self.sc.get("calendar", [])):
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

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            qs = dict(urllib.parse.parse_qsl(u.query))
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
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer((host, port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, base
