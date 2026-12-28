---
name: configure
description: Set up or change the MY CENTER board (sources such as Jira, Bitbucket, GitHub, Gmail, Exchange, calendars; mail; PRs; lists, Jira news among them; sessions; workspace), explain why the board shows something where it does, and fix source errors. Use when the user asks to configure, connect, filter, hide, show, tune or troubleshoot the board, or asks why a mail, PR or question is in some group.
argument-hint: "[what to set up or change]"
allowed-tools: Bash(python3 ${CLAUDE_PLUGIN_ROOT}/bin/mcconfig.py *), Read(/${CLAUDE_PLUGIN_ROOT}/**), mcp__plugin_mycenter_board__what_waits_for_me, mcp__plugin_mycenter_board__github_prs_read, mcp__plugin_mycenter_board__github_prs_preview, mcp__plugin_mycenter_board__github_prs_apply, mcp__plugin_mycenter_board__github_prs_test, mcp__plugin_mycenter_board__bitbucket_prs_read, mcp__plugin_mycenter_board__bitbucket_prs_preview, mcp__plugin_mycenter_board__bitbucket_prs_apply, mcp__plugin_mycenter_board__bitbucket_prs_test, mcp__plugin_mycenter_board__lists_read, mcp__plugin_mycenter_board__list_choices, mcp__plugin_mycenter_board__list_preview, mcp__plugin_mycenter_board__list_apply, mcp__plugin_mycenter_board__tasks_read, mcp__plugin_mycenter_board__task_group_preview, mcp__plugin_mycenter_board__task_group_apply, mcp__plugin_mycenter_board__mail_read, mcp__plugin_mycenter_board__mail_preview, mcp__plugin_mycenter_board__mail_apply, mcp__plugin_mycenter_board__calendar_read, mcp__plugin_mycenter_board__calendar_preview, mcp__plugin_mycenter_board__calendar_apply, mcp__plugin_mycenter_board__radar_read, mcp__plugin_mycenter_board__radar_preview, mcp__plugin_mycenter_board__radar_apply, mcp__plugin_mycenter_board__sessions_read, mcp__plugin_mycenter_board__sessions_preview, mcp__plugin_mycenter_board__sessions_apply, mcp__plugin_mycenter_board__workspace_read, mcp__plugin_mycenter_board__workspace_preview, mcp__plugin_mycenter_board__workspace_apply, mcp__plugin_mycenter_board__source_test, mcp__plugin_mycenter_board__board_explain, mcp__plugin_mycenter_board__config_undo
---

# Configure the MY CENTER board

The user's request: $ARGUMENTS

Answer in the language of the user's request (the context the board adds is in English; the user's words are not).

The board's page has five panes the user can move: **Your turn** (the sessions that wait for the user), the **Radar** (a strip in time of what else waits for the user: PRs, questions, mail, meetings), **Sessions** (Claude's and Codex's, as the Board or the map), **Recaps** and **Archive**, and the **Summary** page (the chart button); call them so when you speak to the user. What is only for information is not on the Radar.

## The tool

You change the board's config, `config.json` in the board's data directory, through one tool:

```
python3 ${CLAUDE_PLUGIN_ROOT}/bin/mcconfig.py <command>     (--help lists them)
```

- `overview` — `status`, `config` and `discover` in one call: the first look.
- `config` — the config with secrets shown as `***`, its `version`, and its `problems`.
- `schema [SECTION]` — what the board knows about its settings: the sections, one line each; with a section, its keys with what they do, their Settings tab and default. This is your knowledge of the keys.
- `patch --why "<reason>" --base <version> '<JSON merge patch>'`. Pass the patch as the last argument, not through `echo` or a pipe, so the call matches the allowed command. Objects merge, `null` removes a key, and any other value replaces it, including a whole list. Leave `***` values as they are: they keep the old secret. For example:

  ```
  python3 ${CLAUDE_PLUGIN_ROOT}/bin/mcconfig.py patch --why "look at more unread mail" --base 3f2a9c1d0b4e '{"mail": {"unread_limit": 150}}'
  ```
  Add `--test <kind>` (and `--instance <id>`) to check that source's connections in the same call.
- `discover` — what this computer and past sessions show: repositories, issue prefixes, the hosts of Jira, Bitbucket, TeamCity, GitLab and Jenkins, GitHub organizations, the git emails of the repositories, tools.
- `choices [SOURCE]` — what the user already made in the sources: Jira favourite filters and boards, GitHub repositories, projects and views, Slack channels, Linear views, projects and teams, GitLab projects and groups (each as a list of its open issues and one of its open merge requests). Each item carries the list `match` it gives (and, where it can be one, a Tasks `group`); `errors` name sources that had nothing to offer.
- `preview-attention '<rules JSON>'` — what a list of attention rules would move (per source: key, from → to), before it is written.
- `preview '<patch JSON>'` — what the patch would do on the board, nothing saved: the Radar's rows that leave and come (with counts), Tasks groups as they would show, `needs_read` (parts whose result shows in full only after a read of the sources), the draft's `problems`.
- `preview-group '<group JSON>'` — what a Tasks group, not saved yet, would show now: its count, first tasks and link, or the error.
- `preview-query '<list JSON>'` — what a list's queries, not saved yet, find now: per source the count and first titles, or the error. (`preview-list` is another thing: where a saved list's items go under new rules.)
- `preview-list TITLE '<rules JSON>'` — where the items of a list's last poll would go under new `rules` (only those that move: key, from → to; `"waits"` = the Radar, `""` = for information, off the Radar, `null` = hidden). `state: "unsaved"` means the list or its queries are not saved yet.
- `explain-mail <text>`, `explain-pr <text>`, `explain-jira <text>`, `explain-issue <text>`, `explain-slack <text>`, `explain-linear <text>`, `explain-list <text>` — why an item is where it is: its inputs, the rule or check that decided, and how it looks to the rules.
- `test <kind> [--instance ID]` — checks a source's connections: all of the kind, each named, or the one whose id `status` lists under `instances` (a Gmail's address, a calendar's name, else the host).
- `validate`.
- `status` — errors and the last poll of each part.
- `history`.
- `undo [id]` — takes back that change only; later changes stay. Refused when a later change touched the same setting: then undo that one first.
- `rollback <id>` — the whole config as it was before that change, later changes too. Only when the user asks for it.
- `tool <name> [args]` — one of the board's tools (`github_prs_read` and the others below) from the command line, when this session has not loaded them: the same functions.

If the request says the board is not the default one, put the `--port` and `--home` it gives before the command in every call.

`mcconfig.py` talks to the board at 127.0.0.1, and a sandboxed shell blocks local connections: run it outside the sandbox from the first call (in Claude Code: `dangerouslyDisableSandbox`; in Codex: ask to run it outside the sandbox) instead of letting it fail and retrying, and say so once in one short line. If the board is not running at all, the user starts it with `/mycenter:open`.

The board applies a change at once. Every change goes into the history with your reason and can be undone. The settings window shows the same config.

## Rules

- **Never read or edit the config file itself**, nor `config.json.bak` or `config-history/`. They may hold passwords. A hook blocks it, so use the tool.
- **Never put a password or token in the config as a value.** Write a reference instead: `keychain:NAME` (the OS keychain; on macOS, service NAME) or `$NAME` (an environment variable of the board's server). The user stores the secret with one command (see "Connecting a source"). Never ask the user to paste a password into the chat, and never read the keychain.
- **Do not edit the board's code.** `${CLAUDE_PLUGIN_ROOT}` is the installed plugin. If a wish needs a code change, say so.
- **Autonomy:**
  - Rules, filters, intervals and looks: apply the change, then show what changed and how to undo it.
  - Adding or removing a source, credentials, and anything the user did not clearly ask for: say what you will do and ask first.
- **Always write a short `--why`** in the user's words, e.g. "Gmail: only GitHub mail". It is what the history and the board show later. Rules and sources may carry a `"note"` with the same reason.

## How to talk

The user wants the board to work, not to learn its config.

- **Plain words, never JSON.** Say what a choice does on the board, with the value in bold: "New sessions open in **iTerm**", not `"open_in": "iterm"`. Keys, patches and command output are for the tool; show a key only when the user asks how something is set.
- **Find, propose, then ask.** Before any question, look at what is known: `overview` (the config, what this computer and past sessions show), `choices` (what the user already made in the sources), `explain-*` (how the board sees an item). Propose from it. Ask only what cannot be found: a login, an address, which of the found hosts are the user's, whether they want a part at all.
- **Choices, not typing.** When the answer is one of a few, let the user pick. In Claude Code, use the AskUserQuestion tool: up to four questions in one dialog, two to four options each, the proposal first with "(Recommended)", each option's description saying what it does on the board. Each question must stand on its own, since the message above it may be hidden while the dialog is open. The user can always type their own answer, so never add an option that only points at typing; in a `multiSelect` question ticking nothing is the way to skip, so add no "none" option there. For something to be typed (a login, an address), offer the candidates you found plus "Later". Without such a tool (Codex), a numbered list with the proposal in bold.
- **One question at a time.** One short message and at most one dialog per step.
- **Before and after.** Before a change that moves items, say what will move: `preview` for any change (the Radar's rows that leave and come, a few by name), the `preview-*` commands for one list, group or set of rules; where `needs_read` names a part, say its full effect shows after the next read. After a change, show the result in the board's terms ("2 reviews leave the Radar", "Jira is connected: 34 issues in Tasks") and how to undo it.
- **A clean run.** Few calls, none that fail; no "Let me…" lines before calls, no narration of commands or retries.

## The usual way

1. **Look:** `overview`. Go by what the user asked, not by how empty the board is. A request to set the board up, or none, is a first setup: follow `${CLAUDE_PLUGIN_ROOT}/skills/onboard/SKILL.md`. A request for one thing (connect GitHub PRs, a theme, why a mail is there, fix an error) is done here, on an empty board too: what it rests on first (the source it needs), nothing else; no language or Radar-goal questions. At the end, one line offers the rest of the setup.
2. **Know the keys:** `schema` for the sections, then `schema <section>` for the one you will change; read only that one. When the board's context names a setting ("the field … (setting lists[2].match.jira; now: …)"), that is where the user was: start from `schema` of its section and that value. For "why is X there", the item's `explain-*` command. Only when these do not answer, read the README's "Configuration" section (`${CLAUDE_PLUGIN_ROOT}/README.md`) or the code (the map below), and tell the user which key the reference was missing.
3. **Find the values:** `choices` and `discover`, as "How to talk" says.
4. **Propose and ask** in plain words, with options.
5. **Change:** one `patch` with `--base` set to the version you read, `--test <kind>` when it touches a source, and `--wait` when its result is to be shown. On a conflict, read the config again: the user or the settings window changed it meanwhile. `patch` replaces a whole list (`lists`, `picker`, the attention rules): read it first and send it back whole.
6. **Check and tell:** the reply's `problems` and `test`; with `--wait`, its `after`: every part read again after the change (`fresh`), or the parts still `waiting` after two minutes (say so), and each part's `errors` in its status there; the `explain-*` command again for the item that started it. Then two or three lines: what changed on the board, and `undo <id>`.
   - What the change gave on the Radar comes from the Radar: after the poll, call the board's tool `what_waits_for_me` and name or count only its rows. A connection test, `discover`, `gh` or your own look at a source is not what the Radar shows.
   - A part still `waiting`: its check still runs; say so. `errors`: say what failed. Read again, no errors and no rows: nothing waits for the user now.
   - Without the tool, give the feed's state and suggest a look at the Radar.

## Recipes

- **Connect a source** (Jira, Bitbucket, GitHub, Gmail, Exchange, iCal, Slack, Linear, Teams, TeamCity, GitLab, Jenkins): `schema <kind>` for what it needs; ask for the login (offer the ones `discover` saw); patch it in with the secret as a reference and `--test <kind>` ("Connecting a source" below). Then switch on what it feeds: PRs (`schema prs`), mail (`schema mail`), the calendar (`schema calendar`), a Tasks group (`schema picker`), a list (`schema lists`).
- **Builds on the Radar** (TeamCity: `schema teamcity`; GitHub Actions: `schema github`, on with gh, `"actions": false` switches it off; GitLab CI: `schema gitlab`, the token a reference, the pipelines of the sessions' GitLab projects, a manual job I may play waits for me; Gitea Actions: `schema gitea`, on with the Gitea source, `"actions": false` switches it off, the runs of the sessions' Gitea repositories; Jenkins: `schema jenkins`, a user and an API token as a reference and the `jobs` to watch (Jenkins has no "my builds": ask which jobs, offer the folders it shows), a build at an input waits for my answer): a failed build is mine by my login (`me`, else the CLI's), my commits (`me_emails`: offer `discover`'s `git_emails`) or a branch of my session; on a shared branch (the default one and `shared_branches`, patterns) only when my merge broke it. The action is "build" in `radar.place`.
- **GitHub pull requests** (on, off, which PRs come): use the board's tools, not the commands. `github_prs_read` first (what is on, the searches in use, its `version`); `github_prs_preview` with the change, and tell the user what it shows: the Radar rows that leave and come, and what each search finds; then `github_prs_apply` with the same fields, `base_version` and `why`. Its `saved_at` goes to `github_prs_read` as `since`: its `fresh` true means the PRs were read with the change. `config_undo` with the change's id takes it back. The tools' schemas tell what their fields and null mean; `github_prs_test` checks gh and the searches.
- **Bitbucket pull requests** (connect, on, off): the same way, with `bitbucket_prs_read`, `bitbucket_prs_preview`, `bitbucket_prs_apply`, `bitbucket_prs_test`. The HTTP access token goes in only as `token_ref` (`keychain:NAME` or `$VARIABLE`; signed in as Bearer, which Bitbucket 10+ requires, and no user needed; `user` and `password_ref` only for an older server), stored by the user as "Connecting a source" below says; the preview checks a new address, login or token and counts the PRs it finds before anything is written.
- **The Radar itself** (how far back the strip goes, done rows, which actions are on it, the model check, recaps, the board's proposals): `radar_read`, `radar_preview`, `radar_apply`; the preview names the rows that would leave and come. Switching the model check on does not send anything yet: other people's text goes to the model only after the user allows it on the board's own question (SEC-4); no tool gives that consent, so say the board will ask.
- **Meetings** (a calendar, the workday, how early a meeting comes, join links): the same way, with `calendar_read`, `calendar_preview`, `calendar_apply`. A Google or other iCal calendar goes in by `ical_add` with `url_ref` only (the secret address stored by the user under a keychain name); the preview reads it first and says how many meetings it has today and tomorrow. Exchange's calendar comes with the Exchange source itself.
- **A list** (watch something, change or remove one): use the board's tools. `lists_read` (every list in short, or one by its title, and the `version`); `list_choices` first for a new one, as below; `list_preview` with the title and the list's change (what each query finds now, where its items go under its rules, the Radar rows that leave and come), fixed until it finds what the user meant; then `list_apply` with the same, `base_version` and `why`. A list is named by its title: the change merges into it, a new title makes a new list, `remove` takes one away; the other lists stay as they are. The built-in lists' queries are the board's: change their rules or news only.
- **A group in the Tasks window** (add, change, move, remove): the same way, with `tasks_read`, `task_group_preview` and `task_group_apply`. A group is named by its title (in any of its languages); `position` puts it in its place (0 first: `exclude_previous` looks above it). A group that would have a problem is refused with the problem named.
- **Watch something** (a list) or **a group in Tasks**: run `choices <source>` (for a list, `list_choices`) first. If what the user named is there (a filter or board, a view, project or team, a repository, a channel), use its `match` for a list or its `group` for Tasks; if several fit, or the user asked in general, let them pick (`multiSelect`). They can also pick there themselves: ⚙ Settings → Lists → "＋ from what you already have". Only when nothing fits, write the query (JQL, a GitHub search, Slack's search, Linear's text search); the keys a list's `match` holds are in `schema lists`, a Tasks group's in `schema picker`. Before the patch, show what the draft holds: `preview-query` for a list, `preview-group` for a Tasks group (the count and a few items, or the error); a draft that finds nothing or fails is fixed before it is written.
- **Mail on the Radar**: use the board's tools, `mail_read`, `mail_preview`, `mail_apply`. The board is no mail client: only an unread mail a person wrote to the user comes to the Radar (MAIL-2 in `docs/rules.md`); there are no mail rules, folders or subjects to match. A sender that is a robot but gets through: `robots_add` (the built-in robots stay); my names in To: `my_names`; a mailbox not for work: `mailbox` with `read_mail` false; one to switch off or on: `enabled`; one more Gmail: `user` and `password_ref` (the others stay; the answer's `check` is of that mailbox). `mail_preview` names the mails of the last read that would come or leave: say them before `mail_apply`.
- **Move an item that is in the wrong place** ("this is not right"): run its `explain-*` command; its `seen_as` (under `attention` in the answer) shows the fields a rule can match. Pick the narrowest condition that says what the user meant (this sender, this channel, this project; not the whole text). For a feed, an attention rule: `radar_preview` with `rule_add` (it goes first, above broader ones), then `radar_apply`; `rule_remove` takes one away by its index and the rule as `radar_read` showed it. For a list's own placing, its `rules` with `preview-list`. When the board decided wrongly for the user, the fix may be a source's setting instead (`bot_patterns`, `ask_patterns`, the Jira list's `jira_rules.sources`): `schema` its section. Then `explain-*` again to show the item moved.
- **Where sessions work** (the folders offered, the folder per issue key prefix, which keys count as issues, a task's own worktree or the main clone, where places go and their cleanup, branch names): `workspace_read`, `workspace_preview` (says per folder named whether it exists and how many repositories it holds), `workspace_apply`.
- **Change how sessions start** (where they open, their model, effort and permissions, tab colors): `sessions_read`, `sessions_preview` (the flags a new session would get, and a warning when this machine lacks where it would open), `sessions_apply`. The colors offered themselves: `schema colors`.
- **Fix a source's error**: `status`, then the "Common errors" table below; fix, `test <kind>` again.

## Connecting a source

1. Patch it in with the secret as a reference: `keychain:<name>` (the macOS keychain or Linux's Secret Service) or `$NAME` (an environment variable of the board's server; the only choice on Windows). Name keychain entries `mycenter-<kind>`; with several of a kind, add the host or the address so they do not collide: `mycenter-jira-sd`, `mycenter-gmail-work`. Check it in the same call: `patch --why … --base … --test <kind> '<patch>'` (with several of a kind it checks each and names them; `--instance <id>` checks one).
2. An entry of that name may exist from an earlier setup: if the check passes, tell the user it was found and used, and that they can store a fresh one under another name if they prefer.
3. If the check says "no login or password", give the user the command to store the secret, to run with `!` in this session, and run `test <kind>` when they say it is stored:
   - macOS: `security add-generic-password -U -s <name> -a "$USER" -w` (it asks for the secret);
   - Linux: `secret-tool store --label=<name> service <name>`;
   - Windows: an environment variable of the board's server, see "Credentials" in docs/configuration.md.
4. Any other failure: the "Common errors" table below; fix and test again.

## Teams (TEAMS-1..12)

Teams is read as the user, through an app registered in the organization's Entra ID. The user can't register it in
most organizations: their IT does. If they have no app yet, offer this request, for them to send:
- single tenant; platform "Mobile and desktop applications", redirect URI `http://localhost`;
- delegated Microsoft Graph permissions with admin consent: User.Read, `offline_access`, Chat.Read,
  Team.ReadBasic.All, Channel.ReadBasic.All, ChannelMessage.Read.All, and for replies ChatMessage.Send,
  ChannelMessage.Send (no application permissions: those read every chat of the organization);
- the authorization code flow with PKCE (the device code flow is often blocked);
- back: the Application (client) ID and the Directory (tenant) ID.

Connect it: patch `{"teams": [{"tenant": ..., "client_id": ..., "name": ...}]}`; add `"secret": "keychain:<name>"`
only when the admin gave a client secret (the user stores it first, "Connecting a source" step 3). The ids are not
secrets, but say where they came from and confirm them with the user. Then the user presses **Sign in** in
Settings → Sources → Teams: their own sign-in in the browser; never do it for them, never ask for their password.
`test teams` then says who is signed in. The sign-in is kept only in the Keychain (TEAMS-3): it is not in the config,
and nothing reads it but the board.

What the organization was promised usually comes with the app (and the board keeps it): nothing is sent to Teams
without the user confirming that message (TEAMS-6: Reply on a Radar row, then Send in the system's own window; a session's
`teams_reply` goes through the same window, TEAMS-12; this skill sends nothing); Teams text goes to Claude only under the organization's Claude
account (TEAMS-7: the `claude_org` of its `text_to` rule; only the user loosens it, in Settings).

## Codex (CX-1..12)

Codex's sessions (its command line and its desktop app) show on the board when `codex.on` is true and the `codex`
command is there (`which codex`; in the ChatGPT app it is inside the app: the user links it, e.g.
`ln -s /Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex /opt/homebrew/bin/codex`). Turn it on with a
patch `{"codex": {"on": true}}`; `codex.live_hours` (8) is how long a desktop thread stays after its last turn.
- A command line session shows while its terminal runs `codex`, with live status when Codex's own daemon runs (it
  starts with the first command line session; the board never starts it). A desktop thread's status comes from its
  history: working or done; an approval the desktop waits for shows as working (CX-5).
- Going to a session (its tab, or `codex://threads/<id>`) and giving it a text (Codex's queue, CX-8) work. New work
  goes to Codex with `{"agent": "codex"}` (CX-10); `codex.open_in` is "app" (the text waits in the app's input box)
  or "terminal". Rename and close work too (CX-21), and a closed one is in the archive and opens again (CX-23); model and compact are not Codex's to do from the board; its color the board keeps. Recaps (CX-13): each agent's sessions by its own helper (Codex's through `codex exec`, with nothing of
  the user's and its tools off); `{"helper": "codex"}` moves the Radar's check and the lists' queries to Codex too
  (`codex.helper_model`, "" = its default). Where a source's text may go is `text_to` (SRC-12, `schema text_to`):
  per source, the agents allowed and Claude's organization; no rule means no limit. When the user connects Teams, ask
  whether their organization allows Teams only with its own Claude account, and if so offer
  `{"agents": ["claude"], "claude_org": "<id>"}` (TEAMS-7, CX-15). The organization's id is in the
  user's own Claude Code account: ask the user for it, or to set it in Settings; never read it from their files. Codex
  sessions have no hand-off.
- "My Codex session is not on the board": `codex.on`, `which codex`, the thread older than `live_hours`, a command
  line session whose terminal closed, a subagent's thread (folded later), the board's own threads (never shown).
- The plugin in Codex (CX-11): `codex plugin marketplace add fishinitself/mycenter --ref release` (the user's
  channel: no `--ref` for main), then `codex plugin add mycenter@mycenter`; the user trusts its hooks once (`/hooks`).
  Run these only when the user asks. Then the board's setup sessions go to Codex too, when it is the agent for new
  work (CX-12); until the hooks are trusted they stay Claude's: the config guard would not run in Codex.
- In a Codex session, this skill's `${CLAUDE_PLUGIN_ROOT}` is the folder the session's first message names.

## Map of the code (under ${CLAUDE_PLUGIN_ROOT}), only when the reference does not answer

| Area | Where |
|---|---|
| Config keys and defaults, sources, credentials | `mycenter/settings/config.py` (`DEFAULTS`, `SOURCE_KINDS`, `sources`, `secret`); the reference: `mycenter/settings/reference.json` |
| Mail on the Radar | `mycenter/sources/mail.py`: `verdict` (a person's mail to me, a robot's, or to others), `DEFAULT_ROBOTS`, `converted` (old mail rules read as robots and mailboxes left out) |
| Mailboxes | `mycenter/sources/mailboxes.py` (Exchange, Gmail over IMAP): the unread inbox, read only |
| PR columns | `mycenter/rules/turn.py` (`my_pr`, `review`) on the facts of `mycenter/sources/prs.py` |
| Jira news (the "Jira" list; an old `questions` section is read and saved as it) | `mycenter/sources/lists.py` with Jira news's rule (`questions._evaluate`) |
| Lists: queries per source, news, where each item goes | `mycenter/sources/lists.py`: one function per source, from `match`; `converted` (old sections as the Jira and GitHub lists); `placement` (`rules` and the attention rules) |
| Prepared criteria (`choices`) | `mycenter/sources/choices.py`: one function per source |
| Attention rules (all lists) | `mycenter/rules/attention.py` |
| Slack, Linear | `mycenter/sources/slack.py`, `mycenter/sources/linear.py` |
| Agents (Claude, Codex) | `mycenter/agents/` (`base.py` the interface, `claude.py`, `codex.py`), Codex's app-server `mycenter/services/connections.py` (`CodexServer`), its rollouts `mycenter/sessions/codexlog.py` |
| Teams sign-in | `mycenter/services/connections.py` (`Teams`, `AADSTS`), `mycenter/board/teamsauth.py` (the loopback listener) |
| "Claude writes the queries" | `mycenter/sources/querywriter.py` |
| Calendar | `mycenter/sources/meetings.py`, `mycenter/services/ical.py` |
| Task picker, where sessions run | `mycenter/sources/tasks.py`, `mycenter/sessions/workspace.py` |
| Settings window | `static/js/settings.js` (`SCHEMA`, the source kinds above it); the hint texts in the `en` dictionary of `static/js/i18n.js` |

## Common errors

| Error | Cause and fix |
|---|---|
| `HTTP Error 401` on Jira, Bitbucket or Exchange | A wrong login or password, or an expired token. Check that the reference points at the right keychain entry or variable, and that the user name is the login, not the e-mail. The user re-stores the secret with the command above. |
| Gmail: `Application-specific password required` | Gmail over IMAP needs a Google app password (Google Account → Security → App passwords). The account password does not work. |
| Gmail: `Invalid credentials` | IMAP is off in Gmail, or the app password was mistyped. |
| A calendar shows nothing | The iCal address is not the *secret* one, or Google has not refreshed the feed yet. Google refreshes on its own schedule, sometimes hours late. |
| iCal: `this is the Google Calendar page, not its iCal feed` | The stored address is the calendar's page in the browser. The user stores the calendar's "Secret address in iCal format" (Settings → the calendar → Integrate calendar; `…/ical/…/private-…/basic.ics`) under the same reference. |
| iCal: `no calendar address: keychain:… gave nothing` | The reference points at a keychain entry or variable that does not exist yet: the user stores the address with the command above. |
| Gitea: "Gitea 401" or "not signed in" | The token is missing, wrong or lacks a scope: it needs read:repository, read:issue and read:user (Gitea → Settings → Applications). `test gitea` says which. |
| Gitea: a session shows no pull request | Its git remote is not on the configured Gitea address (another host name, a port): `url` must be the server the remote points at. |
| GitLab: a list fails with "filters it does not know" | The `gitlab` query takes GitLab's own API filters only (project=, group=, type=merge_requests, labels=, search=, state=, assignee_username=, author_username=, reviewer_username=, milestone=, target_branch=, ...), joined with `&`: fix the name it names. |
| Linear: a list finds nothing with `linear_view` | The view's id belongs to another workspace (set `linear_workspace`), or the view was deleted: `choices linear` lists the views. |
| GitHub projects: `reading projects needs the read:project scope` | The user runs `! gh auth refresh -s read:project` once (a code to confirm on github.com/login/device); repositories and searches work without it. |
| GitHub: `no such project, or no access to it` / `has no view N` | The `github_project` is `owner/number` (or the project's URL), and the view's number is the one in its URL (`…/views/3`). `choices github` lists the projects and views the user can read. |
| `choices`: Slack `missing_scope` | Listing channels needs the `channels:read` and `groups:read` user scopes (then a reinstall and a new token); a channel can still be typed as `in:#name`. |
| Teams: `not signed in yet` / `not signed in` | The user presses Sign in in Settings → Sources → Teams (and again when a sign-in expired). |
| Teams: `the app is registered as a confidential (web) client` | It needs its client secret: the user stores it in the Keychain and the `secret` reference is added. |
| Teams: `the client secret is wrong or expired` | The admin gives a new secret; the user stores it again under the same name. |
| Teams: `the redirect URI does not match` | The app needs the platform "Mobile and desktop applications" with `http://localhost` (ask the admin). |
| Teams: `Conditional Access wants a compliant device` | Sign in from Safari or Edge, or Chrome with Microsoft's Single Sign-On extension, on a managed computer. |
| Teams: `the permissions are not consented yet` / `the app is assigned to other users only` | The admin grants consent / assigns the app to the user. |
| Teams: `no such tenant` / `no such app in this tenant` | A wrong id: compare both with what the admin sent. |
| Teams: `Microsoft Graph refused it (HTTP 403)` | A permission is missing from the app or its consent. |
| No PRs from GitHub | `gh` is not logged in (`gh auth status`), or `prs.github.author_query` / `review_query` find nothing. |
| Slack: `invalid_auth`, `not_authed` | The token reference points at nothing or at an old token. The user copies the User OAuth Token (`xoxp-…`) from their app's OAuth & Permissions page and stores it again. |
| Slack: `missing_scope` | The app lacks a user token scope. It needs `search:read`, `im:read`, `im:history`, `mpim:read`, `mpim:history`, `channels:history`, `groups:history` and `users:read`, then a reinstall, which gives a new token. |
| `no login or password: …` | `user` or `password` is empty, or the reference points at something missing (a keychain entry not stored yet). A secret stored meanwhile counts at the next check: run `test <kind>` again. |
