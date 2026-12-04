#!/usr/bin/env python3
"""Where a board puts each item, by an old feed and by a list that is to replace it: the tiles, a session's card, or a
pill. Run while both are on (a test board with a copy of the config), or on two boards at once: the old code and the
new one, each with its own copy of the same config (--new-board); exits 1 when they differ.

  python3 bin/compare_placement.py --board http://127.0.0.1:7798 --old questions --list "Jira: what involves me"
  python3 bin/compare_placement.py --old issues --list "GitHub: involves me"

Placement before attention rules: they apply on top of either alike. Old feeds:
- questions (Jira news): waits for me → the card of its live session, else the tiles; for information → "for information";
- mail: unread mail to me → its live session's card, else the tiles; flagged; about work, in copy, notifications, noise;
- issues (GitHub issues): me → the tiles; assigned, mine, involved → the pills the page names "assigned to me",
  "opened by me", "involving me" (compare with a board in English).
"""
import argparse, json, sys, urllib.request


def get(board, path):
    with urllib.request.urlopen(board.rstrip("/") + path, timeout=120) as r:
        return json.load(r)


def live_owner(it):
    s = (it.get("sessions") or [None])[0]
    return s["sid"] if s and s.get("live") else None


def old_questions(board):
    out = {}
    for q in get(board, "/api/questions")["items"]:
        if q["category"] == "me":
            out[q["key"]] = "card" if live_owner(q) else "tiles"
        else:
            out[q["key"]] = "pill:for information"
    return out


ISSUE_PILLS = {"assigned": "assigned to me", "mine": "opened by me", "involved": "involving me"}  # as the page names them (English)


def old_issues(board):
    return {i["key"]: "tiles" if i["group"] == "me" else "pill:" + ISSUE_PILLS.get(i["group"], i["group"])
            for i in get(board, "/api/feed/issues")["items"]}


MAIL_PILLS = {"work": "about work", "cc": "in copy", "robot": "notifications", "noise": "noise"}  # as the page names them (English)


def old_mail(board):
    """As the Mail row and tiles placed mail: unread mail to me → its live session's card, else the tiles; flagged → its
    pill; the rest by group."""
    out = {}
    for m in get(board, "/api/mail")["items"]:
        if m["group"] == "me" and not m["read"]:
            out[m["id"]] = "card" if live_owner(m) else "tiles"
        elif m["flagged"]:
            out[m["id"]] = "pill:⚑ flagged"
        elif m["group"] in MAIL_PILLS:
            out[m["id"]] = "pill:" + MAIL_PILLS[m["group"]]
    return out


OLD = {"questions": old_questions, "issues": old_issues, "mail": old_mail}


def new_list(board, title):
    f = get(board, "/api/feed/lists")
    mails = {m["id"]: m for m in get(board, "/api/mail").get("items") or []} if any(it.get("mid") for it in f["items"]) else {}
    gids = [g for g, l in f["labels"].items() if l == title or l.startswith(title + ": ")]
    if not gids:
        sys.exit(f'no list "{title}" on the board (lists: {sorted(set(f["labels"].values()))})')
    out = {}
    for it in f["items"]:
        if it["group"] not in gids:
            continue
        key = it.get("mid") or it["key"]  # a mail by its id: as the page, its card is its mail's live session
        if it["urgent"]:
            out[key] = "card" if live_owner(mails.get(it.get("mid")) or it) else "tiles"
        else:
            label = f["labels"][it["group"]]
            out[key] = "pill:" + (label[len(title) + 2:] if label.startswith(title + ": ") else "(the list's own)")
    return out


def diff(old, new):
    """[(key, old placement, new placement)] where they differ (None: not shown)."""
    return [(k, old.get(k), new.get(k)) for k in sorted(set(old) | set(new)) if old.get(k) != new.get(k)]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--board", default="http://127.0.0.1:7798", help="the board with both, or the old one when --new-board is given")
    ap.add_argument("--new-board", help="a second board, running the code where the list replaces the old feed")
    ap.add_argument("--old", choices=sorted(OLD), required=True)
    ap.add_argument("--list", required=True, help="the title of the list that replaces the old feed")
    a = ap.parse_args()
    old, new = OLD[a.old](a.board), new_list(a.new_board or a.board, a.list)
    by = lambda d: {p: sum(1 for x in d.values() if x == p) for p in sorted(set(d.values()))}
    print(f"old ({a.old}): {len(old)} items {by(old)}")
    print(f'new ("{a.list}"): {len(new)} items {by(new)}')
    d = diff(old, new)
    for k, o, n in d:
        print(f"  {k}: {o} → {n}")
    print("same" if not d else f"{len(d)} differ")
    sys.exit(1 if d else 0)


if __name__ == "__main__":
    main()
