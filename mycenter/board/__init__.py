"""The board: what the page shows and does, without HTTP. server.py routes each request to the module that
owns it; one module, one part of the page:

- base: What every part of the board shares: the port, the sessions' index, a live session, colors, notes.
- watch: The background threads: the indexer, the front tab, queued commands, early polls after a session's work.
- power: The power switch: close every idle session, and open them again.
- repos: Where an object's work is: clones, worktrees, the directory a session starts in.
- views: What the page shows: the state, pull requests, mail, lists, tasks, the archive, the calendar.
- asks: Work for a session (W-1): Ask Claude into the session picked, a new session for an issue, a PR or a task.
- sessionops: What the page does to a session: resume, close, its name and model, a handoff, snooze, links, hiding.
- configure: The settings: the page's settings, their checks, Claude's config tools, the first setup.

Nothing is defined here."""
