"""The Jira connection (ARCH-4, SRC-1): the one way to that service."""
import urllib.parse
from . import base
from .base import Connection


class Jira(Connection):
    """Jira Server/Data Center or Cloud: the differences (API version, how a person is named and mentioned) stay here
    (rules.md SRC-2a)."""
    kind = "jira"

    def get(self, inst, path, timeout=30):
        """GET <instance url><path> with the instance's credentials."""
        return base.rest(inst, path, timeout)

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
