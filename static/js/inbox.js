// ---- pull requests ----
let PRS = null;
const PR_BY_URL = new Map();
function whoList(w) { return (w || []).join(", "); }
function prReason(r) {
  const k = "r_" + r.code;
  if (r.code === "threads") return t(k, r.n, whoList(r.who));
  if (r.code === "replied_ok") return t(k, whoList(r.who));  // PR-11
  if (r.code === "tasks") return t(k, r.n);
  if (r.code === "summary") return t(k, whoList(r.who), r.verdict);
  if (r.code === "merge_check") return r.text;  // the platform's own words
  if (r.code === "others_review") return (r.states || []).map(x => t("r_other_" + x.state, x.who)).join(", ");  // RAD-2: who else is on it
  if ((r.code === "ci_failed" || r.code === "ci_running") && r.who) return t(k + "_req", whoList(r.who));
  return t(k, whoList(r.who));
}
function prEvent(e, role) {  // role: a PR I review names its column as reviews do ("✔ I approved")
  if (e.code === "ev_category") return t("ev_category", t((role === "reviewer" ? "rcat_" : "cat_") + e.to));
  if (e.code === "ev_comments") return t("ev_comments", e.n);
  if (e.mine && (e.code === "ev_approved" || e.code === "ev_changes")) return t(e.code + "_me");  // my own review: "you approved", not my login
  return t(e.code, e.who || "");
}
function prCatLabel(pr) { return pr.role === "reviewer" ? t("rcat_" + pr.category) : t("cat_" + pr.category); }
// a PR's state as a colored dot (my PRs): waits for me, not ready, checks, in review, ready to merge
const CAT_COLOR = {me: "var(--me)", incomplete: "var(--muted)", checks: "var(--busy)", review: "#d4a514", ready: "var(--done)"};
const catDot = pr => pr.role !== "reviewer" && CAT_COLOR[pr.category] ? el("span", {class: "cdot", style: "background:" + CAT_COLOR[pr.category]}) : null;
function prSessionBtn(pr, primary) {
  if (pr.sessions.length) return sessionMenuBtn(pr.sessions, {seen: () => prSeen(pr), ask: sid => prAsk(pr, undefined, sid), fresh: () => prNewSession(pr),
    handover: sid => splitPr(sid, pr)}, primary);
  return el("button", {class: primary ? "primary" : "", text: pr.role === "reviewer" ? t("prReviewSession") : t("prSession"),
    onclick: ev => { ev.stopPropagation(); prNewSession(pr); }});
}
async function prNewSession(pr, cloneTo, extra, again) {  // extra: more for the first message (a handoff from another session); again: RAD-2 review_again (W-3)
  const body = {key: pr.key, url: pr.url, reasons: (pr.reasons || []).map(prReason).join("; "), clone_to: cloneTo, extra, again: !!again};
  // SPD-5 (#243): a clone runs on the coming session's card; Retry opens the clone dialog again with the folder given
  const r = await (cloneTo ? opApi("/api/prs/session", body, {kind: "new", title: prRef(pr), retry: () => askClone({repo: pr.project + "/" + pr.repo, dest: cloneTo}, d => prNewSession(pr, d, extra, again))})
    : api("/api/prs/session", body)).catch(x => { if (!cloneTo || inApp()) toast(x.message); return null; });
  if (!r) return false;
  if (r.no_clone) return askClone(r, d => prNewSession(pr, d, extra, again));
  toast(openingMsg()); setTimeout(loadPrs, 1500); return true;
}
// the repository is not on this computer: the dialog proposes where to clone it; the same field takes an existing clone
let CLONING = null;
function askClone(r, retry) {
  CLONING = retry; $("clState").hidden = true; $("clHint").textContent = t("cloneHint", r.repo); $("clDir").value = r.dest;
  $("dClone").showModal(); $("clDir").focus();
  return false;
}
async function cloneGo() {
  const d = $("clDir").value.trim(), go = $("clGo");
  if (!d || !CLONING || go.disabled) return;
  // SPD-5 (#243): the dialog goes at once; the clone runs on the coming session's card (its steps; Retry brings this
  // dialog back with the folder given)
  const run = CLONING; CLONING = null; $("dClone").close();
  run(d);
}
function prSeen(pr) { if (pr.events && pr.events.length) api("/api/prs/seen", {key: pr.key}).then(() => { pr.events = []; renderPrs(); }).catch(() => {}); }
function prAskBtn(pr, primary) {
  return el("button", {class: primary ? "primary mini-btn" : "mini-btn", text: t("prAsk"), title: t("prAskTip"), onclick: ev => {
    ev.stopPropagation();
    prAsk(pr);
  }});
}
// the answer of an "Ask Claude" (a PR, a mail, a list's item): where the text went. sessions, sid: the object's
// sessions and the one picked (none: the best), to say when a busy session gets it later
function askDone(r, sessions, sid) {
  const s = sid ? (sessions || []).find(x => x.sid === sid) : (sessions || [])[0];
  const name = sesName(s) || t("session");
  assignMine(r, name);
  if (r.result === "in_app") return askInApp(r);
  toast(r.result === "queued_app" ? t("askQueuedApp") : r.result === "queued" ? t(s && s.lane === "busy" ? "askBusyFor" : "askQueuedFor", name)
    : r.result === "resumed" ? t("askResumed") : openingMsg());
}
// ASG-6 (#693): a hand-over is an assignment of the board (state.assignments): a row's is the newest that names it, and
// the row shows its state; the page keeps none of its own. This tab tells what becomes of the ones it made (typed in,
// cleared, not delivered), never of another tab's, and never of one made before it loaded.
let ASSIGNED = new Map();       // the row -> its assignment
const ASSIGN_MINE = new Map();  // an assignment this tab made -> {name, state}
const ASSIGN_SAY = {delivered: "askTyped", cancelled: "askCleared", failed: "askStranded"};
const ASSIGN_ON = ["queued", "delivered", "sent", "copied", "working", "done"];  // handed over; cancelled and failed are not
// a row's assignment is the one it was handed to last (ASG-12: an older one the task joined, in a queue, counts from then)
// ASG-14: each row by its own last hand-over (an older state.json has one time for all)
const handedAt = (a, r) => (a.handed && typeof a.handed === "object" ? a.handed[r] : a.handed) || a.at;
function assignPut(a) { for (const r of a.rows || []) { const o = ASSIGNED.get(r); if (!o || handedAt(o, r) <= handedAt(a, r)) ASSIGNED.set(r, a); } }
const ASSIGN_FRESH = new Map();  // ASG-6: one this tab made a moment ago, until a state has it (apart from its toasts)
function assignMine(r, name) {
  if (!r || !r.assignment) return;
  assignPut(r.assignment);
  ASSIGN_MINE.set(r.assignment.id, {name, state: r.assignment.state, t: Date.now()});
  ASSIGN_FRESH.set(r.assignment.id, {a: r.assignment, t: Date.now()});
}
function assignmentsFrom(list, now = Date.now()) {
  const was = JSON.stringify([...ASSIGNED].map(([k, a]) => [k, a.sid, a.state]));
  ASSIGNED = new Map();
  for (const a of list || []) assignPut(a);
  // one this tab made a moment ago that a state asked for before it does not have yet stays as its answer said
  const ids = new Set((list || []).map(a => a.id));
  for (const [id, f] of ASSIGN_FRESH) if (ids.has(id) || now - f.t >= 60000) ASSIGN_FRESH.delete(id); else assignPut(f.a);
  // #703: by its history, so a step taken between two polls (queued, typed in, working) is still told; told once; a
  // watch ends once there is nothing more to tell (not queued any more), or after a day
  for (const a of list || []) {
    const m = ASSIGN_MINE.get(a.id);
    if (!m) continue;
    const say = (a.history || []).map(h => h[0]).find(s => ASSIGN_SAY[s]) || (ASSIGN_SAY[a.state] && a.state);
    if (say && !m.said) { toast(t(ASSIGN_SAY[say], m.name)); m.said = true; }
    m.state = a.state;
    if (a.state !== "queued") ASSIGN_MINE.delete(a.id);
  }
  // one still queued is watched until its outcome is known (ASG-12), however long; another one gone from the states
  for (const [id, m] of ASSIGN_MINE) if (m.state !== "queued" && !ids.has(id) && now - m.t > 86400e3) ASSIGN_MINE.delete(id);
  return was !== JSON.stringify([...ASSIGNED].map(([k, a]) => [k, a.sid, a.state]));
}
const rowHanded = k => { const a = ASSIGNED.get(k); return a && ASSIGN_ON.includes(a.state) ? a : null; };
const ASSIGN_WORD = {queued: "asgQueued", delivered: "rsHanded", sent: "asgSent", copied: "asgCopied", working: "asgWorking", cancelled: "asgCancelled", failed: "asgFailed"};
// ASG-8: done says how its turn ended: the session's mark of it, worded as the Board words a state
const ASSIGN_DONE = {"👉": "asgDoneMe", "⏳": "asgDoneProc", "👥": "asgDoneOthers"};
const assignWord = a => a.state === "done" ? (a.mark ? a.mark + " " : "") + t(ASSIGN_DONE[a.mark] || "asgDone") : t(ASSIGN_WORD[a.state]);
const handedMark = (a, name) => el("span", {class: "rs-handed", text: assignWord(a), title: t("rsHandedTip", name)});
try { localStorage.removeItem("mc.rsSent"); } catch (_) {}  // #693: the page's own marks of old
async function prAsk(pr, cloneTo, sid, again, row) {  // sid: the session picked (W-1), "new", or none for the best one; again: RAD-2 review_again (W-3); row: ASG-1
  const body = {key: pr.key, reasons: pr.reasons.map(prReason).join("; "), clone_to: cloneTo, sid, again: !!again, row};
  const r = await (cloneTo ? opApi("/api/prs/ask", body, {kind: "new", title: prRef(pr), retry: () => askClone({repo: pr.project + "/" + pr.repo, dest: cloneTo}, d => prAsk(pr, d, sid, again))})
    : api("/api/prs/ask", body)).catch(x => { if (!cloneTo || inApp()) toast(x.message); return null; });  // SPD-5
  if (!r) return false;
  if (r.no_clone) return askClone(r, d => prAsk(pr, d, sid, again));
  askDone(r, pr.sessions, sid);
  setTimeout(() => { refresh(); loadPrs(); }, 1500);
  return true;
}
function prShort(pr) {  // "#298: Needs Work, 1 thread"
  const bits = pr.reasons.filter(r => ["ci_failed", "conflict", "changes", "summary", "threads", "tasks", "replied_ok"].includes(r.code))
    .map(r => r.code === "replied_ok" ? t("s_replied_ok", whoList(r.who)) : t("s_" + r.code, r.n || ""));
  // PR-11: they answered and approved, and nothing else stands in the way: it can be merged once the answer is read
  if (bits.length === 1 && pr.reasons.some(r => r.code === "replied_ok") && pr.reasons.some(r => (r.code === "approved" && r.then) || r.code === "can_merge")) bits.push(t("s_then_merge"));
  // #366: Bitbucket's merge check on failed builds is a failed build
  if (pr.reasons.some(r => r.code === "merge_check" && /failed build/i.test(r.text || ""))) bits.push(t("s_ci_failed"));
  // #363: a PR that waits only to be merged says so; a reason is never empty ("#304:")
  const ok = pr.reasons.find(r => r.code === "approved" && (r.who || []).length), can = pr.reasons.some(r => r.code === "can_merge");
  const say = bits.length ? [...new Set(bits)].join(", ") : ok ? t("rsWhy_ready") + " (" + t("r_approved", ok.who.join(", ")) + ")" : can ? t("r_can_merge") : "";
  return prName(pr, true) + (say ? ": " + say : "");  // M-0i
}
const liveOwner = pr => pr.card_of || null;  // the live session whose card shows it: the server decides (turn.card_of)
// RAD-14: what is seen is the server's word (seen); a mark just made shows at once (PENDING)
const seenNow = (o, did) => PENDING.has(did) ? PENDING.get(did) : !!o.seen;
function sessionPrs(sid) { return [...PRS.mine, ...PRS.reviews].filter(p => liveOwner(p) === sid && !seenNow(p, prD(p).did)); }
function renderPrs() {
  if (!PRS) return;
  PR_BY_URL.clear();
  for (const p of [...PRS.mine, ...PRS.reviews]) PR_BY_URL.set(p.url, p);
  renderInbox();
}
async function loadPrs() {
  try { PRS = await api("/api/prs"); renderPrs(); refresh.local = true; await refresh(); refresh.local = false; } catch (_) {}
}

// ---- questions in Jira (like PRs) ----
// M-1: the live session whose card shows an object is the server's decision (turn.card_of)
const feedOwner = it => it.card_of || null;
function sessionWaits(sid) {
  const out = [];
  for (const [name, f] of feedsOn()) for (const it of f.items)
    if (feedOwner(it) === sid && !seenNow(it, "f:" + name + ":" + it.id)) out.push([name, it]);
  return out;
}

// ---- calendar: a strip of the day under the header, the next meeting, meeting cards in "Radar" ----
let CAL = null;
function hhmm(d) { return d.toLocaleTimeString(LANG, {hour: "2-digit", minute: "2-digit"}); }
function dur(min) { min = Math.max(0, Math.round(min)); return min < 60 ? min + " " + t("min") : Math.floor(min / 60) + " " + t("h") + (min % 60 ? " " + (min % 60) + " " + t("min") : ""); }
function calEvents() {
  if (!CAL) return [];
  return CAL.events.filter(e => !e.all_day && e.busy !== "Free").map(e => ({...e, s: new Date(e.start), e: new Date(e.end)}));
}
function sameDay(a, b) { return a.toDateString() === b.toDateString(); }
// #96: a meeting's details: when, who, my answer; Join and its calendar as their own items
function calDetails(e, anchor) {
  chipMenu(anchor, [{head: e.subject}, `${hhmm(e.s)}–${hhmm(e.e)}` + (e.organizer ? " · " + t("calOrg", e.organizer) : ""),
    e.location ? e.location : null, e.unanswered ? t("calAnswer") : null, "-",
    e.join ? [t("calJoin"), () => window.open(e.join, "_blank")] : null, e.web ? [t("calOutlook"), () => window.open(e.web, "_blank")] : null]);
}
function calJoinBtn(ev, primary) {
  return ev.join ? el("a", {class: "btnlink" + (primary ? " join" : ""), href: ev.join, target: "_blank"}, icon("phone"), " " + t("calJoin")) : null;
}
function calWebBtn(ev) { return ev.web ? el("a", {class: "btnlink", href: ev.web, target: "_blank", text: t("calOutlook")}) : null; }
// PANE-20 (#663): the strip's span: the workday, stretched only by today's meetings (under 12 h, clipped at midnight);
// a longer event (an absence, days off sent as a timed event) never stretches it, and is drawn only where it overlaps
const STRIP_MEETING_MAX = 12 * 3600e3;
function stripSpan(now, workday, events) {
  const [ws, we] = workday.map(x => { const d = new Date(now); const [h, m] = x.split(":"); d.setHours(+h, +m, 0, 0); return d; });
  const day0 = new Date(now); day0.setHours(0, 0, 0, 0);
  const day1 = new Date(day0); day1.setDate(day1.getDate() + 1);
  const meetings = events.filter(e => sameDay(e.s, now) && e.e - e.s < STRIP_MEETING_MAX);
  const from = new Date(Math.min(ws, ...meetings.map(e => e.s))), to = new Date(Math.min(day1, Math.max(we, ...meetings.map(e => e.e))));
  return {ws, we, from, to, meetings, today: events.filter(e => e.s < to && e.e > from)};
}
function renderStrip() {
  const box = $("dayStrip");
  if (!CAL || !CAL.enabled) { box.style.display = "none"; return; }
  const now = new Date(), evs = calEvents(), {ws, we, from, to, meetings, today} = stripSpan(now, CAL.workday, evs);
  const span = to - from, pos = d => Math.max(0, Math.min(100, (d - from) / span * 100));
  const bar = el("div", {class: "dbar"});
  for (let h = new Date(from); h <= to; h = new Date(h.getTime() + 3600e3)) {
    if (h.getMinutes() === 0) bar.append(el("span", {class: "dhour" + (pos(h) > 97 ? " end" : ""), style: `left:${pos(h)}%`}, el("span", {text: h.getHours()})));
  }
  // free windows of 30 min or more inside the workday
  let cur = new Date(Math.max(ws, now));
  for (const e of [...today].sort((a, b) => a.s - b.s).concat([{s: we, e: we}])) {
    const gapEnd = new Date(Math.min(e.s, we));
    if (gapEnd - cur >= 30 * 60e3) bar.append(el("span", {class: "dfree", style: `left:${pos(cur)}%;width:${pos(gapEnd) - pos(cur)}%`, title: t("calFree", dur((gapEnd - cur) / 60e3))}, t("calFree", dur((gapEnd - cur) / 60e3))));
    if (e.e > cur) cur = new Date(e.e);
  }
  // the next meeting is outlined only while none runs: during one, that one is what matters
  const upcoming = meetings.some(e => e.s <= now && now < e.e) ? null : meetings.find(e => e.s > now), nearNext = upcoming && (upcoming.s - now) / 60e3 <= CAL.remind;
  for (const e of today) {
    const past = e.e < now, live = e.s <= now && now < e.e;
    // #96: the title opens the meeting's details (Join is one of them, and the phone button by it); it never joins
    bar.append(el("button", {class: "dev" + (past ? " past" : "") + (live ? " live" : "") + (e === upcoming ? " next" + (nearNext ? " soon" : "") : "") + (e.unanswered ? " unanswered" : "") + (e.response === "Tentative" ? " tentative" : ""),
      style: `left:${pos(e.s)}%;width:${Math.max(0.8, pos(e.e) - pos(e.s))}%`, onclick: ev => { ev.stopPropagation(); calDetails(e, ev.currentTarget); },
      title: `${hhmm(e.s)}–${hhmm(e.e)} ${e.subject}`}, e.subject));
  }
  for (const e of today) {
    if (!e.join || now >= e.e || e.s - now > CAL.remind * 60e3) continue;
    const right = pos(e.e) < 93;  // after the meeting, or before it near the right edge
    bar.append(el("a", {class: "djoin" + (right ? "" : " before"), href: e.join, target: "_blank", title: t("calJoin") + ": " + e.subject,
      style: right ? `left:${pos(e.e)}%` : `left:${pos(e.s)}%`}, icon("phone")));
  }
  if (now > from) bar.prepend(el("span", {class: "dpast", style: `width:${pos(now)}%`}));
  if (now >= from && now <= to) bar.append(el("span", {class: "dnow", style: `left:${pos(now)}%`}, el("span", {class: "dnow-t", text: now.getHours() + ":" + String(now.getMinutes()).padStart(2, "0")})));
  // the next or current meeting, beside the strip only when it says more than the strip: one running now (when it
  // ends, Join), one about to start (Join), or tomorrow's first; a later one today is the outlined block, and the free
  // window before it is the time left
  const live = evs.find(e => e.s <= now && now < e.e), next = evs.find(e => e.s > now);
  let info = null;
  if (live) info = el("span", {class: "dnext live"}, el("b", {text: live.subject}), " · " + t("calNow", dur((live.e - now) / 60e3)) + " ", calJoinBtn(live, true));
  else if (next) { const near = (next.s - now) / 60e3 <= CAL.remind;  // joining makes sense only shortly before the start
    if (near || !sameDay(next.s, now))
      info = el("span", {class: "dnext" + (near ? " soon" : "")}, (sameDay(next.s, now) ? t("calIn", dur((next.s - now) / 60e3)) : t("calTomorrow") + " " + hhmm(next.s)) + " · ", el("b", {text: next.subject}), near ? " " : null, near ? calJoinBtn(next, true) : null); }
  box.replaceChildren(el("div", {class: "dwrap"}, bar), ...(info ? [info] : []));
  box.style.display = "";
  // a free window shows its label only where it fits; the tooltip keeps it
  requestAnimationFrame(() => bar.querySelectorAll(".dfree").forEach(f => { if (f.scrollWidth > f.clientWidth + 1) f.textContent = ""; }));
}
async function loadCal() { try { CAL = await api("/api/calendar"); renderStrip(); renderInbox(); refresh.local = true; await refresh(); refresh.local = false; } catch (_) {} }
every(() => { renderStrip(); renderInbox(); }, 30000);

// ---- mail: never marked read; delete (to Deleted Items) and flag only on request ----
let MAIL = null;
function mailWhen(m) { return ago(Date.now() / 1000 - tsSec(m.received)); }
const mailOwner = m => m.card_of || null;
// SPD-6 (#244): each session's PRs, mails and list items, found in one pass over the sources (the same choice as
// sessionPrs, sessionMails, sessionWaits make for one session)
function ownersIndex() {
  const add = (m, k, v) => { if (k) (m.get(k) || m.set(k, []).get(k)).push(v); }, prs = new Map(), mails = new Map(), waits = new Map();
  // TURN-5, TURN-9 (#457): an object put off with its own Later (the Radar's list: until its time or a new revision)
  // does not make its session wait, as one Seen does not
  const later = new Set(((LAST && LAST.radar && LAST.radar.later) || []).map(e => e.ref)), off = (o, did) => seenNow(o, did) || later.has(did);
  if (PRS) for (const p of [...PRS.mine, ...PRS.reviews]) if (!off(p, prD(p).did)) add(prs, liveOwner(p), p);
  if (MAIL) for (const m of MAIL.items) if (!off(m, mD(m).did)) add(mails, mailOwner(m), m);
  for (const [name, f] of feedsOn()) for (const it of f.items) if (!off(it, "f:" + name + ":" + it.id)) add(waits, feedOwner(it), [name, it]);
  return {prs, mails, waits};
}
function sessionMails(sid) { return MAIL ? MAIL.items.filter(m => mailOwner(m) === sid && !seenNow(m, mD(m).did)) : []; }
function whyBtn(kind, query, label) {  // "?": why is this here, or "this is not right": Claude makes a rule for items like it
  return el("button", {class: "mini-btn why-btn", text: "?", title: t("whyTip"), onclick: ev => { ev.stopPropagation(); attnMenu(ev.currentTarget, kind, query, label); }});
}
// "why is this here", or "this is not right": a Claude session explains it, or makes a rule for items like it
function attnActs(kind, query, label) {
  const l = (label || "").length > 70 ? label.slice(0, 69) + "…" : label;
  const go = (ask, ctx) => () => { $("attnMenu") && $("attnMenu").remove(); ccLaunch(ask, ctx); };
  return {why: go(t("whyAsk", l), t("whyCtx", kind, query, label)),
    rule: a => go(t("ruleAsk_" + a, l), t("ruleCtx", kind, query, label, a) + (kind === "mail" ? " " + t("ruleCtxMail") : ""))};
}
function attnMenu(btn, kind, query, label) {
  const {why, rule} = attnActs(kind, query, label);
  popMenu(btn, "attnMenu", [
    el("button", {text: t("whyItem"), onclick: why}),
    el("div", {class: "meta attn-sep", text: t("ruleHead")}),
    el("button", {text: t("ruleMe"), onclick: rule("me")}), el("button", {text: t("ruleFyi"), onclick: rule("fyi")}),
    el("button", {text: t("ruleHide"), onclick: rule("hide")})]);
}
// W-1: the sessions that work on an object, best first; each one can be opened, or given the task; or a new session.
// o: {seen(), ask(sid), fresh()}; null when the object has no session
// M-11: a live session silent for days; W-10: a closed one better handed over than resumed
const quietMark = s => s.quiet ? " · " + t("smQuiet", s.quiet) : s.handover ? " · " + t("smHandover") : "";
function sessionMenuBtn(sessions, o, primary) {
  const best = (sessions || [])[0];
  if (!best) return null;
  return el("button", {class: primary ? "primary" : "", text: (best.live ? "→ " : "↻ ") + (sesName(best) || t("session")) + quietMark(best) + " ", title: t("smTip"),
    onclick: ev => { ev.stopPropagation(); o.seen && o.seen();
      popMenu(ev.currentTarget, "sessMenu", [
        ...sessions.map(s => el("div", {class: "sm-row"},
          el("button", {text: (s.live ? "→ " : "↻ ") + sesName(s) + quietMark(s), title: t(s.live ? "goLiveTip" : "smResumeSend"), onclick: () => s.live ? openSession(s) : o.ask(s.sid)}),
          s.live ? el("button", {class: "sm-send", title: t("smSend"), "aria-label": t("smSend"), onclick: () => o.ask(s.sid)}, gi("mail")) : null,  // W-1a: a closed one is resumed with the task
          o.handover && !s.live ? el("button", {class: "sm-send" + (s.handover ? " primary" : ""), title: t("smHandoverTip"), "aria-label": t("smHandoverTip"), onclick: () => o.handover(s.sid)}, gi("handover")) : null)),
        el("button", {class: "sm-new", text: t("newSessionItem"), onclick: () => o.fresh()})]); }}, gi("chevD"));
}
function mailAskBtn(m, primary) {
  return el("button", {class: (primary ? "primary " : "") + "mini-btn", text: t("prAsk"), onclick: ev => { ev.stopPropagation(); mailAsk(m); }});
}
function mailAsk(m, sid, row) {  // sid: the session picked (W-1), "new", or none for the best one; true when the task went
    return api("/api/mail/ask", {id: m.id, sid, row}).then(async r => {
      if (r.result === "choose_dir") {
        if (r.key) { openPicker(); await openCreate(r.key); $("jExtra").value = r.text; }
        else { $("nCwd").value = ""; $("nPlace").checked = true; $("nGo").dataset.key = ""; $("nName").value = (m.subject || "").slice(0, 80); $("nPrompt").value = r.text; $("dNew").showModal(); }
        toast(t("needDir")); return false;
      }
      askDone(r, m.sessions, sid);
      return true;
    }).catch(x => { toast(x.message); return false; });
}
function renderMail() { if (MAIL) renderInbox(); }
async function loadMail() { try { MAIL = await api("/api/mail"); renderMail(); refresh.local = true; await refresh(); refresh.local = false; } catch (_) {} }

// ---- inbox: everything that is not a session, as two-line rows, with tabs ----
// a row's reasons: the platform's merge check is left out when "Waiting for" names the same people already
const rowReasons = pr => pr.reasons.some(r => r.code === "waiting") ? pr.reasons.filter(r => r.code !== "merge_check") : pr.reasons;
// PR-10: my pull request that waits for me says my part apart from what comes after it ("Then: a review from …")
const prRowReason = (pr, r, split) => !split ? prReason(r)
  : r.then ? t("rsThen") + ": " + (r.code === "waiting" ? t("r_waiting_then", whoList(r.who)) : prReason(r)) : t("rsYourPart") + ": " + prReason(r);
const prRowReasons = pr => { const rs = rowReasons(pr), split = pr.role !== "reviewer" && pr.category === "me" && rs.some(r => r.then) && rs.some(r => !r.then);
  return rs.map(r => prRowReason(pr, r, split)); };
// CI-9: a PR's checks are builds: the row names those that failed (its menu links each)
const prRed = pr => { const said = new Set((pr.reasons || []).flatMap(r => r.who || []));  // a required one is named already
  return (pr.builds || []).filter(b => b.state === "failed" && !said.has(b.conf_name)); };
// CI-11: the PR's failed builds that the builds feed folded into its row (CI-9) offer Fix it from the row's menu
const prFixes = pr => ((FEEDS.builds && FEEDS.builds.items) || []).filter(it => it.in_pr === pr.key && it.state === "failed")
  .map(it => [t("fixItOf", it.conf || it.title), () => feedAsk("builds", it)]);
function ibPr(pr) {
  return {kind: pr.role === "reviewer" ? "review" : "pr", ...prD(pr), icon: pr.role === "reviewer" ? "search" : "pr",
    color: pr.role !== "reviewer" ? CAT_COLOR[pr.category] || null : null,  // my PR's state as the row's stripe, as its dot elsewhere: ready to merge is green
    key: prRef(pr), url: pr.url, title: pr.title, age: ago(Date.now() / 1000 - pr.updated),
    again: pr.role === "reviewer" && pr.reasons.some(r => r.code === "you_changes_pushed"),
    aside: pr.reasons.filter(r => r.code === "others_review" || r.code === "team_request").map(prReason).join(", ") || null,  // RAD-12 "Others review" ready: pr.role !== "reviewer" && pr.category === "ready", urgent: waitsForMe(pr), fresh: pr.events && pr.events.length, seen: () => prSeen(pr),
    sub: (pr.role === "reviewer" ? "@" + pr.author : prCatLabel(pr)) + " · " + prRowReasons(pr).join(" · ")
      + (prRed(pr).length ? " · " + t("prRedChecks", prRed(pr).map(b => b.conf_name).join(", ")) : "") + (pr.events && pr.events.length ? " · ● " + prEvent(pr.events[pr.events.length - 1], pr.role) : ""),
    actions: [prAskBtn(pr, waitsForMe(pr)), prSessionBtn(pr, false)],
    m: {open: objectOf({type: "pr"}).open, fixes: prFixes(pr), links: (pr.builds || []).filter(b => b.state === "failed" && b.url).slice(0, 5).map(b => [t("prOpenCheck", b.conf_name), b.url]), sessions: pr.sessions, ask: (sid, ctx) => prAsk(pr, undefined, sid, ctx && ctx.again, ctx && ctx.row), fresh: ctx => prNewSession(pr, undefined, undefined, ctx && ctx.again)}, why: () => whyBtn("pr", pr.key, `${prRef(pr)} ${pr.title}`), attn: ["pr", pr.key, `${prRef(pr)} ${pr.title}`, "prs"]};
}
// with mail from several boxes, a message names its box (Gmail: the address)
const mailBox = m => MAIL && new Set(MAIL.items.map(x => x.box || "exchange")).size > 1 ? ((m.box || "exchange").startsWith("gmail:") ? m.box.slice(6) : "Exchange") + " · " : "";
function ibMail(m) {
  return {kind: "mail", ...mD(m), rk: "mail:" + m.id, icon: "mail", key: null, url: m.web, title: m.subject || "—", age: mailWhen(m), urgent: waitsForMe(m), who: m.from || null,
    sub: mailBox(m) + m.from + (m.preview ? ": " + m.preview : ""),
    actions: [mailAskBtn(m, true),
      sessionMenuBtn(m.sessions, {ask: sid => mailAsk(m, sid), fresh: () => mailAsk(m, "new")})], checked: m.checked || null, why: () => whyBtn("mail", m.id, m.subject || m.from), attn: ["mail", m.id, m.subject || m.from, "mail"],
    m: {open: objectOf({type: "mail"}).open, sessions: m.sessions || [], ask: (sid, ctx) => mailAsk(m, sid, ctx && ctx.row), fresh: () => mailAsk(m, "new")}};
}
function ibCal(e) {
  const now = new Date();
  const when = e.s <= now ? t("calNow", dur((e.e - now) / 60e3)) : e.soon ? t("calIn", dur((e.s - now) / 60e3)) : hhmm(e.s);
  return {kind: "cal", did: "c:" + (e.id || e.subject) + "|" + e.start, dsig: "", icon: "cal", key: null, url: e.join || e.web, title: e.subject, age: when, urgent: e.soon,
    invite: !!e.unanswered && !e.soon,  // RAD-2 meeting_invite: the action is to answer it
    sub: [hhmm(e.s) + "–" + hhmm(e.e), e.organizer && t("calOrg", e.organizer), e.unanswered && t("calAnswer")].filter(Boolean).join(" · "),
    actions: [calJoinBtn(e, true), calWebBtn(e)], m: {join: e.join, web: e.web}};
}
let DISMISSED = {};  // id -> signature: hidden from "Radar" and session cards until the item changes
const prD = pr => ({did: "pr:" + pr.key, dsig: String(pr.updated)});
const mD = m => ({did: "m:" + m.id, dsig: ""});
function hideRef(sid, ref, off) {
  api("/api/hide_ref", off ? {sid, off: true} : {sid, ref}).then(() => refresh()).catch(x => toast(x.message));
}
function showRef(sid, ref) {  // CARD-12: one hidden object shown again
  api("/api/hide_ref", {sid, ref, show: true}).then(() => refresh()).catch(x => toast(x.message));
}
function allDismissed() {  // every item marked seen, wherever it was shown, for the "removed" pill: the server's list
  const top = radarTop(), out = radarSeen().filter(o => PENDING.get(o.did) !== false);
  return [...out, ...top.filter(o => PENDING.get(o.did) === true && !out.some(x => x.did === o.did))];
}
// alt: the same item as an older part of the board signed it (a Jira news question, "q:KEY"): a ✕ made there still holds
const isDismissed = o => (o.did in DISMISSED && DISMISSED[o.did] === o.dsig) || !!(o.alt && o.alt.did in DISMISSED && DISMISSED[o.alt.did] === o.alt.dsig);
// what the user just marked (true) or unmarked (false), shown so at once until the next state has it from the server
const PENDING = new Map();
function dismiss(o, off) {
  if (off) delete DISMISSED[o.did]; else DISMISSED[o.did] = o.dsig;
  PENDING.set(o.did, !off);
  renderInbox(); refresh.local = true; refresh().finally(() => refresh.local = false);
  api("/api/dismiss", {id: o.did, sig: o.dsig, off: !!off, ...(o.attn ? {source: o.attn[3], attn_id: o.attn[1]} : {})}).then(() => refresh()).catch(x => toast(x.message)).finally(() => { PENDING.delete(o.did); renderInbox(); });
}
// ---- feeds in the common item format (GET /api/feed/<name>), drawn from their items alone ----
const FEEDS = {};
async function loadFeeds() {
  for (const n of (CFG && CFG.feeds) || []) { try { FEEDS[n] = await api("/api/feed/" + n); } catch (_) {} }
  if (PREVIEW && FEEDS.lists && FEEDS.lists.ts !== PREVIEW.ts) {  // the lists were read again
    if (PREVIEW.until) { if (FEEDS.lists.ts > PREVIEW.until) return boardPreview(null); }  // saved: the board places it now
    else if (PREVIEW.again) { PREVIEW.ts = FEEDS.lists.ts; PREVIEW.again(); }  // the draft of the new read
  }
  renderInbox();
}
const feedsOn = () => Object.entries(PREVIEW && FEEDS.lists ? {...FEEDS, lists: pvLists()} : FEEDS).filter(([, f]) => f && f.enabled);
// ---- the rules editor's preview on the board: the lists as the edited rules would place them, and what it points at ----
let PREVIEW = null;  // {feed, gid, title, moved: Set of item keys (rid, or mail:<id>), again, until} while Settings shows a list's draft here
const pvMine = g => !!(PREVIEW && g && (g === PREVIEW.gid || g.startsWith(PREVIEW.gid + ":")));  // a pill of the list being edited
function pvLists() {  // the lists as they are, but the edited one as its draft places it (the other lists stay live)
  const real = FEEDS.lists, d = PREVIEW.feed, mine = pvMine;
  const at = real.groups.indexOf(PREVIEW.gid), groups = real.groups.filter(g => !mine(g));
  groups.splice(at < 0 ? groups.length : at, 0, ...d.groups.filter(mine));
  return {...real, groups, items: [...real.items.filter(x => !mine(x.group)), ...d.items.filter(x => mine(x.group))],
    labels: {...real.labels, ...d.labels}, named: {...(real.named || {}), ...(d.named || {})}};
}
let PV_HL = null;    // {rks: Set, gs: Set} the items and pills to point at; everything else in the column dims
const pvMoved = o => !!(PREVIEW && o.rk && PREVIEW.moved.has(o.rk));
function boardPreview(p) {  // the column and the session cards (they hold the items of their keys) both follow it
  PREVIEW = p; if (!p) PV_HL = null; renderInbox();
  refresh.local = true; refresh().finally(() => refresh.local = false);
}
function pvHighlight(h, scroll) {
  PV_HL = h && (h.rks.size || h.gs.size) ? h : null;
  const col = $("lNeeds").closest(".colinbox");
  col.classList.toggle("pv-dim", !!PV_HL);
  col.querySelectorAll(".pv-hl").forEach(e => e.classList.remove("pv-hl"));
  if (!PV_HL) return;
  const hits = [...col.querySelectorAll("[data-rk]")].filter(e => PV_HL.rks.has(e.dataset.rk))
    .concat([...col.querySelectorAll("[data-g]")].filter(e => PV_HL.gs.has(e.dataset.g)));
  hits.forEach(e => e.classList.add("pv-hl"));
  const sc = col.querySelector(".p-radar .ibscroll");  // on hover, the first hit comes into view: the column scrolls, never the page
  if (scroll && hits[0] && sc) { const r = hits[0].getBoundingClientRect(), b = sc.getBoundingClientRect();
    if (r.top < b.top) sc.scrollTop -= b.top - r.top + 8; else if (r.bottom > b.bottom) sc.scrollTop += r.bottom - b.bottom + 8; }
}
// #626 (epic #627): what an object is comes from the model (its type); a row's open word and its related links (the
// tasks a pull request names) come from here, never from the row's own fields (a key is not a task)
const OBJ_OPEN = {pr: "rsOpenPr", issue: "rsOpenIssue", mail: "rsOpenMail", chat: "rsOpenItem", build: "rsOpenItem", meeting: "rsOpenItem", item: "rsOpenItem"};
function objectOf(o) {
  const type = OBJ_OPEN[o.type] ? o.type : "item";
  const open = type === "chat" && (o.src === "teams" || o.kind === "teams") ? "rsOpenTeams" : OBJ_OPEN[type];
  const related = (o.refs || []).filter(r => r.type === "issue" && r.key).map(r => [t("rsOpenTask", r.key), typeof keyUrl === "function" ? keyUrl(r.key) : ""])
    .filter(([, url]) => url);
  // M-0o (#627 M): what can be done with it, decided here once: an issue of the tracker the issue dialog sets up (Jira)
  // gets a session set up there; a failed build, Fix it; a Teams chat the board can write to, Reply
  const issue = type === "issue" && (o.src || "jira") === "jira" && !!o.key;
  const fix = type === "build" && o.state === "failed", reply = open === "rsOpenTeams" && !!o.to;
  return {type, open, related, issue, fix, reply};
}
const FEED_ICONS = {issue: "msg", slack: "msg", teams: "msg", linear: "msg", list: "msg", jira: "msg"};
function feedAskBtn(name, it, primary) {  // Claude about the item: in its repository when the board finds one, else pick a folder
  const fix = objectOf(it).fix;  // CI-11: Fix it: the session gets what failed and the end of the log (M-0o)
  return el("button", {class: (primary ? "primary " : "") + "mini-btn", text: t(fix ? "fixIt" : "prAsk"), title: fix ? t("fixItTip") : null,
    onclick: ev => { ev.stopPropagation(); feedAsk(name, it); }});
}
// TEAMS-6: a reply is written here; it is sent only when the user clicks Send in the system's own dialog (the server
// shows it), never by this page alone
function teamsReplyBtn(name, it) {
  if (!objectOf(it).reply) return null;  // M-0o
  return el("button", {class: "mini-btn", text: t("teamsReply"), onclick: ev => { ev.stopPropagation(); teamsReply(it); }});
}
function teamsReply(it) {
  const d = $("dTeamsReply");
  $("trTo").textContent = t("teamsReplyTo", it.where || it.key || "");
  $("trText").value = "";
  $("trSend").disabled = false;
  $("trSend").onclick = async () => {
    const text = $("trText").value.trim();
    if (!text) return;
    $("trSend").disabled = true;
    toast(t("teamsConfirmHint"));
    try {
      const r = await api("/api/teams/send", {id: it.id, text});
      if (r.sent) { d.close(); toast(t("teamsSent")); refresh(); } else toast(t("teamsNotSent"));
    } catch (x) { toast(x.message); }
    $("trSend").disabled = false;
  };
  d.showModal(); $("trText").focus();
}
// TEAMS-13 (#509): a message to a person, with or without a chat between us: found in the directory, sent only when the
// user clicks Send in the system's dialog that names the person (the server asks it)
function teamsWrite() {
  const w = (FEEDS.teams && FEEDS.teams.write) || [];
  if (!w.length) return;
  const d = $("dTeamsWrite"), inst = w[0].inst;
  let who = null, seq = 0, timer = null;
  const pick = p => { who = p; $("twTo").textContent = t("teamsReplyTo", p.name + (p.mail ? " <" + p.mail + ">" : "")); $("twSend").disabled = false; $("twPeople").replaceChildren(); $("twText").focus(); };
  const find = async () => {
    const q = $("twWho").value.trim(), my = ++seq;
    if (q.length < 2) { $("twPeople").replaceChildren(); return; }
    try {
      const r = await api("/api/teams/people", {inst, q});
      if (my !== seq) return;
      $("twPeople").replaceChildren(...(r.people.length ? r.people.map(p => el("button", {class: "cm-item", role: "option", onclick: () => pick(p)},
        el("span", {text: p.name}), el("span", {class: "meta", text: " " + [p.mail, p.title].filter(Boolean).join(" · ")})))
        : [el("div", {class: "meta", text: t("teamsNoOne")})]));
    } catch (x) { if (my === seq) toast(x.message); }
  };
  $("twWho").value = ""; $("twText").value = ""; $("twTo").textContent = ""; $("twPeople").replaceChildren(); $("twSend").disabled = true;
  $("twWho").oninput = () => { who = null; $("twSend").disabled = true; $("twTo").textContent = ""; clearTimeout(timer); timer = setTimeout(find, 300); };
  $("twSend").onclick = async () => {
    const text = $("twText").value.trim();
    if (!who || !text) return;
    $("twSend").disabled = true;
    toast(t("teamsConfirmHint"));
    try {
      const r = await api("/api/teams/write", {inst, user: who.id, text});
      if (r.sent) { d.close(); toast(t("teamsSent")); } else toast(t("teamsNotSent"));
    } catch (x) { toast(x.message); }
    $("twSend").disabled = false;
  };
  d.showModal(); $("twWho").focus();
}
function feedAsk(name, it, sid, row) {  // sid: the session picked (W-1), "new", or none for the best one; true when the task went
    return api("/api/feed/ask", {feed: name, id: it.id, sid, row}).then(r => {
      if (r.result === "choose_dir") { $("nCwd").value = ""; $("nPlace").checked = true; $("nGo").dataset.key = r.key || ""; $("nName").value = r.name || ""; $("nPrompt").value = r.text; $("dNew").showModal(); toast(t("needDir")); return false; }
      askDone(r, it.sessions, sid);
      return true;
    }).catch(x => { toast(x.message); return false; });
}
function listSeen(it) {  // a list's item was opened: its news is not new any more; one that only came to me leaves the top (RAD-8)
  if (!it.fresh && !it.opens) return;
  it.fresh = false; api("/api/lists/seen", {id: it.id, sig: it.sig}).then(() => { renderInbox(); refresh(); }).catch(() => {});
}
function listSessionBtn(it) {  // as a question: its session, or a new one for its Jira key
  if ((it.sessions || []).length) return sessionMenuBtn(it.sessions, {seen: () => listSeen(it), ask: sid => feedAsk("lists", it, sid),
    fresh: () => objectOf(it).issue ? issueFor("lists", it) : feedAsk("lists", it, "new"),
    handover: objectOf(it).issue ? sid => splitKey(sid, it.key) : null});
  return objectOf(it).issue ? el("button", {text: t("prSession"), onclick: ev => { ev.stopPropagation(); issueFor("lists", it); }}) : null;
}
async function issueFor(name, it) {  // W-3: a new session for the item's issue, set up in the dialog, with the item's words in it
  openPicker(); await openCreate(it.key);
  const r = await api("/api/feed/ask", {feed: name, id: it.id, draft: true}).catch(() => null);
  if (r && r.text && !$("jExtra").value) { $("jExtra").value = r.text; $("jGo").dataset.src = r.src || ""; }  // SRC-12, G45
}
function ibFeed(name, it) {
  const list = name === "lists";
  return {kind: it.kind, did: "f:" + name + ":" + it.id, dsig: it.sig || "", rk: list ? it.rid : null, icon: FEED_ICONS[it.kind] || "msg", key: it.key, url: it.app_url || it.url,
    title: it.title, age: it.when ? ago((Date.now() - Date.parse(it.when)) / 1000) : "", urgent: waitsForMe(it), who: it.who || null,
    // SRC-14: a pull request the board reads says whom it waits for, as the Radar's pull requests say it
    sub: it.pr ? [it.pr.role === "reviewer" ? "@" + it.pr.author : prCatLabel(it.pr), ...prRowReasons(it.pr)].join(" · ") : it.sub || "",
    fresh: list && !!it.fresh, seen: list ? () => listSeen(it) : null, decide: it.state === "decide" && it.decision ? {feed: name, it} : null,
    fix: objectOf(it).fix ? () => feedAsk(name, it) : null,  // CI-11 alt: it.alt || null, opens: !!it.opens, checked: it.checked || null,
    actions: [feedAskBtn(name, it, waitsForMe(it)), list ? listSessionBtn(it) : null, teamsReplyBtn(name, it)],
    // #507: a Teams row opens in Teams (its app when installed) and replies from its menu; its key is a chat, no issue
    m: {open: objectOf(it).open, links: objectOf(it).related, reply: objectOf(it).reply ? () => teamsReply(it) : null,
      sessions: it.sessions || [], ask: (sid, ctx) => feedAsk(name, it, sid, ctx && ctx.row),
      fresh: list && objectOf(it).issue ? () => issueFor(name, it) : () => feedAsk(name, it, "new")},
    why: () => whyBtn(it.kind, it.id, it.key + " " + it.title), attn: [it.kind, it.id, it.key + " " + it.title, name]};
}
function inboxNeeds(withHidden) {  // what waits for me and is not inside a live session's card (RAD-14: the server's top)
  if (withHidden) return allDismissed();
  return [...pvTop(radarTop()).filter(o => PENDING.get(o.did) !== true), ...radarSeen().filter(o => PENDING.get(o.did) === false)];
}
// RAD-14: the server decides the top and what of it is seen; the page finds each ref among the objects it loaded
function radarObj(e) {
  const ref = e.ref, kind = ref.slice(0, ref.indexOf(":"));
  if (e.kind === "cal") { const ev = calEvents().find(x => "c:" + (x.id || x.subject) + "|" + x.start === ref); return ev ? ibCal({...ev, soon: e.soon}) : null; }
  if (kind === "pr") { const p = PRS && [...PRS.mine, ...PRS.reviews].find(x => "pr:" + x.key === ref); return p ? ibPr(p) : null; }
  if (kind === "m") { const m = MAIL && MAIL.items.find(x => "m:" + x.id === ref); return m ? ibMail(m) : null; }
  if (kind === "f") {
    const rest = ref.slice(2), name = rest.slice(0, rest.indexOf(":")), id = rest.slice(name.length + 1), f = FEEDS[name];
    const it = f && f.enabled && f.items.find(x => String(x.id) === id);
    return it ? ibFeed(name, it) : null;
  }
  return null;
}
// each with its place on the strip (at: the time of its last event; old: past the strip's end, RAD-10)
const radarList = name => ((LAST && LAST.radar && LAST.radar[name]) || []).map(e => { const o = radarObj(e); return o && {...o, at: e.at, old: !!e.old, again: o.again || !!e.again, back: e.back || null, action: e.action, sid: e.sid || null, until: e.until || null, wait: e.wait || null}; }).filter(Boolean);
const radarTop = () => radarList("top"), radarSeen = () => radarList("seen");
// the one place the page places items on the top itself: Settings shows a list's draft, which the server does not know;
// the draft's items take the place of the list's (and the mail it lists)
function pvTop(top) {
  if (!PREVIEW || !FEEDS.lists) return top;
  const out = top.filter(o => !o.did.startsWith("f:lists:"));
  for (const it of pvLists().items) {
    if (!waitsForMe(it) || feedOwner(it)) continue;
    const o = ibFeed("lists", it);
    const at = Date.parse(it.when) / 1000 || 0;
    if (o && !isDismissed(o)) out.push({...o, at, old: at < Date.now() / 1000 - radarDays() * 86400});
  }
  return out;
}
// ---- the Radar's strip (RAD-10): what waits, by the time of its last event; meetings above "now"; done and seen faded ----
// what a row wants is the server's word (radar.action_of); a draft's item in Settings' preview has none: as the server would
const ACTION = {cal: "meeting", pr: "mypr", review: "review", mail: "message", build: "build"};
const actionOf = o => o.action || ACTION[o.kind] || "answer";
const RS_ACTIONS = ["answer", "review", "mypr", "message", "meeting", "build"];
const ACT_ICON = {answer: "reply", review: "eye", mypr: "wrench", message: "mail", meeting: "cal", build: "hammer"};  // what to do, not what it is
const rowIcon = o => o.decide ? "hand" : ACT_ICON[actionOf(o)];  // RAD-11d: builds: fix 🔨, decide ✋
// CI-10: approving is the user's click and a second one: the first names what goes on, the second lets it
function approveMenu(o, row) {
  const {it} = o.decide, what = it.decision.what || "", input = it.decision.kind === "input";  // CI-7: a Jenkins input step
  chipMenu(row, [{head: t(input ? "rsProceedQ" : "rsApproveQ", it.conf || it.title, what || it.branch || "")}, [t(input ? "rsProceedYes" : "rsApproveYes"), async () => {
    const r = await api("/api/builds/approve", {id: it.id, sig: it.sig}).catch(x => ({error: x.message}));
    if (r.error) return toast(r.error);
    toast(t(input ? "rsProceeded" : "rsApproved", it.conf || it.title));
    try { FEEDS[o.decide.feed] = await api("/api/feed/" + o.decide.feed); } catch (_) {}  // the row goes at once
    renderInbox(); refresh();
  }], [t("rsApproveNo"), () => {}]]);
  if (CHIP_MENU) CHIP_MENU.menu.classList.add("rs-menu");
}
function rsWhyLine(o) {  // RAD-11g: what the row wants and why, in words, on top of its menu
  const a = actionOf(o);
  const why = o.decide ? "rsWhy_build_decide" : a === "meeting" ? (o.invite ? "rsWhy_invite" : "rsWhy_meeting") : a === "answer" && o.opens ? "rsWhy_assigned"
    : a === "mypr" && o.ready ? "rsWhy_ready" : a === "review" && o.again ? "rsWhy_review_again" : "rsWhy_" + a;
  const said = !o.faded && o.checked && o.checked.why && ((o.checked.new_task ? t("rsWhy_task_mail") + ": " : "") + o.checked.why);  // RAD-5: the model's own words; RAD-2 task_mail
  // a faded row (RAD-7) says what became of it, not what it wanted
  // In work: whose it is and what that session waits for (its recap), so it is plain there is nothing for me
  const by = o.inWork && rsSession(o), rcBy = by && typeof RECAPS !== "undefined" && RECAPS.get(by.entry.id), next = recapFresh(by, rcBy) && rcBy.next;  // M-0g: a stale recap says nothing
  // #87: one its session works on, here all the same, says why: news the session has not taken in, or it is snoozed
  const bs = !o.inWork && !o.faded && o.back && rsSession(o), back = bs && t("rsBack_" + o.back, rsSesName(bs));
  const wfor = o.inWork && o.waitOn && by && (o.wait.who ? t("rsWhy_waitFor", o.wait.who, rsSesName(by)) : t(o.waitOn === "person" ? "rsWhy_waitPerson" : "rsWhy_waitBuild", rsSesName(by)));
  const text = o.inWork ? wfor || (by ? t("rsWhy_workBy", rsSesName(by)) : t("rsWhy_work")) : o.inOthers && o.aside ? o.aside : o.faded === "later" ? t("rsWhy_later", new Date(o.until * 1000).toLocaleString(LANG, {weekday: "short", hour: "2-digit", minute: "2-digit"})) : o.faded === "dropped" ? t("rsWhy_dropped", (o.checked && o.checked.why) || "") : o.faded ? t(o.faded === "seen" ? "rsWhy_seen" : "rsWhy_done") : said ? t("rsSaid", said) : t(why);
  return el("div", {class: "cm-head rs-why a-" + a}, el("div", {class: "rs-why-act"}, icon(rowIcon(o)), " " + t(o.decide ? "rsAct_build_decide" : "rsAct_" + a) + (o.inWork ? " · " + t(rsTailOf(o)) : "")),
    el("div", {text, title: said ? t("rsChecked") : null}), next ? el("div", {class: "rs-why-next"}, recapMark("rcNext"), next) : null,
    back ? el("div", {class: "rs-why-next rs-back", text: back}) : null);
}
// RAD-10d: the legend above the strip: each action with its count; a click shows only it (legendPick, as the map's legend)
let RS_HIDE = new Set();
try { RS_HIDE = new Set(JSON.parse(localStorage.getItem("mc.rsHide") || "[]")); } catch (_) {}
function rsLegend(items) {  // under the strip, apart from its time line
  return RS_ACTIONS.map(a => {
    const n = items.filter(o => actionOf(o) === a && !o.faded).length;
    return el("button", {class: "rs-lg a-" + a + (RS_HIDE.has(a) ? " off" : ""), title: t("rsLgTip_" + a) + "\n" + t("mapLgClick"),
      onclick: ev => { RS_HIDE = legendPick(RS_HIDE, RS_ACTIONS, a, ev.metaKey || ev.ctrlKey); try { localStorage.setItem("mc.rsHide", JSON.stringify([...RS_HIDE])); } catch (_) {} renderInbox(); }},
      el("span", {class: "ib-ic"}, icon(ACT_ICON[a])), t("rsAct_" + a), n ? el("span", {class: "n", text: n}) : null);
  });
}
const radarDays = () => (LAST && LAST.radar && LAST.radar.days) || 7;
const RS_DAYS = 366;  // #594: how far back the Radar counts days; an older row goes on the last one
function rsDayStart(k, now) {  // the start of the day k days back (local time)
  const d = new Date(now * 1000); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() - k);
  return d.getTime() / 1000;
}
function rsDay(k, now) {  // RAD-10b: the scale's marks: today, yesterday, the days of this week, then dates
  if (k === 0) return t("rsToday");
  if (k === 1) return t("rsYesterday");
  const d = new Date(rsDayStart(k, now) * 1000);
  const w = k < 7 ? d.toLocaleDateString(LANG, {weekday: "long"}) : d.toLocaleDateString(LANG, {weekday: "short", day: "numeric", month: "short"});
  return w.charAt(0).toUpperCase() + w.slice(1);
}
function openLong() {  // RAD-12: the tail "Waiting long" opened and in sight
  RS_TAILS.add("long"); try { localStorage.setItem("mc.rsTails", JSON.stringify([...RS_TAILS])); } catch (_) {} renderInbox();
  const tl = document.querySelector('.rs-tail.open[data-mk="tail:long"] .rs-tail-h');
  if (tl) tl.scrollIntoView({block: "nearest"});
}
function rsAge(o, now) {  // RAD-11b: "15 min", "3 h", "2 d"; a meeting keeps its own words ("in 10 min", "until 15:00")
  if (o.kind === "cal" || !o.at) return o.age || "";
  return ago(Math.max(0, now - o.at));  // M-0f (#627 E), PANE-17: the one age format, as the Board and Your turn
}
// #87: what a row's age measures, in a short tip: since its last change, or since it came back to me
const rsAgeTip = o => o.kind === "cal" || !o.at ? null
  : t(o.again ? "rsAgeBack" : "rsAgeLast", new Date(o.at * 1000).toLocaleString(LANG, {weekday: "short", hour: "2-digit", minute: "2-digit"}));
const rsKey = o => o.kind === "pr" || o.kind === "review" ? prName(o.key, true) : o.key;  // M-0i: a pull request by its number (GitLab's "!12"): its repository is in the line below
// RAD-7 "In work": the live session that works on the row's object
const rsSession = o => o.sid && LAST ? (LAST.live || []).find(s => s.entry.id === o.sid) || null : null;
// REC-7a: whom its idle session waits for, by its recap: "person", "build", or "" (it works, or it is not said)
const rsWaitOn = o => { const s = rsSession(o); return o.wait && !(s && s.lane === "busy") && ["person", "build"].includes(o.wait.on) ? o.wait.on : ""; };
const rsTailOf = o => o.waitOn === "person" ? "rsPeopleTail" : o.waitOn === "build" ? "rsBuildTail" : "rsWorkTail";
const rsSesName = sesName;  // S-22
// RAD-11g: what can be done with a row, in words: open it; Claude (its sessions, a new one); why it is here, seen
function rsMenu(o, row) {
  // #145: short: what and why, then the object, its sessions one line each (Hand over in the line), a new one; then
  // snooze and seen; the rules behind "Not right…"
  const c = o.m || {}, name = sesName;
  const ctx = {again: actionOf(o) === "review" && !!o.again};  // W-3: what the row says goes with the task
  const open = () => { window.open(o.url, "_blank"); o.seen && o.seen(); };
  const g = rsTarget(o), guess = g.act === "guess" ? [g.s] : [];
  const mine = s => s.sid === o.sid ? 0 : 1;  // the session the row is in work with comes first
  const all = o.faded ? [] : [...guess, ...(c.sessions || []).filter(s => !guess.some(x => x.sid === s.sid)).sort((a, b) => mine(a) - mine(b))];
  // RAD-11g: with a live session on it, the closed ones that worked on it before fold under "Earlier sessions (N)"
  const lives = all.some(s => s.live), ses = (lives ? all.filter(s => s.live) : all).slice(0, 3), earlier = lives ? all.filter(s => !s.live).slice(0, 5) : [];
  // the row's who and why, one fact a line (its parts were joined with ·); news marked; "waits for me" is said above
  const facts = [...new Set([o.key !== rsKey(o) ? o.key : "", ...String(o.sub || "").split(" · ")].map(x => x.trim()).filter(Boolean))]
    .filter(x => x !== t("cat_me"));
  // #355: a closed session's line ends with when it last worked, outside its cut name: sessions named after one PR differ
  const last = s => !s.live && tsSec(s.last_ts) ? tsSec(s.last_ts) : 0;
  // #374: a PR with many failed builds: three "Fix" items, the rest folded
  const fixes = c.fixes || [], fixRow = ([label, go]) => el("button", {class: "cm-item", onclick: ev => { ev.stopPropagation(); closeChipMenu(true); go(); }}, label);
  const sesRow = s => el("div", {class: "cm-ses"},
    el("button", {class: "cm-item", title: last(s) ? name(s) + "\n" + new Date(last(s) * 1000).toLocaleString(LANG, {dateStyle: "medium", timeStyle: "short"}) : null,
      onclick: ev => { ev.stopPropagation(); closeChipMenu(true); openSession(s); }},
      el("span", {class: "cm-sn", text: (s.live ? "→ " : "↻ ") + name(s)}), last(s) ? el("span", {class: "cm-sa", text: rsAge({at: last(s)}, Date.now() / 1000)}) : null),
    c.ask ? el("button", {class: "cm-pick", onclick: ev => { ev.stopPropagation(); closeChipMenu(true); rsHand(o, s, ctx); }},
      t("rsHand"), handTo(g, s) ? el("span", {class: "cm-key", text: " " + t("cmdClick", CMD)}) : null) : null);
  chipMenu(row, [rsWhyLine(o), el("div", {class: "cm-head rs-what"}, el("div", {class: "rs-what-t", text: o.title || ""}),
      // the key and the news on one line; then a fact a line, "label: value" with the label quiet
      el("div", {class: "rs-what-m"}, ...[facts.find(x => x === o.key), ...facts.filter(x => /^●/.test(x))].filter(Boolean)
        .flatMap((x, i) => [i ? " · " : "", el("span", {class: /^●/.test(x) ? "news" : "key", text: x})])),
      ...facts.filter(x => x !== o.key && !/^●/.test(x)).map(x => { const m = x.match(/^([^:]{2,32}):\s+(.+)$/);
        return el("div", {class: "rs-what-m"}, ...(m ? [el("span", {class: "lbl", text: m[1] + ": "}), m[2]] : [x])); })),
    g.act === "guess" ? t("rsGuessWhy", g.via.title || "", name(g.s)) : null,
    o.decide ? [t(o.decide.it.decision.kind === "input" ? "rsProceed" : "rsApprove"), () => approveMenu(o, row)] : null, o.fix ? [t("fixIt"), o.fix] : null,
    c.reply ? [t("teamsReply"), c.reply] : null, c.join ? [t("calJoin"), () => window.open(c.join, "_blank")] : null, c.web ? [t("calOutlook"), () => window.open(c.web, "_blank")] : null,
    o.url && c.open ? [t(c.open), open] : null, ...fixes.slice(0, 3),
    fixes.length > 3 ? el("button", {class: "cm-item cm-earlier", onclick: ev => { ev.stopPropagation(); ev.currentTarget.replaceWith(...fixes.slice(3).map(fixRow)); placeChipMenu(); }},
      t("rsMoreFixes", fixes.length - 3)) : null, ...(c.links || []).map(([label, url]) => [label, () => window.open(url, "_blank")]), "-",
    ...ses.map(sesRow),
    earlier.length ? el("button", {class: "cm-item cm-earlier", onclick: ev => { ev.stopPropagation(); ev.currentTarget.replaceWith(...earlier.map(sesRow)); }},
      t("rsEarlier", earlier.length)) : null,
    !o.faded && c.fresh ? [rsNewOk(o) ? el("span", {class: "cm-k"}, t("rsNewSession"), el("span", {class: "cm-key", text: t("cmdClick", ALT)})) : t("rsNewSession"),
      () => c.fresh(ctx)] : null, "-",
    o.faded ? null : menuRow(t("cmSnooze"), [[t("cmSnooze1h"), () => putOff(o, "1h")], [t("cmSnooze3h"), () => putOff(o, "3h")], [t("cmSnoozeTomorrow"), () => putOff(o, "tomorrow")]]),
    o.faded === "later" ? [t("undismiss"), () => putOff(o, null)] : null,
    o.faded === "seen" ? [t("undismiss"), () => dismiss(o, true)] : o.faded ? null : [t("rsSeen"), () => dismiss(o)],
    o.attn ? [t("rsNotRight"), () => rsRuleMenu(o, row)] : null]);
  if (CHIP_MENU) CHIP_MENU.menu.classList.add("rs-menu");
}
// "Not right…": why it is here (Claude), and rules for items like it (CFG-26: the board proposes the rule itself)
function rsRuleMenu(o, row) {
  const {why, rule} = attnActs(...o.attn);
  chipMenu(row, [{head: t("ruleHead")}, [t("fxHide"), () => fixMenu(o, row, "hide")], [t("fxMe"), () => fixMenu(o, row, "me")], [t("ruleFyi"), rule("fyi")], "-", [t("rsWhy"), why]]);
  if (CHIP_MENU) CHIP_MENU.menu.classList.add("rs-menu");
}
// CFG-26: a setting fixed from the row: the rules the board would make for rows like it (by author, where, both; a mail's
// sender as a robot's), each with what it does on the Radar now (CFG-25); a pick writes it, and the toast can undo it
async function fixMenu(o, row, action) {
  const [kind, id, label, source] = o.attn, {rule} = attnActs(kind, id, label), tok = fixMenu.n = (fixMenu.n || 0) + 1;
  chipMenu(row, [{head: t("fxHead_" + action)}, t("fxLooking")]);
  const mine = CHIP_MENU;
  const r = await api("/api/fix/candidates", {source, id, action}).catch(x => ({error: x.message}));
  if (!CHIP_MENU || CHIP_MENU !== mine || fixMenu.n !== tok) return;  // closed, or another menu meanwhile
  closeChipMenu(true);
  const cs = r.candidates || [];
  chipMenu(row, [{head: t("fxHead_" + action)}, r.error || (cs.length ? null : t("fxNoRule")),
    ...cs.map(c => [fxName(c.label), () => fixApply(c), fxEff(c.effect)]), "-", [t("fxClaude"), rule(action)]]);
}
const fxName = l => l.sender ? t("fxSender", l.sender) : l.by && l.in ? t("fxByIn", l.by, l.in) : l.by ? t("fxBy", l.by) : t("fxIn", l.in);
async function fixApply(c) {
  const name = fxName(c.label), r = await api("/api/fix/apply", {patch: c.patch, why: t("fxWhy", name)}).catch(x => ({error: x.message}));
  if (r.error || !r.id) return toast(r.error || t("fxNothing"));
  actToast(t("fxDone", name), t("ccUndo"), () => api("/api/cc/undo", {id: r.id}).then(() => { toast(t("ccUndone")); refresh(); }).catch(x => toast(x.message)));
  refresh();
}
// CFG-27: the board's proposal, one at a time, as a quiet line at the head of the Radar: Apply (its effect on the strip
// beside it, then Undo) or Claude, and "Not now" (a week)
let SUGGEST = null;
async function loadSuggest(force) {
  if (!force && Date.now() - (loadSuggest.at || 0) < 60000) return;
  loadSuggest.at = Date.now();
  const r = await api("/api/suggest", {}).catch(() => null);
  const s = r && r.suggestion || null;
  if (JSON.stringify(s) !== JSON.stringify(SUGGEST)) { SUGGEST = s; renderInbox(); }
}
const fxEff = e => e.n_leave || e.n_come ? [e.n_leave ? "−" + e.n_leave : "", e.n_come ? "+" + e.n_come : ""].filter(Boolean).join(" ") : t("fxNone");
function sgText(s) {
  const a = s.args || {};
  if (s.kind === "seen") return a.sender ? t("sgSeenSender", a.sender, s.n) : a.by ? t("sgSeenBy", a.by, s.n) : t("sgSeenIn", a.in, s.n);
  if (s.kind === "fail") return t("sgFail", srcName({name: a.source}), new Date(a.since * 1000).toLocaleTimeString(LANG, {hour: "2-digit", minute: "2-digit"}), a.error);
  if (s.kind === "idle") return t("sgIdle", a.rule, a.days);
  return t("sgEmpty", a.list, a.days);
}
function suggestLine() {
  const s = SUGGEST;
  if (!s) return null;
  const a = s.args || {}, text = sgText(s);
  const go = s.act === "apply" ? [t("sgApply"), async () => {
      const r = await api("/api/suggest/apply", {id: s.id, why: text}).catch(x => ({error: x.message}));
      SUGGEST = null; renderInbox(); loadSuggest(true);
      if (r.error || !r.id) return toast(r.error || t("fxNothing"));
      actToast(t("sgDone", text), t("ccUndo"), () => api("/api/cc/undo", {id: r.id}).then(() => { toast(t("ccUndone")); refresh(); }).catch(x => toast(x.message)));
      refresh(); }]
    : [t("sgAsk"), () => s.kind === "fail" ? ccLaunch(t("sgAskFail", srcName({name: a.source})), t("sgCtxFail", srcName({name: a.source}), new Date(a.since * 1000).toLocaleString(LANG), a.error))
      : ccLaunch(t("sgAskEmpty", a.list), t("sgCtxEmpty", a.list, a.days))];
  return el("div", {class: "rs-suggest"}, el("span", {class: "sg-i", text: "💡"}), el("span", {text}),
    s.effect ? el("span", {class: "sg-eff", text: t("sgEffect", fxEff(s.effect))}) : null,
    el("button", {class: "link", text: go[0], onclick: go[1]}),
    el("button", {class: "link sg-no", text: t("sgNotNow"), title: t("sgNotNowTip"), onclick: () => {
      SUGGEST = null; renderInbox(); api("/api/suggest/quiet", {id: s.id}).then(() => loadSuggest(true)).catch(x => toast(x.message)); }}));
}
function putOff(o, kind) {  // RAD-7 "Later": until a time (snoozeUntil, as a session's), or back now (null)
  api("/api/later", kind ? {id: o.did, sig: o.dsig, until: snoozeUntil(kind)} : {id: o.did, off: true}).then(() => refresh()).catch(x => toast(x.message));
}
function rsSessionMark(o) {  // a dot in the session's color: a live session works on it (RAD-7 "In work")
  const s = rsSession(o);
  return s ? el("span", {class: "rs-ses", style: "background:" + (COLORS[s.entry.color] || "var(--muted)"), title: t("rsInSession", rsSesName(s))}) : null;
}
// RAD-11g: a click takes the row to its session with the row's task (W-1a): the live one is handed it (once for each
// state of the row) and gone to, a closed one resumed with it, or a new one a moment later (it can be cancelled); a
// meeting is joined. With nowhere to go (a done row with no session, a meeting with no link) the click opens the menu.
// what was handed to a live session already (the row and its time): a second click on the same row only goes there;
// kept over reloads, so a reload does not send the same task again
// what a click on a row does (RAD-11g): {act: "join" | "pick" | "send" | "go" | "resume" | "new" | "menu", s}
function rsTarget(o) {
  const c = o.m || {}, ses = o.faded ? (c.sessions || []).filter(s => s.live) : c.sessions || [];
  if (c.join) return {act: "menu"};  // #96: a meeting's row opens its details; Join is an item there
  // handed over already: the click goes to the session that got the task, while it lives (another one gets it from the menu)
  const ga = rowHanded(rsNews(o)), got = ga ? ga.sid : undefined, had = got && ses.find(x => x.sid === got && x.live);
  if (had) return {act: "go", s: had};
  // W-1: the board goes on its own only to the one session that is clearly the object's (live first, then by how
  // strongly it works on it); with two alike it does not guess: the menu lists them, best first, and the user picks
  const pool = ses.some(s => s.live) ? ses.filter(s => s.live) : ses;
  if (pool.length > 1 && (pool[0].rank || 1) <= (pool[1].rank || 1)) return {act: "pick", n: pool.length};
  const s = pool[0];
  if (s && s.live) return {act: c.ask && !o.faded && (got === undefined || (got && got !== s.sid)) ? "send" : "go", s};
  if (s) return {act: c.ask ? "resume" : "go", s};
  // W-1b: no session works on it: the same person's row of the last days that one does is a guess, offered first in the
  // menu, never sent to on its own; with none either, the menu (a new session is one of its choices, not the click's)
  const v = !o.faded && rsGuess(o);
  if (v) return {act: "guess", s: v.s, via: v.via};
  return {act: "menu"};
}
const personOf = w => String(w || "").replace(/<[^>]*>/g, "").replace(/^@/, "").replace(/\s+/g, " ").trim().toLowerCase();
function radarRows() { return [...radarList("top"), ...radarList("work"), ...radarList("seen")]; }
function rsGuess(o) {  // -> {s, via}: the live session of the same person's latest row (within 3 days) that has one
  const who = personOf(o.who);
  if (!who) return null;
  const near = x => Math.abs((x.at || 0) - (o.at || 0)) < 3 * 86400;
  const rows = radarRows().filter(x => x.did !== o.did && personOf(x.who) === who && near(x))
    .map(x => ({x, s: ((x.m || {}).sessions || []).find(s => s.live)})).filter(r => r.s).sort((a, b) => (b.x.at || 0) - (a.x.at || 0));
  return rows.length ? {s: rows[0].s, via: rows[0].x} : null;
}
const rsNews = o => (o.rk || o.key) + ":" + o.at, RS_FLIGHT = new Set();
// RAD-11g: under the pointer the row says where its click goes: → a live session, ↻ a closed one resumed, or ⋯ the
// menu (the user picks: a guess, several alike, or a new session)
function rsTo(o) {
  // #88: the name whole (the line cuts it once); no ⋯ of its own beside the row's ⋯
  const g = rsTarget(o), name = sesName;
  const text = {send: () => "→ " + name(g.s), go: () => "→ " + name(g.s), resume: () => "↻ " + name(g.s), guess: () => "? " + name(g.s),
    pick: () => t("rsToPick", g.n), menu: () => (o.m || {}).fresh && !o.faded ? t("rsToChoose") : null}[g.act];
  const s = text && text();
  return s ? el("span", {class: "rs-to" + (g.act === "guess" || g.act === "pick" || g.act === "menu" ? " unsure" : ""), text: s}) : null;
}
// RAD-11g: a click only goes (to a live session, a closed one resumed, the menu when unsure); the task goes only on
// "Hand over", a ⌘-click (Ctrl on other systems) or the menu
const CMD = /Mac|iPhone|iPad/.test(navigator.platform || "") ? "⌘" : "Ctrl";
const ALT = /Mac|iPhone|iPad/.test(navigator.platform || "") ? "⌥" : "Alt";  // #189: ⌥-click: a new session
const isCmd = ev => ev.metaKey || ev.ctrlKey;
const handTo = (g, s) => (g.act === "send" || g.act === "resume") && g.s.sid === s.sid;  // the session a ⌘-click hands the task to
// what the row's "Hand over" is: null with nothing to hand (no session sure, no task, faded), else the button or its ✓
function rsHandBtn(o) {
  const g = rsTarget(o), c = o.m || {};
  if (!c.ask || o.faded || !g.s) return null;
  const name = sesName(g.s);
  if (g.act === "go") { const a = rowHanded(rsNews(o)); return a && a.sid === g.s.sid ? handedMark(a, name) : null; }
  if (g.act !== "send" && g.act !== "resume") return null;
  return el("button", {class: "rs-hand", text: t("rsHand"), title: t("rsTipHand", name, CMD),
    onclick: ev => { ev.stopPropagation(); closeChipMenu(); rsGo(o, ev.currentTarget.closest(".rs-row"), true); }});
}
// #189: where no session is sure (none works on it, a guess, several alike), "New session" stands where "Hand over"
// would: what the menu's "New session" does, from the row (an ⌥-click, Alt elsewhere, does it too); a faded row, one
// that cannot start a session, or a failed build (its "Fix it" starts one) has none
function rsNewOk(o) {
  const c = o.m || {}, g = rsTarget(o);
  return !o.faded && !o.fix && typeof c.fresh === "function" && ["menu", "pick", "guess"].includes(g.act) && !c.join;
}
function rsNew(o) {
  const c = o.m || {};
  closeChipMenu();
  return c.fresh({again: actionOf(o) === "review" && !!o.again});
}
function rsNewBtn(o) {
  if (!rsNewOk(o)) return null;
  return el("button", {class: "rs-hand rs-new", text: t("rsNew"), title: t("rsNewTip", rsKey(o) || o.title || "", ALT),
    onclick: ev => { ev.stopPropagation(); rsNew(o); }});
}
// the task to a session the user picked (the menu): sent once at a time, remembered with the session
function rsHand(o, s, ctx) {
  const k = rsNews(o);
  if (RS_FLIGHT.has(k)) return;
  RS_FLIGHT.add(k);
  return Promise.resolve((o.m || {}).ask(s.sid, {...ctx, row: k})).then(ok => { if (ok === true && s.live) { openSession(s); renderInbox(); } })
    .finally(() => setTimeout(() => RS_FLIGHT.delete(k), s.live ? 0 : 5000));
}
async function rsGo(o, row, hand) {  // hand: "Hand over", a ⌘-click; else the click only goes
  const c = o.m || {}, ctx = {again: actionOf(o) === "review" && !!o.again}, g = rsTarget(o);
  if (g.act === "join") return window.open(c.join, "_blank");
  if (g.act === "pick" || g.act === "menu" || g.act === "guess") return rsMenu(o, row);  // W-1b: not sure: the user picks
  if (!hand || (g.act !== "send" && g.act !== "resume")) return openSession(g.s);
  return rsHand(o, g.s, ctx);
}
// RAD-11h: the title fades out where the words "where the click goes" begin (--to: how far they reach over it)
function rsFade(ev) {
  const r = ev.currentTarget, to = r.querySelector(".rs-hover"), tl = r.querySelector(".rs-title");
  r.style.setProperty("--to", (to && to.children.length ? Math.max(0, tl.getBoundingClientRect().right - to.getBoundingClientRect().left + 4) : -14) + "px");
}
function rsRow(o) {
  const menu = ev => { if (ev.target.closest("a,button")) return; ev.preventDefault(); rsMenu(o, ev.currentTarget); };
  const go = ev => { if (ev.target.closest("a,button") || String(getSelection())) return; closeChipMenu();
    if (ev.altKey && rsNewOk(o)) return rsNew(o);  // #189: ⌥-click starts a new session where none is sure
    rsGo(o, ev.currentTarget, isCmd(ev)); };
  return el("div", {class: "rs-row a-" + actionOf(o) + (o.fresh ? " fresh" : "") + (o.faded ? " faded" : "") + (pvMoved(o) ? " pv-moved" : ""),
    "data-rk": o.rk || null, "data-mk": o.did || o.rk || null, onclick: go, oncontextmenu: menu, onmouseenter: rsFade, onfocus: rsFade,
    // #88: the keyboard as the mouse: Tab to a row, Enter goes (⌘/Ctrl+Enter hands over), the menu key or Shift+F10 its menu
    tabindex: 0, onkeydown: ev => {
      if (ev.target !== ev.currentTarget) return;
      if (ev.key === "Enter") { ev.preventDefault(); closeChipMenu(); if (ev.altKey && rsNewOk(o)) rsNew(o); else rsGo(o, ev.currentTarget, isCmd(ev)); }
      else if (ev.key === "ContextMenu" || (ev.key === "F10" && ev.shiftKey)) { ev.preventDefault(); rsMenu(o, ev.currentTarget); }
    }},
    el("div", {class: "rs-l1"}, el("span", {class: "rs-dot"}), el("span", {class: "ib-ic"}, icon(rowIcon(o))),
      o.key ? el("a", {class: "pk-key", href: o.url, target: "_blank", text: rsKey(o), onclick: () => o.seen && o.seen()}) : null,
      el("span", {class: "rs-title", text: o.title}),
      rsSessionMark(o), el("span", {class: "ib-age", text: rsAge(o, Date.now() / 1000), title: rsAgeTip(o)}),
      el("span", {class: "rs-hover"}, o.fix ? el("button", {class: "rs-approve", text: t("fixIt"), title: t("fixItTip"), onclick: ev => { ev.stopPropagation(); o.fix(); }}) : null,
        o.decide ? el("button", {class: "rs-approve", text: t(o.decide.it.decision.kind === "input" ? "rsProceed" : "rsApprove"), onclick: ev => { ev.stopPropagation(); approveMenu(o, ev.currentTarget.closest(".rs-row")); }}) : null, rsTo(o), rsHandBtn(o) || rsNewBtn(o)),
      dotsBtn("rs-dots", b => rsMenu(o, b.closest(".rs-row")))));
}
function rsStrip(items, now) {  // the rows in time, newest on top: the future, the "now" line, then the past by the scale
  const at = o => o.kind === "cal" && o.at <= now ? now : o.at || 0;  // a meeting that runs sits at "now" (RAD-10a)
  const future = items.filter(o => at(o) > now).sort((a, b) => at(b) - at(a)), past = items.filter(o => at(o) <= now).sort((a, b) => at(b) - at(a));
  const out = [...future.map(rsRow), el("div", {class: "rs-sep rs-now"}, el("span", {text: t("rsNow")}))];
  // the last hour right under "now"; then every day back to the oldest row, an empty day a faint mark, so time reads on
  const hour = past.filter(o => now - at(o) < 3600), older = past.filter(o => now - at(o) >= 3600);
  out.push(...hour.map(rsRow));
  // #594: each row's day is counted once, at most a year back; a row with no time is not dated (it is not 1970: counting
  // back to it day by day for every row and every day froze the page)
  const dk = new Map(older.map(o => { const a = at(o); let k = 0; if (!a) return [o, -1]; while (k < RS_DAYS && a < rsDayStart(k, now)) k++; return [o, k]; }));
  const dated = older.filter(o => dk.get(o) >= 0), undated = older.filter(o => dk.get(o) < 0), has = new Set(dk.values());
  const last = dated.length ? Math.max(...dated.map(o => dk.get(o))) : -1;
  for (let k = 0; k <= last; k++) {
    const rows = dated.filter(o => dk.get(o) === k);
    if (rows.length) { out.push(el("div", {class: "rs-sep"}, el("span", {text: rsDay(k, now)})), ...rows.map(rsRow)); continue; }
    let e = k;  // days with nothing in a row: one faint mark, "Sunday – Friday"
    while (e + 1 <= last && !has.has(e + 1)) e++;
    out.push(el("div", {class: "rs-sep empty"}, el("span", {text: e > k ? rsDay(k, now) + " – " + rsDay(e, now) : rsDay(k, now)})));
    k = e;
  }
  if (undated.length) out.push(el("div", {class: "rs-sep"}, el("span", {text: t("rsNoTime")})), ...undated.map(rsRow));
  return out;
}
// RAD-12: under the strip, its tails: what left it, folded; the open ones are kept in the browser
let RS_TAILS = new Set(); const RS_TAIL_HOW = new Set();
try { RS_TAILS = new Set(JSON.parse(localStorage.getItem("mc.rsTails") || "[]")); } catch (_) {}
function rsTail(k, label, items, found, opt) {  // found: the search names one of its rows exactly (PANE-9): open
  const open = found || RS_TAILS.has(k), now = Date.now() / 1000;
  const flip = () => { if (open) RS_TAILS.delete(k); else RS_TAILS.add(k); try { localStorage.setItem("mc.rsTails", JSON.stringify([...RS_TAILS])); } catch (_) {} renderInbox(); };
  // RAD-12 (#173): one look for every tail: ▸ name count, and (i) at the end with how rows come into it (its tip; a
  // click shows it in words under the name, for a touch screen); the open tail's rows hang on a line under it
  const how = (opt && opt.tip) || t("rsTailTip_" + k, radarDays()), info = RS_TAIL_HOW.has(k);
  const i = el("span", {class: "rs-tail-i" + (info ? " on" : ""), role: "button", tabindex: "0", title: how, "aria-label": how, text: "i",
    onclick: ev => { ev.stopPropagation(); if (info) RS_TAIL_HOW.delete(k); else RS_TAIL_HOW.add(k); renderInbox(); }});
  return el("div", {class: "rs-tail" + (open ? " open" : ""), "data-mk": "tail:" + k},
    el("div", {class: "rs-tail-hrow"},
      el("button", {class: "rs-tail-h", "aria-expanded": String(open), onclick: flip}, el("span", {class: "rs-tail-ar chev" + (open ? " down" : "")}),
        el("span", {class: "rs-tail-name", text: label}), el("span", {class: "n", text: items.length})), i),
    info ? el("div", {class: "rs-tail-how", text: how}) : null,
    open ? el("div", {class: "rs-tail-rows"}, ...(opt && opt.rows ? opt.rows() : [...items].sort((a, b) => (b.at || 0) - (a.at || 0)).map(o => rsRow(o)))) : null);
}
// RAD-20 (#476): under the tails, each list, folded as a tail: open, all it found; news marked and first, its pills as groups
function rsListRow(it) {
  const o = {...ibFeed("lists", it), at: Date.parse(it.when) / 1000 || 0, quiet: !!it.quiet,
    action: it.pr ? (it.pr.role === "reviewer" ? "review" : "mypr") : undefined};
  if (isDismissed(o)) o.faded = "seen";  // marked seen (✕): still found, faded
  const r = rsRow(o);
  if (o.quiet) r.classList.add("rs-quiet");
  if (o.sub) r.append(el("div", {class: "rs-l2", text: o.sub}));
  return [o, r];
}
// RAD-21: a built-in list's own name, in the board's language
const TAIL_NAMES = {work: "rsWorkTail", people: "rsPeopleTail", build: "rsBuildTail", others: "rsOthersTail", later: "rsLaterTail", long: "rsLong", dropped: "rsDropped", seen: "rsSeenTail"};
const tailName = k => t(TAIL_NAMES[k] || k);
// RAD-21: under the strip, the built-in lists and the user's, in the order of Settings (an old state without it: tails first)
const rsLayout = () => (LAST && LAST.radar && LAST.radar.layout && LAST.radar.layout.length) ? LAST.radar.layout : null;
const rsHasTail = k => { const l = rsLayout(); return !l || l.some(x => x.builtin === k); };
function rsUnder(tails, lists, how, q) {
  const by = Object.fromEntries(tails.map(x => [x[0], x])), pills = (LAST && LAST.radar && LAST.radar.tail_pills) || {};
  const tail = (k, title) => { const x = by[k]; return x && rsBuiltin(k, title || x[1], x[2], q && x[2].some(o => how(o) > 1), pills[k]); };
  const listEl = title => lists.find(e => e.dataset.mk === "tail:list:" + title);
  const l = rsLayout();
  if (!l) return [...tails.map(([k]) => tail(k)), ...lists];
  const out = l.map(x => x.builtin ? tail(x.builtin, x.title) : listEl(x.list));
  return [...out, ...lists.filter(e => !out.includes(e))];
}
// RAD-21 (#477): a tail is a built-in list: its name (the user's, or the board's), its rows in the pills its rules say
function rsBuiltin(k, label, xs, found, pills) {
  const to = o => (pills || {})[o.did] || "";
  const rows = xs.filter(o => to(o) !== "hide");
  if (!rows.length) return null;
  const names = [...new Set(rows.map(to))].sort((a, b) => (a !== "") - (b !== ""));  // its own pill first
  const opt = names.length > 1 || names[0] ? {rows: () => names.flatMap(p => {
    const ps = rows.filter(o => to(o) === p).sort((a, b) => (b.at || 0) - (a.at || 0));
    return [el("div", {class: "rs-pill", "data-pill": p}, el("span", {text: p || label}), el("span", {class: "n", text: ps.length})), ...ps.map(o => rsRow(o))];
  })} : undefined;
  return rsTail(k, label, rows, found, opt);
}
function rsLists(hit, how, q) {
  const L = FEEDS.lists && FEEDS.lists.enabled ? (PREVIEW ? pvLists() : FEEDS.lists) : null;
  const out = []; out.n = 0; out.byTitle = {};
  if (!L) return out;
  const order = (a, b) => (a.quiet - b.quiet) || (b.at - a.at);  // news first, then by time
  const shown = it => it.group && !(it.attn && it.attn.action === "hide");  // a rule for all lists hides it: hidden here too
  out.push(...L.groups.filter(g => !g.includes(":")).map(g => {
    const pills = [g, ...L.groups.filter(x => x.startsWith(g + ":"))];
    const rows = pills.map(p => [p, L.items.filter(it => it.group === p && shown(it)).map(rsListRow).filter(([o]) => hit(o)).sort(([a], [b]) => order(a, b))]).filter(([, xs]) => xs.length);
    const all = rows.flatMap(([, xs]) => xs.map(([o]) => o)), own = L.labels[g] || g;
    const pillName = p => (L.labels[p] || p).replace(own + ": ", "");
    out.n += all.length;
    out.byTitle[own] = true;
    return rsTail("list:" + own, own, all, q && all.some(o => how(o) > 1), {tip: t("rsListTip"),
      rows: () => rows.flatMap(([p, xs]) => [p === g && rows.length === 1 ? null
        : el("div", {class: "rs-pill", "data-pill": p}, el("span", {text: p === g ? own : pillName(p)}), el("span", {class: "n", text: xs.length})), ...xs.map(([, r]) => r)]).filter(Boolean)});
  }));
  return out;
}
function radarSetup(showHelp) {
  return el("div", {class: "onb"},
    el("div", {class: "onb-t", text: t("onbTitle")}),
    showHelp ? el("div", {class: "meta", text: t("onbText")}) : null,
    el("div", {class: "onb-actions"},
      showHelp ? el("button", {class: "primary", text: t("onbBtn"), onclick: () => ccLaunch(t("onbAsk"), "first setup: no active Radar sources", true)}) : null,
      el("button", {class: "mini", text: t("onbManual"), onclick: () => openSettings("sources").catch(x => toast(x.message))}),
      showHelp ? el("button", {class: "mini", text: t("onbLater"), onclick: () => {
        try { localStorage.setItem("mc.onbOff", "1"); } catch (_) {}
        renderInbox();
      }}) : null));
}
function renderInbox() {
  const refocus = holdFocus();  // RAD-11h
  $("bTeamsWrite").hidden = !((FEEDS.teams && FEEDS.teams.enabled && FEEDS.teams.write) || []).length;  // TEAMS-13
  // the top search box filters the Radar too: key, title, author, link
  const q = $("q").value.trim().toLowerCase();
  const how = o => qHit([o.key, o.url].join(" "), [o.title, o.sub].join(" ")), hit = o => how(o) > 0;
  const now = Date.now() / 1000, since = now - radarDays() * 86400;
  const waiting = inboxNeeds().filter(hit), needs = waiting.filter(o => !o.old), olds = waiting.filter(o => o.old);
  const hideDone = !!(LAST && LAST.radar && LAST.radar.hide_done);  // RAD-13
  const radar = LAST && LAST.radar, sources = radar && radar.sources;
  const failed = sources && sources.some(s => s.failed);
  const unread = !sources || sources.some(s => !s.ts);
  const loadingRows = !q && radar && (radar.top || []).some(r => !r.old && !radarObj(r));
  const inactive = sources && !sources.length && !CFGPROB.length;
  setPanelCount("radar", needs.length);
  $("nNeeds").textContent = !needs.length && (inactive || unread || failed || loadingRows) ? "" : needs.length;
  // #87: what waits long is not in the count, but beside it: "+N", a click opens that tail
  if (olds.length && !inactive && rsHasTail("long")) $("nNeeds").append(el("button", {class: "n-long", text: "+" + olds.length, title: t("rsLongN", olds.length), onclick: ev => { ev.stopPropagation(); openLong(); }}));
  paintViewBtns();
  // RAD-7: done and seen stay on the strip, faded, until they pass its end
  const shown = new Set(needs.map(o => o.did));
  const faded = hideDone ? [] : [...radarList("done").filter(o => !shown.has(o.did)).map(o => ({...o, faded: "done"})),
    ...allDismissed().filter(o => o.at >= since && !shown.has(o.did)).map(o => ({...o, faded: "seen"}))].filter(hit);
  const fadedIds = new Set(faded.map(o => o.did));
  let onbOff = false;
  try { onbOff = localStorage.getItem("mc.onbOff") === "1"; } catch (_) {}
  const pvBar = PREVIEW ? el("div", {class: "pv-bar"}, el("b", {text: t("pvBanner", PREVIEW.title)}), el("span", {text: PREVIEW.moved.size ? t("pvMoved", PREVIEW.moved.size) : t("pvNoMove")})) : null;
  const strip = [...needs, ...faded], visible = strip.filter(o => !RS_HIDE.has(actionOf(o)));
  $("rsLegend").replaceChildren(...(strip.length ? rsLegend(strip) : []));
  // RAD-10d: a filter left on says so above the strip, with what it hides and the way back
  const hiddenN = needs.filter(o => RS_HIDE.has(actionOf(o))).length;
  const filterBar = RS_HIDE.size && strip.length ? el("div", {class: "rs-filter"},
    el("span", {text: t("rsOnly", RS_ACTIONS.filter(a => !RS_HIDE.has(a)).map(a => t("rsAct_" + a)).join(", "))}),
    hiddenN ? el("span", {text: t("rsHiddenN", hiddenN)}) : null,
    el("button", {class: "link", text: t("rsShowAll"), onclick: () => {
      RS_HIDE = new Set(); try { localStorage.setItem("mc.rsHide", "[]"); } catch (_) {} renderInbox(); }})) : null;
  // RAD-12: nothing new, but something still waits past the strip's end: say so, and open that tail in one click
  const longLine = !needs.length && olds.length && !inactive ? el("div", {class: "empty rs-nonew"},
    el("span", {text: t("rsNoNew")}),
    rsHasTail("long") ? el("button", {class: "link", text: t("rsLongN", olds.length), onclick: openLong}) : null) : null;
  const emptyLabel = strip.length ? "rsAllHidden" : failed || CFGPROB.length ? "rsSourceError"
    : unread || loadingRows ? "rsChecking" : q ? "nothingFound" : "ibClear";
  const content = visible.length ? [...(q ? visible.filter(o => how(o) > 1).map(rsRow) : []), ...rsStrip(q ? visible.filter(o => how(o) < 2) : visible, now)]
    : [inactive ? radarSetup(!onbOff) : longLine && !strip.length && emptyLabel === "ibClear" ? null : el("div", {class: "empty", text: t(emptyLabel)})];
  $("lNeeds").replaceChildren(...[pvBar, PREVIEW ? null : suggestLine(), filterBar, longLine, ...content].filter(Boolean));
  // RAD-12: the tails: still waiting past the strip's end; what the model check dropped; marked seen and not on the strip
  const dropped = radarList("dropped").filter(o => !shown.has(o.did)).map(o => ({...o, faded: "dropped"})).filter(hit);
  const seen = allDismissed().filter(o => hit(o) && !fadedIds.has(o.did)).map(o => ({...o, faded: "seen"}));
  const later = radarList("later").map(o => ({...o, faded: "later"})).filter(hit);
  const others = radarList("others").map(o => ({...o, inOthers: true})).filter(hit);  // RAD-12: reviews someone else is on
  // REC-7a: a live session has it: working (or nothing pending) is "In work"; idle and waiting for a person, or for a
  // build, tests, a deploy, it waits apart, so "in work" never stands for "waits for someone"
  const inWork = radarList("work").map(o => ({...o, inWork: true, waitOn: rsWaitOn(o)})).filter(hit);
  const work = inWork.filter(o => !o.waitOn), people = inWork.filter(o => o.waitOn === "person"), builds = inWork.filter(o => o.waitOn === "build");
  const tails = [["work", t("rsWorkTail"), work], ["people", t("rsPeopleTail"), people], ["build", t("rsBuildTail"), builds], ["others", t("rsOthersTail"), others], ["later", t("rsLaterTail"), later], ["long", t("rsLong"), olds], ["dropped", t("rsDropped"), dropped], ["seen", t("rsSeenTail"), seen]].filter(([k, , xs]) => xs.length && rsHasTail(k));  // RAD-21: a removed built-in is not drawn
  const lists = rsLists(hit, how, q);  // RAD-20: the lists; the search counts their hits too
  SEARCH.inbox = needs.length + (q ? tails.reduce((n, [, , xs]) => n + xs.length, 0) + lists.n : 0);
  $("rsTails").replaceChildren(...rsUnder(tails, lists, how, q).filter(Boolean));
  const errs = [CFGPROB.length && t("cfgProblems", CFGPROB.map(p => (p.path ? p.path + ": " : "") + p.problem).join("; ")),
    PRS && PRS.errors.length && PRS.errors.join("; "), MAIL && MAIL.errors.length && MAIL.errors.join("; "),
    CAL && CAL.errors && CAL.errors.length && CAL.errors.join("; "),
    ...feedsOn().map(([, f]) => f.errors.length && f.errors.join("; "))].filter(Boolean);
  const checkedAt = !inactive && !unread && !failed && !errs.length ? Math.min(...sources.map(s => s.ts)) : 0;
  const at = new Date(checkedAt * 1000), today = at.toDateString() === new Date().toDateString();  // the time, and the day only when not today
  const checked = checkedAt ? t("rsCheckedAt", at.toLocaleString(LANG, {...(today ? {} : {month: "short", day: "numeric"}), hour: "2-digit", minute: "2-digit"})) : "";
  const status = failed ? t("rsSourceError") : checked;
  $("ibTs").textContent = errs.length ? errs.join(" · ") : status;
  $("ibTs").title = errs.length ? errs.join("\n") : status;  // the line is cut to fit: the whole error on hover
  $("lNeeds").closest(".colinbox").classList.toggle("pv-on", !!PREVIEW);
  if (PV_HL) pvHighlight(PV_HL);
  if (errs.length) $("ibTs").append(" ", el("button", {class: "cc-btn", text: t("ccAsk"), title: t("ccErrTip"), onclick: () => ccLaunch(t("ccFixErr"), t("ccCtxErr", errs.join(" · ")))}));
  refocus(); keepMenu();
}

// REC-3, REC-4: open history in place. Navigation and resume are separate actions.
const RC_OPEN = new Set();
const RC_DAYS = new Set();  // what was opened or folded by hand in an entry's steps: "<sid>|<the day's start>" and "…|more"
const RC_FEW = 8;
// #613: an opened recap's earlier steps, asked for once per change of the recap (its time and number of steps)
const RC_STEPS = new Map();
function recapEarlier(x, redraw) {
  const key = x.at + ":" + x.n_earlier, have = RC_STEPS.get(x.sid);
  if (have && have.key === key) return have.steps;
  if (!have || have.key !== key) {
    RC_STEPS.set(x.sid, {key, steps: have?.steps || null});
    api("/api/recap_steps", {sid: x.sid}).then(r => { RC_STEPS.set(x.sid, {key, steps: r.earlier || []}); redraw(); }).catch(() => RC_STEPS.delete(x.sid));
  }
  return have?.steps || null;
}
// REC-4: an entry's earlier steps by day: a few are all shown; of more, the latest day's few, the rest behind a line
function recapSteps(x, hm, now, redraw) {
  const days = [];
  for (const y of x.earlier) {
    let k = 0; while (k < RS_DAYS && y.at < rsDayStart(k, now)) k++;  // #594: at most a year back
    if (!days.length || days[days.length - 1].k !== k) days.push({k, steps: []});
    days[days.length - 1].steps.push(y);
  }
  const few = x.earlier.length <= RC_FEW;
  const fold = (key, open, text, n) => el("button", {class: "rc-fold", "aria-expanded": String(open),
    onclick: ev => { ev.stopPropagation(); if (RC_DAYS.has(key)) RC_DAYS.delete(key); else RC_DAYS.add(key); redraw(); }},
    el("span", {class: "rc-ar chev" + (open ? " down" : "")}), text, n ? el("span", {class: "n", text: n}) : null);
  return el("div", {class: "rc-earlier"}, ...days.flatMap((d, i) => {
    const key = x.sid + "|" + rsDayStart(d.k, now), open = (few || !i) !== RC_DAYS.has(key), all = few || i > 0 || RC_DAYS.has(key + "|more");
    const rest = d.steps.length - RC_FEW;
    return [i || d.k ? fold(key, open, rsDay(d.k, now), d.steps.length) : null,
      ...(open || (!i && !d.k) ? (all ? d.steps : d.steps.slice(0, RC_FEW)).map(y => el("div", {class: "rc-e", title: hm(y.at) + " " + y.done},
        el("span", {class: "rc-at", text: hm(y.at)}), el("span", {class: "rc-d", text: y.done}))) : []),
      open && !few && !i && rest > 0 ? fold(key + "|more", all, (all ? "−" : "+") + rest) : null].filter(Boolean);
  }));
}
// REC-10 (#605): the feed is history, not an inbox: no read state, no count; a change orders it (its change time)
const recapStamp = x => x.changed || x.at;
try { localStorage.removeItem("mc.rcRead"); } catch (_) {}  // the read state an older board kept
function renderRecaps(all, live) {
  const box = $("lRecaps"), w = qWords(), now = Date.now() / 1000;
  const byId = new Map(live.map(s => [s.entry.id, s]));
  const said = x => qHit([x.name, x.task, x.done, x.next].join(" ")) || (MATCH.q === w.join(" ") && MATCH.recaps.has(x.sid));  // #613
  const matches = w.length ? all.filter(x => (byId.has(x.sid) && sessHit(byId.get(x.sid))) || said(x)) : all;
  const items = [...matches].sort((a, b) => recapStamp(b) - recapStamp(a));
  const front = live.find(s => s.tty && s.tty === FRONT.tty)?.entry.id, mark = FRONT.front ? " front" : " front bg";
  const active = x => {
    const s = byId.get(x.sid);
    return !!s && !s.label?.snoozed && recapFresh(s, x);  // M-0g (#627 F)
  };
  const sig = JSON.stringify([LANG, w, all.length, front, mark, Math.floor(now / 60),
    items.map(x => [x.sid, x.at, x.live, byId.get(x.sid)?.name, active(x), RC_OPEN.has(x.sid), x.n_earlier, !!RC_STEPS.get(x.sid)?.steps])]);
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  const redraw = () => { box.dataset.sig = ""; renderRecaps(all, live); };
  const empty = !all.length;
  setPanelCount("recaps", 0);  // REC-10 (#605): nothing to read off: no badge
  $("nRecaps").textContent = items.length;
  if (!items.length) return box.replaceChildren(el("div", {class: "empty", text: t(empty ? "rcEmpty" : "nothingFound")}));
  const hm = at => new Date(at * 1000).toLocaleTimeString(LANG, {hour: "2-digit", minute: "2-digit"});
  const refocus = holdFocus();
  box.replaceChildren(...items.map(x => {
    const s = byId.get(x.sid), open = RC_OPEN.has(x.sid), n = x.n_earlier || 0;
    const steps = open && n ? recapEarlier(x, redraw) : null;  // #613: asked for when opened
    const name = sesName(s || x), title = sesTitle(s ? {...s, task: x.task} : x);  // S-22 (#628): the headline
    const next = x.waits !== "none" && x.next && x.next !== x.done && x.next !== title && active(x) ? x.next : "";
    const ask = next && x.waits === "user";
    const toggle = () => {
      if (open) RC_OPEN.delete(x.sid);
      else RC_OPEN.add(x.sid);
      redraw();
    };
    const go = () => {
      if (s) goTo(s);
      else openSession({sid: x.sid, live: false, name: x.name});
    };
    const more = el("button", {class: "rc-more", "aria-expanded": String(open), onclick: toggle, title: title},
      el("span", {class: "rc-top"}, el("span", {class: "chev" + (open ? " down" : "")}),
        el("span", {class: "rc-name rcTask", text: title}), el("span", {class: "rc-age", text: ago(now - recapStamp(x))})),
      x.done && x.done !== title ? el("span", {class: "rc-l rcDone", text: x.done}) : null,
      next ? el("span", {class: "rc-l rcNext" + (ask ? " rc-ask" : ""), text: (ask ? "" : "→ ") + next}) : null);
    return el("div", {class: "rc-item" + (open ? " open" : "") + (x.live ? "" : " gone") + (x.sid === front ? mark : ""),
      "data-sid": x.sid, "data-mk": "rc:" + x.sid},
      more, open ? el("div", {class: "rc-actions"}, el("span", {text: name, title: name}),
        el("button", {text: t(s ? "goTo" : "resume"), onclick: go})) : null,
      open && n ? el("div", {class: "rc-history", text: t("rcHistory", n)}) : null,
      steps ? recapSteps({...x, earlier: steps}, hm, now, redraw) : null);
  }));
  refocus();
}

// Mirror the hovered or focused session across the two lists without moving either scroll position.
for (const [from, to] of [["lSess", "lRecaps"], ["lRecaps", "lSess"]]) {
  const highlight = e => {
    const row = e.target.closest("[data-sid]");
    if (!row || row.contains(e.relatedTarget)) return;
    const other = $(to).querySelector('[data-sid="' + CSS.escape(row.dataset.sid) + '"]');
    other?.classList.toggle("rc-peer", e.type === "mouseover" || e.type === "focusin");
  };
  for (const event of ["mouseover", "mouseout", "focusin", "focusout"]) $(from).addEventListener(event, highlight);
}
