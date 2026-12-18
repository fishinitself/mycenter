---
name: onboard
description: First setup of the MY CENTER board. Start with the user's language, then ask what they want to see in Radar first. Suggest sources based on this computer and past sessions (Claude Code's and Codex's), connect and check the sources the user chooses, then offer more setup. Use when the board has no sources yet or the user asks to set the board up from scratch.
argument-hint: "[anything to start with]"
allowed-tools: Bash(python3 ${CLAUDE_PLUGIN_ROOT}/bin/mcconfig.py *), Bash(gh auth status*), Read(/${CLAUDE_PLUGIN_ROOT}/**), mcp__plugin_mycenter_board__what_waits_for_me, mcp__plugin_mycenter_board__github_prs_read, mcp__plugin_mycenter_board__github_prs_preview, mcp__plugin_mycenter_board__github_prs_apply, mcp__plugin_mycenter_board__github_prs_test, mcp__plugin_mycenter_board__bitbucket_prs_read, mcp__plugin_mycenter_board__bitbucket_prs_preview, mcp__plugin_mycenter_board__bitbucket_prs_apply, mcp__plugin_mycenter_board__bitbucket_prs_test, mcp__plugin_mycenter_board__lists_read, mcp__plugin_mycenter_board__list_choices, mcp__plugin_mycenter_board__list_preview, mcp__plugin_mycenter_board__list_apply, mcp__plugin_mycenter_board__tasks_read, mcp__plugin_mycenter_board__task_group_preview, mcp__plugin_mycenter_board__task_group_apply, mcp__plugin_mycenter_board__mail_read, mcp__plugin_mycenter_board__mail_preview, mcp__plugin_mycenter_board__mail_apply, mcp__plugin_mycenter_board__calendar_read, mcp__plugin_mycenter_board__calendar_preview, mcp__plugin_mycenter_board__calendar_apply, mcp__plugin_mycenter_board__radar_read, mcp__plugin_mycenter_board__radar_preview, mcp__plugin_mycenter_board__radar_apply, mcp__plugin_mycenter_board__sessions_read, mcp__plugin_mycenter_board__sessions_preview, mcp__plugin_mycenter_board__sessions_apply, mcp__plugin_mycenter_board__workspace_read, mcp__plugin_mycenter_board__workspace_preview, mcp__plugin_mycenter_board__workspace_apply, mcp__plugin_mycenter_board__source_test, mcp__plugin_mycenter_board__board_explain, mcp__plugin_mycenter_board__config_undo
---

# First setup of the MY CENTER board

The user's words: $ARGUMENTS

First read `${CLAUDE_PLUGIN_ROOT}/skills/configure/SKILL.md`. All of it holds here: the tool, its rules, "How to talk", "The usual way" and "Connecting a source". This file adds only what to set up and in which order.

For the keys of each part, ask the reference: `mcconfig.py schema <section>`, only for the part you are on. Do not read the README or the code for them.

## What is different in a first setup

The user may know nothing about the board yet.

- **Explain, then ask.** Each step opens with a line on what this part of the board does ("Tasks: the issues assigned to you, to start a session from"); a source with what the user gets from connecting it and what it needs from them (a login, a token). Each question says what the setting changes for the user, then gives the choices with the proposed one first.
- **One step per message:** a short message (what this part does, what you found) and one dialog of at most four questions. Everything has a default, so the recommended option, "Not now", or ticking nothing in a `multiSelect` question is always an answer.
- **Start with what the user wants to see.** After choosing a language, the user picks their first Radar result. Make that work before asking about session settings, folders or worktrees. The user may stop after any step.
- **Apply as you go.** One `patch` per step with all of that step's answers (a source's check in the same call), so the user can watch the board change. Add a source only after the user agreed to it.
- **Offer supported sources for the chosen result**, including relevant sources that discovery did not find.

## 0. Look before asking

Run `mcconfig.py overview` for the board's status, config and discovery in one call. If there are already active feeds, tell the user what is working after they choose a language and offer the missing parts. GitHub through `gh` can appear in discovery on an empty board. Check whether it already feeds PRs or issues before treating it as set up.

`discover` gives:
- **repositories**, where they live and how many sessions ran in each (Claude Code's and Codex's), and their parent directories;
- **issue key prefixes** seen in sessions;
- **hosts seen in links**: Jira (a Service Desk is a Jira too), Bitbucket, TeamCity, GitLab (in links and in the repositories' remotes), Jenkins, and GitHub organizations;
- **tools**: `gh` and the account it is logged in as, the `teamcity` CLI, `glab`, tmux, iTerm, the Claude app, `codex` and the ChatGPT app.

## 1. Language

When the config's `language` is set already, that is the language: welcome the user in it, say they can change it any
time, and go on to step 2 without asking. Otherwise the first message is a short welcome and one question about the
language of the board and the setup conversation. Offer English, Русский, Bahasa Indonesia and Ελληνικά. Ask in the language of the user's words if supported,
otherwise use the board's configured language or English. Recommend that language. After the user answers, switch
the conversation to their choice immediately. Use `schema language` and save their choice with `patch` if it differs
from the saved setting.

## 2. What to see in Radar first

In the selected language, ask what they want to see first: **PRs that need attention**, **tasks and tracker updates**,
**messages and mail**, or **upcoming meetings**. Recommend the option that fits what discovery found and explain what
it gives them in Radar. If they already named a priority, go straight to the matching sources. They can skip source setup.

Use the matching section below to offer relevant sources and connect the ones the user agrees to. Enable the feed
for their chosen result and check the connection. If the source needs credentials, explain how to store them without
sharing them in the chat. Then tell the user where the feed stands, as "Where a feed stands" below says.
After the selected feed is working, the user can finish or set up another Radar area. Offer session settings, CI and
other extras only if they want to continue.

## Tasks and tracker updates

The issue trackers. Each gives the Tasks window a group of the user's issues, and its news a list on the board. Connect each as the configure skill's "Connecting a source" says (`schema jira`, `schema linear`).

- **Jira** (Server/Data Center or Cloud), one entry per instance (a Service Desk counts). Ask which of the found instances are the user's, and the login:
  - Server/Data Center: the login name, and a personal access token (Profile → Personal Access Tokens) or the password;
  - Cloud (`*.atlassian.net`): the account's e-mail, and an API token made with **Create API token** (not one with scopes).
- **GitHub issues**: needs only `gh` logged in (`gh auth status`). Nothing to store.
- **GitHub Projects**: ask whether the user plans work in GitHub Projects (boards with Status columns and iterations). If so, reading them needs one more scope of gh's token: `! gh auth refresh -s read:project` (it shows a code to confirm on github.com/login/device). Then their projects and views are among the prepared criteria below, and a project with iterations gives a Tasks group of its current iteration, like a Jira sprint.
- **Linear**: a personal API key (Linear → Settings → Security & access → Personal API keys; read access is enough).

Then switch on what they feed:
- **Task picker** (`schema picker`): one group "my open issues" per tracker. Offer a sprint group when the user works in sprints: a Jira board's active sprint, a Linear team's cycle, a GitHub project's current iteration. What the user already set up in the trackers makes groups without a query: offer the items of `mcconfig.py choices` ("Prepared criteria" below) that have a `group`.
- **Jira news**: switch on the `questions` section (`schema questions`); the board stores it as the "Jira" list (the reply's `changes` show it): questions to the user go to the Radar, the rest is for information and stays off it. Later changes go to that list.
- **GitHub issues**: the `issues` section, stored as the "GitHub" list the same way.
- Linear's inbox shows as soon as Linear is connected.
- **Issue keys** (`schema key_prefixes`): leave them empty. The board then takes the project keys of the connected Jira instances. Set them only when the user's keys live elsewhere, and then list every prefix: the list replaces the Jira keys.

## Pull requests

**When `gh` already works** (discover shows it logged in) and no Bitbucket host was seen, there is nothing to choose:
ask one question, "GitHub is available as <login>. Turn on PRs in Radar?" (Yes, recommended · Not now), and on yes
switch them on with the board's tools: `github_prs_read` for the `version`, `github_prs_apply` with `on` true, then
`github_prs_read` with `since` its `saved_at`. Offer Bitbucket only when discover saw a Bitbucket host or the user names one.

- **GitHub**: through `gh` (`gh auth status`). Nothing to store. Its Actions come to the Radar by themselves (my failed runs and deployments waiting for my approval, in my sessions' repositories): say so, and that `"actions": false` switches it off.
- **Bitbucket** (Server/Data Center): an HTTP access token (Profile → Manage account → HTTP access tokens; read is enough), stored by the user under a keychain name. Then `bitbucket_prs_preview` with `url` and `token_ref` (it checks them, says who the token is and counts the PRs), and `bitbucket_prs_apply` with the same and `on` true. Bitbucket 10+ takes only a token; `user` and `password_ref` are for older servers.
- **GitLab** (`schema gitlab`): its merge requests come with the same source as its CI (see Optional CI): mine and those I review, on the Radar and the sessions' cards. 
- **Gitea, Forgejo, Codeberg** (`schema gitea`), offered when `discover` saw such a host (codeberg.org, gitea.*, forgejo.*) or the `tea` CLI: the address and an access token as a reference (Settings → Applications; read:repository, read:issue, read:user). Its pull requests: mine and those my review is asked in or I reviewed, on the Radar and the sessions' cards; a session's repository is found by its git remote there. Its Actions runs in the sessions' repositories are builds on the Radar (`"actions": false` switches them off).
- Gerrit and Azure DevOps are not supported. Say so if the user names one.

Then switch on PRs (`schema prs`). The user's own PRs that wait for them and review requests go to the Radar; each PR also shows on its session's card.

## Messages and mail

Other people's words (mail, Slack, Jira questions) go to the Radar's model check only after the user allows it on the board's own question, a bar above the Radar (SEC-4). No tool gives that consent: say the board will ask.

- **Slack** (`schema slack`): the user makes a small app in their own workspace (api.slack.com/apps → Create New App → From scratch), adds the read-only user token scopes `search:read`, `im:read`, `im:history`, `mpim:read`, `mpim:history`, `channels:history`, `groups:history` and `users:read`, installs it, and copies the User OAuth Token (`xoxp-…`). Direct messages, mentions and answered threads then show on the board.
- **Codex** (not a source: its sessions on the board, CX-1): offer it when `which codex` finds it or `~/.codex` exists; `{"codex": {"on": true}}`. New work can go to it too: `{"agent": "codex"}`. Offer the plugin in Codex too (configure's "Codex": its tools and setup sessions there).
- **Microsoft Teams** (`schema teams`): it needs an app in the organization's Entra ID, which only its admin can register. Offer the request text from configure's "Teams" part; with the Application (client) ID and Directory (tenant) ID, connect it there. The sign-in is the user's own, in the browser (Settings → Sources → Teams → Sign in). For now it signs in and checks; the chats come next (TEAMS-7: Teams text reaches the model only under the organization's Claude account).
- **Mail**, read-only; the board never marks mail read.
  - Exchange (Exchange Web Services, `schema exchange`): the EWS address (usually `https://<mail host>/EWS/Exchange.asmx`), the login and password, and the Outlook on the web address for "open in Outlook".
  - Gmail over IMAP (`schema gmail`): the address and a Google app password (Google Account → Security → App passwords), not the account password.
  - Then switch mail on (`schema mail`). The board is no mail client: an unread mail a person wrote to the user comes to the Radar, and robots' mail only makes PRs and issues be read sooner. A mailbox that is not for work (a personal Gmail): offer `read_mail: false` on it.

## Calendar

- An existing Exchange connection can also supply the calendar.
- A calendar by its iCal address (`schema ical`). The address is a secret too, so the user stores it in the keychain. Say exactly which address: for Google Calendar it is **not** the address of the calendar's page in the browser, but ⚙ Settings → the calendar on the left → "Integrate calendar" → **"Secret address in iCal format"**, which looks like `https://calendar.google.com/calendar/ical/…/private-…/basic.ics`. Outlook.com: Calendar settings → Shared calendars → Publish a calendar → the ICS link. If the check says it is the calendar's page, not its iCal feed, the user stored the wrong one.
- Then switch the calendar on (`schema calendar`). Ask for working hours only if the user's day is not 09:00–18:00.

## Optional session settings

The tools are `sessions_read`/`sessions_preview`/`sessions_apply` (where sessions open) and `workspace_read`/`workspace_preview`/`workspace_apply` (the folders, the prefix folders, worktrees).

- **Where sessions open**: iTerm if it is installed, else Terminal; tmux or the Claude app only if the user works there. Ask only when more than one fits.
- **Codex** (`schema codex`), only when discovery finds `codex`: whether Codex's sessions show on the board (`codex.on`), and which agent takes new work (`agent`: Claude or Codex; Claude proposed unless the user works mostly in Codex, as past sessions show). With Codex for new work, where its sessions open (`codex.open_in`: the ChatGPT app, or a terminal tab).
- **Directories for new sessions**: the parent directories of the found repositories, the busiest first. Drop a directory that lies inside another one already proposed. No repositories found: ask, default `~`.
- **A task's own worktree**: by default a session for an issue gets its own git worktree under `~/worktrees`. Propose it, and the other choice: work in the main clone. Ask where worktrees should live only if the user wants them.

## Optional CI

- **TeamCity**, through the `teamcity` CLI (`schema teamcity`). The user logs in once with `! teamcity auth login -s <url>`, so nothing goes in the config but the address. Without the CLI, say where to get it and skip. Its builds come to the Radar by themselves (my failed builds: CI-6): ask only whether the user's commits carry another email than `discover`'s `git_emails` show (`me_emails`), and whether release branches are shared like the default one (`shared_branches`, patterns such as `release-*`).
- **Jenkins** (`schema jenkins`), offered when `discover` saw a Jenkins host: the address, the user's login and an API token (the user's profile → Security → API Token) stored under a keychain name, and the jobs to watch (Jenkins has no query for "my builds"; without jobs, the top-level ones are read), then `--test jenkins`. A failed build of mine waits for me, and one at an `input` step waits for my answer.
- **GitLab CI** (`schema gitlab`), offered when `discover` saw a GitLab host: the address (empty for gitlab.com) and a personal access token (GitLab → Preferences → Access tokens; `read_api`, or `api` to play manual jobs from the board) stored by the user under a keychain name, then `--test gitlab`. The pipelines of the sessions' GitLab projects come to the Radar by themselves: my failed ones, and those stopped at a manual job I may play.

## More options

One dialog of concrete questions, each with its own answers. Skipping a question leaves its default. Then finish.
- **Watch lists** (`schema lists`): what to keep an eye on beyond what involves the user. A `multiSelect` question with the prepared criteria themselves ("Prepared criteria" below: the filters, folders, labels, views by name), the most likely first, "tick none to skip". Watching something not offered: the user types it, and you write the query, or they use the list's "Claude writes the queries" field in ⚙ Settings → Lists.
- **Theme** (`schema theme`): a pick of one, the current one first, each option a theme with a few words of what it looks like, for example: Aurora: "night violet sky with glows and stars"; Dawn: "warm cream with pastel glows"; Comic: "pop-art yellow, ink outlines, hard shadows"; Cyber: "90s neon terminal, CRT grid". Name the others (Arena: a shooter HUD; Poster: an early-Soviet print; plain light, dark, system) in the question, and say that ⚙ Settings → General shows them all as previews.
- **New sessions' model** (`schema new_session`): a pick of one: "As in Claude Code (Recommended)", then the models the board offers, each with a few words (the most capable; balanced; the fastest and cheapest).

## Prepared criteria

The user has usually already said what matters to them, in their sources: Jira filters and boards, GitHub repositories, projects and their views, Slack channels, Linear saved views, projects and teams. Reuse them instead of asking for a query.

- Run `mcconfig.py choices` once the sources are connected (or `choices <source>` right after connecting one). Each item has `source`, `kind` (filter, board, repository, project, channel, view, team), `name`, `detail` (a filter's query, a board's type and project, a repository's description), `match` (what a list holds) and, where it can be one, `group` (a Tasks group).
- Linear's saved views are the best of all: the list follows the view as the user changes it in Linear. Offer them first among Linear's items.
- Offer them in `multiSelect` questions, one per source and purpose ("Your Jira filters: which should be lists on the board? Tick none to skip."), each option an item's name with its `detail` in plain words as the description; up to four options, the most likely first, the rest named in the question text so the user can type them.
- A picked item becomes a list named like it, with its `match` (`list_apply` with that title, after `list_preview` shows what it finds), or a Tasks group with its `group` (`task_group_apply`, after `task_group_preview`).
- Something the user names that is not offered still works by hand: a Jira filter as `filter = <id or "name">`, a channel as `in:#name`, a repository as `repo:owner/name is:open`.
- `errors` say which source had nothing to offer. Mention one only when it matters: Slack without the `channels:read` and `groups:read` scopes cannot list channels (the user can add them and reinstall the app, or type channel names); GitHub projects need `! gh auth refresh -s read:project`.

## Where a feed stands

What you tell the user about a feed rests on what the board confirmed, never on a guess:

- **A connection test proves access only**, not that the feed works. Give the `patch` that connects a source `--wait`:
  its `after` says where each feed is, from reads that began after the change (a read from before it proves nothing):
  - a feed in `waiting`: its check still runs. Say so, and that Radar fills in within a minute or two.
  - `errors`: the check failed. Say what failed and fix it.
  - read again (`fresh`) and no `errors`: the feed works.
- **What Radar shows comes from Radar.** To name pull requests, questions or mail, or to count them, call the board's
  tool `what_waits_for_me`: it returns the Radar's own rows. Name only those. Never name items from a connection
  test, `discover`, `gh` or any other look of yours: they are not what Radar shows.
- A feed that works and has nothing in Radar: say that nothing waits for the user now.
- Without the tool, give the feed's state and suggest a look at Radar.

## Finish

- Run `status` after a minute: every part that is on should show a recent poll and no errors ("Where a feed stands").
- Tell the user in two or three lines what is connected and what was left out. Mention:
  - ⚙ Settings shows all of it;
  - "✦ Set up with …" there (it names the agent) changes anything later;
  - every change is in the history and can be undone.
