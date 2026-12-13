#!/usr/bin/env python3
"""DEMO-12: record real answers of a system for the tests, from the system run in containers, never a work server.

    python3 bin/record.py teamcity [--keep] [--check]

teamcity: starts TeamCity (server and two agents) in Docker (or podman's docker), passes its first start (a new
installation, the internal database, the license agreement accepted with no usage statistics), builds the demo
scenario's "teamcity" world there (a git repository with its branches, made-up authors; the project "Acme / Payments"
with its configurations and snapshot dependencies; a build that fails, one that runs), runs the builds, and writes
the answers to the board's requests (sessions/links.tc_builds_path) into tests/recorded/teamcity/. The containers, their
network and volume are removed at the end unless --keep.

--check writes nothing: it compares the fresh answers' shape with the recordings and exits 1 when they differ (the
weekly run and the run before a release).

Heavy (two images of about 2.5 GB each, several GB of memory, some minutes); not part of the unit tests. It reaches no
server but its own containers, and the user's teamcity CLI and its login are not used."""
import argparse, http.cookiejar, json, os, re, subprocess, sys, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from mycenter.sessions import links  # noqa: E402

SERVER_IMG, AGENT_IMG = "docker.io/jetbrains/teamcity-server:latest", "docker.io/jetbrains/teamcity-agent:latest"
NET, VOL, SRV, AGENTS = "mcrec", "mcrec-repo", "mcrec-tc", ("mcrec-agent1", "mcrec-agent2")
PORT = 18111
BASE = f"http://127.0.0.1:{PORT}"
OUT = os.path.join(ROOT, "tests", "recorded", "teamcity")
RUNNING = "[2.0] Integration tests"  # the scenario's running build: it sleeps while it is recorded


def sh(*args, check=True, quiet=True):
    r = subprocess.run(["docker", *args], capture_output=quiet, text=True)
    if check and r.returncode:
        sys.exit(f"docker {' '.join(args[:3])}: {(r.stderr or '').strip()[:300]}")
    return (r.stdout or "").strip()


def wait(what, f, timeout=600, every=5):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = f()
            if v:
                return v
        except Exception:  # noqa: BLE001  not up yet
            pass
        time.sleep(every)
    sys.exit(f"timed out waiting for {what}")


class Mnt:
    """The first start's pages (/mnt), as a browser posts them: a session cookie and the CSRF token."""

    def __init__(self):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def page(self):
        return self.op.open(BASE + "/mnt", timeout=20).read().decode()

    def post(self, cmd, data):
        tok = re.search(r'tc-csrf-token" content="([^"]+)', self.page())[1]
        req = urllib.request.Request(f"{BASE}/mnt/do/{cmd}", data=urllib.parse.urlencode(data).encode(),
                                     headers={"X-TC-CSRF-Token": tok})
        return self.op.open(req, timeout=60).read().decode()


class Rest:
    def __init__(self, token):
        self.auth = "Basic " + __import__("base64").b64encode(f":{token}".encode()).decode()

    def call(self, path, body=None, method=None, text=False):
        h = {"Authorization": self.auth, "Accept": "text/plain" if text else "application/json", "Origin": BASE}
        data = None
        if body is not None:
            data = body.encode() if text else json.dumps(body).encode()
            h["Content-Type"] = "text/plain" if text else "application/json"
        req = urllib.request.Request(BASE + path, data=data, headers=h, method=method or ("POST" if data else "GET"))
        out = urllib.request.urlopen(req, timeout=60).read().decode()
        return json.loads(out) if out[:1] in "{[" else out


def first_start():
    """Answers each first-start page as it comes: a new installation, the internal database, the license agreement
    (with no usage statistics)."""
    m = Mnt()
    steps = {"goNewInstallation": {"restore": "false"}, "goNewDatabase": {"dbType": "HSQLDB2"}, "acceptLicenseAgreement": {}}
    done = set()

    def step():
        page = m.page()
        for cmd, data in steps.items():
            if cmd not in done and (f"'{cmd}'" in page or f'name="{cmd}"' in page):
                if m.post(cmd, data).strip() == "OK":
                    done.add(cmd)
                break
        return "acceptLicenseAgreement" in done
    wait("the first start", step, timeout=1500)
    token = wait("the super user token", lambda: (re.findall(r"Super user authentication token: (\d+)",
                 sh("exec", SRV, "sh", "-c", "cat /opt/teamcity/logs/teamcity-server.log", check=False)) or [None])[-1])
    rest = Rest(token)
    wait("the REST API", lambda: rest.call("/app/rest/server").get("version"), timeout=900)
    return rest


def seed_repo(sc):
    """A git repository on a volume both the server and the agents see: main and the scenario's branches, each with a
    commit of a made-up author."""
    names = list(sc["people"].values())
    script = ["set -e", "rm -rf /repo/* /repo/.git 2>/dev/null || true", "cd /repo", "git init -q -b main .",
              "echo demo > README.md", "git add .", "git commit -qm 'Initial commit'"]
    for i, br in enumerate(sc["teamcity"]["builds"]):
        who = names[(i + 1) % len(names)]
        mail = re.sub(r"\W+", ".", who.lower()) + "@example.invalid"
        script += [f"git checkout -qb {br} main", f"echo {br} > change.txt", "git add .",
                   f"GIT_AUTHOR_NAME='{who}' GIT_AUTHOR_EMAIL={mail} GIT_COMMITTER_NAME='{who}' GIT_COMMITTER_EMAIL={mail} "
                   f"git commit -qm 'Work on {br}'"]
    script.append("git checkout -q main")
    env = ["-e", "GIT_AUTHOR_NAME=Demo", "-e", "GIT_AUTHOR_EMAIL=demo@example.invalid",
           "-e", "GIT_COMMITTER_NAME=Demo", "-e", "GIT_COMMITTER_EMAIL=demo@example.invalid", "-e", "HOME=/tmp"]
    sh("run", "--rm", "--user", "0", "-v", f"{VOL}:/repo", *env, "--entrypoint", "sh", AGENT_IMG, "-c",
       " && ".join(script) + " && chmod -R a+rwX /repo")


def configurations(sc):
    """Every configuration of the scenario's chains, once, with its snapshot dependencies by name."""
    confs = {}
    for chain in sc["teamcity"]["builds"].values():
        for b in chain:
            confs.setdefault(b["name"], {"deps": set(), "fails": set(), "runs": False})
            confs[b["name"]]["deps"] |= {chain[d]["name"] for d in b.get("deps", [])}
    for br, chain in sc["teamcity"]["builds"].items():
        for b in chain:
            if b.get("status") == "FAILURE":
                confs[b["name"]]["fails"].add(br)
            if b.get("state") == "running":
                confs[b["name"]]["runs"] = True
    return confs


def build_world(rest, sc):
    rest.call("/app/rest/projects", {"id": "Acme", "name": "Acme", "parentProject": {"locator": "id:_Root"}})
    proj = sc["teamcity"].get("project", "Payments")
    pid = "Acme_" + re.sub(r"\W+", "", proj)
    rest.call("/app/rest/projects", {"id": pid, "name": proj, "parentProject": {"locator": "id:Acme"}})
    rest.call("/app/rest/vcs-roots", {"id": pid + "_Repo", "name": "repo", "vcsName": "jetbrains.git",
                                      "project": {"id": pid}, "properties": {"property": [
                                          {"name": "url", "value": "file:///repo"}, {"name": "branch", "value": "refs/heads/main"},
                                          {"name": "teamcity:branchSpec", "value": "+:refs/heads/*"},
                                          {"name": "authMethod", "value": "ANONYMOUS"}]}})
    ids = {}
    for name, c in configurations(sc).items():
        bt = pid + "_" + re.sub(r"\W+", "", name)
        ids[name] = bt
        fail = " ".join(f'"{b}"' for b in sorted(c["fails"]))
        body = "sleep 1800" if c["runs"] else (f'for b in {fail}; do [ "%teamcity.build.branch%" = "$b" ] && exit 1; done; echo ok'
                                               if fail else "echo ok")
        # the parts of a configuration go in one by one: the create call takes only its name and id
        bt = rest.call(f"/app/rest/projects/id:{pid}/buildTypes", {"id": bt, "name": name, "project": {"id": pid}})["id"]
        rest.call(f"/app/rest/buildTypes/id:{bt}/vcs-root-entries", {"id": pid + "_Repo", "vcs-root": {"id": pid + "_Repo"}})
        rest.call(f"/app/rest/buildTypes/id:{bt}/settings/checkoutMode", "ON_SERVER", method="PUT", text=True)
        rest.call(f"/app/rest/buildTypes/id:{bt}/steps", {"name": "run", "type": "simpleRunner", "properties": {"property": [
            {"name": "script.content", "value": body}, {"name": "use.custom.script", "value": "true"}]}})
        got = rest.call(f"/app/rest/buildTypes/id:{bt}?fields=id,steps(count),vcs-root-entries(count)")
        if got["steps"]["count"] != 1 or got["vcs-root-entries"]["count"] != 1:
            sys.exit(f"the configuration {name} was not set up: {got}")
        ids[name] = got["id"]
    for name, c in configurations(sc).items():
        for d in sorted(c["deps"]):
            rest.call(f"/app/rest/buildTypes/id:{ids[name]}/snapshot-dependencies",
                      {"id": ids[d], "type": "snapshot_dependency", "source-buildType": {"id": ids[d]}})
    return ids


def authorize_agents(rest):
    def connected():
        a = rest.call("/app/rest/agents?locator=connected:true,authorized:any").get("agent", [])
        return a if len(a) >= len(AGENTS) else None
    for a in wait("the agents", connected, timeout=1200, every=10):
        rest.call(f"/app/rest/agents/id:{a['id']}/authorized", "true", method="PUT", text=True)
    wait("authorized agents", lambda: len(rest.call("/app/rest/agents?locator=connected:true,authorized:true,enabled:true")
                                          .get("agent", [])) >= len(AGENTS), timeout=1200, every=10)


def run_builds(rest, sc, ids):
    """Each branch's chain: its tops are queued, their dependencies come with them; the finished ones first, the running
    ones last, so the agents are free for them."""
    def tops(chain):
        deps = {chain[d]["name"] for b in chain for d in b.get("deps", [])}
        return [b["name"] for b in chain if b["name"] not in deps]
    order = sorted(sc["teamcity"]["builds"].items(), key=lambda kv: any(b.get("state") == "running" for b in kv[1]))
    for br, chain in order:
        for name in tops(chain):
            rest.call("/app/rest/buildQueue", {"buildType": {"id": ids[name]}, "branchName": br})
        if not any(b.get("state") == "running" for b in chain):  # wait for it to end before the next
            wait(f"the builds of {br}", lambda br=br: not rest.call("/app/rest/buildQueue").get("count") and
                 not rest.call("/app/rest/builds?locator=running:true,defaultFilter:false").get("count"), timeout=1200)

    def settled():
        for br, chain in sc["teamcity"]["builds"].items():
            got = answer(rest, br).get("build", [])
            by = {(b.get("buildType") or {}).get("name"): b for b in got}
            for b in chain:
                x = by.get(b["name"])
                if not x or x.get("state") != b.get("state", "finished"):
                    return False
        return True
    wait("every build in its scenario state", settled, timeout=1800, every=10)


def answer(rest, branch):
    return rest.call(links.tc_builds_path(branch))


def scrub(x):
    """The server's own address only; nothing else of the machine."""
    return json.loads(re.sub(r"https?://[^/\"]+", "http://localhost:8111", json.dumps(x)))


def record(rest, sc, check):
    os.makedirs(OUT, exist_ok=True)
    version = rest.call("/app/rest/server").get("version", "")
    diff = []
    for br in sc["teamcity"]["builds"]:
        rec = {"system": "teamcity", "version": version, "branch": br, "request": links.tc_builds_path(br),
               "answer": scrub(answer(rest, br))}
        path = os.path.join(OUT, re.sub(r"\W+", "-", br).strip("-").lower() + ".json")
        if check:
            sys.path.insert(0, os.path.join(ROOT, "tests"))
            from test_recorded import shape  # noqa: E402
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
            if shape(old["answer"]) != shape(rec["answer"]):
                diff.append(br)
        else:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(rec, f, indent=1, ensure_ascii=False)
                f.write("\n")
            print("recorded", os.path.relpath(path, ROOT))
    if diff:
        sys.exit("the real answers changed shape for: " + ", ".join(diff) + " (record again, fix the demo and the parser)")


def down():
    for c in (SRV, *AGENTS):
        sh("rm", "-f", c, check=False)
    sh("network", "rm", NET, check=False)
    sh("volume", "rm", VOL, check=False)


def teamcity(keep, check):
    with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
        sc = json.load(f)
    down()
    sh("network", "create", NET)
    sh("volume", "create", VOL)
    try:
        seed_repo(sc)
        sh("run", "-d", "--name", SRV, "--network", NET, "-p", f"127.0.0.1:{PORT}:8111", "-v", f"{VOL}:/repo",
           "-e", "TEAMCITY_SERVER_OPTS=-Dteamcity.git.allowFileUrl=true", SERVER_IMG)
        rest = first_start()
        ids = build_world(rest, sc)
        for a in AGENTS:
            sh("run", "-d", "--name", a, "--network", NET, "-e", f"SERVER_URL=http://{SRV}:8111", "-e", f"AGENT_NAME={a}",
               "-v", f"{VOL}:/repo", AGENT_IMG)
        authorize_agents(rest)
        run_builds(rest, sc, ids)
        record(rest, sc, check)
    finally:
        if not keep:
            down()


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("system", choices=["teamcity"])
    p.add_argument("--keep", action="store_true", help="leave the containers running")
    p.add_argument("--check", action="store_true", help="compare with the recordings, write nothing")
    a = p.parse_args()
    teamcity(a.keep, a.check)


if __name__ == "__main__":
    main()
