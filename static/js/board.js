// re-render a card only when its data changed, so animations and expanded "+N TC" stay put
const NODES = new Map();
let VIEW = document.documentElement.dataset.view || "big";
let VIEW_BEFORE_MAP = null;  // CARD-21: the map's button (and 5) again goes back to the view before it
try { VIEW_BEFORE_MAP = localStorage.getItem("mc.viewBeforeMap") || null; } catch (_) {}
// PANE-8: the mosaic is one kind in three sizes (small, big, huge) and the list one in three densities; − / + step
// through them; the mosaic's button comes back to the size last used
const MOSAIC = ["small", "big", "huge"], LIST_SIZES = ["s", "m", "l"];
let LIST_SIZE = document.documentElement.dataset.list || "m";
function lastMosaic() { let v = null; try { v = localStorage.getItem("mc.mosaic"); } catch (_) {} return MOSAIC.includes(v) ? v : MOSAIC.includes(VIEW) ? VIEW : "big"; }
function zoomView(d) {
  if (MOSAIC.includes(VIEW)) {
    const v = MOSAIC[Math.max(0, Math.min(MOSAIC.length - 1, MOSAIC.indexOf(VIEW) + d))];
    if (v !== VIEW) setView(v);
  } else if (["list", "board"].includes(VIEW)) {
    const s = LIST_SIZES[Math.max(0, Math.min(LIST_SIZES.length - 1, LIST_SIZES.indexOf(LIST_SIZE) + d))];
    if (s === LIST_SIZE) return;
    LIST_SIZE = s;
    if (s === "m") delete document.documentElement.dataset.list; else document.documentElement.dataset.list = s;
    try { localStorage.setItem("mc.listSize", s); } catch (_) {}
    paintViewBtns();
  }
}
function pickView(v) {
  if (v === "mosaic") v = MOSAIC.includes(VIEW) ? VIEW : lastMosaic();
  if (v === "map" && VIEW === "map") return setView(VIEW_BEFORE_MAP && VIEW_BEFORE_MAP !== "map" ? VIEW_BEFORE_MAP : "big");
  if (v === "map" && VIEW !== "map") { VIEW_BEFORE_MAP = VIEW; try { localStorage.setItem("mc.viewBeforeMap", VIEW); } catch (_) {} }
  setView(v);
}
function setView(v) {
  if (v !== "board") BOARD_FILTER = "";
  if (VIEW === "fit" && v !== "fit") {  // release inline dimensions before the next view lays out its rows
    const box = $("lSess");
    box.style.removeProperty("--card-h");
    box.style.removeProperty("--fit-cols");
    delete box.dataset.fit;
    FIT.sig = "";
  }
  VIEW = v; cardResize();
  if (v === "big") delete document.documentElement.dataset.view; else document.documentElement.dataset.view = v;
  try { localStorage.setItem("mc.view", v); if (MOSAIC.includes(v)) localStorage.setItem("mc.mosaic", v); } catch (_) {}
  // drawn again from the state already here, in the same frame: no request to the server
  paintViewBtns(); if (LAST) { refresh.local = true; refresh().finally(() => refresh.local = false); } renderArchive();
}
// CARD-2: "Fill the screen": the cards share the room under the title, as many columns and rows as keep them near the
// usual shape; a card too low drops "Now", then "You", then the summary line, down to its head; below that the page scrolls
const FIT = {sig: "", minW: 250, gap: 10, ratio: 1.8, head: 58, sum: 74, you: 94, now: 114};
function fitCards() {
  const box = $("lSess");
  if (VIEW !== "fit") return;
  const n = box.querySelectorAll(":scope > .card").length, W = box.clientWidth;
  const H = innerHeight - box.getBoundingClientRect().top - scrollY - 16 - 8;  // the grid's own padding, a little air at the bottom
  const sig = [n, W, H].join("|");
  if (!n || sig === FIT.sig) return;  // only a new count or size draws it again: cards do not jump while sessions work
  FIT.sig = sig;
  let best = null;
  for (let c = 1; c <= Math.max(1, Math.floor((W + FIT.gap) / (FIT.minW + FIT.gap))); c++) {
    const r = Math.ceil(n / c), w = (W - (c - 1) * FIT.gap) / c, h = (H - (r - 1) * FIT.gap) / r;
    const score = Math.min(w, h * FIT.ratio);
    if (!best || score > best.score) best = {c, h, score};
  }
  const h = Math.max(FIT.head, Math.floor(best.h));
  box.style.setProperty("--fit-cols", String(best.c));
  box.style.setProperty("--card-h", h + "px");
  box.dataset.fit = h < FIT.sum ? "head" : h < FIT.you ? "sum" : h < FIT.now ? "you" : "all";
}
addEventListener("resize", () => fitCards());
if (window.ResizeObserver) new ResizeObserver(() => fitCards()).observe(document.querySelector(".colmain"));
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
(function ibwLoad() {  // an older board's one width of the right column: the default width of a stack beside the sessions
  try { const w = +localStorage.getItem("mc.ibw"); if (w) document.documentElement.style.setProperty("--ibw", ibwClamp(w) + "px"); } catch (_) {}
})();
// PANE-14: the markup registers side panels. Sessions owns the workspace.
const panels = new Map([...document.querySelectorAll("main [data-panel]")].map(node => [node.dataset.panel, node]));
const sides = [...panels.keys()], PANES = ["sessions", ...sides];
const defaultsOff = sides.filter(p => !panels.get(p).hasAttribute("data-pinned"));
const panelLabel = p => t(panels.get(p)?.dataset.label || "pane_sessions");
let drawer = "";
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
    if (off.length === PANES.length) off = defaultsOff;
    const id = localStorage.getItem("mc.drawer") ?? (localStorage.getItem("mc.rcDrawer") === "1" ? "recaps" : "");
    drawer = panels.has(id) && off.includes(id) ? id : "";
  } catch (_) {}
  reflectPanes(off);
}
function reflectPanes(off) {
  const root = document.documentElement;
  if (off.length) root.dataset.off = off.join(" "); else delete root.dataset.off;
  if (sides.every(p => off.includes(p))) root.dataset.side = "off"; else delete root.dataset.side;
}
function setPanes(off, open = drawer) {
  off = PANES.filter(p => off.includes(p));
  if (off.length === PANES.length) return false;
  const changed = panesOff().join() !== off.join();
  drawer = panels.has(open) && off.includes(open) ? open : "";
  reflectPanes(off);
  try {
    localStorage.setItem("mc.panes", JSON.stringify(off));
    localStorage.setItem("mc.panelIds", JSON.stringify(sides));
    localStorage.setItem("mc.drawer", drawer);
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
function panelMode(p, mode, focus = true) {
  const off = panesOff().filter(id => id !== p);
  if (mode !== "pin") off.push(p);
  if (!setPanes(off, mode === "drawer" ? p : drawer === p ? "" : drawer)) return toast(t("panesLast"));
  if (focus) (mode === "hide" ? $("panel-" + p) : panels.get(p).querySelector(".panel-pin")).focus({preventScroll: true});
}
function setPanelCount(p, count) {
  const b = $("panel-" + p), badge = b.querySelector(".sidebadge");
  badge.dataset.count = count;
  badge.hidden = !count;
  badge.textContent = count > 99 ? "99+" : count;
  b.title = panelLabel(p) + (count ? " · " + count : "");
  b.setAttribute("aria-label", b.title);
}
function syncPanel(p, node, mode) {
  const button = $("panel-" + p), pin = node.querySelector(".panel-pin"), close = node.querySelector(".panel-close");
  button.dataset.mode = mode;
  button.setAttribute("aria-expanded", String(mode !== "hide"));
  const grip = node.querySelector(".pane-grip");
  grip.title = mode === "pin" ? t("paneMoveTip") : "";
  pin.setAttribute("aria-pressed", String(mode === "pin"));
  pin.title = t(mode === "pin" ? "rcUnpin" : "rcPin");
  close.title = t("close");
  for (const b of [pin, close]) b.setAttribute("aria-label", b.title + " · " + panelLabel(p));
  node.hidden = mode === "hide";
  if (node.dataset.mode !== mode) {
    node.dataset.mode = mode;
    node.dispatchEvent(new Event("panelchange"));
  }
}
// PANE-5: where the panes stand: columns, each a list of panes, the order of the page. Sessions stands alone in its
// column (it scrolls with the page); the others stack in theirs and stay in view. A pane moves by its title: onto
// another pane's upper or lower half (above or below it), or onto a column's edge (a new column there). The browser
// keeps it (mc.layout); "Reset layout" in the Panes menu brings back the first one.
const leftHome = sides.filter(p => panels.get(p).dataset.home === "left");
const LAYOUT0 = [leftHome, ["sessions"], sides.filter(p => !leftHome.includes(p))].filter(c => c.length);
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
        else if (l.length < COLS_MAX) leftHome.includes(p) ? l.unshift([p]) : l.push([p]);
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
const HANDLES = {}, sessionsNode = document.querySelector(".colmain");
const paneNode = p => p === "sessions" ? sessionsNode : panels.get(p);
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
  const host = $("paneDrawer");
  host.hidden = !drawer;
  if (drawer && !host.contains(paneNode(drawer))) host.append(paneNode(drawer));
  for (const [p, node] of panels) syncPanel(p, node, drawer === p ? "drawer" : off.includes(p) ? "hide" : "pin");
  const spare = [...main.querySelectorAll(":scope > aside.colinbox")], heights = sizes("mc.paneh");
  const kids = [], sIdx = l.findIndex(c => c[0] === "sessions"), sOn = !off.includes("sessions");
  const shown = l.filter(c => shownPanes(c).length);
  l.forEach((col, i) => {
    if (col[0] === "sessions") { kids.push(paneNode("sessions")); return; }
    const a = spare.shift() || el("aside", {class: "colinbox"}), vp = shownPanes(col), wide = vp.length > 0 && shown.length === 1;
    const nodes = [];
    col.forEach(p => {  // a handle above each shown pane but the first
      if (vp.indexOf(p) > 0) { const hk = "row:" + vp[vp.indexOf(p) - 1] + "|" + p; nodes.push(handle(hk, "psplit", "rowSplitTip")); HANDLES[hk].dataset.a = vp[vp.indexOf(p) - 1]; HANDLES[hk].dataset.b = p; }
      if (p !== drawer) nodes.push(paneNode(p));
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
document.addEventListener("pointerdown", ev => { const h = ev.target.closest(".psplit, .csplit"); if (h && innerWidth > 1000) splitDrag(ev, h); });
document.addEventListener("dblclick", ev => { const h = ev.target.closest(".psplit, .csplit"); if (h) splitReset(h); });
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
restorePanels();
$("bPanes").replaceChildren(icon("side"));
$("panelTools").setAttribute("aria-label", t("panesHead"));
for (const [p, node] of panels) {
  if (!node.id) node.id = "pane-" + p;
  const head = node.querySelector(".ibhead");
  head.querySelector("h2").id ||= "title-" + p;
  node.setAttribute("aria-labelledby", head.querySelector("h2").id);
  head.append(el("button", {class: "panel-pin", onclick: () => panelMode(p, drawer === p ? "pin" : "drawer")}, icon("pin")),
    el("button", {class: "panel-close", onclick: () => panelMode(p, "hide")}, icon("dismiss")));
  $("panelTools").append(el("button", {id: "panel-" + p, "aria-controls": node.id,
    onclick: () => panelMode(p, node.hidden ? "drawer" : "hide")}, icon(node.dataset.icon), el("span", {class: "sidebadge", id: "badge-" + p})));
  setPanelCount(p, 0);
}
for (const p of PANES) {
  const h = paneNode(p).querySelector(".ibhead h2");
  h.classList.add("pane-grip");
  if (p === "sessions") { h.dataset.i18nTitle = "paneMoveTip"; h.title = t("paneMoveTip"); }
  h.addEventListener("pointerdown", ev => { if (p !== drawer) paneDrag(ev, p); });
}
applyLayout();
addEventListener("keydown", e => {
  if (drawer && e.key === "Escape" && !e.defaultPrevented && !document.querySelector("dialog[open], .cm-menu, .chip-menu")) {
    e.preventDefault(); e.stopImmediatePropagation(); panelMode(drawer, "hide");
  }
}, true);
addEventListener("pointerdown", e => {
  if (drawer && !e.target.closest("#paneDrawer, #panelTools, dialog, .chip-menu, .cm-menu")) panelMode(drawer, "hide", false);
});
const edge = $("drawerEdge");
function drawerWidth(px) {
  const width = Math.min(720, Math.max(280, Number(px) || 410));
  $("paneDrawer").style.setProperty("--drawer-width", width + "px");
  edge.setAttribute("aria-valuenow", width);
  return width;
}
function saveWidth(px) { setSizes("mc.drawerSize", {width: drawerWidth(px)}); }
drawerWidth(sizes("mc.drawerSize").width);
edge.setAttribute("aria-valuemin", 280);
edge.setAttribute("aria-valuemax", 720);
edge.setAttribute("aria-label", t("colSplitTip"));
addEventListener("boardlanguagechange", () => {
  $("panelTools").setAttribute("aria-label", t("panesHead"));
  edge.setAttribute("aria-label", t("colSplitTip"));
  for (const [p, node] of panels) {
    setPanelCount(p, +$("badge-" + p).dataset.count);
    syncPanel(p, node, node.dataset.mode);
  }
});
edge.ondblclick = () => saveWidth(410);
edge.onkeydown = e => {
  if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
    e.preventDefault(); saveWidth($("paneDrawer").offsetWidth + (e.key === "ArrowLeft" ? 16 : -16));
  }
};
edge.onpointerdown = e => {
  if (e.button !== 0) return;
  e.preventDefault();
  const start = $("paneDrawer").offsetWidth;
  edge.setPointerCapture(e.pointerId);
  edge.onpointermove = ev => drawerWidth(start + e.clientX - ev.clientX);
  edge.onlostpointercapture = () => { edge.onpointermove = null; saveWidth($("paneDrawer").offsetWidth); };
};
function setSide(on) {
  if (!on) {
    setSizes("mc.sideRestore", {off: panesOff(), drawer, ids: sides});
    return setPanes(sides, "");
  }
  const saved = sizes("mc.sideRestore");
  if (Array.isArray(saved.off) && Array.isArray(saved.ids)) {
    const off = [...saved.off, ...defaultsOff.filter(p => !saved.ids.includes(p))];
    if (!sides.every(p => off.includes(p)) && setPanes(off, saved.drawer)) return;
  }
  setPanes(defaultsOff, "");
}
function panesMenu(anchor) {  // opens again after a tick, so several panes can be switched at once
  const off = panesOff();
  const moved = (() => { try { return !!localStorage.getItem("mc.layout"); } catch (_) { return false; } })();
  chipMenu(anchor, [{head: t("panesHead")}, ...PANES.map(p => [el("span", {class: "pm-i"}, el("span", {class: "pm-c", text: off.includes(p) ? "" : "✓"}), panelLabel(p)), () => {
    const now = panesOff();
    if (!setPanes(now.includes(p) ? now.filter(x => x !== p) : [...now, p])) toast(t("panesLast"));
    panesMenu(anchor);
  }]), "-", t("paneMoveHint"), moved ? [t("panesReset"), () => setLayout(null)] : null]);
}
// PANE-7: the views are Sessions' own, so their switch is in its title row; when the row is too narrow for it and the
// counts, it is one button, the view in use, and its menu holds the others
function fitViewSw() {
  const head = document.querySelector(".colmain > .ibhead"), sw = head && head.querySelector(".viewsw"), meta = $("sessCounts");
  if (!sw) return;
  if (VIEW === "board") {
    sw.classList.toggle("compact", head.clientWidth < 610);
    meta.classList.toggle("separate", head.clientWidth < 920);
    return;
  }
  meta.classList.remove("separate");
  sw.classList.remove("compact");
  if (head.getClientRects().length && innerWidth > 640 && (head.scrollWidth > head.clientWidth + 1 || meta.clientWidth < 90)) sw.classList.add("compact");
}
function viewMenu(anchor) {
  // PANE-8: in a narrow row − / + are in the same menu
  const z = [["vLess", -1, "viewLess"], ["vMore", 1, "viewMore"]].filter(([id]) => !$(id).disabled).map(([, d, k]) => [t(k), () => zoomView(d)]);
  chipMenu(anchor, [...[...document.querySelectorAll(".viewsw button")].map(b => [el("span", {class: "pm-i"}, icon(b.dataset.ic || "v" + b.dataset.view), t("view" + b.dataset.view[0].toUpperCase() + b.dataset.view.slice(1))), () => pickView(b.dataset.view)]),
    ...(z.length ? ["-", ...z] : [])]);
}
if (window.ResizeObserver) new ResizeObserver(() => fitViewSw()).observe(document.querySelector(".colmain > .ibhead"));
function paintViewBtns() {
  for (const b of document.querySelectorAll(".viewsw button")) {
    const on = b.dataset.view === VIEW || (b.dataset.view === "mosaic" && MOSAIC.includes(VIEW));
    b.classList.toggle("on", on);
    const ic = b.dataset.view === "mosaic" ? "vbig" : "v" + b.dataset.view;  // the cards' icon is one grid, whatever their size
    if (b.dataset.ic !== ic) { b.dataset.ic = ic; b.replaceChildren(icon(ic)); }
  }
  const at = MOSAIC.includes(VIEW) ? [MOSAIC.indexOf(VIEW), MOSAIC.length] : ["list", "board"].includes(VIEW) ? [LIST_SIZES.indexOf(LIST_SIZE), LIST_SIZES.length] : null;
  $("vLess").disabled = !at || at[0] <= 0; $("vMore").disabled = !at || at[0] >= at[1] - 1;
  document.querySelector(".vzoom").classList.toggle("off", !at);
  fitViewSw();  // PANE-7: the switch changed (− / + came or went): whether it still fits is asked again, not only on a resize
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
const boardLane = s => s.label?.snoozed ? "snoozed" : s.lane;

function toggleBoardFilter(key) {
  BOARD_FILTER = BOARD_FILTER === key ? "" : key;
  refresh.local = true;
  refresh().finally(() => refresh.local = false);
}

function sessionCounts(lanes, matches) {
  const box = $("sessCounts"), board = VIEW === "board";
  const appMe = lanes.me.filter(s => s.host === "app").length;
  const counts = {me: 0, busy: 0, done: 0, snoozed: 0};
  if (board) for (const s of matches) counts[boardLane(s)]++;
  const sig = JSON.stringify([LANG, board, BOARD_FILTER, counts, lanes.me.length, lanes.busy.length, lanes.done.length, appMe]);
  if (box.dataset.sig === sig) return;
  const focused = box.contains(document.activeElement) ? document.activeElement.dataset.lane : null;
  box.dataset.sig = sig;
  box.classList.toggle("board-counts", board);
  const openWaits = ev => { ev.stopPropagation(); waitingMenu(ev.currentTarget); };
  const kids = [];
  if (board) {
    for (const [key, label] of Object.entries({me: "cntMe", busy: "cntBusy", done: "cntIdle", snoozed: "cntSnoozed"})) {
      if (key === "snoozed" && !counts[key] && BOARD_FILTER !== key) continue;
      const button = el("button", {class: "board-count", "data-lane": key, "aria-controls": "lSess",
        "aria-pressed": key === BOARD_FILTER, text: t(label, counts[key]), onclick: () => toggleBoardFilter(key)});
      button.disabled = !counts[key] && key !== BOARD_FILTER;
      kids.push(button);
      if (key === "me" && lanes.me.length) kids.push(el("button", {class: "board-count wait-list",
        text: "▾", "aria-label": t("cntMeHead"), title: t("cntMeTip"), onclick: openWaits}));
    }
  } else {
    const cnt = [lanes.busy.length && t("cntBusy", lanes.busy.length), lanes.done.length && t("cntDone", lanes.done.length)].filter(Boolean).join(" · ");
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
function waitAsk(s) {
  if (s.starting) return t("st_" + s.starting);  // S-21: what the tab of a session that has not come up waits for
  const rc = typeof RECAPS === "undefined" ? null : RECAPS.get(s.entry.id);
  if (rc && rc.waits === "user" && rc.next) return rc.next;
  const p = (nowText(s.entry, "me") || "").split(/\n\s*\n/).filter(x => x.trim()).pop() || "";
  return p.replace(/[*_`#>]/g, "").replace(/\s+/g, " ").trim();
}
const cutTo = (x, n) => x.length > n ? x.slice(0, n - 1) + "…" : x;
const waitName = s => cutTo(s.name || s.entry.title || s.entry.id.slice(0, 8), 60);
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
function startingTurn(d) {
  const st = d.starting || {}, title = sid => { const o = [...OPS.values()].find(x => x.sid === sid); return (o && o.title) || sid.slice(0, 8); };
  return Object.entries(st).filter(([, x]) => x.why !== "starting")
    .map(([sid, x]) => ({entry: {id: sid}, name: title(sid), tty: x.tty, status_since: x.since, starting: x.why, label: null}));
}
function renderTurn(ss) {
  const now = Date.now() / 1000, byObj = s => /_waits$/.test((s.label || {}).code || ""), since = (a, b) => (a.status_since || 0) - (b.status_since || 0);
  const row = (s, q, obj) => [s, waitName(s), ago(Math.max(0, now - (s.status_since || now))), cutTo(q, 240), obj, obj && s.via ? (RS_SENT.get("t:" + s.via.sig) === s.entry.id ? 2 : 1) : 0];
  const rows = [...ss.filter(s => !byObj(s)).sort(since).map(s => row(s, waitAsk(s), false)),
                ...ss.filter(byObj).sort(since).map(s => row(s, labelText(s.label), true))];
  const sig = LANG + "|" + JSON.stringify(rows.map(r => [r[0].entry.id, ...r.slice(1)]));  // the hand-over state (r[5]) too
  const box = $("lTurn");
  setPanelCount("turn", rows.length);
  $("nTurn").textContent = rows.length || "";
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  // a session that waits for an object of its card: its news can be handed to it ("Hand over", a ⌘-click), once a state
  const hand = s => { const k = "t:" + s.via.sig; if (RS_FLIGHT.has(k)) return; RS_FLIGHT.add(k);
    Promise.resolve(s.via.ask(s.entry.id)).then(ok => { if (ok === true) { rsSent(k, s.entry.id); box.dataset.sig = ""; renderTurn(ss); goTo(s); } }).finally(() => RS_FLIGHT.delete(k)); };
  box.replaceChildren(...(rows.length ? rows.map(([s, name, age, q, obj, can]) => el("div", {class: "tr-row" + (obj ? " tr-obj" : ""),
    title: q || null, onclick: ev => can === 1 && isCmd(ev) ? hand(s) : goTo(s),
    tabindex: 0, onkeydown: ev => { if (ev.key === "Enter" && ev.target === ev.currentTarget) { ev.preventDefault(); can === 1 && isCmd(ev) ? hand(s) : goTo(s); } }},
    el("span", {class: "dot"}), el("span", {class: "tr-n", text: name}),
    el("span", {class: "tr-t"}, can === 1 ? el("button", {class: "rs-hand", text: t("rsHand"), title: t("rsTipHand", name, CMD), onclick: ev => { ev.stopPropagation(); hand(s); }})
      : can === 2 ? el("span", {class: "rs-handed", text: t("rsHanded"), title: t("rsHandedTip", name)}) : null, el("span", {class: "tr-age", text: age, title: t("turnAgeTip")})),
    q ? el("span", {class: "tr-q", text: q}) : null))
    : [el("div", {class: "tr-empty", text: t("turnEmpty")})]));
}
function sigOf(s) { const {status_since, ...rest} = s; return JSON.stringify([VIEW, rest, (RECAPS.get(s.entry.id) || {}).at, s.lane === "busy" ? 0 : status_since, OPEN.has(s.entry.id), s.tty && s.tty === FRONT.tty ? !!FRONT.front : null, [...CHAINS].filter(k => k.startsWith(s.entry.id + "|")), treeSig(s.entry.id)]); }

function fillCards(root) {  // a card with less to say shows more of its last text
  // folded cards have one fixed height per view (board.css, --card-h): when they followed the tallest card, a working
  // session's text gaining a line grew every card, and each row further down moved by one more line
  const cards = [...root.querySelectorAll(".grid > .card:not(.open):not(.size-XS)")];
  const lasts = cards.map(c => { const l = [...c.children].filter(k => k.classList.contains("text")).pop(); if (l) l.style.maxHeight = ""; return l; });
  const grow = cards.map((c, i) => {
    const l = lasts[i]; if (!l || l.scrollHeight <= l.clientHeight + 2) return 0;
    // the card's free height: its inner height less what is in it (the chips sit at the bottom, so not "below the last child")
    const cs = getComputedStyle(c), kids = [...c.children].filter(k => getComputedStyle(k).position !== "absolute");
    const used = kids.reduce((h, k) => h + k.getBoundingClientRect().height, 0) + (parseFloat(cs.rowGap) || 0) * Math.max(0, kids.length - 1);
    const slack = c.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) - used;
    return Math.min(slack, l.scrollHeight - l.clientHeight);
  });
  lasts.forEach((l, i) => { if (grow[i] > 8) l.style.maxHeight = (l.clientHeight + grow[i]) + "px"; });
}
// REC-5: a recap's lines take two lines each. A folded card with no room: a waiting card keeps two lines of its
// question and its recap takes one line each; another card gives up Claude's words first (a working one keeps its
// step), then its recap takes one line each
// CARD-34: the feed in a folded card: my last words (two lines, one when tight) and Claude's last (its lines as the room
// holds, at least one) always; when they do not fit, Claude's words before mine go, then the recap keeps its task line;
// the turns before take what is left (cut at the top)
function fitFeed(root) {
  for (const f of root.querySelectorAll(".card:not(.open) > .feed")) {
    const c = f.parentElement, rc = c.querySelector(":scope > .recap"), now = f.querySelector(":scope > .now");
    const you = f.querySelector(":scope > .fd-you"), prev = f.querySelector(":scope > .fd-prev"), body = now && now.querySelector(".now-body");
    if (rc) rc.classList.remove("rc-min");
    f.classList.remove("fits");
    if (prev) prev.style.display = "";
    if (you) you.style.webkitLineClamp = "2";
    const lh = 19, gap = parseFloat(getComputedStyle(f).rowGap) || 0;
    const avail = () => f.clientHeight - (you ? you.offsetHeight + gap : 0) - (prev && prev.style.display !== "none" ? prev.offsetHeight + gap : 0);
    const need = now ? Math.max(1, Math.ceil((body ? body.scrollHeight : now.scrollHeight) / lh)) : 0;
    if (now) now.style.setProperty("--lines", "1");
    const steps = [() => prev && (prev.style.display = "none"), () => you && (you.style.webkitLineClamp = "1"), () => rc && rc.classList.add("rc-min")];
    for (const step of steps) { if (avail() >= (now ? lh : 0)) break; step(); }
    if (now) now.style.setProperty("--lines", String(Math.max(1, Math.min(need, Math.floor(avail() / lh)))));
    const old = f.querySelector(":scope > .fd-old");  // all of it fits: it reads from the top, the room left is below
    // (bottom-anchored, what does not fit goes above its top, out of scrollHeight's sight: its items are summed)
    const kids = old ? [...old.children] : [], og = old ? parseFloat(getComputedStyle(old).rowGap) || 0 : 0;
    const sum = () => kids.reduce((h, k) => h + k.offsetHeight, 0) + og * Math.max(0, kids.length - 1);
    // #165: room to spare: Claude's earlier words whole, the newest first, while they fit
    kids.forEach(k => k.classList.remove("whole"));
    for (const k of kids.slice().reverse()) {
      if (!k.classList.contains("md")) continue;
      k.classList.remove("whole");
      k.classList.add("whole"); if (sum() > old.clientHeight + 1) { k.classList.remove("whole"); break; }
    }
    if (!old || sum() <= old.clientHeight + 1) f.classList.add("fits");
  }
}
function fitRecaps(root) {
  for (const r of root.querySelectorAll("#lSess > .card:not(.open) > .recap")) {
    const c = r.parentElement, now = c.querySelector(":scope > .now"), over = () => c.scrollHeight > c.clientHeight + 1;
    r.classList.remove("tight");
    if (now) now.classList.remove("rc-hide", "one", "fits");
    if (c.classList.contains("lane-me")) {
      if (over() || (now && now.clientHeight < 36)) r.classList.add("tight");
      // room for one line of the question: its start; for none: the head says it waits
      if (now && now.clientHeight < 36) now.classList.add(now.clientHeight >= 17 ? "one" : "rc-hide");
      if (now && now.classList.contains("one") && over()) now.classList.replace("one", "rc-hide");
      const body = now && now.querySelector(".now-body");  // the question fits whole: under the recap, not at the bottom
      if (body && !now.classList.contains("one") && !now.classList.contains("rc-hide") && body.scrollHeight <= now.clientHeight) now.classList.add("fits");
    } else if (over()) {
      if (now && !c.classList.contains("lane-busy")) now.classList.add("rc-hide");
      if (over()) r.classList.add("tight");
    }
  }
}
function markClipped(root) {
  // fillCards resets the heights to measure them. Firefox reacts to that brief change: it clamps the scroll position to the
  // briefly shorter page (the view jumped up), and its scroll anchoring moves the view up while cards above it are short,
  // stops at the top of the page, then moves it down by the whole amount (the view jumped down while scrolling up).
  // Hold the page's height and put the scroll position back.
  const hold = document.body.style.minHeight, x = scrollX, y = scrollY;
  document.body.style.minHeight = document.body.offsetHeight + "px";
  try { fitRecaps(root); fitFeed(root); fillCards(root); } finally {
    document.body.style.minHeight = hold;
    if (scrollX !== x || scrollY !== y) scrollTo(x, y);
  }
  root.querySelectorAll(".text").forEach(t => t.classList.toggle("clipped", t.scrollHeight > t.clientHeight + 2));
}
addEventListener("resize", () => requestAnimationFrame(() => markClipped(document.querySelector("main"))));
// re-check text clipping when cards are added, not on every timer tick, and at most once per frame
let clipQueued = false;
new MutationObserver(muts => {
  // a live timer's text is no reason to measure again
  if (clipQueued || muts.every(m => m.target.closest && m.target.closest("[data-since]"))) return;
  clipQueued = true;
  requestAnimationFrame(() => { clipQueued = false; markClipped(document.querySelector("main")); });
}).observe(document.querySelector("main"), {childList: true, subtree: true});
// the aurora theme's sky: now and then a falling star, each one different, and once in a while a satellite
(function sky() {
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
})();
let LAST = null, FRONT = {};
// CFG-14: what a change of the sources gave the user, from the board's own data: the Radar still checking, a source's
// error, or what the Radar holds now by action ("Radar: Review 3 · My PRs 1"); nothing for a change of anything else
const CC_SOURCES = /^(jira|bitbucket|github|gmail|exchange|ical|slack|linear|teamcity|gitlab|gitea|jenkins|prs|mail|calendar|lists|questions|issues)\b/;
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
    try { const v = await (await fetch("/api/version")).json(); if (v.version === r.version) return location.reload(); } catch (_) {}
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
  let v; try { v = (await (await fetch("/api/version")).json()).version; } catch (_) { return; }
  if (!v) return;
  if (!PAGE_VER) { PAGE_VER = v; return; }
  if (v !== PAGE_VER && !pageBusy()) pageReload();
}
verCheck(); every(verCheck, 15000);
function cfgBanner(ch) {  // Claude changed the config lately: what and why, what it gave (CFG-14), undo
  const b = $("cfgBanner");
  let seen = ""; try { seen = localStorage.getItem("mc.cfgSeen") || ""; } catch (_) {}
  CFGCH = ch;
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
  if (s0.lane !== "done") return {lane: s0.lane, label: s0.label};
  // REC-6: its recap, fresh (no newer words of the session), says it waits for someone else or nothing: an object of
  // its card that waits for me does not make the card wait (the object keeps its own mark, and the Radar its row)
  // ... but only for what had no news after the recap: news it came after, the session has not taken in
  const rc = typeof RECAPS === "undefined" ? null : RECAPS.get((s0.entry || {}).id);
  const held = rc && rc.waits && rc.waits !== "user" && rc.at >= tsSec((s0.entry || {}).last_text_ts) - 1;
  const news = at => !held || at() > rc.at;  // at: the object's news time, asked only when a recap holds
  // REC-7, #366: its fresh recap says it waits for my answer: the card waits with its question, not with an object
  if (rc && rc.waits === "user" && rc.next && rc.at >= tsSec((s0.entry || {}).last_text_ts) - 1) return {lane: "me", label: {code: "asks", arg: rc.next}};
  const pr = prs.find(p => p.needs_me && news(() => p.updated || 0)), it = waits.map(w => w[1]).find(x => x.needs_me && news(() => tsSec(x.when))),
    m = mails.find(x => x.needs_me && news(() => tsSec(x.received)));
  // via: what it waits for, so Your turn can hand it over (PANE-3); the sig says which state of it
  if (pr) return {lane: "me", label: {code: "pr_waits", arg: prShort(pr)}, via: {sig: "pr:" + pr.key + ":" + pr.updated, ask: sid => prAsk(pr, undefined, sid)}};
  if (it) { const name = waits.find(w => w[1] === it)[0];
    return {lane: "me", label: {code: "q_waits", arg: (it.key ? it.key + " · " : "") + (it.who || it.title || "")}, via: {sig: "f:" + name + ":" + it.id + ":" + (it.sig || ""), ask: sid => feedAsk(name, it, sid)}}; }
  if (m) return {lane: "me", label: {code: "mail_waits", arg: m.subject || ""}, via: {sig: "m:" + m.id, ask: sid => mailAsk(m, sid)}};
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
addEventListener("blur", () => pageAway()); addEventListener("focus", () => pageBack());
document.addEventListener("visibilitychange", () => document.hidden ? pageAway() : pageBack());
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
  if (typeof OPS !== "undefined" && OPS.size) return 1000;
  return LAST && (LAST.live || []).some(s => s.status === "busy") ? 3000 : 6000;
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
addEventListener("visibilitychange", () => { if (!document.hidden) paceKick(); });
async function refresh() {
  try {
    const d = LAST && refresh.local ? LAST : await stateGet();
    LAST = d; FRONT = d.front || {};
    RECAPS = new Map((d.recaps || []).map(x => [x.sid, x]));  // REC-5: the cards show them
    if (!refresh.local) {
      followSources(d.radar && d.radar.sources);
      SOURCES = (d.radar && d.radar.sources) || []; showCheck();
      cfgBanner(d.cfg_change);
      consentBanner(d.check_ask);
      modelBanner(d.model_wait);
      updBanner(d.update);
      const cp = d.cfg_problems || [];  // the config file's problems (a hand edit too): shown with the sources' errors
      if (JSON.stringify(cp) !== JSON.stringify(CFGPROB)) { CFGPROB = cp; setTimeout(renderInbox); }
      if (CFGVER && d.cfg_version && d.cfg_version !== CFGVER && !$("dSettings").open) setTimeout(() => applyConfig().catch(() => {}));
      if (d.cfg_version && !$("dSettings").open) CFGVER = d.cfg_version;
    }
    loadSuggest();  // CFG-27: at most once a minute
    if (d.dismissed && JSON.stringify(d.dismissed) !== JSON.stringify(DISMISSED)) { DISMISSED = d.dismissed; setTimeout(renderInbox); }
    if (!refresh.local && JSON.stringify(d.radar) !== refresh.radar) { refresh.radar = JSON.stringify(d.radar); setTimeout(renderInbox); }  // RAD-14
    const lanes = {me: [], done: [], busy: []}, own = ownersIndex();  // SPD-6: one pass over the sources, not one per card
    for (const s0 of d.live) {  // a copy: LAST is re-rendered on local refreshes
      const id = s0.entry.id, s = {...s0, prs: own.prs.get(id) || [], mails: own.mails.get(id) || [], waits: own.waits.get(id) || []};
      Object.assign(s, sessionTurn(s0, s.prs, s.mails, s.waits));
      lanes[s.lane].push(s);
    }
    const liveIds = new Set(d.live.map(x => x.entry.id));
    // a session resumed or closed moves between the live cards and the archive at once, not on the next archive poll
    const liveKey = [...liveIds].sort().join(",");
    if (refresh.liveKey !== undefined && refresh.liveKey !== liveKey) { loadArchive(); dispatchEvent(new Event("sessionschanged")); }
    refresh.liveKey = liveKey; LIVE_IDS = liveIds;
    opsCheck(liveIds);  // a session being opened or closed: there now, or gone
    const kept = keepOpen(OPEN, liveIds);  // a closed session's card is gone, and so is its open state
    if (kept.size !== OPEN.size) { OPEN = kept; saveOpen(); }
    const keptTree = keepTree(TREE, liveIds);  // and what of its tree was open, and its chain graphs
    if (Object.keys(keptTree).length !== Object.keys(TREE).length) { TREE = keptTree; saveTree(); }
    const keptChains = new Set([...CHAINS].filter(k => k.startsWith("a:") || liveIds.has(k.split("|")[0])));
    if (keptChains.size !== CHAINS.size) { CHAINS = keptChains; try { localStorage.setItem("mc.chains", JSON.stringify([...CHAINS])); } catch (_) {} }
    const all = cardOrder([...lanes.me, ...lanes.busy, ...lanes.done], (d.front && d.front.order) || []);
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
    fitCards();  // CARD-17: an open card's height holds while its session writes on
    opsPaint();  // the steps on the placeholders, and a closing session's card dimmed again after drawing
    $("nSess").textContent = shown.length === all.length ? all.length : shown.length + " / " + all.length;
    WAITING = lanes.me;  // CARD-33: what the count of waiting sessions opens
    renderTurn([...lanes.me, ...startingTurn(d)]);  // S-21
    sessionCounts(lanes, matches);
    // CARD-16: one button folds every open card; it is there while a card is open
    const anyOpen = [...OPEN].some(k => !k.startsWith("grp:")) || CHAINS.size > 0;
    if ($("bCollapse").hidden === anyOpen) $("bCollapse").hidden = !anyOpen;
    const nMe = lanes.me.length + inboxNeeds().filter(o => !o.old).length;
    document.title = (nMe ? `(${nMe}) ` : "") + "MY CENTER";
    renderPower(d.power, d.live.length, d.power_on);
    renderRecaps(d.recaps || [], d.live);
    if (!refresh.local) askWatched(d.live);  // a queued text that has gone into its session's tab
    requestAnimationFrame(followFront);
  } catch (x) { toast(t("serverDown", x.message)); }
}
// ---- the card of the terminal's current tab, when it is off screen ----
// another tab comes to the front: the board scrolls to its card, unless the board was used in the last 20 seconds
// (it does not pull the page away from what is being read); still off screen: a pointer at that edge scrolls to it
let FOLLOW = {tty: undefined, used: 0};
for (const ev of ["wheel", "mousedown", "keydown", "touchstart"]) addEventListener(ev, () => { FOLLOW.used = Date.now(); }, {passive: true, capture: true});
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
  p.textContent = (where === "up" ? "▲ " : "▼ ") + t("frontPtr", name ? name.firstChild.textContent : "");
}
addEventListener("scroll", () => requestAnimationFrame(() => frontPointer(document.querySelector("#lSess > .card.front"))), {passive: true});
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
function sessHit(s) {
  const e = s.entry, prs = [...(s.prs || []).map(p => prRef(p) + " " + p.url), ...(e.prs || []), ...(e.pr_links || []), ...((s.links || {}).prs || []).map(p => p.url || "")];
  return qHit([s.name, s.focus, e.title, e.ai_title, e.branch, ...(e.keys || []), ...(s.linked || []), ...prs, ...(s.waits || []).map(w => w[1].key)].filter(Boolean).join(" "),
    [s.short, e.cwd, e.last_prompt, e.last_text, e.away, e.search, ...(s.prs || []).map(p => p.title), ...(s.waits || []).map(w => w[1].title)].filter(Boolean).join(" "));
}
let TASKS_Q = null;  // loaded on the first search
async function searchTasks() {
  const w = qWords(), box = $("lTasksQ");
  if (!w.length) { $("tasksQ").style.display = "none"; SEARCH.tasks = 0; return; }
  if (!TASKS_Q) { try { TASKS_Q = await api("/api/tasks"); setTimeout(() => TASKS_Q = null, 120e3); } catch (_) { TASKS_Q = {groups: []}; } }
  if (qWords().join(" ") !== w.join(" ")) return;  // the search changed while the tasks loaded: that later call draws
  const seen = new Set(), found = [];
  for (const g of TASKS_Q.groups) for (const i of g.issues) {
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
function searchInfo() {
  const on = qWords().length > 0;
  $("q").parentNode.classList.toggle("on", on);
  document.body.classList.toggle("q-on", on);  // PANE-9: the headings of the panes it narrows say so
  if (on) Q_BACK = "";
  $("qInfo").replaceChildren(on ? t("searchFound", SEARCH.sess, SEARCH.tasks, SEARCH.inbox, ARCH_TOTAL)
    : Q_BACK ? el("button", {class: "link qback", text: "↩ " + cutTo(Q_BACK, 40), title: t("qBackTip"), onclick: () => { $("q").value = Q_BACK; $("q").oninput(); }}) : "");
}
async function runSearch() {
  refresh.local = true; await refresh(); refresh.local = false;
  renderInbox(); await searchTasks(); searchInfo();
}
let ARCH_READ = false;  // its cards are read (not only counted)
let ARCH = [], ARCH_TOTAL = 0, ARCH_N = 100;  // the archive's cards, how many past sessions there are, how many are shown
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
document.querySelectorAll("h2.sec").forEach(h => h.addEventListener("click", ev => {
  if (ev.target.closest("button,a")) return;
  SECS[h.dataset.sec] = !secOpen(h);
  try { localStorage.setItem("mc.sections", JSON.stringify(SECS)); } catch (_) {}
  applySections();
  if (h.dataset.sec === "arch") loadArchive();
}));
