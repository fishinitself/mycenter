"""Connections: the way to one account of one service (rules.md, Sources: SRC-1, SRC-2).

A connection knows how to check its settings (test). Object sources (pull requests, issues, mail...)
work on top of a connection; the calls to the services move here one service at a time (gap G10 in rules.md)."""
import abc, base64, html, imaplib, json, os, queue, re, shutil, socket, struct, subprocess, tempfile, threading, time, urllib.error, urllib.parse, urllib.request

from mycenter.settings import config, i18n


# gh 2.108 refuses an answer with terminal escape sequences without this flag; older gh does not know it (#532). The
# sequences never reach a message: a log is cleaned before (sources/ci ANSI)
ESCAPES = "--allow-escape-sequences"

class Connection(abc.ABC):
    """What every connection gives; a kind must define check, or it cannot be made."""
    kind = ""

    def test(self, conf):
        """The settings' check: {ok, detail}. A failure is an answer, never an exception (SRC-10)."""
        try:
            return self.check(conf)
        except Exception as e:
            return {"ok": False, "detail": (e.render("en") if isinstance(e, i18n.UserError) else str(e))[:200]}

    @abc.abstractmethod
    def check(self, conf):
        """{ok, detail} of these settings; test() turns an exception into a failure."""


class Jira(Connection):
    """Jira Server/Data Center or Cloud: the differences (API version, how a person is named and mentioned) stay here
    (rules.md SRC-2a)."""
    kind = "jira"

    def get(self, inst, path, timeout=30):
        """GET <instance url><path> with the instance's credentials."""
        return _rest(inst, path, timeout)

    def cloud(self, inst):
        """Jira Cloud (*.atlassian.net, or "cloud": true): people have an accountId and no user name, and issues are
        searched with /rest/api/3/search/jql, which replaced /rest/api/2/search there."""
        if "cloud" in inst:
            return bool(inst["cloud"])
        host = urllib.parse.urlsplit(inst.get("url") or "").hostname or ""
        return host.endswith(".atlassian.net") or host.endswith(".jira.com")

    def search(self, inst, jql, fields, limit=100, lenient=False):
        """The issues a JQL finds, up to limit. lenient: a key that does not exist is no error (validateQuery=warn)."""
        extra = {"validateQuery": "warn"} if lenient else {}
        if not self.cloud(inst):
            return self.get(inst, "/rest/api/2/search?" + urllib.parse.urlencode({"jql": jql, "fields": fields, "maxResults": limit, **extra})).get("issues", [])
        out, token = [], None
        while len(out) < limit:
            q = {"jql": jql, "fields": fields, "maxResults": min(100, limit - len(out)), **extra}
            if token:
                q["nextPageToken"] = token
            d = self.get(inst, "/rest/api/3/search/jql?" + urllib.parse.urlencode(q))
            out += d.get("issues", [])
            token = d.get("nextPageToken")
            if d.get("isLast", True) or not token:
                break
        return out[:limit]

    @staticmethod
    def user_id(u):
        """A person's id: the user name on Jira Server, the accountId on Jira Cloud."""
        u = u or {}
        return u.get("name") or u.get("accountId") or ""

    def mention(self, inst, uid):
        """How Jira writes a mention of this person in a comment's text."""
        return f"[~accountid:{uid}]" if self.cloud(inst) else f"[~{uid}]"

    def check(self, conf):
        d = self.get(conf, "/rest/api/2/myself", timeout=20)
        return {"ok": True, "detail": d.get("displayName") or d.get("name")}


class Bitbucket(Connection):
    """Bitbucket Server/Data Center."""
    kind = "bitbucket"

    def conf(self):
        """The configured Bitbucket, or None."""
        bb = config.source("bitbucket")
        return bb if bb and bb.get("url") else None

    def get(self, path, timeout=30, conf=None):
        return _rest(conf or self.conf(), path, timeout)

    def paged(self, path, cap=500):
        """Every value of a paged answer, up to cap."""
        out, start = [], 0
        while len(out) < cap:
            sep = "&" if "?" in path else "?"
            d = self.get(f"{path}{sep}start={start}&limit=100")
            out += d.get("values", [])
            if d.get("isLastPage", True):
                break
            start = d.get("nextPageStart", start + 100)
        return out

    def whoami(self, conf=None, timeout=20):
        """The login the server signed in (Bitbucket names it in the X-AUSERNAME header of every answer): who I am
        when the connection signs in with a token and names no user (#226). A refusal raises with Bitbucket's words."""
        conf = conf or self.conf()
        req = urllib.request.Request(conf["url"].rstrip("/") + "/rest/api/1.0/dashboard/pull-requests?limit=1",
                                     headers={**config.auth_header(conf), "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.headers.get("X-AUSERNAME") or ""
        except urllib.error.HTTPError as e:
            raise self.refusal(e, conf) from None

    @staticmethod
    def refusal(e, conf):
        """Bitbucket's refusal in its own words; a server with Basic authentication off (10+) is told to take a token."""
        body = e.read().decode("utf-8", "replace")
        try:
            d = json.loads(body)
            words = "; ".join(x.get("message") or "" for x in d.get("errors") or []) or d.get("message") or body
        except ValueError:
            words = body
        if e.code in (401, 403) and re.search(r"basic auth", words, re.I) and not conf.get("token"):
            words += " (this server takes an HTTP access token: set the connection's token)"
        return RuntimeError(f"Bitbucket {e.code}: {words[:240]}")

    def check(self, conf):
        try:
            d = self.get("/rest/api/1.0/application-properties", timeout=20, conf=conf)
        except urllib.error.HTTPError as e:  # Bitbucket 11 refuses Basic before anything else
            raise self.refusal(e, conf) from None
        who = self.whoami(conf)  # the server's version needs no login: this one does
        if not who:
            return {"ok": False, "detail": "Bitbucket " + d.get("version", "") + ": not signed in (a token, or user and password)"}
        return {"ok": True, "detail": "Bitbucket " + d.get("version", "") + " · " + who}

    def open_prs(self, conf, role):
        """How many open PRs the login has in a role (AUTHOR, REVIEWER), up to 100 ("100+"): a check of the login itself,
        which the server's version does not need (MCP-8)."""
        d = self.get(f"/rest/api/1.0/dashboard/pull-requests?state=OPEN&role={role}&limit=100", conf=conf)
        return len(d.get("values") or []) if d.get("isLastPage", True) else "100+"


class GitHub(Connection):
    """GitHub through the gh CLI: it holds the login, so the board keeps no token."""
    kind = "github"

    def __init__(self):
        self._me = {}

    def cli(self, conf=None):
        """The gh command, or None when GitHub is switched off."""
        return (conf if conf is not None else (config.source("github") or {})).get("cli")

    def run(self, args, timeout=60, conf=None):
        """gh with these arguments: its output; an error raises."""
        cli = self.cli(conf)
        if not cli:
            raise RuntimeError("GitHub (gh) is not set up")
        r = subprocess.run([cli, *args], capture_output=True, text=True, timeout=timeout)
        if r.returncode and ESCAPES in r.stderr:  # CI-11 (#532): gh 2.108 prints a job's log (colours) only when asked
            r = subprocess.run([cli, *args, ESCAPES], capture_output=True, text=True, timeout=timeout)
        if r.returncode:
            raise RuntimeError("gh: " + (r.stderr.strip() or "failed")[:200])
        return r.stdout

    def rest(self, path, jq=None, timeout=60, conf=None):
        return self.run(["api", path] + (["--jq", jq] if jq else []), timeout, conf)

    def post(self, path, fields=(), typed=(), timeout=30, conf=None):
        """A POST (CI-10: approving a deployment, on the user's confirmed click only): fields as text (-f), typed as
        JSON values (-F, e.g. "ids[]=1"). Its answer; an error raises."""
        args = ["api", "-X", "POST", path]
        for f in fields:
            args += ["-f", f]
        for f in typed:
            args += ["-F", f]
        return self.run(args, timeout, conf)

    def graphql(self, query, timeout=60, **v):
        """The data of a GraphQL query; variables that are None are left out, ints are sent as numbers."""
        args = ["api", "graphql", "-f", "query=" + query]
        for k, x in v.items():
            if x is not None:
                args += ["-F" if isinstance(x, int) else "-f", f"{k}={x}"]
        return json.loads(self.run(args, timeout)).get("data") or {}

    def login(self):
        if "me" not in self._me:
            self._me["me"] = self.rest("user", jq=".login", timeout=30).strip()
        return self._me["me"]

    def check(self, conf):
        return {"ok": True, "detail": self.rest("user", jq=".login", timeout=30, conf=conf).strip()[:200]}


class TeamCity(Connection):
    """TeamCity through the teamcity CLI, which keeps the login."""
    kind = "teamcity"

    @staticmethod
    def cmd(tc, *args):
        """(argv, env) to run the teamcity CLI against this server: TEAMCITY_URL picks the server, whose token the CLI
        keeps from "teamcity auth login -s URL"; an optional "token" ($NAME or keychain:NAME) is passed as TEAMCITY_TOKEN."""
        env = dict(os.environ)
        if tc.get("url"):
            env["TEAMCITY_URL"] = tc["url"].rstrip("/")
        token = config.secret(tc.get("token") or "")
        if token:
            env["TEAMCITY_TOKEN"] = token
        return [tc.get("cli") or "teamcity", *args], env

    def api(self, tc, path, timeout=20):
        """The CLI's answer for a REST path, or None when it failed."""
        cmd, env = self.cmd(tc, "api", path)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return r.stdout if r.returncode == 0 else None

    def log(self, tc, build_id, lines, timeout=30):
        """CI-11: the end of a build's log (the CLI's run log --tail), or None when it failed."""
        cmd, env = self.cmd(tc, "run", "log", str(build_id), "--tail", str(lines), "--raw", "--no-input")
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return r.stdout if r.returncode == 0 else None

    def post(self, tc, path, timeout=30):
        """A POST with no body (CI-10: approving a queued build, on the user's confirmed click only): the answer, or
        RuntimeError with the CLI's words."""
        cmd, env = self.cmd(tc, "api", path, "-X", "POST")
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        if r.returncode:
            words = [x for x in (r.stderr or r.stdout).splitlines() if x.strip() and not x.startswith("!")]
            raise RuntimeError((words[0] if words else "TeamCity refused").removeprefix("Error: ")[:200])
        return r.stdout

    def check(self, conf):
        cmd, env = self.cmd(conf, "api", "/app/rest/server", "--raw")
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env)
        m = re.search(r'version="([^"]+)"|"version"\s*:\s*"([^"]+)"', r.stdout or "")
        if r.returncode or not m:
            return {"ok": False, "detail": (r.stderr or r.stdout).strip()[:200]}
        version = "TeamCity " + (m.group(1) or m.group(2))
        cmd, env = self.cmd(conf, "api", "/app/rest/users/current", "--raw")  # the server info needs no login
        u = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env)
        try:
            who = json.loads(u.stdout).get("name") if u.returncode == 0 else None
        except ValueError:
            who = None
        if not who:
            return {"ok": False, "detail": version + ": not logged in (teamcity auth login -s URL)"}
        return {"ok": True, "detail": version + " · " + who}


class GitLab(Connection):
    """GitLab, gitlab.com or a server of one's own, over its REST API with a personal access token given as a reference
    ($NAME, keychain:NAME: the config holds no secret). read_api reads; playing a manual job (CI-10) needs api."""
    kind = "gitlab"

    @staticmethod
    def base(conf):
        return (conf.get("url") or "https://gitlab.com").rstrip("/")

    def call(self, conf, path, method="GET", timeout=30):
        """The answer's text for a path under the server (/api/v4/...); RuntimeError with GitLab's words when it refuses."""
        headers = {"Accept": "application/json"}
        token = config.secret(conf.get("token") or "")
        if token:
            headers["PRIVATE-TOKEN"] = token
        req = urllib.request.Request(self.base(conf) + path, headers=headers, method=method,
                                     data=b"" if method == "POST" else None)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                d = json.loads(body)
                words = d.get("message") or d.get("error_description") or d.get("error") or body
            except ValueError:
                words = body
            raise RuntimeError(f"GitLab {e.code}: {str(words)[:160]}") from None

    def get(self, conf, path, timeout=30):
        out = self.call(conf, path, timeout=timeout)
        return json.loads(out) if out.strip() else {}

    def text(self, conf, path, timeout=30):
        """A text answer (a job's log)."""
        return self.call(conf, path, timeout=timeout)

    def post(self, conf, path, timeout=30):
        """A POST with no body (CI-10: playing a manual job, on the user's confirmed click only)."""
        out = self.call(conf, path, "POST", timeout)
        return json.loads(out) if out.strip() else {}

    # the merge requests' requests (#184; DEMO-12: one place for the code and its recordings)
    @staticmethod
    def mrs(role, me):
        """The open merge requests where I have the role ("author": mine; "reviewer": I am a reviewer)."""
        q = "scope=created_by_me" if role == "author" else "scope=all&reviewer_username=" + urllib.parse.quote(me, safe="")
        return f"/api/v4/merge_requests?state=opened&{q}&per_page=50"

    @staticmethod
    def mr(pid, iid):
        return f"/api/v4/projects/{pid}/merge_requests/{iid}"

    @staticmethod
    def discussions(pid, iid):
        return f"/api/v4/projects/{pid}/merge_requests/{iid}/discussions?per_page=100"

    @staticmethod
    def branch_mrs(path, branch):
        """The merge requests of a branch, open or not (a session's card)."""
        return (f"/api/v4/projects/{urllib.parse.quote(path, safe='')}/merge_requests?source_branch={urllib.parse.quote(branch, safe='')}"
                f"&state=all&per_page=10")

    def check(self, conf):
        v = self.get(conf, "/api/v4/version", timeout=20)  # it needs a valid token
        u = self.get(conf, "/api/v4/user", timeout=20)
        return {"ok": True, "detail": f"GitLab {v.get('version') or ''} · {u.get('username') or ''}".strip(" ·")}


class Gitea(Connection):
    """Gitea, Forgejo and Codeberg over their REST API (/api/v1), with an access token given as a reference ($NAME,
    keychain:NAME; read:repository, read:issue and read:user read; the config holds no secret)."""
    kind = "gitea"

    @staticmethod
    def base(conf):
        return (conf.get("url") or "").rstrip("/")

    def call(self, conf, path, method="GET", timeout=30):
        headers = {"Accept": "application/json"}
        token = config.secret(conf.get("token") or "")
        if token:
            headers["Authorization"] = "token " + token
        req = urllib.request.Request(self.base(conf) + path, headers=headers, method=method, data=b"" if method == "POST" else None)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                words = json.loads(body).get("message") or body
            except ValueError:
                words = body
            raise RuntimeError(f"Gitea {e.code}: {str(words)[:160]}") from None

    def get(self, conf, path, timeout=30):
        out = self.call(conf, path, timeout=timeout)
        return json.loads(out) if out.strip() else {}

    def check(self, conf):
        v = self.get(conf, "/api/v1/version", timeout=20)
        u = self.get(conf, "/api/v1/user", timeout=20)
        if not u.get("login"):
            return {"ok": False, "detail": f"Gitea {v.get('version') or ''}: not signed in (a token)"}
        return {"ok": True, "detail": f"Gitea {v.get('version') or ''} · {u['login']}"}

    # the pull requests' requests (#223; DEMO-12: one place for the code and its recordings)
    @staticmethod
    def search(role, limit=50):
        """Open pull requests where I have the role: "author" (mine), "reviewer" (my review is asked), "reviewed"."""
        q = {"author": "created=true", "reviewer": "review_requested=true", "reviewed": "reviewed=true"}[role]
        return f"/api/v1/repos/issues/search?type=pulls&state=open&{q}&limit={limit}"

    @staticmethod
    def pull(owner, repo, n):
        return f"/api/v1/repos/{owner}/{repo}/pulls/{n}"

    @staticmethod
    def reviews(owner, repo, n):
        return f"/api/v1/repos/{owner}/{repo}/pulls/{n}/reviews?limit=50"

    @staticmethod
    def review_comments(owner, repo, n, rid):
        return f"/api/v1/repos/{owner}/{repo}/pulls/{n}/reviews/{rid}/comments"

    @staticmethod
    def comments(owner, repo, n):
        return f"/api/v1/repos/{owner}/{repo}/issues/{n}/comments?limit=50"

    @staticmethod
    def status(owner, repo, sha):
        return f"/api/v1/repos/{owner}/{repo}/commits/{sha}/status"

    @staticmethod
    def branch_pulls(owner, repo):
        return f"/api/v1/repos/{owner}/{repo}/pulls?state=all&sort=recentupdate&limit=50"


class Jenkins(Connection):
    """Jenkins over its REST API (/api/json), signed in as a user with an API token given as a reference ($NAME,
    keychain:NAME): the config holds no secret. A request with an API token needs no crumb."""
    kind = "jenkins"

    def call(self, conf, path, method="GET", timeout=30, headers=False):
        """The answer's text for a path under the server; with headers=True (text, headers). RuntimeError with Jenkins's
        words when it refuses."""
        req = urllib.request.Request(conf["url"].rstrip("/") + path, method=method, data=b"" if method == "POST" else None,
                                     headers={"Accept": "application/json", **(self.auth(conf))})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                text = r.read().decode("utf-8", "replace")
                return (text, dict(r.headers)) if headers else text
        except urllib.error.HTTPError as e:
            words = re.sub(r"<[^>]+>", " ", e.read().decode("utf-8", "replace"))
            words = " ".join(words.split())[:160]
            raise RuntimeError(f"Jenkins {e.code}: {words or e.reason}") from None

    @staticmethod
    def auth(conf):
        token = config.secret(conf.get("token") or "")
        if not (conf.get("user") and token):
            return {}
        return {"Authorization": "Basic " + base64.b64encode(f"{conf['user']}:{token}".encode()).decode()}

    def get(self, conf, path, timeout=30):
        out = self.call(conf, path, timeout=timeout)
        return json.loads(out) if out.strip() else {}

    def post(self, conf, path, timeout=30):
        """A POST with no body (CI-10: answering an input step, on the user's confirmed click only)."""
        return self.call(conf, path, "POST", timeout)

    def check(self, conf):
        text, h = self.call(conf, "/api/json?tree=mode", timeout=20, headers=True)
        me = self.get(conf, "/me/api/json?tree=id", timeout=20).get("id") or ""
        if me in ("", "anonymous"):
            return {"ok": False, "detail": f"Jenkins {h.get('X-Jenkins', '')}: not signed in (user and token)"}
        return {"ok": True, "detail": f"Jenkins {h.get('X-Jenkins', '')} · {me}"}


class Exchange(Connection):
    """Exchange Web Services. Requests go through curl (it speaks NTLM); the credentials reach curl through its config
    on stdin, never the command line."""
    kind = "exchange"

    def call(self, body, timeout=60, conf=None):
        s = conf or config.source("exchange") or {}
        user, pw = config.creds(s)
        q = lambda v: v.replace("\\", "\\\\").replace('"', '\\"')
        curl_conf = f'user = "{q(user)}:{q(pw)}"\n'
        fd, path = tempfile.mkstemp(dir=config.DATA, prefix="ews-", suffix=".xml")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(EWS_ENV.format(body))
            args = ["curl", "-s", "-m", str(timeout), "-K", "-", "-H", "Content-Type: text/xml; charset=utf-8",
                    "--data-binary", "@" + path, s["ews_url"]]
            if (s.get("auth") or "ntlm") == "ntlm":
                args.insert(1, "--ntlm")
            r = subprocess.run(args, input=curl_conf, capture_output=True, text=True, timeout=timeout + 10)
        finally:
            os.unlink(path)
        out = r.stdout
        if r.returncode or "ResponseClass=\"Error\"" in out or not out.strip():
            msg = re.search(r"<m:MessageText>(.*?)<", out)
            raise RuntimeError("EWS: " + (html.unescape(msg.group(1)) if msg else (r.stderr.strip() or f"HTTP error, curl {r.returncode}"))[:200])
        return out

    def check(self, conf):
        from mycenter.services import exchange
        out = self.call('<m:GetFolder><m:FolderShape><t:BaseShape>Default</t:BaseShape></m:FolderShape><m:FolderIds>'
                        '<t:DistinguishedFolderId Id="calendar"/></m:FolderIds></m:GetFolder>', timeout=30, conf=conf)
        return {"ok": True, "detail": "EWS: " + (exchange.field(out, "DisplayName") or "ok")}


class Gmail(Connection):
    kind = "gmail"
    HOST = "imap.gmail.com"

    def login(self, conf):
        """A logged-in IMAP connection."""
        user, pw = config.creds(conf)
        test = os.environ.get("MYCENTER_IMAP")  # host:port of a stand-in (bin/dialogues.py), as MYCENTER_SLACK_API
        if test:
            host, port = test.rsplit(":", 1)
            m: imaplib.IMAP4 = imaplib.IMAP4(host, int(port), timeout=30)
        else:
            m = imaplib.IMAP4_SSL(conf.get("host") or self.HOST, 993, timeout=30)
        m.login(user, pw.replace(" ", ""))  # Google shows app passwords in groups of four
        return m

    @staticmethod
    def inbox(m, readonly=True):
        """Select the INBOX on a logged-in connection."""
        typ, _ = m.select("INBOX", readonly=readonly)
        if typ != "OK":
            raise RuntimeError("Gmail: cannot open INBOX")
        return m

    def check(self, conf):
        m = self.inbox(self.login(conf))
        try:
            unseen = (m.uid("SEARCH", None, "UNSEEN")[1][0] or b"").split()
        finally:
            m.logout()
        return {"ok": True, "detail": f"Gmail: {len(unseen)} unread"}


class ICal(Connection):
    kind = "ical"

    @staticmethod
    def get(url, timeout=30):
        """The calendar's text (webcal:// read as https://)."""
        url = re.sub(r"^webcal://", "https://", url.strip())
        req = urllib.request.Request(url, headers={"User-Agent": "mycenter"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")

    def check(self, conf):
        from . import ical  # it reads its calendars through this module
        url = ical.address(conf)
        text = ical.fetch(url)
        name, evs = ical.parse(text)
        a, b = ical.window()
        n = len(ical.events(text, a, b, ical.owner(url, conf)))
        return {"ok": True, "detail": f"{conf.get('name') or name or 'iCal'}: {len(evs)} events, {n} today and tomorrow"}


class SlackError(RuntimeError):
    pass


class LinearError(RuntimeError):
    pass


class Slack(Connection):
    kind = "slack"

    @staticmethod
    def call(token, method, **params):
        """One Web API call; raises SlackError with Slack's own error code."""
        data = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}).encode()
        base = os.environ.get("MYCENTER_SLACK_API") or "https://slack.com/api/"  # DEMO-10: the demo's own Slack
        req = urllib.request.Request(base + method, data=data,
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                out = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise SlackError(f"rate limited, retry after {e.headers.get('Retry-After', '?')} s")
            raise
        if not out.get("ok"):
            raise SlackError(f"{method}: {out.get('error') or 'failed'}")
        return out

    def check(self, conf):
        """Who the token is."""
        token = config.secret(conf.get("token"))
        if not token:
            return {"ok": False, "detail": "no token"}
        me = self.call(token, "auth.test")
        return {"ok": True, "detail": f"Slack: {me.get('user')} in {me.get('team')}"}


class Linear(Connection):
    kind = "linear"
    API = "https://api.linear.app/graphql"

    def call(self, key, query, variables=None):
        api = os.environ.get("MYCENTER_LINEAR_API") or self.API  # DEMO-10: the demo's own Linear
        req = urllib.request.Request(api, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": key})  # a personal key goes as it is
        with urllib.request.urlopen(req, timeout=30) as r:
            out = json.load(r)
        if out.get("errors"):
            raise LinearError("; ".join(e.get("message", "") for e in out["errors"])[:200])
        return out["data"]

    def check(self, conf):
        key = config.secret(conf.get("api_key"))
        if not key:
            return {"ok": False, "detail": "no API key"}
        d = self.call(key, "{ viewer { name } organization { name } }")
        return {"ok": True, "detail": f"Linear: {d['viewer']['name']} in {d['organization']['name']}"}


class TeamsError(RuntimeError):
    """A sign-in or Graph error, in plain words (TEAMS-4); code: Microsoft's AADSTS number, if any."""
    def __init__(self, text, code=None):
        super().__init__(text)
        self.code = code


# TEAMS-4: Microsoft's sign-in errors the user can act on, in plain words
AADSTS = {
    "700025": "the app is registered as a public client: no secret is needed (the board retries without it)",
    "7000218": "the app is registered as a confidential (web) client: it needs its client secret (a keychain: reference)",
    "7000215": "the client secret is wrong or expired: ask for a new one and store it in the Keychain again",
    "50011": "the redirect URI does not match: the app needs the platform 'Mobile and desktop applications' with http://localhost",
    "53000": "Conditional Access wants a compliant device: sign in from Safari or Edge, or Chrome with Microsoft's Single Sign-On extension",
    "53003": "Conditional Access blocked the sign-in: ask the admin which condition it needs",
    "65001": "the permissions are not consented yet: the admin grants consent for them (with Replies on, sending may be the one missing: turn Replies off to read without it)",
    "50105": "the app is assigned to other users only: the admin assigns it to you",
    "90002": "no such tenant: check the tenant id",
    "700016": "no such app in this tenant: check the application (client) id and the tenant id",
    "70008": "the sign-in expired: sign in again",
    "700082": "the sign-in expired: sign in again",
    "50173": "the sign-in expired after a password change: sign in again",
}


class Teams(Connection):
    """Microsoft Teams through Microsoft Graph, as the signed-in user (delegated permissions only), by the authorization
    code flow with PKCE (TEAMS-2). The refresh token is kept only in the OS keychain (TEAMS-3); the access token only in
    memory."""
    kind = "teams"
    SCOPES = ["openid", "offline_access", "User.Read", "Chat.Read", "Team.ReadBasic.All", "Channel.ReadBasic.All",
              "ChannelMessage.Read.All"]  # reading: the feed's token never asks for more (TEAMS-6, #503)
    SEND = ["ChatMessage.Send", "ChannelMessage.Send"]  # asked at sign-in only with Replies on (`send`), for a reply's own token
    NEW = ["Chat.Create", "User.ReadBasic.All"]  # TEAMS-13 (#509): with New chats on (`new_chats`): find a person, start a chat

    @classmethod
    def sending(cls, conf):
        """The permissions the send token is asked with: none with Replies and New chats off."""
        return (cls.SEND if conf.get("send") or conf.get("new_chats") else []) + (cls.NEW if conf.get("new_chats") else [])

    @classmethod
    def scopes(cls, conf):
        """What the sign-in asks for: reading, and sending too with Replies or New chats on (TEAMS-6, TEAMS-13)."""
        return cls.SCOPES + cls.sending(conf)

    def __init__(self):
        self._access: dict = {}  # store name -> (access token, expires at)

    @staticmethod
    def login():
        return (os.environ.get("MYCENTER_TEAMS_LOGIN") or "https://login.microsoftonline.com").rstrip("/")

    @staticmethod
    def graph():
        return (os.environ.get("MYCENTER_TEAMS_API") or "https://graph.microsoft.com/v1.0").rstrip("/")  # DEMO-10, tests

    @staticmethod
    def store(conf):
        """The keychain entry of this sign-in: one per tenant and app."""
        ids = re.sub(r"[^\w.-]", "", f"{conf.get('tenant', '')}.{conf.get('client_id', '')}")
        return "mycenter.teams.refresh." + ids

    @staticmethod
    def pkce():
        """(verifier, challenge): S256."""
        import hashlib, secrets
        verifier = secrets.token_urlsafe(64)[:96]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return verifier, challenge

    def authorize_url(self, conf, redirect, state, challenge):
        q = {"client_id": conf["client_id"], "response_type": "code", "redirect_uri": redirect, "response_mode": "query",
             "scope": " ".join(self.scopes(conf)), "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
             "prompt": "select_account"}
        return f"{self.login()}/{urllib.parse.quote(conf['tenant'])}/oauth2/v2.0/authorize?" + urllib.parse.urlencode(q)

    @staticmethod
    def off():
        """TEAMS-7: why the whole source is off now (a UserError to raise or say), or None."""
        from ..settings import textrules
        why = textrules.source_off("teams")
        return i18n.UserError(why[0], **why[1]) if why else None

    def gate(self):
        """TEAMS-7: off, nothing is asked of Microsoft and a token from before is not used."""
        e = self.off()
        if e:
            self._access.clear()
            raise e

    def _token(self, conf, form):
        """POST to the token endpoint; a confidential app's secret goes with it, and a public app's refusal of a secret
        retries without it (TEAMS-2: the board does not have to know which way the app was registered)."""
        secret = config.secret(conf.get("secret")) if conf.get("secret") else ""
        try:
            return self._post_token(conf, {**form, **({"client_secret": secret} if secret else {})})
        except TeamsError as e:
            if secret and e.code == "700025":
                return self._post_token(conf, form)
            raise

    def _post_token(self, conf, form):
        url = f"{self.login()}/{urllib.parse.quote(conf['tenant'])}/oauth2/v2.0/token"
        req = urllib.request.Request(url, data=urllib.parse.urlencode({"client_id": conf["client_id"], **form}).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read().decode("utf-8", "replace") or "{}")
            except ValueError:
                err = {}
            codes = [str(c) for c in err.get("error_codes") or []]
            code = codes[0] if codes else None
            raise TeamsError(AADSTS.get(code or "") or (err.get("error_description") or err.get("error") or f"HTTP {e.code}").splitlines()[0][:200],
                             code) from None

    def _keep(self, conf, tok):
        if not tok.get("access_token"):
            raise TeamsError("the sign-in gave no access token")
        self._access[self.store(conf)] = (tok["access_token"], time.time() + int(tok.get("expires_in") or 3600) - 120)
        if tok.get("refresh_token") and not config.keychain_set(self.store(conf), tok["refresh_token"]):
            raise TeamsError("the keychain did not take the sign-in (TEAMS-3: it is kept nowhere else)")

    def redeem(self, conf, code, redirect, verifier):
        """The sign-in's code for tokens: kept (TEAMS-3). The account may have changed since the sign-in began."""
        self.gate()
        self._keep(conf, self._token(conf, {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
                                            "code_verifier": verifier, "scope": " ".join(self.scopes(conf))}))

    def signed_in(self, conf):
        return bool(config.keychain(self.store(conf)))

    def sign_out(self, conf):
        self._access.pop(self.store(conf), None)
        self._access.pop(self.store(conf) + ":send", None)
        config.keychain_set(self.store(conf), "")

    def access(self, conf):
        """A valid access token: the one in memory, or a new one from the kept refresh token; every Graph call asks here,
        so TEAMS-7 is checked first."""
        self.gate()
        kept = self._access.get(self.store(conf))
        if kept and time.time() < kept[1]:
            return kept[0]
        refresh = config.keychain(self.store(conf))
        if not refresh:
            raise TeamsError("not signed in: Settings → Sources → Teams → Sign in")
        try:
            self._keep(conf, self._token(conf, {"grant_type": "refresh_token", "refresh_token": refresh, "scope": " ".join(self.SCOPES)}))
        except TeamsError as e:
            if e.code in ("70008", "700082", "50173", "invalid_grant"):
                self.sign_out(conf)  # it can't come back: the user signs in again
            raise
        return self._access[self.store(conf)][0]

    def access_send(self, conf):
        """A token to send with (TEAMS-6, #503): its own, from the same refresh token with the send permissions, so
        reading never needs them. Refused, it says what to do and the read sign-in stays."""
        self.gate()
        if not self.sending(conf):
            raise TeamsError("replies are off: Settings → Sources → Teams → Replies, then sign in again")
        key = self.store(conf) + ":send"
        kept = self._access.get(key)
        if kept and time.time() < kept[1]:
            return kept[0]
        refresh = config.keychain(self.store(conf))
        if not refresh:
            raise TeamsError("not signed in: Settings → Sources → Teams → Sign in")
        try:
            tok = self._token(conf, {"grant_type": "refresh_token", "refresh_token": refresh,
                                     "scope": " ".join(["offline_access"] + self.sending(conf))})
        except TeamsError as e:
            raise TeamsError("sending is not granted to this sign-in: sign in again with Replies on; if Microsoft asks "
                             "for an admin's approval, the admin grants ChatMessage.Send and ChannelMessage.Send"
                             + (f" ({e})" if e.code not in ("65001", "invalid_grant") else ""), e.code) from None
        if not tok.get("access_token"):
            raise TeamsError("the sign-in gave no access token")
        self._access[key] = (tok["access_token"], time.time() + int(tok.get("expires_in") or 3600) - 120)
        if tok.get("refresh_token"):
            config.keychain_set(self.store(conf), tok["refresh_token"])
        return tok["access_token"]

    def get(self, conf, path, timeout=30):
        req = urllib.request.Request(self.graph() + path, headers={"Authorization": "Bearer " + self.access(conf), "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise TeamsError(f"rate limited, retry after {e.headers.get('Retry-After', '?')} s") from None
            if e.code in (401, 403):
                raise TeamsError(f"Microsoft Graph refused it (HTTP {e.code}): the permission may not be granted") from None
            raise

    def get_send(self, conf, path, headers=None, timeout=30):
        """A GET with the send token (TEAMS-13: the directory, read only with New chats on)."""
        req = urllib.request.Request(self.graph() + path, headers={"Authorization": "Bearer " + self.access_send(conf),
                                                                    "Accept": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise TeamsError(f"rate limited, retry after {e.headers.get('Retry-After', '?')} s") from None
            if e.code in (401, 403):
                raise TeamsError(f"Microsoft Graph refused it (HTTP {e.code}): the directory may not be granted; sign in again with New chats on") from None
            if e.code == 404:
                raise TeamsError("no such person in the directory") from None
            raise TeamsError(f"Microsoft Graph did not take it (HTTP {e.code})") from None

    def people(self, conf, q, top=10):
        """TEAMS-13: people of the organization whose name or address starts with `q` (the directory's own search)."""
        q = re.sub(r'["\\]', "", q or "").strip()[:64]
        if len(q) < 2:
            return []
        search = f'"displayName:{q}" OR "mail:{q}" OR "userPrincipalName:{q}"'
        r = self.get_send(conf, "/users?" + urllib.parse.urlencode({"$search": search, "$top": str(top),
                                                                     "$select": "id,displayName,mail,userPrincipalName,jobTitle"}),
                          headers={"ConsistencyLevel": "eventual"})
        return [self._person(u) for u in r.get("value") or [] if u.get("id")]

    def person(self, conf, uid):
        """One person by id: the dialog says whom a new chat goes to by what the directory says, not what was asked."""
        u = self.get_send(conf, f"/users/{urllib.parse.quote(str(uid), safe='')}?$select=id,displayName,mail,userPrincipalName,jobTitle")
        return self._person(u)

    @staticmethod
    def _person(u):
        return {"id": u.get("id"), "name": u.get("displayName") or "", "mail": u.get("mail") or u.get("userPrincipalName") or "",
                "title": u.get("jobTitle") or ""}

    def post(self, conf, path, body, timeout=30):
        """A POST of JSON as me (TEAMS-6: a message the user confirmed in the system's dialog), with the send token;
        through access_send(), so TEAMS-7 is asked first."""
        req = urllib.request.Request(self.graph() + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": "Bearer " + self.access_send(conf), "Content-Type": "application/json",
                                              "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise TeamsError(f"rate limited, retry after {e.headers.get('Retry-After', '?')} s") from None
            if e.code in (401, 403):
                raise TeamsError(f"Microsoft Graph refused it (HTTP {e.code}): sending may not be granted; sign in again with Replies on") from None
            raise TeamsError(f"Microsoft Graph did not take it (HTTP {e.code})") from None

    def check(self, conf):
        """Who is signed in (TEAMS-5)."""
        for k in ("tenant", "client_id"):
            if not conf.get(k):
                return {"ok": False, "detail": f"no {k}"}
        self.gate()
        if not self.signed_in(conf):
            return {"ok": False, "detail": "not signed in yet: press Sign in"}
        me = self.get(conf, "/me?$select=displayName")
        return {"ok": True, "detail": f"Teams: {me.get('displayName') or '?'}"}


EWS_ENV = ('<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" '
       'xmlns:t="http://schemas.microsoft.com/exchange/services/2006/types" '
       'xmlns:m="http://schemas.microsoft.com/exchange/services/2006/messages">'
       '<soap:Header><t:RequestServerVersion Version="Exchange2013"/></soap:Header><soap:Body>{}</soap:Body></soap:Envelope>')


def _rest(conf, path, timeout=30):
    req = urllib.request.Request(conf["url"].rstrip("/") + path, headers={**config.auth_header(conf), "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


class ClaudeCLI:
    """Claude Code run headless (claude -p) for a short job: a handoff, a list's queries. Not a source: no settings."""
    name = "claude"

    def env(self):
        """The board may run under a Claude Code session (the plugin starts it): a nested claude must not think it is one."""
        return {k: v for k, v in os.environ.items() if k != "CLAUDECODE" and not k.startswith("CLAUDE_CODE_")}  # CLAUDE_CONFIG_DIR stays

    def args(self, model, fork_of=None, own_settings=False):
        """The command (SEC-2): no tools, neither the built-in ones nor the user's MCP servers (it only writes), nothing
        kept; fork_of: a session whose conversation it starts from. SEC-16: none of the user's or the project's settings,
        CLAUDE.md, memory, hooks or plugins (own_settings loads them; no caller asks for it). The prompt is not in it: it goes on stdin (SEC-5)."""
        exe = os.environ.get("MYCENTER_CLAUDE_CLI") or "claude"  # DEMO-4: the demo's stand-in, which asks no model
        return ([exe, "-p", "--model", model] + (["--resume", fork_of, "--fork-session"] if fork_of else [])
                + ([] if own_settings else ["--setting-sources", ""])
                + ["--strict-mcp-config", "--no-session-persistence", "--tools", "", "--output-format", "json"])

    def ask(self, text, model, timeout, fork_of=None, own_settings=False, cwd=None, purpose=None):
        """-> (the answer, its cost in USD). RuntimeError with claude's own last line when it fails or says nothing;
        OSError when there is no claude, subprocess.TimeoutExpired after timeout seconds. purpose: what the call is for,
        so its tokens and cost are counted under it (CFG-16)."""
        r = subprocess.run(self.args(model, fork_of, own_settings), input=text, cwd=cwd, env=self.env(), capture_output=True,
                           text=True, timeout=timeout)  # SEC-5: the prompt on stdin, never in the arguments
        d = json.loads(r.stdout or "{}") if r.returncode == 0 else {}
        if d.get("usage") or d.get("total_cost_usd"):  # CFG-16: a failed call that ran costs too
            try:
                from . import usage
                usage.record(purpose, d)
            except OSError:
                pass
        answer = (d.get("result") or "").strip()
        if r.returncode or d.get("is_error") or not answer:
            msg = (r.stderr or r.stdout or "").strip()
            raise RuntimeError(msg.splitlines()[-1][:300] if msg else "no answer")
        return answer, float(d.get("total_cost_usd") or 0)


    def models(self, timeout=20):
        """AG-9 (#462): Claude Code's own model list, as its /model picker has it: the answer to an initialize request
        in stream-json, with no prompt, so no model is asked and nothing is spent; none of the user's settings, hooks or
        plugins (SEC-16). The raw entries ({value, displayName, supportedEffortLevels, overflow, ...}); None when
        claude does not answer."""
        exe = os.environ.get("MYCENTER_CLAUDE_CLI") or "claude"
        args = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--setting-sources", "",
                "--strict-mcp-config", "--no-session-persistence", "--tools", ""]
        try:
            p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                 env=self.env(), cwd=config.DATA)
        except OSError:
            return None
        got = None
        try:
            killer = threading.Timer(timeout, p.kill)
            killer.start()
            assert p.stdin is not None and p.stdout is not None
            p.stdin.write(json.dumps({"type": "control_request", "request_id": "mycenter-models", "request": {"subtype": "initialize"}}) + "\n")
            p.stdin.flush()
            for line in p.stdout:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if m.get("type") == "control_response":
                    r = (m.get("response") or {}).get("response") or {}
                    got = r.get("models") if isinstance(r.get("models"), list) else None
                    break
            killer.cancel()
        except (OSError, ValueError):
            pass
        finally:
            p.kill()
            p.wait()
        return got


class CodexError(Exception):
    pass


class _CodexWs:
    """JSON-RPC over the WebSocket of Codex's app-server daemon, on its unix socket (CX-2)."""

    def __init__(self, path, timeout):
        self.s = socket.socket(getattr(socket, "AF_UNIX"))
        self.s.settimeout(timeout)
        self.s.connect(path)
        nonce = base64.b64encode(os.urandom(16))  # RFC 6455: a fresh key per connection
        self.s.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       b"Sec-WebSocket-Key: " + nonce + b"\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            got = self.s.recv(4096)
            if not got:
                raise CodexError("closed")
            self.buf += got
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise CodexError("no websocket")

    def send(self, obj):
        data, mask = json.dumps(obj).encode(), os.urandom(4)
        n = len(data)
        size = bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.s.sendall(bytes([0x81]) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _need(self, k):
        while len(self.buf) < k:
            got = self.s.recv(65536)
            if not got:
                raise CodexError("closed")
            self.buf += got

    def recv(self):
        """The next text message as an object; control frames are skipped (a ping gets its pong)."""
        while True:
            self._need(2)
            op, n, i = self.buf[0] & 15, self.buf[1] & 127, 2
            if n == 126:
                self._need(4)
                n, i = struct.unpack(">H", self.buf[2:4])[0], 4
            elif n == 127:
                self._need(10)
                n, i = struct.unpack(">Q", self.buf[2:10])[0], 10
            self._need(i + n)
            data, self.buf = self.buf[i:i + n], self.buf[i + n:]
            if op == 8:
                raise CodexError("closed")
            if op == 9:
                self.s.sendall(bytes([0x8A, 0x80 | len(data)]) + b"\0\0\0\0" + data)
            elif op == 1:
                return json.loads(data)

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


class _CodexChild:
    """A `codex app-server` the board runs itself, on stdio: the threads, without live statuses (CX-2)."""

    def __init__(self, exe, timeout):
        self.timeout, self.q = timeout, queue.Queue()
        self.p = subprocess.Popen([exe, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, cwd=tempfile.gettempdir())
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout or []:
            try:
                self.q.put(json.loads(line))
            except ValueError:
                continue
        self.q.put(None)

    def send(self, obj):
        if self.p.poll() is not None or not self.p.stdin:
            raise CodexError("gone")
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()

    def recv(self):
        try:
            m = self.q.get(timeout=self.timeout)
        except queue.Empty:
            raise CodexError("timeout")
        if m is None:
            raise CodexError("gone")
        return m

    def close(self):
        try:
            self.p.terminate()
            self.p.wait(timeout=5)  # reaped: no process left behind
        except (OSError, subprocess.TimeoutExpired):
            pass


RETRY = (10, 30, 60, 300)  # CX-2a (#688): seconds before the daemon's socket that did not answer is tried again


class CodexServer:
    """Codex's app-server (#247, CX-2): the threads of its desktop app and command line. The daemon the command line
    starts gives live statuses (working, waits for approval or an answer); the board only connects to it, never starts
    it. Without it, one `codex app-server` child of the board's own answers from the same store, with no live status.
    It reads (thread/list) and, on the user's click, names a thread (thread/name/set, CX-21); the board's client name
    marks it (CX-3)."""
    NAME = "mycenter-board"

    def __init__(self):
        self.lock, self.conn, self.live, self.n = threading.Lock(), None, False, 0
        # CX-2a (#688): a socket that did not answer: (its identity, when to try it again, how many times it failed);
        # a changed socket is tried at once, the same one again after RETRY (a timeout passes, a crashed daemon's not)
        self.bad = None

    def _sock(self):
        """The daemon's socket when there is one worth trying: (path, its identity)."""
        try:
            st = os.stat(self.socket_path())
        except OSError:
            return None
        ident = (st.st_ino, st.st_mtime)
        if not hasattr(socket, "AF_UNIX") or (self.bad and self.bad[0] == ident and time.time() < self.bad[1]):
            return None
        return ident

    def home(self):
        return os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")

    def exe(self):
        return os.environ.get("MYCENTER_CODEX_CLI") or shutil.which("codex")

    def socket_path(self):
        return os.path.join(self.home(), "app-server-control", "app-server-control.sock")

    def _open(self, timeout):
        """The daemon when it runs, else the board's own child; initialized. CX-2a (#703): connecting to the daemon and
        its answer to initialize are one try: a daemon that takes the connection and stalls is backed off as one that
        did not answer, closed, and the child answers meanwhile."""
        ident = self._sock()
        if ident:
            try:
                self.conn, self.live = _CodexWs(self.socket_path(), timeout), True
                self._init()
                self.bad = None
                return
            except (OSError, CodexError, ValueError, AttributeError, TypeError, KeyError):  # #705: a garbled answer too
                if self.conn:
                    self.conn.close()
                n = self.bad[2] + 1 if self.bad and self.bad[0] == ident else 0
                self.conn, self.live, self.bad = None, False, (ident, time.time() + RETRY[min(n, len(RETRY) - 1)], n)
        exe = self.exe()
        if not exe:
            raise CodexError("missing")
        self.conn, self.live = _CodexChild(exe, timeout), False
        self._init()

    def _init(self):
        assert self.conn is not None
        self._rpc("initialize", {"clientInfo": {"name": self.NAME, "version": "1"}}, strict=True)
        self.conn.send({"jsonrpc": "2.0", "method": "initialized", "params": {}})

    def _rpc(self, method, params, strict=False):
        assert self.conn is not None
        self.n += 1
        self.conn.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        while True:
            m = self.conn.recv()
            if m.get("id") == self.n and "method" not in m:
                if "error" in m:
                    raise CodexError(str((m["error"] or {}).get("message") or m["error"]))
                if strict and not isinstance(m.get("result"), dict):  # ASG-14: initialize answers with an object
                    raise CodexError("bad answer")
                return m.get("result") or {}

    def call(self, method, params=None, timeout=10):
        """One request; a broken connection is opened again once (the daemon may have come or gone)."""
        with self.lock:
            for attempt in (0, 1):
                try:
                    if self.conn is None or (not self.live and self._sock()):
                        if self.conn:
                            self.conn.close()
                        self._open(timeout)
                    return self._rpc(method, params or {})
                except (OSError, CodexError, ValueError) as x:
                    if self.conn:
                        self.conn.close()
                    self.conn = None
                    if attempt or str(x) == "missing":
                        raise CodexError(str(x)) from x
            return {}

    def threads(self, since, page=50, most=200):
        """Threads updated since `since` (epoch seconds), the newest first; with live statuses when from the daemon."""
        out, cursor = [], None
        while len(out) < most:
            r = self.call("thread/list", {"limit": page, "sortKey": "updated_at", **({"cursor": cursor} if cursor else {})})
            data = r.get("data") or []
            out += [t for t in data if (t.get("updatedAt") or 0) >= since]
            cursor = r.get("nextCursor")
            if not cursor or not data or (data[-1].get("updatedAt") or 0) < since:
                break
        return out

    def close(self):
        with self.lock:
            if self.conn:
                self.conn.close()
            self.conn = None

    def queue(self, sid, text, timeout=30):
        """CX-8: a text for a thread, through Codex's own queue (`codex queue`): whoever holds the thread (its desktop
        app, the command line's daemon) runs it when the thread is free. CodexError when it is not taken."""
        exe = self.exe()
        if not exe:
            raise CodexError("missing")
        r = subprocess.run([exe, "queue", "--thread", sid, "--message", text], capture_output=True, text=True, timeout=timeout,
                           cwd=tempfile.gettempdir())
        if r.returncode:
            raise CodexError((r.stderr or r.stdout or "").strip().splitlines()[-1:][0] if (r.stderr or r.stdout).strip() else "queue failed")


class CodexCLI:
    """CX-13: Codex run once for a short job (codex exec): a recap of a Codex session, the Radar's check, a list's
    queries when the helper setting names Codex. Like ClaudeCLI (SEC-2, SEC-16): nothing kept (--ephemeral: no thread
    in the user's list), none of the user's config, rules, MCP servers, plugins or skills, no web search, in an empty
    folder. Its tools are switched off; those Codex keeps (code mode's exec, spawning an agent) fail closed: a prompt
    that tries a command gets an error and no file (checked with a mail that asked for `ls ~`). The prompt goes on
    stdin (SEC-5)."""
    name = "codex"
    OFF = ("shell_tool", "unified_exec", "code_mode_host", "view_image", "image_generation", "multi_agent", "browser_use",
           "computer_use", "plugins", "apps", "goals", "sleep_tool")

    def env(self):
        """The board may run under a Codex session: the run must not take its thread for its own."""
        return {k: v for k, v in os.environ.items() if not k.startswith("CODEX_") or k == "CODEX_HOME"}

    def args(self, model, cwd):
        exe = codex.exe()
        if not exe:
            raise FileNotFoundError("codex")
        out = [exe, "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "-s", "read-only",
               "-c", 'approval_policy="never"', "-c", 'web_search="disabled"', "-c", 'model_reasoning_effort="low"',
               "-c", "skills.include_instructions=false", "-c", "tools.update_plan.enabled=false"]  # not the user's skills either
        for f in self.OFF:
            out += ["--disable", f]
        return out + (["-m", model] if model else []) + ["--json", "-C", cwd, "-"]

    def ask(self, text, model, timeout, fork_of=None, own_settings=False, cwd=None, purpose=None):
        """-> (the answer, 0.0: Codex's plan has no price per call). The model is codex.helper_model ("" = Codex's
        default), not the Claude name the caller passes. fork_of is not offered: a fork would write to the user's thread."""
        if fork_of:
            raise RuntimeError("Codex cannot write a hand-off: it would write to the session's own thread")
        want = (config.get().get("codex") or {}).get("helper_model") or ""
        with tempfile.TemporaryDirectory(prefix="mycenter-codex-") as d:
            p = subprocess.Popen(self.args(want, d), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=d,
                                 env=self.env(), text=True, start_new_session=os.name != "nt")
            try:
                out, err = p.communicate(text, timeout=timeout)
            except subprocess.TimeoutExpired:  # the whole group: nothing of the run is left behind
                if os.name != "nt":
                    try:
                        os.killpg(p.pid, 9)
                    except OSError:
                        pass
                p.kill()
                p.communicate()
                raise
            r = subprocess.CompletedProcess(p.args, p.returncode, out, err)
        answer, used, why = "", None, ""
        for line in (r.stdout or "").splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            it = ev.get("item") or {}
            if ev.get("type") == "item.completed" and it.get("type") == "agent_message" and it.get("phase") != "commentary":
                answer = (it.get("text") or "").strip() or answer
            elif ev.get("type") == "turn.completed":
                used = ev.get("usage") or {}
            elif ev.get("type") in ("turn.failed", "error"):
                why = str((ev.get("error") or {}).get("message") or ev.get("message") or why)
        if used is not None:  # CFG-16: tokens, no cost
            try:
                from . import usage
                usage.record(purpose, {"modelUsage": {want or "codex": {}}, "usage": {
                    "input_tokens": int(used.get("input_tokens") or 0) - int(used.get("cached_input_tokens") or 0),
                    "output_tokens": int(used.get("output_tokens") or 0), "cache_read_input_tokens": int(used.get("cached_input_tokens") or 0)}})
            except OSError:
                pass
        if r.returncode or not answer:
            msg = why or (r.stderr or "").strip()
            raise RuntimeError(msg.splitlines()[-1][:300] if msg else "no answer")
        return answer, 0.0


codex = CodexServer()
claude = ClaudeCLI()
codex_cli = CodexCLI()
helper = claude  # AG-2: the helper model of Claude's sessions and of the hand-offs; agents.helper() picks the others'


def shared_helper():
    """CX-13: the helper of the jobs that read no session (the Radar's check, a list's queries): the `helper` setting,
    Codex only while it is on; else Claude, and Codex when Claude is off (#444)."""
    c = config.get()
    on = bool((c.get("codex") or {}).get("on")) and bool(codex.exe())
    claude_off = (c.get("claude") or {}).get("on") is False  # #444: with Codex on, Claude off is off (AG-1)
    return codex_cli if on and (c.get("helper") == "codex" or claude_off) else claude


github, jira, bitbucket, teamcity, gitlab, gitea, jenkins = GitHub(), Jira(), Bitbucket(), TeamCity(), GitLab(), Gitea(), Jenkins()
exchange, gmail, ical, slack, linear, teams = Exchange(), Gmail(), ICal(), Slack(), Linear(), Teams()
KINDS: dict[str, Connection] = {c.kind: c for c in (jira, bitbucket, github, teamcity, gitlab, gitea, jenkins, exchange, gmail, ical, slack, linear, teams)}


def get(kind):
    return KINDS.get(kind)



def public_json(url, timeout=5):
    """A public JSON file (CFG-18: the plugin's version on GitHub): no login, a generic agent name, nothing about the
    user; the system's proxy."""
    req = urllib.request.Request(url, headers={"User-Agent": "mycenter-update-check"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(65536).decode("utf-8"))
