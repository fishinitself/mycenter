# Changelog

What changed for the people who use MY CENTER, release by release. Builds on `main` between releases are not listed; see
[releasing](docs/releasing.md) for how a release is made.

## 0.9 — 2026-12-29

Every session says in one word what it waits for, the same on the Board and the map; the map tells what blocks a task; a new Summary shows how your day with the agents went.

**Sessions**
- Six states, one word each, in every view: waiting for you, working, waiting on a process, waiting on others, idle, snoozed.
- Waiting on a process: a session whose own work goes on (a background task, a wake-up it set, an answer marked ⏳) says so, with what it waits for. Waiting on others: an answer marked 👥 waits for a review or a colleague. Neither is your turn.
- The mark an answer ends with is stronger than a background task: a review the session polls in the background is still waiting on others.
- One headline per session everywhere: its name, its task, its goal. One task per session, one "since" and one time format in every view.
- One menu for a session on the Board and on the map: open, reply, hand over, where to see it, rename, colour, properties, snooze, close. The task and notes are edited in Properties. The browser-pinned name is gone: Rename names it everywhere.
- Close all asks about sessions that wait on a process; Switch on tells them what was cut off.
- A changed marks instruction reaches open sessions with their next prompt.

**Map**
- A click on a session goes to it, as on the Board; ⋯ or a right click opens its menu; ◎ or F puts it in focus.
- A task in focus says what blocks it: its parts in groups (Blocks, Waiting for you, In progress, Done), each row with its action (Answer, Fix it).
- A session waiting on a process has a clock, one waiting on others two people; more room for names, shorter focus lines.

**Summary**
- A new page (the chart button): how long agents worked, how much without you, how many at once, your own time, how long they waited for you, each against the day or week before; the tasks worked on and the pull requests opened. It opens on today; Day and Week switch. Today counts the sessions that wait for you right now, not only those you have answered.
- It reads a local activity journal of when sessions worked and waited (no message text), kept 90 days by default (`activity_days` in the config).

**Radar and Recaps**
- An object stays with the live session that works on it.
- A row with no time goes last under "No date" instead of freezing the page.
- Recaps is a history, not an inbox: no unread count.

**Fewer surprises**
- A source whose reads fail is shown as failing, not healthy. A hung or gone server is seen at once.
- Builds are read in parallel.
- Keyboard and screen readers: dialog names, toggle states, one focus ring, less motion. Narrow screens down to 390 px.
- Fixes: a task with sessions in the task picker, Codex threads run for another agent's session, Codex off hides its Advanced settings, removing the place from a closed session's card.

## 0.8 — 2026-12-26

A new map: your sessions as a tree, and any task or pull request in focus with its parts; the Radar's lists all work one way; Claude and Codex are equal agents you can hand work between.

**Map**
- The map is a tree: the sessions by state (waiting for you, working, free), the one waiting longest named, each session with its tasks and pull requests.
- Click any task, pull request or session to put it in focus: its parts, builds and messages around it, and the other sessions that share it. The lines lead from one to the next.
- The focus's objects stand in groups by kind (tasks, pull requests, branches, builds, messages). Each group can be folded, show only what is active, or show everything, and three buttons do it for all groups. Finished ones fold into "+N finished". A key (ⓘ) says what the marks mean.
- Boxes fit their words in every theme and language. The lines are bolder and leave a box from separate points, and children stand on an arc around their parent.

**Sessions**
- Two views: the Board and the Map. The Board has one density, and rows waiting for you stand out more the longer they wait.
- A closed session's work can be handed to a new session from the Archive and from search.
- A card with no colour of its own gets one from its id.

**Agents**
- Claude can be turned off just like Codex. The agent for new work is part of "+ session" (a split button).
- Hand a session over to the other agent. A closed session resumes with its own agent, and closed cards say which agent they had.
- Model and effort lists come from the agents themselves. In Settings the agents stand side by side, and Codex's model is a list too.
- Codex: a session whose terminal closed on a question can be resumed or taken off; the board keeps its colour; the threads Claude Code runs through its Codex plugin are not cards; a terminal session stays on the Board.

**Your turn**
- The mark a session ends its answer with (👉 💡 ✅ ⏳) now decides whose turn it is. The recap only words it. Offers are shown as offers.

**Radar and lists**
- Every group is named by a verb: Answer, Review, Finish, Read, Attend, Fix.
- The Radar's tails (In work, Waiting for people, Waiting for builds) are built-in lists. Every list is drawn the same way under the Radar: folded, showing everything it found, with news first.
- A ready-made "My pull requests" list, which judges a pull request the way the Radar does. Bitbucket lists, too.
- The list editor shows connected sources as chips, with one query field each. One button writes the queries for the chosen chips, and the old ones come back if you want them.
- In your pull request, a thread answered by a reviewer who approved says so.

**Teams**
- Write to a person you have no chat with yet.
- A session can reply in Teams through the board, and each message is confirmed in the system's dialog.
- The send permissions are asked for only when Replies are on.
- A Teams row's menu opens the Teams app when it is installed. Ask's task carries the whole message.

**Look**
- Icons are drawn the same in every theme and font: chips, menus, close buttons, build states, session marks and the map. No more tiny, blurred or look-alike signs.

**Fixes**
- Search shows markdown as the feed does, and its footer no longer shows "Esc Close".
- A meeting's title keeps the day strip's size.
- A session's transcript is read by one reader at a time.
- **Fix it** on a failed GitHub Actions build gets the end of its log again with gh 2.108, which needs a flag to print it.

## 0.7 — 2026-12-21

Microsoft Teams is on the Radar, and you can reply from it; a new session board, search through everything your agents said, and Recaps as a feed.

**Teams**
- Your chats where someone else spoke last, and the channel threads that mention you or that you wrote in, are on the Radar (Settings → Sources → Teams: how many days back).
- **Reply** on a Teams row writes an answer to its chat or thread. It goes only when you click Send in the system's own window, which shows where it goes and the exact text; nothing else on the board can send.
- Teams works only while Claude is signed in with your organization's account; under another account the whole source is off and says why.
- Only you can loosen where a source's text may go (Settings → Sources); a session's Claude can add or narrow a rule, not loosen it.

**Sessions**
- The session board (key 5): two lines per session, its task on the left, its goal and progress in the middle, state and time on the right; filter it by what waits for you. A name you pin stays.
- Search finds words in all your Claude and Codex conversations, closed ones too; a match shows first, and **Resume** opens it again. A recap found opens its session.
- A session keeps its subject across short replies and attachments.

**Your turn**
- A session is there only when it asks you something: an offer you may take or leave, or a question mark mid-sentence, no longer counts.
- A pull request that waits only to be merged says so.
- Sessions now end each answer with a mark of whose turn it is (👉 you, 💡 an offer, ✅ done, ⏳ waits for others). For now the board only collects them; Your turn still decides as before.

**Radar**
- Waiting for people and waiting for builds are tails of their own, apart from In work; closed sessions fold.
- A pull request commented on with no review yet says so; your pull request shows your part apart from what comes after.
- The row menu has three Fix items and the rest folded, and stays inside the window; a closed session's line says when it last worked.

**Recaps**
- Recaps is a feed of what changed, with unread updates; open it from the header, pin it to the layout or hide it. It keeps a busy week.

**Map**
- The navigator is at most three rows; a list when the flower would be too small; laid out again when the pane is resized.

**Look**
- All five panels toggle from one toolbar and keep their place and size; Appearance → reset the layout.
- One set of text sizes across the panels; clearer icons for Radar, Map, Recaps and Archive; the refresh button turns only its icon.

## 0.6 — 2026-12-18

Codex is the second agent on the board, as Claude is; builds from every CI come to the Radar; and the board says exactly what of yours goes where.

**Codex**
- Codex's sessions are on the board as cards, beside Claude's: their state, recaps, focus, rename, close, send them words, start new ones and resume closed ones (⚙ Settings → Agents and sessions → "Codex on the board").
- The plugin installs in Codex too (`codex plugin add mycenter@mycenter`). With it in both agents, one board runs: the newest version either has.
- Each agent has its own settings of the same shape: its app or iTerm2, Terminal or tmux for new sessions, and its own helper. Codex recaps Codex's sessions, Claude recaps Claude's.
- New work from the Radar goes to the agent you choose for it. The board's tools know which Codex thread calls them.
- The board's texts name the agent that does the work. Codex's desktop app is called the ChatGPT app, as it is.

**Builds**
- Builds come to the Radar from TeamCity, GitHub Actions, GitLab CI, Jenkins and Gitea Actions: a failed build of your session's branch, a build waiting for your approval (TeamCity: approve it from the row).
- A pull request's checks are builds too; **Fix it** on a failed build hands the failure to the session working on that branch.
- GitLab merge requests and issues, and Gitea, Forgejo and Codeberg pull requests, are on the board like GitHub's. Bitbucket 10+ signs in with an HTTP access token.

**Radar**
- A row with no sure session has **New session**.
- The model check of people's messages asks once, in one short question, before anything of theirs goes to a model; switching the helper to Codex asks again.
- Settings → Sources has a table of where each source's text may go: to which agent, or nowhere.

**Sessions**
- A card's feed shows a long turn live, update by update, and lists by their indents.
- Fewer cards than columns share the row.
- Idle sessions of the Claude app are on the board; Close all and Switch on work with them.
- A started session that has not come up says what its terminal waits for. Clone and Create run on the coming session's card, with Retry.

**Settings**
- Tabs by what you come for: Appearance, Agents and sessions, Helper, Sources.
- Microsoft Teams as a source: so far only the sign-in (as you, with your organization's app) and Check; its chats on the Radar come in a later release.
- Start the board at login with no agent: General → "Start the board at login".
- Passwords on the settings page are hidden; the setup sessions say why they go to Claude.

**Security and privacy**
- The data directory and its files are only for you; the board cleans what it leaves there.
- The prompt to a background model call goes on stdin, without MCP servers or the project's settings.
- The privacy text names every call to a model and what each sends.

**Speed**
- One `ps` for all the live sessions, one state request at a time, and the refresh pace follows the board. A click answers at once.
- A failed model call is not repeated at once; on the usage limit the calls pause.

**Fixes**
- A click outside a menu only closes it. Tooltips are short, and none cover a card's text.
- No "null" in the settings-change and update strips.

## 0.5 — 2026-12-12

Session cards now show the dialogue as a feed, the Radar says why each row is there and whose it is, and Claude sets the board up through tools it cannot get wrong.

**Sessions**
- A card shows the conversation as a feed: your last words, apart from Claude's, and Claude's latest answer with its formatting; earlier turns fill the room the card has.
- A new session's window sums up where it opens, its name, its task and what it starts with, before it opens.
- **Close all** lists what closes now, what closes when Claude finishes, and what stays open (the Claude app). **Switch on** says how many sessions opened, and for each that did not, why, with **Open it** again.
- A session closed in its terminal gets its closing note too.
- A narrow card puts its state under its name.

**Recaps**
- Recaps follow the selected session: its recap framed, the others faded; they look like the session cards.
- A recap opens on the board to show its earlier steps as a time line; a session's history covers what it did, with no repeats.
- A session that waited for you is recapped as soon as you answer.

**Radar**
- A click on a row only goes: to the session working on it, or a closed one resumed. The task goes to a session only on **Hand over** or a ⌘-click.
- A row in work says which session has it and that there is nothing for you; a pull request in work stays on the Radar while its session works, also when that session is snoozed and waits for you.
- What you have done leaves the Radar and Your turn soon; a row that comes back says why, and sits at the time of its change, not of the board's read.
- A row's menu is half as long: one fact a line, its sessions, Snooze, Seen, and "Not right…" to fix the rule behind it.
- Rows work from the keyboard: Tab, Enter to go, ⌘/Ctrl+Enter to hand over, the menu key for the menu.
- The tails under the strip (Others review, Waiting long, Not an action, Later, Seen) look alike; how a row comes into one is behind its (i).
- A meeting's title opens its details; Join is its own button.

**Map**
- Following the terminal is a mode: pin the focus and it stays until you follow again.

**Settings and Claude**
- Claude changes the settings through typed board tools (pull requests, lists, Tasks, mail, calendar, Radar, how and where sessions start), checks a draft before writing it, and confirms a change by reads that began after it.
- See a change as a difference on the board before it is saved; undo takes back one change and keeps the later ones.
- The board proposes a setting when it sees a reason, and a setting can be fixed from the Radar row that shows the problem.
- Checking sources from the header says what it checked, connection by connection.
- Settings check a setting's values against one reference: a theme, a language or a place that does not exist is pointed out.

**Fixes**
- An open menu and the keyboard's focus survive the page's refresh.
- One search rule for every pane; the archive is read only when it is open.
- A review another reviewer commented on counts as theirs; a row does not say its merge check twice.

## 0.4 — 2026-12-08

The board now tells you itself when a new version is out and updates on a click, a Radar click no longer guesses where to go, and closing a session never waits.

**Updates**
- Once a day the board reads the version on its channel on GitHub (one file; nothing about you is sent). When a newer one is out, its strip says "MY CENTER 0.4 is out", with what is new and **Update**: Claude Code fetches it and the board starts again on it.
- ⚙ Settings has "Check for updates" next to the version; General → "Check GitHub for a new version once a day" turns the reading off.

**Radar**
- A click on a row acts at once only where the session is sure: the one already on that issue or pull request gets it. Otherwise the row's menu opens: the live sessions, a new one, the closed one to resume. No new session starts from a single click any more.
- When nothing works on a row yet, a live session the same person wrote about lately is offered first in that menu, with why ("The same person also wrote about “Refund incidents this week”: that is with “PAY-405 …”").
- Under the pointer a row shows where a click goes: → hand to a live session, ↻ resume a closed one, ? a guess, ⋯ choose.
- A Bitbucket pull request with a new review or comment after its session's last recap comes back to the top: before, Bitbucket's own update time (which only pushes move) hid such news, and a second "needs work" from the same reviewer was not read at all.

**Sessions**
- The view switch is cards, list, fill the screen and the map (keys 1–4). **−** and **+** beside it (or the keys − and +) make the cards smaller or bigger and the list's rows denser or roomier.
- Closing a session never waits for its note: close at once and the board finishes the note and keeps it with the session (the archive, search, the next session for the same task).

**Themes**
- Aurora shows the Earth's night side from orbit under two slowly drifting layers of stars (still with reduced motion).
- Easier reading in every theme: stronger secondary text, darker buttons in Aurora and Dawn, lighter frames in Comic, red only for what waits for you in Poster; clipped text fades out cleanly on any background.

**Settings**
- Usage says its sum is the board's own ("The board in all"): your working sessions are not counted there.

**Fixes**
- The − / + buttons could stay hidden after Fill until the page was switched to the list and back.
- The cards button kept the icon of the last card size; it is one grid now.
- Tasks found by a search could stay under the sessions after the search was cleared, if it was cleared while they were still loading.

## 0.3 — 2026-12-07

The page is now made of panes you arrange yourself, with a new one for the sessions that wait for you, and closing a session leaves a note on what it did.

**Panes**
- The page has four panes: **Your turn**, **Radar**, **Claude sessions** and **Recaps** (the sessions feed is renamed). The new default: Your turn and the Radar on the left, the sessions in the middle, the recaps on the right.
- Show or hide each one from the Panes menu; `\` hides all but the sessions.
- Move a pane by its title: onto another pane, or to a column's edge for a new column. "Reset the layout" puts them back.
- Handles between the columns and between the panes of a column, seen under the pointer, share the room of the two beside them; a double click gives back their own sizes.
- The view buttons (huge, big, small, list, fill, map) moved to the sessions' title row; in a narrow column they fold into one button.

**Your turn**
- The sessions that wait for you, each with its question (or why it waits: its PR, a question, a mail) and how long it waits; a click goes there. "N waiting for you" opens the same list.

**Sessions**
- Closing a session offers a note on what the whole session did (the task, the results, what is left), written by the cheap model in the board's language. It shows in the archive, in search, and in the next session for the same task. While it is written the dialog says so; "Write it myself" skips it.
- A working card with no words of Claude yet shows your last prompt instead of an empty band.
- Recap lines stay one line each, cut with "…"; the whole line is in its tip.

**Radar**
- A pull request a session works on comes back to the top when it gets news (a comment, a failed build) after the session's last recap: the session has not seen it yet.

**Settings**
- Settings → Usage shows what the board's own model calls cost (recaps, notes on closing, the Radar's check, list queries, handing over), today and for 7 days, in tokens and at API prices, with a link to where each is turned off.

**Updates**
- An open page loads anew by itself when the board restarts on a new version.

**Fixes**
- Clicking several times while the board lags no longer starts several identical sessions.
- Undoing a settings change could undo the change next to it when both were made in the same instant.
- After setup, Claude names only what the Radar really shows.
- Help texts in Settings described an older Radar; they now say what the page does.

## 0.2 — 2026-12-06

The first release of MY CENTER: one page for everything your Claude Code sessions, and your work, need from you.

Then start a new Claude Code session and open http://127.0.0.1:7777. To look first without connecting anything: `python3 bin/demo.py` in a clone.

**Sessions**
- Every live Claude Code session as a card (iTerm2, Terminal, tmux or the Claude app): waiting for you, working, or done, with a three-line recap of where it is (the task, what was done, what is next).
- A working card shows the step that runs and Claude's latest words; a waiting card shows the question with the options before it.
- Each card ends with what the session works on: its issues, pull requests (newest first), builds; with nothing going on, what it finished lately.
- Views: huge, big, small, list, fill the screen, and a map of how sessions share issues and pull requests.
- The archive of past sessions, searchable; one search box narrows the cards, the Radar and the sessions feed together.

**Radar**
- What needs you, in one timeline: PRs to review, your PRs that wait for you, questions in Jira, GitHub, Slack and Linear, mail to you, today's meetings.
- A click hands the task to the session that owns it (the one started for the issue or named after it, not the latest one that touched it); the row's tip says where it goes first. A failed send can be sent again; "queued" is said as queued, and the page says when the text went in.
- A filter left on says so; something waiting long is never hidden behind "nothing waits".

**Setup**
- `/mycenter:onboard`: Claude looks at this computer and your past sessions and connects your sources, starting from what you want to see in Radar. Passwords stay in the keychain.
- Or ⚙ Settings by hand. After a change of the sources the board says what it gave ("Radar: Review 3 · My PRs 1").
- The page opens at once, even on a first start with a long history.

**Updates**
- The board tells when a newer version is installed and can restart on it ("Restart now"); Settings shows the version and whether auto-update is on.

**Privacy**
- The board runs on your computer only. Two features ask a cheap Claude model through your own Claude Code (the Radar's check and the recaps); both can be turned off.
