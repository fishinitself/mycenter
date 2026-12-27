// ---- the map: the sessions as a tree, the focus open (CARD-21, CARD-22, CARD-26..CARD-32) ----
// Every live session is a leaf of a tree (a root, a branch for each state; a branch the user folded keeps only the
// leaves the focus needs, CARD-31); the session in focus (CARD-28) is open to
// the right: its objects, each with a line to every session it is linked to: works on it (solid), mentions it
// (dotted). The focus follows the session of the terminal's current tab (CARD-30); a click on a leaf puts it in
// focus. The map is drawn once and then
// changed in place (each node keyed by its session or object), so the zoom, the lit node and an open menu survive the
// board's refresh. Places are in px on a stage that is zoomed and moved as a whole (CARD-26).
const MAP = {pos: null};  // the places last laid out (CARD-22)
const MAPV = {root: null, nodes: new Map(), paths: [], tree: [], adj: new Map(), lit: null, bar: null, shown: {}, raf: 0, b: null, center: null};
// the focus: its node, the earlier ones (for ←), the terminal's tab seen last, the view (null: the focus fits itself)
const MAPF = {key: null, hist: [], tty: undefined, view: null, name: "", shown: null, views: new Map(), restore: undefined};
const MAP_NARROW = 860;
const MAP_LEAF = [240, 560];  // #544: a leaf's width: as its name and marks need, within these   // a pane narrower than this puts the focus's objects under its leaf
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

// the box of a node: a session's leaf ("s:"), a branch ("g:") or an object ("o:"); the tree has no root (#544)
// CARD-28: an object as big as its text needs (mapTrueBox), within limits; until known, a default
const MAP_SIZE = new Map();
function mapBox(k) {
  return MAP_SIZE.get(k) || (k.startsWith("s:") ? {w: 360, h: 30} : k.startsWith("g:") ? {w: 160, h: 30} : k.startsWith("f:") || k.startsWith("z:") ? {w: 200, h: 26} : k.startsWith("k:") ? {w: 150, h: 28} : {w: 300, h: 26});
}
// CARD-28 (#500): the tree's branches, in order: waits for the user, working, free (a snoozed session is free)
const MAP_LANES = ["me", "busy", "wait", "others", "done"];  // M-0a (#597, #601): waiting on a process, on others, then idle
const mapLane = s => MAP_LANES.includes(s.lane) ? s.lane : "done";
// CARD-31 (#514): the branches the user folded (▸); "free" starts folded; remembered in the browser
let MAP_FOLD = new Set(["done"]);
try { const f = localStorage.getItem("mc.mapFold"); if (f !== null) MAP_FOLD = new Set(JSON.parse(f).filter(x => MAP_LANES.includes(x))); } catch (_) {}
function mapFoldLane(lane) {
  if (MAP_FOLD.has(lane)) MAP_FOLD.delete(lane); else MAP_FOLD.add(lane);
  try { localStorage.setItem("mc.mapFold", JSON.stringify([...MAP_FOLD])); } catch (_) {}
  mapRefresh();
}
// CARD-31 (#514): the leaves drawn: a folded branch keeps the session in focus, those linked to it and the terminal's,
// and counts the rest ({lane: n}); nothing folds by itself
function mapFolded(sessions, fold, keep) {
  const shown = [], more = {};
  for (const s of sessions) {
    const lane = mapLane(s);
    if (!fold.has(lane) || keep.has("s:" + s.entry.id)) shown.push(s); else more[lane] = (more[lane] || 0) + 1;
  }
  return {shown, more};
}
// CARD-28 (#514): since when a session is in its state: a working one since its turn began, else since its last words
// or its state's start, whichever is later
function mapSince(s) {
  return s.lane === "busy" ? s.status_since || 0 : Math.max(s.status_since || 0, typeof tsSec === "function" ? tsSec(s.entry.last_text_ts) : 0);
}
// CARD-28 (#514): the session that waits for the user longest ({k, t0}), or null
function mapLongest(sessions) {
  let best = null;
  for (const s of sessions) if (mapLane(s) === "me") {
    const t0 = mapSince(s);
    if (t0 > 0 && (!best || t0 < best.t0)) best = {k: "s:" + s.entry.id, t0};
  }
  return best;
}
// CARD-29 (#514): what is wrong at a session, from what the board already knows: its pull requests whose builds
// failed (✗ CI; seen or not: a red build stays red), and the Radar's items that wait for it (💬)
function mapBadges(sid) {
  const prs = typeof PRS !== "undefined" && PRS ? [...PRS.mine, ...PRS.reviews] : [];
  const red = prs.filter(p => liveOwner(p) === sid && prRed(p).length).length;
  const asks = typeof sessionWaits === "function" ? sessionWaits(sid).length : 0;
  return {red, asks};
}
// CARD-28 (#514): n: the next session that waits for the user after the one in focus, in the cards' order (as the
// waiting list, CARD-33), round again; null when none waits
function mapNextWaiting(sessions, key) {
  const w = sessions.filter(s => mapLane(s) === "me").map(s => "s:" + s.entry.id);
  if (!w.length) return null;
  return w[(w.indexOf(key) + 1) % w.length];
}

// the box an object really takes (#392), drawn out of sight and measured as the browser lays its text out (an estimate
// from the font is often off: wide letters, quotes, the chip's padding): one line as long as its text, when that is
// within max; else two balanced lines, made wider until the text fits in them, the edge where the text ends; kept
// by the node's text
const MAP_TRUE = new Map();
// #522: the width a node's rows need, laid out on one line each in this theme's font (the widest row); sig names
// what it says, make gives the rows (null for none)
const MAP_FITW = new Map();
function mapFitW(sig, make) {
  sig = (document.documentElement.dataset.theme || "") + sig;
  if (MAP_FITW.has(sig)) return MAP_FITW.get(sig);
  let box = document.getElementById("mapMeasure");
  if (!box) { box = el("div", {id: "mapMeasure", class: "map-measure", "aria-hidden": "true"}); document.body.append(box); }
  const rows = make().filter(Boolean);
  for (const r of rows) { r.style.display = "inline-flex"; r.style.flexWrap = "nowrap"; r.style.width = "max-content"; r.style.position = "static"; }
  box.replaceChildren(...rows);
  const w = Math.ceil(Math.max(0, ...rows.map(r => r.getBoundingClientRect().width))) + 2;
  box.replaceChildren();
  if (MAP_FITW.size > 500) MAP_FITW.clear();
  MAP_FITW.set(sig, w);
  return w;
}
function mapTrueBox(sig, make, max) {
  sig = (document.documentElement.dataset.theme || "") + sig;  // each theme has its own font: measured again in it (#522)
  if (MAP_TRUE.has(sig)) return MAP_TRUE.get(sig);
  let box = document.getElementById("mapMeasure");
  if (!box) { box = el("div", {id: "mapMeasure", class: "map-measure", "aria-hidden": "true"}); document.body.append(box); }
  const lay = (w, one) => {
    const node = make();
    node.style.width = w + "px"; node.style.height = (one ? 26 : 44) + "px";
    box.replaceChildren(node);
    const t = node.querySelector(".mo-t");
    if (one) for (const x of [t, ...t.querySelectorAll("*")]) x.style.whiteSpace = "nowrap";
    else t.style.webkitLineClamp = "none";  // all its lines, to count them
    const r = document.createRange();
    r.selectNodeContents(t);
    const rects = [...r.getClientRects()].filter(x => x.width > 0), b = r.getBoundingClientRect();
    const width = rects.length ? Math.ceil(Math.max(...rects.map(x => x.right)) - Math.min(...rects.map(x => x.left))) + 10 : 60;  // 10: its sides
    const chip = t.firstElementChild ? Math.ceil(t.firstElementChild.getBoundingClientRect().width) : 0;
    return {width, chip, lines: Math.round(b.height / 19)};
  };
  const one = lay(4000, true);
  let out = {w: Math.max(60, one.width), h: 26};
  if (one.width > max) {
    // two lines: the title going on under its key
    const fits = w => lay(w, false).lines <= 2;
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
// CARD-27 (#516): why a session is linked to an object, for its line's tip: linked by hand, its work names it, its
// branch, its branch's pull request, a pull request it made, or its words only name it
function mapWhy(n, up) {
  if (n.role !== "own") return "named";
  if (n.kind === "task") return n.linked ? "byHand" : "itsWork";
  if (n.kind === "branch") return "itsBranch";
  return up && up.kind === "branch" ? "branchPr" : "made";
}
function mapModel(sessions) {
  const walk = (ns, up) => ns.flatMap(n => [[n, up], ...walk(n.children || [], n)]);
  const objs = new Map(), closed = new Map();
  sessions.forEach((s, si) => {
    const tr = s.tree || {roots: [], groups: {}};
    for (const [n, up] of [...walk(tr.roots), ...walk((tr.groups || {}).done || []), ...walk((tr.groups || {}).owned || []), ...walk((tr.groups || {}).mention || [])]) {
      // CARD-28: tasks, pull requests, and branches with no pull request yet (a branch's builds are its state)
      if (n.kind === "branch" && (n.children || []).some(c => c.kind === "pr")) continue;
      if (n.kind !== "task" && n.kind !== "pr" && n.kind !== "branch") continue;
      const ref = n.kind === "branch" ? "⎇" + (n.repo || "") + "/" + n.ref : n.ref;
      const o = objs.get(ref) || {ref, kind: n.kind, node: n, links: [], first: si};
      if (!o.links.some(l => l.sid === s.entry.id)) o.links.push({sid: s.entry.id, role: n.role, why: mapWhy(n, up)});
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

// CARD-28: a finished object, as on a card (CARD-8): an issue done in its tracker, a pull request merged, declined or
// closed
function mapDone(o) {
  return !!o.node.done || (o.kind === "pr" && ["MERGED", "CLOSED", "DECLINED"].includes(String(o.node.state || "").toUpperCase()));
}
// #522: the state of each kind's group: "fold", "active" (what is not finished, the finished ones as one row), "all";
// active at first; remembered in the browser
const MAP_KINDS_G = ["task", "pr", "branch", "build", "msg"];
let MAP_GST = {};
try { MAP_GST = JSON.parse(localStorage.getItem("mc.mapGroups") || "{}") || {}; } catch (_) {}
function mapGroupSet(kind, st) {
  for (const k of kind ? [kind] : MAP_KINDS_G.concat(MAP_MEAN)) MAP_GST[k] = MAP_MEAN.includes(k) && st === "active" ? "all" : st;
  try { localStorage.setItem("mc.mapGroups", JSON.stringify(MAP_GST)); } catch (_) {}
  MAPV.bar = ""; mapRefresh();
}
const MAP_NEXT_ST = {fold: "active", active: "all", all: "fold"};
function mapGroupStep(kind) {
  if (MAP_MEAN.includes(kind)) return mapGroupSet(kind, (MAP_GST[kind] || (kind === "done" ? "fold" : "all")) === "fold" ? "all" : "fold");  // #553: open or folded
  mapGroupSet(kind, MAP_NEXT_ST[MAP_GST[kind] || "active"]);
}
// #522: the focus's groups: members [{k, kind, done}] in their order, st the states. Each kind that has members, in
// MAP_KINDS_G's order: {k: "k:"+kind, kind, n, fin, state, items}; items: none folded, the unfinished and "z:"+kind when
// active (the row of the finished ones), all of them when all
// CARD-43 (#553): a task's groups are by meaning (kinds MAP_MEAN): each open, Done folded, until the user steps one
function mapGroups(members, st, kinds = MAP_KINDS_G) {
  const out = [], byMean = kinds === MAP_MEAN;
  for (const kind of kinds) {
    const of = members.filter(x => x.kind === kind);
    if (!of.length) continue;
    const state = st[kind] || (byMean ? (kind === "done" ? "fold" : "all") : "active"), fin = of.filter(x => x.done).length;
    const items = state === "fold" ? [] : state === "all" ? of.map(x => x.k) : of.filter(x => !x.done).map(x => x.k).concat(fin ? ["z:" + kind] : []);
    out.push({k: "k:" + kind, kind, n: of.length, fin, state, items});
  }
  return out;
}
// #522: a part is finished as an object is (mapDone); a build when it passed; a message never
function mapPartDone(p) {
  if (p.kind === "build") { const g = p.node.tc || {}; return g.state === "finished" && g.status === "SUCCESS"; }
  if (p.kind === "pr") return mapDone({kind: "pr", node: p.node});
  return false;
}
const MAP_ST_ICON = {fold: "chevR", active: "activeOnly", all: "chevD"};  // a group's state, drawn
const mapGroupBody = g => [el("span", {class: "mk-st"}, icon(MAP_ST_ICON[g.state])), el("span", {class: "mk-name", text: t((MAP_MEAN.includes(g.kind) ? "mapMean_" : "mapKind_") + g.kind)}),
  el("b", {class: "mk-n", text: String(g.n)})];
const mapFinText = g => el("span", {class: "tn-t", text: t(g.kind === "build" ? "mapFinBuild" : "mapFin", g.fin)});

// CARD-28 (#516): what an object in focus is made of, from the sessions' trees: a task's branches (a branch with pull
// requests: its pull requests) and their builds, and the board's pull requests whose title or branch names the task
// (prs: its list); a pull request's or a branch's builds. [{k, kind, node, sid}], each once
function mapParts(sessions, o, prs, keyOf) {
  const out = new Map(), add = (k, kind, node, sid) => { if (!out.has(k)) out.set(k, {k, kind, node, sid}); };
  const builds = (br, sid) => { for (const c of br.children || []) if (c.kind === "chain") add("b:" + c.ref, "build", c, sid); };
  const branch = (br, sid) => {
    const prs = (br.children || []).filter(c => c.kind === "pr");
    if (!prs.length) add("p:⎇" + (br.repo || "") + "/" + br.ref, "branch", br, sid);
    for (const p of prs) add("p:" + p.ref, "pr", p, sid);
    builds(br, sid);
  };
  const walk = (ns, up, sid) => { for (const n of ns) {
    if (o.kind === "task" && n.kind === "task" && n.ref === o.ref)
      for (const c of n.children || []) { if (c.kind === "branch") branch(c, sid); else if (c.kind === "pr") add("p:" + c.ref, "pr", c, sid); }
    if (o.kind === "pr" && n.kind === "pr" && n.ref === o.ref && up && up.kind === "branch") builds(up, sid);
    if (o.kind === "branch" && n.kind === "branch" && "⎇" + (n.repo || "") + "/" + n.ref === o.ref) builds(n, sid);
    walk(n.children || [], n, sid);
  } };
  for (const s of sessions) walk((s.tree || {}).roots || [], null, s.entry.id);
  // CARD-43 (#553): a session whose one task this is (S-22): its pull requests and branches that stand under no task
  if (o.kind === "task" && keyOf) for (const s of sessions) if (keyOf(s) === o.ref)
    for (const n of (s.tree || {}).roots || []) { if (n.kind === "branch") branch(n, s.entry.id); else if (n.kind === "pr") add("p:" + n.ref, "pr", n, s.entry.id); }
  if (o.kind === "task") for (const p of prs || []) if ((p.keys || []).includes(o.ref))
    add("p:" + p.url, "pr", {kind: "pr", ref: p.url, role: "mention", title: p.title, children: []}, p.card_of || null);
  return [...out.values()];
}
// CARD-43 (#552): what a part means for the task in focus: "block" (a failed build; a pull request whose checks
// failed), "me" (waiting for you: a pull request that waits for my review or my merge, a message that names the task,
// a session of the task that waits for me), "work" (in progress: a running build, a branch without a pull request, a
// pull request in review or with its checks running) or "done" (merged, closed, passed). live: the board's own record
// of a pull request ({role, category, red: its failed checks}), when it has one
const MAP_MEAN = ["block", "me", "work", "done"];
function mapMeaning(p, live) {
  if (p.kind === "ask" || p.kind === "msg") return "me";
  if (p.kind === "build") { const g = p.node.tc || {}; return g.state !== "finished" ? "work" : g.status === "SUCCESS" ? "done" : "block"; }
  if (p.kind === "pr") {
    if (mapPartDone(p)) return "done";
    if (live && live.red) return "block";
    if (live && (live.role === "reviewer" || live.category === "me" || live.category === "ready")) return "me";
  }
  return "work";
}
// CARD-43 (#552): how many parts mean each, in MAP_MEAN's order: the task's one line, from the same meanings as its groups
function mapMeanCount(ps, live) {
  const n = Object.fromEntries(MAP_MEAN.map(x => [x, 0]));
  for (const p of ps) n[mapMeaning(p, live(p))]++;
  return n;
}
// CARD-43 (#552): a task's sessions that wait for me, as parts: their question is what the task waits on
function mapAsks(sessions, o) {
  const sids = new Set(o.links.filter(l => !l.closed).map(l => l.sid));
  return sessions.filter(s => sids.has(s.entry.id) && s.lane === "me").map(s => ({k: "a:" + s.entry.id, kind: "ask", sid: s.entry.id, s}));
}
// CARD-43 (#552): the board's record of a part's pull request, for its meaning
function mapLive(p) {
  const pr = p.kind === "pr" && typeof PR_BY_URL !== "undefined" ? PR_BY_URL.get(p.node.ref) : null;
  return pr ? {role: pr.role, category: pr.category, red: typeof prRed === "function" ? prRed(pr).length : 0} : null;
}
// CARD-43 (#552): "Blocks 2 · Waiting for you 1 · In progress 2 · Done 2": the meanings that have parts
const mapSum = n => n && MAP_MEAN.some(x => n[x]) ? el("div", {class: "mo-sum"}, ...MAP_MEAN.filter(x => n[x]).flatMap((x, i) =>
  [i ? el("span", {class: "mo-sep", text: " · "}) : null, el("span", {class: "mo-m m-" + x}, t("mapMean_" + x) + " ", el("b", {text: String(n[x])}))])) : null;

// CARD-28 (#516): the Radar's messages that name a task (a mail, a Teams chat, a meeting: their keys), at most six
function mapMsgs(key, feeds) {
  const out = [];
  for (const [name, f] of feeds) for (const it of f.items || [])
    if ((it.keys || []).includes(key) && out.length < 6) out.push({k: "q:" + name + ":" + it.id, kind: "msg", feed: name, item: it});
  return out;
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

// CARD-28 (#500): the sessions as a tree, like a mind map: the root, a branch for each state that has sessions, each
// live session a leaf in the cards' order (CARD-18); the focus's objects in a column right of the leaves, level with
// the session in focus (an object in focus: level with its sessions). No overlaps, no chance: the same sessions and
// focus give the same tree; a session's new state moves its leaf to its branch
// #522: a column of children around their parent, as on a circle: the middle ones further right, the outer ones nearer;
// i of n, the most it moves; none for one or two children
function mapArc(i, n, amp) {
  if (n < 3) return 0;
  const c = (i - (n - 1) / 2) / ((n - 1) / 2);
  return Math.round(amp * (1 - c * c));
}
function mapTree(sessions, m, center, box, more, narrow) {
  box = box || mapBox; more = more || {};
  const MAP_ARC = 24;  // #522: how far the middle of a column stands out
  // the leaves stand right of the widest branch (#522: a branch is as wide as its words)
  // CARD-28 (#544): no root: the branches stand at the left edge (the count of sessions is among the map's controls)
  const GX = 0, SX = GX + Math.max(150, ...MAP_LANES.map(l => box("g:" + l).w)) + 40, out = {};
  const order = MAP_LANES.flatMap(l => sessions.filter(s => mapLane(s) === l)).map(s => "s:" + s.entry.id);
  // #522: the focus's objects in groups by kind ({k, items}); without groups, a session's objects in one column (mapInner)
  const groups = m.groups || null, isS = center && center.startsWith("s:") && order.includes(center);
  const sItems = isS && !groups ? mapInner(m, center, order).map(it => it.k) : [];
  // a group beside its items, the group level with their middle; blocks one under another, their middle at mid
  const blocksOf = () => groups.map(g => {
    const ih = g.items.reduce((t, k) => t + box(k).h + 8, 0) - 8, h = Math.max(box(g.k).h, ih);
    return {g, ih, h};
  });
  const groupsTop = mid => Math.max(0, Math.round(mid - (blocksOf().reduce((t, b) => t + b.h + 14, 0) - 14) / 2));
  const groupsH = () => blocksOf().reduce((t, b) => t + b.h + 14, 0) - 14;
  const place = (gx, ix, mid) => {
    const blocks = blocksOf();
    let y = groupsTop(mid);
    for (const b of blocks) {
      out[b.g.k] = {x: gx + mapArc(blocks.indexOf(b), blocks.length, MAP_ARC), y: Math.round(y + b.h / 2 - box(b.g.k).h / 2)};
      let iy = y + (b.h - Math.max(0, b.ih)) / 2;
      b.g.items.forEach((k, j) => { out[k] = {x: ix + mapArc(j, b.g.items.length, MAP_ARC), y: Math.round(iy)}; iy += box(k).h + 8; });
      y += b.h + 14;
    }
  };
  const gw = groups ? Math.max(0, ...groups.map(g => box(g.k).w)) : 0;
  let y = 0;
  for (const lane of MAP_LANES) {
    const ss = sessions.filter(s => mapLane(s) === lane);
    if (!ss.length && !more[lane]) continue;
    const top = y;
    for (const s of ss) {
      const k = "s:" + s.entry.id;
      out[k] = {x: SX, y}; y += box(k).h + 6;
      // CARD-28 (#515): in a narrow pane the focus's objects stand under its leaf, the leaves below make room
      if (narrow && k === center) {
        if (groups) for (const g of groups) {
          out[g.k] = {x: SX + 28, y}; y += box(g.k).h + 6;
          for (const it of g.items) { out[it] = {x: SX + 56, y}; y += box(it).h + 6; }
        } else for (const it of sItems) { out[it] = {x: SX + 28, y}; y += box(it).h + 6; }
      }
    }
    if (more[lane]) { out["f:" + lane] = {x: SX, y}; y += box("f:" + lane).h + 6; }  // CARD-31: "+N folded"
    if (!narrow) {  // #522: a branch's leaves on an arc around it
      const col = ss.map(s => "s:" + s.entry.id).concat(more[lane] ? ["f:" + lane] : []);
      col.forEach((k, i) => { out[k].x += mapArc(i, col.length, MAP_ARC); });
    }
    y = Math.max(y, top + box("g:" + lane).h + 6);  // a branch taller than its leaves (its longest wait) keeps its room
    const mid = (top + y - 6) / 2;
    out["g:" + lane] = {x: GX, y: Math.round(mid - box("g:" + lane).h / 2)};
    y += 22;
  }
  const mid = k => out[k].y + box(k).h / 2;
  // #563: the focus's column stands right of the leaves its lines pass, those level with the rows [y0, y1] it spans,
  // not right of the widest leaf of the whole map: a long name elsewhere no longer stretches the focus's line
  const rows = Object.keys(out).filter(k => k.startsWith("s:") || k.startsWith("f:"));
  const reach = (y0, y1) => Math.max(SX, ...rows.filter(k => out[k].y < y1 + 6 && out[k].y + box(k).h > y0 - 6).map(k => out[k].x + box(k).w)) + 110;
  if (narrow && isS && (groups ? groups.length : sItems.length)) return out;
  if (isS && out[center]) {
    const c0 = out[center].y, c1 = c0 + box(center).h;
    if (groups) { const y0 = groupsTop(mid(center)), ox = reach(Math.min(c0, y0), Math.max(c1, y0 + groupsH())); place(ox, ox + gw + 70 + MAP_ARC, mid(center)); }
    else {
      const hgt = sItems.reduce((t, k) => t + box(k).h + 8, 0) - 8;
      let oy = Math.max(0, Math.round(mid(center) - hgt / 2));
      const ox = reach(Math.min(c0, oy), Math.max(c1, oy + hgt));
      for (const k of sItems) { out[k] = {x: ox, y: oy}; oy += box(k).h + 8; }
    }
  } else if (center && center.startsWith("o:")) {
    // a task or pull request in focus: level with its sessions; its parts' groups right of it (#516)
    const o = m.objs.find(x => "o:" + x.ref === center), ks = (o ? o.links : []).map(l => "s:" + l.sid).filter(k => out[k]), ys = ks.map(mid);
    const at = ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : 0, top = Math.max(0, Math.round(at - box(center).h / 2));
    const ox = reach(Math.min(top, ...ks.map(k => out[k].y)), Math.max(top + box(center).h, ...ks.map(k => out[k].y + box(k).h)));
    out[center] = {x: ox, y: top};
    if (groups && groups.length) { const px = ox + box(center).w + 90; place(px, px + gw + 70 + MAP_ARC, mid(center)); }
  }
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

// #522: a line from a node down to one indented under it: down along the child's left side, then into it
function mapElbow(a, ab, b, bb) {
  const x = Math.max(a.x + 8, b.x - 12), y = b.y + bb.h / 2;
  return `M${x},${a.y + ab.h} L${x},${y - 6} Q${x},${y} ${x + 6},${y} L${b.x},${y}`;
}

// CARD-27: a node and the nodes its lines lead to ("s:" a session, "o:" an object)
function mapNeighbours(m) {
  const adj = new Map(), add = (a, b) => { if (!adj.has(a)) adj.set(a, new Set([a])); adj.get(a).add(b); };
  for (const o of m.objs) for (const l of o.links) { add("o:" + o.ref, "s:" + l.sid); add("s:" + l.sid, "o:" + o.ref); }
  return adj;
}

// CARD-26 (#544): never smaller than this: names stay readable, a bigger map makes the page longer and is dragged
const MAP_KMIN = 0.7;
// CARD-26: zoom by f around the point (px, py) of the viewport, keeping that point where it is; MAP_KMIN..3 times
function mapZoomAt(v, f, px, py) {
  const k = Math.min(3, Math.max(MAP_KMIN, v.k * f)), r = k / v.k;
  return {k, x: px - (px - v.x) * r, y: py - (py - v.y) * r};
}
// the whole map (its bounds b) in a viewport (vw × vh), in its middle
function mapFitAll(b, vw, vh) {
  const w = b.x1 - b.x0 + 40, h = b.y1 - b.y0 + 40, k = Math.min(3, Math.max(MAP_KMIN, Math.min(vw / w, vh / h) * 0.97));
  // in the middle when it fits; else from its top left corner (the rest is dragged to, or below on the longer page)
  return {k, x: Math.max(0, (vw - w * k) / 2) - (b.x0 - 20) * k, y: Math.max(0, (vh - h * k) / 2) - (b.y0 - 20) * k};
}

// CARD-26 (#516): the view v, zoomed out just enough for the bounds b to fit vw × vh, the corner (x0, y0) staying where
// it is on the screen; then moved left or up only if the far side still does not fit. v as it is when b fits
function mapRoom(v, b, vw, vh) {
  const M = 20, sx = v.x + b.x0 * v.k, sy = v.y + b.y0 * v.k;
  const fits = (k, x, y) => x + b.x0 * k >= -1 && y + b.y0 * k >= -1 && x + b.x1 * k <= vw + 1 && y + b.y1 * k <= vh + 1;
  if (fits(v.k, v.x, v.y)) return v;
  const W = b.x1 - b.x0, H = b.y1 - b.y0, kf = Math.min(v.k, (vw - 2 * M) / W, (vh - 2 * M) / H);
  const kc = Math.min(v.k, (vw - M - Math.max(0, sx)) / W, (vh - M - Math.max(0, sy)) / H);  // from the corner where it is
  const k = Math.max(MAP_KMIN, kc >= 0.6 * kf ? kc : kf);  // the corner stays, unless that would make it all too small
  let x = sx - b.x0 * k, y = sy - b.y0 * k;
  x -= Math.max(0, x + b.x1 * k - (vw - M)); y -= Math.max(0, y + b.y1 * k - (vh - M));
  return {k, x: Math.max(x, -b.x0 * k), y: Math.max(y, -b.y0 * k)};  // never past the left or the top
}
function mapVp() { return MAPV.root && MAPV.root.querySelector(".map"); }
// PANE-19 (#587): the legend's and zoom's strip: higher when a narrow pane puts them on two lines (--map-tools, CSS)
function mapToolsHeight(vp) { return vp && parseFloat(getComputedStyle(vp).getPropertyValue("--map-tools")) || 46; }
// the view in force: the user's zoom of this focus, else the focus fits whole, in the middle, not bigger than life
function mapCurView() {
  const vp = mapVp(), b = MAPV.b || {x0: 0, y0: 0, x1: 1200, y1: 400};
  if (MAPF.view) return MAPF.view;
  const vw = vp && vp.clientWidth || 1200, vh = (vp && vp.clientHeight || 600) - mapToolsHeight(vp), f = mapFitAll(b, vw, vh);
  return f.k <= 1 ? f : {k: 1, x: (vw - (b.x1 - b.x0)) / 2 - b.x0, y: (vh - (b.y1 - b.y0)) / 2 - b.y0};
}
// puts the view on the stage, and sizes the viewport: all the screen below its top (the focus fitted in its middle),
// at least 360 px
function mapApply() {
  const vp = mapVp();
  if (!vp || !vp.clientWidth || !MAPV.b) return;
  const v = mapCurView();
  // CARD-26 (#544): a tree taller than the screen at the smallest zoom makes the map, and the page, longer
  const want = Math.max(mapFillHeight(vp.getBoundingClientRect().top + scrollY, innerHeight), Math.ceil(v.y + (MAPV.b.y1 + 20) * v.k + mapToolsHeight(vp)));
  if (vp.style.height !== want + "px") vp.style.height = want + "px";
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

// the nodes and the lines at these places: the tree's own lines (root to branch to leaf) and the objects' lines
// #565: an object in focus wears a ring outside its box (outline 2px, offset 3px: .mn.center.mo); its lines end on the
// ring's outer edge, never across the ring and the gap inside it
const MAP_RING = 5;
function mapRing(k, p, b) { return k === MAPV.center && k.startsWith("o:") ? [{x: p.x - MAP_RING, y: p.y - MAP_RING}, {w: b.w + 2 * MAP_RING, h: b.h + 2 * MAP_RING}] : [p, b]; }
function mapDraw(P) {
  MAPV.shown = P;
  for (const [k, n] of MAPV.nodes) {
    const p = P[k];
    if (!p) continue;
    n.el.style.left = p.x + "px"; n.el.style.top = p.y + "px"; n.el.style.width = mapBox(k).w + "px"; n.el.style.height = mapBox(k).h + "px";
  }
  // #522: a branch's lines leave it from points spread along its side, in their leaves' order, not from one point
  const tports = mapPorts(MAPV.tree, P);
  MAPV.tree.forEach((p, i) => { if (P[p.a] && P[p.b]) p.el.setAttribute("d", mapEdge(P[p.a], mapBox(p.a), P[p.b], mapBox(p.b), tports[i].da, tports[i].db)); });
  const ports = mapPorts(MAPV.paths, P);
  // a two-line object's line to the focus meets the line of its key (the first); a line from another leaf, its middle
  const keyDy = (k, other) => k.startsWith("o:") && other === MAPV.center && mapBox(k).h > 30 ? -9 : 0;
  MAPV.paths.forEach((p, i) => {
    if (!P[p.a] || !P[p.b]) return;
    const [a, ab] = mapRing(p.a, P[p.a], mapBox(p.a)), [b, bb] = mapRing(p.b, P[p.b], mapBox(p.b));
    // #522: in a narrow pane the focus's groups and their objects hang under it: an indented tree's elbow, not a cross
    const d = MAPV.narrow && (p.a === MAPV.center || p.a.startsWith("k:")) && b.y >= a.y + ab.h - 1 && b.x > a.x ? mapElbow(a, ab, b, bb)
      : mapEdge(a, ab, b, bb, ports[i].da + keyDy(p.a, p.b), ports[i].db + keyDy(p.b, p.a));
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
  // CARD-26: a pane resized (a splitter, not only the window): the tree fits it again
  if (window.ResizeObserver) { let tm = 0; new ResizeObserver(() => { clearTimeout(tm); tm = setTimeout(() => {
    // CARD-28 (#515): crossing the narrow width lays the focus out again (under its leaf, or to the right)
    // PANE-19 (#587): a narrow pane's leaves are as wide as it allows: its width changed, they are measured again
    if (vp.clientWidth && vp.clientWidth !== MAPV.width && (vp.clientWidth < MAP_NARROW || MAPV.narrow)) mapRefresh();
    else mapApply(); }, 100); }).observe(vp); }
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
    MAPV.dragged = false;
    let moving = false;
    const move = e => {
      const dx = e.clientX - x0, dy = e.clientY - y0;
      if (!moving) { if (Math.hypot(dx, dy) < 4) return; moving = true; MAPV.dragged = true; vp.setPointerCapture(ev.pointerId); vp.classList.add("drag"); }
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
  // CARD-22 (#515): a click on a line puts its far end in focus (the end that is not the focus)
  stage.addEventListener("click", ev => {
    const hit = ev.target.closest && ev.target.closest(".ml-hit"), p = hit && MAPV.paths[+hit.dataset.i];
    if (!p || MAPV.dragged) return;
    // a group stands for the focus: its line to an object goes to the object (#522)
    const far = p.a === MAPV.center || p.a.startsWith("k:") ? p.b : p.a;
    if (far.startsWith("p:")) mapSetFocus("o:" + far.slice(2));  // a part: the object it is (#516)
    else if (far.startsWith("s:") || far.startsWith("o:")) mapSetFocus(far);
  });
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "map-lines");
  stage.append(svg);
  vp.append(el("div", {class: "map-ov map-legend"}), el("div", {class: "map-ov map-zoom"},
    el("span", {class: "map-gs"}), el("span", {class: "map-bk"}), el("span", {class: "map-nx"}), el("span", {class: "map-fol"}),
    el("button", {class: "map-zb", title: t("mapZoomOut"), "aria-label": t("mapZoomOut"), onclick: () => mapZoomBy(1 / 1.25)}, icon("zoomOut")),
    el("button", {class: "map-zb", title: t("mapZoomIn"), "aria-label": t("mapZoomIn"), onclick: () => mapZoomBy(1.25)}, icon("zoomIn")),
    el("button", {class: "map-zb", title: t("mapFitTip"), "aria-label": t("mapFitTip"), onclick: () => mapSetView(null)}, icon("fit"))));
  return el("div", {class: "map-wrap"}, el("div", {class: "empty map-empty", hidden: ""}), vp);
}

// CARD-28 (#514): the next session that waits for the user, in focus (n, or the button among the map's controls)
function mapGoWaiting() {
  const k = LAST ? mapNextWaiting(LAST.live, MAPF.key) : null;
  if (k) mapSetFocus(k);
}
function mapRefresh() { refresh.local = true; refresh().finally(() => refresh.local = false); }
// CARD-28: put a node in focus by hand (a click on its leaf, ◎, its menu)
function mapSetFocus(k) {
  if (!k || k === MAPF.key) return;
  if (MAPF.key) MAPF.hist.push(MAPF.key);
  MAPF.key = k; mapRefresh();
}
// CARD-26 (#515): ← Back: the focus before, with the zoom and place it had
function mapBack() {
  const k = MAPF.hist.pop();
  if (!k) return;
  MAPF.restore = MAPF.views.get(k) || null;
  MAPF.key = k; mapRefresh();
}
// CARD-28 (#515): the keys: ↑ ↓ the leaf above or below the focus, → the first of its objects, ← back, o opens it
function mapKey(key) {
  const pos = MAP.pos || {}, at = k => pos[k] ? pos[k].y : Infinity, c = MAPF.key;
  const leaves = Object.keys(pos).filter(k => k.startsWith("s:")).sort((a, b) => at(a) - at(b));
  if (key === "ArrowUp" || key === "ArrowDown") {
    const i = leaves.indexOf(c), j = i < 0 ? 0 : Math.max(0, Math.min(leaves.length - 1, i + (key === "ArrowUp" ? -1 : 1)));
    if (leaves[j]) mapSetFocus(leaves[j]);
  } else if (key === "ArrowRight") {
    const o = Object.keys(pos).filter(k => k.startsWith("o:") && k !== c).sort((a, b) => at(a) - at(b))[0];
    if (o) mapSetFocus(o);
  } else if (key === "ArrowLeft") mapBack();
  else if (key === "o" && c) {
    const s = c.startsWith("s:") && LAST ? LAST.live.find(x => "s:" + x.entry.id === c) : null, n = MAPV.nodes.get(c);
    const a = !s && n ? n.el.querySelector("a[href]") : null;
    if (s) goTo(s); else if (a) window.open(a.href, "_blank");
  }
}
// the name a node goes by in the trail and the bar: a session's name, a closed session's, a task's key and title, a PR's
function mapName(k, sessions, every) {
  const s = sessions.find(x => "s:" + x.entry.id === k), c = every.closed.find(x => "s:" + x.sid === k), o = every.objs.find(x => "o:" + x.ref === k);
  if (s || c) return sesName(s || c);  // S-22: the session's one name
  if (o) return (o.kind === "task" ? o.ref : o.kind === "branch" ? o.node.ref : o.node.label || o.ref.replace(/^https?:\/\/[^/]+\//, "")) + (o.node.title ? " " + o.node.title : "");
  return "";
}

function mapPaintBar() {
  const sig = JSON.stringify([LANG, [...MAP_HIDE], MAPF.follow, MAP_GST, !!MAPV.keyOpen, MAPV.nSes]);
  if (!MAPV.root || MAPV.bar === sig) return;
  MAPV.bar = sig;
  // CARD-30 (#383): follows the terminal, or the focus pinned: an icon among the map's controls, its state in its look
  // and tip (every session is a leaf of the tree: no trail of earlier focuses above the map)
  const name = t(MAPF.follow ? "mapFollowOn" : "mapPinned"), tip = t(MAPF.follow ? "mapFollowOnTip" : "mapFollowOffTip");
  MAPV.root.querySelector(".map-fol").replaceChildren(el("button", {class: "map-zb map-follow" + (MAPF.follow ? "" : " pinned"),
    "aria-pressed": String(!MAPF.follow), "aria-label": name, title: name + "\n" + tip, onclick: () => mapFollow(!MAPF.follow)}, icon(MAPF.follow ? "term" : "pin")));
  // #522: every group at once: folded, active, all (lit when every kind is in it)
  const all = st => MAP_KINDS_G.every(k => (MAP_GST[k] || "active") === st);
  MAPV.root.querySelector(".map-gs").replaceChildren(...[["fold", "foldAll", "mapAllFold"], ["active", "activeOnly", "mapAllActive"], ["all", "unfoldAll", "mapAllOpen"]].map(([st, ic, key]) =>
    el("button", {class: "map-zb map-g" + (all(st) ? " on" : ""), title: t(key), "aria-label": t(key), "aria-pressed": String(all(st)),
      onclick: () => mapGroupSet(null, st)}, icon(ic))));
  // CARD-26 (#515): ← Back to the focus before
  MAPV.root.querySelector(".map-bk").replaceChildren(el("button", {class: "map-zb map-back", title: t("mapBackTip"), "aria-label": t("mapBackTip"),
    disabled: !MAPF.hist.length || null, onclick: () => mapBack()}, icon("back")));
  // CARD-28 (#514): the next session that waits (n)
  MAPV.root.querySelector(".map-nx").replaceChildren(el("button", {class: "map-zb map-next", title: t("mapNextTip"), "aria-label": t("mapNextTip"),
    onclick: () => mapGoWaiting()}, icon("next")));
  // CARD-32: the legend: a sample of each kind of line; a click hides or shows that kind
  // CARD-28 (#544): how many live sessions the tree has (it has no root to say it)
  MAPV.root.querySelector(".map-legend").replaceChildren(el("span", {class: "map-cnt", text: t("mapNSessions", MAPV.nSes || 0)}), ...MAP_KINDS.map(kd => el("button", {class: "map-lg" + (MAP_HIDE.has(kd) ? " off" : ""),
    "aria-pressed": !MAP_HIDE.has(kd), title: t("mapLgTip_" + kd) + "\n" + t("mapLgClick"), onclick: ev => {
      MAP_HIDE = legendPick(MAP_HIDE, MAP_KINDS, kd, ev.metaKey || ev.ctrlKey);
      try { localStorage.setItem("mc.mapHide", JSON.stringify([...MAP_HIDE])); } catch (_) {} mapRefresh(); }},
    el("span", {class: "lg " + kd}), t("mapLg_" + kd))),
    // #522: ⓘ says what the marks on a leaf mean
    el("button", {class: "map-lg map-ki" + (MAPV.keyOpen ? " on" : ""), title: t("mapKeyTip"), "aria-label": t("mapKeyTip"), "aria-expanded": String(!!MAPV.keyOpen),
      onclick: () => { MAPV.keyOpen = !MAPV.keyOpen; MAPV.bar = ""; mapPaintBar(); }}, icon("info")),
    MAPV.keyOpen ? el("div", {class: "map-key"}, ...[[[icon("msg"), " N"], "mapKey_ask"], [[icon("link"), " N"], "mapKey_share"], [[icon("x")], "mapKey_red"], [">_", "mapKey_term"],
      [[icon("chevR"), icon("activeOnly"), icon("chevD")], "mapKey_groups"]].map(([k, v]) => el("div", {class: "map-key-r"}, el("b", ...(typeof k === "string" ? [{text: k}] : [{}, ...k])), el("span", {text: t(v)})))) : "");
}

// CARD-28: ◎ puts a node in focus; it does not go to the session
function mapFocusBtn(k) {
  return el("span", {class: "mn-focus", role: "button", title: t("mapFocusOn"), "aria-label": t("mapFocusOn"), onclick: ev => { ev.stopPropagation(); ev.preventDefault(); mapSetFocus(k); }}, gi("aim"));
}

// the map of these sessions: always the same root, changed in place; the caller puts it on the page, then mapApply()
// a node's chip on the map: a task, a pull request, or a branch with the state of its builds (CARD-28)
function mapObjChip(n, home, fm) {
  if (n.kind === "task") return taskChip(n, home, fm);
  if (n.kind === "pr") return prChip(n, home, fm);
  const chains = (n.children || []).filter(c => c.kind === "chain").map(c => c.tc).filter(Boolean);
  const st = !chains.length ? null : chains.some(g => g.state !== "finished") ? ["run", "var(--busy)"]
    : chains.some(g => g.status !== "SUCCESS") ? ["x", "var(--me)"] : ["ok", "var(--done)"];  // #529: icons
  const tc = st ? el("a", {class: "chip", href: chains[0].root ? chains[0].root.url : chains[0].chain_url, target: "_blank", style: "color:" + st[1],
    title: chains.map(g => (g.root ? g.root.name : g.title) + " · " + (g.root ? g.root.status || g.root.state : g.state)).join("\n")}, "TC ", gi(st[0])) : null;
  return el("span", {class: "mo-br"}, branchChip(n), tc);
}
// CARD-28 (#516): "2 sessions" on the object in focus
const mapNs = n => n >= 2 ? el("span", {class: "mn-bd ask mo-ns", text: t("mapNSessions", n)}) : null;
// CARD-28 (#516): a part's chip and words: a pull request or a branch as on a card; a build with its state in words;
// a message: where it is and what it says
// CARD-43 (#554): the board's own Fix it for a part that blocks: a pull request's failed checks (CI-11) or a failed
// build of mine in the builds feed (the same build: its link). [label, run] or null
function mapFixOf(p) {
  if (p.kind === "pr" && typeof PR_BY_URL !== "undefined" && typeof prFixes === "function") { const pr = PR_BY_URL.get(p.node.ref); return pr ? prFixes(pr)[0] || null : null; }
  if (p.kind !== "build" || typeof FEEDS === "undefined" || !FEEDS.builds) return null;
  const g = p.node.tc || {}, url = g.root ? g.root.url : g.chain_url;
  const it = url && (FEEDS.builds.items || []).find(x => x.state === "failed" && x.url === url);
  return it ? [t("fixIt"), () => feedAsk("builds", it)] : null;
}
// CARD-43 (#554): what a row of a task in focus offers: Answer (its waiting session), Fix it (what blocks), and the way
// to the part's session
function mapActs(p) {
  const live = typeof LAST !== "undefined" && LAST && LAST.live || [], s = p.kind === "ask" ? p.s : live.find(x => x.entry.id === p.sid);
  const fix = mapFixOf(p), btn = (cls, text, title, run) => el("button", {class: "mini-btn mo-act " + cls, text, title,
    onclick: ev => { ev.stopPropagation(); ev.preventDefault(); run(); }});
  return [p.kind === "ask" ? btn("primary", t("mapAnswer"), t("goTo") + " " + sesName(s), () => goTo(s)) : null,
    fix ? btn("primary", fix[0], t("fixItTip"), fix[1]) : null,
    s && p.kind !== "ask" ? el("span", {class: "mn-go mo-go", role: "button", title: t("goTo") + " " + sesName(s), "aria-label": t("goTo"),
      onclick: ev => { ev.stopPropagation(); goTo(s); }}, gi("open")) : null].filter(Boolean);
}
function mapPartBody(p, acts) {
  return acts ? [...mapPartWords(p), ...mapActs(p)] : mapPartWords(p);
}
function mapPartWords(p) {
  // CARD-43 (#553): a session of the task that waits for me: its name, and its question first
  if (p.kind === "ask") return [el("span", {class: "chip mo-ask"}, el("span", {class: "dot"}), " " + cutTo(sesName(p.s), 40)),
    el("span", {class: "tn-t", text: cutTo(typeof askFirst === "function" && typeof waitAsk === "function" ? askFirst(waitAsk(p.s)) : "", 140)})];
  if (p.kind === "pr" || p.kind === "branch") return [mapObjChip(p.node, p.sid), mapObjTitle(p.node)];
  if (p.kind === "build") {
    const g = p.node.tc || {}, run = g.state !== "finished", bad = !run && g.status !== "SUCCESS";
    const st = run ? ["run", "var(--busy)", "mapBuildRun"] : bad ? ["x", "var(--me)", "mapBuildFail"] : ["ok", "var(--done)", "mapBuildOk"];
    return [el("a", {class: "chip", href: g.root ? g.root.url : g.chain_url || p.node.ref, target: "_blank", style: "color:" + st[1]}, "TC ", gi(st[0])),
      el("span", {class: "tn-t", text: (g.root ? g.root.name : g.title || "") + " · " + t(st[2])})];
  }
  const it = p.item, mark = p.feed === "teams" ? "💬" : p.feed === "mail" ? gi("mail") : "•";
  return [el("a", {class: "chip", href: it.app_url || it.url || "#", target: "_blank"}, mark, " " + (it.where || it.who || p.feed)),
    el("span", {class: "tn-t", text: it.title || ""})];
}
function mapPartSig(p, acts) {
  if (acts) { const live = typeof LAST !== "undefined" && LAST && LAST.live || [];
    return [mapPartSig(p), !!mapFixOf(p), p.kind !== "ask" && live.some(x => x.entry.id === p.sid)]; }
  if (p.kind === "ask") return [p.sid, sesName(p.s), typeof waitAsk === "function" ? waitAsk(p.s) : ""];
  if (p.kind === "build") { const g = p.node.tc || {}; return [g.state, g.status, g.root && g.root.name, g.title]; }
  if (p.kind === "msg") return [p.feed, p.item.where, p.item.who, p.item.title];
  return [p.node.ref, p.node.title, p.node.label, p.node.state, p.sid];
}
const mapObjTitle = n => n.kind === "branch" ? (n.repo ? el("span", {class: "tn-t", text: n.repo}) : null) : titleOf(n);
function mapView(sessions) {
  // CARD-28, CARD-30: which node is in focus now
  const every = mapModel(sessions);
  const valid = new Set([...sessions.map(s => "s:" + s.entry.id), ...every.objs.map(o => "o:" + o.ref)]);
  // CARD-26 (#515): the view on the screen now, kept when the focus changes so the tree stays where the eye left it
  const before = MAPV.root && MAPV.root.isConnected && MAPV.b ? mapCurView() : null;
  const nx = mapNextFocus(MAPF, {tty: (typeof FRONT !== "undefined" && FRONT.tty) || null, follow: MAPF.follow, valid,
    busy: !!(typeof CHIP_MENU !== "undefined" && CHIP_MENU), sessions: sessions.map(s => ({id: s.entry.id, tty: s.tty, lane: s.lane}))});
  Object.assign(MAPF, nx);
  if (MAPF.key !== MAPF.shown) {
    if (MAPF.shown && before) MAPF.views.set(MAPF.shown, before);
    MAPF.view = MAPF.restore !== undefined ? MAPF.restore : before;  // ← Back: the view that focus had
    MAPF.fitNew = MAPF.restore === undefined && !!before;  // a new focus kept the view: make room for it if it must
    MAPF.restore = undefined; MAPF.shown = MAPF.key;
    try { localStorage.setItem("mc.mapFocus", MAPF.key || ""); } catch (_) {}
  }
  const center = MAPF.key;
  MAPV.center = center;
  MAPF.name = center ? mapName(center, sessions, every) || t("noName") : "";
  // CARD-32: the legend hides lines and objects; every live session stays a leaf, unless its branch is folded
  let m = mapFilter(mapFocusModel(sessions, center), center, MAP_HIDE);
  // #522: the focus's objects by kind; a kind folded, its active ones only, or all (mapGroups decides what shows)
  let parts = [];
  if (center && center.startsWith("o:")) {
    const o = every.objs.find(x => "o:" + x.ref === center);
    if (o) parts.push(...mapParts(sessions, o, typeof PRS !== "undefined" && PRS ? [...PRS.mine, ...PRS.reviews] : [], typeof sesKey === "function" ? sesKey : null), ...(o.kind === "task" && typeof feedsOn === "function" ? mapMsgs(o.ref, feedsOn()) : []));
  }
  // CARD-43 (#552): a task in focus counts its parts by what they mean for it, and its sessions that wait for me
  const cobj = center && center.startsWith("o:") ? every.objs.find(x => "o:" + x.ref === center) : null;
  const byMean = !!cobj && cobj.kind === "task";
  if (byMean) parts = parts.concat(mapAsks(sessions, cobj));  // #553: its sessions that wait for me are rows too
  const sum = byMean ? mapMeanCount(parts, mapLive) : null;
  MAPV.sum = sum;
  const isS = center && center.startsWith("s:");
  const members = isS ? mapInner(m, center, sessions.map(x => "s:" + x.entry.id)).map(it => m.objs.find(o => "o:" + o.ref === it.k)).filter(Boolean)
    .map(o => ({k: "o:" + o.ref, kind: o.kind, done: mapDone(o), obj: o}))
    : parts.map(p => ({k: p.k, kind: byMean ? mapMeaning(p, mapLive(p)) : p.kind, done: mapPartDone(p), part: p}));
  const G = mapGroups(members, MAP_GST, byMean ? MAP_MEAN : MAP_KINDS_G);
  const shownK = new Set(G.flatMap(g => g.items));
  // a session linked to the focus only through finished objects it does not show is not lit (#520)
  if (isS) {
    const sids = new Set([center.slice(2), ...members.filter(x => !x.done || shownK.has(x.k) || MAP_GST[x.kind] === "fold").flatMap(x => x.obj.links.map(l => l.sid))]);
    m = {...m, sessions: m.sessions.filter(x => sids.has(x.entry.id))};
  }
  const lit = new Set(m.sessions.map(s => "s:" + s.entry.id).filter(k => k !== center));
  // CARD-31 (#514): a folded branch keeps the focus, the leaves linked to it and the terminal's session
  const termS = typeof FRONT !== "undefined" && FRONT.tty ? sessions.find(s => s.tty === FRONT.tty) : null, term = termS ? "s:" + termS.entry.id : null;
  const fold = mapFolded(sessions, MAP_FOLD, new Set([center, term, ...lit]));
  const leaves = fold.shown;
  // CARD-28: an object is as wide as its text really is: one line up to 400px, else two balanced lines
  for (const o of m.objs) {
    const n = o.node, live = typeof PR_BY_URL !== "undefined" && PR_BY_URL.get(o.ref);
    const chip = o.kind === "task" ? "T " + o.ref + (n.owner ? " ^" : "") : o.kind === "branch" ? "B " + n.ref + " TC o"  // what the box holds, for its size's cache
      : "P " + (n.label || prLabel(o.ref)) + (!live && n.state ? " · " + n.state.toLowerCase() : "");
    const home = (o.links.find(l => l.role === "own" && !l.closed) || o.links[0]).sid;
    const ns = "o:" + o.ref === center ? o.links.length : 0;  // CARD-28 (#516): an object in focus says how many sessions it has
    const sm = "o:" + o.ref === center ? sum : null;
    let bx = mapTrueBox(JSON.stringify([LANG, chip, n.title, n.repo, n.missing, ns, 400]),
      () => el("div", {class: "mn mo"}, el("div", {class: "mo-t"}, mapObjChip(n, home), mapNs(ns), mapObjTitle(n))), 400);
    // CARD-43 (#552): the task's line of meanings goes under its title: the box as wide as either, one line taller
    if (sm) bx = {w: Math.max(bx.w, mapFitW(JSON.stringify(["sum", LANG, sm]), () => [el("div", {class: "mn mo has-sum"}, mapSum(sm))]) + 12), h: bx.h + 18};
    MAP_SIZE.set("o:" + o.ref, bx);
  }
  // CARD-28 (#516): an object in focus: its parts and the messages that name it, each as wide as its text
  for (const p of parts) MAP_SIZE.set(p.k, mapTrueBox(JSON.stringify([LANG, p.k, mapPartSig(p, byMean), 400]),
    () => el("div", {class: "mn mo"}, el("div", {class: "mo-t"}, ...mapPartBody(p, byMean))), 400));
  for (const g of G) {  // #522: a group as wide as its words; "+N finished" too
    const gb = mapTrueBox(JSON.stringify([LANG, "g", g.kind, g.n, g.state]), () => el("div", {class: "mn mo"}, el("div", {class: "mo-t"}, ...mapGroupBody(g))), 300);
    MAP_SIZE.set(g.k, {w: Math.max(140, gb.w + 34), h: 30});  // room between the name and the number
    if (g.fin) {  // its dashed frame has wider sides than an object's
      const zb = mapTrueBox(JSON.stringify([LANG, "z", g.kind, g.fin]), () => el("div", {class: "mn mo mx"}, el("div", {class: "mo-t"}, mapFinText(g))), 300);
      MAP_SIZE.set("z:" + g.kind, {w: zb.w + 24, h: 26});
    }
  }
  m = {...m, groups: G.map(g => ({k: g.k, items: g.items}))};
  // CARD-22: the places follow the sessions, their states and the focus; a change glides there, nothing else moves
  // CARD-28 (#514): the waiting branch is taller when it names who waits longest
  MAPV.longest = mapLongest(sessions); MAPV.nSes = sessions.length;
  // #522: a branch as wide as its words in this language and theme (its name and number; who waits longest)
  for (const lane of MAP_LANES) {
    const n = sessions.filter(s => mapLane(s) === lane).length, lg = lane === "me" ? MAPV.longest : null;
    if (!n) { MAP_SIZE.delete("g:" + lane); continue; }
    const longTxt = lg ? t("mapLongest") + " " + since(lg.t0).textContent : "";
    MAP_SIZE.set("g:" + lane, {w: Math.max(150, mapFitW(JSON.stringify(["g", LANG, lane, n, longTxt]), () => [
      el("div", {class: "mn mg"}, el("span", {class: "mg-fold"}, icon("chevD")), el("span", {class: "mdot " + lane}),
        el("span", {class: "mn-name", text: t("mapGrp_" + lane)}), el("b", {class: "mg-n", text: String(n)})),
      lg ? el("div", {class: "mn mg"}, el("span", {class: "mg-long"}, icon("clock"), " " + longTxt)) : null])), h: lg ? 50 : 30});
  }
  // CARD-27 (#515, #544): a lit leaf marks what it shares with the focus: a link and their number, their names in its tip
  const label = o => o.kind === "task" ? o.ref : o.kind === "branch" ? o.node.ref : o.node.label || prLabel(o.ref);
  const shares = k => lit.has(k) && center && center.startsWith("s:") ? m.objs.filter(o => o.links.some(l => "s:" + l.sid === k)).map(label) : [];
  // CARD-28 (#544): a leaf's marks are a sign and a number each, what they are in their tips, so its name has the room
  const shMark = sh => sh.length ? el("span", {class: "mn-sh", title: t("mapShares", sh.join(", "))}, gi("link"), String(sh.length)) : null;
  // M-0b (#591, #597): its own work goes on: a clock, what it waits for in the tip
  const awaits = s => s && ["wait", "others"].includes(s.lane) && s.label && ["waits_on", "waits_for"].includes(s.label.code) ? [s.lane, s.label.arg || ""] : null;
  const leafMarks = (sh, bd, aw = null) => [aw !== null ? el("span", {class: "mn-bd await", title: t(aw[0] === "others" ? "mapOthersTip" : "mapAwaitTip", aw[1])},
    gi(aw[0] === "others" ? "people" : "clock")) : null, shMark(sh),
    bd.red ? el("span", {class: "mn-bd red", title: t("mapRedTip", bd.red)}, gi("x")) : null,
    bd.asks ? el("span", {class: "mn-bd ask", title: t("mapAsksTip", bd.asks)}, gi("msg"), String(bd.asks)) : null];
  // CARD-28 (#544): a leaf as wide as its whole name and marks (the time at its widest), within MAP_LEAF
  const vp0 = mapVp(), vw = vp0 && vp0.clientWidth || innerWidth;
  MAPV.width = vw;
  // PANE-19 (#587): a leaf no wider than the pane leaves room for, at the smallest zoom: the widest branch, the line, margins
  const branch = Math.max(...MAP_LANES.map(l => mapBox("g:" + l).w));
  const leafLimit = Math.max(MAP_LEAF[0], Math.min(MAP_LEAF[1], Math.floor(vw / MAP_KMIN - branch - 80)));
  for (const s of leaves) {
    const k = "s:" + s.entry.id, name = mapName(k, sessions, every) || t("noName"), bd = mapBadges(s.entry.id), sh = shares(k), here = k === term;
    const emphasis = k === center || s.lane === "me";  // #595: measured bold, as it is drawn
    MAP_SIZE.set(k, {w: Math.min(leafLimit, Math.max(MAP_LEAF[0], mapFitW(JSON.stringify(["s", LANG, name, sh.length, bd, here, awaits(s) !== null, emphasis]), () => [
      el("div", {class: emphasis ? "mn ms center" : "mn ms"}, el("span", {class: "mdot"}), here ? el("span", {class: "mn-term", text: ">_"}) : null, el("span", {class: "mn-name", text: name}),
        ...leafMarks(sh, bd, awaits(s)), el("span", {class: "state", text: "9 " + t("h") + " 59 " + t("min")}))]) + 26)), h: 30});
  }
  MAPV.narrow = vw < MAP_NARROW;
  const pos = mapTree(leaves, m, center, null, fold.more, MAPV.narrow);
  const relaid = JSON.stringify(pos) !== JSON.stringify(MAP.pos);
  MAP.pos = pos;
  const keys = Object.keys(pos);
  MAPV.b = mapBounds(pos);
  // CARD-26 (#516): a kept view that cannot show the new focus whole zooms out just enough, the tree's corner where it was
  if (MAPF.fitNew && MAPF.view) {
    const vp = mapVp(), vw = vp && vp.clientWidth || 0, vh = (vp && vp.clientHeight || 0) - mapToolsHeight(vp);
    if (vw > 0 && vh > 0) MAPF.view = mapRoom(MAPF.view, MAPV.b, vw, vh);
  }
  MAPF.fitNew = false;

  if (!MAPV.root) { MAPV.root = mapRoot(); MAPV.bar = null; }  // a new root has its controls to fill
  const root = MAPV.root, stage = root.querySelector(".map-stage"), svg = stage.querySelector("svg");
  const empty = root.querySelector(".map-empty");
  empty.hidden = m.objs.length > 0 || !center; empty.textContent = t(MAP_HIDE.size ? "mapAllHidden" : "mapFocusEmpty");

  // the lines, made again each time (they hold nothing of the user's): the tree's, then the objects'
  const NS = "http://www.w3.org/2000/svg";
  MAPV.tree = [];
  for (const k of keys) {
    const up = k.startsWith("s:") ? "g:" + mapLane(sessions.find(s => "s:" + s.entry.id === k)) : k.startsWith("f:") ? "g:" + k.slice(2) : null;
    if (!up) continue;
    const d = document.createElementNS(NS, "path");
    d.setAttribute("class", "mt");
    MAPV.tree.push({el: d, a: up, b: k});
  }
  MAPV.paths = [];
  const sname = k => mapName(k, sessions, every) || k;
  for (const o of m.objs) for (const l of o.links) {
    if (!pos["s:" + l.sid] || !pos["o:" + o.ref]) continue;  // a folded group's objects have no lines (#522)
    const d = document.createElementNS(NS, "path"), hit = document.createElementNS(NS, "path"), tip = document.createElementNS(NS, "title");
    // CARD-27 (#515): a line from the focus's object to another leaf shows when the pointer is on one of its ends
    const far = center && center.startsWith("s:") && "s:" + l.sid !== center;
    d.setAttribute("class", "ml " + mapKind(l) + (far ? " far" : ""));
    hit.setAttribute("class", "ml-hit" + (far ? " far" : "")); hit.dataset.i = MAPV.paths.length;
    tip.textContent = `${o.kind === "task" ? o.ref : o.kind === "branch" ? o.node.ref : o.node.label || prLabel(o.ref)} — ${sname("s:" + l.sid)}: ${t("mapLg_" + mapKind(l))}`
      + (l.why ? " · " + t("mapWhy_" + l.why) : "");  // CARD-27 (#516): where the link comes from
    hit.append(tip);
    // #522: the focus's own line to its object comes from the object's group
    MAPV.paths.push({el: d, hit, a: isS && "s:" + l.sid === center ? "k:" + o.kind : "s:" + l.sid, b: "o:" + o.ref});
  }
  // #522: the focus to its groups; an object in focus's groups to its parts (solid, plain) and messages (dots)
  const line = (a, b, cls, tipText) => {
    const d = document.createElementNS(NS, "path"), hit = document.createElementNS(NS, "path"), tip = document.createElementNS(NS, "title");
    d.setAttribute("class", "ml " + cls); hit.setAttribute("class", "ml-hit"); hit.dataset.i = MAPV.paths.length;
    if (tipText) { tip.textContent = tipText; hit.append(tip); }
    MAPV.paths.push({el: d, hit, a, b});
  };
  for (const g of G) {
    if (!pos[g.k]) continue;
    line(center, g.k, "grp", t("mapKind_" + g.kind) + " · " + g.n);
    if (!isS) for (const k of g.items) if (k.startsWith("z:")) line(g.k, k, "part", ""); else line(g.k, k, k.startsWith("q:") ? "mention" : "part", t(k.startsWith("q:") ? "mapMsgTip" : k.startsWith("a:") ? "mapAskTip" : "mapPartTip"));
    else if (g.fin && g.items.includes("z:" + g.kind)) line(g.k, "z:" + g.kind, "part", "");
  }
  svg.replaceChildren(...MAPV.tree.map(p => p.el), ...MAPV.paths.map(p => p.el), ...MAPV.paths.map(p => p.hit));

  // the nodes: kept while what they say is the same
  const want = new Map();
  // CARD-28 (#514): a branch: ▸/▾ folds it, its state, its number large; "waits" adds who waits longest (a click: focus)
  const longest = MAPV.longest;
  for (const lane of MAP_LANES) {
    const n = sessions.filter(s => mapLane(s) === lane).length, folded = MAP_FOLD.has(lane), lg = lane === "me" ? longest : null;
    if (n) want.set("g:" + lane, {sig: JSON.stringify([LANG, n, folded, lg]), make: () =>
      el("div", {class: "mn mg" + (lg ? " tall" : ""), role: "button", tabindex: "0", "aria-expanded": String(!folded),
        title: t(folded ? "mapUnfold" : "mapFold"), onclick: ev => { ev.stopPropagation(); mapFoldLane(lane); },
        onkeydown: ev => { if (ev.key === "Enter") mapFoldLane(lane); }},
        el("span", {class: "mg-fold"}, icon(folded ? "chevR" : "chevD")), el("span", {class: "mdot " + lane}),
        el("span", {class: "mn-name", text: t("mapGrp_" + lane)}), el("b", {class: "mg-n", text: String(n)}),
        lg ? el("span", {class: "mg-long", role: "button", title: t("mapLongestTip"), onclick: ev => { ev.stopPropagation(); mapSetFocus(lg.k); }},
          icon("clock"), " " + t("mapLongest") + " ", since(lg.t0)) : null)});
    if (fold.more[lane]) want.set("f:" + lane, {sig: JSON.stringify([LANG, fold.more[lane]]), make: () =>
      el("div", {class: "mn mf", role: "button", tabindex: "0", title: t("mapUnfold"),
        onclick: ev => { ev.stopPropagation(); mapFoldLane(lane); }, onkeydown: ev => { if (ev.key === "Enter") mapFoldLane(lane); }},
        el("span", {class: "mn-name", text: t("mapFolded", fold.more[lane])}))});
  }
  for (const s of leaves) {
    const e = s.entry, k = "s:" + e.id, name = mapName(k, sessions, every) || t("noName"), state = labelText(s.label);
    const t0 = mapSince(s), bd = mapBadges(e.id), here = k === term;
    want.set(k, {sig: JSON.stringify([LANG, name, state, s.lane, e.color, t0, k === center, lit.has(k), bd, here, awaits(s)]), make: () =>
      el("div", {class: `mn ms lane-${mapLane(s)}` + (k === center ? " center" : "") + (lit.has(k) ? " lit" : ""), role: "button", tabindex: "0",
        style: `border-left-color:${colorOf(e)}`, title: name + "\n" + state,
        onclick: ev => { ev.stopPropagation(); mapSetFocus(k); }, onkeydown: ev => { if (ev.key === "Enter") mapSetFocus(k); }},
        s.lane === "me" ? el("span", {class: "dot"}) : el("span", {class: "mdot " + mapLane(s)}),
        // CARD-30 (#514): >_ the session of the terminal's current tab (the outline is the focus)
        here ? el("span", {class: "mn-term", text: ">_", title: t("mapTermTip")}) : null,
        el("span", {class: "mn-name", text: name}), ...leafMarks([], bd, awaits(s)),
        t0 > 0 ? since(t0) : null,  // its state: the branch, the dot, the tip
        el("span", {class: "mn-go", role: "button", title: t("goTo"), "aria-label": t("goTo"),
          onclick: ev => { ev.stopPropagation(); goTo(s); }}, gi("open")))});
  }
  for (const o of m.objs) {
    const n = o.node, home = (o.links.find(l => l.role === "own" && !l.closed) || o.links[0]).sid;
    const ok = "o:" + o.ref, fm = [[t("mapFocusOn"), () => mapSetFocus(ok)]], dim = mapDone(o);
    if (!pos[ok]) continue;  // in a folded group, or among the finished ones not shown (#522)
    const sm = ok === center ? sum : null;
    want.set(ok, {sig: JSON.stringify([LANG, n, home, ok === center, dim, sm]), make: () =>
      el("div", {class: "mn mo" + (dim ? " done" : "") + (ok === center ? " center" : "") + (sm ? " has-sum" : ""),
        // CARD-22 (#515): a click on an object (not on its chip, which has its own menu) puts it in focus
        onclick: ev => { if (ev.target.closest("a, button, [role=button], .chip")) return; ev.stopPropagation(); mapSetFocus(ok); }},
        el("div", {class: "mo-t"}, mapObjChip(n, home, fm), mapNs(ok === center ? o.links.length : 0), mapObjTitle(n)), mapSum(sm), mapFocusBtn(ok))});
  }
  // CARD-28 (#516): the parts: a pull request or a branch goes into focus on a click; a build and a message open
  for (const p of parts) if (pos[p.k]) want.set(p.k, {sig: JSON.stringify([LANG, mapPartSig(p, byMean), mapPartDone(p)]), make: () =>
    el("div", {class: "mn mo mp" + (mapPartDone(p) ? " done" : ""), onclick: ev => {
      if (ev.target.closest("a, button, [role=button], .chip")) return;
      ev.stopPropagation();
      if (p.k.startsWith("p:")) mapSetFocus("o:" + p.k.slice(2)); else if (p.kind === "ask") mapSetFocus("s:" + p.sid); else { const a = MAPV.nodes.get(p.k).el.querySelector("a[href]"); if (a) window.open(a.href, "_blank"); }
    }}, el("div", {class: "mo-t"}, ...mapPartBody(p, byMean)))});
  // #522: a group: its state (▸ ◐ ▾), its kind, its number; a click goes to the next state. "+N finished" opens it whole
  for (const g of G) {
    want.set(g.k, {sig: JSON.stringify([LANG, g.kind, g.n, g.state]), make: () =>
      el("div", {class: "mn mo mk m-" + g.kind + (g.state === "fold" ? " folded" : ""), role: "button", tabindex: "0", title: t("mapGst_" + g.state),
        "aria-expanded": String(g.state !== "fold"), onclick: ev => { ev.stopPropagation(); mapGroupStep(g.kind); },
        onkeydown: ev => { if (ev.key === "Enter") mapGroupStep(g.kind); }}, el("div", {class: "mo-t"}, ...mapGroupBody(g)))});
    if (g.items.includes("z:" + g.kind)) want.set("z:" + g.kind, {sig: JSON.stringify([LANG, g.kind, g.fin]), make: () =>
      el("div", {class: "mn mo mx", role: "button", tabindex: "0", title: t("mapGst_active"),
        onclick: ev => { ev.stopPropagation(); mapGroupSet(g.kind, "all"); }, onkeydown: ev => { if (ev.key === "Enter") mapGroupSet(g.kind, "all"); }},
        el("div", {class: "mo-t"}, mapFinText(g)))});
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
  // CARD-27 (#515, #544): what a lit leaf shares with the focus, changed in place (the leaf is kept, it glides)
  for (const s of leaves) {
    const k = "s:" + s.entry.id, n = MAPV.nodes.get(k), sh = shares(k), old = n && n.el.querySelector(".mn-sh");
    if (!n) continue;
    const tip = sh.length ? t("mapShares", sh.join(", ")) : "";
    if ((old ? old.title : "") === tip && (!old || old.textContent === String(sh.length))) continue;
    if (old) old.remove();
    if (sh.length) n.el.querySelector(".mn-name").after(shMark(sh));
  }
  for (const [k, n] of MAPV.nodes) { n.el.style.width = mapBox(k).w + "px"; n.el.style.height = mapBox(k).h + "px"; }  // their size at once
  // new nodes start at their place; the others glide there when the tree changed, else stay
  const shown = {...MAPV.shown};
  for (const k of keys) if (!shown[k]) shown[k] = pos[k];
  MAPV.shown = shown;
  if (relaid) mapGlide({...pos}); else if (!MAPV.raf) mapDraw({...pos});
  svg.setAttribute("width", Math.max(1, MAPV.b.x1 + 40)); svg.setAttribute("height", Math.max(1, MAPV.b.y1 + 40));
  MAPV.adj = mapNeighbours({objs: m.objs.filter(o => pos["o:" + o.ref])});
  const tie = (x, y) => { for (const [a, b] of [[x, y], [y, x]]) { if (!MAPV.adj.has(a)) MAPV.adj.set(a, new Set([a])); MAPV.adj.get(a).add(b); } };
  for (const g of G) {  // #522: a group lights with the focus, its items, and the sessions its objects lead to (folded too)
    if (!pos[g.k]) continue;
    tie(center, g.k);
    for (const k of g.items) tie(g.k, k);
    for (const x of members) if (x.kind === g.kind && x.obj) for (const l of x.obj.links) if (pos["s:" + l.sid] && "s:" + l.sid !== center) tie(g.k, "s:" + l.sid);
  }
  mapPaintBar();
  const bk = root.querySelector(".map-back");
  if (bk) bk.disabled = !MAPF.hist.length;
  const lt = MAPV.lit; MAPV.lit = undefined; mapLight(lt && MAPV.nodes.has(lt) ? lt : null);
  return root;
}

// CARD-26: + and − zoom the map when nothing else takes the keys
addEventListener("keydown", ev => {
  if (VIEW !== "map" || !MAPV.root || !MAPV.root.isConnected || ev.ctrlKey || ev.metaKey || ev.altKey) return;
  if (ev.target.closest && ev.target.closest("input,textarea,select,[contenteditable]") || document.querySelector("dialog[open]")) return;
  if (ev.key === "n" && !ev.shiftKey) { ev.preventDefault(); mapGoWaiting(); }  // CARD-28 (#514)
  else if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "o"].includes(ev.key) && !ev.shiftKey) { ev.preventDefault(); mapKey(ev.key); }  // #515
  else if (ev.key === "+" || ev.key === "=") { ev.preventDefault(); mapZoomBy(1.25); }
  else if (ev.key === "-" || ev.key === "−") { ev.preventDefault(); mapZoomBy(1 / 1.25); }
});
addEventListener("resize", () => { if (VIEW === "map") mapApply(); });
