# Architecture

One process, `server.py`, serves one page, `static/` (`index.html` with its styles and scripts), on `127.0.0.1`. Background threads poll the sources. The page polls the server and draws the board.

Nothing leaves the machine except the board's own calls to the user's sources: Jira, Bitbucket, GitHub through `gh`, Exchange, Gmail, iCal, Slack, Linear, Teams, TeamCity (through its CLI), GitLab, Gitea and Jenkins. The board's model calls go through the user's own agent (Claude, or Codex for Codex's sessions): recaps and the Radar's check by themselves (both can be turned off), a close note, a handoff and a list's queries on the user's click.

```
 Claude Code files            sources (Jira, Bitbucket, GitHub, Exchange, Gmail, iCal, Slack, Linear, TeamCity, GitLab, Gitea, Jenkins)
 ~/.claude/sessions, transcripts          │ polled by threads (feed.py)
        │ read                            ▼
   core.py (index) ──┐   prs  lists (Jira, GitHub, Mail, own)  mail  meetings  slack  linear   (each: poll → snapshot)
                     ▼     │        │                            │      │        │      │
                 server.py ◄┴───────┴────────────────────────────┴──────┴────────┴──────┘
       /api/state, /api/prs, /api/feed/<name>, ...  │  actions.py, terminals.py → terminal tabs, the Claude app
                     ▼                       │
           static/index.html (the board) ────┘ POST /api/... (with the page's token)
```

## The server (`server.py`)

`server.py` holds only HTTP: it reads a request, calls the board (`mycenter/board/`) and the modules, and sends the answer. What the board does (the views, starting and resuming sessions, clones, the settings' checks, the power switch) is in the board's modules, which know nothing of HTTP.

- **HTTP.** A `ThreadingHTTPServer` on `127.0.0.1:$MYCENTER_PORT` (7777 by default). The port doubles as the single-instance lock.
- **Reads (GET):**
  - the page itself (with its token) and the fonts;
  - `/api/state`, the live sessions, polled every few seconds;
  - per-source snapshots: `/api/prs`, `/api/mail`, `/api/calendar`, and `/api/feed/<name>` for the feeds in the common format (lists, Slack, Linear);
  - `/api/archive` (search), `/api/settings`, `/api/config` (what the page needs to build links).
- **Actions (POST)** need the `X-Token` from `<data>/token`, which the page gets embedded:
  - focus a session or type into it;
  - start, resume or close a session;
  - notes and snoozes;
  - "ask Claude" about a PR, a question or a mail;
  - save settings;
  - `/api/refresh`, every feed polls now (the ↻ of "Radar");
  - Claude's config tools under `/api/cc/...`.
- **Threads:**
  - the transcript indexer;
  - the command applier, which types queued text into idle sessions;
  - the front-tab watcher;
  - one poller per source.

## Modules (`mycenter/`)

The modules sit in six packages, by what they are for, and the `board` package above them. The rules that keep them so are ARCH-1..ARCH-8 in `docs/rules.md`, "Architecture", each with the test that guards it; `CLAUDE.md` says how to work by them.

- `settings/`: the config, the one way Claude changes it (`confgate.py`), the server's texts (`i18n.py`), the rules of where a source's text goes and the Claude account they are checked against (`textrules.py`, SRC-12, TEAMS-7).
- `services/`: one connection per service kind (`kinds/<kind>.py`, behind `kinds/base.py`'s contract), their registry (`connections.py`); the only code that calls a service.
- `sources/`: what comes in (issues, PRs, mail, the calendar, Slack, Linear, lists, the task picker), each a feed.
- `rules/`: decisions made once for every source: whose turn it is (`turn.py`), where attention goes, patterns.
- `sessions/`: Claude Code sessions: the transcript index, terminals, launching and acting, worktrees, handoffs.
- `agents/`: the agents the board works with (AG-1..AG-4): a registry and one provider per agent (`claude.py` over `sessions/`; `codex.py` over Codex's app-server, `services.connections.codex`, and its rollouts, `sessions/codexlog.py`: CX-1..CX-7), each with the same operations and its capabilities per host. The board reaches sessions only through it; the helper model is `services.connections.helper`, apart from the agents.

The packages are layers: `settings` at the bottom; `services`, `rules` and `sessions` above it; `sources` and `agents` above those; the `board` package on top, and only `server.py` imports it. A module imports from its own package and the layers below; `tests/test_layers.py` fails on any other import. A part of the config that another module owns (the attention rules, the task picker's groups, the mail section and its old rules, the old lists' forms) registers its check (`@confgate.check`) or conversion (`@confgate.conversion`) with `settings/confgate.py`, the way feeds register with `feed.register`, so the config gate knows none of them.

| Module | Job |
|---|---|
| `board/` | What the page shows and does, without HTTP, one module per part: `base` (the sessions' index `INDEX`, a live session, colors, notes), `views` (state, PRs, mail, lists, tasks, archive, calendar), `asks` (Ask Claude into the session picked, new sessions for issues, PRs and tasks), `sessionops` (resume, close, props, handoff, snooze, links, hiding), `repos` (clones, worktrees, directories), `power` (the power switch), `watch` (the background threads), `configure` (the settings page, its checks, Claude's config tools, the first setup), `radar` (what the Radar's strip holds, once for the page and the sessions' tool, and its journal), `mcptools` (the sessions' tools). `server.py` turns requests into these calls. |
| `settings/config.py` | The config (`<data>/config.json`, re-read when the file changes), `DEFAULTS`, the sources (`sources(kind)`), credentials (`secret()`: `$VAR`, `keychain:NAME`). |
| `services/connections.py` | The services' registry: one `Connection` of each kind (`connections.github`, `KINDS`, `get`) and the helper models. |
| `services/kinds/` | One module per service kind (configs, the settings' check, the calls), behind `base.py`'s `Connection`; with the registry, the only code that calls a service. |
| `services/issuekeys.py` | Issue keys and their Jira: the project keys each Jira lists (asked once a day), the keys to look for in text (`key_re`), the instance and the link of a key (`jira_for`, `issue_url`), the page's key routes. |
| `sources/objects.py` | Issues of Jira, GitHub and Linear in one form (`id`, key, title, status, category, assignee, last word...), for the task picker, the lists and the choices (rules.md SRC-2); and the open pull requests as Bitbucket's and GitHub's searches give them, for `prs.py`. |
| `rules/turn.py` | Whose turn it is, for every source, from the facts the sources gather (rules.md SRC-5): `waits` for any conversation (CONV-1..CONV-8: acks, asks, bots, mentions), `my_pr` and `review` for pull requests (PR-1..PR-7). |
| `settings/confgate.py` | Claude's way to the config:<br>• the config with secrets hidden<br>• merge patches that keep them<br>• checks (`validate`)<br>• a history with undo<br>• version conflicts<br>• scrubbing secrets from replies<br><br>The settings window writes through it too. |
| `sessions/core.py` | Claude Code sessions: the live registry, and an incremental index of the transcripts (titles, last words, issue keys, PRs, search text). |
| `sessions/actions.py`, `sessions/terminals.py` | Side effects: drivers for iTerm2, macOS Terminal and tmux (go to a tab, type, close), the Claude app (`claude://` links), launching `claude`, the state file (notes, snoozes, links). |
| `sessions/activity.py` | `board/watch.sync_activity` drains timestamped link changes from board state, then scans enabled transcripts every minute. Activity and dialogue search share `history.LogStore` checkpoints in separate SQLite files. `Store.events` and `Store.intervals` take optional `start`, `end` (epoch seconds), `sid` and `task`. Only complete `work` intervals contribute agent time. |
| `rules/summary.py`, `board/summary.py`, `static/js/summary.js` | The Summary (SUM-1..SUM-5): `rules/summary` turns the Activity Log's intervals and my prompts into a day's numbers and per-task rows; `board/summary` adds names, task keys (as the page's sesKey) and recaps for `GET /api/summary?b=<local midnights>`; the page draws it over the board. |
| `sessions/assignments.py` | A task handed to a session (ASG-1..ASG-24): its state moves only by one table of moves (`MOVES`, `step`), the queue, the typing, the card of tasks aside and the leases of tasks in flight. |
| `sessions/workspace.py` | Where a session for an issue runs: finds the repository and a worktree; makes a removed worktree again when its session is reopened. |
| `sources/prs.py` | Bitbucket and GitHub PRs: mine and my review requests. What blocks the merge comes from the platform: Bitbucket merge vetoes; GitHub review decision, required checks, merge state. it gathers the facts, `turn.my_pr` and `turn.review` pick the column; `explain` says why. |
| `sources/questions.py` | The rule for Jira comments (`_evaluate`): whether the last comment asks me something. The "Jira" list (`lists.jira_preset`) uses it for its verdict. `ask_patterns()` is what counts as a question here and in Slack, Linear and the GitHub list (from the Jira list's `jira_rules`). |
| `sources/lists.py` | Every list: the built-in Jira and GitHub lists (`converted` reads the old `questions` and `issues` as them) and the user's own. A query per source (Jira JQL, a GitHub search, Slack, Linear text, a view or a filter), news about what they find, and where each item goes (`rules`, `placement`). |
| `sources/choices.py` | What the user already prepared in each source, offered as a list's `match` or a Tasks group: Jira filters and boards, GitHub repositories, projects and their views, Slack channels, Linear views, projects and teams. |
| `sources/ghprojects.py` | GitHub Projects through `gh`: a project's items as a view's filter and a query show them (GitHub filters them), with Status and Iteration; the user's projects and their views. |
| `rules/attention.py` | The rules for all lists: where an item of any feed goes in "Radar" (`me`, `fyi`, `hide`). |
| `sources/issues.py` | GitHub issues's rule (`classify`) and the `gh` helpers; the "GitHub" list uses it. |
| `sources/slack.py`, `sources/linear.py` | Slack (DMs, mentions, answered threads) and Linear (its inbox, my issues): feeds in the common format. |
| `sources/querywriter.py` | "Claude writes the queries": a `claude -p` call that writes a list's queries from a sentence and checks what they find. |
| `sessions/handoff.py` | The note Claude writes when an issue of a session gets a session of its own. |
| `sessions/ops.py` | Progress steps of slow actions (reading the issue, fetching, making the worktree, opening the terminal) for the page. |
| `sources/mail.py`, `sources/mailboxes.py`, `services/exchange.py` | Mail as events for the Radar (MAIL-1..MAIL-6): the unread inbox of Exchange (EWS) and Gmail (IMAP), read only; a person's mail to me is a candidate, a robot's makes PRs and issues be read sooner. The poll records why each mail is a candidate or not (`explain`); `converted` reads old mail rules once. |
| `sources/meetings.py`, `services/ical.py` | The calendar from Exchange and iCal addresses, with RRULE expansion. |
| `sources/tasks.py` | The task picker: groups of issues from Jira (mine, a sprint, a filter or JQL), GitHub (a search, a project's current iteration or view) and Linear (a team's cycle). |
| `sessions/links.py` | Links of a branch: PRs and TeamCity builds. |
| `sources/ci/`, `sources/ci/teamcity.py`, `sources/ci/github.py`, `sources/ci/gitlab.py`, `sources/ci/jenkins.py` | The CI layer: a build in one form, an adapter per CI that maps its answers onto it and declares what it can (rules.md CI-1..CI-3): TeamCity, GitHub Actions in the repositories of my sessions (through `gh`), GitLab CI in their GitLab projects (REST with a token), and Jenkins in the jobs a connection names (REST with an API token); read-only and bounded, approving only on the user's confirmed click; what failed in a build (`details`, for Fix it) is read only on its click. |
| `rules/builds.py` | Whose build it is and whether it waits for me (CI-4, CI-5, CI-6, CI-8), the same for every CI. |
| `sources/builds.py` | The feed `builds` in the common format: one row per configuration and branch, on the Radar as the action Builds. |
| `settings/i18n.py` | Server messages in the page's language. |

## The page (`static/`)

`index.html` holds the markup, the theme set before the first paint and the token. `css/board.css` holds the styles, themes included. The page is native ES modules with no build step (ARCH-9..ARCH-15, G58): `index.html` loads the entry `main.js`, and each script imports from the others exactly the names it uses and exports what they import; nothing of the page's is global. A subject's state goes into a module under `js/state/` (so far `assignments.js`, ASG-21, `notifications.js`, #736, `radar.js`: the Radar's sources and what is seen, #737, `session.js` and `objects.js`: a session and an object as every view sees them, ARCH-20), which the scripts import by its name; the session's and the object's presentation models are to follow (G61). The scripts in `js/`, in the order `main.js` starts them (ARCH-14):

| Script | What it holds |
|---|---|
| `cfg.js` | the board's config as the page has it (`CFG`) and what the state says of its file (a change, its mark, its problems) |
| `page.js` | the board as the page has it: the last state (`LAST`), the terminal in front, the view, the live sessions' ids, the open build chains |
| `query.js` | what the search box asks and what matches it, for every panel (`qHit`, `MATCH`, `SEARCH`) |
| `commands.js` | what a view asks of a view above it (`UP.refresh()`, `UP.openCreate()`), wired by `main.js` (ARCH-19) |
| `i18n.js` | the texts (`I18N`, `t()`) |
| `util.js` | the base: icons, menus, names, safe markdown, `api()`, small helpers; it imports no view (ARCH-19) |
| `chips.js` | a card's objects as the views draw them: chips, the summary line, the tree, a build chain's pipeline |
| `sessions.js` | session cards and properties, the one session menu |
| `map.js` | the map: the sessions as a tree, the focus and its groups |
| `inbox.js` | PRs, Jira comments, the calendar, mail, the "Radar" column |
| `board.js` | rendering, `refresh()`, the aurora sky, search, sections |
| `settings.js` | the Settings window (`SCHEMA`, `fieldEl`) |
| `dialogs.js` | dialogs, the task picker, full screen, power, themes, the first loads and polling |
| `search.js` | the search window over live and archived sessions |
| `summary.js` | the Summary page (Day and Week) |
| `main.js` | the start: each script's `start<Name>()`, in this order (ARCH-17) |

A script's top level only declares and sets up its own data, and touches neither the page nor timers (#756); its start-up work is its `start<Name>()`, called by `main.js` once every module has run, and another script's variable changes only through its owner's setter (ARCH-17). check_page reads the scripts' scopes with `tests/jstok.js` and checks the imports, the exports and the start, and the layers: the base imports no view, the views stand in an order (chips, sessions, inbox, board, dialogs, map, search, settings, summary), import only from those below and ask the ones above through `commands.js`, so no script imports in a cycle (ARCH-19); the browser tests reach the page's names through `tests/page_seam.mjs`.
- **Data:** state comes from polling `/api/state` and the per-source snapshots; local re-renders use `refresh.local`.
- **`SCHEMA`** (in `settings.js`) declares the Settings tabs and their fields; `fieldEl` draws them by type.
- **`I18N`** holds the texts of the four languages.
- **Themes** are CSS custom properties under `:root[data-theme=...]`.
- **The page applies config changes from outside** (Claude, the file) when `/api/state`'s `cfg_version` changes.

## The plugin

| Part | What it does |
|---|---|
| `.claude-plugin/plugin.json` | The name and version; every change bumps it, and a newer plugin replaces an older running server. |
| `.codex-plugin/plugin.json`, `.codex-plugin/mcp.json` | The same plugin for Codex (CX-11): one version; the tool server by a path from the plugin's folder, since Codex does not fill `${CLAUDE_PLUGIN_ROOT}` into its arguments. Skills and `hooks/hooks.json` are shared. |
| `hooks/start.py` (SessionStart) | Starts the board if it is not running; replaces one from an older plugin version, with the same data directory. |
| `hooks/marks.py` (SessionStart) | Gives the session the marks instruction with its version (TURN-12), as the running board has it (TURN-12b). |
| `hooks/prompt.py` (UserPromptSubmit) | A session told an older marks instruction than the board's gets the current one with its next prompt (TURN-12a). |
| `hooks/stop.py` (Stop) | Hands text queued for a Claude app session to it; asks once for a missing mark (TURN-15), the mark read by the board (TURN-12b). |
| `hooks/guard.py` (PreToolUse) | Keeps every tool off `config.json`, its `.bak` and its history. |
| `hooks/allow.py` (PreToolUse) | Lets the board's own reading tools run without a permission prompt; writes and Teams sends still ask (MCP-1). |
| `commands/open.md` | `/mycenter:open`, the board's address. |
| `skills/configure`, `skills/onboard` | `/mycenter:configure` and `/mycenter:onboard`: Claude sets the board up through `bin/mcconfig.py`. |
| `bin/record.py` | Records real answers of a system run in containers (TeamCity for now) into `tests/recorded/<system>/`; `github` records GitHub Actions in the sandbox repository, by hand; `gitea` runs Gitea with an act_runner and records its pull requests, reviews, comments on lines, commit statuses and Actions runs (#223); `github-objects` records the board's own gh calls for pull requests, issues and projects there (#188); `bitbucket` runs Bitbucket Data Center 8.19 with Atlassian's published 3-hour license and records the board's own requests; `jira` runs Jira Software Data Center 9.12 the same way, its setup wizard passed by the script; `jira-cloud` records the board's Cloud path on the user's own free Jira Cloud site (its address, mail and token as a reference in the environment), the site and its person made up; `linear-schema` cuts Linear's published GraphQL schema to the types the board's queries reach; Slack's answers and EWS's structure come from their reference pages (`tests/recorded/slack`, `tests/recorded/exchange`), and the demo's calendar is checked against RFC 5545; `gitlab` runs GitLab CE and a runner in containers; `jenkins` builds and runs Jenkins LTS with the Pipeline plugins; `--only approve` records just the builds that wait for approval (no agents); `--check` compares their shape with the recordings, weekly in the workflow *Recorded answers* (DEMO-12). `tests/test_recorded.py` runs the parsers and the demo's stand-ins against them. |
| `bin/tour.mjs` | Records the README's GIF (`docs/images/tour.gif`) on the demo board: headless Chrome through one story, a drawn cursor and captions, ffmpeg (DEMO-14). |
| `bin/record_codex.py` | Records the shape of Codex's own session records (every kind, its keys and types; no text) from the user's Codex files, read only, into `tests/recorded/codex/`; run after a Codex update, `--check` only compares (CX-22). `tests/test_codex_recorded.py` runs the reader against them; `tests/test_codex_contract.py` runs the board against a real `codex` on a throwaway Codex home, where one is installed. |
| `bin/mcconfig.py` | The CLI over `/api/cc/*`: `overview`, `config`, `patch` (with `--test`), `validate`, `preview-attention`, `preview-list`, `discover`, `choices`, `test`, `explain-mail`, `-pr`, `-jira`, `-issue`, `-slack`, `-linear`, `-list`, `status`, `history`, `undo`. A patch is stored as the board reads it (`lists.converted`). |

## Security model

The promises are the SEC-* rules in [rules.md](rules.md#security-and-privacy); this is how the code keeps them.

- **The server listens on `127.0.0.1` only.**
  - Every action needs the page's token, so another site in the browser cannot act.
  - Host headers are checked.
- **Credentials are references** to the OS keychain or the server's environment.
  - A literal password in the config is allowed for the user, but never shown to Claude and never accepted from Claude.
  - The data directory and every file in it are readable by the user only (0700/0600, SEC-7): the board writes its
    files through `config.private_open`, and the server narrows what an older version left wider when it starts.
- **The board's own model calls** (`kinds/claude.py` `ClaudeCLI`, SEC-2, SEC-5): `claude -p` with no built-in tools
  (`--tools ""`), none of the user's MCP servers (`--strict-mcp-config`), nothing kept; the prompt goes on stdin, so it
  is not in the process list nor in an error that names the command.
- **Claude never sees the raw config, and neither does the page.** `GET /api/settings` (no token) returns
  `confgate.redact`'s view; Save, a source's Check and the preview take `***` back from the saved config
  (`confgate.restore`, `unmask_item`).
  - `/api/cc/*` replies are scrubbed of every literal secret.
  - The guard hook blocks direct reads.

## Feeds and connections

Two layers, kept apart (`docs/rules.md`, Sources):
- **Connections** are the way to one account of one service: Jira (Cloud or Server/Data Center), Bitbucket, GitHub,
  TeamCity, GitLab, Gitea, Jenkins, Exchange, Gmail, iCal, Slack, Linear. They are the "Sources" in Settings (`config.SOURCE_KINDS`).
  Each kind is a module of `mycenter/services/kinds/`, and `mycenter/services/connections.py` is their registry: a `Connection` per kind with `configs()` (the switched-on accounts),
  `test()` (the settings' check; a failure is an answer, never an exception) and the calls of that service
  (`github.graphql`, `jira.search`, `bitbucket.paged`, `teamcity.api`, `exchange.call`...). The differences between
  variants of a service stay inside its connection (Jira Cloud and Server: the API, a person's id, a mention).
- **Feeds** turn one or more connections into what the board shows: `prs`, `mail`, `calendar`, `lists`, `slack`,
  `linear`. Jira comments and GitHub issues come through lists. One feed can read several connections (PRs: Bitbucket
  and GitHub), and one connection can feed several feeds (Exchange: mail and the calendar).

Only the connections (`services/kinds/`, and the registry) call a service (HTTP, the `gh` and `teamcity` CLIs, IMAP, curl for EWS); `tests/test_sources.py`
fails when another module does. The others call `connections.<kind>.<call>` themselves, with no helper of their own
that only passes the call on; the same test fails on such a helper.

`mycenter/sources/feed.py` holds what every feed does alike:
- the poll thread;
- the interval from the feed's config section, with a floor;
- "poll now" (`refresh_soon`);
- the registry the server starts (`feed.start_all`), refreshes after a config change (`feed.refresh_all`) and reports on (`feed.status`, which `mcconfig.py status` shows).

A feed module keeps its own `poll()`, state and `snapshot()`, and registers itself:

```python
FEED = feed.register(feed.Feed("calendar", poll=lambda: poll(), enabled=lambda: enabled(), snapshot=lambda: snapshot(),
                               rules=lambda: rules(), interval=300, minimum=60))
```

## Adding a connection

1. A module `services/kinds/<kind>.py` with a `Connection` subclass (from `kinds/base.py`): its `kind`, `check(conf)` and
   the calls the feeds need; make one in `connections.py` and add it to `KINDS`.
2. The kind in `config.SOURCE_KINDS`, and a catalog entry and fields in `SCHEMA` (`settings.js`) for the settings.
3. `tests/test_sources.py` checks that it is registered and that the settings' check goes through it.

## Adding a feed

1. A module with `rules()`, `enabled()`, `poll()` and `snapshot()`, optionally `explain(query)`, and its `FEED`
   registration. It calls services only through a connection.
2. If it has conversations: it gathers their facts and asks `turn.waits`, and gets an adapter in
   `tests/test_conformance.py`, which runs the same scenarios (rules.md CONV-1..CONV-8) on every such source.
3. A GET endpoint for its snapshot in `server.py`.
4. Its rendering on the page.

**The common item format.** A feed registered with `generic=True` returns `{items, groups, ts, errors, enabled}`. Each item is:

```
{id, kind, key, title, url, who, when, group, urgent, sub, sig, why}
```

- `GET /api/feed/<name>` serves it.
- `/api/config` lists such feeds in `feeds`.
- The page draws them with no code of its own (`loadFeeds`, `ibFeed`):
  - urgent items become lines on the Radar's strip (the server decides which: `board/radar.py`);
  - every other group is for information and stays off the Radar.
- A new feed brings only its texts: `feed_<name>`, `fg_<name>_<group>`.
- "Ask Claude" on an item (`POST /api/feed/ask`) opens a session in a local clone when the item names a `repo` (`owner/repo` on GitHub); otherwise the user picks the folder.
- `sig` changes when the item has news, which brings a dismissed item back.

`lists`, `slack` and `linear` are such feeds.

### Registering a panel

Elements with `data-panel` under `main` in `static/index.html` form the registry.
The toolbar follows the initial left, center and right columns, then document order within each column.
Give a section class `pane`, a stable unique `data-panel` slug, a `data-icon` from ICONS and
a localized `data-label` key. Include an `.ibhead` with an h2 and an `.ibscroll` content area.
The default is hidden in the right column. Use `data-home="left"` or `data-visible` for other defaults.
Add `data-fill` for a scrollable panel that should occupy the available column height.
Reserve `data-home="center"` for Sessions because its views scroll with the page. A panel must keep the same DOM node when moving.

For example, a future time tracker could use `data-panel="time"` and supply its own content and data.
The shared toolbar handles visibility. Layout, resizing and persistence are shared.
Read `node.hidden` at startup and listen for `panelchange` on the node.
Limit display-only work to visible panels. Keep background work such as recording elapsed time
independent of panel visibility. Call `setPanelCount(id, count)` only for actionable counts.
The shell stores panel IDs and layout preferences locally. Each feature owns its data and lifecycle.

## What the Claude app allows (checked 2026-11-20, Claude Code 2.1.329, Claude desktop 5.11492.5, macOS)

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
