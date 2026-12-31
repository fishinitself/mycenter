"""The Slack connection (ARCH-4, SRC-1): the one way to that service."""
import json, os, urllib.error, urllib.parse, urllib.request
from mycenter.settings import config
from .base import Connection


class SlackError(RuntimeError):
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
