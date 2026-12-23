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
// a session's name: "ABC-3159 CRS: false 409s" shows the summary
function nameEl(name, title) {  // the key is left out: it is among the card's chips, and in the tooltip
  const m = /^\[?([A-Z][A-Z0-9]*-\d+)\]?[\s:—–-]+(\S.*)$/.exec(name);
  return el("span", {class: "name", title: title === "" ? null : title || name, text: m ? m[2] : name});
}
// CARD-3: the facts that need the user, as marks in the head's line, each named in its tooltip: a context half full or
// more, quiet (M-11), snoozed until, commands queued for the session, background tasks (forgotten after 3 hours)
// S-15: tasks that did not reach the session before it went away: a mark on its card, and for each one send (into it
// if it lives, else it is resumed with it), copy (to give it to another session) or drop
function strandMark(sid, list) {
  const short = x => x.text.replace(/\s+/g, " ").slice(0, 60) + (x.text.length > 60 ? "…" : "");
  const act = (x, a) => api("/api/stranded", {sid, text: x.text, act: a}).then(r => {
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
function alertMarks(s) {
  const m = [], e = s.entry || {}, pct = e.ctx ? Math.min(100, Math.round(e.ctx / ctxWindow(e.model) * 100)) : null;
  if (pct >= 50) m.push(el("span", {class: "al al-ctx" + (pct >= 70 ? " hot" : ""), title: t("ctxTip", e.ctx.toLocaleString(LANG), ctxWindow(e.model).toLocaleString(LANG))}, pct + "%"));
  if (s.quiet) m.push(el("span", {class: "al", title: t("smQuiet", s.quiet)}, icon("moon"), s.quiet + t("d")));
  if (s.snooze) m.push(el("span", {class: "al", title: t("snoozedUntil", new Date(s.snooze.until * 1000).toLocaleString(LANG, {weekday: "short", hour: "2-digit", minute: "2-digit"}))}, icon("clock")));
  if ((s.stranded || []).length) m.push(strandMark(s.entry.id, s.stranded));
  const q = queued(s);
  if (q.length) m.push(el("span", {class: "al", title: t("queuedTip") + "\n" + q.join(", ")}, "⧗" + q.length));
  if (s.bg && s.bg.length) { const old = s.bg[0].age > 3 * 3600;
    m.push(el("span", {class: "al" + (old ? " old" : ""), title: t("bgTasks", s.bg.length, ago(s.bg[0].age)) + (old ? t("forgotten") : "") + "\n" + s.bg.map(b => b.cmd).join("\n")}, "⚙" + s.bg.length)); }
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
    const sp = el("span", {class: "spin", text: "◐"}); sp.style.setProperty("--phase", phase(1200));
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
  askText(t("replyTo", s.name || e.title || e.ai_title || ""), "", text => api("/api/reply", {sid: e.id, text}).then(r => {
    if (r.result === "in_app") return askInApp(r);
    if (r.result === "queued") askWatch(e.id, s.name || e.title || t("session"));
    toast(r.result === "queued" ? t(s.lane === "busy" ? "askBusyFor" : "askQueuedFor", s.name || e.title || t("session")) : t("saved"));
  }));
}
// CARD-34: the dialogue as a feed: the newest at the bottom; my last words and Claude's last always there (Claude's as
// "Now" says them, CARD-4, CARD-5), the turns before them above, as far as the card has room (fitFeed)
function feedTurns(e) {
  if (e.turns && e.turns.length) return e.turns;
  const t2 = [e.last_prompt && {who: "you", text: e.last_prompt, ts: e.last_prompt_ts}, e.last_text && {who: "claude", text: e.last_text, ts: e.last_text_ts}].filter(Boolean);
  return t2.sort((a, b) => tsSec(a.ts) - tsSec(b.ts));
}
const clean = x => (x || "").replace(/<\/?[a-z][\w-]*(\s[^<>]*)?>/gi, "").trim();
const plain = x => (x || "").replace(/<\/?[a-z][\w-]*(\s[^<>]*)?>/gi, "").replace(/[*_\x60#>]/g, "").replace(/\s+/g, " ").trim();
function fdItem(x, cls = "") {
  return x.who === "you" ? el("div", {class: "fd-i fd-u " + cls}, el("span", {class: "lbl", text: t("youLbl")}), plain(x.text))
    : el("div", {class: "fd-i fd-c md " + cls}, md(clean(x.text)));  // #165: Claude's words as markdown, as "Now" has them
}
function feedBlock(s, lines) {
  const e = s.entry || {}, turns = feedTurns(e), last = w => turns.map(x => x.who).lastIndexOf(w);
  const iy = last("you"), ic = last("claude"), said = ic > iy;  // Claude has spoken since my last words
  const perm = (s.label || {}).code === "permission";
  // before my last words: the turns before (and Claude's words just before mine: "prev"); after them, while Claude
  // works or when it is done, its earlier words of this turn, the newest last: the turn's live feed (#208)
  const olds = turns.filter((_, i) => i !== ic && (iy < 0 || i < iy));
  const progress = said && iy >= 0 ? turns.slice(iy + 1, ic) : [];
  const you = iy >= 0 ? el("div", {class: "you multi fd-you"}, el("span", {class: "lbl", text: t("youLbl")}), el("span", {class: "you-t", text: plain(turns[iy].text).slice(0, 1200)})) : null;
  // Claude's words before my last ones (a turn that has just begun): above "You", faded, as the terminal has them
  const prev = !said && ic >= 0 ? el("div", {class: "prev-turn fd-c md fd-prev"}, md(clean(turns[ic].text))) : null;
  const now = said || s.lane === "busy" || perm || iy < 0 ? nowBlock(s, lines) : null;
  return el("div", {class: "feed"}, el("div", {class: "fd-old"}, ...olds.map(x => fdItem(x))), prev, you,
    progress.length ? el("div", {class: "fd-old fd-turn"}, ...progress.map(x => fdItem(x))) : null, now);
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
let PROPS = null;
function openProps(s) {
  PROPS = s; const e = s.entry || {};
  $("dProps").classList.toggle("noterm", !canDo(s, "model"));  // model, effort, compact: the agent's, on its host
  $("dProps").querySelector(".s-app .apptag").replaceChildren(icon("app"));
  $("pTitle").textContent = s.name || e.title || "";
  $("pModel").replaceChildren(el("option", {value: "", text: t("keepNow", modelShort(e.model) || "?")}), ...(CFG.models || []).map(m => el("option", {value: m, text: m})));
  $("pEffort").replaceChildren(el("option", {value: "", text: t("keepNow", e.effort || t("byDefault"))}), ...(CFG.efforts || []).map(m => el("option", {value: m, text: m})));
  const info = [[t("infoModel"), e.model], ["effort", e.effort || t("byDefault")], [t("infoCtx"), e.ctx ? t("ofN", e.ctx.toLocaleString(LANG), ctxWindow(e.model).toLocaleString(LANG)) : "—"],
    [t("infoMode"), e.perm_mode], [t("infoStarted"), e.started_ts && new Date(e.started_ts).toLocaleString(LANG)], [t("infoPrompts"), e.n_prompts],
    ["Claude Code", e.version], [t("infoDir"), e.cwd], [t("infoBranch"), e.branch], ["session id", e.id]];
  $("pInfo").replaceChildren(...info.filter(([, v]) => v).flatMap(([k, v]) => [el("dt", {text: k}), el("dd", {text: String(v)})]));
  $("pPending").textContent = s.pending && s.pending.length ? t("inQueue", s.pending.join(", ")) : "";
  $("pPendingClear").style.display = s.pending && s.pending.length ? "" : "none";
  $("pBusy").textContent = s.status === "busy" ? t("busyApply") : "";
  $("dProps").showModal();
}
// CARD-15: a card's menu: what the user does often with a session; the properties window keeps the rest
function cardMenu(s, anchor) {
  const e = s.entry || {}, sid = e.id;
  const can = c => canDo(s, c);
  const done = msg => () => { toast(t(msg)); refresh(); };
  const snooze = k => () => api("/api/snooze", {sid, until: k === "off" ? null : snoozeUntil(k)}).then(done("saved")).catch(x => toast(x.message));
  const colors = el("div", {class: "cm-colors"}, ...(CFG.colors || []).map(c => el("button", {class: "sw" + (c === e.color ? " on" : ""), title: c,
    style: "background:" + (COLORS[c] || c), onclick: ev => { ev.stopPropagation(); closeChipMenu(); api("/api/props", {sid, color: c}).then(done("saved")).catch(x => toast(x.message)); }})));
  const open = OPEN.has(sid), agent = AGENT_NAMES[s.agent] || "Claude";  // AG-1: the session's agent
  const hm = new Date((s.snooze || {}).until * 1000).toLocaleString(LANG, {hour: "2-digit", minute: "2-digit"});
  chipMenu(anchor, [  // no head: the menu is opened from the card that names the session
    // the agent: open (what a click does, CARD-14), reply, its links on the map, fold
    [s.orphan ? t("resumeToAnswer") : t("cmOpen", agent), () => goTo(s)],
    can("send") || can("send_later") ? [t("cmReply", agent), () => replyTo(s)] : null,
    otherAgent(s.agent) ? [t("handTo", AGENT_NAMES[otherAgent(s.agent)]), () => handOver(s, otherAgent(s.agent))] : null,  // AG-8
    [t("cmOnMap"), () => { if (VIEW !== "map") pickView("map"); mapSetFocus("s:" + sid); }],
    VIEW !== "map" && VIEW !== "fit" ? [t(open ? "cmFold" : "cmUnfold"), () => toggle(sid)] : null,
    "-",  // the card (#145: its small edits in one line)
    menuRow(t("cmEdit"), [[t("cmNotePick"), () => askText(t("noteFor"), "", txt => api("/api/note", {sid, text: txt}).then(done("saved")))],
      can("rename") ? [t("cmRenamePick"), () => askText(t("newName"), s.name || "", n => api("/api/props", {sid, name: n}).then(done("renamed")))] : null,
      [t("cmLinkPick"), () => askText(t("linkPh"), "", k => api("/api/link", {sid, key: k}).then(done("saved")))]]),
    VIEW === "board" ? [t(s.boardPin ? "unpinBoardName" : "pinBoardName"), () => {
      if (s.boardPin) setBoardPin(sid, "");
      else askText(t("pinBoardName"), s.board_name ?? s.name, value => setBoardPin(sid, value));
    }] : null,
    can("color") ? colors : null,
    can("model") || can("compact") ? [t("cmProps"), () => openProps(s)] : null,
    "-",  // out of sight: snooze in one line (M-9), close
    s.snooze ? menuRow(t("snoozedUntil", hm), [[t("cmWake"), snooze("off")]])
      : menuRow(t("cmSnooze"), [[t("cmSnooze1h"), snooze("1h")], [t("cmSnooze3h"), snooze("3h")], [t("cmSnoozeTomorrow"), snooze("tomorrow")]]),
    s.status !== "busy" && (can("close") || can("leave")) ? [t("cmClose"), () => openClose(s)] : null]);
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
    await Promise.all(jobs);
    $("dProps").close(); toast(jobs.length ? (s.status === "busy" ? t("savedLater") : t("saved")) : t("nothingChanged"));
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
setInterval(() => document.querySelectorAll("[data-since]").forEach(sp => {
  sp.textContent = sp.dataset.prefix + fmtSince(Date.now() / 1000 - +sp.dataset.since, !!sp.dataset.precise) + sp.dataset.suffix;
}), 1000);

// expanded cards survive refreshes and reloads; only the user folds them (CARD-19): a session that moves on does not
let OPEN = new Set();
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
addEventListener("resize", () => cardResize());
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
  const label = pr.label || prRef(pr);
  $("spTitle").textContent = t("splitPrTitle", label); $("spText").value = ""; $("spGo").onclick = async () => {
    $("spGo").disabled = true;
    try { if (await prNewSession(pr, undefined, $("spText").value)) $("dSplit").close(); } finally { $("spGo").disabled = false; }
  };
  $("dSplit").showModal();
  await fillHandoff(sid, pr.url, $("spText"), $("spNote"), () => $("dSplit").open && $("spTitle").textContent === t("splitPrTitle", label));
}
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
  return opApi("/api/resume", {sid: s.sid}, {kind: "open", sid: s.sid, title: s.name || s.title})
    .then(() => { toast(openingMsg()); return true; }).catch(x => { toast(x.message); return false; });
}
function openLabels() { for (const id of ["nGo", "jGo"]) { $(id).dataset.i18n = inApp() ? "openApp" : CFG.open_in === "terminal" ? "openTerminal" : CFG.open_in === "tmux" ? "openTmux" : "openIterm"; $(id).textContent = t($(id).dataset.i18n); } }
const inApp = () => CFG.open_in === "app";  // new and reopened sessions open in the Claude app
const openingMsg = () => t(inApp() ? "openingApp" : CFG.open_in === "terminal" ? "openingTerm" : CFG.open_in === "tmux" ? "openingTmux" : "opening");
async function askInApp(r) {  // the session is in the Claude app: the text goes to the clipboard, the app opens the session
  let copied = false;
  try { await navigator.clipboard.writeText(r.text); copied = true; } catch (_) {}
  if (r.app_id) goTo({app_id: r.app_id});  // a reopened session: the server already asked the app to open it
  if (r.agent === "codex") return toast(t("askInCodex"));  // CX-9: the text waits in the ChatGPT app's input box
  toast(copied ? t("askInApp") : t("askInAppNoCopy"));
}
function noteBtn(id, after) {
  return el("button", {class: "icon", text: "✍\uFE0E", title: t("note"), onclick: ev => { ev.stopPropagation();
    askText(t("noteFor"), "", txt => api("/api/note", {sid: id, text: txt}).then(() => { toast(t("saved")); after && after(); })); }});
}
const SIZE = {me: "S", busy: "S", done: "S"};  // one size; urgency is shown by color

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
const RECAP_MARK = {rcTask: "aim", rcDone: "check", rcNext: "ask"};  // the task, done, next: a flat mark each, the word in its tip
function recapMark(k) { return el("span", {class: "rcp-m " + k, title: t(k).replace(/:$/, "")}, icon(RECAP_MARK[k])); }
function recapBlock(s, rc, taskOnly) {
  const e = s.entry || {}, stale = s.lane === "busy" || tsSec(e.last_text_ts) > rc.at + 5;
  const line = (k, v, age) => v ? el("div", {class: "rcp-l " + k, title: t(k) + " " + v}, recapMark(k), v, age ? el("span", {class: "rcp-age", text: " · " + age}) : null) : null;
  const age = stale ? ago(Date.now() / 1000 - rc.at) : "";
  return el("div", {class: "recap" + (stale ? " stale" : ""), title: stale ? t("rcpStale", age) : ""},
    line("rcTask", rc.task, age), taskOnly ? null : line("rcDone", rc.done), taskOnly ? null : line("rcNext", rc.next));
}
// CARD-41: a local label survives a new goal without renaming the agent's session.
function boardPin(sid) {
  try { return localStorage.getItem("mc.boardPin." + sid) || ""; } catch (_) { return ""; }
}
function setBoardPin(sid, value) {
  const k = "mc.boardPin." + sid;
  try {
    if (value) localStorage.setItem(k, value);
    else localStorage.removeItem(k);
  } catch (err) { toast(err.message); return; }
  refresh.local = true;
  refresh().finally(() => refresh.local = false);
}

function boardIdentity(s, name, agent) {
  // Only owned objects, including finished work. Mentions and recap text cannot choose a task.
  const roots = [...(s.tree?.roots || []), ...(s.tree?.groups?.done || [])];
  const tasks = roots.filter(n => n.kind === "task");
  const task = tasks.find(n => n.children?.some(c => c.kind === "branch")) || tasks[0];
  const key = s.linked?.[0] || task?.ref;
  const branch = roots.find(n => n.kind === "branch") || task?.children?.find(n => n.kind === "branch");
  const pr = branch?.children?.find(n => n.kind === "pr") || roots.find(n => n.kind === "pr");
  const parts = pr && /^https?:\/\//i.test(pr.ref) && prLabel(pr.ref).match(/^([^/]+)([#!]\d+)$/);
  const project = s.links?.repo || parts?.[1] || (s.short || "").split(/[\\/]/).filter(Boolean).pop();
  const title = s.boardPin || key || project || name;
  const link = key && keyUrl(key);
  const issue = () => el(link ? "a" : "span", {href: link, target: link ? "_blank" : null, text: key,
    title: tasks.find(n => n.ref === key)?.title || key});
  const context = s.boardPin && key && title !== key ? issue() :
    parts ? el("a", {href: pr.ref, target: "_blank", text: parts[2], title: pr.title || prLabel(pr.ref)}) : null;
  const identity = el("div", {class: "board-identity", title: title === name ? name : title + " · " + name},
    el("strong", {}, title === key ? issue() : title),
    el("span", {class: "board-context"}, context, context ? " · " : "", agent));
  return {identity, title};
}

// TURN-17 (#455): a 💡 is shown, not counted: an idle session that offers a next step says so, with the offer's words
const offerOf = s => { const tm = (s.entry || {}).turn_mark; return tm && tm.mark === "💡" ? String(tm.words || "").replace(/[*`]/g, "").trim() : ""; };
// CARD-37: state and detail follow the current turn independently of the identity.
function boardRow(s, name, agent, color, isFront, t0) {
  const label = s.label || {}, {identity, title} = boardIdentity(s, name, agent);
  const raw = s.focus || name;
  const prefix = raw.slice(0, title.length);
  const tail = raw.slice(title.length);
  // Keep meaningful prefixes such as "app-server" in a project named "app".
  const separator = /^[A-Z][A-Z0-9]*-\d+$/.test(title) ? /^[\s:—–]+/ : /^\s*[:—–]\s*|^\s+-\s+/;
  const goal = prefix.toLowerCase() === title.toLowerCase() && separator.test(tail) ? tail.replace(separator, "") || raw : raw;
  const state = s.via ? t("act_question") : label.snoozed ? t("snoozed") : s.lane === "busy" ? t("act_" + (s.activity || "busy")) :
    s.lane === "done" ? t(offerOf(s) ? "act_offer" : "act_done") : ["question", "permission"].includes(label.code) ? t("act_" + label.code) : labelText(label);
  // A linked object may have changed an idle session into a wait on the page.
  const detail = s.via ? label.arg : s.focus_detail;
  const key = text => text.toLowerCase().replace(/[:.]+(?=\s|$)/g, "").trim();
  const progress = detail && key(detail) !== key(goal) && key(detail) !== key(raw) ? detail : "";
  const same = key(title) === key(goal);
  const heading = same ? progress || (key(name) !== key(title) ? name : "") : goal;
  const row = el("div", {class: "board-row"}, togMark(s.entry.id, false), identity,
    el("strong", {class: "board-goal", text: heading, title: heading || raw}),
    progress && !same ? el("span", {class: "board-detail", text: progress, title: progress}) : null,
    el("span", {class: "board-status" + (s.lane === "done" && offerOf(s) ? " offer" : ""), text: (s.lane === "me" ? "● " : "") + state,
      title: s.lane === "done" && offerOf(s) ? "💡 " + offerOf(s) : state}),
    t0 > 0 ? since(t0) : null);
  return sessCard(s, [row], color, isFront, "v-board");
}

function liveCard(s) {
  const e = s.entry || {}, open = VIEW !== "fit" && (OPEN.has(e.id) || chainOpen(e.id));  // CARD-2: a filled screen has folded cards only
  const color = colorOf(e), agent = AGENT_NAMES[s.agent] || "Claude";  // AG-5: whose words
  const t0 = s.lane === "busy" ? s.status_since : Math.max(s.status_since, tsSec(e.last_text_ts));
  const away = e.away && tsSec(e.away_ts) >= tsSec(e.last_text_ts) - 600 ? e.away : null;
  const name = s.name || e.title || e.ai_title || t("noName");
  const isFront = s.tty && s.tty === FRONT.tty;  // the tab that is current in iTerm2
  if (!open && VIEW === "board") return boardRow(s, (s.board_name ?? name) || t("noName"), agent, color, isFront, t0);
  const top = el("div", {class: "top"}, togMark(e.id, open),
    s.lane === "me" ? el("span", {class: "dot"}) : el("span", {class: "dot-sp"}),  // a list's names line up with or without the dot
    nameEl(name.replace(/^MY CENTER:\s*/, ""), e.ai_title && e.ai_title !== name ? e.ai_title : name),
    s.lane === "busy" ? since(t0, "", "", true) : since(t0, labelText(s.label) + " · "),
    s.agent && s.agent !== "claude" ? el("span", {class: "agenttag", text: AGENT_NAMES[s.agent] || s.agent, title: t("agentTip_" + s.agent)}) : null,  // AG-1
    s.host === "app" ? el("span", {class: "apptag", title: t(s.agent === "codex" ? "inCodexAppTip" : "inAppTip")}, icon("app")) : null,
    alertMarks(s),
    el("span", {class: "cact"}, s.lane === "me" && (!s.caps || s.caps.some(c => c === "send" || c === "send_later")) ? el("button", {class: "icon reply-btn", text: "↵", title: t("replyTip"), onclick: ev => { ev.stopPropagation(); replyTo(s); }}) : null));
  const view = open ? "big" : VIEW;
  if (view === "list") return listCard(s, top, color, isFront, away);
  const ct = {...s, tree: carriedTree(s)};  // CARD-11: its PRs, questions and mails are nodes of its tree
  if (!open) {  // CARD-1, CARD-2: the head, "You", "Now" in the view's lines, the summary line: one height for all
    const lines = {small: 2, big: 3, huge: 6}[view] || 3, rc = RECAPS.get(e.id), cls = view === "huge" ? "v-huge" : view === "small" ? "v-small" : view === "fit" ? "v-fit" : "";
    if (!rc) return sessCard(s, [top, feedBlock(s, lines), ownLine(ct)], color, isFront, cls);
    // REC-5: the recap on top; a card that waits for me: the question under it, as room allows; Claude's words under the
    // recap as room allows
    // REC-5: a waiting card: the question at the bottom, the words before it (the options to choose from) above it
    // CARD-34: under it the feed, my last words and Claude's always (the recap gives way to them, fitFeed)
    const parts = [recapBlock(s, rc), feedBlock(s, lines)];
    if (view === "small") {  // CARD-9: no summary line; its signals in the state line
      const sg = sigLine(ct), st = top.querySelector(".state");
      if (sg && st) { const w = el("div", {class: "stline"}); st.before(w); w.append(st, sg); }  // the state's own text ticks, so beside it
      return sessCard(s, [top, ...parts], color, isFront, cls);
    }
    return sessCard(s, [top, ...parts, ownLine(ct)], color, isFront, cls);
  }
  const kids = [top, RECAPS.get(e.id) ? recapBlock(s, RECAPS.get(e.id)) : null];
  if (s.lane === "busy") {
    kids.push(nowBlock(s, 2));  // the step that runs and what it runs on (CARD-4)
    kids.push(textBlock(t("task"), e.last_prompt));
    kids.push(textBlock(agent, e.last_text, "claude"));  // AG-5: the session's agent
  } else {
    kids.push(away ? textBlock(t("whereStopped"), away) : null);
    if ((open || view === "huge") && e.last_text) kids.push(textBlock(t("lastPrompt"), e.last_prompt));  // an open card has room for what the answer is to
    kids.push(textBlock(agent, e.last_text, "claude"));  // AG-5: the session's agent
    if (!away && !e.last_text) kids.push(textBlock(t("lastPrompt"), e.last_prompt));
  }
  if (s.bg && s.bg.length) kids.push(bgBlock(s.bg));
  kids.push(objTree(ct, new Set()));  // CARD-10
  kids.push(propsLine(s, name));  // details last: directory, model, context, age...
  return sessCard(s, kids, color, isFront, "", open);
}
// CARD-9: a folded card's summary line; with nothing going on, what the session finished lately instead, muted and
// marked done: its merged pull requests and closed issues, the newest first; none, no line
function ownLine(ct) {
  const l = sumLine(ct, new Set());
  if (!l.classList.contains("sl-empty")) return l;
  const done = ((ct.tree || {}).groups || {}).done || [];
  if (!done.length) return null;
  const item = n => n.kind === "pr"
    ? el("a", {class: "sl-b", href: n.ref, target: "_blank", text: "#" + ((n.ref.match(/(\d+)\/?$/) || [])[1] || "?"), title: n.title || n.ref})
    : el("a", {class: "sl-b", href: keyUrl(n.ref), target: "_blank", text: n.ref, title: n.title || n.ref});
  return el("div", {class: "sumline sl-done", title: t("grpDone")}, el("span", {class: "sl-roots"},
    el("span", {class: "sl-ok", text: "✓"}), ...done.map(item)));
}
function sessCard(s, kids, color, isFront, cls, open) {
  const card = el("div", {class: `card lane-${s.lane} size-${cls === "v-list" ? "XS" : SIZE[s.lane]} ${cls}` + (open ? " open" : "") + (s.config ? " cfg" : "") + (isFront ? (FRONT.front ? " front" : " front bg") : ""), style: "border-left-color:" + color, "data-go": 1, "data-sid": s.entry.id, title: t("cardClickTip"),
    onclick: cardClick(() => { closeChipMenu(); goTo(s); }),  // CARD-14: a click goes to the session
    oncontextmenu: cardClick(ev => { ev.preventDefault(); cardMenu(s, atPointer(ev)); })}, kids,
    el("button", {class: "icon card-dots", text: "⋯", title: t("cardMenuTip"), onclick: ev => { ev.stopPropagation(); cardMenu(s, ev.currentTarget); }}));
  if (s.lane === "busy" && cls !== "v-board") { const pr = el("div", {class: "progress"}); pr.style.setProperty("--phase", phase(1800)); card.prepend(pr); }
  if (s.config) { card.title = t("cfgTagTip"); card.append(el("span", {class: "cfg-mark", "aria-hidden": "true"}, icon("gear"))); }  // a setup session: a big faint gear behind it
  return card;
}
function listCard(s, top, color, isFront, away) {  // one line: the title row with the PRs and the last text squeezed into it
  const e = s.entry || {};
  const extra = [];
  extra.push(sumLine({...s, tree: carriedTree(s)}, new Set()));  // CARD-9, CARD-11: the objects in the row too
  // CARD-2: a row with nothing of its own shows Claude's last words where the objects would be
  const none = !extra[0].querySelector(".sl-root"), last = ((nowFromStart(e, s.lane) ? nowText(e, s.lane).split(/\n\s*\n/)[0] : nowText(e, s.lane).split(/\n\s*\n/).pop()) || "").replace(/\s+/g, " ").trim();
  const rc = RECAPS.get(e.id), next = rc && rc.next ? t("rcNext") + " " + rc.next : "";  // REC-5: what is next says more than the last words
  if (none && (next || last)) extra[0].querySelector(".sl-roots").replaceChildren(el("span", {class: "sl-last", text: next || last, title: next || last}));
  const after = top.querySelector(".name").nextSibling;  // after the name and the time
  for (const x of extra.reverse()) top.insertBefore(x, after.nextSibling);
  // the row goes to the session like a card does; only the chevron unfolds it
  top.classList.add("lrow");
  return sessCard(s, [top], color, isFront, "v-list");
}

// CARD-14: the fold mark is the only thing that folds and opens a card; a click on the rest goes to the session
function togMark(id, open) {
  return el("span", {class: "tog", role: "button", text: open ? "▾" : "▸", title: t(open ? "collapse" : "expand"),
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
  const name = e.title || e.ai_title || (e.first_prompt || "").slice(0, 60) || e.id.slice(0, 8);
  const resume = () => openSession({sid: e.id, title: e.title || e.ai_title, live: false});
  if (!open) {
    return el("div", {class: "card size-XS", style: "border-left-color:" + color, title: e.away || e.last_text || "", "data-go": 1, onclick: cardClick(resume)},
      el("div", {class: "top", style: "flex:1;min-width:0"},
        togMark("a:" + e.id, false), nameEl(name, ""), archAgentTag(e), (e.stranded || []).length ? strandMark(e.id, e.stranded) : null,
        el("span", {class: "meta", text: e.short}),
        sumLine({entry: e, tree: e.tree}, new Set(), "a:" + e.id),  // CARD-9: as on a live card
        el("span", {class: "state", text: ago(Date.now() / 1000 - tsSec(e.last_ts))})));
  }
  const notes = (e.notes || []).map(n => n.text).join("\n");
  return el("div", {class: "card size-S open", style: "border-left-color:" + color, "data-go": 1, onclick: cardClick(resume)},
    el("div", {class: "top"}, togMark("a:" + e.id, true),
       nameEl(name, e.title && e.ai_title ? e.ai_title : name), archAgentTag(e),
       el("span", {class: "state", style: "color:var(--muted)", text: ago(Date.now() / 1000 - tsSec(e.last_ts)) + " " + t("ago")}),
       el("span", {class: "cact"}, renameBtn(e.id, e.title, loadArchive),
         e.caps && !e.caps.includes("fork") ? null : el("button", {class: "icon", text: "⧉", title: t("fork") + ": " + t("forkTip"), onclick: ev => { ev.stopPropagation();
           opApi("/api/resume", {sid: e.id, fork: true}, {kind: "fork", title: e.title || e.ai_title}).then(() => toast(t("openingFork"))).catch(x => toast(x.message)); }}),
         otherAgent(e.agent) ? el("button", {class: "icon", text: "⇄", title: t("handTo", AGENT_NAMES[otherAgent(e.agent)]),
           onclick: ev => { ev.stopPropagation(); handOver({entry: e, agent: e.agent, name}, otherAgent(e.agent)); }}) : null,  // AG-8
         noteBtn(e.id, loadArchive))),
    textBlock(t("note"), notes),
    textBlock(t("whereStopped"), e.away),
    textBlock(AGENT_NAMES[e.agent] || "Claude", e.last_text, "claude"),  // AG-5: each closed session says its agent (#333)
    objTree({entry: e, tree: e.tree}, new Set(), "a:" + e.id),  // CARD-10
    el("div", {class: "meta", text: e.short + " · " + e.n_prompts + " " + t("prompts")}));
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
        el("button", {class: "icon op-x", text: "✕", title: t("opDismiss"), onclick: () => { OPS.delete(op.id); opsChanged(); }})),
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
      op.node.querySelector(".op-steps").replaceChildren(...op.steps.map(s => el("span", {class: "op-step", text: "✓ " + t("opStep_" + s.code)})));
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
setInterval(() => { if (OPS.size || document.querySelector("#lSess > .card.closing")) opsPaint(); }, 1000);
