# MY CENTER

**Run many coding-agent sessions at once, Claude Code and Codex, without keeping them all in your head.**

![The board: your turn and the Radar on the left, the sessions in the middle, the recaps on the right](docs/images/hero.png)

## Why

Starting coding-agent sessions in parallel is easy; keeping them in your head is not. Each has its own task, its own state
and maybe a question waiting for you, and around them runs the rest of the day: reviews, questions in Jira and Slack,
mail, meetings. A few sessions at once were my limit, and they wore me out: most of the effort went into remembering
where each one was and what was waiting, not into the work.

MY CENTER keeps all of that on one page instead of in my head: which session waits for me, what it has done and what is
next, and what else needs me, in order of time. Now I keep many more contexts going at once and end the day still
standing.

## What it does

A local board in your browser for the sessions of your coding agents: Claude Code and Codex, in iTerm2, Terminal,
tmux, the Claude app or the ChatGPT app. It answers three questions at a glance:

- **Which session needs me?** Every live session is a card: waiting for you, working, or done, with a three-line recap
  of where it is (the task, what was done, what is next). **Your turn** lists the sessions that wait for you, with
  their questions and how long they wait.
- **What else needs me?** The Radar: PRs to review, your PRs that wait for you, questions in Jira, GitHub, Slack and
  Linear, mail to you and today's meetings, in one timeline, newest on top.
- **Who works on what?** Sessions are tied to their issues, branches and PRs, so the Radar knows which session a row
  belongs to.

**Looking and handing over work are different clicks.** A click on a card only takes you to the session's tab. A click
on a Radar row gives an agent work: it hands the task, with its context, to the session that owns it, or starts a new one
for it. The row's tip says beforehand which.

It runs on your computer: it listens on `127.0.0.1`, keeps its data in `~/.mycenter`, and needs only Python. Two
features send short fragments to a cheap model through your own agent (each session's own: Claude's to Claude, Codex's
to Codex): the sessions' recaps, on by default, and the Radar's check of people's messages, after you allow it once
([Privacy](#privacy)).

## Try the demo

Nothing to connect, nothing of yours touched: in a clone, `python3 bin/demo.py` runs the board on a made-up team's day
at **http://127.0.0.1:7790**, beside your own board.

Something to try there: Leo asks in PAY-405 whether the refund fix makes Friday's release. The Radar shows his question
on top; its tip says where a click sends it; the click hands the task, with his words, to the session that works on
PAY-405, and goes there.

## Install

You need macOS, [Claude Code](https://claude.com/claude-code) or [Codex](https://developers.openai.com/codex) (or
both), and iTerm2, Terminal, tmux, the Claude app or the ChatGPT app (going to a session works there). Python 3.9 or
newer: the `python3` that comes with macOS is enough. Install the plugin in each agent you use.

In Claude Code, in any session:

```
/plugin marketplace add fishinitself/mycenter#release
/plugin install mycenter@mycenter
```

In Codex (its command line; the ChatGPT app uses the same plugins):

```
codex plugin marketplace add fishinitself/mycenter --ref release
codex plugin add mycenter@mycenter
```

Then trust the plugin's hooks once (`/hooks` in Codex, or Settings → Hooks in the app): they start the board and keep
the board's config, which may hold passwords, out of the session.

Start a new session: the board starts by itself. With the plugin in both agents, one board runs: the newest version
either of them has. To have it at login with no agent, turn on ⚙ Settings → General → "Start the board at login".
For Codex's sessions on the board, turn on ⚙ Settings → Agents and sessions → "Codex on the board". Open **http://127.0.0.1:7777** (`/mycenter:open` gives the address).
The first time the board switches a terminal tab, macOS asks whether it may control iTerm2 or Terminal: allow it.

**Right away** you see your live sessions, the archive of past ones, and search over both. The Radar fills once you
connect sources (below).

Without the plugin: `git clone https://github.com/fishinitself/mycenter.git && cd mycenter && python3 server.py`.

**Updating.** `#release` follows the releases (0.2, 0.3, …), each with its
[release notes](CHANGELOG.md). The board tells you when a new release is out and
updates itself on your click (it reads the version on GitHub once a day; nothing about you is sent). Or turn on
auto-update once: `/plugin` → Marketplaces → mycenter → Enable auto-update (a third-party marketplace is off by
default). By hand: `/plugin marketplace update mycenter`, then `/plugin update mycenter@mycenter`; in Codex,
`codex plugin marketplace upgrade mycenter`, then `codex plugin add mycenter@mycenter`. The board's Update does it for
each agent that has the plugin. The board moves to the new version with the next session, or at once with "Restart
now" in the strip it shows.
[More on releases](docs/guide.md#releases-and-updates).

## Connect your sources

Run **`/mycenter:onboard`** in a Claude Code session, or **`$mycenter:onboard`** in Codex. The agent asks your language and what you want to see in the Radar first, looks at
what is on this computer and in your past sessions, and connects the sources (Jira, GitHub, Bitbucket, mail, calendar,
Slack, Linear, TeamCity, GitLab, Gitea, Jenkins); you answer mostly by picking options. Passwords never go through the chat: they stay in the
keychain. You can also do it all in **⚙ Settings**, or ask your agent for any change later
(`/mycenter:configure connect my Gmail`, in Codex `$mycenter:configure`).

## Use it

![A tour: the views (big, small, huge, list, fill the screen, the map) and the task picker](docs/images/tour.gif)

- **Cards**: a click goes to the session; a right click or ⋯ opens its menu (reply, note, rename, color, snooze, close).
- **Radar**: a click hands the row's task to its session, or starts one.
- **Tasks**: pick an issue, and its session opens in the issue's own worktree, with the ticket and what earlier
  sessions left behind.
- **Panes**: Your turn, Radar, Sessions and Recaps can be moved by their titles, sized by the handles between them and
  hidden from the Panes menu.
- **Closing a session**: the board offers a note on what the session did, for the next one on the same task.

Every view, key and menu is in [the guide](docs/guide.md). The pictures are the demo: a made-up team, nobody's real work.

## Privacy

- Everything stays on your computer, apart from the board's own calls to the sources you connect, a daily look at the
  plugin's version on GitHub (no login, nothing about you), and the calls to a Claude model below.
- The board asks a cheap model through your own agent, for five things and nothing else: Claude (haiku by default)
  through Claude Code, or Codex through its own command line. A session's conversation goes only to its own agent's
  vendor; the Radar's check and the lists' queries go to the helper you choose (Settings → Helper), and you allow the
  check once for each. By itself: the sessions' **recaps** (the end of a session's conversation), on by default, and the **Radar's
  check** (the start of people's mail and questions to you), only after you allow it once. On your click only: the
  **note on closing** a session, a **handoff** of an issue to a new session, a **list's queries**. Each runs with no
  tools and keeps nothing; [the guide](docs/guide.md#security) says what each sends. Settings → Helper turns the first two
  off and shows what they cost.
- The configuration keeps references to passwords (`keychain:NAME`, `$VARIABLE`), not the passwords.
- The board listens on `127.0.0.1` only. Other sites open in your browser can neither act on it nor read it; another
  program on this computer can read what the page reads (sessions, mail, settings).
- What the board promises, and what it does not: [the security and privacy rules](docs/rules.md#security-and-privacy).

## More

- [The guide](docs/guide.md): install options, every part of the page, files, troubleshooting, tests.
- [Every setting](docs/configuration.md).
- [The rules the board follows](docs/rules.md), the spec its tests check.
- [What changed in each release](CHANGELOG.md) (also on [GitHub Releases](https://github.com/fishinitself/mycenter/releases)), and [how a release is made](docs/releasing.md).

## License

Apache License 2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). The bundled fonts are under the SIL Open Font
License 1.1.
