// TURN-10 (#395, #399): the page's own Your turn decision, for tests/test_turn_cases.py. Reads [{s0, prs, recap}] as
// JSON on stdin (times in seconds, ISO for the entry's), writes [{lane, code, snoozed, sig, since, text}]: the page's real
// sessionTurn, and the words its Your turn row shows (waitAsk for the session's own question or permission, labelText
// for an object's reason, with prShort and the English texts), cut out of static/js as the browser runs them.
const fs = require("fs"), path = require("path");
const JS = path.join(__dirname, "..", "static", "js"), read = f => fs.readFileSync(path.join(JS, f), "utf8");
const fnSrc = (file, name) => {
  const src = read(file), i = src.indexOf("function " + name + "(");
  if (i < 0) throw new Error(`${file}: no function ${name}`);
  let d = 0, j = src.indexOf("{", i);
  for (; j < src.length; j++) { if (src[j] === "{") d++; else if (src[j] === "}" && --d === 0) break; }
  return src.slice(i, j + 1);
};
const line = (file, name) => {
  const m = read(file).match(new RegExp("^const " + name + " = .*$", "m"));
  if (!m) throw new Error(`${file}: no const ${name}`);
  return m[0];
};
const i18n = read("i18n.js").match(/const I18N = (\{\r?\n  ru: \{[\s\S]*?\r?\n\});/);
if (!i18n) throw new Error("I18N dictionary not found");
// G61 (#745): the session's model (state/session.js), run as the page runs it
const Session = new Function(read("state/session.js").replace(/^export default (\w+);\s*$/m, "return $1;")
  .replace(/^export (?=(const|let|function|async function)\b)/gm, ""))();
const src = [
  "const I18N = " + i18n[1] + ";", "const LANG = 'en', CFG = {};", line("i18n.js", "AGENT_NAMES"), line("i18n.js", "AGENT_OF"),
  line("i18n.js", "agentWords"), fnSrc("i18n.js", "t"), fnSrc("i18n.js", "labelText"), line("util.js", "tsSec"), line("util.js", "waitsForMe"),
  line("sessions.js", "worded"), line("sessions.js", "meWhy"), fnSrc("util.js", "prRef"), fnSrc("util.js", "prLabel"), fnSrc("util.js", "prName"), fnSrc("inbox.js", "prShort"),
  fnSrc("board.js", "sessionTurn"), fnSrc("board.js", "waitAsk"),
  "return {sessionTurn, waitAsk, meWhy};"].join("\n");
const make = new Function("RECAPS", "Session", src);
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const out = input.map(({s0, prs, recap}) => {
  const {sessionTurn, waitAsk, meWhy} = make(new Map(recap ? [[s0.entry.id, recap]] : []), Session);
  const r = sessionTurn(s0, prs, [], []), s = {...s0, ...r}, obj = /_waits$/.test((r.label || {}).code || "");
  return {lane: r.lane, code: (r.label || {}).code || null, mark: !!(r.label || {}).arg && (r.label || {}).code === "question",
    perm: !!(r.label || {}).arg && (r.label || {}).code === "permission", snoozed: !!(r.label || {}).snoozed, sig: r.via ? r.via.sig : null,
    since: s.status_since,  // the age Your turn shows: the session the page made, not the input's
    text: r.lane !== "me" ? null : obj ? meWhy(r.label) : waitAsk(s)};
});
process.stdout.write(JSON.stringify(out));
