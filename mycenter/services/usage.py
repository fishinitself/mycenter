"""CFG-16: what the board's own model calls cost. Each claude -p it runs (a recap, the Radar's check, a list's
queries, a handoff) is one line in usage.jsonl: its purpose, model, tokens and cost as Claude Code reports them (the
cost at API list prices); summary() adds them up by purpose, for today and the last 7 days."""
import json, os, threading, time

from ..settings import config

KEEP_DAYS = 30
PURPOSES = ("recaps", "close_note", "radar_check", "lists", "handoff")
_lock = threading.Lock()


def path():
    return os.path.join(config.DATA, "usage.jsonl")


def record(purpose, d, now=None):
    """One call's line, from claude -p's JSON answer d."""
    u = d.get("usage") or {}
    rec = {"ts": now or time.time(), "purpose": purpose or "other", "model": next(iter(d.get("modelUsage") or {}), None),
           "in": int(u.get("input_tokens") or 0), "out": int(u.get("output_tokens") or 0),
           "cache_write": int(u.get("cache_creation_input_tokens") or 0), "cache_read": int(u.get("cache_read_input_tokens") or 0),
           "cost": float(d.get("total_cost_usd") or 0)}
    with _lock, config.private_open(path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def _day_start(now):
    lt = time.localtime(now)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def summary(now=None):
    """{"rows": [{purpose, today, week}], "total": {today, week}}; each period {calls, tokens (input, output and cache
    writes), cache_read, cost}. Lines older than KEEP_DAYS are dropped from the file."""
    now = now or time.time()
    day0, week0, keep0 = _day_start(now), now - 7 * 86400, now - KEEP_DAYS * 86400
    recs, old = [], 0
    with _lock:
        try:
            with open(path(), encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("ts", 0) < keep0:
                        old += 1
                    else:
                        recs.append(r)
        except OSError:
            old = 0  # ARCH-22 (#804): a log not read whole is never rewritten from the part that was
        if old:
            with config.private_open(path() + ".tmp", encoding="utf-8") as f:
                f.writelines(json.dumps(r) + "\n" for r in recs)
            os.replace(path() + ".tmp", path())

    def add(recs):
        return {"calls": len(recs), "tokens": sum(r["in"] + r["out"] + r["cache_write"] for r in recs),
                "cache_read": sum(r["cache_read"] for r in recs), "cost": round(sum(r["cost"] for r in recs), 4)}
    seen = list(PURPOSES) + sorted({r["purpose"] for r in recs} - set(PURPOSES))
    rows = [{"purpose": p, "today": add([r for r in recs if r["purpose"] == p and r["ts"] >= day0]),
             "week": add([r for r in recs if r["purpose"] == p and r["ts"] >= week0])} for p in seen]
    return {"rows": rows, "total": {"today": add([r for r in recs if r["ts"] >= day0]), "week": add([r for r in recs if r["ts"] >= week0])}}
