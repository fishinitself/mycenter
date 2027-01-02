"""MCP-1..MCP-10: what the sessions ask the board through the plugin's tool server (mcp/board.py), and what they tell
it. The tool server is a thin client: it sends its parent processes and the call here, and the answer is decided here,
from the same state the cards show, so a fix reaches the sessions already running."""
from .. import agents
import json
import re, time

from mycenter.board import radar, sessionops, views
from mycenter.sessions import actions, focus

KEY = re.compile(r"[A-Z][A-Z0-9]+-\d+")
STATES = {"working": "working", "permission": "waits for the user's permission", "question": "waits for the user's answer",
          "status": "waits for the user", "ready": "done, waits for the next task"}


def caller(pids, live, session=None):
    """MCP-1: the live session the tool server runs under: the first of its parent processes (nearest first) that is a
    session in Claude Code's registry. Looked up at each call: /clear and resume change the session in one process.
    CX-17: a Codex thread names itself (session): Codex's tool server serves all its threads, so no parent is one."""
    if session:
        own = next((s for s in live if s.get("agent") not in (None, "claude") and (s.get("entry") or {}).get("id") == session), None)
        if own:
            return own
    by_pid = {s.get("pid"): s for s in live}
    return next((by_pid[p] for p in pids or [] if p in by_pid), None)


def _nodes(nodes):
    for n in nodes or []:
        yield n
        yield from _nodes(n.get("children"))


def works_on(s, key):
    """M-1 as the card shows it: the key is one of the card's own objects."""
    tr = s.get("tree", {})
    return any(n.get("kind") == "task" and n.get("ref") == key for n in _nodes((tr.get("roots") or []) + ((tr.get("groups") or {}).get("done") or [])))


def _ago(sec):
    sec = max(0, int(sec))
    return f"{sec // 86400} d" if sec >= 86400 else f"{sec // 3600} h {sec % 3600 // 60} min" if sec >= 3600 else f"{sec // 60} min"


def _pr_name(url):
    """A pull request without a label: its repository and number from its link (.../repos/r/pull-requests/9 -> r#9)."""
    m = re.search(r"([^/]+)/pulls?(?:-requests)?/(\d+)/?$", url)
    return f"{m[1]}#{m[2]}" if m else url


def describe(s, now):
    e = s.get("entry") or {}
    code = (s.get("label") or {}).get("code")
    prs = [n.get("label") or _pr_name(n.get("ref") or "") for n in _nodes(s.get("tree", {}).get("roots")) if n.get("kind") == "pr"]
    bits = [f"session \"{s.get('name') or e.get('title') or e.get('ai_title') or e.get('id', '')[:8]}\" (id {e.get('id')})",
            f"{STATES.get(code, code or 'unknown')} for {_ago(now - (s.get('status_since') or now))}"]
    if e.get("branch"):
        bits.append(f"branch {e['branch']}")
    if prs:
        bits.append("pull requests " + ", ".join(prs))
    app = {"codex": "the ChatGPT app"}.get(s.get("agent") or "", "the Claude app")  # AG-1: whose app holds it
    bits.append("in a terminal tab" if s.get("tty") else f"in {app}" if s.get("app_id") or s.get("link") else "with no tab the board can bring forward")
    return "; ".join(bits)


def who_works_on(key, me, live, last_closed, now, notes=()):
    """MCP-2: the other live sessions that work on the key, else the last closed one; MCP-6: for a session new on the
    key, what the others left about it (notes). A plain answer for Claude."""
    sid = (me or {}).get("entry", {}).get("id")
    others = [s for s in live if s.get("entry", {}).get("id") != sid and works_on(s, key)]
    mine = bool(me) and works_on(me, key)
    out = [] if me else ["The board cannot tell which session this is: one of the sessions below may be this one."]
    if others:
        out.append(f"{key}: another live session works on it:" if len(others) == 1 else f"{key}: other live sessions work on it:")
        out += ["- " + describe(s, now) for s in others]
        out.append("Tell the user before doing any of the work, and offer to go there (go_to_session).")
    elif last_closed:
        out.append(f"{key}: no live session works on it; the last one that did is closed: \"{last_closed.get('name')}\" "
                   f"(id {last_closed.get('sid')}). The user can resume it from the board.")
    else:
        out.append(f"{key}: no other session works on it.")
    if notes and not mine:
        out.append("What earlier sessions left about it (newest last):")
        out += ["- " + n for n in notes]
    if me:
        out.append("This session already works on it on the board." if mine else
                   "If you go on with it here, call take_key so the board shows it as this session's task.")
    return "\n".join(out)


def waits_for_me(live, top, now, agent=None):
    """MCP-7: a plain answer: the live sessions that wait for the user, then the Radar's top (RAD-14). SRC-12: only what
    the caller's agent may get (agent: its name; None when the board cannot tell which session calls)."""
    from mycenter.agents import textgate
    about = lambda e: {**e["obj"], "src": textgate.src_of(e["obj"]) or ("mail" if e["kind"] == "mail" else None)}
    kept = [e for e in top if textgate.allows(agent, about(e))]
    held, top = len(top) - len(kept), kept
    out = []
    ss = [s for s in live if s.get("lane") == "me"]
    out.append(f"Sessions that wait for the user ({len(ss)}):" if ss else "No session waits for the user.")
    out += ["- " + describe(s, now) for s in ss]
    names = {(s.get("entry") or {}).get("id"): s.get("name") or (s.get("entry") or {}).get("title") or "" for s in live}
    def at(o):  # RAD-7 "In work": the live session that works on it
        sid = o.get("card_of")
        return f' (a live session works on it: "{names.get(sid) or sid[:8]}", id {sid})' if sid else ""
    of = lambda *kinds: [e["obj"] for e in top if e["kind"] in kinds]
    cal, prs, mail = of("cal"), of("pr", "review"), of("mail")
    items = [e["obj"] for e in top if e["kind"] not in ("cal", "pr", "review", "mail")]
    if cal:
        out.append(f"Meetings ({len(cal)}):")
        out += [f"- {e.get('subject') or '—'} {('now' if radar.epoch(e.get('start')) <= now else 'starts soon') if e.get('soon') else 'invitation not answered'}"
                f", {e.get('start')} to {e.get('end')} {e.get('join') or e.get('web') or ''}".rstrip() for e in cal]
    if prs:
        out.append(f"Pull requests ({len(prs)}):")
        out += [f"- {'review: ' if p.get('role') == 'reviewer' else ''}{p.get('repo')}#{p.get('id')} {p.get('title')} {p.get('url')}{at(p)}" for p in prs]
    if mail:
        out.append(f"Mail ({len(mail)}):")
        out += [(f"- {m.get('subject') or '—'} (from {m.get('from')}) {m.get('web') or ''}".rstrip() + at(m)) for m in mail]
    if items:
        out.append(f"Issues and lists ({len(items)}):")
        out += [f"- {(it.get('key') or '') + ' ' if it.get('key') else ''}{it.get('title')}{' — ' + it['sub'] if it.get('sub') else ''} {it.get('url') or ''}".rstrip() + at(it)
                + (f" (Teams item {it['id']}: a reply goes with teams_reply)" if textgate.src_of(it) == "teams" and it.get("to") else "")
                for it in items]
    if not top:
        out.append("Nothing else waits for the user on the board's Radar.")
    out.append("Left out: what the user marked seen." + (f" Also {held} item(s) whose source's text may not go to this session's agent"
               " (the source's rule in the board's settings)." if held else ""))
    return "\n".join(out)


TR_NO_SESSION = "The board cannot tell which session this is, so nothing was sent."
TR_NOT_SENT = ("Not sent: the user cancelled it in the system's dialog, or the dialog timed out. Do not try again unless the "
               "user asks.")


def teams_reply(me, args):
    """TEAMS-12 (#435): a session replies in Teams to a chat or thread on the Radar now, as the user. It is TEAMS-6's
    sending: the system's dialog shows where it goes and the text, and only the user's click on Send there sends it.
    Only a known session whose agent Teams' text may reach (SRC-12, TEAMS-7) gets as far as the dialog."""
    from mycenter.agents import textgate
    from mycenter.board import teamssend
    from mycenter.settings import i18n
    from mycenter.sources import teams
    if not me:
        return TR_NO_SESSION
    agent = agents.of(me).name
    if textgate.why_not(agent, "teams"):
        return (f"Teams' rule in the board's settings keeps Teams away from this session's agent ({agent}), so nothing was "
                "sent. The user can reply on the board's Radar (Reply).")
    want, text = str(args.get("item") or "").strip(), str(args.get("text") or "")
    items = teams.snapshot()["items"]
    hit = [i for i in items if i.get("id") == want] or [i for i in items if want and (i.get("where") or "").lower() == want.lower()]
    if len(hit) != 1:
        return ("No single Teams chat or thread on the board's Radar matches that item, so nothing was sent. Use the item id "
                "the task or what_waits_for_me gave.")
    try:
        r = teamssend.send(hit[0]["id"], text)
    except i18n.UserError as ex:
        return f"Not sent: {ex}."
    return f"Sent to Teams ({hit[0].get('where') or 'the chat'}) after the user clicked Send." if r.get("sent") else TR_NOT_SENT


def teams_message(me, args):
    """TEAMS-13 (#509): a session writes to a person in Teams, as the user, even with no chat between them yet. The
    person is found in the organization's directory; only one match goes on (an exact address wins), else the session
    is told whom it matched. Then TEAMS-6's way: the system's dialog names the person and shows the text."""
    from mycenter.agents import textgate
    from mycenter.board import teamssend
    from mycenter.services.kinds.teams import TeamsError
    from mycenter.settings import i18n
    if not me:
        return TR_NO_SESSION
    agent = agents.of(me).name
    if textgate.why_not(agent, "teams"):
        return (f"Teams' rule in the board's settings keeps Teams away from this session's agent ({agent}), so nothing was "
                "sent. The user can write on the board's Radar (Write in Teams).")
    who, text = str(args.get("person") or "").strip(), str(args.get("text") or "")
    ws = teamssend.writers()
    if not ws:
        return ("New Teams chats are off in the board's settings (Settings → Sources → Teams → New chats), so nothing was "
                "sent. Tell the user; turning it on and signing in again is theirs.")
    try:
        found = teamssend.people(ws[0]["inst"], who)["people"]
    except (i18n.UserError, TeamsError) as ex:
        return f"Not sent: {ex}."
    exact = [p for p in found if who.lower() in (p["mail"].lower(), p["name"].lower())]
    hit = exact if len(exact) == 1 else found
    if not hit:
        return f"No one in the organization's directory matches {who!r}, so nothing was sent."
    if len(hit) > 1:
        return ("More than one person matches, so nothing was sent. Ask the user which one, then call again with their "
                "address: " + "; ".join(f"{p['name']} <{p['mail']}>" + (f" ({p['title']})" if p["title"] else "") for p in hit[:10]))
    try:
        r = teamssend.write(ws[0]["inst"], hit[0]["id"], text)
    except (i18n.UserError, TeamsError) as ex:
        return f"Not sent: {ex}."
    return f"Sent to {r.get('to')} in Teams after the user clicked Send." if r.get("sent") else TR_NOT_SENT


TELL_MAX = 4000


def tell_session(me, live, args):
    """MCP-10 (#714): a session passes a text to another live session the way the board hands a task over (ask_route):
    typed into its tab with Enter pressed apart, so Claude Code does not keep it as an unsent paste (S-10), or given to
    its agent's queue (Codex's), and kept as an assignment (ASG-1). The text says which session it is from, so the
    session it reaches does not take it for the user's own words."""
    from mycenter.board import asks
    from mycenter.settings import i18n
    if not me:
        return TR_NO_SESSION
    want, text = str(args.get("session") or "").strip(), str(args.get("text") or "").strip()
    s = next((x for x in live if x.get("entry", {}).get("id") == want), None)
    if not s:
        return f"No live session with id {want!r} on the board, so nothing was sent."
    if s is me:
        return "That is this session, so nothing was sent."
    if not text or len(text) > TELL_MAX:
        return f"Use a text of 1 to {TELL_MAX} characters. Nothing was sent."
    name = me.get("name") or me["entry"]["id"]
    said = f'[From the session "{name}" ({agents.of(me).label}) through MY CENTER, not from the user] {text}'
    try:
        r = asks.ask_route(asks._items(want), said, want, title=f"From {name}", paste=False)
    except agents.base.Unsure:  # ASG-22 (#818): it may have gone: never "not sent", which a caller would send again
        return ("Not known whether it arrived: the send got no answer in time, and it may have gone. Do not send it "
                "again: the board shows it to the user as unsure, to send again or drop.")
    except i18n.UserError as ex:
        return f"Not sent: {ex}."
    if not r:
        return "The board could not reach that session, so nothing was sent."
    if r["result"] == "queued_app":
        return "Handed to that session: its app gives it the text when its current turn ends."
    return "Handed to that session: it gets the text, submitted, as soon as it can take it (now, if it is idle)."


def call(tool, b):
    """A tool call from a session: {pids, args} -> {text}."""
    args = b.get("args") or {}
    from . import cfgtools
    if tool == "_tools":  # MCP-8: the config tools with their registries' values as of now, for the tool server's list
        return {"text": json.dumps(cfgtools.tools())}
    if tool in {t["name"] for t in cfgtools.tools()}:
        return {"text": cfgtools.text(tool, args)}
    st = views.state()
    live, now = st["live"], time.time()
    me = caller(b.get("pids"), live, b.get("session"))
    if tool == "set_focus":  # MCP-9
        if not me or (b.get("session") and me["entry"]["id"] != b["session"]):
            return {"text": "No matching live session. Focus unchanged."}
        if not focus.set_goal(me["entry"], args.get("focus")):
            return {"text": "Use a short goal of 1 to 60 characters. Focus unchanged."}
        return {"text": "Focus updated for this session."}
    if tool == "go_to_session":  # MCP-4
        want = str(args.get("session") or "").strip()
        s = next((x for x in live if x.get("entry", {}).get("id") == want), None)
        if not s:
            return {"text": f"No live session with id {want!r} on the board."}
        link = s.get("link") or (s.get("app_id") and "claude://code/continue?session=" + s["app_id"])
        if link:  # AG-1: its app opens it (the Claude app, Codex's desktop)
            actions.open_url(link)
            return {"text": "Its app opens that session."}
        if not s.get("tty"):
            return {"text": "That session has no terminal tab the board can bring forward."}
        r = agents.of(s).focus(s)
        return {"text": "Its tab is in front now." if r == "ok" else "The board could not find its tab."}
    if tool == "tell_session":  # MCP-10
        return {"text": tell_session(me, live, args)}
    if tool == "teams_reply":  # TEAMS-12
        return {"text": teams_reply(me, args)}
    if tool == "teams_message":  # TEAMS-13
        return {"text": teams_message(me, args)}
    if tool == "what_waits_for_me":  # MCP-7
        agent = agents.of(me).name if me else ("codex" if b.get("session") else None)  # CX-17: Codex names its thread
        return {"text": waits_for_me(live, radar.now_top()["top"], now, agent)}
    key = str(args.get("key") or "").strip().upper()
    if not KEY.fullmatch(key):
        return {"text": f"{key!r} is not an issue key (like ABC-123)."}
    if tool == "who_works_on":  # MCP-2
        from mycenter.board import base
        from mycenter.sessions import fit
        sid = (me or {}).get("entry", {}).get("id")
        own = fit.own_sessions(sid, [key], actions.load_state(), agents.live_sessions(base.INDEX), base.INDEX).get(key)
        return {"text": who_works_on(key, me, live, own if own and not own["live"] else None, now, base.task_notes(key, but=sid))}
    if tool == "take_key":  # MCP-5
        if not me:
            return {"text": "The board cannot tell which session this is, so nothing was linked."}
        sid = me["entry"]["id"]
        sessionops.link({"sid": sid, "key": key})
        others = [s for s in live if s.get("entry", {}).get("id") != sid and works_on(s, key)]
        return {"text": f"{key} is now this session's task on the board (the user can unlink it on the card)."
                + ("".join("\nNote: " + describe(s, now) + " works on it too." for s in others))}
    return {"text": f"Unknown tool {tool!r}."}
