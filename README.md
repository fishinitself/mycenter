# MY CENTER

A local board for people who keep many Claude Code sessions open in iTerm2, Terminal, tmux or the Claude app. In one browser page it shows:
- which session waits for you, which is working and which is done;
- the PRs, Jira questions, mail and meetings that need you.

From the page you can switch to a session's tab, start a new session for an issue, or resume one from the archive.

The board runs on your Mac only. It listens on `127.0.0.1`, keeps its data in `~/.mycenter`, and needs nothing beyond the Python standard library.

## Requirements

| What | Why |
|---|---|
| **macOS** | The board drives iTerm2 and Terminal through AppleScript (`osascript`). |
| **[iTerm2](https://iterm2.com), Terminal or the Claude app** | Where the sessions run. In iTerm2 and Terminal the board focuses a session's tab, opens new ones and types `/rename`, `/color`, `/exit` into them; iTerm2 tabs also take the session's color. Terminal opens new sessions in new windows (in tabs with System Settings → Desktop & Dock → "Prefer tabs when opening documents: Always"). Other terminals are not supported yet. |
| Optional: [tmux](https://github.com/tmux/tmux) | Sessions inside tmux (in any terminal, on macOS or Linux) are driven through tmux itself: go to selects the session's window and pane and brings forward the terminal tab that shows it, text is typed with `send-keys`, the window's name in the status line takes the session's color. With "Open sessions in: tmux", new sessions open as new tmux windows; when no tmux runs, the board starts a `mycenter` tmux session and attaches to it in an iTerm2 tab (or Terminal). |
| **Claude Code CLI** | `claude` on the `PATH` of the shell your terminal starts. The board reads its session registry (`~/.claude/sessions/`) and transcripts (`~/.claude/projects/`). Tested with Claude Code 2.1. |
| **Python 3.9 or newer** | Only the standard library, nothing to install. The `python3` that comes with macOS (3.9) works. |
| **A browser** | Any current one; used daily in Firefox and Chrome. |
| Optional: [`gh`](https://cli.github.com) | GitHub PRs (logged in with `gh auth login`). |
| Optional: the `teamcity` CLI | TeamCity build chains on a session's branch. |
| Optional: Jira, Bitbucket Server, Exchange (EWS), Gmail, iCal, Slack, Linear | Issues and their news, PRs, mail, the calendar and messages. GitHub issues, PRs and Projects go through `gh`. Each is switched on in ⚙ Settings → Sources. |

## Install and run

```bash
git clone https://github.com/fishinitself/mycenter.git
cd mycenter
python3 server.py
```

Then open **http://127.0.0.1:7777**.

- **The first start** indexes every transcript in `~/.claude/projects` into `~/.mycenter/index.json`. With a large history this takes a minute or two, and the page is served once it is done. Later starts read the index and update it incrementally.
- **macOS permission.** The first time the board talks to iTerm2 or Terminal, macOS asks whether the app that started the server (Terminal, iTerm2, or `python3` for a LaunchAgent or the plugin) may control it. Allow it. You can change it later in System Settings → Privacy & Security → Automation.
- **Stop** with Ctrl+C.
- **Update** with `git pull` and a restart. Changes to `static/` need only a page reload.
- **Another port or data directory:** `MYCENTER_PORT=7778 MYCENTER_HOME=~/mc-test python3 server.py`.
- **Keep transcripts longer.** Claude Code deletes transcripts after 30 days by default, and the archive and notes go with them. To keep a year, set `"cleanupPeriodDays": 365` in `~/.claude/settings.json`.

### As a Claude Code plugin

The repository is also a Claude Code plugin. Installed this way, the board starts by itself with the first Claude Code
session (in a terminal or in the Claude app), and `/mycenter:open` gives its address:

```
/plugin marketplace add fishinitself/mycenter
/plugin install mycenter@mycenter
```

- **Start.** When a session starts and nothing listens on the board's port, the plugin starts the server in the
  background. Its output goes to `~/.mycenter/server.log`. A board you started yourself (from a clone, a LaunchAgent)
  is left alone.
- **Update.** After `/plugin update`, the next session start replaces a server running from the older plugin version.
- **Switch off the start** with ⚙ Settings → General → "start the board with a Claude Code session"
  (`"autostart": false` in the config), for example when a LaunchAgent runs the board.
- **Did the hook run?** `~/.mycenter/hook.json` holds its last run: time, what it did, the kind of session.
- `python3` must be on the `PATH` of Claude Code.

### With the Claude app

The board also works with sessions in the Claude desktop app, with no terminal:
- Settings → Sessions → "Open sessions in: Claude app". New, reopened and issue sessions then open in the app
  (a prompt waits in its input box; press Enter), and "go to" switches to the app's session.
- With the plugin installed, the board starts with the first app session.
- Asking a session about a PR, a mail or a Jira question: nothing can be typed into an app session from outside.
  While it is busy, the plugin's Stop hook gives Claude the text as its turn ends, and Claude goes on with it.
  When it is idle (or ran no turn since the board started), the text is copied for you to paste.
- Open the board in the app's built-in browser, next to the sessions. Its `claude://` links (go to, open again,
  ＋ session, "in the app N") work from there too.

### Start at login (optional)

A LaunchAgent keeps the board running. Save this as `~/Library/LaunchAgents/local.mycenter.plist`, with your paths:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>local.mycenter</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/python3</string><string>/Users/YOU/mycenter/server.py</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/Users/YOU/.mycenter/server.log</string>
  <key>StandardErrorPath</key><string>/Users/YOU/.mycenter/server.log</string>
</dict></plist>
```

Load it with `launchctl load ~/Library/LaunchAgents/local.mycenter.plist` (and `unload` to stop it).

A LaunchAgent does not see the variables of your shell profile:
- **`PATH`** must reach `gh`, `teamcity` and `curl`.
- **Credentials** given as `$NAME` in the config must go into `EnvironmentVariables` too; `keychain:NAME` needs nothing there.

## First setup

**Without any config,** the board already shows:
- the live Claude sessions and which one waits for you;
- the archive of past sessions, with search;
- the active terminal tab.

It can also start, resume, rename, color and close sessions.

**The quickest way to set up the rest is with Claude.** With the plugin, run `/mycenter:onboard` in any Claude
session, or press the button that "Radar" offers while the board has no sources. Claude looks at this computer and your past
sessions (repositories, issue trackers, code review, CI, tools), then goes part by part, most important first: language
and where sessions open, where your tasks live (Jira, GitHub, Linear), code review (Bitbucket, GitHub), messages (Slack,
mail), the calendar, CI (TeamCity), and lists of what you already keep in those sources (Jira filters and boards, mail
folders and labels, Linear views). You answer mostly by picking options; passwords never go through the chat.

**Or switch things on yourself in ⚙ Settings,** in the header (or copy `config.example.json` to the board's
`config.json` and edit it):
1. **General:** language and theme.
2. **Sources:** add Jira, Bitbucket, GitHub, Gmail, Exchange, iCal, Slack, Linear or TeamCity, and press **Check**.
3. **Where to work:** the folders your repositories live in, and how a session for a task gets its working copy and
   branch; an example task shows the result as you change it.
4. **Tasks:** groups of your issues for the task picker.
5. **Lists:** what the board watches and where it puts it: Jira news, GitHub issues, mail with its rules, and your own
   lists (**＋ from what you already have** offers the filters, folders, labels and views of the connected sources).
6. **Pull Requests**, **Calendar**, **Sessions:** switch them on and tune them.

### Set it up with Claude

With the plugin, ask Claude in any session, or run `/mycenter:configure <what you want>`. In ⚙ Settings, **✦ Set up with Claude** by a tab's title, or the small **✦** by any field, source or list, opens a Claude session that already knows where you were: the tab, the field and its setting, and its value (a password never: only its `keychain:`/`$` reference). Where a setting is easier to describe than to fill in (sources, Tasks groups, where sessions work, lists and their rules), Settings say so with **Describe it to Claude**. Examples:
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

Edit the settings in the **⚙ Settings** window in the header, or copy `config.example.json` to `~/.mycenter/config.json` and edit the file. The board re-reads the file when it changes.

The window groups the settings into tabs: General, Sources, Tasks, Where to work, Pull Requests, Sessions and others, plus a JSON tab with the whole file. **Sources** lists every connected system as one row (kind, address, Check, a switch, remove); **＋ add a source** offers the kinds. Jira and TeamCity can have several instances; Bitbucket, GitHub and Exchange one each for now. A switched-off source keeps its settings (`"enabled": false` in the file). Grey text in a field is the default. **Check** tests a Jira instance, Bitbucket, GitHub or TeamCity with the values in the form. Each save keeps the previous file as `config.json.bak`. Credentials can stay out of the file as environment variables (see *Credentials* below).
Nothing organisation-specific lives in the code.

- **Without a config**, the board shows Claude sessions and the archive, and works with iTerm2 and Terminal.
- **Each section switches a feature on:**

| Key | What it does |
|---|---|
| `language` | Interface language: `"en"`, `"ru"`, `"id"` (Indonesian) or `"el"` (Greek); leave it out to follow the browser. Prompts the board types into sessions follow it too. |
| `theme` | The look, Aurora by default: `"aurora"` (night violet with color glows), `"dawn"` (warm cream with pastel glows), `"comic"` (a clear-line comic page: white paper, one even ink line, flat calm colours, caption boxes and speech balloons), `"cyber"` (90s cyberpunk: phosphor and neon, CRT grid and scanlines), `"arena"` (a tactical-shooter HUD: gunmetal and amber, hex grid, radar, chamfered panels), `"poster"` (an early-Soviet avant-garde print: aged paper, red and black diagonals, a slogan). The comic and poster themes' fonts (Bangers, Balsamiq Sans, Oswald; SIL Open Font License) are bundled in `static/fonts`, so no theme loads anything from the internet. Plain looks: `"light"` (Light simple), `"dark"` (Dark simple) and `"system"` (System simple: light or dark as the system). |
| `roots` | Directories (and their subdirectories) offered when creating a session. |
| `jira` | Jira instances, Server/Data Center or Cloud: `url`, plus `user`/`password` (see *Credentials* below; for Jira Cloud the user is the account's e-mail and the password an API token made with **Create API token**, not one with scopes). `*.atlassian.net` is taken as Cloud, or set `"cloud": true`. The board asks each instance for its projects, so an issue key opens in the right one by itself. Other settings refer to an instance by its host. `prefixes` is an optional override: project keys to always open there, or `"*"` for whatever was not found. |
| `key_prefixes` | Which `KEY-123` strings count as issues. If empty, the board uses the project keys of the configured Jira instances, fetched and cached for a day. |
| `picker` | Groups in the Tasks window, from any issue tracker: `[{"source": "jira" \| "github" \| "linear", "instance": ..., "show": "mine" \| "sprint" \| "project" \| "following" \| "created" \| "custom", "board": 11, "team": "ENG", "project": "my-org/7", "view": 3, "scope": "org:my-org", "query": ..., "title": ..., "limit": 100, "exclude_previous": true, "model": ..., "effort": ...}]`. Jira shows all five (sprint: the board's active sprint; custom: a JQL), GitHub all but sprint and project with a search (custom: a GitHub search; `scope` narrows them), and from a GitHub project (`project`: owner/number or its URL) its current iteration (sprint: `iteration:@current` and `query`, by default `assignee:@me`; `{sprint}` in the title is the iteration's name) or its items as a view (`view`, its number) and `query` (a project filter) show them (project; neither: my open items); a task's category comes from the order of the project's Status options, and drafts are left out, Linear all but custom (sprint: the team's active cycle). Without `title` a group is named by what it shows. An older group, `{"title", "jira", "jql", "board"}`, keeps working as Jira. A GitHub task opens a session in its repository's local clone, as Where to work says; a Linear task in the folder remembered for its team, else the board asks. |
| `dir_by_prefix` | The folder for issues with this key prefix: proposed for a new session when the issue's facts (a PR, earlier sessions, a component) point nowhere else, and used as a Linear team's repository. Without it, the board remembers the last choices per prefix and proposes the folder only while they agree (a prefix whose issues live in different repositories gets no guess). Settings → Where to work shows both as one list. |
| `bitbucket` | Bitbucket Server `url` plus `user`/`password`. Used for PRs by branch and branch links. |
| `github` | `{"cli": "gh"}`. Used for PRs by branch, GitHub searches and GitHub Projects (lists of a project or one of its views); reading projects needs gh's `read:project` scope: `gh auth refresh -s read:project`. |
| `teamcity` | `url` plus `cli` (the `teamcity` CLI), or a list of them for several servers. Used for build chains on the branch and build links in transcripts. The board runs the CLI with `TEAMCITY_URL` set to the server, so log in to each one once with `teamcity auth login -s URL`; an optional `token` (`$NAME` or `keychain:NAME`) is passed as `TEAMCITY_TOKEN` instead. |
| `exchange` | Exchange Web Services, used by the calendar and mail: `ews_url`, `auth` (`ntlm` or `basic`), `user` / `password`, `web_url` (Outlook on the web, for "open in Outlook" links), and `read_mail` (`false`: its mail stays off the Radar). Requests go through `curl`; the credentials reach it on stdin, never on the command line. |
| `ical` | Calendars by an iCal address, one or a list: `url` (the link to the `.ics`; it is a secret, so `$NAME` or `keychain:NAME` work: Google's is in the calendar's settings, "Secret address in iCal format"), `name` (a label), `email` (my address in it, for invitations without my answer; for Google it is taken from the link). Recurring events, exceptions and moved occurrences are expanded; on Windows, time zones need the `tzdata` package (without it, local time is assumed). |
| `calendar` | Meetings of Exchange and the `ical` calendars, for today and tomorrow; a meeting in two of them shows once. `workday` (`["09:00", "18:00"]`) sets the day strip, `remind_minutes` sets how early a meeting enters "Radar", `interval` sets the poll period, and `join_patterns` are the regexes for the join link (default: Teams, Zoom, Google Meet). |
| `mail` | Unread Inbox mail of every mailbox in Sources (Exchange, Gmail), read-only, as events for the Radar (see Mail below). The keys: `unread_limit` (how many of the latest unread mails to look at), `my_names` (how I appear in To; default: asked from the mailbox), `robot_patterns` (senders of robots' mail; they replace the built-in list of noreply, jira, github…). Old mail rules (`mail.rules`, the Mail list's `mail_rules`) are read once: their senders of notifications and noise join `robot_patterns`, a mailbox hidden whole gets `read_mail: false`, the rest goes. |
| `questions` | Read as the **"Jira" list** (`lists[]` with `"preset": "jira"`) and saved as it; these keys go on in its `jira_rules`. News from Jira, shown like PRs. The sources are comments that mention me, new comments on issues assigned to me or reported by me, and issues newly assigned to me (`sources.*`), over the last `days`. An issue waits for me when the last word in it is not mine and that comment asks something (`ask_patterns`, default: a question mark, "please", "could you", "take a look"…); otherwise it is "for information". With `skip_done`, done issues count only when someone addresses me directly. `bot_patterns` match the login or display name. `instances` limits which Jira instances are polled. |
| `slack` | Slack workspaces, each `{"token": "keychain:mycenter-slack", "name": ..., "days": 3, "interval": 90}`. The token is the User OAuth Token (`xoxp-…`) of an app the user creates in their own workspace (api.slack.com/apps → Create New App → From scratch), with the read-only user token scopes `search:read`, `im:read`, `im:history`, `mpim:read`, `mpim:history`, `channels:history`, `groups:history` and `users:read`. Shows, from the last `days`: direct messages whose latest message is not mine, mentions of me I did not answer, and threads I wrote in where someone answered after me. One waits for me when it asks something (the Jira news' `ask_patterns`). An app made in one's own workspace is internal, so Slack's tighter limits for apps distributed outside its Marketplace do not apply. |
| `attention` | The rules for all lists (Settings → Lists), across feeds and lists (PRs, the calendar, Slack, Linear, and every list); checked before a list's own rules. A rule's `source` is a feed, a list's title (`"Jira"`), or `lists` for every list; for a list's items `state` is the source's verdict (`me`, `fyi`, `assigned`, `mine`, `involved`) or the news (`new`, `comments`, `status`), and the old `questions` and `issues` still mean the Jira and GitHub lists: `{"rules": [{"source": "prs", "where": ..., "who": ..., "key": ..., "text": ..., "state": ..., "older_than": 14, "newer_than": 1, "action": "me" \| "fyi" \| "hide", "note": ...}]}`. Checked from the top, the first rule that matches decides. Conditions are patterns or lists of them (any matches); `source` is a feed name; `state` is how the board filed the item, in that source's terms (e.g. `me`, `fyi`, `bot`, `dm`); `older_than`/`newer_than` are days. `me` puts an item on the Radar's strip even when the board decided otherwise, `fyi` and `hide` keep it off the Radar. Rules change only that column, not session cards; for the calendar only `hide` applies. Example: `{"source": "prs", "who": ["dependabot", "renovate"], "action": "hide"}`. |
| `linear` | Linear workspaces, each `{"api_key": "keychain:mycenter-linear", "name": ..., "days": 7, "interval": 120}`. The key is a personal API key (Linear → Settings → Security & access → Personal API keys; read access is enough). Shows Linear's inbox: an unread notification that mentions me, assigns an issue to me, or brings a comment that asks something waits for me; other unread notifications are in the inbox group; my open issues without one are under assigned. A notification read or archived in Linear leaves the board. |
| `radar` | The Radar's strip (Settings → Radar): `{"days": 7, "hide_done": false, "place": {"message": "off"}, "check": true, "model": "haiku"}`. `days` is how far back the strip goes (what waits longer moves to the tail "Waiting long"); `hide_done` hides what is done or marked seen instead of leaving it faded in its place; `place` takes an action (`answer`, `review`, `mypr`, `message`, `meeting`) off the Radar (`off`); `check` and `model`: a cheap model reads people's mail and the questions in issues and drops what wants nothing from you (`model` empty turns it off); `recaps` (on by default): the sessions feed under the Radar, a three-line recap of each session (the task, what was done, what is next) by the same model, also shown on the cards. |
| `lists` | What to keep an eye on, beyond what involves me: `[{title, match: {jira, jira_instance, jira_instances, github, github_project, github_project_view, github_project_query, slack, linear, linear_view, linear_filter, linear_workspace}, news: {new, comments, status}, waits, rules, limit, days}]`. Each source runs its own search (JQL, a GitHub search, Slack's and Linear's search). A GitHub list can read a GitHub project (`github_project`: `owner/number` or its URL), as one of its saved views shows it (`github_project_view`: the view's number; the list follows its filter) and with a filter of its own (`github_project_query`, as in the project's filter bar); an item's status is the project's Status field, so moving it between columns is news, and drafts are listed too. A Linear list can read a saved view (`linear_view`, its id: the list follows the view as it changes in Linear) or a Linear issue filter (`linear_filter`, e.g. `{"project": {"id": {"eq": "…"}}}`), in one workspace with `linear_workspace`; with `linear` as well, the text search runs within the view or the filter. Criteria the user has already prepared (Jira filters and boards, Exchange folders, Gmail labels, GitHub repositories, projects and their views, Slack channels, Linear views, projects and teams) are listed by `bin/mcconfig.py choices`, ready to use as a list's `match`; in ⚙ Settings → Lists, **＋ from what you already have** shows them with check boxes and adds the ticked ones as lists. News is a new item, a new comment or a status change. `rules` (optional) decide where each item goes, the first that matches: the conditions of attention rules plus `verdict` (the source's own judgment, as its own feed makes it: Jira `waits` \| `fyi`, GitHub `waits` \| `assigned` \| `mine` \| `involved`) and `news`; `to` is `waits` (the Radar's strip), `hide`, or the name of a pill of the list. Without rules, news goes into the list's pill and, with `waits`, what waits for me onto the Radar's strip. `bin/compare_placement.py` compares where an old feed and a list put each item. |
| `issues` | Read as the **"GitHub" list** (`"preset": "github"`) and saved as it. GitHub issues that involve me, through `gh` (the GitHub connection): `query` (a GitHub search, default `is:issue is:open involves:@me archived:false`), `interval` (seconds, default 120). An issue waits for me when its latest comment is not mine and mentions me, or the issue is assigned to me and the comment asks something (the Jira news' `ask_patterns`); the others are grouped as assigned to me, opened by me, and involving me. |
| `prs` | Pull requests: mine and those waiting for my review, from Bitbucket (`bitbucket` section) and GitHub (`gh`). What a PR still needs before the merge comes from the platform itself: Bitbucket's merge checks (approvals, required reviewers, builds, quality gates, tasks) and GitHub's review decision, required checks and branch state; a review request that already has enough approvals by those rules leaves my queue. A red check on my PR (a build, tests, a quality gate) puts it on me even when the merge does not require it (docs/rules.md, PR-6). Keys: `interval` (seconds); `github.author_query` and `github.review_query` (GitHub search); `github.interval` (seconds, default 180); `ack_patterns` (a thread whose last comment matches is answered; unset, a short reply such as "thanks", "ok", "LGTM" or "спасибо" is (docs/rules.md, CONV-2); on GitHub, comments in the PR's conversation by others after my last one count as a thread too, apps' reports aside); `summary_pattern` and `summary_block` (review summary comments: only each reviewer's latest counts, and only a blocking verdict with no reply and no later commits); `bot_patterns`. |
| `workspace` | Where a session for an issue runs. The board finds the issue's repository by `hints`, in order: `pr` (a PR of the issue, from the PR list, Jira remote links or the Bitbucket development panel, giving the repo and its branch), `session` (the directory of earlier sessions *about* the issue — created for it, named after it or on its branch, not ones that only mention it; for a worktree, its main clone), `component` (a local repository named like a Jira component), `prefix` (the directory remembered or configured for the key prefix; only a guess, so the dialog then preselects that directory itself, not a new worktree). By default (`mode: worktree`) the session works in the task's own place, `<worktree_root>/<KEY>`, with a git worktree of that repository at `<worktree_root>/<KEY>/<repo>` (a place may hold several); `mode: clone` works in the repository as it is. A worktree made before places (`<worktree_root>/<KEY>` itself) stays a place where it is. Settings → Where to work lists the places the board made; removing one shows first what would be lost (changes not committed, commits not pushed, files of its own), removes only on a second click, never while a session works in it, and takes its worktrees out of their repositories too. Housekeeping (`housekeeping_days`, default 7, 0 = off) removes a place the board made when no session and no file change touched it for that many days and nothing would be lost; one with something to lose stays, marked in that list. With a PR, the worktree is on the PR's branch; a branch already checked out elsewhere is reused. Without a PR, the worktree is detached from the default branch, or on a new branch named by `branch.github` / `branch.bitbucket` (e.g. `"{key}"`, null = detached). `fetch` runs `git fetch` first. The dialog also offers the main clone or any other directory. |
| `gmail` | Gmail mailboxes over IMAP, one or a list: `user` (the address) and `password` (a Google app password, Google Account → Security → App passwords; not the account password), and `read_mail` (`false`: its mail stays off the Radar, e.g. a personal mailbox). Read-only, like Exchange. |
| `open_in` | Where new and reopened sessions open: `"iterm"` (a new iTerm2 tab, the default), `"terminal"` (a Terminal window), `"tmux"` (a tmux window) or `"app"` (the Claude app). |
| `autostart` | `false` stops the plugin's start hook from starting the board with a Claude session (for example when a LaunchAgent runs it). Default `true`. |
| `new_session` | `{"model": ..., "effort": ..., "permission_mode": ...}` for new sessions; empty means Claude Code's own settings. `permission_mode` is one of `permission_modes` (`claude --permission-mode`: manual, acceptEdits, plan, auto, dontAsk; bypassPermissions is left out on purpose: tasks carry text from mail and chats); a resumed session keeps its own. `models` and `efforts` are what the session properties offer (default: opus, sonnet, haiku, fable; low … max). A Tasks group may set its own `model` and `effort`. |
| `colors` | The session colors offered (default: red, blue, green, yellow, purple, orange, pink, cyan). `tab_color` (`false` to switch off) colors the iTerm2 tab like the session; `tab_colors` overrides their RGB, e.g. `{"red": [214, 69, 47]}`. |
| `handoff_model` | The model that writes the handoff when an issue of a session gets a session of its own (default `"haiku"`). |
| `handover_days` | A closed session this many days old, or whose context was half full, is marked "better handed over" in an object's sessions menu, and its ⇢ (a new session with a handover from it) is the button in front (default `7`). |
| `quiet_days` | A live session silent this many days no longer keeps its objects in its card: they come back to the stream, with the session offered and marked "quiet for N d" (default `3`, `0` = never). |
| `configure_model` | The model of a session that sets the board up ("✦ Set up with Claude", `/mycenter:configure`; default `"sonnet"`, `""` = your default model). It mostly calls a tool, so a cheaper model is enough. |
| `query_model` | The model that writes a list's queries from a sentence ("Claude writes the queries" in Settings → Lists; default `"sonnet"`). |
| `context_window` | Context size per model id prefix, for the context use shown on a card; the longest matching prefix wins (default: 1,000,000, and 200,000 for older models). |
| `auto_colors_exclude` | Colors never picked automatically for new sessions. Default: `["red"]`, because red reads as "waits for me". |
| `task_prompt` | Optional list of lines for the starter prompt of a session from an issue. By default the prompt is written in the interface language. Placeholders: `{key} {summary} {url} {type} {status} {components} {description} {notes}`, and the ready-made `{components_line} {description_block} {notes_block}`. |


**Credentials.** `user` and `password` take the value itself, `$NAME` (also `${NAME}`): the server's environment variable `NAME`, e.g. `"password": "$JIRA_TOKEN"`, or `keychain:NAME`: the password stored under the service name `NAME` in the OS keychain, e.g. `"password": "keychain:mycenter-jira"`. A leading `$$` is a literal `$`.

- **macOS:** `security add-generic-password -U -s mycenter-jira -a "$USER" -w` asks for the password and stores it in the login keychain. The board reads it with `security find-generic-password` and keeps it in memory for 5 minutes.
- **Linux:** `secret-tool store --label=mycenter-jira service mycenter-jira` (libsecret) asks for it; the board reads it with `secret-tool lookup`.
- Not on Windows yet: use `$NAME` there.

A password written as the value is kept in `config.json` as plain text, so the board writes that file readable by you only; a variable or the keychain keeps it out of the file. The older `user_env` / `pass_env` (bare variable names) still work, and the settings window saves them in the new form.

`MYCENTER_HOME` moves the data directory (default `~/.mycenter`). `MYCENTER_PORT` changes the port (default 7777).

## What it shows

- **Live sessions.** Read from `~/.claude/sessions/<pid>.json`, the Claude Code registry with name, status and cwd. Each card also shows:
  - the tail of the session transcript: Claude's last reply, its `away_summary` ("where we stopped"), PR links, branch, and the task keys it mentions;
  - a lane: **waits for me** (Claude asks a question or waits for a tool permission), **done**, or **working**.
- **Archive.** Every transcript in `~/.claude/projects`, indexed incrementally into `~/.mycenter/index.json`. Searchable by key, word or project.
- **Search.** The box at the top searches everywhere at once: live sessions (name, directory, keys, PRs, prompts and answers), the Jira tasks of the Tasks window (with go-to / create buttons; an exact key like `ABC-123` offers a new session), the inbox and the archive. `/` jumps to it, Esc clears it, Enter opens the first hit; `?q=...` in the URL opens the board with a search.

## Language and themes

**Language.** The interface language is chosen in ⚙ Settings → General: English, Russian, Indonesian or Greek. By default it follows the browser. Server messages and the prompts the board types into sessions follow the same language. Text written by Claude is shown as it is.

**Themes.** Themes are chosen in the same place, from small previews; a click shows the theme on the whole page, and Cancel brings the previous one back. Aurora is the default. The animated touches:
- aurora: drifting stars, falling stars and a satellite;
- arena: a radar sweep;
- cyber: a scan line.

None of them moves when the system asks for reduced motion.

## Layout

The page has two columns, so it rarely needs vertical scrolling:
- **Left: Claude sessions.** All live sessions in one grid of same-size cards; a 1920 px screen fits four in a row. Cards follow the order of the tabs in iTerm2; the others (Terminal, tmux, the Claude app) come after, in the order they started. A card does not move when its session's state changes: a session that waits for you is marked by a red frame and dot. The card of the active terminal tab has a frame and a terminal icon. A click on the header expands a card. The archive is below, collapsed.
- **The map (view 5).** One session (or task, or PR) in focus and its links, drawn as a flower: the focus in the middle, its tasks and PRs branching out to both sides, the other sessions that share them beyond. At the top the navigator: a tile for each live session in the cards' order; the focus is outlined, the sessions linked to it are lit, a waiting one pulses; a click on a tile puts that session in focus. Under it the trail of earlier focuses; a click on one goes back. The focus also follows the session of iTerm2's current tab by itself, even when iTerm2 is behind, so a map on a second screen follows your work; ◎ on a node or "focus" in its menu puts it in focus by hand. The legend in the corner names the two kinds of line (works on it: solid blue; mentions it: grey dots; that another session works on a mentioned task shows by that session's solid line to it); a click on one hides or shows those links. The pointer over a node or a line lights it and what it links. A click on a session node goes to the session; a task or PR has its usual menu. The map is as tall as the focus, the wheel scrolls the page; zoom with a pinch, Ctrl/⌘ and the wheel, + and − or the buttons in the corner, move by dragging the free space; "fit" shows the whole focus.
- **Right: Radar.** A narrow column. At the top is a strip in time of what needs you now, newest on top, like a feed:
  - meetings of today above the "now" line, a running one at it;
  - what a list finds urgent: a question in Jira, a GitHub issue, Slack or Linear that waits for me;
  - pull requests of people that wait for my review, and my PRs that wait for me;
  - mail to me.

  Each object is one line at the time of its last event, with a dot in its action's color (answer, review, my PR, message, meeting); the pointer on a line shows who and why and its buttons, a click opens it in place. A scale marks the last hour, today, yesterday and the days of the week; the strip goes back a week. What is done or marked seen stays in its place, faded, until it passes the strip's end; what still waits after a week goes to the "Waiting long" pill.

  Under the strip, folded tails of what left it: Waiting long (still waits, older than the strip), Not an action (the model check found nothing asked of you; correct it there with "Always wait for me"), Seen. Nothing else: what wants nothing from you is not on the Radar.

  **An object a live session works on** (a question, PR, mail or list item with its issue key) is shown inside that session's card, and stays on the Radar's strip with a mark in the session's color; its menu has the session's button. A session works on a task when it is named after it (its name, branch or first word), created or changed it in Jira (a create, edit, comment or transition the session made), or you linked them; "Make it this session's task" in a task's ⋯ menu links it by hand. Objects that are only information stay in the lists: "for information", notifications from robots and noise. A rule for all lists decides over both: "me" puts an object into the card or the strip, "fyi" and "hide" keep it out.

**The width of the columns** is yours to set: drag the handle between them (the Radar takes from 260 px to half the width), and double-click it for the default. The browser remembers it.

On a narrow screen the columns stack, with the Radar first.

## Cards

- **Folded and open.** Folded cards in a row are the same height. A card with less to say shows more of its last text, and links that do not fit go behind "N more". Click a card's header to open it; an open card stays open when its status changes. A working card shows a progress bar and a live timer.
- **Mentions removed by hand.** A key or PR that a session only mentioned in passing can be removed from its card with the ✕ on the link. "Hidden: N" brings the links back.
- **Links on a card:**
  - Jira/SD keys;
  - PRs, found by the session's branch (Bitbucket REST / `gh`) or mentioned by Claude;
  - the branch in Bitbucket/GitHub;
  - TeamCity build chains on the branch (via the `teamcity` CLI), drawn as a TeamCity-like graph with composite groups (Ungroup / Group).
- **Background tasks.** Background shells a session left running are listed on its card. Forgotten ones (older than 3 h) are highlighted.
- **Markdown.** Texts are rendered as markdown by a small DOM-only renderer that never uses innerHTML.

## Calendar

- **Day strip.** Under the header: the workday, today's meetings (past ones faded, the current one highlighted, tentative or unanswered ones hatched), the "now" line, and free windows of 30 minutes or more.
- **Next meeting.** Outlined on the strip; the free window before it shows the time left. To the right of the strip only when that says more: the meeting running now (when it ends, **Join**), one about to start (a countdown, **Join**), or tomorrow's first.
- **Radar.** `remind_minutes` before the start, the meeting gets a card in "Radar" with Join and Outlook, and it stays there until it ends. Invitations I have not answered get a card too.
- **Marking seen.** A line on the Radar's strip has ✕ Seen among its buttons, and a question, PR or mail inside a session card has ✕: the item stays faded until it changes (a new comment, a PR update), and **bring back** on it returns it at once. What was marked seen before the strip's start is under the "✕ removed" pill.
- **What is hidden.** Cancelled and declined meetings.

## Mail

The board is not a mail client: it reads unread mail and never changes it (no read marks, flags, moves or deletes).
- **To you.** A person wrote to you directly. The mail is a line on the Radar's strip; its menu opens it in your mail, starts a session for it or hands it to one. It leaves when you read it.
- **About work.** A mail that mentions an issue key is marked with the live session that works on that issue.
- **Notifications as triggers.** A new notification from Jira or Service Desk triggers an early poll of the lists (Jira news among them); one from Bitbucket or GitHub triggers an early poll of PRs.

## News from Jira

Jira news is the built-in **"Jira" list** (Settings → Lists): its pill, its rules and its lines on the strip work like those of any list.

The board shows two kinds: **questions** (the last comment asks you something, or the issue was just assigned to you) as cards under "waits for me", and **for information** (the last word is not yours but asks nothing) in the inbox list.

A question someone asked me in Jira is treated like a PR that waits for me:
- **Without a session,** it gets a card in "Radar" with the quote, who asked, how long ago and how many messages. Its buttons are **✦ Ask Claude** (the issue's session, or a new one, gets the question and is asked to propose an answer without posting anything), **Open in Jira** and the issue's session.
- **With a live session,** the question goes into that session's card, and the card rises to "Radar".
- **"Thanks / ok" replies** go to a collapsed "for information" group.
- **Answering in Jira** removes the question from the board.

## Pull requests

**My PRs** are grouped by what they need: waits for me, not ready for review, checks, in review, ready to merge. Each group has its own colored dot. **Reviews** are others' PRs: the ones waiting for my review, waiting for the author, approved by the team, from bots, and approved by me. My PRs that wait for me, and PRs of people that wait for my review, get a line on the Radar's strip; bots' PRs and those with enough approvals stay behind their pills.

- **Polling.** Every `interval` seconds the board makes one Bitbucket dashboard call per role plus build status per head commit, and one GitHub GraphQL search per role. Bitbucket threads are re-read only for PRs that changed. A new PR link in a live session triggers an early poll.
  GitHub is polled on its own, slower period (`github.interval`, at most one early poll a minute): GraphQL allows 5000 points an hour for everything the user runs with `gh`, and one search costs about 16. After a rate-limit error GitHub is not polled again until the limit resets.
- **Changes between polls** (new commits, CI result, approvals, changes requested, new comments, category) are marked "new" until the PR is opened.
- **Each PR is tied to its session.** A strong tie is one of: the session created or touched the PR (Claude's `pr-link`); the session is on the PR's branch in its repository; the session is linked to the PR's issue key. When there is no session, **＋ session** starts one in the local clone with a prompt built from the PR's reasons.

## Actions

| Action | How it works |
|---|---|
| Go to | Focuses the session's tab in iTerm2 or Terminal, matched by its tty (AppleScript), its tmux window and pane, or the session in the Claude app. |
| Properties (⋯) | Name, color, model and effort of a session, plus its directory, branch, context use and linked issues. The changes are typed into the session as `/rename`, `/color`, `/model`, `/effort` once it is idle. An iTerm2 tab takes the session's color. For archived sessions, the name is kept locally and used on resume. |
| Snooze | Takes a session that waits for you out of "Radar" until a time, or until Claude says something new. |
| Close… | Only for idle sessions. Saves an optional note, types `/exit` into the session and, unless you untick it, closes the tab. Background tasks of the session are stopped. |
| Resume / Fork | Opens a new terminal tab ("Open sessions in" in settings) with `claude --resume <id>` (`--fork-session` for a fork). |
| Switch off / on | The power button in the header closes every live session and its tab; busy ones close once Claude finishes. The board remembers them in tab order (`power_off` in `~/.mycenter/state.json`). **Switch on** opens them all again with `claude --resume`, in that order, with each session's name, model and effort. **Forget** drops the list. |
| ＋ session | Opens a new tab in a new place (a folder of its own under `workspace.worktree_root`, named after the date and the session) or in a folder of yours: `claude --session-id <uuid> -n <name> [--model …] [--effort …] [--permission-mode …] [prompt]`, with the model, effort and permissions of Settings → Sessions → New sessions (a Tasks group may set its own model and effort). |
| Tasks | A picker of your issues, grouped as `picker` in the config says. Each row offers to go to the issue's live session, resume its archived one, or create a new one: in the issue's own place (`<worktree_root>/<KEY>`, with a worktree of the repository its facts point to; every session of the issue works there) or in your project as it is (the board changes nothing in it, and warns when a live session already works there). A new session's prompt holds the ticket plus the notes and away-summaries of earlier sessions about it. You can also type any key and press Enter. |
| ✦ Ask Claude | On a PR, question, list item or mail: sends it to the session it belongs to, or starts one, with a prompt built from it (the PR's reasons, the question, the mail). |
| ▾ sessions | Next to ✦ on a PR, list item or mail: the sessions that work on it, best first (live, then the most recent). Each row goes to its session (→, or ↻ to resume a closed one) or sends it the task (✉); **＋ new session** starts another one. |

## Tools for the sessions

The plugin gives every Claude Code session four tools of the board (an MCP server, `mcp/board.py`), so the sessions
know about each other:

- **who_works_on**: Claude asks it once when you give it an issue to work on. If another live session already works on
  the key, Claude tells you, with that session's state, branch and pull requests, and offers to go there before it
  does any of the work. With none live, it names the last closed session that did.
- **go_to_session**: brings that session's tab (or its Claude app window) forward, when you agree.
- **what_waits_for_me**: when you ask a session what waits for you, it gets the sessions that wait for you and what
  what waits on the Radar's strip (meetings, PRs, mail, Jira questions, lists), without what you marked seen.
- **take_key**: the session tells the board it works on the key; its card shows the key as its own, and you unlink
  it on the card like any link by hand.

The plugin's own hook allows these tools, so they ask no permission. When the board is not running, they say so and the
session goes on.

## Security

- **Local only.** The server listens on `127.0.0.1` only and answers only requests whose `Host` is `127.0.0.1` or `localhost`. That rules out DNS-rebinding pages.
- **Token.** Every action needs a token, `~/.mycenter/token`, readable by you only, which the page gets with itself. Another site open in the browser cannot act on the board.
- **What it reads.** The board reads Claude Code's files. It writes to a session only what you ask for: a typed command or a prompt.
- **Mail and Jira.** It never marks mail read and never posts to Jira or PRs.
- **The sessions' tools.** They reach only the local board, with the same token; a session can link a key to itself and
  bring a tab forward, nothing more.
- **What goes to a model.** Two features ask a cheap Claude model (haiku by default), through your own Claude Code and
  account, in the background: the Radar's check reads the start of people's mail to you and of questions in issues,
  to drop what wants nothing from you; the sessions feed reads the end of a session's conversation (your prompts and
  Claude's texts, no tool output) to write its recap. Both are on by default and both go off in Settings → Radar
  (`radar.check`, `radar.recaps`). Nothing else leaves the computer, apart from the board's own calls to the sources
  you set up.
- **Passwords.** The configuration keeps references (`keychain:NAME` or `$VARIABLE`), not secrets, unless you type one
  in yourself.

## Files

- `~/.mycenter/config.json`: the configuration (see above), with the previous version in `config.json.bak`.
- `~/.mycenter/config-history/`: the latest 100 versions of the configuration, each with who changed it (the settings window, Claude, or "by hand" for an edit of the file itself) and why; readable by you only.
- `~/.mycenter/index.json`: the transcript index for the archive and search.
- `~/.mycenter/state.json`: notes per session, names, colors, snoozes, the issue → sessions link, removed items, hidden links, queued commands, the switched-off sessions and the remembered directories.
- `~/.mycenter/projects.json`: cached project keys of the Jira instances.
- `~/.mycenter/prs.json`, `lists.json`, `calendar.json`: what each feed found last, so a restart
  brings no false news and keeps the meetings when a calendar is briefly unreachable.
- `~/.mycenter/hook.json`: what the plugin's start hook did last, and in which kind of session.
- `~/.mycenter/server.log`: the server's output when the plugin or a LaunchAgent runs it.
- `~/.mycenter/prompts/`: starter prompts handed to new sessions.
- `~/.mycenter/token`: the token of the page's requests.

## Troubleshooting

- **The page does not open.** Check that `python3 server.py` is running and printed `MY CENTER: http://127.0.0.1:7777`. On the very first start it prints `indexing transcripts…` and serves the page when that is done.
- **"Go to" does nothing, new sessions do not open.** macOS has not allowed the server to control iTerm2 or Terminal. Allow it in System Settings → Privacy & Security → Automation.
- **A new tab opens but says `claude: command not found`.** `claude` is not on the `PATH` of the shell the terminal starts.
- **No PRs, questions or mail.** Open ⚙ Settings, press **Check** on the integration, and look at the error line under "Radar". With a LaunchAgent, check `PATH` and the credential variables, and look in `~/.mycenter/server.log`.

## Tests

Before a change is merged, five checks run:

```
python3 -m unittest discover -s tests       # the server in an empty home, sessions, sources, hooks, the config gateway, rules
node tests/check_page.js                    # the page's scripts parse; every language has every text; every Settings field is in the reference
node tests/browser_smoke.mjs                # the page in headless Chrome: views, Settings tabs, themes, no script errors
ruff check .                                # bugs only: syntax, undefined names, unused imports
mypy                                        # calls with arguments a function does not take, missing attributes (mypy.ini)
```

The unit tests are one file per package (`tests/test_<package>.py`); each passes when run alone.

GitHub Actions runs them on Linux and Windows with Python 3.9 and the latest, and on macOS after a merge to main.

## License

Apache License 2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). The bundled fonts (Bangers, Balsamiq Sans, Oswald)
are under the SIL Open Font License 1.1; their license texts are in `static/fonts`.
