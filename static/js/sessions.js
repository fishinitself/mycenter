import Assignments from "./state/assignments.js";
import {AGENT_NAMES, LANG, agentWords, t} from "./i18n.js";
import {CFG} from "./cfg.js";
import {$, COLORS, ago, api, askText, carriedTree, chipMenu, closeChipMenu, colorOf, dotsBtn, el, gi, icon, keyUrl, md,
  menuRow, prLabel, prName, recapFresh, renameBtn, sesKey, sesName, sesParts, sesTitle, sinceOf, toast,
  tsSec} from "./util.js";
import {objTree, sumLine} from "./chips.js";
import {mapSetFocus} from "./map.js";
import {askDone, assignWord, prNewSession, renderPrs} from "./inbox.js";
import {FRONT, LAST, NODES, VIEW, loadArchive, paceKick, pickView, refresh} from "./board.js";
import {LIVE_IDS, renderArchive} from "./settings.js";
import {handOver, openClose, openCreate, openPicker, otherAgent, searchDone} from "./dialogs.js";
// ---- session properties ----
function modelShort(m) { return (m || "").replace(/^claude-/, "").replace(/-(\d+)-(\d+)$/, " $1.$2").replace(/-(\d+)$/, " $1"); }
function ctxWindow(m) {
  const w = CFG.context_window || {}; let best = null;
  for (const k of Object.keys(w)) if (k !== "default" && (m || "").startsWith(k) && (!best || k.length > best.length)) best = k;
  return (best ? w[best] : w.default) || 1000000;
}
function fmtTok(n) { return n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : Math.round(n / 1000) + "k"; }
function ctxBar(e) {
  if (!e.ctx) return null;
  const win = ctxWindow(e.model), pct = Math.min(100, Math.round(e.ctx / win * 100));
  const col = pct >= 70 ? "var(--me)" : pct >= 40 ? "#d4a514" : "var(--done)";
  return el("span", {class: "ctx", title: t("ctxTip", e.ctx.toLocaleString(LANG), win.toLocaleString(LANG))},
    el("span", {class: "ctxbar"}, el("span", {style: `width:${pct}%;background:${col}`})), ` ${pct}% · ${fmtTok(e.ctx)}`);
}
// what is queued for the session, as the card shows it: not /color, which only changes the look (the card and the tab
// already have the color) and waits for the first answer of a new session; the properties window lists everything
const queued = s => (s.pending || []).filter(c => !/^\/color\b/.test(c));
// S-22 (#628, #627 A): a card's name is the headline's name (sesParts), its tip the whole headline; no view's own rule
function nameEl(x, tip = true) {
  const p = sesParts(x);
  return el("span", {class: "name", title: tip ? sesTitle(x) : null, text: p.name || t("noName")});
}
// CARD-3: the facts that need the user, as marks in the head's line, each named in its tooltip: a context half full or
// more, quiet (M-11), snoozed until, commands queued for the session, background tasks (forgotten after 3 hours)
// S-15: tasks that did not reach the session before it went away: a mark on its card, and for each one send (into it
// if it lives, else it is resumed with it), copy (to give it to another session) or drop
function strandMark(sid, list) {
  const short = x => x.text.replace(/\s+/g, " ").slice(0, 60) + (x.text.length > 60 ? "…" : "");
  const act = (x, a) => api("/api/stranded", {sid, id: x.id, text: x.text, act: a}).then(r => {
    if (a === "send") askDone(r, [], sid); else toast(t("strandDropped"));
    refresh(); loadArchive();
  }).catch(e => toast(e.message));
  return el("button", {class: "al al-strand", title: t("strandTip") + "\n" + list.map(short).join("\n"), onclick: ev => {
    ev.stopPropagation();
    chipMenu(ev.currentTarget, [{head: t("strandHead")}, ...list.flatMap(x => [
      [t("strandSend", short(x)), () => act(x, "send")],
      [t("strandCopy"), () => navigator.clipboard.writeText(x.text).then(() => toast(t("strandCopied")))],
      [t("strandDrop"), () => act(x, "drop")], "-"])].slice(0, -1));
  }}, icon("alert"), String(list.length));
}
// ASG-9 (#697): the card lists its session's assignments of the last day (as the server sends them), newest first: what
// each is about and what became of it; a mark with their count, its menu the list
function asgMark(sid) {
  const list = Assignments.forSession(sid);  // ASG-21
  if (!list.length) return null;
  return el("span", {class: "al al-asg", role: "button", tabindex: "0", title: t("asgHead"), onclick: ev => {
    ev.stopPropagation();
    chipMenu(ev.currentTarget, [{head: t("asgHead")}, ...list.map(a => [el("span", {class: "wm-i"},
      el("span", {class: "wm-n", text: new Date(a.at * 1000).toLocaleTimeString(LANG, {hour: "2-digit", minute: "2-digit"}) + " · " + (a.title || t("task"))}),
      el("span", {class: "wm-q", text: assignWord(a)})), () => {}])]);
  }}, icon("hand"), String(list.length));
}
function alertMarks(s) {
  const m = [], e = s.entry || {}, pct = e.ctx ? Math.min(100, Math.round(e.ctx / ctxWindow(e.model) * 100)) : null;
  if (pct >= 50) m.push(el("span", {class: "al al-ctx" + (pct >= 70 ? " hot" : ""), title: t("ctxTip", e.ctx.toLocaleString(LANG), ctxWindow(e.model).toLocaleString(LANG))}, pct + "%"));
  if (s.quiet) m.push(el("span", {class: "al", title: t("smQuiet", s.quiet)}, icon("moon"), s.quiet + t("d")));
  if (s.snooze) m.push(el("span", {class: "al", title: t("snoozedUntil", new Date(s.snooze.until * 1000).toLocaleString(LANG, {weekday: "short", hour: "2-digit", minute: "2-digit"}))}, icon("clock")));
  if ((s.stranded || []).length) m.push(strandMark(s.entry.id, s.stranded));
  const asg = asgMark(s.entry.id);
  if (asg) m.push(asg);
  const q = queued(s);
  if (q.length) m.push(el("span", {class: "al", title: t("queuedTip") + "\n" + q.join(", ")}, gi("queue"), String(q.length)));
  if (s.bg && s.bg.length) { const old = s.bg[0].age > 3 * 3600;
    m.push(el("span", {class: "al" + (old ? " old" : ""), title: t("bgTasks", s.bg.length, ago(s.bg[0].age)) + (old ? t("forgotten") : "") + "\n" + s.bg.map(b => b.cmd).join("\n")}, gi("gear"), String(s.bg.length))); }
  return m.length ? el("span", {class: "alerts"}, ...m) : null;
}
// CARD-5: the question or the result, from Claude's words: the recap when it is newer than the last text, else for a
// question the last paragraph that ends with "?", else the last paragraph. The text ends with it, and the paragraphs
// before it come along: "Now" shows its end in the view's lines, so a bigger view shows more of what led to it
// CARD-5: a result reads from its start (the result first: the recap, else the last text's first paragraph); a
// question from its end (the question last)
const nowFromStart = (e, lane) => lane !== "me";
function nowText(e, lane) {
  const paras = (e.last_text || "").split(/\n\s*\n/).map(p => p.trim()).filter(Boolean);
  if (e.away && tsSec(e.away_ts) >= tsSec(e.last_text_ts) - 600)
    return lane === "me" ? [...paras, e.away.trim()].join("\n\n") : [e.away.trim(), ...paras].join("\n\n");  // the recap: last before a question, first in a result
  let end = paras.length - 1;
  if (lane === "me") { for (let i = paras.length - 1; i >= 0; i--) if (/\?[\s*_\x60)\]]*$/.test(paras[i])) { end = i; break; } }
  return paras.slice(0, end + 1).join("\n\n");
}
// CARD-4: "Now" follows the session's turn: busy, the step that runs (the tool and what it runs on); a permission,
// the tool and its input it waits for; else Claude's question or result (CARD-5), cut to the view's lines
function nowBlock(s, lines, lastPara) {  // lastPara: only Claude's last paragraph (a question under a recap, REC-5)
  const e = s.entry || {}, l = s.label || {}, style = `--lines:${lines}`;
  const what = (tool, inp) => [el("b", {text: tool || ""}), inp ? el("code", {class: "now-in", text: inp, title: inp}) : null];
  if (s.lane === "busy") {  // the step at the bottom, what Claude wrote before it above, as far as the lines go
    const sp = el("span", {class: "spin"}, gi("activeOnly"));  // #529: drawn, it turns sp.style.setProperty("--phase", phase(1200));
    // Claude's words from before the last prompt are an earlier turn's: not shown under "You" (CARD-4)
    const fresh = !e.last_prompt_ts || tsSec(e.last_text_ts) >= tsSec(e.last_prompt_ts);
    const before = fresh ? (e.last_text || "").replace(/<\/?[a-z][\w-]*(\s[^<>]*)?>/gi, "").trim() : "";
    // the words above the step as far as the card has room (the step stays at the bottom, the words are cut above it)
    return el("div", {class: "now md busy", style}, el("div", {class: "now-body"}, before ? md(before.length > 3000 ? "…" + before.slice(-3000) : before) : null,
      el("div", {class: "now-step"}, sp, " ", ...what(e.pending_tool || agentWords(t("lbl_working"), s.agent), e.pending_input))));
  }
  if (l.code === "permission") return el("div", {class: "now me", style}, el("span", {class: "now-k", text: t("nowPermission") + " "}), ...what(e.pending_tool || l.arg, e.pending_input));
  let txt = (nowText(e, s.lane) || e.last_prompt || "").replace(/<\/?[a-z][\w-]*(\s[^<>]*)?>/gi, "").trim();
  if (lastPara) txt = txt.split(/\n\s*\n/).filter(p => p.trim()).pop() || txt;
  // a result from its start, as far as the card has room; a question at the bottom, what came before above it
  const head = nowFromStart(e, s.lane);
  return el("div", {class: "now md" + (s.lane === "me" ? " me" : "") + (head ? " head" : ""), style},  // #281: the card shows it; no tooltip
    el("div", {class: "now-body"}, md(txt.length > 3000 ? (head ? txt.slice(0, 3000) + "…" : "…" + txt.slice(-3000)) : txt)));
}
// CARD-6: a reply to a session, on demand: a one-line box from the card's menu, or from the ↵ in the head of a card
// whose session waits for me; Enter sends it the way "Ask Claude" goes
function replyTo(s) {
  const e = s.entry || {};
  askText(t("replyTo", sesName(s)), "", text => api("/api/reply", {sid: e.id, text}).then(r => {
    Assignments.mine(r, sesName(s) || t("session"));  // ASG-6, ASG-21
    if (r.result === "in_app") return askInApp(r);
    toast(r.result === "queued" ? t(s.lane === "busy" ? "askBusyFor" : "askQueuedFor", sesName(s) || t("session")) : t("saved"));
  }));
}
function propsLine(s, name) {
  const e = s.entry || {}, bits = [el("span", {text: s.short})];
  if (e.ai_title && e.ai_title !== name) bits.push(el("span", {text: e.ai_title}));
  if (e.model) bits.push(el("span", {text: modelShort(e.model) + (e.effort ? " · " + e.effort : "")}));
  bits.push(ctxBar(e));
  if (e.perm_mode && e.perm_mode !== "default") bits.push(el("span", {text: e.perm_mode}));
  if (e.started_ts) bits.push(el("span", {text: ago(Date.now() / 1000 - tsSec(e.started_ts)), title: t("ageTip")}));
  if (e.n_prompts) bits.push(el("span", {text: e.n_prompts + " " + t("prompts")}));
  if (e.version) bits.push(el("span", {text: "v" + e.version, title: t("versionTip")}));
  if (s.snooze) bits.push(el("span", {class: "warn"}, icon("moon"), " ", t("snoozedUntil", new Date(s.snooze.until * 1000).toLocaleString(LANG, {weekday: "short", hour: "2-digit", minute: "2-digit"}))));
  if (queued(s).length) bits.push(el("span", {class: "warn", title: t("queuedTip")}, icon("clock"), " " + queued(s).join(", ")));
  return el("div", {class: "props"}, bits.filter(Boolean).flatMap((b, i) => i ? [el("span", {class: "sep", text: "·"}), b] : [b]));
}
// AG-3: what the session's agent allows on its host (CX-7), as the server says (caps); the page never decides it by the tab
const canDo = (s, c) => !s.caps || s.caps.includes(c);
// S-12: what removing a place would lose, as the server names it
const placeLostText = ls => ls.map(l => l.repo ? t("plLost", l.repo, l.changes, l.commits) : t("plFiles", l.n_files, l.files.join(", "))).join(" · ");
// S-12 (#493): Remove the place, from a closed session's card: the same call and the same guard as Settings' list
// (a live session in it refuses; work that would be lost is shown first, and a second click removes anyway)
function placeRemoveBtn(path, done) {
  const lost = el("div", {class: "meta pl-lost"});
  const b = el("button", {class: "mini-btn pl-rm", text: t("plRemove"), title: path, onclick: async ev => {
    ev.stopPropagation(); b.disabled = true;
    try {
      const r = await api("/api/places/remove", {path, confirm: b.dataset.confirm === "1"});
      if (r.lost) { lost.textContent = placeLostText(r.lost); b.textContent = t("plRemoveAnyway"); b.classList.add("danger"); b.dataset.confirm = "1"; }
      else { toast(t("plRemoved", path.split("/").filter(Boolean).pop())); if (done) done(); }
    } catch (x) { toast(x.message); }
    b.disabled = false;
  }});
  return el("div", {class: "pl-card"}, b, lost);
}
let PROPS = null;
function openProps(s) {
  PROPS = s; const e = s.entry || {};
  $("dProps").classList.toggle("noterm", !canDo(s, "model"));  // model, effort, compact: the agent's, on its host
  $("dProps").querySelector(".s-app .apptag").replaceChildren(icon("app"));
  $("pTitle").textContent = sesName(s);
  $("pTask").value = (s.linked || []).join(" "); $("pNote").value = "";  // #653: the task it is linked to, its notes
  $("pNotes").replaceChildren(...(e.notes || []).map(n => el("div", {text: n.text})));
  $("pModel").replaceChildren(el("option", {value: "", text: t("keepNow", modelShort(e.model) || "?")}), ...(CFG.models || []).map(m => el("option", {value: m, text: m})));
  $("pEffort").replaceChildren(el("option", {value: "", text: t("keepNow", e.effort || t("byDefault"))}), ...(CFG.efforts || []).map(m => el("option", {value: m, text: m})));
  const info = [[t("infoModel"), e.model], ["effort", e.effort || t("byDefault")], [t("infoCtx"), e.ctx ? t("ofN", e.ctx.toLocaleString(LANG), ctxWindow(e.model).toLocaleString(LANG)) : "—"],
    [t("infoMode"), e.perm_mode], [t("infoStarted"), e.started_ts && new Date(e.started_ts).toLocaleString(LANG)], [t("infoPrompts"), e.n_prompts],
    ["Claude Code", e.version], [t("infoDir"), e.cwd], [t("infoBranch"), e.branch], ["session id", e.id]];
  $("pInfo").replaceChildren(...info.filter(([, v]) => v).flatMap(([k, v]) => [el("dt", {text: k}), el("dd", {text: String(v)})]));
  $("pPending").textContent = s.pending && s.pending.length ? t("inQueue", s.pending.join(", ")) : "";
  $("pPendingClear").style.display = s.pending && s.pending.length ? "" : "none";
  $("pBusy").textContent = s.lane === "busy" ? t("busyApply") : "";
  $("dProps").showModal();
}
// #653: where to see a session, the one place the menu depends on the view: on the Board the map and unfold/fold;
// on the map the Board (its card unfolded) and the focus. Never "show here" in the view it is opened in
function whereItems(sid) {
  if (VIEW === "map") return [[t("cmOnBoard"), () => showOnBoard(sid)], [t("mapFocusOn"), () => mapSetFocus("s:" + sid)]];
  return [[t("cmOnMap"), () => showOnMap(sid)], [t(OPEN.has(sid) ? "cmFold" : "cmUnfold"), () => toggle(sid)]];
}
function showOnMap(sid) { if (VIEW !== "map") pickView("map"); mapSetFocus("s:" + sid); }
function showOnBoard(sid) {
  if (VIEW !== "board") pickView("board");
  if (!OPEN.has(sid)) toggle(sid);
  setTimeout(() => { const c = document.querySelector(`[data-sid="${CSS.escape(sid)}"]`); if (c) c.scrollIntoView({block: "nearest"}); }, 0);
}
// CARD-15: a card's menu: what the user does often with a session; the properties window keeps the rest
function cardMenu(s, anchor) {
  const e = s.entry || {}, sid = e.id;
  const can = c => canDo(s, c);
  const done = msg => () => { toast(t(msg)); refresh(); };
  const snooze = k => () => api("/api/snooze", {sid, until: k === "off" ? null : snoozeUntil(k)}).then(done("saved")).catch(x => toast(x.message));
  const colors = el("div", {class: "cm-colors"}, ...(CFG.colors || []).map(c => el("button", {class: "sw" + (c === e.color ? " on" : ""), title: c,
    style: "background:" + (COLORS[c] || c), onclick: ev => { ev.stopPropagation(); closeChipMenu(); api("/api/props", {sid, color: c}).then(done("saved")).catch(x => toast(x.message)); }})));
  const agent = AGENT_NAMES[s.agent] || "Claude";  // AG-1: the session's agent
  const hm = new Date((s.snooze || {}).until * 1000).toLocaleString(LANG, {hour: "2-digit", minute: "2-digit"});
  chipMenu(anchor, [  // no head: the menu is opened from the card that names the session
    // the agent: open (what a click does, CARD-14), reply, its links on the map, fold
    [s.orphan ? t("resumeToAnswer") : t("cmOpen", agent), () => goTo(s)],
    can("send") || can("send_later") ? [t("cmReply", agent), () => replyTo(s)] : null,
    otherAgent(s.agent) ? [t("handTo", AGENT_NAMES[otherAgent(s.agent)]), () => handOver(s, otherAgent(s.agent))] : null,  // AG-8
    ...whereItems(sid),  // #653: where to see it: the other view, and what this view does with it
    "-",  // the card: its name and color here; its task, note, model in Properties (#653)
    can("rename") ? [t("cmRename"), () => askText(t("newName"), s.name || "", n => api("/api/props", {sid, name: n}).then(done("renamed")))] : null,
    can("color") ? colors : null,
    [t("cmProps"), () => openProps(s)],
    "-",  // out of sight: snooze in one line (M-9), close
    s.snooze ? menuRow(t("snoozedUntil", hm), [[t("cmWake"), snooze("off")]])
      : menuRow(t("cmSnooze"), [[t("cmSnooze1h"), snooze("1h")], [t("cmSnooze3h"), snooze("3h")], [t("cmSnoozeTomorrow"), snooze("tomorrow")]]),
    s.lane !== "busy" && (can("close") || can("leave")) ? [t("cmClose"), () => openClose(s)] : null]);
}
function snoozeUntil(kind) {
  const d = new Date();
  if (kind === "1h") return Date.now() / 1000 + 3600;
  if (kind === "3h") return Date.now() / 1000 + 3 * 3600;
  if (kind === "tomorrow") { d.setDate(d.getDate() + (d.getDay() === 5 ? 3 : d.getDay() === 6 ? 2 : 1)); d.setHours(10, 0, 0, 0); return d / 1000; }
  return null;
}
async function applyProps() {
  const s = PROPS, e = s.entry, body = {sid: e.id};
  if ($("pModel").value) body.model = $("pModel").value;
  if ($("pEffort").value) body.effort = $("pEffort").value;
  try {
    const jobs = [];
    if (Object.keys(body).length > 1) jobs.push(api("/api/props", body));
    // #653: the task: the keys typed are linked, the ones taken out unlinked; a note typed is added
    const was = s.linked || [], now = $("pTask").value.toUpperCase().split(/[\s,]+/).filter(Boolean);
    for (const k of now) if (!was.includes(k)) jobs.push(api("/api/link", {sid: e.id, key: k}));
    for (const k of was) if (!now.includes(k)) jobs.push(api("/api/link", {sid: e.id, key: k, on: false}));
    if ($("pNote").value.trim()) jobs.push(api("/api/note", {sid: e.id, text: $("pNote").value}));
    await Promise.all(jobs);
    $("dProps").close(); toast(jobs.length ? (s.lane === "busy" ? t("savedLater") : t("saved")) : t("nothingChanged"));
    setTimeout(refresh, 800);
  } catch (x) { toast(x.message); }
}
function textBlock(label, txt, cls = "") {
  if (!txt) return null;
  txt = txt.replace(/<\/?[a-z][\w-]*(\s[^<>]*)?>/gi, "").trim();  // wrapper tags like <pasted_content id=…>
  const t = txt.length > 4000 ? "…" + txt.slice(-4000) : txt;
  return el("div", {class: "text md " + cls}, el("span", {class: "lbl", text: label}), md(t));
}
function fmtSince(sec, precise) {
  if (precise && sec < 3600) { const m = Math.floor(sec / 60), x = Math.floor(sec % 60); return (m ? m + " " + t("min") + " " : "") + x + " " + t("s"); }
  return ago(sec);
}
// a span whose text the 1-second ticker keeps current
function since(ts, prefix = "", suffix = "", precise = false) {
  const sp = el("span", {class: "state"});
  sp.dataset.since = ts; sp.dataset.prefix = prefix; sp.dataset.suffix = suffix; if (precise) sp.dataset.precise = 1;
  sp.textContent = prefix + fmtSince(Date.now() / 1000 - ts, precise) + suffix;
  if (prefix) sp.title = prefix.replace(/ · $/, "");  // the full state when it is cut
  return sp;
}
// CARD-42 (#484): a Board row that waits for me stands out more the longer it waits: from 10 minutes, then from an hour
const WAIT_STEPS = [600, 3600];
const waitStep = sec => String(WAIT_STEPS.filter(x => sec >= x).length);
function tickSince() {  // every second: the times shown, and a waiting row's step
  setInterval(() => document.querySelectorAll("[data-since]").forEach(sp => {
    const sec = Date.now() / 1000 - +sp.dataset.since;
    sp.textContent = sp.dataset.prefix + fmtSince(sec, !!sp.dataset.precise) + sp.dataset.suffix;
    const row = sp.closest(".card.v-board.lane-me");  // the step follows the time, not only a new state of the row
    if (row && row.dataset.wait !== waitStep(sec)) row.dataset.wait = waitStep(sec);
  }), 1000);
}

// expanded cards survive refreshes and reloads; only the user folds them (CARD-19): a session that moves on does not
let OPEN = new Set();
function setOpen(x) { OPEN = x; }
try { OPEN = new Set(JSON.parse(localStorage.getItem("mc.open") || "[]")); localStorage.removeItem("mc.openedAt"); } catch (_) {}
function saveOpen() {
  try { localStorage.setItem("mc.open", JSON.stringify([...OPEN])); } catch (_) {}
}
// what stays open: folds ("grp:") and archive cards ("a:") as they are, live cards while their session is live
function keepOpen(open, liveIds) { return new Set([...open].filter(k => k.includes(":") || liveIds.has(k))); }
function collapseAll() {
  OPEN = new Set([...OPEN].filter(k => k.startsWith("grp:"))); CHAINS = new Set(); cardResize();
  try { localStorage.setItem("mc.chains", "[]"); } catch (_) {}
  saveOpen(); NODES.clear(); refresh.local = true; refresh().finally(() => refresh.local = false); renderArchive(); renderPrs();
}
// CARD-17: an open card grows no taller than it opened while its session writes on: a longer answer scrolls inside the
// card, it does not push the cards below; a shorter one makes the card shorter, so it never stands half empty. The
// height is taken again on the user's action: opening or folding it, a node or a chain graph in it, another view, a
// wider or narrower window
const CARD_H = new Map();
function cardResize(id) { if (id) CARD_H.delete(id); else CARD_H.clear(); }
function cardHeights(box) {
  const open = new Set();
  for (const c of box.querySelectorAll(":scope > .card.open[data-sid]")) {
    const id = c.dataset.sid;
    open.add(id);
    if (!CARD_H.has(id)) { c.style.maxHeight = ""; CARD_H.set(id, c.offsetHeight); }
    const h = CARD_H.get(id) + "px";
    if (c.style.maxHeight !== h) c.style.maxHeight = h;
  }
  for (const id of [...CARD_H.keys()]) if (!open.has(id)) CARD_H.delete(id);
}
function wireResize() { addEventListener("resize", () => cardResize()); }
function toggle(id) {
  cardResize(id);
  // an open chain graph also keeps a card wide, so collapsing closes the card's graphs too
  if (OPEN.has(id) || chainOpen(id)) {
    OPEN.delete(id);
    for (const k of [...CHAINS]) if (k.startsWith(id + "|")) CHAINS.delete(k);
    try { localStorage.setItem("mc.chains", JSON.stringify([...CHAINS])); } catch (_) {}
  } else OPEN.add(id);
  saveOpen();
  // SPD-6: only what shows the fold: the sessions, or an archive card; the Radar does not read it
  if (String(id).startsWith("a:")) renderArchive(); else { refresh.local = true; refresh().finally(() => refresh.local = false); }
}
let CHAINS = new Set();
function setChains(x) { CHAINS = x; }
try { CHAINS = new Set(JSON.parse(localStorage.getItem("mc.chains") || "[]")); } catch (_) {}
function toggleChain(k) {
  cardResize(k.split("|")[0]);
  CHAINS.has(k) ? CHAINS.delete(k) : CHAINS.add(k);
  try { localStorage.setItem("mc.chains", JSON.stringify([...CHAINS])); } catch (_) {}
  refresh.local = true; refresh().finally(() => refresh.local = false);
}
const chainOpen = id => [...CHAINS].some(k => k.startsWith(id + "|"));
function phase(ms) { return -(Date.now() % ms) + "ms"; }
function openOwn(o) {  // {sid, live, name}: the session an issue got of its own
  const s = LAST && LAST.live.find(x => x.entry.id === o.sid);
  return s ? goTo(s) : openSession({...o, live: false});
}
// a new session for an issue of this one: the usual dialog, with a handoff from this session in its extra text, this
// session's folder offered, and the handoff a fork of this session writes put in when it comes (unless the text was edited)
async function splitKey(sid, key) {
  openPicker(); await openCreate(key);
  if (!$("dJira").open || $("jGo").dataset.key !== key) return;
  await fillHandoff(sid, key, $("jExtra"), $("jHandoff"), () => $("dJira").open && $("jGo").dataset.key === key, cwd => { if (cwd && !$("jCwd").value) $("jCwd").value = cwd; });
}
// a PR of this session: no dialog of its own, so a small one with the handoff to read and edit, then the PR's session
async function splitPr(sid, pr) {
  const label = prName(pr);
  $("spTitle").textContent = t("splitPrTitle", label); $("spText").value = ""; $("spGo").onclick = async () => {
    $("spGo").disabled = true;
    try { if (await prNewSession(pr, undefined, $("spText").value)) $("dSplit").close(); } finally { $("spGo").disabled = false; }
  };
  $("dSplit").showModal();
  await fillHandoff(sid, pr.url, $("spText"), $("spNote"), () => $("dSplit").open && $("spTitle").textContent === t("splitPrTitle", label));
}
// W-10 (#496): a closed session's whole work goes on in a new session: its recap at once, then the handoff a fork writes;
// the user reads and edits it, and the new session starts in the session's folder with it as its first message
async function handOverSession(sid, name) {
  let cwd = "";
  $("spTitle").textContent = t("handOverTitle", name); $("spText").value = ""; $("spGo").onclick = async () => {
    $("spGo").disabled = true;
    try {
      await opApi("/api/new", {place: false, cwd, name, prompt: $("spText").value}, {kind: "new", title: name});
      $("dSplit").close(); toast(openingMsg());
    } catch (x) { toast(x.message); } finally { $("spGo").disabled = false; }
  };
  $("dSplit").showModal();
  await fillHandoff(sid, "", $("spText"), $("spNote"), () => $("dSplit").open && $("spTitle").textContent === t("handOverTitle", name), c => { cwd = c || ""; });
}
// W-10 (#496): Resume and Hand over side by side, the one in front as W-10 says; Hand over only where the session's
// agent can (AG-3a: its caps; Codex's session resumes only, CX-13)
function resumeOrHand(sid, name, caps, better, resume, before) {
  const go = f => ev => { ev.stopPropagation(); if (before) before(); f(); };
  const hand = (caps || []).includes("handover") ? el("button", {class: "hand-new" + (better ? " primary" : ""), title: t("smHandoverTip"),
    onclick: go(() => handOverSession(sid, name))}, gi("handover"), " " + t("handOverNew")) : null;
  const res = el("button", {class: "resume-btn" + (hand && !better ? " primary" : ""), text: "↻ " + t("resume"), onclick: go(resume)});
  return el("div", {class: "resume-or-hand"}, ...(better ? [hand, res] : [res, hand]).filter(Boolean));
}
const handMark = () => el("span", {class: "al hand-mark", title: t("smHandoverTip")}, gi("handover"), " " + t("smHandover"));  // W-10, CARD-3
// the draft at once (the session's recap and the passages that mention the object), then the handoff a fork of the
// session writes: it replaces the draft if that is untouched, else it goes below what was written
async function fillHandoff(sid, key, box, note, still, onCwd) {
  let r;
  try { r = await api("/api/handoff", {sid, key}); } catch (x) { toast(x.message); return; }
  if (!box.value.trim()) box.value = r.draft;
  if (onCwd) onCwd(r.cwd);
  const done = j => {
    note.hidden = j.state !== "running";
    if (j.state !== "done" || box.value.includes(j.text)) return;
    box.value = box.value === r.draft ? j.text : box.value.trimEnd() + "\n\n" + j.text;
  };
  note.textContent = t("handoffWriting"); done(r);
  for (let i = 0; r.state === "running" && i < 75 && still(); i++) {
    await new Promise(z => setTimeout(z, 2000));
    try { r = {...r, ...(await api("/api/handoff/status", {sid, key}))}; } catch (_) { break; }
    if (r.state !== "running") done(r);
  }
  note.hidden = true;
}
function goTo(s) {  // s: a live session, or a session item of a PR, issue or mail
  const link = s.link || (s.app_id && "claude://code/continue?session=" + encodeURIComponent(s.app_id));  // AG-1: the agent's app opens it
  if (link) { location.href = link; return Promise.resolve(); }
  if (!s.tty && s.orphan) return openSession({sid: s.entry.id, live: false, name: s.name});  // CX-24: its terminal closed on a question: Resume
  if (!s.tty) { toast(t("noTab")); return Promise.resolve(); }
  return api("/api/focus", {tty: s.tty}).then(r => r.result !== "ok" && toast(t("tabNotFound"))).catch(x => toast(x.message));
}
// a session offered for an object (W-1): go to it when it is live, else resume it; false when the resume failed
function openSession(s) {
  if (s.live) return goTo(s).then(() => true);  // goTo resolves to false when the tab was found: that is no failure
  return opApi("/api/resume", {sid: s.sid}, {kind: "open", sid: s.sid, title: sesName(s)})
    .then(() => { toast(openingMsg()); return true; }).catch(x => { toast(x.message); return false; });
}
function openLabels() { for (const id of ["nGo", "jGo"]) { $(id).dataset.i18n = inApp() ? "openApp" : CFG.open_in === "terminal" ? "openTerminal" : CFG.open_in === "tmux" ? "openTmux" : "openIterm"; $(id).textContent = t($(id).dataset.i18n); } }
const inApp = () => CFG.open_in === "app";  // new and reopened sessions open in the Claude app
const openingMsg = () => t(inApp() ? "openingApp" : CFG.open_in === "terminal" ? "openingTerm" : CFG.open_in === "tmux" ? "openingTmux" : "opening");
async function askInApp(r) {  // the session is in the Claude app: the text goes to the clipboard, the app opens the session
  let copied = r.agent === "codex";  // CX-9: Codex's text waits in the ChatGPT app's input box: nothing to copy
  if (!copied) try { await navigator.clipboard.writeText(r.text); copied = true; } catch (_) {}
  // ASG-23 (#772): copied only once the clipboard took it; refused, the task waits on the session's card to copy again
  if (r.assignment) api("/api/assignments/copied", {id: r.assignment.id, ok: copied}).then(() => refresh()).catch(() => {});
  if (r.app_id) goTo({app_id: r.app_id});  // a reopened session: the server already asked the app to open it
  if (r.agent === "codex") return toast(t("askInCodex"));
  toast(copied ? t("askInApp") : t("askInAppNoCopy"));
}
function noteBtn(id, after) {
  return el("button", {class: "icon", title: t("note"), "aria-label": t("note"), onclick: ev => { ev.stopPropagation();
    askText(t("noteFor"), "", txt => api("/api/note", {sid: id, text: txt}).then(() => { toast(t("saved")); after && after(); })); }}, icon("note"));
}

function bgBlock(bg) {
  const old = bg[0].age > 3 * 3600;
  return el("details", {class: "bg" + (old ? " old" : "")},
    el("summary", {text: t("bgTasks", bg.length, ago(bg[0].age)) + (old ? t("forgotten") : "")}),
    ...bg.map(b => el("div", {class: "bgcmd", text: `${ago(b.age)} · ${b.cmd}`})));
}
// REC-5: a session's newest recap (the sessions feed, REC-1) on its card: what it works on, what it did, what is next.
// It is there only when the session has one; written after a turn, it is marked with its age while the session has
// gone on since (it works, or it wrote again)
let RECAPS = new Map();
function setRecaps(x) { RECAPS = x; }
const RECAP_MARK = {rcTask: "aim", rcDone: "check", rcNext: "ask"};  // the task, done, next: a flat mark each, the word in its tip
function recapMark(k) { return el("span", {class: "rcp-m " + k, title: t(k).replace(/:$/, "")}, icon(RECAP_MARK[k])); }
function recapBlock(s, rc, taskOnly) {
  const stale = !recapFresh(s, rc);  // M-0g (#627 F)
  const line = (k, v, age) => v ? el("div", {class: "rcp-l " + k, title: t(k) + " " + v}, recapMark(k), v, age ? el("span", {class: "rcp-age", text: " · " + age}) : null) : null;
  const age = stale ? ago(Date.now() / 1000 - rc.at) : "";
  return el("div", {class: "recap" + (stale ? " stale" : ""), title: stale ? t("rcpStale", age) : ""},
    line("rcTask", rc.task, age), taskOnly ? null : line("rcDone", rc.done), taskOnly ? null : line("rcNext", rc.next));
}

function boardIdentity(s, name, agent) {
  // Only owned objects, including finished work. Mentions and recap text cannot choose a task.
  const roots = [...(s.tree?.roots || []), ...(s.tree?.groups?.done || [])];
  const tasks = roots.filter(n => n.kind === "task");
  const key = sesKey(s) || undefined, task = tasks.find(n => n.ref === key);  // S-22: the session's one task
  const branch = roots.find(n => n.kind === "branch") || task?.children?.find(n => n.kind === "branch");
  const pr = branch?.children?.find(n => n.kind === "pr") || roots.find(n => n.kind === "pr");
  const parts = pr && /^https?:\/\//i.test(pr.ref) && prLabel(pr.ref).match(/^([^/]+)([#!]\d+)$/);
  const project = s.links?.repo || parts?.[1] || (s.short || "").split(/[\\/]/).filter(Boolean).pop();
  const hp = sesParts(s), title = hp.name;  // S-22 (#628): the headline's name and key; the project is in the tip
  const link = hp.key && keyUrl(hp.key);
  const issue = () => el(link ? "a" : "span", {href: link, target: link ? "_blank" : null, text: hp.key,
    title: tasks.find(n => n.ref === hp.key)?.title || hp.key});
  const pra = parts ? el("a", {href: pr.ref, target: "_blank", text: parts[2], title: pr.title || prLabel(pr.ref)}) : null;
  const identity = el("div", {class: "board-identity", title: [title, hp.key, project].filter(Boolean).join(" · ")},
    el("strong", {}, title),
    el("span", {class: "board-context"}, hp.key ? issue() : null, hp.key ? " · " : "", pra, pra ? " · " : "", agent));
  return {identity, title, goal: hp.goal};
}

// TURN-17 (#455): a 💡 is shown, not counted: an idle session that offers a next step says so, with the offer's words
// M-0a (#616): why a session waits for me, as a detail: which permission, which pull request, list item or mail
function meWhy(l) {
  const a = l.arg || "";
  return l.code === "permission" ? (a ? t("why_perm", a) : t("why_permAny")) : l.code === "pr_waits" ? t("why_pr", a) :
    l.code === "mail_waits" ? t("why_mail", a) : l.code === "noterm" ? t("lbl_noterm") : ["q_waits", "status", "asks"].includes(l.code) ? a : "";
}
const offerOf = s => { const tm = (s.entry || {}).turn_mark; return tm && tm.mark === "💡" ? String(tm.words || "").replace(/[*`]/g, "").trim() : ""; };
// M-0, S-22 (#602): the one place a session's state becomes words and signs. The Board's row, the map's leaf and the
// card show this and nothing of their own: different views of the same state.
//   word: its state's word; words: what it offers or waits for, in its own words; icon and sign: what marks it;
//   tip: the word with those words; cls: the status's class; detail: what a row shows under its goal
function stateOf(s) {
  // M-0a (#616): the word is the status's (the lane's), the same as the map's branch and the header's count; what kind
  // of wait for me, an offer, what it waits on are details (the row's detail line, the tip, a sign), never the word
  const STATE_WORD = {me: "act_question", busy: "act_busy", wait: "act_waits_on", others: "act_waits_for", done: "act_done", snoozed: "act_snoozed"};
  const label = s.label || {}, lane = STATE_WORD[s.lane] ? s.lane : "done", word = t(STATE_WORD[lane]);
  const offer = lane === "done" ? offerOf(s) : "", waits = lane === "wait" || lane === "others";
  const why = lane === "me" && label.code !== "question" ? meWhy(label) : "";
  const words = offer || (waits ? label.arg || "" : "") || why;
  const [icon, sign] = offer ? ["bulb", "💡"] : lane === "wait" ? ["clock", "⏳"] : lane === "others" ? ["people", "👥"] : [null, ""];
  return {lane, word, words, icon, sign, tip: words ? (offer ? t("act_offer") : word) + ": " + words : word, cls: offer ? "offer" : waits ? "waits" : "",
    detail: words};
}
// CARD-37: state and detail follow the current turn independently of the identity.
function boardRow(s, name, agent, color, isFront, t0) {
  const {identity, title, goal: hg} = boardIdentity(s, name, agent);
  const raw = s.focus || name, goal = hg || "";  // S-22 (#628): the headline's goal, only when it adds to the name
  const st = stateOf(s);  // #602: the same state the map shows
  // A linked object may have changed an idle session into a wait on the page; M-0b (#581): what it waits for on its own
  const detail = st.detail || s.focus_detail;
  const key = text => text.toLowerCase().replace(/[:.]+(?=\s|$)/g, "").trim();
  const progress = detail && key(detail) !== key(goal) && key(detail) !== key(raw) ? detail : "";
  const same = !goal || key(title) === key(goal);
  const heading = same ? progress : goal;
  const row = el("div", {class: "board-row"}, togMark(s.entry.id, false), identity,
    el("strong", {class: "board-goal", text: heading, title: heading || raw}),
    progress && !same ? el("span", {class: "board-detail", text: progress, title: progress}) : null,
    el("span", {class: "board-status" + (st.cls ? " " + st.cls : ""), "data-icon": st.icon || "", title: st.tip},
      st.icon ? gi(st.icon) : null, (s.lane === "me" ? "● " : "") + st.word),
    t0 > 0 ? since(t0) : null);
  const card = sessCard(s, [row], color, isFront, "v-board");
  if (s.lane === "me") card.dataset.wait = waitStep(t0 > 0 ? Date.now() / 1000 - t0 : 0);  // CARD-42
  return card;
}

function liveCard(s) {
  const e = s.entry || {}, open = OPEN.has(e.id) || chainOpen(e.id);
  const color = colorOf(e), agent = AGENT_NAMES[s.agent] || "Claude";  // AG-5: whose words
  const t0 = sinceOf(s);  // M-0f (#627 D): the one since every view shows
  const away = e.away && tsSec(e.away_ts) >= tsSec(e.last_text_ts) - 600 ? e.away : null;
  const name = sesName(s) || t("noName");  // S-22: its one name
  const isFront = s.tty && s.tty === FRONT.tty;  // the tab that is current in iTerm2
  if (!open) return boardRow(  // CARD-39: a folded session is a Board row; open, its card
    s, name, agent, color, isFront, t0);
  const top = el("div", {class: "top"}, togMark(e.id, true),
    s.lane === "me" ? el("span", {class: "dot"}) : null,
    nameEl(s),
    s.lane === "busy" ? since(t0, "", "", true) : since(t0, stateOf(s).tip + " · "),  // #602: the state every view shows
    s.agent && s.agent !== "claude" ? el("span", {class: "agenttag", text: AGENT_NAMES[s.agent] || s.agent, title: t("agentTip_" + s.agent)}) : null,  // AG-1
    s.host === "app" ? el("span", {class: "apptag", title: t(s.agent === "codex" ? "inCodexAppTip" : "inAppTip")}, icon("app")) : null,
    alertMarks(s),
    el("span", {class: "cact"}, s.lane === "me" && (!s.caps || s.caps.some(c => c === "send" || c === "send_later")) ? el("button", {class: "icon reply-btn", text: "↵", title: t("replyTip"), onclick: ev => { ev.stopPropagation(); replyTo(s); }}) : null));
  const ct = {...s, tree: carriedTree(s)};  // CARD-11: its PRs, questions and mails are nodes of its tree
  const kids = [top, RECAPS.get(e.id) ? recapBlock(s, RECAPS.get(e.id)) : null];
  if (s.lane === "busy") {
    kids.push(nowBlock(s, 2));  // the step that runs and what it runs on (CARD-4)
    kids.push(textBlock(t("task"), e.last_prompt));
    kids.push(textBlock(agent, e.last_text, "claude"));  // AG-5: the session's agent
  } else {
    kids.push(away ? textBlock(t("whereStopped"), away) : null);
    if (e.last_text || !away) kids.push(textBlock(t("lastPrompt"), e.last_prompt));  // what the answer is to
    kids.push(textBlock(agent, e.last_text, "claude"));  // AG-5: the session's agent
  }
  if (s.bg && s.bg.length) kids.push(bgBlock(s.bg));
  kids.push(objTree(ct, new Set()));  // CARD-10
  kids.push(propsLine(s, name));  // details last: directory, model, context, age...
  return sessCard(s, kids, color, isFront, "", true);
}
function sessCard(s, kids, color, isFront, cls, open) {
  const card = el("div", {class: `card lane-${s.lane} size-S ${cls}` + (open ? " open" : "") + (s.config ? " cfg" : "") + (isFront ? (FRONT.front ? " front" : " front bg") : ""), style: "border-left-color:" + color, "data-go": 1, "data-sid": s.entry.id, title: t("cardClickTip"),
    onclick: cardClick(() => { closeChipMenu(); goTo(s); }),  // CARD-14: a click goes to the session
    oncontextmenu: cardClick(ev => { ev.preventDefault(); cardMenu(s, atPointer(ev)); })}, kids,
    dotsBtn("card-dots", b => cardMenu(s, b)));
  if (s.lane === "busy" && cls !== "v-board") { const pr = el("div", {class: "progress"}); pr.style.setProperty("--phase", phase(1800)); card.prepend(pr); }
  // AG-10 (#766): its agent did not answer: the card is the last known state, dimmed, and says so
  if (s.stale) { card.classList.add("stale"); card.title = t("staleTip", AGENT_NAMES[s.agent] || s.agent); }
  if (s.config) { card.title = t("cfgTagTip"); card.append(el("span", {class: "cfg-mark", "aria-hidden": "true"}, icon("gear"))); }  // a setup session: a big faint gear behind it
  return card;
}
// CARD-14: the fold mark is the only thing that folds and opens a card; a click on the rest goes to the session
function togMark(id, open) {
  // PANE-18 (#586): from the keyboard too: Tab reaches it, Enter or Space folds or opens it, the focus stays on it
  return el("span", {class: "tog", role: "button", tabindex: "0", "aria-expanded": String(!!open),
    "data-fold": id, title: t(open ? "collapse" : "expand"),
    onkeydown: ev => {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      ev.preventDefault(); ev.stopPropagation();
      if (ev.repeat) return;
      toggle(id);
      document.querySelector('.tog[data-fold="' + CSS.escape(id) + '"]')?.focus({preventScroll: true});  // the card is drawn anew
    },
    onclick: ev => { ev.stopPropagation(); toggle(id); }});
}
// a click on a card goes to its session, as CARD-14 says: not on a link, a button, the fold mark, a node, nor when
// the user selects text
// a menu opened where the pointer is: an anchor of no size at the click (chipMenu places the menu by its anchor)
let AT_POINTER = null;
function atPointer(ev) {
  if (!AT_POINTER) { AT_POINTER = el("span", {class: "at-pointer"}); document.body.append(AT_POINTER); }
  AT_POINTER.style.left = ev.clientX + "px"; AT_POINTER.style.top = ev.clientY + "px";
  AT_POINTER.under = ev.target;
  return AT_POINTER;
}
function cardClick(go) {  // selecting text is not a click; a link, a button and a node do their own (CARD-14)
  return ev => {
    if (ev.target.closest("a, button, .tog, .chips, .sumline, .otree, details, summary, input, select, textarea")) return;
    if (String(getSelection())) return;
    go(ev);
    if ($("q").value.trim()) setTimeout(searchDone);
  };
}
// AG-1 (#431): a closed session says its agent as a live one does (Claude's say nothing)
const archAgentTag = e => e.agent && e.agent !== "claude" ? el("span", {class: "agenttag", text: AGENT_NAMES[e.agent] || e.agent}) : null;
function archCard(e) {
  const color = colorOf(e), open = OPEN.has("a:" + e.id);
  const name = sesName(e);  // S-22
  const resume = () => openSession({sid: e.id, title: sesTitle(e, true), live: false});
  if (!open) {
    return el("div", {class: "card size-XS", style: "border-left-color:" + color, title: e.away || e.last_text || "", "data-go": 1, onclick: cardClick(resume)},
      el("div", {class: "top", style: "flex:1;min-width:0"},
        togMark("a:" + e.id, false), nameEl(e, false), archAgentTag(e), (e.stranded || []).length ? strandMark(e.id, e.stranded) : null,
        e.handover ? handMark() : null,
        el("span", {class: "meta", text: e.short}),
        sumLine({entry: e, tree: e.tree}, new Set(), "a:" + e.id),  // CARD-9: as on a live card
        el("span", {class: "state", text: ago(Date.now() / 1000 - tsSec(e.last_ts))})));
  }
  const notes = (e.notes || []).map(n => n.text).join("\n");
  return el("div", {class: "card size-S open", style: "border-left-color:" + color, "data-go": 1, onclick: cardClick(resume)},
    el("div", {class: "top"}, togMark("a:" + e.id, true),
       nameEl(e), archAgentTag(e),
       e.handover ? handMark() : null,
       el("span", {class: "state", style: "color:var(--muted)", text: ago(Date.now() / 1000 - tsSec(e.last_ts)) + " " + t("ago")}),
       el("span", {class: "cact"}, renameBtn(e.id, e.title, loadArchive),
         e.caps && !e.caps.includes("fork") ? null : el("button", {class: "icon", title: t("fork") + ": " + t("forkTip"), "aria-label": t("fork"), onclick: ev => { ev.stopPropagation();
           opApi("/api/resume", {sid: e.id, fork: true}, {kind: "fork", title: sesTitle(e, true)}).then(() => toast(t("openingFork"))).catch(x => toast(x.message)); }}, icon("copy")),
         otherAgent(e.agent) ? el("button", {class: "icon", title: t("handTo", AGENT_NAMES[otherAgent(e.agent)]), "aria-label": t("handTo", AGENT_NAMES[otherAgent(e.agent)]),
           onclick: ev => { ev.stopPropagation(); handOver({entry: e, agent: e.agent, name}, otherAgent(e.agent)); }}, icon("swap")) : null,  // AG-8
         noteBtn(e.id, loadArchive))),
    e.caps && !e.caps.includes("resume") ? null : resumeOrHand(e.id, name, e.caps, !!e.handover, resume),
    textBlock(t("note"), notes),
    textBlock(t("whereStopped"), e.away),
    textBlock(AGENT_NAMES[e.agent] || "Claude", e.last_text, "claude"),  // AG-5: each closed session says its agent (#333)
    objTree({entry: e, tree: e.tree}, new Set(), "a:" + e.id),  // CARD-10
    el("div", {class: "meta", text: e.short + " · " + e.n_prompts + " " + t("prompts")}),
    e.place ? placeRemoveBtn(e.place, loadArchive) : null);
}
// ---- slow session operations: new, open, fork, close show their steps until the session is live (or gone) ----
// The page names the operation (the request's "op"); the server records the steps it goes through (GET /api/ops); after
// the answer the page waits for the session in the live list. A new session's placeholder card stands where its card
// will come (the end of the grid); a closing session's card is dimmed with the step.
const OPS = new Map();  // id -> {id, kind: new|open|fork|close, title, sid, before, started, answered, state, steps, error}
const OP_LATE = 90e3;   // after the answer, this long without the session: say so (the terminal says why)
function opApi(path, body, o) {
  if (inApp() && o.kind !== "close") return api(path, body);  // the app opens it, and the board does not learn its id
  const id = "op" + Math.random().toString(36).slice(2, 10);
  const op = {id, ...o, before: new Set(LIVE_IDS), started: Date.now(), state: "running", steps: []};
  OPS.set(id, op); opsChanged(); opsPoll(); paceKick();  // SPD-6: 1 s while it runs
  return api(path, {...body, op: id}).then(r => {
    if (r && r.result === "gone") { OPS.delete(id); opsChanged(); return goneAsk(r.gone, o).then(restore => opApi(path, {...body, restore}, o)); }
    if (r && (r.result === "choose_dir" || r.result === "in_app" || (o.kind !== "close" && o.kind !== "open" && !r.sid && o.kind !== "fork"))) { OPS.delete(id); opsChanged(); return r; }
    if (o.kind === "close" && r && !String(r.result || "").startsWith("ok")) { OPS.delete(id); opsChanged(); return r; }  // nothing was sent: it stays
    if (r && r.sid) op.sid = r.sid;
    op.state = "waiting"; op.answered = Date.now(); opsChanged();
    return r;
  }, x => {
    if (o.kind === "close") OPS.delete(id);  // the session stays: its card comes back at once (the error is said where the call is)
    else { op.state = "failed"; op.error = x.message; }
    opsChanged(); throw x;
  });
}
// a closed session's directory is gone (a removed worktree): make it again from its clone, or an empty one, or not open it
function goneAsk(g, o) {
  return new Promise((ok, no) => {
    const d = $("dGone");
    $("gnName").textContent = o.title || "";
    $("gnPath").textContent = g.path;
    $("gnText").textContent = g.clone ? t("goneTextClone", g.clone, g.branch ? t("goneOnBranch", g.branch) : t("goneDefault")) : t("goneTextNone");
    $("gnTree").hidden = !g.clone;
    let done = false;
    const pick = v => { done = true; d.close(); ok(v); };
    $("gnTree").onclick = () => pick("worktree");
    $("gnEmpty").onclick = () => pick("empty");
    d.onclose = () => { if (!done) no(new Error(t("goneCancelled"))); };
    d.showModal();
  });
}
function opDone(op, live) {  // the session is there (new, open, fork) or gone (close)
  if (op.kind === "close") return !live.has(op.sid);
  if (op.kind === "fork") return [...live].some(x => !op.before.has(x));
  return !!op.sid && live.has(op.sid);
}
function opsCheck(live) {  // in each refresh, before the grid is drawn: what finished leaves, what took too long says so
  for (const op of OPS.values()) {
    if (op.state !== "waiting") continue;
    if (opDone(op, live)) OPS.delete(op.id);
    else if (Date.now() - op.answered > OP_LATE) { if (op.kind === "close") OPS.delete(op.id); else op.state = "late"; }  // a card never stays dimmed
  }
}
let OPS_POLL = null;
function opsPoll() {  // the server's steps, while a request runs
  if (OPS_POLL) return;
  OPS_POLL = setInterval(async () => {
    if (![...OPS.values()].some(o => o.state === "running")) { clearInterval(OPS_POLL); OPS_POLL = null; return; }
    try { const d = await api("/api/ops"); for (const o of OPS.values()) if (d[o.id]) o.steps = d[o.id].steps; } catch (_) {}
    opsPaint();
  }, 700);
}
function opsChanged() { opsPaint(); refresh.local = true; refresh().finally(() => refresh.local = false); }
const opStart = op => op.sid && LAST && LAST.starting && LAST.starting[op.sid];  // S-21: what its tab shows
const opStepText = op => {
  if (op.state === "failed") return t("opFailed", op.error || "?");
  if (op.state !== "running" && opStart(op)) return t("st_" + opStart(op).why);
  if (op.state === "late") return t("opLate", Math.round((Date.now() - op.started) / 1000));
  if (op.kind === "close") return t("opStep_closing");  // a closing session: nothing else to say until it is gone
  if (op.state === "waiting") return t("opStep_claude");
  const last = op.steps[op.steps.length - 1];
  return t("opStep_" + (last ? last.code : "start"));
};
function opNode(op) {  // the placeholder card of a new, opened or forked session
  if (!op.node) {
    op.node = el("div", {class: "card op-card", "data-op": op.id},
      el("div", {class: "op-head"}, el("span", {class: "op-spin"}), el("b", {class: "op-title"}), el("span", {class: "op-sec"}),
        el("button", {class: "icon op-x", title: t("opDismiss"), "aria-label": t("opDismiss"), onclick: () => { OPS.delete(op.id); opsChanged(); }}, gi("x"))),
      el("div", {class: "op-steps"}), el("div", {class: "op-now"}),
      // SPD-5 (#243): a failed one offers to do it again with what was given (a clone: its dialog again, the folder kept)
      el("button", {class: "mini op-go", text: t("stGo"), hidden: true, onclick: () => { const w = opStart(op); if (w) goTo({tty: w.tty}); }}),
      el("button", {class: "mini op-retry", text: t("opRetry"), hidden: true, onclick: () => { OPS.delete(op.id); opsChanged(); op.retry && op.retry(); }}));
    requestAnimationFrame(() => op.node.scrollIntoView({block: "nearest", behavior: "smooth"}));
  }
  return op.node;
}
function opsPaint() {  // the texts in place: the cards are not drawn again for this
  const closing = new Set([...OPS.values()].filter(o => o.kind === "close").map(o => o.sid));
  for (const c of document.querySelectorAll("#lSess > .card.closing")) if (!closing.has(c.dataset.sid)) {  // no longer closing: as it was
    c.classList.remove("closing"); c.querySelector(":scope > .closing-tag")?.remove();
  }
  for (const op of OPS.values()) {
    const sec = Math.round((Date.now() - op.started) / 1000) + " s", end = op.state === "failed" || op.state === "late";
    if (op.node) {
      op.node.classList.toggle("op-end", end); op.node.classList.toggle("op-bad", op.state === "failed");
      op.node.querySelector(".op-title").textContent = t("op_" + op.kind, op.title || "");
      op.node.querySelector(".op-sec").textContent = sec;
      op.node.querySelector(".op-steps").replaceChildren(...op.steps.map(s => el("span", {class: "op-step"}, gi("ok"), " " + t("opStep_" + s.code))));
      op.node.querySelector(".op-now").textContent = opStepText(op);
      op.node.querySelector(".op-retry").hidden = !(op.state === "failed" && op.retry);
      const w = op.state !== "running" && opStart(op), go = op.node.querySelector(".op-go");  // S-21: its tab waits for me
      op.node.classList.toggle("op-me", !!w && w.why !== "starting"); go.hidden = !w;
    }
    if (op.kind === "close") {  // the closing session's card: dimmed, with the step (set again after each drawing of the grid)
      const c = document.querySelector(`#lSess > .card[data-sid="${op.sid}"]`);
      if (c) {
        c.classList.add("closing");
        const tag = c.querySelector(":scope > .closing-tag") || c.appendChild(el("div", {class: "closing-tag"}));
        tag.textContent = opStepText(op) + " · " + sec; tag.title = tag.textContent;
      }
    }
  }
}
function tickOps() { setInterval(() => { if (OPS.size || document.querySelector("#lSess > .card.closing")) opsPaint(); }, 1000); }
// #756: what this script does once at the page's start, called by main.js once every module has run
function startSessions() { tickSince(); wireResize(); tickOps(); }
export {startSessions, CHAINS, OPEN, OPS, PROPS, RECAPS, applyProps, archCard, askInApp, atPointer, cardHeights, cardMenu,
  cardResize, collapseAll, goTo, inApp, keepOpen, liveCard, meWhy, nowText, opApi, opNode, openLabels, openOwn,
  openProps, openSession, openingMsg, opsCheck, opsPaint, placeLostText, queued, recapMark, resumeOrHand, saveOpen,
  setChains, setOpen, setRecaps, since, snoozeUntil, splitKey, splitPr, stateOf, toggleChain};
