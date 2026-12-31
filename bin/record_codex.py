#!/usr/bin/env python3
"""CX-22 (#301): record the shape of Codex's own session records (rollouts) for the tests, never their texts.

    python3 bin/record_codex.py [--check]

Reads, never changes, the rollouts under $CODEX_HOME (~/.codex) sessions/ and archived_sessions/, and writes
tests/recorded/codex/rollout.json: one record of each kind seen (the record's `type` and its payload's `type`), with
every key Codex wrote and the type of every value. Only the values the board decides on stay (KEEP: a record's kind,
a message's role, a tool's name...); every other string is "<str>", numbers 0, times and ids fixed fake ones; a map
whose keys are data (an MCP server's name, a variable) keeps one entry with its key "<key>". The kinds come in the
order Codex wrote them first. Run it after a Codex update: a new kind or a new key shows in the diff, and
tests/test_codex_recorded.py fails until the reader is told about the kind (codexlog.HANDLED or IGNORED).

It also writes tests/recorded/codex/thread_list.json: the shape of a thread in a real `codex app-server`'s thread/list
answer, from a Codex home made here (a thread planted in it) and thrown away, never the user's: the demo's stand-in
lists its threads in this shape (DEMO-13). A value Codex gave as null there (gitInfo: the planted thread has no git)
stays null: its inner shape is not known.

--check writes nothing: exits 1 when the shapes differ from the recording."""
import argparse, glob, json, os, re, shutil, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tests", "recorded", "codex", "rollout.json")
THREADS = os.path.join(ROOT, "tests", "recorded", "codex", "thread_list.json")
KEEP = {"type", "role", "status", "originator", "effort", "phase"}  # values the board reads or that name a kind
NAMED = {"function_call", "custom_tool_call"}  # their tool's name stays when it is one of Codex's own tools
OWN_TOOLS = re.compile(r"^(exec_command|shell|apply_patch|update_plan|write_stdin|view_image|exec|js|wait|spawn_agent|request_user_input)$")
IDENT = re.compile(r"^[a-z][a-zA-Z0-9_]*$")
FAKE_TS, FAKE_ID = "2026-01-01T00:00:00.000Z", "00000000-0000-4000-8000-000000000000"
ISO = re.compile(r"^\d{4}-\d\d-\d\dT")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def shape(x, key=None, kind=None, seen=None):
    """The value with its texts gone: the same keys and types. The values KEEP lets through go to `seen` too."""
    if isinstance(x, dict):
        keys = list(x)
        if keys and (not all(IDENT.match(k) for k in keys) or any(k.startswith("mcp__") for k in keys)):
            # a map whose keys are data (names of MCP servers and tools among them): one entry, its key hidden
            return {"<key>": shape(x[keys[0]], None, kind, seen)}
        return {k: shape(v, k, kind, seen) for k, v in x.items()}
    if isinstance(x, list):
        return [merge_all([shape(v, key, kind, seen) for v in x])] if x else []
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, int):
        return 0
    if isinstance(x, float):
        return 0.0
    if key in KEEP and len(x) < 40 and not x.startswith("mycenter") and IDENT.match(x.replace("-", "_").replace(" ", "_").lower()):
        if seen is not None:
            seen.setdefault(key, set()).add(x)
        return x
    if key == "name" and kind in NAMED and OWN_TOOLS.match(x):
        return x
    return FAKE_TS if ISO.match(x) else FAKE_ID if UUID.match(x) else "<str>"


def merge(a, b):
    """One shape that has both: a dict gets every key either has."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = dict(a)
        for k, v in b.items():
            out[k] = merge(out[k], v) if k in out else v
        return out
    if isinstance(a, list) and isinstance(b, list):
        return [merge_all(a + b)] if a or b else []
    return a if a is not None else b


def merge_all(xs):
    out = None
    for x in xs:
        out = x if out is None else merge(out, x)
    return out


def kind_of(rec):
    pl = rec.get("payload")
    return "%s/%s" % (rec.get("type"), pl.get("type") if isinstance(pl, dict) and isinstance(pl.get("type"), str) else "")


def record(home):
    files = sorted(glob.glob(os.path.join(home, "sessions", "**", "*.jsonl"), recursive=True)
                   + glob.glob(os.path.join(home, "archived_sessions", "**", "*.jsonl"), recursive=True))
    kinds: dict = {}
    seen: dict = {}
    for p in files:
        with open(p, "rb") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                k = kind_of(rec)
                s = shape(rec, None, (rec.get("payload") or {}).get("type") if isinstance(rec.get("payload"), dict) else None, seen)
                kinds[k] = merge(kinds[k], s) if k in kinds else s
    return {"files": len(files), "kinds": kinds, "values": {k: sorted(v) for k, v in sorted(seen.items())}}


def thread_list():
    """The shape of one thread in thread/list, from a real codex on a Codex home made here and thrown away."""
    sys.path.insert(0, ROOT)
    from mycenter.services import connections
    from mycenter.services.kinds import codex as kcodex
    home, tid = tempfile.mkdtemp(prefix="codex-home-"), "0199aaaa-bbbb-7ccc-8ddd-eeeeeeeeeeee"
    was = {k: v for k, v in os.environ.items() if k.startswith("CODEX_")}
    try:
        for k in was:
            del os.environ[k]
        os.environ["CODEX_HOME"] = home
        now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        day = time.strftime("%Y/%m/%d", time.gmtime()).split("/")  # today's: Codex looks at the recent ones first
        d = os.path.join(home, "sessions", *day)
        os.makedirs(d)
        with open(os.path.join(d, "rollout-%s-%s-%sT00-00-00-%s.jsonl" % (*day, tid)), "w", encoding="utf-8") as f:
            for typ, pl in (("session_meta", {"id": tid, "timestamp": now, "cwd": "/w/repo", "originator": "Codex Desktop",
                                              "cli_version": "0.0.0", "source": "vscode", "model_provider": "openai"}),
                            ("response_item", {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "a task"}]}),
                            ("event_msg", {"type": "user_message", "message": "a task", "kind": "plain"})):  # Codex lists a thread once the user said something
                f.write(json.dumps({"timestamp": now, "type": typ, "payload": pl}) + "\n")
        server = kcodex.CodexServer()
        try:
            got = server.call("thread/list", {"limit": 5, "sortKey": "updated_at"})
        finally:
            server.close()
        items = got.get("data") or []
        if not items:
            sys.exit("codex listed no thread from the planted rollout")
        return {"thread": {k: (v if k in ("originator", "status") else shape(v, k)) for k, v in items[0].items()}}
    finally:
        del os.environ["CODEX_HOME"]
        os.environ.update(was)
        shutil.rmtree(home, ignore_errors=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true", help="compare with the recording, write nothing")
    a = p.parse_args()
    home = os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")
    got = record(home)
    got = {"kinds": got["kinds"], "values": got["values"]}
    if a.check:
        with open(OUT, encoding="utf-8") as f:
            was = json.load(f)
        new = sorted(set(got["kinds"]) - set(was["kinds"]))
        changed = sorted(k for k in set(got["kinds"]) & set(was["kinds"]) if merge(was["kinds"][k], got["kinds"][k]) != was["kinds"][k])
        with open(THREADS, encoding="utf-8") as f:
            was_t = json.load(f)["thread"]
        now_t = thread_list()["thread"]
        keys = sorted(set(now_t) ^ set(was_t))
        print("new kinds: %s; changed: %s; thread/list keys added or gone: %s" % (new or "none", changed or "none", keys or "none"))
        sys.exit(1 if new or changed or keys else 0)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(got, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print("%d kinds -> %s" % (len(got["kinds"]), os.path.relpath(OUT, ROOT)))
    with open(THREADS, "w", encoding="utf-8") as f:
        json.dump(thread_list(), f, indent=1, ensure_ascii=False)
        f.write("\n")
    print("a thread of thread/list -> %s" % os.path.relpath(THREADS, ROOT))


if __name__ == "__main__":
    main()
