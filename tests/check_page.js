// The page's scripts parse, and every language has the same message keys.
const fs = require("fs"), path = require("path");
const STATIC = path.join(__dirname, "..", "static");
const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf8");
for (const m of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) new Function(m[1]);  // the inline ones
const files = [...html.matchAll(/<script src="\/js\/([\w.-]+)"><\/script>/g)].map(m => m[1]);
if (!files.length) throw new Error("no page scripts found in index.html");
for (const f of fs.readdirSync(path.join(STATIC, "js"))) if (f.endsWith(".js") && !files.includes(f)) throw new Error(`static/js/${f} is not loaded by index.html`);
for (const f of files) {
  try { new Function(fs.readFileSync(path.join(STATIC, "js", f), "utf8")); } catch (e) { throw new Error(`static/js/${f}: ${e.message}`); }
}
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
const fail = msg => { console.error(msg); process.exit(1); };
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
  const sessionTurn = new Function("prShort", fnSrc("board.js", "sessionTurn") + "; return sessionTurn;")(p => "#" + p.id);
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
  // #366: a fresh recap that waits for my answer: the question, not the PR; an old one (the session spoke since): the PR
  const withRecap = rc => new Function("prShort", "RECAPS", "tsSec", fnSrc("board.js", "endsAsking") + fnSrc("board.js", "sessionTurn") + "; return sessionTurn;")(p => "#" + p.id, new Map([["s", rc]]), iso => Date.parse(iso) / 1000);
  const s0 = {lane: "done", label: {code: "ready"}, entry: {id: "s", last_text_ts: "2026-12-20T08:00:00Z", last_text: "Done. Whom should I ask?"}}, at = Date.parse("2026-12-20T08:00:00Z") / 1000;
  const asks = [withRecap({waits: "user", next: "Whom?", at})(s0, [{id: 862, needs_me: true}], [], []), withRecap({waits: "user", next: "Whom?", at: at - 60})(s0, [{id: 862, needs_me: true}], [], []),
    withRecap({waits: "user", next: "Whom?", at})(s0, [], [], [])].map(r => r.lane + " " + r.label.code + (r.label.arg ? " " + r.label.arg : "")).join(" | ");
  if (asks !== "me asks Whom? | me pr_waits #862 | me asks Whom?") fail("sessionTurn (M-8, REC-7, #366): " + asks);
  // #394: its last message asks nothing (it finished): a recap's "next" does not put it in my turn; the Greek mark counts
  const told = {...s0, entry: {...s0.entry, last_text: "I added the label to CD-1 and CD-2 and checked it in Jira."}};
  const greek = {...s0, entry: {...s0.entry, last_text: "Να το δημοσιεύσω;"}}, code = {...s0, entry: {...s0.entry, last_text: "Done:\n    x = f(1);\n    y = g(x);"}};
  const fin = [withRecap({waits: "user", next: "Choose the thresholds", at})(told, [], [], []), withRecap({waits: "user", next: "Publish?", at})(greek, [], [], []),
    withRecap({waits: "user", next: "Next?", at})(code, [], [], [])].map(r => r.lane + " " + r.label.code).join(" | ");
  // #397: the review's cases: a semicolon in Russian and a URL's ? are not questions; a question in the end paragraph is
  const ea = new Function(fnSrc("board.js", "endsAsking") + "; return endsAsking;")();
  const eaCases = [["Исправлено; тесты прошли.", false], ["Opened /items?id=2.", false], ["Продолжить? Выберите вариант.", true], ["続行しますか？", true],
    ["Να το δημοσιεύσω;", true], ["Done:\n    y = g(x);", false], ["**Publish it?**", true], ["Done. Whom should I ask?", true], ["See https://x.org/a?b=1", false]];
  const eaBad = eaCases.filter(([s, want]) => ea(s) !== want);
  if (eaBad.length) fail("endsAsking (M-8, #397): " + JSON.stringify(eaBad));
  if (fin !== "done ready | me asks | done ready") fail("sessionTurn (M-8, #394): a finished session with a recap's next: " + fin);
}
// TURN-1..TURN-10 (#395, #399): the corpus of Your turn, its page stage. Each step's server result is the one
// tests/test_turn_cases.py checked (expect.server); the page's own sessionTurn and waitAsk give today's decision,
// which must be expect.today. Where it is not expect.target, or a recap changes it (TURN-8), or a pull request that
// waits for me is neither the session's action nor on the Radar's top (TURN-9), the step's id must be in known_gaps
// (G49); a listed gap that passes fails too.
{
  const corpus = JSON.parse(fs.readFileSync(path.join(__dirname, "turn_cases.json"), "utf8"));
  const NOW = 1.9e9, isoAt = t => new Date((NOW + t) * 1000).toISOString();
  const build = rcs => new Function("prShort", "RECAPS", "tsSec", "t", "nowText",
    fnSrc("board.js", "endsAsking") + fnSrc("board.js", "sessionTurn") + fnSrc("board.js", "waitAsk") + "; return {sessionTurn, waitAsk};")(
    p => "#" + p.key, rcs, iso => Date.parse(iso) / 1000, x => x, e => e.last_text || "");
  const PRIM = {question: "question", asks: "question", permission: "permission", pr_waits: "pr", q_waits: "list", mail_waits: "mail"};
  const lastText = evs => evs.reduce((o, e) => ("say" in e || (e.end && e.text)) ? [e.say || e.text, e.t] : o, null);
  const decide = (st, exp, rc) => {
    const lt = lastText(st.events), sid = "s";
    const s0 = {lane: exp.server.lane, label: {code: exp.server.code, ...(exp.server.snoozed ? {snoozed: true} : {})}, status_since: NOW + st.status_since,
      entry: {id: sid, last_text: lt ? lt[0] : null, last_text_ts: lt ? isoAt(lt[1]) : null}};
    const seen = new Set((st.user || {}).seen || []);
    const prs = ((st.objects || {}).prs || []).filter(p => !seen.has(`pr:${p.key}@${p.updated}`)).map(p => ({...p, updated: NOW + p.updated}));
    const {sessionTurn, waitAsk} = build(new Map(rc ? [[sid, {...rc, at: NOW + rc.at}]] : []));
    const r = sessionTurn(s0, prs, [], []), snoozed = !!(r.label || {}).snoozed, mine = r.lane === "me";
    const primary = mine || snoozed ? PRIM[r.label.code] || null : null;
    const ask = mine && (primary === "question" || primary === "permission") ? waitAsk({...s0, ...r}) : null;
    return {lane: r.lane, primary, action: r.via ? r.via.sig.replace(/:[^:]*$/, "") : null, snoozed,
      since: mine ? s0.status_since - NOW : null, words: ask === null ? null : rc && rc.next && ask === rc.next ? "recap" : "message",
      prs: ((st.objects || {}).prs || []).filter(p => p.needs_me && !seen.has(`pr:${p.key}@${p.updated}`)).map(p => p.key)};
  };
  const found = new Set(), K = ["lane", "primary", "action", "snoozed", "since", "words"], pick = d => JSON.stringify(K.map(k => d[k]));
  for (const c of corpus.cases) {
    let st = {events: [], objects: {}, user: {}, recap: null};
    c.steps.forEach((step, i) => {
      st = JSON.parse(JSON.stringify(st));
      for (const [k, v] of Object.entries(step)) if (k === "add_events") st.events.push(...v); else if (k !== "expect") st[k] = v;
      const id = c.steps.length === 1 ? c.id : `${c.id}/${i + 1}`, exp = step.expect, got = decide(st, exp, st.recap);
      if (pick(got) !== pick(exp.today)) fail(`TURN-10 ${id}: today the page gives ${pick(got)}, the corpus says ${pick(exp.today)}`);
      if (pick(exp.today) !== pick(exp.target)) found.add("page:" + id);
      // TURN-8: the same facts with no recap, one that waits for me, for others, for nothing, and one from before the last words
      const lt = lastText(st.events), after = -1;  // a recap made just now, after every fact (as the hold happens)
      const variants = [null, {waits: "user", next: "Which one?", at: after}, {waits: "other", at: after}, {waits: "none", at: after},
        {waits: "user", next: "Which one?", at: (lt ? lt[1] : 0) - 60}];
      const D = ["lane", "primary", "action", "since"], key = d => JSON.stringify(D.map(k => d[k]));
      if (new Set(variants.map(v => key(decide(st, exp, v)))).size > 1) found.add("indep:" + id);
      // TURN-9: a pull request that waits for me is the session's action or on the Radar's top
      const top = ((exp.radar || {}).today) || {};
      for (const k of got.prs) if (!(got.lane === "me" && got.action === "pr:" + k) && top[k] !== "top") found.add(`reach:${id}:${k}`);
    });
  }
  const listed = new Set(corpus.known_gaps.filter(g => !g.startsWith("radar:")));
  const fresh = [...found].filter(g => !listed.has(g)), gone = [...listed].filter(g => !found.has(g));
  if (fresh.length) fail("TURN (G49): new gaps between today and the target (fix them, or list them in known_gaps): " + fresh.join(", "));
  if (gone.length) fail("TURN (G49): listed gaps that pass now, take them off known_gaps: " + gone.join(", "));
}
// M-9: "seen" hides an item until its signature changes; a PR seen in its other form (alt) counts too
{
  const isDismissed = new Function("DISMISSED", fs.readFileSync(path.join(STATIC, "js", "inbox.js"), "utf8").match(/^const isDismissed = .*$/m)[0] + " return isDismissed;")({a: "v1", b: "w1"});
  const cases = [[{did: "a", dsig: "v1"}, true], [{did: "a", dsig: "v2"}, false], [{did: "c", dsig: "x"}, false],
    [{did: "c", dsig: "x", alt: {did: "b", dsig: "w1"}}, true], [{did: "c", dsig: "x", alt: {did: "b", dsig: "w2"}}, false]];
  for (const [o, want] of cases) if (isDismissed(o) !== want) fail(`isDismissed (M-9): ${JSON.stringify(o)} gave ${!want}`);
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
  const src = fs.readFileSync(path.join(STATIC, "js", "util.js"), "utf8");
  const line = name => src.match(new RegExp("^const " + name + " = .*$", "m"))[0];
  const {treeOpen, keepTree} = new Function("TREE", line("treeOpen") + fnSrc("util.js", "keepTree") + "; return {treeOpen, keepTree};")({"s1|ABC-1": false, "s1|grp:mention": true});
  const got = [treeOpen("s1", "ABC-1"), treeOpen("s1", "ABC-2"), treeOpen("s1", "grp:mention"), treeOpen("s1", "grp:owned")].join();
  if (got !== "false,true,true,false") fail(`treeOpen (CARD-10): ${got}`);
  const kept = Object.keys(keepTree({"s1|a": true, "s2|b": false, "s3|grp:x": true}, new Set(["s1", "s3"]))).join();
  if (kept !== "s1|a,s3|grp:x") fail(`keepTree (CARD-10): ${kept}`);
}
// CARD-9: the summary line: the roots with what under them needs a look (a branch with no PR yet too), and the groups' counts
{
  const summary = new Function("prLabel", fnSrc("util.js", "sumBadges") + fnSrc("util.js", "summary") + "; return summary;")(u => "r#" + u.split("/").pop());
  const chain = (state, status) => ({kind: "chain", tc: {state, status}});
  const tree = {roots: [
    {kind: "task", ref: "ABC-1", children: [{kind: "branch", ref: "b", children: [{kind: "pr", ref: "u/12"}, {kind: "pr", ref: "u/13", me: true}, chain("finished", "FAILURE"), chain("finished", "SUCCESS")]}]},
    {kind: "pr", ref: "u/20", me: true, children: []},
    {kind: "branch", ref: "c", children: [chain("running", null), chain("finished", "FAILURE")]},
    {kind: "task", ref: "ABC-2", children: [{kind: "branch", ref: "d", url: "u/d", repo: "r", children: [chain("running", null)]}]}],
    groups: {owned: [{}], mention: [{}, {}], hidden: []}};
  const sm = summary(tree, new Set(["u/12"]));
  const want = JSON.stringify({roots: [
    {kind: "task", ref: "ABC-1", label: "ABC-1", title: "", me: false, branches: [], prs: [{ref: "u/13", label: "#13", me: true, block: false}, {ref: "u/12", label: "#12", me: false, block: true}], tc: {ic: "✗", n: 1, of: 2, cls: "bad"}},
    {kind: "pr", ref: "u/20", label: "r#20", title: "", me: true, branches: [], prs: [], tc: null},
    {kind: "branch", ref: "c", label: "c", title: "", me: false, branches: [], prs: [], tc: {ic: "⟳", n: 1, of: 2, cls: "run"}},
    {kind: "task", ref: "ABC-2", label: "ABC-2", title: "", me: false, branches: [{ref: "d", url: "u/d", repo: "r"}], prs: [], tc: {ic: "⟳", n: 1, of: 1, cls: "run"}}], done: 0, owned: 1, mention: 2, hidden: 0});
  if (JSON.stringify(sm) !== want) fail("summary: " + JSON.stringify(sm));
}
// CARD-21: the sessions' objects, each once, linked to every session it is in, the closed session that works on it too
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const {mapModel, mapFocusModel, mapRadial, mapPlaceFree, mapNav} = new Function("function mapBox(k) { return k.startsWith('s:') ? {w: 290, h: 44} : {w: 300, h: 26}; }" +
    ["mapModel", "mapFocusModel", "mapInner", "mapRadial", "mapPlaceFree", "mapNav"].map(fn).join("\n") + "; return {mapModel, mapFocusModel, mapRadial, mapPlaceFree, mapNav};")();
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
  // CARD-22: a session's turn or text does not move the flower; a new object takes a free place and moves nothing else
  const box = k => k.startsWith("s:") ? {w: 290, h: 44} : {w: 300, h: 26};
  const over = p => { const ks = Object.keys(p); return ks.flatMap((a, i) => ks.slice(i + 1).filter(b => p[a].x < p[b].x + box(b).w && p[b].x < p[a].x + box(a).w && p[a].y < p[b].y + box(b).h && p[b].y < p[a].y + box(a).h).map(b => a + "/" + b)); };
  const l1 = mapRadial(mapFocusModel(ss, "s:b"), "s:b");
  const busy = mapRadial(mapFocusModel(ss.map(s => ({...s, lane: "busy", name: "x", label: {text: "y"}})), "s:b"), "s:b");
  if (JSON.stringify(l1) !== JSON.stringify(busy)) fail("mapRadial (CARD-22): a session's state moved the map");
  const before = JSON.stringify(l1), spot = mapPlaceFree(l1, "o:ABC-99", ["s:b", "s:c"]);
  if (JSON.stringify(l1) !== before || over({...l1, "o:ABC-99": spot}).length) fail("mapPlaceFree (CARD-22): " + JSON.stringify(spot));
  // CARD-31: a tile for each live session in order; the focus marked; the sessions linked to it lit; the waiting ones marked
  const tiles = mapNav(ss, "s:a", mapFocusModel(ss, "s:a")).map(x => x.k + (x.focus ? "*" : "") + (x.lit ? "+" : "") + (x.me ? "!" : "")).join(" ");
  if (tiles !== "s:a* s:b+! s:c s:d") fail("mapNav (CARD-31): " + tiles);
  const byTask = mapNav(ss, "o:ABC-5", mapFocusModel(ss, "o:ABC-5")).map(x => x.k + (x.focus ? "*" : "") + (x.lit ? "+" : "")).join(" ");
  if (byTask !== "s:a s:b+ s:c+ s:d") fail("mapNav (CARD-31) a task in focus: " + byTask);
}
// CARD-29: a node shows its state without moving: a waiting session's dot pulses (not with "reduce motion"), a done task is dimmed
{
  const css = fs.readFileSync(path.join(STATIC, "css", "board.css"), "utf8"), mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  if (!/^\.dot \{[^}]*animation: pulse/m.test(css) || !/prefers-reduced-motion: reduce\) \{[^\n]*\.dot \{ animation: none/.test(css)) fail("CARD-29: the waiting dot does not pulse, or pulses with reduce motion");
  if (!/\.mo\.done \.mo-t > \* \{ opacity: \.55/.test(css) || !mapJs.includes('(n.done ? " done" : "")')) fail("CARD-29: a done task is not dimmed");
  if (!mapJs.includes('s.lane === "me" ? el("span", {class: "dot"})') || !mapJs.includes('x.me ? el("span", {class: "dot"})')) fail("CARD-29: no dot on a waiting session's node or tile");
}
// CARD-26: zooming keeps the point under the pointer where it is, within 0.2..3 times; "fit" puts the whole focus in the
// middle of the screen. CARD-27: a node lights itself and the nodes its lines lead to, no more
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const {mapZoomAt, mapFitAll, mapNeighbours, mapModel} = new Function(fn("mapZoomAt") + fn("mapFitAll") + fn("mapNeighbours") + fn("mapModel") +
    "; return {mapZoomAt, mapFitAll, mapNeighbours, mapModel};")();
  const v = {k: 0.8, x: 30, y: -40}, z = mapZoomAt(v, 1.5, 400, 200);
  const before = [(400 - v.x) / v.k, (200 - v.y) / v.k], after = [(400 - z.x) / z.k, (200 - z.y) / z.k];
  if (Math.abs(before[0] - after[0]) > 1e-9 || Math.abs(before[1] - after[1]) > 1e-9) fail("mapZoomAt (CARD-26): the point under the pointer moved");
  if (mapZoomAt({k: 2.9, x: 0, y: 0}, 2, 0, 0).k !== 3 || mapZoomAt({k: 0.21, x: 0, y: 0}, 0.5, 0, 0).k !== 0.2) fail("mapZoomAt (CARD-26): no bounds");
  const f = mapFitAll({x0: -100, y0: 50, x1: 1100, y1: 3050}, 1000, 600), sx = x => f.x + x * f.k, sy = y => f.y + y * f.k;
  if (sx(-100) < 0 || sx(1100) > 1000 || sy(50) < 0 || sy(3050) > 600 || Math.abs(sx(-100) + sx(1100) - 1000) > 1e-9) fail("mapFitAll (CARD-26): " + JSON.stringify(f));
  const node = (kind, ref, role) => ({kind, ref, role, children: []});
  const sess = (id, roots, mention) => ({entry: {id}, tree: {roots, groups: {owned: [], mention, hidden: []}}});
  const adj = mapNeighbours(mapModel([sess("a", [node("task", "ABC-1", "own")], []), sess("b", [], [node("task", "ABC-1", "mention"), node("task", "ABC-2", "mention")]),
    sess("c", [], [node("task", "ABC-2", "mention")])]));
  const got = JSON.stringify(["s:a", "o:ABC-1", "s:b"].map(k => [...(adj.get(k) || [])].sort()));
  if (got !== JSON.stringify([["o:ABC-1", "s:a"], ["o:ABC-1", "s:a", "s:b"], ["o:ABC-1", "o:ABC-2", "s:b"]])) fail("mapNeighbours (CARD-27): " + got);
}
// CARD-28: a session in focus brings all its objects (shared or not) and the sessions linked to them, not their other
// objects; a task in focus brings its sessions. CARD-30: the focus follows the terminal's tab; a tab with no session
// keeps it; a drag or an open menu makes the change wait; a focus put by hand holds until the tab changes; with
// nothing in focus: the tab's session, the last focus, the first waiting session
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const {mapFocusModel, mapNextFocus} = new Function(fn("mapModel") + fn("mapFocusModel") + fn("mapNextFocus") + "; return {mapFocusModel, mapNextFocus};")();
  const node = (kind, ref, role, owner) => ({kind, ref, role, owner, children: []});
  const sess = (id, roots, mention) => ({entry: {id}, tree: {roots, groups: {owned: [], mention, hidden: []}}});
  const ss = [sess("a", [node("task", "ABC-1", "own")], [node("task", "ABC-2", "mention")]),
    sess("b", [], [node("task", "ABC-1", "mention"), node("task", "ABC-3", "mention")]),
    sess("c", [node("task", "ABC-4", "owned", {sid: "z", live: false, name: "Z"})], [node("task", "ABC-3", "mention")]), sess("d", [], [])];
  const show = f => JSON.stringify([f.sessions.map(s => s.entry.id), f.objs.map(o => o.ref).sort(), f.closed.map(c => c.sid)]);
  if (show(mapFocusModel(ss, "s:a")) !== JSON.stringify([["a", "b"], ["ABC-1", "ABC-2"], []])) fail("mapFocusModel (CARD-28) s:a: " + show(mapFocusModel(ss, "s:a")));
  if (show(mapFocusModel(ss, "o:ABC-3")) !== JSON.stringify([["b", "c"], ["ABC-3"], []])) fail("mapFocusModel (CARD-28) o:ABC-3: " + show(mapFocusModel(ss, "o:ABC-3")));
  // a closed session is not drawn (z worked on ABC-4); the task stays, its chip points there
  if (show(mapFocusModel(ss, "s:c")) !== JSON.stringify([["b", "c"], ["ABC-3", "ABC-4"], []])) fail("mapFocusModel (CARD-28) s:c: " + show(mapFocusModel(ss, "s:c")));
  if (mapFocusModel(ss, "s:c").objs.some(o => o.links.some(l => l.closed))) fail("mapFocusModel (CARD-28): a line to a closed session");
  if (show(mapFocusModel(ss, "s:d")) !== JSON.stringify([["d"], [], []])) fail("mapFocusModel (CARD-28) a lone session: " + show(mapFocusModel(ss, "s:d")));
  const S = [{id: "a", tty: "t1", lane: "done"}, {id: "b", tty: "t2", lane: "me"}, {id: "c", tty: null, lane: "done"}];
  const valid = new Set(["s:a", "s:b", "s:c", "o:ABC-1"]), inp = (tty, more) => ({tty, sessions: S, valid, follow: true, busy: false, ...more});
  const cases = [
    [{key: null, hist: [], tty: undefined}, inp("t2"), "s:b", "the tab's session"],
    [{key: "s:a", hist: [], tty: "t1"}, inp("t2"), "s:b", "a new tab"],
    [{key: "s:a", hist: [], tty: "t1"}, inp("t9"), "s:a", "a tab with no session keeps the focus"],
    [{key: "s:a", hist: [], tty: "t1"}, inp("t2", {busy: true}), "s:a", "busy: the change waits"],
    [{key: "o:ABC-1", hist: ["s:a"], tty: "t1"}, inp("t1"), "o:ABC-1", "a focus by hand holds while the tab is the same"],
    [{key: "s:a", hist: [], tty: "t1"}, inp("t2", {follow: false}), "s:a", "not following"],
    [{key: "s:gone", hist: ["s:c"], tty: "t9"}, inp("t9", {follow: false}), "s:c", "gone: the last focus"],
    [{key: "s:gone", hist: [], tty: "t9"}, inp("t9", {follow: false}), "s:b", "gone: the first that waits"],
  ];
  for (const [st, i, want, what] of cases) { const got = mapNextFocus(st, i).key; if (got !== want) fail(`mapNextFocus (CARD-30): ${what}: ${got}`); }
  const waited = mapNextFocus({key: "s:a", hist: [], tty: "t1"}, inp("t2", {busy: true}));
  if (mapNextFocus(waited, inp("t2")).key !== "s:b") fail("mapNextFocus (CARD-30): the change that waited is not applied after");
  const h = mapNextFocus({key: "s:a", hist: [], tty: "t1"}, inp("t2")).hist;
  if (JSON.stringify(h) !== JSON.stringify(["s:a"])) fail("mapNextFocus (CARD-28): ← does not lead back: " + JSON.stringify(h));
}
// CARD-28: a focus is a flower: the focus in the middle, its objects on both sides, those that lead to the same session
// together on one side, each other session beyond them on that side and level with them; no overlaps; no chance
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const {mapFocusModel, mapRadial, mapStack, mapPick} = new Function("function mapBox(k) { return k.startsWith('s:') ? {w: 290, h: 44} : {w: 300, h: 26}; }" +
    ["mapModel", "mapFocusModel", "mapInner", "mapRadial", "mapStack", "mapPick", "mapBounds", "mapFitAll"].map(fn).join("\n") + "; return {mapFocusModel, mapRadial, mapStack, mapPick};")();
  const node = (ref, role) => ({kind: "task", ref, role, children: []});
  const sess = (id, roots, mention) => ({entry: {id}, tree: {roots, groups: {owned: [], mention, hidden: []}}});
  // b's group is big enough to straddle the middle; d wants the same place as b
  const mine = [...Array(5)].map((_, i) => node("ABC-" + (10 + i), "mention")), bs = [...Array(6)].map((_, i) => node("ABC-" + (20 + i), "mention"));
  const ss = [sess("a", [node("ABC-1", "own")], [node("ABC-2", "mention"), node("ABC-3", "mention"), node("ABC-4", "mention"), ...bs, ...mine]),
    sess("b", [], [node("ABC-1", "mention"), node("ABC-3", "mention"), ...bs]), sess("c", [], [node("ABC-2", "mention"), node("ABC-4", "mention")]),
    sess("d", [], [node("ABC-1", "mention"), node("ABC-3", "mention"), ...bs])];
  const m = mapFocusModel(ss, "s:a"), p = mapRadial(m, "s:a");
  const box = k => k.startsWith("s:") ? {w: 290, h: 44} : {w: 300, h: 26}, cx = k => p[k].x + box(k).w / 2, cy = k => p[k].y + box(k).h / 2;
  const ks = Object.keys(p), over = ks.flatMap((x, i) => ks.slice(i + 1).filter(y => p[x].x < p[y].x + box(y).w && p[y].x < p[x].x + box(x).w && p[x].y < p[y].y + box(y).h && p[y].y < p[x].y + box(x).h).map(y => x + "/" + y));
  if (over.length) fail("mapRadial (CARD-28): boxes overlap " + over);
  if (JSON.stringify(p) !== JSON.stringify(mapRadial(mapFocusModel(ss, "s:a"), "s:a"))) fail("mapRadial (CARD-28): not the same flower twice");
  const side = k => Math.sign(cx(k) - cx("s:a"));
  const objs = ks.filter(k => k.startsWith("o:"));
  if (!objs.some(k => side(k) > 0) || !objs.some(k => side(k) < 0)) fail("mapRadial (CARD-28): objects not on both sides");
  if (["o:ABC-3", ...bs.map(n => "o:" + n.ref)].some(k => side(k) !== side("o:ABC-1")) || side("o:ABC-2") !== side("o:ABC-4")) fail("mapRadial (CARD-28): a group split between sides");
  for (const [s, os] of [["s:b", ["o:ABC-1", "o:ABC-3", ...bs.map(n => "o:" + n.ref)]], ["s:c", ["o:ABC-2", "o:ABC-4"]], ["s:d", ["o:ABC-1", "o:ABC-3", ...bs.map(n => "o:" + n.ref)]]]) {
    if (side(s) !== side(os[0]) || Math.abs(cx(s) - cx("s:a")) <= Math.max(...os.map(o => Math.abs(cx(o) - cx("s:a")))))
      fail(`mapRadial (CARD-28): ${s} not beyond its objects`);
    const mid = os.reduce((t, o) => t + cy(o), 0) / os.length;
    if (Math.abs(cy(s) - mid) > 80) fail(`mapRadial (CARD-28): ${s} not level with its objects (${cy(s)} vs ${mid})`);
  }
  const t = mapRadial(mapFocusModel(ss, "o:ABC-3"), "o:ABC-3");
  if (Object.keys(t).sort().join() !== "o:ABC-3,s:a,s:b,s:d") fail("mapRadial (CARD-28): a task's flower " + Object.keys(t));
  // CARD-28a (#343): the list: the focus at the top, its objects in a column under it, each other session to their
  // right and level with them; no overlaps; the same list twice; the pane's shape picks the layout that reads bigger
  const q = mapStack(m, "s:a"), qx = k => q[k].x, qy = k => q[k].y + box(k).h / 2, qk = Object.keys(q);
  const qover = qk.flatMap((x, i) => qk.slice(i + 1).filter(y => q[x].x < q[y].x + box(y).w && q[y].x < q[x].x + box(x).w && q[x].y < q[y].y + box(y).h && q[y].y < q[x].y + box(x).h).map(y => x + "/" + y));
  if (qover.length) fail("mapStack (CARD-28a): boxes overlap " + qover);
  if (JSON.stringify(q) !== JSON.stringify(mapStack(mapFocusModel(ss, "s:a"), "s:a"))) fail("mapStack (CARD-28a): not the same list twice");
  const qo = qk.filter(k => k.startsWith("o:"));
  if (qk.length !== ks.length || qo.some(k => qx(k) !== qx(qo[0]) || q[k].y <= q["s:a"].y)) fail("mapStack (CARD-28a): objects not in one column under the focus");
  for (const [s, os] of [["s:c", ["o:ABC-2", "o:ABC-4"]]]) {
    if (qx(s) <= Math.max(...qo.map(k => qx(k) + box(k).w))) fail(`mapStack (CARD-28a): ${s} not right of the objects`);
    const mid = os.reduce((tt, o) => tt + qy(o), 0) / os.length;
    if (Math.abs(qy(s) - mid) > 80) fail(`mapStack (CARD-28a): ${s} not level with its objects (${qy(s)} vs ${mid})`);
  }
  const few = mapFocusModel([sess("x", [node("ABC-9", "own")], []), sess("y", [], [node("ABC-9", "mention")])], "s:x");
  const pick = [mapPick(p, q, 434, 344), mapPick(mapRadial(few, "s:x"), mapStack(few, "s:x"), 1600, 520)].join();
  if (pick !== "stack,radial") fail("mapPick (CARD-28a): a narrow pane takes the list, a flower that fits at life size stays: " + pick);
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
    ["mapModel", "mapFocusModel", "mapFilter", "mapPorts"].map(fn).join("\n") + "; return {mapModel, mapFocusModel, mapFilter, mapPorts};")();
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
  const {mapName} = new Function(fn("mapName") + "; return {mapName};")();
  const every = mapModel(ss), named = ["s:a", "o:ABC-1", "s:zz"].map(k => mapName(k, [{...ss[0], name: "Alpha"}, ...ss.slice(1)], every));
  if (JSON.stringify(named) !== JSON.stringify(["Alpha", "ABC-1", ""])) fail("mapName (CARD-28): " + JSON.stringify(named));
  // CARD-31 (#383): no trail of earlier focuses above the map: the navigator leads to any session; the pin is among the controls
  if (/map-trail|map-crumb|mapBackTo|"map-bar"/.test(mapJs) || !/class: "map-ov map-zoom"\}, el\("span", \{class: "map-fol"\}\)/.test(mapJs)) fail("CARD-30, CARD-31 (#383): a trail above the map, or the pin not among its controls");
  const wheel = mapJs.slice(mapJs.indexOf('vp.addEventListener("wheel"'), mapJs.indexOf('vp.addEventListener("dragstart"'));
  if (!/if \(!ev\.ctrlKey && !ev\.metaKey\) return;\s*ev\.preventDefault\(\)/.test(wheel)) fail("CARD-26: the wheel does not scroll the page");
  // the map takes the screen below its top, at least 360 px
  const {mapFillHeight} = new Function(fn("mapFillHeight") + "; return {mapFillHeight};")();
  if (mapFillHeight(300, 1100) !== 784 || mapFillHeight(900, 1000) !== 360 || !fn("mapApply").includes("mapFillHeight(")) fail("CARD-26: the map does not take the screen below it");
}
// M-1: a task the session only mentions (or another session has) can be made its own from the task's menu: linked by hand
{
  const util = fs.readFileSync(path.join(STATIC, "js", "util.js"), "utf8");
  if (!/!mine \? \[t\("cmMakeOwn"\), \(\) => makeOwn\(sid, k\)\]/.test(util) || !/function makeOwn\(sid, key\) \{ return api\("\/api\/link", \{sid, key\}\)/.test(util))
    fail("M-1: no \"make it its own\" in a task's menu");
}
// CARD-28: a node is as wide as its text needs, within limits; the flower lays out by those widths with no overlap
{
  const mapJs = fs.readFileSync(path.join(STATIC, "js", "map.js"), "utf8");
  const fn = name => { const i = mapJs.indexOf("function " + name + "("); let d = 0, j = mapJs.indexOf("{", i);
    for (; j < mapJs.length; j++) { if (mapJs[j] === "{") d++; else if (mapJs[j] === "}" && --d === 0) break; } return mapJs.slice(i, j + 1); };
  const {mapNodeSize, mapModel, mapFocusModel, mapRadial} = new Function(["mapNodeSize", "mapModel", "mapFocusModel", "mapInner", "mapRadial"].map(fn).join("\n") +
    "; return {mapNodeSize, mapModel, mapFocusModel, mapRadial};")();
  const measure = t => (t || "").length * 7;
  // "[KEY] its title" in one line while it fits; else the widest node and two lines
  const short = mapNodeSize("o", ["◆ ABC-1", "a short title"], measure), long = mapNodeSize("o", ["⇄ contoso-components-registry-service#574", "Null-clearing scalar overrides echo"], measure);
  if (JSON.stringify(short) !== JSON.stringify({w: 7 * 7 + 30 + 6 + 7 * 13 + 16, h: 26}) || JSON.stringify(long) !== JSON.stringify({w: Math.round(Math.max((7 * 41 + 30 + 6 + 7 * 35 + 16) / 2 + 36, 7 * 41 + 30 + 16)), h: 44}))
    fail(`mapNodeSize (CARD-28): ${JSON.stringify(short)} ${JSON.stringify(long)}`);
  // two balanced lines: about half the text each, never narrower than the key, never wider than the limit
  if (mapNodeSize("o", ["◆ ABC-1", "y".repeat(200)], measure).w !== 400 || mapNodeSize("o", ["k".repeat(40), "y".repeat(10)], measure).w !== 7 * 40 + 30 + 16)
    fail("mapNodeSize (CARD-28): two lines " + JSON.stringify([mapNodeSize("o", ["◆ ABC-1", "y".repeat(200)], measure), mapNodeSize("o", ["k".repeat(60), "y".repeat(10)], measure)]));
  // CARD-28a (#383): in the list an object stays on one line as wide as the pane allows
  if (JSON.stringify(mapNodeSize("o", ["◆ ABC-1", "y".repeat(60)], measure, 800)) !== JSON.stringify({w: 7 * 7 + 30 + 6 + 7 * 60 + 16, h: 26})
      || mapNodeSize("o", ["◆ ABC-1", "y".repeat(60)], measure).h !== 44) fail("mapNodeSize (CARD-28a, #383): the pane's width " + JSON.stringify(mapNodeSize("o", ["◆ ABC-1", "y".repeat(60)], measure, 800)));
  if (mapNodeSize("o", ["◆ ABC-1", ""], measure).w !== 110 || mapNodeSize("s", ["a", "b"], measure).w !== 200 || mapNodeSize("s", ["n".repeat(30), "s"], measure).w !== 246)
    fail("mapNodeSize (CARD-28): the least and a session's");
  const node = (ref, role) => ({kind: "task", ref, role, children: []});
  const sess = (id, roots, mention) => ({entry: {id}, tree: {roots, groups: {owned: [], mention, hidden: []}}});
  const ss = [sess("a", [node("ABC-1", "own")], [...Array(8)].map((_, i) => node("ABC-" + (10 + i), "mention"))), sess("b", [], [node("ABC-1", "mention")])];
  const W = {"o:ABC-11": 540, "o:ABC-15": 520, "s:b": 360}, box = k => ({w: W[k] || (k.startsWith("s:") ? 290 : 160), h: k.startsWith("s:") ? 44 : 26});
  const p = mapRadial(mapFocusModel(ss, "s:a"), "s:a", box), ks = Object.keys(p);
  const over = ks.flatMap((x, i) => ks.slice(i + 1).filter(y => p[x].x < p[y].x + box(y).w && p[y].x < p[x].x + box(x).w && p[x].y < p[y].y + box(y).h && p[y].y < p[x].y + box(x).h).map(y => x + "/" + y));
  if (over.length) fail("mapRadial (CARD-28): wide boxes overlap " + over);
  const cx = p["s:a"].x + box("s:a").w / 2;
  if (ks.some(k => k !== "s:a" && p[k].x < cx && p[k].x + box(k).w > cx)) fail("mapRadial (CARD-28): a wide box crosses the middle");
  if (!mapJs.includes("mapRadial(m, center, boxIn(R))") || !mapJs.includes('n.el.style.width = mapBox(k).w + "px"') || !mapJs.includes("MAP_SIZE.set(")) fail("CARD-28: the map does not use the sizes");
  if (!/return \["o:" \+ o\.ref, mapTrueBox\(/.test(mapJs)) fail("CARD-28: a node is not as wide as its text really is");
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
  if (/box\.replaceChildren\(\.\.\.want\)/.test(board) || !/syncKids\(box, want\)/.test(board) || !/await released\(\);\s*FRONT = f;/.test(dlg))
    fail("CARD-14: the cards are taken out and put back on every drawing, or the front tab redraws them under a press: the click is lost");
}
// CARD-15: the properties window keeps the model, the effort, compact, the queue and the details only (the card's
// menu has the rest); no page asks with the browser's prompt(), which blocks the page
{
  const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf8"), props = html.slice(html.indexOf('<dialog id="dProps"'), html.indexOf("</dialog>", html.indexOf('<dialog id="dProps"')));
  if (/id="p(Name|Colors|Key|Snooze|Note|Linked)"/.test(props) || !/id="pModel"/.test(props)) fail("CARD-15: the properties window holds what the card's menu has");
  for (const f of files) if (/(^|[^\w.])prompt\(/.test(fs.readFileSync(path.join(STATIC, "js", f), "utf8"))) fail("CARD-15: " + f + " asks with prompt()");
}
// CARD-11: what M-1 gives a session (its PRs, Jira questions, mails) are nodes of its tree, not blocks: one already a
// node gets what it carries (a mention becomes a root), one that is not becomes a root; what waits for the user is marked
{
  const u = fs.readFileSync(path.join(STATIC, "js", "util.js"), "utf8");
  const fn = name => { const i = u.indexOf("function " + name + "("); let d = 0, j = u.indexOf("{", i);
    for (; j < u.length; j++) { if (u[j] === "{") d++; else if (u[j] === "}" && --d === 0) break; } return u.slice(i, j + 1); };
  const {carriedTree} = new Function(fn("prRef") + fn("carriedTree") + "; return {carriedTree};")();
  const s = {tree: {roots: [{kind: "task", ref: "ABC-1", role: "own", children: [{kind: "pr", ref: "https://github.com/o/r/pull/1", role: "own", children: []}]}],
                    groups: {owned: [], mention: [{kind: "task", ref: "ABC-2", role: "mention", children: []}], hidden: []}},
    prs: [{url: "https://github.com/o/r/pull/1", repo: "r", id: 1, needs_me: true, reasons: []}, {url: "https://github.com/o/r/pull/2", repo: "r", id: 2, title: "Two", reasons: []}],
    waits: [["jira", {key: "ABC-2", title: "Q", sub: "is it done?"}], ["jira", {key: "ABC-3", title: "Q3", sub: "?"}]],
    mails: [{id: "m1", from: "Ann", subject: "Hi", needs_me: true}]};
  const ct = carriedTree(s), roots = ct.roots.map(n => n.kind + ":" + n.ref + (n.me ? "!" : "")).join(" ");
  if (roots !== "task:ABC-1 pr:https://github.com/o/r/pull/2 task:ABC-2! task:ABC-3! mail:mail:m1!" || ct.groups.mention.length || !ct.roots[0].children[0].me || !ct.roots[0].children[0].carried)
    fail("carriedTree (CARD-11): " + roots);
  if (s.tree.groups.mention.length !== 1) fail("carriedTree (CARD-11): the session's own tree was changed");
  const ses = fs.readFileSync(path.join(STATIC, "js", "sessions.js"), "utf8");
  if (/prBlock\(|waitBlock\(|mailLine\(|prMini\(|waitLine\(/.test(ses) || (ses.match(/carriedTree\(s\)/g) || []).length < 2) fail("CARD-11: a card still draws blocks of its own");
}
// CARD-5: "Now" takes Claude's own words: a question is read from its end (the recap after the text, else the last
// paragraph ending with "?", what came before above it); a result from its start (the recap first, then the text)
{
  const ses = fs.readFileSync(path.join(STATIC, "js", "sessions.js"), "utf8");
  const fn = name => { const i = ses.indexOf("function " + name + "("); let d = 0, j = ses.indexOf("{", i);
    for (; j < ses.length; j++) { if (ses[j] === "{") d++; else if (ses[j] === "}" && --d === 0) break; } return ses.slice(i, j + 1); };
  const {nowText, nowFromStart} = new Function("const tsSec = x => x ? Date.parse(x) / 1000 : 0;" + fn("nowText") + ";" + ses.match(/^const nowFromStart = .*$/m)[0] + "; return {nowText, nowFromStart};")();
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
// Every UI text starts with a capital letter: a menu item, a button, a label, a tooltip, a hint, a message, in every
// language. Only a fragment glued to other text on its line stays lower case (after "·", a number or a key, inside a
// request the server builds); those are listed here, and a text that starts with a command keeps its case.
{
  const FRAGMENTS = new Set([
    "checkNow", "checkNever", "checkFailed",
    // PR-10: after "Then: " in a pull request's reasons
    "r_waiting_then",
    // S-19: after a session's name in the switch-on bar
    "powerOnWaiting", "powerOnGone", "powerOnApp", "powerOnErr", "powerOnFailed",
    // RAD-19: after a source's name in the ↻'s tip
  "plFiles", "wsExNoBranch",
  "ago", "appNeeds", "builds", "byDefault", "calAnswer", "calNow", "calOrg", "ccCtxCheck", "ccCtxErr", "ccCtxField",
  "ccCtxItem", "ccCtxTab", "ccFixCheck", "ccFixErr", "cmHasOwn", "cmMention", "cmOwnPr", "cmOwnTask", "d", "errors",
  "ev_approved", "ev_approved_me", "ev_category", "ev_changes", "ev_changes_me", "ev_ci_failed", "ev_ci_success", "ev_comments", "ev_commits",
  "ev_conflict", "fWorkEnd", "failed", "forkTip", "goneDefault", "goneOnBranch", "h", "justNow", "min", "mrMore",
  "nameTip", "onbAsk", "plIdle", "plLive", "prompts", "ruleAsk_fyi", "ruleAsk_hide", "ruleAsk_me", "ruleCtx",
  "running", "s", "s_changes", "s_ci_failed", "s_conflict", "s_summary", "s_tasks", "s_threads", "shownAbove",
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
    "sxAsClaude", "st_login", "opStep_closing", "versionTip", "loadingHistory", "h_helper", "handoffWriting", "closeNoteMaking"]);  // h_helper names both agents; hand-offs and close notes are Claude's sessions' only (CX-13)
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
console.log(`ok: ${files.length} scripts; ${langs.join(", ")}, ${all.size} keys each; ${new Set(fields).size} Settings fields in the reference`);
