"""DEMO-6, DEMO-9: the demo's sources: one stdlib HTTP server that plays Jira (under /jira), Bitbucket Server (under
/bb), Exchange Web Services (/ews/exchange.asmx: the inbox and the work calendar) and an iCal calendar (/calendar.ics:
a personal one) for the board, from the scenario's "jira", "bitbucket", "mail" and "calendar" (demo/scenario.json).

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
        if "notifications" not in query:
            return {"data": {"viewer": v, "organization": {"name": "Acme"}}}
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

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n).decode("utf-8", "replace")
            path = urllib.parse.urlsplit(self.path).path
            if path.startswith("/slack/api/"):
                return self.answer(json.dumps(world.slack(path[len("/slack/api/"):], dict(urllib.parse.parse_qsl(body)))).encode())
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
