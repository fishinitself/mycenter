"""What the page shows: the state, pull requests, mail, lists, tasks, the archive, the calendar."""
from .. import agents
import re, time
from ..sessions import actions, assignments, core, fit, focus, links, places, starting
from ..rules import attention, find, turn
from ..sources import mail, meetings, prs, tasks, titles
from ..settings import confgate, config as cfgmod
from ..services import modelgate
from . import base, checks, configure, power, radar, recaps, repos


def _dismissed():
    return actions.load_state().get("dismissed") or {}


def _seen(ref, sig, alt, dismissed):
    """M-9, RAD-14: marked seen and not changed since: the server says so for the Radar and the sessions' cards alike."""
    return radar.is_seen({"ref": ref, "sig": sig or "", "alt": alt}, dismissed)


def mail_view():
    snap = mail.snapshot()
    entries, live = base.known()
    linked_all = actions.load_state().get("tasks", {})
    items = []
    for m in snap["items"]:
        ss = []
        for k in m["keys"]:
            strong, _ = fit.for_key(k, entries, live, set(linked_all.get(k, [])))
            ss += [x for x in strong if x["sid"] not in {y["sid"] for y in ss}]
        items.append({**m, "sessions": ss[:3], "carry": turn.carried(m["group"], m.get("flagged"))})
    out = []
    for m in items:
        board, checked = m["group"] == "me" and not m.get("read"), None
        if board:  # RAD-4, MAIL-2: a person's mail to me: the model says whether it asks something of me
            checked = checks.verdict("m:" + m["id"], "", {"kind": "mail", "from": f"{m.get('from') or ''} <{m.get('addr') or ''}>",
                                                         "title": m.get("subject"), "text": m.get("preview"), "src": "mail"})
            board = checked is None or checked["wants"]
        out.append({**m, "card_of": turn.card_of(m, turn.carries(m)), "needs_me": turn.needs_me(m, board), "checked": checked})
    dis = _dismissed()
    return {**snap, "items": [{**m, "seen": _seen("m:" + m["id"], "", None, dis)} for m in out]}


def work_context(n=15):
    """What the past sessions say about the user's work, for Claude writing queries: issue key prefixes, GitHub repos."""
    import collections
    prefixes, repos = collections.Counter(), collections.Counter()
    for e in list(base.INDEX.entries.values()):
        for k in e.keys or []:
            prefixes[k.split("-")[0]] += 1
        for u in e.prs or []:
            m = re.match(r"https?://github\.com/([^/]+/[^/]+)/pull/", u)
            if m:
                repos[m.group(1)] += 1
    return {"prefixes": [k for k, _ in prefixes.most_common(n)], "repos": [k for k, _ in repos.most_common(n)]}


def feed_out(name, snap):
    """A feed as the page gets it: the lists' items with the sessions of their key, every item with what a rule for all
    lists does with it, the live session whose card shows it and whether it waits for me (the rules editor's draft goes the same way)."""
    snap = lists_view(snap) if name == "lists" else builds_view(snap) if name == "builds" else snap
    items = attention.annotate(name, snap["items"])
    out = []
    for it in items:
        if it.get("quiet"):  # RAD-20: what a list found with no news: shown in its list only, waits for no one
            out.append({**it, "card_of": None, "needs_me": False, "checked": None})
            continue
        board, checked = bool(it.get("urgent")) and not it.get("in_pr"), None  # CI-9: a PR's check is in the PR's row
        # RAD-4: a conversation's last word to me: the model says whether it asks something; a build is no conversation
        # (#826): whether it waits for me is the CI rules' and the user's, never the model's
        if board and not it.get("opens") and it.get("kind") != "build":
            checked = checks.verdict(f"f:{name}:{it['id']}", it.get("sig"), {"kind": f"{it.get('src') or name} comment",
                                     "from": it.get("who"), "title": f"{it.get('key') or ''} {it.get('title') or ''}".strip(), "text": it.get("sub"),
                                     "src": it.get("src") or name})  # CX-15: a Teams feed's items say so
            board = checked is None or checked["wants"]
        out.append({**it, "card_of": turn.card_of(it, turn.carries(it)), "needs_me": turn.needs_me(it, board), "checked": checked})
    dis = _dismissed()
    return {**snap, "items": [{**it, "seen": _seen(f"f:{name}:{it['id']}", it.get("sig"), it.get("alt"), dis)} for it in out]}


def builds_view(snap):
    """CI-8, RAD-7: a build's sessions are those on its branch (and those of the issue key in the branch's name), so a
    live one that works on it carries it in its card ("In work")."""
    if not snap["items"]:
        return snap
    entries, live = base.known()
    linked = base.linked_keys(actions.load_state())
    open_prs = prs.snapshot()["mine"]  # CI-9: my pull requests on the board, whose checks these builds may be
    out = []
    for it in snap["items"]:
        # a shared branch (main) is everybody's: a session on it does not work on its build
        br, key = (None if (it.get("why") or {}).get("shared") else it.get("branch")), it.get("key")
        strong, _ = fit.split(entries, live, lambda e, lv: bool(br and e.branch == br) or bool(key and key in linked.get(e.id, [])),
                              lambda e, lv: False)
        out.append({**it, "sessions": strong[:3], "in_pr": pr_of(it, open_prs)})
    return {**snap, "items": out}


CI_HOST = {"github": "GH", "gitlab": "GL", "gitea": "GT"}  # a code host's own CI: its builds are of its pull requests


def pr_of(it, open_prs):
    """CI-9: the key of my pull request whose check the build is: the same branch; a code host's own CI (GitHub Actions,
    GitLab's, Gitea's) also the same host, server and repository (#826). A build that waits for my decision keeps its
    own row (the PR's has no Approve), so does one in doubt: no repository to tell, or more than one PR it could be."""
    if it.get("state") == "decide" or not it.get("branch"):
        return None
    got = [pr for pr in open_prs if pr.get("branch") == it["branch"]]
    host = CI_HOST.get(it.get("src"))
    if host:
        got = [pr for pr in got if pr.get("src") == host and it.get("where") == (pr.get("path") or f"{pr.get('project')}/{pr.get('repo')}")
               and (host == "GH" or cfgmod.inst_id({"url": pr.get("base")}) == it.get("conn"))]
    return got[0]["key"] if len(got) == 1 else None


def lists_view(snap, every=True):
    """The lists' items get the sessions of their key, as questions do: the page shows those that are not only
    information in the card of a live one (M-1, turn.carried), and offers the others' sessions."""
    if not snap["items"]:
        return snap
    entries, live = base.known()
    linked_all = actions.load_state().get("tasks", {})
    out = []
    by_key = {}
    for it in snap["items"]:
        if (every or it.get("urgent")) and it.get("key"):
            if it["key"] not in by_key:
                by_key[it["key"]] = fit.for_key(it["key"], entries, live, set(linked_all.get(it["key"], [])))[0][:3]
            it = {**it, "sessions": by_key[it["key"]]}
        it = {**it, "carry": turn.carried(it.get("verdict"), it.get("verdict") == "flagged")}
        out.append(it)
    return {**snap, "items": out}


def _works_on_pr(e, pr, pr_sids, linked):
    """A session works on a pull request when linked to it, when it created or pushed it, when it is on its branch in
    its repository, or when it is linked to one of its issue keys."""
    return bool(e.id in pr_sids.get(pr["key"], []) or pr["url"] in (e.pr_links or [])
                or (e.branch and e.branch == pr["branch"] and repos._same_repo(links.repo_of(e.cwd) if e.cwd else None, pr))
                or set(pr["keys"]) & set(linked.get(e.id, [])))


def tasks_view(force=False):
    """The Tasks window: my issues by group, each with the sessions that work on it and those that mention it."""
    data = tasks.my_tasks(force=force)
    entries, live = base.known()
    linked_all = actions.load_state().get("tasks", {})
    groups = []
    for g in data["groups"]:
        items = []
        for it in g["issues"]:
            ss, n = fit.for_key(it["key"], entries, live, set(linked_all.get(it["key"], [])))
            items.append({**it, "sessions": ss[:3], "mentions": n[:3], "n_mentions": len(n)})
        groups.append({**g, "issues": items})
    return {"groups": groups, "errors": data["errors"]}


_PR_SEEN = {"at": 0.0, "by_url": {}}  # the last pr_view's pull requests by link, for the cards' roles (CARD-7)


def _prs_by_url():
    """The board's pull requests by link, as the last pr_view gave them (the page asks for it every 15 s); none
    asked for a minute (no page open, or a test): computed here."""
    if time.time() - _PR_SEEN["at"] > 60:
        pr_view()
    return _PR_SEEN["by_url"]


def pr_view():
    snap = prs.snapshot()
    st = actions.load_state()
    linked = base.linked_keys(st)
    pr_sids = st.get("pr_sessions", {})
    entries, live = base.known()
    for group in ("mine", "reviews"):
        out = []
        for pr in snap[group]:
            strong, mention = fit.split(entries, live, lambda e, lv: _works_on_pr(e, pr, pr_sids, linked),
                                        lambda e, lv: pr["url"] in (e.prs or []) or any(k in (e.keys or []) for k in pr["keys"]))
            out.append({**pr, "sessions": strong[:3], "mentions": mention[:3]})
        # RAD-2: my pull request that waits for me or is ready to merge (my_pr_ready: merging is my step), and a person's
        # that waits for my review (not a bot's, not one with enough approvals without me: other categories)
        snap[group] = [{**pr, "card_of": turn.card_of(pr),
                        "needs_me": turn.needs_me(pr, pr.get("category") == "me" or (group == "mine" and pr.get("category") == "ready"))}
                       for pr in attention.annotate("prs", out)]
    dis = _dismissed()
    for group in ("mine", "reviews"):
        snap[group] = [{**pr, "seen": _seen("pr:" + pr["key"], radar.js_str(pr.get("updated")), None, dis)} for pr in snap[group]]
    _PR_SEEN.update(at=time.time(), by_url={pr["url"]: pr for g in ("mine", "reviews") for pr in snap[g]})
    return snap


def _titled(tree, by_url, branch_prs=None):
    """CARD-23: titles on a card's tree: what is known now; the rest comes on a later refresh. A PR that is neither on
    the board's list nor in its branch's lookup (merged, or another's) is looked up by its link."""
    known = set(by_url) | {p["url"] for p in branch_prs or [] if p.get("title")}
    refs = fit.task_refs(tree)
    return fit.titled(tree, titles.get(refs), by_url, branch_prs,
                      titles.get_prs([u for u in fit.pr_refs(tree) if u not in known]), titles.missing(refs))


def turn_of(lane, label, sz):
    """M-9, M-0a (#616): a session whose turn is mine but that I snoozed is in the snoozed status, its own branch and
    count; its label keeps why it would be mine."""
    return ("snoozed", {**label, "snoozed": True}) if lane == "me" and sz else (lane, label)


def snoozed(sz, e, now):
    """M-9: a snoozed session's turn is not mine until the time, or until Claude says something new after the snooze."""
    return bool(sz) and now < sz["until"] and (e.get("last_text_ts") or "") <= sz["set_iso"]


def live_snooze(sz, e, now):
    """M-9: the snooze the card shows; one whose time came, or that Claude's new words ended, is gone."""
    return sz if snoozed(sz, e, now) else None


def state():
    st = actions.load_state()
    links_by_sid, snooze = base.linked_keys(st), st.get("snooze", {})
    hidden = st.get("hidden_refs", {})
    live, now, ended = [], time.time(), []
    all_live = agents.live_sessions(base.INDEX)
    by_url = _prs_by_url()
    for s in all_live:
        lane, label = core.classify(s)
        if s.get("agent", "claude") != "claude":  # AG-1: the page words the status with the agent's name
            label = {**label, "agent": s["agent"]}
        if agents.of(s).helper_reads:  # AG-2: another agent's conversation does not go to the helper model
            ended.append((s, lane == "busy"))  # REC-2: a session is recapped when its turn has ended
        e = s["entry"]
        sid = e.get("id")
        sz = live_snooze(snooze.get(sid), e, now)
        lane, label = turn_of(lane, label, sz)
        cwd = e.get("cwd") or s["registry_cwd"]
        lk, mine = links.get(cwd, e.get("branch")), links_by_sid.get(sid, [])
        own = fit.own_sessions(sid, list(dict.fromkeys(mine + (e.get("keys") or []))), st, all_live, base.INDEX)
        live.append({**s, "caps": sorted(agents.of(s).capabilities(s.get("host"))),  # AG-3: what the page may offer
                     "power": power.how(s),  # S-19: what Close all does with it, as the power switch decides
                     "lane": lane, "label": label, "short": base._short(cwd), "links": lk, "quiet": fit.quiet(e.get("last_ts")),
                     "linked": mine, "snooze": sz, "pending": assignments.queued(st, sid), "stranded": st.get("stranded", {}).get(sid, []),
                     "config": configure.is_config_session(e, st),
                     "tree": _titled(fit.tree(fit.roles(sid, list(dict.fromkeys((e.get("wrote") or []) + (e.get("keys") or []))), mine, hidden.get(sid, []), own,
                                                        fit.made_prs((lk or {}).get("prs"), e.get("pr_links"), set(e.get("prs") or []) | set(by_url)),
                                                        e.get("prs") or [], by_url,
                                                        fit.named(s.get("name"), e.get("title"), e.get("branch"), e.get("first_prompt"), e.get("wrote"))),
                                              e.get("branch"), lk, e.get("tc") or []), by_url, (lk or {}).get("prs"))})
    recaps.note(ended, base.INDEX)
    focus.headlines(live, recaps.current_recaps(live))
    ch = confgate.latest()  # a change Claude made to the config lately: the page offers to undo it
    ch = confgate.scrub(ch) if ch and ch["who"] == "claude" and now - ch["ts"] < 86400 else None
    from mycenter.board import update
    return {"live": live, "now": now, "front": actions.front(), "update": update.info(), "power": st.get("power_off"), "power_on": st.get("power_on"), "cfg_change": ch, "cfg_version": confgate.mtime_version(), "cfg_problems": confgate.problems(),
            "check_ask": checks.asking(), "model_wait": modelgate.status(),  # SEC-15
            "starting": starting.waiting({x["entry"]["id"] for x in all_live}),  # S-21
            "assignments": assignments.recent(st),  # ASG-5 (#693): the hand-overs and what became of them
            "dismissed": {k: v.get("sig", "") for k, v in (st.get("dismissed") or {}).items()},
            "radar": radar.refs(radar.now_top(st.get("dismissed") or {})), "recaps": recaps.items(all_live)}


def archive(q, live_ids, limit=100, live=None, offset=0, counted=None):
    """Past sessions, newest first, searched by q; each with its objects as a tree (CARD-9): its own are the tasks linked
    by hand or named in it and the PRs it created; nothing is looked up for a closed session's branch. offset and limit:
    the page of them; counted: a dict that gets how many there are in all ("total")."""
    found = []
    with base.INDEX.lock:
        entries = list(base.INDEX.entries.values())
    st = actions.load_state()
    notes, titles, linked = st.get("notes", {}), st.get("titles", {}), base.linked_keys(st)
    for e in entries:
        if e.id in live_ids or not e.n_prompts:
            continue
        # #842: a task linked by hand is one of its names, as the history's search has it
        names = " ".join(filter(None, [titles.get(e.id), e.title, e.ai_title, e.branch, *e.keys, *linked.get(e.id, []), *e.prs, *e.pr_links]))
        how = find.hit(q, names, " ".join(filter(None, [e.first_prompt, e.away, e.cwd, *(n["text"] for n in notes.get(e.id, [])), e.search])))
        if how:
            found.append((how, e.last_ts or "", e))
    found.sort(key=lambda x: x[:2], reverse=True)  # PANE-9: what the query names exactly comes first
    if counted is not None:
        counted["total"] = len(found)
    rows = []
    reg = places.registry(st)
    for _, _, e in found[offset:offset + limit]:  # PANE-10: only the page asked for is built (none: just the count)
        d = e.to_dict()
        d.pop("search", None)
        d["short"] = base._short(e.cwd)
        d["caps"] = sorted(agents.of({"agent": e.agent}).closed_capabilities())  # AG-3 (#333): its agent's
        d["notes"] = notes.get(e.id, [])
        d["stranded"] = st.get("stranded", {}).get(e.id, [])  # S-15
        d["handover"] = (e.agent or "claude") == "claude" and fit.handover(e)  # W-10 (#496); CX-13: Claude's only
        d["place"] = places.of_cwd(e.cwd, reg)  # S-12 (#493): the place it worked in, to remove from its card
        if titles.get(e.id):
            d["title"] = titles[e.id]
        rows.append(d)
    if not rows:
        return rows
    hidden, by_url = st.get("hidden_refs", {}), _prs_by_url()
    for d in rows:
        sid, mine = d["id"], linked.get(d["id"], [])
        own = fit.own_sessions(sid, list(dict.fromkeys(mine + (d.get("keys") or []))), st, live or [], base.INDEX)
        made = fit.made_prs([], d.get("pr_links"))  # the PRs it created: its branch's, without a lookup
        objs = fit.roles(sid, list(dict.fromkeys((d.get("wrote") or []) + (d.get("keys") or []))), mine, hidden.get(sid, []), own, made, d.get("prs") or [], by_url,
                         fit.named(None, d.get("title"), d.get("branch"), d.get("first_prompt"), d.get("wrote")))
        d["tree"] = _titled(fit.tree(objs, d.get("branch"), {"prs": made}, d.get("tc") or []), by_url)
    return rows


# ---- what the page asks for (server.py routes each call here) ----

def archive_view(q, offset=0, limit=100):
    """The archive: past sessions, searched by q, without the live ones: a page of them and how many there are."""
    live = agents.live_sessions(base.INDEX)
    counted: dict = {}
    items = archive(q, {s["entry"].get("id") for s in live}, limit=limit, live=live, offset=offset, counted=counted)
    return {"items": items, "total": counted["total"], "offset": offset}


def calendar_view():
    snap = meetings.snapshot()
    return {**snap, "events": attention.annotate("calendar", snap["events"])}


def issue_view(key):
    """A Jira issue for the new-session dialog, with the notes of its past sessions and where its work would go."""
    issue, w = repos.issue_where(key, fresh=True)  # SPD-3: kept for Create
    issue = {**issue, "notes": base.task_notes(issue["key"]), "where": w}
    snap = prs.snapshot()  # S-9: the pull requests of the issue, offered to work on in the same session
    issue["related"] = [{"key": p["key"], "title": f"{p['repo']}#{p['id']} {p['title']}", "url": p["url"]}
                        for p in snap["mine"] + snap["reviews"] if issue["key"] in (p.get("keys") or [])]
    return issue


# ---- #613: the page's poll carries what it draws; a session's whole text and a recap's history are asked for ----
POLL_DROP = ("turns", "search", "prompts")  # a live entry's transcript turns and its search text: not drawn, never polled


def poll(st):
    """The state as the page polls it (SPD-6a, #613): each live entry without its turns and search text, each recap
    with the number of its earlier steps, not the steps (asked for when a row is opened)."""
    live = [{**s, "entry": {k: v for k, v in s["entry"].items() if k not in POLL_DROP}} for s in st.get("live", [])]
    recaps = [{**{k: v for k, v in r.items() if k != "earlier"}, "n_earlier": len(r.get("earlier") or [])} for r in st.get("recaps") or []]
    return {**st, "live": live, "recaps": recaps}


_TEXT = ("title", "ai_title", "first_prompt", "last_prompt", "last_text", "away", "search", "branch", "cwd")


def match(q, st=None):
    """#613: the live sessions and recaps whose own text has every word of q (the text the poll leaves out):
    {live: [sid], recaps: [sid]}."""
    words = [w for w in (q or "").lower().split() if w]
    if not words:
        return {"live": [], "recaps": []}
    st = st or state()
    hit = lambda text: all(w in text for w in words)
    live = [s["entry"]["id"] for s in st.get("live", [])
            if hit(" ".join(str(s["entry"].get(k) or "") for k in _TEXT).lower() + " " + " ".join(s["entry"].get("keys") or []).lower()
                   + " " + str(s.get("name") or "").lower())]
    recaps = [r["sid"] for r in st.get("recaps") or []
              if hit(" ".join([str(r.get(k) or "") for k in ("name", "task", "done", "next")] + [y.get("done") or "" for y in r.get("earlier") or []]).lower())]
    return {"live": live, "recaps": recaps}


def recap_steps(sid, st=None):
    """#613: one recap's earlier steps, asked for when its row is opened."""
    st = st or state()
    return {"earlier": next((r.get("earlier") or [] for r in st.get("recaps") or [] if r.get("sid") == sid), [])}
