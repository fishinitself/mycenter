"""The settings: the page's settings, their checks, Claude's config tools, the first setup."""
from .. import agents
import os, re, subprocess, sys, time
from ..sessions import actions, workspace
from ..rules import attention
from ..sources import choices, feed, linear, lists, mail, prs, slack, tasks
from ..settings import confgate, config, i18n, reference
from ..services import connections
from . import base, views


def settings_test(kind, conf):
    """A source's check (Settings' "Check", mcconfig.py test). One that passes asks the feeds to poll now: an error a
    feed met before the source was fixed (a secret stored meanwhile) does not stay until its next poll."""
    try:
        conf = confgate.unmask_item(kind, conf) if isinstance(conf, dict) else conf  # SEC-6: the page holds *** for a secret
    except confgate.Refused as e:
        return {"ok": False, "detail": str(e)}
    r = _settings_test(kind, conf)
    if r.get("ok") and kind not in ("list", "dir"):
        feed.refresh_all()
    return r


def teams_auth(what, conf, lang="en"):
    """TEAMS-2: sign in to Teams with the values of Settings (not necessarily saved), its state, or sign out. Off by
    TEAMS-7, Sign in raises the reason (a UserError, said in the page's language)."""
    from . import teamsauth
    try:
        conf = confgate.unmask_item("teams", conf) if isinstance(conf, dict) else {}
    except confgate.Refused as e:
        return {"ok": False, "error": str(e)}
    try:
        if what == "signin":
            return teamsauth.start(conf)
        if what == "signout":
            return teamsauth.sign_out(conf)
        return teamsauth.status(conf, lang)
    except ValueError as e:
        return {"ok": False, "error": str(e)}


def _settings_test(kind, conf):
    """Check an integration with the values from the settings window (not necessarily saved)."""
    c = connections.get(kind)
    if c:
        return c.test(conf)
    try:
        if kind == "list":  # what each query of a list finds now (the import also starts its feed)
            res = lists.preview(conf)
            if not res:
                return {"ok": False, "detail": "no query"}
            parts = [f"{k}: {v['error']}" if "error" in v else f"{k}: {v['count']}" + (" — " + "; ".join(v["titles"][:3]) if v["titles"] else "") for k, v in res.items()]
            return {"ok": all("error" not in v for v in res.values()), "detail": " · ".join(parts)[:600]}
        if kind == "dir":
            d = os.path.expanduser(conf.get("path") or "")
            return {"ok": os.path.isdir(d), "detail": d}
    except Exception as e:
        return {"ok": False, "detail": (e.render("en") if isinstance(e, i18n.UserError) else str(e))[:200]}
    return {"ok": False, "detail": "unknown check"}


def _plugin_installed():
    """The plugin is installed in Claude Code, so /mycenter:configure exists."""
    cache = os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "plugins", "cache")
    import glob
    return bool(glob.glob(os.path.join(cache, "*", "mycenter", "*", "skills", "configure", "SKILL.md")))


def configure_session(text, context, lang, onboard=False):
    """Start a session that configures the board (CX-12: with the agent agents.setup() names): the configure skill, the user's request and where on the page
    it was asked from. It works in the board's data folder (CFG-13): the plugin's folder is a new one with every
    version, and Claude would ask to trust each."""
    want = " ".join(text.split()) or {"ru": "помоги настроить доску", "en": "help me set up the board"}.get(lang, "help me set up the board")
    ctx = f"\n\nContext from the board: {context}" if context else ""
    default_home = os.path.join(os.path.expanduser("~"), ".mycenter")
    if base.PORT != 7777 or os.path.realpath(config.DATA) != os.path.realpath(default_home):  # not the default board: say which
        ctx += f"\n\nThis board is not the default one: start every mcconfig.py command with --port {base.PORT} --home {config.DATA}"
    agent = agents.setup()  # CX-12: Codex when it is the agent for new work and its plugin with the config guard is in
    if agent is agents.claude and _plugin_installed():
        prompt = f"/mycenter:{'onboard' if onboard else 'configure'} {want}{ctx}"
    else:  # a board run from a clone, or another agent: the same instructions, read from the file
        root = agent.plugin_root() or base.ROOT
        skill = os.path.join(root, "skills", "onboard" if onboard else "configure", "SKILL.md")
        prompt = (f"Read {skill} and follow it to configure the MY CENTER board; in it, ${{CLAUDE_PLUGIN_ROOT}} is {root} "
                  f"and $ARGUMENTS is the request below.\n\nRequest: {want}{ctx}")
    model = config.get().get("configure_model") if agent is agents.claude else None  # CFG-11: Claude's model names
    config.private_dir(config.DATA)
    sid = agent.launch(config.DATA, name=actions.session_name("MY CENTER: " + want), prompt=prompt, model=model or None)
    if sid:  # the card says it is the board's own setup session
        actions.update_state(lambda st: st.setdefault("config_sessions", []).append(sid) if sid not in st.get("config_sessions", []) else None)
    return sid


CONFIG_CMDS = ("/mycenter:configure", "/mycenter:onboard")


def is_config_session(e, st):
    """A session that sets the board up: started from the board for that, or by /mycenter:configure or :onboard."""
    return (e.get("id") in (st.get("config_sessions") or []) or (e.get("first_cmd") or "") in CONFIG_CMDS
            or any(c in (e.get("first_prompt") or "")[:200] for c in CONFIG_CMDS)
            or "/skills/configure/SKILL.md" in (e.get("first_prompt") or "")[:300] or "/skills/onboard/SKILL.md" in (e.get("first_prompt") or "")[:300])


GITLAB_PATH = re.compile(r"/-/(?:merge_requests|pipelines|jobs|tree|blob|commit|issues)\b")


def discover():
    """What this machine and the past sessions (Claude's; Codex's folders, CX-20) say about the user's work, for a first setup: repositories and
    where they live, issue key prefixes, the hosts of Jira, Bitbucket, TeamCity, GitLab, Jenkins and GitHub seen in links and
    remotes, the tools
    installed, and what the config has already. Addresses and counts only, no secrets."""
    import collections, shutil
    from urllib.parse import urlsplit
    home = os.path.expanduser("~")

    git_root = workspace.git_root

    repos, prefixes, hosts = collections.Counter(), collections.Counter(), {"jira": collections.Counter(), "bitbucket": collections.Counter(),
                                                                             "teamcity": collections.Counter(), "github": collections.Counter(),
                                                                             "gitlab": collections.Counter(), "jenkins": collections.Counter(),
                                                                             "gitea": collections.Counter()}
    url_rx = re.compile(r"https?://[^\s)\]>\"'`]+")
    roots_seen = {}
    for e in list(base.INDEX.entries.values()):
        if e.cwd and os.path.isdir(e.cwd):
            r = roots_seen.get(e.cwd) or roots_seen.setdefault(e.cwd, git_root(e.cwd))
            if r:
                repos[r] += 1
        for k in e.keys or []:
            prefixes[k.split("-")[0]] += 1
        for u in list(e.prs or []) + url_rx.findall(e.search or ""):
            p = urlsplit(u)
            host, path = p.netloc.lower(), p.path
            if not host:
                continue
            if host == "github.com":
                org = path.strip("/").split("/")[0]
                if org:
                    hosts["github"][org] += 1
            elif "/browse/" in path or "/rest/api/2" in path or "/secure/" in path:
                hosts["jira"][f"{p.scheme}://{host}"] += 1
            elif "/projects/" in path and "/repos/" in path or "/scm/" in path:
                hosts["bitbucket"][f"{p.scheme}://{host}"] += 1
            elif "/buildConfiguration/" in path or "/viewLog.html" in path or "/viewType.html" in path:
                hosts["teamcity"][f"{p.scheme}://{host}"] += 1
            elif re.search(r"/job/[^/]+/(?:\d+/|lastBuild|job/)", path) or host.startswith("jenkins.") or host.startswith("ci."):
                hosts["jenkins"][f"{p.scheme}://{host}"] += 1
            elif host in ("codeberg.org", "gitea.com") or host.startswith(("gitea.", "forgejo.")) or re.search(r"/src/branch/", path):
                hosts["gitea"][f"{p.scheme}://{host}"] += 1
            elif GITLAB_PATH.search(path) or host == "gitlab.com" or host.startswith("gitlab."):
                hosts["gitlab"][f"{p.scheme}://{host}"] += 1
    from ..sessions import codexlog
    for cwd, n in codexlog.past_folders(connections.codex.home()).items():  # CX-20: Codex's past threads too
        if os.path.isdir(cwd):
            r = roots_seen.get(cwd) or roots_seen.setdefault(cwd, git_root(cwd))
            if r:
                repos[r] += n
    for other in ("bitbucket", "teamcity"):  # a host is one kind: the one it is seen as most
        for u, n in list(hosts["jira"].items()):
            if hosts[other][u] >= n:
                del hosts["jira"][u]
    parents = collections.Counter()
    for r, n in repos.items():
        parents[os.path.dirname(r)] += n
    short = lambda x: x.replace(home, "~", 1)

    def run(cmd):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)  # a hint for a first setup: not worth a long wait
            return r.returncode, (r.stdout + r.stderr).strip()
        except (OSError, subprocess.TimeoutExpired):
            return None, ""

    gh = shutil.which("gh")
    gh_user = None
    if gh:
        code, out = run([gh, "auth", "status"])
        m = re.search(r"account (\S+)|as (\S+)", out)
        gh_user = (m[1] or m[2]) if code == 0 and m else None
    # CI-13: the git emails of my repositories (the global one first), for a CI connection's me_emails
    emails = collections.Counter()
    git = shutil.which("git")
    if git:
        code, out = run([git, "config", "--global", "user.email"])
        if code == 0 and out:
            emails[out.strip().lower()] += 1000
        for r, _ in repos.most_common(10):
            code, out = run([git, "-C", r, "config", "user.email"])
            if code == 0 and out:
                emails[out.strip().lower()] += 1
            code, out = run([git, "-C", r, "remote", "get-url", "origin"])  # CI-13: a GitLab the repositories live on
            m = re.match(r"(?:https?://|ssh://)?(?:[^@/]+@)?(gitlab[^:/]*)[:/]", out or "") if code == 0 else None
            if m:
                hosts["gitlab"]["https://" + m[1].lower()] += 1
    cfg = config.user_config()
    return {
        "sessions": len(base.INDEX.entries),
        "repositories": [{"path": short(r), "sessions": n} for r, n in repos.most_common(20)],
        "repository_parents": [{"path": short(d), "sessions": n} for d, n in parents.most_common(6)],
        "issue_key_prefixes": [{"prefix": k, "sessions": n} for k, n in prefixes.most_common(12)],
        "seen_hosts": {k: [{"url": u, "mentions": n} for u, n in c.most_common(5)] for k, c in hosts.items() if c and k != "github"},
        "github_orgs": [{"org": o, "mentions": n} for o, n in hosts["github"].most_common(5)],
        "git_emails": [m for m, _ in emails.most_common(5)],
        "tools": {"gh": bool(gh), "gh_logged_in_as": gh_user, "teamcity_cli": bool(shutil.which("teamcity")), "glab": bool(shutil.which("glab")), "tea": bool(shutil.which("tea")), "tmux": bool(shutil.which("tmux")),
                  "iterm": os.path.isdir("/Applications/iTerm.app"), "claude_app": os.path.isdir("/Applications/Claude.app"),
                  "codex": bool(connections.codex.exe()), "codex_app": os.path.isdir("/Applications/ChatGPT.app") or os.path.isdir("/Applications/Codex.app"),
                  "platform": sys.platform},
        "configured": {k: bool(config.sources(k)) for k in config.SOURCE_KINDS} | {"roots": cfg.get("roots"), "key_prefixes": cfg.get("key_prefixes")},
    }


def offered():
    """AG-9 (#462): the models and efforts a card's menu offers for a Claude session: the user's lists (`models`,
    `efforts`) when they set them, else Claude's own (its main models, its default model's efforts); {} keeps the
    built-in ones."""
    try:
        own = config.user_config()
    except config.Unreadable:
        return {}
    cat = agents.claude.catalog()
    if not cat:
        return {}
    out = {}
    if "models" not in own:
        out["models"] = [m["value"] for m in cat["models"] if m["main"]]
    if "efforts" not in own and cat.get("efforts"):
        out["efforts"] = cat["efforts"]
    return out


def sessions_info():
    """For Settings → Agents and sessions: where sessions can open on this machine, and the built-in starter prompt."""
    import shutil
    from .. import agents
    mac = sys.platform == "darwin"
    terms = {"iterm": mac and os.path.isdir("/Applications/iTerm.app"), "terminal": mac, "tmux": bool(shutil.which("tmux"))}
    # AG-6 (#299): per agent, the places its sessions can open on this machine (its own app, the board's terminals)
    per = {a.name: {"open_in": a.open_in(), "places": {p: (a.app_installed() if p == "app" else terms.get(p, False)) for p in a.places}}
           for a in agents.AGENTS.values()}
    per["codex"]["own_model"] = agents.codex.own_model()  # #445: offered in Codex's model list, as Claude's list offers its own
    for a in agents.AGENTS.values():  # AG-9 (#462): each agent's own models and their efforts, as it tells them
        per[a.name]["catalog"] = a.catalog()
    return {"open_in": per["claude"]["places"], "agents": per, "builtin_prompt": i18n.TASK_PROMPT}


# SRC-12: the kinds of source as their items name them (a mail source's items say "mail")
TEXT_SRC = {"exchange": "mail", "gmail": "mail", "jira": "jira", "github": "github", "gitlab": "gitlab", "gitea": "gitea",
            "bitbucket": "bitbucket", "slack": "slack", "linear": "linear", "teams": "teams"}


def text_to_info():
    """SRC-12 (#280), for Settings → Sources (behind the token, POST): the sources set up, by the name their rule takes,
    and the organization of the Claude Code account signed in now (None when none can be read)."""
    from ..agents import textgate
    c = config.get()
    srcs = sorted({TEXT_SRC[k] for k in config.SOURCE_KINDS if k in TEXT_SRC and config.sources(k, c)} | set(c.get("text_to") or {}))
    return {"sources": [{"src": s, "name": textgate.NAMES.get(s, s)} for s in srcs], "account": textgate.claude_account()}


EXAMPLE_ISSUE = {"key": "ABC-123", "summary": "Retry the payment call on a timeout", "url": "https://jira.example.com/browse/ABC-123",
                 "type": "Bug", "status": "In Progress", "components": ["payments"],
                 "description": "Payments fail when the bank answers slowly. Retry once after a timeout."}


def workspace_info():
    """For Settings → Where to work: the project folders with how many repositories each holds, and the folders the
    board knows per issue key prefix (set in the config, or learned from the user's choices)."""
    roots = []
    for r in config.get()["roots"]:
        p = os.path.expanduser(r)
        try:
            n = sum(1 for d in os.listdir(p) if os.path.isdir(os.path.join(p, d, ".git"))) if os.path.isdir(p) else None
        except OSError:
            n = None
        roots.append({"path": r, "repos": n})
    st = actions.load_state()
    set_by_user = config.get()["dir_by_prefix"] or {}
    remembered = [{"prefix": k, "dir": v, "how": "set"} for k, v in sorted(set_by_user.items())]
    for k in sorted(set(st.get("dirs_by_prefix", {})) | set(st.get("dir_by_prefix", {}))):
        d = actions.prefix_dir(k, st) if k not in set_by_user else None
        if d:
            remembered.append({"prefix": k, "dir": d.replace(os.path.expanduser("~"), "~", 1), "how": "learned"})
    return {"roots": roots, "remembered": remembered}


def do_patch(patch, why, base=None):
    """A change from Claude (mcconfig patch, the config tools): checked, kept in the history, read by the sources now."""
    r = confgate.patch(patch, why or "", base=base)
    saved = time.time()  # CFG-22: a read that begins after this one uses the change
    feed.refresh_all()  # take the change into account now, not at the next poll
    return {**r, "saved_at": saved}


def test_kinds():
    """What a connection check knows (mcconfig test, the source_test tool): the connections, a list, a folder."""
    return sorted(connections.KINDS) + ["list", "dir"]


def do_test(kind, instance=None, index=None):
    """The check of a source's saved connections, each named: the one asked for (its id, URL, user or name), else all of
    them: one that fails is never hidden behind another (#102)."""
    hit = config.instances(kind, instance)
    if index is not None:
        hit = hit[int(index):][:1]
    if not hit:
        there = ", ".join(i for i, _ in config.instances(kind))
        return {"ok": False, "detail": f"no switched-on {kind} source" + (f" {instance}" if instance else "") + (f"; there are: {there}" if there else "")}
    got = [{"instance": i, **settings_test(kind, c)} for i, c in hit]
    if len(got) == 1:
        return got[0]
    return {"ok": all(r.get("ok") for r in got), "detail": " · ".join(f"{r['instance']}: {r.get('detail') or ''}" for r in got), "instances": got}


EXPLAINERS = {  # why an item is where it is, per source (mcconfig explain-*, the board_explain tool)
    "pr": lambda q, n: prs.explain(q, n), "jira": lambda q, n: lists.explain(q, n),  # Jira news is the "Jira" list
    "issue": lambda q, n: lists.explain(q, n),  # GitHub issues is the "GitHub" list
    "slack": lambda q, n: slack.explain(q, n), "linear": lambda q, n: linear.explain(q, n),
    "list": lambda q, n: lists.explain(q, n), "mail": lambda q, n: mail.explain(q, n)}


def do_explain(source, text, limit=10):
    return {source: EXPLAINERS[source](text or "", int(limit or 10))}


def do_undo(hid, whole=False):
    """CFG-20: undo takes back one change; rollback (whole), the whole config as it was before it."""
    r = confgate.rollback(hid) if whole else confgate.undo(hid)
    feed.refresh_all()
    return r


def cc_call(p, b):
    """The config tools for Claude (/api/cc/...): the config with secrets hidden, a checked change kept in history,
    connection tests, why a mail is where it is, what the sources report, undo."""
    if p == "config":
        cfg = config.user_config()
        return {"version": confgate.version(cfg), "path": config.PATH, "config": confgate.redact(cfg), "problems": confgate.validate(cfg)}
    if p == "patch":
        return do_patch(b.get("patch"), b.get("why") or "", base=b.get("base"))
    if p == "tool":  # #112: a config tool by name, as the sessions' MCP tools call it (mcconfig tool)
        from . import cfgtools
        return cfgtools.call(b.get("name") or "", b.get("args") or {})
    if p == "validate":
        return {"problems": confgate.validate()}
    if p == "preview-attention":  # what candidate attention rules would move, before they are written
        return {"changes": attention.preview(b.get("rules"))}
    if p == "preview-list":  # where a list's items would go under candidate rules: {title, rules}; only those that move
        title = (b.get("title") or "").strip()
        saved = next((x for x in lists.lists() if x["title"].strip() == title), {"title": title})
        r = lists.placement(saved, b.get("rules"))
        return {**r, "items": [x for x in r.get("items") or [] if x["from"] != x["to"]]} if r["state"] == "ok" else r
    if p in ("preview-group", "preview-query"):  # CFG-23: what a draft finds now, as Settings checks it; nothing saved
        d = b.get("draft")
        if not isinstance(d, dict):
            return {"error": "the draft must be a JSON object"}
        try:
            if p == "preview-group":
                return tasks.preview(d)
            found = lists.preview(d)
            return {"found": found} if found else {"error": "the list has no query"}
        except Exception as e:
            return {"error": (e.render("en") if isinstance(e, i18n.UserError) else config.err_text(e))[:300]}
    if p == "preview":  # CFG-25: what a change would do on the board, nothing saved
        from . import preview
        return preview.board_diff(b.get("patch"))
    if p == "discover":
        return discover()
    if p == "choices":  # criteria the user already set up in the sources (filters, boards, labels...), to pick from
        return choices.choices(b.get("source") or None)
    if p == "test":
        return do_test(b.get("kind"), b.get("instance") or b.get("url"), b.get("index"))
    if p == "explain":
        src = next((k for k in EXPLAINERS if k in b and k != "mail"), "mail")
        return do_explain(src, b.get(src) or "", b.get("limit"))
    if p == "status":
        names = {k: [i for i, _ in config.instances(k)] for k in config.SOURCE_KINDS}
        return {**feed.status(b.get("since")), "instances": {k: v for k, v in names.items() if v}}
    if p == "schema":  # the reference: the index of sections, or one section (docs/rules.md CFG-5)
        return schema(b.get("section"))
    if p == "history":
        return {"history": confgate.history(int(b.get("limit") or 20))}
    if p == "session":  # a Claude session that configures the board, started from the page with its context
        return {"sid": configure_session(b.get("text") or "", b.get("context") or "", b.get("lang") or "en", bool(b.get("onboard")))}
    if p in ("undo", "rollback"):  # CFG-20: undo takes back one change; rollback, the whole config as it was before it
        return do_undo(b.get("id"), whole=p == "rollback")
    return None


def settings_view():
    """Everything the settings page shows: the config, its defaults and what the board found."""
    user = config.user_config()
    from mycenter.board import update
    # SEC-6: the page reads this with no token, so secrets come hidden, as Claude gets them
    return {"config": confgate.redact(confgate.convert(user)), "version": confgate.version(), "path": config.PATH, "board": update.info(),
            "defaults": {**config.DEFAULTS, "workspace": workspace.DEFAULTS},
            "workspace_info": workspace_info(), "sessions_info": sessions_info(), "task_sources": tasks.available(),
            "task_shows": tasks.SHOWS,
            # SRC-13: the sources a list can read, from their registry: the page names no source of its own
            "list_sources": [{"name": n, "label": x.label, "asks": list(x.asks), "connected": bool(x.connected())} for n, x in lists.REGISTRY.items()],
            "attention": {"rules": attention.rules(user), "states": attention.STATES}, "mail_robots": mail.DEFAULT_ROBOTS}


def schema(name):
    """What the board knows about its settings: without a section the index of sections, else that section's entries."""
    if not name:
        return {"sections": reference.index(), "next": "mcconfig.py schema SECTION"}
    got = reference.section(name)
    if not got:
        raise confgate.Refused(f"no such settings section: {name} (mcconfig.py schema lists them)")
    return {"section": name, "entries": got}


def lists_placement(b):
    """The rules editor: where the list's items go under the rules being edited."""
    r = lists.placement(b.get("list") or {}, b.get("rules"), draft=bool(b.get("draft")))
    if r.get("feed"):
        r["feed"] = views.feed_out("lists", r["feed"])  # exactly as /api/feed/lists gives it
    return r


def save_settings(b):
    """Save the settings page's config; every source polls with it now."""
    cfg = b.get("config")
    if not isinstance(cfg, dict):
        raise i18n.UserError("bad_config", error="not a JSON object")
    try:
        cfg = confgate.restore(cfg, config.user_config())  # SEC-6: what the page got as *** keeps its saved value
        r = confgate.save(cfg, "settings", b.get("why") or "", base=b.get("base"))
    except confgate.Conflict:
        raise i18n.UserError("config_changed")
    except confgate.Refused as e:
        raise i18n.UserError("bad_config", error=str(e))
    feed.refresh_all()  # every source polls with the new settings now, not at its next interval
    return {"ok": True, "version": r["version"]}


def set_agent(name):
    """AG-8 (#427): the agent for new work, from the switch in the sessions' header; the user's click on the page."""
    from .. import agents
    if name not in agents.AGENTS:
        raise i18n.UserError("bad_config", error=f"no agent {name!r}")
    try:
        confgate.patch({"agent": name}, "the agent for new work, from the sessions' header", who="settings")
    except confgate.Refused as e:
        raise i18n.UserError("bad_config", error=str(e))
    return {"ok": True, "agent": agents.default().name}


def example_prompt(b, lang):
    """The starter prompt for an example issue, for Settings → Agents and sessions."""
    lines = b.get("lines") if isinstance(b.get("lines"), list) else None
    try:
        text = actions.task_prompt(EXAMPLE_ISSUE, ["the retry must not charge twice"], lang, lines=lines or i18n.TASK_PROMPT[lang])
    except (KeyError, IndexError, ValueError) as ex:
        return {"error": f"unknown placeholder or brace: {ex}"}
    return {"text": text}
