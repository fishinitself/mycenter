# Rules

What the board decides, written once for every source. Each rule has an ID that a test cites, or it is listed in
`tests/test_spec.py` (`NOT_COVERED`) with why it has no test yet; `test_spec` fails on a rule with neither and on a
reference to a rule that does not exist. What works for one agent is checked for each (AG-7, `tests/test_matrix.py`). Scenarios (Given / When / Then) are given where the behaviour needs examples. A source may not do what a rule does not allow, and a rule a source cannot follow is
listed under **Gaps** until it is fixed or the rule changes.

This file grows piece by piece. Written so far: the model, the architecture, sessions, taking into work, sources, conversations, pull requests, builds, configuration, versions and releases, mail, session cards, the Radar, recaps, the panes, security and privacy, the demo board. Session cards say what a card holds and does; how the page draws it is not part of it.

## Model

### Objects and sessions

- **Session:** a Claude Code session, live (running now) or closed.
- **Object:** one thing from a source: a pull request, an issue, a mail, a meeting, a Slack thread, a build. Its
  identity is its connection and key (`github:org/repo#560`, `jira@jira.example.com:PROJ-123`): two Jiras may have
  the same key. It has a title, a link, a state in the source's own
  terms, its conversations, and its news.
- **Conversation:** one place where people talk and an answer is expected: a thread on a line of code, a general
  comment of a pull request with its replies, a review summary, a Jira comment, a Slack thread, a mail.
- **Last word:** the newest message of a conversation.
- **Mine:** done or written by the board's user (the account the source reports for the configured login).
- **Bot:** an app account (GitHub's `Bot` type) or a login matching `bot_patterns`.
- **Ack:** a message matching `ack_patterns` ("thanks", "ok", "done"...): it closes the conversation.

M-0. **One model, many views** (#539).

- A session, an object and its links each have one model; the Board, the map, Your turn, the Radar, Recaps, search, dialogs and the sessions' tools are views of it.
- A view chooses what to show and how, never what a thing is: its name, its task, its state and whose turn it is are decided once, in the model, and every view shows the same answer.
- A change the user makes (a name, a link, a "seen") changes the model, so every view follows it at once.
- A test keeps each view from computing these on its own.

M-0a. **One word for one state** (#542, #597, #602, #616).

- A live session is in one of six states (#601), and each has one word wherever it shows (the Board's status, the map's branches in this order, the header's counts and filter): **waiting for you**, **working**, **waiting on a process** (M-0b), **waiting on others** (M-0c), **idle**, **snoozed** (M-9).
- A branch is a status: one state is one word, one branch and one count, and nothing else takes the status's place.
- What kind of wait for me (a permission, a pull request, a mail), an offer (💡, of an idle session), what it waits on are details: the row's detail line, the tip and a sign, never the word; which tool a working session runs is not shown (#616).
- The words are the same in every view of one language (ru: ждёт тебя, работает, ждёт процесс, ждёт других, свободна, отложена); the header counts the waiting and the snoozed ones only when there are some; the map and the Board are two views of the same states: a session has the same word, the same sign (a clock, two people, a bulb for an offer) and the same words in its tip in both, and on its card (#602); "Your turn" is the pane's name, "done" is for objects (a merged pull request, a closed task), never a session.

M-0d. **An object is what the model says** (#626, epic #627).

- Every object the board gives (a list's item, a feed's, the Radar's) carries its type: a pull request, an issue, a mail, a chat, a build, a meeting or an item, from its source and its address, never from its fields; a task key a pull request names in its title is a relation of it, never what it is.
- A row's open word ("Open the PR", "Open the issue", "Open in Teams") and its links to related tasks ("Open the task ABC-12", where the key's address is known) come from the type, the same in every view.

M-0e. **What waits for me is the server's answer** (epic #627 B, C).

- Whether an object (a pull request, a mail, a list's or a feed's item) waits for me is decided once, on the server (`needs_me`: the user's rule, else the board's rule for its kind, RAD-2, RAD-4), and every view takes it: the Radar's urgent rows and their first button, Your turn, a card's tree marks, the map's "Waiting for you" (CARD-43) and the counts.
- A view never reads it again from an object's role, category, group or urgency.
- A session's lane is the one Your turn and the Board have, Recaps included.

M-0f. **One since, one age** (epic #627 D, E).

- Since when a session is in its state is one answer for the Board, its card, the map and Your turn: a working one since its turn began; one that waits for me for an object (a pull request, a question, a mail) since that object came; else since its last words or its state's start, whichever is later.
- Every age, the Radar's rows included, is written one way (PANE-17).

M-0g. **A recap is current or not, once** (epic #627 F).

- Whether a session's recap is current is one answer for Your turn's question, its card, Recaps and the Radar's menu: the session is not working, and the recap read its last words (its cutoff; else it came after them) and nothing was said or asked since.
- A recap that is not current words no question and no next step anywhere; the card shows it faded, with its age.

M-0h. **Why it waits for me, in one wording** (epic #627 G).

- Why a session waits for me (a permission and its tool, a pull request, a question on a list, a mail) is worded once, as the Board's row says it ("Permission: Bash", "PR: #5: threads: 1"), in Your turn, the Board, the card and the map; the status word ("Waiting for you") is the state's, never repeated in the reason.
- A session's own question is its words, as TURN-17 and TURN-18 say.

M-0i. **A pull request's one name** (epic #627 H).

- A pull request is named one way everywhere: "repo#12" (GitLab "repo!12"), short "#12" / "!12" where its repository is said beside it; from the board's record, a tree's node or its address.
- The Radar's key, Your turn's reason, a card's tree and line and the map all name it so.

M-0j. **A build's state, once** (epic #627 K).

- A build is running, passed or failed by one rule, for a chain's record (finished, successful or not) and the CI layer's words (queued, running, passed, failed, canceled): the card's line and tree, the pipeline, the map's parts and their meanings (CARD-43) all show it so.

M-0k. **Working is the lane** (epic #627 L).

- Whether a session works is its lane, the server's one answer (busy): the page's pace, the queued-ask toast, the Radar's "waits on", the properties window and the close action all read it, never the process's raw status.

M-0l. **What can be done is the agent's caps** (epic #627 N).

- Whether a closed session can be resumed, forked or closed is its agent's caps (AG-3), on the archive's cards and in Search alike, never a guess from the agent's name.

M-0m. **A node's look, once** (epic #627 I).

- A tree's node (a task, a branch, a pull request, a mail, a build) has one icon, one label (a pull request by its one name, M-0i) and one place it opens, the same in a card's line and tree and on the map.

M-0n. **Finished, once** (epic #627 J).

- Whether an object is finished (an issue closed, a pull request merged, closed or declined) is decided on the server, which marks every finished node of a session's tree; a card's tree and the map show what it says and never read a pull request's state again.

M-0o. **What can be done with it, once** (epic #627 M).

- What a row offers for its object is decided with its type (M-0d), the same in the Radar, the lists, the task picker and the map: an issue of the tracker the issue dialog sets up gets a session set up there and can be handed to a session; a failed build, Fix it; a Teams chat the board can write to, Reply.
- No view decides it from a feed's name or a source's.

M-0b. **Waiting on a process** (#581, #597).

- A session at rest whose own work goes on says so: **waiting on a process** (ru: ждёт процесс), with what it waits for in its own words, never the board's guess.
- It is a state of its own (M-0a), not my turn, and not idle: the same verb as "waiting for you", another object.
- An object in its card that waits for me makes it my turn, as it does an idle one's (M-8).
- It waits while: a background task it started has not ended (the task's description from its transcript; only while Claude Code says its shells run, and not one older than 3 hours, which the card's alert calls forgotten; with no description, the shell's command); or a wake-up it scheduled has not come (its reason); or its answer is marked ⏳, a process (the mark's words).
- Its answer's mark comes first (#656, the user's choice: the agent writes it knowing the task it started; the task is how it waits, the mark what for): 👉 is my turn, 💡 and ✅ idle, ⏳ waiting on a process in the mark's words, 👥 waiting on others (M-0c); a task or a wake-up counts only when the answer has no mark.
- The instruction says so to the agent: a review it polls in the background is 👥, a build it watches ⏳ (TURN-11).
- A session that only wrote "waiting for CI" without a mark or a task is idle: nothing says its work goes on.
- Every view shows it: the Board's status, a card's state line, the header's count, and on the map its own branch, a clock on the leaf with what it waits for in its tip (#591).

M-0c. **Waiting on others** (#601).

- A session whose answer is marked 👥 waits for another person: a review, a colleague's or a customer's answer.
- It says **waiting on others** (ru: ждёт других), with whom and what in the mark's words; it is a state of its own (M-0a), not my turn ("waiting for you" is me, "waiting on others" anyone else), and an object in its card that waits for me makes it my turn (M-8).
- The mark comes before a background task (M-0b, #656): a review it polls in the background is still waiting on others.
- The map's leaf has two people, the words in its tip.

### Links between sessions and objects

Sessions and objects are linked many to many: a session works on several objects (an issue, its pull request, a mail
about it), and an object can be in several sessions (written in one, reviewed in another). A link has a kind:

- **works on:** the session was started for the object, is on its branch, created its pull request, created or changed
  the issue in its tracker (a write: create, edit, comment, transition), or the user linked them (on the board, or
  "make it its own" in a task's menu); the object's key in the session's name or branch counts too, and so does a
  first prompt that starts with it (its first word is the key or a link to the object: "ABC-1: fix it", not "like in
  ABC-1, fix it").
- **mentions:** the object's link or key only appears in the session's conversation.

M-1. A session that works on an object carries the object: its card shows the object (the Radar shows it too, marked with the session: RAD-7 "In work").

- Not an object that is only information (the verdicts `fyi`, `robot`, `noise`; a flagged one is not): it stays where its turn puts it.
- The user's rules decide over that: "me" carries it, "hide" or "fyi" does not (`turn.carried`).

M-2. A mention does not carry the object: it stays where its turn puts it, and the mention is shown as a hint.

M-3. When no live session works on the object any more, the object is placed by its own turn again, like any object without a session; the link stays as history, so the session can be resumed from the object.

- It is carried by the first of its sessions that is live and not quiet (M-11), best first (W-1): a quiet one ahead does not take it back to its own turn while another live one works on it (#494).

M-11. A live session silent for `quiet_days` (3; 0 = never) or more does not carry its objects either: they are placed by their own turn again, and the session is offered with them, marked with how long it is quiet.

- The link stays; the session carries them again once it speaks.

### The turn

Every object at every moment has a **turn**: whose next step it is.

| Turn | Meaning | Examples |
|------|---------|----------|
| **mine** | I have to act | a red check or gate on my pull request; a question to me; changes requested; a meeting about to start |
| **machine** | nobody has to act, a machine is working | checks running; a session busy with a tool |
| **others** | someone else has to act | my pull request waits for review; I answered and wait for a reply |
| **nobody** | no step is expected | merged, closed, done; for information |

"Waits for me" in the rules below means: the turn is mine. The turn always comes with its **reasons**, named
("unanswered threads: 1 (alice)", "build failed: sonar").

M-4. The turn is computed, not kept: from the source's facts, the time, the board's rules, the user's rules, and the user's own actions (seen, snoozed).

- The same inputs always give the same turn and reasons.

M-5. Time alone can change the turn: a meeting becomes mine minutes before it starts, with no news from the source.

- `calendar.remind_minutes` 0 is at its start; only a missing value is 10 (#828).
- One calendar's meetings are never merged; another calendar's copy of one is dropped only when no organizer or join link tells them apart (#828).

M-6. The order of the decision is the same everywhere: the platform's facts first (checks, reviews, merge state), then the board's rules in this file, then the user's rules (`attention`, a list's rules).

- The user's rules have the last word on where an object goes, but they do not change its facts or reasons.

### News

**News** is what changed in an object since I last looked at it: the events (SRC-6) since then, such as a new comment,
a new commit, a status change. It is computed by comparing with what the board remembered, and it is apart from the turn: an object can be my turn with no
news, or have news and be nobody's turn.

M-7. An object has news until I open it on the board, or until the source reports that I saw it (where it can).

### A session's attention

A session's own turn comes from Claude Code: **mine** when it asks a question or waits for a permission, **machine**
while it works, **nobody** when it is done.

M-8. A session's turn is mine when its own turn is mine or the turn of an object it works on is mine; its reasons are both, the object's named with the object ("PR #560: unanswered threads: 1 (alice)"; one that waits only to be merged says so: "#304: Ready to merge (Approved: Philip)", never an empty reason, #363; a merge check on failed builds is a failed build, #366).

- A recap decides nothing (TURN-8, #457): it neither puts a session in my turn nor keeps an object's turn from making it mine.
- The session's own mark does (TURN-18, #455): ⏳, ✅ or 💡 after an object's last news keeps that object from making it mine (REC-6).
- Since when it waits is the primary reason's time: an object's news, not the session's quiet (TURN-1).
- An object Seen, or put off with its own Later, does not make it wait (TURN-5); a snoozed session is out of my turn with its objects too, which keep their Radar place (M-9).

### Seen, later, and links by hand

The user's own actions are inputs of the turn (M-4) and of the links:

M-9. **Seen** hides an item from the Radar and the session cards until it changes (its signature: new news, a new state); a "seen" older than 30 days is forgotten.

- **Later** takes a session's turn off (it shows as done, marked snoozed) until the time chosen, or until Claude says something new after it was set, whichever is first.
- What the user marks is kept as exactly as it is compared: an item's id and signature whole (Seen, Later; past a size refused, never cut), a snooze's time to the millisecond (#828).

M-10. The user links a session to an issue key by hand (works on, M-1) and unlinks it; a key the session only mentions is hidden from its card instead, until the user shows all of them again.

- A link by hand is kept by the board, not computed, so it holds when the key is nowhere in the session.

### Your turn: one decision (#395)

M-8, M-9, REC-6 and REC-7 say it for each kind of reason; these rules say it as one decision per live session, made
from facts; a model's recap only words it (#395). A corpus of cases (`tests/turn_cases.json`) checks it through the
agents' own readers, the server, the Radar and the page; since #459 the code meets every case (no known gaps, G49
closed), and a case it fails is a new gap.

TURN-1. Each live session has one decision: its lane (mine, machine's, nobody's), its reasons (all of them), the primary one, since when it waits (the primary reason's time), whether it is snoozed, and the action it names (an object's kind, reference and revision: a new revision is a new action, which Hand over may give the session again).

- The same decision is the card, the counts, Your turn, the Radar, `what_waits_for_me` and `board_explain` (#395 phase 4).

TURN-2. The session's own reasons, strongest first: the runtime says it waits (a permission, an answer; an unknown status shows as one); it works (busy wins over a tool call left open; Codex's idle thread has none, #290); a tool call left open while idle is a permission; the mark of its completed current turn (TURN-11..TURN-15): 👉 says it waits for me, 💡, ✅ and ⏳ that it does not; with no mark, the end of that turn's final answer asks something (TURN-6); with no final answer of this turn, nothing.

TURN-3. An object's reasons: a pull request, a list's item or a mail of its card that waits for me (M-8), each with its own time and revision.

- Seen (M-9) handles it until its revision changes.
- No recap holds it back, and no recap's time says the session saw it: only a take-over the session declares, naming the object and its revision, hands it to the session.

TURN-4. The primary reason is the session's own, then a pull request, a list's item, a mail.

- The session counts once; when its question is answered, the next reason (an object still waiting) comes up.

TURN-5. Later (M-9) applies after all the reasons are found: the decision is snoozed and keeps them (the card says snoozed; Your turn does not show it), until its time or the session's new words.

- An object of a snoozed session that waits for me stays on the Radar's top (#87).
- Later on an object itself (RAD-7) puts off that object alone, until its time or its next revision: meanwhile it is no reason, on the card or on the Radar.

TURN-6. The end of a message asks something when a question mark ends a sentence in its last paragraph (followed by a space or the end, not inside a URL or a word): the plain, the full-width and the Arabic one, and the Greek one (U+037E, or ";" at the end after Greek text).

- One rule for the server and the page.
- A request with no question mark and no mark ("Please select a region.") is a miss the corpus counts; an offer phrased as a question counts as a question unless its mark says offer (💡).
- Exact output (TURN-16) asks nothing.

TURN-7. The card's words come from the primary reason: the permission's tool, the text after 👉 (TURN-11), the object's reason; a recap's words only when the recap was made from the session's words up to its last ones (its cutoff is the time of the last words it read, or the same turn) and the primary reason is the session's question.

- When the recap arrived does not tell: a slow recap of question A can arrive after the session asked B.

TURN-8. **Recap independence.**

- With the session's facts, the objects, my actions and the time fixed, adding, removing, delaying or changing a recap changes neither the lane, nor the primary reason, nor the action, nor since when it waits, nor an object's place on the Radar.

TURN-9. **Reachability.**

- Every object that waits for my action is in Your turn (as a session's action) or on the Radar's top, its tail "Waiting long" included.
- An object waits for my action when it needs me and its kind is on the Radar (RAD-13), it is not Seen at its revision (M-9), not put off by its own Later (RAD-7, TURN-5), not a review others are on or asked of a team ("Others review", RAD-2: not mine to take), not handed at its revision to a session that declared taking it over (TURN-3), and not held by the mark of the session it is the object of: ⏳, ✅ or 💡 written after its last news (TURN-18, #455; it is in "In work", REC-7).
- A snooze takes a session out of Your turn, not its objects off the Radar's top.
- It holds with any recap (TURN-8): the page's decision and the Radar are checked together, for each variant of a case.

TURN-10. The corpus: each case is a session's raw events (through the agent's own reader: Claude's transcript, Codex's rollout and its daemon's status), the runtime state, the objects (with their events and revisions), my actions (Seen, Later, snooze), a recap, and what each stage gives today and is to give: the server, the real Radar, the page's decision and the words its Your turn row shows.

- Today is checked exactly; each field where it is not the target is a listed gap, and so is each place where a recap moves the decision (TURN-8) or an object is lost (TURN-9).
- The targets are checked on their own: complete, reachable, naming the object's revision as it is, and the same where the facts are.
- A new miss of Your turn is a new case before its fix.
- Marks (TURN-11..TURN-18) are events of the agent's own records: the instruction (Claude's SessionStart context), the marked answer, the Stop hook's repair request.

#### The turn's mark (#401, the plan in #395)

The session says itself whether its turn waits for me, in the answer, where I read it too; guessing from the text
(TURN-6) stays the fallback. Since the switch (TURN-18, #453) the board decides by the mark.

TURN-11. **The mark.**

- An answer ends with its mark: its last paragraph starts with one of four, then a space and the words. 👉: a decision or an action of mine is outstanding and blocks the work asked for; the words state it ("👉 Merge #400 now or wait for the review?"). 💡: the work is done, a next step is offered, and silence is fine. ✅: done. ⏳: it waits for a process (a build, a pipeline, a deploy, a run); 👥: for another person (#601) (with something of mine outstanding too, 👉).
- The mark says what the work waits for, not how the agent watches it: a review it polls in the background is 👥 (#656, instruction version 3).
- The words are in the conversation's language; the board reads the mark alone, never a word.
- Nothing hides it: the mark is part of the answer.
- The instruction gives the four meanings, the place and the exemptions (TURN-16).

TURN-12. **Where a mark counts.**

- Only in a session the instruction reached: Claude's transcript holds the plugin's SessionStart hook context with the protocol's token, `mycenter-marks/<version>` (`hooks/marks.py`, at every start: new, resume, clear, compact; #407), which notes the session: the Stop hook asks only sessions it told.
- Codex takes a SessionStart hook's `additionalContext` too (its binary has the output type); the reader takes the token from any message that is not the assistant's (the record is to be seen in a live Codex session before #395 step 4).
- Elsewhere (an old answer, an uninstructed session) a paragraph that starts like a mark is plain text, and TURN-6 reads it.
- A mark is the model's word: it never allows an action, handles an object or takes one over (TURN-3).

TURN-12a. **A changed instruction reaches the open sessions** (#607).

- The token carries the instruction's version; the board notes which version each session was told.
- A session told an older one (or none: open when the plugin came) gets the current one once, as context with the user's next prompt (`hooks/prompt.py`, UserPromptSubmit), saying it replaces the earlier one; then nothing more until the instruction changes again.
- Any version counts as told (TURN-12).

TURN-12b. **The board's words, for hooks of any version** (#665).

- A session's process keeps the hooks of the plugin it started with, even through a compaction or a resume in it; the running board is the newest code.
- So the hooks ask the board: the SessionStart and UserPromptSubmit hooks take the instruction, its version and the refresh from it, and the Stop hook has the board read the turn's mark (with the instruction it gave) and takes its request for a repair.
- Only when the board does not answer do they use their own copy.
- A session started before this keeps the instruction it was told until it is opened again (Close all, Switch on).

TURN-13. **The parser.**

- One function, for the hooks and every reader, on the answer as written: its text blocks joined, before any clipping, entity decoding or Markdown rendering.
- The mark is the first character of the last non-empty paragraph (CRLF, trailing spaces and blank lines aside; leading bidi controls U+200E, U+200F, U+061C, U+2066..U+2069 skipped; logical order, so right-to-left text too), then horizontal space and words.
- One variation selector (U+FE0E, U+FE0F) may follow any mark, and one skin tone (U+1F3FB..U+1F3FF) 👉; any other modifier or a ZWJ sequence is no mark.
- A paragraph with another mark at the start of one of its lines, or whose words are empty, has none; nothing is looked for in an earlier paragraph.
- The table is the parser's test (`tests/test_marks.py`): an answer as written (`\n` a line break, `\r` a carriage return), its mark (none, or exact: exact output, TURN-16, which has neither a mark nor a question) and its words.

| Answer | Mark | Words |
|---|---|---|
| `👉 Merge now?` | 👉 | `Merge now?` |
| `👉 **Choose a region**` | 👉 | `**Choose a region**` |
| `👉️ Merge now?` | 👉 | `Merge now?` |
| `👉🏽 Merge now?` | 👉 | `Merge now?` |
| `💡 Want benchmarks?` | 💡 | `Want benchmarks?` |
| `✅ Done.` | ✅ | `Done.` |
| `✅︎ Done.` | ✅ | `Done.` |
| `⏳ Waiting for CI.` | ⏳ | `Waiting for CI.` |
| `Fixed.\n\n👉 Merge now\nor wait?` | 👉 | `Merge now\nor wait?` |
| `## Status\n\n👉 Merge now?` | 👉 | `Merge now?` |
| `Done.\r\n\r\n👉 Merge now?  \r\n\r\n` | 👉 | `Merge now?` |
| `‏👉 לאשר?` | 👉 | `לאשר?` |
| `👉` | none |  |
| `👉   ` | none |  |
| `💡🏽 More?` | none |  |
| `👉‍🔥 Choose` | none |  |
| `👉🏽🏽 Choose` | none |  |
| `👉️️ Choose` | none |  |
| `👉Choose` | none |  |
| `- 👉 Choose` | none |  |
| `**👉 Choose**` | none |  |
| `## 👉 Choose` | none |  |
| `> 👉 Choose` | none |  |
| `    👉 Choose` | none |  |
| `&#128073; Choose` | none |  |
| `👉 Merge?\n✅ Tests pass` | none |  |
| `👉 Merge?\n\nThanks.` | none |  |
| `Intro.\n\n~~~\n👉 Choose` | none |  |
| `~~~\n👉 Choose\n\n👉 Again\n~~~` | exact |  |
| `{"region": "eu-west-1", "note": "Retry? Ask again."}` | exact |  |

TURN-14. **Which turn it marks** (never a search backwards).

- A reader keeps two things apart: the last words shown, which outlive a new prompt, and the current turn's candidate, its final answer with its mark, which does not.
- Claude: a genuine prompt of the main session opens a turn and drops the candidate; one assistant message's text blocks make one answer, and thinking is none; a later assistant message replaces the candidate, marked or not; a tool call after it drops it; an interruption, a failure (StopFailure) or an abandoned turn drops it; sidechains, subagents, tool results, hook and synthetic records and compaction summaries are no answer; a rewind or a resume follows the live branch.
- Codex: `task_started` opens the turn and drops the candidate; an assistant final message (not commentary) is the candidate; a call drops it; `task_complete`'s non-empty `last_agent_message` for the same turn is it; `turn_aborted`, a failed completion or new input drops it; bound by thread and turn ids where the rollout has them; child threads and messages between agents are none.
- A reader keeps its state between reads (reading in pieces gives what a full replay gives); a file's tail that cannot rebuild the turn gives no candidate.
- With no candidate there is no textual reason: an answered question never comes back.

TURN-15. **The repair.**

- When a turn of an instructed session ends without a mark and is not exempt (TURN-16), the Stop hook blocks the stop once (`stop_hook_active`) with a reason that starts `MY CENTER mark:` and asks for one marked paragraph and nothing else, no tools.
- Claude records it as a Stop `hook_blocking_error` with that reason: that is how the reader knows the next answer is a repair.
- Codex keeps the continuation as a hook prompt; the reader takes a user message that holds the prefix for the request, which is no prompt of mine (not the dialogue, not the last prompt; to be seen in a live Codex session before #395 step 4).
- A repair is never the session's last words: the answer it marks keeps them, with their time.
- A repair with a mark and words gives the turn its mark and the words of 👉; the turn's answer and its time stay the original's (since, TURN-1).
- A bare or malformed repair: TURN-6 on the original answer.
- A queued message from the board (the same hook gives it first, "The user sent this from MY CENTER…"), any user input or any tool work between them is a new turn, not a repair.
- One retry a turn: a queue-driven continuation uses it.

TURN-16. **Exemptions.**

- No instruction and no repair in subagents and sidechains, in the board's own helper runs (they load no plugin, SEC-16), in other headless runs (Claude Code's `sdk-…` entry points, a hook under `codex exec`), and in a turn asked for exact output (JSON, a patch, a literal, no emoji, a machine format) as far as the run tells; where it cannot tell, the hook does not ask.
- Exact output is data: an answer that parses as JSON or is one code block has neither a mark nor a question (a JSON string's "?" asks nothing).

TURN-17. **Showing it.**

- Marked prose is the session's words as written: the dialogue, history and search keep it (the hook's request is not dialogue; a repair is no second hit).
- Now and Your turn show the server's primary reason, passed from the server as data: for 👉 its words, for a permission the tool, for an object its reason; a ✅ repair never replaces the answer it marks.
- The words keep identifiers (`#400`, `eu_west`) and are cut at grapheme boundaries.
- A 💡 is shown and not counted (#455): the session stays idle (its status, M-0a, #616), with a bulb, the offer's words in its detail line and its tip ("Offers: …"); it is not in Your turn.
- A recap reads the prose of the turn it is made of; it neither copies a mark into its own answer nor takes an old mark for the current state.

TURN-19. **The question readable** (#541).

- A row of Your turn shows the session's question on up to two lines, the rest in its tip, and what is asked first: when the words hold a sentence ending with "?" after others, the last such sentence leads and the reasoning follows ("Which one do you want? I lean to 2, since…").
- Words are never changed, only their order.

TURN-18. **The switch.**

- The server decides by the current turn's mark (#395 step 4, #453): after the runtime's facts (busy, a permission, a question on screen), 👉 puts the session in Your turn with its words as the question (TURN-17), and 💡, ✅ and ⏳ keep it out, whatever the text ends with; a recap does not overrule a mark.
- With no mark (no candidate, an uninstructed session, an unmarked answer, a bare repair) TURN-6 reads the text.
- The server passes the mark to the page as the entry's `turn_mark` {mark, words, since}.
- The Stop hook counts each stop once in `marks-stats.json` in the data directory, by agent and host (#407): marked, asked (no mark: the repair asked for), exact, no answer, queued, repaired, repair failed; a session whose hooks are not trusted is never counted, so coverage is these against the sessions on the board.
- To count still: aborted turns (apart from a model's omission), a retry's latency and tokens.
- Totals only, no text, prompt, path or session id.
- A hand-labelled sample of marked and unmarked turns gives the false alarms and the misses.
- The switch needs no exact output damaged in the suite, miss and alert rates the user accepts, and TURN-8 and TURN-9 passing: the page's raising by recap and the recaps' holds (REC-6, REC-7) go in one step.

### A session and its attributes

A board session is first of all a Claude Code session. Its attributes are of two owners:

- **Claude's:** the working directory, the model, the effort, the permission mode, the name.
- **The board's:** the color, and the objects it works on or mentions (the links).

S-1. The board sets Claude's attributes when it creates or resumes a session; after that Claude owns them (the user may `/model` or `/rename` inside), and the board reads them from Claude instead of keeping a copy.

S-2. Where the session opens decides what can be set: in a terminal (iTerm2, Terminal, tmux) all of them; in the Claude app not the model, the effort, the permission mode or the color, and the name only when the session starts without a task text (it is sent as `/rename`).

- The attributes are what the board asks for.

S-3. The color is the board's choice, sent as `/color`; the terminal tab gets the same color.

- A session for an object prefers the color its task already has, else a color no live session uses.
- A session with no color of its own (Codex has no `/color`) shows one picked from its id, the same each time, so its card's edge is never empty (#437).

S-22. **A session's one name and one task** (M-0, #539, #628).

- Its **name**: its agent's name or title (cleaned when it is a file or a picture), else its goal (MCP-9), else its first words, else its id; first words are not a name: an agent's name that is only the start of the first request gives way to the goal.
- Its **headline**, the same in every view: **name [task key, unless the name holds it] [goal, unless the name holds it]**; where room is short the goal is cut first, then the key, never the name; short places (toasts, chips, dialogs, "→ session") show name [key]; the project is in the tip.
- Its **task**: the key it took (take_key), else the key its name begins with, among its own tasks, else its own task with a branch, else its first own task; a mention never.
- The Board's identity, the map's leaf, Your turn, the Radar's "→ session", Recaps, search, the archive and every dialog and toast show these two (no name is pinned in the browser, #653: Rename sets it everywhere).

S-10. Before typing into a session the board empties its input box, so a command, a task or `/exit` is not glued to what is there.

- Mostly that is Claude's grey suggestion, which the screen's plain text cannot tell from typed text; text the user typed and did not send is erased too.
- It types into one tab one line at a time, and `/exit` into a session once: a second close of it in the next 30 seconds (a double click) types nothing.

### Creating a session

A session is created empty or for objects, with a task (W-1 step 3, a handover W-7, the Tasks window).

Where a session works, one of two:

- **My project:** a folder of the user's own under `roots`, a repository's clone or a plain folder. The board does not
  change it.
- **A place:** a folder the board makes for a piece of work under `workspace.worktree_root` (by default `~/worktrees`), with a name.
  It holds what the work needs: worktrees of the user's repositories, clones of repositories the user does not have,
  files, or nothing. It lives until it is removed.

S-4. A session works in one of the user's projects or in a place; the user chooses, the board proposes.

- For a session started from an object the board proposes what the object's facts point to: the repository of its pull request, where its earlier sessions worked, its component, the last choice for its key's prefix (one memory per prefix, shown and editable in Settings → Where to work).
- For a session without an object it proposes a new place.

S-5. In my project the board changes nothing: no worktree, no branch, no checkout, no fetch.

- The session starts on the branch the folder is on and makes a branch itself only when asked.
- When a live session already works in that folder, the board says so and proposes a place instead.

S-6. Everything new is made only in a place: worktrees of the user's repositories (on a branch named after the task's key, or detached), clones, files.

- A place may hold several repositories, so a piece of work over several repositories has one place.
- A folder already there is reused only when it is this clone's and on the task's branch (the one asked for, else the template's), a folder that is itself a repository too; else the user is told and nothing is switched (#849).
- Every way a session starts goes through that check: a new session for an issue takes the clone its facts point to also when the task's folder is itself a repository; the template is the one of the host the caller knows, else of the clone's remote (a Linear task's GitHub clone follows branch.github), for the folder there and a new one alike (#855).

S-7. The model and the effort come from the settings (`new_session`), unless the group of the task sets its own; the user can change them before the session starts.

- The permission mode comes from the settings too; a resumed session keeps its own.

S-8. The name is given, or made from the object (its key and title).

S-9. The objects for the context come from the board's sources (their lists, the Tasks groups), from the object at hand (its button), or from the parent session (a handover).

- The new session works on every one of them (M-1, W-5).

S-11. A place made for a task is named after the task's key; a new session for that task finds the place and works in it too.

- A place made without a task is named after the session and the date, and a task can be linked to it later; the place stays where it is.

S-12. The user removes a place, from its sessions' card (a closed session's, in the Archive: a live one works in it, #493) or the list of places: never while a live session works in it, and not with work that would be lost (changes not committed, commits not pushed) unless the user confirms after seeing them.

- Removing a worktree removes it from its repository too.
- What would be lost counts every untracked file, whatever git's `status.showUntrackedFiles` says, and the ignored ones that are one's own work (`.env`, local databases); while an agent does not answer, a session of it may work in the place, and removing it asks first (#847).
- A working copy that is a clone of its own (its `.git` a folder, not a worktree's file) is something to lose: its branches, stashes and history go with it; the board makes only worktrees, so housekeeping never removes such a place and a removal by hand asks first, also for a place registered before adopted folders were marked (#857).

S-13. Housekeeping: a place nobody has worked in for a week (no session in it, no file changed; the days are a setting, `workspace.housekeeping_days`, 0 = off) is removed by the board when there is nothing to lose.

- A place with something to lose (changes not committed, commits not pushed) is never removed by the board: it is shown to the user with what would be lost.
- Each removal is kept in the board's history.
- Closing a session never removes its place: the power switch closes every session, and a closed session is often resumed.
- While an agent does not answer, housekeeping removes no place and says why; who works where is read again just before each removal (#847).
- That last look asks the agents themselves, not a copy kept for a few seconds: a terminal started in the place since the first look keeps it (#857).
- A folder the board found under the task's name, not made by it, is never removed by housekeeping (#849).

S-10a. **What became of a queued task is said, never guessed** (#609, #693).

- What became of a text queued for a session is its assignment's state (ASG-2, ASG-4): typed in, cleared by the user, or not delivered (the session went away first, S-15), and the page says that one ("Typed into …", "… queue was cleared: the task was not sent", "Not delivered …").
- An empty queue alone says nothing: the user may have cleared it.

S-10b. **Every queued task is watched to its end** (#686, #693): by its assignment (ASG-4), a session that went away included; a row handed over whose task is then cleared or not delivered is handed over no more (ASG-6).

S-15. A task queued for a session's tab that did not go in before the session went away is not typed into it later on its own: the session may be resumed for other work.

- Once the session has been gone a while, its queued tasks (not its slash commands, which are safe to apply when it comes back) move aside: its card shows them, in the archive and once it is live again, and each can be sent (into it if it lives, else it is resumed with it), copied (to give it to another session) or dropped.
- A session missing from a list that is not whole (its agent did not answer, or cut the list at its budget, AG-10) is not known gone: nothing moves, and its time starts again once the list is whole; one whose agent the board does not know waits the same while any agent's list is not whole (#857).

S-16. One click starts one session.

- The same start (the same folder, first prompt, name, or the same session resumed) asked again within 30 seconds, by more clicks, a page that lags or another tab, starts nothing: it gives the session the first one started.
- On the page, a Radar row that is resuming a session takes no more clicks until it is done (a row never starts a new session on a click: RAD-11g).

S-17. Closing a session offers a note for later on what the whole session did, not only its last step: the recaps' model writes it as the dialog opens, in the board's language, from the session's task, its recaps in time and the end of its conversation: the task, what was done (a few results, oldest first) and what is left; while it is written, the field is shut and covered by the wait: a spinner, the seconds so far, lines being drawn, and "Write it myself", which stops waiting and opens the field, and the word that Close need not wait.

- One call each time, its own row in Usage ("Notes on closing").
- With recaps off, Claude Code's own "where it stopped".
- What the user typed meanwhile is not replaced.
- Close never waits: a note still being written is finished by the board after the session is closed and kept with it, as if it had been in the field.
- The note stays on the board: the archive, the search, and the next session for the same task ("from earlier sessions").

S-18. A terminal session closed outside the board (its tab or window closed, `/exit` typed, the terminal quit) gets the note Close would give (S-17), written by the board once the session has been gone 20 seconds (a resume, or a look that missed it, is not a close) and kept with it the same way.

- Not when the board closed it: Close's dialog decided on its note, and the power switch closes sessions to open them again.
- Not for a session closed while the board was not running, not with the recaps off, and not when it has a note newer than its last activity.
- Several closed at once are written one after another, in the background.
- Not for a session missing from a list that is not whole (AG-10): it is not known gone, and its 20 seconds start again once the list is whole (#857).

S-19. What a bulk or new start will do is said before it does it, and what it did after (#97).

- The new session's window sums up where it opens (its own new place, a folder, or none chosen yet), its name, its task and the keys that come with it, and what it starts with.
- "Close all" lists the sessions that close now, those that close when Claude finishes (busy, or with something queued), those that leave the board and stay in the Claude app (S-20), and those that stay open (the board can't close them: no tab, not the app).
- Close all closes a session only on today's facts (ARCH-22, #814): never on a status its agent last gave (stale), never while a task is still going to it (the outbox), and a session missing from a blind agent's list stays on its list, not known to be gone.
- "Switch on" says how many opened of how many, how many still wait their turn, and each that failed and why (its folder gone, the app did not open it, an error), with "Open it" again (a gone folder: the window that makes it again).
- A session of the power-off the board has not read yet is among them, failed with why, for its Retry: never left out in silence (#820).

S-19a. **Close all and a session that waits on a process** (#599, M-0b).

- Close all lists those sessions apart, each with what it waits for, and asks: wait for them (the default: a session closes when Claude Code says its background shells have ended) or close them now (closing stops the shells).
- A wake-up it scheduled is never waited for.
- What closing cut off (stopped shells, a wake-up not come) is kept with the power-off, and "Switch on" tells each such session, once it is live again, what was cut off in its own words; it decides whether to start it again, the board never reruns a process on its own.
- Each choice's mark stands beside its words, and every session the window names is in sight: the window scrolls, never a list inside it (#669).

S-21. A session the board starts in a terminal that has not come up after 5 seconds is looked at: the launch line writes its tab's tty first, and the board reads that tab's screen (at most every 4 seconds, only until Claude Code registers the session) and names what it waits for: the question to trust the folder, a login, the usage limit, a settings error, no claude command; else "still starting".

- Its coming card says so, framed as waiting for me, with "Go to the terminal"; one that waits for the user (all but "still starting") is in Your turn, and a click there goes to its tab.
- The board never answers the question itself (#245).

S-20. A session in the Claude app (app 19 and later) has a Claude Code process, and a file in Claude Code's sessions folder, only while a turn runs; the app keeps its sessions in its own store.

- The board reads that store, never writes it.
- The board's sessions in the app are the ones it opened there and the ones that ran a turn there while it looked; each is live on the board, idle, while the app has it and has not archived it.
- Closing one on the board (its Close, or Close all) takes it off the board and leaves it in the app: the board can't close it there.
- "Switch on" in the app opens one session at a time and waits for the app's store to show it (the app asks one question at a time and drops the links that come meanwhile): one that does not come in 20 seconds failed, said so, with "Open it" again (#252).

S-14. The board's own headless Claude runs (a recap, the Radar's check, a handoff) are not the user's sessions: Claude Code registers them as sessions while they run, and the board leaves out every one whose parent is the board.

### Taking an object into work

An object is handled in a session. Taking it into work is always the same three things: **a session**, **the
object's context**, and **a task** (fix, review, answer, look into...).

W-1. The board picks the session in this order:

  1. a live session that works on the object: the context and the task are sent into it;
  2. a closed session that worked on it: it is resumed, and gets the context and the task;
  3. a new session: started where the object's work belongs (its repository, a clone or a worktree, by the workspace settings), with the context and the task as its first message.
- The user can always choose otherwise: a new session instead of an existing one, or another session.
- Among the sessions that work on the object, best first: live before closed; then the one most the object's own (started for it or linked to it by hand, then named after it, then one that only wrote to it in its tracker); then the latest.
- When more than one session fits a step alike, the board does not guess: the user picks one (a Radar row's click then opens its menu instead of sending).
- On the board: the session button of a pull request, a mail or a list's item opens a menu of the sessions that work on it, best first; each one can be opened, or sent the context and the task; and a new session.

W-1a. Every way the board takes an object into a session sends the context and the task, whichever session it is: a new one, one sent to, a closed one resumed for the object.

- Only "Go to the session" sends nothing: it shows the session as it is.

W-1b. An object no session works on (a message with no key, say) may be about the work of the same person's other object: their latest row of the last three days that a live session works on.

- That session is a guess: offered first in the row's menu, with why ("the same person also wrote about …"), never sent to without the user's pick.

W-2. A mention is not enough to pick a session (M-2): only a session that works on the object.

W-3. The object's context is built by the board from the source's facts: the object's identity and link, why it is taken now (its reasons: "build failed: sonar", "unanswered threads: 1 (alice)"), and what the task needs (the unanswered conversations, the failed checks, the mail's text).

- It is a snapshot, so it also says where the fresh state is (the link, the pull request's number, the issue's key), for the session to read it again.
- Never a secret.
- The task follows the role and what changed: a pull request I review is to be reviewed, not fixed; one that waits for my review again (RAD-2 review_again) is to be checked against my earlier remarks and the changes since.
- Every review task asks, besides the remarks, for a recommended verdict (approve, request changes, or comment only) and why; an item of a list opened as a new issue session carries the item (the question, the event) with the issue.

W-4. A live session that is busy gets it when it is idle again; where nothing can be typed into it (the Claude app), it gets it when its turn ends, or the user is given the text to paste.

- A task sent into a session that is in the middle of other work says so at its start: it is the next task, after the current one.

W-5. From then on the session works on the object (M-1): the link is kept by the board, not guessed again.

- Taking the same object again leads to that session; it does not start a second one or send the task twice.

W-5a. The board does not mark a task done: the source's facts do (the answer is in the thread, the check is green), and the object's turn changes with them.

- A task with no such fact (look into a mail) ends when the user marks the object seen.

W-6. A closed session whose directory is gone is not resumed blindly: the user chooses to restore its worktree or to start it in an empty one.

### Splitting an object off a session (handover)

A live session can come across an object that deserves its own session (an issue found while working on another
one). The new session starts with a **handover context** the board builds from the parent session.

W-7. The handover says why the object came up in the parent and what is known about it.

- The board shows a draft at once (the parent's recap and the passages that mention the object) and replaces it with a summary written by a fork of the parent, which knows its whole history; the parent itself is not touched.

W-8. The new session works on the object (M-1); the parent keeps only a mention of it, unless it goes on working on it too (by the same signs as any *works on* link).

W-9. A fork of the history (the whole conversation copied into a new session) is a different thing: it continues the same work in two ways, it does not split an object off.

W-10. Resume an old closed session, or start a new one with a handover from it: the user chooses, the board suggests.

- A resumed session sends its whole history to the model on every step after; a handover costs one read of it by a cheap model.
- A closed session `handover_days` old (7) or more, or whose context was half full or more, is marked "better handed over" and its handover is the button in front; else resuming is.
- The same choice is offered wherever a closed Claude session is (#496): in the Radar's sessions menu for an object, on its open archive card (under the head: "⇢ Hand over to a new session" and "↻ Resume", the mark in its head, folded or open) and on its row in the search, its mark in the row's line.
- Handed over whole, not for an object, the new session starts in the session's folder with a handoff the user reads and edits first: the session's recap at once, then what a fork of it writes (the goal, what was done, where it stopped, what comes next).
- A Codex session resumes only (CX-13).

### The sessions ask the board

The board knows every session and what each one works on; a session alone knows only itself. The board gives the
sessions tools (MCP) to ask it and to tell it, so two sessions do not do the same work without knowing it.

MCP-1. The plugin brings the tools to every session; a session names no address and no token.

- The board knows which session asks: the Claude Code process the tool server runs under, looked up at each call (a `/clear` or a resume changes the session in the same process); in Codex, the thread each call names (CX-17).
- When the board does not answer, a tool says so in plain words and the session goes on.
- The tools ask the user no permission (the plugin's own hook allows them): they read, or do what the user undoes on the board.
- The config tools that write (MCP-8) and a reply sent for the user (`teams_reply`, TEAMS-12) are the exception.

MCP-2. **Who works on a key:**

- the live sessions other than the asking one that work on it (M-1, exactly as their cards show), each with its name, its state and how long, its branch and pull requests; with none live, the last closed one that worked on it, to resume.
- Nothing when no session did.

MCP-3. Claude asks it once for a key the user gives it to work on, not for every key it meets.

- When another live session works on the key, Claude tells the user and offers to go there, before it does any of the work.

MCP-4. **Go there:**

- the board brings the session's tab forward, as a click on its card does (CARD-14).
- It is quick: one long-lived script goes to iTerm2's tabs (tens of milliseconds, where a new script each time takes a few hundred), started when the board is opened; if it fails, the slow way.

MCP-5. **I take this key:**

- the asking session works on the key, as a link by hand (M-10): its card shows the key as its own, and the user unlinks it there like any link by hand.
- When another live session works on the key too, the link is still made, and the answer names that session.

MCP-6. **What was done before:**

- to a session that does not work on the key yet, the answer of MCP-2 adds what the other sessions that worked on the key (M-1, not those that only mention it) left about it: the user's notes and Claude's away-summaries, newest last, as a session started from the task picker gets them.

MCP-7. **What waits for me:**

- when the user asks, the live sessions that wait for the user, then what the Radar's top holds (RAD-14): meetings, pull requests, mail, the lists' items that wait, less what the user marked seen (M-9); each with its title and link, and the live session that works on it, if one does (M-1).

MCP-8. **The settings as typed tools** (#112), one capability at a time: GitHub and Bitbucket pull requests, then the lists and the Tasks groups (one by its title; the others stay), then mail (robots added to the list in use, the built-in ones kept; one mailbox added, switched or left out, the others kept), then the calendar, then the Radar and its attention rules (one put first, or one taken away when it is still the one read), then how sessions start (no tool offers bypassPermissions), then where they work (a folder removed only when it is offered, never the last one): read, preview, apply with the version it read, test, and with them a source's check, why an item is where it is, and undo of one change.

- A tool's schema is the contract: its fields' types, what null means, and the values a registry of the board allows (the checks it knows, the sources it explains), filled from the registries when the session asks for the list; the board checks each call against it.
- When the board does not answer in time, the list is the copy kept beside the tool server, held equal to the board's by a test.
- A secret goes in only as a reference (`keychain:NAME`, `$NAME`), which the schema demands (CFG-4).
- The tools and mcconfig.py run the same functions; every write goes through the history (CFG-20).
- The writing ones (apply, undo) are allowed in the configure and onboard skills; elsewhere the user is asked, as for mcconfig.py.

MCP-8a. **The same list whatever was loaded** (#317).

- The values a tool takes from a registry (the rows an attention rule names: builds, calendar, prs, ...) do not depend on which source modules a process imported before: the list loads every source that registers a feed or its rows first, and a test holds that list to the modules that register.
- The tool server's copy is the same in any process.

MCP-9. **Set focus** (#320).

- Claude or Codex can call `set_focus` when work starts or the goal changes.
- Only the calling live session (MCP-1) gets the goal.
- The board refuses an unknown caller and empty or oversized goals.
- It keeps 1–60 characters of plain text in memory until a new request, closure or restart.
- An object-free continuation carries the goal or last substantive request forward (CARD-38).
- Focus changes neither the session name nor its task links.

MCP-10. **Tell another session** (#714).

- A session passes a text to another live session with `tell_session`, only when the user asks it to.
- The text goes the board's way of handing a task over (S-10, ASG-1): typed into that session's tab and then submitted by an Enter of its own (Claude Code takes fast input as a paste, where a newline stays in the text, unsent), or given to its agent's queue (Codex's), or, in the Claude app, to its Stop hook; it is kept as an assignment titled after the sender.
- It is prefixed with which session it comes from and that it is not the user's words.
- Refused: an unknown caller, an unknown session, the caller itself, an empty text or one over 4000 characters, and an idle Claude app session (nothing can be typed there).
- The server's instructions tell agents to use it and never to type into another session's terminal themselves.

### How today's verdicts map to the turn

| Where | Verdict today | Turn |
|-------|---------------|------|
| My pull requests | `me` | mine |
| | `incomplete` (draft, no reviewers) | mine |
| | `checks` | machine |
| | `review` | others |
| | `ready` | mine (merging is my step) |
| Pull requests I review | `me` | mine |
| | `waiting_author` | others |
| | `team` (enough approvals without me) | nobody |
| | `bot` (the author is a bot) | mine (reason `bot`; the page sorts it lower) |
| | `done` (I approved the head) | nobody |
| Lists (Jira, GitHub, own) | `waits` | mine |
| | `fyi`, `assigned`, `mine`, `involved` | nobody, with news |
| Mail | a person wrote to me (MAIL-2) | mine |
| | anything else | not on the board (MAIL-6) |
| Slack, Linear, Teams | `me` (`urgent`) | mine |
| | `dm`, `mention`, `thread`, `inbox`, `assigned`, `chat` | nobody, with news |
| Meetings | starting within `remind_minutes`, or running | mine |
| | later | nobody |
| Sessions | asks a question, waits for a permission | mine |
| | busy | machine |
| | done | nobody |

## Sources

The list of sources is open: each source is a plugin, and the board works with all of them through the same
interfaces and the same common code.

### Words

- **Connection:** the way to one account of one service (Jira at an address, a GitHub login, a mailbox): its settings,
  its credentials (as references), a test, and calls.
- **Object source:** what uses a connection to find objects and their events (pull requests of Bitbucket, issues of
  Jira, mail of a mailbox). One connection can serve several object sources.
- **Query:** what an object source is asked, in the source's own language: JQL, a GitHub search, a Linear filter, a mail
  folder.
- **Event:** a change of an object: it appeared, a message came, its state or its checks changed.
- **Consumer:** a part of the board that takes objects: the radar, the Tasks window, the context of a new session,
  search, the links with sessions, news.

### Rules

SRC-1. A source is a plugin: a connection and the object sources on top of it.

- Adding one does not change the common code.
- A plugin uses the standard library only and registers itself.
- A repository is one on one server (#816): two GitLab or Gitea servers with a project of the same path are two repositories, for clones and hand-overs alike; a pull request's key names its server when more than one of its kind is set up (one: the key as before).

SRC-2. A connection only connects (settings, credentials, test, calls).

- All object sources of one account use its one connection; none has a client of its own.

SRC-2a. Variants of one service are the connection's business: Jira Cloud and Jira Server/Data Center differ in the API version, how a person is named (an account id or a user name) and how a mention is written; the connection hides that, and object sources do not ask which variant it is.

SRC-3. An object source declares the kinds of objects it gives and what it can do.

- `query` is required; `get` (one object in full), `conversation` (the facts for the turn) and `events` are optional.
- Common code skips what a source does not declare.
- The rules of a kind may require operations: pull requests need `conversation` and checks.

SRC-4. A query stays in the source's own language; the board does not invent a common one.

- A saved query (a list) names its object source and its query.

SRC-5. A source gives facts, not verdicts: the messages and who wrote them, bot or not, checks, reviews, state.

- Whose turn it is, is decided by one common module for every source (M-4..M-6, CONV-1..CONV-3, PR-1..PR-6).

SRC-6. Where the source does not push, events come from comparing a poll with the last snapshot, by one common diff.

SRC-7. Every object is brought to one form: identity (connection and key), kind, link, title, people, times, state, facts.

SRC-8. One pipeline for every source: poll, bring to the common form, events, merging duplicates, the turn, the user's rules, consumers.

- Duplicates are merged before the turn, so the turn sees all the facts.

SRC-9. Consumers subscribe by kind and condition; a source does not know its consumers.

- The Tasks window and the context of a new session ask the same `query`.

SRC-10. A source's error stays its own: it is shown on the source, the other sources go on, and the last good data stays with its age.

- One server of a source is one answer: its data is taken only when all of its asks answered, else its last good data whole, never those and a part of the new (#826).

SRC-11. A notification about a known object (a robot's mail about a pull request or an issue) is not an object of its own: the board shows the object, whose source already says what changed, and not the notification (MAIL-4).

- A person's message about the object (a mail to me, a link in Slack) is a conversation of its own and stays.

SRC-12. A source's text goes only where the user allows it (#280, `text_to`): per kind of source, the agents whose sessions and helper may get it, and for Claude the organization the signed-in Claude Code account must belong to (read fresh from Claude Code's own config at each step; an API key, or an account that cannot be read, fits no organization; `claude_org` "" needs one set, and until then the text goes to no Claude).

- No rule: no limit, for every source alike (no source has a rule of its own in the code).
- One check (`agents/textgate`) is asked on every way out: the Radar's check (a candidate is not queued, and one queued before is dropped), Ask into a session, a new session made for an item (the agent for new work, else one the rule allows; the new-session dialog filled from an item keeps its source), the tools a session calls (what waits for me leaves such items out and says how many), and the model's calls about a session that took such text (its recaps, its close note, a hand-off: the board remembers which sources it took).
- Refused, the board says why: the agents allowed, no organization set, another organization, or an account it cannot read.
- The lists' queries send only the user's own words and none of a source's text.
- Settings → Sources show the rules as a table: a row per source set up, a tick per agent, Claude's organization with a click for the one signed in now, and whether the account signed in fits it; the account comes only on a call behind the token.

SRC-13. A list (a saved query, SRC-4) can read every source kind whose objects a person searches: issues, pull requests, messages (#468, #469).

- Each such source registers once as a list source: its name and label, its query's keys (the first in its own query language, the others where it runs, as which instance), the keys that make a list ask it, how it reads, the syntax the query writer is told and whether it is connected, and, when it has one, its own judgment of what waits for me.
- The lists, the tools' schema, the query writer and Settings → Lists take the sources from that registry; no other table names them.
- Not list sources: mail (MAIL-6), calendars (a meeting is not a searched object: the calendar's own feed shows it) and build servers (TeamCity, Jenkins: a build is an object of CI-1..CI-13).
- A test holds every source kind of the config to one of three: a list source with every part, a kind this rule leaves out, or a gap.
- Bitbucket's query is its own REST filters, joined with &: role=AUTHOR, REVIEWER or PARTICIPANT reads the dashboard of my pull requests in that role (participantStatus= narrows it); project= and repo= read that repository's (filterText=, at=, direction=); state= is OPEN unless given (MERGED, DECLINED, ALL); an unknown filter is an error, not ignored.
- A Bitbucket item's news is new, comments by Bitbucket's count and its state; its last comment is not read (no call per item).

SRC-14. A pull request the board reads for the Radar (mine, or one I review) is judged in every list as the Radar judges it (PR-1..PR-7, one rule for every source, SRC-5), whichever source's list found it (#470): its verdict is "pr_" and its category (pr_me, pr_incomplete, pr_checks, pr_review, pr_ready; as a reviewer pr_me, pr_waiting_author, pr_team, pr_bot, pr_done), and its row says whom it waits for in the Radar's words.

- Its verdict is never "waits": what waits for me in it is on the Radar already, from the pull requests, so a list does not put it on the strip a second time.
- A pull request the board does not read keeps its source's own judgment (GitHub's as GitHub issues', none elsewhere).
- A list judges its pull requests so even with no rules and no "waits": from what the board read, nothing fetched.
- Before the board has read the pull requests it judges none; each time it reads them, the lists judge their items again from what they last found (nothing fetched), so a list does not wait for its interval to say whom a pull request waits for.
- The board offers a ready-made list "My pull requests" (Settings → Lists, the ready-made choices; list_choices): my open pull requests in every connected source that has them, each by its own query (Bitbucket role=AUTHOR, GitHub is:pr is:open author:@me archived:false, GitLab type=merge_requests&scope=created_by_me), in three pills: waiting for me (pr_me, pr_incomplete), waiting for others (pr_review, pr_checks: the reviewers, the checks) and ready to merge (pr_ready); one it does not judge stays in the list's own pill.
- It is where the pull requests that wait for others are seen (RAD-3 keeps them off the Radar).
- A pull request I opened is no news to me: its news is comments and its state.

### Sources today

As of 0.5.1.

| Connection | Object sources | Consumers |
|---|---|---|
| Jira: Cloud or Server/Data Center (also Service Desk) | issues and their comments | Tasks window, session context, radar, lists |
| Bitbucket: Server/Data Center (not Cloud) | pull requests | radar, sessions, lists (SRC-13) |
| GitHub: github.com, through `gh` | pull requests (with their checks), issues, projects | radar, sessions, Tasks window, session context, lists |
| TeamCity: through the `teamcity` CLI, one or several servers | builds of a session's branch, grouped in chains | session cards, build links in transcripts |
| Jenkins: REST with a user's API token, the jobs it names | builds | radar |
| GitLab: gitlab.com or self-managed, REST with a token | merge requests (with their pipelines), CI pipelines of the sessions' projects | radar, sessions |
| Gitea, Forgejo, Codeberg: REST with a token | pull requests (with their commit statuses), Actions runs of the sessions' repositories | radar, sessions |
| Exchange | mail, meetings | radar, session context |
| Gmail | mail | radar, session context |
| iCal | meetings | radar |
| Slack | messages | radar, session context, lists |
| Linear | issues | radar, Tasks window, session context, lists |
| Microsoft Teams (TEAMS-1..12) | chats, channel threads that mention me or that I wrote in; replies, from the page or a session, confirmed in the system's dialog | radar, session context |

The checks of a pull request come from its platform (Bitbucket's build statuses, GitHub's checks), whatever CI
reports them. The builds of every CI are objects of their own (CI-1..CI-14): TeamCity, GitHub Actions, GitLab CI,
Gitea Actions and Jenkins.

### Microsoft Teams

TEAMS-1. Teams is read through Microsoft Graph as the user, by an app the organization's admin registered in its Entra ID: delegated permissions only, never application ones (those read every chat of the organization).

- Its settings: the tenant id, the application (client) id, a name, and a client secret only when the admin registered a web app and gave one (a keychain: or $ reference, CFG-4).

TEAMS-2. The sign-in is Microsoft's own page in the user's browser, by the authorization code flow with PKCE (S256), never the device code flow (organizations block it).

- The board waits for the answer on a loopback listener of its own, http://localhost on a free port, for 5 minutes, and takes only the answer that carries the state it sent.
- With a secret set it is sent with the code; an app that refuses a secret (a public one) gets the code again without it, so the board does not have to know how the app was registered.

TEAMS-3. The refresh token is kept only in the OS keychain (macOS Keychain, Linux Secret Service), written through stdin, never in a command's arguments; the access token only in the board's memory.

- Neither is in the config, the state, a log, the page or a model call; the sign-in's code is not logged.
- Sign out deletes it.

TEAMS-3a. A sign-in, or a sign-out, ends the sign-in before it (#752): none of its tokens is used again, the send token (TEAMS-6) included, so after signing in as another account nothing goes out as the one before; a token asked for the ended sign-in that comes back after it is not kept, in memory or in the keychain.

- The new sign-in starts only once its refresh token is in the keychain (#758): a sign-in that gives none, or that the keychain does not take, leaves the one before whole; a token asked while the switch is kept waits for it and is asked as the new sign-in, so reading and sending are always the same account.

TEAMS-4. A sign-in error is said in plain words with what to do: a public app (no secret needed), a confidential one (it needs its secret), a wrong secret, a redirect URI that does not match, Conditional Access that wants a compliant device (Safari or Edge, or Chrome with Microsoft's Single Sign-On extension), permissions not consented, an app not assigned to the user, a wrong tenant or app id, a sign-in that expired (sign in again).

TEAMS-5. Check says who is signed in (Graph's /me); not signed in, it says to press Sign in.

TEAMS-6. Nothing is sent to Teams without the user confirming that very message (#420).

- A reply to a chat or a channel thread on the Radar is written in the page (Reply); Send… asks in a dialog of the operating system, not of the page, that shows where it goes and the exact text, Cancel the default, for two minutes; only a click on Send there sends it, once, as the text it showed: no mention or markup is made from it, and its line breaks and indents stay, the first line's too: only blank lines before it and spaces after it go (#750, #752, #758; Teams drops a plain-text body's, so the body is HTML of the escaped text, a line break `<br>`, leading and repeated spaces `&nbsp;`, a tab four).
- The board's API is open to any program with its token, a session's model among them, so the page's own button proves nothing: no tool, config tool or API call alone sends, and no dialog that can be shown (no desktop) means no sending.
- One dialog at a time; Teams off (TEAMS-7) shows none and sends nothing; a chat no longer on the Radar is refused.
- The permissions (ChatMessage.Send, ChannelMessage.Send) are the admin's to grant with the rest.
- The sign-in asks for them only with Replies (`send`) on for that sign-in, off by default (#503): the user signs in again after turning it on.
- Reading never needs them: the feed's token is asked with the read permissions only, and a reply gets a token of its own from the same sign-in, so a tenant that never granted sending keeps its chats and channels; that token refused, the reply says to sign in again with Replies on or to ask the admin, and the sign-in stays.
- Replies off, Reply and `teams_reply` are refused before any dialog.

TEAMS-12. A session replies in Teams through the board (#435), as it answers a Jira question or a mail: the board's tool `teams_reply {item, text}` sends to a chat or a channel thread on the Radar now, by TEAMS-6's way: the system's dialog with where it goes and the exact text, sent only on the user's click on Send.

- Only a session the board knows, whose agent Teams' rule lets have Teams text (TEAMS-7: with the organization rule, a Claude session under that account, never Codex); an unknown caller, another agent, an item not on the Radar or two that match get a refusal and no dialog.
- The tool is not one the plugin allows by itself: Claude Code asks first.
- A cancelled or timed-out dialog tells the session not to try again unless the user asks.
- The session learns the item's id from Ask's task and from "what waits for me" (MCP-7).
- A new chat is TEAMS-13's.
- Ask's task carries what waits whole (#511): the others' words since my last, oldest first, up to 4000 characters (the newest kept), not the row's line cut at 300; the task stays one line.

TEAMS-13. A message to a person, with or without a chat between us (#509), with New chats (`new_chats`) on for that sign-in, off by default: the sign-in then also asks for Chat.Create and User.ReadBasic.All (and TEAMS-6's send permissions), so the user signs in again.

- On the Radar, Write in Teams… (only while a sign-in has it on) finds the person in the organization's directory by name or address and takes the text; a session's tool `teams_message {person, text}` finds them the same way, goes on only with one match (an exact address or name wins) and else is told whom it matched, by name, address and job title, to ask the user.
- Then TEAMS-6's way: the system's dialog names the person as the directory knows them (name and address, never the words asked) and shows the exact text; only the click on Send starts the one-to-one chat (Teams gives the one there is) and sends, as TEAMS-6's reply does: no markup made from the text, its lines and indents kept.
- Off, no lookup and no dialog.
- The tool is as TEAMS-12's: a known session whose agent Teams' rule lets have Teams text, and Claude Code asks first.

TEAMS-7. Teams text goes only where Teams' rule says (SRC-12, `text_to.teams`), as any source's.

- An organization that allows Teams only with its own Claude account sets `{"agents": ["claude"], "claude_org": "<its id>"}`: then another account, or none that can be read (an API key, another config folder), keeps Teams text out of every model call, the board says so, and it never goes to Codex (CX-15).
- Setting up Teams offers this rule.
- Strictly (#409): while that rule names an organization, the whole Teams source works only under it: the sign-in, Check, every Microsoft Graph call and the token's refresh.
- With no organization set yet, another account or none that can be read, nothing is asked of Microsoft (no sign-in page, no listener, no call, a token already in memory is dropped, one that comes back from a sign-in begun before is not kept), and Settings and Check say why.
- Sign out always works.
- No rule, or one without `claude_org`: no limit (SRC-12).
- Only the user loosens a rule, in Settings (#411): a change from Claude (mcconfig, the config tools), the board or an undo that would drop a rule, allow an agent it did not, or drop or change its organization is refused and says to do it in Settings; adding a rule or narrowing one goes through.
- (A hand edit of the config file is the user's, kept in the history, CFG-12.)

TEAMS-8. Chats are read through Graph with Chat.Read: one-to-one, group and meeting chats with a message in the last `days` (3).

- The list comes newest first with each chat's last message, so a chat whose last message is mine or deleted, or older than the window, is not read further; at most 30 chats a poll are read, each its last 15 messages.
- An item links to the chat's own address (`webUrl`), never one the board builds; with the Teams app installed the same address opens in the app (`msteams:`, #507).
- On the Radar its menu says Open in Teams (a chat is no issue, though its key is a name) and has Reply (TEAMS-6).

TEAMS-9. A chat is a conversation (CONV-1..CONV-3, CONV-5, CONV-6, CONV-8; `teams[].ask_patterns`): system events and deleted messages are not words; an app's message is a bot's; whom a word mentions comes from its mentions, by user id against mine (/me), and a mention reads as one @word ("@Jane Smith thanks!" is an ack).

- It waits for me (`me`, urgent) by CONV-1; a chat whose last word is someone else's news is in `chat`; the rest are not shown.
- Its text is Teams' text (SRC-12, TEAMS-7) on every way to a model.

TEAMS-10. Off (TEAMS-7), not signed in, or failed, the Teams feed holds no item of that sign-in, none kept from before, and says why.

TEAMS-11. Channels (#417): the channels of the teams I am in (`/me/joinedTeams`, their channels, read again each hour, at most 40), each its newest threads, a post with its replies, in pages of 20 until they are older than the window (at most 3 pages; a thread whose post is older than that is not seen).

- A thread counts when a word in it mentions me (by user id; a mention of the team or the channel is not one of me) or I wrote in it, and its last word is in the window.
- It waits for me (`me`) by CONV-1; else someone else's news in it is in `mention` (it mentions me) or `thread` (I wrote in it); other threads are not shown.
- A message with no person as its sender (an app, a connector) is a bot's (CONV-3).
- The item links to the message's own address; a next page is read only from Graph's own address.
- A channel that cannot be read is skipped; Teams off (TEAMS-7) stops all of it.

## Conversations: what waits for me

Applies to every source with conversations: pull requests, Jira comments, Slack threads, Teams chats, mail.

CONV-1. A conversation waits for me when its last word is someone else's.

- A source or a list may narrow this with `ask_patterns`: then only a last word that asks something waits.

CONV-2. A conversation does not wait when it is resolved on the platform, or when its last word is an ack, whoever wrote it.

- With no `ack_patterns` set, an ack is a short reply (up to four words, no question mark) made only of thanks, thank you, thx, ok, okay, LGTM, done, 👍, спасибо, ок, ага, понял, принято; a reply that starts with thanks (thanks, thank you, спасибо, благодарю) is an ack at any length when it has no question mark and none of but, please, also, но, однако, пожалуйста, ещё.
- Mentions and greetings (dear, hi, hello, привет, коллеги...) do not count.
- The user's own list replaces these.
- A reply that starts with thanks and then names someone with words that are not an ack ("Thanks! @me rerun CI") is a request, not an ack (#840).

CONV-3. A bot's word never waits for me, and it does not hide a person's word before it.

- In an issue (Jira, GitHub, Linear) the source also says whether the issue concerns me and whom each word mentions:

CONV-4. An issue's conversation concerns me when I am its assignee or author, or I took part in it; there, words wait by CONV-1.

- In any other issue only a word that mentions me waits.

CONV-5. A word that mentions me waits even without a question: `ask_patterns` narrow only the words that do not.

CONV-6. A word addressed to someone else (it mentions others and not me) does not wait for me.

CONV-7. In a closed issue only a word that mentions me waits.

CONV-8. `ask_patterns` are a setting of a source or a list: on by default for issues, Slack and Linear (only a word that asks waits), off for pull requests.

- A source or a list without its own takes the Jira list's, else the built-in ones; an empty list switches them off.
  - Given a Jira comment by a colleague after my last comment, it waits for me.
  - Given a list with `ask_patterns`, a comment "deployed to test" does not wait, "can you check it?" does.
  - Given a Slack thread where I wrote last, it does not wait.
- `tests/test_conformance.py` runs scenarios like these on every source that has conversations.

## Pull requests: what waits for me

Applies to Bitbucket, GitHub, GitLab (its merge requests are pull requests here) and Gitea (Forgejo, Codeberg). PR-1..PR-3 are CONV-1..CONV-3
for pull requests. The platform decides what blocks the merge (approvals, required checks, conflicts);
these rules decide which conversations wait for my answer.

### PR-1. A conversation waits for me when the last word is someone else's

- Given my pull request, when a reviewer writes in a conversation and I have not answered,
  then it waits for me: "unanswered threads: 1 (reviewer)", and the PR is in "waits for me".
- Given the same conversation, when I answer, then it no longer waits.
- Given a reviewer's general comment (not on a line of code), the same holds: it is a conversation like a thread.
  On GitHub, every comment by others after my last general comment counts. On GitLab a thread is a discussion (on a
  line of code or not), resolved when GitLab says so, and the comments that start no thread count as GitHub's do.
  On Gitea a thread is the review comments on one line of one file, resolved when Gitea says so, and the comments of
  the conversation count as GitHub's do.

### PR-2. Resolved and acknowledged conversations do not wait

- Given a conversation marked resolved on the platform, it does not wait.
- Given a conversation whose last word is an ack, it does not wait, whoever wrote it.

### PR-3. Bots do not ask

- Given a general comment by a bot (CodeRabbit, SonarCloud, a CI report), it does not wait for me and does not hide
  a person's comment before it.

### PR-4. Review summaries count once per reviewer

- Given review summaries (`summary_pattern`, e.g. "**Recommendation: REQUEST CHANGES**"), only each reviewer's
  newest one counts, and it waits for me only when its verdict is in `summary_block`, I have not replied to it and no
  commits were pushed after it.
- Given a summary written by a bot (an AI reviewer), it counts like a person's: it is a verdict, not a word of a
  conversation (CONV-3 does not apply to it).
- Given GitHub, a summary is found in a review's text or in a comment of the conversation; there "replied" means I
  wrote in the conversation or sent a review after it. On GitLab it is found in the comments that start no thread.

### PR-5. Changes requested at the head wait for me

- Given a reviewer who requested changes on the current head commit, the PR waits for me ("changes requested: name").
- Given commits pushed after that, it waits for the reviewer instead ("re-review: name").
- Given GitLab, a reviewer's verdict (approved, changes requested, approval taken back) and a push are its notes of
  the merge request, with their times.
- Given Gitea, a reviewer's verdict is their newest review that approves or asks changes; one Gitea marks stale (given
  before a push) or dismissed does not stand.

### PR-6. Red checks wait for me

Checks are everything the platform reports on the head commit: builds, tests, quality gates (SonarCloud...), other
status checks.

- Given my pull request, when a check on its head commit fails, then it waits for me ("build failed: name"),
  whether or not the platform requires that check for the merge, and it is never "ready to merge".
- Given checks still running and none failed, it waits for the checks ("build running").
- Given a pull request I review, a red check is shown as a reason but does not move it into my queue: it is the
  author's to fix.

### PR-7. In a pull request I review, a conversation I am in waits for me

- Given a pull request I review, a conversation waits for me (CONV-1..CONV-3) when I took part in it, or when someone
  mentioned me (`@login`) after my last word in it; it moves the pull request into my queue whatever my review says
  (also after I approved it). My review (an approval, or changes asked) given after the conversation's last word
  answers it: only a word after my review waits for me.
- Given a conversation between the author and other reviewers that I am not in and that does not mention me, it does
  not wait for me.
- Given GitHub, the pull requests I review are those my review is requested in and those I already reviewed.
- Given GitLab, they are the merge requests I am a reviewer of. What blocks the merge is GitLab's own word for it
  (its detailed merge status: approvals, a failed or running pipeline, unresolved threads, a conflict, a rebase).
- Given Gitea, as GitHub: those my review is requested in and those I already reviewed. What blocks the merge is a
  conflict and a failed commit status.

### PR-8. A pull request's news is what others did in it

- Given a pull request, its time of news (what "seen" and "in work" (REC-7) are measured against) is the newest of its
  own update time and what someone else did in it: a comment or a reply, a review or an approval, a push.
- Given GitLab or Gitea, its update time moves with every comment, review and push.
- Given Bitbucket, whose update time moves only with pushes, that is read from the pull request's activity; the
  activity is read again when the pull request changes and at least every five minutes, since a comment or a second
  review with the same verdict does not change it.

### PR-9. A review I only commented on is not "not looked at"

- Given a pull request I review with no review of mine (no approval, no changes asked), when I wrote in it (a plain
  comment, a review "Comment", a comment on a line), its reason says "Commented, no review yet", not "Not looked yet".
  It still waits for my review (#315).

### PR-10. My part first, what comes after it apart

- Given my pull request that waits for me, its reasons that come after my part (checks that run, a merge check, the
  reviewers' approval) are marked as coming then. Its row says them apart: "Your part: Unanswered threads: 7
  (jdoe)" and "Then: a review from Leo, Priya, Sam", so a list of reviewers is not read as whom it
  waits for (#318).
- Given only my part, or only what comes after it, the reasons are said as they are, with no "Your part" or "Then".

### PR-11. An answer with an approval says so

- Given my pull request whose only unanswered threads were last written by reviewers who approved it at its head, it
  still waits for me (to read the answer), but the reason says "answered and approved: Leo", not "threads: 1",
  and when nothing else stands in the way the row adds "can be merged" (#433).
- Given a thread by someone who has not approved at the head, it is "Unanswered threads", as before.

## Builds: what waits for me

Applies to every CI the board reads: TeamCity, GitHub Actions, GitLab CI, Gitea Actions (Forgejo's too), Jenkins (Azure Pipelines when someone needs
it). The rules are written once; each CI has an adapter that brings its builds to one form and says what it can do.
Tested on the demo board first: its scenario has a build for each rule, and the demo plays each CI.

### Words

- **Build:** one run of a CI on one commit: a TeamCity build or build chain, a GitHub Actions workflow run, a GitLab
  pipeline, a Jenkins build. Its parts (jobs, stages, the builds of a chain) are parts, not builds of their own.
- **Configuration:** what is run again and again: a TeamCity build configuration, a workflow, a pipeline of a project,
  a Jenkins job. "The previous build" is the previous one of the same configuration on the same branch.
- **Decision:** what a build waits for from a person to go on: an approval (a deployment's reviewers, a TeamCity build
  approval, a GitLab manual job) or an input (a Jenkins `input` step).
- **Shared branch:** a branch many people push or merge into: the repository's default branch, and those named in the
  connection's `shared_branches` (release branches). Any other branch is a person's.

### Rules

CI-1. A build is one object, the same from every CI (SRC-7): identity (the connection and the CI's id), configuration, repository, branch, head commit, the pull request when there is one, who started it, the head commit's author, state, link, times; when it failed, what failed (jobs, tests, build problems); when it waits for a decision, which one and whom; the previous build's state.

CI-2. An adapter declares what its CI can do (SRC-3).

- Finding my builds and the link are required; the log's tail, the failed tests, approving and answering an input are optional.
- The board offers only what the adapter declares, and a CI that cannot do something does not change how the others look.

CI-3. A build's state is one of: queued, running, passed, failed, canceled, waits for a decision.

- The adapter maps the CI's own states to these; a finished build the CI does not call failed (skipped, neutral) is passed.

CI-4. Who I am in a CI is the connection's login (its `me`, else the login its CLI or token gives); a commit is mine by the git emails of my repositories and the emails listed in the connection's `me_emails`.

CI-5. A build is mine when I started it, its head commit is mine, it runs on a branch of one of my sessions, I am an approver of the decision it waits for, or it is the first build on a shared branch with my merge in it.

- Other builds are not on the board, except as the checks of a pull request (CI-9).

CI-6. A failed build of mine waits for me ("build failed: name"):

  - on a person's branch, always;
  - on a shared branch, only when the previous build passed, or there was none: a branch that was red before my commit or my merge is not mine to fix, and its build is not on the Radar.

CI-7. A build that waits for a decision I can make waits for me ("waits for your approval: environment", "waits for your input: question").

CI-8. A queued or running build waits for the machine (the turn's **machine**), never for me; a session waiting on it is "In work" (RAD-7).

- A passed build takes away the row of the failure it fixes, with the news "build passed"; a deleted branch takes away its rows; a decision that is no longer asked (made by another approver, the build canceled) takes away its row with no news.

CI-9. The checks of a pull request are the builds on its head commit, whatever CI runs them, and the platform's other status checks (quality gates); PR-6 decides on them.

- A build that is a check of a pull request on the board is shown in that pull request's row, not in a row of its own (SRC-8): the row names the checks that failed, each with its link.
- A build is taken for a check by its branch (and its repository, when the CI has one); one that waits for my decision (CI-7) keeps its own row, as the pull request's row has no Approve.
- A code host's own CI (GitHub Actions, GitLab's, Gitea's) is matched to a pull request of the same host, server and repository; any CI by the branch only when one pull request has it. In doubt a build keeps its own row (#826).

CI-10. Approving a build and answering its input happen only on the user's click on the board, which first names what it lets go on (the environment, the answer) and asks once more.

- No tool of a session, the board's MCP tools and Fix it included, starts, approves, answers or cancels a build.
- For now the board offers no re-run.

CI-11. A failed build of mine offers **Fix it**: a new session for the build, by the rules of any object (W-1..W-5), in the build's repository and on its branch; its first message holds the build's link, what failed (jobs, tests, build problems) and the end of the log, cut to a size.

- The log is read with any gh version: one that asks to allow a log's escape sequences (colours, gh 2.108) is asked again with its flag, and the sequences are cleaned before the message (#532).

CI-12. Builds are read by polling (SRC-6), with requests bounded by count: my latest builds, each session branch's latest, the last two of each configuration I build on a shared branch; a build that runs is read again until it ends, and there are no webhooks: the board is local.

- A CI that cannot find my builds by itself (Jenkins) reads the jobs its connection names (else its top-level ones, a bounded number), and in a multibranch job only the branches of my sessions and the shared ones.

CI-13. Each CI is a source kind in the one model of sources (CFG-1): `teamcity`, `github` (Actions are part of the GitHub source), `gitlab`, `gitea` (Actions are part of the Gitea source), `jenkins`; there is no separate section for CI.

- Each kind has its entry in the reference (its fields, their values, what is required: CFG-7), a Check (CFG-28), a form in Settings, the config tools for Claude (CFG-4, CFG-21), and `discover` finds it: hosts seen in the sessions, a CLI on this computer (CFG-8).
- Secrets are references only (CFG-4).

CI-14. On a session's card the builds of its branch are the same objects (CI-1), grouped as the CI groups them (a TeamCity chain, a workflow's jobs).

CI-15. A CI's requests of one read go out at once, up to 6 together (#575): GitHub's repositories, TeamCity's branches and shared configurations, and the CIs themselves; the answers are taken in the order a loop would take them, so the same build wins (CI-6), and one repository that fails is still not all (SRC-10).

- A read of many sessions' branches takes seconds, not minutes, so the header's check (RAD-19) is not held by the builds.

## Configuration

How the user sets the board up, the first time and later, and what Claude knows to do it.

### Words

- **Config:** `config.json` in the board's data directory; the one place every setting lives.
- **Settings:** the ⚙ window of the page, its tabs and fields.
- **Configure skill:** the Claude Code skill that changes the config for the user (`/mycenter:configure`, and
  `/mycenter:onboard` for the first setup), through `bin/mcconfig.py` only.
- **Reference:** what the board knows about its own settings, in one place in the code: for every key its path, type,
  default, allowed values, what it does in plain words, its place in Settings and an example; and recipes for the
  common tasks ("hide reviews from bots", "connect Jira", "add a list").

### Rules

CFG-1. One config, three ways to it: the file, Settings, the configure skill.

- Settings and the skill write through one gate: a change is checked before it is written, kept in the history with who made it and why, and can be undone.
- A change of the file by hand is read at once, and its problems are shown on the page.
- A file that cannot be read leaves the last good config working, and the board refuses changes through it until the file is fixed.

CFG-2. Settings cover the common settings.

- Where a setting is easier with Claude (rules, lists, several sources at once), Settings say so and offer Claude there: by the tab's one "Set up with Claude" in its title, which then gives Claude that setting as its context (#350); the line that says so is a hint, with no second button.

CFG-3. Claude can be asked from any place in Settings: a tab, a section, a field, a failed check, a source's error, "why is this here".

- The session gets that place as context: the tab and the field, its current value, the error or the item.
- Unsaved changes are saved first, so Claude sees what the user sees.

CFG-4. Claude changes the config only through `mcconfig.py` and the board's config tools (MCP-8) and never sees a secret: secrets go in as references (`keychain:NAME`, `$NAME`), and the user stores the value with one command outside the chat.

CFG-5. The reference is the skill's knowledge.

- The skill reads only the part it needs (`mcconfig.py schema <section>`); it holds no copy of the config's structure in its own text.

CFG-6. The cheap way is the usual one: the first look (`overview`), the reference for the section, the change with its check (`patch --test`); "why is this here" through `explain-*`.

- The skill reads the code only when these do not answer, and such a case is a gap in the reference, to be filled.

CFG-7. The reference is always current: a test fails when a key of the config or a field of Settings has no entry, when an entry names a key that is gone, or when a skill names a key or a command that does not exist.

- The the table of keys (docs/configuration.md) agrees with the reference by the same test, or is made from it.
- The reference also holds the values a setting takes and the keys a source cannot do without: the check of a config (`validate`) reads them from it, the skill gets them with the section, and a test fails when the page's choices (themes, languages, where sessions open, a mail server's sign-in, the Radar's places) differ.

CFG-8. Find, propose, then ask.

- Before any question the skill looks at what is known (`discover`: past sessions and this computer; `choices`: the filters, boards, folders, labels and views the user already made in the sources) and proposes from it.
- It asks only what it cannot find (a login, which of the found hosts is the user's), one question at a time, with options to pick from.

CFG-9. The skill speaks the user's language, not the config's: no JSON and no key names unless the user asks.

- Before a change it says what will change on the board; after it, it shows the result (`preview-*`, `explain-*`: "these 12 issues now go to information").

CFG-10. A change that moves items (rules, lists) is previewed before it is written; any change can be undone, and the skill says how.

- The first change on a fresh board undoes too: the empty config before it is in the history (#808).

CFG-11. The configure session runs on a model of its own, `configure_model` (default sonnet): it mostly calls the tool, and a cheaper model is enough for that.

- An empty value leaves the user's default model.

CFG-12. A change of the file by hand is in the history too ("by hand"), found when the board next looks at the history or changes the config; it is undone like any other, and undoing a later change does not undo it.

CFG-13. The configure session works in the board's data folder (`~/.mycenter`), not in the plugin's: that one is a new folder with every version, and Claude would ask to trust each of them.

CFG-14. When Claude changes the sources, the board's note of the change also says what it gave, from the board's own data: that the Radar still checks them, a source's error, or what the Radar holds now by action ("Radar: Review 3 · My PRs 1"), or that nothing waits.

CFG-15. The board tells about a newer version it has confirmed and the next step for the way it was installed: a newer plugin version on disk while an older board runs (it moves to the new one with the next session's start, or now on the user's word), and, for the plugin, whether Claude Code updates it by itself.

CFG-18. A board installed as the plugin from GitHub reads, once a day, the version on its own channel there (the branch its marketplace was added with: `#release`, or the default branch): one file, with nothing about the user sent; a failed read says nothing and keeps the last one.

- A version there newer than the one that runs and than any on disk is told in the same strip, "MY CENTER 0.4 is out", with what is new and Update: on the user's word Claude Code fetches it (the marketplace, then the plugin) and the board starts again on it; a failure says claude's own words.
- A version already on disk is told as in CFG-15 instead.
- Settings shows the same next to the version, and "Check for updates" reads it now.
- Off with "Check GitHub for a new version once a day"; a board from a folder (and the demo) never reads it.

CFG-19. On and off mean the same from Settings, from Claude and in the file.

- A part's section switches it on, an empty one too (`"prs": {}` shows PRs, as Settings shows the switch on); null or no section switches it off.
- GitHub is on by default: null switches it off, and a change from Claude with `"github": null` switches it off too, instead of taking the key out and so bringing the default back; for any other key a null in a change takes it out.

CFG-20. Undo takes back one change and only it: the settings it changed go back to what they were before it, and what later changes did stays.

- When a later change touched one of the same settings, the undo is refused and names them: undo the later one first.
- A list is compared item by item while its length is the same, so an edit of one item and a later edit of another do not touch.
- An undo through a list item is refused when the list's length changed since, or the item at its index is another one (its url, name or user differ): an index alone never names a server (#808).
- Bringing back the whole config as it was before a change, later changes too, is another operation (`rollback`), only on the user's word.

CFG-21. What Claude is told the board can do, it can do.

- `choices` names the sources it covers (Jira, GitHub, Slack, Linear, GitLab), and for any other source, mail among them, answers that it has none to offer, not an empty list that reads as "the user prepared nothing".
- A change from Claude that the board would drop is refused with what does work, not saved as if it took: mail rules and mail lists (MAIL-6) among them.
- "Not right" on a mail tells Claude what decides a mail (my names, robots' senders, a mailbox read or not), not to write mail rules.

CFG-22. What Claude says a change gave rests on reads that began after the change was saved, not on a read that was already going or done: the save answers with its time, `status` says of each part whether its last read began after a given time (`fresh`), and `patch --wait` waits for every part that is on (two minutes at most) and names the ones not read yet.

CFG-28. A check names what it checked.

- Each switched-on connection of a source has an id with no secret in it (a Gmail's address, a calendar's name, else the host), listed in `status`.
- Asked for one, a check is of that one; asked for a kind with several, it checks them all, passes only when all pass, and gives each one's answer.
- With several mailboxes, a mail error says whose it is.
- A change saved before its check failed says it is saved.

CFG-29. Settings group its tabs by what the user comes for (#286).

- The board: General (language, how the board starts, updates), Appearance (the theme, the sessions' colors), Sources, Agents and sessions (the agent for new work first, then one table with a column per agent, #438: its switch, where its sessions open, the new sessions' settings it supports; then each agent's Advanced, folded; AG-9), Where to work (folders, worktrees, the task keys).
- The features: Radar (its strip only), Helper (which model helps, the Radar's check and the recaps it does, and what it costs), Mail, Tasks (with a task session's first message, its example shown on a click), Calendar, Lists, Pull requests.
- One style heads a part of a tab (an agent's name), another the parts inside it.
- General opens at once: the themes' previews are drawn only when Appearance opens.
- A setting keeps its key wherever it is shown.

CFG-23. Claude checks a draft as Settings does, before it is written: what a Tasks group would show (`preview-group`: the count, the first tasks, its link) and what a list's queries find (`preview-query`: per source the count and first titles), or the error; nothing is saved.

- A draft that finds nothing or fails is fixed before the patch.
- Where a saved list's items would go under new rules stays `preview-list`.

CFG-24. Claude goes by what the user asked, not by how empty the board is.

- A request to set the board up, or none, is the guided first setup (RAD-15).
- A request for one thing (a source, a theme, why an item is where it is, an error) is done directly, on an empty board too: only what it rests on comes first (the source it needs), with no language or Radar-goal questions; one line at the end offers the rest of the setup.

CFG-25. Any change can be seen before it is written, as a difference on the board, not in the config: the board works out the Radar from what the sources read last under the saved config and under the draft, and says which rows leave and which come (with their names and counts), what changed Tasks groups would show now, and which parts are read by the sources, so their full effect shows only after the next read.

- Nothing is saved: not the config, not the strip's memory; no model check is asked for a row the draft brings.
- CFG-10's preview is this one.
- In Settings, Save first shows it (rows that leave or come to the Radar, Tasks groups) and a second Save writes the same settings; a change that moves nothing on the board is written at once.

CFG-26. A setting is fixed from the row that shows the problem.

- A Radar row's menu has "Don't show such" and "Always show such": the board proposes the rules itself (by the row's author, by where it is, by both; for a mail, its sender as a robot's, as there are no mail rules), each with what it would do on the Radar now (CFG-25).
- A pick writes that rule first in the attention rules, as a change of its own in the history, and the toast offers Undo (CFG-20).
- What the board cannot make goes to Claude with the row ("Describe it to Claude").

CFG-27. The board proposes a setting when it sees a reason, one at a time, as a quiet line at the head of the Radar: rows of one author or place (a mail: of one sender) marked seen 3 times in 30 days, when no rule decides them yet ("Don't show such?"); a source failing for 30 minutes (a read that raises fails too, whatever it read before, and its error is the exception's words: #610); an attention rule that decided nothing for 14 days ("Remove it?"); a list that found nothing for 14 days.

- A change of the config shows its effect on the Radar (CFG-25) and is applied as one change of its own in the history, built from the config of that moment, with Undo (CFG-20); the rest goes to Claude.
- "Not now" silences one for a week; radar.suggest false switches them off.
- What it counts is kept from the change that brought it: a signal over days shows only after those days.

CFG-30. A list's editor (#478) asks where to look as **chips**: one per connected source (SRC-13), and one for a source no longer connected while the list still has its query, marked so; its query is kept and saved.

- A list may have several.
- A chosen source shows its one query field with its example; its refinements (which Jira, a GitHub project and its view and filter, a Linear view or filter) are folded under it.
- Clicking a chosen chip takes the source away with its query.
- Under the sources: the rules, with what the list's last read would place (always in sight); what waits for me goes to the Radar, the patterns of a question and what counts as news are under "More".
- The name and "what to watch" in words stay first.
- One button writes the queries from those words: for the chosen sources, or, with none chosen, for every connected one, Claude picking where to look (a query it writes lights its chip).
- It replaces queries already there; what it replaced comes back in one click ("Bring back the old ones").

CFG-17. An open page follows the board: when the board starts again on another version, the page loads anew within seconds, so it never shows the new board with the old page's look; not while a window is open, a search is typed or a pane is being moved (then a little later).

CFG-16. The board counts what its own model calls cost (the recaps, the note written when a session is closed (S-17), the Radar's check, the queries for lists, a handoff), as Claude Code reports each call: tokens and the cost at API prices.

- Settings → Helper shows them by feature for today and the last 7 days, with where each one is turned off, and says that with a subscription nothing is charged separately but the same limit is used.
- Its sum is called the board's, and the tab says that the working sessions are not in it.

### Versions and releases

REL-1. A version is numbers: a release has two parts (`0.2`), the builds on `main` after it three (`0.2.1`, `0.2.2`, …).

- The board and its start hook compare versions as numbers: `0.2` is newer than `0.1.300`, `0.2.1` than `0.2`, `0.3` than `0.2.5`.

REL-2. The board is installed from the release channel (`fishinitself/mycenter#release`), so only a release changes a user's version; `main`, every merged change, is for working on the board.

- How a release is made: `docs/releasing.md`.

REL-3. The board holds no dead code (#485): a top-level function or constant of the page's scripts, a CSS class, a message key, an icon, a top-level Python function or class that nothing in the board reaches is removed with the change that left it, not kept for later.

- Code reached only from the tests is dead too.
- A name the code builds (`"lane-" + lane`, `t("lbl_" + code)`) counts as used by its prefix; a key the server or the settings' reference names counts as said.

## Mail

The board is not a mail client. Mail is one more source of events for the Radar: a person wrote to me. Everything
else about mail (reading it, sorting it, flagging, deleting, searching) is the mail client's.

MAIL-1. The board reads the unread mail of the inbox of each mailbox (Exchange, Gmail) and never changes it: it does not mark it read, flag, move or delete it.

MAIL-2. A mail is a candidate when a person wrote it to me: one of my names (`my_names`, else the mailbox's) is in "To", and the sender is not a robot (`robot_patterns`, else the built-in list: no-reply, notifications, Jira, GitHub, TeamCity...).

- What passes and is not a person's (a mailing list, a vendor) is for the model check to drop (RAD-4, RAD-5).

MAIL-3. A candidate is a row of the strip: `message`, or `task_mail` when the model check says it asks me for new work (RAD-2).

- It leaves when I read the mail in my mail client (RAD-8), or when I mark it seen.

MAIL-4. A robot's mail is not shown anywhere.

- It only makes the board read pull requests and issues again sooner: the object it is about shows its own news.

MAIL-5. A mail is an object like the others on the strip: its menu opens it in the mail client, starts a session for it or hands it to one; when its subject or text names an issue a live session works on, the row is marked with that session (RAD-7 "In work").

MAIL-6. There are no mail lists, mail rules, folders, labels or mail searches on the board, and no count of unread mail: what is not a candidate is not on the board.

## Agents

The board is for coding agents, not one: Claude Code first, Codex next (#247).

AG-0. The board is for coding agents, not for one of them (#288).

- Every feature works with each agent the way that agent can do it: its sessions, starting and resuming them, giving them texts, the helper model that reads them, the board's own setup sessions, the tools in its sessions, the plugin and its start, the texts on the page and the docs.
- Claude is assumed nowhere: not in a code path, a text, the install, the setup or the start; a rule or a text says "Claude" only about Claude itself (its app, its account, Claude Code).
- Where an agent cannot do something, the board does not offer it and says why (AG-3).
- The exceptions, each with its reason (the tag is what the agents' matrix names, AG-7); only what an agent cannot do is one, never what the board does not do yet (that is a gap):
  - `handoff`: a hand-off of an issue to a new session is Claude's (CX-13): it forks Claude's conversation;
  - `helper`: Codex's conversations go to no helper model (CX-7, AG-2): no recap, no close note;
  - `settings`: a Codex session has no model or compact from the board (CX-21): Codex gives no way to set them from outside (its color the board keeps itself, CX-7).
- A source's text goes only to the agents its rule allows (SRC-12): a rule the user sets, the same for every agent, not an exception: for example Teams only to Claude, under the organization's account (CX-15, TEAMS-7).
- A new feature answers, before it is built: which agent does the work, which helper reads the text, what the page names, what the docs say for each agent, and which of these exceptions it adds to, with its reason here.

AG-1. The board works with its agents' sessions through one layer (`mycenter/agents`): a registry of agents, each a provider that gives the same things (its live sessions, start, resume and fork, give a live session a text, take a desktop app's session off the board, wait for a desktop app to show one).

- Every session the board shows says whose it is (`agent`).
- Every view that offers a session for an object sees every agent's live sessions (`board.base.known`, #810), never one agent's list standing for all; a hand-over asks whether its session lives right before it sends, so a row made while it was closed never resumes a live one.
- Claude Code is the first provider: its sessions come from Claude Code's session registry and transcripts, and the board does for them what it did before the layer (#261).
- A session keeps its own agent: resume and fork go to it whatever the agent for new work is now; a closed session with no name is Claude's (#427).
- Each agent can be turned off, Claude too (`claude.on`, `codex.on`, #444); the last agent on cannot be.
- An agent that is off is not on the board: its live and closed sessions are not shown, its transcripts are not read (nor searched), and nothing of its own is offered (the header's agent switch, handing a session to it, its Advanced).
- New work (CX-10) and the helper's jobs (CX-13) go to an agent that is on, whatever their setting names.
- A session whose agent is off says so when the board is asked to act on it ("Claude is turned off on the board"), and is never given to the other agent silently.
- The board's own setup sessions still go to Claude while the agent for new work is not set up for them (CX-12): the config guard comes first.

AG-2. Three things are kept apart: the agent that does the work (Claude, Codex), its host (a terminal tab, its desktop app, the board's own server) and the helper model that writes the recaps, the Radar's checks, the hand-offs and the lists' queries.

- Working in one agent does not mean the helper is the same provider; text goes from one provider to another only when the user chose so (SEC-4, SEC-16, TEAMS-7).

AG-3. What the board offers for a session depends on its agent and its host: focus, new, resume, fork, send a text, send it for the end of the turn, close, take off the board, rename, color, compact, model, hand over to a new session (#627: the page offers Hand over by this, never by the agent's name).

- A provider says which of these a host allows; one it does not allow is not offered, and an agent that can do more keeps it.

AG-3a. **The page asks the server, not the tab** (#329).

- What the page offers for a live session (the card's menu, the properties window, Close all's dialog) comes from the server's answers: the session's `caps`, and what the power switch does with it (`power`: close its tab, take it off the board, or leave it).
- The page never decides it from the session's tab or host itself, so Close all's dialog says what the power switch then does: a session in a terminal is closed, Codex's too (CX-23).
- Its tab and host still say how to reach it (a tab, its app's link) and where it runs (the app's mark).

AG-4. Nothing outside the layer and the sessions' own code calls an agent's own mechanics (its session registry, its launch and resume, its queue, its desktop app's store, its command line for the helper): a new agent is one more provider, not changes all over the board.

AG-6. Each agent says where its new and resumed sessions can open (its desktop app, the board's terminals: iTerm2, Terminal, tmux) and keeps its own choice (`open_in` for Claude, `codex.open_in` for Codex): a new tab opens in the terminal the session's own agent names (#299).

- Settings show one table, a row per place and a column per agent, a choice in each column; a place this machine does not have is greyed out and says so.

AG-7. **Every feature for every agent** (#332).

- A test holds a matrix: its rows are what the code has (every route of the server that acts on a session, every action of AG-3, every stage of a session's life: live, a task's earlier sessions, the archive, search, its agent turned off), its columns every agent of the registry.
- Each cell is one of: a test that checks it (for an agent other than the default, one that names it), an exception of AG-0 (its tag), or a gap of the Gaps below with its issue.
- A new route, action, stage or agent without its cells fails the test, as does a route said to keep to the board's state whose handler reaches an agent.
- Not yet is a gap, never an exception.

AG-5. The page's texts name no agent of their own: a text about a session says its agent's name; one about new work the agent for new work (`agent`, CX-10); one about the board's setup sessions or its helper model the agent that does them; a list of sessions is "Sessions".

- Only a text about Claude itself (its app, Claude Code, its sign-in, closing its sessions) says "Claude" (#269).

AG-8. The agent for new work (`agent`, CX-10) is part of the sessions' header's new-session button (#427, #466): while more than one agent is on it is a split button, "+ Claude session" and its ▾, whose menu ("Agent for new work") switches the agent, the one in use checked; with one agent on it is "+ session" alone.

- Nothing beside it reads as a filter of the list of sessions; in a narrow header it is "+" alone and the agent stays in Settings.
- It is the same setting as Settings'; its toast says which agent takes new work now.
- Handing a session to the other agent (#431; a live card's menu, ⇄ on an open closed card, while both are on) is a new session of that agent in the same folder, through the usual new-session window: its first message is a draft the user edits (what it was about, its branch, where it stopped, its history's file to read), and nothing goes before Start.
- No history is converted and nothing is synced.
- A closed card says its agent as a live one does.

AG-9. Settings' agents tab asks the same of each agent, side by side (#438): the agent for new work comes first (the same setting as the header's switch), then one table with a column per agent and the same rows: on the board (each agent's switch, its column greyed while off), where its sessions open (AG-6), and its new sessions' model, effort and permissions, each a list with the agent's own first (Codex's models: the one its config.toml names, read only, and the user's `codex.models`, #445).

- The lists are the agents' own (#462): Claude Code tells its /model list in its answer to an initialize request (`claude -p` in stream-json, no prompt, none of the user's settings: no model is asked), Codex in `model/list` of its app-server; each model with the efforts it supports.
- A model's list shows its main models by name, the user's own names, and the rest under "More models"; the effort list is the chosen model's (none chosen: the agent's default model's, its default effort named), and a model with no effort greys it.
- The board asks each agent when it starts and again after a day (a failed ask in ten minutes, keeping the last list); with no answer the built-in lists stand.
- A card's menu offers Claude's main models and efforts unless the user set `models` or `efforts`.
- On the board is a switch for each agent (#444): an agent off greys its column and hides its Advanced; the switch of the last agent on is disabled and says why.
- Claude's go as `--model`, `--effort`, `--permission-mode`; Codex's as `-m`, `model_reasoning_effort` and its sandbox (read-only, workspace-write, or auto: `--approve-for-me`), never danger-full-access or the bypass, as Claude's never bypassPermissions: tasks carry text from mail and chats.
- Empty is the agent's own setting.
- Only a new session started in a terminal gets them: a resumed or forked one keeps its own, and the desktop apps' new sessions take the app's own (the table says so for Codex).
- The config tools set Codex's too (`codex_model`, `codex_effort`, `codex_permissions`).
- Each agent's Advanced is below.

AG-10. **No answer is no news** (#766).

- When an agent's source of live sessions does not answer (Codex's app-server down or timing out), its list is not known: the agent says so (`blind`).
- The board shows its last list (for 30 min at most) with each card dimmed and saying it is the last known state.
- Nothing irreversible follows from a session missing from a list that was not given: an assignment working in it stays working (ASG-11) until the agent answers again and its next answer decides.
- An empty list the agent did give still means its sessions ended.
- A list cut at the poll's budget is not known whole either: who is missing is not taken as gone, while the statuses it gave are now's (no stale mark) (#851).

## Codex

Codex is the board's second agent (#247): its command line and its desktop app (in ChatGPT.app). For now the board
shows its sessions, goes to them, gives them texts, and starts and resumes them.

CX-1. Codex's sessions are on the board when the user turns them on (`codex.on`, Settings, Sessions) and the `codex` command is there; off by default.

- Each card says it is Codex's.
- With Codex on, Claude can be turned off: someone who works only in Codex then sees only Codex's sessions, and the board's new work and helper go to Codex (AG-1, #444).

CX-2. The board learns Codex's threads from Codex's app-server, the protocol its own apps use, read only (`thread/list`).

- When the daemon of Codex's command line runs, the board asks it: it holds the command line's threads, so it says which one works, waits for an approval or waits for an answer.
- The board never starts that daemon; without it, a `codex app-server` of the board's own answers from the same store, with no live status.

CX-2a. **The daemon is tried again** (#688).

- A daemon socket that did not answer (a timeout, a daemon that crashed) is not given up on: the same socket is tried again after 10 s, then 30 s, 60 s and every 300 s, and a changed socket at once.
- Meanwhile the board's own app-server child answers without live statuses; when the daemon answers again, its live statuses (waits for approval or an answer) come back.
- Connecting and its answer to initialize are one try (#703): a daemon that takes the connection and stalls is closed and backed off the same way.

CX-3. The board's own Codex threads (its client name starts with "mycenter") and the threads of Codex's subagents are not sessions of the user's: they are not on the board.

- Nor are the threads another agent's session runs through Codex (the Codex plugin of Claude Code, client "Claude Code", #429): they are part of that session.

CX-4. What a card shows of a Codex session comes from the thread's history (its rollout file), read like a Claude transcript: the dialogue, the last answer, the issue keys, the tool call that waits for its result; the text Codex adds for itself (its context and instructions) is not the user's words.

- A long history is read from its tail.
- If that tail lacks a subject, look back up to 8 MiB once for the latest substantive request (CARD-38).
- Later updates read only what is new.

CX-5. A thread that is not the daemon's (the desktop app holds its own) works while its history has a started turn with no end and was written in the last 30 minutes; else it is done.

- From outside, an approval the desktop app waits for looks like a running command: such a session shows as working, and the user sees the wait in Codex.
- A turn can be longer than the part of the history the board reads (a megabyte from the end): whether one runs is read back from there, so a board started in a long turn does not take it for ended, and a call left open outside a turn is not a wait for the user's permission (#290).
- The desktop app's numeric character references in the texts (`&#x20;`) show as the characters.

CX-6. A command line session is on the board while its terminal runs `codex` in its folder (`-C`, else the process's; a `codex resume <id>` its own thread; else the newest thread of the folder takes the newest terminal), however long ago its last turn (#505), and the card goes to that tab.

- A thread of the desktop app is on the board while it works and for `codex.live_hours` (8) hours after its last turn; going to it opens it in the app (`codex://threads/<id>`).
- A terminal that runs `codex resume <id>` keeps its row when the thread is past the list's cut: the thread is read from its own file (#851).
- A terminal that names its thread works in its own folder (`-C`, else the process's), not where the thread began: its row, and housekeeping's look at who works where, say that folder (#857).

CX-6a. **A terminal that names its thread is that thread's** (#789).

- A terminal running `codex resume <id>` goes to that thread before any thread looks for one by its folder.
- A newer thread of the same folder whose own terminal is gone never takes it: the resumed session keeps its card and its tab, and Close types into its own terminal.
- Only `codex resume <id>` names its own thread: its terminal is that thread's even when the thread is not in the list (cut at its newest threads, or gone), and no other takes it by folder; `codex fork <id>` runs a new thread, and its parent never takes its terminal (#812).

CX-7. The board offers for a Codex session what Codex can do (AG-3): go to it, give it a text, start and resume sessions, a fork in a terminal, rename and close (CX-21), and its color: Codex has none, so the board keeps it (#438): the card's menu sets it, its card, its closed card and its terminal tab show it, and until one is chosen it is the one from its id (S-3), the same on the page and the server.

- No model or compact (its new sessions' are in Settings, AG-9), and asking for one of them says Codex cannot do it from the board.
- Close all closes Codex's sessions too, and the power switch opens them again (CX-23).
- Its conversations never go to the helper model: no recap, no close note, no hand-off (AG-2).
- The board's tools for the user's sessions (what waits, who works on a key) list Codex's sessions as they list Claude's, with their last words: the user's own session asked.

CX-8. A text for a live Codex session (Ask, a reply, a task) goes through Codex's own queue (`codex queue`): whoever holds the thread (its desktop app, the command line) runs it when the thread is free.

- The board does not wake the thread with a link: that sends the input box's text again.

CX-9. New and resumed Codex sessions open where `codex.open_in` says (AG-6): the ChatGPT app (the default), iTerm2, Terminal or tmux, its own choice and not Claude's.

- In the ChatGPT app: a new thread in the folder with the text in its input box, which the user sends; a resumed one is opened and its text queued (CX-8); a fork is not offered there.
- In a terminal: `codex -C <folder> <text>`, `codex resume <id> <text>`, `codex fork <id>`; the text comes from a private file, not from the command line the tab shows.

CX-10. New work from the board (a task, an issue, a PR, a new session, Ask with "new") goes to the agent the `agent` setting names while that agent is on, else the one that is on: Claude by default, Codex only while it is on, and Codex when Claude is off (#444).

- The board's own setup sessions follow CX-12.

CX-11. The board's plugin installs in Codex from the same repository (`codex plugin marketplace add`, `codex plugin add mycenter@mycenter`): its skills (configure, onboard), its tools (MCP-1..9) and its hooks (start the board, the config guard, which also stops Codex's `apply_patch` on the config).

- Codex runs a plugin's hooks only after the user trusts them (/hooks).
- Both plugins carry one version.

CX-12. The board's setup sessions ("Set up with…", ?, a fix) go to the agent for new work when it is ready for them: its plugin is installed and its config guard trusted; else to Claude.

- The page names that agent ({C}, AG-5), and when it is not the agent for new work it says why (#303): that agent is off, the board's plugin is not installed in it, or it does not trust the plugin's hooks yet; in the button's tooltip and under the agent for new work in Settings.

CX-13. Each agent's conversations go only to its own vendor's helper (#271): Claude's sessions' recaps and close notes to Claude (`claude -p`), Codex's to Codex (`codex exec`), so Codex cards get recaps too; one call never mixes agents.

- The jobs that read no session, the Radar's check and the lists' queries, go to the `helper` setting's (claude by default; codex only while Codex is on; codex when Claude is off, #444).
- A hand-off forks Claude's session: Codex sessions have none, since a fork would write to the user's thread.
- Codex's model is `codex.helper_model` ("" = its default).

CX-14. Codex's helper keeps SEC-2 as far as Codex allows: `--ephemeral` (no thread in the user's list, none on the board), none of the user's config, rules, MCP servers, plugins or skills (`skills.include_instructions=false`), no web search, an empty folder, its tools switched off; those Codex keeps (code mode's exec, spawning an agent) fail closed: a mail that asked for `ls ~` got an error and no file.

- The prompt goes on stdin (SEC-5); its tokens are counted with no cost (CFG-16).
- Each helper has its own gate (SEC-15): Claude's limit does not stop Codex's calls, and the strip says whose.

CX-15. Teams text never goes to Codex while Teams' rule names only Claude (TEAMS-7, SRC-12): an item of Teams (src "teams"; both callers of the check say the source) is not queued for the Radar's check while the helper is Codex, and one queued before the helper changed is dropped; the rules alone decide it.

- Ask on a Teams item refuses a Codex session, and a new session for it is Claude's.
- A hand-off is Claude's only (CX-13).

CX-16. The consent to the Radar's model check (SEC-4) is given to one helper: a yes for Claude is not one for Codex, whose text goes to another vendor.

- When the `helper` setting names a helper not asked yet, the board asks again before the check sends it anything; the strip names that helper ({H}).

CX-17. The board's tools work in Codex's sessions too (the plugin, CX-11).

- Codex runs one tool server for all its threads, so no parent process tells the session: each call names its thread (`_meta` `x-codex-turn-metadata.thread_id`), and the board takes it when it is a live Codex session on the board.
- So `take_key` links the key to that thread's card and `who_works_on` leaves that thread out.

CX-18. The plugin may be installed in Claude Code, in Codex or in both; each keeps its own copy, one folder per version, and updates it on its own; one board runs.

- Both agents run the same start hook: it starts the newest version installed in either copy, and replaces a running board from either copy that is older (on a tie the running one stays).
- Restart and the strip of CFG-15 look at both copies.
- Update (CFG-18) updates each agent's copy that has the plugin (Codex: its marketplace, then the plugin again), and the channel is Claude Code's marketplace or else Codex's.
- Codex deletes the folder of the version it replaced: a board whose folder is gone starts again on the newest.

CX-19. The board can start with no agent: the `login_start` setting (macOS) makes the board write a LaunchAgent that runs at login (RunAtLoad, never kept alive) a launcher in the data directory; the launcher starts the newest version installed in either agent's copy (CX-18), or the folder the board runs from, whatever `autostart` says.

- Off, the board removes both.
- It calls no launchctl, and never touches a LaunchAgent made for another data directory.

CX-20. The README, the guide and the setup skills speak of coding agents: install, update, setup and privacy are told for Claude Code and for Codex, each with its own commands (`/mycenter:onboard` in Claude Code, `$mycenter:onboard` in Codex).

- A first setup suggests from both agents' past sessions: the folders Codex's past threads worked in count like Claude's (the first record of each history only; the board's own threads and subagents' left out).

CX-21. The board renames a Codex session in Codex itself (the app-server's thread/name/set, on the user's click): the card, the app and `codex resume` show the name, in a terminal or in the app.

- Close types /exit into a command line session's idle tab, as for Claude (S-17, S-18 for its note); a thread in the ChatGPT app leaves the board until its next turn, and the app keeps it (S-20).
- No model or compact: Codex gives no way to set them from outside (its color the board keeps, CX-7).
- A name given while the session was closed goes to Codex's store when it is resumed (never on a fork, a new thread); not reached, it opens anyway and the name stays the board's (#822).

CX-22. Codex is tested against Codex itself, not only against a format the board wrote (#301).

- Three layers:
  - recorded: the shape of its own session records (every kind, key and type; no text, path, id or address of the user), recorded from Codex's files by `bin/record_codex.py`, read only, and run again after a Codex update. Every recorded kind is one the reader reads or one it passes by on purpose (`codexlog.HANDLED`, `IGNORED`): a new kind fails the tests until it is placed. A turn of records of these shapes, several MB long, reads right from its tail (#290);
  - contract: where `codex` is installed, the board talks to a real one (its app-server, a child of the test) on a Codex home made for the test and thrown away: its threads as the board reads them, a card, a name. Never the user's Codex home, threads or daemon. CI has no codex and skips it;
  - the page: the demo board's Codex (a stand-in whose threads have the recorded shape of a real thread/list; thread/name/set, `codex queue`) in a real browser: its cards, its menu by what it can do, a name and a text that go through Codex, Codex turned off.
- What is not tested this way yet is a row in Gaps.

CX-23. **A closed Codex session** (#333).

- Codex's provider reads its closed threads from Codex's own files (`sessions` and `archived_sessions` under `CODEX_HOME`), read only, while Codex is on (CX-1); the board's own threads and subagents' are left out, as search leaves them (PANE-12).
- Such a thread is in the archive and in a task's or pull request's earlier sessions, named by its agent, and opens again where `codex.open_in` says (CX-9; a fork only in a terminal); one opened again in the app is back on the board (CX-21's leaving ends).
- It is never forked into a hand-off or read by the helper model (CX-13, AG-2), and the board writes nothing into its files.
- The power switch closes Codex's sessions and opens them again as Claude's (S-19).

CX-24. **A command line session whose terminal closed on a question** (#425): Codex's service still holds its thread as waiting on an approval or an answer, but no terminal shows it.

- Its card is in Your turn and says its terminal closed on a question (not an ordinary question); a click, or the menu's first item **Resume to answer**, opens it again (`codex resume`, where `codex.open_in` says), although the thread is still listed; **Close** takes it off the board until its next turn, and Codex keeps it, as an app thread.
- Nothing is answered for the user.

## Session cards

A card shows one session on the board: a live one in the grid, a closed one in the archive. This section says what a
card holds, when, and what its parts do; sizes, colors and fonts are not part of it. The table at the end says where
every part of the card before these rules went, so that nothing is lost.

### Words

- **Folded / open:** a folded session is a row of the Board; opened, the row becomes its card, which shows everything.
- **View:** the Board (key 1, CARD-37), one row per session, or the map (key 2), a tree of the sessions with the one
  in focus open to its links (PANE-7, #483, #500).
- **Head:** the session's name, its turn with the time in it, its alerts and its menu.
- **"You":** the user's last request to the session, in one line.
- **"Now":** what the session does now, or what it wants, by its turn.
- **Tree:** the session's objects as nodes: a task, its branch, the branch's pull requests and build chains, and groups.
- **Summary line:** the tree's roots in one line, with the state of what is under them.

### What a card holds

CARD-37. **Session board** (#320, key 1).

- A folded live session is a row of two lines: identity (CARD-41), goal and context (CARD-38), state and elapsed time when known.
- Rows keep session order.
- Opening, going to the session and its menu work as on a card.
- No issue is required.
- Search includes the goal.
- Use the agent’s goal (MCP-9), then the task from the latest enabled recap for this session (REC-2), then the latest substantive request shortened to 100 characters, finally the name.
- Shorten bare GitHub and Bitbucket pull request links to repo#number in the local request before clipping it.
- Leave the transcript and search text intact.
- No extra model call.
- Only a busy session shows a recognized running action (read, edit, web search, test, build, push or create a PR), otherwise “Working”.
- A question, approval, snooze or other turn takes precedence immediately.
- Idle says only that the turn ended, or, when the session offers a next step (💡, TURN-17), that it offers one, its words on hover.
- Tool arguments stay out of the row.

CARD-38. **Session context** (#335, #336, #337).

- Claude and Codex use the same evidence.
- Keep the last substantive request separately from the visible dialogue tail.
- A whole instruction such as “run it”, “давай интегрируй”, “lanjut” or “συνέχισε” continues it.
- A request with an object starts a new subject.
- A standalone choice or rejection (“option 2”, “1 не вариант”) also continues the topic.
- Use only the request inside an attachment prompt.
- Strip inline image placeholders such as [Image #18] before deciding whether the request continues the topic.
- Preserve Markdown link labels.
- An attachment alone supplies no title.
- Ignore choices and attachment headers in fallback names and recap titles.
- Keep the latest recap topic (#352) even if a new request has its own subject.
- The topic may lag until the next regular recap.
- A new explicit goal takes priority immediately.
- If recaps are off or absent use the local fallback.
- Reading the topic must never queue work, change the recap prompt or call a model.
- Only the matching turn may supply a result.
- Activity and questions always reflect the live turn.
- Keep an explicit goal over skipped refreshes only if every intervening prompt continued it.
- A restart recovers the subject from the available transcript or index, never an old in-memory goal.
- Without a subject use the session name.
- Preserve the actual prompt and original dialogue for other views.
- For a question show the current visible question.
- For idle, prefer a matching enabled recap's result, then the first line of the current visible reply.
- Do not infer success.
- Never reuse an earlier reply after a new request.
- For work, approval, snooze, unknown status, missing or duplicate detail, center the goal vertically.
- The identity stays visible.
- Never use tool calls, output records or thinking as detail.
- Keep time tied to the busy interval during work and to the later of status change and last reply otherwise.

CARD-39. **Board layout** (#338, #340).

- Folded sessions share a surface with thin separators.
- Its rows are 50 CSS pixels tall across themes.
- At least 14 fit at 1920 × 1080 with the default panels.
- Align status and elapsed time in separate columns, stacked on narrow rows.
- Long titles and missing times do not change row height.
- Preserve optional project colors, the front-session mark, menus and expansion.
- Suppress duplicate name and goal lines differing only by case or trailing punctuation.

CARD-40. **Attention filters** (#339).

- On the session board the waiting, working, idle and snoozed counts narrow only this view.
- Exclude snoozed from idle.
- Counts reflect the board query before the state filter.
- Keep the active filter available at zero.
- Pressing it again or leaving the board restores the full selection.
- Switching states preserves session order.
- Your Turn, the waiting menu, Radar and search stay independent.

CARD-41. **Recognizing a session** (#405).

- Identity tells which work this is.
- The goal tells what the agent is doing now.
- Progress describes the current turn.
- Keep them separate for both agents.
- Changing the goal, reply, recap or terminal focus alone must never replace the identity.
- In the folded session board use a fixed column for the session's name and task (S-22), then the project.
- Ignore mentions.
- Link a key when its tracker is known.
- Show the agent and, when available, the related PR or the key.
- Keep the goal and progress in the middle and state and age at right.
- On the narrowest rows keep identity and goal on separate lines, with progress available on expansion.

CARD-42. **Waiting longer stands out more** (#484).

- A Board row whose session waits for me is tinted; from 10 minutes of waiting the tint is stronger with a thin bar along its left edge, from an hour stronger still with a wider bar.
- The step follows the time on the row's clock, without a new state of the session; the state's text keeps its contrast on every step in every theme.

CARD-1. A folded session answers two questions: does the session need me, and what is it about.

- It is a row of the Board (CARD-37, CARD-39); everything else is in the open card (#483: the folded cards, their three sizes, the list and "Fill the screen" are gone, the Board does what they did).

CARD-2. The open card holds the head (CARD-3), the recap (REC-5), "Now" while the session works (CARD-4), my last request and Claude's last words whole (CARD-5), background tasks, the tree (CARD-10) and the properties.

- A folded archive card is one line: the head and the summary line (CARD-9).

CARD-3. Alerts are the facts that need the user, as marks in the head's line, each named in its tooltip: a context half full or more, quiet (M-11), better handed over (W-10, a closed session), snoozed until (M-9), commands queued for the session, background tasks (marked forgotten after 3 hours).

- The other attributes (directory, model, effort, age, version) are in the open card only.

CARD-4. "Now" follows the session's own turn (M-8): while it works, the step that runs (the tool and what it runs on: the command, the file) and for how long, with Claude's words of this turn above it (none from before the last prompt).

CARD-5. The open card shows Claude's last text whole, as Claude wrote it (markdown), with the request it answers above it; a session that stopped says where, from the recap Claude Code wrote when it is newer than the last text.

CARD-6. A reply to a session is on demand: "Reply…" in a card's menu, and a ↵ in the head of an open card whose session waits for me, open a one-line box; Enter sends the reply the way an "Ask Claude" goes: typed into the session's tab once its input box is emptied (S-10), queued while it is busy, and for a session in the Claude app put on the clipboard with the app opening the session.

### The objects of a card

CARD-7. The server decides each object's role for the card, once, and the page draws it: **own** (the session works on it, M-1; a pull request of its branch, or one it created that is open or that it names), **has its own session** (another session carries it), **mention** (M-2), **hidden** (M-10).

- An object has one role on a card.

CARD-8. The objects form a tree.

- An own task is a root; under it its branch (its key in the branch's name, or the session's branch when the task is linked by hand); under the branch its pull requests and build chains; under a chain its builds.
- An own object with no task (a pull request, a mail, a Jira question carried by M-1) is a root of its own.
- Then the groups: done (the finished roots, a closed issue or a merged or closed pull request, when there are two or more of them), with sessions of their own, mentions, hidden.

CARD-9. The summary line of a folded archive card shows the roots, pull requests the newest first, and what under them needs a look: a pull request or a question whose turn is mine, a branch with no pull request yet (not one named after its task's key: the key says it), a red or running chain.

- The groups (done, in other sessions, mentions, hidden) are in the open card's tree only.

CARD-10. The open card shows the tree; each node and group folds.

- Every group is folded at first.
- What is open is kept in the browser.

CARD-11. The objects M-1 gives a session are nodes of its tree, not blocks of their own; their turn raises the session's as M-8 says.

- Their actions are in the node's menu, in the order of every menu (#145): what it is, open it, ask Claude and what its role allows, then "Seen" (the Radar row's own word and act).
- A carried object is the session's own, so it has no "Remove from this card" (CARD-12).

CARD-12. What can be done with a node follows its role (the table).

- Any task or pull request can be split off, not only one the board's pull request list knows.
- A branch and a build only open.

| Role | Actions |
|------|---------|
| own | open; unlink a task linked by hand (M-10) |
| has its own session | open; go to that session (live: its tab, closed: resumed); hide |
| mention | open; make it own (link by hand, M-10); split off into a new session (W-7); hide |
| hidden | show again, one or all |

CARD-23. A node shows its object's title to the right of its key: an issue's summary and state from its tracker, a pull request's title; an issue done in its tracker is dimmed.

- In a group each object is a line of its own, with its title.
- Titles come in the background (an issue from its Jira, one search per instance; a pull request from the board's list or its branch's lookup, else by its own link with how it ended, merged or declined) and are kept an hour; a card never waits for them, and a node whose title is not known yet shows its key alone; an issue its tracker says it has not shows "not in the tracker" (a tracker that could not be asked is asked again later).
- The summary line keeps the keys; a title is its tooltip.

CARD-13. The pull requests and builds of a branch are looked up for every branch but `master` and `main`, the same branches the tree leaves out.

### Clicks and menus

CARD-14. A click on a live session's card goes to the session (its tab, or the Claude app), at once: no double click waits behind it.

- A right click, or the ⋯ that shows on hover, opens its menu where the pointer is; it is so on a row of the Radar too (RAD-11g).
- It is so in every view; a card of the archive resumes its session on a click.
- The fold mark still folds and opens.
- Selecting text is not a click; a link, a button and a node do their own.
- Enter in the search goes to the one session found.
- One click is enough when the browser is in the back too: the board draws the cards again only after the mouse is released, and only the cards that changed are taken out (one taken out under a press loses the click).

CARD-15. A card's menu holds what the user does often, in three groups, and it is one menu: the map's leaf opens the same one (#653, the user's choice).

- The agent: open in it (what a click does, named after the agent: "Open in Claude"), reply to it (CARD-6), where to see it, the one part that depends on the view, never "show here": on the Board show on the map (CARD-28: the map with the session in focus) and unfold or fold; on the map show on the board (the Board with its card unfolded) and put in focus.
- The card: rename, the color, the properties.
- Out of sight: snooze in one line (1 hour, 3 hours, tomorrow 10:00) or, snoozed, until when and wake (M-9); close.
- The properties window, for every session, keeps the rest: the task it is linked to (M-10: keys typed are linked, keys taken out unlinked), its notes and a new one, the model, the effort, compact, the queue, the details, under the session's name.
- The menu has no head: it is opened from the card that names the session.
- One ⋯ opens it, the same button and look on the card, the map's leaf and a Radar row.
- There is no name pinned in the browser (#653): a session has one name (S-22).

CARD-16. One button folds every open card.

CARD-33. The waiting count (its arrow in the session board) opens a list in the cards' order, each with what it waits for (its recap's next step, else its question): a decision can be taken from there without finding the card on the page (it may be out of sight); a click goes to the session.

CARD-35. A narrow card (360px or less) puts its state under its name, so neither cuts the other (#95).

CARD-36. A tooltip is a hint, not a place to read: no text of the board's is longer than 200 characters as a tooltip (cut at a word, with "…"); a card's text, which the card itself shows, has none.

CARD-34. Claude's words are drawn as markdown, as Claude wrote them (a table, code).

- A list is read by its indents, as markdown means it: an item indented under another is a list inside that item (bullets under a numbered item stay bullets, and the numbers go on after them: 1, 2, 3), a numbered list keeps its first number, and a blank line between items does not end it.
- (The folded card's feed of the dialogue went with the folded cards, #483.)

### The map

CARD-21. The map is the other view of the sessions (key 2; its button again goes back to the Board): a tree of the live sessions with the one in focus open (CARD-28), drawn from the same roles and trees (CARD-7, CARD-8).

- The focus's objects are nodes, each once, with a line to every session it is linked to, of two kinds told apart by colour and dashes: the session works on it, or only mentions it (that another session works on it shows by that session's line).
- Lines that meet a box on one side are spread along it, so they do not merge.
- The map shows no archive under it.

CARD-22. The map does not move by itself (CARD-17) but to follow the sessions: places change when the focus changes (CARD-28, CARD-30), a session comes or goes, or a session's state moves its leaf to another branch (#500, the user's choice: the branch says the state), and the nodes glide to them in a moment (with "reduce motion" set in the system they jump); a change of text changes what a node says and moves nothing.

- A session's leaf does what its card on the Board does (#650, the user's choice: the map and the Board are views of the same sessions): a click or Enter goes to the session (CARD-14), its ⋯ and a right click open the card's own menu (its "On the map" reads "Put in focus" there), and ◎ or F puts it in focus (both show on hover and on the keyboard's focus); a row of a session that waits for me in a task's group goes to it too; an object's chip has its node's menu (CARD-12), and a click elsewhere on the object puts it in focus; a click on a line puts its far end in focus (the end that is not the focus) (#515).

CARD-26. The map takes the screen below its top (at least 360 px), the focus fitted in its middle; the wheel scrolls the page as anywhere else.

- The user can zoom the map (a pinch, Ctrl or ⌘ with the wheel, the keys + and −, the buttons in its corner) and move it (drag its free space); a button fits the whole tree.
- The zoom and the place hold when the focus changes, so the tree stays where the eye left it (#515): only the objects beside it change; when the new focus does not fit, the map zooms out just enough, the tree's top left corner staying where it was (and moves left or up only when the far side still does not fit) (#516); the fit button fits again.
- The map is never smaller than 70% (#544): a tree that does not fit at that size starts at its top left corner and is dragged to, and one taller than the screen makes the map (and the page) longer.
- "← Back" among the map's controls (and the key ←) goes to the focus before, with the zoom and place it had.
- The map is never zoomed or moved by itself, and CARD-20 does not scroll inside it.

CARD-27. The pointer over a node lights it, its lines and the nodes they lead to, and dims the rest (to 70%, so it stays readable, #544); over a line, it lights the line and its two ends and tells what they are and how they are linked, and why (#516): linked by hand, its work names it, its branch, its branch's pull request, a pull request it made, or only named in its words; nothing moves.

- With a session in focus, a line from its object to another leaf shows only while one of its ends is lit, so the lines do not cross the tree (#515); the other leaf is lit and marks what it shares with the focus: a link sign and their number, their names in its tip (#522, #544).

CARD-28. **The tree** (#500).

- The map is a mind map of the live sessions, with no root (#544: their number stands among the map's controls, "Sessions: 14"): at the left edge a branch for each state that has sessions, in this order, one per state of M-0a: they wait for the user, they work, they wait on a process, they wait on others, they are idle, they are snoozed; each branch names its state and shows its number large, and its sessions are leaves in the cards' order (CARD-18), unless the user folded it (CARD-31).
- The branch of those that wait also names the one that waits longest and for how long ("⏱ longest 1 h 5 min", from its state's start or its last words, whichever is later); a click on that puts it in focus (#514).
- A leaf is one line: the session's colour, a dot of its state (the branch's), its name, what is wrong at it (CARD-29) and the time in its state; its state's words are its tip.
- The node in focus is open: a session's leaf is outlined, and its tasks and pull requests (shared or not) and its branches that have no pull request yet (with the state of their builds) hang off it in groups by kind, as in a mind map (#522): "Tasks", "PRs", "Branches", each with its number, right of the leaves, level with it (right of the leaves its lines pass, those level with the column, not of the widest leaf of the whole map, #563), and each group's objects right of the group, its own ones and those that lead to the same other session together; the focus's line goes to each group and from the group to its objects, a line goes from each object to every other leaf it is linked to, and those leaves are lit, so what the current work touches is seen at once.
- A task or pull request in focus stands there alone, level with its sessions' leaves (right of the leaves between them, #563), its lines ending on the outer edge of its focus ring, never across it (#565), and says how many sessions it has when there are two or more ("Sessions: 2"; one is what its one line shows, #522); right of it, in groups by kind ("PRs", "Branches", "Builds", "Messages"; a task's by meaning, CARD-43), stand what it is made of, from the sessions' trees (a task's branches, a branch with pull requests as its pull requests, and their builds with their state in words: running, failed, passed; the board's pull requests whose title or branch names the task; a pull request's or a branch's builds), each with a plain line to it, and the Radar's messages that name a task in focus (a mail, a Teams chat, a meeting: the keys their words name; at most six), each with a dotted line (#516).
- A click on a part puts its pull request or branch in focus; a build or a message opens.
- **A group has three states** (#522): ▸ folded (its name and number only; the pointer on it lights the sessions its objects lead to), ◐ active (what is not finished, the finished ones as one row "+N finished · show" last in it, which a click turns to all; finished as on a card, CARD-8: an issue done in its tracker, a pull request merged, declined or closed; a build when it passed, "+N passed"; a message never), ▾ all (the finished ones dimmed).
- A click on the group goes to the next state: folded, active, all, folded.
- Active at first; the state is the kind's, for every focus, remembered in the browser.
- Three buttons among the map's controls set every group at once: fold all, active, unfold all; the one every group is in is lit.
- In a pane narrower than 860 px the focus's groups stand under its leaf, indented, each group's objects under it, indented again, and the leaves below make room.
- The keys ↑ and ↓ put the leaf above or below in focus, → the first of its objects, ← goes back (CARD-26), o opens the focus (its session, or the object's link).
- Each object is as wide as its text needs ("[KEY] its title" in one line, the title going on to a second line past 400 px, the two lines balanced so the box is a rectangle; measured as the browser lays the text out, #392).
- A closed session is history and is not drawn: the chip of a task it worked on points to it (↗), and the chip's menu goes there.
- As in a mind map, a column of children stands on an arc around its parent (the middle ones further right, the outer ones nearer; none for one or two), and a node's lines leave it from points spread along its side, in their ends' order, not from one point (#522).
- No two boxes overlap, a box holds its text in every theme and language (a branch as wide as its words, #522), and the same sessions and focus give the same tree.
- The user puts a node in focus by a click on its leaf, the ◎ of an object or the "focus" item of its menu; no trail and no strip of sessions stand above the map (#383).
- With nothing in focus it is the session of the terminal's current tab, else the last focus, else the first session that waits for the user.
- The key n, or the ▶| button among the map's controls, puts in focus the next session that waits for the user after the one in focus, in the cards' order (as the waiting list, CARD-33), round again; with none waiting it does nothing (#514).

CARD-29. A node shows its state without moving: a done task is dimmed; a session that waits for the user is marked on its leaf by a soft pulse (none with "reduce motion").

- A leaf names what is wrong at its session, from what the board already knows (#514): a red ✕ when a pull request on its card has a failed build (seen or not: a red build stays red until it is green), a speech bubble and N for the Radar's items not seen yet that lead to it (the same ones its card shows); the tip says how many.
- Other problems wait for their data.
- An ⓘ by the legend opens a key that says what the marks mean: the bubble, the link, the ✕, >_, and the groups' ▸ ◐ ▾ (#522).
- **Room for the names** (#544): each mark is a drawn sign and a number (a speech bubble and N, a link and N, a red ✕), its words in its tip, and a leaf is as wide as its whole name and marks need (240 to 560 px), so a name is never cut short on the map.

CARD-30. The focus follows the session of the terminal's current tab, at once, also when the terminal is not the front window: the map on a second screen follows the work.

- It is a mode: an icon among the map's controls (zoom, fit; #383) turns it off, and the focus is pinned (it changes only by the user's hand) until it is turned on again (#96).
- It follows only where the board knows the tab (iTerm2); a current tab with no Claude session keeps the focus; a change waits while a menu is open.
- A node the user puts in focus holds until the terminal's tab changes.
- When the session in focus is gone, the focus is chosen again as CARD-28 says.
- The leaf of the terminal's current tab is marked ">_", apart from the focus's outline: the two are different when the focus is pinned or put elsewhere by hand (#514).

CARD-31. The map has no navigator above it (#500): every live session is a leaf of the tree (CARD-28), so the sessions, their states and what the focus touches are seen on the map itself.

- A branch folds and unfolds by a click on it (▸/▾, also Enter) (#514): a folded branch keeps its number and shows only the session in focus, the sessions linked to the focus and the terminal's, and "+N folded · show" for the rest, which unfolds it.
- Nothing folds by itself; at first "idle" is folded (the user unfolds it once and it stays so), and the choice is remembered in the browser.

CARD-32. The legend in the map's corner names the kinds of line.

- As in Grafana: a click on a kind shows only its lines (and the objects left with no line to the focus are hidden; a leaf never is: only folding hides one, CARD-31), a click on the only kind shown shows all again; with ⌘ or Ctrl a click adds the kind to those shown or takes it away.
- The choice is remembered in the browser.

CARD-43. **What a task waits on** (epic #545).

- Each part of a task in focus means one of four things for it, one word each in every view and language: **Blocks** (a failed build; a pull request whose checks failed), **Waiting for you** (a pull request that waits for my review or my merge, a message on the Radar that names the task, a session of the task that waits for me: its question), **In progress** (a running build, a branch without a pull request, a pull request in review or with its checks running), **Done** (merged, closed, passed).
- The board has no due dates and no links between tasks, so nothing is guessed from them.
- The task in focus says it in one line under its title, only the meanings it has: "Blocks 2 · Waiting for you 1 · In progress 2 · Done 2" (#552); "Waiting for you" is the same words as the sessions' state (M-0a).
- Its parts stand in groups by meaning, in that order, instead of by kind (#553): each group open, Done folded, a click opens or folds it and the choice is remembered.
- The rows are its parts as CARD-28 says, the pull requests and branches of a session whose one task it is (S-22) that stand under no task, and its sessions that wait for me, each with its name and its question first (TURN-19); a click on such a row puts the session in focus.
- A pull request or a branch in focus keeps its groups by kind.
- Each row offers what can be done about it there (#554): **Answer** on a waiting session's row goes to the session; **Fix it** on what blocks, when the board's own Fix it applies (a pull request's failed checks, CI-11; a failed build of mine in the builds feed, the same build's link), hands it to a session as everywhere else; and ↗ goes to the session the part belongs to.
- Nothing else is offered: no new flows.

### The screen stays still

A board that moves by itself cannot be worked with: a card under the pointer must not slip away.

CARD-17. A card's size and place change only by the user's action (open or close a card, change the view, collapse all) or when a session comes or goes.

- A change inside a session (a new answer, an alert, its turn) changes what the card says, not its size or place; only an open card whose text got shorter gets shorter with it, so it never stands half empty (a longer text scrolls inside it).

CARD-18. Cards keep their order: the terminal's tab order where the board knows it, else the order the sessions came in; a new session's card comes at the end.

- A change of turn does not move a card: "waits for me" is shown by the card, not by its place.

CARD-19. A card the user opened stays open until the user closes it (or collapses all); a session that moves on does not fold it.

CARD-20. The page scrolls by itself only to the terminal's current tab, when the user switched tabs there and has not touched the board for 20 seconds.

- The current tab's card is outlined.
- Focus identifies where the user works, independently of attention.
- It never reduces opacity or saturation of other cards or recap rows (#405).

### Today's card in the new one

| Today | In the new card |
|-------|-----------------|
| name, turn and time, the dot of "waits for me" | the head |
| the current terminal tab, the Claude app, a setup session | kept as they are |
| the busy progress bar | on the open card only; a Board row says busy by its state |
| the folded card's warnings line (context, snoozed, queue) | alerts, as marks in the head (CARD-3) |
| background tasks | an alert; the list in the open card |
| ⚙ properties | the card's menu and the properties window (CARD-15) |
| ⏻ close | the card's menu (CARD-15) |
| the busy session's task | "Now" (CARD-4) in the open card |
| Claude's last text, the recap ("where it stopped") | the open card (CARD-5) |
| the last request in an open card | the open card (CARD-2) |
| pull request blocks with their reasons, ask, open, ✕, ✉ N | nodes (CARD-11); reasons in the node, the rest in its menu |
| Jira question blocks, mail lines | nodes (CARD-11) |
| chips of tasks, pull requests, the branch, builds | the tree and the summary line (CARD-8, CARD-9) |
| a chip's ⋯ menu | a node's menu (CARD-12) |
| a build chain's graph | a chain node's builds (CARD-8) |
| "+N", "hidden: N" | the groups (CARD-8, CARD-12) |
| the open card's properties line | the open card |
| an archive card's rename, fork, hand over, note | buttons in the open archive card's head |
| a closing card, a new session's placeholder card | kept as they are |

### Open questions

- **Push instead of polling.** The page asks for the state every 3 seconds while a session works, 6 otherwise, 30 in a hidden tab (SPD-6); only the terminal's current tab is pushed.
- **A question by its "?".** A session's turn is mine when Claude's text ends with "?" (`core.classify`), and CARD-5
  finds the question the same way: both guess. Is there a surer sign from Claude Code?
- **Answering a permission from the card.** Yes and no buttons would type into a live prompt, which the reply box
  (CARD-6) does not do.
- **Closing a session in the Claude app.** The board cannot type `/exit` there; CARD-15 offers close only where it can.

## Radar

The Radar is the column of what waits for me to act: someone wants my review, a person asked me something, a task
came to me, a meeting starts, my pull request is stuck. Its **top**, a strip in time (RAD-10), holds only such actions; under it
are folded **tails** of what left it (RAD-12), and then the user's **lists**, folded too (RAD-20): what wants nothing
from me is never on the strip, but a list I made shows everything it found.

### Words

- **Radar item:** one object that waits for an action of mine, with the events that are why.
- **Event:** what happened that may want an action of mine. Each has a kind (RAD-2).
- **Coarse filter:** rules that pick candidates cheaply. They may let through too much, never too little.
- **Model check:** a cheap Claude model reads a candidate and says whether it wants an answer or a reaction from me,
  and which, in a few words.

### What comes into the Radar

RAD-1. An item of the Radar is an action of mine that someone or something waits for.

- One object is one item, with all its events as its reasons, and the item names the action.
- Its group on the Radar is named by a verb too: Answer, Review, Finish (my pull requests), Read (messages), Attend (meetings), Fix (builds), Decide.

RAD-2. The kinds of events:

| Kind | Action | Comes when | Leaves when |
|------|--------|------------|-------------|
| `answer` | Answer | in a conversation the last word is a person's, to me or about my object, and asks (CONV-1..CONV-7) | I answer; an ack; the conversation is resolved or the object closed |
| `message` | Read, answer | a person writes to me personally: a direct message, a mail with me in "To" | I answer or read it |
| `review` | Review | I am a reviewer of a person's pull request, I have not reviewed its head, and it does not have enough approvals without me; on the strip when it is mine to take: I am asked myself and no other reviewer has approved it, asked for changes or written in it yet (a comment, a review summary), or I am in it already (`review_again`, a conversation asks me). Else it goes to the tail "Others review" (RAD-12): another reviewer is on it ("Phil commented"), or it asks a team I am in, not me | I approve or ask for changes; I am removed; it is closed |
| `review_again` | Review again | after my "changes requested" the author pushed, or answered my threads; or a review that was done or left my list (a comment, an approval) waits for me again (asked again, pushed after my approval): it sits on the strip from when the board saw it come back, marked "Waits for your review again" | as `review` |
| `my_pr` | Fix | my pull request waits for me (PR-1..PR-6): red checks, a conflict, changes requested, unanswered threads | the reason is gone |
| `my_pr_ready` | Merge | my pull request has its approvals and green checks: only merging is left | it is merged or closed |
| `task_new` | Take, answer | an issue came to me: assigned to me or created for me by someone else | I open it or take it into work; it is reassigned or closed |
| `task_asks` | React | in an issue of mine (assigned to me, reported by me, or one I take part in) someone wants a reaction: a question, a request, a change that returns it to me (reopened, "need info") | I react: a comment, a change of the issue |
| `task_mail` | Take, answer | a person asks me by mail or message to do something new | I take it, answer, or mark it seen |
| `meeting_soon` | Join | a meeting I accepted starts within `remind_minutes`, or runs | it ends |
| `meeting_invite` | Answer the invitation | an invitation I have not answered | I answer; the meeting passes |
| `build_failed` | Fix the build | a build of mine failed and it is mine to fix (CI-5, CI-6) | a later build of the same configuration on the branch passes; the branch is deleted |
| `build_decide` | Decide | a build waits for a decision I can make (CI-7) | the decision is made, by me or another approver; the build ends |

RAD-3. Never on the Radar: pull requests of bots and those with enough approvals without me or approved by me, my own pull requests that wait for others, news and words for information, my own actions, mailing lists and vendors' mail, robots' notifications, a notification about an object the board shows (RAD-6), a build that is not mine to act on (CI-5..CI-8) or that is a check of a pull request on the board (a red check of my pull request is `my_pr`: CI-9).

### How an event is found

RAD-4. Where words decide (`answer`, `message`, `task_asks`, `task_mail`), two steps: the coarse filter picks the candidates (from a person, to me or about my object, not an ack), then the model check decides for each one whether it wants an answer or a reaction from me, and names it in a few words.

- The other kinds are facts of their source (reviewers, checks, times) and the rules alone decide them.
- A build is no conversation: whether it waits for the user is the CI rules' and the user's own, never the model's; the model is not asked (#826).

RAD-5. The model sees only candidates, once per change of the object (its signature), and its verdict is kept until the object changes.

- It reads what the source shows the user (the mail's text, the comment), so it is on only where the user turned it on.
- With the model off or failing, the coarse filter's verdict stands, and the item says it was not checked.

RAD-6. A notification about an object the board shows (an issue tracker's mail about an issue, a mail about a pull request) is not an item of its own, nor a part of the object: the board does not show it (SRC-11, MAIL-4).

### Leaving the top

An item leaves the top in one of the ways below. Each way says where the item goes and what brings it back; nothing
leaves without a trace, and what I did by hand I can undo.

RAD-7. The ways out:

| Way | Who | Where it goes | Comes back to the top |
|-----|-----|---------------|-----------------------|
| **Done:** the action is done, by the source's facts (RAD-2, "Leaves when"): I answered, reviewed, merged, fixed, answered the invitation | me, in the source | stays in its place on the strip, faded, until it passes the strip's end; out at once when I hide what is done | with a new event of the object |
| **Gone:** the object is closed, merged or deleted, or it is not mine any more (I was removed as a reviewer, the issue was reassigned), or the meeting passed | others, the source | out of the Radar | with a new event that makes it mine again, at that event's time (not at the read that found it, which may be hours later) |
| **Seen:** I mark that I saw it and there is nothing to do (M-9) | me, on the board | stays in its place, faded, as done; the tail "Seen" when I hide what is done, or after the strip's end | with its next news; a mark older than 30 days is forgotten |
| **Later:** I put it off until a time (in an hour, this evening, tomorrow morning, Monday) | me, on the board | the tail "Later", with the time | at that time, or earlier with its next news: at the time of that news, not of the read that found it |
| **In work:** a live session works on the object (M-1) | me, by taking it into work | a pull request (mine or one I review) leaves the top for the tail "In work", or for "Waiting for people" / "Waiting for builds and tests" when its session waits on them (REC-7, REC-7a); anything else stays on the strip, marked with the session's color; its menu has the session's button (go there, send to it); the session's card shows it too | — |
| **Old:** its last event passed the strip's end, `radar.days` (7) ago | the board | the tail "Waiting long" (done ones: out of the Radar) | with its next news |
| **Not an action:** the model check found no answer or reaction wanted (RAD-4) | the board | the tail "Not an action", with the model's words: a mistake is corrected from there ("always wait for me") | with its next news, checked again |
| **Set aside:** its kind is off in Settings, or a rule of mine hides it or makes it information (RAD-13) | me, in Settings | out of the Radar | when I change the setting |

RAD-8. Opening an item's link is not its action: the item stays on the top until the action is done, except where opening is the action itself: `message` leaves when I read it, `task_new` when I open the issue on the board (or take it into work); its next news brings it back.

RAD-8a. A mail I read leaves the Radar at once, not faded: reading it was its action, and the board keeps no copy of mail (MAIL-1).

RAD-9. Leaving the top by hand (seen, later) is undone with one click, on the strip or in its tail: the item is bright on the strip again at once.

### The strip

RAD-10. The top is a strip in time, like a feed: the newest on top.

- Each object is one row, at the time of its last event; a new event moves it up to "now" (its events are its reasons, not rows of their own).
- The strip goes back `radar.days` (7); what passes its end leaves (RAD-7, "Old").

RAD-10a. Above a "now" line the near future: today's meetings that need me (RAD-2 `meeting_soon`, `meeting_invite`), by their start; a meeting that runs sits at "now" until it ends.

- On the day's strip of meetings a meeting's title opens its details (when, who, where, my answer), with Join and its calendar as items; only the phone button and Join join a meeting (#96).

RAD-10b. A scale at the side marks the time: the future's hours, now, the past hours, today, yesterday, the days of the week.

- It is compressed: the last hours take more room than the older days, so today does not shrink into the first rows.
- It counts days a year back at most; a row older than that goes on the last day, and a row with no time goes last, under "No date", never as a row from 1970 (#594: counting back to it froze the page).

RAD-10c. What kind of action a row wants is its icon and color (RAD-11d), not a group: the strip has no groups.

RAD-10d. A legend at the foot of the Radar, under its lists, names each action with its icon and the count of its rows.

- As on the map (CARD-32): a click on one shows only that action's rows, a click on the only one shown shows all again, and with ⌘ or Ctrl a click adds it or takes it away.
- It is the viewer's own view: it changes nothing in the settings (RAD-13) and nothing for the sessions' tool.
- It holds over a reload, so a filter left on says so above the strip: the actions shown, how many rows it hides, and "Show all".

RAD-11. One form for an object that waits for me, wherever the board shows it: a row on the strip or in a tail, an object in a session card, a line in the answer of "what waits for me".

- The same parts in the same order: the action's icon, the object's key and title, one line of who and why (the model's words where it checked), the age, and the buttons.
- The places differ only in how much of the line fits.

RAD-11g. A row is one line: the action's icon, the key, the title and the age, and no tip of its own: its whole title, who and why head its menu.

- A click on the row only goes, as a click on a card does (CARD-14), and the same every time: to the live session that works on it, a closed one resumed.
- The task goes (W-1a) only when the user asks: "Hand over" on the row under the pointer, a ⌘-click (Ctrl elsewhere) on it, or the menu, whose item a ⌘-click does says so.
- Handed over, the row says "✓ Handed over" until it has news, and then offers it again.
- Where the session is a guess (W-1b), several are alike, or none works on the object, the click opens the menu, the guess first, and a new session is one of its choices, never started by the click alone (one work is not split into two sessions).
- There, under the pointer, "New session" stands where "Hand over" would, and an ⌥-click (Alt elsewhere, Alt+Enter from the keyboard) on the row does the same: what the menu's "New session" does (#189); not on a faded row, a row that cannot start one, or a failed build, whose "Fix it" starts one.
- Under the pointer the row shows where its click goes (→ a live session, ↻ a closed one, or that the user picks) (a review that waits again has no mark of its own: its menu says so).
- The keyboard does what the mouse does: Tab reaches each row (and each row of Your turn), which then shows what the pointer would; Enter goes, ⌘/Ctrl+Enter hands over, the menu key or Shift+F10 opens its menu.
- A row counts as handed over only once the task went: after a failed send "Hand over" is offered again.
- Handed over, it is kept with the session that got the task: the click goes to that session while it lives, even when another one ranks first now (that one gets the task from the menu).
- A text for a live session's tab is queued and typed in once its input box is free: the page says it is queued, and that it went in when it has.
- A meeting's click opens its menu: its details, and Join as an item of its own; a click never joins (#96).
- Where there is nowhere to go (a done row with no live session) the click opens the menu.
- A right click, or the ⋯ that shows on hover, opens its menu: what the row wants and why in words on top (a row in work: which session has it, that there is nothing for me, and what that session waits for, from its recap), then its whole title, its key with its news, and who said what, one fact a line (each cut at two lines), then its items (RAD-11c): open it; each of its sessions in one line (→ go there, ↻ resume it, a closed one ending with when it last worked, outside its cut name, so sessions of one name differ (#355); "Hand over" at the line's end), and when a live one works on it, only the live ones, the closed ones that worked on it before folded under "Earlier sessions (N)", which a click unfolds in place (#315); a new session; snooze in one line as on a card (CARD-15) and seen; and "Not right…", which holds the rules for items like it and "Why is it here?".
- The key opens the object; the title is no link.
- A faded row (done, seen) is the same, dimmed.

RAD-11h. A refresh does not take the page from under the user's hands.

- A row's open menu outlives it: it stays where it is, and belongs to the same object's new row; it closes when the object leaves.
- Scrolling the Radar takes the menu along with its row.
- The focus goes into a menu when it opens (arrows move in it, Tab leaves it) and back to what opened it on Escape or a pick; a focused button of the Radar keeps the focus over a refresh.
- Nothing in a row moves under the pointer: where its click goes shows over the title's end.
- A click outside an open menu only closes it: it does not also act on what lies under it (a card's session does not open).

RAD-11a. The same words for every source: the action and its reasons come from one dictionary ("Answer", "Review", "red checks"); the source is only a small mark (its icon and name), never a layout of its own.

- A reason is said once: the platform's merge check is not listed when "Waiting for" already names who must act.

RAD-11b. The same time everywhere: an age as "5 min", "3 h", "2 d"; an item bound to a time shows the time ("in 10 min", "until 15:00").

RAD-11c. The same items in the same order, in words that say what each does: open it (the PR, the issue, the mail; a meeting: join, its calendar); go to the live session that works on it, hand it to that session, resume a closed one, a new session for it; snooze; seen; and "Not right…", which holds why it is here (Claude explains) and the rule for items like this: always wait for me, are for information, are hidden (Claude makes the rule).

- An item that does not apply is left out; another one does not take its place.
- A pull request's "Fix" items, one per failed build, are three at most; the rest fold under "More failed builds (N)".
- A menu never leaves the window: one taller than it scrolls (#374).

RAD-11d. One meaning per icon and color on the Radar: the icon says what to do (answer ↩, review 👁, fix my pull request 🔧, read a message ✉, a meeting 📅, builds: fix 🔨, decide ✋), not what the object is; a color is the action's group.

- A session's card and the map show the object's state instead (a pull request's dot: waits for me, in review, checks, ready): there the state is what is worth seeing.
- News is one mark (a dot) everywhere; seen and later are one mark each.

RAD-11e. A tail is one folded line, its name and its count; open, it holds rows of RAD-11, faded.

RAD-11f. The look comes from the theme's tokens alone: no source and no kind of event has colors, fonts or shapes of its own, so every theme draws every item.

RAD-12. Under the strip, its tails, each shown when it holds something: "Others review" (a review someone else is on, or asked of a team: who does what, "Pavel asked for changes"), "Waiting long" (still waits, past the strip's end), "Not an action" (the model check dropped it), "Later" (put off), "Seen" (marked seen, when it is not on the strip).

- The tails are built-in lists (RAD-21), among the user's lists (RAD-20).
- A review in "Others review" goes up to the strip when it becomes mine: I am asked again myself, or a conversation asks me.
- With nothing new on the strip but something waiting long, the Radar does not say that nothing waits: it says "No new actions" and how many wait long, which opens that tail.
- Every tail looks the same: its name, its count, and an (i) that says how rows come into it (on hover; a click shows it in words); its rows hang under it, not as a paragraph that pushes them down (#173).

### Settings

RAD-13. The Radar is set in Settings: each action (answer, review, my pull requests, messages, meetings, builds) on the strip or off; the model check on or off, and its model; `radar.days`, the strip's length; whether done and seen stay faded or hide.

- Defaults: every action on, the model check on, `radar.days` 7, done and seen stay faded.
- The kinds of event inside an action (RAD-2) are not set one by one.
- An action switched off hides what waits in it, but the object did not change: it is not done (and on no tail), and shown again it is not back (#830).

RAD-14. The board decides the top once, on the server: the page and the tool "what waits for me" (MCP-7) show the same.

RAD-18. What I have done leaves the Radar and Your turn soon.

- The page reads a source's items again as soon as the board has read the source, not at a slower pace of its own.
- When I come back to the board after at least five seconds away (another window or tab: I may have answered, approved or merged there), every source is read at once, as the ↻ does (RAD-19), at most once in 30 seconds.

RAD-19. The ↻ that reads every source again (PRs, Jira, mail, the calendar, lists, Slack, Linear) is in the board's header, not in one pane: it is about the whole board.

- It spins until each source that is on has finished a read that began after the check was asked (a read already going then does not count), not for a set time; the check on coming back (RAD-18) spins it too.
- A source still not read after two minutes is named, when I asked.
- Its tip lists each source: when it was read last, and whether that read failed.
- It is an icon like the header's others, the same in every theme (not a font's glyph), and only the icon turns, about its center (#348).
- A source whose last read failed shows it, whether the read raised or answered with errors: one place has a source's errors, for its status and the Radar's head alike (#830).

RAD-20. Under the tails, each of the user's lists (#476), in the order of Settings, looks as a tail does: folded, its name and how many items it found; open, it shows everything it found.

- What has news is marked and comes first, then the rest by time; the list's pills are groups inside it, each with its name and count, its own pill first.
- An item with no news and no rule for it is **quiet**: in its list only, never on the strip, never in a session's card, never asked of the model check, whatever a rule for all lists says.
- What a rule hides stays hidden.
- The search opens a list that holds a hit, as it opens a tail.
- Open lists are kept in the browser.

RAD-21. The tails are **built-in lists** (#477): "In work", "Waiting for people", "Waiting for builds and tests", "Others review", "Later", "Waiting long", "Not an action", "Seen".

- Each is an entry of `lists` with `builtin`: its code (work, people, build, others, later, long, dropped, seen).
- A board that does not name one has it first, in this order (the Settings window shows them so; saving writes them so).
- They are drawn where they stand in `lists`, among the user's lists, and filled by the Radar as RAD-12 says, at every refresh, never by a list's poll; one with nothing in it is not drawn.
- In Settings a built-in has a name (empty: the board's own, in its language), its rules and ✕, and no queries.
- Its rules put its rows into pills or hide them (`to` a pill or "hide", never "waits"); a rule sees a row's object: where, who, key, title as text, and its action as state. ✕ keeps it as `{"builtin": code, "removed": true}`: it stays away, and the ready-made lists offer it back.
- With "Waiting long" removed the count has no "+N" and "No new actions" no link to it.
- Every list, built-in or not, moves up and down in Settings (↑ ↓), and the Radar follows that order.
- A built-in keeps its place in the browser (its open state) across a rename.

### First opening

RAD-15. With no active sources, Radar explains what connecting sources adds and recommends guided setup.

- Guided setup opens a Claude session with an onboarding prompt.
- The user chooses a language first (unless the board's language is set already: then that one, and no question), and the conversation continues in it.
- The user's first goal for Radar determines which sources Claude offers to configure before optional settings.
- Manual setup lets the user configure sources directly.
- The user can connect multiple sources, stop after any step, or defer setup and return later.
- Radar reports progress and source failures.
- It reports that nothing needs attention after the active sources have been checked successfully.

RAD-16. The first-run and manual source setup workflows remain usable in a narrow embedded browser without horizontal scrolling of the page or configuration form.

RAD-17. What Claude tells the user about a source, in guided setup and after any later change it makes, rests on the source's confirmed state (checking, failed, working), and what it says Radar holds is taken from Radar itself (MCP-7), not from a test or a look of its own.

### Recaps

REC-1. A recap records the session's current task, what changed and a concrete pending step or question if any.

- The existing helper (haiku by default, radar.model) writes these together.
- The feature is on by default.
- Setting radar.recaps to false disables generation.
- The board filter matches a live session's card or the recap text, including earlier results.
- Card presentation follows REC-5.

REC-2. A live session is recapped when its turn has ended and it has said something new (a new text or a new prompt) since its last recap, at most once in five minutes; but at once when its last recap said it waits for me (REC-6): I answered, and a recap asking for what is done must not stay on top.

- The model reads its first prompt, the end of its conversation (my prompts, its texts and, between them, what its tool calls did, in the words it gave them: no commands, no results) and its last recap: a session often works for long without a word.
- Several sessions go in one call, in the background; a failed call is tried again when the session next says something new.
- A prompt is new by its time (its text only where it has none): the same short prompt twice is two (#834).

REC-3. **Change feed** (#360, #362).

- Show the last seven days, one row per session, newest change first.
- Use the task as the heading and fall back to the session name.
- Show elapsed time on the right, the result in at most two lines and a distinct pending step only while relevant.
- Reserve the attention accent for a current user decision.
- Suppress stale requests after a new turn, snooze or closure.
- Use one themed surface and thin separators.
- Match the title typography and left disclosure arrow of Sessions, and the muted details and right-aligned times of Your turn.
- Distinguish unread changes beside the time from the attention dot beside a question.
- Opening a row shows full text, session identity and any history inline.
- Only the explicit Go to or Resume action navigates or resumes a session.

REC-3a. **Enough entries for the seven days** (#323).

- The feed keeps at most 1000 entries, older ones first out: 300 covered about two days of a busy board, 1000 about a week.
- The days (REC-3) are the limit, the count only a guard.

REC-5. A live session's open card shows its newest recap on top, when it has one (each line with a flat mark of one color: a crosshair the task, a check done, a question mark next; the word in its tip); with none (the feed off, no turn ended yet) the card is as before.

- Done and next take two lines each.
- A recap the session has gone on from (it works, or it wrote again) shows its age.
- The card's head stands apart from what is in it, and the recap from the session's words under it (a dashed line; the words a size smaller, a shade quieter).
- A folded session's row shows its goal (CARD-37), which takes the recap's task when the agent set none.

REC-6. The recap also says whom the session waits for now: me (a question, a decision, my answer or OK), someone or something else (tests, a build, a reviewer, another person, an agent, a release), or nothing (its work is done).

- An offer I may take or leave ("if you want to approve now, say so") is not waiting for me: the session waits for whom its work waits for, or nothing (#381).
- The work in issues the session created, or left for later, is not pending (#394).
- What the recap says words the card and the Radar's tails; it decides nothing (#457).
- The session's own mark decides (TURN-18, #455): in its current turn ⏳ waits for someone or something else, ✅ and 💡 for nothing, 👉 for me, each from its answer's time.
- While it does not wait for me, an object of its card that waits for me (M-8: a pull request, a list's item, a mail) and had no news after the mark does not make the card wait for me: the object keeps its own mark, and the Radar its row "In work" (REC-7).
- An object with news after the mark (a comment, a failed build, a mail) does make it wait for me.
- With no mark, M-8 stands.
- A recap written before it said whom the session waits for is written again once.

REC-6a. A recap that says the session waits for someone else also says for whom: a person (an author, a reviewer, a colleague) or something that runs (a build, tests, CI, a deploy, a release, an agent), and who or what, in at most four words, as the conversation names them.

- Anything else is no word; a recap from before this is written again once.

REC-7. On the Radar, a pull request (mine or one I review) that a live session works on (its card's object) while its mark (TURN-18, #455), written after the pull request's last news, says whom it waits for (someone or something else, nothing, or me; a working session is in work, REC-7a; a recap alone decides nothing, #457), goes to the tail "In work", out of the top: the top keeps what waits for my action and nobody has taken.

- When the session waits for me, it is in "Your turn" with the right action (answer it), not the pull request again with an action the session took over; but a session I snoozed (M-9) is out of Your turn, so its pull request stays on the top: the two are apart (#87).
- One its session works on that is on the top all the same says why in its menu: news the session has not seen yet, or the session is snoozed.
- A row's age has a short tip of what it measures (the last change, or since it came back to me); Your turn's, how long the session waits; what waits long is beside the Radar's count ("+N", a click opens that tail).
- Mail and questions to me stay on the top even then: a session cannot answer them for me.
- It goes back up when the session is gone, or when the pull request has news for it after the recap (a new comment, a failed build, changes asked, a conflict): the session has not taken that in.
- Its own work (its commits, the builds they pass) and its own words since are no news: a working session's row stays in "In work" and does not jump up and back while it works.
- Whether a session works and the mark it ended its turn with are kept with recaps off too; recaps only word them. A session gone works on nothing (#830).

REC-7a. "In work" means the session works: it is busy, or its part is done and nothing is pending.

- A row whose session is idle and waits for a person (REC-6a) is in the tail "Waiting for people"; for something that runs, in "Waiting for builds and tests".
- The row's menu says whom: "Nothing for you: “<session>” waits for <who>".
- The same row moves between the three as its session goes to work and back to waiting; to the top only as REC-7 says.
- In work was all three before (#315): a pull request whose author had to merge main stood "in work" while nobody worked on it.

REC-4. A new recap replaces the session’s entry.

- Only a change (REC-10) moves it to the top.
- The entry keeps earlier steps (time and result) under a labelled history count.
- Open, they are a time line: the times in a column of their own, each step one line cut with … (the whole in its tip).
- All the steps the feed keeps are there, a long history folded: up to eight steps are all shown, under their days; of more, the latest day's eight (its "+N" shows the rest of it), and each earlier day is one line with its count, which opens it.
- A recap that says the same was done as the session's last one is not a new step: it takes that one's place.

REC-8. Mark the terminal's current session with an inset accent, lighter in the background.

- Keep all other rows at normal contrast even when the terminal is in front.
- Hover or keyboard focus highlights the matching row in Sessions and Recaps in both directions.
- Keep scroll positions and the terminal selection.

REC-9. **On-demand Recaps** (#361).

- New profiles start with the feed hidden.
- Keep saved pane choices.
- Use the shared panel toggle (PANE-14).
- Opening the feed leaves other panels visible.
- Keep summaries on expanded sessions and keep the existing background schedule, including while hidden.
- No extra model requests.
- Support all themes and the four interface languages on narrow and wide screens.

REC-10. **History, not an inbox** (#361, #605).

- The feed has no read state and no count: a recap asks nothing of the user (what waits for them is in Your turn and the Radar), so a badge of unread ones only grew.
- A change (a new result or decision; a repeated result with the same task and pending state keeps its change time) moves a session's row to the top; opening a row only opens it.

## Activity Log

ACT-1. **Local history** (#549).

- Read complete JSONL records from the same enabled agents and top-level sessions as PANE-12.
- Import existing history in the background, then follow appends.
- A restart, a repeated scan or moving a session into the archive leaves one copy of each transition.
- Keep the agent, session, source file and byte offset, timestamp and transition locally.
- Keep message bodies and tool output out of this journal.
- Retain imported metadata after a source disappears.
- Recaps can be off, regenerated or pruned without changing the result.

ACT-2. **Evidence**.

- A Claude prompt or Codex task start opens work.
- A call opens a tool wait until its result.
- An explicit request for input opens a human wait.
- Use TURN-6 and TURN-18 on final answers.
- An instructed ⏳ records an external wait without guessing which service it is.
- Completion and interruption end work.
- An unmatched boundary, a corrupt record or a second start with no intervening end leaves a gap.
- Never add the age of an open interval to work time.
- A human wait is one however other calls' results cut it (a question asked with a tool call beside it): each piece keeps the wait's own bounds and what ended it: my prompt, my answer to its question (the question call's result), the agent going on by itself, or not known (the log broke or ended) (#859).

ACT-2a. **Subagents** (#667).

- A Claude subagent's log (`<session>/subagents/agent-*.jsonl`, all sidechain) is read as the work of an agent of its session (`<session>:<agent>`): its task opens its work, its calls are its tool waits.
- The parent's call that runs it (Agent, Task) is a wait on that agent, no work of its own, so the same work never counts twice.
- A subagent's task is not my prompt, and its work is on its session's task.
- A journal made before this reads its logs once more.
- A subagent's work takes its session's links as they were at each moment; its own sid stays, for parallel work (#832).

ACT-3. **Task history**.

- Record explicit board links and unlinks when they change.
- Pre-existing links apply from first observation.
- Earlier work with no evidence has an empty list of task keys.
- Split a span at each change, retaining the original session and source reference.

ACT-4. **Queries**.

- Return events and intervals in time order, optionally by session, task and half-open time range.
- Clip after pairing boundaries.
- Two agents working on the same task from 10:00 to 10:30 contribute two separate half-hour work intervals.
- Waiting contributes no work time.

ACT-13. **Retention** (#559).

- Keep `activity_days` of history (90).
- Events older than that are deleted, and an import or a re-read log skips them, so they never come back.
- The last task link before the cut stays, so the first kept span still knows its task; a span that crosses the cut starts as a gap.
- A record whose log is gone and has no events left is dropped.
- A longer term re-reads the available logs once.
- `0` keeps no journal: the file is erased and link changes are not stored.

ACT-14. **A range reads only its logs** (#797).

- A read of the journal for a range takes from SQLite only the logs with an event in it or on both sides of it, each whole, so spans pair as in an unbounded read.
- It gives what an unbounded read gives inside the range; a test checks it on 100 000 events over 90 days.
- One copy of a session's log is chosen first; the range applies to it, so a copy never depends on the range (#832).
- A log that ended before the range with the user's turn is read too: its wait for the user is still open (#832).

## Summary

The Summary answers two questions about a day or a week, from the Activity Log: how I worked with my agents and how
well, and which tasks I worked on. Nothing else is on it (#561).

SUM-1. **Numbers.**

- *Agent time*: the work and tool spans of every session (ACT-2), each counted once.
- *My time*: an estimate from my prompts to any agent (#567): 2 minutes before each prompt (writing it), and of the gap after it a credit `min(gap, 10 min × (1 − e^(−gap / 8 min)))`, the last prompt the full 10 minutes (reading, thinking); overlaps count once.
- It is smooth: a minute more between prompts never changes my time by more than a minute.
- The note under the page says so as the server counts it, as an estimate: reading or reviewing without a prompt is not in it (#795).
- *On their own*: agent time outside my time.
- My *workday* runs from my first prompt of the day to my last; a day with no prompt has none.
- *Waited for me*: the human waits (ACT-2) inside my workday, in agent-hours; a wait outside it is not mine to answer.
- On today, a live session's wait for me still open counts up to now and stretches my workday to now: what waits for me right now is in it, not only what I have answered (the user's choice); it has no response time yet, and other days never count an open one.
- The *wait share*: those waits over agent time plus waits, both inside my workdays, so days with more or fewer agents compare; the wall time when at least one agent waited is its tip.
- *Response*: the median of the human waits that ended in my workday, however long (#863: a question of the evening answered in the morning is one); over a week, the median of all of them, never a median of the days' medians (#794).
- A response is a wait I ended, once: by my prompt or my answer to its question; a wait the agent left by itself is none, and my answer counts as a prompt of mine (my time, my workday) (#859).
- A day with agent work or a prompt of mine is shown, a day of agents alone too.
- A live session's wait for the user open since before the period counts in it, in a day as in a week (#832).
- A day and its week give each day the same numbers (#861): my prompts are read from a little before the period (a prompt at 23:58 is my time after midnight) to a little after it (the credit of its last one is the gap to the next); a wait still open counts only in the day that holds now, in a week as in a day.

SUM-1a. **The peak** (#667) is the most agents that worked at one moment (subagents too, ACT-2a), not the highest 10-minute step of the chart: four agents together for three minutes peak at 4 though their step averages less than 2.

- *Parallel* stays agent time over the time at least one worked, so long hours of one agent alone bring it near 1.

SUM-1b. **Sessions in progress** (#667).

- Beside parallel, how many sessions had their work going on without me: the agent worked, or waited on a tool, a subagent or a process (⏳); a wait for me or for another person (👥, its own kind in the journal) never counts.
- A session counts once, its subagents merged into it: on average over the time at least one was in progress, and its peak.
- It answers "how many things went on at once" where parallel answers "how many agents typed at once".

SUM-2. **How I worked.**

- One sentence says it: agent time, how many times my time it was, how much of it was without me, how many agents worked in parallel on average, and the two hours I was waited for most.
- That sentence is worded whole in each language, one template with all its parts (another without the time without me when there is none), never pieces glued together (#785).
- How many agents worked at once is said as one would say it (#787): mostly one at a time under 1.2, about n near a whole n of two or more (within 0.2), else the average with its tenth; the exact number is the card's.
- Then four numbers: *leverage* (agent time over my time), *agents in parallel* (agent time over the time when at least one agent worked, #567, with the peak: the most at one moment, SUM-1a), *on their own* (with its share of agent time) and *waited for me* (with the wait share and the usual response).
- Then the day as a strip in 10-minute steps: agents working, agents waiting for me and my time; a week is one strip per day.
- *Leverage* with no prompt of mine in the period is a dash, never ×0 (#863).
- The two hours I was waited for most are said from the first to the last slot of them that held a wait: a single wait 12:00–12:10 is 12:00–12:10 (#863).
- The period's numbers are counted by the server, once; the page only words them (#863).
- The strip shows 8:00–23:00, wider when there was work earlier or later.
- Its height is a number of agents, on one scale for the whole page (whole agents, at least 2), labelled on the left: each agent up to 4 on a day, two marks on a week's strips; the legend says what the height is.
- A strip's slot is the local clock's: every day is 24 hours of it, the day the clocks change too; the page says the clock's time (#834).
- A response is a whole wait, once: a task link or the period's start that cuts it changes neither its count nor its length; it counts in the day it ended (#836).

SUM-3. **Which tasks.**

- One row per task, by agent time, the most first; work with no task is one row per session.
- A span's task is the task its session was linked to at that time (ACT-3), else the session's task as the board names it (M-0, CARD-41: the key it took, else a key that names its work; a key only mentioned never counts).
- A row shows the key, the name, what the session did inside the range (its last recap then, REC-4, never a later one), whether a session is still live, the agent time and the waits for me.
- Seven rows show; the rest fold into one line.
- A row puts its task in focus on the map, or its session when it has no task.
- A task's result is the recap of that task: a session's recap tells of the task whose work in it stopped last before the recap, never of another; one told again later still holds the day it was first told (#834).
- Whose a recap is was settled when it was first told: told again later, it moves to no other task and to no later day (#853).
- A recap is of the day its work stopped in: one written at 00:04 of work that stopped at 23:58 is the day before's, in that day as in its week; the work a day before and after the period is read for it (#861).

SUM-4. **Durations** are hours, never days ("45 min", "1.5 h", "82 h"); the numbers use the page's language.

- None is "0 min", under a minute "<1 min", no value a dash: never a minute where there was none (#840).

SUM-5. **Where.**

- A button in the header opens the Summary over the board, on today (#634); Day and Week switch, the arrows go a day or a week back and forward, never past today; a week's range is written in the language's own order ("21–27 декабря", "December 21 – 27", #571).
- It is set in the theme's own fonts and colors, and the Day/Week switch is one frame in every theme (no theme's button border inside it, #571).
- The page sends its local midnights, so a day with a clock change is 23 or 25 hours.
- With no journal (`activity_days` 0) the page says so.

SUM-5a. **While it loads** (#762) the page keeps its shape, never a word on an empty page.

- The first time it shows its outline in quiet bars: the lede, the four numbers, a strip per day, three task rows.
- A switch to another day or week keeps what was there, dimmed, until the new answer comes.
- Both appear only after a moment, so a quick answer never flickers.
- Only the latest request's answer is drawn: an older one that comes last is dropped.
- The page says its state (`data-state`: loading, ready, empty, off, error; `aria-busy` while loading), and tests wait for that state, not for a class or a fixed time.

SUM-6. **Against the period before** (#568).

- Under each of the four numbers, its value in the period before ("The week before: ×5.2", "The day before: …"; the wait share for *waited for me*), green when it went the good way (leverage, parallel and on their own up, the wait share down), red when the bad way, nothing when that period had no work.
- While the period runs, it is compared with the same part of the one before: the same day and the same wall-clock hour, across a clock change ("The week before by now: …", "Yesterday by this hour: …").
- That part is read as today is at now: a wait for me going on at its hour is open there (no response yet, and it stretches the workday to that hour), and nothing after the hour counts, so the same morning compares the same (#861).

SUM-7. **What it gave** (#569).

- Beside the lever, one quiet line: the tasks worked on in the period (the task rows of SUM-3 that have a task, counted once by the server; the task list's own line says the same number, so work with no task is not a task there either) and the pull requests opened in it: a PR counts in the period of its first record in the journal: the URL a `gh pr create` call of either agent printed (Claude's pr-link record is not one: it comes whenever a PR is looked at, checked or merged), once, however often it is printed later.
- A PR opened another way is not counted.
- The journal keeps a PR as a hash, never its address (ACT-1).
- A journal made before this reads its logs once more.
- Not yet, for want of a dated local source: PRs merged, tasks closed, tasks that needed me again; the line is not compared with the period before.
- A `gh pr create` that failed, or said the branch's PR already exists, made no PR (#832).

SUM-8. **The other side of waiting** (#863).

- Beside the usual response, the *longest wait I ended* in the period, from its question to my reply, with its task (or "a session with no task").
- *Other waits*: on a process (⏳) and on other people (👥), in agent-hours inside my workday, as waits for me are; a live session's one still open counts up to now in the day that holds now; one open from more than a day before the period is not read (the process is long over).
- Not yet: how many sessions wait for me now and the oldest one's age: it needs Your turn's raise of a session for its objects on the server (TURN-1), so that the Summary and Your turn say the same.

## Panes

PANE-1. Your turn, Radar and Sessions start visible, Recaps and Archive hidden.

- Every panel uses the same toolbar.
- At least one stays visible.
- Backslash isolates Sessions and restores the previous layout.
- Keep legacy visibility preferences.

PANE-2. At first Your turn and the Radar stand one under the other on the left (what waits for me), Sessions in the remaining space and, when enabled, Recaps and Archive on the right.

- With Sessions hidden the others stand side by side over the width (a narrow window keeps them one under another); with the right panes all hidden the sessions take the width.
- Every pane's title looks the same: the top ones on one line, each as far from its own box, and nearer its own box than the pane above it.
- All five panels use the theme body typeface in folded rows.
- Titles and identifiers are 14px semibold, ordinary Radar titles are 14px regular with semibold for fresh entries.
- Supporting text is 13px regular.
- Time and source labels are 12px regular, with tabular digits.
- The Board has one density (PANE-8).
- Use the same text roles for new panels.

PANE-3. Your turn lists every live session that waits for me, the same ones the count "N wait for you" counts (M-8, CARD-33), so the two never disagree.

- First those that ask me something themselves (a question, a permission), with what they ask (as CARD-33 says it); then those that wait only for an object of their card (a pull request, a question, a mail), with the card's reason ("PR waits for you: #850: changes requested").
- In each part the longest waiting comes first; a row has the session's name and how long it waits; a click goes to the session.
- A session that waits for an object's news can be handed it, as a Radar row is (RAD-11g): "Hand over" or a ⌘-click; the row then says it was, until the object has news again.
- With none, one line says so; the pane keeps the height it was given and the handle under it, as the user asked (an empty pane shrunk to its line was taken back).

PANE-5. The panes stand in columns, in an order the user sets: a pane is moved by its title, onto another pane's upper or lower half (it goes above or below it) or onto a column's edge (it makes a new column there); marks show where it would go, and Esc leaves it.

- Sessions stands alone in its column, as it scrolls with the page; the others stack in theirs and stay in view.
- At most four columns.
- The browser keeps the layout; "Reset the layout" under Settings → Appearance restores default order, visibility and dimensions for this browser.
- A narrow window keeps one column.

PANE-6. Handles stand between every two shown columns and between every two shown panes of a column, unseen until the pointer is on them.

- Dragging one shares the room of the two beside it and leaves the rest: two columns of panes trade width, a column beside Sessions takes its width from them (they keep a minimum); two stacked panes trade height, and once a column has a height set, its last shown pane takes the rest.
- The browser keeps the sizes; a double click on a handle gives the two beside it their own sizes back.
- Sessions moves like any pane: over the body of another column, it goes to that column's nearer side.

PANE-7. The views (the Board and the map, #483) are Sessions' own: their switch is in the sessions' title row, not in the page's header, and goes with the pane.

- When the full switch no longer fits, it becomes one button, the view in use, whose menu holds the other; whether it fits is asked again whenever the row's width or the view changes.
- The keys 1 and 2 switch them.
- The Board is the view when none was kept; a view an older board kept in this browser (the list, the cards of any size, "Fill the screen") opens as the Board.
- On the board, keep the first session level with adjacent panel content.
- Measure the actual labels and counts.
- First group counts in a filter menu, then shorten Close all to its power icon, then New session to a plus.
- Only then collapse the views into the current view's menu.
- Keep the selected filter visible and preserve access to the waiting list and app link.

PANE-8. The Board has one density (#498): no − and + beside the switch, no keys for it, nothing kept in the browser; a density an older board kept is ignored.

- The map has its own zoom (CARD-26).

PANE-9. The explicit board filter narrows Sessions, Tasks, the Radar, Recaps and the archive by one rule: a thing is found when its text holds all the words; the headings of these panes carry the search's mark meanwhile ("Your turn" is not narrowed).

- An issue's key, a pull request's link or repo#12 names one thing: what is exactly it comes first in each pane (ABC-1 before ABC-12; on the Radar above the strip, out of a folded tail too), and a pull request is found by its link and by its name alike.
- A found thing acted on ends the search, and "↩" by the box brings it back.
- One rule on the page and in the archive, for GitHub, Bitbucket, GitLab (`repo!7`, `/-/merge_requests/7`) and Gitea (`/pulls/7`); a task linked by hand is one of a session's names in the archive too; a thing's rank is the better of its names' and its text's; the same query is asked again once the board has read the sessions anew (#842).
- Of two asks of the server's search only the latest one's answer is kept; an earlier answer that comes later never replaces it (#853).

PANE-10. The legacy board-filter archive below Sessions costs nothing while folded: the board reads only how many past sessions there are.

- Opened, or while a board filter is on, it reads their cards a hundred at a time; an answer that comes after a later search's question is dropped.

PANE-11. **Search** (#325, #328).

- The header, / and Cmd/Ctrl+K open one window over the unchanged board.
- Archive is also available as a side panel.
- There is no permanent archive below sessions.
- Empty search offers current sessions and recent history.
- Groups follow tab order: Sessions, Tasks, Radar, Recaps, Archive.
- Relevance orders results within each group.
- A scope shows more.
- Up/down select, Enter opens the selection, Escape returns.
- The window and input stay fixed through typing, loading and empty or long results.
- Pending rows are inert.
- Late answers must never overwrite a newer query.
- The window never changes the board filter (`?q=`, PANE-9).
- The Board's filter finds tasks too: their list is kept 2 minutes after an answer, never after a failure, which it says ("could not load the tasks"); the next search asks again (#611).
- Menu choices and typed conversation filters become removable tags.
- Removing one keeps the query.
- Tasks, Radar and Recaps clear conversation filters.
- A closed session found offers what its agent can do with it (AG-3): Resume for Codex as for Claude (#376).
- A recap found is headed by its task, as in Recaps (REC-3), with the session's name beside it, and opens with Go to for a live session, Resume for a closed one (#415).
- The footer lists keyboard shortcuts and, for a long Sessions or Archive list, its page (‹ 41–80 of 332 ›), not a band of buttons under the rows.
- Only the rows scroll; the footer is never cut (#353).
- The Board is the initial view when no view was saved (PANE-7).

PANE-12. **Local history** (#326).

- On demand, index complete visible user and assistant messages in local Claude project transcripts and, only with Codex enabled, its sessions and archived rollouts.
- Skip reasoning, machine context, tools, results, sidechains and known helper threads.
- No model or network call for indexing.
- A private SQLite cache in the data directory (SEC-7) reads appended lines incrementally, rebuilds changed files and drops removed files on refresh.
- Use FTS5 when available and equivalent literal matching otherwise.
- Searches and context requests require the board token.
- Clients supply no paths.
- A Codex prompt that starts with a tag of its own (`<project>`, `<task>`) is a prompt; only the blocks Codex adds (its context, instructions, an aborted turn, a shell command's output) are left out, by one rule for the reader and the index. A log is read anew when its first 4 KiB or its last bytes before the saved point changed (#844).

PANE-13. **Evidence** (#327).

- Match words in one message, ignoring case.
- Support agent:claude, agent:codex, from:me, from:agent, is:live and is:archived.
- Exact identifiers and names outrank incidental mentions.
- Group by session, with author, time, a highlighted excerpt and the number of matches.
- A preview shows the actual passage and adjacent messages as the feed shows them (safe markdown: bold, lists, tables, code, never HTML; #449), with the words marked, and navigation between hits.
- Preview sends no work.
- Resuming a closed session, Claude's or Codex's (CX-23), takes an explicit action.
- Closing the search ends its request; opening it again at once is a new search the old close never cancels (#764).

PANE-14. **Panel controls** (#368, #369, #371).

- Each registered panel, including Sessions, has one localized toggle in the header and one content instance.
- Highlight visible panels and expose their pressed state.
- Toggle each independently in the grid, preserving its position and size.
- Keep panel headers for the title, count and content actions.
- Omit pins, close buttons, overlays and duplicate visibility menus.
- A previously open drawer migrates to a visible panel.
- Badge counts represent waiting sessions and Radar attention items (Recaps has none, REC-10).
- Hide zeros.
- New panels declare their own initial placement and visibility.
- Adding one must preserve existing order, visibility and dimensions.
- Use shared header, controls and theme tokens in all languages.

PANE-15. **Archive panel** (#370).

- No badge.
- Query local archived history only while visible, 40 results per page.
- Support message text and titles, loading, empty and failure states.
- Ignore superseded responses and cancel retries when hidden.
- Preserve the query when hidden and shown again.
- Opening a result shows evidence in Search.
- Only an explicit supported action may resume a conversation.

PANE-4. Hiding a pane only hides it: the board keeps its work.

- Recaps are still written (the cards show them), the Radar still checks its sources and counts.
- The choice stays in the browser; the server never hears of it.

PANE-17. **Times say what matters** (#543).

- An age or a wait reads "just now", minutes under an hour, hours and minutes under ten hours ("1 h 50 min", never "2 h 0 min"), whole hours to two days ("26 h"), then days, the same on the Board, the map, Your turn and the Radar.

PANE-16. **Icons are drawn** (#529).

- Every icon on the board is a line drawing from one set, as thick as the board's lines and as big as the words beside it: a task, a pull request, a branch, a build's state, open, close, the menu, mail, focus, fork, rename, a note, queued and background work, Claude's help, hand over.
- None is a font glyph: those come out tiny, blurred or as another sign in some themes' fonts.
- A label that starts with such a sign (a translation's "✦ Ask") shows it drawn.
- Words may still name a sign, and arrows and keys inside text (→ ↑ ↓ ⌘ ↵) and colour emoji stay text.
- The map's "active" state is a ring with a half disc inside it.

PANE-18. **Keyboard and screen readers** (#586).

- Every dialog has a name, its heading.
- A switch says whether it is on (the view switch, the map legend's kinds, the theme cards, Summary's Day/Week), and Settings says which tab is current; a tab chosen from the keyboard keeps the focus.
- A card's fold mark is reached with Tab and folds or opens with Enter or Space, the focus staying on it.
- The focus is seen wherever it is, in one ring, also inside a clipped pane.
- A touch screen, with no hover, shows a row's ⋯ always.
- When the system asks for less motion, nothing on the board moves (no animation, no transition, no smooth scroll), in every theme.
- What is chosen or hidden is not told by a colour alone (#590): the chosen theme has a check mark, a hidden kind in the map's legend is struck through; a seen or done Radar row is quieter in its colour, not see-through, so it stays readable; the header's controls keep a readable contrast in every theme (Poster's search button among them).
- The map's and the Board's idle sessions step back (a quieter name, a smaller dot) and the focus and the waiting ones step forward (bolder), so what needs me is seen first; the map's lines are thin and a branch is tinted by its state (#595).
- A leaf is measured as it is drawn, bold or not, so its name is not cut.

PANE-20. **The day strip** (#663).

- The strip of the day under the header covers my workday (Settings → Calendar, 09:00–18:00 by default), stretched only by today's meetings: an event that starts today and is shorter than 12 hours, up to midnight at most.
- A longer event (an absence, days off a calendar sends as a timed event, which in another time zone starts late today) never stretches it: it is drawn only where it overlaps the strip, and its busy time leaves no free window there.
- The span is decided once (`stripSpan`); the strip only draws it.

PANE-19. **Narrow screens** (#587).

- Down to 390 px wide (a phone, a pane beside a terminal) nothing sticks out sideways and nothing overlaps: the task picker's rows wrap their key and summary and keep their buttons; Settings puts its tabs in a row above that scrolls to the current one, its path on a line of its own (cut short, whole on hover), and its forms, the agents' table among them, shrink to the dialog (by the form's own width, not the window's); Summary fills the screen, its head on two lines, its charts with their three columns; the day strip names every other hour; Search's scopes are a grid of three; the map's legend and zoom go on two lines across a narrow map (the room they take is kept free of the tree), and a leaf is no wider than the map leaves room for at the smallest zoom; the header of every view shortens as the Board's does.

## Assignments

ASG-1. **A hand-over is an assignment** (#692, #693).

- Every way the board hands a task to a session (a Radar row's Hand over, Your turn's, a PR's, a mail's or a list item's Ask, a reply, a stranded task sent again) makes one: the session, its agent, the way it went (the session's tab, the Claude app's queue, Codex's queue, a closed session resumed, a text the page copies to paste), the rows it was handed from, what it is about (ASG-9), a hash of its text (the text is not kept here), when, and the history of its states.
- A queued one is made before it can be typed in.

ASG-2. **Its states.**

- In queue (in the board's queue for a tab or the app); handed over (typed in, or taken by the app's Stop hook); sent (given on with no word back: Codex's own queue, a closed session resumed with it); copied (the page copied it for the user to paste); cancelled (the user cleared the queue); not delivered (the session went away first).
- Sent and copied are never shown as handed over: nothing has said so.

ASG-3. **The same task twice is one.**

- A session's queue keeps a text once: handing the same text to the same session again while it waits is the same assignment, and it learns the new row.

ASG-4. **Settled by identity.**

- What becomes of a queued assignment is recorded where it happens (the queue typed in, cleared, stranded, taken by the app) in the same change of the board's state, each assignment of that session with that text, never the n oldest by a count.

ASG-5. **What is kept.**

- The board keeps the last 300 assignments of 30 days; the page gets the open ones and the others of the last day, without the hash of their text.

ASG-6. **The page decides nothing.**

- A row's assignment is the newest that names it, and the row shows its state ("In queue", "✓ Handed over", "Sent", "Copied"); cancelled or not delivered, the row offers Hand over again.
- The page keeps no hand-over marks of its own.
- A tab tells what becomes of the assignments it made (typed in, cleared, not delivered), never another tab's, and never one made before it loaded.
- One it made a moment ago (a minute) stays as its answer said until a state has it: a state asked for before the hand-over does not take its mark away.
- What becomes of it is told by its history (#703): a step taken between two of the page's polls (typed in, then working) is still told, once; the tab stops watching one once nothing more can be told of it.

ASG-7. **The ones that need you come to Your turn** (#695).

- The board decides which assignments need the user: not delivered (its task still waits aside on the session's card, S-15: neither sent again nor dropped) and stuck (in the queue longer than 30 minutes: the session has stayed busy).
- Each is a row of Your turn, from when it began to need the user, with what can be done there: Send again (into the session if it lives, else it is resumed with it) or Drop for one not delivered, Take off the queue for a stuck one.
- A task the user cleared needs nothing.
- Such a row is sent to the page however old it is, and notifies like any new row (NOTE-1).

ASG-8. **Then its session's turn** (#697).

- Handed over or sent, an assignment is working once its session's log has its prompt from the hand-over on (ASG-19: known by its text) (an app's session: once it works on after its Stop hook took it; so a task given to Codex's queue or a resumed session is confirmed too).
- Working, it is done once the session is not busy and that turn has a mark of its own (kept with it: ✅ 💡 👉 ⏳ 👥), or after 20 s with none; a session that went away ends it.
- The row says "Working", and done says how the turn ended: "Done", "Waits for you", "Waits for a process", "Waits for others", the mark before it.

ASG-9. **Where it went, and elsewhere** (#697).

- An assignment keeps what it is about (the title of the PR, mail, item or build it came from).
- A session's card has a mark with the count of its assignments of the last day; its menu lists them, newest first: when, what about, what became of it.
- On Your turn's row of one that needs the user (ASG-7), "Another session…" lists the other live sessions: the one picked gets the task instead, and the first is settled (taken off its card or its queue).

ASG-10. **A task is never lost or doubled on its way again** (#699).

- An assignment keeps its source: sent again or elsewhere, the source's rule is asked again (SRC-12), on Your turn and on the card (S-15) alike, and the new one keeps the rows and title of the one it replaces, so its rows stay handed over.
- The task is claimed first, taken off its card or queue at once, so a second click finds nothing and the queue's typing, which checks each text is still queued before typing it, does not type it into the first session; it is settled once it has gone on and given back, in its place, if it has not.
- A card's entry names the failure that is its own: an older failure of the same text, dropped or sent again, needs nothing.
- To a session the board can only copy a text for, a failed task goes and stays on its card (nothing says the paste happened), and a stuck one is refused.
- "Another session…" reaches a live session of any agent.
- A slash command is a command, never an assignment.

ASG-11. **Working and done are said only on evidence** (#701).

- A prompt is a task's own only when it is the task's text (ASG-19), newer than the session's last prompt at the hand-over, and no other assignment of the session took it (the older takes it first): a task given to a session already in a turn is not confirmed, nor ended, by that turn.
- A turn with no mark of its own ends after 20 s of continuous quiet: a busy moment starts the quiet again, and waiting for an approval is not quiet.
- One handed over or sent with no word back for a day is no longer watched.
- The board's loop writes its state only when an assignment moves.
- The limits (300, 30 days) apply to settled history: one still queued, working or needing the user is kept however old, however many came after it.

ASG-12. **Second review's corrections** (#705).

- An approval waited for is not quiet: the quiet starts again after it (a mark of the turn's own still ends it).
- What the limits keep includes every one still watched (handed over or sent in the last day); settled history is aged and ordered by when it settled.
- The same text queued from more than one source is one assignment that keeps every source, and a move or retry asks each one's rule.
- A row belongs to the assignment it was handed to last: one its task joined in a queue counts from then.
- A claimed task given back goes before the entry that came after it, else after the one before it, else to its place.
- A tab watches its own queued one until its outcome is told, however long; the minute a fresh one stands for the row is kept apart from that watch.
- A garbled answer from Codex's daemon to initialize is no answer (CX-2a).
- Known limits, accepted: a browser without Web Locks claims notifications without a lock; a notification the browser refuses to make is not tried again.

ASG-13. **A task in flight is never in two places, nor in none** (#707).

- A queued task is taken off the queue before it is typed (back at its head if it could not be), so no move can take it while it is typed.
- A task claimed by a button is kept on its assignment in state.json until it has gone on or is given back; a claim no one holds any more (ASG-17) is given back, and a text no one types any more is taken as typed.
- A claimed one is claimed once, and the same text queued again meanwhile is a new assignment.
- A session that goes away strands only what is still queued when the card is written.
- Whether the board can only copy a task is decided by the routing itself, not by a look before it.

ASG-14. **Third review's corrections** (#709).

- However typing ends, an error too, the task reserved is settled or back at the queue's head; a session has one reservation at a time; a task typed is settled by its reservation only, so the same text queued again meanwhile is still to be typed.
- Close all waits for a task being typed.
- A claim carries a token: one the board is still in the middle of (a slow resume, a laptop asleep) is not recovered (ASG-17: its lease), and only its own token releases or gives it back.
- A closed Codex session resumed in its app gets the text in its queue (sent, not copied).
- The session's last prompt is taken before the send.
- A move keeps every source, asks each one's rule of the agent it goes to and marks the session with each.
- Each row keeps its own last hand-over.
- Codex's daemon must answer initialize with a result object (CX-2a).
- (Its known limit, the same text handed again during a move of it, is gone with ASG-16.)

ASG-15. **Fourth review's corrections** (#711).

- A hand-over to a queue the board keeps (a tab's, the Claude app's) is recorded with its queue's text in one write, through the agent (`queue_in`), and a move lets its task go in that same write: a board stopped at any point has the task once.
- A typing is never left owned: its lease runs out however its write ends (ASG-17), and its outcome is kept so the next look settles it as it went (typed, or back on the queue).
- Close all does not close a session a task was typed into while its log does not show the task's prompt yet (ASG-19; the look before typing still says idle).
- A reservation is bound to its assignment: the same text handed again while it is typed is a new assignment, the typed one is settled alone, and a failed typing puts its own entry back on the queue (ASG-16: the hand-over made meanwhile has an entry of its own, so two tasks are queued).
- A direct send (Codex's queue) knows its own prompt by its text, whenever the send's answer came (ASG-19).

ASG-16. **A queue entry knows its task** (#716, #717, epic #722).

- A session's queue holds entries `{id, text, asg}`: each has its own id, and a task's names its assignment.
- Whether a hand-over is the same task as one still queued is decided once, by the assignment (ASG-3: it joins it while it waits in the queue); a hand-over made while the first is out of the queue (typed, moved) is a task of its own, with an entry of its own.
- Settling, typing, claiming, giving back and stranding go by the entry and its assignment, never by the text's hash or a count: the same text handed again while a move of it is under way is given back or cleared alone (ASG-14's limit gone).
- A state from before (bare strings) is read as entries with the same ids at every load, each task bound once to its open assignment; a typing and a claim holding a bare string are read the same way.
- Only the model (`assignments.py`, `actions.py`) touches the queue; the rest asks it, and the page still gets texts.
- Read from before, one string standing for two queued assignments (a failed typing beside a hand-over of the same text) gives each its own entry, and a typing that names no assignment is bound to its own (#724).
- A task on a card has an id too (its queue entry's): the card's send and drop act on the one picked, never on every one of the same text.
- Invariant, checked after every write in the tests: a queued assignment's task is in exactly one place (a queue entry, a typing, a claim), an entry's assignment is a queued one of its session, a failed one is at most once on its card.

ASG-17. **A task in flight is held by a lease** (#718, epic #722).

- A claim (a move, a drop) and a typing carry a lease in state.json: the run of the board that holds it (an id made at start), its process, and until when.
- Its holder renews it every ten seconds while the work runs (a slow resume keeps it), and stops when the work ends.
- A lease no one holds any more is recovered (ASG-13): this board's own once it was not renewed for 30 seconds by the board's own clock (a laptop asleep keeps it); another run's at once when that run's process is gone (the board restarted), else once it was not renewed in time (another board process, hung).
- A holder that comes back after its lease was recovered touches nothing: a typing is settled, put back or renewed only by its own entry, a claim only by its own token.
- How a typing ended is kept by its entry until it is written, so a failed write is settled as it went at the next look; with nothing known (the board restarted), a typing whose lease ran out is taken as typed.
- A claim or a typing from before leases (0.9.29) is recovered after five minutes.
- Nothing about who holds a task lives only in the board's memory any more.
- (Close all's wait after a typing: ASG-19.)

ASG-18. **Fifth review's corrections** (#727).

- A read-modify-write of state.json is one at a time across processes too (a second board, the MCP server): a lock on `state.json.lock` from the read to the replace, taken once however deep the calls.
- How a typing ended is forgotten only once its write is done (a try on a copy, or a write that fails, keeps it), so a typing that failed and whose write failed goes back on the queue, never delivered.
- A move whose claim was recovered while it routed writes nothing of its hand-over: the hand-over's write checks the claim is still its own, else the whole write is dropped and the task stays where it was.

ASG-19. **A task's prompt is known by its text** (#719, epic #722).

- A session's entry keeps its last eight prompts by the key of their whole text (before the card's cut to 500 characters; a paste's wrapper dropped, white space as one space); an assignment keeps its text's key.
- Its prompt is the oldest one of its key that is newer than the session's last prompt at the hand-over and that no other assignment of the session took: no window of time, so the user's own prompt right after a hand-over is not it, a slow send's is, and the same text handed twice takes one prompt each, in order.
- An app's session (its Stop hook takes the task) is still confirmed when it works on.
- An assignment from before (no key) goes by time as it did.
- Close all does not close a session while a task typed into it or sent to it does not show its prompt in the log yet, and reads the queue, the typing and the assignments for each session just before closing it; it gives up waiting once the log has a newer prompt that is not the task's (the session went on) or after two minutes (the prompt will not show: a limit, not a guess).
- Only slash commands and the note to a resumed session are queued without an assignment.

ASG-20. **A send to another agent goes through an outbox** (#720, epic #722).

- Before the board sends a task to Codex's queue or resumes a closed session with it, it writes the send down in state.json (to whom, the text, what its assignment will be, and a moved task's claim), held by a lease while it goes; the write that records the assignment takes it off.
- A send that fails is written off and a moved task goes back.
- A send no one holds any more (the board stopped, or the record's write failed) is settled by the target session's log: its text there as a prompt newer than the one before the send means it went (its assignment is recorded, a moved task let go); none after two minutes proves nothing, so the assignment is unsure (ASG-22).
- While a send is on the outbox, its moved task is neither recovered nor given back, and a holder that comes back after it was settled writes nothing.
- (ASG-12's limit is gone.) A text the page copies goes through no outbox: nothing is sent.

ASG-21. **The page's assignments are an ES module** (#721, epic #722).

- What the page knows of assignments (the server's list, the row each belongs to, the hand-overs this tab made and still tells about) lives in one ES module, `static/js/state/assignments.js`, with no build step: it has no DOM and no words, it says which message to tell and the views say it and draw.
- The page's scripts reach it only through its API, its default export imported as `Assignments` (`mine`, `fromState`, `rowHanded`, `forSession`, `needing`, `watching`).
- A check forbids the scripts its maps and the server's list (board.js only hands each state's to it); check_page parses each module as one and runs this module's model.
- The pattern for the next modules (notifications, the Radar's state): one file under `static/js/state/`, state private, API frozen and its default export, pure (no DOM, no words), tested in check_page.
- The page's first loads and its state polling start once every module has run (check_page: `paceLoop()` only in `startDialogs`, which `main.js` calls).

ASG-22. **A task whose arrival cannot be proven is not sent again by itself** (#732, epic #722).

- Where the board cannot tell whether a send arrived (Codex took longer than its answer's time; an unheld send with no prompt in the target's log two minutes after its last renewal: a busy Codex keeps a queued text, a log may be missing), the assignment is *unsure*: its task waits on the session's card in Your turn ("Whether the task arrived is not known") with Send again, Another session and Drop, and a moved task is let go from its source (it is on that card now).
- Its prompt showing up later makes it working and takes it off the card.
- A send that Codex refused is failed as before.
- Evidence is never shared: a prompt one assignment or send took is no other's, for a send's settling and for Close all alike (the same text handed twice needs two prompts).
- A closed target's log is read from the index.
- A move whose task was recovered before its send sends nothing.
- A command (a text starting with `/`) is no task: it goes without an outbox or an assignment.
- Sent again, elsewhere or dropped, an unsure one is let go (cancelled): the new hand-over owns the text's prompt, one proof for one hand-over, and a dropped one is watched no more and ages out (#822).

ASG-22a. **An unsure task is settled however late and wherever** (#768).

- It is watched as long as it is unsure (no one-day limit: it waits for the user).
- A session that closed is read from the index: its prompt there means the task went and its turn is over (done, with that turn's own mark), off the card.
- Send again reads the session's log once more first: the prompt there means it arrived, nothing is sent ("the task arrived after all").

ASG-23. **Copied only when the clipboard took it** (#772).

- A task the board can only copy for the user (a session in the Claude app) is *copying* until the page says whether the clipboard took its text: then copied.
- Refused, it is failed and waits on the session's card, where Copy and Send again copy it again; a task sent again from its card that is refused again stays there alone (the new one is cancelled).
- No word from the page in two minutes: unsure, on the card.
- Codex's text waits in its app's input box: nothing to copy, it is copied.

ASG-23a. **A paste is watched until it is settled** (#791).

- A task copying when the board stopped, for however long, is unsure at the next look when the page never said whether the clipboard took it: on the session's card, needing the user, its text no longer held aside.

ASG-24. **An assignment's life is one table of moves** (#781).

- Its next state comes from its state and what happened, and from nothing else: queued is typed or taken (delivered), cleared (cancelled) or stranded (failed); copying is copied, refused (failed), silent (unsure) or dropped as a repeat (cancelled); delivered, sent and unsure arrive (working); sent is lost (unsure); working ends or its session goes (done).
- Done, cancelled, copied and failed never move again, and a move not in the table is refused.
- One function moves an assignment (`assignments.step`); the others only say what happened.
- Random orders of the board's operations keep its states, its sessions' cards and queues and the clipboard's store in agreement (`tests/test_assignment_moves.py`).

ASG-25. **A task's mark is its own turn's** (#792).

- A task's turn ends at the session's next prompt: its mark (the session's mark of the turn, TURN-13) is one made after its prompt and before the next one.
- A later prompt with no mark of the task's own known ends its turn with no mark: not known, never a later turn's.
- A working task whose session closed takes its own turn's mark from the closed session's log; with no log, none (#818).
- A slash command never goes to a Claude app session's queue (its Stop hook cannot run one): the page copies it; one queued before stays queued, in sight (#820).
- The page is never sent an assignment's bookkeeping: its text, the hash of it, a move's claim or the prompt before it (#818).
- A session's `tell_session` that got no answer in time says it is not known whether the text arrived and not to send it again, never "not sent" (ASG-22, #818).

## Notifications

NOTE-1. **What is news** (#672; decided in the page's Notifications module, ARCH-9, #736).

- A notification is due when a row comes into Your turn: a session, or a tab the board started, whose wait began anew (its own since, as Your turn shows it).
- What already waited when the page opened is not news; nor is the same wait again; nor is one I see: the board in front (visible and focused), or that session's own terminal tab in front.
- Only Your turn notifies: 💡 and ✅ never, the Radar not yet.
- It is decided once (`turnNews`); no view notifies by itself.

NOTE-2. **The notification** (#672).

- The browser's own (Web Notifications), so the same on macOS, Windows and Linux, while the board's page is open.
- One session: its name and what it asks; several at once: one notification with how many and their names.
- A click brings the board up and, for one session, goes to it as a click on its row.
- A new one for the same session (or a new burst) alerts again: each wait has its own tag, since macOS shows no banner for a notification that only replaces one it holds, and the old one is closed (#678, #680).
- The bell beside Your turn's count turns them on (the browser asks its permission at the first click) and off; it is kept per browser, off until turned on, and says when the browser blocks them.

NOTE-3. **The board's face** (#682).

- The board has an icon (five petals around a centre on the aurora's night, #684; `bin/icon.py` draws it) and a web manifest (MY CENTER, standalone, from /), so a browser can install it as an app: its own window, a Dock icon, and, where the browser does so, its notifications under its own name.
- Nothing needs it: the page in a tab works as before.
- Notifications and the tab carry the icon.
- The sound of a notification is the system's setting for the browser, not the board's.

NOTE-4. **Several tabs are one board** (#690).

- A board tab in front tells the others (it renews the word while in front and takes it back when it goes behind), so a tab behind tells nothing the user sees in another one, as if that board were in front; and each wait (a session, and when its wait began) is told once, by the first tab to claim it, however many tabs saw it and in whatever batches (#703): a tab that sees a wait already told with a new one tells the new one alone.
- Claims are made under a lock every board tab shares.

## Security and privacy

The board reads the user's work: mail, chats, issues, pull requests, builds, the sessions' conversations. It keeps
parts of it on disk, and some of it goes to the model. These rules say what the board promises about that, and what it
does not. A rule the code does not keep yet is listed under **Gaps** with its issue.

### Words

- **The model:** Claude, asked by the board through `claude -p` under the user's own Claude Code login.
- **New to the model:** text of other people's that the model has not seen in a session of the user's: mail, Slack
  messages, Jira and Linear comments, pull request conversations. A session's own conversation is not new to it.
- **The data directory:** `~/.mycenter` (`MYCENTER_HOME`): the config, its backups and history, the state, the caches,
  the token, the usage counts.

### Rules

SEC-1. Only three kinds of calls leave the computer: the board's own requests to the sources the user connected, with the user's credentials; the plugin's daily version check (CFG-18), a public file read with no login and nothing about the user; and calls to the model (SEC-2).

- Nothing else: no telemetry, no crash reports, no fonts or scripts from the internet.

SEC-2. Every call to the model is one of these, each counted under its own name (CFG-16).

- By themselves: the recaps (REC-1) and the Radar's check (RAD-4), both with a switch in Settings → Helper.
- Only on the user's click: the note on closing a session (S-17), a handoff, a list's queries.
- A new kind of call is a change of this rule.
- Each runs with no tools, neither the built-in ones (`--tools ""`) nor the user's MCP servers, and keeps no session (`--no-session-persistence`): the model only writes text.
- Through Codex, CX-14.

SEC-3. What each call sends:

  - a recap: the session's first prompt, its last recap and the end of its conversation: the user's prompts, Claude's texts and what its tool calls did in its own words; commands and tool results are left out;
  - the note on closing: the session's task, its recaps and the end of its conversation, as a recap;
  - a handoff: the parent session's whole conversation, as a fork of it (`--resume --fork-session`): what the model already holds;
  - the Radar's check: of each candidate, its kind, who it is from, its title and the start of its text (800 characters);
  - a list's queries: the user's words, the names of the connected instances and workspaces, the user's issue key prefixes and repositories; in its second round, each query's count, first titles and error.
- No call sends a secret the board holds (a keychain or environment value), the config or a file of the data directory.
- A handoff sends the conversation as it is, with whatever the session itself saw.

SEC-4. Text new to the model goes to it by itself (not on a click) only after the user agreed once: the first time the Radar's check would send such text, the board asks in a bar above the Radar, and until the user says yes it decides by the coarse filter alone.

- The bar asks one short question in plain words (who sends what is not in it) with its two buttons; what is sent, what is never sent and where to change the answer are one click away, behind "What is sent?" (#217).
- The answer is kept in the board's state, not in the config: no tool of the board's (the config tools, the MCP tools, an undo) sets it, only the bar's click; until it is yes, a verdict the model gave before is not used either.
- No switches the check off in Settings → Helper too, and the user can switch it off there at any time; switching it on again asks again unless the user had said yes.

SEC-5. The prompt reaches `claude -p` through its standard input, never its arguments: a process's arguments show in `ps`, in crash reports and in tools that log commands, and they have a length limit.

SEC-6. Secrets are references only (`keychain:NAME`, `$NAME`) and Claude never sees a value (CFG-4); a calendar's secret address is a secret too.

- The settings page gets the config with secrets hidden, as Claude does, and what it sends back hidden keeps its saved value.
- The board reads the value when it makes a request, and no secret appears in a URL, a log, an error, the page or a process's arguments (Exchange's curl gets its password through its config on standard input).

SEC-7. The data directory can be read only by the user (0700), and so can every file in it (0600): the config, its backups (`config.json.bak`) and history, the token, the state, the caches.

- A file the board copies or rewrites keeps these rights.
- A board started on a directory with wider rights narrows them.

SEC-8. What would pile up is cleaned: a prompt handed to a new session is removed 3 days after it was written (the session reads it when it starts, or when the user sends it in the Claude app), a request file of a call that was cut off after an hour, a temporary file of a write that was cut off after a day.

- The board removes them when it starts and every six hours; only its own files, never a link.

SEC-9. The board's server listens on 127.0.0.1 only.

- It answers only a request whose Host is `127.0.0.1:PORT` or `localhost:PORT` (no DNS rebinding); a POST also needs the token the page holds (no cross-site requests), kept in the data directory (SEC-7).
- It sends no CORS header, so no other site's page can read its answers, and every answer is `no-store`.

SEC-10. The board runs no shell: every command is a list of arguments.

- A string from a session or a source that goes into a terminal is quoted for its language (AppleScript) or sent as plain keys (tmux `send-keys -l`).

SEC-11. The board itself writes to a source only to approve a build or answer its input, and only on the user's click, which names what it lets go on first (CI-10).

- It starts, re-runs and cancels no build, and sends, moves or deletes no mail or message: what a session does is the session's, under the user's eyes.

SEC-12. The repository holds no secrets, in its history either: gitleaks checks every pull request and, weekly, the whole history.

- The recordings hold only made-up people and local hosts (DEMO-12).
- Local files (`.env` files, keys, a board config copied into the clone, editors' files, virtual environments, logs) are in `.gitignore`, and no committed file is.

SEC-13. The privacy text (README, the guide) names every call to the model, when it runs and what it sends (SEC-2, SEC-3), and what the local server gives and to whom (SEC-9, SEC-14).

SEC-14. What the board does not protect against: a computer used by several people; another program on the computer, which can read the server's GET answers (the Host check stops web pages, not programs), and, running as the user, the data directory; the model provider's own handling of what it is sent; a source that is itself compromised.

SEC-16. Every call the board makes to the model in the background (the recaps, the close note, the Radar's check, the lists' queries, the hand-off's fork) runs with --setting-sources "": none of the user's or the project's settings, so a project's hooks, its CLAUDE.md and the plugins do not run or read in it.

- The hand-off forks the session's conversation, which holds what it needs; the folder it runs in only finds that conversation (#246).

SEC-15. A call to the model that fails is not repeated at once (#240).

- The board's own calls (the recaps, the Radar's check) wait while the model can't answer: after the usage limit, until the time claude names for its reset, or 30 minutes when it names none; after a login error, 15 minutes; with no `claude`, an hour; after another error (the network, a bad answer), a pause that grows: 1, 2, 5, 10, then 30 minutes.
- Meanwhile the rules decide on the Radar and the recaps stay as they were; nothing is queued for later in bulk.
- A bar above the Radar says it for the limit, the login and a missing `claude` (not for a passing error): what is paused, until when, with Retry, which lets the board ask at once.
- A call on the user's click (the closing note, a handoff, a list's queries) is never held, and when it answers, the board's own calls go on at once.

## Speed

The board is for many sessions at once: twenty live sessions are a normal load, not a big one (#248).

SPD-1. The board does not ask the system about the live sessions' processes once per session and per reader: one `ps` gives all of them, and what it gave serves every reader for two seconds (the board, the Radar's parts, the colors of a new session, the background threads); a session it has not seen yet asks again.

- The state the page asks for every few seconds takes under 100 ms with 20 live sessions on the demo (#241).

SPD-2. Where a local repository's `origin` points is asked of git once and kept on disk by the mtime of the repository's git config (a changed remote asks again).

- After the start the board finds them for the session folders, the projects and the roots' clones in the background, so a click that looks for a clone or where to clone one does not wait for git (#242).
- A folder inside a repository is kept by its root's config; what repository a folder is follows its origin and the connections set up, never a first answer kept for good (#824).

SPD-3. A click answers at once: the new-session dialog of an issue opens before the server answers, with what the list already knows (the key, the summary) and "Finding where to work on it…" in place of the folders; the rest fills in when it comes, and what the user typed meanwhile stays.

- Create is off until then.
- Create takes the issue and the folders as the dialog showed them (kept five minutes), not asking Jira and the repositories again (#242).

SPD-4. What a long operation is doing is said as text, with a spinner, never on a button: a button keeps its own label, and while it can't be pressed it looks so (#242).

SPD-5. A long operation does not hold its dialog (#243): Create (an issue's session) and Clone close their dialog as soon as they are pressed, and the coming session's card shows the steps (reading the issue, cloning, fetching, the worktree, the terminal) and the seconds; the user works on meanwhile.

- One that fails says why on its card, with Retry: it does the same again (a clone: its dialog comes back with the folder given).
- Git: no fetch right after a fresh clone, none when the branch already has a worktree, one fetch at a time per repository, and one done in the last minute serves.
- Only a fetch that succeeded serves the next minute; a failed one is tried again by the next asker, and the work goes on with what the clone had (#824).
- A folder at a task's path is used only if it is a worktree of the task's clone, on the task's branch; else the user is told to pick another place, and nothing of it is touched or switched. A vanished worktree's record is let go and the worktree made (#824).

SPD-6. The page asks the server for the board's state one request at a time: a refresh asked while one runs is folded into one more after it, never a pile of them, and an older answer never lands after a newer one.

- The pace follows the board: every second while an operation runs (SPD-5), every 3 seconds while Claude works, every 6 when every session waits, every 30 in a background tab; a tab that comes back refreshes at once.
- The other sources (PRs, mail, lists, the calendar, the archive, the version) poll five times slower in a background tab.
- Folding or opening a card draws the sessions (or the archive card) again, not the Radar; each session's PRs, mails and list items are found in one pass over the sources, not one pass per card (#244).

SPD-6a. **A hung or gone server is seen** (#612).

- Every call of the page fails after 30 seconds without an answer.
- While the board's state cannot be had, a steady mark in the header says there is no connection and the board shows what it last had (its tip: why); the first failure also says so in a toast.
- The next answer removes it.

SPD-6b. **The poll carries what the page draws** (#613).

- A live session's transcript turns and its search text, and a recap's earlier steps, are not in the polled state: the Board's and Recaps' search asks the server which sessions and recaps have the words in their whole text, once per query, and an opened recap asks for its steps (again when it changes).
- The demo world's polled state stays under a size ceiling (a test).

SPD-7. A transcript is read by one reader at a time, each record once.

- The board's threads (the watcher, the page's requests, the Radar's parts) read the live sessions at once; two readers of one transcript must not both move where it was read to, or the records after it, a session's answer among them, are never read (#451).

## Demo

DEMO-1. `bin/demo.py` runs the board on a made-up world, beside the user's board and apart from it: its own data directory, its own Claude home (`MYCENTER_CLAUDE_HOME`), its own port (7790 by default).

- The user's board, sessions and sources are not touched.

DEMO-2. The world comes from one scenario file, `demo/scenario.json` (`--live N` keeps only its first N live sessions open, the rest closed: the board with few sessions): the sessions, live and closed, with their conversations, branches, pull requests and recaps; times are relative to now, so the world always looks fresh.

- Its people, companies, issues and repositories are made up.

DEMO-3. A live session of the demo is a stand-in process whose terminal is a pseudo-terminal of the demo's own: the board sees it live as a terminal session, and nothing the board does to it (go to it, type into it) reaches a tab of the user's.

- The demo's terminal driver takes what the board types: a prompt goes to the session's history and the session works on it (so a task handed over from the Radar is taken), /rename names it.

DEMO-4. The demo asks no model: the recaps come from the scenario, made fresh, and the Radar's check is off.

- Its stand-in for `claude -p` makes the note on closing a session (S-17) from the recaps the board sends, and gives no answer to any other call.

DEMO-5. Ctrl+C stops the board and every stand-in; a second run builds the world anew, in a directory that holds a demo's world or none.

DEMO-6. The demo's sources are one stdlib server of its own, on the port after the board's: it plays Jira, Bitbucket Server and an iCal calendar from the scenario's "jira", "bitbucket" and "calendar", in the shapes the board reads from the real systems, with the world's times fixed when it starts.

- The sessions' pull request links point at it.
- So the Radar has its events (a question, a new task, a review, a meeting) and the "In work" tail.
- It also plays Gitea from the scenario's "gitea": two pull requests no session works on (mine with changes asked on a line, and one my review is asked in), so they are on the Radar's top; and Gitea Actions in the back office's repository, where my session's branch has failed tests.

DEMO-7. The demo reaches no real system: every source in its config is its own server's or its own tool's, never the user's `gh` (it reads the user's own GitHub) nor `teamcity`; the Radar's model check is off.

DEMO-9. The demo's server also plays Exchange Web Services: the inbox (people's mail to me and to the team, a robot's notification), the work calendar with meeting bodies; an iCal calendar is the personal one.

- Its Exchange uses basic authentication, as curl's NTLM needs a real handshake.

DEMO-10. The demo's server also plays Slack's Web API and Linear's GraphQL API; the board reaches them there because MYCENTER_SLACK_API and MYCENTER_LINEAR_API (set by bin/demo.py, and by tests) replace their public addresses.

DEMO-11. A functional test runs the whole demo (`tests/test_demo_e2e.py`): the board, its sources' server and the stand-in sessions, as `bin/demo.py` starts them; it checks what the board shows from every source against the scenario: the cards and their recaps, the Radar's top and "In work", the pull requests and build chains, no source in error, nothing real reached.

- It runs in CI on Linux and macOS.

DEMO-8. The demo plays GitHub and TeamCity with stand-ins for their command line tools (`gh`, `teamcity`), which the board finds by its config's "cli" as it finds the real ones; they answer the calls the board makes from the scenario's "github" and "teamcity".

- The live sessions work in folders of the demo's world (`~/.mycenter-demo` by default) that are git folders with an origin only, so the board finds their pull requests and build chains by the branch.

DEMO-12. The demo answers as the real systems do, and that is checked, not believed.

- For each request the board makes to a CI there is a real answer recorded in `tests/recorded/<system>/` (by `bin/record.py`, from the system run in a container or a sandbox, never from a work server: the repository is public); the board's parser is tested on the recordings, and the demo's stand-in's answer to the same request has only fields the recording has, of the same types, with states the recording has.
- A recording holds no name, mail or host of a real person or organization.
- The unit tests read the recordings only; recording again runs by hand, weekly and before a release, apart from the checks of a pull request, and a difference fails that run, not a merge.
- GitHub Actions are recorded in a sandbox repository of the author's (its owner recorded as "you") and only by hand: the workflow's token cannot push, dispatch or approve there.

DEMO-13. The demo's world has Codex in it (CX-1): threads of Codex's desktop app from the scenario ("codex"), their rollouts in the world's Codex home, and a stand-in `codex app-server` that lists them in the shape a real one's thread/list has (recorded, CX-22) and names them (thread/name/set), and a stand-in `codex queue` that starts a turn in the thread's history (CX-8); Codex is on in its config.

DEMO-14. The README's GIF tells one story on the demo board and is recorded by a script, never by hand (`node bin/tour.mjs`: the demo, headless Chrome, a drawn cursor, captions, ffmpeg): sessions of both agents at work, one waiting for the user, a question coming in on the Radar, handed over to the session that works on its issue, which takes it; then the map (#537): the sessions by whose turn it is, that session in focus with its tasks, and its task with the other sessions that share it.

- It is recorded again before each release, so it shows the board as it is.
- The guide's pictures are taken the same way (`node bin/shots.mjs`): the map, Your turn and the Radar, the Board's rows, Codex's rows among Claude's, all on the demo.

DEMO-15. The headless Chrome that the board's scripts start (the browser tests, `bin/shots.mjs`, `bin/tour.mjs`) is started in one place (`bin/chrome.mjs`) and never outlives its run (#631: orphans of killed runs, holding their debugging port, took the links that macOS opened in the default Chrome).

- Each run's Chrome has its own profile folder (`mycenter-chrome-*`) with an owner file (the run's pid, Chrome's).
- However the run ends (done, an error, Ctrl-C, a timeout's SIGTERM, SIGHUP), its Chrome is stopped and its folder removed, along with the run's server and temporary home.
- A run killed outright (SIGKILL) cannot do that: the next run does it first, and it stops only a Chrome that it has verified as such an orphan: its folder's owner is gone and its command line names that folder.
- A run still going on (a concurrent job) and any other browser are never touched.
- A folder from before owner files is removed only once it is an hour old and no Chrome uses it, unless that Chrome's run is gone (its parent is init).
- A backlog of folders is removed in the background.
- Checked by `tests/chrome_lifecycle.mjs` with a stand-in Chrome; there is no `ps` on Windows, so it is skipped there.

## Architecture

How the code is built, as rules: each is true of the code now and has a test that fails when the code breaks it
(#734). Where the code is not yet where the architecture goes, the Gaps table says so, with its issue. `CLAUDE.md`
says how to work by these rules; `docs/architecture.md` describes the parts and how data flows through them.

ARCH-1. **The packages are layers.**

- `mycenter/` is six packages and the `board` package above them; a module imports from its own package and the layers below it (`tests/test_layers.py`, `MAY`): `settings` at the bottom; `services`, `rules` and `sessions` above it; `sources` and `agents` above those; `board` on top.
- Nothing imports the board or `server.py`, by any form of import.
- A lower layer that needs something of a higher one gets it by registration (`feed.register`, `@confgate.check`, `@confgate.conversion`), never by an import, inside a function or not.

ARCH-2. **`server.py` is HTTP only.**

- It reads a request, calls the board or a module, and sends the answer; its own functions are the token, the version and `main()`, and a route is a few lines that call the board.
- What the board does is in `mycenter/board/`, which knows nothing of HTTP.

ARCH-3. **The board is a package of modules, one per part of the page,** and a function has one name: the package re-exports nothing, modules call each other by the module's name (`views.pr_view()`), and `base` (the index, a live session) imports no other board module.

ARCH-4. **Only `services/` calls a service** (SRC-2): HTTP, IMAP, the `gh` and `teamcity` command lines, a helper model; no function only passes a call on to a connection.

- Each service kind is its own module under `services/kinds/` (`jira.py`, `github.py`, `teams.py`, `codex.py`, ...) behind the shared contract (`kinds/base.py`), and `services/connections.py` is their registry: the rest of the board reaches a kind through it (`connections.github`, `connections.KINDS`, the helper models), and a kind's own types (its error, the Codex server) from its module (#738).
- A service is a `Connection`, a mailbox a `Box`, an issue source an `IssueSource`: abstract bases, so a kind without a method of its base cannot be made.

ARCH-5. **The board reaches sessions through `mycenter/agents`** (AG-1..AG-4): only an agent's provider and the sessions' own code call an agent's own mechanics, and every feature is offered for every agent or names its exception (AG-0, AG-3, AG-7).

ARCH-6. **A decision is made in one place:**

- whether a conversation or a PR waits for me in `rules/turn.py` (every source with conversations runs the same scenarios), objects are found through `sources/objects.py`, which sessions work on an object in `sessions/fit.py` (and the page resumes a session only in `openSession()`), and where an object goes on the page (`card_of`, `needs_me`) on the server.

ARCH-7. **Meaning is decided once, in the model; the views draw it** (M-0a, M-0d, M-0o).

- A session's status word and sign come from `stateOf`, an object's type, open word and actions from `objectOf` and the server's fields; no view works them out again.
- A bug seen in one view is fixed in the model, and every view moves onto it.

ARCH-8. **What the board keeps has one owner.**

- Each file and folder under the board's data is named by one module, and the others ask it.
- `state.json` is read and written only by `sessions/actions.py`: read with `load_state`, changed with `update_state(fn)` under its lock (ASG-18: across processes too).
- Its records of hand-overs (the queue, assignments, the outbox, typings, stranded tasks) are changed only by their model, `sessions/assignments.py` and `sessions/actions.py` (ASG-16); the rest reads them or asks the model.

ARCH-9. **The page's shared state is in native ES modules,** one per subject, under `static/js/state/`, with no build step: its state private, its operations named and exported, its API the default export, frozen.

- A subject moved there is held nowhere else (ASG-21).

ARCH-10. **A state module depends only on other state modules:**

- it imports `./<name>.js` of `static/js/state/` statically, never at run time, and uses nothing of the page's scripts.

ARCH-11. **A page module holds data and decisions, not the page:**

- no DOM, no words (it returns a message's key and its arguments, and the view translates them), no network, no storage, no timers; the time is the caller's or the clock's.

ARCH-12. **One owner per subject on the page.**

- The server's field of a subject is handed to its module in one place (for assignments, `board.js`'s refresh), and the page's scripts use the module's operations, never its indexes, its caches or the raw field; the names the subject had in the scripts are not used again.
- Every module is listed in check_page with what it owns.

ARCH-13. **The page has no globals of its own** (G58, #746).

- Every page script is a native ES module: it imports exactly the names it uses from the script that declares them, with `import {a, b} from "./x.js";` (a state module: its default export, `import Radar from "./state/radar.js";`, never the other form, which does not link and stops the whole page, #754), each at a line's start (an indented one is refused too, #760), never at run time; it exports, in one `export {…};` at its end, only what another script imports; nothing of the page's goes on `window` or `globalThis`, and no event says that a module is there.
- A name of neither the page nor the browser is a slip (check_page, with the scopes `tests/jstok.js` reads: a computed key or a default in a pattern is a use, a destructuring assignment writes its targets, a loop's own target too, `for ({a} of rows)`, #760).
- The browser tests reach the page's names through a seam of their own (`tests/page_seam.mjs`).

ARCH-14. **The page starts in a known order.**

- `index.html` loads one script file, the entry module `main.js` (beside it only its inline scripts: the theme before the first paint, the token), none async, deferred or nomodule.
- Once every module has run, `main.js` calls the scripts' start functions in their order (`inbox`, `board`, `settings`, `dialogs`, `search`, `summary`); the page's first loads and its polling start in `startDialogs`.

ARCH-15. **The page's transport and texts have one owner each:**

- only `util.js` reaches the network (`api()`, and `boardVersion()` without the page's token): no other script reaches `fetch`: `fetch`, `window.fetch`, `globalThis["fetch"]` or through an alias of the window (#754, #760; writing a setting named `fetch` is data), and `api`, `I18N` and `t` are defined once.

ARCH-17. **A page script declares; `main.js` starts (#743).**

- A script's top level only declares its names and sets up its own data; what it does once at the start with page functions or another script's names (wiring the page, the first loads) is in its one `start<Name>()` (`board.js`: `startBoard`), which `main.js` calls, and only those, in the scripts' order: modules that import each other run in an order of their own.
- So a top level touches neither the page nor the browser's clock (#756): no element, listener, observer, timer, `location` or event, not even in a declaration's value, a function called at once or an array method's callback (`.forEach(…)`, #760); reading its own saved data (`localStorage`) is setting up its data.
- The wiring sits in named functions (`wireSplits`, `wireHeader`, ...) its start calls.
- No script assigns another's variable (an imported name cannot be): it calls the owner's setter (`setCfg`, `setLang`, `setOpen`, ...). check_page reads the scripts with a tokenizer (`tests/jstok.js`).

ARCH-18. **The board's files are UTF-8 on every system** (#770).

- No `open()` in text mode without an encoding (Windows would use its code page, and a mark like ✅ in state.json would stop the write): the board's own files are written by `config.private_open` (UTF-8 by itself) and read by `config.read_open`, which also reads an older board's file in the Windows code page so nothing is lost; files of others (Claude's settings, plugin.json) are opened as UTF-8.
- A test reads every module's `open()` calls.

ARCH-19. **The page stands in layers, with no import cycle** (#745).

- The base imports no view: `cfg.js` (the config as the page has it), `page.js` (the last state, the terminal in front, the view, the live sessions, the open build chains) and `commands.js` import nothing, `i18n.js` only `cfg.js`, `util.js` only those and the state modules, `query.js` (what the search box asks and what matches it) only `util.js`; so the base can be read and tested alone, and a change in a view never reaches it.
- The views stand in an order, lowest first: chips, sessions, inbox, board, dialogs, map, search, settings, summary.
- A view imports only from those below it; to draw, open or load what a view above it owns, it asks through `commands.js` (`UP.refresh()`, `UP.openCreate()`): verbs only, never data, one list of them, each wired once to its owner by `main.js` before any script starts (one not wired says so). check_page fails an import up, a cycle anywhere, and a script in no layer.

ARCH-16. **Each document has one job.**

- `docs/rules.md` says what the board does now, every rule tied to a test (`tests/test_spec.py`); `docs/architecture.md` describes how it is built and how data flows; Issues hold defects and work to do; `CLAUDE.md` says how to work on the code and points to these rules; `docs/ROADMAP.md` says what comes next and in which order, and names the issues that track it instead of holding work items (#739).
- A rule reads as a list (#783): its ID line holds the ID, the bold title and its first sentence; under it, one sentence per bullet, a list inside it nested under the sentence that opens it, a table as its own lines; a blank line between rules, and no line of a rule wrapped onto the next.
- `docs/ROADMAP.md` says where each part stands, in one of four words (Stable, Beta, Preview, Partial), and what is left of a Partial or Preview one names its gap or issue (#799).

ARCH-20. **A session and an object are decided once, in page state modules** (G61, #745).

- `state/session.js` (`Session`) says who a session is (its name, headline and task), since when it is in its state, whether its recap is current, what its card says now, why it waits for me and its state (the word's key, what it offers or waits for, its sign); `state/objects.js` (`Objects`) says what an object is (its type, the key of its open word, the tasks it names) and what can be done with it (an issue session, Fix it, Reply).
- They answer in message keys with their arguments, or in the session's own words, never in the page's words (ARCH-11); the views only word them (`stateOf`, `meWhy`, the related links) and none keeps a model of its own (ASG-21).

ARCH-21. **A test passes in any order** (#801).

- A test that changes the board's shared state (the model's gates, caches) puts it back, and a test that reads it starts from a fresh board's state, whatever ran before.
- A check runs the test that once leaked (a timed-out call closing the gate) before the tests it broke.
- A test passes on any machine: no timing a busy runner can miss (a lease of 1.2 s, not 0.3); none reaches my own Codex (the tests' home sets `CODEX_HOME` and no binary); a browser step that hangs names where the page's script runs (#838).

ARCH-22. **No confirmation is not a confirmation of absence** (#803).

- An action with consequences (writing over a file, removing a folder, closing a session, marking a task done) goes only on a positive fact; a failure to read, to ask or to list is never read as nothing there.
- A JSON file of the board's is read and written by one pair, `config.load_json` and `config.save_json` (#804): missing, it starts empty; broken (not JSON, or not an object), it is kept aside as `<file>.broken` for the user and starts empty; unreadable for a moment, it gives `Unread`, empty to look at, which no save writes.
- The Recaps history is read again after a failed read, and a save before it is read writes nothing; what came meanwhile joins what was on disk.
- `config.json` whose root is not an object is unreadable, never an empty config.
- Every other file the board replaces is a cache it rebuilds, or not JSON, each named with why in a check (`test_keep`).
- Housekeeping of places (S-13, #806): a `git status` or `git log` that fails counts as something to lose, so the place stays, with why; a folder's last activity is its latest session's, whatever order the index holds them in; a place is reported removed only when it is gone, and stays the board's to try again when it is not.

## Gaps

Where sources differ today; each is a candidate for the next piece of work.

G1–G40, G42 (the security rules, epic #207), G44 (the agent layer: the page by the server's answers, #329; every agent's closed sessions, #333), G45 (a source's text in the new-session dialog, SRC-12), G47 (the plugin in a real Codex, checked by hand on Codex 0.178–0.179 with the plugin updated from 0.6.12 to 0.6.24: its hooks fire from Codex's copy and stay trusted after the update, its MCP tools are offered and answer, a closed thread resumes from the board, #379), G49 (Your turn as one decision: the mark decides, #453, #455; a recap decides nothing, #457; the permission's tool, a recap's cutoff, a turn with no answer, a question's age, #459), G56, G57 (the notifications' and the Radar's state as page modules, #736, #737), G58 (the page as native ES modules, one entry, no globals, #735), G59 (one module per service kind behind the registry, #738), G60 (`docs/ROADMAP.md` instead of the plan, #739) and G52–G55 (Codex's Advanced while Codex is off, #491; another agent's threads on closed cards, #492; a removed place on its sessions' card, #493; a quiet first session and its object's turn, #494) are closed: the code does what the rules say. A new gap gets a row here, with the open issue that tracks it; a row whose issue is closed fails the check (`bin/check_gaps.py`, run in CI, #614):

| # | Rule | Gap | Issue |
|---|------|-----|-------|
| G41 | CI-14 | TeamCity builds, GitHub Actions runs, GitLab CI pipelines, Jenkins builds and pull requests' checks (GitLab merge requests' too) are objects (CI-1..CI-13: `sources/ci`, `rules/builds.py`, the feed `builds`, approving from the row, playing a GitLab manual job, Fix it); GitHub reads only the default branch as shared (no `shared_branches` yet); Bitbucket's requests are recorded on the 8.19 LTS (#188; Bitbucket 10+ refuses Basic authentication: #226); still to do: the cards' chains as builds (CI-14) | #620 |
| G43 | TEAMS-6, TEAMS-7 | Teams: the sign-in, its tokens and Check are done (TEAMS-1..5, #253); the chats and the channels are on the Radar (TEAMS-8..11), with replies confirmed in the system's dialog (TEAMS-6), the send permissions asked at sign-in with Replies on (#503), new chats with New chats on (TEAMS-13, #509), neither yet tried on a real tenant; the Claude account check (TEAMS-7) is SRC-12's rule for Teams, and with an organization set it keeps the whole source off under another account (#409) | #253 |
| G46 | CX-2, CX-22 | Codex's live statuses (its daemon's `active` with waiting for an approval or an answer) are tested only against a stand-in: the contract test runs without a daemon (it never starts one), and nothing records the daemon's answers | #621 |
| G48 | AG-6, CX-9 | Codex sessions in Terminal and tmux are tested up to the driver's call (the command line it gets), not in a real terminal; iTerm2 was checked by hand (#379) | #622 |
| G50 | SRC-13 | Gitea and Teams are not list sources yet: Gitea's issues and pull requests, Teams' message search (#468) | #468 |
| G51 | SRC-13 | A list judges what waits for me only in Jira's and GitHub's items and in the pull requests the board reads (SRC-14): Slack's and Linear's items, GitLab's issues and the pull requests the board does not read have no judgment yet; only Jira, GitHub, Slack, Linear and GitLab offer ready-made choices (Bitbucket's projects and repositories not yet) | #623 |
