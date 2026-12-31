"""The Bitbucket connection (ARCH-4, SRC-1): the one way to that service."""
import json, re, urllib.error, urllib.request
from mycenter.settings import config
from . import base
from .base import Connection


class Bitbucket(Connection):
    """Bitbucket Server/Data Center."""
    kind = "bitbucket"

    def conf(self):
        """The configured Bitbucket, or None."""
        bb = config.source("bitbucket")
        return bb if bb and bb.get("url") else None

    def get(self, path, timeout=30, conf=None):
        return base.rest(conf or self.conf(), path, timeout)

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
