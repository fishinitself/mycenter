import Radar from "./state/radar.js";
import {t} from "./i18n.js";
import {PR_ST, api, buildState, buildsState, chipWrap, el, gi, icon, keyUrl, link, nodeOf, prName, tcCounts, tcLabel, tcStyle,
  toast} from "./util.js";
import {CHAINS, cardResize, openOwn, splitKey, splitPr, toggleChain} from "./sessions.js";
import {catDot, dismiss, feedAsk, hideRef, ibFeed, mD, mailAsk, mailWhen, prAsk, prCatLabel, prD, prReason, prSeen,
  showRef} from "./inbox.js";
import {refresh} from "./board.js";
// G61 (#745) step 1: a card's objects as the views draw them (chips, the folded card's summary line, the open card's
// tree, a build chain's pipeline). They call the views (go to a session, a PR's menu, refresh), so they sit above util.js,
// which is the page's base and imports no view (ARCH-19).
// ---- a card's objects as chips: a task, a pull request, the branch, a build chain, a build ----
// CARD-7: each task and PR comes with its role for the card, decided by the server (fit.roles): the session's own one
// is marked; one in another session carries ↗; the others are mentions. "⋯" on hover opens what can be done with a
// chip, in words (chipMenu). Without a session (the archive's cards) a chip is a plain link.
// M-1: the user says the session works on a task it only mentions (or another session has): linked by hand
function unlinkKey(sid, key) { return api("/api/link", {sid, key, on: false}).then(() => { toast(t("unlinked")); refresh(); }).catch(x => toast(x.message)); }
function makeOwn(sid, key) { return api("/api/link", {sid, key}).then(() => { toast(t("madeOwn", key)); refresh(); }).catch(x => toast(x.message)); }
// a chip menu's extra items: a list (the map's focus) goes with the actions; carriedItems also gives what ends the menu
const chipExtra = x => Array.isArray(x) ? {act: x, end: []} : x || {act: [], end: []};
const chipEnd = (end, remove) => { const r = [...end, remove].filter(Boolean); return r.length ? ["-", ...r] : []; };
function taskChip(o, sid, extra) {  // extra: more menu items (the map's "focus")
  const k = o.ref, url = o.keyless ? o.url : keyUrl(k), mine = o.role === "own", own = o.owner;
  const c = url ? link(url, k, mine ? t("cmOwnTask") : t("issueTip")) : el("span", {class: "chip", text: k});
  c.prepend(gi("task"), " ");
  if (own) c.append(el("span", {class: "cm-own", title: t("ownSessTip", own.name)}, gi("open")));
  if (!sid) return c;
  // the menu: first what the chip is to this session, then what can be done with it
  // #145: as every menu: what it is, open it, what to do with it, then what takes it out of sight
  const ex = chipExtra(extra);
  const items = [{head: k + " · " + t(mine ? "cmOwnTask" : own ? "cmHasOwn" : "cmMention")}, url && [t("cmOpenIssue"), () => window.open(url, "_blank")], ...ex.act,
    // CARD-12: what can be done follows the role: own (unlink one linked by hand), has its own session (go there),
    // mention (make it own, split it off); any but own can be hidden
    mine && o.linked ? [t("unlink"), () => unlinkKey(sid, k)] : null,
    own ? [t("cmGoto"), () => openOwn(own), own.name] : !mine ? [t("cmMakeOwn"), () => makeOwn(sid, k)] : null,
    !mine && !own ? [t("cmSplit"), () => splitKey(sid, k)] : null,
    ...chipEnd(ex.end, mine ? null : [t("cmRemove"), () => hideRef(sid, k)])];
  return chipWrap(c, (mine ? "mine " : "") + (own ? "owned" : ""), items);
}
function prChip(o, sid, extra) {
  const live = Radar.prByUrl(o.ref), mine = o.role === "own", own = o.owner;
  const a = link(o.ref, prName(o) + (!live && o.state ? " · " + o.state.toLowerCase() : ""),
    live ? prCatLabel(live) + "\n" + live.reasons.map(prReason).join("\n") : "pull request", o.state && !live ? "color:" + PR_ST[o.state] : null);
  a.prepend(gi("pr"), " ");
  if (live && catDot(live)) a.append(" ", catDot(live));
  if (own) a.append(el("span", {class: "cm-own", title: t("ownSessTip", own.name)}, gi("open")));
  if (!sid) return a;
  const label = prName(o);
  const ex = chipExtra(extra);
  const items = [{head: label + " · " + t(mine ? "cmOwnPr" : own ? "cmHasOwn" : "cmMention")}, [t("cmOpenPr"), () => window.open(o.ref, "_blank")], ...ex.act,
    own ? [t("cmGoto"), () => openOwn(own), own.name] : !mine ? [t("cmSplit"), () => splitPr(sid, live || {url: o.ref, label})] : null,
    ...chipEnd(ex.end, mine ? null : [t("cmRemove"), () => hideRef(sid, o.ref)])];
  if (mine) a.title = t("cmOwnPr") + "\n" + a.title;
  return chipWrap(a, mine ? "mine" : own ? "owned" : "", items);
}
function branchChip(br) {
  const c = br.url ? link(br.url, br.ref, (br.repo ? t("branchIn", br.repo) : t("branch"))) : el("span", {class: "chip", text: br.ref});
  c.prepend(gi("branch"), " ");
  return c;
}
// a build chain: one build is a link; a chain is a link and "▾", which opens its graph (graph: where the graph goes)
function chainChip(g, cardId, graph) {
  const [ic, col] = tcStyle(g);
  const tcIc = c => { const rest = c.firstChild.splitText(3); c.insertBefore(gi(ic), rest); rest.textContent = " " + rest.textContent; return c; };  // #529: "TC ", its state drawn, the rest
  if (g.count === 1)
    return tcIc(link(g.root.url, "TC " + g.root.name, g.root.name + " " + (g.root.number || "") + " · " + (g.root.status || g.root.state) + (g.server ? "\n" + g.server : ""), "color:" + col));
  const wrap = el("span", {class: "chain"},
    tcIc(link(g.chain_url, "TC " + g.title + " · " + tcCounts(g), (g.project_path || g.title) + (g.server ? "\n" + g.server : "") + "\n" + t("chainTip"), "color:" + col)));
  const isOpen = cardId && CHAINS.has(cardId + "|" + g.chain_url);
  const tog = el("button", {class: "chip", title: t("chainGraph"), onclick: ev => { ev.stopPropagation(); toggleChain(cardId + "|" + g.chain_url); }});
  tog.append(el("span", {class: "chev" + (isOpen ? " down" : "")}));
  if (isOpen && graph) graph(el("div", {class: "chain-members"}, chainGraph(g)));
  wrap.append(tog);
  return wrap;
}
const buildChip = u => link(u, "TC " + tcLabel(u), t("buildFromSession"));

// ---- a card's objects: the summary line of a folded card (CARD-9), the tree of an open one (CARD-10) ----
// tid: whose tree state it is (a live card: its session; an archive card: "a:" and its session)
// what is under a node and needs a look: its PRs (one that waits for me first), its build chains by state
function sumBadges(n, embedded) {
  const out = [], walk = x => { for (const c of x.children || []) { out.push(c); walk(c); } };
  walk(n);
  const prs = out.filter(c => c.kind === "pr").sort((a, b) => (b.me ? 1 : 0) - (a.me ? 1 : 0));
  const chains = out.filter(c => c.kind === "chain").map(c => c.tc);
  const run = chains.filter(g => buildState(g) === "run").length, bad = chains.filter(g => buildState(g) === "fail").length;
  // CARD-9: a branch with no pull request yet is shown by itself (with one, its pull request stands for it)
  const branches = out.filter(c => c.kind === "branch" && !(c.children || []).some(x => x.kind === "pr")).map(b => ({ref: b.ref, url: b.url, repo: b.repo}));
  return {branches, prs: prs.map(p => ({ref: p.ref, label: prName(p.ref, true), me: !!p.me, block: embedded.has(p.ref)})),
    tc: !chains.length ? null : run ? {ic: "run", n: run, of: chains.length, cls: "run"} : bad ? {ic: "x", n: bad, of: chains.length, cls: "bad"} : {ic: "ok", n: chains.length, of: chains.length, cls: "ok"}};
}
// the summary line as data: the roots with their badges, and the groups' counts
function summary(tree, embedded) {
  const g = tree.groups || {};
  return {roots: (tree.roots || []).map(n => ({kind: n.kind, ref: n.ref, label: n.kind === "pr" ? prName(n) : n.kind === "mail" ? n.mail.from : n.ref,
    web: n.mail && n.mail.web, title: n.title || "", me: !!n.me, ...sumBadges(n, embedded)})),
    done: (g.done || []).length, owned: (g.owned || []).length, mention: (g.mention || []).length, hidden: (g.hidden || []).length};
}
const GROUPS = [["done", "ok", "grpDone"], ["owned", "open", "grpOwned"], ["mention", "dots", "grpMention"], ["hidden", "x", "grpHidden"]];  // #529: icons
// what of a card's tree is open: what the user chose (kept in this browser), else the nodes open and the groups folded
let TREE = {};
function setTree(x) { TREE = x; }
try { TREE = JSON.parse(localStorage.getItem("mc.tree") || "{}"); } catch (_) {}
const treeOpen = (sid, key) => { const v = TREE[sid + "|" + key]; return v === undefined ? !key.startsWith("grp:") : v; };
function saveTree() { try { localStorage.setItem("mc.tree", JSON.stringify(TREE)); } catch (_) {} }
function treeSet(sid, key, open) {
  TREE[sid + "|" + key] = open; saveTree();
  cardResize(sid);  // CARD-17: the user opened or folded a node: the card may grow
  refresh.local = true; refresh().finally(() => refresh.local = false);
}
// a gone session's choices go with it
function keepTree(tree, liveIds) { return Object.fromEntries(Object.entries(tree).filter(([k]) => k.startsWith("a:") || liveIds.has(k.split("|")[0]))); }
const treeSig = sid => Object.entries(TREE).filter(([k]) => k.startsWith(sid + "|"));
function sumLine(s, embedded, tid = s.entry.id) {
  const sm = summary(s.tree || {roots: [], groups: {}}, embedded);
  const dot = u => { const p = Radar.prByUrl(u); return p ? catDot(p) : null; };
  const rootEl = r => {
    const nd = nodeOf(r, true), head = nd.label, url = nd.url;  // M-0m
    const hi = () => gi(nd.icon || "pr");  // #529
    return el("span", {class: "sl-root"},
      url ? el("a", {href: url, target: "_blank", title: [r.label, r.title].filter(Boolean).join(" · "), class: r.me ? "me" : ""}, hi(), " " + head) : el("span", {}, hi(), " " + head), r.kind === "pr" ? dot(r.ref) : null,
      ...(r.branches || []).filter(b => !(r.kind === "task" && sameKey(b.ref, r.ref))).map(b => el(b.url ? "a" : "span", {class: "sl-b sl-br", href: b.url || null, target: b.url ? "_blank" : null,
        title: b.ref + (b.repo ? " · " + b.repo : "")}, gi("branch"), " " + b.ref)),
      ...r.prs.map(p => el("a", {class: "sl-b" + (p.me ? " me" : ""), href: p.ref, target: "_blank"}, gi("pr"), " " + p.label, dot(p.ref))),
      r.tc ? el("span", {class: "sl-b " + r.tc.cls}, "TC ", gi(r.tc.ic), r.tc.of > 1 ? " " + r.tc.n + "/" + r.tc.of : "") : null);
  };
  // CARD-9: the roots only; the groups (done, in other sessions, mentions) are in the open card's tree
  return el("div", {class: "sumline" + (sm.roots.length ? "" : " sl-empty")}, el("span", {class: "sl-roots"}, ...sm.roots.map(rootEl)));
}
// CARD-9: a branch named after its task (PAY-1-fix for PAY-1) says nothing the key does not
const sameKey = (branch, key) => new RegExp("(^|[^A-Za-z0-9])" + key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "(?!\\d)").test(branch || "");
// an object's title to the right of its key, its state in the tooltip (CARD-23)
// CARD-23: a node's title; an issue its tracker has not says so, dimmed (a key named in passing that is no issue)
const titleOf = n => n.title ? el("span", {class: "tn-t", text: n.title, title: n.title + (n.status ? " · " + n.status : "")})
  : n.missing ? el("span", {class: "tn-t tn-missing", text: t("noSuchIssue"), title: t("noSuchIssueTip")}) : null;
// CARD-11: a carried object's actions, in its node's menu: ask Claude, open, its notification mails, take it off Radar
function carriedItems(n, chipOf) {
  // #145: "Seen" is the Radar row's own word and act (its news read, the row off the Radar)
  const pr = n.carried, q = n.question, m = n.mail;
  if (pr) return {act: [[t("prAsk"), () => prAsk(pr)]], end: [[t("rsSeen"), () => { prSeen(pr); dismiss(prD(pr)); }]]};
  if (q) return {act: [[t("prAsk"), () => feedAsk(q.name, q.it)]], end: [[t("rsSeen"), () => dismiss(ibFeed(q.name, q.it))]]};
  if (m) return {act: [m.web ? [t("mailOpen"), () => window.open(m.web, "_blank")] : null, [t("prAsk"), () => mailAsk(m)]], end: [[t("rsSeen"), () => dismiss(mD(m))]]};
  return {act: [], end: []};
}
function objTree(s, embedded, tid = s.entry.id) {
  const sid = s.entry.id, tree = s.tree || {roots: [], groups: {}}, rows = [];
  const fold = (key, open) => el("button", {class: "tn-f", title: t(open ? "collapse" : "expand"),
    onclick: ev => { ev.stopPropagation(); treeSet(tid, key, !open); }}, el("span", {class: "chev" + (open ? " down" : "")}));
  const node = (n, depth) => {
    const kids = n.children || [], open = kids.length ? treeOpen(tid, n.ref) : false;
    let chip, graph = null;
    let extra = null;  // CARD-11: what a carried object says under its title
    if (n.kind === "pr" && embedded.has(n.ref)) chip = el("span", {class: "tn-above"}, gi("pr"), " " + prName(n) + " — " + t("shownAbove"));
    else if (n.kind === "task") chip = taskChip(n, sid, n.question ? carriedItems(n, () => chip) : undefined);
    else if (n.kind === "pr") chip = prChip(n, sid, n.carried ? carriedItems(n, () => chip) : undefined);
    else if (n.kind === "mail") chip = chipWrap(el("span", {class: "chip mail" + (n.me ? " me" : "")}, icon("mail"), " " + n.mail.from), "mine", (x => [{head: n.mail.from}, ...x.act, ...chipEnd(x.end)])(carriedItems(n, () => chip)));
    else if (n.kind === "branch") chip = branchChip(n);
    else if (n.kind === "chain") chip = chainChip(n.tc, sid, x => { graph = x; });
    else chip = buildChip(n.ref);
    if (n.carried) extra = el("span", {class: "tn-r", text: n.carried.reasons.map(prReason).join(" · ")});
    else if (n.question) extra = el("div", {class: "tn-q", style: `--d:${depth + 1}`, text: n.question.it.sub || "", title: n.question.it.sub || ""});
    else if (n.mail) extra = el("span", {class: "tn-r", text: mailWhen(n.mail)});
    rows.push(el("div", {class: "tn" + (n.done ? " done" : "") + (n.me ? " me" : ""), style: `--d:${depth}`}, kids.length ? fold(n.ref, open) : el("span", {class: "tn-f"}), chip,
      n.kind === "branch" && n.repo ? el("span", {class: "tn-x", text: n.repo}) : titleOf(n), extra && extra.tagName === "SPAN" ? extra : null));
    if (extra && extra.tagName === "DIV") rows.push(extra);
    if (graph) rows.push(el("div", {class: "tn-graph", style: `--d:${depth + 1}`}, graph));
    if (open) for (const c of kids) node(c, depth + 1);
  };
  for (const r of tree.roots || []) node(r, 0);
  for (const [k, ic, lbl] of GROUPS) {
    const items = (tree.groups || {})[k] || [];
    if (!items.length) continue;
    const open = treeOpen(tid, "grp:" + k);
    rows.push(el("div", {class: "tn tn-grp"}, fold("grp:" + k, open), el("span", {class: "tn-g"}, gi(ic), ` ${t(lbl)} (${items.length})`),
      k === "hidden" && open ? el("button", {class: "mini-btn", text: t("showAllHidden"), onclick: ev => { ev.stopPropagation(); hideRef(sid, null, true); }}) : null));
    if (!open) continue;
    for (const n of items) {  // a line each, with its title (CARD-23)
      const chip = k === "done" && n.kind === "branch" ? branchChip(n) : k !== "hidden" ? (n.kind === "task" ? taskChip(n, sid) : n.kind === "pr" ? prChip(n, sid) : buildChip(n.ref))
        : el("span", {class: "chip muted"}, ...(o => o.icon ? [gi(o.icon), " " + o.label] : [o.label])(nodeOf(n)));  // M-0m
      rows.push(el("div", {class: "tn" + (n.done ? " done" : ""), style: "--d:1"}, el("span", {class: "tn-f"}), chip, titleOf(n),
        k === "hidden" ? el("button", {class: "mini-btn", text: t("showOne"), onclick: ev => { ev.stopPropagation(); showRef(sid, n.ref); }}) : null));
    }
  }
  return rows.length ? el("div", {class: "otree"}, ...rows) : null;
}
// TeamCity-like pipeline: columns by dependency depth, diamonds by status, composite builds grouped
const UNGROUPED = new Set();
function chainGraph(g) {
  const holder = el("div", {class: "pipe-wrap"});
  const draw = () => holder.replaceChildren(pipeline(g, draw));
  draw();
  return holder;
}
function pipeline(g, redraw) {
  const byId = new Map(g.members.map(m => [m.id, {...m}]));
  // collapse each composite's direct dependencies into it, unless ungrouped
  // TeamCity rule: a composite swallows its dependencies, and any non-source build that only feeds the group
  const owner = new Map(), dependents = new Map([...byId.keys()].map(i => [i, []]));
  for (const m of byId.values()) for (const d of m.deps) dependents.get(d)?.push(m.id);
  for (const c of byId.values()) {
    if (!c.composite || UNGROUPED.has(c.id)) continue;
    for (const d of c.deps) if (!byId.get(d)?.composite && byId.get(d)?.deps.length) owner.set(d, c.id);
    for (let changed = true; changed;) {
      changed = false;
      for (const m of byId.values()) {
        if (m.id === c.id || owner.has(m.id) || m.composite || !m.deps.length) continue;
        const ds = dependents.get(m.id);
        if (ds.length && ds.every(x => x === c.id || owner.get(x) === c.id)) { owner.set(m.id, c.id); changed = true; }
      }
    }
  }
  const nodeOf = id => owner.get(id) ?? id;
  const nodes = new Map();
  for (const m of byId.values()) {
    if (owner.has(m.id)) continue;
    const kids = m.composite && !UNGROUPED.has(m.id) ? [...owner].filter(([, c]) => c === m.id).map(([d]) => byId.get(d)) : [];
    const deps = new Set();
    for (const d of m.deps) if (owner.get(d) !== m.id) deps.add(nodeOf(d));
    for (const k of kids) for (const d of k.deps) if (owner.get(d) !== m.id) deps.add(nodeOf(d));
    deps.delete(m.id);
    nodes.set(m.id, {...m, kids, deps: [...deps]});
  }
  const depth = new Map();
  const dOf = id => { if (depth.has(id)) return depth.get(id); depth.set(id, 0);
    const n = nodes.get(id); const v = n && n.deps.length ? 1 + Math.max(...n.deps.map(dOf)) : 0; depth.set(id, v); return v; };
  const cols = [];
  for (const id of nodes.keys()) (cols[dOf(id)] ||= []).push(nodes.get(id));
  const nat = s => s.replace(/\d+/g, d => d.padStart(6, "0"));
  cols.forEach(c => c.sort((a, b) => nat(a.name) < nat(b.name) ? -1 : 1));
  const CW = 250, RH = 54, PAD = 12, pos = new Map();
  cols.forEach((c, x) => c.forEach((n, y) => pos.set(n.id, {x: PAD + x * CW, y: PAD + y * RH})));
  const W = PAD * 2 + (cols.length - 1) * CW + 230, H = PAD * 2 + Math.max(...cols.map(c => c.length)) * RH;
  const box = el("div", {class: "pipe", style: `width:${W}px;height:${H}px`});
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  svg.setAttribute("width", W); svg.setAttribute("height", H);
  const st = n => {
    const all = n.kids.length ? [n, ...n.kids] : [n];
    return buildsState(all);  // M-0j
  };
  for (const n of nodes.values()) for (const d of n.deps) {
    const a = pos.get(d), b = pos.get(n.id); if (!a || !b) continue;
    const p = document.createElementNS(NS, "path"), x1 = a.x + 16, y1 = a.y + 8, x2 = b.x, y2 = b.y + 8, mx = (x1 + x2) / 2;
    p.setAttribute("d", `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`); p.setAttribute("class", "edge");
    svg.append(p);
  }
  for (const n of nodes.values()) {
    const {x, y} = pos.get(n.id), cls = "dia " + st(n);
    const mk = dx => { const r = document.createElementNS(NS, "rect");
      Object.entries({x: x + dx + 2, y: y + 2, width: 12, height: 12, rx: 2, transform: `rotate(45 ${x + dx + 8} ${y + 8})`, class: cls}).forEach(([k, v]) => r.setAttribute(k, v)); return r; };
    if (n.kids.length) svg.append(mk(-4));
    svg.append(mk(0));
  }
  box.append(svg);
  for (const n of nodes.values()) {
    const {x, y} = pos.get(n.id);
    const failedKids = n.kids.filter(k => buildState(k) === "fail").length;
    const lab = el("div", {class: "pipe-lab", style: `left:${x - 2}px;top:${y + 20}px;width:${CW - 20}px`},
      el("a", {href: n.url, target: "_blank", text: n.name, title: `${n.name}\n${n.number || ""} · ${n.status || n.state}`}));
    if (n.kids.length)
      lab.append(el("div", {class: "pipe-sub"}, `${n.kids.length} ${t("builds")}` + (failedKids ? `, ${failedKids} ${t("failed")}` : "") + " · ",
        el("a", {href: "#", text: "Ungroup", onclick: ev => { ev.preventDefault(); UNGROUPED.add(n.id); redraw(); }})));
    else if (byId.get(n.id).composite && UNGROUPED.has(n.id))
      lab.append(el("div", {class: "pipe-sub"}, el("a", {href: "#", text: "Group", onclick: ev => { ev.preventDefault(); UNGROUPED.delete(n.id); redraw(); }})));
    box.append(lab);
  }
  return box;
}

export {TREE, branchChip, keepTree, objTree, prChip, saveTree, setTree, sumLine, taskChip, titleOf, treeSig};
