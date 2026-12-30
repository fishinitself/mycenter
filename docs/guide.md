# MY CENTER: the guide

Everything about installing, setting up and using the board. [Back to the README](../README.md) · [Every setting](configuration.md) · [The rules it follows](rules.md)

## Requirements

| What | Why |
|---|---|
| **macOS** | The board drives iTerm2 and Terminal through AppleScript (`osascript`). |
| **[iTerm2](https://iterm2.com), Terminal, the Claude app or the ChatGPT app** | Where the sessions run. In iTerm2 and Terminal the board focuses a session's tab, opens new ones and types `/rename`, `/color`, `/exit` into them; iTerm2 tabs also take the session's color. Terminal opens new sessions in new windows (in tabs with System Settings → Desktop & Dock → "Prefer tabs when opening documents: Always"). Other terminals are not supported yet. |
| Optional: [tmux](https://github.com/tmux/tmux) | Sessions inside tmux (in any terminal, on macOS or Linux) are driven through tmux itself: go to selects the session's window and pane and brings forward the terminal tab that shows it, text is typed with `send-keys`, the window's name in the status line takes the session's color. With "Where sessions open": "A tmux window", new sessions open as new tmux windows; when no tmux runs, the board starts a `mycenter` tmux session and attaches to it in an iTerm2 tab (or Terminal). |
| **Claude Code, Codex, or both** | Claude Code: `claude` on the `PATH` of the shell your terminal starts; the board reads its session registry (`~/.claude/sessions/`) and transcripts (`~/.claude/projects/`). Tested with Claude Code 2.1. Codex: `codex` on the `PATH` (the ChatGPT app has it inside); the board asks Codex's app-server for its threads and reads their histories (`~/.codex/sessions/`), see [Codex](#codex). Tested with Codex 0.178. |
| **Python 3.9 or newer** | Only the standard library, nothing to install. The `python3` that comes with macOS (3.9) works. |
| **A browser** | Any current one; used daily in Firefox and Chrome. |
| Optional: [`gh`](https://cli.github.com) | GitHub PRs (logged in with `gh auth login`). |
| Optional: the `teamcity` CLI | TeamCity build chains on a session's branch. |
| Optional: a Jenkins API token | Jenkins builds of the jobs you name on the Radar. |
| Optional: a Gitea or Forgejo token | The pull requests on your Gitea, Forgejo or Codeberg: mine and those my review is asked in, and the Actions runs of your sessions' repositories (read:repository, read:issue, read:user). |
| Optional: a GitLab token | GitLab CI pipelines of your sessions' projects on the Radar (`read_api`; `api` to play a manual job). |
| Optional: Jira, Bitbucket Server, Exchange (EWS), Gmail, iCal, Slack, Linear | Issues and their news, PRs, mail, the calendar and messages. GitHub issues, PRs and Projects go through `gh`. Each is switched on in ⚙ Settings → Sources. |

## Install and run

```bash
git clone https://github.com/fishinitself/mycenter.git
cd mycenter
python3 server.py
```

Then open **http://127.0.0.1:7777**.

- **The first start** indexes every transcript in `~/.claude/projects` into `~/.mycenter/index.json`. With a large history this takes a minute or two; the page opens at once and says "Loading the Claude Code history…" with how far it has got, and the sessions show when it is done. Later starts read the index and update it incrementally.
- **macOS permission.** The first time the board talks to iTerm2 or Terminal, macOS asks whether the app that started the server (Terminal, iTerm2, or `python3` for a LaunchAgent or the plugin) may control it. Allow it. You can change it later in System Settings → Privacy & Security → Automation.
- **Stop** with Ctrl+C.
- **Update** with `git pull` and a restart. Changes to `static/` need only a page reload.
- **Another port or data directory:** `MYCENTER_PORT=7778 MYCENTER_HOME=~/mc-test python3 server.py`.
- **Keep transcripts longer.** Claude Code deletes transcripts after 30 days by default, and the archive and notes go with them. To keep a year, set `"cleanupPeriodDays": 365` in `~/.claude/settings.json`.

### As a plugin (Claude Code, Codex)

The repository is also a plugin for Claude Code and for Codex. Installed this way, the board starts by itself with
the first session of either agent (in a terminal or in its app), and `/mycenter:open` gives its address. In Claude
Code:

```
/plugin marketplace add fishinitself/mycenter#release
/plugin install mycenter@mycenter
```

The same plugin installs in Codex (CX-11); the ChatGPT app uses the command line's plugins:

```
codex plugin marketplace add fishinitself/mycenter --ref release
codex plugin add mycenter@mycenter
```

Then trust the plugin's hooks once (`/hooks` in Codex, or Settings → Hooks in the app): they start the board and keep
the board's config, which may hold passwords, out of the session.

- **Start.** When a session starts and nothing listens on the board's port, the plugin starts the server in the
  background. Its output goes to `~/.mycenter/server.log`. A board you started yourself (from a clone, a LaunchAgent of your own)
  is left alone.
- **Update.** After `/plugin update` (or Claude Code's auto-update), the next session start replaces a server running
  from the older plugin version; "Restart now" in the board's strip does it at once. See
  [Releases and updates](#releases-and-updates).
- **Claude Code and Codex both.** When the plugin is in both, each keeps its own copy; one board runs. A session start
  in either runs the newest version installed in either copy and replaces an older board, whichever copy it came
  from. **Update** updates both copies.
- **The marks instruction.** At each start the plugin gives the session the instruction for the marks (below, in
  [Panes](#panes)); when an update changes it, an open session gets the new one with your next prompt. A session keeps the
  plugin's hooks it started with, so the hooks take the instruction from the running board (always the newest) and
  have it read each answer's mark; only when the board does not answer do they use their own copy. A session started
  before 0.9.3 keeps its old instruction until you open it again (⏻ Close all, then Switch on).
- **Switch off the start** with ⚙ Settings → General → "start the board with an agent's session"
  (`"autostart": false` in the config), for example when a LaunchAgent runs the board.
- **At login, with no agent (macOS).** ⚙ Settings → General → "Start the board at login" writes a LaunchAgent
  (`~/Library/LaunchAgents/mycenter.board.plist`) that starts the newest installed version when you log in;
  switching it off removes it.
- **Did the hook run?** `~/.mycenter/hook.json` holds its last run: time, what it did, the kind of session.
- `python3` must be on the agent's `PATH`.

### A session that does not start

Claude Code asks "Do you trust the files in this folder?" the first time it runs in a folder. A session the board
starts there waits for that answer: its card says what its terminal waits for (that question, a login, the usage
limit, a settings error, no `claude` command), it is in Your turn, and "Go to the terminal" takes you there. The board
never answers for you. To be asked less, trust once a parent folder you control (your own work folder); trust cloned
repositories one by one, and not a folder of foreign code you have not read: trusting lets its project settings
(hooks, MCP servers) run.

### Microsoft Teams

Teams needs an app in your organization's Entra ID, registered by its admin (you can't do it yourself in most
organizations). Ask for:
- single tenant; the platform "Mobile and desktop applications" with the redirect URI `http://localhost`;
- delegated Microsoft Graph permissions, with the admin's consent: `User.Read`, `offline_access`, `Chat.Read`,
  `Team.ReadBasic.All`, `Channel.ReadBasic.All`, `ChannelMessage.Read.All`, and for replies `ChatMessage.Send`,
  `ChannelMessage.Send`, and for new chats `Chat.Create`, `User.ReadBasic.All` (no application permissions);
- the authorization code flow with PKCE (the device code flow is often blocked);
- the Application (client) ID and the Directory (tenant) ID.

In Settings → Sources → Teams put the two ids; turn on **Replies** to answer from the board (the sign-in then
also asks for the send permissions; reading works without them); turn on **New chats** to write to people you
have no chat with (Write in Teams… on the Radar; the sign-in also asks for `Chat.Create` and `User.ReadBasic.All`); a client secret only if the admin gave one, stored in the Keychain
first (`security add-generic-password -a mycenter -s mycenter.teams.secret -w`) and written as
`keychain:mycenter.teams.secret`. **Sign in** opens Microsoft's sign-in in the browser; when it says you are signed
in, close the tab. The board keeps the sign-in only in the Keychain. If your organization wants a compliant device,
sign in from Safari or Edge (or Chrome with Microsoft's Single Sign-On extension).

Then the Radar has your chats where someone else spoke last, and the channel threads that mention you or that you
wrote in (Settings → Sources → Teams: how many days back). **Reply** on such a row writes an answer; it goes only when
you click Send in the system's own window, which shows where it goes and the exact text. Teams works only while Claude
is signed in with your organization's account (Settings → Sources: where each source's text may go).

### With the Claude app

The board also works with sessions in the Claude desktop app, with no terminal:
- Settings → Agents and sessions → "Where sessions open": "The Claude app" in Claude's column. New, reopened and issue sessions then open in the app
  (a prompt waits in its input box; press Enter), and "go to" switches to the app's session.
- With the plugin installed, the board starts with the first app session.
- An app session has no Claude Code process while it waits for you (app 19 and later). The board reads the app's
  own list of sessions to keep the ones it opened there, or that ran a turn there, on the board. Close and Close all
  take an app session off the board and leave it in the app. Switch on opens them one at a time and says which the
  app did not open, with "Open it" again.
- Asking a session about a PR, a mail or a Jira question: nothing can be typed into an app session from outside.
  While it is busy, the plugin's Stop hook gives Claude the text as its turn ends, and Claude goes on with it.
  When it is idle (or ran no turn since the board started), the text is copied for you to paste.
- Open the board in the app's built-in browser, next to the sessions. Its `claude://` links (go to, open again,
  ＋ session, "in the app N") work from there too.

### Start at login (optional)

⚙ Settings → General → **Start the board at login** (macOS, CX-19) writes a LaunchAgent,
`~/Library/LaunchAgents/mycenter.board.plist`, that starts the board when you log in, with no agent session: the
newest version installed in Claude Code's or Codex's copy of the plugin, or the folder the board runs from for a
clone. Switching it off removes it. It takes effect at the next login; the board never calls `launchctl`.

A LaunchAgent does not see the variables of your shell profile:
- **`PATH`**: the board saves its own (without one session's folders) with Homebrew's, so `gh`, `claude`, `codex` and
  `teamcity` are found.
- **Credentials** given as `$NAME` in the config are not there at login: prefer `keychain:NAME`.

## First setup

**Without any config,** the board already shows:
- the live sessions (Claude Code's; Codex's once it is on) and which one waits for you;
- the archive of past sessions, with search;
- the active terminal tab.

It can also start, resume, rename, color and close sessions.

On a fresh board, Radar offers **Set up with Claude** (or Codex, see below) and **Set up manually** until it has an active feed.
Radar shows when the first check is in progress, reports source errors, and shows the check time once all active feeds
have checked successfully.
For GitHub, use its **Check** button, then choose **Show GitHub PRs** and save.
Settings → Helper has the controls for model checks and session recaps.

**To set up with an agent**, use Radar's setup action, or run `/mycenter:onboard` in a Claude Code session with the
plugin (`$mycenter:onboard` in Codex). Choose a language first. Then, in that language, the agent asks what you want to
see in Radar and uses what it finds on your computer and in past sessions (Claude's and Codex's) to suggest sources. Once the first feed is working, you can finish or set up
more sources and preferences. You answer mostly by picking options. Passwords stay out of the chat.

**Or switch things on yourself in ⚙ Settings,** in the header (or copy `config.example.json` to the board's
`config.json` and edit it):
1. **General:** language, how the board starts, updates. The theme is under **Appearance**.
2. **Sources:** add Jira, Bitbucket, GitHub, Gmail, Exchange, iCal, Slack, Linear, TeamCity, GitLab, Gitea or Jenkins, and press **Check**.
3. **Where to work:** the folders your repositories live in, and how a session for a task gets its working copy and
   branch; an example task shows the result as you change it.
4. **Tasks:** groups of your issues for the task picker.
5. **Lists:** what the board watches and where it puts it: Jira news, GitHub issues, mail with its rules, and your own
   lists (**＋ from what you already have** offers the filters, folders, labels and views of the connected sources).
6. **Pull Requests**, **Calendar**, **Agents and sessions:** switch them on and tune them.

### Set it up with an agent

With the plugin, ask your agent in any session, or run `/mycenter:configure <what you want>` (`$mycenter:configure` in
Codex). The board's own setup sessions are Codex's when Codex is the agent for new work, its plugin is installed and
you trusted its hooks (CX-12); otherwise Claude's. The texts below say Claude; read the agent the button names. In ⚙
Settings, **✦ Set up with Claude** by a tab's title, or the small **✦** by any field, source or list, opens a Claude session that already knows where you were: the tab, the field and its setting, and its value (a password never: only its `keychain:`/`$` reference). Where a setting is easier to describe than to fill in (sources, Tasks groups, where sessions work, lists and their rules), Settings say so with **Describe it to Claude**. Examples:
- "connect my Gmail";
- "show only GitHub mail from Gmail";
- "why is this mail in noise?";
- "Bitbucket says 401".

Claude works on the config only through the board, with `bin/mcconfig.py`, which:
- shows Claude the config with every password hidden (`***`); references such as `keychain:NAME` and `$NAME` stay visible;
- accepts a password only as such a reference, so the secret never passes through Claude. Claude gives you the command to store it;
- checks each change, applies it at once, and records it in the history with its reason;
- can undo any change (`mcconfig.py undo [id]`).

The plugin's hook stops any session from reading or editing `config.json`, its `.bak` or its history directly.

Claude applies changes to rules, filters and looks by itself and then shows what changed. Before adding a source or touching credentials, it asks.

If the settings window is open while Claude changes the config, **Save** says so instead of overwriting Claude's change.

## Configuration

Every key of the config file is in [configuration.md](configuration.md).

## Demo

`python3 bin/demo.py [--port 7790] [--dir DIR]` runs the board on a made-up world: the payments team of a company
called Acme, with fourteen live sessions (five working, four waiting for an answer, two waiting on a process, one waiting on others, two idle), their
recaps, a hundred closed ones in the archive, and a release session whose map is wide open (its tasks, its PR, and
the sessions that share them); its own Jira, Bitbucket, GitLab, Gitea and calendar on a small server of the demo (the next port), and stand-ins for
`gh` and `teamcity`, Exchange (mail and the work calendar), Slack and Linear, so the Radar has questions, mail to you, Slack messages, a new task, reviews on
Bitbucket and GitHub, a PR with a red check and a meeting, a failed GitLab pipeline and one at a manual job, and the cards have their pull requests and TeamCity build chains. Its world lives in `~/.mycenter-demo`
(made anew each run), with its own data directory, its own Claude home and its own port, and it reaches no real
system, so your board, sessions and sources are not touched. A live session of the demo is a stand-in process with no terminal: going to it or typing into it
reaches no tab of yours. The world is `demo/scenario.json`; times in it are relative to now. Ctrl+C stops it all.
`--live N` keeps only the first N live sessions open and moves the rest to the archive: the board with one or two
sessions, as on a quiet day.

## What it shows

![The map: the release session in focus, the tasks and the pull request it works on, and the sessions that share them](images/map.png)

<table><tr>
<td width="30%"><img src="images/radar.png" alt="Your turn and the Radar: the sessions that wait for you, and what else needs you, in time"></td>
<td><img src="images/board.png" alt="Fourteen sessions on the session board: each row its name, task, agent, goal, state and time; four wait for an answer (one of them Codex), two wait on a process"></td>
</tr></table>

The pictures are the [demo](#demo): a made-up team, nobody's real work.

**Summary** (the chart button in the header; it opens on today, and Day and Week switch) answers two questions for a day or a week: how you worked with your agents (agent time against your own, how much of it they worked on their own, how many worked in parallel (subagents too, and its peak: the most at one moment), how many sessions had their work in progress without you, how long they waited for you and what share of their time that was, each against the week or day before, the tasks worked on and the pull requests opened, as one strip per day) and which tasks you worked on (by agent time, with what each did then). It reads the Activity Log below; your own time is an estimate from your messages to agents.

- **Using it.** Keys 1 and 2 switch the view: the session board and the map of links. A click on a card,
  or on a session's leaf on the map, goes to the session's tab; a right click or ⋯ opens its menu, the same in both
  views: open in its agent, reply, hand over to the other agent, where to see it (on the Board: show on the map, unfold;
  on the map: show on the board, put in focus), rename, color, properties (its task, notes, model and effort), snooze,
  close. A click on a Radar row goes to the session sure to be on it (**Hand over** or a ⌘-click gives it the task); otherwise its menu offers where to go, and **New session** under the pointer (or an ⌥-click) starts one for the row;
  below the timeline, folded tails: In work, Waiting for people, Waiting for builds and tests, Others review, Later, Waiting long, Not an action, Seen.
  Open **Recaps** from the header to see the latest changes. Expand any row for its earlier steps. Each session can ask the
  board who already works on an issue, go to that session, or see what waits for you ([Tools for the
  sessions](#tools-for-the-sessions)).
- **Live sessions.** Read from `~/.claude/sessions/<pid>.json`, the Claude Code registry with name, status and cwd. Each card also shows:
  - the tail of the session transcript: Claude's last reply, its `away_summary` ("where we stopped"), PR links, branch, and the task keys it mentions;
  - a lane: **waits for me** (Claude asks a question or waits for a tool permission), **done**, or **working**.
- **Search and history.** Press `/` or Cmd/Ctrl+K, or click the search field. The window opens over the board. The archive box in the header opens Archive. Choose a section to see more results. Use ↑ and ↓ to select, Enter to open and Esc to go back. Use the sliders beside the search field to filter conversations by agent, author or session status. Click × on a filter to remove it. Only a URL with `?q=...` starts the board with filtered panels.
- **Find a conversation.** Search by name, issue key, PR or words from a message. All words must occur in the same message, in any order and case. Try `agent:codex from:agent webhook` or `is:archived from:me gradle`. Filters accept `agent:claude|codex`, `from:me|agent` and `is:live|archived`. Each conversation appears once. Open it to read the match and nearby messages or step through other matches. Resuming a closed session, Claude's or Codex's, takes a separate click.
- **Local index.** The first search builds a private, unencrypted SQLite cache of user and assistant text on this computer. This can take time. Later searches pick up changes incrementally. Codex history is included only when Codex is enabled. Indexing skips tool records and reasoning and sends nothing to a model or remote service. Text pasted into messages is searchable. Without SQLite FTS5 trigram support, the same search can take longer.

## Language and themes

**Language.** The interface language is chosen in ⚙ Settings → General (the theme in ⚙ Settings → Appearance): English, Russian, Indonesian or Greek. By default it follows the browser. Server messages and the prompts the board types into sessions follow the same language. Text written by Claude is shown as it is.

**Themes.** Themes are chosen in the same place, from small previews; a click shows the theme on the whole page, and Cancel brings the previous one back. Aurora is the default. The animated touches:
- aurora: Earth's night side from orbit, with two slowly drifting layers of stars, falling stars and a satellite;
- arena: a radar sweep;
- cyber: a scan line.

None of them moves when the system asks for reduced motion.

## Layout

The board starts with **Your turn** and **Radar** on the left and **Sessions** filling the
remaining space. Open **Recaps** from the header to catch up. You can move, resize and hide
[panes](#panes).

- **Session board.** Short follow-ups like “run it” or “option 2” keep the current subject. A screenshot with a request uses the text you wrote. The board prefers a goal set by the agent, then the latest Recap for that session. When you change topics, the heading may lag until the next regular Recap. The status, questions and results follow the current turn. With Recaps off or missing, the board uses the latest substantive request or the session name. The middle shows a question or recent result below the goal when space allows. Idle means that the turn ended. Expand a row to check the conversation. Click a status count to show just those sessions. Click it again to clear the filter. The arrow beside the waiting count opens the list of questions. Snoozed sessions have a separate count. On narrow boards the elapsed time sits below the status.
- **Middle: Sessions.** Live sessions are rows of the session board; a row opens into the session's card. Rows follow the order of the tabs in iTerm2; the others (Terminal, tmux, the Claude app) come after, in the order they started. A row does not move when its session's state changes: a session that waits for you is marked by its state, and stands out more the longer it waits (from 10 minutes, then from an hour). A frame marks the active terminal tab. All other rows and recaps keep their contrast. A click on a row goes to its session; a right click, or the ⋯ that shows on hover, opens its menu (open in its agent, reply, hand over to the other agent, show on the map, unfold, rename, color, properties with its task and notes, snooze, close); the fold mark ▸ opens the card. The two views are on the buttons at the right of the sessions' title and on the keys 1 and 2 (a narrow sessions column shows only the view in use; its menu has the other): the session board and the map.
- **Session board (key 1).** On the left is the session's headline, the same in every view: its name, its task key and its goal (where room is short the goal goes first, then the key, never the name), and its agent. Click a linked key or PR to open it. The task on the left is the session's one task: the key it took, else the key its name starts with, else its own task. The goal and progress can change while the label stays visible. Narrow rows put the goal below the label. Expand ▸ for details or click the row to go to the session. A status such as “Testing” comes from the running tool. “Idle” says nothing about whether tests passed.
- **The map (key 2).** A mind map of your sessions: a branch for each state that has sessions at the left edge (waiting for you, working, waiting on a process, waiting on others, idle, snoozed; their number, "Sessions: N", is by the legend). Every live session is a leaf of its branch, in the cards' order: its colour, a dot of its state, its name, what is wrong at it (a red ✕ for a PR with a failed build, a speech bubble and N for Radar items waiting for it; each mark's tip says what it is, so the name stays whole) and how long it has been in that state; a session waiting on a process has a clock, one waiting on others two people, and the tip says what for; a session that waits for you pulses, and the leaf of iTerm2's current tab is marked `>_`. Each branch shows its number large; "waiting for you" also names who waits longest (a click puts it in focus), and `n` (or ▶| by the zoom buttons) goes to the next waiting session. A click on a branch folds it (▸) or opens it (▾): a folded branch still shows the focus, the sessions linked to it and the terminal's, and "+N folded" for the rest. "Idle" starts folded. When a session's state changes, its leaf glides to its new branch. The session in focus is open to the right, mind-map style: groups *Tasks*, *PRs*, *Branches* with their numbers, and in each its objects (branches with their builds), each with a line to every session that touches it, and those sessions are lit, so you see at once what your current work touches. A click on a leaf goes to its session, as a card does; ⋯ (on hover) or a right click opens the card's own menu; ◎ or F puts the session in focus. The focus also follows the session of iTerm2's current tab by itself, even when iTerm2 is behind, so a map on a second screen follows your work; the terminal icon by the zoom buttons pins the focus (the icon becomes a pin) and lets it follow again; ◎ on a task or PR or "focus" in its menu puts that in focus, beside its sessions. The legend in the corner names the two kinds of line (works on it: solid blue; mentions it: grey dots); a click on one hides or shows those links (the leaves stay). The pointer over a node or a line lights it and what it links. Lines from the focus to other sessions show only on hover; those sessions are lit and show a link sign with how many things they share (the tip names them); the rest dims only a little; ⓘ by the legend says what every mark means. A click on a task, a PR or a line puts it (the line's far end) in focus; the map does not move when the focus changes, and ← Back (or the key ←) returns to the focus before, with its zoom. ↑ ↓ walk the sessions, → goes to the focus's first object, o opens the focus. A click on a group steps it: ▸ folded (only its number; hover lights the sessions behind it), ◐ active (closed tasks, merged or declined PRs and passed builds wait in one row "+N finished · show"), ▾ all. Groups start active, and each kind keeps its state for every focus; the ▸ ◐ ▾ buttons by the zoom set all groups at once. In a narrow pane the focus's groups open under its leaf. A task in focus says in one line what its parts mean for it: "Blocks 1 · Waiting for you 2 · In progress 2 · Done 1" (a failed build blocks; a PR waiting for your review or merge, a message naming it and a session of it that waits for you are waiting for you), and its parts stand in those groups: Blocks, Waiting for you (with the waiting session's question), In progress, and Done folded. Each row has its action: Answer on a waiting session, Fix it on a failed build or PR (as on the Radar), ↗ to its session. A task or PR in focus says how many sessions it has (from two) and shows, to its right, groups of its PRs, branches, builds (with "running", "failed" or "passed") and the mails and Teams chats that name it; a line's tip says why it links (its branch, a PR it made, linked by hand, only mentioned…). Children stand on an arc around their parent and the lines fan out along its side, as in a mind map. The map is as tall as the screen below it, the wheel scrolls the page; zoom with a pinch, Ctrl/⌘ and the wheel, + and − or the buttons in the corner, move by dragging the free space; "fit" shows the whole tree. The map is never zoomed below 70%: a bigger tree starts at its corner, and the map grows taller and the page scrolls.
- **Notifications.** The bell beside Your turn's count turns on the browser's notifications (macOS, Windows, Linux alike; the browser asks once). Then a session that starts waiting for you while the board is not in front notifies you: one with its name and question, several at once as one. A click goes to the session. Nothing comes for what you already see: the board in front, or that session's terminal tab in front. No sound? The sound is the system's setting for your browser (on macOS: System Settings → Notifications → Google Chrome → Play sound for notifications). Notifications are signed with the board's address (127.0.0.1). You can install the board as an app (in Chrome: ⋮ → Cast, save and share → Install page as app): it gets its own window and Dock icon, and where the browser supports it, its notifications carry the name MY CENTER.
- **Left: Radar**, under Your turn. A strip in time of what needs you now, newest on top, like a feed:
  - meetings of today above the "now" line, a running one at it (a row with no time goes last, under "No date");
  - what a list finds urgent: a question in Jira, a GitHub issue, Slack or Linear that waits for me;
  - pull requests of people that wait for my review, and my PRs that wait for me;
  - mail to me;
  - a build of mine that failed and is mine to fix (TeamCity, GitHub Actions, GitLab CI and Gitea Actions in my sessions' repositories, the Jenkins jobs a connection names): on my branch, or the default branch my merge turned red;
  - a failed build offers **Fix it** (its button, or its pull request's menu when it is that request's check): the session on its branch, else a new one in its repository on its branch, gets its link, what failed (jobs, problems, failed tests) and the end of its log; the session is asked not to start builds or push without your OK;
  - a build that is a check of one of my pull requests is not a line of its own: the pull request's line names the checks that failed, and its menu opens each;
  - a build that waits for my approval (TeamCity's Build approval, a GitHub deployment waiting in an environment, a GitLab pipeline stopped at a manual job: Approve plays it; a Jenkins build at an `input` step: **Proceed…** answers it), whoever started it: ✋, and **Approve…** on the line or in its menu names what goes on and asks once more; nothing else approves a build, no session tool either;
    one that was red before me is not mine, one that runs waits for the machine.

  Each object is one line at the time of its last event, with a dot in its action's color (answer, review, my PR, message, meeting, build); the pointer on a line shows who and why. A click takes the line to its session when the board is sure which: the live one that works on it, handed the task; else a closed one, resumed with the task. When it is not sure (several fit, or none works on it yet) the click opens the menu to choose, a new session among the choices; a message from someone whose other message a session already works on offers that session first. Under the pointer the line shows where its click goes. A meeting is joined instead. A right click, or the ⋯ on hover, opens the line's menu: why it is here, open it, the sessions, snooze in one line, seen. A scale marks the last hour, today, yesterday and the days of the week; the strip goes back a week. What is done or marked seen stays in its place, faded, until it passes the strip's end; what still waits after a week goes to the tail "Waiting long".

  Under the strip, folded tails of what left it: In work (a live session works on it now, or has done its part, by its mark written after the object's last news), Waiting for people and Waiting for builds and tests (a live session has it, and its last answer, written after the object's last news, is marked 👥, waiting for a person such as the author, or ⏳, waiting for a build, tests, a deploy; the menu says whom), Others review (a review someone else already took on, or asked of a team), Later (snoozed until a time), Waiting long (still waits, older than the strip), Not an action (the model check found nothing asked of you; correct it there with "Always wait for me"), Seen. Nothing else: what wants nothing from you is not on the Radar.

  **An object a live session works on** (a question, PR, mail or list item with its issue key) is shown inside that session's card, and stays on the Radar's strip with a mark in the session's color; its menu has the session's button. A session works on a task when it is named after it (its name, branch or first word), created or changed it in Jira (a create, edit, comment or transition the session made), or you linked them; "Make it this session's task" in a task's ⋯ menu links it by hand. Objects that are only information stay in the lists: "for information", notifications from robots and noise. A rule for all lists decides over both: "me" puts an object into the card or the strip, "fyi" and "hide" keep it out.

**The width of the columns** is yours to set: drag the handle between two of them (a column of panes takes at least 260 px, Sessions keep 360 px), and double-click it for the default. The browser remembers it.

On a narrow screen the columns stack, the panes first, down to 390 px wide with nothing sticking out sideways.

## Panes

The five header icons show or hide **Your turn**, **Radar**, **Sessions**, **Recaps** and **Archive**.
The first three start visible. Each highlighted icon represents a visible panel. Click it again to hide
the panel. Its position and size are saved. Counts show waiting sessions and items needing attention. Keep at least one panel visible.

Open **Archive** to browse earlier sessions or search their titles and messages. Click a result to read it.
Use **Resume** where available to continue the session. Press `\` to focus on Sessions and again to restore the previous layout.

**Your turn** lists the sessions
that wait for you: first those that asked you something (a question or a permission), with what they ask, then those
that wait because of their pull request, question or mail, with the reason; the longest waiting first in each, with how
long each waits; a click goes there. It holds the same sessions as "N waiting for you".

**Whose turn it is** comes from the mark the agent ends its answer with (the plugin asks it to): 👉 it waits for you,
💡 it offers a next step (silence is fine), ✅ done, ⏳ it waits for a process (a build, a pipeline, a deploy), 👥 it
waits for another person (a review, a colleague's answer). The mark says what the work waits for, not how the agent
watches it: a review it polls in the background is still 👥. A session's state follows: waiting for you, idle,
waiting on a process or waiting on others; with no mark, a background task or a scheduled wake-up still running makes
it waiting on a process, and a question in its last words makes it wait for you. Drag a pane by its title to move it: onto another pane to go above or below it, or to a column's edge to make a new
column (Sessions stays alone in its column); **Settings → Appearance → Reset the layout** restores the original panels, positions and sizes.
The handles between the columns and between the panes of a column (they show under the pointer) share the room of the
two beside them; a double click gives the two their own sizes back. With Sessions hidden and
the others in one column, they stand side by side. The choice is one for the whole browser: every tab of the
board shows the same panes. Hiding a pane
does not stop its work: recaps are still written and the Radar still checks its sources.

## Recaps

Click the **Recaps** icon in the header to show or hide the change feed.
Hiding Recaps keeps summaries on expanded session cards.

Recaps is a history, not an inbox: it has no unread count. A session's new result or decision moves its row to the
top. Open a row to read it and see the session's history. It stays visible until you fold it. **Go to** opens a live
session. **Resume** restarts a closed one.

The existing helper (haiku by default, `radar.model`) summarizes the task, recent result and any
pending step after a turn. A new question can appear even when the result stayed the same.
Whom a session waits for comes from the mark at the end of its answer, never from the recap: ⏳ is waiting on a
process, 👥 waiting on others. Its pull requests then go to a tail of the Radar: **In work** while the session works,
**Waiting for people** or **Waiting for builds and tests** while it waits. The recap only words it.
`radar.recaps: false` turns the recaps off.

When the model can't answer (Claude's usage limit, no login, no `claude`), the recaps and the Radar's check pause
instead of trying on every refresh: a bar above the Radar says until when (the limit's reset time, when Claude names
it), and **Retry** tries at once. After another error (the network) they wait a little longer each time, without a bar.

## Cards

- **Folded and open.** A folded session is a row of the session board. Click ▸ to open its card: the recap, what it runs now, your last request and Claude's last words, its tasks and PRs, its properties. An open card stays open when its status changes. A working card shows a progress bar and a live timer.
- **Mentions removed by hand.** A key or PR that a session only mentioned in passing can be removed from its card with the ✕ on the link. "Hidden: N" brings the links back.
- **Links on a card:**
  - Jira/SD keys;
  - PRs, found by the session's branch (Bitbucket REST / `gh`) or mentioned by Claude;
  - the branch in Bitbucket/GitHub;
  - TeamCity build chains on the branch (via the `teamcity` CLI), drawn as a TeamCity-like graph with composite groups (Ungroup / Group).
- **Background tasks.** Background shells a session left running are listed on its card. Forgotten ones (older than 3 h) are highlighted. While such a task runs (or a wake-up the session scheduled has not come) and its last answer has no mark, the session is waiting on a process, with the task's description; a mark, written knowing the task, comes first.
- **Markdown.** Texts are rendered as markdown by a small DOM-only renderer that never uses innerHTML.

## Codex

The board shows Codex's sessions too, next to Claude's, when **Settings → Agents and sessions → On the board** is on in Codex's column and
the `codex` command is installed (the ChatGPT app has it inside: link it into your PATH). A card marked "Codex" is one
of them (CX-1..CX-7):

<img src="images/codex.png" width="560" alt="Two Codex sessions from the demo, marked Codex, around a Claude session on the session board: one waits for an answer, one is working">

- **Command line.** A session shows while its terminal runs `codex`; clicking it brings that tab forward. Its status
  is live when Codex's own background service runs: working, waits for your approval, waits for your answer.
- **ChatGPT app.** A thread shows while it works and for 8 hours after its last turn (`codex.live_hours`); clicking it
  opens the thread in the app. From outside, a thread waiting for an approval looks like it is working: the app shows
  that wait.
- **Names on the page.** Buttons and hints name the agent that will do the work: with Codex as the agent for new
  work, "New Codex session for it"; a card says its own agent's name ("Codex is done").
- **Talking to it.** Ask and replies go through Codex's own queue: the session runs the text when it is free.
- **New work for Codex.** **Settings → Agents and sessions → Agent for new work** sends new tasks, issues, PRs and sessions to
  Codex instead of Claude. They open in the ChatGPT app (the text waits in its input box; press Enter) or as `codex` in
  a new tab of iTerm2, Terminal or tmux: **Settings → Agents and sessions → Where sessions open** has a column per
  agent, and each picks its own (AG-6).
- **Recaps.** Codex cards get recaps too, written by Codex itself (`codex exec`, run once, with none of your Codex
  settings, plugins or tools); Claude's sessions are recapped by Claude. A conversation never goes to the other
  vendor. **Settings → Helper → Radar's and lists' helper** moves the Radar's check and the lists' queries to Codex;
  Teams messages never go to Codex. Switching it to Codex asks your consent again: a yes for Claude is not one for
  Codex.
- **Rename and close.** Rename names the thread in Codex itself, so its app and `codex resume` show the name too.
  Close types `/exit` into a command line session's tab; for a thread in the ChatGPT app it takes the card off the board
  until its next turn (the app keeps the thread). Close all closes Codex's sessions too, and Switch on opens them again.
- **Closed threads.** A closed Codex thread is in the archive and in a task's or PR's earlier sessions, read from
  Codex's own files (nothing is written to them). Opening it resumes it where new Codex sessions open; a fork is offered
  only in a terminal.
- **Colors.** Codex has none of its own, so the board keeps a Codex session's color: the card's menu sets it, and
  until then it is one picked from its id.
- **Hand over to the other agent.** While both agents are on, a live card's menu (or ⇄ on an open closed card) starts
  a session of the other agent in the same folder. Its first message is a draft you edit: what it was about, its
  branch, where it stopped, its history's file. Nothing goes before you press Start, and nothing is converted or synced.
- **One agent or both.** Settings → Agents and sessions turns Claude off as it does Codex. With both on, "+ session"
  is a split button: its ▾ picks the agent for new work. Model and effort lists come from the agents themselves.
- **Not available for Codex:** model, compact and an issue's hand-off as a fork. Codex has no way to set these from outside.

## Calendar

- **Day strip.** Under the header: the workday, today's meetings (past ones faded, the current one highlighted, tentative or unanswered ones hatched), the "now" line, and free windows of 30 minutes or more. It spans the workday (09:00–18:00 unless set), longer only for a meeting outside it, and never past midnight; an absence or another event of 12 hours or more stretches nothing and shows only where it overlaps.
- **Next meeting.** Outlined on the strip; the free window before it shows the time left. To the right of the strip only when that says more: the meeting running now (when it ends, **Join**), one about to start (a countdown, **Join**), or tomorrow's first.
- **Radar.** `remind_minutes` before the start, the meeting gets a card in "Radar" with Join and Outlook, and it stays there until it ends. Invitations I have not answered get a card too.
- **Marking seen.** "Seen" in a line's menu on the Radar: the item stays faded until it changes (a new comment, a PR update), and **Bring back** on it returns it at once. What was marked seen is in the tail Seen.
- **What is hidden.** Cancelled and declined meetings.

## Mail

The board is not a mail client: it reads unread mail and never changes it (no read marks, flags, moves or deletes).
- **To you.** A person wrote to you directly. The mail is a line on the Radar's strip; its menu opens it in your mail, starts a session for it or hands it to one. It leaves when you read it.
- **About work.** A mail that mentions an issue key is marked with the live session that works on that issue.
- **Notifications as triggers.** A new notification from Jira or Service Desk triggers an early poll of the lists (Jira news among them); one from Bitbucket or GitHub triggers an early poll of PRs.

## Lists

**Settings → Lists** says what the board keeps an eye on beyond what involves you: a Jira filter, a GitHub project
view, a Slack channel, Linear, GitLab, Bitbucket and more. Each list is drawn under the Radar's timeline, folded: its
name and how many items it found. Open, it shows all of them, the ones with news marked and first. Its rules put items
into pills (groups inside it), hide them, or send them up to the timeline.

- **Built-in lists.** What left the timeline is in lists of the board's own: In work, Waiting for people, Waiting for
  builds and tests, Others review, Later, Waiting long, Not an action, Seen. You can rename them, give them rules,
  move them, or remove them (✕), but not change their queries. Jira news is the built-in "Jira" list, and
  "My pull requests" is a ready-made one.
- **Writing the queries.** The editor shows your connected sources as chips, with one query field each. Describe what
  you want and **Write the queries** fills the chosen chips. The previous queries come back if you want them.
- **Order.** ↑ and ↓ move any list, built-in or not, and the Radar follows that order.

## News from Jira

Jira news is the built-in **"Jira" list** (Settings → Lists): its rules and its lines on the strip work like those of any list.

The board tells two kinds apart: **questions** (the last comment asks you something, or the issue was just assigned to you) are lines on the Radar's strip; **for information** (the last word is not yours but asks nothing) stays off it.

A question someone asked me in Jira is treated like a PR that waits for me:
- **Without a session,** a click on its line starts one for the issue with the question, asked to propose an answer without posting anything; its menu opens it in Jira.
- **With a live session,** the question goes into that session's card, and a click on the line hands it to that session.
- **"Thanks / ok" replies** do not count as questions.
- **Answering in Jira** removes the question from the board.

## Pull requests

**My PRs** each say in their line what they need (waits for me, not ready for review, checks, in review, ready to merge); the list "My pull requests" groups them in pills by its rules. My PRs that wait for me, and PRs of people that wait for my review, get a line on the Radar's strip; bots' PRs and those with enough approvals stay off it.

- **Polling.** Every `interval` seconds the board makes one Bitbucket dashboard call per role plus build status per head commit, and one GitHub GraphQL search per role. Bitbucket threads are re-read only for PRs that changed. A new PR link in a live session triggers an early poll.
  GitLab's merge requests (`gitlab` sources) are two searches per server, mine and those I am a reviewer of, plus each one's own read (its head pipeline, GitLab's word on what blocks the merge); a merge request's discussions are read again only when it changed. GitLab names one `repo!3`.
  GitHub is polled on its own, slower period (`github.interval`, at most one early poll a minute): GraphQL allows 5000 points an hour for everything the user runs with `gh`, and one search costs about 16. After a rate-limit error GitHub is not polled again until the limit resets.
- **Changes between polls** (new commits, CI result, approvals, changes requested, new comments, category) are marked "new" until the PR is opened.
- **Each PR is tied to its session.** A strong tie is one of: the session created or touched the PR (Claude's `pr-link`); the session is on the PR's branch in its repository; the session is linked to the PR's issue key. When there is no session, **＋ session** starts one in the local clone with a prompt built from the PR's reasons.

## Actions

| Action | How it works |
|---|---|
| Go to | Focuses the session's tab in iTerm2 or Terminal, matched by its tty (AppleScript), its tmux window and pane, or the session in the Claude app. |
| Properties (in the card's menu) | The task a session is linked to, its notes (add one), model and effort, plus its directory, branch and context use. Model and effort are typed into the session as `/model`, `/effort` once it is idle. |
| Snooze | Takes a session that waits for you out of "Radar" until a time, or until Claude says something new. |
| Close… | Only for idle sessions. Offers a note on what the whole session did (written by the recaps' model; you can edit it or write your own), types `/exit` into the session and, unless you untick it, closes the tab. Close does not wait for the note: one still being written is finished and kept by the board. Background tasks of the session are stopped. |
| Resume / Fork | Opens a new terminal tab ("Where sessions open" in Settings → Agents and sessions) with `claude --resume <id>` (`--fork-session` for a fork). **Hand over** starts a new session with a short handover instead of the whole history, where the agent can do it (Claude's sessions; not Codex's). |
| Close all / Switch on | "⏻ Close all" by the sessions' title closes every live session and its tab; busy ones close once Claude finishes; sessions in the Claude app leave the board and stay in the app. The board remembers them in tab order (`power_off` in `~/.mycenter/state.json`). **Switch on** opens them all again with `claude --resume`, in that order, with each session's name, model and effort. **Forget** drops the list. Sessions waiting on a process are listed apart, each with what it waits for: wait for them (the default) or close them now; Switch on tells each one what closing cut off. |
| ＋ session | Opens a new tab in a new place (a folder of its own under `workspace.worktree_root`, named after the date and the session) or in a folder of yours: `claude --session-id <uuid> -n <name> [--model …] [--effort …] [--permission-mode …] [prompt]`, with the model, effort and permissions of Settings → Sessions → New sessions (a Tasks group may set its own model and effort). |
| Tasks | A picker of your issues, grouped as `picker` in the config says. Each row offers to go to the issue's live session, resume its archived one, or create a new one: in the issue's own place (`<worktree_root>/<KEY>`, with a worktree of the repository its facts point to; every session of the issue works there) or in your project as it is (the board changes nothing in it, and warns when a live session already works there). A new session's prompt holds the ticket plus the notes and away-summaries of earlier sessions about it. You can also type any key and press Enter. |
| ✦ Ask Claude | On a PR, question, list item or mail: sends it to the session it belongs to, or starts one, with a prompt built from it (the PR's reasons, the question, the mail). |
| ▾ sessions | Next to ✦ on a PR, list item or mail: the sessions that work on it, best first (live, then the most recent). Each row goes to its session (→, or ↻ to resume a closed one) or sends it the task (✉); **＋ new session** starts another one. |

## Tools for the sessions

The plugin gives every Claude Code session these session tools (an MCP server, `mcp/board.py`), so the sessions
know about each other:

- **who_works_on**: Claude asks it once when you give it an issue to work on. If another live session already works on
  the key, Claude tells you, with that session's state, branch and pull requests, and offers to go there before it
  does any of the work. With none live, it names the last closed session that did.
- **go_to_session**: brings that session's tab (or its app's window: Claude's, Codex's) forward, when you agree.
- **tell_session**: when you ask a session to pass something to another one (Claude to Codex, or back), the board
  types it into that session and submits it, marked as coming from the first session, and shows it as a handed task.
- **what_waits_for_me**: when you ask a session what waits for you, it gets the sessions that wait for you and what
  what waits on the Radar's strip (meetings, PRs, mail, Jira questions, lists), without what you marked seen.
- **take_key**: the session tells the board it works on the key; its card shows the key as its own, and you unlink
  it on the card like any link by hand.
- **teams_reply**: the session replies in a Teams chat or thread for you; nothing is sent before you confirm it in the
  system's dialog (TEAMS-12).
- **teams_message**: the session writes to a person in Teams for you, even with no chat between you yet (with New
  chats on); if several people match, it asks you which one; nothing is sent before you confirm the person and the
  text in the system's dialog (TEAMS-13).
- **set_focus** lets an agent describe its current goal in up to 60 characters without renaming the session.
  The board keeps it in memory for the current request. A new request replaces it, except for brief replies such as “yes”.

The same tools work in Codex once the plugin is installed there (see "Codex"): each call names its thread, so the
board knows which Codex session asks.

The plugin's own hook allows these tools, so they ask no permission. When the board is not running, they say so and the
session goes on.

## Security

What the board promises, and what it does not, are rules in [the spec](rules.md#security-and-privacy) (SEC-*).

- **Local only.** The server listens on `127.0.0.1` only and answers only requests whose `Host` is `127.0.0.1` or `localhost`. That rules out DNS-rebinding pages.
- **Token.** Every action needs a token, `~/.mycenter/token`, readable by you only, which the page gets with itself. Another site open in the browser cannot act on the board.
- **What the local server gives, and to whom.** Reading needs no token: the page reads the sessions, the Radar, mail,
  pull requests, the calendar and the settings with plain GET requests. Another site in the browser cannot read them (the
  `Host` check, no CORS header, `no-store`), but another program on this computer can, as it can read `~/.mycenter`
  when it runs as you. The settings come back with every secret hidden (`***`; a calendar's secret address keeps
  only its host), as Claude gets them; what Settings sends back hidden keeps its saved value. A computer shared by several people is not what the board is made for.
- **Your data.** `~/.mycenter` and every file in it (the configuration and its backup, the sessions' index, recaps, prompts) are readable by you only. A board started on files an older version left readable by others narrows them.
- **What it reads.** The board reads Claude Code's files. It writes to a session only what you ask for: a typed command or a prompt.
- **Mail, issues and builds.** It never marks mail read, never moves a message, and never posts to Jira or a
  pull request. It writes to a source only on your click: a build's approval (or its input, a GitLab manual job),
  after it names what it lets go on, and a Teams reply, after you confirm it in the system's dialog.
- **The sessions' tools.** They reach only the local board, with the same token: they read what waits for you and the
  sessions, link a key to a session, bring a tab forward, and change the board's own settings with a preview first and
  an undo. A Teams reply (`teams_reply`) is sent only after you confirm it. None of them reads a password, approves a build or allows the Radar's check.
- **What goes to a model.** The board asks a cheap Claude model (haiku by default) through your own Claude Code and
  account, for five things and nothing else. Each runs with no tools, none of your MCP servers and nothing kept
  (`--tools ""`, `--strict-mcp-config`, `--no-session-persistence`), with the text on its standard input. Settings →
  Helper counts each one.
  - **The recaps**, by themselves, when a session's turn ends: its first prompt, its last recap and the end of its
    conversation (your prompts, Claude's texts, and what its tools did in Claude's own words, file names included). No
    commands and no tool output. On by default; off in Settings → Helper (`radar.recaps`).
  - **The Radar's check**, by itself, for a candidate the rules found (a person's mail to you, a question in an issue,
    a Slack message): who it is from, its title and the start of its text (800 characters). It sends other people's
    words, so the board asks once, in a bar above the Radar, before the first of them goes; until you allow it, a
    simple filter alone decides. Your answer is kept in the board's state, where no tool of the board's reaches. Off in
    Settings → Helper (`radar.check`); switching it on there again asks again.
  - **The note on closing a session**, when you close one: its task, its recaps and the end of its conversation, as a
    recap reads it.
  - **A handoff**, when you split an issue off a session: the session's whole conversation, as a fork of it, tool
    output included: what that session's model has already seen.
  - **A list's queries**, when you ask Claude to write them: your words, the names of the connected instances, your
    issue key prefixes and repositories; then each query's count, first titles and error.

  Every one of these runs without tools and without your or the project's Claude Code settings (`--setting-sources ""`):
  a project's hooks, CLAUDE.md and plugins do not run in it.
  No call sends a password the board holds, the configuration or a file of `~/.mycenter`. Nothing else leaves the computer, apart from
  the board's own calls to the sources you set up and the daily look at the plugin's version on GitHub.
- **Passwords.** The configuration keeps references (`keychain:NAME` or `$VARIABLE`), not secrets, unless you type one
  in yourself.

## Files

- `~/.mycenter/config.json`: the configuration (see [configuration.md](configuration.md)), with the previous version in `config.json.bak`.
- `~/.mycenter/config-history/`: the latest 100 versions of the configuration, each with who changed it (the settings window, Claude, or "by hand" for an edit of the file itself) and why; readable by you only.
- `~/.mycenter/index.json`: Claude transcript metadata.
- `~/.mycenter/activity.db` holds the local Activity Log for enabled agents. The board imports available transcripts in the background and checks for changes every minute. It records transition times, session IDs, source locations and explicit task links. Message bodies and tool output stay out of this file. The journal retains imported metadata when a transcript disappears or an agent is turned off. Older work may have no known task. It keeps 90 days (`activity_days`): older events are deleted and are not imported again. `0` erases the journal and keeps none; setting the term back imports the available transcripts again. Past task link changes cannot be recovered from transcripts.
- `~/.mycenter/dialogue.db` holds searchable conversation text. To clear this cache, stop the server and delete the file. The next search rebuilds it from available transcripts.
- `~/.mycenter/state.json`: notes per session, names, colors, snoozes, the issue → sessions link, removed items, hidden links, queued commands, the switched-off sessions and the remembered directories.
- `~/.mycenter/projects.json`: cached project keys of the Jira instances.
- `~/.mycenter/prs.json`, `lists.json`, `calendar.json`: what each feed found last, so a restart
  brings no false news and keeps the meetings when a calendar is briefly unreachable.
- `~/.mycenter/hook.json`: what the plugin's start hook did last, and in which kind of session.
- `~/.mycenter/server.log`: the server's output when the plugin or a LaunchAgent runs it.
- `~/.mycenter/prompts/`: starter prompts handed to new sessions, removed after 3 days (with other leftovers: an
  Exchange request file after an hour, a cut-off write's `.tmp` after a day).
- `~/.mycenter/token`: the token of the page's requests.

## Releases and updates

- **Two channels**, as two branches of the repository:
  - `release` (`/plugin marketplace add fishinitself/mycenter#release`): the releases, 0.2, 0.3, … Each has its
    release notes, in [CHANGELOG.md](../CHANGELOG.md) and on [GitHub](https://github.com/fishinitself/mycenter/releases). This is the one to use.
  - `main` (`/plugin marketplace add fishinitself/mycenter`): every merged change, as it lands. For working on the board.
- **Version numbers.** A release has two parts: `0.2`. The builds on `main` after it have three: `0.2.1`, `0.2.2`, …
  (each merged change adds one). Versions are compared as numbers: `0.2.5` is newer than `0.2`, and `0.3` newer than
  `0.2.5`. Claude Code sees an update when the version string changes.
- **Getting updates.** Once a day the board reads the version on its channel on GitHub (one file; nothing about you is
  sent). When a newer one is out, its strip says "MY CENTER 0.4 is out", with what is new and **Update**: Claude Code
  fetches it and the board starts again on it. ⚙ Settings has "Check for updates" next to the version, and General →
  "Check GitHub for a new version once a day" turns the reading off. Claude Code can also update a third-party plugin
  by itself once you turn it on: `/plugin` → Marketplaces → mycenter → Enable auto-update. By hand:
  `/plugin marketplace update mycenter`, then `/plugin update mycenter@mycenter`; in Codex,
  `codex plugin marketplace upgrade mycenter`, then `codex plugin add mycenter@mycenter`. A running board moves to the new version with the next session's
  start, or at once with **Restart now** in the strip it shows while a newer version is installed. ⚙ Settings shows
  the version that runs, how it was installed, and whether auto-update is off. An open page loads anew by itself
  when the board starts on a new version (not while a window is open or a search is typed).
- **Switching channel:** remove the marketplace (`/plugin marketplace remove mycenter`) and add it again with or
  without `#release`.
- **From a clone:** `git checkout release` (or stay on `main`), `git pull`, start `server.py` again.
- How a release is made: [releasing.md](releasing.md).

## Troubleshooting

- **The page does not open.** Check that `python3 server.py` is running and printed `MY CENTER: http://127.0.0.1:7777`. On the very first start it prints `indexing transcripts…`; the page opens meanwhile and shows how far the index has got.
- **"Go to" does nothing, new sessions do not open.** macOS has not allowed the server to control iTerm2 or Terminal. Allow it in System Settings → Privacy & Security → Automation.
- **A new tab opens but says `claude: command not found`.** `claude` is not on the `PATH` of the shell the terminal starts.
- **A source says it is failing.** Its reads keep failing, even if it read something before: the Radar shows it with its error until a read works again.
- **No PRs, questions or mail.** Open ⚙ Settings, press **Check** on the integration, and look at the error line under "Radar". With a LaunchAgent, check `PATH` and the credential variables, and look in `~/.mycenter/server.log`.

## Tests

Before a change is merged, seven checks run:

```
python3 -m unittest discover -s tests       # the server in an empty home, sessions, sources, hooks, the config gateway, rules
node tests/check_page.js                    # the page's scripts parse; every language has every text; every Settings field is in the reference
node tests/browser_smoke.mjs                # the page in headless Chrome: views, Settings tabs, themes, no script errors
node tests/browser_demo.mjs                 # the demo board in headless Chrome: a task handed over; Codex: cards, menu, a name, a text, off
node tests/browser_map.mjs                  # the map in headless Chrome, every theme and language, wide and narrow: text in its boxes (seconds)
ruff check .                                # bugs only: syntax, undefined names, unused imports
mypy                                        # calls with arguments a function does not take, missing attributes (mypy.ini)
```

A browser test never hangs silently (#594). Each step to Chrome gets 180 s, or `SMOKE_STEP_MS` milliseconds. A step
that runs over fails with its name. A dialog the page opens is closed and reported. `SMOKE_TRACE=1` prints each step
and its time.

The unit tests are one file per package (`tests/test_<package>.py`); each passes when run alone.

GitHub Actions runs them on Linux and Windows with Python 3.9 and the latest, and on macOS after a merge to main.

