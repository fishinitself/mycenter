# Roadmap

Where the board goes next, and in which order. What it does now is in `docs/rules.md`; how it is built, in
`docs/architecture.md`; what was done, in git and `CHANGELOG.md`. The work items themselves are GitHub Issues: this
page only gives the direction and the order, and names the issue or epic that tracks a step once one exists.

## Where each part stands

What a user can rely on today. **Stable**: used every day, covered by the spec and its tests. **Beta**: works and is
tested, still changes, or is checked only against a stand-in. **Preview**: built, not yet tried where it will run.
**Partial**: some of its sources or cases are still missing (the gap is named).

| Part | Status | What is left |
|---|---|---|
| Claude Code sessions: the Board, the map, cards, going to a session | Stable | |
| Codex sessions | Beta | live statuses tested against a stand-in (G46, #621); Terminal and tmux not in a real terminal (G48, #622) |
| Your turn and the marks in the answers | Stable | Teams' facts (#395) |
| Handing a task to a session (assignments) | Beta | |
| Notifications from Your turn | Beta | quiet hours and meetings wait for the user's decision (#671) |
| Radar: Jira, GitHub, Bitbucket, GitLab, mail, calendar | Stable | |
| Lists in other sources (Slack, Linear, Gitea) | Partial | what waits for the user in every source (G51, #623); Gitea and Teams as list sources (G50, #468) |
| Builds (CI) | Partial | GitHub's shared branches, Bitbucket recordings (G41, #620) |
| Microsoft Teams | Preview | replies and new chats not yet tried on a real tenant (G43, #253) |
| Summary | Beta | the Activity Log in Recaps and reports (#548) |
| Systems | Stable on macOS | Linux and Windows (below) |

## Now: the code as the spec says it

The **Gaps** table at the end of `docs/rules.md` lists where the code still differs from the rules; each row has its
issue. To close first: the sources' remaining gaps, as in the table above (G41, G46, G48, G51).

## Next: one board for every source and every agent

1. **One interface for every source** (epic #468): pull requests behind the same query as the issue sources (#471),
   then the settings.
2. **Activity Log** (epic #548): the user's focus and the agents' parallel work in Recaps and reports.
3. **Microsoft Teams** on a real tenant (#253), then Teams' facts in Your turn (#395).

## Then: integrations

In this order; an issue is opened when one is taken.

1. **Cloud and background sessions** of Claude Code (claude.ai/code, `claude --bg`, Remote Control) on the board next
   to the local ones, with going to them and bringing them back.
2. **The iTerm2 status bar** through its Python API: each tab shows its task's key and its session's state, in step
   with the board.
3. **Raycast or Alfred:** find a session or a task from the keyboard and go to it without opening the board.
4. **Status hints for issue trackers:** a task with an open pull request still "In Progress" gets a one-click move to
   review; the same for other steps the pull requests and builds imply.
5. **Zed** (postponed): open a session's project in Zed, and sessions run in Zed on the board; starting a session in
   Zed waits for a way to send it a prompt.

## Later

- **Other systems:** Linux (tmux, a `systemd --user` unit, credentials in `secret-tool`); Windows through the Claude
  app (paths, `py`, `curl.exe`, NTLM for Exchange).
- **Other terminals:** kitty and WezTerm through their CLIs; Windows Terminal (a new tab only).
- **One board for several machines**, if wanted: each machine's sessions reach one board, with a token and HTTPS.

## Open decisions

1. Several machines on one board: wanted?
2. Which system after macOS: Linux or Windows?
3. Which terminals after iTerm2, Terminal and tmux?
4. Stay stdlib-only? (So far: yes.)
