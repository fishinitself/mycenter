# Plan

What is next for the board. What it decides is in `docs/rules.md`, how it is built in `docs/architecture.md`; what
was done is in git.

## Now: the spec and its gaps

The board's rules are written once for every source in `docs/rules.md`; the **Gaps** table there lists where the
code differs. Work goes in small PRs, one gap or one section at a time.

1. **The CI layer** (epic #186): the builds of TeamCity, GitHub Actions, GitLab CI and Jenkins as one object, with
   the rules written once (CI-1..CI-14, gaps G41 and G42). Order: the demo's mocks checked against recorded real answers
   (#187), the shared module with TeamCity (#179), GitHub Actions (#180), pull requests' checks as builds (#181), Fix it
   (#182), GitLab CI and merge requests (#183, #184), Jenkins (#185). Azure DevOps Server when someone needs it.
2. More of the spec: "seen" and "later", switching off and on, consumers and their subscriptions.

Done: G6 (red checks), G10 (every service call goes through `mycenter/services/connections.py`), G13 (Jira Cloud and Server
inside the connection), G12 (issues of Jira, GitHub and Linear come in one form from `mycenter/sources/objects.py`, for the
Tasks window, the lists and the choices alike), G1–G5 (every conversation, in pull requests, issues, Jira comments, Slack and Linear, decided
by `mycenter/rules/turn.py`; `ask_patterns` a setting of a source or a list), G11 (every verdict,
the pull requests' too, is made in `mycenter/rules/turn.py` from the sources' facts; no module keeps a helper that only passes a call on to
`mycenter/services/connections.py`; the pull requests' searches, too, live in `mycenter/sources/objects.py`).

## Then: keeping code and spec together

- Rule IDs (`M-4`, `SRC-2`, `CONV-1`, `PR-6`, `CI-6`...) are cited in tests and code.
- A small test fails on a reference to an ID that does not exist, and lists the rules no test cites.
- A row in Gaps is an expected failure until it is fixed.
- Tests are added when that code is touched anyway; `CLAUDE.md` asks to update `rules.md` with a change of logic.

## Next: integrations

In this order. Hooks were dropped (2026-12-01): Claude Code's own registry (`~/.claude/sessions`) already gives each
session's state and what it waits for at once, and no hook can tell a question from a finished answer either.

1. **The board as an MCP server for the sessions.** Done (MCP-1..MCP-7): who works on a key, what earlier sessions
   left about it, go there, I take this key, what waits for the user. Not tried yet: the tools in a Claude app session.
2. **Notifications:** macOS Notification Center (and, if wanted, the phone through ntfy or Pushover): "session X
   waits for you", "a PR waits for your review"; a click goes to the session's iTerm2 tab. Built on the state the board already has.
3. **Cloud and background sessions** of Claude Code (claude.ai/code, `claude --bg`, Remote Control) on the board next
   to the local ones, with going to them and bringing them back.
4. **The iTerm2 status bar** through its Python API: each tab shows its task's key and its session's state, in step
   with the board (the board already colors the tabs).
5. **Raycast or Alfred:** find a session or a task from the keyboard and go to it without opening the board.
6. **Jira status hints:** a task with an open PR still "In Progress" gets a one-click "move to Code Review"; the same
   for other steps the PRs and builds imply.
7. **Zed** (postponed): "open in Zed" for a session's project or worktree and a file at its line (`zed path:line`);
   sessions run in Zed (Terminal Threads, or Claude Agent through ACP) marked "in Zed", going to one only as far as
   bringing its project's window up; check first that ACP sessions write a transcript the index reads. Starting a
   session in Zed waits for a way to send it a prompt (zed-industries/zed PR 62060, `--agent`, not merged yet).

## Later

- **Other systems.** Windows mainly through the Claude app driver (paths, `py`, `curl.exe` and NTLM for Exchange);
  Linux through tmux, optionally a `systemd --user` unit; credentials in `secret-tool` on Linux.
- **Other terminals:** kitty, WezTerm (their CLIs), Windows Terminal (new tab only).
- **Sessions:** background sessions (`claude --bg`: `stop`, `logs`, `attach`) as a driver.
- **CI:** GitHub Actions minutes ran out (2026-11-24); checks run locally until they return.
- **Public release:** check the repository and its history for internal names and hosts; license; README with
  screenshots; versions and a CHANGELOG; making it public is the owner's decision.
- **Optional:** one board for several machines (each machine's sessions reach one board; a token and HTTPS).

## Open decisions

1. Several machines on one board: wanted?
2. Order of systems: Windows (through the app) first, or Linux?
3. Terminals after iTerm2, Terminal and tmux: any?
4. Public repository when ready?
5. Stay stdlib-only? (so far: yes)

## Notes: what the Claude app allows (checked 2026-11-20, Claude Code 2.1.329, Claude desktop 5.11492.5, macOS)

The `claude://` links and the app's session files are undocumented and may change.

| Check | Result |
|---|---|
| Hooks in a desktop-app session | ✅ SessionStart, UserPromptSubmit and Stop fire; `CLAUDE_CODE_ENTRYPOINT=claude-desktop` (`cli` in a terminal). Notification not tried yet. A plugin's SessionStart hook fires too, outside the session's sandbox (it writes `~/.mycenter`); a plugin command's `!` lines run inside it |
| The board in the app's built-in browser | ✅ works; its `claude://` links open sessions from there |
| `claude agents --json` | ✅ lists every live session (terminal, app, background): pid, cwd, sessionId, name, status; works without a terminal. Fields are optional: at least one entry came without `status`. Same fields as `~/.claude/sessions`; answers in about 0.3 s |
| `claude://code/continue?session=local_<id>` | ✅ opens that session in the app. A Claude Code session id is refused: the app has its own `local_…` ids |
| `claude://code/new?folder=<dir>&q=<text>` | ✅ new session in that folder with the text in the input; the user presses Enter (the link cannot send it; other params: `environment`, `runner_pool`) |
| `claude://resume?session=<cli id>` | ✅ imports a closed terminal session into the app as `local_<cli id>` and opens it |
| `claude://code/needs-input` | ✅ opens the app's list of sessions waiting for the user |
| App session records | `~/Library/Application Support/Claude/claude-code-sessions/<account>/<org>/local_*.json`: `cliSessionId` and `lastAssistantCliSessionId` (the CLI id may change inside one app session), title, model, effort, archived, `postTurnSummary` (status, what is needed from the user). Undocumented; they also hold MCP config and prompt snapshots, so only the needed fields are read and none of it is passed through the API |
| An app session waiting for the user | ✅ the registry (and `claude agents --json`) has `status: waiting` with `waitingFor: "permission prompt"` or `"input needed"` (AskUserQuestion) within 1–3 s, as for a terminal session; the board already puts it under "waits for me". The app record's `postTurnSummary` is empty while it waits and is filled after the turn (`status_category: completed`). In the app's `auto` permission mode no permission is asked |
| Close a session or type into it from outside | ❌ no way found for app sessions |
| Archive in the app | the session's process stops, its registry file goes, the transcript stays: the board sees a closed session, as after `/exit` |
| Delete in the app | the transcript in `~/.claude/projects` is deleted too (a `<id>.desktop-released.json` marker with `reason: delete` is left), even for a session started in a terminal |

The `claude://` links and the app's session files are undocumented and may change. All of it goes into one
module, checked against the app version, with a plain-text fallback ("open session X in the app").
