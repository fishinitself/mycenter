#!/usr/bin/env python3
"""The board's config tools for Claude: they talk to the running board, which hides the secrets, checks each change,
keeps it in the history and applies it at once.

  mcconfig.py overview                     status, config and discover in one call: the first look of a setup
  mcconfig.py config                       the config (secrets as ***), its version, its problems
  mcconfig.py patch --why TEXT [--base V] [--test KIND [--instance ID]] [--wait]
                                           apply a JSON merge patch read from stdin (or the next argument);
                                           --test then checks that source's connection, in the same call
  mcconfig.py validate                     problems of the config
  mcconfig.py schema [SECTION]             what the board knows about its settings: the sections, one line each; with
                                           SECTION its keys with what they do, their Settings tab and default
  mcconfig.py preview-attention RULES      what a list of attention rules (JSON) would move, before it is written
  mcconfig.py preview-list TITLE RULES     where a list's items would go under its rules (JSON): those that move
  mcconfig.py preview PATCH                what the patch (JSON) would do on the board, nothing saved: the Radar's rows that
                                           leave and come, Tasks groups as they would show, the parts whose result needs
                                           a read of the sources, the draft's problems
  mcconfig.py preview-group GROUP          what a Tasks group (JSON, as in picker) would show now: count, first tasks,
                                           its link; nothing is saved
  mcconfig.py preview-query LIST           what a list's queries (JSON, as in lists) find now, per source: count and
                                           first titles, or the error; nothing is saved
  mcconfig.py discover                     for a first setup: repositories, issue prefixes, Jira/Bitbucket/TeamCity/GitHub
                                           hosts seen in past sessions, installed tools, what is configured already
  mcconfig.py choices [SOURCE]             criteria the user already prepared in the sources, to offer as options:
                                           Jira filters and boards, GitHub repositories, projects, views, Slack channels,
                                           Linear views, projects and teams, GitLab projects and groups (sources: jira,
                                           github, slack, linear, gitlab; mail has none); each with the list "match" (and
                                           Tasks "group") it gives
  mcconfig.py test KIND [--instance ID]    check a source's connections (jira, bitbucket, gmail, exchange, ical, ...): all of
                                           the kind, or the one named by its id in status, address, URL or name
  mcconfig.py explain-mail TEXT            why mail matching TEXT (subject, sender, address, id) is in its group
  mcconfig.py explain-pr TEXT              why a PR (key like bb:PROJ/repo#12, URL, or a part of the title) is in its column
  mcconfig.py explain-jira TEXT            why Jira news (issue key or a part of the summary) waits for me or is for information
  mcconfig.py explain-issue TEXT           why a GitHub issue (owner/repo#N, repo#N, or a part of the title) is in its group
  mcconfig.py explain-slack TEXT           why a Slack message (a part of its text, the sender or the channel) is in its group
  mcconfig.py explain-linear TEXT          why a Linear issue (ABC-12, or a part of the title) is in its group
  mcconfig.py explain-list TEXT            why an item of a list (a key or a part of the title) is where it is: the list, the rule, the verdict
  mcconfig.py status                       what each part of the board reports: switched on, errors, last poll
  mcconfig.py history [N]                  the latest config changes
  mcconfig.py undo [ID]                    take back change ID and only it (default: the latest); later changes stay;
                                           refused when a later change touched the same setting
  mcconfig.py rollback ID                  bring back the whole config as it was before change ID: later changes go too
  mcconfig.py tool NAME [ARGS]             a config tool as the sessions' board tools call it (github_prs_read, ...), with
                                           its arguments as a JSON object; the same functions as the commands above

--port PORT and --home DIR (before the command) pick a board other than the default one.

Prints JSON. Exit status 1 when the board refuses (the reason is printed), 2 when the board is not reachable.
"""
import json, os, sys, time, urllib.error, urllib.request

PORT = int(os.environ.get("MYCENTER_PORT", "7777"))
DATA = os.environ.get("MYCENTER_HOME") or os.path.join(os.path.expanduser("~"), ".mycenter")


def call(path, body=None):
    try:
        with open(os.path.join(DATA, "token")) as f:
            token = f.read().strip()
    except OSError:
        sys.exit(f"no board token in {DATA}: is the board running? (start it with the /mycenter:open command)")
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/cc/{path}", data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Token": token, "X-Lang": "en"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error")
        except Exception:
            msg = str(e)
        print(json.dumps({"refused": msg, "status": e.code}, ensure_ascii=False, indent=1))
        sys.exit(1)
    except OSError as e:
        print(f"the board at 127.0.0.1:{PORT} is not reachable ({e}); a sandbox may block local connections", file=sys.stderr)
        sys.exit(2)


def wait_fresh(since, timeout=120.0, step=2.0, sleep=None, clock=None):
    """CFG-22: the status once every part that is on has finished a read begun after since (the change's save), or at
    timeout: {fresh, waiting: [parts not read yet], status}."""
    sleep, clock = sleep or time.sleep, clock or time.time
    end = clock() + timeout
    while True:
        st = call("status", {"since": since})
        waiting = [k for k, v in st.items() if isinstance(v, dict) and v.get("enabled") and not v.get("fresh")]
        if not waiting or clock() >= end:
            return {"fresh": not waiting, "waiting": waiting, "status": st}
        sleep(step)


def opt(args, name):
    if name in args:
        i = args.index(name)
        v = args[i + 1] if i + 1 < len(args) else ""
        del args[i:i + 2]
        return v
    return None


def main(argv):
    global PORT, DATA
    argv = list(argv)
    port, home = opt(argv, "--port"), opt(argv, "--home")
    PORT, DATA = int(port) if port else PORT, os.path.expanduser(home) if home else DATA
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    cmd, args = argv[0], argv[1:]
    if cmd == "overview":
        out = {"status": call("status"), "config": call("config"), "discover": call("discover")}
    elif cmd == "config":
        out = call("config")
    elif cmd == "patch":
        why, base, kind, url = opt(args, "--why"), opt(args, "--base"), opt(args, "--test"), opt(args, "--instance") or opt(args, "--url")
        wait = "--wait" in args
        args = [a for a in args if a != "--wait"]
        text = args[0] if args else sys.stdin.read()
        try:
            patch = json.loads(text)
        except ValueError as e:
            sys.exit(f"the patch is not valid JSON: {e}")
        out = call("patch", {"patch": patch, "why": why or "", "base": base})
        if kind:
            try:
                out["test"] = call("test", {"kind": kind, "instance": url})
            except SystemExit:  # the change is saved all the same: its id is told
                out["test"] = {"ok": False, "detail": "the change is saved, but its check gave no answer: run test again"}
        if wait and out.get("saved_at"):  # CFG-22: what the change gave, from reads begun after it
            out["after"] = wait_fresh(out["saved_at"])
    elif cmd == "schema":
        out = call("schema", {"section": args[0] if args else None})
    elif cmd == "validate":
        out = call("validate")
    elif cmd == "preview-attention":
        try:
            rules = json.loads(args[0] if args else sys.stdin.read())
        except ValueError as e:
            sys.exit(f"the rules are not valid JSON: {e}")
        out = call("preview-attention", {"rules": rules.get("rules") if isinstance(rules, dict) else rules})
    elif cmd == "preview-list":
        if not args:
            sys.exit("usage: mcconfig.py preview-list TITLE RULES")
        try:
            rules = json.loads(args[1] if len(args) > 1 else sys.stdin.read())
        except ValueError as e:
            sys.exit(f"the rules are not valid JSON: {e}")
        out = call("preview-list", {"title": args[0], "rules": rules.get("rules") if isinstance(rules, dict) else rules})
    elif cmd == "preview":
        try:
            patch = json.loads(args[0] if args else sys.stdin.read())
        except ValueError as e:
            sys.exit(f"the patch is not valid JSON: {e}")
        out = call("preview", {"patch": patch})
    elif cmd == "preview-group" or cmd == "preview-query":
        try:
            draft = json.loads(args[0] if args else sys.stdin.read())
        except ValueError as e:
            sys.exit(f"the draft is not valid JSON: {e}")
        out = call(cmd, {"draft": draft})
    elif cmd == "discover":
        out = call("discover")
    elif cmd == "choices":
        out = call("choices", {"source": args[0] if args else None})
    elif cmd == "test":
        url = opt(args, "--instance") or opt(args, "--url")
        if not args:
            sys.exit("test KIND [--instance ID]")
        out = call("test", {"kind": args[0], "instance": url})
    elif cmd == "explain-mail":
        out = call("explain", {"mail": " ".join(args)})
    elif cmd == "explain-pr":
        out = call("explain", {"pr": " ".join(args)})
    elif cmd == "explain-jira":
        out = call("explain", {"jira": " ".join(args)})
    elif cmd == "explain-issue":
        out = call("explain", {"issue": " ".join(args)})
    elif cmd == "explain-slack":
        out = call("explain", {"slack": " ".join(args)})
    elif cmd == "explain-linear":
        out = call("explain", {"linear": " ".join(args)})
    elif cmd == "explain-list":
        out = call("explain", {"list": " ".join(args)})
    elif cmd == "status":
        out = call("status")
    elif cmd == "history":
        out = call("history", {"limit": int(args[0]) if args else 20})
    elif cmd == "undo":
        out = call("undo", {"id": args[0] if args else None})
    elif cmd == "tool":
        if not args:
            sys.exit("tool needs a name (github_prs_read, github_prs_preview, github_prs_apply, github_prs_test, bitbucket_prs_read, bitbucket_prs_preview, bitbucket_prs_apply, bitbucket_prs_test, lists_read, list_choices, list_preview, list_apply, tasks_read, task_group_preview, task_group_apply, mail_read, mail_preview, mail_apply, calendar_read, calendar_preview, calendar_apply, radar_read, radar_preview, radar_apply, sessions_read, sessions_preview, sessions_apply, workspace_read, workspace_preview, workspace_apply, source_test, board_explain, config_undo)")
        out = call("tool", {"name": args[0], "args": json.loads(args[1]) if len(args) > 1 else {}})
    elif cmd == "rollback":
        if not args:
            sys.exit("rollback needs the change's ID (mcconfig.py history)")
        out = call("rollback", {"id": args[0]})
    else:
        sys.exit(f"unknown command {cmd!r}; see --help")
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
