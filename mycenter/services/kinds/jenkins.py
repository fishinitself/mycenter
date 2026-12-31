"""The Jenkins connection (ARCH-4, SRC-1): the one way to that service."""
import base64, json, re, urllib.error, urllib.request
from mycenter.settings import config
from .base import Connection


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
