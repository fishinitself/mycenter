"""The GitHub connection (ARCH-4, SRC-1): the one way to that service."""
import json, subprocess
from mycenter.settings import config
from .base import Connection, ESCAPES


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
