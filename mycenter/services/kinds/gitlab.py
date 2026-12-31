"""The GitLab connection (ARCH-4, SRC-1): the one way to that service."""
import json, urllib.error, urllib.parse, urllib.request
from mycenter.settings import config
from .base import Connection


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
