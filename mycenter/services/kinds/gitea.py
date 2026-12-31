"""The Gitea connection (ARCH-4, SRC-1): the one way to that service."""
import json, urllib.error, urllib.request
from mycenter.settings import config
from .base import Connection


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
