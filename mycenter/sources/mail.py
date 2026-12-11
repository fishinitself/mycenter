"""Mail as a source of events for the Radar (docs/rules.md, MAIL-1..MAIL-6), not a mail client.

The board reads the unread mail of the inbox of each mailbox (mailboxes.py: Exchange, Gmail) and never changes it
(MAIL-1). A mail is a candidate when a person wrote it to me: one of my names is in "To" and the sender is not a robot
(MAIL-2); only candidates are items. A robot's mail is not shown: it only makes the board read pull requests and issues
again sooner (MAIL-4). There are no mail rules, groups, folders or searches (MAIL-6).
Config "mail": {interval, unread_limit, my_names, robot_patterns}; a mailbox's "read_mail": false leaves its mail out.
"""
import re, threading, time

from ..settings import config as cfgmod
from ..settings import confgate
from ..rules import patterns
from . import feed
from . import mailboxes
from ..services import issuekeys

DEFAULT_ROBOTS = [r"no-?reply", r"notification", r"\bjira\b", r"confluence", r"bitbucket", r"github", r"teamcity",
                  r"gitlab", r"jenkins", r"sonar", r"renovate", r"dependabot", r"mailer-daemon", r"postmaster", r"-ldap-user",
                  r"service ?desk", r"help ?desk"]
_lock = threading.Lock()
_state: dict = {"items": [], "ts": 0, "errors": [], "why": []}
# why: per mail of the last poll, what made it a candidate or not (for explain)
_bodies: dict = {}       # id -> (change key, preview, keys)
_seen_ids = set()  # robot mails already used as a signal
on_signal = {"pr": None, "jira": None}  # set by the server: callables for an early poll


def rules():
    c = mailboxes.config().get("mail")
    return c if isinstance(c, dict) else ({} if c else None)


def enabled():
    return rules() is not None and bool(mailboxes.boxes())


def robot_senders(rl=None):
    """MAIL-2: the senders of robots' mail: "robot_patterns", or the built-in list."""
    rl = (rules() if rl is None else rl) or {}
    return rl.get("robot_patterns") or DEFAULT_ROBOTS


def _my_names(box):
    rl = rules() or {}
    if rl.get("my_names"):
        return [n.lower() for n in rl["my_names"]]
    return box.my_names()


def _previews(box, ids):
    need = [(i, ck) for i, ck in ids if _bodies.get(i, (None,))[0] != ck]
    if not need:
        return
    key_rx = issuekeys.key_re()
    cks = dict(need)
    for iid, body in box.bodies(need).items():
        # drop quoted history and signatures as far as cheaply possible
        body = re.split(r"\n(?:From|От|Sent|Отправлено):\s|\n-{2,}\s*Original Message|\n_{5,}", body)[0]
        text = re.sub(r"\s+", " ", body).strip()
        _bodies[iid] = (cks.get(iid), text[:700], list(dict.fromkeys(key_rx.findall(body)))[:6])


def verdict(m, my_names, robots):
    """MAIL-2: "me" (a person wrote it to me: a candidate), "robot" (a robot's), or "other" (to others, in copy).
    robots: the compiled pattern of robots' senders, or None."""
    if robots and (robots.search(m["addr"]) or robots.search(m["from"])):
        return "robot"
    return "me" if any(n in (m.get("to") or "") for n in my_names) else "other"


def poll():
    rl = rules() or {}
    robots = patterns.rx(robot_senders(rl))
    key_rx, pr_rx = issuekeys.key_re(), cfgmod.pr_re()
    errors, items, ids, stale, why = [], [], set(), [], []
    signal = {"pr": False, "jira": False}
    boxes = mailboxes.boxes()
    said = lambda box, e: f"{box.key}: {e}" if len(boxes) > 1 else e  # several boxes: whose error it is
    try:
        for box in boxes:
            try:
                _, raw, errs = box.fetch(int(rl.get("unread_limit", 100)))
                errors += [said(box, e) for e in errs]
            except Exception as e:  # the box is unreachable for now: its mail from the last poll stays
                errors.append(said(box, cfgmod.err_text(e)))
                with _lock:
                    stale += [i for i in _state["items"] if i.get("box", "exchange") == box.key]
                continue
            me = _my_names(box)
            mine = []
            for m in raw:
                if not m["id"] or m["id"] in ids:
                    continue
                ids.add(m["id"])
                v = verdict(m, me, robots)
                why.append({"id": m["id"], "box": box.key, "subject": m["subject"], "from": m["from"], "addr": m["addr"],
                            "to": m["to"], "received": m["received"], "verdict": v, "my_names": me})
                if v == "robot":  # MAIL-4: not shown; a new one makes the board read its source sooner
                    if m["id"] not in _seen_ids:
                        _seen_ids.add(m["id"])
                        low = (m["addr"] + " " + m["from"]).lower()
                        signal["pr"] |= "bitbucket" in low or "github" in low
                        signal["jira"] |= "jira" in low or "service desk" in low or "servicedesk" in low
                    continue
                if v != "me":
                    continue
                p = {k: m[k] for k in ("id", "ck", "subject", "from", "addr", "received")}
                p.update(group="me", read=False, box=box.key, keys=list(dict.fromkeys(key_rx.findall(m["subject"])))[:6],
                         prs=pr_rx.findall(m["subject"]))
                mine.append(p)
            try:
                _previews(box, [(p["id"], p["ck"]) for p in mine])
            except Exception as e:
                errors.append(said(box, cfgmod.err_text(e)))
            for p in mine:
                p["web"] = box.web(p["id"])
                _, preview, body_keys = _bodies.get(p["id"], (None, "", []))
                p["preview"] = preview
                p["keys"] = list(dict.fromkeys(p["keys"] + body_keys))[:6]
                items.append({k: v for k, v in p.items() if k != "ck"})
        if _state["ts"]:  # not on the first poll: every robot mail then is "new"
            for k in ("pr", "jira"):
                if signal[k] and on_signal.get(k):
                    on_signal[k]()
        items += stale
        if len(boxes) > 1:  # several boxes: newest first, as one box gives its mail
            items.sort(key=lambda p: p["received"] or "", reverse=True)
        with _lock:
            _state.update(items=items, why=why)
    except Exception as e:
        errors.append(cfgmod.err_text(e))
    with _lock:
        _state.update(ts=time.time(), errors=errors)


def refresh_soon():
    FEED.refresh_soon()


def explain(query, limit=10):
    """Why the unread mail of the last poll matching query (its id, or a part of its subject, sender or address) is on
    the Radar or not (MAIL-2): a person's mail to me, a robot's, or to others."""
    q = (query or "").strip().lower()
    with _lock:
        why = list(_state["why"])
    says = {"me": "a person wrote it to me (one of my names is in To, the sender is no robot): on the Radar",
            "robot": "a robot's mail (robot_patterns, or the built-in list): not shown; it only makes the board read its source sooner",
            "other": "none of my names is in To: not on the board"}
    out = []
    for w in why:
        if q and not (w["id"].lower() == q or q in w["subject"].lower() or q in w["from"].lower() or q in w["addr"].lower()):
            continue
        out.append({**{k: w.get(k) for k in ("id", "box", "subject", "from", "addr", "to", "received", "verdict")},
                    "decided_by": says[w["verdict"]], "my_names": w["my_names"]})
        if len(out) >= limit:
            break
    return out


def snapshot():
    with _lock:
        return {"items": list(_state["items"]), "ts": _state["ts"], "errors": list(_state["errors"]), "enabled": enabled()}


FEED = feed.register(feed.Feed("mail", poll=lambda: poll(), enabled=lambda: enabled(), snapshot=lambda: snapshot(), rules=lambda: rules(),
                               interval=90, minimum=30))


OLD_KEYS = ("rules", "keep_patterns", "noise_patterns", "flagged_limit")
_BOX_KEY = {"gmail": lambda c: "gmail:" + (c.get("user") or "").lower(), "exchange": lambda c: "exchange"}


@confgate.refusal
def refused(p):
    """CFG-21, MAIL-6: mail rules, mail lists and the old pattern keys are no longer read; a change from Claude that writes
    them is refused with what does work, instead of being dropped by the conversion below."""
    m = p.get("mail") if isinstance(p.get("mail"), dict) else {}
    old = [k for k in OLD_KEYS if m.get(k) is not None]
    ls = p.get("lists") if isinstance(p.get("lists"), list) else []
    if not old and not any(isinstance(x, dict) and (x.get("preset") == "mail" or x.get("mail_rules")) for x in ls):
        return None
    return ("the board has no mail rules or mail lists (MAIL-6)" + (f": mail.{', mail.'.join(old)} is not read" if old else "")
            + ". A mail comes to the Radar when a person wrote it to one of mail.my_names and the sender is no robot: to keep a "
            "sender's mail off, add it to mail.robot_patterns (it replaces the built-in list: keep those); to stop a mailbox, set read_mail: false on it. Subjects and "
            "folders cannot be matched")


@confgate.conversion
def converted(cfg):
    """MAIL-6: the mail rules of a board that was a mail client, read as what is left of them. A rule that hides a whole
    mailbox leaves that mailbox's mail out ("read_mail": false); the senders of rules that made mail a notification,
    noise or hidden become robots' senders; the rest (subjects, groups) has nothing to do now. The Mail list goes."""
    ls = cfg.get("lists") if isinstance(cfg.get("lists"), list) else []
    mail = cfg.get("mail") if isinstance(cfg.get("mail"), dict) else None
    old = [x for x in ls if isinstance(x, dict) and x.get("preset") == "mail"]
    if not old and not (mail and any(k in mail for k in OLD_KEYS)):
        return cfg
    rs = [r for x in old for r in x.get("mail_rules") or [] if isinstance(r, dict)]
    rs += [r for r in (mail or {}).get("rules") or [] if isinstance(r, dict)]
    out = {**cfg, "lists": [x for x in ls if x not in old]}
    off = {r["box"] for r in rs if r.get("action") == "hide" and r.get("box")
           and not any(patterns.vals(r.get(k)) for k in ("from", "to", "subject"))}
    senders = [s for r in rs if r.get("action") in ("robot", "noise", "hide") and not patterns.vals(r.get("to"))
               and not patterns.vals(r.get("subject")) for s in patterns.vals(r.get("from"))]
    m = {k: v for k, v in (mail or {}).items() if k not in OLD_KEYS}
    if senders:
        have = list(m.get("robot_patterns") or DEFAULT_ROBOTS)
        m["robot_patterns"] = have + [s for s in senders if s not in have]
    if mail is not None or senders:
        out["mail"] = m
    for kind, key in _BOX_KEY.items():
        v = out.get(kind)
        confs = v if isinstance(v, list) else [v] if isinstance(v, dict) else []
        new = [{**c, "read_mail": False} if isinstance(c, dict) and key(c) in off else c for c in confs]
        if new != confs:
            out[kind] = new if isinstance(v, list) else new[0]
    return out


@confgate.check
def validate(cfg):
    """Problems of the mail section, as confgate.validate reports them."""
    out = []
    m = cfg.get("mail") if isinstance(cfg.get("mail"), dict) else {}
    for x in patterns.vals(m.get("robot_patterns")):
        if not confgate._rx_ok(x):
            out.append({"path": "mail.robot_patterns", "problem": f"{x!r} is not a valid regular expression (matches as plain text)"})
    return out
