import Assignments from "./state/assignments.js";
import Notifications from "./state/notifications.js";
import Radar from "./state/radar.js";
import {AGENT_NAMES, LANG, agentWords, t} from "./i18n.js";
import {CFG} from "./cfg.js";
import {$, CHIP_MENU, ago, api, boardVersion, chipMenu, el, every, gi, icon, keepMenu, prRef, recapFresh, sesName,
  sesTitle, sinceOf, toast, tsSec, waitsForMe} from "./util.js";
import {TREE, keepTree, saveTree, setTree, treeSig} from "./chips.js";
import {CHAINS, OPEN, OPS, RECAPS, cardHeights, cardResize, goTo, keepOpen, liveCard, meWhy, nowText, opNode,
  opsCheck, opsPaint, saveOpen, setChains, setOpen, setRecaps} from "./sessions.js";
import {mapApply, mapView} from "./map.js";
import {CMD, RS_ACTIONS, RS_FLIGHT, actionOf, askDone, feedAsk, handedMark, inboxNeeds, isCmd, loadCal, loadFeeds,
  loadMail, loadPrs, loadSuggest, mailAsk, ownersIndex, prAsk, prShort, renderInbox, renderRecaps, rowHanded} from "./inbox.js";
import {CFGPROB, CFGVER, applyConfig, renderArchive, setCfgNews, setCfgProb, setCfgVer, setLiveIds} from "./settings.js";
import {openCreate, renderPower, taskId, taskRow} from "./dialogs.js";
// re-render a card only when its data changed, so animations and expanded "+N TC" stay put
const NODES = new Map();
let VIEW = "board";  // PANE-7; startBoard takes the view index.html's first script painted (#760)  // PANE-7: two views, the Board and the Map
function pickView(v) { setView(v === "map" && VIEW === "map" ? "board" : v); }  // CARD-21: the map's button again goes back to the Board
function setView(v) {
  v = v === "map" ? "map" : "board";  // PANE-7: there are no other views
  if (v !== "board") BOARD_FILTER = "";
  VIEW = v; cardResize();
  document.documentElement.dataset.view = v;
  try { localStorage.setItem("mc.view", v); } catch (_) {}
  // drawn again from the state already here, in the same frame: no request to the server
  paintViewBtns(); if (LAST) { refresh.local = true; refresh().finally(() => refresh.local = false); } renderArchive();
}
// the width of the Radar column, set by dragging the handle between the columns; kept in this browser, double-click resets
const IBW_MIN = 260;
function setIbw(px) {
  const st = document.documentElement.style;
  if (px) st.setProperty("--ibw", px + "px"); else st.removeProperty("--ibw");
  try { px ? localStorage.setItem("mc.ibw", String(px)) : localStorage.removeItem("mc.ibw"); } catch (_) {}
}
function ibwClamp(px) {  // between a usable minimum and half of the columns' width
  const cols = document.querySelector("main.cols");
  return Math.round(Math.max(IBW_MIN, Math.min(px, (cols ? cols.clientWidth : innerWidth) / 2)));
}
// PANE-14: toolbar order follows the initial columns, independent of later layout changes.
let panels = new Map(), LAYOUT0 = [], PANES = [], sides = [], defaultsOff = [];
const panelHome = id => panels.get(id).dataset.home || "right";
function readPanels() {  // the panes as index.html declares them; the first thing startBoard does
  panels = new Map([...document.querySelectorAll("main [data-panel]")].map(node => [node.dataset.panel, node]));
  LAYOUT0 = ["left", "center", "right"].map(place => [...panels.keys()].filter(id => panelHome(id) === place)).filter(col => col.length);
  PANES = LAYOUT0.flat(); sides = PANES.filter(id => id !== "sessions");
  defaultsOff = PANES.filter(id => !panels.get(id).hasAttribute("data-visible"));
}
const panelLabel = p => t(panels.get(p).dataset.label);
function panesOff() { return (document.documentElement.dataset.off || "").split(" ").filter(Boolean); }
function restorePanels() {
  let off = defaultsOff;
  try {
    const saved = JSON.parse(localStorage.getItem("mc.panes"));
    const known = JSON.parse(localStorage.getItem("mc.panelIds")) || ["turn", "radar", "recaps"];
    if (Array.isArray(saved) && Array.isArray(known)) off = PANES.filter(p =>
      saved.includes(p) || (!known.includes(p) && defaultsOff.includes(p)));
    else if (localStorage.getItem("mc.side") === "off") off = sides;
    else if (localStorage.getItem("mc.layout")) off = defaultsOff.filter(p => !known.includes(p));
    // A formerly open drawer becomes visible at its saved position.
    const open = localStorage.getItem("mc.drawer") ?? (localStorage.getItem("mc.rcDrawer") === "1" ? "recaps" : "");
    if (sides.includes(open)) off = off.filter(p => p !== open);
    if (off.length === PANES.length) off = defaultsOff;
  } catch (_) {}
  reflectPanes(off);
}
function reflectPanes(off) {
  const root = document.documentElement;
  if (off.length) root.dataset.off = off.join(" "); else delete root.dataset.off;
  if (sides.every(p => off.includes(p))) root.dataset.side = "off"; else delete root.dataset.side;
}
function setPanes(off) {
  off = PANES.filter(p => off.includes(p));
  if (off.length === PANES.length) return false;
  const changed = panesOff().join() !== off.join();
  reflectPanes(off);
  try {
    localStorage.setItem("mc.panes", JSON.stringify(off));
    localStorage.setItem("mc.panelIds", JSON.stringify(PANES));
    localStorage.removeItem("mc.drawer");
    localStorage.removeItem("mc.rcDrawer");
    localStorage.removeItem("mc.drawerSize");
    localStorage.removeItem("mc.side");
  } catch (_) {}
  applyLayout();
  if (changed) {
    paintViewBtns();
    if (LAST) { refresh.local = true; refresh().finally(() => refresh.local = false); }
    dispatchEvent(new Event("resize"));
  }
  return true;
}
function togglePanel(p) {
  const off = panesOff(), show = off.includes(p);
  if (!setPanes(show ? off.filter(id => id !== p) : [...off, p])) return toast(t("panesLast"));
  if (show && innerWidth <= 1000) paneNode(p).scrollIntoView({block: "start"});
}
function resetPanels() {
  for (const key of ["mc.layout", "mc.paneh", "mc.colw", "mc.sideRestore"]) {
    try { localStorage.removeItem(key); } catch (_) {}
  }
  setIbw(null);
  setPanes(defaultsOff);
  dispatchEvent(new Event("resize"));
}
function setPanelCount(p, count) {
  const b = $("panel-" + p), badge = b.querySelector(".sidebadge");
  badge.dataset.count = count;
  badge.hidden = !count;
  badge.textContent = count > 99 ? "99+" : count;
  b.title = panelLabel(p) + (count ? " · " + count : "");
  b.setAttribute("aria-label", b.title);
}
function syncPanel(p, node, hidden) {
  const button = $("panel-" + p);
  button.setAttribute("aria-pressed", String(!hidden));
  if (node.hidden !== hidden) {
    node.hidden = hidden;
    node.dispatchEvent(new Event("panelchange"));
  }
}
// PANE-5: where the panes stand: columns, each a list of panes, the order of the page. Sessions stands alone in its
// column (it scrolls with the page); the others stack in theirs and stay in view. A pane moves by its title: onto
// another pane's upper or lower half (above or below it), or onto a column's edge (a new column there). The browser
// keeps it (mc.layout); "Reset layout" in Appearance brings back the first one.
const COLS_MAX = 4;
function layoutOk(l) {
  if (!Array.isArray(l) || !l.length || l.length > COLS_MAX || !l.every(c => Array.isArray(c) && c.length)) return false;
  const all = l.flat();
  return all.length === PANES.length && PANES.every(p => all.includes(p)) && l.every(c => !c.includes("sessions") || c.length === 1);
}
function getLayout() {
  try {
    const saved = JSON.parse(localStorage.getItem("mc.layout"));
    if (Array.isArray(saved) && saved.every(Array.isArray)) {
      const l = saved.map(c => c.filter(p => PANES.includes(p))).filter(c => c.length);
      for (const home of LAYOUT0) for (const p of home) {
        if (p === "sessions" || l.some(c => c.includes(p))) continue;
        const col = l.find(c => c.some(q => home.includes(q)));
        if (col) col.push(p);
        else if (l.length < COLS_MAX) panelHome(p) === "left" ? l.unshift([p]) : l.push([p]);
        else l.find(c => !c.includes("sessions"))?.push(p);
      }
      if (layoutOk(l)) return l;
    }
  } catch (_) {}
  return LAYOUT0.map(c => [...c]);
}
// p moved to {col, at}: into column col before its pane at; or to {newCol}: a new column at that place; the places are
// counted in l, before p leaves its own; a move that breaks the rules leaves l as it was
function layoutMove(l, p, to) {
  const c = l.map(col => col.map(x => x === p ? null : x));
  if (to.newCol !== undefined) c.splice(to.newCol, 0, [p]); else if (c[to.col]) c[to.col].splice(to.at, 0, p); else return l;
  const out = c.map(col => col.filter(x => x !== null)).filter(col => col.length);
  return layoutOk(out) ? out : l;
}
function setLayout(l) {
  try { if (l && JSON.stringify(l) !== JSON.stringify(LAYOUT0)) localStorage.setItem("mc.layout", JSON.stringify(l)); else localStorage.removeItem("mc.layout"); } catch (_) {}
  applyLayout();
  if (LAST) { refresh.local = true; refresh().finally(() => refresh.local = false); }
  dispatchEvent(new Event("resize"));
}
const HANDLES = {};
const paneNode = p => panels.get(p);
// PANE-6: the sizes the handles set, kept by the browser: a column's width (mc.colw, by the panes it holds) and a
// stacked pane's height (mc.paneh); a double click on a handle forgets the two it sets
const SPLIT_MIN = 80, COL_MIN = IBW_MIN, SESS_MIN = 360;
function sizes(k) { try { return JSON.parse(localStorage.getItem(k)) || {}; } catch (_) { return {}; } }
function setSizes(k, v) { try { if (Object.keys(v).length) localStorage.setItem(k, JSON.stringify(v)); else localStorage.removeItem(k); } catch (_) {} }
const colKey = col => col.join("+");
function handle(key, cls, tip) {  // one element per place, kept: a handle is out of the page while the panes move
  if (!HANDLES[key]) { HANDLES[key] = el("div", {class: cls, title: t(tip)}); HANDLES[key].dataset.i18nTitle = tip; }
  return HANDLES[key];
}
function shownPanes(col) {
  const off = panesOff();
  return col.filter(p => !off.includes(p));
}
function applyLayout() {
  const l = getLayout(), main = document.querySelector("main.cols"), off = panesOff();
  for (const [p, node] of panels) syncPanel(p, node, off.includes(p));
  const spare = [...main.querySelectorAll(":scope > aside.colinbox")], heights = sizes("mc.paneh");
  const kids = [], sIdx = l.findIndex(c => c[0] === "sessions"), sOn = !off.includes("sessions");
  const shown = l.filter(c => shownPanes(c).length);
  l.forEach((col, i) => {
    if (col[0] === "sessions") { kids.push(paneNode("sessions")); return; }
    const a = spare.shift() || el("aside", {class: "colinbox"}), vp = shownPanes(col), wide = vp.length > 0 && shown.length === 1;
    const nodes = [];
    col.forEach(p => {  // a handle above each shown pane but the first
      if (vp.indexOf(p) > 0) { const hk = "row:" + vp[vp.indexOf(p) - 1] + "|" + p; nodes.push(handle(hk, "psplit", "rowSplitTip")); HANDLES[hk].dataset.a = vp[vp.indexOf(p) - 1]; HANDLES[hk].dataset.b = p; }
      nodes.push(paneNode(p));
    });
    a.hidden = !vp.length;
    a.classList.toggle("wide", wide);  // PANE-2: the only column: its panes side by side
    a.dataset.col = colKey(col);
    if ([...a.children].some((n, k) => n !== nodes[k]) || a.children.length !== nodes.length) a.replaceChildren(...nodes);
    // heights: none set, the panes' own; some set, those hold and the last shown pane takes the rest
    const sized = !wide && vp.some((p, k) => k < vp.length - 1 && heights[p]);
    a.classList.toggle("sized", sized);  // a column with heights set is the window's height: the last pane takes what is left
    for (const p of col) {
      const n = paneNode(p), k = vp.indexOf(p), last = k === vp.length - 1, h = !wide && k >= 0 && !last && heights[p];
      n.classList.toggle("sized", !!h); n.classList.toggle("fill", sized && last);
      n.style.flex = h ? `0 1 ${h}px` : sized && last ? "1 1 0" : "";
    }
    kids.push(a);
    a.dataset.side = i < sIdx ? "start" : "end";
  });
  if (kids.some((n, k) => main.children[k] !== n) || main.children.length !== kids.length) main.replaceChildren(...kids);
  // a handle on the left of each shown column but the first: it sets the widths of the two it stands between
  const vis = kids.filter(n => n.tagName !== "ASIDE" ? sOn : !n.hidden);
  vis.forEach((n, k) => {
    const hk = "col:" + k;
    if (k === 0) return;
    const h = handle(hk, "csplit", "colSplitTip");
    if (h.parentElement !== n) n.prepend(h);
  });
  for (const [hk, h] of Object.entries(HANDLES)) if (hk.startsWith("col:") && +hk.slice(4) >= vis.length) h.remove();
  colTemplate();
}
function colTemplate() {  // PANE-6: the grid's columns from the widths set; Sessions takes the rest
  const l = getLayout(), off = panesOff(), main = document.querySelector("main.cols"), w = sizes("mc.colw"), sOn = !off.includes("sessions");
  const shown = l.filter(c => c[0] === "sessions" ? sOn : shownPanes(c).length);
  // A newly registered sibling must not discard a column's saved width.
  for (const col of shown) {
    for (let i = col.length - 1; i && !w[colKey(col)]; i--) w[colKey(col)] = w[colKey(col.slice(0, i))];
  }
  const tmpl = shown.map(c => c[0] === "sessions" ? "minmax(0, 1fr)"
    : sOn && shown.length > 1 ? (w[colKey(c)] ? w[colKey(c)] + "px" : "var(--ibw, minmax(300px, 20%))") : `minmax(0, ${w[colKey(c)] || 300}fr)`);
  main.style.setProperty("--cols", tmpl.join(" ") || "minmax(0, 1fr)");
}
// PANE-6: dragging a handle: the two panes (or columns) beside it share their room, the rest stays as it is
function splitDrag(ev, h) {
  if (ev.button !== 0) return;
  ev.preventDefault();
  const row = h.classList.contains("psplit"), root = document.documentElement;
  let set, save;
  if (row) {
    const A = paneNode(h.dataset.a), Bn = paneNode(h.dataset.b), vp = shownPanes(getLayout().find(c => c.includes(h.dataset.a)) || []);
    // the first drag in a column holds every pane at the height it has: from then on only the two beside the handle change
    const hs0 = sizes("mc.paneh"), last = vp[vp.length - 1];
    if (!vp.some(p => p !== last && hs0[p])) { for (const p of vp) if (p !== last) hs0[p] = Math.round(paneNode(p).getBoundingClientRect().height); setSizes("mc.paneh", hs0); applyLayout(); }
    const ra = A.getBoundingClientRect().height, rb = Bn.getBoundingClientRect().height, lastB = last === h.dataset.b;
    const pick = dy => { const a = Math.round(Math.max(SPLIT_MIN, Math.min(ra + rb - SPLIT_MIN, ra + dy))); return [a, ra + rb - a]; };
    set = dy => { const [a, b] = pick(dy); A.parentElement.classList.add("sized"); A.style.flex = `0 1 ${a}px`; A.classList.add("sized"); if (lastB) { Bn.style.flex = "1 1 0"; Bn.classList.add("fill"); } else { Bn.style.flex = `0 1 ${b}px`; Bn.classList.add("sized"); } };
    save = dy => { const [a, b] = pick(dy), hs = sizes("mc.paneh"); hs[h.dataset.a] = a; if (lastB) delete hs[h.dataset.b]; else hs[h.dataset.b] = b; setSizes("mc.paneh", hs); applyLayout(); };
  } else {
    const R = h.parentElement, L = R.previousElementSibling && [...R.parentElement.children].slice(0, [...R.parentElement.children].indexOf(R)).reverse().find(n => n.getClientRects().length);
    if (!L) return;
    const rl = L.getBoundingClientRect().width, rr = R.getBoundingClientRect().width, main = R.parentElement.getBoundingClientRect().width;
    const lS = L.classList.contains("colmain"), rS = R.classList.contains("colmain"), w0 = sizes("mc.colw");
    const others = [...R.parentElement.children].filter(n => n !== L && n !== R && n.tagName === "ASIDE" && !n.hidden).reduce((s, n) => s + n.getBoundingClientRect().width + 18, 0);
    const room = lS || rS ? main - others - SESS_MIN - 18 : rl + rr;  // a stack beside the sessions leaves them their minimum
    const pick = dx => {
      if (rS) return [Math.round(Math.max(COL_MIN, Math.min(room, rl + dx))), null];
      if (lS) return [null, Math.round(Math.max(COL_MIN, Math.min(room, rr - dx)))];
      const a = Math.round(Math.max(COL_MIN, Math.min(rl + rr - COL_MIN, rl + dx))); return [a, rl + rr - a];
    };
    const widths = dx => { const [a, b] = pick(dx), w = {...w0}; if (a !== null) w[L.dataset.col] = a; if (b !== null) w[R.dataset.col] = b; return w; };
    set = dx => { setSizes("mc.colw", widths(dx)); colTemplate(); };
    save = dx => { setSizes("mc.colw", widths(dx)); colTemplate(); };
  }
  h.classList.add("drag"); root.classList.add(row ? "row-drag" : "col-drag");
  const x0 = ev.clientX, y0 = ev.clientY, d = e => row ? e.clientY - y0 : e.clientX - x0;
  const move = e => set(d(e));
  const up = e => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); h.classList.remove("drag"); root.classList.remove("row-drag", "col-drag");
    save(d(e)); dispatchEvent(new Event("resize")); };
  addEventListener("pointermove", move); addEventListener("pointerup", up);
}
function splitReset(h) {  // a double click: the two beside the handle go back to their own sizes
  if (h.classList.contains("psplit")) { const hs = sizes("mc.paneh"); delete hs[h.dataset.a]; delete hs[h.dataset.b]; setSizes("mc.paneh", hs); applyLayout(); }
  else {
    const R = h.parentElement, w = sizes("mc.colw");
    for (const n of R.parentElement.children) if (n === R || n.nextElementSibling === R) {
      const col = n.dataset.col?.split("+") || [];
      while (col.length) { delete w[colKey(col)]; col.pop(); }
    }
    setSizes("mc.colw", w); setIbw(null); colTemplate();
  }
  dispatchEvent(new Event("resize"));
}
function wireSplits() {
  document.addEventListener("pointerdown", ev => { const h = ev.target.closest(".psplit, .csplit"); if (h && innerWidth > 1000) splitDrag(ev, h); });
  document.addEventListener("dblclick", ev => { const h = ev.target.closest(".psplit, .csplit"); if (h) splitReset(h); });
}
// PANE-5: a pane is moved by its title; the marks show where it would go; Esc or a drop outside leaves it
function paneDrag(ev, p) {
  if (ev.button !== 0 || ev.target.closest("button, a, input") || innerWidth <= 1000) return;
  const x0 = ev.clientX, y0 = ev.clientY;
  let on = false, best = null, mark = null, zones = [];
  const build = () => {
    const l = getLayout(), off = panesOff();
    zones = [];
    l.forEach((col, i) => {
      if (!shownPanes(col).length) return;
      const node = col[0] === "sessions" ? paneNode("sessions") : paneNode(col.find(q => !off.includes(q)) || col[0]).parentElement;
      if (!node || !node.getClientRects().length) return;
      const r = node.getBoundingClientRect();
      zones.push({to: {newCol: i}, x: r.left - 9, y: r.top, h: Math.min(r.height, innerHeight - r.top), v: true, hit: (x, y) => x >= r.left - 18 && x < r.left + 28 && y >= r.top && y <= r.bottom});
      zones.push({to: {newCol: i + 1}, x: r.right + 9, y: r.top, h: Math.min(r.height, innerHeight - r.top), v: true, hit: (x, y) => x > r.right - 28 && x <= r.right + 18 && y >= r.top && y <= r.bottom});
      // over the body of a column that cannot take the pane in it: the nearer side of that column
      if (col[0] === "sessions" || p === "sessions") {
        if (col.includes(p)) return;
        const mid = r.left + r.width / 2;
        zones.push({to: {newCol: i}, x: r.left - 9, y: r.top, h: Math.min(r.height, innerHeight - r.top), v: true, late: true, hit: (x, y) => x >= r.left && x < mid && y >= r.top && y <= r.bottom});
        zones.push({to: {newCol: i + 1}, x: r.right + 9, y: r.top, h: Math.min(r.height, innerHeight - r.top), v: true, late: true, hit: (x, y) => x >= mid && x <= r.right && y >= r.top && y <= r.bottom});
        return;
      }
      col.forEach((q, k) => {
        const n = paneNode(q); if (q === p || off.includes(q) || !n.getClientRects().length) return;
        const b = n.getBoundingClientRect(), mid = b.top + b.height / 2;
        zones.push({to: {col: i, at: k}, x: b.left, y: b.top - 5, w: b.width, hit: (x, y) => x >= b.left && x <= b.right && y >= b.top && y < mid});
        zones.push({to: {col: i, at: k + 1}, x: b.left, y: b.bottom + 1, w: b.width, hit: (x, y) => x >= b.left && x <= b.right && y >= mid && y <= b.bottom});
      });
    });
  };
  const move = e => {
    if (!on) {
      if (Math.hypot(e.clientX - x0, e.clientY - y0) < 6) return;
      on = true; build(); document.documentElement.classList.add("pane-drag");
      mark = el("div", {class: "drop-mark"}); document.body.append(mark); paneNode(p).classList.add("dragging");
    }
    best = zones.find(z => !z.late && z.hit(e.clientX, e.clientY)) || zones.find(z => z.late && z.hit(e.clientX, e.clientY)) || null;
    mark.hidden = !best;
    if (best) Object.assign(mark.style, best.v ? {left: best.x - 2 + "px", top: best.y + "px", width: "4px", height: best.h + "px"}
                                                : {left: best.x + "px", top: best.y + "px", width: best.w + "px", height: "4px"});
  };
  const end = drop => {
    removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("keydown", esc, true);
    if (!on) return;
    document.documentElement.classList.remove("pane-drag"); mark.remove(); paneNode(p).classList.remove("dragging");
    if (drop && best) { const l = getLayout(), n = layoutMove(l, p, best.to); if (JSON.stringify(n) !== JSON.stringify(l)) setLayout(n); }
  };
  const up = () => end(true), esc = e => { if (e.key === "Escape") { e.stopPropagation(); end(false); } };
  addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("keydown", esc, true);
}
function wireLanguage() {
  addEventListener("boardlanguagechange", () => {
    $("panelTools").setAttribute("aria-label", t("panesHead"));
    for (const p of PANES) setPanelCount(p, +$("badge-" + p).dataset.count);
  });
}
function setSide(on) {
  if (!on) {
    setSizes("mc.sideRestore", {off: panesOff(), ids: PANES});
    return setPanes(sides);
  }
  const saved = sizes("mc.sideRestore");
  if (Array.isArray(saved.off) && Array.isArray(saved.ids)) {
    const off = [...saved.off, ...defaultsOff.filter(p => !saved.ids.includes(p))];
    if (!sides.every(p => off.includes(p)) && setPanes(off)) return;
  }
  setPanes(defaultsOff);
}
// PANE-7: the views are Sessions' own, so their switch is in its title row; when the row is too narrow for it and the
// counts, it is one button, the view in use, and its menu holds the others
function fitViewSw() {
  const head = document.querySelector(".colmain > .ibhead"), sw = head && head.querySelector(".viewsw"), meta = $("sessCounts");
  if (!sw) return;
  const filters = $("boardFilters");
  head.classList.remove("short-power", "short-new");
  meta.classList.remove("folded");
  filters.hidden = true;
  sw.classList.remove("compact");
  if (!head.clientWidth) return;
  if (VIEW !== "board") {
    if (innerWidth <= 640) {  // PANE-19 (#587): the other views' header shortens too, as the Board's does
      head.classList.add("short-power");
      if (head.clientWidth < 440) head.classList.add("short-new");
    }
    if (innerWidth > 640 && (head.scrollWidth > head.clientWidth + 1 || meta.clientWidth < 90)) sw.classList.add("compact");
    return;
  }
  // PANE-7: keep the views directly accessible until even the short actions no longer fit.
  const crowded = control => head.scrollWidth > head.clientWidth + 1 || control.scrollWidth > control.clientWidth + 1;
  if (!crowded(meta)) return;
  meta.classList.add("folded");
  filters.hidden = false;
  if (crowded(filters)) head.classList.add("short-power");
  if (crowded(filters)) head.classList.add("short-new");
  if (crowded(filters)) sw.classList.add("compact");
}
function viewMenu(anchor) {
  chipMenu(anchor, [...[...document.querySelectorAll(".viewsw button")].map(b => [el("span", {class: "pm-i"}, icon(b.dataset.ic || "v" + b.dataset.view), t("view" + b.dataset.view[0].toUpperCase() + b.dataset.view.slice(1))), () => pickView(b.dataset.view)])]);
}
function wireViewSw() { if (window.ResizeObserver) new ResizeObserver(() => fitViewSw()).observe(document.querySelector(".colmain > .ibhead")); }
function paintViewBtns() {
  for (const b of document.querySelectorAll(".viewsw button")) {
    b.classList.toggle("on", b.dataset.view === VIEW);
    b.setAttribute("aria-pressed", String(b.dataset.view === VIEW));  // PANE-18 (#586): which view is on, said too
    const ic = "v" + b.dataset.view;
    if (b.dataset.ic !== ic) { b.dataset.ic = ic; b.replaceChildren(icon(ic)); }
  }
  fitViewSw();  // PANE-7: whether the switch fits is asked again on a view change, not only on a resize
}
// CARD-18: cards keep their order, whatever the sessions do: the terminal's tab order where the board knows it, then the
// rest (the Claude app, Terminal, tmux) in the order they came on the board; a new session comes at the end
function cardOrder(sessions, tabs) {
  const at = s => { const i = tabs.indexOf(s.tty); return i < 0 ? Infinity : i; };
  return [...sessions].sort((a, b) => at(a) - at(b) || (a.came || 0) - (b.came || 0) || String(a.entry.id).localeCompare(String(b.entry.id)));
}
function keyed(id, sig, make) {
  const c = NODES.get(id);
  if (c && c.sig === sig) return c.node;
  const node = make();
  NODES.set(id, {sig, node});
  return node;
}
// CARD-14: the cards are put in place without taking out those that stay: a card taken out between the press and the
// release of a click loses the click (the browser coming to the front redraws the front tab's card just then)
function syncKids(box, want) {
  const keep = new Set(want);
  for (const n of [...box.children]) if (!keep.has(n)) n.remove();
  want.forEach((n, i) => { if (box.children[i] !== n) box.insertBefore(n, box.children[i] || null); });
}
// CARD-40: filter the rendered rows only. Other panels and the waiting menu keep the full set.
let BOARD_FILTER = "";
const boardLane = s => s.lane;  // M-0a (#616): the status is the lane, snoozed too

function toggleBoardFilter(key) {
  BOARD_FILTER = BOARD_FILTER === key ? "" : key;
  refresh.local = true;
  refresh().finally(() => refresh.local = false);
}

function sessionCounts(lanes, matches) {
  const box = $("sessCounts"), board = VIEW === "board";
  const appMe = lanes.me.filter(s => s.host === "app").length;
  const counts = {me: 0, busy: 0, wait: 0, others: 0, done: 0, snoozed: 0};
  if (board) for (const s of matches) counts[boardLane(s)]++;
  const sig = JSON.stringify([LANG, board, BOARD_FILTER, $("bCollapse").hidden, $("bPower").hidden, counts, lanes.me.length, lanes.busy.length, lanes.wait.length, lanes.others.length, lanes.done.length, appMe]);
  if (box.dataset.sig === sig) return;
  const focused = box.contains(document.activeElement) ? document.activeElement.dataset.lane : null;
  box.dataset.sig = sig;
  box.classList.toggle("board-counts", board);
  const openWaits = ev => { ev.stopPropagation(); waitingMenu(ev.currentTarget); };
  const kids = [];
  if (board) {
    const menu = [], filters = $("boardFilters");
    filters.replaceChildren(t("rk_filter") + " ", gi("chevD"));  // #529
    filters.classList.toggle("active", !!BOARD_FILTER);
    filters.onclick = () => chipMenu(filters, menu);
    for (const [key, label] of Object.entries({me: "cntMe", busy: "cntBusy", wait: "cntWait", others: "cntOthers", done: "cntIdle", snoozed: "cntSnoozed"})) {
      if (["snoozed", "wait", "others"].includes(key) && !counts[key] && BOARD_FILTER !== key) continue;  // M-0a (#597): only when there are some
      const button = el("button", {class: "board-count", "data-lane": key, "aria-controls": "lSess",
        "aria-pressed": key === BOARD_FILTER, text: t(label, counts[key]), onclick: () => toggleBoardFilter(key)});
      button.disabled = !counts[key] && key !== BOARD_FILTER;
      kids.push(button);
      if (key === BOARD_FILTER) filters.replaceChildren(button.textContent + " ", gi("chevD"));
      menu.push(button.disabled ? button.textContent : [button.textContent, () => toggleBoardFilter(key), key === BOARD_FILTER ? gi("ok") : ""]);
      if (key === "me" && lanes.me.length) kids.push(el("button", {class: "board-count wait-list",
        "aria-label": t("cntMeHead"), title: t("cntMeTip"), onclick: openWaits}, gi("chevD")));
    }
    filters.title = filters.textContent;
    if (lanes.me.length || appMe) menu.push("-");
    if (lanes.me.length) menu.push([t("cntMeHead") + "…", () => waitingMenu(filters)]);
    if (appMe) menu.push([t("appNeeds", appMe), () => box.querySelector(".appneeds").click()]);
  } else {
    const cnt = [lanes.busy.length && t("cntBusy", lanes.busy.length), lanes.wait.length && t("cntWait", lanes.wait.length), lanes.others.length && t("cntOthers", lanes.others.length), lanes.done.length && t("cntIdle", lanes.done.length)].filter(Boolean).join(" · ");
    if (lanes.me.length) kids.push(el("button", {class: "cnt-me", text: t("cntMe", lanes.me.length), title: t("cntMeTip"), onclick: openWaits}));
    if (cnt) kids.push((kids.length ? " · " : "") + cnt);
  }
  if (appMe) kids.push(el("a", {class: "appneeds", href: "claude://code/needs-input", title: t("appNeedsTip")},
    " · ", icon("app"), " " + t("appNeeds", appMe)));
  box.replaceChildren(...kids);
  if (focused) box.querySelector('[data-lane="' + focused + '"]')?.focus({preventScroll: true});
  fitViewSw();
}

// CARD-33: the sessions that wait for me as a short list of what each waits for (its recap's next step, else its question);
// a click goes to the session; the order is the cards'
let WAITING = [];
// TURN-19 (#541): what is asked comes first: the last sentence that ends with "?" leads, the reasoning follows
function askFirst(q) {
  const parts = String(q || "").split(/(?<=[.!?…])\s+(?=\S)/), i = parts.map(p => /\?["'»”)]*$/.test(p)).lastIndexOf(true);
  return i > 0 ? [parts[i], ...parts.filter((_, j) => j !== i)].join(" ") : String(q || "");
}
function waitAsk(s) {
  if (s.starting) return t("st_" + s.starting);  // S-21: what the tab of a session that has not come up waits for
  if (s.asg) return t("asgNeed_" + s.asg.needs);  // ASG-7
  // TURN-17, TURN-18 (#395 step 4): a 👉 mark's words are the question, as written: identifiers kept (eu_west, #400)
  if (s.label && s.label.code === "question" && s.label.arg) return String(s.label.arg).replace(/[*`]/g, "").replace(/\s+/g, " ").trim();
  // TURN-7 (#459): a permission names its tool; a recap words a question only when it read the session's last words
  // (its cutoff): a slow recap of question A that arrives after the session asked B does not word B
  if (s.label && s.label.code === "permission" && s.label.arg) return meWhy(s.label);  // M-0h (#627 G): one wording
  const rc = RECAPS.get(s.entry.id);
  if (rc && rc.waits === "user" && rc.next && (!s.label || s.label.code === "question") && rc.cutoff && recapFresh(s, rc)) return rc.next;
  const p = (nowText(s.entry, "me") || "").split(/\n\s*\n/).filter(x => x.trim()).pop() || "";
  return p.replace(/[*_`#>]/g, "").replace(/\s+/g, " ").trim();
}
const cutTo = (x, n) => x.length > n ? x.slice(0, n - 1) + "…" : x;
const waitName = s => cutTo(sesTitle(s), 80);  // S-22 (#628): the headline
function waitingMenu(anchor) {
  chipMenu(anchor, [{head: t("cntMeHead")}, ...WAITING.map(s => [el("span", {class: "wm-i"},
    el("span", {class: "wm-n", text: waitName(s)}), el("span", {class: "wm-q", text: cutTo(waitAsk(s), 140)})), () => goTo(s)])]);
  if (CHIP_MENU) CHIP_MENU.menu.classList.add("wm-menu");
}
// PANE-3: Your turn: every session that waits for me, as the count over the cards says (M-8): first those that ask me
// something themselves (a question, a permission), then those that wait for an object of their card (its pull request,
// question or mail: the reason in place of the question); in each part the longest waiting first; a click goes there
// S-21 (#245): a session started here whose tab waits for the user (the trust question, a login, the limit, a settings
// error, no claude) is in Your turn; a click goes to its tab. "Still starting" is not a wait.
// ASG-7 (#695): an assignment that needs the user (the server decides which: not delivered and still on the card, too
// long in the queue) is a row of Your turn, with what can be done about it there
function assignTurn(d) {
  return Assignments.needing().map(a => {  // ASG-21: as the module has them from this state
    const s = (d.live || []).find(x => x.entry && x.entry.id === a.sid);
    return {entry: {id: "asg:" + a.id}, name: s ? sesName(s) : a.sid.slice(0, 8), tty: s && s.tty, app_id: s && s.app_id, link: s && s.link,
      lane: "me", label: null, asg: a, status_since: a.needs_at};
  });
}
function asgAct(a, act) {
  return api("/api/assignments/act", {id: a.id, act}).then(r => { if (act === "send") askDone(r, [], a.sid); else toast(t("strandDropped")); refresh(); })
    .catch(x => toast(x.message));
}
// ASG-9: "Another session…": the other live sessions, the user picks; the task goes there instead
function asgElse(anchor, a) {
  const can = ((LAST && LAST.live) || []).filter(x => x.entry && x.entry.id !== a.sid);  // one that cannot take a text says so (AG-3)
  chipMenu(anchor, [{head: t("asgPick")}, ...can.map(x => [sesName(x), () => api("/api/assignments/act", {id: a.id, act: "move", to: x.entry.id})
    .then(r => { askDone(r, [x], x.entry.id); refresh(); }).catch(e => toast(e.message))])]);
}
function asgBtns(s) {
  const b = (text, act) => el("button", {class: "rs-hand", text: t(text), onclick: ev => { ev.stopPropagation(); act === "move" ? asgElse(ev.currentTarget, s.asg) : asgAct(s.asg, act); }});
  return s.asg.needs === "failed" || s.asg.needs === "unsure" ? [b("asgAgain", "send"), b("asgElse", "move"), b("asgDrop", "drop")] : [b("asgElse", "move"), b("asgUnqueue", "drop")];
}
function startingTurn(d) {
  const st = d.starting || {}, title = sid => { const o = [...OPS.values()].find(x => x.sid === sid); return (o && o.title) || sid.slice(0, 8); };
  return Object.entries(st).filter(([, x]) => x.why !== "starting")
    .map(([sid, x]) => ({entry: {id: sid}, name: title(sid), tty: x.tty, status_since: x.since, starting: x.why, label: null}));
}
function renderTurn(ss) {
  const now = Date.now() / 1000, byObj = s => /_waits$/.test((s.label || {}).code || ""), since = (a, b) => (a.status_since || 0) - (b.status_since || 0);
  const row = (s, q, obj) => [s, waitName(s), ago(Math.max(0, now - (sinceOf(s) || now))), cutTo(q, 240), obj, obj && s.via ? ((rowHanded("t:" + s.via.sig) || {}).sid === s.entry.id ? 2 : 1) : 0];
  const rows = [...ss.filter(s => !byObj(s)).sort(since).map(s => row(s, askFirst(waitAsk(s)), false)),
                ...ss.filter(byObj).sort(since).map(s => row(s, meWhy(s.label), true))];  // M-0h (#627 G): the Board's words for why
  const sig = LANG + "|" + JSON.stringify(rows.map(r => [r[0].entry.id, ...r.slice(1)]));  // the hand-over state (r[5]) too
  const box = $("lTurn");
  setPanelCount("turn", rows.length);
  $("nTurn").textContent = rows.length || "";
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  // a session that waits for an object of its card: its news can be handed to it ("Hand over", a ⌘-click), once a state
  const hand = s => { const k = "t:" + s.via.sig; if (RS_FLIGHT.has(k)) return; RS_FLIGHT.add(k);
    Promise.resolve(s.via.ask(s.entry.id, k)).then(ok => { if (ok === true) { box.dataset.sig = ""; renderTurn(ss); goTo(s); } }).finally(() => RS_FLIGHT.delete(k)); };
  box.replaceChildren(...(rows.length ? rows.map(([s, name, age, q, obj, can]) => el("div", {class: "tr-row" + (obj ? " tr-obj" : ""),
    title: q || null, onclick: ev => can === 1 && isCmd(ev) ? hand(s) : goTo(s),
    tabindex: 0, onkeydown: ev => { if (ev.key === "Enter" && ev.target === ev.currentTarget) { ev.preventDefault(); can === 1 && isCmd(ev) ? hand(s) : goTo(s); } }},
    el("span", {class: "dot"}), el("span", {class: "tr-n", text: name}),
    el("span", {class: "tr-t"}, ...(s.asg ? asgBtns(s) : []), can === 1 ? el("button", {class: "rs-hand", text: t("rsHand"), title: t("rsTipHand", name, CMD), onclick: ev => { ev.stopPropagation(); hand(s); }})
      : can === 2 ? handedMark(rowHanded("t:" + s.via.sig), name) : null, el("span", {class: "tr-age", text: age, title: t("turnAgeTip")})),
    q ? el("span", {class: "tr-q", text: q}) : null))
    : [el("div", {class: "tr-empty", text: t("turnEmpty")})]));
}
// NOTE-1, NOTE-2, NOTE-4 (#672, #690): Your turn's notifications. What is news, which tab tells it and the notification's
// tag are the Notifications module's (static/js/state/notifications.js, G56); here, the browser's side: what is in front,
// the tabs' shared record (localStorage, under the lock all the board's tabs share: Web Locks, #703), and showing and
// closing the browser's notifications (one for one session, its name and what it asks; one for several, how many and
// their names; a click brings the board up and, for one, goes to that session as a click on its row)
const NOTE_SHOWN = new Map();  // #680: the browser's notification shown for each session, and "*" for several
const notifyOn = () => { try { return localStorage.getItem("mc.notify") === "1" && "Notification" in window && Notification.permission === "granted"; } catch (_) { return false; } };
function tabInFront() { return document.visibilityState === "visible" && document.hasFocus(); }
function boardInFront(now = Date.now()) {  // NOTE-4: a tab in front says so to the others (mc.noteFocus), renewing it
  if (tabInFront()) { try { localStorage.setItem("mc.noteFocus", String(now)); } catch (_) {} return true; }
  try { return Notifications.inFront(localStorage.getItem("mc.noteFocus"), now); } catch (_) { return false; }
}
function noteClaim(keys, now = Date.now()) {  // -> the waits this tab tells: no tab claimed them before (mc.noteTags)
  let tags = {}; try { tags = JSON.parse(localStorage.getItem("mc.noteTags") || "{}") || {}; } catch (_) {}
  const r = Notifications.claim(keys, tags, now);
  try { localStorage.setItem("mc.noteTags", JSON.stringify(r.tags)); } catch (_) {}
  return r.mine;
}
const noteLocked = fn => navigator.locks ? navigator.locks.request("mc.noteTags", fn) : Promise.resolve(fn());
function wireNoteFocus() { addEventListener("blur", () => { try { localStorage.removeItem("mc.noteFocus"); } catch (_) {} }); }
function notifyTurn(ss) {  // -> a promise, settled once the notification (if any) is shown
  const byId = new Map(ss.map(s => [s.entry.id, s]));
  const r = Notifications.look(ss.map(s => ({id: s.entry.id, since: sinceOf(s) || s.status_since || 0, tty: s.tty})), {visible: boardInFront(), front: FRONT});
  notifyBell();
  if (!r.news.length || !notifyOn()) return Promise.resolve();
  return noteLocked(() => { const mine = new Set(noteClaim(r.news.map(id => r.waits[id]))); notifyShow(r.news.filter(id => mine.has(r.waits[id])).map(id => byId.get(id)), r.waits); });
}
function notifyShow(news, waits) {
  const p = Notifications.plan(news.map(s => s.entry.id), waits);
  if (!p) return;
  const one = p.one && news[0];
  const old = NOTE_SHOWN.get(p.key); if (old) old.close();  // #680: the one shown before for it is closed: none pile up
  const n = new Notification(one ? t("noteOne", waitName(one)) : t("noteMany", news.length),
    {body: one ? cutTo(askFirst(waitAsk(one)) || meWhy(one.label) || "", 180) : news.map(waitName).join(", "), tag: p.tag, icon: "/images/icon-192.png", silent: false});  // NOTE-3
  NOTE_SHOWN.set(p.key, n);
  n.onclick = () => { window.focus(); n.close(); if (one) goTo(one); };
}
function notifyBell() {  // NOTE-2: the switch, beside Your turn's count; the browser asks its permission on the first click
  const b = $("bNotify");
  if (!("Notification" in window)) { b.hidden = true; return; }
  if (b.hidden) { b.hidden = false; b.replaceChildren(icon("bell")); b.onclick = notifyToggle; }
  const on = notifyOn();
  b.classList.toggle("on", on); b.setAttribute("aria-pressed", on ? "true" : "false");
  b.title = t(on ? "noteOnTip" : Notification.permission === "denied" ? "noteDeniedTip" : "noteOffTip");
}
async function notifyToggle() {
  if (notifyOn()) { try { localStorage.setItem("mc.notify", "0"); } catch (_) {} notifyBell(); return; }
  const p = Notification.permission === "default" ? await Notification.requestPermission() : Notification.permission;
  if (p !== "granted") { toast(t("noteDeniedTip")); notifyBell(); return; }
  try { localStorage.setItem("mc.notify", "1"); } catch (_) {}
  notifyBell(); toast(t("noteOnTip"));
}
function sigOf(s) { const {status_since, ...rest} = s; return JSON.stringify([VIEW, rest, (RECAPS.get(s.entry.id) || {}).at, s.lane === "busy" ? 0 : status_since, OPEN.has(s.entry.id), s.tty && s.tty === FRONT.tty ? !!FRONT.front : null, [...CHAINS].filter(k => k.startsWith(s.entry.id + "|")), treeSig(s.entry.id)]); }

// the aurora theme's sky: now and then a falling star, each one different, and once in a while a satellite
function sky() {
  const calm = matchMedia("(prefers-reduced-motion: reduce)"), rnd = (a, b) => a + Math.random() * (b - a);
  const on = () => document.documentElement.dataset.theme === "aurora" && !document.hidden && !calm.matches;
  const fly = (node, frames, ms) => { document.body.append(node); node.animate(frames, {duration: ms, easing: "linear"}).onfinish = () => node.remove(); };
  function meteor() {
    const ball = Math.random() < .08;  // a rare bright one, longer and slower
    const len = ball ? rnd(200, 320) : rnd(50, 190), w = ball ? 2.5 : Math.random() < .3 ? 1 : 1.5;
    const down = rnd(12, 65), ang = Math.random() < .3 ? 180 - down : down;  // most fall to the right, some to the left
    const dist = rnd(len * 1.2, len * 2.8), rad = ang * Math.PI / 180, ms = ball ? rnd(1400, 2200) : rnd(350, 1300);
    const x = rnd(.08, .92) * innerWidth, y = rnd(.04, .5) * innerHeight, dx = Math.cos(rad) * dist, dy = Math.sin(rad) * dist;
    const at = (px, py, k) => `translate(${px}px, ${py}px) rotate(${ang}deg) scaleX(${k})`;
    const m = el("div", {class: "sky-m", style: `left:${-len}px;width:${len}px;height:${w}px`});
    fly(m, [{opacity: 0, transform: at(x, y, .2)}, {opacity: ball ? 1 : rnd(.45, .95), offset: .2}, {opacity: 0, transform: at(x + dx, y + dy, 1)}], ms);
  }
  function satellite() {
    const ltr = Math.random() < .5, y0 = rnd(.05, .45) * innerHeight, y1 = Math.max(10, y0 + rnd(-.2, .2) * innerHeight);
    const x0 = ltr ? -10 : innerWidth + 10, x1 = ltr ? innerWidth + 10 : -10, o = rnd(.4, .65);
    const frames = [{opacity: 0, transform: `translate(${x0}px, ${y0}px)`}, {opacity: o, offset: .04}, {opacity: o, offset: .96}, {opacity: 0, transform: `translate(${x1}px, ${y1}px)`}];
    if (Math.random() < .25) {  // a flare: the sun glints off it for a moment
      const f = rnd(.3, .7), at = k => `translate(${x0 + (x1 - x0) * k}px, ${y0 + (y1 - y0) * k}px)`;
      frames.splice(2, 0, {opacity: o, offset: f - .02, transform: at(f - .02)}, {opacity: 1, offset: f, transform: at(f) + " scale(2.2)"}, {opacity: o, offset: f + .02, transform: at(f + .02)});
    }
    fly(el("div", {class: "sky-s"}), frames, rnd(40, 75) * 1000);
  }
  (function nextMeteor() {
    if (on()) { meteor(); if (Math.random() < .15) setTimeout(meteor, rnd(250, 900)); }
    setTimeout(nextMeteor, rnd(12, 55) * 1000);
  })();
  setTimeout(function nextSat() { if (on()) satellite(); setTimeout(nextSat, rnd(150, 360) * 1000); }, rnd(30, 120) * 1000);
}
let LAST = null, FRONT = {};
function setFront(f) { FRONT = f; }  // G58: the terminal in front, set by its owner
// CFG-14: what a change of the sources gave the user, from the board's own data: the Radar still checking, a source's
// error, or what the Radar holds now by action ("Radar: Review 3 · My PRs 1"); nothing for a change of anything else
const CC_SOURCES = /^(jira|bitbucket|github|gmail|exchange|ical|slack|teams|linear|teamcity|gitlab|gitea|jenkins|prs|mail|calendar|lists|questions|issues)\b/;
function ccResult(ch) {
  if (!(ch.changes || []).some(c => CC_SOURCES.test(c.path || ""))) return "";
  const src = (LAST && LAST.radar && LAST.radar.sources) || [];
  if (!src.length) return "";
  if (src.some(s => s.failed)) return t("rsSourceError");
  if (src.some(s => !s.ts || s.ts < ch.ts)) return t("ccRadarChecking");  // not polled since the change yet
  const needs = inboxNeeds().filter(o => !o.old);
  const parts = RS_ACTIONS.map(a => [a, needs.filter(o => actionOf(o) === a).length]).filter(([, n]) => n).map(([a, n]) => t("rsAct_" + a) + " " + n);
  return parts.length ? t("ccRadarNow", parts.join(" · ")) : t("ccRadarEmpty");
}
// CFG-15: a newer version of the board is on disk while this one runs: say so, offer the restart; CFG-18: else a newer
// one on GitHub: say so, offer the update. One strip; each hidden until the next version (its own mark: hiding "is out"
// does not hide "installed")
function updBanner(u) {
  const b = $("updBanner"), seen = k => { try { return localStorage.getItem(k) || ""; } catch (_) { return ""; } };
  const hide = (k, v) => el("button", {class: "mini", text: "×", title: t("updHide"), onclick: () => { try { localStorage.setItem(k, v); } catch (_) {} b.hidden = true; }});
  if (u && u.newer && u.newer !== seen("mc.updSeen")) {
    b.replaceChildren(el("span", {text: t("updNewer", u.newer, u.version)}), el("span", {class: "sp"}),
      el("button", {class: "mini primary", text: t("updRestart"), onclick: () => updRestart()}), hide("mc.updSeen", u.newer));
  } else if (u && !u.newer && u.out && u.out !== seen("mc.updOutSeen")) {
    b.replaceChildren(el("span", {text: t("updOut", u.out, u.version)}),
      ...(u.notes ? [el("a", {class: "upd-notes", href: u.notes, target: "_blank", rel: "noopener", text: t("updNotes")})] : []), el("span", {class: "sp"}),
      el("button", {class: "mini primary", text: t("updGet"), onclick: ev => updGet(u.out, ev.currentTarget)}), hide("mc.updOutSeen", u.out));
  } else { b.hidden = true; return; }
  b.hidden = false;
}
async function updGet(v, btn) {  // CFG-18: Claude Code fetches the new version, then the board starts again on it
  if (btn) btn.disabled = true;
  toast(t("updGetting", v));
  await updRestart("/api/update/get");
  if (btn) btn.disabled = false;
}
async function updRestart(path = "/api/update/restart") {  // the board starts again on the newer version; the page comes back when it answers
  const r = await api(path, {}).catch(x => { toast(x.message); return null; });
  if (!r || r.result !== "restarting") return;
  toast(t("updRestarting", r.version));
  for (let i = 0; i < 60; i++) {
    await new Promise(res => setTimeout(res, 1000));
    if (await boardVersion() === r.version) return location.reload();
  }
}
// CFG-17: the page follows the board: when the board answers with another version than the one this page came from
// (it started again on an update), the page loads anew, so its styles and scripts are the new ones; not while a window
// is open, a search is typed or a pane is being moved: then at the next look
let PAGE_VER = null, pageReload = () => location.reload();
function pageBusy() {
  const a = document.activeElement;
  return [...document.querySelectorAll("dialog")].some(d => d.open) || document.documentElement.classList.contains("pane-drag")
    || !!(a && (a.tagName === "TEXTAREA" || a.tagName === "INPUT" && a.value));
}
async function verCheck() {
  const v = await boardVersion();
  if (!v) return;
  if (!PAGE_VER) { PAGE_VER = v; return; }
  if (v !== PAGE_VER && !pageBusy()) pageReload();
}
function cfgBanner(ch) {  // Claude changed the config lately: what and why, what it gave (CFG-14), undo
  const b = $("cfgBanner");
  let seen = ""; try { seen = localStorage.getItem("mc.cfgSeen") || ""; } catch (_) {}
  setCfgNews(ch);
  if (!ch || ch.id === seen) { b.hidden = true; return; }
  const n = (ch.changes || []).length, list = (ch.changes || []).map(c => c.path + ": " + JSON.stringify(c.old) + " → " + JSON.stringify(c.new)).join("\n");
  const ok = () => { try { localStorage.setItem("mc.cfgSeen", ch.id); } catch (_) {} b.hidden = true; };
  const got = ccResult(ch);
  b.replaceChildren(el("span", {text: t("ccChanged")}), el("span", {class: "why", text: ch.why}), el("span", {class: "meta", title: list, text: t("ccChanges", n)}),
    ...(got ? [el("span", {class: "cc-got", text: got})] : []), el("span", {class: "sp"}),  // #264: a null child is the text "null"
    el("button", {class: "mini", text: t("ccUndo"), onclick: () => api("/api/cc/undo", {id: ch.id}).then(() => { ok(); toast(t("ccUndone")); refresh(); }).catch(x => toast(x.message))}),
    el("button", {class: "mini", text: t("ccOk"), onclick: ok}));
  b.hidden = false;
}
function consentBanner(ask) {  // SEC-4: other people's text goes to the model only after the user's yes, asked once here
  const b = $("consentBanner");
  if (!ask) { b.hidden = true; return; }
  const say = yes => api("/api/radar/consent", {yes}).then(() => { b.hidden = true; if (!yes) toast(t("csNoDone")); refresh(); }).catch(x => toast(x.message));
  // #217: one short question and the buttons; what is sent is one click away (and in the link's tip)
  const what = el("div", {class: "cs-what meta", text: t("csWhat"), hidden: true});
  const more = el("a", {href: "#", class: "cs-more", text: t("csMore"), title: t("csWhat"),
    onclick: ev => { ev.preventDefault(); what.hidden = !what.hidden; }});
  b.replaceChildren(el("span", {class: "cs-ask", text: t("csAsk")}), more, el("span", {class: "sp"}),
    el("button", {class: "mini", text: t("csYes"), onclick: () => say(true)}), el("button", {class: "mini", text: t("csNo"), onclick: () => say(false)}), what);
  b.hidden = false;
}
function modelBanner(w) {  // SEC-15: the model can't be asked now (the limit, no login, no claude): what waits, until when, Retry
  const b = $("modelBanner");
  if (!w) { b.hidden = true; b.dataset.sig = ""; return; }
  const sig = w.kind + w.until + LANG;
  if (b.dataset.sig === sig && !b.hidden) return;
  b.dataset.sig = sig;
  const at = new Date(w.until * 1000).toLocaleTimeString(LANG, {hour: "2-digit", minute: "2-digit"});
  b.replaceChildren(el("span", {class: "mw-say", title: w.text, text: agentWords(t("mw_" + w.kind, at).replace(AGENT_NAMES[CFG.helper] || "Claude", "Claude"), w.agent)}), el("span", {class: "sp"}),
    el("button", {class: "mini", text: t("mwRetry"), onclick: () => api("/api/model/retry", {}).then(() => { b.hidden = true; toast(t("mwRetried")); }).catch(x => toast(x.message))}));
  b.hidden = false;
}
// M-8: a session waits for me when its own turn is mine, or when an object in its card waits for me (the server's
// needs_me): a pull request, a list's item or a mail; the label names the object
function sessionTurn(s0, prs, mails, waits) {
  const tm = (s0.entry || {}).turn_mark;
  // TURN-1, TURN-15 (#459): a question waits since the answer that asks: the one a 👉 marks (a repair's original
  // too), or the last words TURN-6 read; not since the session went quiet
  if (s0.lane === "me" && (s0.label || {}).code === "question")
    return {lane: s0.lane, label: s0.label, status_since: (tm && tm.mark === "👉" ? tsSec(tm.since) : tsSec((s0.entry || {}).last_text_ts)) || s0.status_since};
  if (!["done", "wait", "others", "snoozed"].includes(s0.lane)) return {lane: s0.lane, label: s0.label};  // M-0a (#597, #601, #616): a waiting or snoozed one too
  // TURN-8, TURN-18 (#457): a recap decides nothing, it only words (REC-6a, waitAsk): the session's own mark holds its
  // card's objects (⏳ ✅ 💡, #455) until they have news after it; with no mark, an object that waits for me makes the
  // session wait
  const held = !!(tm && tm.mark && tm.mark !== "👉"), heldAt = held ? tsSec(tm.since) : 0;
  const news = at => !held || at() > heldAt;  // at: the object's news time, asked only when a mark holds
  const pr = prs.find(p => waitsForMe(p) && news(() => p.updated || 0)), it = waits.map(w => w[1]).find(x => waitsForMe(x) && news(() => tsSec(x.when))),
    m = mails.find(x => waitsForMe(x) && news(() => tsSec(x.received)));
  // via: what it waits for, so Your turn can hand it over (PANE-3); the sig says which state of it
  // TURN-1 (#457): since when it waits is the reason's time, the object's news, not the session's quiet
  // M-9 (#457): a snoozed session is out of my turn with its objects too; they keep their place on the Radar
  if ((pr || it || m) && s0.snooze) {  // TURN-5 (#459): its own question stays the primary reason, the objects after it
    const o = pr && !(s0.label || {}).snoozed ? {code: "pr_waits", arg: prShort(pr), sig: "pr:" + pr.key + ":" + pr.updated} : null;
    return {lane: "snoozed", label: {...(o ? {code: o.code, arg: o.arg} : s0.label), snoozed: true}, via: o ? {sig: o.sig, ask: (sid, row) => prAsk(pr, undefined, sid, false, row)} : undefined};
  }
  if (pr) return {lane: "me", label: {code: "pr_waits", arg: prShort(pr)}, status_since: pr.updated || s0.status_since, via: {sig: "pr:" + pr.key + ":" + pr.updated, ask: (sid, row) => prAsk(pr, undefined, sid, false, row)}};
  if (it) { const name = waits.find(w => w[1] === it)[0];
    return {lane: "me", label: {code: "q_waits", arg: (it.key ? it.key + " · " : "") + (it.who || it.title || "")}, status_since: tsSec(it.when) || s0.status_since, via: {sig: "f:" + name + ":" + it.id + ":" + (it.sig || ""), ask: (sid, row) => feedAsk(name, it, sid, row)}}; }
  if (m) return {lane: "me", label: {code: "mail_waits", arg: m.subject || ""}, status_since: tsSec(m.received) || s0.status_since, via: {sig: "m:" + m.id, ask: (sid, row) => mailAsk(m, sid, row)}};
  return {lane: s0.lane, label: s0.label};
}
// RAD-18: what I have done leaves the Radar and Your turn soon. The page reads a source again as soon as the board has
// read it (each source's last read comes with the state, every 3 seconds), not at its own slower pace; and back on
// the board after a while away (I may have answered, approved or merged elsewhere) every source is read now, at most
// once in 30 seconds
const SRC_TS = {}, BACK = {away: 0, at: 0}, AWAY_MIN = 5000, BACK_GAP = 30000;
function followSources(src) {
  const load = new Set();
  for (const s of src || []) {
    const was = SRC_TS[s.name];
    SRC_TS[s.name] = s.ts;
    if (was !== undefined && was !== s.ts) load.add({prs: loadPrs, mail: loadMail, calendar: loadCal}[s.name] || loadFeeds);
  }
  load.forEach(f => f());
  return load.size;
}
function pageAway(now = Date.now()) { if (!BACK.away) BACK.away = now; }
function pageBack(now = Date.now()) {
  const was = BACK.away;
  BACK.away = 0;
  if (!was || now - was < AWAY_MIN || now - BACK.at < BACK_GAP) return false;
  BACK.at = now;
  checkSources(false);  // the page follows the new reads by followSources
  return true;
}
// RAD-19: the header's ↻ checks every source. It spins until each source on has finished a read that began after the
// check was asked (a read already going then does not count), not for a set time; one still out after CHECK_MAX is
// named, when the user asked. Its tip: each source, when it was read last, and whether that read failed.
const CHECK = {at: 0, t0: 0, asked: false}, CHECK_MAX = 120000;
let SOURCES = [];
const srcName = s => t("src_" + s.name) === "src_" + s.name ? s.name : t("src_" + s.name);
async function checkSources(asked = true) {
  if (CHECK.at && asked) return;  // one check at a time
  const r = await api("/api/refresh", {}).catch(x => { if (asked) toast(x.message); return null; });
  if (!r) return showCheck();
  Object.assign(CHECK, {at: r.at || Date.now() / 1000, t0: Date.now(), asked: asked || CHECK.asked});
  showCheck();
}
function showCheck(src = SOURCES, now = Date.now()) {
  const out = CHECK.at ? src.filter(s => (s.began || 0) < CHECK.at) : [];
  if (CHECK.at && (!out.length || now - CHECK.t0 > CHECK_MAX)) {
    if (out.length && CHECK.asked) toast(t("checkLate", out.map(srcName).join(", ")));
    Object.assign(CHECK, {at: 0, t0: 0, asked: false});
  }
  const busy = !!CHECK.at, hm = at => new Date(at * 1000).toLocaleTimeString(LANG, {hour: "2-digit", minute: "2-digit"});
  const line = s => srcName(s) + ": " + (busy && out.includes(s) ? t("checkNow") : (s.ts ? hm(s.ts) : t("checkNever")) + (s.failed ? ", " + t("checkFailed") : ""));
  const b = $("bCheck");
  if (b) { b.classList.toggle("spinning", busy); b.title = [t(busy ? "checkBusy" : "checkSrc"), ...src.map(line)].join("\n"); }
  return busy;
}
function wireAway() {
  addEventListener("blur", () => pageAway()); addEventListener("focus", () => pageBack());
  document.addEventListener("visibilitychange", () => document.hidden ? pageAway() : pageBack());
}
// SPD-6 (#244): one state request at a time; a refresh asked while one runs is folded into one more after it
function stateGet() {
  if (stateGet.p) { stateGet.again = true; return stateGet.p; }
  stateGet.p = api("/api/state").finally(() => {
    stateGet.p = null;
    if (stateGet.again) { stateGet.again = false; setTimeout(() => paceKick(), 0); }
  });
  return stateGet.p;
}
// SPD-6: the pace follows the board: 1 s while an operation runs, 3 s while Claude works, 6 s when every session
// waits, 30 s in a background tab; a tab that comes back refreshes at once
function statePace() {
  if (document.hidden) return 30000;
  if (OPS.size) return 1000;
  return LAST && (LAST.live || []).some(s => s.lane === "busy") ? 3000 : 6000;
}
let PACE_WAKE = null;
function paceKick() { if (PACE_WAKE) PACE_WAKE(); }
async function paceLoop() {
  for (;;) {
    await refresh();
    await new Promise(r => { const tm = setTimeout(r, statePace()); PACE_WAKE = () => { clearTimeout(tm); r(); }; });
    PACE_WAKE = null;
  }
}
function wirePace() { addEventListener("visibilitychange", () => { if (!document.hidden) paceKick(); }); }
// ASG-6, ASG-21: a state's assignments go to their module; what it says of this tab's own hand-overs is told here
function assignmentsFrom(list, now) {
  const r = Assignments.fromState(list, now);
  for (const [key, name] of r.say) toast(t(key, name));
  return r.changed;
}
async function refresh() {
  try {
    const d = LAST && refresh.local ? LAST : await stateGet();
    LAST = d; FRONT = d.front || {};
    setRecaps(new Map((d.recaps || []).map(x => [x.sid, x])));  // REC-5: the cards show them
    if (!refresh.local && assignmentsFrom(d.assignments)) { const tb = $("lTurn"); if (tb) tb.dataset.sig = ""; }  // ASG-6: before the rows are drawn
    if (!refresh.local) {
      followSources(d.radar && d.radar.sources);
      SOURCES = (d.radar && d.radar.sources) || []; showCheck();
      cfgBanner(d.cfg_change);
      consentBanner(d.check_ask);
      modelBanner(d.model_wait);
      updBanner(d.update);
      const cp = d.cfg_problems || [];  // the config file's problems (a hand edit too): shown with the sources' errors
      if (JSON.stringify(cp) !== JSON.stringify(CFGPROB)) { setCfgProb(cp); setTimeout(renderInbox); }
      if (CFGVER && d.cfg_version && d.cfg_version !== CFGVER && !$("dSettings").open) setTimeout(() => applyConfig().catch(() => {}));
      if (d.cfg_version && !$("dSettings").open) setCfgVer(d.cfg_version);
    }
    loadSuggest();  // CFG-27: at most once a minute
    if (Radar.fromState(d.dismissed)) setTimeout(renderInbox);  // M-9, G57: the Radar module holds what is seen
    if (!refresh.local && JSON.stringify(d.radar) !== refresh.radar) { refresh.radar = JSON.stringify(d.radar); setTimeout(renderInbox); }  // RAD-14
    const lanes = {me: [], busy: [], wait: [], others: [], done: [], snoozed: []}, own = ownersIndex();  // SPD-6: one pass over the sources, not one per card
    for (const s0 of d.live) {  // a copy: LAST is re-rendered on local refreshes
      const id = s0.entry.id, s = {...s0, prs: own.prs.get(id) || [], mails: own.mails.get(id) || [], waits: own.waits.get(id) || []};
      Object.assign(s, sessionTurn(s0, s.prs, s.mails, s.waits));
      lanes[s.lane].push(s);
    }
    const liveIds = new Set(d.live.map(x => x.entry.id));
    // a session resumed or closed moves between the live cards and the archive at once, not on the next archive poll
    const liveKey = [...liveIds].sort().join(",");
    if (refresh.liveKey !== undefined && refresh.liveKey !== liveKey) { loadArchive(); dispatchEvent(new Event("sessionschanged")); }
    refresh.liveKey = liveKey; setLiveIds(liveIds);
    opsCheck(liveIds);  // a session being opened or closed: there now, or gone
    const kept = keepOpen(OPEN, liveIds);  // a closed session's card is gone, and so is its open state
    if (kept.size !== OPEN.size) { setOpen(kept); saveOpen(); }
    const keptTree = keepTree(TREE, liveIds);  // and what of its tree was open, and its chain graphs
    if (Object.keys(keptTree).length !== Object.keys(TREE).length) { setTree(keptTree); saveTree(); }
    const keptChains = new Set([...CHAINS].filter(k => k.startsWith("a:") || liveIds.has(k.split("|")[0])));
    if (keptChains.size !== CHAINS.size) { setChains(keptChains); try { localStorage.setItem("mc.chains", JSON.stringify([...CHAINS])); } catch (_) {} }
    const all = cardOrder([...lanes.me, ...lanes.busy, ...lanes.wait, ...lanes.others, ...lanes.done, ...lanes.snoozed], (d.front && d.front.order) || []);
    const matches = qFirst(all, sessHit);
    SEARCH.sess = matches.length;
    const shown = VIEW === "board" && BOARD_FILTER ? matches.filter(s => boardLane(s) === BOARD_FILTER) : matches;
    const nodes = [...shown.map(s => keyed("L" + s.entry.id, sigOf(s), () => liveCard(s))),
      ...[...OPS.values()].filter(o => o.kind !== "close").map(opNode)];  // where the new card will come: the end of the grid
    const box = $("lSess");
    // no sessions: say so, unless the switched-off bar above already says why
    const want = nodes.length ? nodes : all.length ? [el("div", {class: "empty", text: t("nothingFound")})] : LAST && LAST.power ? [] : [el("div", {class: "empty", text: t("empty")})];
    if (VIEW === "map" && shown.length) {  // CARD-21: the same sessions as one picture, changed in place (CARD-26, CARD-27)
      const root = mapView(shown);
      if (box.children.length !== 1 || box.firstChild !== root) box.replaceChildren(root);
      mapApply();
    } else {
      syncKids(box, want);
    }
    keepMenu();  // its chip was drawn again: the menu is the new one's, or none left hanging
    if (VIEW !== "map") cardHeights(box);
    opsPaint();  // the steps on the placeholders, and a closing session's card dimmed again after drawing
    $("nSess").textContent = shown.length === all.length ? all.length : shown.length + " / " + all.length;
    WAITING = lanes.me;  // CARD-33: what the count of waiting sessions opens
    renderTurn([...lanes.me, ...startingTurn(d), ...assignTurn(d)]);  // S-21, ASG-7
    notifyTurn([...lanes.me, ...startingTurn(d), ...assignTurn(d)]);  // NOTE-1
    // CARD-16: one button folds every open card; it is there while a card is open
    const anyOpen = [...OPEN].some(k => !k.startsWith("grp:")) || CHAINS.size > 0;
    if ($("bCollapse").hidden === anyOpen) $("bCollapse").hidden = !anyOpen;
    const nMe = lanes.me.length + inboxNeeds().filter(o => !o.old).length;
    document.title = (nMe ? `(${nMe}) ` : "") + "MY CENTER";
    renderPower(d.power, d.live.length, d.power_on);
    sessionCounts(lanes, matches);
    renderRecaps(d.recaps || [], Object.values(lanes).flat());  // #627 B: the sessions as every view has them, sessionTurn's lane
    requestAnimationFrame(followFront);
    offline(null);
  } catch (x) { offline(x.message); }
}
// SPD-6a (#612): while the state cannot be had (an error, no answer in time) a steady mark in the header says the board
// shows what it last had; the first failure also toasts. It goes with the next answer.
function offline(why) {
  let m = $("offline");
  if (why === null) { if (m) m.remove(); return; }
  if (!m) {
    toast(t("serverDown", why));
    m = el("span", {id: "offline", role: "status"}, gi("x"), " " + t("offlineMark"));
    document.querySelector("header h1").after(m);
  }
  m.title = t("serverDown", why);
}
// ---- the card of the terminal's current tab, when it is off screen ----
// another tab comes to the front: the board scrolls to its card, unless the board was used in the last 20 seconds
// (it does not pull the page away from what is being read); still off screen: a pointer at that edge scrolls to it
let FOLLOW = {tty: undefined, used: 0};
function wireFollow() { for (const ev of ["wheel", "mousedown", "keydown", "touchstart"]) addEventListener(ev, () => { FOLLOW.used = Date.now(); }, {passive: true, capture: true}); }
function frontWhere(c) {  // "up", "down" or "" (visible enough)
  if (!c) return "";
  const r = c.getBoundingClientRect(), top = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--hdr")) || 0;
  return r.bottom < top + 40 ? "up" : r.top > innerHeight - 40 ? "down" : "";
}
function followFront() {
  const c = document.querySelector("#lSess > .card.front"), tty = FRONT.tty || null;
  if (c && tty !== FOLLOW.tty) {  // a new current tab, and its card is on the board
    if (FOLLOW.tty !== undefined && FRONT.front && Date.now() - FOLLOW.used > 20000 && frontWhere(c))
      c.scrollIntoView({behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center"});
    FOLLOW.tty = tty;
  }
  frontPointer(c);
}
function frontPointer(c) {
  const where = frontWhere(c), p = $("frontPtr");
  p.hidden = !where;
  if (!where) return;
  const name = c.querySelector(".name");
  p.className = "front-ptr " + where;
  p.replaceChildren(gi(where === "up" ? "triU" : "triD"), " " + t("frontPtr", name ? name.firstChild.textContent : ""));
}
function wireFrontPointer() { addEventListener("scroll", () => requestAnimationFrame(() => frontPointer(document.querySelector("#lSess > .card.front"))), {passive: true}); }
// ---- the global search: live sessions, Jira tasks (as in the Tasks window), the inbox and the archive ----
const SEARCH = {sess: 0, tasks: 0, inbox: 0};
// PANE-9: one rule of what a search finds, for every panel; the archive's own copy is mycenter/rules/find.py (a test
// holds the two together). 0: not found; 1: by its words; 2: one of the thing's names is exactly the query
function qExact(q) {
  q = q.trim().toLowerCase();
  if (/^[a-z][a-z0-9]+-\d+$/.test(q)) return new RegExp("(?<![a-z0-9])" + q + "(?!\\d)");
  if (q.includes(" ")) return null;
  const m = q.match(/github\.com\/[^/\s]+\/([^/\s]+)\/pull\/(\d+)/) || q.match(/\/repos\/([^/\s]+)\/pull-requests\/(\d+)/) || q.match(/\/([^/\s]+)\/-\/merge_requests\/(\d+)/) || q.match(/\/([^/\s]+)\/pulls\/(\d+)/) || q.match(/^(?:[\w.-]+\/)?([\w.-]+)[#!](\d+)$/);
  return m ? new RegExp("(?<![\\w.-])" + m[1].replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "(?:#|!|/pull/|/pulls/|/pull-requests/|/-/merge_requests/)" + m[2] + "(?!\\d)") : null;
}
function qHit(names, rest, q = $("q").value) {
  q = q.trim().toLowerCase();
  if (!q) return 1;
  names = names.toLowerCase();
  const rx = qExact(q);
  if (rx && rx.test(names)) return 2;
  const hay = names + " " + (rest || "").toLowerCase();
  return q.split(/\s+/).every(w => hay.includes(w)) || (rx && rx.test(hay)) ? 1 : 0;
}
// exact ones first, the order else kept
const qFirst = (xs, hit) => xs.map(x => [hit(x), x]).filter(([h]) => h).sort((a, b) => b[0] - a[0]).map(([, x]) => x);
const qWords = () => $("q").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
// #613: the whole text of the sessions and recaps (not in the poll) is searched by the server, once per query
let MATCH = {q: "", live: new Set(), recaps: new Set()};
async function searchMatch() {
  const q = qWords().join(" ");
  if (q === MATCH.q) return;
  if (!q) { MATCH = {q, live: new Set(), recaps: new Set()}; return; }
  try {
    const r = await api("/api/match", {q});
    if (qWords().join(" ") === q) MATCH = {q, live: new Set(r.live || []), recaps: new Set(r.recaps || [])};
  } catch (_) {}
}
function sessHit(s) {
  const e = s.entry, prs = [...(s.prs || []).map(p => prRef(p) + " " + p.url), ...(e.prs || []), ...(e.pr_links || []), ...((s.links || {}).prs || []).map(p => p.url || "")];
  return (MATCH.q === qWords().join(" ") && MATCH.live.has(e.id) ? 1 : 0) || qHit([s.links?.repo, s.name, s.focus, e.title, e.ai_title, e.branch, ...(e.keys || []), ...(s.linked || []), ...prs, ...(s.waits || []).map(w => w[1].key)].filter(Boolean).join(" "),
    [s.short, e.cwd, e.last_prompt, e.last_text, e.away, ...(s.prs || []).map(p => p.title), ...(s.waits || []).map(w => w[1].title)].filter(Boolean).join(" "));
}
let TASKS_Q = null;  // loaded on the first search
async function searchTasks() {
  const w = qWords(), box = $("lTasksQ");
  if (!w.length) { $("tasksQ").style.display = "none"; SEARCH.tasks = 0; return; }
  // PANE-11 (#611): only an answer is kept (2 min); a failure is not, so the next search asks again
  let tasks = TASKS_Q;
  if (!tasks) { try { tasks = TASKS_Q = await api("/api/tasks"); setTimeout(() => TASKS_Q = null, 120e3); } catch (_) { tasks = null; } }
  if (qWords().join(" ") !== w.join(" ")) return;  // the search changed while the tasks loaded: that later call draws
  if (!tasks) {
    SEARCH.tasks = 0; $("nTasksQ").textContent = "0"; $("tasksQ").style.display = "";
    return box.replaceChildren(el("div", {class: "meta tasks-failed", text: t("tasksLoadFailed")}));
  }
  const seen = new Set(), found = [];
  for (const g of tasks.groups) for (const i of g.issues) {
    const how = qHit(i.key + " " + (i.url || ""), i.summary + " " + i.status + " " + i.sessions.map(x => x.name).join(" "));
    if (!seen.has(taskId(i)) && how) { seen.add(taskId(i)); found.push({...i, _g: g, _how: how}); }
  }
  found.sort((a, b) => b._how - a._how);
  const v = $("q").value.trim();
  const isKey = /^[A-Za-z][A-Za-z0-9]+-\d+$/.test(v) && !found.some(i => i.key === v.toUpperCase());
  const rows = found.slice(0, 15).map(taskRow);
  if (isKey) rows.unshift(el("div", {class: "pk-row", tabindex: 0, onclick: () => openKey(v.toUpperCase())},
    el("span", {class: "pk-st"}), el("b", {class: "pk-key", text: v.toUpperCase()}), el("span", {class: "pk-sum meta", text: t("keyOpenTip")}),
    el("span", {class: "pk-act"}, el("button", {text: t("create")}))));
  if (found.length > 15) rows.push(el("div", {class: "meta", text: t("moreFound", found.length - 15)}));
  SEARCH.tasks = found.length + (isKey ? 1 : 0);
  $("nTasksQ").textContent = SEARCH.tasks;
  $("tasksQ").style.display = rows.length ? "" : "none";
  box.replaceChildren(...rows);
}
const openKey = key => openCreate(key);
let Q_BACK = "";  // PANE-9: the search that took the user somewhere: one click brings it back
function setQBack(q) { Q_BACK = q; }
function searchInfo() {
  const on = qWords().length > 0;
  $("q").parentNode.classList.toggle("on", on);
  document.body.classList.toggle("q-on", on);  // PANE-9: the headings of the panes it narrows say so
  if (on) Q_BACK = "";
  $("qInfo").replaceChildren(on ? t("searchFound", SEARCH.sess, SEARCH.tasks, SEARCH.inbox, ARCH_TOTAL)
    : Q_BACK ? el("button", {class: "link qback", title: t("qBackTip"), onclick: () => { $("q").value = Q_BACK; $("q").oninput(); }}, gi("undo"), " " + cutTo(Q_BACK, 40)) : "");
}
async function runSearch() {
  await searchMatch();  // #613
  refresh.local = true; await refresh(); refresh.local = false;
  renderInbox(); await searchTasks(); searchInfo();
}
let ARCH_READ = false;  // its cards are read (not only counted)
let ARCH = [], ARCH_TOTAL = 0, ARCH_N = 100;
function setArch(a) { ARCH = a; }  // the archive's cards, how many past sessions there are, how many are shown
async function loadArchive(more) {
  if (!more) ARCH_N = Math.max(100, ARCH_N);
  // PANE-10: a folded archive asks only how many there are; an answer that comes after a later call is dropped
  const open = secOpen(document.querySelector('h2[data-sec="arch"]')), mine = loadArchive.n = (loadArchive.n || 0) + 1;
  const r = await api("/api/archive?q=" + encodeURIComponent($("q").value) + "&limit=" + (open ? ARCH_N : 0));
  if (mine !== loadArchive.n) return;
  ARCH_READ = open; ARCH = r.items || []; ARCH_TOTAL = r.total || 0;
  renderArchive(); searchInfo();
}
function archiveMore() { ARCH_N += 100; loadArchive(true); }  // the next hundred, not all at once
// collapsible sections: a click on the header; the archive starts closed and opens while searching
let SECS = {};
try { SECS = JSON.parse(localStorage.getItem("mc.sections") || "{}"); } catch (_) {}
function secOpen(h) {
  if (h.dataset.sec === "arch" && $("q").value.trim()) return true;
  return SECS[h.dataset.sec] ?? h.dataset.default !== "closed";
}
function applySections() {
  document.querySelectorAll("h2.sec").forEach(h => {
    const open = secOpen(h);
    $(h.dataset.target).style.display = open ? "" : "none";
    h.querySelector(".sec-tog").classList.toggle("down", open);
    h.classList.toggle("closed", !open);
  });
}
function wireSections() {
  document.querySelectorAll("h2.sec").forEach(h => h.addEventListener("click", ev => {
    if (ev.target.closest("button,a")) return;
    SECS[h.dataset.sec] = !secOpen(h);
    try { localStorage.setItem("mc.sections", JSON.stringify(SECS)); } catch (_) {}
    applySections();
    if (h.dataset.sec === "arch") loadArchive();
  }));
}

// G58 (#735): what this script does once at the page's start, called by main.js once every module has run
function startBoard() {
  VIEW = document.documentElement.dataset.view === "map" ? "map" : "board";  // the one snapshot: what was painted
  readPanels();
  wireSplits(); wireLanguage(); wireViewSw(); wireNoteFocus(); wireAway(); wirePace(); wireFollow(); wireFrontPointer(); wireSections();
  sky();
  (function ibwLoad() {  // an older board's one width of the right column: the default width of a stack beside the sessions
    try { const w = +localStorage.getItem("mc.ibw"); if (w) document.documentElement.style.setProperty("--ibw", ibwClamp(w) + "px"); } catch (_) {}
  })();
  restorePanels();
  $("panelTools").setAttribute("aria-label", t("panesHead"));
  for (const p of PANES) {
    const node = paneNode(p), title = node.querySelector(".ibhead h2");
    node.id ||= "pane-" + p;
    title.id ||= "title-" + p;
    node.setAttribute("aria-labelledby", title.id);
    title.classList.add("pane-grip");
    title.dataset.i18nTitle = "paneMoveTip";
    title.title = t("paneMoveTip");
    title.addEventListener("pointerdown", ev => paneDrag(ev, p));
    $("panelTools").append(el("button", {id: "panel-" + p, "aria-controls": node.id, onclick: () => togglePanel(p)},
      icon(node.dataset.icon), el("span", {class: "sidebadge", id: "badge-" + p})));
    setPanelCount(p, 0);
  }
  applyLayout();
  verCheck(); every(verCheck, 15000);
}
export {ARCH, ARCH_READ, ARCH_TOTAL, FRONT, LAST, MATCH, NODES, SEARCH, VIEW, applySections, archiveMore, askFirst,
  checkSources, cutTo, fitViewSw, loadArchive, paceKick, paceLoop, paintViewBtns, pickView, qHit, qWords, refresh,
  resetPanels, runSearch, sessHit, setArch, setFront, setPanelCount, setQBack, setSide, srcName, startBoard,
  updBanner, updGet, updRestart, viewMenu, waitAsk};
