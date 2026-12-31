# Roadmap

Where the board goes next, and in which order. What it does now is in `docs/rules.md`; how it is built, in
`docs/architecture.md`; what was done, in git and `CHANGELOG.md`. The work items themselves are GitHub Issues: this
page only gives the direction and the order, and names the issue or epic that tracks a step once one exists.

## Now: the code as the spec says it

The **Gaps** table at the end of `docs/rules.md` lists where the code still differs from the rules; each row has its
issue. The architecture's own gaps come first:

1. The session's and the object's presentation models as page state modules, with no DOM and no words (G61, #745).
2. The sources' remaining gaps: CI sources (G41, #620), Codex's live statuses and Codex in a real terminal (G46, #621;
   G48, #622), lists that judge what waits for the user in every source (G51, #623).

## Next: one board for every source and every agent

1. **One interface for every source** (epic #468): pull requests behind the same query as the issue sources (#471),
   then the settings.
2. **Your turn by facts** (#395): what waits for the user decided from the sources' facts, the recap only words it.
3. **Notifications** (#671): what Your turn shows, as the system's notifications; quiet hours and meetings wait for
   the user's decision.
4. **Activity Log** (epic #548): the user's focus and the agents' parallel work in Recaps and reports.
5. **Microsoft Teams** (#253): chats and channels as a source, replies through the board.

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
