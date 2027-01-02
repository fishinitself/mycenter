"""Work for a session (W-1): Ask Claude into the session picked, a new session for an issue, a PR or a task."""
from .. import agents
from ..agents import textgate
import os, re, time, uuid
from ..sessions import actions, assignments, core, fit, links, ops, places, workspace
from ..services import issuekeys
from ..sources import feed, lists, objects, prs
from ..settings import i18n
from . import base, repos, views


def start_task(item, lang):
    """A session for a GitHub or Linear task from the Tasks window. GitHub: in the repository's clone, in a working
    copy and branch as Settings → Where to work says. Linear: in the folder remembered for its team. Else None (the
    page asks for a folder)."""
    text = i18n.task_start(lang, item)
    name = actions.session_name(f"{item.get('key')} {item.get('summary') or ''}")
    cwd, slug = None, item.get("slug") or (item.get("key") or "").replace("#", "-")
    if item.get("src") == "github":  # its place with a worktree of the repository's clone, or the clone (S-4)
        clone = repos.clone_of(item.get("repo"))
        if clone:
            cwd = repos.work_dir(key=slug, clone=clone, host="gh")
    elif item.get("src") == "linear":  # the folder remembered for its team, as the place's repository when it is one
        d = actions.prefix_dir(item["key"].split("-")[0])
        if d:
            cwd = repos.work_dir(key=slug, clone=d)
    if not cwd:
        return {"result": "choose_dir", "text": text, "name": name, "key": slug}
    ag = new_agent(item)
    sid = ag.launch(cwd, name=name, prompt=text)
    textgate.mark(sid, item)
    return in_app(text, ag) if ag.in_app() else {"result": "created", "sid": sid}


def _also(also, place, main_clone, key, lang):
    """S-9: the other objects of a new session (pull requests by their board key, issues by theirs): a line each for
    its task, and in its place the repository of a pull request it does not hold yet (S-6). -> (text, prs, keys)"""
    if not also:
        return "", [], []
    snap = prs.snapshot()
    by_key = {p["key"]: p for p in snap["mine"] + snap["reviews"]}
    lines, pr_keys, keys = [], [], []
    for k in dict.fromkeys(x.strip() for x in also if x and x.strip()):
        if k in by_key:
            p = by_key[k]
            lines.append(f"- {p['url']} ({p['repo']}#{p['id']} {p['title']}; {p.get('branch') or '?'})")
            pr_keys.append(k)
            clone = repos.find_clone(p)
            if place and clone and os.path.realpath(clone) != os.path.realpath(main_clone or ""):
                places.add_repo(place, clone, key, p.get("branch"), HOSTS.get(p.get("src"), "bb"))
        elif k != key:
            it = actions.jira_issue(k)
            lines.append(f"- {it['key']} {it.get('summary') or ''} ({it.get('url') or ''})")
            keys.append(it["key"])
    return (i18n.ALSO.get(i18n.lang_of(lang)) or i18n.ALSO["en"]) + "\n" + "\n".join(lines) if lines else "", pr_keys, keys


def new_agent(about):
    """SRC-12: the agent of a new session with an item's text: the agent for new work, else one its source allows."""
    a = textgate.pick(agents.default(), about, agents.AGENTS.values())
    if a is None:
        no = textgate.why_not(agents.default().name, about) or ("agent_cannot", {"agent": agents.default().label})
        raise i18n.UserError(no[0], **no[1])
    return a


def create_issue_session(key, mode, cwd_in, extra, model, effort, lang, also=None, about=None):
    """A new session for an issue (S-4): in its place, with the repository its facts point to ("place"; "worktree" as
    before), in the project they point to as it is ("project"; "clone"), or in a folder of the user's ("other")."""
    ops.step("jira")
    issue, w = repos.issue_where(key)  # SPD-3: as the dialog showed it, not looked up again
    cwd, clone = None, None
    place = None
    if mode in ("place", "worktree"):
        place = places.make(key=issue["key"])
        project = w["project"]  # #855: the clone the facts point to, also for an old place that is a repository itself
        clone = project if project and os.path.isdir(os.path.join(project, ".git")) else None
        cwd = places.add_repo(place, clone, issue["key"], w["branch"]) if clone else place
        mode = "worktree"  # the prefix remembers the repository, not the place
    elif mode in ("project", "clone"):
        cwd = w["project"]
        mode = "clone"
    else:
        cwd = os.path.expanduser((cwd_in or "").strip())
    if not cwd:
        raise i18n.UserError("need_dir")
    prompt = actions.task_prompt(issue, base.task_notes(issue["key"]), lang)
    more, also_prs, also_keys = _also(also, place, clone, issue["key"], lang)
    if more:
        prompt += "\n\n" + more
    if (extra or "").strip():
        prompt += "\n\n" + extra.strip()
    ag = new_agent(about) if about else agents.default()
    sid = ag.launch(cwd, name=actions.session_name(f"{issue['key']} {issue['summary']}"), prompt=prompt, model=model, effort=effort,
                    color=actions.pick_color(base.used_colors(), prefer=base.task_color(issue["key"])))
    textgate.mark(sid, about)

    def remember(st):
        d = clone if mode == "worktree" else cwd
        if d:  # a place without a repository leaves nothing to remember for the prefix
            actions.remember_prefix_dir(st, issue["key"].split("-")[0], d)
        if sid:  # None in the Claude app: the session is found by the key in its prompt
            for k in [issue["key"], *also_keys]:  # it works on every one of its objects (S-9, M-1, W-5)
                st.setdefault("tasks", {}).setdefault(k, []).append(sid)
            for k in also_prs:
                st.setdefault("pr_sessions", {}).setdefault(k, []).append(sid)
    actions.update_state(remember)
    return sid


def in_app(text, agent=None):
    """A session opened in its agent's app: the page copies the text for Claude's app (Codex's puts it in its input box
    itself, CX-9) and says which app."""
    a = agent or agents.default()
    return {"result": "in_app", "text": text, **({"agent": a.name} if a is not agents.claude else {})}


def _pick(sessions, sid):
    """The session the user picked for an item (W-1): one of its sessions, or any known one; without a pick the best of
    them; None for "new" or when the item has none."""
    if sid == "new":
        return None
    if not sid:  # AG-3: the best that can take a text (a Codex session cannot yet, CX-7)
        live = {x["entry"].get("id"): x for x in agents.live_sessions(base.INDEX)} if sessions else {}
        return next((x for x in sessions if not x.get("live") or x["sid"] not in live or base.can(live[x["sid"]], "send", "send_later")), None)
    s = next((x for x in sessions if x["sid"] == sid), None)
    if s:
        return s
    entries, live = base.known()
    e = next((x for x in entries if x.id == sid), None)
    if not e:
        raise i18n.UserError("not_live")
    return fit.item(e, live.get(sid))


class Lost(i18n.UserError):
    """ASG-18: a move whose claim was recovered meanwhile: its hand-over is not written (the task is back where it was)."""
    def __init__(self):
        super().__init__("strand_gone")


def _assigned(r, text, row, path=None, meta=None, enqueue=False):
    """ASG-1 (#693): the hand-over recorded as an assignment (for a queue, before the text can be typed: the queue settles
    it); the answer carries its id, so the page knows its own. meta: {title, src, rows} (ASG-9, ASG-10). A slash
    command is a command for the session, not a task: none (ASG-10, the queue never settles one). enqueue: the text is
    queued for the session in the same write; meta's then(st): a move's source let go in it too (ASG-15)."""
    if r and r.get("sid") and r["result"] in ("queued", "queued_app", "resumed", "in_app") and not str(text).startswith("/"):
        path = path or {"queued": "tab", "queued_app": "app", "resumed": "resume", "in_app": "paste"}[r["result"]]
        m = meta or {}
        # ASG-11: the session's last prompt when it is handed the task: only a newer one can be the task's own
        p0 = m["prompt0"] if "prompt0" in m else _last_prompt(r["sid"])

        ag, queued = base.agent_of(r["sid"]), []

        def put(st):  # ASG-15: one write: the assignment, its queue's text, the moved task's release
            if m.get("transfer") and not assignments.sent_out(st, m["transfer"]):
                raise Lost()  # ASG-20: settled meanwhile by reconcile (its holder stalled): it wrote the record
            a = assignments.make(st, r["sid"], ag.name, path, text, row, title=m.get("title"),
                                 src=m.get("src"), rows=m.get("rows") or (), prompt0=p0)
            queued[:] = [enqueue and ag.queue_in(st, r["sid"], [text], asg=a["id"])]  # ASG-16: its entry names it
            if m.get("then") and r["result"] != "in_app" and m["then"](st) is False:
                raise Lost()  # ASG-18: the moved task is no longer this move's (recovered): nothing of it is written
            return a
        r["assignment"] = assignments.public(actions.update_state(put))
        if enqueue and not queued[0]:
            ag.send(r["sid"], [text])
    elif enqueue:
        base.agent_of(r["sid"]).send(r["sid"], [text])
    return r


def _last_prompt(sid):
    """ASG-11: the session's last prompt now (its live entry's, else its index entry's)."""
    lv, e = base.find_live(sid), base.INDEX.entries.get(sid)
    return ((lv or {}).get("entry") or {}).get("last_prompt_ts") or (e and getattr(e, "last_prompt_ts", None))


def _out(sid, text, path, agent, meta, deliver):
    """ASG-20: a send to another agent through the outbox: written down, sent under its lease, and its record (the
    assignment, in _assigned) takes it off in the same write. A send that raises took nothing: written off."""
    if assignments.is_cmd(text):  # ASG-22: a command is no task: no assignment, no outbox
        return deliver()
    tid = actions.update_state(lambda st: assignments.outbox(st, sid, text, path, agent, meta, meta.get("claim")))
    if not tid:
        raise Lost()  # ASG-22: the moved task was recovered before the send: nothing goes
    try:
        with actions.holding("transfer", tid):
            deliver()
    except agents.base.Unsure:
        raise  # ASG-22: it may have gone: kept on the outbox (its lease runs out), reconcile settles it
    except Exception:
        actions.update_state(lambda st: assignments.unsend(st, tid))
        raise
    meta["transfer"] = tid


def ask_route(sessions, text, sid=None, about=None, row=None, title=None, rows=(), paste=True, more=(), then=None,
              claim=None):
    """Send text to the session picked (sid), else the best of an item's sessions: typed into a live one (queued in the
    Claude app), or a finished one resumed with it. None when there is no session to send it to, or "new" was picked
    (the caller makes one). about: where the text came from (an item, a source): its rule may refuse the session's
    agent (SRC-12), and a session that takes it is marked. row: the page's row it was handed from (ASG-1); title: what it
    is about (ASG-9); rows: more rows it stands for (ASG-10: a task sent again keeps the rows of the one it replaces).
    paste=False: a route that would end in the page copying the text is refused (asg_paste) before anything is done
    (ASG-13: decided here, with the routing, not before it). more: other sources the same text came from (ASG-14:
    each one's rule asked of the session's agent, each marks it, all kept on the assignment)."""
    src0 = textgate.src_of(about)
    srcs = [x for x in [src0, *more] if x]
    meta = {"title": title, "src": list(dict.fromkeys(srcs)) if more else src0, "rows": rows, "then": then, "row": row,
            "claim": claim}  # claim: a moved task's (aid, token, stuck): the outbox settles it if the board stops (ASG-20)
    s = _pick(sessions, sid)
    lv = s and base.find_live(s["sid"])  # ARCH-22 (#810): asked now: a row that says closed never resumes a live one
    if lv:
        s = {**s, "live": True, "tty": lv.get("tty"), "app_id": lv.get("app_id")}
    if s:
        name = (agents.of(lv) if lv else base.agent_of(s["sid"])).name
        for src in [about, *more]:
            no = textgate.why_not(name, src)
            if no:
                raise i18n.UserError(no[0], **no[1])
        for src in [about, *more]:
            textgate.mark(s["sid"], src)
        meta["prompt0"] = _last_prompt(s["sid"])  # ASG-14: before the send: the task's own prompt is newer
    if lv and not {"send", "send_later"} & agents.of(lv).capabilities(lv.get("host")):  # AG-3
        raise i18n.UserError("agent_cannot", agent=agents.of(lv).label)
    if lv and agents.of(lv) is not agents.claude:  # CX-8: another agent takes the text its own way (Codex's queue)
        _out(s["sid"], text, "codex", agents.of(lv).name, meta, lambda: agents.of(lv).send(s["sid"], [text]))  # ASG-20
        return _assigned({"result": "queued", "sid": s["sid"]}, text, row, "codex", meta=meta)  # ASG-2: sent, no word back
    if s and s["live"] and not s.get("tty"):  # in the Claude app: queued for its Stop hook, or the page copies the text
        r = queue_for_app(s["sid"], text, row, meta=meta)
        if r or not paste:
            return r or _no_paste()
        return _assigned({"result": "in_app", "text": text, "app_id": s.get("app_id"), "sid": s["sid"]}, text, row, meta=meta)
    if s and s["live"]:
        r = _assigned({"result": "queued", "sid": s["sid"]}, text, row, meta=meta, enqueue=True)  # ASG-1, ASG-15: one write
        try:
            base.agent_of(s["sid"]).focus(s)
        except Exception:
            pass
        return r
    if s:
        e = base.INDEX.entries.get(s["sid"])
        if e and e.cwd and os.path.isdir(e.cwd):
            a = base.agent_of(s["sid"])  # AG-1: a closed session's own agent (#333)
            copies = a.in_app() and a is agents.claude  # ASG-14: Codex's app gets the text in its queue (CX-9)
            if copies and not paste:
                _no_paste()
            if copies:  # nothing goes to the session: the page copies the text
                a.launch(e.cwd, resume=s["sid"], prompt=text)
            else:  # ASG-20: the text goes with the resume: through the outbox
                _out(s["sid"], text, "codex" if a.in_app() else "resume", a.name, meta,
                     lambda: a.launch(e.cwd, resume=s["sid"], prompt=text))
            if copies:  # the app opens the session; the page copies the text to paste
                return _assigned({**in_app(text, a), "sid": s["sid"]}, text, row, meta=meta)
            if a.in_app():
                return _assigned({"result": "resumed", "sid": s["sid"]}, text, row, "codex", meta=meta)
            return _assigned({"result": "resumed", "sid": s["sid"]}, text, row, meta=meta)
    return None


def stranded(b):
    """S-15: a task that did not reach its session before it went away: "send" (typed into it if it lives, else the
    session is resumed with it) or "drop". One whose failure is an assignment's goes its way (ASG-10: its source's rule,
    its rows); one from before assignments as it is."""
    sid, text, act = b.get("sid") or "", b.get("text") or "", b.get("act")
    card = actions.stranded(sid)  # ASG-16: the one the user picked, by its id (a page from before sends its text)
    x = next((x for x in card if x["id"] == b["id"]), None) if b.get("id") else next((x for x in card if x["text"] == text), None)
    if not x:
        raise i18n.UserError("strand_gone")
    if x.get("asg") and any(a["id"] == x["asg"] for a in actions.load_state().get("assignments", [])):
        return assignment_act({"id": x["asg"], "act": act})
    if act == "drop":
        actions.unstrand(sid, x["id"])
        return {"result": "dropped"}
    r = ask_route(_items(sid), x["text"], sid)
    if not r:
        raise i18n.UserError("not_live")
    actions.unstrand(sid, x["id"])
    return r


def _items(sid):
    """The session as an item ask_route can pick: a live one of any agent (CX-8: another agent's session is not in
    Claude's index), else none (ask_route finds a closed one in the index)."""
    live, e = base.find_live(sid), base.INDEX.entries.get(sid)
    if live and not e and agents.of(live) is not agents.claude:
        e = core.Entry(**live["entry"])
    return [fit.item(e, live)] if live and e else []


def _no_paste():
    raise i18n.UserError("asg_paste")


def assignment_act(b):
    """ASG-7, ASG-9, ASG-10, ASG-13: Your turn's buttons on an assignment that needs the user: a failed one sent again
    ("send": into its session if it lives, else it is resumed with it), elsewhere ("move", to the session picked) or
    dropped; a stuck one elsewhere or taken off the queue ("drop"). The task is claimed first (taken off its card or
    queue at once, kept on the assignment: the queue cannot type it, a second click finds nothing), released once it
    has gone on, given back if it has not. It goes with every source's rule asked again and the rows and title of the
    one it replaces. Where the board can only copy it for the user, a failed one stays on its card (nothing says the
    paste happened) and a stuck one is refused: decided by the routing itself."""
    act, aid = b.get("act"), b.get("id")
    st = actions.load_state()
    a = next((x for x in st.get("assignments", []) if x["id"] == aid), None)
    n = a and assignments.needs(st, a)
    to = b.get("to") if act == "move" else a and a["sid"]
    if not n or act not in ("send", "drop", "move") or (act == "send" and n not in ("failed", "unsure")) or not to or (act == "move" and to == a["sid"]):
        raise i18n.UserError("strand_gone")
    if act == "send" and n == "unsure":  # ASG-22a (#768): its log is read once more before it goes again
        lv, e = base.find_live(a["sid"]), base.INDEX.entries.get(a["sid"])
        entry = (lv or {}).get("entry") or (e.to_dict() if e else None)
        if actions.update_state(lambda s: assignments.found(s, aid, entry)):
            raise i18n.UserError("asg_arrived")
    token = uuid.uuid4().hex  # ASG-14: this claim's own (its lease, ASG-17, keeps it from being recovered meanwhile)
    return _act(act, aid, n, a["sid"], to, token)


def _act(act, aid, n, sid, to, token):
    text = actions.update_state(lambda s: assignments.claim(s, aid, token=token))
    if text is None:
        raise i18n.UserError("strand_gone")
    a = next(x for x in actions.load_state()["assignments"] if x["id"] == aid)  # as claimed (ASG-14: its sources now)

    def back(s):  # ASG-20: not while its send is still on the outbox (it may have gone): reconcile settles that one
        if not any((t.get("claim") or {}).get("aid") == aid for t in (s.get("outbox") or {}).values()):
            assignments.give_back(s, aid, token)

    def gone_on(s):  # once: in the write that hands it on (ASG-15), or after a way that records nothing
        if not assignments._mine(next((x for x in s.get("assignments", []) if x["id"] == aid), None), token):
            return False
        if n == "stuck":  # ASG-16: this assignment, not every queued one of the same text
            assignments.settle(s, sid, [{"asg": aid}], "cleared")
        assignments.release(s, aid, token)
        return True
    if act == "drop":
        actions.update_state(gone_on)
        return {"result": "dropped"}
    srcs = assignments.srcs_of(a)
    try:
        with actions.holding("claim", (aid, token)):  # ASG-17: renewed while it moves (a resume may be slow)
            r = ask_route(_items(to), text, to, about=srcs[0] if srcs else None, title=a.get("title"),
                          rows=a.get("rows") or (), paste=n == "failed", more=srcs[1:], then=gone_on,
                          claim={"aid": aid, "token": token, "stuck": n == "stuck"})  # ASG-15: let go in the write that hands it on
    except Exception:
        actions.update_state(back)
        raise
    if not r:
        actions.update_state(back)
        raise i18n.UserError("not_live")
    actions.update_state(back if r["result"] == "in_app" else gone_on)  # copied only: a failed one stays on its card
    return r


def assignment_copied(b):
    """ASG-23 (#772): the page says whether it put a hand-over's text on the clipboard."""
    actions.update_state(lambda st: assignments.copied(st, str(b.get("id") or ""), bool(b.get("ok"))))
    return {"ok": True}


def reply(b):
    """CARD-6: the reply box of a waiting session's card: the text goes the way "Ask Claude" goes (ask_route): typed
    into the session's tab once its input box is empty (S-10), queued while it is busy; for a session in the Claude app
    the page copies it and the app opens the session."""
    text, sid = (b.get("text") or "").strip(), b.get("sid")
    if not text:
        return {"result": "empty"}
    items = _items(sid)
    if not items:
        raise i18n.UserError("not_live")
    return ask_route(items, text, sid) or {"result": "none"}


def build_fix(item, lang, sid=None):
    """CI-11, W-1..W-5: Fix it on a failed build: its words (the link, what failed, the end of the log) to the session
    picked, else the best of those on its branch; else a new session in its repository on its branch: GitHub's by the
    repository (GitLab's by the project), a CI without one (TeamCity) by a folder where a session of mine was on that branch; else a folder the
    user picks."""
    from mycenter.sources import builds
    text = i18n.build_fix(lang, item, builds.details(item["id"]))
    r = ask_route(item.get("sessions") or [], text, sid, about=item, title=item.get("title"))
    if r:
        return r
    key, branch = item.get("key"), item.get("branch") or None
    clone = repos.clone_of(item.get("where"), {"github": "gh", "gitlab": "gl"}[item["src"]]) \
        if item.get("src") in ("github", "gitlab") else None
    if not clone and branch and not (item.get("why") or {}).get("shared"):  # a shared branch (main) names no repository
        entries, _ = base.known()
        clone = next((workspace.git_root(e.cwd) for e in sorted(entries, key=lambda e: -(e.mtime or 0))
                      if e.branch == branch and e.cwd and os.path.isdir(e.cwd) and workspace.git_root(e.cwd)), None)
    if clone:
        host = (links.repo_of(clone) or {}).get("host")
        cwd = repos.work_dir(key=key, name=item.get("title"), clone=clone, branch=branch, host=host)
        ag = new_agent(item)
        new = ag.launch(cwd, name=key or actions.session_name(item.get("title") or ""), prompt=text)
        textgate.mark(new, item)
        return in_app(text, ag) if ag.in_app() else {"result": "created", "sid": new}
    return {"result": "choose_dir", "text": text, "name": actions.session_name(item.get("title") or ""), "key": None}


def feed_ask(b, lang):
    """"Ask Claude" on an item of a feed in the common item format: a list's item goes to the session picked (b["sid"]),
    else the best of its key's sessions, else a new one for the key; a GitHub issue to a clone of its repository."""
    f = feed.get(b.get("feed") or "")
    snap = (views.lists_view(f.snapshot(), every=True) if f.name == "lists" else views.builds_view(f.snapshot()) if f.name == "builds"
            else f.snapshot()) if f and f.generic else {"items": []}
    item = next((x for x in snap["items"] if x["id"] == b.get("id")), None)
    if not item:
        raise i18n.UserError("item_gone")
    if f.name == "builds" and item.get("state") == "failed" and not b.get("draft"):
        return build_fix(item, lang, b.get("sid"))
    text = i18n.feed_ask(lang, f.name, item)
    about = {**item, "src": textgate.src_of(item) or (f.name if f.name == "teams" else item.get("src"))}  # SRC-12
    if b.get("draft"):  # W-3: the item's words for a new issue session the user sets up in the dialog
        limited = textgate.rule(about["src"]) if about["src"] else None  # G45: the dialog's session asks the rule too
        return {"result": "draft", "text": text, **({"src": about["src"]} if limited else {})}
    if f.name == "lists":  # as a Jira question: the key's session, else a new one for the key
        lists.seen(item["id"], item.get("sig"))
        r = ask_route(item.get("sessions") or [], text, b.get("sid"), about=about, row=b.get("row"),
                      title=" ".join(x for x in (item.get("key"), item.get("title")) if x))
        if r:
            return r
        if item.get("src") == "jira":
            try:
                return {"result": "created", "sid": create_issue_session(
                    item["key"], workspace.settings().get("mode") or "worktree", None, text, None, None, lang, about=about)}
            except i18n.UserError as ex:
                if ex.code != "need_dir":
                    raise
    if item.get("repo"):  # a GitHub issue: its place with a worktree of its repository's clone, or the clone
        clone = repos.clone_of(item["repo"])
        if clone:
            cwd = repos.work_dir(key=(item.get("key") or "").replace("#", "-").replace("/", "-") or None, name=item.get("title"), clone=clone, host="gh")
            a = new_agent(about)
            sid = a.launch(cwd, name=item.get("key"), prompt=text)
            textgate.mark(sid, about)
            if a.in_app():
                return in_app(text, a)
            return {"result": "created", "sid": sid}
    return {"result": "choose_dir", "text": text, "name": actions.session_name(item.get("title") or ""), "key": item.get("key") if item.get("src") == "jira" else None}


def mail_ask(b, lang):
    """"Ask Claude" on a mail: to the session picked, else the best of its sessions, else a new one for its issue key."""
    m = next((x for x in views.mail_view()["items"] if x["id"] == b["id"]), None)
    if not m:
        raise i18n.UserError("mail_gone")
    text = i18n.mail_ask(lang, m)
    r = ask_route(m.get("sessions") or [], text, b.get("sid"), about="mail", row=b.get("row"), title=m.get("subject"))
    if r:
        return r
    if m["keys"]:
        try:
            sid = create_issue_session(m["keys"][0], workspace.settings().get("mode") or "worktree", None, text, None, None, lang, about="mail")
            return {"result": "created", "sid": sid}
        except i18n.UserError as ex:
            if ex.code != "need_dir":
                raise
    return {"result": "choose_dir", "text": text, "key": (m["keys"] or [None])[0]}


AGAIN = ("you_changes_pushed", "approval_stale")


def pr_kind(pr, b):
    """W-3: the task follows the role and what changed: my PR is to be fixed; one I review is to be reviewed, or reviewed
    again when it waits for me again (the Radar says so, or the author pushed after my review)."""
    if pr.get("role") != "reviewer":
        return "fix"
    again = b.get("again") or any(r.get("code") in AGAIN for r in pr.get("reasons") or [])
    return "review_again" if again else "review"


def pr_ask(b, lang):
    """"Ask Claude" on a pull request: to the session picked, else the best of its sessions, else a new one."""
    view = views.pr_view()
    pr = next((x for x in view["mine"] + view["reviews"] if x["key"] == b["key"]), None)
    if not pr:
        raise i18n.UserError("pr_gone")
    text = i18n.pr_ask(lang, pr, b.get("reasons") or "", pr_kind(pr, b))
    prs.seen(pr["key"])
    return ask_route(pr["sessions"], text, b.get("sid"), about=pr, row=b.get("row"), title=": ".join(x for x in (pr.get("key"), pr.get("title")) if x)) or pr_session(b, lang)


HOSTS = {"GH": "gh", "BB": "bb", "GL": "gl", "GT": "gt"}  # a pull request's platform as the repository's host (links.repo_of)


def pr_by_link(url):
    """CARD-12: a pull request the board's list does not hold (merged, closed, someone else's), with what a new session
    needs, looked up by its link; None for a link of no service the board knows."""
    m = re.match(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", url or "")
    src = "GH"
    if not m:
        m, src = re.search(r"/projects/([^/]+)/repos/([^/]+)/pull-requests/(\d+)", url or ""), "BB"
    gl = workspace.repo_of_url(url) if not m else None
    if gl and gl.get("host") in ("gl", "gt"):
        m, src = [None, gl["owner"], gl["repo"], str(gl["number"])], gl["host"].upper()
    if not m:
        return None
    project, repo, n = m[1], m[2], int(m[3])
    try:
        one = objects.pulls.one(url) or {}
    except Exception:
        one = {}
    title = one.get("title") or f"{repo}#{n}"
    return {"key": f"{src.lower()}:{project}/{repo}#{n}", "src": src, "project": project, "repo": repo, "id": n, "url": url,
            **({"path": f"{project}/{repo}", "base": gl["base"]} if src in ("GL", "GT") else {}),
            "title": title, "branch": one.get("branch"), "author": one.get("author"), "role": "author",
            "keys": list(dict.fromkeys(issuekeys.key_re().findall(title + " " + (one.get("branch") or ""))))}


def pr_session(b, lang):
    """A new session for a pull request, in its clone (or the page is asked where to clone it): one of the board's
    list, else any pull request by its link (CARD-12)."""
    snap = prs.snapshot()
    pr = next((x for x in snap["mine"] + snap["reviews"] if b.get("key") and x["key"] == b["key"]), None) or pr_by_link(b.get("url"))
    if not pr:
        raise i18n.UserError("pr_gone")
    if (b.get("cwd") or "").strip():  # a folder the user chose: as it is
        cwd = b["cwd"].strip()
    else:
        clone = repos.clone_repo(pr, b["clone_to"]) if (b.get("clone_to") or "").strip() else repos.find_clone(pr)
        if not clone:  # the page offers to clone it, and where
            return {"no_clone": True, "repo": f"{pr['project']}/{pr['repo']}", "dest": repos.clone_target(pr)}
        # its place (its issue's, else its own) with a worktree on the pull request's branch, or the clone (S-4..S-6)
        cwd = repos.work_dir(key=(pr["keys"] or [None])[0] or f"{pr['repo']}-{pr['id']}", clone=clone, branch=pr.get("branch"),
                             host=HOSTS.get(pr.get("src"), "bb"))
    prompt = i18n.pr_prompt(pr_kind(pr, b), lang, pr, b.get("reasons") or "")
    if (b.get("extra") or "").strip():  # a handoff from the session the PR was split off from
        prompt += "\n\n" + b["extra"].strip()
    prefer = None
    for k in pr["keys"]:
        prefer = prefer or base.task_color(k)
    ag = new_agent(pr)
    sid = ag.launch(cwd, name=actions.session_name(f"{pr['repo']}#{pr['id']} {pr['title']}"), prompt=prompt,
                    color=actions.pick_color(base.used_colors(), prefer=prefer))
    textgate.mark(sid, pr)

    def remember(st):
        if not sid:  # None in the Claude app: the session is found by its branch and PR links
            return
        sids = st.setdefault("pr_sessions", {}).setdefault(pr["key"], [])
        sids.append(sid) if sid not in sids else None
        for k in pr["keys"]:
            sids = st.setdefault("tasks", {}).setdefault(k, [])
            sids.append(sid) if sid not in sids else None
    actions.update_state(remember)
    prs.seen(pr["key"])
    return {"sid": sid, "cwd": cwd}


_stop_hook = {}  # sid -> when the plugin's Stop hook in that Claude app session last asked for queued text


def queue_for_app(sid, text, row=None, meta=None):
    """Nothing can be typed into a Claude app session: a busy one whose Stop hook has run gets the text as its turn
    ends. Else None: the page copies the text for the user to paste (an idle session would get it only after the user's
    next message)."""
    lv = base.find_live(sid)
    if assignments.is_cmd(text):  # #820: a Stop hook cannot run a slash command: the page copies it, never a queue that drops it
        return None
    if lv and not lv.get("tty") and lv.get("status") in ("busy", "waiting") and sid in _stop_hook:
        return _assigned({"result": "queued_app", "sid": sid}, text, row, meta=meta, enqueue=True)  # ASG-1, ASG-15: one write
    return None


def take_for_app(sid):
    """The texts queued for a Claude app session, taken off the queue (its Stop hook gives them to Claude). A terminal
    session's queue is typed into its tab, never taken here."""
    _stop_hook[sid] = time.time()
    lv = base.find_live(sid)
    if not lv or lv.get("tty"):
        return []

    def take(st):
        # no slash commands this way; #820: one queued before they were refused stays queued, in sight, never dropped
        q = assignments.take_queue(st, sid, leave=lambda x: assignments.is_cmd(x["text"]))
        assignments.settle(st, sid, q, "taken")  # ASG-4
        return [x["text"] for x in q]
    return actions.update_state(take)
