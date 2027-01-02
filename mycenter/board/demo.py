"""DEMO-1..DEMO-5: the demo board's made-up world, built from one scenario file (demo/scenario.json).

build() writes a Claude home (the sessions' registry and their transcripts) and the board's own data directory (its
config, the sessions' recaps) under one root; bin/demo starts the stand-in processes of the live sessions and the board
on them. Times in the scenario are relative to now ("-2h30m"), so the world always looks fresh."""
import json, os, re, subprocess, sys, time

from mycenter.sessions import marks
from mycenter.settings import config
from mycenter.sources import lists
from mycenter.board import recaps

UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
SCENARIO = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "demo", "scenario.json")
MODEL = "claude-opus-5-5"


def when(rel, now):
    """"-1d2h30m" -> now less a day, two hours and a half; "+15m" -> a quarter of an hour on."""
    m = re.fullmatch(r"([+-])((?:\d+[dhms])+)", (rel or "").strip())
    if not m:
        raise ValueError(f"not a relative time: {rel!r}")
    secs = sum(int(n) * UNITS[u] for n, u in re.findall(r"(\d+)([dhms])", m.group(2)))
    return now + (secs if m.group(1) == "+" else -secs)


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % int((t % 1) * 1000)


def _tool_input(name, arg):
    if "Jira" in name:  # a tracker tool of an MCP server: its issue (a write marks the session's work, M-1)
        return {"issueIdOrKey": arg}
    return {"Bash": {"command": arg}, "Grep": {"pattern": arg}}.get(name, {"file_path": arg})


def transcript(s, cwd, now, mock=""):
    """The records of a session's transcript, as Claude Code writes them, and (its last text's time, its last prompt)."""
    sid, base = s["id"], {"sessionId": s["id"], "cwd": cwd, "gitBranch": s.get("branch") or "main", "version": "2.1.334"}
    recs = [{"type": "custom-title", "customTitle": s["name"], "sessionId": sid},  # TURN-12 (#457): told to mark its answers
            {"type": "attachment", "sessionId": sid, "attachment": {"hookEvent": "SessionStart", "type": "hook_additional_context",
                                                                     "content": [marks.INSTRUCTION]}}]
    if s.get("color"):
        recs.append({"type": "agent-color", "agentColor": s["color"], "sessionId": sid})
    n, last_text_ts, last_prompt, prompt_ts = 0, None, None, None
    turns = s.get("turns", [])
    for k, turn in enumerate(turns):
        t = when(turn["at"], now)
        if "you" in turn:
            recs.append({**base, "type": "user", "timestamp": iso(t), "message": {"role": "user", "content": turn["you"]}})
            last_prompt, prompt_ts = turn["you"].strip()[:500], iso(t)
            continue
        for i, (name, arg) in enumerate(turn.get("tools", [])):
            n += 1
            at = iso(t - 60 * (len(turn["tools"]) - i))
            recs.append({**base, "type": "assistant", "timestamp": at, "message": {"role": "assistant", "model": MODEL, "content": [
                {"type": "tool_use", "id": f"toolu_demo{n}", "name": name, "input": _tool_input(name, arg)}]}})
            recs.append({**base, "type": "user", "timestamp": at, "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": f"toolu_demo{n}", "content": "ok"}]}})
        # the turn's final answer ends it, as Claude Code writes it: before my next prompt, or the last one of a session
        # at rest; the Activity Log reads a 👉 there as a wait for me (ACT-2, SUM-1)
        final = "you" in turns[k + 1] if k + 1 < len(turns) else not s.get("pending")
        recs.append({**base, "type": "assistant", "timestamp": iso(t), "message": {"role": "assistant", "model": MODEL,
                     "content": [{"type": "text", "text": turn["claude"]}], **({"stop_reason": "end_turn"} if final else {}),
                     "usage": {"input_tokens": 12000 + 9000 * n, "cache_read_input_tokens": 40000 + 15000 * n}}})
        last_text_ts = iso(t)
    for url in s.get("prs", []):  # "{bitbucket}": the demo's Bitbucket (DEMO-6)
        recs.append({"type": "pr-link", "prUrl": url.replace("{bitbucket}", mock + "/bb"), "sessionId": sid})
    if s.get("pending"):  # a working session: the step that runs now
        name, arg = s["pending"]
        recs.append({**base, "type": "assistant", "timestamp": iso(now - 40), "message": {"role": "assistant", "model": MODEL, "content": [
            {"type": "tool_use", "id": "toolu_demo_now", "name": name, "input": _tool_input(name, arg)}]}})
    if s.get("away"):
        recs.append({**base, "type": "system", "subtype": "away_summary", "content": s["away"], "timestamp": iso(now - 120)})
    return recs, last_text_ts, last_prompt, prompt_ts


def project_dir(claude, cwd):
    """Where Claude Code keeps a directory's transcripts: its path in one folder name, every "/", "\\", ":" and "." made "-"."""
    return os.path.join(claude, "projects", re.sub(r"[/\\.:]", "-", cwd))


def sources(mock, sc, root):
    """DEMO-6, DEMO-8: the demo's sources, in the board's config: its own server (mock: its base URL) and its own gh and
    teamcity (root/bin), never the user's (DEMO-7). Its GitLab is its own server's too (under /gl)."""
    me = sc.get("jira", {}).get("me", "you")
    return {"github": {"cli": os.path.join(root, "bin", "gh")},
            "teamcity": [{"url": mock + "/tc", "cli": os.path.join(root, "bin", "teamcity")}],
            "gitlab": [{"url": mock + "/gl", "token": "demo"}] if sc.get("gitlab") else None,
            "gitea": [{"url": mock + "/gt", "token": "demo"}] if sc.get("gitea") else None,
            # #214: a list of the infra project's incidents in GitLab (the Jira list, made from "questions", comes first)
            "lists": ([{"title": "Infra incidents", "match": {"gitlab": "project=" + sc["gitlab"]["project"] + "&labels=incident"}}]
                      if (sc.get("gitlab") or {}).get("issues") else [])
            # SRC-13, SRC-14 (#469, #470): the ready-made list of my pull requests, in each source's own words
            + [lists.prs_list({k: q for k, q in lists.PR_QUERIES.items() if k == "github" or (sc.get(k) or {}).get("prs" if k == "bitbucket" else "mrs")}, "en")],
            "jenkins": [{"url": mock + "/jk", "user": me, "token": "demo", "jobs": sorted(sc["jenkins"]["jobs"])}] if sc.get("jenkins") else None,
            "jira": [{"url": mock + "/jira", "user": me, "password": "demo"}],
            "bitbucket": {"url": mock + "/bb", "user": me, "password": "demo"},
            "ical": [{"url": mock + "/calendar.ics", "name": "Personal", "email": f"{me}@acme.example"}],
            "exchange": {"ews_url": mock + "/ews/exchange.asmx", "auth": "basic", "user": me, "password": "demo"},  # DEMO-9: basic, as curl's NTLM wants a real handshake
            "mail": {},
            "slack": [{"token": "demo-token", "name": sc.get("slack", {}).get("team", "Acme"), "days": 3}],  # DEMO-10: on the demo's server by MYCENTER_SLACK_API
            "linear": [{"api_key": "demo-key", "name": sc.get("linear", {}).get("team", "Acme"), "days": 7}],
            "key_prefixes": sorted(sc.get("jira", {}).get("projects", {})),
            "prs": {"interval": 60}, "calendar": {}, "questions": {"days": 14},
            "picker": [{"source": "jira", "show": "mine", "title": "My open tasks"},  # titled: not the demo server's host
                       {"source": "jira", "show": "sprint", "title": "Sprint: " + (sc.get("jira", {}).get("sprint") or {}).get("name", "current"),
                        "board": (sc.get("jira", {}).get("sprint") or {}).get("board", 1)}]}


def tools(root, scenario, now, mock):
    """DEMO-8: the stand-in gh and teamcity in root/bin, and the world they answer from (root/world.json)."""
    os.makedirs(os.path.join(root, "bin"), exist_ok=True)
    world = os.path.join(root, "world.json")
    with open(world, "w", encoding="utf-8") as f:
        json.dump({"scenario": os.path.abspath(scenario), "now": now, "mock": mock}, f)
    cli = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo_cli.py")
    for name in ("gh", "teamcity", "claude", "codex"):  # claude: DEMO-4, the note on closing a session; codex: DEMO-13
        path = os.path.join(root, "bin", name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\nMYCENTER_DEMO_WORLD="{world}" exec "{sys.executable}" "{cli}" {name} "$@"\n')
        os.chmod(path, 0o755)


def clone(cwd, remote):
    """A session's working copy, as far as the board looks at one: a git folder with its origin (no files, no network)."""
    os.makedirs(cwd, exist_ok=True)
    subprocess.run(["git", "init", "-q", cwd], capture_output=True, timeout=30)
    subprocess.run(["git", "-C", cwd, "remote", "add", "origin", remote], capture_output=True, timeout=30)


def build(root, pids, scenario=SCENARIO, now=None, home=None, mock=""):
    """Write the world under root: root/claude (the Claude home) and root/data (the board's data directory). pids: the
    stand-in process of each live session, by its id; mock: the base URL of the demo's sources (DEMO-6), none for none.
    -> {"claude", "data", "live": [ids]}."""
    now, home = now or time.time(), home or (root if mock else config.HOME)
    with open(scenario, encoding="utf-8") as f:
        sc = json.load(f)
    claude, data = os.path.join(root, "claude"), os.path.join(root, "data")
    os.makedirs(os.path.join(claude, "sessions"), exist_ok=True)
    os.makedirs(data, exist_ok=True)
    last, feed, live = {}, [], []
    repos = sc.get("repos", {}) if mock else {}
    if mock:
        tools(root, scenario, now, mock)
    for s in sc["sessions"]:
        cwd = os.path.join(home, sc.get("home", "work"), s.get("repo") or "project")
        if s.get("live") and s.get("repo") in repos and not os.path.isdir(os.path.join(cwd, ".git")):
            clone(cwd, repos[s["repo"]].replace("{bitbucket}", mock + "/bb").replace("{gitlab}", mock + "/gl").replace("{gitea}", mock + "/gt"))
        recs, text_ts, prompt, prompt_ts = transcript(s, cwd, now, mock)
        d = project_dir(claude, cwd)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, s["id"] + ".jsonl"), "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n")
        if not s.get("live"):
            continue
        live.append(s["id"])
        turns = [when(t["at"], now) for t in s.get("turns", [])]
        reg = {"pid": pids[s["id"]], "sessionId": s["id"], "cwd": cwd, "startedAt": int(when(s["started"], now) * 1000),
               "kind": "interactive", "entrypoint": "cli", "name": s["name"], "nameSource": "user",
               "status": "busy" if s.get("state") == "busy" else "idle",
               "statusUpdatedAt": int((max(turns) if turns else now) * 1000), "updatedAt": int(now * 1000)}
        with open(os.path.join(claude, "sessions", f"{pids[s['id']]}.json"), "w", encoding="utf-8") as f:
            json.dump(reg, f)
        rc = s.get("recap")
        if rc:  # DEMO-4: the recaps come from the scenario, fresh (of the session's last words), so no model is asked
            at = when(next(t["at"] for t in reversed(s["turns"]) if "claude" in t), now)
            last[s["id"]] = {"sig": recaps.sig_of({"last_text_ts": text_ts, "last_prompt_ts": prompt_ts, "last_prompt": prompt}), "at": at, **rc}
            for e in reversed(s.get("earlier", [])):
                feed.append({"sid": s["id"], "name": s["name"], "at": when(e["at"], now), "task": rc["task"], "done": e["done"], "next": ""})
            feed.append({"sid": s["id"], "name": s["name"], "at": at, **{k: rc[k] for k in ("task", "done", "next")}})
    if sc.get("codex") and mock:
        codex_world(root, sc, home, now)
    with open(os.path.join(data, "recaps.json"), "w", encoding="utf-8") as f:
        json.dump({"last": last, "feed": sorted(feed, key=lambda x: x["at"])}, f, ensure_ascii=False)
    cfg = {"language": "en", "theme": "aurora", "autostart": False, "radar": {"check": False, "recaps": True, "model": "haiku"},
           "github": None, **(sources(mock, sc, root) if mock else {}), **({"codex": {"on": True}} if sc.get("codex") and mock else {})}  # DEMO-7: without its own gh, none (gh reads the user's GitHub)
    with open(os.path.join(data, "config.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=1)
    with open(os.path.join(root, ".mycenter-demo"), "w", encoding="utf-8") as f:  # bin/demo removes only a directory with this mark
        f.write("the MY CENTER demo's world\n")
    return {"claude": claude, "data": data, "live": live}


def codex_world(root, sc, home, now):
    """DEMO-13: Codex's side of the world: root/codex (its home) with a rollout per thread of the scenario, and the
    threads its stand-in app-server lists (root/codex/threads.json); all of them threads of its desktop app."""
    base = os.path.join(root, "codex", "sessions", "demo")
    os.makedirs(base, exist_ok=True)
    threads = []
    for t in sc["codex"]:
        cwd = os.path.join(home, sc.get("home", "work"), t.get("repo") or "project")
        start, path = when(t["started"], now), os.path.join(base, f"rollout-demo-{t['id']}.jsonl")
        iso = lambda x: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(x))  # noqa: E731
        recs = [{"timestamp": iso(start), "type": "session_meta", "payload": {"id": t["id"], "cwd": cwd, "originator": "Codex Desktop"}}]
        for turn in t["turns"]:
            at = when(turn["at"], now)
            if "you" in turn:
                recs += [{"timestamp": iso(at), "type": "event_msg", "payload": {"type": "task_started"}},
                         {"timestamp": iso(at), "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": turn["you"]}]}}]
            else:
                recs.append({"timestamp": iso(at), "type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": turn["agent"]}]}})
        if t.get("state") != "busy":
            recs.append({"timestamp": iso(when(t["turns"][-1]["at"], now)), "type": "event_msg", "payload": {"type": "task_complete"}})
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n")
        last = when(t["turns"][-1]["at"], now)
        os.utime(path, (time.time(), time.time()))
        threads.append({"id": t["id"], "name": t["name"], "cwd": cwd, "path": path, "originator": "Codex Desktop", "source": "vscode",
                        "status": {"type": "notLoaded"}, "createdAt": int(start), "updatedAt": int(last), "gitInfo": {"branch": t.get("branch")}})
    with open(os.path.join(root, "codex", "threads.json"), "w", encoding="utf-8") as f:
        json.dump(sorted(threads, key=lambda x: -x["updatedAt"]), f)


_PTY_CHILD = """import fcntl, os, sys, termios, time
os.setsid()
fd = os.open(sys.argv[1], os.O_RDWR)
fcntl.ioctl(fd, termios.TIOCSCTTY, 0)
while True:
    time.sleep(3600)
"""


def stand_in(pty=False):
    """DEMO-3: a live session's stand-in: a process in a session of its own, so the board sees it live and nothing the
    board does to it reaches a tab of the user's. With pty (POSIX) its terminal is a pseudo-terminal of the demo's own
    (p.tty; the demo keeps p.master open): the board takes it for a terminal session, and the demo's terminal driver
    (terminals.Demo) gives what the board types to the session's history. Else it has no terminal."""
    if not pty or os.name == "nt":
        return subprocess.Popen([sys.executable, "-c", "import time\nwhile True: time.sleep(3600)"], start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    master, slave = os.openpty()
    name = os.ttyname(slave)
    os.close(slave)
    p = subprocess.Popen([sys.executable, "-c", _PTY_CHILD, name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    p.tty, p.master = name, master  # type: ignore[attr-defined]
    return p


def answer_shape(x, path="", out: "dict | None" = None) -> dict:
    """DEMO-12: every key path of a JSON value with its type; a list's items share the path "[]"."""
    if out is None:
        out = {}
    out.setdefault(path, set()).add(type(x).__name__ if x is not None else "null")
    if isinstance(x, dict):
        for k, v in x.items():
            answer_shape(v, f"{path}.{k}", out)
    elif isinstance(x, list):
        for v in x:
            answer_shape(v, path + "[]", out)
    return out


def tc_live_branches(sc):
    """CI-5: the branches of the demo's live sessions, as the board gives them to the builds feed."""
    return list(dict.fromkeys(s["branch"] for s in sc["sessions"] if s.get("live") and s.get("branch")))


def tc_requests(sc):
    """DEMO-12: every request the board sends to the demo's TeamCity: the cards' chains of each branch, the builds
    feed's (as the user "you"), and the approval ("{id}": the build's, CI-10)."""
    from mycenter.board.demo_cli import conf_id
    from mycenter.sessions import links
    from mycenter.sources.ci import teamcity
    t = sc["teamcity"]
    confs = sorted({conf_id(t["project"], b["name"]) for ch in t["builds"].values() for b in ch})
    approve = [("approve", teamcity.path_approve("{id}"))] if any(b.get("approve") for ch in t["builds"].values() for b in ch) else []
    if any(b.get("status") == "FAILURE" for ch in t["builds"].values() for b in ch):  # CI-11: a failed build's ({failed})
        approve = [("fix", teamcity.path_problems("{failed}")), ("fix", teamcity.path_tests("{failed}")),
                   ("fix", teamcity.LOG_REQUEST)] + approve
    return ([("chains", links.tc_builds_path(b)) for b in t["builds"]] +
            [("builds", p) for p in teamcity.ADAPTER.requests({}, tc_live_branches(sc), confs, me="you")] + approve)


def gh_live_repos(sc):
    """CI-5: (GitHub "owner/name", branch) of the demo's live sessions in the repository of its Actions, as the board
    gives them to the builds feed (the other repositories have no runs in the demo)."""
    a = sc.get("actions") or {}
    url = sc.get("repos", {})
    return list(dict.fromkeys((a["repo"], s["branch"]) for s in sc["sessions"] if s.get("live") and s.get("branch")
                              and a.get("repo") and url.get(s.get("repo"), "").rstrip("/").removesuffix(".git").endswith("/" + a["repo"])))


def gh_requests(sc):
    """DEMO-12: every request the board sends to the demo's GitHub Actions (as the user "you"), Fix it's ("{run}": a failed
    run's, "{job}": its failed job's, CI-11) and the approval ("{id}": a waiting run's, CI-10)."""
    from mycenter.sources.ci import github  # its own requests(): it also takes repositories, a default branch, waiting runs
    a = sc.get("actions") or {}
    if not a:
        return []
    confs = sorted({f"{a['repo']}/{r['workflow']}" for ch in a["runs"].values() for r in ch})
    waits = any(r.get("status") == "waiting" for ch in a["runs"].values() for r in ch)
    reqs = github.GitHubActions().requests({}, [], confs, me="you", repos=gh_live_repos(sc), default=a.get("default", "main"),
                                   waiting=[f"{a['repo']}/{{id}}"] if waits else [])
    failed = any(r.get("conclusion") == "failure" for ch in a["runs"].values() for r in ch)
    fix = [("fix", github.path_jobs(a["repo"], "{run}")), ("fix", github.path_annotations(a["repo"], "{job}")),
           ("fix", github.path_job_log(a["repo"], "{job}"))] if failed else []  # CI-11: a failed run ({run}), its failed job
    return [("builds", p) for p in reqs] + fix + ([("approve", github.path_pending(a["repo"], "{id}"))] if waits else [])


def gl_live_projects(sc):
    """CI-5: (GitLab project path, branch) of the demo's live sessions in the project of its pipelines, as the board gives
    them to the builds feed."""
    g = sc.get("gitlab") or {}
    url = sc.get("repos", {})
    return list(dict.fromkeys((g["project"], s["branch"]) for s in sc["sessions"] if s.get("live") and s.get("branch")
                              and g.get("project") and url.get(s.get("repo"), "").removesuffix(".git").endswith("/" + g["project"])))


def gl_requests(sc):
    """DEMO-12: every request the board sends to the demo's GitLab (as the user "you"), Fix it's ("{pipeline}": a failed
    pipeline's, "{job}": its failed job's, CI-11) and the play of a manual job ("{job}", CI-10)."""
    from mycenter.sources.ci import gitlab
    g = sc.get("gitlab") or {}
    if not g:
        return []
    pipes = [p for ch in g["pipelines"].values() for p in ch]
    manual = [f"{g['project']}/{{pipeline}}"] if any(p.get("status") == "manual" for p in pipes) else []
    reqs = gitlab.GitLabCI().requests({}, [], me="you", repos=gl_live_projects(sc), default=g.get("default", "main"), manual=manual)
    fix = [("fix", gitlab.path_jobs(g["project"], "{pipeline}", "failed")), ("fix", gitlab.path_test_report(g["project"], "{pipeline}")),
           ("fix", gitlab.path_trace(g["project"], "{job}"))] if any(p.get("status") == "failed" for p in pipes) else []
    return [("builds", p) for p in reqs] + fix + ([("approve", gitlab.path_play(g["project"], "{job}"))] if manual else [])


def gl_mr_requests(sc):
    """DEMO-12: every request the board sends for the demo's GitLab merge requests (as "you"): the two searches, a merge
    request of mine ("{pid}": its project's id, "{iid}": its number) and its discussions, and a session's branch."""
    from mycenter.sources import objects
    g = sc.get("gitlab") or {}
    mine = [m for m in g.get("mrs") or [] if m["author"] == "you"]
    if not mine:
        return []
    return [("prs", objects.gl_mrs("author", "you")), ("prs", objects.gl_mrs("reviewer", "you")),
            ("prs", objects.gl_mr("{pid}", "{iid}")), ("prs", objects.gl_discussions("{pid}", "{iid}")),
            ("links", objects.gl_branch_mrs(g["project"], mine[0]["branch"]))]


def jk_live_branches(sc):
    """CI-5: the branches of the demo's live sessions (Jenkins knows no repository: a job's branches by name)."""
    return tc_live_branches(sc)


def jk_requests(sc):
    """DEMO-12: every request the board sends to the demo's Jenkins (as "you"): its jobs, the branches of my sessions
    it has and its shared ones, the inputs of a running build ("{build}": its URL path), Fix it's ("{failed}": a failed
    build's URL path, CI-11) and the answer to an input (CI-10)."""
    from mycenter.sources.ci import jenkins as jk
    j = sc.get("jenkins") or {}
    if not j:
        return []
    live = jk_live_branches(sc)
    shared = {name: sorted(b for b in x.get("branches", {}) if b in jk.SHARED) for name, x in j["jobs"].items() if x.get("multibranch")}
    mine = sorted({b for x in j["jobs"].values() for b in x.get("branches", {}) if b in live})
    builds = [b for x in j["jobs"].values() for ch in (x.get("branches") or {"": x.get("builds", [])}).values() for b in ch]
    running = ["{build}"] if any(b.get("building") for b in builds) else []
    reqs = jk.Jenkins().requests({}, mine, sorted(j["jobs"]), me="you", shared=shared, running=running)
    fix = [("fix", jk.path_stages("{failed}")), ("fix", jk.path_tests("{failed}")), ("fix", jk.path_log("{failed}"))] \
        if any(b.get("result") in ("FAILURE", "UNSTABLE") for b in builds) else []
    answer = [("approve", jk.path_proceed("{build}", "{input}"))] if any(b.get("input") for b in builds) else []
    return [("builds", p) for p in reqs] + fix + answer


def gl_list_requests(sc):
    """DEMO-12 (#214): what the demo's GitLab list asks: its issues by GitLab's own filters, and an issue's notes
    ("{pid}": its project's id, "{iid}": the issue's number)."""
    import urllib.parse
    from mycenter.sources import lists
    g = sc.get("gitlab") or {}
    if not g.get("issues"):
        return []
    path, q = lists.gl_query("project=" + g["project"] + "&labels=incident")
    return [("lists", path + "?" + urllib.parse.urlencode({**q, "per_page": 30})),
            ("lists", "/api/v4/projects/{pid}/issues/{iid}/notes?sort=desc&order_by=created_at&per_page=10")]


def gt_live_repos(sc):
    """CI-5: (Gitea repository, branch) of the demo's live sessions in the repository of its Actions runs (#223)."""
    a = (sc.get("gitea") or {}).get("actions") or {}
    url = sc.get("repos", {})
    return list(dict.fromkeys((a["repo"], s["branch"]) for s in sc["sessions"] if s.get("live") and s.get("branch")
                              and a.get("repo") and url.get(s.get("repo"), "").removesuffix(".git").endswith("/" + a["repo"])))


def gt_ci_requests(sc):
    """DEMO-12: every request the board sends to the demo's Gitea for its Actions (as "you"), and Fix it's ("{run}": a
    failed run's id, "{job}": its failed job's, CI-11)."""
    from mycenter.sources.ci import gitea
    a = (sc.get("gitea") or {}).get("actions") or {}
    if not a:
        return []
    confs = sorted({f"{a['repo']}/{r['workflow']}" for r in a["runs"] if r["actor"] == "you" or any(r["branch"] == b for _, b in gt_live_repos(sc))})
    reqs = gitea.GiteaActions().requests({}, [], confs=confs, me="you", repos=gt_live_repos(sc), default=a.get("default", "main"))
    fix = [("fix", gitea.path_jobs(a["repo"], "{run}")), ("fix", gitea.path_job_log(a["repo"], "{job}"))] \
        if any(r.get("conclusion") == "failure" for r in a["runs"]) else []
    return [("builds", p) for p in reqs] + fix
