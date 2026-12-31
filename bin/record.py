#!/usr/bin/env python3
"""DEMO-12: record real answers of a system for the tests, from the system run in containers, never a work server.

    python3 bin/record.py teamcity [--keep] [--check] [--only approve]
    python3 bin/record.py github [--check]
    python3 bin/record.py github-objects [--check]
    python3 bin/record.py gitlab [--keep] [--check]
    python3 bin/record.py jenkins [--keep] [--check]
    python3 bin/record.py bitbucket [--keep] [--check]
    python3 bin/record.py bitbucket-11 [--keep]
    python3 bin/record.py jira [--keep] [--check]
    python3 bin/record.py linear-schema [--check]
    python3 bin/record.py jira-cloud [--check]   (JIRA_CLOUD_URL, JIRA_CLOUD_EMAIL, JIRA_CLOUD_TOKEN: a keychain: or $ reference)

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

github: the scenario's "actions" in the sandbox repository fishinitself/mycenter-ci-sandbox (made for this; its owner
approved pushes to its main): pushes the default branch twice and each other branch (fail/build where Build fails),
dispatches the deploy that waits for approval in "staging", records the answers to every request the board sends
(demo.gh_requests, through the gh CLI as the sandbox's owner, recorded as "you" in acme/payments-sdk) into
tests/recorded/github/, and approves the deploy last. By hand only: the workflow's token cannot dispatch or approve there.

gitlab: starts GitLab CE and a runner (shell executor) in Docker, makes the scenario's "gitlab" world there (the user
"you", a Developer of the project acme/platform/infra; its .gitlab-ci.yml with a test job that writes a JUnit report
and a manual deploy job on the default branch; the default branch pushed twice, the second time stopping at the
manual job; a branch whose test fails), records the answers to every request the board sends (demo.gl_requests, as
"you") into tests/recorded/gitlab/, plays the manual job last, and removes the containers, their network, volumes and
images unless --keep. GitLab wants about 4 GB of memory: run it alone.

jenkins: builds an image of Jenkins LTS with the Pipeline plugins (multibranch, git, JUnit, Stage View), starts it
with security on and the users "admin" and "you" (an API token of "you" made inside), a git repository with the
scenario's branches and a Jenkinsfile (a test stage that writes a JUnit report and fails on a branch with FAIL, a
deploy stage that waits at an input where DEPLOY is), the folder and multibranch job of the scenario's "jenkins";
lets the branch indexing build every branch, then builds as "you" (the failed branch again, and the default branch
with DEPLOY, which waits at its input), records the answers to every request the board sends (demo.jk_requests, as
"you") into tests/recorded/jenkins/, answers the input last, and removes the container and its image unless --keep.

github-objects: pull requests, issues and projects (DEMO-12, #188) in the same sandbox, by hand: a pull request of
the scenario's release branch with a comment and a review thread, an issue that mentions its owner, and a private
project of the owner's with both. The board's own code runs against them (the pull requests' searches and checks, a
pull request by its link and by a session's branch, the issues' and a list's searches, the projects, the choices)
through a gh that records each call and its answer into tests/recorded/github-objects/: the searches GitHub runs over
all of the owner's work are kept to the sandbox (repo:), the answers about the owner's account (repositories,
projects) keep only the sandbox's, and every name is the scenario's.

bitbucket: Bitbucket Data Center in Docker with Atlassian's published 3-hour developer license (read from their
timebomb page at each run, or $BITBUCKET_LICENSE), set up unattended (embedded database, no search server): the
scenario's people as users, its projects and repositories with their branches, its pull requests (reviewers, a
comment, approvals, a merge check of two approvals, the head commits' build statuses); the board's own code runs
against it as "you" and each request and its answer is recorded into tests/recorded/bitbucket/ (#188). The container
and its image are removed at the end unless --keep.

jira: Jira Software Data Center 9.12 LTS in Docker with Atlassian's published 3-hour developer license, its setup
wizard passed by the script (the internal database, a private instance, the license, the administrator, no mail);
the scenario's people as users, a scrum project with its board and an active sprint, issues assigned to and
reported by "you" with comments that mention "you"; the board's own code runs against it as "you" (the connection's
check, the Jira list, the Tasks window's groups, the choices, an issue for a new session) and each request and its
answer is recorded into tests/recorded/jira/ (#188).

jira-cloud: the user's own free Jira Cloud site (its address, its account's mail and an API token as a reference: the
user's own steps); a scrum project PAY with an active sprint and the scenario's first issues, made once and found
again; every person there is the user, as a Cloud site invites real people by mail. The board's Cloud path runs
against it (the check, the Jira list, the Tasks window's groups, the choices, an issue for a new session) and each
request and answer is recorded into tests/recorded/jira-cloud/ with the site as acme.atlassian.net and the user's
name, mail and accountId made up; other projects of the site are left out (#188).

linear-schema: Linear's published GraphQL schema (its SDK's schema.graphql, MIT), cut to the types the board's
queries reach, into tests/recorded/linear/schema.json: the tests check each query of the board against it and the
demo's answers against what the schema says the queries give (#188). Linear has no sandbox to record answers in.

bitbucket-11: Bitbucket Data Center 11 (its latest image), where Basic authentication is off from the start (#226):
its administrator signs in through the page's login, makes an HTTP access token, and the board's connection check
runs with it (Bearer) and with a user and password (Basic, refused); each answer, its status and who the server says
signed in (X-AUSERNAME) are recorded into tests/recorded/bitbucket-11/.

Heavy (two images of about 2.5 GB each, several GB of memory, some minutes); not part of the unit tests. It reaches no
server but its own containers; the teamcity CLI is used only for the log, pointed at the container through its
environment (TEAMCITY_URL, TEAMCITY_TOKEN), so the user's saved logins are not read or changed."""
import argparse, hashlib, http.cookiejar, json, os, re, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from mycenter.board import demo  # noqa: E402
from mycenter.board.demo_cli import conf_id  # noqa: E402
from mycenter.sessions import links  # noqa: E402
from mycenter.sources.ci import github as tc_gh, teamcity as tc_adapter  # noqa: E402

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
        # a failure reports a failed test (CI-11: Fix it reads the failed tests), then the step fails
        test = "##teamcity[{0} name='RefundServiceTest.refundTwiceReturnsSameResult'{1}]"
        failing = "; ".join(["echo \"" + test.format(k, extra) + "\"" for k, extra in
                             (("testStarted", ""), ("testFailed", " message='expected: 409 but was: 200'"), ("testFinished", ""))])
        body = "sleep 1800" if c["runs"] else f"if [ -f fail/{want} ]; then echo 'failed on purpose'; {failing}; exit 1; fi; echo ok"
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
    return use == "approve" or "/buildQueue" in r or any(f":{n})" in r for n in names)  # Fix it needs a run with agents


def failed_build(you, sc):
    """CI-11: a finished failed build of the scenario (the first of the default branch's), for Fix it's requests."""
    got = you.call("/app/rest/builds?locator=status:FAILURE,state:finished,defaultFilter:false,count:20&fields=build(id)").get("build", [])
    return str(got[0]["id"])


def tc_log(you, build_id):
    """What the board reads for the log (the teamcity CLI's "run log --tail", connections.teamcity.log), as the user
    "you": the CLI pointed at the container with a token of "you" made there, through its environment; its saved
    logins are not read or changed."""
    token = you.call("/app/rest/users/current/tokens", {"name": "recording"})["value"]
    env = {**os.environ, "TEAMCITY_URL": BASE, "TEAMCITY_TOKEN": token}
    r = subprocess.run(["teamcity", "run", "log", build_id, "--tail", str(tc_adapter.LOG_TAIL), "--raw", "--no-input"], capture_output=True,
                       text=True, timeout=60, env=env)
    if r.returncode:
        sys.exit("teamcity run log: " + (r.stderr or r.stdout).strip()[:300])
    return r.stdout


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
    failed = failed_build(you, sc) if any(u == "fix" for u, _ in reqs) else ""
    for use, req in sorted(reqs, key=lambda x: x[0] == "approve"):
        branch = re.search(r"branch:\(name:([^)]*)\)", urllib.parse.unquote(req))
        if use == "fix" and req.startswith("run log"):
            got = tc_log(you, failed)
        else:
            got = approve_answer(you) if use == "approve" else you.call(req.replace("{failed}", failed))
        got = json.loads(got) if isinstance(got, str) and got[:1] in "{[" else got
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
        sh("rm", "-f", "-v", c, check=False)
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


# ---------------------------------------------------------------- GitHub Actions

SANDBOX = "fishinitself/mycenter-ci-sandbox"  # its own public repository: two workflows, an environment "staging"
GH_OUT = os.path.join(ROOT, "tests", "recorded", "github")
NOREPLY_ID, NOREPLY_LOGIN = "2427004", "fishinitself"  # the sandbox owner's public id and login, recorded as "you"


def gh(*args, check=True):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)
    if r.returncode and "--allow-escape-sequences" in r.stderr:  # #532: gh 2.108 prints a job's log only when asked
        r = subprocess.run(["gh", *args, "--allow-escape-sequences"], capture_output=True, text=True, timeout=120)
    if check and r.returncode:
        sys.exit("gh " + " ".join(args[:3]) + ": " + r.stderr.strip()[:300])
    return r.stdout


def gh_runs(q):
    return json.loads(gh("api", f"repos/{SANDBOX}/actions/runs?{q}"))["workflow_runs"]


def sandbox_world(sc):
    """The scenario's runs in the sandbox: the default branch built twice (the run before and the latest), each other
    branch pushed with fail/build where its Build fails, then the deploy dispatched to wait for approval. Commits by
    the owner's noreply address, never a personal one."""
    a, work = sc["actions"], tempfile.mkdtemp()
    mail = f"{NOREPLY_ID}+{NOREPLY_LOGIN}@users.noreply.github.com"
    env = {**os.environ, "GIT_AUTHOR_NAME": NOREPLY_LOGIN, "GIT_AUTHOR_EMAIL": mail, "GIT_COMMITTER_NAME": NOREPLY_LOGIN,
           "GIT_COMMITTER_EMAIL": mail}
    cred = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]

    def git(*args):
        subprocess.run(["git", *cred, "-C", work, *args], check=True, capture_output=True, env=env, timeout=120)

    for r in gh_runs("status=waiting"):  # an earlier recording's deploy: it is not this one
        gh("api", "-X", "POST", f"repos/{SANDBOX}/actions/runs/{r['id']}/cancel", check=False)
    subprocess.run(["git", *cred, "clone", "-q", f"https://github.com/{SANDBOX}.git", work], check=True, capture_output=True, timeout=120)

    def push(branch, fail, n):
        before = {r["id"] for r in gh_runs(f"branch={branch}&per_page=50")}
        os.makedirs(os.path.join(work, "fail"), exist_ok=True)
        marker = os.path.join(work, "fail", "build")
        if fail:
            open(marker, "w").close()
        elif os.path.exists(marker):
            os.remove(marker)
        with open(os.path.join(work, "round.txt"), "w") as f:
            f.write(f"{branch} {n} {time.time()}\n")
        git("add", "-A")
        git("commit", "-q", "-m", f"Recording: {branch} {n}")
        git("push", "-q", "-f", "origin", f"HEAD:{branch}")

        def done():
            new = [r for r in gh_runs(f"branch={branch}&per_page=50") if r["id"] not in before and r["event"] == "push"]
            return new if new and all(r["status"] == "completed" for r in new) else None
        wait(f"the Build of {branch}", done, timeout=900, every=10)

    default = a["default"]
    git("checkout", "-q", default)
    main = a["runs"].get(default, [])
    build_of = lambda chain: next((r for r in chain if r["workflow"] == "build.yml"), None)
    if build_of(main) and build_of(main).get("prev"):
        push(default, build_of(main)["prev"] == "failure", 1)
    push(default, (build_of(main) or {}).get("conclusion") == "failure", 2)
    for br, chain in a["runs"].items():
        if br != default and build_of(chain):
            git("checkout", "-q", "-B", br, default)
            push(br, build_of(chain).get("conclusion") == "failure", 1)
    if any(r.get("status") == "waiting" for ch in a["runs"].values() for r in ch):
        gh("workflow", "run", "deploy.yml", "-R", SANDBOX, "--ref", default)
        return wait("the deploy waiting for approval", lambda: (gh_runs("status=waiting") or [None])[0], timeout=600, every=5)["id"]
    return None


def gh_scrub(text):
    """The sandbox as the scenario's repository, its owner as "you"."""
    for a, b in ((SANDBOX, "{repo}"), (SANDBOX.split("/")[1], "payments-sdk"), (NOREPLY_LOGIN, "you"), (NOREPLY_ID, "1000001")):
        text = text.replace(a, b)
    return text


def failed_run_and_job(sc):
    """CI-11: the sandbox's failed Build run of the scenario's red branch, and its failed job."""
    a = sc["actions"]
    br = next(br for br, ch in a["runs"].items() if any(r.get("conclusion") == "failure" for r in ch))
    run = next(r for r in gh_runs(f"branch={br}&per_page=20") if r["conclusion"] == "failure")
    jobs = json.loads(gh("api", f"repos/{SANDBOX}/actions/runs/{run['id']}/jobs?filter=latest"))["jobs"]
    return run["id"], next(j["id"] for j in jobs if j["conclusion"] == "failure")


def record_github(sc, check):
    a = sc["actions"]
    waiting = sandbox_world(sc)
    run, job = failed_run_and_job(sc)
    os.makedirs(GH_OUT, exist_ok=True)
    diff, names = [], set()
    for use, req in sorted(demo.gh_requests(sc), key=lambda x: x[0] == "approve"):
        real = req.replace(a["repo"], SANDBOX).replace("{id}", str(waiting)).replace("{run}", str(run)).replace("{job}", str(job)) \
            .replace("actor=you", "actor=" + NOREPLY_LOGIN)
        if use == "approve":  # CI-10: as the board does on the user's confirmed click
            pend = json.loads(gh("api", real, "--jq", tc_gh.JQ_PENDING))
            args = ["api", "-X", "POST", real, "-f", "state=approved", "-f", "comment=Approved on MY CENTER"]
            for p in pend:
                args += ["-F", f"environment_ids[]={p['environment']['id']}"]
            out = gh(*args, "--jq", "[.[] | {id}]")  # the deployments it lets go on
        else:
            jq = tc_gh.jq_of(req)
            out = gh("api", real, *(["--jq", jq] if jq else []))
        text = gh_scrub(out).replace("{repo}", a["repo"])
        answer = json.loads(text) if tc_gh.jq_of(req) or use == "approve" else text  # a job's log is text
        rec = {"system": "github", "use": use, "request": req, "answer": answer}
        name = ("approve" if use == "approve" else "r-" + hashlib.sha1(req.encode()).hexdigest()[:10]) + ".json"
        if use == "fix":
            rec["note"] = "{run}: the failed Build run; {job}: its failed job"
        names.add(name)
        path = os.path.join(GH_OUT, name)
        if check:
            with open(path, encoding="utf-8") as f:
                if demo.answer_shape(json.load(f)["answer"]) != demo.answer_shape(answer):
                    diff.append(req)
        else:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(rec, f, indent=1, ensure_ascii=False)
                f.write("\n")
    if not check:
        for old in set(os.listdir(GH_OUT)) - names:
            os.remove(os.path.join(GH_OUT, old))
        print(f"recorded {len(names)} answers into", os.path.relpath(GH_OUT, ROOT))
    if diff:
        sys.exit("the real answers changed shape for: " + ", ".join(diff))


def github(check):
    with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
        record_github(json.load(f), check)


# ---------------------------------------------------------------- GitLab CI

GL_IMG, GL_RUNNER_IMG = "docker.io/gitlab/gitlab-ce:latest", "docker.io/gitlab/gitlab-runner:latest"
GL_SRV, GL_RUNNER, GL_NET, GL_VOLS = "mcrec-gl", "mcrec-gl-runner", "mcrec-gl-net", ("mcrec-gl-config", "mcrec-gl-data")
GL_PORT = 18929
GL_BASE = f"http://127.0.0.1:{GL_PORT}"
GL_OUT = os.path.join(ROOT, "tests", "recorded", "gitlab")
GL_CONFIG = ("external_url 'http://localhost'; nginx['listen_port'] = 80; gitlab_rails['gravatar_enabled'] = false; "
             "gitlab_rails['initial_root_password'] = '{pw}'; puma['worker_processes'] = 0; sidekiq['concurrency'] = 5; "
             "prometheus_monitoring['enable'] = false; registry['enable'] = false; gitlab_kas['enable'] = false; "
             "gitlab_rails['usage_ping_enabled'] = false")
CI_YML = """stages: [test, deploy]
test:
  stage: test
  script:
    - echo "$ make test"
    - |
      if [ -f FAIL ]; then
        printf '<testsuite name="unit" tests="2" failures="1"><testcase classname="alerts.test_rules" name="alert_timeout_is_5m"><failure message="expected 300, got 30">expected 300, got 30</failure></testcase><testcase classname="alerts.test_rules" name="ok"/></testsuite>' > report.xml
        echo "alerts/test_rules.py::alert_timeout_is_5m FAILED"
        echo "1 failed, 12 passed in 2.31s"
        exit 1
      fi
    - printf '<testsuite name="unit" tests="1" failures="0"><testcase classname="alerts.test_rules" name="ok"/></testsuite>' > report.xml
  artifacts:
    when: always
    reports:
      junit: report.xml
deploy-production:
  stage: deploy
  script: [echo deploying]
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
      exists: [DEPLOY]
      when: manual
      allow_failure: false
"""


def gl_call(token, path, body=None, method=None, text=False):
    req = urllib.request.Request(GL_BASE + path, method=method or ("POST" if body is not None else "GET"),
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"PRIVATE-TOKEN": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        sys.exit(f"GitLab {e.code} on {path}: {e.read().decode('utf-8', 'replace')[:300]}")
    return out if text else (json.loads(out) if out.strip() else {})


def gl_down(images=False):
    for c in (GL_RUNNER, GL_SRV):
        sh("rm", "-f", "-v", c, check=False)
    sh("network", "rm", GL_NET, check=False)
    for v in GL_VOLS:
        sh("volume", "rm", v, check=False)
    if images:
        for i in (GL_IMG, GL_RUNNER_IMG):
            sh("rmi", i, check=False)


def gl_root_token():
    """root's token, made inside the container (a new installation has no other way in)."""
    tok = "glpat-" + hashlib.sha1(os.urandom(16)).hexdigest()[:20]
    sh("exec", GL_SRV, "gitlab-rails", "runner",
       f"t = User.find_by_username('root').personal_access_tokens.create(scopes: ['api', 'admin_mode', 'sudo'], "
       f"name: 'recording', expires_at: 2.days.from_now); t.set_token('{tok}'); t.save!")
    return tok


def gl_world(root, sc):
    """The user "you" (a Developer of the project), the project with its CI and its branches; -> you's token."""
    g = sc["gitlab"]
    you = gl_call(root, "/api/v4/users", {"username": "you", "name": "You", "email": "you@acme.example",
                                          "password": hashlib.sha1(os.urandom(16)).hexdigest(), "skip_confirmation": True})
    tok = gl_call(root, f"/api/v4/users/{you['id']}/personal_access_tokens",
                  {"name": "recording", "scopes": ["api"], "expires_at": time.strftime("%Y-%m-%d", time.gmtime(time.time() + 2 * 86400))})["token"]
    group, sub, name = g["project"].split("/")
    gid = gl_call(root, "/api/v4/groups", {"name": group, "path": group})["id"]
    sid = gl_call(root, "/api/v4/groups", {"name": sub, "path": sub, "parent_id": gid})["id"]
    pid = gl_call(root, "/api/v4/projects", {"name": name, "path": name, "namespace_id": sid, "default_branch": g["default"],
                                             "initialize_with_readme": False})["id"]
    gl_call(root, f"/api/v4/projects/{pid}/members", {"user_id": you["id"], "access_level": g.get("access", 30)})
    runner = gl_call(root, "/api/v4/user/runners", {"runner_type": "instance_type", "run_untagged": True, "description": "recording"})
    sh("run", "-d", "--name", GL_RUNNER, "--network", GL_NET, GL_RUNNER_IMG)
    sh("exec", GL_RUNNER, "gitlab-runner", "register", "--non-interactive", "--url", f"http://{GL_SRV}", "--clone-url",
       f"http://{GL_SRV}", "--token", runner["token"], "--executor", "shell")
    return pid, tok


def gl_commit(tok, pid, branch, msg, files, start=None):
    acts = [{"action": "create", "file_path": f, "content": c} for f, c in files.items()]
    gl_call(tok, f"/api/v4/projects/{pid}/repository/commits", {"branch": branch, "commit_message": msg, "actions": acts,
                                                                **({"start_branch": start} if start else {})})


def gl_pipelines(tok, pid, ref):
    return gl_call(tok, f"/api/v4/projects/{pid}/pipelines?ref={urllib.parse.quote(ref, safe='')}&per_page=20")


def gl_run(root, tok, pid, sc):
    """The scenario's pipelines: the default branch passes, then stops at its manual job; the other branches fail."""
    g = sc["gitlab"]
    main = g["default"]
    settled = lambda ref, n, st: (lambda: (lambda ps: len(ps) >= n and ps[0]["status"] == st and ps)(gl_pipelines(tok, pid, ref)))
    # the default branch is protected for Maintainers (its first push protects it): root pushes there, "you" to the rest
    gl_commit(root, pid, main, "Add CI", {".gitlab-ci.yml": CI_YML, "README.md": "infra\n"})
    wait("the default branch's first pipeline", settled(main, 1, "success"), timeout=900, every=10)
    for br, chain in g["pipelines"].items():
        if br != main and chain and chain[0].get("status") == "failed":
            gl_commit(tok, pid, br, "Tune the timeout alert", {"FAIL": "1\n"}, start=main)
            wait(f"{br}'s failed pipeline", settled(br, 1, "failed"), timeout=900, every=10)
    # main stays protected, with Developers allowed to push and merge (as teams often set it): "you" may play its job
    gl_call(root, f"/api/v4/projects/{pid}/protected_branches/{main}", method="DELETE", text=True)
    gl_call(root, f"/api/v4/projects/{pid}/protected_branches", {"name": main, "push_access_level": 30, "merge_access_level": 30})
    gl_commit(root, pid, main, "Deploy", {"DEPLOY": "1\n"})
    wait("the default branch's pipeline at its manual job", settled(main, 2, "manual"), timeout=900, every=10)
    time.sleep(20)  # the test report is parsed after the pipeline ends


def gl_user(root, pid, name, level=30):
    """A made-up user of the scenario, a member of the project, with a token: -> (id, token)."""
    u = gl_call(root, "/api/v4/users", {"username": name, "name": name.title(), "email": f"{name}@acme.example",
                                        "password": hashlib.sha1(os.urandom(16)).hexdigest(), "skip_confirmation": True})
    tok = gl_call(root, f"/api/v4/users/{u['id']}/personal_access_tokens",
                  {"name": "recording", "scopes": ["api"], "expires_at": time.strftime("%Y-%m-%d", time.gmtime(time.time() + 2 * 86400))})["token"]
    gl_call(root, f"/api/v4/projects/{pid}/members", {"user_id": u["id"], "access_level": level})
    return u["id"], tok


def gl_mrs(root, tok, pid, sc):
    """The scenario's merge requests (#184): mine from its failed branch, with Maya as the reviewer, who asks in a thread
    and approves; and one of Maya's that I review. -> the iid of mine."""
    g = sc["gitlab"]
    you = gl_call(tok, "/api/v4/user")["id"]
    maya, mtok = gl_user(root, pid, "maya")
    mine = next(m for m in g["mrs"] if m["author"] == "you")
    iid = gl_call(tok, f"/api/v4/projects/{pid}/merge_requests", {"source_branch": mine["branch"], "target_branch": g["default"],
                                                                  "title": mine["title"], "reviewer_ids": [maya]})["iid"]
    for t in mine.get("threads", []):
        gl_call(mtok, f"/api/v4/projects/{pid}/merge_requests/{iid}/discussions", {"body": t["text"]})
    gl_call(mtok, f"/api/v4/projects/{pid}/merge_requests/{iid}/approve", {})
    gl_commit(mtok, pid, "OPS-90-gateway-dashboards", "Dashboards for the payment gateway", {"dashboards.json": "{}\n"}, start=g["default"])
    gl_call(mtok, f"/api/v4/projects/{pid}/merge_requests", {"source_branch": "OPS-90-gateway-dashboards", "target_branch": g["default"],
                                                            "title": "OPS-90 Dashboards for the payment gateway", "reviewer_ids": [you]})
    time.sleep(15)  # the merge status is worked out after the merge request is made
    return iid


def gl_issues(tok, pid, sc):
    """The scenario's issues (#214: a list's): with their labels, and a person's note on each that has notes. -> the
    iid of the first incident."""
    first = None
    for i in sc["gitlab"].get("issues", []):
        n = gl_call(tok, f"/api/v4/projects/{pid}/issues", {"title": i["title"], "labels": ",".join(i.get("labels", []))})
        for k in range(min(i.get("notes", 0), 2)):
            gl_call(tok, f"/api/v4/projects/{pid}/issues/{n['iid']}/notes", {"body": f"Update {k + 1} on: {i['title']}"})
        if first is None and "incident" in i.get("labels", []):
            first = n["iid"]
    return first


def gl_scrub(x):
    """The server's own address only (as localhost); the installation's administrator as admin@acme.example; a
    commit's or a note's own time is kept."""
    return re.sub(r"gitlab_admin_\w+@example\.com", "admin@acme.example", re.sub(r"https?://[^/\"\s]+", "http://localhost", x))


def record_gitlab(tok, pid, sc, check, iid=None, issue=None):
    g = sc["gitlab"]
    enc = urllib.parse.quote(g["project"], safe="")
    ps = gl_call(tok, f"/api/v4/projects/{pid}/pipelines?per_page=50")
    manual = next(p["id"] for p in ps if p["status"] == "manual")
    failed = next(p["id"] for p in ps if p["status"] == "failed")
    fjob = next(j["id"] for j in gl_call(tok, f"/api/v4/projects/{pid}/pipelines/{failed}/jobs?scope[]=failed"))
    mjob = next(j["id"] for j in gl_call(tok, f"/api/v4/projects/{pid}/pipelines/{manual}/jobs?scope[]=manual"))
    version = gl_call(tok, "/api/v4/version").get("version", "")
    os.makedirs(GL_OUT, exist_ok=True)
    diff, names = [], set()
    asked = demo.gl_requests(sc) + (demo.gl_mr_requests(sc) if iid else []) + (demo.gl_list_requests(sc) if issue else [])
    for use, req in sorted(asked, key=lambda x: x[0] == "approve"):
        real = req.replace("{pid}", str(pid)).replace("{iid}", str(issue if use == "lists" else iid)).replace("{pipeline}", str(failed if use == "fix" else manual)).replace("{job}", str(mjob if use == "approve" else fjob))
        assert enc in real or "{pid}" in req or not req.startswith("/api/v4/projects")
        out = gl_call(tok, real, body={} if use == "approve" else None, text=True)
        text = gl_scrub(out)
        answer = text if req.endswith("/trace") else json.loads(text)
        rec = {"system": "gitlab", "version": version, "use": use, "request": req, "answer": answer}
        if "{pid}" in req:
            rec["note"] = "{pid}: the project's id; {iid}: my merge request's number"
        if use in ("fix", "approve") or "{pipeline}" in req:
            rec["note"] = "{pipeline}: the failed pipeline (Fix it) or the one at its manual job; {job}: its job"
        name = ("approve" if use == "approve" else "r-" + hashlib.sha1(req.encode()).hexdigest()[:10]) + ".json"
        names.add(name)
        path = os.path.join(GL_OUT, name)
        if check:
            with open(path, encoding="utf-8") as f:
                if demo.answer_shape(json.load(f)["answer"]) != demo.answer_shape(answer):
                    diff.append(req)
        else:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(rec, f, indent=1, ensure_ascii=False)
                f.write("\n")
    if not check:
        for old in set(os.listdir(GL_OUT)) - names:
            os.remove(os.path.join(GL_OUT, old))
        print(f"recorded {len(names)} answers into", os.path.relpath(GL_OUT, ROOT))
    if diff:
        sys.exit("the real answers changed shape for: " + ", ".join(diff))


def gitlab(keep, check):
    with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
        sc = json.load(f)
    gl_down()
    sh("network", "create", GL_NET)
    pw = hashlib.sha1(os.urandom(16)).hexdigest()
    try:
        sh("run", "-d", "--name", GL_SRV, "--network", GL_NET, "--shm-size", "256m", "-p", f"127.0.0.1:{GL_PORT}:80",
           "-v", f"{GL_VOLS[0]}:/etc/gitlab", "-v", f"{GL_VOLS[1]}:/var/opt/gitlab",
           "-e", "GITLAB_OMNIBUS_CONFIG=" + GL_CONFIG.format(pw=pw), GL_IMG)

        def up():
            try:
                urllib.request.urlopen(GL_BASE + "/api/v4/version", timeout=10)
            except urllib.error.HTTPError as e:
                return e.code == 401  # the API answers: it wants a token
            except (OSError, ValueError):
                return False
            return True
        wait("GitLab to start", up, timeout=1500, every=15)
        root = gl_root_token()
        pid, tok = gl_world(root, sc)
        gl_run(root, tok, pid, sc)
        iid = gl_mrs(root, tok, pid, sc) if sc["gitlab"].get("mrs") else None
        issue = gl_issues(tok, pid, sc) if sc["gitlab"].get("issues") else None
        time.sleep(5)
        record_gitlab(tok, pid, sc, check, iid, issue)
    finally:
        if not keep:
            gl_down(images=True)


# ---------------------------------------------------------------- Jenkins

JK_IMG, JK_BASE_IMG, JK_SRV = "localhost/mcrec-jenkins:latest", "docker.io/jenkins/jenkins:lts-jdk21", "mcrec-jk"
JK_PORT = 18080
JK_BASE = f"http://127.0.0.1:{JK_PORT}"
JK_OUT = os.path.join(ROOT, "tests", "recorded", "jenkins")
JK_PLUGINS = "workflow-aggregator workflow-multibranch git junit pipeline-stage-view cloudbees-folder pipeline-input-step"
JK_INIT = """import jenkins.model.*; import hudson.security.*; import jenkins.security.*
def j = Jenkins.get()
def realm = new HudsonPrivateSecurityRealm(false)
realm.createAccount("admin", "PW1"); realm.createAccount("you", "PW2")
j.setSecurityRealm(realm)
def auth = new FullControlOnceLoggedInAuthorizationStrategy(); auth.setAllowAnonymousRead(false)
j.setAuthorizationStrategy(auth)
j.setNumExecutors(4)
j.save()
for (n in ["admin", "you"]) {
  def u = hudson.model.User.get(n)
  def t = u.getProperty(ApiTokenProperty.class).tokenStore.generateNewToken("recording")
  u.save()
  new File("/var/jenkins_home/" + n + ".token").text = t.plainValue
}
"""
JENKINSFILE = """pipeline {
  agent any
  stages {
    stage('Build') { steps { sh 'echo building' } }
    stage('Test') {
      steps {
        script {
          if (fileExists('FAIL')) {
            writeFile file: 'report.xml', text: '<testsuite name="ledger" tests="2" failures="1"><testcase classname="ledger.PartitionTest" name="settlementsSplitByMonth"><failure message="expected 12 partitions, got 11">expected 12 partitions, got 11</failure></testcase><testcase classname="ledger.PartitionTest" name="ok"/></testsuite>'
            sh 'echo "+ ./gradlew test"; echo "PartitionTest > settlementsSplitByMonth FAILED"; echo "1 test completed, 1 failed"'
          } else {
            writeFile file: 'report.xml', text: '<testsuite name="ledger" tests="1" failures="0"><testcase classname="ledger.PartitionTest" name="ok"/></testsuite>'
          }
        }
        junit 'report.xml'
      }
    }
    stage('Deploy') {
      when { expression { fileExists('DEPLOY') } }
      steps { input message: 'Deploy the ledger to production?', id: 'Deploy' }
    }
  }
}
"""
MULTIBRANCH = """<?xml version='1.1' encoding='UTF-8'?>
<org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
  <sources class="jenkins.branch.MultiBranchProject$BranchSourceList">
    <data><jenkins.branch.BranchSource>
      <source class="jenkins.plugins.git.GitSCMSource"><id>rec</id><remote>file:///repo</remote>
        <traits><jenkins.plugins.git.traits.BranchDiscoveryTrait/></traits></source>
      <strategy class="jenkins.branch.DefaultBranchPropertyStrategy"><properties class="empty-list"/></strategy>
    </jenkins.branch.BranchSource></data>
  </sources>
  <factory class="org.jenkinsci.plugins.workflow.multibranch.WorkflowBranchProjectFactory"><scriptPath>Jenkinsfile</scriptPath></factory>
</org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
"""
FOLDER = """<?xml version='1.1' encoding='UTF-8'?><com.cloudbees.hudson.plugins.folder.Folder plugin="cloudbees-folder"/>"""


def jk_call(user, token, path, body=None, method=None, ctype="application/xml", text=False):
    req = urllib.request.Request(JK_BASE + path, method=method or ("POST" if body is not None else "GET"),
                                 data=body.encode() if isinstance(body, str) else body,
                                 headers={"Authorization": "Basic " + __import__("base64").b64encode(f"{user}:{token}".encode()).decode(),
                                          "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:  # an error, not an exit: a wait() goes on through one while Jenkins starts
        raise RuntimeError(f"Jenkins {e.code} on {path}: {e.read().decode('utf-8', 'replace')[:300]}") from None
    return out if text else (json.loads(out) if out.strip() else {})


def jk_down(images=False):
    sh("rm", "-f", "-v", JK_SRV, check=False)
    if images:
        for i in (JK_IMG, JK_BASE_IMG):
            sh("rmi", i, check=False)


def jk_image():
    """Jenkins LTS with the plugins, security set up by an init script (the passwords and tokens are made inside)."""
    d = tempfile.mkdtemp()
    pw = lambda: hashlib.sha1(os.urandom(16)).hexdigest()
    os.makedirs(os.path.join(d, "init"))
    with open(os.path.join(d, "init", "security.groovy"), "w") as f:
        f.write(JK_INIT.replace("PW1", pw()).replace("PW2", pw()))
    with open(os.path.join(d, "Containerfile"), "w") as f:
        f.write(f"FROM {JK_BASE_IMG}\nRUN jenkins-plugin-cli --plugins {JK_PLUGINS}\n"
                "COPY init/security.groovy /usr/share/jenkins/ref/init.groovy.d/security.groovy\n"
                'ENV JAVA_OPTS="-Djenkins.install.runSetupWizard=false -Dhudson.plugins.git.GitSCM.ALLOW_LOCAL_CHECKOUT=true"\n')
    sh("build", "-q", "-t", JK_IMG, d)


def jk_repo(sc):
    """The scenario's branches in a git repository inside the container: the default branch first (it passes), each
    other branch from it with FAIL where its build fails."""
    j = next(iter(sc["jenkins"]["jobs"].values()))
    script = ["set -e", "rm -rf /repo && mkdir /repo && cd /repo && git init -q -b main",
              "git config user.email you@acme.example && git config user.name You",  # the repository's own: any user commits
              f"cat > Jenkinsfile <<'EOF'\n{JENKINSFILE}EOF", "git add . && git commit -qm 'Add the pipeline'"]
    for br, chain in j["branches"].items():
        if br == "main":
            continue
        fail = any(b.get("result") in ("FAILURE", "UNSTABLE") for b in chain)
        script += [f"git checkout -qb {br} main", ("echo 1 > FAIL && git add FAIL && " if fail else "") + f"git commit -q --allow-empty -m '{br}'",
                   "git checkout -q main"]
    sh("exec", "-u", "root", JK_SRV, "sh", "-c", "\n".join(script) + "\nchown -R jenkins /repo")


def jk_builds(tok, job, br):
    from mycenter.sources.ci import jenkins as jk
    return jk_call("you", tok, jk.path_builds(jk.job_path(job) + jk.branch_seg(br), 10)).get("builds") or []


def jk_run(admin, tok, sc):
    from mycenter.sources.ci import jenkins as jk
    job = next(iter(sc["jenkins"]["jobs"]))
    folder, name = job.rsplit("/", 1)
    jk_call("admin", admin, f"/createItem?name={folder}", FOLDER, text=True)
    jk_call("admin", admin, f"{jk.job_path(folder)}/createItem?name={name}", MULTIBRANCH, text=True)
    jk_call("admin", admin, f"{jk.job_path(job)}/build?delay=0", "", text=True)  # the branch indexing builds every branch once
    branches = list(sc["jenkins"]["jobs"][job]["branches"])
    wait("every branch built once", lambda: all((b := jk_builds(tok, job, br)) and not b[0]["building"] for br in branches), timeout=900, every=10)
    for br in branches:  # again as "you"; the default branch with DEPLOY, so it waits at its input
        if br == "main":
            sh("exec", JK_SRV, "sh", "-c", "cd /repo && echo 1 > DEPLOY && git add DEPLOY && git commit -qm Deploy")
        jk_call("you", tok, f"{jk.job_path(job)}{jk.branch_seg(br)}/build?delay=0", "", text=True)
    wait("the builds of you", lambda: all(len(jk_builds(tok, job, br)) >= 2 for br in branches), timeout=600, every=5)
    wait("the default branch at its input", lambda: jk_call("you", tok, jk.path_inputs(
        jk.url_path({"url": JK_BASE}, jk_builds(tok, job, "main")[0]["url"]))), timeout=600, every=5)
    wait("the other builds done", lambda: all(not jk_builds(tok, job, br)[0]["building"] for br in branches if br != "main"), timeout=600, every=5)


def jk_scrub(x):
    return re.sub(r"https?://[^/\"\s]+", "http://localhost:8080", x)


def record_jenkins(tok, sc, check):
    from mycenter.sources.ci import jenkins as jk
    job = next(iter(sc["jenkins"]["jobs"]))
    path = lambda b: jk.url_path({"url": JK_BASE}, b["url"])
    building = path(jk_builds(tok, job, "main")[0])
    failed = next(path(b) for br in sc["jenkins"]["jobs"][job]["branches"] if br != "main" for b in jk_builds(tok, job, br)[:1])
    version = ""
    os.makedirs(JK_OUT, exist_ok=True)
    diff, names = [], set()
    for use, req in sorted(demo.jk_requests(sc), key=lambda x: x[0] == "approve"):
        real = req.replace("{build}", building).replace("{failed}", failed).replace("%7Binput%7D", "Deploy").replace("{input}", "Deploy")
        if use == "approve":
            out = jk_call("you", tok, real, "", text=True)
        else:
            out, h = jk_call_h(tok, real)
            version = version or h.get("X-Jenkins", "")
        text = jk_scrub(out)
        answer = text if "logText/" in req or use == "approve" else json.loads(text)
        rec = {"system": "jenkins", "version": version, "use": use, "request": req, "answer": answer}
        if "{" in req:
            rec["note"] = "{build}: the default branch's build at its input; {failed}: the failed branch's build"
        name = ("approve" if use == "approve" else "r-" + hashlib.sha1(req.encode()).hexdigest()[:10]) + ".json"
        names.add(name)
        p = os.path.join(JK_OUT, name)
        if check:
            with open(p, encoding="utf-8") as f:
                if demo.answer_shape(json.load(f)["answer"]) != demo.answer_shape(answer):
                    diff.append(req)
        else:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(rec, f, indent=1, ensure_ascii=False)
                f.write("\n")
    if not check:
        for old in set(os.listdir(JK_OUT)) - names:
            os.remove(os.path.join(JK_OUT, old))
        print(f"recorded {len(names)} answers into", os.path.relpath(JK_OUT, ROOT))
    if diff:
        sys.exit("the real answers changed shape for: " + ", ".join(diff))


def jk_call_h(tok, path):
    req = urllib.request.Request(JK_BASE + path, headers={"Authorization": "Basic " + __import__("base64").b64encode(f"you:{tok}".encode()).decode()})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read().decode("utf-8", "replace"), dict(r.headers)
    except urllib.error.HTTPError as e:
        sys.exit(f"Jenkins {e.code} on {path}: {e.read().decode('utf-8', 'replace')[:300]}")


def jenkins(keep, check):
    with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
        sc = json.load(f)
    jk_down()
    try:
        jk_image()
        sh("run", "-d", "--name", JK_SRV, "-p", f"127.0.0.1:{JK_PORT}:8080", JK_IMG)

        def up():
            r = subprocess.run(["docker", "exec", JK_SRV, "cat", "/var/jenkins_home/you.token"], capture_output=True, text=True)
            return r.stdout.strip() if r.returncode == 0 else None
        tok = wait("Jenkins to start", up, timeout=900, every=10)
        admin = subprocess.run(["docker", "exec", JK_SRV, "cat", "/var/jenkins_home/admin.token"], capture_output=True, text=True).stdout.strip()
        wait("Jenkins to answer", lambda: jk_call("you", tok, "/me/api/json?tree=id").get("id") == "you", timeout=300, every=5)
        jk_repo(sc)
        jk_run(admin, tok, sc)
        record_jenkins(tok, sc, check)
    finally:
        if not keep:
            jk_down(images=True)


# ---------------------------------------------------------------- GitHub: pull requests, issues, projects

GHO_OUT = os.path.join(ROOT, "tests", "recorded", "github-objects")
GHO_PROJECT = "mycenter-ci-sandbox board"
GHO_PR_TITLE, GHO_ISSUE_TITLE = "Release 3.2: retries in the SDK", "SDK: document the retry policy"


def gho_world(sc):
    """The sandbox's pull request, issue and project, made once and found again on the next recording."""
    br = "release-3.2"
    pr = json.loads(gh("pr", "list", "-R", SANDBOX, "--head", br, "--state", "open", "--json", "number,url"))
    if not pr:
        url = gh("pr", "create", "-R", SANDBOX, "--head", br, "--base", "main", "--title", GHO_PR_TITLE,
                 "--body", "Retries in the SDK, for the 3.2 release.").strip()
        n = int(url.rsplit("/", 1)[-1])
        gh("pr", "comment", str(n), "-R", SANDBOX, "--body", "The integration tests fail on 3.12: looking at it.")
        sha = gh("api", f"repos/{SANDBOX}/pulls/{n}", "--jq", ".head.sha").strip()
        files = json.loads(gh("api", f"repos/{SANDBOX}/pulls/{n}/files"))
        path = next((f["filename"] for f in files if f.get("patch")), "round.txt")  # a line comment needs a file with a diff
        gh("api", "-X", "POST", f"repos/{SANDBOX}/pulls/{n}/reviews", "-f", "event=COMMENT", "-f", f"commit_id={sha}",
           "-f", "body=One question on the retries.", "-f", f"comments[][path]={path}", "-F", "comments[][line]=1", "-f", "comments[][side]=RIGHT",
           "-f", "comments[][body]=Should this retry on a 429 too?")
    else:
        n = pr[0]["number"]
    issues = json.loads(gh("issue", "list", "-R", SANDBOX, "--state", "open", "--search", GHO_ISSUE_TITLE, "--json", "number,url"))
    if not issues:
        iurl = gh("issue", "create", "-R", SANDBOX, "--title", GHO_ISSUE_TITLE, "--body", "What does the SDK retry, and how often?").strip()
        gh("issue", "comment", iurl, "--body", f"@{NOREPLY_LOGIN} could you write it down before the release?")
    else:
        iurl = issues[0]["url"]
    projects = json.loads(gh("project", "list", "--owner", NOREPLY_LOGIN, "--format", "json")).get("projects") or []
    proj = next((p for p in projects if p["title"] == GHO_PROJECT), None)
    if not proj:
        proj = json.loads(gh("project", "create", "--owner", NOREPLY_LOGIN, "--title", GHO_PROJECT, "--format", "json"))
        for u in (f"https://github.com/{SANDBOX}/pull/{n}", iurl):
            gh("project", "item-add", str(proj["number"]), "--owner", NOREPLY_LOGIN, "--url", u)
    return n, proj["number"]


def gho_board(text):
    """A call's text as the board sends it in the scenario (the sandbox as acme/payments-sdk, its owner as "you")."""
    return gh_scrub(text).replace("{repo}", "acme/payments-sdk")


def gho_real(text):
    """The other way: the scenario's names as the sandbox's, for the real call."""
    return text.replace("acme/payments-sdk", SANDBOX).replace("github.com/acme/", f"github.com/{NOREPLY_LOGIN}/") \
        .replace("o=acme", f"o={NOREPLY_LOGIN}").replace("o=you", f"o={NOREPLY_LOGIN}") \
        .replace("r=payments-sdk", "r=" + SANDBOX.split("/")[1])


def gho_keep(x, project_no):
    """Only the sandbox of what GitHub says about the owner's account: a repository node of another repository and a
    project node of another project are left out (a comment or a pull request of the sandbox stays)."""
    def other(v):
        if not isinstance(v, dict):
            return False
        if "nameWithOwner" in v and "number" not in v and v["nameWithOwner"] != SANDBOX:
            return True
        u = v.get("url") or ""
        return "/projects/" in u and not u.rstrip("/").endswith(f"/projects/{project_no}")
    if isinstance(x, list):
        return [gho_keep(v, project_no) for v in x if not other(v)]
    if isinstance(x, dict):
        return {k: gho_keep(v, project_no) for k, v in x.items()}
    return x


def record_github_objects(sc, check):
    from unittest import mock
    from mycenter.rules import turn
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    from mycenter.sessions import links
    from mycenter.sources import choices, ghprojects, issues, objects, prs
    n, project_no = gho_world(sc)
    time.sleep(10)  # the search index catches up with what was just made
    calls = {}

    def run(self, args, timeout=60, conf=None):
        real = [gho_real(a) for a in args]
        for i, a in enumerate(real):  # the searches over all of the owner's work: the sandbox's only
            if a.startswith("q=") and "repo:" not in a:
                real[i] = a + f" repo:{SANDBOX}"
        r = subprocess.run(["gh", *real], capture_output=True, text=True, timeout=timeout)
        if r.returncode:
            raise RuntimeError("gh: " + (r.stderr.strip() or "failed")[:200])
        out = r.stdout
        try:
            out = json.dumps(gho_keep(json.loads(out), project_no))
        except ValueError:
            pass
        board_args = [gho_board(a) for a in args]
        answer = gho_board(out)
        calls[json.dumps(board_args)] = {"system": "github", "args": board_args, "answer": answer}
        return out
    me = NOREPLY_LOGIN
    tr = turn.Rules.of({})
    tr.ask = None
    with mock.patch.object(kgithub.GitHub, "run", run), mock.patch.object(kgithub.GitHub, "cli", lambda self, conf=None: "gh"):
        connections.github._me.clear()
        connections.github.login()
        for q, role in (("is:pr is:open author:@me archived:false", "author"), ("is:pr is:open review-requested:@me archived:false", "reviewer"),
                        ("is:pr is:open reviewed-by:@me -author:@me archived:false", "reviewer")):
            prs._gh_collect(q, role, me, tr)
        objects.pulls.one(f"https://github.com/acme/payments-sdk/pull/{n}")
        links._prs({"host": "gh", "owner": "acme", "repo": "payments-sdk"}, "release-3.2")
        objects.github.query(issues.DEFAULT_QUERY, 100, conversation=True)
        objects.github.query("repo:acme/payments-sdk is:open sort:updated-desc", 30, conversation=True)
        ghprojects.items(f"you/{project_no}")
        ghprojects.views("you", project_no)
        choices._github([], [])
    os.makedirs(GHO_OUT, exist_ok=True)
    diff, names = [], set()
    for key, rec in calls.items():
        try:
            rec["answer"] = json.loads(rec["answer"])
        except ValueError:
            pass
        name = "c-" + hashlib.sha1(key.encode()).hexdigest()[:10] + ".json"
        names.add(name)
        p = os.path.join(GHO_OUT, name)
        if check:
            with open(p, encoding="utf-8") as f:
                if demo.answer_shape(json.load(f)["answer"]) != demo.answer_shape(rec["answer"]):
                    diff.append(" ".join(rec["args"])[:120])
        else:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(rec, f, indent=1, ensure_ascii=False)
                f.write("\n")
    if not check:
        for old in set(os.listdir(GHO_OUT)) - names:
            os.remove(os.path.join(GHO_OUT, old))
        print(f"recorded {len(names)} answers into", os.path.relpath(GHO_OUT, ROOT))
    if diff:
        sys.exit("the real answers changed shape for: " + "; ".join(diff))


# ---------------------------------------------------------------- Bitbucket Data Center

# the 8.19 LTS, the line the board and its demo are made for; not "latest": Bitbucket 10+ ships with Basic
# authentication off, which the board's Bitbucket source uses (a separate issue)
BB_IMG, BB_SRV, BB_PORT = "docker.io/atlassian/bitbucket:8.19.28-ubi9-jdk17", "mcrec-bb", 17990
BB_BASE = f"http://127.0.0.1:{BB_PORT}"
BB_OUT = os.path.join(ROOT, "tests", "recorded", "bitbucket")
TIMEBOMB = "https://developer.atlassian.com/platform/marketplace/timebomb-licenses-for-testing-server-apps/"


def bb_license():
    """Atlassian's published 10-user Bitbucket Data Center license that expires in 3 hours (for testing)."""
    if os.environ.get("BITBUCKET_LICENSE"):
        return os.environ["BITBUCKET_LICENSE"]
    page = urllib.request.urlopen(TIMEBOMB, timeout=60).read().decode("utf-8", "replace")
    m = re.search(r"10 user Bitbucket Data Center license[^`]*``` ?bash\\n(.*?)\\n```", page)
    if not m:
        sys.exit("the Bitbucket license is not on Atlassian's timebomb page: set $BITBUCKET_LICENSE")
    return m[1].replace("\\n", "\n")


def bb_call(user, pw, path, body=None, method=None, text=False):
    req = urllib.request.Request(BB_BASE + path, method=method or ("POST" if body is not None else "GET"),
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Basic " + __import__("base64").b64encode(f"{user}:{pw}".encode()).decode(),
                                          "Content-Type": "application/json", "Accept": "application/json", "X-Atlassian-Token": "no-check"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Bitbucket {e.code} on {path}: {e.read().decode('utf-8', 'replace')[:300]}") from None
    return out if text else (json.loads(out) if out.strip() else {})


def bb_down(images=False):
    sh("rm", "-f", "-v", BB_SRV, check=False)
    if images:
        sh("rmi", BB_IMG, check=False)


def bb_world(sc, admin_pw):
    """The scenario's Bitbucket: its people, projects, repositories and branches, and its pull requests. -> {login: password}."""
    prs = sc["bitbucket"]["prs"]
    people = sorted({p["author"] for p in prs} | {r["who"] for p in prs for r in p.get("reviewers", [])}
                    | {t["who"] for p in prs for t in p.get("threads", [])})
    pw = {u: hashlib.sha1(os.urandom(16)).hexdigest() for u in people}
    names = sc.get("people", {})
    for u in people:
        bb_call("admin", admin_pw, "/rest/api/1.0/admin/users?" + urllib.parse.urlencode(
            {"name": u, "password": pw[u], "displayName": names.get(u, u), "emailAddress": f"{u}@acme.example"}), {}, text=True)
    for key, repo in sorted({(p["project"], p["repo"]) for p in prs}):
        bb_call("admin", admin_pw, "/rest/api/1.0/projects", {"key": key, "name": key.title()})
        bb_call("admin", admin_pw, f"/rest/api/1.0/projects/{key}/repos", {"name": repo, "scmId": "git", "defaultBranch": "main"})
        for u in people:
            bb_call("admin", admin_pw, f"/rest/api/1.0/projects/{key}/permissions/users?name={u}&permission=PROJECT_WRITE", method="PUT", text=True)
        mine = [p for p in prs if p["project"] == key and p["repo"] == repo]
        if any(p.get("vetoes") and "approval" in json.dumps(p["vetoes"]).lower() for p in mine):  # the merge check
            try:
                bb_call("admin", admin_pw, f"/rest/api/1.0/projects/{key}/repos/{repo}/settings/hooks/"
                        "com.atlassian.bitbucket.server.bitbucket-bundled-hooks:requiredApprovers-merge-hook/enabled",
                        {"requiredCount": 2, "enable": True}, method="PUT")
            except RuntimeError as e:
                print("the merge check of approvals was not set:", e)
        work = tempfile.mkdtemp()
        url = BB_BASE.replace("://", f"://admin:{admin_pw}@") + f"/scm/{key.lower()}/{repo}.git"
        env = {**os.environ, "GIT_AUTHOR_NAME": "You", "GIT_AUTHOR_EMAIL": "you@acme.example", "GIT_COMMITTER_NAME": "You",
               "GIT_COMMITTER_EMAIL": "you@acme.example", "GIT_TERMINAL_PROMPT": "0"}
        g = lambda *a: subprocess.run(["git", "-C", work, *a], check=True, capture_output=True, env=env, timeout=120)
        g("init", "-q", "-b", "main")
        open(os.path.join(work, "README.md"), "w").write(repo + "\n")
        g("add", "-A")
        g("commit", "-q", "-m", "Start")
        for p in mine:
            g("checkout", "-q", "-b", p["branch"], "main")
            open(os.path.join(work, p["branch"] + ".txt"), "w").write(p["title"] + "\n")
            g("add", "-A")
            g("commit", "-q", "-m", p["title"])
            g("checkout", "-q", "main")
        g("push", "-q", url, "--all")
        for p in mine:
            ref = lambda b: {"id": "refs/heads/" + b, "repository": {"slug": repo, "project": {"key": key}}}
            n = bb_call(p["author"], pw[p["author"]], f"/rest/api/1.0/projects/{key}/repos/{repo}/pull-requests",
                        {"title": p["title"], "fromRef": ref(p["branch"]), "toRef": ref("main"),
                         "reviewers": [{"user": {"name": r["who"]}} for r in p.get("reviewers", [])]})
            base = f"/rest/api/1.0/projects/{key}/repos/{repo}/pull-requests/{n['id']}"
            for t in p.get("threads", []):
                bb_call(t["who"], pw[t["who"]], base + "/comments", {"text": t["text"]})
            for r in p.get("reviewers", []):
                if r["status"] in ("APPROVED", "NEEDS_WORK"):
                    bb_call(r["who"], pw[r["who"]], f"{base}/participants/{r['who']}", {"status": r["status"]}, method="PUT")
            sha = n["fromRef"]["latestCommit"]
            state = {"success": "SUCCESSFUL", "failed": "FAILED", "inProgress": "INPROGRESS"}.get(p.get("checks"), "SUCCESSFUL")
            bb_call("admin", admin_pw, f"/rest/build-status/1.0/commits/{sha}",
                    {"state": state, "key": "build", "name": "Acme / Payments / Build", "url": "http://localhost:8111/build/1"}, text=True)
    return pw


def bb_board(text):
    """The server as localhost, its web and its ssh addresses."""
    text = re.sub(r"https?://(?:127\.0\.0\.1|localhost):\d+", "http://localhost:7990", text)
    return re.sub(r"git@(?:127\.0\.0\.1|localhost)", "git@localhost", text)


def record_bitbucket(sc, pw, check):
    from unittest import mock
    from mycenter.rules import turn
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    from mycenter.sessions import links
    from mycenter.sources import objects, prs
    conf = {"url": BB_BASE, "user": "you", "password": pw["you"]}
    calls = {}
    real_rest = kbase.rest

    def rest(c, path, timeout=30):
        out = real_rest(c, path, timeout)
        calls[path] = {"system": "bitbucket", "request": path, "answer": json.loads(bb_board(json.dumps(out)))}
        return out
    tr = turn.Rules.of({})
    tr.ask = None
    p0 = next(p for p in sc["bitbucket"]["prs"] if p["author"] == "you")
    with mock.patch.object(kbase, "rest", rest), mock.patch.object(kbitbucket.Bitbucket, "conf", lambda self: conf), \
            mock.patch.object(prs, "rules", lambda: {}):
        connections.bitbucket.check(conf)
        prs._bb_detail.clear()
        prs._merge_cache.clear()
        mine = prs._bb_collect("AUTHOR", "you", tr)
        prs._bb_collect("REVIEWER", "you", tr)
        links._prs({"host": "bb", "project": p0["project"], "repo": p0["repo"]}, p0["branch"])
        one = next(p for p in mine if p["branch"] == p0["branch"])
        objects.pulls.one(one["url"])
    version = calls.get("/rest/api/1.0/application-properties", {}).get("answer", {}).get("version", "")
    os.makedirs(BB_OUT, exist_ok=True)
    diff, names = [], set()
    for path, rec in calls.items():
        rec["version"] = version
        name = "b-" + hashlib.sha1(path.encode()).hexdigest()[:10] + ".json"
        names.add(name)
        f = os.path.join(BB_OUT, name)
        if check:
            with open(f, encoding="utf-8") as fh:
                if demo.answer_shape(json.load(fh)["answer"]) != demo.answer_shape(rec["answer"]):
                    diff.append(path)
        else:
            with open(f, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, indent=1, ensure_ascii=False)
                fh.write("\n")
    if not check:
        for old in set(os.listdir(BB_OUT)) - names:
            os.remove(os.path.join(BB_OUT, old))
        print(f"recorded {len(names)} answers into", os.path.relpath(BB_OUT, ROOT))
    if diff:
        sys.exit("the real answers changed shape for: " + ", ".join(diff))


def bitbucket(keep, check):
    with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
        sc = json.load(f)
    lic = bb_license()
    admin_pw = os.environ.get("BITBUCKET_ADMIN_PASSWORD") or hashlib.sha1(os.urandom(16)).hexdigest()
    bb_down()
    try:
        sh("run", "-d", "--name", BB_SRV, "-p", f"127.0.0.1:{BB_PORT}:7990", "-e", "SEARCH_ENABLED=false",
           "-e", "JVM_MAXIMUM_MEMORY=1536m", "-e", "SETUP_DISPLAYNAME=Acme", "-e", f"SETUP_BASEURL=http://localhost:{BB_PORT}",
           "-e", "SETUP_LICENSE=" + lic, "-e", "SETUP_SYSADMIN_USERNAME=admin", "-e", "SETUP_SYSADMIN_PASSWORD=" + admin_pw,
           "-e", "SETUP_SYSADMIN_DISPLAYNAME=Admin", "-e", "SETUP_SYSADMIN_EMAILADDRESS=admin@acme.example", BB_IMG)
        def ready():
            try:
                return bb_call("admin", admin_pw, "/rest/api/1.0/users/admin").get("name") == "admin"
            except Exception as e:  # noqa: BLE001  said, so a wait that never ends says why
                print("not yet:", str(e)[:200], flush=True)
                raise
        wait("Bitbucket to start and set itself up", ready, timeout=2400, every=15)
        pw = bb_world(sc, admin_pw)
        record_bitbucket(sc, pw, check)
    finally:
        if not keep:
            bb_down(images=True)


# ---------------------------------------------------------------- Jira Data Center

JR_IMG, JR_SRV, JR_PORT = "docker.io/atlassian/jira-software:9.12.18", "mcrec-jira", 18085  # the 9.12 LTS, as the demo
JR_BASE = f"http://127.0.0.1:{JR_PORT}"
JR_OUT = os.path.join(ROOT, "tests", "recorded", "jira")


def jr_license():
    """Atlassian's published 10-user Jira Software Data Center license that expires in 3 hours (for testing)."""
    if os.environ.get("JIRA_LICENSE"):
        return os.environ["JIRA_LICENSE"]
    page = urllib.request.urlopen(TIMEBOMB, timeout=60).read().decode("utf-8", "replace")
    m = re.search(r"10 user Jira Software Data Center license[^`]*``` ?bash\\n(.*?)\\n```", page)
    if not m:
        sys.exit("the Jira license is not on Atlassian's timebomb page: set $JIRA_LICENSE")
    return m[1].replace("\\n", "\n")


class Wizard:
    """Jira's setup wizard through its forms, with one cookie session (each form carries the XSRF token it shows)."""

    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def get(self, path):
        with self.op.open(JR_BASE + path, timeout=120) as r:
            return r.read().decode("utf-8", "replace"), r.geturl()

    def token(self):
        return next((c.value for c in self.jar if c.name == "atlassian.xsrf.token"), "")

    def post(self, path, fields, timeout=900):
        self.get(path.replace(".jspa", "!default.jspa"))  # the form first: its token
        data = urllib.parse.urlencode({**fields, "atl_token": self.token()}).encode()
        req = urllib.request.Request(JR_BASE + path, data=data, headers={"X-Atlassian-Token": "no-check"})
        with self.op.open(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace"), r.geturl()


def jr_setup(admin_pw):
    w = Wizard()
    steps = [("/secure/SetupMode.jspa", {"setupOption": "classic"}),
             ("/secure/SetupDatabase.jspa", {"databaseOption": "internal"}),
             ("/secure/SetupApplicationProperties.jspa", {"title": "Acme", "mode": "private", "baseURL": f"http://localhost:{JR_PORT}",
                                                          "nextStep": "true"}),
             ("/secure/SetupLicense.jspa", {"setupLicenseKey": jr_license()}),
             ("/secure/SetupAdminAccount.jspa", {"fullname": "Admin", "email": "admin@acme.example", "username": "admin",
                                                 "password": admin_pw, "confirm": admin_pw}),
             ("/secure/SetupMailNotifications.jspa", {"noemail": "true"})]
    for path, fields in steps:
        _, url = w.post(path, fields)
        print("setup:", path.rsplit("/", 1)[-1], "->", urllib.parse.urlsplit(url).path, flush=True)


def jr_call(user, pw, path, body=None, method=None, text=False):
    req = urllib.request.Request(JR_BASE + path, method=method or ("POST" if body is not None else "GET"),
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Basic " + __import__("base64").b64encode(f"{user}:{pw}".encode()).decode(),
                                          "Content-Type": "application/json", "Accept": "application/json", "X-Atlassian-Token": "no-check"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            out = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Jira {e.code} on {path}: {e.read().decode('utf-8', 'replace')[:300]}") from None
    return out if text else (json.loads(out) if out.strip() else {})


def jr_down(images=False):
    sh("rm", "-f", "-v", JR_SRV, check=False)
    if images:
        sh("rmi", JR_IMG, check=False)


def jr_world(sc, admin_pw):
    """A scrum project PAY with the scenario's people, its first issues (assigned to and reported by "you", with the
    comments that mention "you") and an active sprint holding those in the scenario's sprint. -> (passwords, board, keys)."""
    j = sc["jira"]
    issues = [i for i in j["issues"] if i["key"].startswith("PAY-")][:4]
    people = sorted({"you"} | {i["reporter"] for i in issues} | {i["assignee"] for i in issues if i.get("assignee")}
                    | {c["who"] for i in issues for c in i.get("comments", [])})
    pw = {u: hashlib.sha1(os.urandom(16)).hexdigest() for u in people}
    names = sc.get("people", {})
    for u in people:
        try:
            jr_call("admin", admin_pw, "/rest/api/2/user", {"name": u, "password": pw[u], "emailAddress": f"{u}@acme.example",
                                                           "displayName": names.get(u, u), "applicationKeys": ["jira-software"]})
        except RuntimeError as e:  # made by an earlier run on a kept container: its password is set again
            if "already" not in str(e).lower():
                raise
            jr_call("admin", admin_pw, f"/rest/api/2/user/password?username={u}", {"password": pw[u]}, method="PUT", text=True)
    jr_call("admin", admin_pw, "/rest/api/2/project", {"key": "PAY", "name": j["projects"]["PAY"], "projectTypeKey": "software",
                                                      "projectTemplateKey": "com.pyxis.greenhopper.jira:gh-scrum-template",
                                                      "lead": "admin"})
    roles = jr_call("admin", admin_pw, "/rest/api/2/project/PAY/role")
    role = next((v for k, v in roles.items() if k in ("Developers", "Administrators")), None) or next(iter(roles.values()))
    jr_call("admin", admin_pw, urllib.parse.urlsplit(role).path, {"user": people}, text=True)
    keys = []
    for i in issues:
        f = {"project": {"key": "PAY"}, "summary": i["summary"], "issuetype": {"name": "Bug" if i.get("type") == "Bug" else "Task"},
             "reporter": {"name": i["reporter"]}}
        if i.get("assignee"):
            f["assignee"] = {"name": i["assignee"]}
        k = jr_call("admin", admin_pw, "/rest/api/2/issue", {"fields": f})["key"]
        keys.append((k, i))
        for c in i.get("comments", []):
            jr_call(c["who"], pw[c["who"]], f"/rest/api/2/issue/{k}/comment", {"body": c["text"]})
    board = jr_call("admin", admin_pw, "/rest/agile/1.0/board?projectKeyOrId=PAY")["values"][0]["id"]
    sp = jr_call("admin", admin_pw, "/rest/agile/1.0/sprint", {"name": j["sprint"]["name"], "originBoardId": board})["id"]
    jr_call("admin", admin_pw, f"/rest/agile/1.0/sprint/{sp}/issue", {"issues": [k for k, i in keys if i.get("sprint")]}, text=True)
    stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S.000+0000", time.gmtime(t))
    jr_call("admin", admin_pw, f"/rest/agile/1.0/sprint/{sp}", {"state": "active", "startDate": stamp(time.time()),
                                                                 "endDate": stamp(time.time() + 14 * 86400)}, text=True)
    return pw, board, keys


def jr_board(text):
    """The server as localhost; the avatars Jira links on gravatar.com too."""
    text = re.sub(r"https?://(?:127\.0\.0\.1|localhost):\d+", "http://localhost:8080", text)
    return text.replace("https://www.gravatar.com", "http://localhost:8080/gravatar")


def record_jira(sc, pw, board, keys, check):
    from unittest import mock
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    from mycenter.settings import config as cfgmod
    from mycenter.sources import choices, lists, tasks
    inst = {"url": JR_BASE, "user": "you", "password": pw["you"]}
    calls = {}
    real_rest = kbase.rest

    def rest(c, path, timeout=30):
        out = real_rest(c, path, timeout)
        calls[path] = {"system": "jira", "request": path, "answer": json.loads(jr_board(json.dumps(out)))}
        return out
    with mock.patch.object(kbase, "rest", rest), \
            mock.patch.object(cfgmod, "sources", lambda kind, cfg=None: [inst] if kind == "jira" else []):
        connections.jira.check(inst)
        connections.jira.get(inst, "/rest/api/2/project")
        lists.jira(lists.jira_preset({}))
        tasks._jira({"source": "jira", "show": "mine"}, 50)
        tasks._jira({"source": "jira", "show": "sprint", "board": board}, 50)
        choices._jira([], [])
        connections.jira.get(inst, f"/rest/api/2/issue/{keys[0][0]}?fields=summary,status,issuetype,description,assignee,components")
    version = calls.get("/rest/api/2/serverInfo", {}).get("answer", {}).get("version", "")
    os.makedirs(JR_OUT, exist_ok=True)
    diff, names = [], set()
    for path, rec in calls.items():
        rec["version"] = version
        name = "j-" + hashlib.sha1(path.encode()).hexdigest()[:10] + ".json"
        names.add(name)
        f = os.path.join(JR_OUT, name)
        if check:
            with open(f, encoding="utf-8") as fh:
                if demo.answer_shape(json.load(fh)["answer"]) != demo.answer_shape(rec["answer"]):
                    diff.append(path)
        else:
            with open(f, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, indent=1, ensure_ascii=False)
                fh.write("\n")
    if not check:
        for old in set(os.listdir(JR_OUT)) - names:
            os.remove(os.path.join(JR_OUT, old))
        print(f"recorded {len(names)} answers into", os.path.relpath(JR_OUT, ROOT), flush=True)
    if diff:
        sys.exit("the real answers changed shape for: " + ", ".join(diff))


def jira(keep, check):
    with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
        sc = json.load(f)
    admin_pw = os.environ.get("JIRA_ADMIN_PASSWORD") or hashlib.sha1(os.urandom(16)).hexdigest()
    jr_down()
    try:
        sh("run", "-d", "--name", JR_SRV, "-p", f"127.0.0.1:{JR_PORT}:8080", "-e", "JVM_MAXIMUM_MEMORY=2048m", JR_IMG)

        def wizard_up():
            try:
                return "Setup" in urllib.request.urlopen(JR_BASE + "/secure/SetupMode!default.jspa", timeout=20).read().decode("utf-8", "replace")
            except Exception as e:  # noqa: BLE001  said, so a wait that never ends says why
                print("not yet:", str(e)[:120], flush=True)
                return False
        wait("Jira's setup wizard", wizard_up, timeout=2400, every=15)
        jr_setup(admin_pw)
        wait("Jira to answer as the administrator", lambda: jr_call("admin", admin_pw, "/rest/api/2/myself").get("name") == "admin",
             timeout=900, every=10)
        pw, board, keys = jr_world(sc, admin_pw)
        record_jira(sc, pw, board, keys, check)
    finally:
        if not keep:
            jr_down(images=True)


# ---------------------------------------------------------------- Linear: its published schema

LINEAR_SCHEMA = "https://raw.githubusercontent.com/linear/linear/master/packages/sdk/src/schema.graphql"
LINEAR_OUT = os.path.join(ROOT, "tests", "recorded", "linear")


def linear_queries():
    """Every GraphQL query the board sends to Linear (the tests read the same list)."""
    from mycenter.sources import choices, linear, objects
    L = objects.LinearIssues
    return {"inbox": linear.QUERY, "check": "{ viewer { name } organization { name } }", "teams": "{ teams { nodes { key name } } }",
            "choices": choices.LIN_GQL, "search": L.SEARCH % L.FIELDS, "filter": L.FILTER % L.FIELDS}


def linear_schema(check):
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    import graphql_shape as g  # type: ignore[import-not-found]  # tests/: on the path just above
    sdl = urllib.request.urlopen(LINEAR_SCHEMA, timeout=120).read().decode("utf-8")
    full = g.fields(sdl)
    keep = set()
    for q in linear_queries().values():  # the types the queries reach, through their fragments too
        bad = g.check_query(q, full)
        if bad:
            sys.exit("the board asks Linear for fields its schema has not: " + ", ".join(bad))
        stack = [(g.selections(q), "Query")]
        while stack:
            sel, typ = stack.pop()
            keep.add(typ)
            for _, field, kids, on in sel:
                if on:
                    stack.append((kids, on))
                elif kids:
                    stack.append((kids, g.base(full[f"{typ}.{field}"])))
    cut = {k: v for k, v in full.items() if k.split(".")[0] in keep}
    cut.update({k: True for k in full if k.startswith("!") and any(g.base(v) == k[1:] for v in cut.values() if isinstance(v, str))})
    rec = {"system": "linear", "source": LINEAR_SCHEMA, "sha256": hashlib.sha256(sdl.encode()).hexdigest(), "types": sorted(keep),
           "fields": dict(sorted(cut.items()))}
    os.makedirs(LINEAR_OUT, exist_ok=True)
    path = os.path.join(LINEAR_OUT, "schema.json")
    if check:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)["fields"]
        gone = sorted(k for k in old if k not in cut or cut[k] != old[k])
        if gone:
            sys.exit("Linear's schema changed for: " + ", ".join(gone[:20]))
        return
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"recorded {len(cut)} fields of {len(keep)} types into", os.path.relpath(path, ROOT))


# ---------------------------------------------------------------- Jira Cloud (the user's own site)

JC_OUT = os.path.join(ROOT, "tests", "recorded", "jira-cloud")
JC_ME = {"accountId": "557058:00000000-0000-4000-8000-000000000001", "displayName": "You", "emailAddress": "you@acme.example"}


def jc_conf():
    from mycenter.settings import config as cfgmod
    url, mail = os.environ.get("JIRA_CLOUD_URL", "").rstrip("/"), os.environ.get("JIRA_CLOUD_EMAIL", "")
    token = cfgmod.secret(os.environ.get("JIRA_CLOUD_TOKEN", ""))
    if not (url and mail and token):
        sys.exit("set JIRA_CLOUD_URL, JIRA_CLOUD_EMAIL and JIRA_CLOUD_TOKEN (keychain:NAME or $NAME)")
    return {"url": url, "user": mail, "password": token}


def jc_call(conf, path, body=None, method=None, text=False):
    req = urllib.request.Request(conf["url"] + path, method=method or ("POST" if body is not None else "GET"),
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Basic " + __import__("base64").b64encode(f"{conf['user']}:{conf['password']}".encode()).decode(),
                                          "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Jira Cloud {e.code} on {path}: {e.read().decode('utf-8', 'replace')[:300]}") from None
    return out if text else (json.loads(out) if out.strip() else {})


def jc_world(conf, sc):
    """The project PAY, its issues and an active sprint: made on the first run, found again on the next. -> (me, board, keys)."""
    me = jc_call(conf, "/rest/api/3/myself")
    j = sc["jira"]
    if not any(p["key"] == "PAY" for p in jc_call(conf, "/rest/api/3/project")):
        jc_call(conf, "/rest/api/3/project", {"key": "PAY", "name": j["projects"]["PAY"], "projectTypeKey": "software",
                                               "projectTemplateKey": "com.pyxis.greenhopper.jira:gh-simplified-scrum-classic",
                                               "leadAccountId": me["accountId"]})
    found = jc_call(conf, "/rest/api/3/search/jql?" + urllib.parse.urlencode({"jql": "project = PAY ORDER BY key", "fields": "summary", "maxResults": 50}))
    have = {i["fields"]["summary"]: i["key"] for i in found.get("issues", [])}
    keys = []
    for i in [i for i in j["issues"] if i["key"].startswith("PAY-")][:4]:
        k = have.get(i["summary"])
        if not k:
            types = {t["name"] for t in jc_call(conf, "/rest/api/3/issue/createmeta/PAY/issuetypes").get("issueTypes", [])}
            kind = "Bug" if i.get("type") == "Bug" and "Bug" in types else "Task" if "Task" in types else sorted(types)[0]
            k = jc_call(conf, "/rest/api/2/issue", {"fields": {"project": {"key": "PAY"}, "summary": i["summary"], "issuetype": {"name": kind},
                                                              "assignee": {"accountId": me["accountId"]}}})["key"]
            for c in i.get("comments", [])[:1]:  # the scenario's first word, by the one person a Cloud site of ours has, to me
                jc_call(conf, f"/rest/api/2/issue/{k}/comment", {"body": f"[~accountid:{me['accountId']}] " + c["text"]})
        keys.append((k, i))
    board = jc_call(conf, "/rest/agile/1.0/board?projectKeyOrId=PAY")["values"][0]["id"]
    active = jc_call(conf, f"/rest/agile/1.0/board/{board}/sprint?state=active").get("values") or []
    if not active:
        sp = jc_call(conf, "/rest/agile/1.0/sprint", {"name": j["sprint"]["name"], "originBoardId": board})["id"]
        jc_call(conf, f"/rest/agile/1.0/sprint/{sp}/issue", {"issues": [k for k, i in keys if i.get("sprint")]}, text=True)
        stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S.000+0000", time.gmtime(t))
        jc_call(conf, f"/rest/agile/1.0/sprint/{sp}", {"state": "active", "startDate": stamp(time.time()),
                                                        "endDate": stamp(time.time() + 14 * 86400)}, text=True)
    return me, board, keys


def jc_scrub(text, conf, me):
    """The site as acme.atlassian.net, the user as the made-up "You", avatars local."""
    host = urllib.parse.urlsplit(conf["url"]).hostname
    for a, b in ((host, "acme.atlassian.net"), (me["accountId"], JC_ME["accountId"]), (conf["user"], JC_ME["emailAddress"]),
                 (me.get("emailAddress") or "\0", JC_ME["emailAddress"]), (me.get("displayName") or "\0", JC_ME["displayName"])):
        text = text.replace(a, b)
    if me.get("timeZone"):  # where the user lives is theirs too
        text = text.replace(f'"timeZone": "{me["timeZone"]}"', '"timeZone": "UTC"')
    text = re.sub(r"https://(?:secure\.gravatar\.com|avatar-management--avatars\.[\w.-]+|api\.atlassian\.com)[^\"]*",
                  "https://acme.atlassian.net/avatar", text)
    return text


def jc_keep(x):
    """Only the project PAY of what the site holds (its other projects are the user's own)."""
    if isinstance(x, list):
        return [jc_keep(v) for v in x if not (isinstance(v, dict) and v.get("key") and v.get("projectTypeKey") and v["key"] != "PAY")]
    if isinstance(x, dict):
        return {k: jc_keep(v) for k, v in x.items()}
    return x


def jira_cloud(check):
    from unittest import mock
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    from mycenter.settings import config as cfgmod
    from mycenter.sources import choices, lists, tasks
    with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
        sc = json.load(f)
    conf = jc_conf()
    me, board, keys = jc_world(conf, sc)
    time.sleep(5)  # the search index catches up with what was just made
    calls = {}
    real_rest = kbase.rest

    def scoped(path):
        """A search over all of the site's work kept to the project PAY (the site's other projects are the user's own)."""
        u = urllib.parse.urlsplit(path)
        q = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
        out = []
        for k, v in q:
            if k == "jql":
                body, _, order = v.partition(" ORDER BY ")
                v = f"project = PAY AND ({body})" + (" ORDER BY " + order if order else "")
            out.append((k, v))
        return urllib.parse.urlunsplit(u._replace(query=urllib.parse.urlencode(out)))

    def rest(c, path, timeout=30):
        out = jc_keep(real_rest(c, scoped(path) if "jql=" in path else path, timeout))
        board_path = jc_scrub(path, conf, me)
        calls[board_path] = {"system": "jira-cloud", "request": board_path, "answer": json.loads(jc_scrub(json.dumps(out), conf, me))}
        return out
    with mock.patch.object(kbase, "rest", rest), \
            mock.patch.object(cfgmod, "sources", lambda kind, cfg=None: [conf] if kind == "jira" else []):
        connections.jira.check(conf)
        connections.jira.get(conf, "/rest/api/2/project")
        lists.jira(lists.jira_preset({}))
        tasks._jira({"source": "jira", "show": "mine"}, 50)
        tasks._jira({"source": "jira", "show": "sprint", "board": board}, 50)
        choices._jira([], [])
        connections.jira.get(conf, f"/rest/api/2/issue/{keys[0][0]}?fields=summary,status,issuetype,description,assignee,components")
    os.makedirs(JC_OUT, exist_ok=True)
    diff, names = [], set()
    for path, rec in calls.items():
        name = "c-" + hashlib.sha1(path.encode()).hexdigest()[:10] + ".json"
        names.add(name)
        f = os.path.join(JC_OUT, name)
        if check:
            with open(f, encoding="utf-8") as fh:
                if demo.answer_shape(json.load(fh)["answer"]) != demo.answer_shape(rec["answer"]):
                    diff.append(path)
        else:
            with open(f, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, indent=1, ensure_ascii=False)
                fh.write("\n")
    if not check:
        for old in set(os.listdir(JC_OUT)) - names:
            os.remove(os.path.join(JC_OUT, old))
        print(f"recorded {len(names)} answers into", os.path.relpath(JC_OUT, ROOT), flush=True)
    if diff:
        sys.exit("the real answers changed shape for: " + ", ".join(diff))


BB11_IMG, BB11_OUT = "docker.io/atlassian/bitbucket:11", os.path.join(ROOT, "tests", "recorded", "bitbucket-11")


def bitbucket_11(keep):
    from unittest import mock
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    admin_pw = hashlib.sha1(os.urandom(16)).hexdigest()
    bb_down()
    try:
        sh("run", "-d", "--name", BB_SRV, "-p", f"127.0.0.1:{BB_PORT}:7990", "-e", "SEARCH_ENABLED=false",
           "-e", "JVM_MAXIMUM_MEMORY=1536m", "-e", "SETUP_DISPLAYNAME=Acme", "-e", f"SETUP_BASEURL=http://localhost:{BB_PORT}",
           "-e", "SETUP_LICENSE=" + bb_license(), "-e", "SETUP_SYSADMIN_USERNAME=admin", "-e", "SETUP_SYSADMIN_PASSWORD=" + admin_pw,
           "-e", "SETUP_SYSADMIN_DISPLAYNAME=Admin", "-e", "SETUP_SYSADMIN_EMAILADDRESS=admin@acme.example", BB11_IMG)
        jar = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

        def login():
            req = urllib.request.Request(BB_BASE + "/rest/tsv/1.0/authenticate", method="POST",
                                         data=json.dumps({"username": "admin", "password": admin_pw, "rememberMe": False, "targetUrl": ""}).encode(),
                                         headers={"Content-Type": "application/json", "X-Atlassian-Token": "no-check"})
            try:
                with op.open(req, timeout=30) as r:
                    return r.status == 200
            except Exception as e:  # noqa: BLE001  not up yet
                print("not yet:", str(e)[:120], flush=True)
                return False
        def running():
            try:
                return json.load(urllib.request.urlopen(BB_BASE + "/status", timeout=20)).get("state") == "RUNNING"
            except Exception as e:  # noqa: BLE001  not up yet
                print("not yet:", str(e)[:120], flush=True)
                return False
        wait("Bitbucket 11 to run", running, timeout=2400, every=15)
        wait("Bitbucket 11 to let its administrator in", login, timeout=600, every=10)

        def make_token():
            req = urllib.request.Request(BB_BASE + "/rest/access-tokens/1.0/users/admin", method="PUT",
                                         data=json.dumps({"name": "recording", "permissions": ["PROJECT_READ", "REPO_READ"]}).encode(),
                                         headers={"Content-Type": "application/json", "X-Atlassian-Token": "no-check"})
            try:
                with op.open(req, timeout=60) as r:
                    return json.load(r)["token"]
            except urllib.error.HTTPError as e:  # still starting: its plugins come up after the page
                print("not yet:", e.code, flush=True)
                login()
                return None
        token = wait("an HTTP access token of the administrator", make_token, timeout=600, every=15)
        recs = []
        real = urllib.request.urlopen

        def urlopen(req, *a, **k):  # each answer the board's connection gets, with its status and X-AUSERNAME
            auth = (req.headers.get("Authorization") or "").split(" ")[0]
            path = req.full_url[len(BB_BASE):]
            try:
                r = real(req, *a, **k)
                body = r.read()
                recs.append({"request": path, "auth": auth, "status": r.status, "user": r.headers.get("X-AUSERNAME") or "",
                             "answer": json.loads(body or b"{}")})
                r.read = (lambda data: lambda *_: data)(body)  # type: ignore[method-assign]  # read once, given again
                return r
            except urllib.error.HTTPError as e:
                body = e.read()
                recs.append({"request": path, "auth": auth, "status": e.code, "user": "", "answer": json.loads(body or b"{}")})
                e.read = (lambda data: lambda *_: data)(body)  # type: ignore[method-assign]
                raise
        with mock.patch("urllib.request.urlopen", urlopen):
            ok = connections.bitbucket.test({"url": BB_BASE, "token": token})
            no = connections.bitbucket.test({"url": BB_BASE, "user": "admin", "password": admin_pw})
        print("token:", ok, "| basic:", no, flush=True)
        os.makedirs(BB11_OUT, exist_ok=True)
        for old in os.listdir(BB11_OUT):
            os.remove(os.path.join(BB11_OUT, old))
        for n, rec in enumerate(recs):
            with open(os.path.join(BB11_OUT, f"{n:02d}-{rec['auth'].lower() or 'none'}.json"), "w", encoding="utf-8") as f:
                json.dump({"system": "bitbucket", **json.loads(bb_board(json.dumps(rec)))}, f, indent=1, ensure_ascii=False)
                f.write("\n")
        print(f"recorded {len(recs)} answers into", os.path.relpath(BB11_OUT, ROOT), flush=True)
    finally:
        if not keep:
            sh("rm", "-f", "-v", BB_SRV, check=False)
            sh("rmi", BB11_IMG, check=False)


# ---------------------------------------------------------------- Gitea (#223)

GT_IMG, GT_SRV, GT_PORT = "docker.io/gitea/gitea:latest", "mcrec-gitea", 18086
GT_BASE = f"http://127.0.0.1:{GT_PORT}"
GT_OUT = os.path.join(ROOT, "tests", "recorded", "gitea")
GT_CI_OUT = os.path.join(ROOT, "tests", "recorded", "gitea-ci")
GT_RUNNER_IMG, GT_RUNNER, GT_NET = "docker.io/gitea/act_runner:latest", "mcrec-gtrunner", "mcrec-net"
GT_WORKFLOWS = {  # host mode: the runner's own shell, no checkout; the tests fail off the default branch
    "build.yml": "name: Build\non: [push]\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - name: Build\n"
                 "        shell: sh\n        run: echo \"built back-office\"\n",
    "tests.yml": "name: Tests\non: [push]\njobs:\n  unit:\n    runs-on: ubuntu-latest\n    steps:\n      - name: Run the tests\n"
                 "        shell: sh\n        run: |\n          echo \"> vitest run\"\n"
                 "          if [ \"${{ github.ref_name }}\" != main ]; then echo \" FAIL  src/pages/payment/RetriesRow.test.tsx\"; "
                 "echo \"AssertionError: expected 'Retries: 0' to be 'Retries: 2'\"; exit 1; fi\n          echo \"42 passed\"\n"}


def gt_call(auth, path, body=None, method=None):
    """auth: (login, password) or a token."""
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    h["Authorization"] = ("Basic " + __import__("base64").b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()) if isinstance(auth, tuple) else "token " + auth
    req = urllib.request.Request(GT_BASE + path, method=method or ("POST" if body is not None else "GET"),
                                 data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            out = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Gitea {e.code} on {path}: {e.read().decode('utf-8', 'replace')[:300]}") from None
    return json.loads(out) if out.strip() else {}


def gt_down(images=False):
    sh("rm", "-f", "-v", GT_RUNNER, GT_SRV, check=False)
    sh("network", "rm", GT_NET, check=False)
    if images:
        sh("rmi", GT_IMG, GT_RUNNER_IMG, check=False)


def gt_actions(sc, admin, pw):
    """The scenario's Gitea Actions: a runner, the repository with its workflows, the default branch's pushes by another
    and my session branch's push whose tests fail. -> my failed run's id."""
    a = sc["gitea"]["actions"]
    token = subprocess.run(["podman", "exec", "-u", "git", GT_SRV, "gitea", "actions", "generate-runner-token"], check=True,
                           capture_output=True, text=True).stdout.strip().splitlines()[-1]
    sh("run", "-d", "--name", GT_RUNNER, "--network", GT_NET, "-e", f"GITEA_INSTANCE_URL=http://{GT_SRV}:3000",
       "-e", "GITEA_RUNNER_REGISTRATION_TOKEN=" + token, "-e", "GITEA_RUNNER_NAME=acme-runner", "-e", "GITEA_RUNNER_LABELS=ubuntu-latest:host", GT_RUNNER_IMG)
    org, repo = a["repo"].split("/")
    try:
        gt_call(admin, "/api/v1/orgs", {"username": org, "visibility": "private"})
    except RuntimeError:
        pass  # made with the pull requests' repository
    gt_call(admin, f"/api/v1/orgs/{org}/repos", {"name": repo, "auto_init": True, "default_branch": a.get("default", "main"), "private": True})
    others = sorted({r["actor"] for r in a["runs"]} - set(pw))
    for u in others:
        pw[u] = hashlib.sha1(os.urandom(16)).hexdigest()
        gt_call(admin, "/api/v1/admin/users", {"username": u, "password": pw[u], "email": f"{u}@acme.example",
                                               "full_name": sc.get("people", {}).get(u, u), "must_change_password": False})
    for u in sorted({r["actor"] for r in a["runs"]}):
        gt_call(admin, f"/api/v1/repos/{a['repo']}/collaborators/{u}", {"permission": "write"}, method="PUT")
    work = tempfile.mkdtemp()
    url = lambda u: GT_BASE.replace("://", f"://{u}:{pw[u]}@") + f"/{a['repo']}.git"
    git_ = lambda *x, who="you": subprocess.run(["git", "-C", work, "-c", f"user.name={who}", "-c", f"user.email={who}@acme.example", *x],
                                               check=True, capture_output=True, timeout=120, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    subprocess.run(["git", "clone", "-q", url(others[0] if others else "you"), work], check=True, capture_output=True, timeout=120)
    os.makedirs(os.path.join(work, ".gitea", "workflows"))
    for f, text in GT_WORKFLOWS.items():
        open(os.path.join(work, ".gitea", "workflows", f), "w").write(text)
    main = [r for r in a["runs"] if r["branch"] == a.get("default", "main")]
    pushes = list({r["title"]: r for r in sorted(main, key=lambda r: r["id"])}.values())  # oldest first
    for k, r in enumerate(pushes):
        open(os.path.join(work, f"change-{k}.md"), "w").write(r["title"] + "\n")
        git_("add", "-A", who=r["actor"])
        git_("commit", "-q", "-m", r["title"], who=r["actor"])
        git_("push", "-q", url(r["actor"]), "HEAD:" + a.get("default", "main"), who=r["actor"])
        time.sleep(8)
    mine = next(r for r in a["runs"] if r["actor"] == "you" and r["branch"] != a.get("default", "main"))
    git_("checkout", "-q", "-b", mine["branch"])
    open(os.path.join(work, "RetriesRow.tsx"), "w").write("export const RetriesRow = () => null\n")
    git_("add", "-A")
    git_("commit", "-q", "-m", mine["title"])
    git_("push", "-q", url("you"), mine["branch"])

    def done():
        rs = gt_call(("you", pw["you"]), f"/api/v1/repos/{a['repo']}/actions/runs?limit=50").get("workflow_runs") or []
        return rs if rs and all(r.get("status") == "completed" for r in rs) and len(rs) >= 2 * (len(pushes) + 1) else None
    rs = wait("the runs to finish", done, timeout=300, every=5)
    return next(r["id"] for r in rs if r.get("conclusion") == "failure" and r.get("head_branch") == mine["branch"])


def record_gitea_ci(sc, token, failed, check):
    """DEMO-12: the requests the board sends for Gitea Actions (demo.gt_ci_requests), on the real Gitea."""
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    conf = {"url": GT_BASE, "token": token}
    jobs = gt_call(token, f"/api/v1/repos/{sc['gitea']['actions']['repo']}/actions/runs/{failed}/jobs")["jobs"]
    job = next(j["id"] for j in jobs if j.get("conclusion") == "failure")
    os.makedirs(GT_CI_OUT, exist_ok=True)
    names, diff = set(), []
    for use, req in demo.gt_ci_requests(sc):
        real = req.replace("{run}", str(failed)).replace("{job}", str(job))
        text = connections.gitea.call(conf, real)
        answer = json.loads(gt_board(text)) if not real.endswith("/logs") else gt_board(text)
        rec = {"system": "gitea", "use": use, "request": req, "answer": answer}
        name = "a-" + hashlib.sha1(req.encode()).hexdigest()[:10] + ".json"
        names.add(name)
        f = os.path.join(GT_CI_OUT, name)
        if check:
            with open(f, encoding="utf-8") as fh:
                if demo.answer_shape(json.load(fh)["answer"]) != demo.answer_shape(answer):
                    diff.append(req)
        else:
            with open(f, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, indent=1, ensure_ascii=False)
                fh.write("\n")
    if not check:
        for old in set(os.listdir(GT_CI_OUT)) - names:
            os.remove(os.path.join(GT_CI_OUT, old))
        print(f"recorded {len(names)} answers into", os.path.relpath(GT_CI_OUT, ROOT))
    if diff:
        sys.exit("the real answers changed shape for: " + ", ".join(diff))


def gt_world(sc, admin):
    """The scenario's Gitea: its people, the organization's repository, the pull requests with their reviewers asked,
    their reviews (a change asked on a line) and their head's status. -> {login: password}."""
    import base64
    prs = sc["gitea"]["prs"]
    people = sorted({p["author"] for p in prs} | {x for p in prs for x in p.get("requested", [])} | {r["who"] for p in prs for r in p.get("reviews", [])})
    pw = {u: hashlib.sha1(os.urandom(16)).hexdigest() for u in people}
    for u in people:
        gt_call(admin, "/api/v1/admin/users", {"username": u, "password": pw[u], "email": f"{u}@acme.example", "full_name": sc.get("people", {}).get(u, u),
                                               "must_change_password": False})
    for full in sorted({p["repo"] for p in prs}):
        org, repo = full.split("/")
        gt_call(admin, "/api/v1/orgs", {"username": org, "visibility": "private"})
        gt_call(admin, f"/api/v1/orgs/{org}/repos", {"name": repo, "auto_init": True, "default_branch": "main", "private": True})
        for u in people:
            gt_call(admin, f"/api/v1/repos/{full}/collaborators/{u}", {"permission": "write"}, method="PUT")
        for p in [p for p in prs if p["repo"] == full]:
            me = (p["author"], pw[p["author"]])
            text = "\n".join(f"{p['title']}: line {k}" for k in range(1, 31)) + "\n"
            path = next((c["path"] for r in p.get("reviews", []) for c in r.get("comments", [])), p["branch"] + ".md")
            gt_call(me, f"/api/v1/repos/{full}/contents/{path}", {"content": base64.b64encode(text.encode()).decode(), "message": p["title"],
                                                                  "branch": "main", "new_branch": p["branch"]})
            n = gt_call(me, f"/api/v1/repos/{full}/pulls", {"head": p["branch"], "base": "main", "title": p["title"]})["number"]
            if p.get("requested"):
                gt_call(me, f"/api/v1/repos/{full}/pulls/{n}/requested_reviewers", {"reviewers": p["requested"]})
            for r in p.get("reviews", []):
                gt_call((r["who"], pw[r["who"]]), f"/api/v1/repos/{full}/pulls/{n}/reviews",
                        {"event": r["state"], "body": r.get("body", ""),
                         "comments": [{"path": c["path"], "body": c["text"], "new_position": c["line"]} for c in r.get("comments", [])]})
            sha = gt_call(me, f"/api/v1/repos/{full}/pulls/{n}")["head"]["sha"]
            gt_call(admin, f"/api/v1/repos/{full}/statuses/{sha}", {"state": p.get("status", "success"), "context": "ci/build",
                                                                     "description": "Build", "target_url": f"http://localhost:3000/{full}/actions/runs/1"})
    return pw


def gt_board(text):
    """The server as localhost:3000, and Gitea's own commit addresses (N+login@noreply.<host>) as the people's."""
    text = re.sub(r"\b\d+\+([\w.-]+)@noreply\.[\w.-]+", r"\1@acme.example", text)
    return re.sub(r"https?://(?:127\.0\.0\.1|localhost):\d+", "http://localhost:3000", text)


def record_gitea(sc, token, check):
    from unittest import mock
    from mycenter.rules import turn
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    from mycenter.sessions import links
    from mycenter.settings import config as cfgmod
    from mycenter.sources import objects, prs
    conf = {"url": GT_BASE, "token": token}
    calls = {}
    real = kgitea.Gitea.get

    def get(self, c, path, timeout=30):
        out = real(self, c, path, timeout)
        calls[path] = {"system": "gitea", "request": path, "answer": json.loads(gt_board(json.dumps(out)))}
        return out
    tr = turn.Rules.of({})
    tr.ask = None
    p0 = next(p for p in sc["gitea"]["prs"] if p["author"] == "you")
    owner, repo = p0["repo"].split("/")
    with mock.patch.object(kgitea.Gitea, "get", get), mock.patch.object(prs, "rules", lambda: {}), \
            mock.patch.object(cfgmod, "sources", lambda kind, cfg=None: [conf] if kind == "gitea" else []):
        connections.gitea.check(conf)
        prs._gt_cache.clear()
        mine, reviews, errors = prs._poll_gt({}, tr)
        if errors:
            sys.exit("; ".join(errors))
        got = links._prs({"host": "gt", "owner": owner, "repo": repo, "path": p0["repo"], "base": GT_BASE}, p0["branch"])
        objects.pulls.one(got[0]["url"])
    version = calls.get("/api/v1/version", {}).get("answer", {}).get("version", "")
    os.makedirs(GT_OUT, exist_ok=True)
    diff, names = [], set()
    for path, rec in calls.items():
        rec["version"] = version
        name = "t-" + hashlib.sha1(path.encode()).hexdigest()[:10] + ".json"
        names.add(name)
        f = os.path.join(GT_OUT, name)
        if check:
            with open(f, encoding="utf-8") as fh:
                if demo.answer_shape(json.load(fh)["answer"]) != demo.answer_shape(rec["answer"]):
                    diff.append(path)
        else:
            with open(f, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, indent=1, ensure_ascii=False)
                fh.write("\n")
    if not check:
        for old in set(os.listdir(GT_OUT)) - names:
            os.remove(os.path.join(GT_OUT, old))
        print(f"recorded {len(names)} answers into", os.path.relpath(GT_OUT, ROOT), "from Gitea", version)
    if diff:
        sys.exit("the real answers changed shape for: " + ", ".join(diff))


def gitea(keep, check):
    with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
        sc = json.load(f)
    admin = ("acmeadmin", hashlib.sha1(os.urandom(16)).hexdigest())
    gt_down()
    try:
        sh("network", "create", GT_NET)
        sh("run", "-d", "--name", GT_SRV, "--network", GT_NET, "-p", f"127.0.0.1:{GT_PORT}:3000", "-e", "GITEA__security__INSTALL_LOCK=true",
           "-e", "GITEA__database__DB_TYPE=sqlite3", "-e", f"GITEA__server__ROOT_URL=http://localhost:{GT_PORT}/",
           "-e", "GITEA__picture__DISABLE_GRAVATAR=true", "-e", "GITEA__service__DISABLE_REGISTRATION=true", GT_IMG)

        def up():
            return json.loads(urllib.request.urlopen(GT_BASE + "/api/v1/version", timeout=10).read())
        wait("Gitea to start", up, timeout=300, every=3)
        sh("exec", "-u", "git", GT_SRV, "gitea", "admin", "user", "create", "--admin", "--username", admin[0], "--password", admin[1],
           "--email", "admin@acme.example", "--must-change-password=false")
        pw = gt_world(sc, admin)
        failed = gt_actions(sc, admin, pw) if sc["gitea"].get("actions") else None
        token = gt_call(("you", pw["you"]), "/api/v1/users/you/tokens", {"name": "board", "scopes": ["read:repository", "read:issue", "read:user"]})["sha1"]
        time.sleep(3)
        record_gitea(sc, token, check)
        if failed:
            record_gitea_ci(sc, token, failed, check)
    finally:
        if not keep:
            gt_down(images=True)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("system", choices=["teamcity", "github", "github-objects", "gitlab", "jenkins", "bitbucket", "jira", "linear-schema", "jira-cloud", "bitbucket-11", "gitea"])
    p.add_argument("--keep", action="store_true", help="leave the containers running")
    p.add_argument("--check", action="store_true", help="compare with the recordings, write nothing")
    p.add_argument("--only", choices=["approve"], help="only the builds that wait for approval (no agents)")
    a = p.parse_args()
    if a.system == "github":
        return github(a.check)
    if a.system == "github-objects":
        with open(os.path.join(ROOT, "demo", "scenario.json"), encoding="utf-8") as f:
            return record_github_objects(json.load(f), a.check)
    if a.system == "gitlab":
        return gitlab(a.keep, a.check)
    if a.system == "jenkins":
        return jenkins(a.keep, a.check)
    if a.system == "bitbucket":
        return bitbucket(a.keep, a.check)
    if a.system == "jira":
        return jira(a.keep, a.check)
    if a.system == "linear-schema":
        return linear_schema(a.check)
    if a.system == "jira-cloud":
        return jira_cloud(a.check)
    if a.system == "bitbucket-11":
        return bitbucket_11(a.keep)
    if a.system == "gitea":
        return gitea(a.keep, a.check)
    teamcity(a.keep, a.check, a.only == "approve")


if __name__ == "__main__":
    main()
