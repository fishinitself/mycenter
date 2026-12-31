"""The Linear connection (ARCH-4, SRC-1): the one way to that service."""
import json, os, urllib.request
from mycenter.settings import config
from .base import Connection


class LinearError(RuntimeError):
    pass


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
