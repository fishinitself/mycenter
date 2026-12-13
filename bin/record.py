#!/usr/bin/env python3
"""DEMO-12: record real answers of a system for the tests, from the system run in containers, never a work server.

    python3 bin/record.py teamcity [--keep] [--check] [--only approve]

teamcity: starts TeamCity (server and two agents) in Docker (or podman's docker), passes its first start (a new
installation, the internal database, the license agreement accepted with no usage statistics), builds the demo
scenario's "teamcity" world there (its people as users; a git repository with its branches and their authors' commits;
the project "Acme / Payments" with its configurations and snapshot dependencies; the default branch built before and
after a merge; builds that fail, run, pass), runs the builds, and writes the answers to every request the board sends
(demo.tc_requests: the cards' chains and the builds feed's, asked as the user "you") into tests/recorded/teamcity/. The containers, their
network and volume are removed at the end unless --keep.

A queued entry with "approve" gets TeamCity's Build approval feature (those users approve it): it waits in the queue
for them, its answers are recorded, then "you" approves it and that answer is recorded too (CI-7, CI-10).

--only approve builds only the branches with such entries (no agents: nothing runs) and records only the requests
about them, the queue and the approval; the other recordings stay as they are.

--check writes nothing: it compares the fresh answers' shape with the recordings and exits 1 when they differ (the
weekly run and the run before a release).

Heavy (two images of about 2.5 GB each, several GB of memory, some minutes); not part of the unit tests. It reaches no
server but its own containers, and the user's teamcity CLI and its login are not used."""
import argparse, hashlib, http.cookiejar, json, os, re, subprocess, sys, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from mycenter.board import demo  # noqa: E402
from mycenter.board.demo_cli import conf_id  # noqa: E402
from mycenter.sessions import links  # noqa: E402
from mycenter.sources.ci import teamcity as tc_adapter  # noqa: E402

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
    def __init__(self, token, user=""):
        self.auth = "Basic " + __import__("base64").b64encode(f"{user}:{token}".encode()).decode()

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


DEMO_PW = "demo-recording"  # the made-up users' password, in a throwaway container only


def person_mail(p):
    return f"{p}@example.invalid"  # TeamCity names a git author by the mail's user part: the person's id


def git(script):
    """Runs git in the repository volume, in a throwaway container (the agent image has git), as no one of this machine."""
    env = ["-e", "HOME=/tmp", "-e", "GIT_CONFIG_NOSYSTEM=1"]
    sh("run", "--rm", "--user", "0", "-v", f"{VOL}:/repo", *env, "--entrypoint", "sh", AGENT_IMG, "-c",
       "set -e; cd /repo; git config --global --add safe.directory /repo; " + script + "; chmod -R a+rwX /repo")


def commit(author, message):
    m = person_mail(author)
    return (f"GIT_AUTHOR_NAME={author} GIT_AUTHOR_EMAIL={m} GIT_COMMITTER_NAME={author} GIT_COMMITTER_EMAIL={m} "
            f"git commit -q --allow-empty -m '{message}'")


def markers(sc, chain, status_of):
    """The files that make a configuration fail (fail/<its id>), for the entries whose status_of(entry) is FAILURE."""
    proj = sc["teamcity"]["project"]
    return "rm -rf fail; mkdir -p fail; " + "".join(f"touch fail/{conf_id(proj, b['name'])}; " for b in chain
                                                  if status_of(b) == "FAILURE") + "git add -A . "


def author_of(chain):
    return next((b["author"] for b in chain if b.get("author")), "maya")


def seed_repo(sc):
    """The repository: main as it was before (the previous builds' failures), and the scenario's branches, each with a
    commit of its author that sets which configurations fail there."""
    t = sc["teamcity"]
    main = t["builds"].get(t["default"], [])
    script = ["rm -rf /repo/* /repo/.git 2>/dev/null || true", f"git init -q -b {t['default']} .", "echo demo > README.md",
              markers(sc, main, lambda b: b.get("prev")), commit("maya", "Initial commit")]
    for br, chain in t["builds"].items():
        if br == t["default"]:
            continue
        script += [f"git checkout -qb {br} {t['default']}", f"echo {br} > change.txt",
                   markers(sc, chain, lambda b: b.get("status")), commit(author_of(chain), f"Work on {br}")]
    script.append(f"git checkout -q {t['default']}")
    git("; ".join(script))


def merge_into_main(sc):
    """CI-6: the default branch after the merge: its author's commit sets the scenario's final failures."""
    t = sc["teamcity"]
    main = t["builds"].get(t["default"], [])
    git(f"git checkout -q {t['default']}; {markers(sc, main, lambda b: b.get('status'))}; {commit(author_of(main), 'Merge the work')}")


def approving(sc):
    """The branches whose chains have a build that waits for approval."""
    return [br for br, ch in sc["teamcity"]["builds"].items() if any(b.get("approve") for b in ch)]


def configurations(sc):
    """Every configuration of the scenario's chains, once, with its snapshot dependencies by name and its approvers."""
    confs = {}
    for chain in sc["teamcity"]["builds"].values():
        for b in chain:
            confs.setdefault(b["name"], {"deps": set(), "runs": False, "approve": []})
            confs[b["name"]]["deps"] |= {chain[d]["name"] for d in b.get("deps", [])}
            confs[b["name"]]["runs"] |= b.get("state") == "running"
            confs[b["name"]]["approve"] += [u for u in b.get("approve", []) if u not in confs[b["name"]]["approve"]]
    return confs


def users(rest, sc):
    """The scenario's people who start builds or write commits, as TeamCity users (a new user may run builds)."""
    t = sc["teamcity"]
    people = {"you"} | {b.get(k) for ch in t["builds"].values() for b in ch for k in ("by", "author") if b.get(k)} | \
        {u for ch in t["builds"].values() for b in ch for u in b.get("approve", [])}
    for p in sorted(people):
        rest.call("/app/rest/users", {"username": p, "name": sc["people"].get(p, p), "password": DEMO_PW})
    return {p: Rest(DEMO_PW, p) for p in people}


def build_world(rest, sc):
    rest.call("/app/rest/projects", {"id": "Acme", "name": "Acme", "parentProject": {"locator": "id:_Root"}})
    proj = sc["teamcity"].get("project", "Payments")
    pid = "Acme_" + re.sub(r"\W+", "", proj)
    rest.call("/app/rest/projects", {"id": pid, "name": proj, "parentProject": {"locator": "id:Acme"}})
    rest.call("/app/rest/vcs-roots", {"id": pid + "_Repo", "name": "repo", "vcsName": "jetbrains.git",
                                      "project": {"id": pid}, "properties": {"property": [
                                          {"name": "url", "value": "file:///repo"},
                                          {"name": "branch", "value": "refs/heads/" + sc["teamcity"]["default"]},
                                          {"name": "teamcity:branchSpec", "value": "+:refs/heads/*"},
                                          {"name": "authMethod", "value": "ANONYMOUS"}]}})
    ids = {}
    for name, c in configurations(sc).items():
        want = conf_id(proj, name)
        body = "sleep 1800" if c["runs"] else f"if [ -f fail/{want} ]; then echo 'failed on purpose'; exit 1; fi; echo ok"
        # the parts of a configuration go in one by one: the create call takes only its name and id
        bt = rest.call(f"/app/rest/projects/id:{pid}/buildTypes", {"id": want, "name": name, "project": {"id": pid}})["id"]
        if bt != want:
            sys.exit(f"TeamCity named the configuration {name} {bt}, the demo names it {want}: make demo_cli.conf_id agree")
        rest.call(f"/app/rest/buildTypes/id:{bt}/vcs-root-entries", {"id": pid + "_Repo", "vcs-root": {"id": pid + "_Repo"}})
        rest.call(f"/app/rest/buildTypes/id:{bt}/settings/checkoutMode", "ON_SERVER", method="PUT", text=True)
        rest.call(f"/app/rest/buildTypes/id:{bt}/steps", {"name": "run", "type": "simpleRunner", "properties": {"property": [
            {"name": "script.content", "value": body}, {"name": "use.custom.script", "value": "true"}]}})
        if c["approve"]:  # TeamCity's Build approval: the build waits in the queue until one of them approves it
            rest.call(f"/app/rest/buildTypes/id:{bt}/features", {"type": "approval-feature", "properties": {"property": [
                {"name": "rules", "value": "\n".join(f"user:{u}" for u in c["approve"])}]}})
        got = rest.call(f"/app/rest/buildTypes/id:{bt}?fields=id,steps(count),vcs-root-entries(count),features(count)")
        if got["steps"]["count"] != 1 or got["vcs-root-entries"]["count"] != 1 or got["features"]["count"] != (1 if c["approve"] else 0):
            sys.exit(f"the configuration {name} was not set up: {got}")
        ids[name] = bt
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


def run_builds(rest, sc, ids, people):
    """Each branch's chain: its tops are queued (by their "by", else by the super user), their dependencies come with
    them. The default branch runs twice: as it was before (the previous builds), then after the merge. The finished
    ones first, the running ones last, so the agents are free for them."""
    t = sc["teamcity"]

    def tops(chain):
        deps = {chain[d]["name"] for b in chain for d in b.get("deps", [])}
        return [b for b in chain if b["name"] not in deps]

    def idle():
        return not rest.call("/app/rest/buildQueue").get("count") and \
            not rest.call("/app/rest/builds?locator=running:true,defaultFilter:false").get("count")

    def run(br, chain):
        for b in tops(chain):
            people.get(b.get("by"), rest).call("/app/rest/buildQueue", {"buildType": {"id": ids[b["name"]]}, "branchName": br})
        if not any(b.get("state") in ("running", "queued") for b in chain):  # wait for it to end before the next
            wait(f"the builds of {br}", idle, timeout=1200)

    main = t["builds"].get(t["default"], [])
    if any(b.get("prev") for b in main) and t["default"] in t["builds"]:
        run(t["default"], [{k: v for k, v in b.items() if k != "by"} for b in main])
        merge_into_main(sc)
    order = sorted(t["builds"].items(), key=lambda kv: (kv[0] != t["default"], any(b.get("state") == "running" for b in kv[1]),
                                                       any(b.get("approve") for b in kv[1])))  # waiting ones last: they stay queued
    for br, chain in order:
        run(br, chain)

    def settled():
        queue = rest.call("/app/rest/buildQueue?fields=build(buildType(name),branchName,approvalInfo(status))").get("build", [])
        for b in queue:
            if b.get("approvalInfo") and b["approvalInfo"].get("status") != "waitingForApproval":
                return False
        for br, chain in t["builds"].items():
            if any(b.get("approve") for b in chain):  # it waits in the queue for its approval
                if not any(q.get("branchName") == br and q.get("approvalInfo") for q in queue):
                    return False
                continue
            got = rest.call(links.tc_builds_path(br)).get("build", [])
            by = {}
            for x in got:  # newest first
                by.setdefault((x.get("buildType") or {}).get("name"), x)
            for b in chain:
                x = by.get(b["name"])
                if not x or x.get("state") != b.get("state", "finished") or \
                        (x.get("state") == "finished" and x.get("status") != b.get("status", "SUCCESS")):
                    return False
        return True
    wait("every build in its scenario state", settled, timeout=1800, every=10)


def scrub(x):
    """The server's own address only; nothing else of the machine."""
    return json.loads(re.sub(r"https?://[^/\"]+", "http://localhost:8111", json.dumps(x)))


def about(sc, req, use):
    """Whether a request is one --only approve records: the approval, the queue, or one about its branches or
    configurations."""
    t, r = sc["teamcity"], urllib.parse.unquote(req)
    names = approving(sc) + [conf_id(t["project"], b["name"]) for br in approving(sc) for b in t["builds"][br]]
    return use == "approve" or "/buildQueue" in r or any(f":{n})" in r for n in names)


def approve_answer(you):
    """CI-10: "you" approves the build that waits for them, as the board does on the user's confirmed click."""
    q = you.call("/app/rest/buildQueue?fields=build(id,approvalInfo(status,canBeApprovedByCurrentUser))").get("build", [])
    bid = next(b["id"] for b in q if (b.get("approvalInfo") or {}).get("canBeApprovedByCurrentUser"))
    return you.call(tc_adapter.path_approve(str(bid)), method="POST")


def record(you, sc, check, only=False):
    """The answers to every request the board sends (demo.tc_requests), asked as the user "you"; the approval last.
    only: just those about the builds that wait for approval (about())."""
    os.makedirs(OUT, exist_ok=True)
    version = you.call("/app/rest/server").get("version", "")
    diff, names = [], set()
    reqs = [(u, r) for u, r in demo.tc_requests(sc) if not only or about(sc, r, u)]
    for use, req in sorted(reqs, key=lambda x: x[0] == "approve"):
        branch = re.search(r"branch:\(name:([^)]*)\)", urllib.parse.unquote(req))
        got = approve_answer(you) if use == "approve" else you.call(req)
        got = json.loads(got) if isinstance(got, str) else got
        rec = {"system": "teamcity", "version": version, "use": use, "request": req, "answer": scrub(got)}
        if use == "chains":
            rec["branch"] = branch[1]
            name = re.sub(r"\W+", "-", branch[1]).strip("-").lower()
        else:
            name = "b-" + hashlib.sha1(req.encode()).hexdigest()[:10]
        names.add(name + ".json")
        path = os.path.join(OUT, name + ".json")
        if check:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
            if demo.answer_shape(old["answer"]) != demo.answer_shape(rec["answer"]):
                diff.append(req)
        else:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(rec, f, indent=1, ensure_ascii=False)
                f.write("\n")
    if not check and not only:
        for old in set(os.listdir(OUT)) - names:  # a request the board no longer sends
            os.remove(os.path.join(OUT, old))
        print(f"recorded {len(names)} answers into", os.path.relpath(OUT, ROOT))
    if diff:
        sys.exit("the real answers changed shape for: " + ", ".join(diff) + " (record again, fix the demo and the parser)")


def down():
    for c in (SRV, *AGENTS):
        sh("rm", "-f", c, check=False)
    sh("network", "rm", NET, check=False)
    sh("volume", "rm", VOL, check=False)


def teamcity(keep, check, only=False):
    with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
        sc = json.load(f)
    if only:  # the branches that wait for approval: nothing in them runs, so no agents
        t = sc["teamcity"]
        sc = {**sc, "teamcity": {**t, "builds": {br: t["builds"][br] for br in approving(sc)}}}
    down()
    sh("network", "create", NET)
    sh("volume", "create", VOL)
    try:
        seed_repo(sc)
        sh("run", "-d", "--name", SRV, "--network", NET, "-p", f"127.0.0.1:{PORT}:8111", "-v", f"{VOL}:/repo",
           "-e", "TEAMCITY_SERVER_OPTS=-Dteamcity.git.allowFileUrl=true", SERVER_IMG)
        rest = first_start()
        ids = build_world(rest, sc)
        people = users(rest, sc)
        if only:
            run_builds(rest, sc, ids, people)
            with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
                record(people["you"], json.load(f), check, only=True)  # the requests of the whole scenario, about these
            return
        for a in AGENTS:
            sh("run", "-d", "--name", a, "--network", NET, "-e", f"SERVER_URL=http://{SRV}:8111", "-e", f"AGENT_NAME={a}",
               "-v", f"{VOL}:/repo", AGENT_IMG)
        authorize_agents(rest)
        run_builds(rest, sc, ids, people)
        record(people["you"], sc, check)
    finally:
        if not keep:
            down()


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("system", choices=["teamcity"])
    p.add_argument("--keep", action="store_true", help="leave the containers running")
    p.add_argument("--check", action="store_true", help="compare with the recordings, write nothing")
    p.add_argument("--only", choices=["approve"], help="only the builds that wait for approval (no agents)")
    a = p.parse_args()
    teamcity(a.keep, a.check, a.only == "approve")


if __name__ == "__main__":
    main()
