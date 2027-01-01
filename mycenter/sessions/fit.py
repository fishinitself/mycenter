"""Which sessions work on an object and which only mention it (M-1, M-2), best first: live, then the most recent
(W-1). Every view that offers a session for an object asks here; a kind of object brings only its own tests."""
import datetime, re, time

from ..settings import config


def known(index, live_sessions):
    """The sessions to look at: those with a prompt, and the live ones by id. live_sessions: every agent's (AG-1, #810:
    board.base.known gives them), never one agent's list standing for all of them."""
    live = {s["entry"].get("id"): s for s in live_sessions}
    with index.lock:
        entries = [e for e in index.entries.values() if e.n_prompts]
    return entries, live


def quiet(last_ts, now=None, days=None):
    """M-11: whole days a session has been silent when that is quiet_days or more, else 0."""
    days = config.get().get("quiet_days") if days is None else days
    if not days or not last_ts:
        return 0
    try:
        t = datetime.datetime.fromisoformat(str(last_ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0
    n = int(((now or time.time()) - t) // 86400)
    return n if n >= days else 0


def ctx_window(model, cfg=None):
    """The context window of a model: the longest matching prefix of context_window, else its default."""
    w = (cfg or config.get()).get("context_window") or {}
    best = max((k for k in w if k != "default" and (model or "").startswith(k)), key=len, default=None)
    return w.get(best) if best else (w.get("default") or 1000000)


def handover(e, now=None, cfg=None):
    """W-10: a closed session is better handed over than resumed when it is handover_days old or more, or its context
    was half full or more: a resumed one sends its whole history on every step after."""
    cfg = cfg or config.get()
    days = cfg.get("handover_days")
    if days and quiet(e.last_ts, now, days):
        return True
    return bool(e.ctx) and e.ctx >= ctx_window(e.model, cfg) / 2


def item(e, live, rank=1):
    """A session as the page shows it next to an object; a live one says how many days it is quiet (M-11). rank: how
    strongly it works on the object (W-1): 3 started for it or linked by hand, 2 named after it, 1 only wrote to it."""
    other = (live and live.get("agent")) or getattr(e, "agent", None)  # AG-1 (#333): another agent's session says so
    return {"sid": e.id, "live": bool(live), "rank": rank,
            "name": (live and live.get("name")) or e.title or e.ai_title or (other and (e.first_prompt or "")[:60]) or None,
            "tty": live and live.get("tty"), "app_id": live and live.get("app_id"), "status": live and live.get("status"),
            "last_ts": e.last_ts, "color": e.color, "quiet": quiet(e.last_ts) if live else 0,
            **({"agent": other} if other else {}),
            "handover": False if live or other else handover(e)}  # CX-13: a hand-off forks Claude's conversation only


def best_first(items):
    """W-1: live first; then the session the object is most its own (rank); then the latest."""
    return sorted(items, key=lambda s: (s["live"], s.get("rank", 1), s["last_ts"] or ""), reverse=True)


def split(entries, live, works, mentions):
    """(sessions that work on the object, sessions that only mention it), each best first. works(e, live) and
    mentions(e, live) are the kind's own tests."""
    strong, mention = [], []
    for e in entries:
        lv = live.get(e.id)
        w = works(e, lv)  # True, or a rank (W-1)
        if w:
            strong.append(item(e, lv, 1 if w is True else int(w)))
        elif mentions(e, lv):
            mention.append(item(e, lv))
    return best_first(strong), best_first(mention)


def named(name, title, branch, first_prompt, wrote=()):
    """What names a session's work (M-1): its name, its title, its branch, the first word of its first prompt (a key or
    a link to it: "ABC-1: fix it" names ABC-1, "like in ABC-1, fix it" only mentions it), and the issues it created or
    changed in their tracker."""
    return " ".join(filter(None, [name, title, branch, *(first_prompt or "").split(None, 1)[:1], *(wrote or [])]))


def key_in(key, text):
    """The key as a whole word: ABC-1 is not in ABC-12, nor in XABC-1."""
    return bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(key) + r"(?!\d)", text or ""))


def for_key(key, entries, live, linked):
    """An issue key: a session works on it when linked to it, or named after it, on its branch or started with it;
    it mentions it when the key only appears in its text."""
    def works(e, lv):  # W-1: how strongly: started for it or linked (3), named after it (2), only wrote to it (1)
        if e.id in linked:
            return 3
        if key_in(key, named(lv and lv.get("name"), e.title, e.branch, e.first_prompt)):
            return 2
        return 1 if key in (getattr(e, "wrote", None) or []) else 0
    return split(entries, live, works, lambda e, lv: key in (e.keys or []))


def own_sessions(sid, keys, st, live, index):
    """{key: {sid, live, name}} for this card's keys that have a session of their own: one started for the key (other
    than this one), a live session named after it, or a live one that created or changed it in its tracker (M-1).
    live: [session dicts]."""
    out, tasks = {}, st.get("tasks", {})
    live_ids = {x["entry"].get("id") for x in live}
    for k in keys:
        sids = [x for x in tasks.get(k, []) if x and x != sid]
        own = next((x for x in reversed(sids) if x in live_ids), None) or (sids[-1] if sids else None)
        if not own:  # started in the Claude app (its id was unknown), or by hand: a live session named after the key
            own = next((x["entry"].get("id") for x in live if x["entry"].get("id") != sid
                        and ((x.get("name") or x["entry"].get("title") or "") + " ").startswith(k + " ")), None)
        if not own:
            own = next((x["entry"].get("id") for x in live if x["entry"].get("id") != sid and k in (x["entry"].get("wrote") or [])), None)
        if not own:
            continue
        e = index.entries.get(own)
        if own not in live_ids and not e:  # its transcript is gone
            continue
        name = next((x.get("name") for x in live if x["entry"].get("id") == own), None) or (e and (e.title or e.ai_title)) or own[:8]
        out[k] = {"sid": own, "live": own in live_ids, "name": name}
    return out


def roles(sid, keys, linked, hidden, own, branch_prs, prs, by_url, names=""):
    """CARD-7: the objects of a live session's card, each with its one role for the card, decided here and drawn by the
    page: "own" (the session works on it, M-1), "owned" (another session has it), "mention" (M-2), "hidden" (M-10).

    keys: the issue keys the session names, newest first; linked: the keys linked to it by hand (unlinked only there);
    names: what names its work (named()): a key there is its own too (M-1); hidden: the keys and
    pull request links hidden from its card; own: own_sessions() for its keys; branch_prs: its branch's pull requests
    ({url, label, state}); prs: the pull request links it names; by_url: the board's pull requests by link, each with
    its sessions and card_of. Tasks come first (linked ones first), then pull requests (the branch's first). An own
    object also names another session that has it ("owner"), so the card can point there."""
    hid, out = set(hidden or []), []
    for k in dict.fromkeys([*linked, *keys]):
        mine, o = k in linked or key_in(k, names), own.get(k)
        other = o if o and o["sid"] != sid and (o["live"] or not mine) else None
        role = "own" if mine else "hidden" if k in hid else "owned" if other else "mention"
        out.append({"kind": "task", "ref": k, "role": role, "owner": other, "linked": k in linked})
    branch = {p["url"]: p for p in branch_prs or []}
    # CARD-9: pull requests in one steady order, the newest (the highest number) first, not by when the text named them
    pr_no = lambda u: int(m[1]) if (m := re.search(r"(\d+)/?$", u)) else 0
    for u in sorted(dict.fromkeys([*branch, *prs]), key=lambda u: (-pr_no(u), u)):
        b = by_url.get(u)
        mine = u in branch or bool(b and b.get("card_of") == sid)
        s = None if mine or not b else next((x for x in b.get("sessions") or [] if x["sid"] != sid), None)
        other = s and {"sid": s["sid"], "live": s["live"], "name": s.get("name") or s["sid"][:8]}
        role = "own" if mine else "hidden" if u in hid else "owned" if other else "mention"
        p = branch.get(u) or {}
        out.append({"kind": "pr", "ref": u, "role": role, "owner": other, "label": p.get("label"), "state": p.get("state"),
                    "me": bool(b and b.get("needs_me"))})  # CARD-9: it waits for me (the board's turn, turn.needs_me)
    return out


def made_prs(branch_prs, pr_links, keep=None):
    """CARD-7 (M-1): the pull requests a session works on: its branch's, and the ones it created (its pr-link records,
    whatever the branch: a session on main makes its pull requests from other worktrees), each once. keep: for a live
    session, only the created ones still in view (open on the board, or named by the session), so a long session's
    hundreds of merged pull requests do not flood its card."""
    seen = {p["url"] for p in branch_prs or []}
    return [*(branch_prs or []), *({"url": u} for u in dict.fromkeys(pr_links or []) if u not in seen and (keep is None or u in keep))]


# CARD-13: the branches that are no one task's work: no lookup of their pull requests and builds, no node in a tree
DEFAULT_BRANCHES = ("master", "main")


def tree(objects, branch, lk, text_tc):
    """CARD-8: a live card's objects as a tree. objects: roles() (in its order); branch: the session's branch; lk: the
    branch's links (links.get: branch_url, repo, tc chains); text_tc: build links the session names.

    Roots are the own objects: each own task, with the branch under the task named in it (else under the first task
    linked by hand); under the branch its pull requests and build chains (a chain holds its builds); an own pull request
    of no branch is a root of its own, and so is the branch when no own task takes it. Then the groups: owned (another
    session has it), mention, hidden. A node keeps its place in today's order ("i"), so a page can lay it out flat."""
    lk = lk or {}
    nodes = [{**o, "i": i, "children": []} for i, o in enumerate(objects)]
    own = [n for n in nodes if n["role"] == "own"]
    tasks = [n for n in own if n["kind"] == "task"]
    branch_prs = {p["url"] for p in lk.get("prs") or []}
    chains, chain_ids = [], set()
    for j, g in enumerate(lk.get("tc") or []):
        chain_ids |= {str(m["id"]) for m in g["members"]}
        url = g["root"]["url"] if g["count"] == 1 else g["chain_url"]
        chains.append({"kind": "chain", "ref": url, "role": "own", "i": j, "tc": g, "children": []})
    roots = []
    if branch and branch not in DEFAULT_BRANCHES:
        b = {"kind": "branch", "ref": branch, "role": "own", "url": lk.get("branch_url"), "repo": lk.get("repo"),
             "children": [n for n in own if n["kind"] == "pr" and n["ref"] in branch_prs] + chains}
        home = next((t for t in tasks if key_in(t["ref"], branch)), None) or next((t for t in tasks if t.get("linked")), None)
        (home["children"] if home else roots).append(b)
    else:
        b = None
    under = {id(n) for n in (b["children"] if b else [])}
    roots = [n for n in own if id(n) not in under] + roots
    groups = {"owned": [n for n in nodes if n["role"] == "owned"], "mention": [n for n in nodes if n["role"] == "mention"],
              "hidden": [n for n in nodes if n["role"] == "hidden"]}
    for j, u in enumerate(dict.fromkeys(text_tc or [])):
        m = re.search(r"(\d+)(?:&|$)", u)
        if not (m and m[1] in chain_ids) and u not in {c["ref"] for c in chains}:
            groups["mention"].append({"kind": "build", "ref": u, "role": "mention", "i": j, "children": []})
    return {"roots": roots, "groups": groups}


def titled(tree, issues, by_url, branch_prs=(), pr_titles=None, missing=()):
    """CARD-23: the tree with each node's title and state: an issue's from its Jira (issues: titles.get), a PR's from
    the board's PR list or its branch's lookup, else from its own link (pr_titles: titles.get_prs, with its state). A
    node whose title is not known yet has none; an issue its tracker has not (missing: titles.missing) says so."""
    prs, pt = {p["url"]: p for p in branch_prs or []}, pr_titles or {}

    def walk(ns):
        for n in ns:
            if n["kind"] == "task" and n["ref"] in issues:
                t = issues[n["ref"]]
                n.update(title=t["title"], status=t["status"], done=t["done"])
            elif n["kind"] == "task" and n["ref"] in missing:
                n["missing"] = True
            elif n["kind"] == "pr":
                p = by_url.get(n["ref"]) or prs.get(n["ref"]) or {}
                if p.get("title"):
                    n["title"] = p["title"]
                elif n["ref"] in pt:
                    n["title"] = pt[n["ref"]]["title"]
                    if not n.get("state") and n["ref"] not in by_url:  # a PR no longer open shows how it ended
                        n["state"] = pt[n["ref"]]["state"]
            walk(n.get("children") or [])
    walk(tree["roots"])
    for g in tree["groups"].values():
        walk(g)
    return fold_done(tree)


ENDED = {"MERGED", "CLOSED", "DECLINED"}


def done(n):
    """A finished object: a closed issue, a pull request merged or closed."""
    return bool(n.get("done")) or (n["kind"] == "pr" and (n.get("state") or "").upper() in ENDED)


def fold_done(tree):
    """CARD-8: the finished roots go to a group of their own ("done"), when there are two or more of them, so a
    session that made many pull requests shows what is still going on first. M-0n (#627 J): every node says whether it
    is finished (done), so no view decides it again from a pull request's state."""
    def mark(ns):
        for n in ns or []:
            if done(n):
                n["done"] = True
            mark(n.get("children"))
    mark(tree["roots"])
    for g in tree["groups"].values():
        mark(g)
    fin = [n for n in tree["roots"] if done(n)]
    if len(fin) >= 2:
        tree["roots"] = [n for n in tree["roots"] if not done(n)]
        tree["groups"] = {"done": fin, **tree["groups"]}
    return tree


def pr_refs(tree):
    """The pull request links of a tree."""
    out = []

    def walk(ns):
        for n in ns:
            if n["kind"] == "pr":
                out.append(n["ref"])
            walk(n.get("children") or [])
    walk(tree["roots"])
    for g in tree["groups"].values():
        walk(g)
    return out


def task_refs(tree):
    """The issue keys of a tree, for titles.get."""
    out = []

    def walk(ns):
        for n in ns:
            if n["kind"] == "task":
                out.append(n["ref"])
            walk(n.get("children") or [])
    walk(tree["roots"])
    for g in tree["groups"].values():
        walk(g)
    return out
