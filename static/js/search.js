import Session from "./state/session.js";
import {AGENT_NAMES, LANG, t} from "./i18n.js";
import {$, api, el, md, taskId} from "./util.js";
import {goTo, openSession, resumeOrHand} from "./sessions.js";
import {radarList, radarRows, rsGo} from "./inbox.js";
import {taskRow} from "./dialogs.js";
import {LAST} from "./page.js";
import {qHit} from "./query.js";
// PANE-11: search and its filters never write to the board filter.
const FIND = {filters: {}, scope: "all", rev: 0, selected: 0, timer: null, tasks: null, offset: 0};
const FIND_GROUPS = {all: "findAll", live: "sessions", tasks: "tasks", radar: "pane_radar", recaps: "pane_recaps", archived: "laneArch"};
const FIND_FILTERS = {
  agent: ["findProvider", {claude: "Claude", codex: "Codex"}],
  from: ["findAuthor", {me: "findMe", agent: "findAgent"}],
  is: ["findState", {live: "findLive", archived: "laneArch"}]
};
const findQuery = () => [$("findText").value.trim(), ...Object.entries(FIND.filters).map(([k,v]) => k + ":" + v)].join(" ").trim();
const findOperators = () => Object.keys(FIND.filters).length > 0;
function findFilteredScope() {
  const {scope, filters} = FIND;
  return ["live", "archived"].includes(scope) && (!filters.is || scope === filters.is) ? scope : "all";
}

function findMenu(open) {
  $("findMenu").hidden = !open;
  $("findToggle").setAttribute("aria-expanded", open);
  if (open) $("findMenu").querySelector("button").focus();
}

function findSet(key, value) {
  if (FIND.filters[key] === value) delete FIND.filters[key];
  else FIND.filters[key] = value;
  findMenu(false);
  findScope(findFilteredScope());
  $("findText").focus();
}

function findControls() {
  const menu = $("findMenu"), tags = $("findTags");
  menu.replaceChildren(); tags.replaceChildren();
  $("findToggle").setAttribute("aria-label", t("findFilters"));
  for (const [key, [title, options]] of Object.entries(FIND_FILTERS)) {
    const group = el("div", {role: "group", "aria-label": t(title)}, el("span", {text: t(title)}));
    for (const [value, label] of Object.entries(options)) {
      const active = FIND.filters[key] === value, text = t(label), onclick = () => findSet(key, value);
      group.append(el("button", {text, "aria-pressed": active, onclick}));
      if (active) tags.append(el("button", {text: text + " ×", "aria-label": t("findRemove", text), onclick}));
    }
    menu.append(group);
  }
}

// Typed shortcuts and menu choices share the same removable filters.
function findRead() {
  const input = $("findText"), before = input.value;
  const words = before.split(/\s+/);
  const rest = words.filter(word => {
    const [key, value, extra] = word.toLowerCase().split(":");
    if (extra !== undefined || !Object.hasOwn(FIND_FILTERS, key) || !Object.hasOwn(FIND_FILTERS[key][1], value)) return true;
    FIND.filters[key] = value;
    return false;
  });
  if (rest.length === words.length) return false;
  input.value = rest.join(" ").trim();
  return true;
}
const findCurrent = rev => $("dFind").open && rev === FIND.rev;

function openFind(scope = "all", initial = "") {
  FIND.filters = {}; findMenu(false);
  $("findText").value = scope === "all" ? $("q").value : initial;
  $("dFind").showModal();
  $("findText").focus(); $("findText").select();
  findScope(scope);
}
function findScope(scope) {
  if (!["all", "live", "archived"].includes(scope)) FIND.filters = {};
  if (scope !== "all" && FIND.filters.is && FIND.filters.is !== scope) delete FIND.filters.is;
  FIND.scope = scope;
  findControls();
  $("findScopes").replaceChildren(...Object.entries(FIND_GROUPS).map(([k, label]) =>
    el("button", {text: t(label), "aria-pressed": k === scope, onclick: () => { findScope(k); $("findText").focus(); }})));
  $("findScopes").querySelector('[aria-pressed="true"]')?.scrollIntoView({block: "nearest", inline: "nearest"});
  findStart();
}
function findStart(delay = 0) {
  if (findRead()) return findScope(findFilteredScope());
  const rev = ++FIND.rev;
  clearTimeout(FIND.timer);
  FIND.selected = FIND.offset = 0;
  const rows = $("findRows");
  // Keep the last list in place while typing, but never activate a stale result.
  if (!delay || rows.hidden) { rows.replaceChildren(); $("findPager").replaceChildren(); }
  rows.inert = true;
  rows.hidden = false; $("findDetail").hidden = true;
  $("findStatus").textContent = rows.childElementCount ? "" : t("loading");
  FIND.timer = setTimeout(() => findLoad(rev), delay);
}
// PANE-13: user content is always a text node, even when it contains markup.
const findTerms = q => { const terms = q.toLowerCase().split(/\s+/).filter(Boolean).sort((a, b) => b.length - a.length);
  return terms.length ? new RegExp(terms.map(x => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"), "giu") : null; };
function markText(text, re) {  // text -> [text, <mark>, text, ...]; text nodes only
  const out = []; let pos = 0;
  for (const m of text.matchAll(re)) { out.push(text.slice(pos, m.index), el("mark", {text: m[0]})); pos = m.index + m[0].length; }
  return out.length ? [...out, text.slice(pos)] : null;
}
function markedText(value, q) {
  const node = el("span"), text = String(value || ""), re = findTerms(q);
  const parts = re && markText(text, re);
  if (parts) node.append(...parts); else node.textContent = text;
  return node;
}
// PANE-13 (#449): a message as the feed shows it, safe markdown (md: never HTML), with the words marked in its text
function markedMd(value, q) {
  const box = el("div", {class: "md"}, ...md(String(value || ""))), re = findTerms(q);
  if (!re) return box;
  const walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT), nodes = [];
  while (walk.nextNode()) nodes.push(walk.currentNode);
  for (const n of nodes) { const parts = markText(n.nodeValue, re); if (parts) n.replaceWith(...parts); }
  return box;
}
function findDate(stamp) {
  const d = new Date(stamp);
  return stamp && Number.isFinite(+d) ? d.toLocaleString(LANG, {dateStyle: "medium", timeStyle: "short"}) : "";
}
function findByline(row) {
  return [row.role === "me" ? t("findMe") : AGENT_NAMES[row.agent], findDate(row.stamp)].filter(Boolean).join(" · ");
}
function findSession(row, q) {
  const s = (LAST?.live || []).find(x => x.entry.id === row.sid && (x.agent || "claude") === row.agent);
  // AG-3 (#376): a closed session is resumed where its agent can (the row's caps); Codex's too, not Claude's only
  const go = s ? () => goTo(s) : row.scope === "archived" && (row.caps || []).includes("resume") ? () => openSession(row) : null;  // M-0l: its agent's caps
  // W-10 (#496): a closed one offers Resume and Hand over, the one in front as W-10 says, as the archive's card does
  const action = () => go && (s ? el("button", {text: t("goTo"), onclick: () => { $("dFind").close(); go(); }})
    : resumeOrHand(row.sid, row.title, row.caps, !!row.handover, go, () => $("dFind").close()));
  const meta = [AGENT_NAMES[row.agent], row.handover ? t("smHandover") : "", row.count > 1 ? t("findHits", row.count) : "", findDate(row.stamp)].filter(Boolean).join(" · ");
  const excerpt = row.snippet && (row.role === "me" ? t("findMe") + " · " : "") + row.snippet;
  const title = Session.title(s || row) || row.title;  // S-22 (#628): the session's headline, as every view shows it
  return {...row, title, meta, excerpt, action: action(), open: () => findPassage({...row, title}, q, action(), 1)};
}
function findBack() {
  FIND.rev++;
  $("findDetail").hidden = true; $("findRows").hidden = false;
  $("findText").focus(); findSelect(FIND.selected);
  if (FIND.pending) findLoad(FIND.rev);
}
async function findPassage(row, q, action, hit) {
  const box = $("findDetail"), rev = ++FIND.rev;
  $("findRows").hidden = true; box.hidden = false;
  const back = el("button", {text: "‹ " + t("findBack"), onclick: findBack});
  const nav = el("div", {class: "find-nav"}, back);
  if (row.count > 1) {
    for (const [step, symbol, hint] of [[-1, "↑", "findOlder"], [1, "↓", "findNewer"]]) {
      const b = el("button", {text: symbol, title: t(hint), onclick: () => findPassage(row, q, action, hit + step)});
      b.disabled = hit + step < 1 || hit + step > row.count;
      if (step === 1) nav.append(el("span", {text: hit + " / " + row.count}));
      nav.append(b);
    }
  }
  if (action) nav.append(action);
  const messages = el("div", {class: "find-messages", text: t("loading")});
  box.replaceChildren(nav, el("strong", {text: row.title}), messages);
  back.focus();
  if (row.scope === "recaps") { messages.replaceChildren(markedText(row.excerpt, q)); return; }
  try {
    const args = {agent: row.agent, sid: row.sid, mid: row.mid, q: findQuery(), hit: hit === 1 ? 0 : hit};
    const data = await api("/api/history", args);
    if (!findCurrent(rev)) return;
    if (data.building) { FIND.timer = setTimeout(() => findCurrent(rev) && findPassage(row, q, action, hit), 400); return; }
    if (!data.messages?.length) { messages.textContent = t(data.failed ? "findFailed" : "findNoText"); return; }
    messages.replaceChildren(...data.messages.map(m => el("article", {class: m.mid === data.mid ? "matched" : ""},
      el("small", {text: findByline({...m, agent: row.agent})}), markedMd(m.body, q))));
    const target = messages.querySelector(".matched mark") || messages.querySelector(".matched");
    if (target) target.scrollIntoView({block: "center"});
  } catch (_) { if (findCurrent(rev)) messages.textContent = t("findFailed"); }
}

function findExtra(q, tasks) {
  const list = [];
  if (!q && FIND.scope === "all") return list;
  const add = (scope, names, title, excerpt, open, meta = "") => {
    const how = qHit(names, [title, excerpt, meta].join(" "), q);
    if (how) list.push({scope, title, excerpt, meta, score: how === 2 ? 100 : title.toLowerCase().includes(q.toLowerCase()) ? 85 : 50, open});
  };
  const seen = new Set();
  for (const g of tasks?.groups || []) for (const i of g.issues) {
    if (seen.has(taskId(i))) continue;
    seen.add(taskId(i));
    add("tasks", i.key + " " + i.url, i.key + " · " + i.summary, i.status,
      () => { $("dFind").close(); taskRow({...i, _g: g}).click(); });
  }
  for (const o of [...radarRows(), ...["later", "others", "dropped", "done"].flatMap(radarList)]) {
    if (seen.has(o.did)) continue;
    seen.add(o.did);
    add("radar", [o.key, o.url].join(" "), [o.key, o.title].filter(Boolean).join(" · "), o.sub,
      () => { $("dFind").close(); rsGo(o, $("openFind"), false); });
  }
  for (const rc of LAST?.recaps || []) {  // PANE-11, REC-3: headed by its task, as in Recaps; it opens its session
    const s = (LAST?.live || []).find(x => x.entry.id === rc.sid), name = s || rc.sid ? Session.name(s || rc) : "";
    const title = Session.title(s ? {...s, task: rc.task} : rc) || t("session"), excerpt = [rc.done, rc.next].filter(Boolean).join("\n");
    const go = () => el("button", {text: t(s ? "goTo" : "resume"), title: name,
      onclick: () => { $("dFind").close(); if (s) goTo(s); else openSession({sid: rc.sid, live: false, name: rc.name}); }});
    add("recaps", [title, name].join(" "), title, excerpt, () => findPassage({scope: "recaps", title, excerpt}, q, go(), 1),
      [name !== title ? name : "", findDate(rc.at * 1000)].filter(Boolean).join(" · "));
  }
  return list;
}

async function findLoad(rev) {
  const q = findQuery(), scope = FIND.scope, offset = FIND.offset;
  const history = ["all", "live", "archived"].includes(scope) ? api("/api/history", {q, scope, limit: 40, offset}).catch(() => ({failed: true})) : Promise.resolve({});
  const needTasks = scope === "tasks" || (q && scope === "all" && !findOperators());
  if (needTasks && !FIND.tasks) {
    FIND.tasks = api("/api/tasks").catch(() => null);
  }
  const data = await history;
  if (!findCurrent(rev)) return;
  if (data.building) FIND.timer = setTimeout(() => findCurrent(rev) && findLoad(rev), 600);
  if (needTasks && FIND.loaded === undefined) {
    renderFind(data, undefined, q, scope, offset);
    const tasks = await FIND.tasks;
    if (!findCurrent(rev)) return;
    FIND.loaded = tasks;
    if (data.building) return;
  }
  renderFind(data, needTasks ? FIND.loaded : [], q, scope, offset);
}

function renderFind(data, tasks, q, scope, offset) {
  const failed = data.failed || tasks === null;
  FIND.pending = data.building || tasks === undefined;
  $("findStatus").textContent = data.building ? t("findIndex") : failed ? t("findFailed") : "";
  const terms = data.query ?? q;
  const items = (data.items || []).map(x => findSession(x, terms));
  if (!findOperators()) items.push(...findExtra(q, tasks));
  const groups = new Map();
  items.sort((a, b) => b.score - a.score);
  for (const item of items) {
    if (scope !== "all" && scope !== item.scope) continue;
    if (!groups.has(item.scope)) groups.set(item.scope, []);
    groups.get(item.scope).push(item);
  }
  const box = $("findRows");
  box.inert = false;
  box.replaceChildren();
  // Rank within each section. Section order always follows the tabs.
  for (const k of Object.keys(FIND_GROUPS)) {
    const rows = groups.get(k);
    if (!rows) continue;
    const header = el("div", {class: "find-group"}, el("h2", {text: t(FIND_GROUPS[k])}));
    if (scope === "all" && rows.length > 5)
      header.append(el("button", {class: "link", text: t("findMore"), onclick: () => findScope(k)}));
    box.append(header);
    for (const row of rows.slice(0, scope === "all" ? 5 : rows.length)) {
      const button = el("button", {class: "find-row", onclick: row.open, title: row.sid ? t("findPreview") : row.title},
        el("strong", {}, markedText(row.title, terms)), el("small", {text: row.meta || ""}),
        row.excerpt ? el("div", {}, markedText(row.excerpt, terms)) : null);
      box.append(el("div", {class: "find-line"}, button, row.action));
    }
  }
  // #353: a long Sessions or Archive list pages in the footer: ‹ 41–80 of 332 ›, not a band below the rows
  historyPager($("findPager"), ["live", "archived"].includes(scope) ? data : {}, offset,
    next => { FIND.offset = next; FIND.selected = 0; findLoad(++FIND.rev); });
  if (!box.childNodes.length && !data.building && !failed) $("findStatus").textContent = t(FIND.pending ? "loading" : "nothingFound");
  findSelect(FIND.selected);
}
function findSelect(index) {
  const buttons = [...$("findRows").querySelectorAll(".find-row")];
  if (!buttons.length) return;
  FIND.selected = Math.max(0, Math.min(index, buttons.length - 1));
  buttons.forEach((b, i) => b.classList.toggle("chosen", i === FIND.selected));
  buttons[FIND.selected].scrollIntoView({block: "nearest"});
}


function historyPager(pager, data, offset, change) {
  pager.replaceChildren();
  if (offset || offset + 40 < data.total) {
    const step = (d, text, label) => el("button", {text, title: t(label), "aria-label": t(label), disabled: offset + d < 0 || offset + d >= data.total || null,  // #357: el() sets any value but null: false would disable it
      onclick: () => change(offset + d)});
    pager.append(step(-40, "‹", "findOlder"), el("span", {text: t("findPage", offset + 1, Math.min(offset + 40, data.total), data.total)}), step(40, "›", "findNewer"));
  }
}


// G58 (#735): what this script does once at the page's start, called by main.js once every module has run
function startSearch() {
  $("openFind").onclick = () => openFind();
  $("findClose").onclick = () => $("dFind").close();
  $("findToggle").onclick = () => findMenu($("findMenu").hidden);
  $("dFind").addEventListener("click", ev => {
    if (!ev.target.closest("#findToggle, #findMenu")) findMenu(false);
  });
  $("findText").oninput = ev => { if (!ev.isComposing) findStart(160); };
  $("findText").onkeydown = ev => {
    if (ev.isComposing || $("findRows").inert || !$("findDetail").hidden) return;
    if (["ArrowDown", "ArrowUp"].includes(ev.key)) {
      ev.preventDefault(); findSelect(FIND.selected + (ev.key === "ArrowDown" ? 1 : -1));
    }
    if (ev.key === "Enter") { ev.preventDefault(); $("findRows").querySelector(".chosen")?.click(); }
  };
  $("dFind").oncancel = ev => {
    if (!$("findMenu").hidden) { ev.preventDefault(); findMenu(false); $("findToggle").focus(); }
    else if (!$("findDetail").hidden) { ev.preventDefault(); findBack(); }
  };
  $("dFind").onclose = () => {
    // PANE-13 (#764): the close event comes after close(); a search opened again meanwhile is the new one's, untouched
    if ($("dFind").open) return;
    FIND.rev++; clearTimeout(FIND.timer); FIND.tasks = null; FIND.loaded = undefined;
    $("findRows").replaceChildren(); $("findDetail").replaceChildren(); $("findPager").replaceChildren();
  };
  // PANE-15: browse only while visible. Keep the query when toggling the panel.
  (function archivePanel() {
    const input = $("archiveQuery"), node = input.closest("[data-panel]"), rows = $("archiveRows");
    const status = $("archiveStatus"), pager = $("archivePager");
    let rev = 0, timer, offset = 0, visible = false;
    function schedule(start = 0, delay = 0) {
      const mine = ++rev;
      clearTimeout(timer);
      if (!visible) return;
      offset = start;
      const q = input.value.trim();
      rows.inert = pager.inert = true;
      status.textContent = rows.childElementCount ? "" : t("loading");
      async function load() {
        const data = await api("/api/history", {scope: "archived", q, limit: 40, offset}).catch(() => null);
        if (mine !== rev) return;
        if (data?.building) { status.textContent = t("findIndex"); timer = setTimeout(load, 400); return; }
        if (offset && data && !data.items?.length) return schedule();
        const items = data?.items || [], terms = data?.query ?? q;
        status.textContent = !data ? t("findFailed") : items.length ? "" : t("nothingFound");
        rows.replaceChildren(...items.map(row => {
          const item = findSession(row, terms);
          return el("button", {class: "archive-result", title: item.title, onclick: () => {
            openFind("archived", q);
            clearTimeout(FIND.timer);
            FIND.pending = true; FIND.offset = offset;
            item.open();
          }}, el("strong", {}, markedText(item.title, terms)), el("span", {text: item.meta}),
          item.excerpt && el("span", {class: "archive-excerpt"}, markedText(item.excerpt, terms)));
        }));
        rows.scrollTop = 0;
        historyPager(pager, data || {}, offset, schedule);
        rows.inert = pager.inert = false;
      }
      timer = setTimeout(load, delay);
    }
    function toggle() {
      if (visible === !node.hidden) return;
      visible = !node.hidden;
      schedule(offset);
    }
    function language() {
      input.setAttribute("aria-label", t("archiveHint"));
      if (visible) schedule(offset);
    }
    node.addEventListener("panelchange", toggle);
    input.oninput = e => { if (!e.isComposing) schedule(0, 180); };
    addEventListener("sessionschanged", () => schedule(offset));
    addEventListener("boardlanguagechange", language);
    language(); toggle();
  })();
}
export {openFind, startSearch};
