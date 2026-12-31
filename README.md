# MY CENTER

**One board for your Claude Code and Codex sessions and everything that comes in while they work.**

I run several coding agents in parallel, and the rest of the day keeps interrupting: a question in Jira, a pull
request to review, a message in Slack, an agent waiting for my answer. I kept losing track of things. MY CENTER keeps
track for me: who is waiting for me, what each session has done, and what came in while I was busy.

![Sessions of Claude Code and Codex at work; one waits for an answer; Leo's question in Jira comes in on the Radar, and one click hands it to the session that works on that issue; then the map: the sessions by state, that session in focus, its task with what blocks it; then the Summary of the day](docs/images/tour.gif)

**Which session needs me?** Every live session is a row of the Board, in one of six states: waiting for you, working,
waiting on a process (a build it watches), waiting on others (a review), idle or snoozed. Open it for its card and a three-line recap:
the task, what it has done, what comes next. *Your turn* lists the sessions waiting for you, with their questions and
how long they have waited.

**What came in while I was working?** The *Radar*: reviews, your pull requests, questions in Jira, GitHub, Slack,
Linear and Teams, mail addressed to you, failed builds and today's meetings, in one timeline, the newest on top. Under
it, folded, your own lists of what to keep an eye on, and what left the timeline (in work, waiting for people, seen).

**Which session is on it?** Each session is linked to its issues, branches and pull requests. A click on a Radar row
goes to the session that owns it; *Hand over* gives that session the task with the original message, or starts a new
one.

**How does it all fit together?** The *Map* draws your sessions as a tree, grouped by state, each with its tasks and
pull requests. A click on a session goes to it. Put any session, task or pull request in focus to see its parts,
builds and messages, what blocks a task, and the other sessions that share it.

**How did I work today?** The *Summary* (Day or Week, it opens on today): how long the agents worked, how much of it
without you, how many at once, your own time, and the tasks and pull requests of the day.

**Claude or Codex?** Both, side by side. Pick which agent takes new work beside *+ session*, hand a session over to
the other agent, or turn either one off.

It runs on your computer, in your browser, for sessions in iTerm2, Terminal, tmux, the Claude app or the ChatGPT app.

## Try the demo

Explore a fictional team's workday without connecting any accounts. In a clone:

```
python3 bin/demo.py
```

Open **http://127.0.0.1:7790**. On the Radar, point at Leo's question in PAY-405 and press *Hand over*.

## Install

macOS, Python 3.9 or newer (the `python3` that comes with macOS is enough), and
[Claude Code](https://claude.com/claude-code), [Codex](https://developers.openai.com/codex) or both. Install the plugin
in each agent you use.

Claude Code, in any session:

```
/plugin marketplace add fishinitself/mycenter#release
/plugin install mycenter@mycenter
```

Codex, in a terminal (the ChatGPT app uses the same plugins):

```
codex plugin marketplace add fishinitself/mycenter --ref release
codex plugin add mycenter@mycenter
```

In Codex, trust the plugin's hooks once (`/hooks`), and again when an update changes them: they start the board,
keep its config out of the session, and ask the agent to end each answer with a mark (👉 it waits for you, 💡 it
offers a next step, ✅ done, ⏳ it waits for a process such as a build, 👥 it waits for another person), so the board
can tell whose turn it is. Claude Code runs the
same hooks.

Start a new session and open **http://127.0.0.1:7777**. It opens on your session board. Press `/` or Cmd/Ctrl+K
to search live and archived conversations by name or message text. A local index builds on first use. The Radar fills once you connect sources. For Codex's sessions, turn on ⚙ Settings →
Agents and sessions → *On the board* in Codex's column. The board tells you when a new release is out and updates with one click;
by hand, `/plugin update mycenter@mycenter` in Claude Code, and in Codex `codex plugin marketplace upgrade mycenter`,
then `codex plugin add mycenter@mycenter`. More: [install options, Codex, updates](docs/guide.md#install-and-run).

## Connect your sources

Run **`/mycenter:onboard`** in Claude Code (**`$mycenter:onboard`** in Codex). Your agent finds what you use, from this
computer and your past sessions, and connects it: Jira, GitHub, Bitbucket, GitLab, Gitea, Jenkins, TeamCity, mail,
calendar, Slack, Linear, Microsoft Teams. Passwords stay in the keychain, never in the chat. Later, ask it for any change
(`/mycenter:configure show only GitHub mail from Gmail`), or use ⚙ Settings.

## Privacy

- The board listens on `127.0.0.1` and keeps its data in `~/.mycenter`.
- It reads the sources you connect. Once a day it reads its own version number on GitHub; nothing about you is sent.
- Some text goes to a small model, through your own agent: Claude's sessions through Claude, Codex's through Codex.
  The end of a session's conversation, for its recap (on by default). The start of people's messages to you, for the
  Radar's check (only after you allow it). On your click only: the note on closing a session, a handoff, a list's
  queries.
- Settings → Helper turns the recaps and the check off and shows what they cost.
- For the Summary it keeps a local journal of when sessions worked and waited (`~/.mycenter/activity.db`, no message
  text), 90 days by default (`activity_days`; `0` keeps none).
- The config keeps references to passwords (`keychain:NAME`, `$VARIABLE`), not the passwords.
- Other sites in your browser can neither act on the board nor read it; another program on this computer can read
  what the page reads (sessions, mail, settings).

What is sent where, exactly: [security in the guide](docs/guide.md#security) and
[the security rules](docs/rules.md#security-and-privacy).

## More

- [The guide](docs/guide.md): every part of the page, keys, files, troubleshooting, tests.
- [Every setting](docs/configuration.md).
- [The rules the board follows](docs/rules.md): the spec its tests check.
- [What changed in each release](CHANGELOG.md), and [how a release is made](docs/releasing.md).
- [What comes next](docs/ROADMAP.md).

## License

Apache License 2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). The bundled fonts are under the SIL Open Font
License 1.1.
