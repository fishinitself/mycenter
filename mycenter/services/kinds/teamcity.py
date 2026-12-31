"""The TeamCity connection (ARCH-4, SRC-1): the one way to that service."""
import json, os, re, subprocess
from mycenter.settings import config
from .base import Connection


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
