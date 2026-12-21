// ---- the map: a focus and its links, under a navigator of the sessions (CARD-21, CARD-22, CARD-26..CARD-31) ----
// Sessions and objects are nodes, each object once, with a line to every session it is linked to: own (solid), in
// another session (dashed), mention (dotted). The map shows a focus (CARD-28): one session or object and its links,
// drawn as a flower; the focus follows the session of the terminal's current tab (CARD-30). Above
// it the navigator (CARD-31): a tile for each live session; a click puts it in focus. The map is drawn once and then
// changed in place (each node keyed by its session or object), so the zoom, the lit node and an open menu survive the
// board's refresh. Places are in px on a stage that is zoomed and moved as a whole (CARD-26).
const MAP = {key: null, pos: null, kind: "radial"};  // the places, kept until the focus changes or a session in it comes or goes (CARD-22)
const MAPV = {root: null, nodes: new Map(), paths: [], adj: new Map(), lit: null, bar: null, nav: null, shown: {}, raf: 0, b: null, center: null};
// the focus: its node, the earlier ones (for ←), the terminal's tab seen last, the view (null: the focus fits itself)
const MAPF = {key: null, hist: [], tty: undefined, view: null, name: ""};
// CARD-32: the kinds of line the user hid by the legend
let MAP_HIDE = new Set();
try { MAP_HIDE = new Set(JSON.parse(localStorage.getItem("mc.mapHide") || "[]")); } catch (_) {}
// two kinds of line (CARD-21): the session works on the object, or only mentions it; that another session works on a
// mentioned object shows by that session's own line to it
const MAP_KINDS = ["own", "mention"];
const mapKind = l => l.closed || l.role === "own" ? "own" : "mention";
MAP_HIDE = new Set([...MAP_HIDE].filter(k => MAP_KINDS.includes(k)));
try { const f = localStorage.getItem("mc.mapFocus"); if (f) MAPF.hist = [f]; } catch (_) {}
// CARD-30 (#96): following the terminal's tab is a mode the user turns on and off; off, the focus is pinned
MAPF.follow = true;
try { MAPF.follow = localStorage.getItem("mc.mapFollow") !== "0"; } catch (_) {}
function mapFollow(on) {
  MAPF.follow = on; MAPF.tty = undefined;  // on again: the current tab takes the focus at once
  try { localStorage.setItem("mc.mapFollow", on ? "1" : "0"); } catch (_) {}
  MAPV.bar = ""; mapRefresh();
}

// the box of a node: a session ("s:") or an object ("o:")
// CARD-28: each node as big as its text needs (mapNodeSize), within limits; until known, a default
const MAP_SIZE = new Map();
function mapBox(k) { return MAP_SIZE.get(k) || (k.startsWith("s:") ? {w: 290, h: 44} : {w: 300, h: 26}); }

// the size a node's text needs: a session's name or state, whichever is longer; an object's key and title in one line
// ("[KEY] its title") while it fits in MAX, else two balanced lines (about half of it each, so the box is a rectangle
// with no short last line), the title going on under the key (cut after the second). measure(text, bold) gives a
// text's width in px
function mapNodeSize(kind, texts, measure, max) {
  if (kind === "s") return {w: Math.round(Math.min(330, Math.max(200, measure(texts[0], true) + 36, measure(texts[1] || "", false) + 36))), h: 44};
  const MAX = max || 400, chip = measure(texts[0], false) + 12 + 18, one = chip + (texts[1] ? 6 + measure(texts[1], false) : 0) + 16;  // chip, ⋯, gap, title, sides
  return one <= MAX ? {w: Math.round(Math.max(110, one)), h: 26} : {w: Math.round(Math.min(MAX, Math.max(one / 2 + 36, chip + 16))), h: 44};
}
// the box an object really takes (#392), drawn out of sight and measured as the browser lays its text out (an estimate
// from the font is often off: wide letters, quotes, the chip's padding): one line as long as its text, when that is
// within max; else two balanced lines, made wider until the text fits in them, the edge where the text ends; kept
// by the node's text
const MAP_TRUE = new Map();
function mapTrueBox(sig, make, max) {
  if (MAP_TRUE.has(sig)) return MAP_TRUE.get(sig);
  let box = document.getElementById("mapMeasure");
  if (!box) { box = el("div", {id: "mapMeasure", class: "map-measure", "aria-hidden": "true"}); document.body.append(box); }
  const lay = (w, one, lft) => {
    const node = make();
    node.style.width = w + "px"; node.style.height = (one ? 26 : 44) + "px";
    box.replaceChildren(node);
    const t = node.querySelector(".mo-t"), tt = t.querySelector(":scope > .tn-t");
    if (lft && tt) { node.classList.add("lft"); t.insertBefore(tt, t.firstElementChild); }  // the flower's left side: "its title [KEY]"
    if (one) for (const x of [t, ...t.querySelectorAll("*")]) x.style.whiteSpace = "nowrap";
    else t.style.webkitLineClamp = "none";  // all its lines, to count them
    const r = document.createRange();
    r.selectNodeContents(t);
    const rects = [...r.getClientRects()].filter(x => x.width > 0), b = r.getBoundingClientRect();
    const width = rects.length ? Math.ceil(Math.max(...rects.map(x => x.right)) - Math.min(...rects.map(x => x.left))) + 10 : 60;  // 10: its sides
    const chip = t.firstElementChild ? Math.ceil(t.firstElementChild.getBoundingClientRect().width) : 0;
    if (lft) { if (!tt) return {lines: 1}; tt.style.webkitLineClamp = "none"; return {lines: Math.round(tt.getBoundingClientRect().height / 19)}; }
    return {width, chip, lines: Math.round(b.height / 19)};
  };
  const one = lay(4000, true);
  let out = {w: Math.max(60, one.width), h: 26};
  if (one.width > max) {
    // two lines in both of its forms: the title under its key, and on the flower's left side beside it
    const fits = w => lay(w, false).lines <= 2 && lay(w, false, true).lines <= 2;
    let w = Math.round(Math.min(max, Math.max(one.width / 2 + 36, one.chip + 26)));
    while (w < max && !fits(w)) w = Math.min(max, w + 24);
    // the edge where its text ends, if the text still takes two lines there (balanced lines break again when narrower)
    const edge = Math.max(60, Math.min(w, lay(w, false).width));
    out = {w: edge < w && !fits(edge) ? w : edge, h: 44};
  }
  box.replaceChildren();
  if (MAP_TRUE.size > 2000) MAP_TRUE.clear();
  MAP_TRUE.set(sig, out);
  return out;
}
let MAP_CTX = null;
function mapMeasure(text, bold) {
  if (!MAP_CTX) MAP_CTX = document.createElement("canvas").getContext("2d");
  const ff = getComputedStyle(document.body).fontFamily;
  MAP_CTX.font = (bold ? "600 12.5px " : "12px ") + ff;
  return MAP_CTX.measureText(text || "").width;
}

// the sessions' objects as data: each object with its links (the closed session that works on it too), the closed sessions
function mapModel(sessions) {
  const walk = ns => ns.flatMap(n => [n, ...walk(n.children || [])]);
  const objs = new Map(), closed = new Map();
  sessions.forEach((s, si) => {
    const tr = s.tree || {roots: [], groups: {}};
    for (const n of [...walk(tr.roots), ...walk((tr.groups || {}).done || []), ...walk((tr.groups || {}).owned || []), ...walk((tr.groups || {}).mention || [])]) {
      // CARD-28: tasks, pull requests, and branches with no pull request yet (a branch's builds are its state)
      if (n.kind === "branch" && (n.children || []).some(c => c.kind === "pr")) continue;
      if (n.kind !== "task" && n.kind !== "pr" && n.kind !== "branch") continue;
      const ref = n.kind === "branch" ? "⎇" + (n.repo || "") + "/" + n.ref : n.ref;
      const o = objs.get(ref) || {ref, kind: n.kind, node: n, links: [], first: si};
      if (!o.links.some(l => l.sid === s.entry.id)) o.links.push({sid: s.entry.id, role: n.role});
      if (n.role === "own") o.node = n;  // its menu is the one of the session that works on it
      if (n.owner && !n.owner.live) o.closed = n.owner;
      objs.set(ref, o);
    }
  });
  const shown = [...objs.values()];
  for (const o of shown) if (o.closed) {
    closed.set(o.closed.sid, o.closed);
    if (!o.links.some(l => l.sid === o.closed.sid)) o.links.push({sid: o.closed.sid, role: "own", closed: true});
  }
  return {sessions,
    objs: shown.sort((a, b) => a.first - b.first || a.ref.localeCompare(b.ref)), closed: [...closed.values()]};
}

// CARD-28: the part of the map a focus shows. A session brings all its tasks and pull requests (shared or not) and
// the live sessions linked to them; a task or pull request brings its live sessions. Their other objects stay out. A
// closed session is history and is not drawn: the chip of a task it worked on points to it (↗, its menu goes there).
function mapFocusModel(sessions, key) {
  const m = mapModel(sessions);
  if (!key) return {sessions: [], objs: [], closed: []};
  const objs = m.objs.filter(o => key.startsWith("o:") ? "o:" + o.ref === key : o.links.some(l => "s:" + l.sid === key))
    .map(o => ({...o, links: o.links.filter(l => !l.closed)}));
  const sids = new Set(objs.flatMap(o => o.links.map(l => l.sid)));
  if (key.startsWith("s:")) sids.add(key.slice(2));
  return {sessions: sessions.filter(s => sids.has(s.entry.id)), objs, closed: []};
}

// CARD-28, CARD-30: the next focus. st: {key, hist, tty}; inp: {tty: the terminal's current tab, sessions: [{id, tty,
// lane}], valid: the nodes there are, follow, busy: an open menu}. A new current tab with a session takes the
// focus (the old one goes to the history); a tab with none keeps it; while busy the change waits. With nothing (valid)
// in focus: the current tab's session, else the last focus, else the first session that waits, else the first one.
function mapNextFocus(st, inp) {
  let key = st.key, tty = st.tty, hist = st.hist.slice();
  const ofTab = tt => tt ? inp.sessions.find(s => s.tty === tt) : null;
  if (inp.follow && inp.tty !== tty && !inp.busy) {
    tty = inp.tty;
    const s = ofTab(tty);
    if (s && "s:" + s.id !== key) { if (key) hist.push(key); key = "s:" + s.id; }
  }
  hist = hist.filter(k => inp.valid.has(k) && k !== key).slice(-20);
  if (!key || !inp.valid.has(key)) {
    const s = ofTab(inp.tty), w = inp.sessions.find(x => x.lane === "me"), f = inp.sessions[0];
    key = s ? "s:" + s.id : hist.length ? hist.pop() : w ? "s:" + w.id : f ? "s:" + f.id : null;
  }
  return {key, hist, tty};
}

// CARD-28: a focus as a flower, drawn like a mind map. The node in focus in the middle; its objects (a task's focus:
// its sessions) branch out to the right and to the left on two arcs, labels pointing outwards; objects that lead to the
// same other session stand together, on one side, its own ones first; each other session stands in an outer column on
// that side, level with its objects. No overlaps, no chance: the same focus gives the same flower.
// the nodes next to the focus, in order: a session's objects grouped by the other session they lead to (so their lines
// do not cross), its own first; an object's sessions as the cards are ordered
function mapInner(m, center, sess) {
  const order = new Map(sess.map((k, i) => [k, i]));
  if (!center.startsWith("s:")) return sess.filter(k => k !== center).map(k => ({k, g: k, others: []}));
  return m.objs.map(o => {
    const others = o.links.map(l => "s:" + l.sid).filter(k => k !== center).sort((a, b) => order.get(a) - order.get(b));
    return {k: "o:" + o.ref, g: others.length ? others[0] : "", others, own: o.links.some(l => "s:" + l.sid === center && l.role === "own")};
  }).sort((a, b) => (a.g ? order.get(a.g) : 1e9) - (b.g ? order.get(b.g) : 1e9) || a.others.join().localeCompare(b.others.join())
    || (b.own - a.own) || a.k.localeCompare(b.k));
}

// CARD-28a (#343): the focus as a list, for a pane too narrow for the flower: the node in focus at the top, its
// objects (an object's: its sessions) in a column under it on one line down its left edge, each other session in a
// column to their right, level with its objects; no two boxes overlap, the same focus gives the same list
function mapStack(m, center, box) {
  box = box || (k => k.startsWith("s:") ? {w: 290, h: 44} : {w: 300, h: 26});
  const sess = [...m.sessions.map(s => "s:" + s.entry.id), ...m.closed.map(c => "s:" + c.sid)];
  const inner = mapInner(m, center, sess), cb = box(center), out = {[center]: {x: 0, y: 0}}, IN = 28;
  let y = cb.h + 16, wide = 0;
  for (const it of inner) {
    const b = box(it.k);
    out[it.k] = {x: IN, y};
    y += b.h + (it.k.startsWith("s:") ? 12 : 8);
    wide = Math.max(wide, IN + b.w);
  }
  const col = Math.max(cb.w, wide) + 64, list = [];
  for (const k of sess) {
    if (k === center || out[k]) continue;
    const ys = inner.filter(it => it.others.includes(k)).map(it => out[it.k].y + box(it.k).h / 2);
    list.push({k, y: ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : cb.h / 2});
  }
  list.sort((a, b) => a.y - b.y || a.k.localeCompare(b.k));
  let last = -Infinity;
  for (const o of list) {
    const b = box(o.k), top = Math.max(Math.round(o.y - b.h / 2), last);
    out[o.k] = {x: col, y: top};
    last = top + b.h + 12;
  }
  return out;
}

// CARD-28a: the layout that shows the focus bigger in a pane of vw × vh: the list only when it is clearly bigger
function mapPick(radial, stack, vw, vh) {
  const k = pos => Math.min(1, mapFitAll(mapBounds(pos), vw, vh).k);  // never bigger than life (CARD-26): a tie keeps the flower
  return k(stack) > k(radial) * 1.15 ? "stack" : "radial";
}

function mapRadial(m, center, box) {
  box = box || (k => k.startsWith("s:") ? {w: 290, h: 44} : {w: 300, h: 26});
  const row = k => box(k).h + (k.startsWith("s:") ? 12 : 8);
  const C = {x: 600, y: 300}, cb = box(center), out = {[center]: {x: C.x - cb.w / 2, y: C.y - cb.h / 2}};
  const sess = [...m.sessions.map(s => "s:" + s.entry.id), ...m.closed.map(c => "s:" + c.sid)];
  const inner = mapInner(m, center, sess);
  // two sides about as tall as each other, a group that leads to a session kept whole
  const total = inner.reduce((t, it) => t + row(it.k), 0);
  let cut = inner.length, acc = 0, best = Infinity;
  for (let i = 0; i <= inner.length; i++) {
    if (i > 0 && i < inner.length && inner[i].g && inner[i].g === inner[i - 1].g) { acc += row(inner[i].k); continue; }
    const d = Math.abs(total / 2 - acc);
    if (d < best) { best = d; cut = i; }
    if (i < inner.length) acc += row(inner[i].k);
  }
  const sides = [inner.slice(0, cut), inner.slice(cut)], base = cb.w / 2 + 110, side = {};
  sides.forEach((items, si) => {  // si 0: right, 1: left
    const hgt = items.reduce((t, it) => t + row(it.k), 0), H = hgt / 2 + 40, A = Math.min(140, 30 + items.length * 7);
    let y = C.y - hgt / 2;
    for (const it of items) {
      const b = box(it.k), cy = y + b.h / 2, dx = base + A * Math.sqrt(Math.max(0, 1 - Math.pow((cy - C.y) / H, 2)));
      out[it.k] = {x: Math.round(si ? C.x - dx - b.w : C.x + dx), y: Math.round(cy - b.h / 2)};
      side[it.k] = si; y += row(it.k);
    }
  });
  // the other sessions: on the side of most of their objects, level with them, in a column beyond the arcs
  const reach = [0, 1].map(si => Math.max(base, ...sides[si].map(it => si ? C.x - out[it.k].x : out[it.k].x + box(it.k).w - C.x)));
  const outer = [[], []];
  for (const k of sess) {
    if (k === center || out[k]) continue;
    const mine = inner.filter(it => it.others.includes(k)), r = mine.filter(it => side[it.k] === 0).length, si = r >= mine.length - r ? 0 : 1;
    const ys = mine.filter(it => side[it.k] === si).map(it => out[it.k].y + box(it.k).h / 2);
    outer[si].push({k, y: ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : C.y});
  }
  outer.forEach((list, si) => {
    list.sort((a, b) => a.y - b.y || a.k.localeCompare(b.k));
    let last = -Infinity;
    for (const o of list) { o.y = Math.max(o.y, last + 56); last = o.y; }
    for (const o of list) {
      const b = box(o.k), x = reach[si] + 120;
      out[o.k] = {x: Math.round(si ? C.x - x - b.w : C.x + x), y: Math.round(o.y - b.h / 2)};
    }
  });
  return out;
}

// CARD-32: the focus without the kinds of line the user hid: a line of a hidden kind goes, an object goes when it no
// longer reaches the session in focus (or has no line at all), a session when it has no line left
function mapFilter(m, center, hide) {
  if (!hide.size || !center) return m;
  const objs = m.objs.map(o => ({...o, links: o.links.filter(l => !hide.has(mapKind(l)))}))
    .filter(o => "o:" + o.ref === center || (o.links.length && (!center.startsWith("s:") || o.links.some(l => "s:" + l.sid === center))));
  const sids = new Set(objs.flatMap(o => o.links.map(l => l.sid)));
  if (center.startsWith("s:")) sids.add(center.slice(2));
  return {sessions: m.sessions.filter(s => sids.has(s.entry.id)), objs, closed: m.closed.filter(c => sids.has(c.sid))};
}

// lines that meet a box on the same side are spread along it, in the order of their other ends, so they do not merge
// into one; ends: [{a, b}] with the boxes' places P; gives each line's shift at its a end and its b end
function mapPorts(ends, P) {
  const sides = new Map(), out = ends.map(() => ({da: 0, db: 0}));
  ends.forEach((e, i) => {
    const a = P[e.a], b = P[e.b];
    if (!a || !b) return;
    const ab = mapBox(e.a), bb = mapBox(e.b);
    if (!(b.x > a.x + ab.w + 10 || b.x + bb.w < a.x - 10)) return;  // only the lines out of the sides
    const r = b.x + bb.w / 2 > a.x + ab.w / 2;
    for (const [k, side, other, end] of [[e.a, r, b.y + bb.h / 2, "da"], [e.b, !r, a.y + ab.h / 2, "db"]]) {
      const id = k + (side ? ">" : "<");
      if (!sides.has(id)) sides.set(id, []);
      sides.get(id).push({i, other, end, h: mapBox(k).h});
    }
  });
  for (const list of sides.values()) {
    list.sort((x, y) => x.other - y.other || x.i - y.i);
    const n = list.length, step = n > 1 ? Math.min(7, list[0].h * 0.7 / (n - 1)) : 0;
    list.forEach((x, j) => { out[x.i][x.end] = (j - (n - 1) / 2) * step; });
  }
  return out;
}

// a new node in a map whose places stay (CARD-22): near its neighbours, in the first free spot, nothing else moves
function mapPlaceFree(pos, k, near) {
  const b = mapBox(k), ps = near.map(n => pos[n]).filter(Boolean);
  const cx = ps.length ? ps.reduce((a, p) => a + p.x, 0) / ps.length : 0, cy = ps.length ? ps.reduce((a, p) => a + p.y, 0) / ps.length : 0;
  const hit = (x, y) => Object.entries(pos).some(([o, p]) => { const c = mapBox(o); return x < p.x + c.w + 12 && p.x < x + b.w + 12 && y < p.y + c.h + 6 && p.y < y + b.h + 6; });
  for (let r = 0; r < 60; r++) for (let a = 0; a < Math.max(1, r * 6); a++) {
    const x = Math.round(cx + r * 40 * Math.cos(a / Math.max(1, r * 6) * 2 * Math.PI)), y = Math.round(cy + r * 24 * Math.sin(a / Math.max(1, r * 6) * 2 * Math.PI));
    if (!hit(x, y)) return {x, y};
  }
  return {x: Math.round(cx), y: Math.round(cy)};
}

// the outer edges of all the places
function mapBounds(pos) {
  const ks = Object.keys(pos);
  if (!ks.length) return {x0: 0, y0: 0, x1: 600, y1: 200};
  return {x0: Math.min(...ks.map(k => pos[k].x)), y0: Math.min(...ks.map(k => pos[k].y)),
    x1: Math.max(...ks.map(k => pos[k].x + mapBox(k).w)), y1: Math.max(...ks.map(k => pos[k].y + mapBox(k).h))};
}

// a line from a session's box to an object's: out of the sides that face each other, or the top and the bottom
function mapEdge(a, ab, b, bb, da, db) {
  const acx = a.x + ab.w / 2, bcx = b.x + bb.w / 2, acy = a.y + ab.h / 2 + (da || 0), bcy = b.y + bb.h / 2 + (db || 0);
  if (b.x > a.x + ab.w + 10 || b.x + bb.w < a.x - 10) {
    const r = bcx > acx, x1 = r ? a.x + ab.w : a.x, x2 = r ? b.x : b.x + bb.w, mx = (x1 + x2) / 2;
    return `M${x1},${acy} C${mx},${acy} ${mx},${bcy} ${x2},${bcy}`;
  }
  const dn = bcy > acy, y1 = dn ? a.y + ab.h : a.y, y2 = dn ? b.y : b.y + bb.h, my = (y1 + y2) / 2;
  return `M${acx},${y1} C${acx},${my} ${bcx},${my} ${bcx},${y2}`;
}

// CARD-28a: a line from the focus at the list's top down its left edge, then right into a node at height dy of it
function mapSpine(c, cb, n, dy) {
  const x = c.x + 12, y = n.y + dy;
  return `M${x},${c.y + cb.h} L${x},${y - 8} Q${x},${y} ${x + 8},${y} L${n.x},${y}`;
}

// CARD-27: a node and the nodes its lines lead to ("s:" a session, "o:" an object)
function mapNeighbours(m) {
  const adj = new Map(), add = (a, b) => { if (!adj.has(a)) adj.set(a, new Set([a])); adj.get(a).add(b); };
  for (const o of m.objs) for (const l of o.links) { add("o:" + o.ref, "s:" + l.sid); add("s:" + l.sid, "o:" + o.ref); }
  return adj;
}

// CARD-26: zoom by f around the point (px, py) of the viewport, keeping that point where it is; 0.2..3 times
function mapZoomAt(v, f, px, py) {
  const k = Math.min(3, Math.max(0.2, v.k * f)), r = k / v.k;
  return {k, x: px - (px - v.x) * r, y: py - (py - v.y) * r};
}
// the whole map (its bounds b) in a viewport (vw × vh), in its middle
function mapFitAll(b, vw, vh) {
  const w = b.x1 - b.x0 + 40, h = b.y1 - b.y0 + 40, k = Math.min(3, Math.max(0.2, Math.min(vw / w, vh / h) * 0.97));
  return {k, x: (vw - w * k) / 2 - (b.x0 - 20) * k, y: (vh - h * k) / 2 - (b.y0 - 20) * k};
}

function mapVp() { return MAPV.root && MAPV.root.querySelector(".map"); }
// the view in force: the user's zoom of this focus, else the focus fits whole, in the middle, not bigger than life
function mapCurView() {
  const vp = mapVp(), b = MAPV.b || {x0: 0, y0: 0, x1: 1200, y1: 400};
  if (MAPF.view) return MAPF.view;
  const vw = vp && vp.clientWidth || 1200, vh = (vp && vp.clientHeight || 600) - 46, f = mapFitAll(b, vw, vh);  // 46: the legend's strip
  return f.k <= 1 ? f : {k: 1, x: (vw - (b.x1 - b.x0)) / 2 - b.x0, y: (vh - (b.y1 - b.y0)) / 2 - b.y0};
}
// puts the view on the stage, and sizes the viewport: all the screen below its top (the focus fitted in its middle),
// at least 360 px
function mapApply() {
  const vp = mapVp();
  if (!vp || !vp.clientWidth || !MAPV.b) return;
  const want = mapFillHeight(vp.getBoundingClientRect().top + scrollY, innerHeight);
  if (vp.style.height !== want + "px") vp.style.height = want + "px";
  const v = mapCurView();
  vp.firstChild.style.transform = `translate(${v.x}px, ${v.y}px) scale(${v.k})`;
}
function mapSetView(v) { MAPF.view = v; mapApply(); }
// CARD-26: the map's height: from where it starts on the page to the bottom of the screen, less a margin; at least 360
function mapFillHeight(top, screen) { return Math.round(Math.max(360, screen - top - 16)); }
function mapZoomBy(f) { const vp = mapVp(); if (vp) mapSetView(mapZoomAt(mapCurView(), f, vp.clientWidth / 2, vp.clientHeight / 2)); }

// CARD-27: light a node, its lines and its neighbours; the rest dims; nothing moves
function mapLight(key) {
  if (!MAPV.root || MAPV.lit === key) return;
  MAPV.lit = key;
  const line = key && key.startsWith("L:") ? MAPV.paths[+key.slice(2)] : null;  // a line: it and its two ends
  const near = line ? new Set([line.a, line.b]) : key ? MAPV.adj.get(key) || new Set([key]) : null;
  MAPV.root.classList.toggle("lit", !!near);
  for (const [k, n] of MAPV.nodes) n.el.classList.toggle("on", !!near && near.has(k));
  for (const p of MAPV.paths) p.el.classList.toggle("on", !!near && (line ? p === line : p.a === key || p.b === key));
}

// the nodes and the lines at these places
function mapDraw(P) {
  MAPV.shown = P;
  const c = MAPV.center && P[MAPV.center];
  for (const [k, n] of MAPV.nodes) {
    const p = P[k];
    if (!p) continue;
    n.el.style.left = p.x + "px"; n.el.style.top = p.y + "px"; n.el.style.width = mapBox(k).w + "px"; n.el.style.height = mapBox(k).h + "px";
    const lft = !!c && k.startsWith("o:") && p.x + mapBox(k).w <= c.x;  // a flower's left side: "its title [KEY]", the key by its line
    n.el.classList.toggle("lft", lft);
    const t = n.el.querySelector(".mo-t"), tt = t && t.querySelector(":scope > .tn-t");
    if (tt && lft !== (t.firstElementChild === tt)) t.insertBefore(lft ? tt : t.lastElementChild, t.firstElementChild);
  }
  const ports = mapPorts(MAPV.paths, P);
  // a two-line object's line to the focus meets the line of its key (the first on the right side, the last on the
  // left); a line out of its far side, where there is no key, leaves from its middle
  const keyDy = (k, other) => k.startsWith("o:") && other === MAPV.center && mapBox(k).h > 30
    ? (MAPV.nodes.get(k) && MAPV.nodes.get(k).el.classList.contains("lft") ? 9 : -9) : 0;
  MAPV.paths.forEach((p, i) => {
    const a = P[p.a], b = P[p.b];
    if (!a || !b) return;
    const spine = MAP.kind === "stack" && (p.a === MAPV.center || p.b === MAPV.center);  // CARD-28a: down the list's left edge
    const d = spine ? mapSpine(P[MAPV.center], mapBox(MAPV.center), p.a === MAPV.center ? b : a, keyDy(p.a === MAPV.center ? p.b : p.a, MAPV.center)
      + mapBox(p.a === MAPV.center ? p.b : p.a).h / 2) : mapEdge(a, mapBox(p.a), b, mapBox(p.b), ports[i].da + keyDy(p.a, p.b), ports[i].db + keyDy(p.b, p.a));
    p.el.setAttribute("d", d); p.hit.setAttribute("d", d);
  });
}
// CARD-22: the nodes glide from where they are to their new places; at once with "reduce motion"
function mapGlide(to) {
  if (MAPV.raf) cancelAnimationFrame(MAPV.raf);
  const from = MAPV.shown, moves = Object.keys(to).some(k => from[k] && (from[k].x !== to[k].x || from[k].y !== to[k].y));
  if (!moves || matchMedia("(prefers-reduced-motion: reduce)").matches) { MAPV.raf = 0; mapDraw(to); return; }
  const t0 = performance.now(), D = 380;
  const step = now => {
    const u = Math.min(1, (now - t0) / D), e = 1 - Math.pow(1 - u, 3), P = {};
    for (const k of Object.keys(to)) { const a = from[k] || to[k], b = to[k]; P[k] = {x: a.x + (b.x - a.x) * e, y: a.y + (b.y - a.y) * e}; }
    mapDraw(P);
    MAPV.raf = u < 1 ? requestAnimationFrame(step) : 0;
  };
  MAPV.raf = requestAnimationFrame(step);
}

function mapRoot() {
  const stage = el("div", {class: "map-stage"}), vp = el("div", {class: "map"}, stage);
  // CARD-28a (#389): the pane resized clearly (a tenth or more): once it rests, the focus is laid out again for its
  // new shape (the flower or the list, the objects' width) and fits the pane
  if (window.ResizeObserver) {
    let tm = 0;
    new ResizeObserver(() => { clearTimeout(tm); tm = setTimeout(() => {
      const w = vp.clientWidth, h = mapFillHeight(vp.getBoundingClientRect().top + scrollY, innerHeight);
      if (!w || !MAP.lw || (Math.abs(w - MAP.lw) < MAP.lw * 0.1 && Math.abs(h - MAP.lh) < MAP.lh * 0.1)) return;
      MAP.key = null; MAP.smax = 0; MAPF.view = null; mapRefresh();
    }, 250); }).observe(vp);
  }
  // CARD-26: a pinch, or Ctrl/⌘ with the wheel, zooms where the pointer is; the wheel alone scrolls the page
  vp.addEventListener("wheel", ev => {
    if (!ev.ctrlKey && !ev.metaKey) return;
    ev.preventDefault();
    const r = vp.getBoundingClientRect();
    mapSetView(mapZoomAt(mapCurView(), Math.exp(-Math.max(-50, Math.min(50, ev.deltaY)) * 0.01), ev.clientX - r.left, ev.clientY - r.top));
  }, {passive: false});
  vp.addEventListener("dragstart", ev => ev.preventDefault());  // a chip's link is not dragged out of the map
  // dragging the free space moves the map (CARD-26); a node keeps its click and its menu
  vp.addEventListener("pointerdown", ev => {
    if (ev.button !== 0 || ev.target.closest(".mn, .cm-menu, .map-ov")) return;
    const v0 = mapCurView(), x0 = ev.clientX, y0 = ev.clientY;
    let moving = false;
    const move = e => {
      const dx = e.clientX - x0, dy = e.clientY - y0;
      if (!moving) { if (Math.hypot(dx, dy) < 4) return; moving = true; vp.setPointerCapture(ev.pointerId); vp.classList.add("drag"); }
      mapSetView({k: v0.k, x: v0.x + dx, y: v0.y + dy});
    };
    const up = () => { vp.classList.remove("drag"); for (const [n, f] of [["pointermove", move], ["pointerup", up], ["pointercancel", up]]) vp.removeEventListener(n, f); };
    vp.addEventListener("pointermove", move); vp.addEventListener("pointerup", up); vp.addEventListener("pointercancel", up);
  });
  stage.addEventListener("pointerover", ev => {  // CARD-27: a node, or a line (its wide, unseen twin takes the pointer)
    const n = ev.target.closest(".mn"), hit = ev.target.closest && ev.target.closest(".ml-hit");
    mapLight(n ? n.dataset.k : hit ? "L:" + hit.dataset.i : null);
  });
  stage.addEventListener("pointerleave", () => mapLight(null));
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "map-lines");
  stage.append(svg);
  vp.append(el("div", {class: "map-ov map-legend"}), el("div", {class: "map-ov map-zoom"}, el("span", {class: "map-fol"}),
    el("button", {class: "map-zb", title: t("mapZoomOut"), "aria-label": t("mapZoomOut"), onclick: () => mapZoomBy(1 / 1.25)}, icon("zoomOut")),
    el("button", {class: "map-zb", title: t("mapZoomIn"), "aria-label": t("mapZoomIn"), onclick: () => mapZoomBy(1.25)}, icon("zoomIn")),
    el("button", {class: "map-zb", title: t("mapFitTip"), "aria-label": t("mapFitTip"), onclick: () => mapSetView(null)}, icon("fit"))));
  return el("div", {class: "map-wrap"}, el("div", {class: "map-nav", title: t("mapNavTip")}), el("div", {class: "empty map-empty", hidden: ""}), vp);
}

function mapRefresh() { refresh.local = true; refresh().finally(() => refresh.local = false); }
// CARD-28: put a node in focus by hand (◎, its menu, the navigator); ← goes back
function mapSetFocus(k) {
  if (!k || k === MAPF.key) return;
  if (MAPF.key) MAPF.hist.push(MAPF.key);
  MAPF.key = k; mapRefresh();
}
// the name a node goes by in the trail and the bar: a session's name, a closed session's, a task's key and title, a PR's
function mapName(k, sessions, every) {
  const s = sessions.find(x => "s:" + x.entry.id === k), c = every.closed.find(x => "s:" + x.sid === k), o = every.objs.find(x => "o:" + x.ref === k);
  if (s) return (s.name || s.entry.title || s.entry.ai_title || "").replace(/^MY CENTER:\s*/, "");
  if (c) return c.name || "";
  if (o) return (o.kind === "task" ? o.ref : o.kind === "branch" ? "⎇ " + o.node.ref : o.node.label || o.ref.replace(/^https?:\/\/[^/]+\//, "")) + (o.node.title ? " " + o.node.title : "");
  return "";
}

function mapPaintBar() {
  const sig = JSON.stringify([LANG, [...MAP_HIDE], MAPF.follow]);
  if (!MAPV.root || MAPV.bar === sig) return;
  MAPV.bar = sig;
  // CARD-30 (#383): follows the terminal, or the focus pinned: an icon among the map's controls, its state in its look
  // and tip (the navigator, CARD-31, leads to any session: no trail of earlier focuses above the map)
  const name = t(MAPF.follow ? "mapFollowOn" : "mapPinned"), tip = t(MAPF.follow ? "mapFollowOnTip" : "mapFollowOffTip");
  MAPV.root.querySelector(".map-fol").replaceChildren(el("button", {class: "map-zb map-follow" + (MAPF.follow ? "" : " pinned"),
    "aria-pressed": String(!MAPF.follow), "aria-label": name, title: name + "\n" + tip, onclick: () => mapFollow(!MAPF.follow)}, icon(MAPF.follow ? "term" : "pin")));
  // CARD-32: the legend: a sample of each kind of line; a click hides or shows that kind
  MAPV.root.querySelector(".map-legend").replaceChildren(...MAP_KINDS.map(kd => el("button", {class: "map-lg" + (MAP_HIDE.has(kd) ? " off" : ""),
    title: t("mapLgTip_" + kd) + "\n" + t("mapLgClick"), onclick: ev => {
      MAP_HIDE = legendPick(MAP_HIDE, MAP_KINDS, kd, ev.metaKey || ev.ctrlKey);
      try { localStorage.setItem("mc.mapHide", JSON.stringify([...MAP_HIDE])); } catch (_) {} mapRefresh(); }},
    el("span", {class: "lg " + kd}), t("mapLg_" + kd))));
}

// CARD-31: the navigator's tiles: each live session in the cards' order, the one in focus, the ones linked to the focus
// (they share its objects; for an object in focus, its sessions), the ones that wait for the user
function mapNav(sessions, center, fm) {
  const near = new Set([...fm.sessions.map(s => "s:" + s.entry.id)]);
  return sessions.map(s => ({k: "s:" + s.entry.id, name: (s.name || s.entry.title || s.entry.ai_title || "").replace(/^MY CENTER:\s*/, ""),
    color: s.entry.color, me: s.lane === "me", focus: "s:" + s.entry.id === center, lit: "s:" + s.entry.id !== center && near.has("s:" + s.entry.id)}));
}
function mapPaintNav(tiles) {
  const sig = JSON.stringify([LANG, tiles]);
  if (!MAPV.root || MAPV.nav === sig) return;
  MAPV.nav = sig;
  MAPV.root.querySelector(".map-nav").replaceChildren(...tiles.map(x => el("button", {class: "nv" + (x.focus ? " focus" : "") + (x.lit ? " lit" : "") + (x.me ? " me" : ""),
    style: `border-left-color:${COLORS[x.color] || "var(--line)"}`, title: x.name + (x.me ? "\n" + t("cntMe", 1) : ""),
    onclick: () => mapSetFocus(x.k)}, x.me ? el("span", {class: "dot"}) : null, el("span", {class: "nv-name", text: x.name || t("noName")}))));
  // #372: the strip is three rows at most: the tile in focus is kept in view (its own scroll only, never the page's)
  const nav = MAPV.root.querySelector(".map-nav"), f = nav.querySelector(".nv.focus");
  if (f) requestAnimationFrame(() => { const r = f.getBoundingClientRect(), n = nav.getBoundingClientRect();
    if (r.top < n.top || r.bottom > n.bottom) nav.scrollTop += r.top - n.top - (n.height - r.height) / 2; });
}

// CARD-28: ◎ puts a node in focus; it does not go to the session
function mapFocusBtn(k) {
  return el("span", {class: "mn-focus", role: "button", text: "◎", title: t("mapFocusOn"), onclick: ev => { ev.stopPropagation(); ev.preventDefault(); mapSetFocus(k); }});
}

// the map of these sessions: always the same root, changed in place; the caller puts it on the page, then mapApply()
// a node's chip on the map: a task, a pull request, or a branch with the state of its builds (CARD-28)
function mapObjChip(n, home, fm) {
  if (n.kind === "task") return taskChip(n, home, fm);
  if (n.kind === "pr") return prChip(n, home, fm);
  const chains = (n.children || []).filter(c => c.kind === "chain").map(c => c.tc).filter(Boolean);
  const st = !chains.length ? null : chains.some(g => g.state !== "finished") ? ["⟳", "var(--busy)"]
    : chains.some(g => g.status !== "SUCCESS") ? ["✗", "var(--me)"] : ["✓", "var(--done)"];
  const tc = st ? el("a", {class: "chip", href: chains[0].root ? chains[0].root.url : chains[0].chain_url, target: "_blank", style: "color:" + st[1],
    text: "TC " + st[0], title: chains.map(g => (g.root ? g.root.name : g.title) + " · " + (g.root ? g.root.status || g.root.state : g.state)).join("\n")}) : null;
  return el("span", {class: "mo-br"}, branchChip(n), tc);
}
const mapObjTitle = n => n.kind === "branch" ? (n.repo ? el("span", {class: "tn-t", text: n.repo}) : null) : titleOf(n);
function mapView(sessions) {
  // CARD-28, CARD-30: which node is in focus now
  const every = mapModel(sessions);
  const valid = new Set([...sessions.map(s => "s:" + s.entry.id), ...every.objs.map(o => "o:" + o.ref)]);
  const was = MAPF.key, nx = mapNextFocus(MAPF, {tty: (typeof FRONT !== "undefined" && FRONT.tty) || null, follow: MAPF.follow, valid,
    busy: !!(typeof CHIP_MENU !== "undefined" && CHIP_MENU), sessions: sessions.map(s => ({id: s.entry.id, tty: s.tty, lane: s.lane}))});
  Object.assign(MAPF, nx);
  if (MAPF.key !== was) { MAPF.view = null; try { localStorage.setItem("mc.mapFocus", MAPF.key || ""); } catch (_) {} }
  const center = MAPF.key;
  MAPV.center = center;
  MAPF.name = center ? mapName(center, sessions, every) || t("noName") : "";
  const m = mapFilter(mapFocusModel(sessions, center), center, MAP_HIDE);
  const key = JSON.stringify([center, [...MAP_HIDE].sort(), m.sessions.map(s => s.entry.id), m.closed.map(c => c.sid), m.objs.length]);
  const keys = [...m.sessions.map(s => "s:" + s.entry.id), ...m.closed.map(c => "s:" + c.sid), ...m.objs.map(o => "o:" + o.ref)];
  // CARD-28: the widths the nodes' texts need (a title that comes later widens its node once)
  for (const s of m.sessions) MAP_SIZE.set("s:" + s.entry.id, mapNodeSize("s", [mapName("s:" + s.entry.id, sessions, every), labelText(s.label)], mapMeasure));
  const objBoxes = max => new Map(m.objs.map(o => {
    const n = o.node, live = typeof PR_BY_URL !== "undefined" && PR_BY_URL.get(o.ref);
    const chip = o.kind === "task" ? "◆ " + o.ref + (n.owner ? " ↗" : "") : o.kind === "branch" ? "⎇ " + n.ref + " TC ⟳"
      : "⇄ " + (n.label || prLabel(o.ref)) + (!live && n.state ? " · " + n.state.toLowerCase() : "");
    const home = (o.links.find(l => l.role === "own" && !l.closed) || o.links[0]).sid;
    return ["o:" + o.ref, mapTrueBox(JSON.stringify([LANG, chip, n.title, n.repo, n.missing, max]),
      () => el("div", {class: "mn mo"}, el("div", {class: "mo-t"}, mapObjChip(n, home), mapObjTitle(n))), max)];
  }));
  // an object breaks into two lines past 400px in the flower. In the list its limit is the one of several (400px up to
  // more than the pane) that draws the list biggest in the pane (#387): a tall list is bound by the pane's height, and
  // one-line objects make it lower; never above life size, the wider on a tie. Taken when the focus is laid out (#383)
  const boxIn = sz => k => sz.get(k) || mapBox(k), vp0 = mapVp();
  if (MAP.fkey !== key || !MAP.smax) {
    const vw = vp0 && vp0.clientWidth;
    if (vw && center) {
      const vh = mapFillHeight(vp0.getBoundingClientRect().top + scrollY, innerHeight) - 46;
      let best = null;
      for (const max of [400, 560, 720, 900, 1200, 1600]) {
        const k = Math.min(1, mapFitAll(mapBounds(mapStack(m, center, boxIn(objBoxes(max)))), vw, vh).k);
        if (!best || k >= best.k - 0.01) best = {max, k: Math.max(k, best ? best.k : 0)};
      }
      MAP.smax = best.max;
    } else MAP.smax = 0;
    MAP.fkey = key;
  }
  const R = objBoxes(400), S = MAP.smax > 400 ? objBoxes(MAP.smax) : R;
  const wkey = JSON.stringify(keys.map(k => [boxIn(R)(k), boxIn(S)(k)].flatMap(b => [Math.round(b.w / 20), b.h])));
  // CARD-22: laid out again only when the focus changes, a session in it comes or goes, or a node's text needs more
  // room (a title came); an object that comes later takes a free place near its sessions, and nothing else moves
  let relaid = false;
  if (MAP.key !== key + wkey || !MAP.pos) {
    const vp = mapVp(), radial = center ? mapRadial(m, center, boxIn(R)) : {};
    const stack = center && vp && vp.clientWidth ? mapStack(m, center, boxIn(S)) : null;  // CARD-28a: the pane's shape decides
    if (vp && vp.clientWidth) { MAP.lw = vp.clientWidth; MAP.lh = mapFillHeight(vp.getBoundingClientRect().top + scrollY, innerHeight); }  // #389: the shape it is laid out for
    MAP.kind = stack && mapPick(radial, stack, vp.clientWidth, mapFillHeight(vp.getBoundingClientRect().top + scrollY, innerHeight) - 46) === "stack" ? "stack" : "radial";
    MAP.pos = MAP.kind === "stack" ? stack : radial; MAP.key = key + wkey; relaid = true;
  }
  for (const [k, b] of MAP.kind === "stack" ? S : R) MAP_SIZE.set(k, b);
  const pos = MAP.pos;
  for (const k of Object.keys(pos)) if (!keys.includes(k)) delete pos[k];
  for (const o of m.objs) if (!pos["o:" + o.ref]) pos["o:" + o.ref] = mapPlaceFree(pos, "o:" + o.ref, o.links.map(l => "s:" + l.sid));
  MAPV.b = mapBounds(pos);

  if (!MAPV.root) { MAPV.root = mapRoot(); MAPV.bar = null; }  // a new root has its controls to fill
  const root = MAPV.root, stage = root.querySelector(".map-stage"), svg = stage.querySelector("svg");
  const empty = root.querySelector(".map-empty");
  empty.hidden = m.objs.length > 0 || !center; empty.textContent = t(MAP_HIDE.size ? "mapAllHidden" : "mapFocusEmpty");

  // the lines, made again each time (they hold nothing of the user's)
  MAPV.paths = [];
  const NS = "http://www.w3.org/2000/svg", sname = k => { const x = m.sessions.find(s => "s:" + s.entry.id === k), c = m.closed.find(c => "s:" + c.sid === k);
    return x ? (x.name || x.entry.title || x.entry.ai_title || "").replace(/^MY CENTER:\s*/, "") : c ? c.name : k; };
  for (const o of m.objs) for (const l of o.links) {
    const d = document.createElementNS(NS, "path"), hit = document.createElementNS(NS, "path"), tip = document.createElementNS(NS, "title");
    d.setAttribute("class", "ml " + mapKind(l) + (l.closed ? " closed" : ""));
    hit.setAttribute("class", "ml-hit"); hit.dataset.i = MAPV.paths.length;
    tip.textContent = `${o.kind === "task" ? o.ref : o.kind === "branch" ? "⎇ " + o.node.ref : o.node.label || prLabel(o.ref)} — ${sname("s:" + l.sid)}: ${t("mapLg_" + mapKind(l))}`;
    hit.append(tip);
    MAPV.paths.push({el: d, hit, a: "s:" + l.sid, b: "o:" + o.ref});
  }
  svg.replaceChildren(...MAPV.paths.map(p => p.el), ...MAPV.paths.map(p => p.hit));

  // the nodes: kept while what they say is the same
  const want = new Map();
  for (const s of m.sessions) {
    const e = s.entry, name = s.name || e.title || e.ai_title || t("noName");
    want.set("s:" + e.id, {sig: JSON.stringify([LANG, name, s.label, s.lane, e.color, "s:" + e.id === center]), make: () =>
      el("div", {class: `mn ms lane-${s.lane}` + ("s:" + e.id === center ? " center" : ""), role: "button", tabindex: "0",
        style: `border-left-color:${COLORS[e.color] || "var(--line)"}`, title: name + "\n" + labelText(s.label),
        onclick: ev => { ev.stopPropagation(); goTo(s); }, onkeydown: ev => { if (ev.key === "Enter") goTo(s); }},
        s.lane === "me" ? el("span", {class: "dot"}) : null, el("span", {class: "mn-name", text: name.replace(/^MY CENTER:\s*/, "")}),
        el("span", {class: "mn-st", text: labelText(s.label)}), mapFocusBtn("s:" + e.id))});
  }
  for (const o of m.objs) {
    const n = o.node, home = (o.links.find(l => l.role === "own" && !l.closed) || o.links[0]).sid;
    const ok = "o:" + o.ref, fm = [[t("mapFocusOn"), () => mapSetFocus(ok)]];
    want.set(ok, {sig: JSON.stringify([LANG, n, home, ok === center]), make: () =>
      el("div", {class: "mn mo" + (n.done ? " done" : "") + (ok === center ? " center" : "")},
        el("div", {class: "mo-t"}, mapObjChip(n, home, fm), mapObjTitle(n)), mapFocusBtn(ok))});
  }
  for (const [k, n] of MAPV.nodes) if (!want.has(k)) { n.el.remove(); MAPV.nodes.delete(k); delete MAPV.shown[k]; }
  for (const [k, w] of want) {
    const n = MAPV.nodes.get(k);
    if (n && n.sig === w.sig) continue;
    const node = w.make();
    node.dataset.k = k;
    if (n) { node.style.left = n.el.style.left; node.style.top = n.el.style.top; n.el.replaceWith(node); }
    else { node.classList.add("new"); stage.append(node); }
    MAPV.nodes.set(k, {sig: w.sig, el: node});
  }
  for (const [k, n] of MAPV.nodes) { n.el.style.width = mapBox(k).w + "px"; n.el.style.height = mapBox(k).h + "px"; }  // their size at once
  // new nodes start at their place; the others glide there when the map was laid out again, else stay
  const shown = {...MAPV.shown};
  for (const k of keys) if (!shown[k]) shown[k] = pos[k];
  MAPV.shown = shown;
  if (relaid) mapGlide({...pos}); else if (!MAPV.raf) mapDraw({...pos});
  svg.setAttribute("width", Math.max(1, MAPV.b.x1 + 40)); svg.setAttribute("height", Math.max(1, MAPV.b.y1 + 40));
  MAPV.adj = mapNeighbours(m);
  mapPaintBar();
  mapPaintNav(mapNav(sessions, center, m));
  const lit = MAPV.lit; MAPV.lit = undefined; mapLight(lit && MAPV.nodes.has(lit) ? lit : null);
  return root;
}

// CARD-26: + and − zoom the map when nothing else takes the keys
addEventListener("keydown", ev => {
  if (VIEW !== "map" || !MAPV.root || !MAPV.root.isConnected || ev.ctrlKey || ev.metaKey || ev.altKey) return;
  if (ev.target.closest && ev.target.closest("input,textarea,select,[contenteditable]") || document.querySelector("dialog[open]")) return;
  if (ev.key === "+" || ev.key === "=") { ev.preventDefault(); mapZoomBy(1.25); }
  else if (ev.key === "-" || ev.key === "−") { ev.preventDefault(); mapZoomBy(1 / 1.25); }
});
addEventListener("resize", () => { if (VIEW === "map") mapApply(); });
