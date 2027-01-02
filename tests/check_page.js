// The page's scripts parse, and every language has the same message keys.
const fs = require("fs"), path = require("path");
const STATIC = path.join(__dirname, "..", "static");
const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf8");
for (const m of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) new Function(m[1]);  // the inline ones
// G58, ARCH-14: the page is ES modules; each parses as one (node --check on a copy named .mjs)
const parsesAsModule = file => {
  const tmp = path.join(require("os").tmpdir(), "mc-check-" + process.pid + "-" + path.basename(file).replace(/\.js$/, ".mjs"));
  fs.copyFileSync(file, tmp);
  const r = require("child_process").spawnSync(process.execPath, ["--check", tmp], {encoding: "utf8"});
  fs.unlinkSync(tmp);
  if (r.status !== 0) throw new Error(`${path.relative(path.join(STATIC, ".."), file)}: ${r.stderr}`);
};
const files = fs.readdirSync(path.join(STATIC, "js")).filter(f => f.endsWith(".js"));
if (!files.includes("main.js")) throw new Error("static/js/main.js, the page's entry, is missing");
for (const f of files) parsesAsModule(path.join(STATIC, "js", f));
const s = fs.readFileSync(path.join(STATIC, "js", "i18n.js"), "utf8");
const m = s.match(/const I18N = (\{\r?\n  ru: \{[\s\S]*?\r?\n\});/);
if (!m) throw new Error("I18N dictionary not found");
const I18N = new Function("return " + m[1])();
const langs = Object.keys(I18N), all = new Set(langs.flatMap(l => Object.keys(I18N[l])));
let bad = 0;
for (const l of langs) {
  const missing = [...all].filter(k => !(k in I18N[l]));
  if (missing.length) { bad++; console.error(`${l}: missing ${missing.join(", ")}`); }
}
if (bad) process.exit(1);

// Every Settings field has an entry in the reference the configure skill reads (docs/rules.md CFG-7): the fields come
// from settings.js's SOURCE_KINDS and SCHEMA, its helpers stubbed.
const sjs = fs.readFileSync(path.join(STATIC, "js", "settings.js"), "utf8");
const from = sjs.indexOf("const W = "), to = sjs.indexOf("// the order of the sections");
if (from < 0 || to < 0) throw new Error("settings.js: SOURCE_KINDS and SCHEMA not found");
const {SOURCE_KINDS, SCHEMA} = new Function("t", "hostOf", "MROBOTS", sjs.slice(from, to) + "\nreturn {SOURCE_KINDS, SCHEMA};")(x => x, x => x, []);
const ref = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "mycenter", "settings", "reference.json"), "utf8")).entries;
const fields = [];
const walk = (list, prefix) => { for (const f of list || []) {
  const k = (f.key || "").replace(/\.\d+$/, ""), p = k ? (prefix ? prefix + "." + k : k) : prefix;
  if (k && !["note", "catalog", "linearsrc"].includes(f.type)) fields.push(p);
  if (f.item) walk(f.item, f.type === "objlist" ? p + "[]" : p);
  if (f.itemFor) walk(f.itemFor({preset: "mail"}), p + "[]");
} };
for (const k of SOURCE_KINDS) walk(k.item, k.key + (k.many ? "[]" : ""));
for (const tab of SCHEMA) walk(tab.fields, "");
// CFG-2: where a setting is easier with Claude (rules, lists, sources, Tasks groups, workspace), Settings say so
const EASIER = ["catalog", "taskgroups", "workspace", "attnrules", "listrules", "mailrules"];
const noCc = [];
const walkCc = list => { for (const f of list || []) {
  if ((EASIER.includes(f.type) || f.key === "lists") && !f.cc) noCc.push(f.key || f.type);
  if (f.item) walkCc(f.item);
  if (f.itemFor) walkCc(f.itemFor({preset: "mail"}));
} };
for (const tab of SCHEMA) walkCc(tab.fields);
if (noCc.length) { console.error("Settings fields easier with Claude without their cc line (CFG-2): " + noCc.join(", ")); process.exit(1); }
// CFG-3: the context a field gives Claude never holds a secret, only its reference
const cv = sjs.indexOf("function ctxValue"), cvEnd = sjs.indexOf("const ccHere");
const ctxValue = new Function(sjs.slice(cv, cvEnd) + "; return ctxValue;")();
if (ctxValue({type: "secret"}, "hunter2").includes("hunter2") || !ctxValue({type: "secret"}, "keychain:x").includes("keychain:x"))
  { console.error("ctxValue: a secret reaches Claude's context, or its reference does not (CFG-3)"); process.exit(1); }
// The page's own decisions, run with made-up data: a top-level function of a script, cut out by its braces
const fnSrc = (file, name) => {
  const src = fs.readFileSync(path.join(STATIC, "js", file), "utf8"), i = src.indexOf("function " + name + "(");
  if (i < 0) throw new Error(`${file}: no function ${name}`);
  let d = 0, j = src.indexOf("{", i);
  for (; j < src.length; j++) { if (src[j] === "{") d++; else if (src[j] === "}" && --d === 0) break; }
  return src.slice(i, j + 1);
};
// G61 (#745): a state module's API, run here as it runs on the page (its exports made plain, its default returned)
const stateApi = rel => new Function(fs.readFileSync(path.join(STATIC, "js", "state", rel), "utf8")
  .replace(/^export default (\w+);\s*$/m, "return $1;").replace(/^export (?=(const|let|function|async function)\b)/gm, ""))();
const Session = stateApi("session.js"), Objects = stateApi("objects.js");
// SUM-2 (#785): the Summary's lede is worded whole in each language: all its parts in one template (the time without
// me left out by a second one), never sentences glued together in the view
{
  const langs = [...fs.readFileSync(path.join(STATIC, "js", "i18n.js"), "utf8").matchAll(/sumLede: "([^"]*)", sumLedeShort: "([^"]*)"/g)];
  const whole = ([, full, short]) => [0, 1, 2, 3, 4].every(k => full.split("{" + k + "}").length === 2) && !short.includes("{3}") &&
    [0, 1, 2, 4].every(k => short.split("{" + k + "}").length === 2) && (full.match(/\. /g) || []).length === 0;
  if (langs.length !== 4 || !langs.every(whole)) fail("SUM-2 (#785): the Summary's lede is not one whole sentence in every language");
  if (/sumLedeAlone|sumLedePar/.test(fs.readFileSync(path.join(STATIC, "js", "summary.js"), "utf8"))) fail("SUM-2 (#785): the lede is glued from pieces");
}
// ARCH-20, G61 (#745): the models decide in keys and the session's own words, never in the page's words (ARCH-11)
{
  const got = JSON.stringify([Session.state({lane: "me", label: {code: "permission", arg: "Bash"}, entry: {}}),
    Session.state({lane: "done", entry: {turn_mark: {mark: "💡", words: "Merge **it**"}}}), Session.state({lane: "others", label: {arg: "review"}, entry: {}}),
    Session.state({lane: "me", label: {code: "question", arg: "x"}, entry: {}}), Session.state({lane: "nope", entry: {}}),
    Session.why({code: "status", arg: "Pick one"}), Session.why({code: "status"}), Objects.of({type: "pr", refs: [{type: "issue", key: "AB-1"}, {type: "pr", key: "x"}]})]);
  const want = JSON.stringify([
    {lane: "me", word: "act_question", words: {key: "why_perm", args: ["Bash"]}, offer: false, icon: null, sign: "", cls: ""},
    {lane: "done", word: "act_done", words: {text: "Merge it"}, offer: true, icon: "bulb", sign: "💡", cls: "offer"},
    {lane: "others", word: "act_waits_for", words: {text: "review"}, offer: false, icon: "people", sign: "👥", cls: "waits"},
    {lane: "me", word: "act_question", words: null, offer: false, icon: null, sign: "", cls: ""},
    {lane: "done", word: "act_done", words: null, offer: false, icon: null, sign: "", cls: ""},
    {text: "Pick one"}, null, {type: "pr", open: "rsOpenPr", related: ["AB-1"], issue: false, fix: false, reply: false}]);
  if (got !== want) fail("G61 (#745): the session's or the object's model decides otherwise:\n" + got + "\n" + want);
}
const TS_SRC = "const tsSec = " + Session.sec.toString() + ";\n";  // util.js: tsSec is Session.sec
// M-0j (#627 K): the one build state, for harnesses that take page functions one by one
const BUILD_SRC = (() => { const u = fs.readFileSync(path.join(STATIC, "js", "util.js"), "utf8");
  return "\n" + fnSrc("util.js", "buildState") + "\n" + u.match(/^const buildsState = .*$/m)[0] + "\n" + u.match(/^const BUILD_LOOK = .*$/m)[0] + "\n"; })();
const fail = msg => { console.error(msg); process.exit(1); };
// SUM-2 (#787): how many agents worked at once, in words: mostly one under 1.2, about n near a whole n, else the average
{
  const sumParWords = new Function("LANG", fnSrc("summary.js", "sumNum") + fnSrc("summary.js", "sumParWords") + "; return sumParWords;")("en");
  const got = [0.5, 1.0, 1.19, 1.2, 1.6, 1.85, 2.05, 2.19, 2.5, 3.9].map(x => sumParWords(x).join(":")).join(",");
  const want = "sumParOne,sumParOne,sumParOne,sumParAvg:1.2,sumParAvg:1.6,sumParAbout:2,sumParAbout:2,sumParAbout:2,sumParAvg:2.5,sumParAbout:4";
  if (got !== want) fail("SUM-2 (#787): the agents at once in words: " + got);
  if (!/t\(\.\.\.sumParWords\(S\.parallel\)\)/.test(fs.readFileSync(path.join(STATIC, "js", "summary.js"), "utf8"))) fail("SUM-2 (#787): the lede gives the agents at once as a number");
}
// RAD-10b: the strip's scale: today, yesterday, then the days of the week, every day back (an empty one too)
{
  const T = {rsToday: "Today", rsYesterday: "Yesterday"};
  const src = fnSrc("inbox.js", "rsDayStart") + ";" + fnSrc("inbox.js", "rsDay");
  const rsDay = new Function("t", "LANG", src + "; return rsDay;")(k => T[k], "en");
  const noon = new Date(); noon.setHours(12, 0, 0, 0); const now = noon.getTime() / 1000;
  const got = [0, 1, 3, 9].map(k => rsDay(k, now));
  const wd = new Date((now - 3 * 86400) * 1000).toLocaleDateString("en", {weekday: "long"});
  const dt = new Date((now - 9 * 86400) * 1000).toLocaleDateString("en", {weekday: "short", day: "numeric", month: "short"});  // past a week: a date
  if (got.join("|") !== ["Today", "Yesterday", wd, dt].join("|")) fail("rsDay (RAD-10b): " + got);
}
// CARD-32, RAD-10d: a legend's click, as in Grafana: only this; this again: all; with ⌘/Ctrl: add or take away; never none
{
  const pick = new Function(fnSrc("util.js", "legendPick") + "; return legendPick;")(), all = ["a", "b", "c"], show = h => all.filter(x => !h.has(x)).join("");
  let h = pick(new Set(), all, "b", false); const one = show(h);
  h = pick(h, all, "c", false); const other = show(h);
  h = pick(h, all, "a", true); const added = show(h);
  h = pick(h, all, "c", true); const taken = show(h);
  h = pick(h, all, "a", true); const never = show(h);
  const back = show(pick(pick(new Set(), all, "b", false), all, "b", false));
  const got = [one, other, added, taken, never, back].join(" ");
  if (got !== "b c ac a abc abc") fail("legendPick (CARD-32, RAD-10d): " + got);
}
{ // a review event of my own says "you", not my login
  const ev = new Function("t", fnSrc("inbox.js", "prEvent") + "; return prEvent;")((k, ...a) => k + (a.length ? "(" + a.join(",") + ")" : ""));
  const got = [ev({code: "ev_approved", who: "me", mine: true}), ev({code: "ev_approved", who: "ann"}), ev({code: "ev_changes", who: "me", mine: true})].join(" ");
  if (got !== "ev_approved_me ev_approved(ann) ev_changes_me") fail("prEvent mine: " + got);
}
// M-8: a session waits for me when an object in its card waits for me (needs_me), whatever kind it is
{
  const waitsForMe = new Function((fs.readFileSync(path.join(STATIC, "js", "util.js"), "utf8").match(/const waitsForMe = [^\n]*/) || [""])[0] + "; return waitsForMe;")();
  const sessionTurn = new Function("prShort", "tsSec", "waitsForMe", fnSrc("board.js", "sessionTurn") + "; return sessionTurn;")(p => "#" + p.id, iso => Date.parse(iso) / 1000, waitsForMe);
  const done = {lane: "done", label: {code: "ready"}}, it = x => [["lists", x]];
  const cases = [
    [[{id: 7, needs_me: true}], [], [], "me pr_waits"], [[], [{subject: "Hi", needs_me: true}], [], "me mail_waits"],
    [[], [], it({key: "ABC-1", who: "ann", needs_me: true}), "me q_waits"], [[], [], it({key: "ABC-2", needs_me: false}), "done ready"],
    [[{id: 8, needs_me: false}], [{subject: "x"}], [], "done ready"]];
  for (const [prs, mails, waits, want] of cases) {
    const r = sessionTurn(done, prs, mails, waits), got = r.lane + " " + r.label.code;
    if (got !== want) fail(`sessionTurn (M-8): ${JSON.stringify([prs, mails, waits])} gave ${got}, not ${want}`);
  }
  if (sessionTurn({lane: "busy", label: {code: "working"}}, [{id: 1, needs_me: true}], [], []).lane !== "busy") fail("sessionTurn (M-8): a busy session stays busy");
  // TURN-8 (#457): a recap decides nothing: a fresh one that waits for my answer neither raises a finished session nor
  // hides its pull request; the question rule is the server's (core.asks, TURN-6)
  const withRecap = rc => new Function("prShort", "RECAPS", "tsSec", "waitsForMe", fnSrc("board.js", "sessionTurn") + "; return sessionTurn;")(p => "#" + p.id, new Map([["s", rc]]), iso => Date.parse(iso) / 1000, o => !!(o && o.needs_me));
  const s0 = {lane: "done", label: {code: "ready"}, entry: {id: "s", last_text_ts: "2026-12-20T08:00:00Z", last_text: "Done. Whom should I ask?"}}, at = Date.parse("2026-12-20T08:00:00Z") / 1000;
  const asks = [withRecap({waits: "user", next: "Whom?", at})(s0, [{id: 862, needs_me: true}], [], []), withRecap({waits: "none", at})(s0, [{id: 862, needs_me: true, updated: at - 60}], [], []),
    withRecap({waits: "user", next: "Whom?", at})(s0, [], [], [])].map(r => r.lane + " " + r.label.code + (r.label.arg ? " " + r.label.arg : "")).join(" | ");
  if (asks !== "me pr_waits #862 | me pr_waits #862 | done ready") fail("sessionTurn (TURN-8, #457): a recap decided: " + asks);
}
// CARD-19: an opened card stays open while its session lives, whatever the session does; folds and archive cards stay too
{
  const keepOpen = new Function(fnSrc("sessions.js", "keepOpen") + "; return keepOpen;")();
  const got = [...keepOpen(new Set(["s1", "s2", "grp:x", "a:s3"]), new Set(["s1", "s4"]))].sort().join(",");
  if (got !== "a:s3,grp:x,s1") fail(`keepOpen (CARD-19): kept ${got}`);
  const refreshSrc = fnSrc("board.js", "refresh");
  if (/OPEN\.delete|OPEN = new Set/.test(refreshSrc)) fail("refresh (CARD-19): folds cards by itself");
}
// CARD-18: cards keep their order: tabs first, then the order they came; a session's turn does not move its card
{
  const cardOrder = new Function(fnSrc("board.js", "cardOrder") + "; return cardOrder;")();
  const ss = [{entry: {id: "a"}, tty: "t2", came: 5, lane: "me"}, {entry: {id: "b"}, came: 3, lane: "busy"},
    {entry: {id: "c"}, tty: "t1", came: 9, lane: "done"}, {entry: {id: "d"}, came: 1, lane: "done"}, {entry: {id: "e"}, came: 3, lane: "me"}];
  const ids = (x, tabs) => cardOrder(x, tabs).map(s => s.entry.id).join("");
  if (ids(ss, ["t1", "t2"]) !== "cadbe") fail(`cardOrder (CARD-18): with tabs ${ids(ss, ["t1", "t2"])}`);
  if (ids(ss, []) !== "dbeac") fail(`cardOrder (CARD-18): without tabs ${ids(ss, [])}`);
  const moved = ss.map(s => ({...s, lane: s.lane === "me" ? "done" : "me"}));
  if (ids(moved, []) !== ids(ss, [])) fail("cardOrder (CARD-18): a change of turn moved a card");
}
// CARD-10: a card's tree is open at first, its groups folded; what the user chose is kept, and goes with the session
{
  const src = fs.readFileSync(path.join(STATIC, "js", "chips.js"), "utf8");
  const line = name => src.match(new RegExp("^const " + name + " = .*$", "m"))[0];
  const {treeOpen, keepTree} = new Function("TREE", line("treeOpen") + fnSrc("chips.js", "keepTree") + "; return {treeOpen, keepTree};")({"s1|ABC-1": false, "s1|grp:mention": true});
  const got = [treeOpen("s1", "ABC-1"), treeOpen("s1", "ABC-2"), treeOpen("s1", "grp:mention"), treeOpen("s1", "grp:owned")].join();
  if (got !== "false,true,true,false") fail(`treeOpen (CARD-10): ${got}`);
  const kept = Object.keys(keepTree({"s1|a": true, "s2|b": false, "s3|grp:x": true}, new Set(["s1", "s3"]))).join();
  if (kept !== "s1|a,s3|grp:x") fail(`keepTree (CARD-10): ${kept}`);
}
// CARD-9: the summary line: the roots with what under them needs a look (a branch with no PR yet too), and the groups' counts
{
  const summary = new Function("prLabel", BUILD_SRC + fnSrc("util.js", "prRef") + fnSrc("util.js", "prName") + fnSrc("chips.js", "sumBadges") + fnSrc("chips.js", "summary") + "; return summary;")(u => "r#" + u.split("/").pop());
  const chain = (state, status) => ({kind: "chain", tc: {state, status}});
  const tree = {roots: [
    {kind: "task", ref: "ABC-1", children: [{kind: "branch", ref: "b", children: [{kind: "pr", ref: "u/12"}, {kind: "pr", ref: "u/13", me: true}, chain("finished", "FAILURE"), chain("finished", "SUCCESS")]}]},
    {kind: "pr", ref: "u/20", me: true, children: []},
    {kind: "branch", ref: "c", children: [chain("running", null), chain("finished", "FAILURE")]},
    {kind: "task", ref: "ABC-2", children: [{kind: "branch", ref: "d", url: "u/d", repo: "r", children: [chain("running", null)]}]}],
    groups: {owned: [{}], mention: [{}, {}], hidden: []}};
  const sm = summary(tree, new Set(["u/12"]));
  const want = JSON.stringify({roots: [
    {kind: "task", ref: "ABC-1", label: "ABC-1", title: "", me: false, branches: [], prs: [{ref: "u/13", label: "#13", me: true, block: false}, {ref: "u/12", label: "#12", me: false, block: true}], tc: {ic: "x", n: 1, of: 2, cls: "bad"}},
    {kind: "pr", ref: "u/20", label: "r#20", title: "", me: true, branches: [], prs: [], tc: null},
    {kind: "branch", ref: "c", label: "c", title: "", me: false, branches: [], prs: [], tc: {ic: "run", n: 1, of: 2, cls: "run"}},
    {kind: "task", ref: "ABC-2", label: "ABC-2", title: "", me: false, branches: [{ref: "d", url: "u/d", repo: "r"}], prs: [], tc: {ic: "run", n: 1, of: 1, cls: "run"}}], done: 0, owned: 1, mention: 2, hidden: 0});
  if (JSON.stringify(sm) !== want) fail("summary: " + JSON.stringify(sm));
}
// CARD-21: the sessions' objects, each once, linked to every session it is in, the closed session that works on it too
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const lanes = mapJs.slice(mapJs.indexOf("const MAP_LANES"), mapJs.indexOf("\n", mapJs.indexOf("const mapLane")));
  const BOX = "function mapBox(k) { return k.startsWith('s:') ? {w: 360, h: 30} : k.startsWith('g:') ? {w: 150, h: 30} : k === 'r:' ? {w: 130, h: 34} : {w: 300, h: 26}; }";
  const {mapModel, mapFocusModel, mapTree} = new Function(BOX + lanes + ";" + ["mapWhy", "mapModel", "mapFocusModel", "mapInner", "mapArc", "mapTree"].map(fn).join("\n") + "; return {mapModel, mapFocusModel, mapTree};")();
  const node = (kind, ref, role, owner) => ({kind, ref, role, owner, children: []});
  const sess = (id, roots, groups, more) => ({entry: {id}, tree: {roots, groups: {owned: [], mention: [], hidden: [], ...groups}}, ...more});
  const ss = [sess("a", [node("task", "ABC-1", "own")], {mention: [node("task", "ABC-9", "mention")]}),
    sess("b", [], {mention: [node("task", "ABC-1", "mention")], owned: [node("task", "ABC-5", "owned", {sid: "z", live: false, name: "Z"})]}, {lane: "me"}),
    sess("c", [], {mention: [node("task", "ABC-5", "mention")]}), sess("d", [node("task", "ABC-7", "own")], {})];
  const m = mapModel(ss);
  const got = JSON.stringify([m.objs.map(o => o.ref + ":" + o.links.map(l => l.sid + "=" + l.role).join(",")), m.closed.map(c => c.sid)]);
  if (got !== JSON.stringify([["ABC-1:a=own,b=mention", "ABC-9:a=mention", "ABC-5:b=owned,c=mention,z=own", "ABC-7:d=own"], ["z"]])) fail("mapModel (CARD-21): " + got);
  // CARD-28: a branch with no pull request yet is a node of the map; one with a pull request is not (its PR is)
  const br = (ref, kids) => ({kind: "branch", ref, repo: "r", role: "own", children: kids});
  const mb = mapModel([sess("e", [{kind: "task", ref: "ABC-3", role: "own", children: [br("b1", [{kind: "chain", tc: {state: "running"}}]), br("b2", [{kind: "pr", ref: "u/5", role: "own", children: []}])]}], {})]);
  const bgot = mb.objs.map(o => o.kind + ":" + o.ref).join(" ");
  if (bgot !== "branch:⎇r/b1 task:ABC-3 pr:u/5") fail("mapModel branches (CARD-28): " + bgot);
  // CARD-22 (#500): a session's text moves nothing; its new state moves only its leaf (and its branch's), to its branch
  const t1 = mapTree(ss, mapFocusModel(ss, "s:b"), "s:b"), t2 = mapTree(ss.map(s => ({...s, name: "x", label: {text: "y"}})), mapFocusModel(ss, "s:b"), "s:b");
  if (JSON.stringify(t1) !== JSON.stringify(t2)) fail("mapTree (CARD-22): a session's text moved the tree");
  const moved = ss.map(s => s.entry.id === "d" ? {...s, lane: "me"} : s), t3 = mapTree(moved, mapFocusModel(moved, "s:b"), "s:b");
  const order = t => Object.keys(t).filter(k => k.startsWith("s:")).sort((x, y) => t[x].y - t[y].y).join(" ");
  if (order(t1) !== "s:b s:a s:c s:d" || order(t3) !== "s:b s:d s:a s:c" || t3["s:d"].x !== t1["s:d"].x) fail("mapTree (CARD-22): a new state moves its leaf to its branch, the rest keep their order " + order(t3));
}
// CARD-28: a focus is a flower}
// CARD-28 (#500): the map is a tree: the root, the branches in order (waits, working, free), every live session a leaf
// of its branch in the cards' order; the focus's objects in a column right of the leaves, level with it (an object in
// focus: level with its sessions); no overlaps; the same tree twice
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const lanes = mapJs.slice(mapJs.indexOf("const MAP_LANES"), mapJs.indexOf("\n", mapJs.indexOf("const mapLane")));
  const BOX = "function mapBox(k) { return k.startsWith('s:') ? {w: 360, h: 30} : k.startsWith('g:') ? {w: 150, h: 30} : k === 'r:' ? {w: 130, h: 34} : {w: 300, h: 26}; }";
  const {mapFocusModel, mapTree} = new Function(BOX + lanes + ";" + ["mapWhy", "mapModel", "mapFocusModel", "mapInner", "mapArc", "mapTree"].map(fn).join("\n") + "; return {mapFocusModel, mapTree};")();
  const box = new Function(BOX + "; return mapBox;")();
  const node = (ref, role) => ({kind: "task", ref, role, children: []});
  const sess = (id, lane, roots, mention) => ({entry: {id}, lane, tree: {roots, groups: {owned: [], mention, hidden: []}}});
  const ss = [sess("a", "done", [node("ABC-1", "own")], [node("ABC-2", "mention"), node("ABC-3", "mention")]), sess("b", "me", [], [node("ABC-1", "mention")]),
    sess("c", "busy", [], [node("ABC-2", "mention")]), sess("d", "done", [], []), sess("e", "me", [node("ABC-3", "own")], []), sess("f", "snoozed?", [], [])];
  const p = mapTree(ss, mapFocusModel(ss, "s:a"), "s:a"), ks = Object.keys(p), cy = k => p[k].y + box(k).h / 2;
  const over = ks.flatMap((x, i) => ks.slice(i + 1).filter(y => p[x].x < p[y].x + box(y).w && p[y].x < p[x].x + box(x).w && p[x].y < p[y].y + box(y).h && p[y].y < p[x].y + box(x).h).map(y => x + "/" + y));
  if (over.length) fail("mapTree (CARD-28): boxes overlap " + over);
  if (JSON.stringify(p) !== JSON.stringify(mapTree(ss, mapFocusModel(ss, "s:a"), "s:a"))) fail("mapTree (CARD-28): not the same tree twice");
  const leaves = ks.filter(k => k.startsWith("s:")).sort((x, y) => p[x].y - p[y].y).join(" ");
  if (leaves !== "s:b s:e s:c s:a s:d s:f") fail("mapTree (CARD-28): the branches' order, or the cards' order in them: " + leaves);
  const groups = ks.filter(k => k.startsWith("g:")).sort((x, y) => p[x].y - p[y].y).join(" ");
  if (groups !== "g:me g:busy g:done" || "r:" in p || p["g:me"].x !== 0 || p["g:me"].x + box("g:me").w >= p["s:a"].x) fail("mapTree (CARD-28, #544): no root, branches at the edge, leaves " + groups);
  if (Math.abs(cy("g:me") - (cy("s:b") + cy("s:e")) / 2) > 1) fail("mapTree (CARD-28): a branch not level with its leaves");
  const objs = ks.filter(k => k.startsWith("o:"));
  if (objs.join() !== "o:ABC-1,o:ABC-3,o:ABC-2" && objs.sort().join() !== "o:ABC-1,o:ABC-2,o:ABC-3") fail("mapTree (CARD-28): the focus's objects " + objs);
  if (objs.some(k => p[k].x !== p[objs[0]].x || p[k].x <= p["s:a"].x + box("s:a").w)) fail("mapTree (CARD-28): objects not in a column right of the leaves");
  const mid = objs.reduce((t, k) => t + cy(k), 0) / objs.length;
  if (Math.abs(mid - cy("s:a")) > 30) fail(`mapTree (CARD-28): objects not level with the focus (${mid} vs ${cy("s:a")})`);
  // #563: the focus's column stands right of the leaves level with it, not of a long leaf elsewhere; a long leaf it
  // passes pushes it right
  const wide = w => k => k === w ? {w: 900, h: 30} : box(k);
  const pb = mapTree(ss, mapFocusModel(ss, "s:a"), "s:a", wide("s:b")), pc = mapTree(ss, mapFocusModel(ss, "s:a"), "s:a", wide("s:c"));
  if (pb[objs[0]].x !== p[objs[0]].x) fail(`mapTree (#563): a long leaf far from the focus moved its column (${pb[objs[0]].x} vs ${p[objs[0]].x})`);
  if (pc[objs[0]].x < pc["s:c"].x + 900 + 100) fail("mapTree (#563): a long leaf level with the focus's column is under it");
  const tb = mapTree(ss, mapFocusModel(ss, "o:ABC-2"), "o:ABC-2", wide("s:b")), t0 = mapTree(ss, mapFocusModel(ss, "o:ABC-2"), "o:ABC-2");
  if (tb["o:ABC-2"].x !== t0["o:ABC-2"].x) fail("mapTree (#563): a task in focus moved by a long leaf away from its sessions");
  const t = mapTree(ss, mapFocusModel(ss, "o:ABC-2"), "o:ABC-2");
  if (Object.keys(t).filter(k => k.startsWith("o:")).join() !== "o:ABC-2" || Math.abs(t["o:ABC-2"].y + 13 - (cy("s:a") + cy("s:c")) / 2) > 2) fail("mapTree (CARD-28): a task in focus beside its sessions");
  const none = mapTree(ss, mapFocusModel(ss, null), null);
  if (Object.keys(none).some(k => k.startsWith("o:")) || Object.keys(none).filter(k => k.startsWith("s:")).length !== 6) fail("mapTree (CARD-28): no focus, every leaf");
}
// CARD-31 (#514): a folded branch keeps the focus, the leaves linked to it and the terminal's, and counts the rest as
// "+N folded" under its branch; CARD-28: the branch that waits names who waits longest, n goes round the waiting ones
// in the cards' order
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const lanes = mapJs.slice(mapJs.indexOf("const MAP_LANES"), mapJs.indexOf("\n", mapJs.indexOf("const mapLane")));
  const BOX = "function mapBox(k) { return k.startsWith('s:') ? {w: 360, h: 30} : k.startsWith('g:') ? {w: 150, h: 30} : k.startsWith('f:') ? {w: 200, h: 26} : k === 'r:' ? {w: 130, h: 34} : {w: 300, h: 26}; }";
  const F = new Function(BOX + lanes + ";" + TS_SRC + "const Session = {since: " + Session.since.toString().replace(/\bsec\(/g, "tsSec(") + "};" + ["mapWhy", "mapModel", "mapFocusModel", "mapInner", "mapArc", "mapTree", "mapFolded", "mapLongest", "mapNextWaiting"].map(fn).join("\n")
    + "; return {mapFocusModel, mapTree, mapFolded, mapLongest, mapNextWaiting};")();
  const box = new Function(BOX + "; return mapBox;")();
  const sess = (id, lane, since) => ({entry: {id}, lane, status_since: since, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}});
  const ss = [sess("a", "me", 300), sess("b", "done", 0), sess("c", "me", 100), sess("d", "done", 0), sess("e", "done", 0), sess("f", "busy", 50), sess("g", "me", 0)];
  const fo = F.mapFolded(ss, new Set(["done"]), new Set(["s:d"]));
  const kept = fo.shown.map(s => s.entry.id).join("");
  if (kept !== "acdfg" || JSON.stringify(fo.more) !== '{"done":2}') fail("mapFolded (CARD-31): a folded branch keeps what the focus needs, counts the rest " + kept + JSON.stringify(fo.more));
  const all = F.mapFolded(ss, new Set(), new Set());
  if (all.shown.length !== 7 || Object.keys(all.more).length) fail("mapFolded (CARD-31): nothing folds by itself");
  const p = F.mapTree(fo.shown, F.mapFocusModel(fo.shown, "s:a"), "s:a", null, fo.more), ks = Object.keys(p);
  if (!p["f:done"] || !p["g:done"] || p["f:done"].y <= p["s:d"].y || p["f:done"].x !== p["s:d"].x) fail("mapTree (CARD-31): the folded rest under the branch's kept leaves " + JSON.stringify(p["f:done"]));
  const over = ks.flatMap((x, i) => ks.slice(i + 1).filter(y => p[x].x < p[y].x + box(y).w && p[y].x < p[x].x + box(x).w && p[x].y < p[y].y + box(y).h && p[y].y < p[x].y + box(x).h).map(y => x + "/" + y));
  if (over.length) fail("mapTree (CARD-31): boxes overlap " + over);
  const only = F.mapTree([], F.mapFocusModel([], null), null, null, {done: 3});
  if (!only["g:done"] || !only["f:done"]) fail("mapTree (CARD-31): a branch folded whole keeps its node and its count");
  const lg = F.mapLongest(ss);
  if (!lg || lg.k !== "s:c" || lg.t0 !== 100) fail("mapLongest (CARD-28): who waits longest " + JSON.stringify(lg));
  if (F.mapLongest([sess("x", "busy", 5), sess("y", "me", 0)])) fail("mapLongest (CARD-28): none known, none named");
  const nx = [F.mapNextWaiting(ss, "s:a"), F.mapNextWaiting(ss, "s:c"), F.mapNextWaiting(ss, "s:g"), F.mapNextWaiting(ss, "s:f"), F.mapNextWaiting([ss[1]], "s:b")];
  if (JSON.stringify(nx) !== JSON.stringify(["s:c", "s:g", "s:a", "s:a", null])) fail("mapNextWaiting (CARD-28): the next waiting one, in the cards' order, round " + nx);
}
// CARD-28 (#515): in a narrow pane the focus's objects stand under its leaf and the leaves below make room; "More N"
// stands last among the focus's objects
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const lanes = mapJs.slice(mapJs.indexOf("const MAP_LANES"), mapJs.indexOf("\n", mapJs.indexOf("const mapLane")));
  const BOX = "function mapBox(k) { return k.startsWith('s:') ? {w: 360, h: 30} : k.startsWith('g:') ? {w: 150, h: 30} : k.startsWith('x:') ? {w: 200, h: 26} : k === 'r:' ? {w: 130, h: 34} : {w: 300, h: 26}; }";
  const {mapFocusModel, mapTree} = new Function(BOX + lanes + ";" + ["mapWhy", "mapModel", "mapFocusModel", "mapInner", "mapArc", "mapTree"].map(fn).join("\n") + "; return {mapFocusModel, mapTree};")();
  const box = new Function(BOX + "; return mapBox;")();
  const node = (ref, role) => ({kind: "task", ref, role, children: []});
  const sess = (id, roots, mention) => ({entry: {id}, lane: "done", tree: {roots, groups: {owned: [], mention, hidden: []}}});
  const ss = [sess("a", [], []), sess("b", [node("ABC-1", "own")], [node("ABC-2", "mention")]), sess("c", [], [node("ABC-1", "mention")])];
  const wide = mapTree(ss, mapFocusModel(ss, "s:b"), "s:b"), nar = mapTree(ss, mapFocusModel(ss, "s:b"), "s:b", null, {}, true);
  const objs = Object.keys(nar).filter(k => k.startsWith("o:")).sort((x, y) => nar[x].y - nar[y].y);
  const under = objs.length === 2 && objs.every(k => nar[k].x > nar["s:b"].x && nar[k].x < nar["s:b"].x + 100 && nar[k].y > nar["s:b"].y && nar[k].y < nar["s:c"].y);
  if (!under || nar["s:a"].y !== wide["s:a"].y || nar["s:c"].y <= wide["s:c"].y) fail("mapTree narrow (CARD-28, #515): objects under the focus's leaf, the leaves below make room " + JSON.stringify(nar));
  const ks = Object.keys(nar), over = ks.flatMap((x, i) => ks.slice(i + 1).filter(y => nar[x].x < nar[y].x + box(y).w && nar[y].x < nar[x].x + box(x).w && nar[x].y < nar[y].y + box(y).h && nar[y].y < nar[x].y + box(x).h).map(y => x + "/" + y));
  if (over.length) fail("mapTree narrow (CARD-28): boxes overlap " + over);
  // #522: in groups, narrow: each group under the leaf, its items under it, indented again
  const ng = mapTree(ss, {...mapFocusModel(ss, "s:b"), groups: [{k: "k:task", items: ["o:ABC-1", "o:ABC-2"]}]}, "s:b", null, {}, true);
  if (!(ng["k:task"].y > ng["s:b"].y && ng["o:ABC-1"].x > ng["k:task"].x && ng["o:ABC-1"].y > ng["k:task"].y && ng["s:c"].y > ng["o:ABC-2"].y))
    fail("mapTree narrow groups (CARD-28, #522): " + JSON.stringify(ng));
}
// CARD-28 (#516): a task in focus: its branches (a branch with PRs as its PRs) and their builds from the trees, the
// messages that name it, in a column right of it; CARD-27: why a session is linked
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const lanes = mapJs.slice(mapJs.indexOf("const MAP_LANES"), mapJs.indexOf("\n", mapJs.indexOf("const mapLane")));
  const BOX = "function mapBox(k) { return k.startsWith('s:') ? {w: 360, h: 30} : k.startsWith('g:') ? {w: 150, h: 30} : k === 'r:' ? {w: 130, h: 34} : {w: 300, h: 26}; }";
  const F = new Function(BOX + lanes + ";" + ["mapWhy", "mapModel", "mapFocusModel", "mapInner", "mapArc", "mapTree", "mapParts", "mapMsgs"].map(fn).join("\n")
    + "; return {mapModel, mapFocusModel, mapTree, mapParts, mapMsgs};")();
  const chain = (ref, state) => ({kind: "chain", ref, role: "own", tc: {state}, children: []});
  const pr = ref => ({kind: "pr", ref, role: "own", children: []});
  const br = (ref, kids) => ({kind: "branch", ref, repo: "r", role: "own", children: kids});
  const task = (ref, kids, linked) => ({kind: "task", ref, role: "own", linked, children: kids});
  const sess = (id, roots, mention) => ({entry: {id}, lane: "done", tree: {roots, groups: {owned: [], mention: mention || [], hidden: []}}});
  const ss = [sess("a", [task("ABC-1", [br("b1", [pr("u/7"), chain("c1", "finished")])])]),
    sess("b", [task("ABC-1", [br("b2", [chain("c2", "running")])], true)]), sess("c", [], [{kind: "task", ref: "ABC-1", role: "mention", children: []}])];
  const all = F.mapModel(ss), o = all.objs.find(x => x.ref === "ABC-1");
  const parts = F.mapParts(ss, o).map(p => p.k + "@" + p.sid).join(" ");
  if (parts !== "p:u/7@a b:c1@a p:⎇r/b2@b b:c2@b") fail("mapParts (CARD-28, #516): a task's PRs, branches with no PR, builds " + parts);
  const withPrs = F.mapParts(ss, o, [{url: "u/7", keys: ["ABC-1"]}, {url: "u/9", keys: ["ABC-1"], title: "Fix", card_of: "c"}, {url: "u/8", keys: ["ABC-2"]}]).map(p => p.k + "@" + p.sid).join(" ");
  if (withPrs !== "p:u/7@a b:c1@a p:⎇r/b2@b b:c2@b p:u/9@c") fail("mapParts (CARD-28, #516): the board's PRs that name the task, each once " + withPrs);
  const prParts = F.mapParts(ss, all.objs.find(x => x.ref === "u/7")).map(p => p.k).join(" ");
  if (prParts !== "b:c1") fail("mapParts (CARD-28, #516): a PR's builds are its branch's " + prParts);
  // CARD-43 (#553): the PRs and branches of a session whose one task it is (S-22), standing under no task, are its parts
  const rel = sess("r", [task("ABC-1", []), pr("u/47"), br("b3", [chain("c3", "finished")])]), other = sess("x", [pr("u/99")]);
  const own = F.mapParts([...ss, rel, other], o, [], s => ({r: "ABC-1", x: "ABC-9"})[s.entry.id] || "").map(p => p.k).join(" ");
  if (own !== "p:u/7 b:c1 p:⎇r/b2 b:c2 p:u/47 p:⎇r/b3 b:c3") fail("mapParts (#553): its sessions' own PRs and branches " + own);
  const whys = o.links.map(l => l.sid + "=" + l.why).join(" "), pw = all.objs.find(x => x.ref === "u/7").links[0].why;
  if (whys !== "a=itsWork b=byHand c=named" || pw !== "branchPr") fail("mapWhy (CARD-27, #516): " + whys + " / " + pw);
  const feeds = [["mail", {items: [{id: "1", keys: ["ABC-1"]}, {id: "2", keys: ["ABC-2"]}]}], ["teams", {items: [{id: "x", keys: ["ABC-1", "ABC-3"]}]}]];
  const msgs = F.mapMsgs("ABC-1", feeds).map(q => q.k).join(" ");
  if (msgs !== "q:mail:1 q:teams:x") fail("mapMsgs (CARD-28, #516): the messages that name the task " + msgs);
  const fm = {...F.mapFocusModel(ss, "o:ABC-1"), groups: [{k: "k:pr", items: ["p:u/7"]}, {k: "k:build", items: ["b:c1"]}, {k: "k:msg", items: ["q:mail:1"]}]}, P = F.mapTree(ss, fm, "o:ABC-1");
  const col = ["p:u/7", "b:c1", "q:mail:1"].map(k => P[k]);
  if (col.some(p => !p || p.x <= P["k:pr"].x || p.x !== col[0].x) || P["k:pr"].x <= P["o:ABC-1"].x + 300 || !(col[0].y < col[1].y && col[1].y < col[2].y))
    fail("mapTree (CARD-28, #516, #522): the parts' groups right of the object in focus, the parts right of them " + JSON.stringify(col));
}
// CARD-26 (#516): a kept view that cannot show the new focus whole zooms out just enough, the tree's corner staying
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const mapRoom = new Function("const MAP_KMIN = 0.2;" + fn("mapRoom") + "; return mapRoom;")();  // the corner rules, at any floor
  const v = {k: 1, x: 30, y: 10}, b = {x0: 0, y0: 0, x1: 900, y1: 500};
  if (mapRoom(v, b, 1000, 600) !== v) fail("mapRoom (CARD-26): a view that shows it all is kept");
  const w = mapRoom(v, {...b, x1: 1500}, 1000, 600), right = w.x + 1500 * w.k;
  if (!(w.k < 1 && Math.abs(w.x - 30) < 1 && Math.abs(w.y - 10) < 1 && right <= 1000)) fail("mapRoom (CARD-26): zooms out, the corner stays " + JSON.stringify(w));
  const z = mapRoom({k: 0.5, x: 600, y: 10}, b, 1000, 600);
  if (!(z.k < 0.5 && z.x === 600 && z.x + 900 * z.k <= 1000)) fail("mapRoom (CARD-26): the corner stays when it can " + JSON.stringify(z));
  const f = mapRoom({k: 0.5, x: 900, y: 10}, b, 1000, 600);
  if (!(f.k === 0.5 && f.x + 900 * 0.5 <= 1000 && f.x >= 0)) fail("mapRoom (CARD-26): too far right: moves left only as far as it must " + JSON.stringify(f));
  // CARD-26 (#544): never smaller than 70%: a tree too big for the screen starts at its top left corner, the rest is dragged to
  const kmin = (mapJs.match(/const MAP_KMIN = ([\d.]+)/) || [])[1];
  const real = new Function("const MAP_KMIN = " + kmin + ";" + ["mapZoomAt", "mapFitAll", "mapRoom"].map(fn).join("\n") + "; return {mapZoomAt, mapFitAll, mapRoom};")();
  const big = {x0: 0, y0: 0, x1: 3000, y1: 2000}, fa = real.mapFitAll(big, 1000, 600), za = real.mapZoomAt({k: 0.8, x: 0, y: 0}, 0.1, 0, 0), ra = real.mapRoom({k: 1, x: 0, y: 0}, big, 1000, 600);
  if (kmin !== "0.7" || fa.k !== 0.7 || za.k !== 0.7 || ra.k !== 0.7 || fa.x !== 20 * 0.7 || fa.y !== 20 * 0.7) fail("CARD-26 (#544): the map's smallest zoom is 70%, from the corner " + JSON.stringify([kmin, fa, za.k, ra.k]));
  if (!/v\.y \+ \(MAPV\.b\.y1 \+ 20\) \* v\.k \+ mapToolsHeight\(vp\)/.test(mapJs) || !/getPropertyValue\("--map-tools"\)\) \|\| 46/.test(mapJs)) fail("CARD-26 (#544): a tree taller than the screen makes the map longer");  // PANE-19 (#587): the tools strip, 46 px or two lines
  const css544 = fs.readFileSync(path.join(STATIC, "css", "board.css"), "utf8");
  if (!/\.map-wrap\.lit \.mn:not\(\.on\) \{ opacity: \.7; \}/.test(css544)) fail("CARD-27 (#544): the rest dims to 70%, not further");
}
// #522: the map's group buttons and the legend's key are drawn icons, not font glyphs (▸ ▾ ⓘ come out tiny or as
// another sign in some themes' fonts)
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  if (!/"foldAll", "mapAllFold"\].*"activeOnly", "mapAllActive"\].*"unfoldAll", "mapAllOpen"\]/.test(mapJs) || !mapJs.includes('icon(ic))));') || !mapJs.includes('icon("info")),'))
    fail("map controls (#522): the group buttons and the key are icons");
}
// #522: right in every theme: a branch's and a group's state are drawn (no ▸ ▾ ◐ text), a box is measured again in
// another theme's font, and a far line stays hidden whatever a theme does to its lines' opacity
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8"), css = fs.readFileSync(path.join(STATIC, "css", "board.css"), "utf8");
  if (/"⏱/.test(mapJs) || /text: [^,}]*"[▸▾◐]/.test(mapJs) || /\["[▸▾◐ ]+", "mapKey/.test(mapJs)) fail("map (#522): ▸ ▾ ◐ ⏱ as text on the map: draw them (icon)");
  if (!/function mapTrueBox\(sig, make, max\) \{\r?\n  sig = \(document\.documentElement\.dataset\.theme \|\| ""\) \+ sig;/.test(mapJs)) fail("mapTrueBox (#522): measured per theme");
  if (!css.includes(".map-lines .ml.far:not(.on) { opacity: 0 !important; }")) fail("map (CARD-27, #522): a far line hidden in every theme");
}
// #522: a branch as wide as its words (measured, the leaves right of the widest), and in a narrow pane an indented
// elbow from under the focus to its groups: down left of the child, then into its left side
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  if (!mapJs.includes('MAP_SIZE.set("g:" + lane, {w: Math.max(150, mapFitW(') || !mapJs.includes('SX = GX + Math.max(150, ...MAP_LANES.map(l => box("g:" + l).w)) + 40'))
    fail("map (#522): a branch is measured and the leaves stand right of the widest");
  const i = mapJs.indexOf("function mapElbow("), j = mapJs.indexOf("\n}", i);
  const mapElbow = new Function(mapJs.slice(i, j + 2) + "; return mapElbow;")();
  const d = mapElbow({x: 100, y: 0}, {w: 300, h: 30}, {x: 128, y: 36}, {w: 150, h: 28});
  if (!d.startsWith("M116,30 L116,") || !d.endsWith(" L128,50")) fail("mapElbow (#522): down under the leaf, left of the child, into it: " + d);
}
// #522: children on an arc around their parent: the middle ones further, the outer ones nearer; none for two
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const i = mapJs.indexOf("function mapArc("), j = mapJs.indexOf("\n}", i), mapArc = new Function(mapJs.slice(i, j + 2) + "; return mapArc;")();
  const five = [0, 1, 2, 3, 4].map(k => mapArc(k, 5, 24)).join();
  if (five !== "0,18,24,18,0" || mapArc(0, 2, 24) + mapArc(1, 2, 24) !== 0) fail("mapArc (#522): " + five);
}
// #522: the focus's objects in groups by kind: folded (none), active (the unfinished and a row of the finished), all;
// in mapTree each group beside its items, the groups right of the focus, their items right of them
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const lanes = mapJs.slice(mapJs.indexOf("const MAP_LANES"), mapJs.indexOf("\n", mapJs.indexOf("const mapLane")));
  const kinds = mapJs.slice(mapJs.indexOf("const MAP_KINDS_G"), mapJs.indexOf("\n", mapJs.indexOf("const MAP_KINDS_G")));
  const BOX = "function mapBox(k) { return k.startsWith('s:') ? {w: 360, h: 30} : k.startsWith('g:') ? {w: 150, h: 30} : k.startsWith('k:') ? {w: 150, h: 28} : k === 'r:' ? {w: 130, h: 34} : {w: 300, h: 26}; }";
  const mean = (mapJs.match(/const MAP_MEAN = [^\n]*/) || [""])[0];
  const F = new Function(BOX + lanes + ";" + kinds + ";" + mean + ";" + BUILD_SRC + ["mapWhy", "mapModel", "mapFocusModel", "mapInner", "mapArc", "mapTree", "mapDone", "mapGroups", "mapPartDone"].map(fn).join("\n")
    + "; return {mapFocusModel, mapTree, mapGroups, mapDone, mapPartDone, MAP_MEAN};")();
  const mem = [{k: "o:A-1", kind: "task", done: true}, {k: "o:u/1", kind: "pr", done: true}, {k: "o:u/2", kind: "pr", done: false}, {k: "o:A-2", kind: "task", done: false}, {k: "o:A-3", kind: "task", done: true}];
  const g = st => JSON.stringify(F.mapGroups(mem, st).map(x => [x.k, x.n, x.fin, x.state, x.items.join(" ")]));
  if (g({}) !== JSON.stringify([["k:task", 3, 2, "active", "o:A-2 z:task"], ["k:pr", 2, 1, "active", "o:u/2 z:pr"]])) fail("mapGroups (#522): active at first, finished as one row " + g({}));
  if (g({task: "fold", pr: "all"}) !== JSON.stringify([["k:task", 3, 2, "fold", ""], ["k:pr", 2, 1, "all", "o:u/1 o:u/2"]])) fail("mapGroups (#522): folded, all " + g({task: "fold", pr: "all"}));
  if (F.mapGroups([{k: "o:A-2", kind: "task", done: false}], {})[0].items.join() !== "o:A-2") fail("mapGroups (#522): no finished, no row");
  // CARD-43 (#553): a task's groups by meaning, in their order: open, Done folded; a kind's stored state is its own
  const mm = [{k: "p:u/1", kind: "done", done: true}, {k: "b:c1", kind: "block", done: false}, {k: "a:s1", kind: "me", done: false}, {k: "p:u/2", kind: "work", done: false}, {k: "b:c2", kind: "block", done: false}];
  const gm = st => JSON.stringify(F.mapGroups(mm, st, F.MAP_MEAN).map(x => [x.k, x.state, x.items.join(" ")]));
  if (gm({task: "fold", pr: "fold"}) !== JSON.stringify([["k:block", "all", "b:c1 b:c2"], ["k:me", "all", "a:s1"], ["k:work", "all", "p:u/2"], ["k:done", "fold", ""]])) fail("mapGroups (#553): by meaning " + gm({task: "fold", pr: "fold"}));
  if (gm({done: "all", block: "fold"}) !== JSON.stringify([["k:block", "fold", ""], ["k:me", "all", "a:s1"], ["k:work", "all", "p:u/2"], ["k:done", "all", "p:u/1"]])) fail("mapGroups (#553): stepped " + gm({done: "all", block: "fold"}));
  const o = (kind, node) => ({kind, node});
  if (![F.mapDone(o("task", {done: true})), F.mapDone(o("pr", {state: "declined", done: true})), !F.mapDone(o("pr", {state: "OPEN"})),
    !F.mapDone(o("pr", {state: "MERGED"}))].every(Boolean)) fail("mapDone (#522, M-0n): the server's done, as on a card");  // M-0n (#627 J): never the map's own reading
  const b = (state, status) => F.mapPartDone({kind: "build", node: {tc: {state, status}}});
  if (!(b("finished", "SUCCESS") && !b("finished", "FAILURE") && !b("running") && !F.mapPartDone({kind: "msg"}))) fail("mapPartDone (#522): a passed build is finished, a message never");
  const sess = (id, roots) => ({entry: {id}, lane: "done", tree: {roots, groups: {owned: [], mention: [], hidden: []}}});
  const ss = [sess("a", [{kind: "task", ref: "A-2", role: "own", children: []}, {kind: "pr", ref: "u/2", role: "own", children: []}])];
  const P = F.mapTree(ss, {...F.mapFocusModel(ss, "s:a"), groups: [{k: "k:task", items: ["o:A-2", "z:task"]}, {k: "k:pr", items: []}]}, "s:a");
  const ok = P["k:task"].x > P["s:a"].x + 360 && P["o:A-2"].x > P["k:task"].x + 150 && P["z:task"].x === P["o:A-2"].x && P["z:task"].y > P["o:A-2"].y
    && P["k:pr"].y > P["z:task"].y && P["k:pr"].x === P["k:task"].x && !P["o:u/2"];
  if (!ok) fail("mapTree groups (#522): groups right of the focus, their items right of them " + JSON.stringify(P));
  // three groups and three items in one: on arcs around their parents, the middle one further right
  const ss3 = [sess("a", [{kind: "task", ref: "A-2", role: "own", children: []}, {kind: "task", ref: "A-4", role: "own", children: []}, {kind: "task", ref: "A-5", role: "own", children: []}])];
  const Q = F.mapTree(ss3, {...F.mapFocusModel(ss3, "s:a"), groups: [{k: "k:task", items: ["o:A-2", "o:A-4", "o:A-5"]}, {k: "k:pr", items: []}, {k: "k:branch", items: []}]}, "s:a");
  if (!(Q["k:pr"].x > Q["k:task"].x && Q["k:pr"].x > Q["k:branch"].x && Q["o:A-4"].x > Q["o:A-2"].x && Q["o:A-4"].x > Q["o:A-5"].x))
    fail("mapTree (#522): groups and their items on arcs " + JSON.stringify(Q));
}
// CARD-32: the legend hides a kind of line, and what is left with no line to the focus. CARD-21: lines that meet a box
// on one side are spread along it, in the order of their other ends. CARD-28: the trail of earlier focuses.
// CARD-26: the wheel scrolls the page (only with Ctrl or ⌘ it zooms); the map takes the screen below it
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const {mapModel, mapFocusModel, mapFilter, mapPorts} = new Function("function mapBox(k) { return k.startsWith('s:') ? {w: 290, h: 44} : {w: 300, h: 26}; }" +
    mapJs.slice(mapJs.indexOf("const MAP_KINDS"), mapJs.indexOf("MAP_HIDE = new Set([...MAP_HIDE]")) +
    ["mapWhy", "mapModel", "mapFocusModel", "mapFilter", "mapPorts"].map(fn).join("\n") + "; return {mapModel, mapFocusModel, mapFilter, mapPorts};")();
  const node = (ref, role) => ({kind: "task", ref, role, children: []});
  const sess = (id, roots, mention, owned) => ({entry: {id}, tree: {roots, groups: {owned: owned || [], mention, hidden: []}}});
  const ss = [sess("a", [node("ABC-1", "own")], [node("ABC-2", "mention")], [node("ABC-3", "owned")]),
    sess("b", [node("ABC-3", "own")], [node("ABC-1", "mention")]), sess("c", [], [node("ABC-2", "mention")])];
  const show = f => JSON.stringify([f.objs.map(o => o.ref).sort(), f.sessions.map(s => s.entry.id)]);
  const fm = mapFocusModel(ss, "s:a");
  if (show(mapFilter(fm, "s:a", new Set())) !== JSON.stringify([["ABC-1", "ABC-2", "ABC-3"], ["a", "b", "c"]])) fail("mapFilter (CARD-32): nothing hidden " + show(mapFilter(fm, "s:a", new Set())));
  // two kinds (CARD-21): a's link to ABC-3, which b works on, is a mention
  if (show(mapFilter(fm, "s:a", new Set(["mention"]))) !== JSON.stringify([["ABC-1"], ["a"]])) fail("mapFilter (CARD-32): mentions hidden " + show(mapFilter(fm, "s:a", new Set(["mention"]))));
  if (show(mapFilter(fm, "s:a", new Set(["own"]))) !== JSON.stringify([["ABC-2", "ABC-3"], ["a", "c"]])) fail("mapFilter (CARD-32): own hidden " + show(mapFilter(fm, "s:a", new Set(["own"]))));
  const tf = mapFilter(mapFocusModel(ss, "o:ABC-1"), "o:ABC-1", new Set(["own", "mention"]));
  if (show(tf) !== JSON.stringify([["ABC-1"], []])) fail("mapFilter (CARD-32): a task in focus stays " + show(tf));
  // three lines into one side of b's box, from objects at different heights: three places, in the order of the objects
  const P = {"s:b": {x: 800, y: 100}, "o:ABC-1": {x: 300, y: 40}, "o:ABC-2": {x: 300, y: 110}, "o:ABC-3": {x: 300, y: 180}, "s:a": {x: 0, y: 110}};
  const ends = [{a: "s:b", b: "o:ABC-3"}, {a: "s:b", b: "o:ABC-1"}, {a: "s:b", b: "o:ABC-2"}, {a: "s:a", b: "o:ABC-2"}];
  const pt = mapPorts(ends, P), at = pt.slice(0, 3).map(x => x.da);
  if (!(at[1] < at[2] && at[2] < at[0]) || Math.max(...at.map(Math.abs)) > 22) fail("mapPorts (CARD-21): " + JSON.stringify(pt));
  if (pt[3].da !== 0) fail("mapPorts (CARD-21): a lone line is moved " + JSON.stringify(pt[3]));
  // a focus is named by its name, never by its id
  const {mapName} = new Function("localStorage", "Session", "const keyUrl = () => '', tcLabel = x => x;" + fnSrc("util.js", "prRef") + fnSrc("util.js", "prLabel") + fnSrc("util.js", "prName") + fnSrc("util.js", "nodeOf") + (mapJs.match(/^const mapNode = .*$/m) || [""])[0] + "\n" + fn("mapName") + "; return {mapName};")({getItem: () => null}, Session);
  const every = mapModel(ss), named = ["s:a", "o:ABC-1", "s:zz"].map(k => mapName(k, [{...ss[0], name: "Alpha"}, ...ss.slice(1)], every));
  if (JSON.stringify(named) !== JSON.stringify(["Alpha · ABC-1", "ABC-1", ""])) fail("mapName (CARD-28, S-22 #628): " + JSON.stringify(named));
  // S-22 (#628): the headline: Name [key unless the name holds it] [goal unless the name holds it]; first words are not a name
  {
    const H = {sesName: Session.name, sesTitle: Session.title};
    const tree = {roots: [{kind: "task", ref: "PAY-7", children: [{kind: "branch"}]}]};
    const cases = [
      [{entry: {id: "1"}, name: "Ledger cleanup", focus: "Fix the rounding", tree}, "Ledger cleanup · PAY-7 · Fix the rounding"],
      [{entry: {id: "2"}, name: "PAY-7 Ledger cleanup", focus: "PAY-7: Fix the rounding", tree}, "PAY-7 Ledger cleanup · Fix the rounding"],
      [{entry: {id: "3", first_prompt: "Hi Ann, can you review the PR I sent?"}, name: "Hi Ann, can you review", focus: "Review the payments PR"}, "Review the payments PR"],
      [{entry: {id: "4", first_prompt: "Hi Ann, can you review the PR I sent?"}, name: "Hi Ann, can you review"}, "Hi Ann, can you review"],
      [{entry: {id: "5"}, name: "Release notes", focus: "release notes"}, "Release notes"],
      [{sid: "6", name: "Old one", task: "PAY-9 Close the books"}, "Old one · PAY-9 · Close the books"]];
    const bad = cases.filter(([x, want]) => H.sesTitle(x) !== want).map(([x, want]) => H.sesTitle(x) + " ≠ " + want);
    if (H.sesTitle(cases[0][0], true) !== "Ledger cleanup · PAY-7") bad.push("short: " + H.sesTitle(cases[0][0], true));
    if (bad.length) fail("S-22 (#628) the headline: " + bad.join("; "));
    // one place makes a headline: the views take sesTitle/sesParts, never their own mix of key, project and task
    const views = ["sessions.js", "map.js", "inbox.js", "board.js"].map(f => fs.readFileSync(path.join(__dirname, "..", "static", "js", f), "utf8")).join("\n");
    const more = ["sessions.js", "search.js", "map.js"].map(f => fs.readFileSync(path.join(__dirname, "..", "static", "js", f), "utf8")).join("\n");
    for (const w of ["rc.task?.trim() || name", "cutTo(sesName(p.s)", "title: e.title || e.ai_title", "[\\s:—–-]+(\\S.*)$/.exec(name)"])
      if (more.includes(w)) fail("S-22 (#628, #627 A): a view makes its own headline: " + w);
    for (const w of ["x.task?.trim() || name", "cutTo(sesName(s), 60)", "return sesName(s || c)"])
      if (views.includes(w)) fail("S-22 (#628): a view makes its own headline: " + w);
  }
  // CARD-28 (#383, #500): no trail of earlier focuses nor a strip of sessions above the map (every session is a leaf);
  // the pin is among the controls
  if (/map-trail|map-crumb|mapBackTo|"map-bar"|map-nav/.test(mapJs) || !/class: "map-ov map-zoom"\},\s*el\("span", \{class: "map-gs"\}\), el\("span", \{class: "map-bk"\}\), el\("span", \{class: "map-nx"\}\), el\("span", \{class: "map-fol"\}\)/.test(mapJs)) fail("CARD-30 (#383, #500): a trail or a strip above the map, or the pin not among its controls");
  const wheel = mapJs.slice(mapJs.indexOf('vp.addEventListener("wheel"'), mapJs.indexOf('vp.addEventListener("dragstart"'));
  if (!/if \(!ev\.ctrlKey && !ev\.metaKey\) return;\s*ev\.preventDefault\(\)/.test(wheel)) fail("CARD-26: the wheel does not scroll the page");
  // the map takes the screen below its top, at least 360 px
  const {mapFillHeight} = new Function(fn("mapFillHeight") + "; return {mapFillHeight};")();
  if (mapFillHeight(300, 1100) !== 784 || mapFillHeight(900, 1000) !== 360 || !fn("mapApply").includes("mapFillHeight(")) fail("CARD-26: the map does not take the screen below it");
}
// PANE-17 (#543): no zero minutes, no minutes beside many hours
{
  const {ago} = new Function("t", fnSrc("util.js", "ago") + "; return {ago};")(k => ({justNow: "just now", min: "min", h: "h", d: "d"})[k]);
  const got = [30, 300, 3600, 6600, 7200, 9 * 3600 + 120, 26 * 3600 + 40 * 60, 50 * 3600].map(ago);
  if (JSON.stringify(got) !== JSON.stringify(["just now", "5 min", "1 h", "1 h 50 min", "2 h", "9 h 2 min", "26 h", "2 d"])) fail("PANE-17 (#543): times " + JSON.stringify(got));
}
// TURN-19 (#541): what is asked first, the words kept, two lines
{
  const {askFirst} = new Function(fnSrc("board.js", "askFirst") + "; return {askFirst};")();
  const got = [askFirst("I lean to 2, since PAY-412 already stores one key per attempt. Which one do you want?"), askFirst("Shall I open a PR?"),
    askFirst("Done. Tests green."), askFirst("Should I? Maybe. Or wait for X?"), askFirst("")];
  const want = ["Which one do you want? I lean to 2, since PAY-412 already stores one key per attempt.", "Shall I open a PR?", "Done. Tests green.", "Or wait for X? Should I? Maybe.", ""];
  if (JSON.stringify(got) !== JSON.stringify(want)) fail("TURN-19 (#541): " + JSON.stringify(got));
  const css = fs.readFileSync(path.join(STATIC, "css", "board.css"), "utf8"), b = fs.readFileSync(path.join(STATIC, "js", "board.js"), "utf8");
  if (!/\.tr-q \{[^}]*-webkit-line-clamp: 2/.test(css) || !b.includes("row(s, askFirst(waitAsk(s)), false)")) fail("TURN-19 (#541): Your turn's question on two lines, asked first");
}
// M-0a (#542): one word for one state of a session, in every view of a language
{
  const lang = l => { const i = s.indexOf("  " + l + ": {"); return s.slice(i, s.indexOf("\n  }", i)); };
  const val = (seg, k) => (seg.match(new RegExp("\\b" + k + ': "([^"]*)"')) || [])[1] || "";
  const bad = [];
  for (const l of ["ru", "en", "id", "el"]) { const g = lang(l), low = x => x.toLowerCase();
    const busy = [val(g, "act_busy"), val(g, "mapGrp_busy")], idle = [val(g, "act_done"), val(g, "mapGrp_done"), val(g, "cntIdle").replace("{0} ", "")];
    const me = [val(g, "mapGrp_me"), val(g, "cntMeHead"), val(g, "cntMe").replace("{0} ", "")];
    const stem = x => low(x).slice(0, 4);
    if (new Set(idle.map(stem)).size > 1) bad.push(l + " idle: " + idle.join("/"));
    if (new Set(me.map(stem)).size > 1) bad.push(l + " waiting: " + me.join("/"));
    if (/cntDone/.test(g)) bad.push(l + ": a session 'done'"); }
  if (bad.length) fail("M-0a (#542): one word for one state: " + bad.join("; "));
  if (/t\("cntDone"/.test(fs.readFileSync(path.join(STATIC, "js", "board.js"), "utf8"))) fail("M-0a (#542): the header counts sessions as done");
}
// CARD-43 (#552): what each part means for the task in focus; the task's one line counts the same meanings
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const utilJs = fs.readFileSync(path.join(STATIC, "js", "util.js"), "utf8");
  const {mapMeaning, mapMeanCount, mapAsks} = new Function(BUILD_SRC + (utilJs.match(/const waitsForMe = [^\n]*/) || [""])[0] + ";" + (mapJs.match(/const MAP_MEAN = [^\n]*/) || [""])[0] + ";" + ["mapDone", "mapPartDone", "mapMeaning", "mapMeanCount", "mapAsks"].map(fn).join("\n")
    + "; return {mapMeaning, mapMeanCount, mapAsks};")();
  const b = (state, status) => ({kind: "build", node: {tc: {state, status}}}), pr = (ref, state) => ({kind: "pr", node: {ref, state, done: ["MERGED", "CLOSED", "DECLINED"].includes(state)}});  // done: as the server marks it (M-0n)
  const cases = [[b("running"), null, "work"], [b("finished", "FAILURE"), null, "block"], [b("finished", "SUCCESS"), null, "done"],
    [{kind: "branch", node: {}}, null, "work"], [pr("u1", "MERGED"), {red: 1}, "done"], [pr("u2"), {red: 2, role: "author", category: "checks"}, "block"],
    [pr("u3"), {role: "reviewer", category: "review", needs_me: true}, "me"], [pr("u4"), {role: "author", category: "ready", needs_me: true}, "me"], [pr("u5"), {role: "author", category: "review"}, "work"],
    [pr("u6"), null, "work"], [{kind: "msg", item: {needs_me: true}}, null, "me"], [{kind: "ask"}, null, "me"],
    // M-0e (#627 C): the server's needs_me decides, not the map's own reading of role and category: a review the user's
    // rule put off, my PR that is ready but a rule says not mine, a message that does not ask me, wait for no one
    [pr("u7"), {role: "reviewer", category: "review", needs_me: false}, "work"], [pr("u8"), {role: "author", category: "me", needs_me: false}, "work"],
    [{kind: "msg", item: {}}, null, "work"]];
  const got = cases.map(([p, live]) => mapMeaning(p, live)), want = cases.map(c => c[2]);
  if (JSON.stringify(got) !== JSON.stringify(want)) fail("CARD-43 (#552): meanings " + JSON.stringify(got));
  const live = p => (cases.find(c => c[0] === p) || [])[1];
  const n = mapMeanCount(cases.map(c => c[0]), live);
  if (JSON.stringify(n) !== JSON.stringify({block: 2, me: 4, work: 7, done: 2})) fail("CARD-43 (#552): the task's line " + JSON.stringify(n));
  const o = {links: [{sid: "a"}, {sid: "b"}, {sid: "c", closed: true}]};
  const asks = mapAsks([{entry: {id: "a"}, lane: "me"}, {entry: {id: "b"}, lane: "busy"}, {entry: {id: "c"}, lane: "me"}, {entry: {id: "d"}, lane: "me"}], o);
  if (asks.map(x => x.k).join() !== "a:a") fail("CARD-43 (#552): the task's sessions that wait for me " + asks.map(x => x.k));
  for (const l of ["ru", "en", "id", "el"]) { const i = s.indexOf("  " + l + ": {"), g = s.slice(i, s.indexOf("\n  }", i));
    const v = k => (g.match(new RegExp("\\b" + k + ': "([^"]*)"')) || [])[1];
    if (!v("mapMean_block") || !v("mapMean_work") || !v("mapMean_done") || v("mapMean_me") !== v("mapGrp_me")) fail("CARD-43, M-0a (#552): " + l + ": the meanings' words, 'waiting for you' as the sessions' state"); }
}
// M-0, S-22 (#539): one session, one model of who it is: every view takes its name and task from sesName and sesKey
{
  const pins = {}, ls = {getItem: k => pins[k] ?? null};
  const {sesName, sesKey} = {sesName: Session.name, sesKey: Session.key};
  const live = {entry: {id: "abcdef1234", title: "t"}, name: "MY CENTER: MyCenter 4.0"}, closed = {sid: "abcdef1234", name: "MyCenter 4.0"};
  const before = [sesName(live), sesName(closed), sesName({entry: {id: "99887766aa"}}), sesName({entry: {id: "x1", title: "a.png"}, board_name: ""})];
  pins["mc.boardPin.abcdef1234"] = "MyCenter 8.0";  // #653: no name pinned in the browser any more: what was kept there is not read
  const after = [sesName(live), sesName(closed)];
  if (JSON.stringify(before) !== JSON.stringify(["MyCenter 4.0", "MyCenter 4.0", "99887766", "x1"]) || JSON.stringify(after) !== JSON.stringify(["MyCenter 4.0", "MyCenter 4.0"]))
    fail("S-22 (#539, #653): a session's one name: " + JSON.stringify([before, after]));
  const task = (ref, branch) => ({kind: "task", ref, children: branch ? [{kind: "branch", ref: "b"}] : []});
  const rel = {name: "PAY-430 Release 3.2 on Friday", tree: {roots: [task("PAY-420", true), task("PAY-430")], groups: {}}};
  const keys = [sesKey(rel), sesKey({...rel, linked: ["OPS-9"]}), sesKey({...rel, name: "Release"}), sesKey({...rel, name: "PAY-999 x"}),
    sesKey({name: "PAY-405 x", tree: {roots: [], groups: {}}})];
  if (JSON.stringify(keys) !== JSON.stringify(["PAY-430", "OPS-9", "PAY-420", "PAY-420", ""])) fail("S-22 (#539): a session's one task: " + JSON.stringify(keys));
  // no view names a session on its own
  const own = [];
  for (const f of ["sessions.js", "map.js", "inbox.js", "board.js", "dialogs.js", "search.js"])
    fs.readFileSync(path.join(STATIC, "js", f), "utf8").split(/\r?\n/).forEach((l, i) => {
      if (/\.name \|\| (\w+\.)?(entry\.)?(title|sid|ai_title)\b|s\.linked\?\.\[0\]/.test(l.replace(/\/\/.*$/, ""))) own.push(f + ":" + (i + 1)); });
  if (own.length) fail("S-22 (#539): a view names a session on its own: " + own.join(", "));
}
// M-1: a task the session only mentions (or another session has) can be made its own from the task's menu: linked by hand
{
  const util = fs.readFileSync(path.join(STATIC, "js", "chips.js"), "utf8");  // G61: a card's chips
  if (!/!mine \? \[t\("cmMakeOwn"\), \(\) => makeOwn\(sid, k\)\]/.test(util) || !/function makeOwn\(sid, key\) \{ return api\("\/api\/link", \{sid, key\}\)/.test(util))
    fail("M-1: no \"make it its own\" in a task's menu");
}
// CARD-28: an object is as wide as its text really is; the tree lays out by those widths with no overlap
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const lanes = mapJs.slice(mapJs.indexOf("const MAP_LANES"), mapJs.indexOf("\n", mapJs.indexOf("const mapLane")));
  const BOX = "function mapBox(k) { return k.startsWith('s:') ? {w: 360, h: 30} : k.startsWith('g:') ? {w: 150, h: 30} : k === 'r:' ? {w: 130, h: 34} : {w: 300, h: 26}; }";
  const {mapFocusModel, mapTree} = new Function(BOX + lanes + ";" + ["mapWhy", "mapModel", "mapFocusModel", "mapInner", "mapArc", "mapTree"].map(fn).join("\n") + "; return {mapFocusModel, mapTree};")();
  const node = (ref, role) => ({kind: "task", ref, role, children: []});
  const sess = (id, roots, mention) => ({entry: {id}, lane: "done", tree: {roots, groups: {owned: [], mention, hidden: []}}});
  const ss = [sess("a", [node("ABC-1", "own")], [...Array(8)].map((_, i) => node("ABC-" + (10 + i), "mention"))), sess("b", [], [node("ABC-1", "mention")])];
  const W = {"o:ABC-11": 400, "o:ABC-15": 380}, H = {"o:ABC-11": 44}, box = k => ({w: W[k] || (k.startsWith("s:") ? 360 : k.startsWith("g:") ? 150 : 160),
    h: H[k] || (k.startsWith("s:") || k.startsWith("g:") ? 30 : 26)});
  const p = mapTree(ss, mapFocusModel(ss, "s:a"), "s:a", box), ks = Object.keys(p);
  const over = ks.flatMap((x, i) => ks.slice(i + 1).filter(y => p[x].x < p[y].x + box(y).w && p[y].x < p[x].x + box(x).w && p[x].y < p[y].y + box(y).h && p[y].y < p[x].y + box(x).h).map(y => x + "/" + y));
  if (over.length || ks.some(k => p[k].y < 0)) fail("mapTree (CARD-28): wide or tall boxes overlap, or go above the tree " + over);
  if (!mapJs.includes("mapTree(leaves, m, center, null, fold.more, MAPV.narrow)") || !mapJs.includes('n.el.style.width = mapBox(k).w + "px"') || !mapJs.includes("MAP_SIZE.set(")) fail("CARD-28: the map does not use the sizes");
  if (!/let bx = mapTrueBox\(/.test(mapJs) || !mapJs.includes('MAP_SIZE.set("o:" + o.ref, bx)')) fail("CARD-28: a node is not as wide as its text really is");
  if (!/\.mo-t \{[^}]*text-wrap: balance/.test(fs.readFileSync(path.join(STATIC, "css", "board.css"), "utf8"))) fail("CARD-28: two lines are not balanced");
}
// CARD-14, RAD-11g: a click goes to the session (a card's, a radar row's), the menu is a right click or ⋯; no double
// click waits behind a click; an archive card resumes; only the fold mark folds
{
  const ses = fs.readFileSync(path.join(STATIC, "js", "sessions.js"), "utf8"), ib = fs.readFileSync(path.join(STATIC, "js", "inbox.js"), "utf8");
  if (/class: "top"[^)]*onclick: \(\) => toggle\(/.test(ses) || (ses.match(/togMark\(/g) || []).length < 4 || (ses.match(/onclick: cardClick\(/g) || []).length < 3
      || !/onclick: cardClick\(\(\) => \{ closeChipMenu\(\); goTo\(s\); \}\)/.test(ses) || /dblclick|MENU_SOON/.test(ses + ib) || !/card-dots/.test(ses)
      || !/onclick: go, oncontextmenu: menu/.test(ib) || !/rs-dots/.test(ib))
    fail("CARD-14, RAD-11g: a click does not go to the session, the menu is not a right click or ⋯, or a double click is back");
  const board = fs.readFileSync(path.join(STATIC, "js", "board.js"), "utf8"), dlg = fs.readFileSync(path.join(STATIC, "js", "dialogs.js"), "utf8");
  if (/box\.replaceChildren\(\.\.\.want\)/.test(board) || !/syncKids\(box, want\)/.test(board) || !/await released\(\);\s*setFront\(f\);/.test(dlg))
    fail("CARD-14: the cards are taken out and put back on every drawing, or the front tab redraws them under a press: the click is lost");
}
// CARD-15 (#653): the properties window keeps the task, the notes, the model, the effort, compact, the queue and the
// details (the card's menu has the name, the color, snooze); no page asks with the browser's prompt(), which blocks the page
{
  const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf8"), props = html.slice(html.indexOf('<dialog id="dProps"'), html.indexOf("</dialog>", html.indexOf('<dialog id="dProps"')));
  if (/id="p(Name|Colors|Snooze)"/.test(props) || !["pModel", "pTask", "pNote"].every(id => props.includes('id="' + id + '"'))) fail("CARD-15 (#653): the properties window holds what the card's menu has, or not the task and the note");
  for (const f of files) if (/(^|[^\w.])prompt\(/.test(fs.readFileSync(path.join(STATIC, "js", f), "utf8"))) fail("CARD-15: " + f + " asks with prompt()");
}
// CARD-11: what M-1 gives a session (its PRs, Jira questions, mails) are nodes of its tree, not blocks: one already a
// node gets what it carries (a mention becomes a root), one that is not becomes a root; what waits for the user is marked
{
  const u = fs.readFileSync(path.join(STATIC, "js", "util.js"), "utf8");
  const fn = name => { const i = u.indexOf("function " + name + "("); let d = 0, j = u.indexOf("{", i);
    for (; j < u.length; j++) { if (u[j] === "{") d++; else if (u[j] === "}" && --d === 0) break; } return u.slice(i, j + 1); };
  const {carriedTree} = new Function("const waitsForMe = o => !!(o && o.needs_me);" + fn("prRef") + fn("carriedTree") + "; return {carriedTree};")();
  const s = {tree: {roots: [{kind: "task", ref: "ABC-1", role: "own", children: [{kind: "pr", ref: "https://github.com/o/r/pull/1", role: "own", children: []}]}],
                    groups: {owned: [], mention: [{kind: "task", ref: "ABC-2", role: "mention", children: []}], hidden: []}},
    prs: [{url: "https://github.com/o/r/pull/1", repo: "r", id: 1, needs_me: true, reasons: []}, {url: "https://github.com/o/r/pull/2", repo: "r", id: 2, title: "Two", reasons: []}],
    waits: [["jira", {key: "ABC-2", title: "Q", sub: "is it done?", needs_me: true}], ["jira", {key: "ABC-3", title: "Q3", sub: "?"}]],  // M-0e: only the one that waits for me is marked
    mails: [{id: "m1", from: "Ann", subject: "Hi", needs_me: true}]};
  const ct = carriedTree(s), roots = ct.roots.map(n => n.kind + ":" + n.ref + (n.me ? "!" : "")).join(" ");
  if (roots !== "task:ABC-1 pr:https://github.com/o/r/pull/2 task:ABC-2! task:ABC-3 mail:mail:m1!" || ct.groups.mention.length || !ct.roots[0].children[0].me || !ct.roots[0].children[0].carried)
    fail("carriedTree (CARD-11): " + roots);
  if (s.tree.groups.mention.length !== 1) fail("carriedTree (CARD-11): the session's own tree was changed");
  const ses = fs.readFileSync(path.join(STATIC, "js", "sessions.js"), "utf8");
  if (/prBlock\(|waitBlock\(|mailLine\(|prMini\(|waitLine\(/.test(ses) || (ses.match(/carriedTree\(s\)/g) || []).length < 1) fail("CARD-11: a card still draws blocks of its own");
}
// CARD-5: "Now" takes Claude's own words: a question is read from its end (the recap after the text, else the last
// paragraph ending with "?", what came before above it); a result from its start (the recap first, then the text)
{
  const ses = fs.readFileSync(path.join(STATIC, "js", "sessions.js"), "utf8");
  const fn = name => { const i = ses.indexOf("function " + name + "("); let d = 0, j = ses.indexOf("{", i);
    for (; j < ses.length; j++) { if (ses[j] === "{") d++; else if (ses[j] === "}" && --d === 0) break; } return ses.slice(i, j + 1); };
  const {nowText, nowFromStart} = {nowText: Session.nowText, nowFromStart: new Function(ses.match(/^const nowFromStart = .*$/m)[0] + "; return nowFromStart;")()};
  const text = "Done the first part.\n\nShall I merge it?\n\nThe checks are green.";
  const cases = [[{last_text: text}, "me", "Shall I merge it?"], [{last_text: "Merge it **now?**"}, "me", "Merge it **now?**"],
    [{last_text: text, last_text_ts: "2026-12-01T10:00:00Z", away: "We stopped at the merge.", away_ts: "2026-12-01T10:05:00Z"}, "me", "We stopped at the merge."]];
  // a question: the text ends with it (what came before it above), shown from its end
  for (const [e, lane, want] of cases) { const got = nowText(e, lane); if (!got.endsWith(want) || nowFromStart(e, lane) || (lane === "me" && e.last_text === text && !e.away && got !== "Done the first part.\n\nShall I merge it?")) fail(`nowText (CARD-5): ${lane} ${JSON.stringify(e).slice(0, 60)} gave ${got}`); }
  // a result: from its start, the recap first when it is newer
  if (nowText({last_text: text}, "done") !== text || !nowFromStart({last_text: text}, "done")) fail("nowText (CARD-5): a result does not read from its start");
  const rec = nowText({last_text: text, last_text_ts: "2026-12-01T10:00:00Z", away: "We stopped at the merge.", away_ts: "2026-12-01T10:05:00Z"}, "done");
  if (!rec.startsWith("We stopped at the merge.")) fail("nowText (CARD-5): a result's recap is not first: " + rec);
  if (!nowText({last_text: text, last_text_ts: "2026-12-01T10:00:00Z", away: "Old recap.", away_ts: "2026-12-01T08:00:00Z"}, "done").startsWith("Done the first part.")) fail("nowText (CARD-5): an old recap came first");
}
// CARD-20: the page scrolls by itself only to the terminal's new current tab, after 20 s untouched, when its card is off screen
{
  const run = ({tty, front = true, idle, off = "down", first = false}) => {
    let scrolled = false;
    const card = {scrollIntoView: () => { scrolled = true; }};
    const follow = new Function("document", "FRONT", "FOLLOW", "Date", "frontWhere", "frontPointer", "matchMedia",
      fnSrc("board.js", "followFront") + "; return followFront;")(
      {querySelector: () => card}, {tty, front}, {tty: first ? undefined : "t1", used: 1e6 - idle}, {now: () => 1e6},
      () => off, () => {}, () => ({matches: false}));
    follow();
    return scrolled;
  };
  const cases = [[{tty: "t2", idle: 30000}, true], [{tty: "t2", idle: 5000}, false], [{tty: "t1", idle: 30000}, false],
    [{tty: "t2", idle: 30000, front: false}, false], [{tty: "t2", idle: 30000, off: ""}, false], [{tty: "t2", idle: 30000, first: true}, false]];
  for (const [c, want] of cases) if (run(c) !== want) fail(`followFront (CARD-20): ${JSON.stringify(c)} gave ${!want}`);
}
const unknown = [...new Set(fields)].filter(p => !(p in ref));
if (unknown.length) { console.error("Settings fields with no entry in mycenter/settings/reference.json: " + unknown.join(", ")); process.exit(1); }
// SUM-1, SUM-2, SUM-4, SUM-5 (#561): the Summary's range, durations and totals
{
  const js = fs.readFileSync(path.join(STATIC, "js", "summary.js"), "utf8");
  const fn = name => { const i = js.indexOf("function " + name + "("); let d = 0, j = js.indexOf("{", i);
    for (; j < js.length; j++) { if (js[j] === "{") d++; else if (js[j] === "}" && --d === 0) break; } return js.slice(i, j + 1); };
  const names = ["sumMidnight", "sumAdd", "sumBounds", "sumNum", "sumDur", "sumLever", "sumHours", "sumScale", "sumPrevBounds", "sumRange"];
  const S = new Function("LANG", "t", names.map(fn).join("\n") + "; return {" + names.join(",") + "};");
  const tz = process.env.TZ; process.env.TZ = "Europe/Berlin";
  const en = S("en", k => ({min: "min", h: "h"})[k]), ru = S("ru", k => ({min: "мин", h: "ч"})[k]);
  // SUM-5: a week is Monday..Sunday around the date; the clock change on 29 March 2026 makes its last day 23 h
  const wk = en.sumBounds("week", new Date(2026, 2, 25, 15)), hrs = wk.slice(1).map((d, i) => (d - wk[i]) / 3600e3);
  if (wk.length !== 8 || wk[0].getDay() !== 1 || wk[0].getDate() !== 23 || hrs.join() !== "24,24,24,24,24,24,23") fail("sumBounds (SUM-5): " + hrs.join());
  // SUM-6 (#568): the period before; while this one runs, up to the same day and hour of it (the clock change between
  // the weeks moves no hour: a Wednesday 15:00 is compared with the Wednesday before at 15:00)
  const fin = en.sumPrevBounds("week", new Date(2026, 2, 25, 15), new Date(2026, 4, 1));
  if (fin.cut || fin.b.length !== 8 || fin.b[0].getDate() !== 16) fail("sumPrevBounds (SUM-6): a finished week " + fin.b[0]);
  const run = en.sumPrevBounds("week", new Date(2026, 2, 31, 9), new Date(2026, 3, 1, 15, 30));
  if (run.b.length !== 4 || run.b[0].getDate() !== 23 || !run.cut || run.cut.getDate() !== 25 || run.cut.getHours() !== 15 || run.cut.getMinutes() !== 30)
    fail("sumPrevBounds (SUM-6): a running week " + run.b.length + " " + run.cut);
  const sun = en.sumPrevBounds("week", new Date(2026, 3, 5, 9), new Date(2026, 3, 5, 15, 30));
  if (sun.b.length !== 8 || sun.cut.getDate() !== 29 || sun.cut.getHours() !== 15 || sun.cut.getMinutes() !== 30) fail("sumPrevBounds (SUM-6): the Sunday of the clock change at the same hour " + sun.cut);
  const rd = en.sumPrevBounds("day", new Date(2026, 3, 1, 9), new Date(2026, 3, 1, 10));
  if (rd.b.length !== 2 || rd.b[0].getDate() !== 31 || rd.cut.getHours() !== 10) fail("sumPrevBounds (SUM-6): today against yesterday by this hour");
  // SUM-5 (#571): the week's range in the language's own order
  const rg = [en.sumRange(new Date(2026, 11, 21), new Date(2026, 11, 27)), en.sumRange(new Date(2026, 10, 30), new Date(2026, 11, 6)),
    ru.sumRange(new Date(2026, 11, 21), new Date(2026, 11, 27))].map(x => x.replace(/\s+/g, " ").replace(/[\u2012-\u2015]/g, "–"));  // #775: the dash is ICU's (macOS's says —)
  if (rg[0] !== "December 21 – 27" || rg[1] !== "November 30 – December 6" || rg[2] !== "21–27 декабря") fail("sumRange (SUM-5): " + rg.join(" | "));
  const dy = en.sumBounds("day", new Date(2026, 9, 25, 15));
  if (dy.length !== 2 || (dy[1] - dy[0]) / 3600e3 !== 25) fail("sumBounds day (SUM-5): a day with the clock back is 25 h");
  process.env.TZ = tz; if (tz === undefined) delete process.env.TZ;
  // SUM-4: hours, never days; the page's language
  const durs = [null, 0, 20, 60, 45 * 60, 90 * 60, 82 * 3600].map(en.sumDur).join("|"), rdur = ru.sumDur(90 * 60);
  if (durs !== "—|0 min|<1 min|1 min|45 min|1.5 h|82 h" || rdur !== "1,5 ч") fail("sumDur (SUM-4, #840): " + durs + " " + rdur);
  // SUM-2: leverage, parallel over the steps an agent worked (#567), the peak, the server's median response over the
  // period (#794: a day's own median is not it), on their own,
  // the wait share inside my workdays; a day with no prompt of mine counts (#567); the two hours waited most
  const b = Array.from({length: 144}, () => [0, 0, 0]); for (let j = 60; j < 66; j++) b[j][1] = 2;
  const days = [{agent: 7200, you: 3600, wait: 600, alone: 1800, in_day: 3000, waited: 300, busy: 3600, w0: 0, w1: 3300, peak: 2, resp: 3600, buckets: b, start: 0},
    {agent: 3600, you: 0, wait: 0, alone: 3600, in_day: 0, waited: 0, busy: 1800, w0: null, w1: null, peak: 2, resp: null, buckets: Array.from({length: 144}, () => [0, 0, 0]), start: 86400}];
  // #863: the period's numbers are the server's (summary.totals): the page counts none of them, only words them; the
  // lever with no prompt of mine is a dash, never "×0"
  if (/function sumTotals|function sumWorst|reduce\(\(s, d\) => s \+ \(d\[k\]/.test(js)) fail("summary.js (SUM-2, #863): the page counts the period's totals; they are the server's");
  if (en.sumLever(null) !== "—" || en.sumLever(3) !== "×3.0") fail("sumLever (SUM-2, #863): " + en.sumLever(null) + " " + en.sumLever(3));
  // SUM-2: 8..23, wider when there was work earlier
  const early = Array.from({length: 144}, () => [0, 0, 0]); early[30][0] = 1;
  if (en.sumHours(days).join() !== "8,23" || en.sumHours([{buckets: early}]).join() !== "5,23") fail("sumHours (SUM-2)");
  // SUM-2: a vertical scale in whole agents, one for the page: at least 2; a day labels each agent up to 4, a week 2 marks
  const peak = v => [{buckets: Array.from({length: 144}, (_, j) => [j === 60 ? v : 0, 0, 0])}];
  const sc = (v, big) => { const x = en.sumScale(peak(v), [8, 23], big); return x.max + ":" + x.levels.join("/"); };
  const scales = [sc(0.5, true), sc(3.3, true), sc(3.3, false), sc(7.2, true)].join(" ");
  if (scales !== "2:1/2 4:1/2/3/4 4:2/4 8:2/4/6/8") fail("sumScale (SUM-2): " + scales);
}
// Every UI text starts with a capital letter: a menu item, a button, a label, a tooltip, a hint, a message, in every
// language. Only a fragment glued to other text on its line stays lower case (after "·", a number or a key, inside a
// request the server builds); those are listed here, and a text that starts with a command keeps its case.
{
  const FRAGMENTS = new Set([
    // SUM-2 (#787): inside the Summary's lede
    "sumParOne", "sumParAbout", "sumParAvg",
    // #522: after "↔ " on a leaf, and after a mark in the map's key
    "mapShares", "mapKey_ask", "mapKey_share", "mapKey_red", "mapKey_term", "mapKey_groups",
    // CARD-27, CARD-28 (#516): after " · " in a map line's tip, and after a build's name
    "mapWhy_byHand", "mapWhy_itsWork", "mapWhy_itsBranch", "mapWhy_branchPr", "mapWhy_made", "mapWhy_named", "mapBuildRun", "mapBuildFail", "mapBuildOk",
    "checkNow", "checkNever", "checkFailed",
    // SUM-4 (#561): after a number ("2,3 peak 3"), after " · " in a task's line, under a duration
    "sumPeak", "sumSessions", "sumWaited", "sumAgentTime", "sumShare",
    // PR-10: after "Then: " in a pull request's reasons
    "r_waiting_then",
    // S-19: after a session's name in the switch-on bar
    "powerOnWaiting", "powerOnGone", "powerOnApp", "powerOnUnknown", "powerOnErr", "powerOnFailed",
    // RAD-19: after a source's name in the ↻'s tip
  "plFiles", "plError", "wsExNoBranch",
  "ago", "appNeeds", "builds", "byDefault", "calAnswer", "calNow", "calOrg", "ccCtxCheck", "ccCtxErr", "ccCtxField",
  "ccCtxItem", "ccCtxTab", "ccFixCheck", "ccFixErr", "cmHasOwn", "cmMention", "cmOwnPr", "cmOwnTask", "d", "errors",
  "ev_approved", "ev_approved_me", "ev_category", "ev_changes", "ev_changes_me", "ev_ci_failed", "ev_ci_success", "ev_comments", "ev_commits",
  "ev_conflict", "fWorkEnd", "failed", "forkTip", "goneDefault", "goneOnBranch", "h", "justNow", "min", "mrMore",
  "nameTip", "onbAsk", "plIdle", "plLive", "prompts", "ruleAsk_fyi", "ruleAsk_hide", "ruleAsk_me", "ruleCtx",
  "running", "s", "s_changes", "s_ci_failed", "s_conflict", "s_summary", "s_tasks", "s_threads", "s_replied_ok", "s_then_merge", "shownAbove",
  "smHandover", "smQuiet", "src_component", "src_pr", "src_prefix", "src_session", "sxColorOff", "sxColorOn",
  "tshowBoard", "whereAdds", "whereBusy", "whereDetached", "wherePlaceHas", "whyAsk", "whyCtx", "wsExBranch",
  "wsExIn", "wsExRepo"
  ]);
  const bad = [];
  for (const l of langs) for (const [k, v] of Object.entries(I18N[l])) {
    const c = (v || "").charAt(0);
    if (FRAGMENTS.has(k) || !/\p{L}/u.test(c) || c === c.toUpperCase() || /^\p{Ll}\p{Lu}/u.test(v) || /^(git|gh|teamcity|claude|curl)\b/.test(v)) continue;
    bad.push(`${l}.${k} = ${v.slice(0, 40)}`);
  }
  if (bad.length) fail("UI texts start lower case (capitalize, or list a glued fragment in FRAGMENTS):\n  " + bad.join("\n  "));
}
// SEC-4, #217: the model check's consent asks one short question; what is sent is behind its link
for (const lang of langs) {
  const words = (I18N[lang].csAsk || "").split(/\s+/).filter(Boolean).length;
  if (words > 25) fail(`the consent question (csAsk) in ${lang} has ${words} words: at most 25, the details go in csWhat`);
  if (!I18N[lang].csMore || !/800/.test(I18N[lang].csWhat || "")) fail(`the consent's details (csMore, csWhat with what is sent) missing in ${lang}`);
}
{
  const cb = fnSrc("board.js", "consentBanner");
  if (!/cs-what[^\n]*hidden: true/.test(cb) || /el\("span", \{[^}]*text: t\("csWhat"\)/.test(cb)) fail("the consent strip shows its details at once: they go behind the csMore link (#217)");
}
// AG-5 (#269): a text names its agent through {A} (new work), {C} (setup sessions), {H} (the helper model) or {S} (a
// session's own); a bare "Claude" only in a text about Claude itself
{
  const ABOUT_CLAUDE = new Set(["h_textTo", "ttOrg", "ttOther", "ttNoAccount", "ttSignedIn",  // SRC-12: the Claude account's organization
    "pw_wait", "pw_app", "powerOnApp", "agName_claude", "inAppTip", "askInApp", "askInAppNoCopy",
    "propsInApp", "openingApp", "openApp", "o_app", "appNeedsTip", "h_autostart", "askQueuedApp", "updNewer",
    "sxAsClaude", "st_login", "opStep_closing", "versionTip", "loadingHistory", "h_helper", "handoffWriting", "closeNoteMaking", "fClaudeOn", "h_claudeOn"]);  // #444: Claude's own switch  // h_helper names both agents; hand-offs and close notes are Claude's sessions' only (CX-13)
  const bad = [];
  for (const [l, d] of Object.entries(I18N))
    for (const [k, v] of Object.entries(d))
      if (typeof v === "string" && /Claude/.test(v) && !ABOUT_CLAUDE.has(k)) bad.push(`${l}.${k}`);
  const cards = fs.readFileSync(path.join(STATIC, "js", "sessions.js"), "utf8");
  if (/textBlock\("Claude"/.test(cards)) bad.push("sessions.js: a card's \"Claude\" block");
  if (bad.length) fail("a text names Claude where it means an agent: use {A}, {C}, {H} or {S} (AG-5): " + bad.slice(0, 8).join(", "));
}
{  // CX-9 (#306): Codex's app is the ChatGPT app (Codex lives inside it); "the Codex app" is gone
  const OLD = /Codex app|приложени[а-я]* Codex|aplikasi Codex|εφαρμογ[ήής]+ Codex/i, bad = [];
  for (const [l, d] of Object.entries(I18N))
    for (const [k, v] of Object.entries(d))
      if (typeof v === "string" && OLD.test(v)) bad.push(`${l}.${k}`);
  if (bad.length) fail("a text calls Codex's app the Codex app; it is the ChatGPT app (#306): " + bad.slice(0, 8).join(", "));
}
// #264: replaceChildren, unlike el(), puts a null or false child on the page as the text "null" / "false": an
// optional child goes in by spreading an array (...(x ? [el(...)] : []))
{
  const bad = [];
  for (const f of fs.readdirSync(path.join(STATIC, "js")).filter(f => f.endsWith(".js"))) {
    const src = fs.readFileSync(path.join(STATIC, "js", f), "utf8");
    for (let i = src.indexOf(".replaceChildren("); i >= 0; i = src.indexOf(".replaceChildren(", i + 1)) {
      let d = 0, j = i + 16, depth = 0, cur = "";
      const args = [];
      for (; j < src.length; j++) { if (src[j] === "(") d++; else if (src[j] === ")" && --d === 0) break; }
      for (const ch of src.slice(i + 17, j)) {
        if ("([{".includes(ch)) depth++;
        if (")]}".includes(ch)) depth--;
        if (ch === "," && depth === 0) { args.push(cur); cur = ""; } else cur += ch;
      }
      args.push(cur);
      if (args.some(x => !x.trim().startsWith("...") && /:\s*(null|false|undefined)\s*$/.test(x.trim())))
        bad.push(`${f}:${src.slice(0, i).split("\n").length}`);
    }
  }
  if (bad.length) fail("replaceChildren gets a child that may be null (it shows as \"null\"): spread an array instead (#264):\n  " + bad.join("\n  "));
}
// RAD-1: each group of the Radar is named by the action it waits for: a verb, in every language
{
  const ib = fs.readFileSync(path.join(STATIC, "js", "inbox.js"), "utf8");
  const acts = (ib.match(/const RS_ACTIONS = (\[[^\]]*\])/) || [])[1];
  const of = lang => ["answer", "review", "mypr", "message", "meeting", "build", "build_decide"].map(a => I18N[lang]["rsAct_" + a]).join("|");
  if (acts !== '["answer", "review", "mypr", "message", "meeting", "build"]' || of("ru") !== "Ответить|Проверить|Доделать|Прочитать|Встретиться|Починить|Решить"
      || of("en") !== "Answer|Review|Finish|Read|Attend|Fix|Decide") fail("RAD-1: the Radar's groups are not named by their verbs: " + of("ru") + " / " + of("en"));
}
// PANE-7 (#483): two views, the Board and the Map; a view an older board kept in this browser (the list, the cards in
// any size, fill the screen) opens as the Board
{
  const head = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).find(x => x.includes("mc.view"));
  if (!head) fail("PANE-7: the stored view is not read before the page draws");
  const viewOf = stored => { const de = {dataset: {}}, ls = {getItem: k => k === "mc.view" ? stored : null};
    new Function("localStorage", "document", head)(ls, {documentElement: de}); return de.dataset.view; };
  const got = [null, "board", "map", "list", "big", "small", "huge", "fit", "mosaic", "junk"].map(viewOf).join();
  if (got !== "board,board,map,board,board,board,board,board,board,board") fail("PANE-7: the stored view: " + got);
  const keys = (fs.readFileSync(path.join(STATIC, "js", "dialogs.js"), "utf8").match(/pickView\((\[[^\]]*\])\[\+ev\.key - 1\]\)/) || [])[1];
  if (keys !== '["board", "map"]') fail("PANE-7: the keys 1, 2 are the Board and the Map: " + keys);
  const sw = [...html.matchAll(/<button id="v\w+" data-view="(\w+)"/g)].map(m => m[1]).join();
  if (sw !== "board,map") fail("PANE-7: the switch holds the Board and the Map: " + sw);
}

// #529 (UI-6): an icon is drawn (ICONS), never a font glyph, which comes out tiny, blurred or as another sign in some
// themes' fonts. Words may still name a sign (a tooltip's "⋯: the menu"); a label that starts with one shows it drawn
{
  const GLYPH = /[▸▾▲▼◆⇄⎇⟳✓✗↗✕⋯✉◎⧉✎⚠⧗⚙✍✦↩⇢◐ⓘ⏱]/;
  const KEEP = [/"p:⎇"|"⎇" \+/, /^const LEAD_ICON = /];  // the map's own keys of a branch; the signs a label may start with
  const bad = [];
  for (const f of files.filter(f => f !== "i18n.js")) {
    fs.readFileSync(path.join(STATIC, "js", f), "utf8").split(/\r?\n/).forEach((line, i) => {
      const code = line.replace(/\/\/.*$/, "").replace(/\/\*.*?\*\//g, "");
      if (GLYPH.test(code) && !KEEP.some(k => k.test(code))) bad.push(`${f}:${i + 1}`);
    });
  }
  html.split(/\r?\n/).forEach((line, i) => { if (GLYPH.test(line.replace(/<!--.*?-->/g, ""))) bad.push(`index.html:${i + 1}`); });
  const css = fs.readFileSync(path.join(STATIC, "css", "board.css"), "utf8");
  for (const m of css.matchAll(/content:\s*"([^"]*)"/g)) if (GLYPH.test(m[1])) bad.push("board.css content " + m[1]);
  if (bad.length) fail("PANE-16 (#529): a glyph drawn as text, not an icon: " + bad.join(", "));
  const util = fs.readFileSync(path.join(STATIC, "js", "util.js"), "utf8");
  for (const n of ["task", "pr", "branch", "run", "ok", "x", "open", "dots", "mail", "copy", "pencil", "note", "queue", "gear", "spark", "undo", "handover", "swap", "triU", "triD"])
    if (!new RegExp("^ICONS\\." + n + " = `<svg", "m").test(util)) fail("PANE-16 (#529): no drawn icon " + n);
  // the active state: a ring and, apart from it, a half disc (filled whole, it read as a dot)
  const act = (util.match(/^ICONS\.activeOnly = `(.*)`;/m) || [])[1] || "";
  if (!/<circle[^>]*r="9"[^>]*fill="none"/.test(act) || !/<path d="M12 6\.5a5\.5 5\.5 0 0 1 0 11z" fill="currentColor"/.test(act))
    fail("PANE-16 (#529): the active icon is a ring with a half disc inside it");
  // a label's leading sign is drawn: "✦ Ask" is the spark icon and " Ask"
  const LEAD = new Function(util.match(/^const LEAD_ICON = .*$/m)[0] + " return LEAD_ICON;")();
  if (LEAD["✦"] !== "spark" || LEAD["✓"] !== "ok" || LEAD["↩"] !== "undo" || !/LEAD_ICON\[String\(v\)\[0\]\]; if \(g && String\(v\)\[1\] === " "/.test(util))
    fail("PANE-16 (#529): a label's leading sign is drawn");
}

// PANE-18 (#586): every dialog has a name; one focus ring; less motion stops all of it
{
  const js = files.map(f => fs.readFileSync(path.join(STATIC, "js", f), "utf8")).join("\n"), css = fs.readFileSync(path.join(STATIC, "css", "board.css"), "utf8");
  const ids = new Set([...html.matchAll(/\bid="([^"]+)"/g), ...js.matchAll(/\bid: "([^"]+)"/g)].map(m => m[1]));
  const dialogs = [...html.matchAll(/<dialog\b[^>]*>/g)].map(m => m[0]).concat([...js.matchAll(/el\("dialog", \{[^}]*\}/g)].map(m => m[0]));
  const unnamed = dialogs.filter(d => { const m = d.match(/aria-labelledby"?[=:] ?"([^"]+)"/); return !m || !ids.has(m[1]); });
  if (dialogs.length < 14 || unnamed.length) fail("PANE-18 (#586): a dialog without a name: " + unnamed.join(" | "));
  if (!/@media \(prefers-reduced-motion: reduce\) \{\s*\*, \*::before, \*::after \{ animation: none !important; transition: none !important; scroll-behavior: auto !important; \}/.test(css))
    fail("PANE-18 (#586): less motion stops every animation and transition");
  if (!/:root body :is\(button, a\[href\], summary, \[tabindex\], input, textarea, select\):focus-visible \{\s*outline: 2px solid var\(--busy\)/.test(css))
    fail("PANE-18 (#586): one focus ring for every control");
  if (/(?<!\():focus-visible[^{]*\{[^}]*outline: none/.test(css))  // :not(:focus-visible) only hides a mouse focus
    fail("PANE-18 (#586): a focus hidden");
  if (!/@media \(hover: none\) \{\s*\.card \.card-dots, \.rs-row \.rs-dots \{ opacity: 1; \}/.test(css)) fail("PANE-18 (#586): a row's ⋯ on a touch screen");
}
// PANE-19 (#587): Settings' forms follow the form's width, the map's tools strip its own, the calendar its own
{
  const css = fs.readFileSync(path.join(STATIC, "css", "board.css"), "utf8");
  for (const [name, re] of [["settings", /\.sbody \{ container: settings \/ inline-size;/], ["map", /\.map-wrap \{ container: map \/ inline-size;/],
      ["calendar", /\.dwrap \{ container: calendar \/ inline-size;/], ["form", /@container settings \(max-width: 540px\) \{[^}]*\.sform \{ grid-template-columns: minmax\(0, 1fr\); \}/],
      ["tools", /@container map \(max-width: 740px\) \{\s*\.map \{ --map-tools: 82px; \}/]])
    if (!re.test(css)) fail("PANE-19 (#587): " + name);
}

// ARCH-7, M-0a (#602): a session's state becomes words and signs in stateOf only; the views (Board row, map, card) call it
{
  const sess = fs.readFileSync(path.join(STATIC, "js", "sessions.js"), "utf8"), map = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const body = sess.slice(sess.indexOf("function stateOf("), sess.indexOf("\n}\n", sess.indexOf("function stateOf(")));
  const rest = sess.replace(body, "") + map;
  for (const w of ['"act_offer"', '"act_waits_on"', '"act_waits_for"', '"act_done"', "offerOf(s)", "labelText(s.label)"])
    if (rest.includes(w)) fail("#602: " + w + " outside stateOf: one state for every view (M-0a)");
}

// M-0a (#616): a branch is a status: the Board's lane is the session's lane, the word comes from it alone
{
  const sj = fs.readFileSync(path.join(__dirname, "..", "static", "js", "sessions.js"), "utf8"),
    bj = fs.readFileSync(path.join(__dirname, "..", "static", "js", "board.js"), "utf8");
  if (!/const boardLane = s => s\.lane;/.test(bj)) fail("M-0a (#616): the Board's filter and counts group by the session's lane, as the map's branches do");
  const mj = fs.readFileSync(path.join(STATIC, "js", "state", "session.js"), "utf8");  // G61: Session.state decides, stateOf words it
  const at = mj.indexOf("function stateOf"), so = mj.slice(at, mj.indexOf("\n}\n", at)), vw = sj.slice(sj.indexOf("function stateOf"), sj.indexOf("\n}\n", sj.indexOf("function stateOf")));
  if (!/word: STATE_WORD\[lane\]/.test(so) || !/word = t\(m\.word\)/.test(vw) || /s\.activity|label\.snoozed \?|offer \?/.test(so.replace(/offer \? \{text: offer\}|offer \? \["bulb"|offer \? "offer"/g, "")))
    fail("M-0a (#616): stateOf's word is the status's word (STATE_WORD), never an offer, an activity or a qualifier");
}

// ARCH-7, M-0d (#626): a row's open word comes from Objects.of (the model's type), never from the row's own fields
{
  for (const f of files) {
    const src = fs.readFileSync(path.join(STATIC, "js", f), "utf8");
    if (/"rsOpen(Pr|Issue|Item|Mail|Teams)"/.test(src) || /it\.key \? "rsOpenIssue"/.test(src)) fail("M-0d (#626): " + f + " picks an open word itself; Objects.of does");
  }
}

{  // M-0e (#627 B, C): whether an object waits for me is waitsForMe (the server's needs_me), in every view
  const js = ["board.js", "inbox.js", "map.js", "util.js", "chips.js", "sessions.js", "summary.js", "search.js", "query.js"].map(f => [f, fs.readFileSync(path.join(STATIC, "js", f), "utf8")]);
  for (const [f, src] of js) for (const w of ["urgent: pr.category", "urgent: m.group", "urgent: !!it.urgent", "live.role === \"reviewer\" || live.category", "me: true, question", "p.kind === \"msg\") return \"me\""])
    if (src.includes(w)) fail("M-0e (#627 C): " + f + " decides itself whether an object waits for me: " + w);
  for (const [f, src] of js) if (f !== "util.js" && /[.!]needs_me\b/.test(src.replace(/\/\/[^\n]*/g, ""))) fail("M-0e (#627 C): " + f + " reads needs_me itself; ask waitsForMe");
  if (!/renderRecaps\(d\.recaps \|\| \[\], Object\.values\(lanes\)\.flat\(\)\)/.test(js.find(x => x[0] === "board.js")[1])) fail("M-0e (#627 B): Recaps get the raw sessions, not the lanes every view has");
}
{  // M-0f (#627 D, E): one since per session, one age format, in every view
  const {sinceOf} = {sinceOf: Session.since};
  const iso = sec => new Date(sec * 1000).toISOString(), e = last => ({id: "x", last_text_ts: iso(last)});
  const got = [sinceOf({lane: "busy", status_since: 100, entry: e(500)}), sinceOf({lane: "me", status_since: 100, entry: e(500)}),
    sinceOf({lane: "me", status_since: 100, label: {code: "pr_waits"}, entry: e(500)}), sinceOf({lane: "done", status_since: 900, entry: e(500)})];
  if (got.join() !== "100,500,100,900") fail("M-0f (#627 D): since " + got.join());
  const js = ["board.js", "inbox.js", "map.js", "sessions.js", "chips.js", "summary.js", "search.js", "query.js"].map(f => [f, fs.readFileSync(path.join(STATIC, "js", f), "utf8")]);
  for (const [f, src] of js) for (const w of ["Math.max(s.status_since", "now - (s.status_since", "Math.round(s / 3600)", "function mapSince("])
    if (src.includes(w)) fail("M-0f (#627 D, E): " + f + " decides a since or an age itself: " + w);
  if (!fnSrc("inbox.js", "rsAge").includes("ago(")) fail("M-0f (#627 E): the Radar's age is not the one format");
}
{  // M-0g (#627 F): one answer whether a recap is current, in Your turn, the card, Recaps and the Radar's menu
  const {recapFresh} = {recapFresh: Session.recapFresh};
  const iso = sec => new Date(sec * 1000).toISOString(), s = (lane, text, prompt) => ({lane, entry: {last_text_ts: iso(text), last_prompt_ts: prompt ? iso(prompt) : null}});
  const got = [recapFresh(s("me", 100), {at: 103}), recapFresh(s("me", 100), {at: 90}), recapFresh(s("busy", 100), {at: 200}),
    recapFresh(s("me", 100), {at: 300, cutoff: iso(90)}), recapFresh(s("me", 100), {at: 300, cutoff: iso(100)}), recapFresh(s("me", 100, 150), {at: 120}),
    recapFresh(null, {at: 1}), recapFresh(s("me", 100), null)];
  if (got.join() !== "true,false,false,false,true,false,false,false") fail("M-0g (#627 F): recap freshness " + got.join());
  const js = ["board.js", "inbox.js", "sessions.js", "chips.js", "map.js", "search.js", "query.js"].map(f => [f, fs.readFileSync(path.join(STATIC, "js", f), "utf8")]);
  for (const [f, src] of js) for (const w of ["tsSec(rc.cutoff) >=", "> rc.at + 5", "<= x.at + 1", "(RECAPS.get(by.entry.id) || {}).next"])
    if (src.includes(w)) fail("M-0g (#627 F): " + f + " decides itself whether a recap is current: " + w);
}
{  // M-0h (#627 G): why a session waits for me is worded once (meWhy), in Your turn, the Board and the map
  const turn = fnSrc("board.js", "renderTurn"), ask = fnSrc("board.js", "waitAsk");
  if (turn.includes("labelText(") || !turn.includes("meWhy(s.label)")) fail("M-0h (#627 G): Your turn words why with its own keys, not meWhy");
  if (ask.includes("nowPermission")) fail("M-0h (#627 G): Your turn words a permission its own way, not meWhy");
}
{  // M-0i (#627 H): a pull request's one name, in every view; GitLab's "!" kept
  const prName = new Function(fnSrc("util.js", "prRef") + fnSrc("util.js", "prLabel") + fnSrc("util.js", "prName") + "; return prName;")();
  const got = [prName({repo: "api", id: 12, src: "GL"}), prName({repo: "api", id: 12, src: "GL"}, true), prName("https://github.com/o/web/pull/7"),
    prName("https://github.com/o/web/pull/7", true), prName("https://gl.example/g/api/-/merge_requests/3", true), prName("api!12", true),
    prName({label: "web#9", ref: "https://x/y"}, true), prName({ref: "https://bb.example/projects/P/repos/core/pull-requests/41"})];
  if (got.join("|") !== "api!12|!12|web#7|#7|!3|!12|#9|core#41") fail("M-0i (#627 H): names " + got.join("|"));
  const js = ["board.js", "inbox.js", "map.js", "util.js", "chips.js", "sessions.js", "summary.js", "search.js", "dialogs.js", "query.js"].map(f => [f, fs.readFileSync(path.join(STATIC, "js", f), "utf8")]);
  for (const [f, src] of js) for (const w of ['"#" + ((', '"#" + o.key.split', ".label || prLabel(", 'o.ref.replace(/^https?:', '(pr.src === "GL" ? "!" : "#") + pr.id'])
    if (src.replace(fnSrc("util.js", "prName"), "").replace(fnSrc("util.js", "prRef"), "").includes(w)) fail("M-0i (#627 H): " + f + " names a pull request itself: " + w);
}
{  // M-0j (#627 K): a build's state is one answer: run, ok or fail, for a chain's record and the CI layer's words
  const {buildState, buildsState} = new Function(BUILD_SRC + "; return {buildState, buildsState};")();
  const got = [{state: "running"}, {state: "queued"}, {state: "finished", status: "SUCCESS"}, {state: "finished", status: "FAILURE"}, {state: "passed"},
    {state: "failed"}, {state: "canceled"}, {}].map(buildState);
  if (got.join() !== "run,run,ok,fail,ok,fail,fail,run") fail("M-0j (#627 K): build states " + got.join());
  if ([buildsState([{state: "passed"}, {state: "running"}]), buildsState([{state: "passed"}, {state: "failed"}]), buildsState([{state: "passed"}])].join() !== "run,fail,ok")
    fail("M-0j (#627 K): several builds");
  for (const f of ["util.js", "chips.js", "map.js", "sessions.js", "board.js"]) {
    const src = fs.readFileSync(path.join(STATIC, "js", f), "utf8").replace(fnSrc("util.js", "buildState"), "");
    for (const w of ['state !== "finished"', 'state === "finished"', 'status !== "SUCCESS"', 'status === "SUCCESS"'])
      if (src.includes(w)) fail("M-0j (#627 K): " + f + " decides a build's state itself: " + w);
  }
}
{  // M-0k (#627 L): working is the session's lane (the server's one answer), never the process's raw status
  for (const f of ["board.js", "inbox.js", "map.js", "sessions.js", "search.js", "dialogs.js", "summary.js", "util.js", "chips.js", "query.js"])
    if (/\.status [!=]== "busy"/.test(fs.readFileSync(path.join(STATIC, "js", f), "utf8"))) fail("M-0k (#627 L): " + f + " reads working from the raw status, not the lane");
}
{  // M-0l (#627 N): what can be done with a session is its agent's caps (AG-3), never a guess from the agent's name
  const src = fs.readFileSync(path.join(STATIC, "js", "search.js"), "utf8");
  if (/caps[^\n]*:\s*row\.agent === "claude"/.test(src) || !src.includes('(row.caps || []).includes("resume")')) fail("M-0l (#627 N): Search guesses Resume from the agent");
}
{  // M-0m (#627 I): a tree's node as every view shows it: icon, label, where it opens
  const nodeOf = new Function("const keyUrl = k => 'https://j/' + k, tcLabel = u => u.split('/').pop();" + fnSrc("util.js", "prRef") + fnSrc("util.js", "prLabel") + fnSrc("util.js", "prName") + fnSrc("util.js", "nodeOf") + "; return nodeOf;")();
  const got = [nodeOf({kind: "task", ref: "ABC-1"}), nodeOf({kind: "task", ref: "x", keyless: true, url: "https://b"}), nodeOf({kind: "branch", ref: "feat/a"}),
    nodeOf({kind: "pr", ref: "https://gl.example/g/api/-/merge_requests/3"}, true), nodeOf({kind: "mail", label: "Ann", web: "https://m"}), nodeOf({kind: "chain", ref: "https://tc/b/7"})]
    .map(o => [o.icon, o.label, o.url].join(",")).join("|");
  if (got !== "task,ABC-1,https://j/ABC-1|task,x,https://b|branch,feat/a,|pr,!3,https://gl.example/g/api/-/merge_requests/3|mail,Ann,https://m|,TC 7,") fail("M-0m (#627 I): nodes " + got);
  for (const f of ["util.js", "chips.js", "map.js"]) {
    const src = fs.readFileSync(path.join(STATIC, "js", f), "utf8");
    for (const w of ['gi(r.kind === "task" ? "task"', 'r.kind === "task" ? (r.keyless', 'o.kind === "branch" ? o.node.ref : prName(', '[gi("task"), " " + n.ref] : n.kind === "pr"'])
      if (src.includes(w)) fail("M-0m (#627 I): " + f + " decides a node's look itself: " + w);
  }
}
{  // ARCH-7, M-0o (#627 M): what can be done with an object (an issue session, Fix it, Reply) is objectOf's, in every view
  const objectOf = Objects.of;
  const a = o => { const x = objectOf(o); return [x.issue, x.fix, x.reply].map(Number).join(""); };
  const got = [a({type: "issue", src: "jira", key: "ABC-1"}), a({type: "issue", src: "github", key: "o/r#1"}), a({type: "issue", key: "ABC-2"}),
    a({type: "build", state: "failed"}), a({type: "build", state: "canceled"}), a({type: "chat", src: "teams", to: {chat: "1"}}), a({type: "chat", src: "slack", to: {chat: "1"}}),
    a({type: "chat", src: "teams"})].join(",");
  if (got !== "100,000,100,010,000,001,000,000") fail("M-0o (#627 M): actions " + got);
  for (const f of ["inbox.js", "map.js", "dialogs.js", "board.js"]) {
    const src = fs.readFileSync(path.join(STATIC, "js", f), "utf8");
    for (const w of ['name === "builds" && it.state', 'name !== "teams"', 'name === "teams" && it.to', 'it.src === "jira"', '(task.src || "jira") === "jira"', 'x.state === "failed" && x.url'])
      if (src.includes(w)) fail("M-0o (#627 M): " + f + " decides what can be done itself: " + w);
  }
}
{  // AG-3 (#627): Hand over is offered by the session's caps, and a message's mark on the map by its type, never by a name
  const s = fnSrc("sessions.js", "resumeOrHand");
  if (!s.includes('.includes("handover")') || /agent/.test(s)) fail("AG-3 (#627): resumeOrHand offers Hand over by caps, not by the agent");
  if (/p\.feed === "(teams|mail)"/.test(fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8"))) fail("M-0d (#627): the map's message mark comes from Objects.of's type");
}
{  // CARD-22 (#650): a session's leaf on the map does what its card does: a click goes, ⋯ opens the card's own menu
  const src = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8"), at = src.indexOf("class: `mn ms lane-"), leaf = at < 0 ? "" : src.slice(at, src.indexOf("for (const o of m.objs)", at));
  if (!leaf || !/onclick: ev => \{[^}]*goTo\(s\)/.test(leaf) || !leaf.includes("cardMenu(s, atPointer(ev))") || !leaf.includes('dotsBtn("mn-dots", b => cardMenu(s, b))') || /onclick: ev => \{ ev\.stopPropagation\(\); mapSetFocus\(k\); \}, onkeydown/.test(leaf))
    fail("CARD-22 (#650): the map's session leaf goes on a click and opens the card's menu, as on the Board");
}
{  // #594: a Radar row with no time does not freeze the page: each row's day is counted once, at most a year back
  const ib = fs.readFileSync(path.join(STATIC, "js", "inbox.js"), "utf8");
  const F = new Function("t", "el", "rsRow", "const LANG = 'en';" + (ib.match(/^const RS_DAYS = .*$/m) || [""])[0] + "\n" + fnSrc("inbox.js", "rsDayStart") + fnSrc("inbox.js", "rsDay") + fnSrc("inbox.js", "rsStrip") + "; return rsStrip;")(
    (k, ...a) => k + (a.length ? "(" + a.join(",") + ")" : ""), (tag, o, ...kids) => ({tag, text: (o && o.text) || (kids[0] && kids[0].text) || ""}), o => ({tag: "row", text: o.title}));
  const now = Date.now() / 1000, t0 = Date.now();
  const rows = [{title: "fresh", at: now - 60}, {title: "days ago", at: now - 3 * 86400}, {title: "no time"}, {title: "zero", at: 0}, {title: "very old", at: now - 5000 * 86400}];
  const out = F(rows, now).map(x => x.text), ms = Date.now() - t0;
  if (ms > 500 || out.at(-3) !== "rsNoTime" || !out.slice(-2).every(x => x === "no time" || x === "zero") || !out.includes("very old"))
    fail("#594: the Radar's days with a row that has no time: " + ms + " ms, " + JSON.stringify(out));
}
{  // #653: one session menu for the map and the Board: no branch by the view; no name pinned in the browser; one ⋯
  const cm = fnSrc("sessions.js", "cardMenu"), wh = fnSrc("sessions.js", "whereItems");
  if (/\bVIEW\b/.test(cm)) fail("#653: cardMenu branches by the view (only whereItems may)");
  const [onMap, onBoard] = wh.split(/\n\s*return \[\[t\("cmOnMap"/);  // the map's items, then the Board's
  if (!onBoard || /cmOnMap/.test(onMap) || /cmOnBoard/.test(onBoard)) fail("#653: a view's menu offers to show the session in that same view");
  const all = ["util.js", "chips.js", "sessions.js", "board.js", "map.js", "inbox.js", "i18n.js"].map(f => fs.readFileSync(path.join(STATIC, "js", f), "utf8")).join("\n");
  for (const w of ["boardPin", "BoardPin", "pinBoardName", "cmEdit", "cmRenamePick"]) if (all.includes(w)) fail("#653: " + w + " is left in the page");
  for (const f of ["sessions.js", "map.js", "inbox.js"]) if (/class: "(icon )?(card|rs|mn-go mn)-dots/.test(fs.readFileSync(path.join(STATIC, "js", f), "utf8"))) fail("#653: " + f + " makes its own ⋯, not dotsBtn");
}
  {  // PANE-20 (#663): the day strip spans the workday and today's meetings, never a long event's next day
    const now = new Date(2026, 11, 29, 9, 17), at = (d, h, m = 0) => new Date(2026, 11, d, h, m);
    const ev = (s, e) => ({s, e}), sameDay = (a, b) => a.toDateString() === b.toDateString();
    const stripSpan = new Function("sameDay", "const STRIP_MEETING_MAX = 12 * 3600e3;\n" + fnSrc("inbox.js", "stripSpan") + "; return stripSpan;")(sameDay);
    const sp = stripSpan(now, ["09:00", "18:00"], [ev(at(29, 11), at(29, 11, 30)), ev(at(29, 23), at(30, 23)), ev(at(29, 19), at(29, 20))]);
    if (sp.from.getHours() !== 9 || sp.to.getHours() !== 20 || sp.to.getDate() !== 29) fail("#663: the day strip spans " + sp.from + " .. " + sp.to);
    if (sp.today.some(e => e.s.getHours() === 23)) fail("#663: an absence that starts tonight is drawn on today's strip");
    const late = stripSpan(now, ["09:00", "18:00"], [ev(at(29, 22), at(30, 2))]);
    if (late.to.getDate() !== 30 || late.to.getHours() !== 0) fail("#663: a meeting past midnight stretches the strip past it");
    const off = stripSpan(now, ["09:00", "18:00"], [ev(at(28, 22), at(30, 22))]);
    if (off.today.length !== 1 || off.to.getHours() !== 18) fail("#663: an absence over the day is drawn where it overlaps, stretching nothing");
  }
  {  // NOTE-2 (#672): only board.js shows a notification (notifyShow), on the Notifications module's plan
    for (const f of ["sessions.js", "chips.js", "map.js", "inbox.js", "summary.js", "dialogs.js"])
      if (/new Notification\(/.test(fs.readFileSync(path.join(STATIC, "js", f), "utf8"))) fail("NOTE-2: " + f + " notifies by itself; notifyTurn decides");
  }
// NOTE-4 (#703): a wait is claimed only under the lock every board tab shares
{
  const all = fs.readdirSync(path.join(STATIC, "js")).filter(f => f.endsWith(".js")).map(f => fs.readFileSync(path.join(STATIC, "js", f), "utf8")).join("\n");
  const calls = (all.match(/noteClaim\(/g) || []).length, locked = (all.match(/noteLocked\(\(\) => \{[^}]*noteClaim\(/g) || []).length;
  if (calls !== 2 || locked !== 1) fail("NOTE-4: noteClaim is called outside noteLocked (" + calls + " calls, " + locked + " locked)");
}
// ASG-6 (#693): the page keeps no hand-over marks of its own: a row's hand-over is the server's assignment
for (const f of fs.readdirSync(path.join(STATIC, "js")).filter(f => f.endsWith(".js"))) {
  const src = fs.readFileSync(path.join(STATIC, "js", f), "utf8");
  if (/\bRS_SENT\b|\brsSent\(|\bASK_WATCH\b|\baskWatch|setItem\("mc\.rsSent"/.test(src)) fail("ASG-6: " + f + " keeps hand-over marks of its own; the server's assignments say");
}
// ASG-21 (#721): the page's ES modules (static/js/state): each is loaded as a module, parses as one, and holds its state
// alone: the page's scripts reach it only through what it exports (its default, imported by name), never its maps or the server's
// list of what it holds
const MODS = path.join(STATIC, "js", "state");
const modules = fs.readdirSync(MODS).filter(f => f.endsWith(".js"));
for (const f of modules) parsesAsModule(path.join(MODS, f));
// ARCH-12: each module owns its subject: the name the page imports it by, the server's field it is handed (once, by
// `ingest`), and the names it once had in the page's scripts, which none of them may hold again. A new module gets a row here.
const MODULE = {
  "assignments.js": {name: "Assignments", snapshot: "assignments", ingest: "board.js", gone: ["ASSIGNED", "ASSIGN_MINE", "ASSIGN_FRESH", "assignPut"]},
  "notifications.js": {name: "Notifications", snapshot: null, ingest: null, gone: ["TURN_SEEN", "TURN_NOTES", "turnNews", "NOTE_FRESH"]},  // G56
  "objects.js": {name: "Objects", snapshot: null, ingest: null, gone: ["objectOf", "OBJ_OPEN"]},  // G61
  "session.js": {name: "Session", snapshot: null, ingest: null, gone: ["sesName", "sesParts", "sesTitle", "sesKey", "sinceOf", "recapFresh", "nowText", "offerOf"]},  // G61
  "radar.js": {name: "Radar", snapshot: "dismissed", ingest: "board.js", gone: ["PRS", "PR_BY_URL", "MAIL", "CAL", "FEEDS", "DISMISSED", "PENDING"]},  // G57
};
// a module's API goes on globalThis under its name in the page's tests (page_seam.mjs): its file name, capitalized, and
// never a name the language already has (state/object.js would have put its API over Object)
for (const f of modules) { const n = f[0].toUpperCase() + f.slice(1, -3);
  if (MODULE[f] && MODULE[f].name !== n) fail(`ARCH-12: static/js/state/${f} is imported as ${MODULE[f].name}; its name is its file's, ${n}`);
  if (n in globalThis) fail(`ARCH-12: static/js/state/${f} would be ${n}, a name the language already has`); }
for (const f of modules) if (!MODULE[f]) fail(`ARCH-12: static/js/state/${f} has no row in check_page's MODULE (its name, field, who hands it, old names)`);
const pages = Object.fromEntries(files.map(f => [f, fs.readFileSync(path.join(STATIC, "js", f), "utf8")]));
for (const [m, own] of Object.entries(MODULE)) {
  for (const [f, src] of Object.entries(pages)) {
    for (const g of own.gone) if (new RegExp("(^|[^\\w$.\"'-])" + g + "(?![\\w$-])").test(src)) fail(`ASG-21, ARCH-12: ${f} holds ${g}; the module ${m} does`);
    if (!own.snapshot) continue;  // a subject of the page's own, no field of the server
    const reads = (src.match(new RegExp("\\." + own.snapshot + "\\b", "g")) || []).length, allowed = f === own.ingest ? 1 : 0;
    if (reads !== allowed) fail(`ASG-21, ARCH-12: ${f} reads the server's ${own.snapshot} ${reads} time(s); only ${m} does (${own.ingest} hands it over once)`);
  }
}
// ARCH-10, ARCH-11: a module depends only on other modules (static imports of ./x.js), never on the page's scripts,
// and holds no DOM, no words, no network, no storage and no timers (its own clock is the caller's `now`, or Date.now())
const code = src => src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1").replace(/(["'`])(?:\\.|(?!\1)[^\\])*\1/g, '""');
for (const f of modules) {
  const raw = fs.readFileSync(path.join(MODS, f), "utf8"), src = code(raw);
  for (const m of raw.matchAll(/^\s*import\b[^;]*?from\s*["']([^"']+)["']/gm))
    if (!/^\.\/[\w-]+\.js$/.test(m[1]) || !modules.includes(m[1].slice(2))) fail(`ARCH-10: static/js/state/${f} imports ${m[1]}: only another module of static/js/state`);
  if (/\bimport\s*\(/.test(src)) fail(`ARCH-10: static/js/state/${f} imports at run time`);
  const ui = src.match(/\b(document|window|localStorage|sessionStorage|fetch|api|t|I18N|toast|setTimeout|setInterval|requestAnimationFrame|el|\$)\s*[(.\[]/);
  if (ui) fail(`ARCH-11: static/js/state/${f} uses ${ui[1]}: a module holds no DOM, words, network, storage or timers`);
  const mine = new Set([...src.matchAll(/\b(?:const|let|var|function)\s+([\w$]+)/g)].map(x => x[1]));  // its own names hide the scripts'
  for (const d of src.matchAll(/\b(?:const|let|var)\s*[\[{]([^\]}=]*)[\]}]\s*=/g)) for (const n of d[1].match(/[\w$]+/g) || []) mine.add(n);  // and its destructured ones
  for (const [cf, csrc] of Object.entries(pages)) for (const name of [...csrc.matchAll(/^(?:const|let|var|function|async function)\s+([\w$]+)/gm)].map(x => x[1]))
    if (name.length > 2 && !mine.has(name) && new RegExp("(^|[^\\w$.])" + name.replace("$", "\\$") + "\\b(?!\\s*:[^:])").test(src)) fail(`ARCH-10: static/js/state/${f} uses ${name} of ${cf}`);
}
// ARCH-14: index.html loads one script from a file, the entry module main.js (beside it only its inline scripts: the
// theme before the first paint, the token); main.js starts the page's scripts in this order, after every module ran
const ORDER = ["cfg.js", "commands.js", "page.js", "query.js", "i18n.js", "util.js", "chips.js", "sessions.js", "map.js", "inbox.js", "board.js", "settings.js", "dialogs.js", "search.js", "summary.js", "main.js"];
if ([...files].sort().join() !== [...ORDER].sort().join()) fail("ARCH-14: the page's scripts are " + files.join() + "; check_page's ORDER says " + ORDER.join());
{
  const tags = [...html.matchAll(/<script\b([^>]*)>/g)].map(m => m[1]);
  const loaded = tags.filter(a => /\bsrc=/.test(a));
  if (loaded.length !== 1 || !/^\s*type="module" src="\/js\/main\.js"\s*$/.test(loaded[0])) fail("ARCH-14: index.html loads " + JSON.stringify(loaded) + "; only the entry module /js/main.js");
  for (const a of tags) if (/\b(async|defer|nomodule)\b/.test(a)) fail("ARCH-14: a script loads async, deferred or nomodule: " + a);
}
{  // RAD-14, #745: a list's row is dismissed by one id from every view (the Radar's row, a card chip's menu): its id,
  // its version and the source's item, so the source hears it too
  const u = fs.readFileSync(path.join(STATIC, "js", "util.js"), "utf8");
  const fD = new Function((u.match(/^const fD = [^\n]*/m) || [""])[0] + "; return fD;")();
  const got = JSON.stringify(fD("lists", {kind: "jira", id: 7, sig: "s1", key: "ABC-1", title: "T"}));
  if (got !== JSON.stringify({did: "f:lists:7", dsig: "s1", attn: ["jira", 7, "ABC-1 T", "lists"]})) fail("RAD-14: a list row's dismiss " + got);
  if (!/\.\.\.fD\(name, it\)/.test(fnSrc("inbox.js", "ibFeed"))) fail("RAD-14: the Radar's list row is not dismissed by fD");
}
// ARCH-19 (#745, G61): the page's layers. cfg.js and commands.js import nothing, i18n.js only cfg.js, util.js only
// those (and the state modules, which import only each other): the base every view stands on imports no view, so it
// can be read and tested alone. The views stand in LAYERS, lowest first: a view imports only from those below it, and
// asks one above it through commands.js (UP.<verb>); so the page has no import cycle at all (#745 ended the last one).
{
  const BASE = {"cfg.js": [], "commands.js": [], "page.js": [], "query.js": ["util.js"], "i18n.js": ["cfg.js"], "util.js": ["cfg.js", "i18n.js"]};  // and the state modules (ARCH-10)
  const LAYERS = ["chips.js", "sessions.js", "inbox.js", "board.js", "dialogs.js", "map.js", "search.js", "settings.js", "summary.js"];
  const read = rel => fs.readFileSync(path.join(STATIC, "js", rel), "utf8");
  const importsOf = (rel, src) => [...src.matchAll(/^import\s[^;]*?\sfrom\s+"(\.[^"]+)";/gm)]
    .map(m => path.posix.normalize(path.posix.join(path.posix.dirname(rel), m[1])));
  const cycles = graph => {  // the strongly connected parts of more than one script (Tarjan)
    const idx = new Map(), low = new Map(), stack = [], on = new Set(), out = []; let n = 0;
    const visit = v => {
      idx.set(v, n); low.set(v, n++); stack.push(v); on.add(v);
      for (const w of graph[v] || []) {
        if (!idx.has(w)) { visit(w); low.set(v, Math.min(low.get(v), low.get(w))); }
        else if (on.has(w)) low.set(v, Math.min(low.get(v), idx.get(w)));
      }
      if (low.get(v) === idx.get(v)) { const c = []; let w; do { w = stack.pop(); on.delete(w); c.push(w); } while (w !== v); if (c.length > 1) out.push(c.sort()); }
    };
    for (const v of Object.keys(graph)) if (!idx.has(v)) visit(v);
    return out;
  };
  {  // the check itself: a cycle through three, a script on its own, a self-standing pair
    const got = cycles({a: ["b"], b: ["c"], c: ["a", "d"], d: [], e: ["f"], f: ["e"]}).map(c => c.join("")).sort().join();
    if (got !== "abc,ef") fail("ARCH-19: the cycle check finds " + got);
    if (importsOf("x/y.js", 'import {a} from "../z.js";\nimport B from "./w.js";\n// import {c} from "./no.js";').join() !== "z.js,x/w.js") fail("ARCH-19: imports read wrong");
  }
  const rels = [...files, ...fs.readdirSync(path.join(STATIC, "js", "state")).filter(f => f.endsWith(".js")).map(f => "state/" + f)];
  const graph = Object.fromEntries(rels.map(r => [r, importsOf(r, read(r))]));
  for (const [f, may] of Object.entries(BASE)) {
    const extra = graph[f].filter(x => !may.includes(x) && !x.startsWith("state/"));
    if (extra.length) fail(`ARCH-19: ${f} is the page's base and imports ${extra.join(", ")}; it may import only ${may.join(", ") || "nothing"}`);
  }
  const upward = [];
  for (const f of LAYERS) for (const m of read(f).matchAll(/^import\s*\{([^}]*)\}\s*from\s+"\.\/([\w.]+)";/gm))
    if (LAYERS.indexOf(m[2]) > LAYERS.indexOf(f)) for (const n of m[1].split(",").map(x => x.trim()).filter(Boolean)) upward.push(`${m[2].replace(".js", "")}.${n} <- ${f.replace(".js", "")}`);
  if (upward.length) fail("ARCH-19: a view imports from one above it: " + upward.join(", ") + "; ask through commands.js (UP), or move the name down");
  const found = cycles(graph);
  if (found.length) fail("ARCH-19: the page's scripts import in a cycle: [" + found.map(c => c.join(", ")).join("] [") + "]");
  const unplaced = files.filter(f => !LAYERS.includes(f) && !Object.keys(BASE).includes(f) && f !== "main.js");
  if (unplaced.length) fail("ARCH-19: " + unplaced.join(", ") + " stands in no layer: put it in BASE or LAYERS");
  {  // commands.js: one list of verbs, each wired once in main.js and asked somewhere; asked only by name
    const names = [...(read("commands.js").match(/const NAMES = Object\.freeze\(\[([^\]]*)\]\)/) || ["", ""])[1].matchAll(/"(\w+)"/g)].map(m => m[1]);
    const wired = [...(read("main.js").match(/wireCommands\(\{([\s\S]*?)\}\);/) || ["", ""])[1].matchAll(/(\w+): \(\.\.\.a\) => (\w+)\(\.\.\.a\)/g)];
    const asked = new Set(files.flatMap(f => [...read(f).replace(/\/\/[^\n]*/g, "").matchAll(/\bUP\.(\w+)/g)].map(m => m[1])));
    if (!names.length) fail("ARCH-19: commands.js names no command");
    for (const [, k, v] of wired) if (k !== v) fail(`ARCH-19: main.js wires the command ${k} to ${v}`);
    const w = wired.map(m => m[1]);
    if ([...w].sort().join() !== [...names].sort().join()) fail("ARCH-19: main.js wires " + w.join(", ") + "; commands.js names " + names.join(", "));
    for (const n of names) if (!asked.has(n)) fail("ARCH-19: the command " + n + " is asked nowhere: take it off");
    for (const n of asked) if (!names.includes(n)) fail("ARCH-19: UP." + n + " is not a command (commands.js NAMES)");
    if (!/^wireCommands\(/m.test(read("main.js").split(/^start\w+\(\)/m)[0])) fail("ARCH-19: main.js starts a script before it wires the commands");
    const ownerOf = {};  // a command's owner: the script main.js imports it from
    for (const m of read("main.js").matchAll(/^import\s*\{([^}]*)\}\s*from\s+"\.\/([\w.]+)";/gm)) for (const n of m[1].split(",").map(x => x.trim())) ownerOf[n] = m[2];
    for (const f of files) for (const n of new Set([...read(f).replace(/\/\/[^\n]*/g, "").matchAll(/\bUP\.(\w+)/g)].map(m => m[1]))) {
      const own = ownerOf[n];
      if (!LAYERS.includes(f)) fail(`ARCH-19: ${f} asks UP.${n}; only a view asks a view above it`);
      else if (!(LAYERS.indexOf(own) > LAYERS.indexOf(f))) fail(`ARCH-19: ${f} asks UP.${n} of ${own}, which is not above it: import it`);
    }
    const C = new Function(read("commands.js").replace(/^export \{[^}]*\};\s*$/m, "") + "; return {UP, wireCommands};")();
    const throws = (f, said = /./) => { try { f(); return false; } catch (x) { return said.test(x.message); } };
    if (!throws(() => C.UP[names[0]](), /is not wired \(main\.js\)/)) fail("ARCH-19: a command not wired yet does not say so");
    C.wireCommands({[names[0]]: x => x + 1});
    if (C.UP[names[0]](1) !== 2) fail("ARCH-19: a wired command does not reach its owner with its arguments");
    if (!throws(() => C.wireCommands({[names[0]]: () => 0})) || !throws(() => C.wireCommands({noSuchVerb: () => 0}))) fail("ARCH-19: a command wired twice, or one not named, is taken");
    if (!Object.isFrozen(C.UP)) fail("ARCH-19: UP can be changed");
  }
}
// ARCH-17: a script's top level only declares and sets up its own data: what it does at the start, with another
// script's names or with page functions, is in its start function, which main.js calls in the scripts' order; and no
// script assigns another's variable (it calls the owner's setter). G58 (#735): the scripts can become modules,
// whose order of running is their own and whose imported names cannot be assigned.
{
  const {tokens, eagerRefs, topNames, refs} = require("./jstok.js");
  {  // the tokenizer itself: a name used only inside ${…} is code, a "/" after a name divides, a regex is no code
    const N = new Set(["foo", "bar", "baz", "qux", "zed"]), eq = (a, b, what) => { if (JSON.stringify(a) !== JSON.stringify(b)) fail(`ARCH-17: jstok ${what}: ${JSON.stringify(a)}`); };
    eq(eagerRefs("const a = `x ${foo} ${`y ${bar}`}`; const r = /baz/g, d = n / 2 / qux;", N).map(x => x[1]), ["foo", "bar", "qux"], "reads code in templates, not in a regex");
    eq(eagerRefs("const f = () => foo(); function g(a = bar) { baz(); } const o = {m() { qux(); }}; const h = (a = zed) => 1;", N), [], "skips functions' bodies and parameters");
    eq(eagerRefs("(function () { foo(); })(); (() => { bar(); })(); if (x) { baz(); } o.qux(); ({zed: 1});", N).map(x => x[1]), ["foo", "bar", "baz"], "reads what runs at once");
    eq([...topNames("let a = 1, b = f(1, 2), {c, d: e} = o; function g() { let h; } const k = x ? y : z;")], ["a", "b", "c", "e", "g", "k"], "top names");
    const kinds = src => refs(src).filter(r => r.where !== "local").map(r => r.name + ":" + r.where + (r.assign ? "=" : "")).join(" ");
    eq(kinds("import {x} from './a.js'; const t = 1; function f(a, {b, c: d} = {}, ...e) { let [m, , n] = z; return a + b + d + e + m + n + t + x + q; }"),
      "z:free t:top x:top q:free", "names by scope: parameters and patterns are local");
    eq(kinds("const g = v => v + w; const h = (k = y) => { for (const i of k) if (i) use(i); else log(i); }; function s(o, id = o.id) { return id; }"),
      "w:free y:free use:free log:free", "arrows, a loop's body without braces, a default that uses a parameter");
    eq(kinds("const o = {m() { return mm; }, key: a ? b : c, short}; Q = 1; o.p = 2; class C { go(a) { return a + cc; } } try {} catch (err) { err.x = 1; }"),
      "mm:free a:free b:free c:free short:free Q:free= o:top cc:free", "methods, keys and writes");
    eq(kinds("import {C} from './a.js'; const {[missing]: v, w = dflt(x)} = o; ({C} = o); [C, z] = q; y[0] = 1; const r = s[1];"),
      "missing:free dflt:free x:free o:free C:top= o:free C:top= z:free= q:free y:free s:free",
      "a computed key and a default are uses; a destructuring assignment writes its targets (#754)");
    eq(kinds("import {L} from './a.js'; function f(rows) { for ({L} of rows) {} for (L of rows) {} for ([L] in rows) {} for (const x of rows) use(x); }"),
      "L:top= L:top= L:top= use:free", "a loop's target with no declaration is written (#760)");
    eq(eagerRefs("['a'].forEach(t => foo(t)); const b = [1].map(function () { return bar; }); const c = () => [1].forEach(x => baz); " +
      "rows.map(x => ({go: () => qux()})); o.forEach((k, v) => { zed(k); });", N).map(x => x[1]), ["foo", "bar", "zed"],
      "an array method's callback runs at once; a function it makes does not (#760)");
  }
  // what a script declares and does, without its import and export statements
  const bare = src => src.replace(/^(import|export)\b[^;]*;/gm, m => m.replace(/[^\n]/g, " "));
  const tops = Object.fromEntries(Object.entries(pages).map(([f, src]) => [f, topNames(bare(src))]));
  const fns = new Set(Object.values(pages).flatMap(src => [...src.matchAll(/^(?:async )?function\s+([\w$]+)/gm)].map(x => x[1])));
  const STATE = Object.fromEntries(modules.map(f => [MODULE[f] && MODULE[f].name, f]));
  const owner = {};
  for (const [f, s] of Object.entries(tops)) for (const n of s) { if (owner[n]) fail(`ARCH-17: ${n} is declared by ${owner[n]} and ${f}`); owner[n] = f; }
  const pageNames = new Set([...Object.keys(owner), ...Object.keys(STATE)]);
  for (const [f, src] of Object.entries(pages)) {
    if (f === "main.js") continue;
    const names = new Set([...pageNames].filter(n => fns.has(n) || !tops[f].has(n)));
    const hit = eagerRefs(bare(src), names)[0];
    if (hit) fail(`ARCH-17: ${f}:${hit[0]} uses ${hit[1]} at its top level; do it in its start function, called by main.js`);
  }
  // #756: and nothing at the top level touches the page or the browser's clock: no element, listener, observer,
  // timer, location or event, not even inside a declaration's value or a function called at once; reading its own
  // saved data (localStorage) is setting up its data
  const EFFECTS = new Set(("document window globalThis self addEventListener removeEventListener dispatchEvent setInterval setTimeout " +
    "requestAnimationFrame ResizeObserver MutationObserver IntersectionObserver location history matchMedia Notification $ el").split(" "));
  // and the script's own functions that do (const setHdr = () => document…): one called at the top level is an effect
  // too. A top-level declaration runs to the next line that starts at the margin with other than a closing bracket
  const touching = src => {
    const lines = bare(src).split("\n"), decls = [];
    lines.forEach((l, i) => {
      const m = l.match(/^(?:async\s+)?(?:function\s*\*?\s*([\w$]+)|(?:const|let)\s+([\w$]+)\s*=\s*(?:async\s+)?(?:function\b|(?:\([^()]*\)|[\w$]+)\s*=>))/);
      if (!m) return;
      let e = i + 1;
      while (e < lines.length && (lines[e] === "" || /^[\s})\]]/.test(lines[e]))) e++;
      decls.push([m[1] || m[2], tokens(lines.slice(i, e).join("\n")).filter((x, k, a) => x.t === "id" && !(a[k - 1] && (a[k - 1].v === "." || a[k - 1].v === "?."))).map(x => x.v)]);
    });
    const hit = new Set(EFFECTS);
    for (let grew = true; grew;) {
      grew = false;
      for (const [n, ids] of decls) if (!hit.has(n) && ids.some(x => x !== n && hit.has(x))) { hit.add(n); grew = true; }
    }
    return hit;
  };
  const effects = src => eagerRefs(bare(src), touching(src));
  for (const [src, want] of [["const a = 1; function f() { document.body; addEventListener('x', g); }", 0],
    ["document.addEventListener('x', g);", 1], ["const o = new ResizeObserver(g);", 1], ["if (location.hash) setTimeout(g, 1);", 2],
    ["(function () { $('x').onclick = g; })();", 1], ["try { A = localStorage.getItem('a'); } catch (_) {}", 0],
    ["const set = () => document.body;\nconst go = () => set();\ngo();", 1], ["['click', 'keydown'].forEach(type => document.addEventListener(type, g));", 1], ["const W = (k, l) => ({k, l});\nconst F = [W('a', 'b')];", 0]])
    if (effects(src).length !== want) fail(`ARCH-17: check_page's top-level effects finder is wrong on ${src}: ${JSON.stringify(effects(src))}`);
  const effectSlips = (f, src) => effects(src).map(([line, name]) => `ARCH-17: ${f}:${line} uses ${name} at its top level; wire the page in its start function`);
  if (effectSlips("x.js", "const a = 1;\ndocument.title = 'x';").join() !== "ARCH-17: x.js:2 uses document at its top level; wire the page in its start function")
    fail("ARCH-17: check_page's top-level effects are not said");
  for (const [f, src] of Object.entries(pages)) for (const slip of effectSlips(f, src)) fail(slip);
  for (const [f, src] of Object.entries(pages)) {  // a name declared twice: the later one wins, silently
    const seen = new Set();
    for (const m of src.matchAll(/^(?:async )?function\s+([\w$]+)/gm)) { if (seen.has(m[1])) fail(`ARCH-17: ${f} declares ${m[1]} twice`); seen.add(m[1]); }
  }
  const startOf = f => "start" + f[0].toUpperCase() + f.slice(1, -3);  // board.js: startBoard
  const starts = ORDER.filter(f => f !== "main.js" && new RegExp("^function " + startOf(f) + "\\(\\)", "m").test(pages[f])).map(startOf);
  // ARCH-19: before them main.js wires the views' commands, each to its owner (the wiring's own calls run later)
  const mainSrc = bare(pages["main.js"]).replace(/^wireCommands\(\{[\s\S]*?\}\);$/m, "");
  const ts = tokens(mainSrc), said = ts.filter((x, k) => x.t === "id" && ts[k + 1] && ts[k + 1].v === "(").map(x => x.v);
  if (said.join() !== starts.join()) fail("ARCH-17: main.js calls " + said.join() + "; the scripts' start functions, in their order, are " + starts.join());
  // ARCH-13, G58: a script reaches another's names only by importing them, exactly those it uses, from their owner;
  // it exports only what another imports; a name of neither the page nor the browser is a slip (a missing import)
  // every static import, wherever it stands (an indented one too, #760): import x / import {…} / import "…"
  const importsIn = src => { const ts = tokens(src); return ts.filter((x, k) => x.t === "id" && x.v === "import" && !(ts[k - 1] && (ts[k - 1].v === "." || ts[k - 1].v === "?."))
    && !(ts[k + 1] && (ts[k + 1].v === "(" || ts[k + 1].v === "."))).length; };
  for (const [src, n] of [['import {a} from "./a.js";\n  import b from "./b.js";\nfoo(); import c from "./c.js";', 3], ['const m = import("./x.js"); import.meta.url;', 0]])
    if (importsIn(src) !== n) fail(`ARCH-13: check_page's import counter is wrong on ${src}`);
  const imported = {}, exported = {}, asDefault = {};
  for (const [f, src] of Object.entries(pages)) {
    imported[f] = {}; asDefault[f] = new Set();
    for (const m of src.matchAll(/^import\s+(?:(\w+)|\{([^}]*)\})\s+from\s+"\.\/([\w./-]+)";/gm))
      for (const n of (m[1] ? [m[1]] : m[2].split(",").map(x => x.trim()).filter(Boolean))) {
        if (imported[f][n]) fail(`ARCH-13: ${f} imports ${n} twice`);
        imported[f][n] = m[3];
        if (m[1]) asDefault[f].add(n);
      }
    if (importsIn(src) !== (src.match(/^import\s+(?:\w+|\{[^}]*\})\s+from\s+"\.\/[\w./-]+";/gm) || []).length) fail(`ARCH-13: ${f} has an import of another form, or not at a line's start: import {a, b} from "./x.js", or a state module's default`);
    exported[f] = new Set();
    for (const m of src.matchAll(/^export\s+\{([^}]*)\};/gm)) for (const n of m[1].split(",").map(x => x.trim()).filter(Boolean)) exported[f].add(n);
    if (/^export\s+(?!\{)/m.test(src) || /\bimport\s*\(/.test(bare(src))) fail(`ARCH-13: ${f} exports otherwise than one export {…} at its end, or imports at run time`);
  }
  const kindSlip = (n, isDefault) => STATE[n] && !isDefault ? `imports {${n}}; it is state/${STATE[n]}'s default: import ${n} from "./state/${STATE[n]}"`
    : owner[n] && isDefault ? `imports ${n} as a default; ${owner[n]} exports it by name: import {${n}} from "./${owner[n]}"` : null;
  for (const [n, isDefault, want] of [["Radar", false, true], ["Radar", true, false], ["setCfg", true, true], ["setCfg", false, false]])
    if (!!kindSlip(n, isDefault) !== want) fail(`ARCH-13: check_page's import kinds are wrong on ${isDefault ? n : "{" + n + "}"}`);
  const BROWSER = new Set(("AbortController Array Boolean CSS Date Element Error Event Infinity Intl JSON Map Math NodeFilter Notification Number " +
    "Object Promise Proxy RegExp ResizeObserver Set String URLSearchParams WeakMap WeakSet addEventListener cancelAnimationFrame clearInterval " +
    "clearTimeout dispatchEvent document encodeURIComponent getComputedStyle getSelection innerHeight innerWidth localStorage location " +
    "matchMedia navigator parseFloat parseInt performance removeEventListener requestAnimationFrame scrollY setInterval setTimeout window fetch " +
    "THEMES TOKEN themeFonts").split(" "));  // the last three: index.html's inline scripts
  const wanted = {};
  for (const [f, src] of Object.entries(pages)) {
    wanted[f] = new Set();
    const rs = refs(bare(src));
    for (const r of rs) {
      if (r.where === "free" && !(r.name in imported[f]) && (owner[r.name] || STATE[r.name])) fail(`ARCH-13: ${f}:${r.line} uses ${r.name} of ${owner[r.name] || "state/" + STATE[r.name]} without importing it`);
      else if (r.where === "free" && !(r.name in imported[f]) && !BROWSER.has(r.name)) fail(`ARCH-13: ${f}:${r.line} uses ${r.name}, which is no name of the page's nor of the browser's`);
      if (r.where === "free" && r.assign) fail(`ARCH-17: ${f}:${r.line} assigns ${r.name}, which is not its own`);
    }
    for (const r of refs(src)) if (r.where === "top" && r.name in imported[f]) {  // an imported name read; or set: never
      wanted[f].add(r.name);
      if (r.assign) fail(`ARCH-17: ${f}:${r.line} assigns ${r.name} of ${imported[f][r.name]}; call its owner's setter`);
    }
    for (const [n, from] of Object.entries(imported[f])) {
      const want = owner[n] ? "./" + owner[n] : STATE[n] ? "./state/" + STATE[n] : null;
      if ("./" + from !== want && from !== want) fail(`ARCH-13: ${f} imports ${n} from ./${from}; it is ${want ? want.slice(2) + "'s" : "nobody's"}`);
      else if (owner[n] && !exported[owner[n]].has(n)) fail(`ARCH-13: ${f} imports ${n}, which ${owner[n]} does not export`);
      if (!wanted[f].has(n)) fail(`ARCH-13: ${f} imports ${n} and does not use it`);
      // #754: a state module's API is its default export, a script's names are named exports: the other form does
      // not link, and the page never starts
      const slip = kindSlip(n, asDefault[f].has(n));
      if (slip) fail(`ARCH-13: ${f} ${slip}`);
    }
  }
  for (const [f, src] of Object.entries(pages)) {  // and nothing of the page's goes on the global object
    const ts = tokens(bare(src));
    ts.forEach((x, k) => {
      if (x.t !== "id" || !/^(window|globalThis|self)$/.test(x.v) || (ts[k - 1] && ts[k - 1].v === ".")) return;
      const a = ts[k + 1] && ts[k + 1].v === "[" ? ts.findIndex((y, m) => m > k && y.v === "]") + 1 : k + 3;
      if (ts[k + 1] && (ts[k + 1].v === "." || ts[k + 1].v === "[") && ts[a] && ts[a].t === "punct" && /^(=|\+=|-=|\|\|=|\?\?=|&&=)$/.test(ts[a].v))
        fail(`ARCH-13: ${f}:${x.line} puts a name on ${x.v}: the page's names are imported, never global`);
    });
  }
  for (const [f, names] of Object.entries(exported)) for (const n of names) {
    if (!tops[f].has(n)) fail(`ARCH-13: ${f} exports ${n}, which it does not declare`);
    else if (!Object.values(imported).some(m => m[n] === f)) fail(`ARCH-13: ${f} exports ${n}, which no script imports`);
  }
}
// ARCH-15: the page's transport and texts have one owner each: util.js calls fetch (api(), boardVersion()); api,
// I18N and t are defined once
// fetch, window.fetch, globalThis["fetch"], a fetch passed on: any reach of the browser's fetch (#754)
const reachesFetch = src => {
  const {tokens} = require("./jstok.js"), ts = tokens(src);
  return ts.some((x, k) => {
    const p = ts[k - 1];
    // fetch, window.fetch, browser.fetch through an alias, b["fetch"] (#760); writing a field named so is data (ws().fetch = on)
    const set = n => n && n.t === "punct" && n.v === "=";
    if (x.t === "id" && x.v === "fetch") return !(p && (p.v === "." || p.v === "?.") && set(ts[k + 1]));
    return x.t === "str" && /^["'`]fetch["'`]$/.test(x.v) && p && p.v === "[" && !(ts[k + 1] && ts[k + 1].v === "]" && set(ts[k + 2]));
  });
};
for (const [src, want] of [["fetch('/a')", true], ["window.fetch('/a')", true], ["globalThis['fetch']('/a')", true], ["self . fetch ('/a')", true],
  ["const f = fetch;", true], ["const browser = window; browser.fetch('/a');", true], ["const b = self; b['fetch']('/a');", true],
  ["const g = browser.fetch;", true], ["api('/a'); // fetch('/a')", false], ["val('fetch'); t('opStep_fetch'); ws().fetch = on; o['fetch'] = 1;", false]])
  if (reachesFetch(src) !== want) fail(`ARCH-15: check_page's fetch finder is wrong on ${src}`);
for (const [f, src] of Object.entries(pages)) if (f !== "util.js" && reachesFetch(src)) fail(`ARCH-15: ${f} reaches fetch; ask util.js (api, boardVersion)`);
for (const [name, re] of [["api", /^async function api\(/m], ["I18N", /^const I18N\b/m], ["t", /^function t\(/m]]) {
  const n = Object.values(pages).filter(src => re.test(src)).length;
  if (n !== 1) fail(`ARCH-15: ${name} is defined ${n} time(s)`);
}
{  // ARCH-14, ASG-22: the page's first state load and its polling start once, in startDialogs (main.js calls it after
  // every module ran), never before
  const calls = files.flatMap(f => fs.readFileSync(path.join(STATIC, "js", f), "utf8").split("\n").map(l => [f, l]).filter(([, l]) => /(^|[^\w.])paceLoop\(\)/.test(l) && !/function paceLoop/.test(l)));
  const body = (pages["dialogs.js"].match(/^function startDialogs\(\) \{[\s\S]*?\n\}/m) || [""])[0];
  if (calls.length !== 1 || calls[0][0] !== "dialogs.js" || !body.includes(calls[0][1])) fail("ASG-22: paceLoop() starts outside startDialogs: " + JSON.stringify(calls));
}
const done = `ok: ${files.length} scripts, ${modules.length} module(s); ${langs.join(", ")}, ${all.size} keys each; ${new Set(fields).size} Settings fields in the reference`;
// ARCH-9, ARCH-13: each module, imported as the page imports it, adds nothing to globalThis and says nothing: its API
// is its default export, frozen, and the page's scripts import it
const bridged = modules.reduce((p, f) => p.then(async () => {
  const before = new Set(Object.keys(globalThis)), events = [];
  globalThis.dispatchEvent = e => events.push(e.type);
  const mod = await import(require("url").pathToFileURL(path.join(MODS, f)).href);
  delete globalThis.dispatchEvent;
  const added = Object.keys(globalThis).filter(k => !before.has(k));
  if (added.length) fail(`ARCH-13: static/js/state/${f} adds ${JSON.stringify(added)} to globalThis: the page imports it`);
  if (events.length) fail(`ARCH-13: static/js/state/${f} says ${JSON.stringify(events)}: the page imports it, no event is needed`);
  if (!mod.default || !Object.isFrozen(mod.default)) fail(`ARCH-9: static/js/state/${f}: its API is its default export, frozen`);
}), Promise.resolve());
// the assignments module's model, run here as the page runs it (ASG-6, ASG-12, ASG-14, #703)
bridged.then(() => import(require("url").pathToFileURL(path.join(MODS, "assignments.js")).href)).then(({default: A}) => {
  const ok = (c, m) => { if (!c) fail("assignments module: " + m); };
  const a = (id, sid, rows, state, at = 1, more = {}) => ({id, sid, rows, state, at, ...more});
  ok(Object.isFrozen(A), "its API frozen");
  A.reset();
  A.mine({assignment: a("m1", "s1", ["row:a"], "queued")}, "One", 1000);
  A.mine({assignment: a("m2", "s2", ["row:b"], "queued")}, "Two", 1000);
  ok(A.rowHanded("row:a").state === "queued", "its own answer marks the row at once");
  let r = A.fromState([a("m1", "s1", ["row:a"], "delivered"), a("m2", "s2", ["row:b"], "cancelled"), a("o3", "s3", ["row:c"], "failed"),
    a("s4", "s4", ["row:d"], "sent", 1, {needs: "failed"})], 2000);
  ok(r.changed && JSON.stringify(r.say) === JSON.stringify([["askTyped", "One"], ["askCleared", "Two"]]), "told of its own, not another tab's: " + JSON.stringify(r.say));
  ok(["askTyped", "askCleared", "askStranded"].every(k => all.has(k)), "ARCH-11: what it says is a message key the views translate");
  ok(["row:a", "row:b", "row:c", "row:d"].map(k => (A.rowHanded(k) || {}).state || "-").join() === "delivered,-,-,sent", "a row's state");
  ok(A.needing().map(x => x.id).join() === "s4" && A.forSession("s1").map(x => x.id).join() === "m1", "needing, forSession");
  r = A.fromState([a("m1", "s1", ["row:a"], "delivered")], 3000);
  ok(!r.say.length && !A.watching("m1") && !A.fromState([a("m1", "s1", ["row:a"], "delivered")], 3001).changed, "told once, then no longer watched");
  A.mine({assignment: a("m3", "s3", ["row:e"], "queued")}, "Three", 4000);
  A.fromState([], 4001);
  ok((A.rowHanded("row:e") || {}).sid === "s3", "its fresh one kept until a state has it");
  A.fromState([], 4000 + 60000);
  ok(!A.rowHanded("row:e") && A.watching("m3"), "a fresh one forgotten after a minute, still watched while queued");
  A.mine({assignment: a("m8", "s8", ["row:m"], "queued")}, "Eight", 5000);  // back on its queue after a failed try: told once
  const back = a("m8", "s8", ["row:m"], "queued", 1, {history: [["queued", 1], ["failed", 2], ["queued", 3]]});
  ok(A.fromState([back], 5001).say.length === 1 && A.fromState([back], 5002).say.length === 0, "told once while it stays queued");
  A.reset();
  A.fromState([a("q0", "s7", ["row:i"], "queued", 100, {handed: 300}), a("q1", "s8", ["row:i"], "cancelled", 200)]);
  ok(A.rowHanded("row:i").id === "q0", "a row is the one it was handed to last, not the newest made (ASG-12)");
  A.reset();
  A.fromState([a("q2", "s9", ["row:j", "row:k"], "queued", 100, {handed: {"row:j": 100, "row:k": 300}}), a("q3", "s10", ["row:j"], "queued", 200)]);
  ok(A.rowHanded("row:j").id === "q3" && A.rowHanded("row:k").id === "q2", "each row by its own last hand-over (ASG-14)");
  A.reset();
  return import(require("url").pathToFileURL(path.join(MODS, "notifications.js")).href);
}).then(({default: N}) => {  // G56: the notifications' model (NOTE-1, NOTE-2, NOTE-4), run as the page runs it
  const ok = (c, m) => { if (!c) fail("notifications module: " + m); };
  const R = (id, since, tty) => ({id, since, tty}), off = {visible: false, front: {}};
  N.reset();
  ok(!N.look([R("a", 10)], off).news.length, "NOTE-1: what waits when the page opens is not news");
  let r = N.look([R("a", 10), R("b", 20, "t2"), R("c", 30, "t3")], {visible: false, front: {tty: "t3", front: true}});
  ok(r.news.join() === "b" && r.waits.b === "b@20", "NOTE-1: b alone is news (a waited before, c's tab is in front): " + JSON.stringify(r));
  ok(!N.look([R("a", 10), R("b", 20)], off).news.length, "NOTE-1: the same wait is not news again");
  ok(N.look([R("a", 40)], off).news.join() === "a", "NOTE-1: a new wait of the same session is news");
  ok(!N.look([R("d", 50)], {visible: true, front: {}}).news.length, "NOTE-1: nothing is news while the board is in front");
  ok(N.inFront(1000, 1000 + 19999) && !N.inFront(1000, 1000 + 20000) && !N.inFront(null, 1.7e12), "NOTE-4: another tab is in front for 20 s after it said so");
  const c = N.claim(["x@1", "y@2"], {"y@2": 100, "old": 0}, 3600e3 + 50);
  ok(c.mine.join() === "x@1" && c.tags["x@1"] === 3600e3 + 50 && c.tags["y@2"] === 100 && !("old" in c.tags), "NOTE-4: a wait claimed by a tab is not told again; old claims go: " + JSON.stringify(c));
  ok(N.plan([], {}) === null, "NOTE-2: nothing to tell");
  const one = N.plan(["b"], {b: "b@20"}), many = N.plan(["d", "c"], {c: "c@3", d: "d@4"});
  ok(one.key === "b" && one.one === "b" && one.tag === "turn:b:b@20", "NOTE-2: one session's notification: " + JSON.stringify(one));
  ok(many.key === "*" && many.one === null && many.tag === "turn:*:c@3,d@4", "NOTE-2: one for several, its tag by its waits: " + JSON.stringify(many));
  ok(N.plan(["b"], {b: "b@50"}).tag !== one.tag, "#680: a new wait of the same session has a tag of its own");
  N.reset(true);
  ok(N.look([R("z", 1)], off).news.join() === "z", "a tab that has looked once tells a new wait");
  N.reset();
  return import(require("url").pathToFileURL(path.join(MODS, "radar.js")).href);
}).then(({default: R}) => {  // G57: the Radar's sources and what is seen (M-9, RAD-14), run as the page runs it
  const ok = (c, m) => { if (!c) fail("radar module: " + m); };
  R.reset();
  ok(R.getPrs() === null && !R.allPrs().length && R.prByUrl("u") === null, "nothing before a load");
  R.setPrs({mine: [{url: "u1", key: "a"}], reviews: [{url: "u2", key: "b"}], errors: []});
  ok(R.allPrs().map(p => p.key).join() === "a,b" && R.prByUrl("u2").key === "b", "the pull requests, and each by its link");
  R.setPrs({mine: [], reviews: [{url: "u3", key: "c"}], errors: []});
  ok(R.prByUrl("u1") === null && R.prByUrl("u3").key === "c", "a new load replaces the index");
  R.setFeed("builds", {items: [1]}); R.setFeed("lists", {items: [2]});
  const all = R.allFeeds(); all.extra = 1;
  ok(R.feed("builds").items[0] === 1 && Object.keys(R.allFeeds()).join() === "builds,lists" && R.feed("nope") === null, "the feeds, a copy of them that changes nothing");
  R.setMail({items: [3]}); R.setCal({events: []});
  ok(R.getMail().items[0] === 3 && R.getCal().events.length === 0, "mail and calendar");
  ok(R.fromState({a: "v1", b: "w1"}) && !R.fromState({a: "v1", b: "w1"}) && !R.fromState(null), "M-9: the state's list, changed once");
  const cases = [[{did: "a", dsig: "v1"}, true], [{did: "a", dsig: "v2"}, false], [{did: "c", dsig: "x"}, false],
    [{did: "c", dsig: "x", alt: {did: "b", dsig: "w1"}}, true], [{did: "c", dsig: "x", alt: {did: "b", dsig: "w2"}}, false]];
  for (const [o, want] of cases) ok(R.isDismissed(o) === want, `M-9: isDismissed ${JSON.stringify(o)} gave ${!want}`);
  R.mark({did: "c", dsig: "x"});
  ok(R.isDismissed({did: "c", dsig: "x"}) && R.pendingOf("c") === true && R.seenNow({seen: false}, "c") === true, "RAD-14: a mark shows at once");
  R.mark({did: "a", dsig: "v1"}, true);
  ok(!R.isDismissed({did: "a", dsig: "v1"}) && R.pendingOf("a") === false && R.seenNow({seen: true}, "a") === false, "RAD-14: an unmark too");
  R.settled("c");
  ok(R.pendingOf("c") === undefined && R.seenNow({seen: true}, "c") === true && R.seenNow({}, "c") === false, "RAD-14: once settled, the server's word");
  R.reset();
  console.log(done);
}).catch(e => { console.error(e); process.exit(1); });
