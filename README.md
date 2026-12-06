# MY CENTER

**Run many Claude Code sessions at once without keeping them all in your head.**

![The board: Claude sessions with their recaps on the left; the Radar and the sessions feed on the right](docs/images/hero.png)

## Why

Starting Claude Code sessions in parallel is easy; keeping them in your head is not. Each has its own task, its own state
and maybe a question waiting for you, and around them runs the rest of the day: reviews, questions in Jira and Slack,
mail, meetings. A few sessions at once were my limit, and they wore me out: most of the effort went into remembering
where each one was and what was waiting, not into the work.

MY CENTER keeps all of that on one page instead of in my head: which session waits for me, what it has done and what is
next, and what else needs me, in order of time. Now I keep many more contexts going at once and end the day still
standing.

## What it does

A local board in your browser for the sessions you run in iTerm2, Terminal, tmux or the Claude app. It answers three
questions at a glance:

- **Which session needs me?** Every live session is a card: waiting for you, working, or done. On top of it, a
  three-line recap of where it is: the task, what was done, what is next.
- **What else needs me?** The Radar: PRs to review, your PRs that wait for you, questions in Jira, GitHub, Slack and
  Linear, mail to you and today's meetings, in one timeline, newest on top.
- **Who works on what?** Sessions are tied to their issues, branches and PRs. One click goes to the session, hands it a
  task, or starts a new one for an issue, with its context.

It runs on your Mac only: it listens on `127.0.0.1`, keeps its data in `~/.mycenter`, and needs nothing beyond the
Python standard library.

## Install

You need macOS, [Claude Code](https://claude.com/claude-code), and iTerm2, Terminal or the Claude app. The `python3`
that comes with macOS is enough.

In any Claude Code session:

```
/plugin marketplace add fishinitself/mycenter#release
/plugin install mycenter@mycenter
```

Start a new session: the board starts by itself. Open **http://127.0.0.1:7777** (`/mycenter:open` gives the address).
The first time the board switches a terminal tab, macOS asks whether it may control iTerm2 or Terminal: allow it.

Without the plugin: `git clone https://github.com/fishinitself/mycenter.git && cd mycenter && python3 server.py`.

**Updating.** `#release` follows the releases (0.2, 0.3, …), each with its
[release notes](https://github.com/fishinitself/mycenter/releases). Turn on auto-update for it once: `/plugin` →
Marketplaces → mycenter → Enable auto-update (a third-party marketplace is off by default). Or by hand:
`/plugin marketplace update mycenter`, then `/plugin update mycenter@mycenter`. The board moves to the new version with
the next Claude Code session, or at once with "Restart now" in the strip it shows. Without `#release` you follow every
merged change instead. From a clone: `git pull` and start `server.py` again.
[More on releases](docs/guide.md#releases-and-updates).

**Just looking?** `python3 bin/demo.py` in a clone runs the board on a made-up team's week at
**http://127.0.0.1:7790**, beside your own board and apart from it: nothing to connect, nothing of yours touched.

## Set it up

Out of the box the board shows your live sessions, the archive of past ones, and search over both.

To connect the rest (Jira, GitHub, Bitbucket, mail, calendar, Slack, Linear, TeamCity), run **`/mycenter:onboard`** in a
session. Claude looks at what is on this computer and in your past sessions, and connects the sources one by one; you
answer mostly by picking options. Passwords never go through the chat: they stay in the keychain. You can also do it all
in **⚙ Settings**, or ask Claude for any change later (`/mycenter:configure connect my Gmail`).

## Use it

![A tour: the views (big, small, huge, list, fill the screen, the map) and the task picker](docs/images/tour.gif)

- **Cards.** A click goes to the session's tab. A right click or ⋯ opens the menu: reply, show on the map, note,
  rename, color, snooze, close. Keys 1–6 switch the view: huge, big, small, list, the map of links, fill the screen.
- **Radar.** A click on a line takes it to its session: the one already on it gets the task, or a new one starts.
  Below the timeline, folded tails: In work, Others review, Later, Waiting long, Not an action, Seen.
- **Sessions feed.** Under the Radar, each session's latest recap, newest on top; "+N" opens its earlier steps.
- **Tasks.** Pick an issue: its session opens in the issue's own worktree, with the ticket and what earlier sessions
  left behind.
- **Inside the sessions.** Each session can ask the board who already works on an issue, go to that session, or see
  what waits for you.

![The map: the release session in focus, the tasks and the pull request it works on, and the sessions that share them](docs/images/map.png)

<table><tr>
<td width="30%"><img src="docs/images/radar.png" alt="The Radar: what needs you, in time, and the sessions feed under it"></td>
<td><img src="docs/images/small.png" alt="Twelve sessions in the small view: four at work, three waiting for an answer, the rest done"></td>
</tr></table>

The pictures are the [demo](docs/guide.md#demo) (`python3 bin/demo.py`): a made-up team, nobody's real work.

## Privacy

- Everything stays on your computer, apart from the board's own calls to the sources you connect.
- Two features ask a cheap Claude model through your own Claude Code: the Radar's check (the start of people's mail
  and questions to you) and the sessions' recaps (the end of a session's conversation). Both go off in Settings → Radar; Settings → Usage
  shows what they cost.
- The configuration keeps references to passwords (`keychain:NAME`, `$VARIABLE`), not the passwords.

## More

- [The guide](docs/guide.md): install options, every part of the page, files, troubleshooting, tests.
- [Every setting](docs/configuration.md).
- [The rules the board follows](docs/rules.md), the spec its tests check.
- [Release notes](https://github.com/fishinitself/mycenter/releases), and [how a release is made](docs/releasing.md).

## License

Apache License 2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). The bundled fonts are under the SIL Open Font
License 1.1.
