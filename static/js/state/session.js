// G61 (#745): a session as every view sees it, decided once (M-0, S-22): its name and headline, its task, since when it
// is in its state, whether its recap is current, what its card says now, and its state: the word's key, what it offers
// or waits for, its sign. No DOM, no words: it returns a message's key and its arguments ({key, args}) or the
// session's own text ({text}), and the view words them (ARCH-11). The page's scripts import it as Session.
const sec = iso => iso ? Date.parse(iso) / 1000 : 0;  // an ISO time -> seconds (0 for none)
// S-22 (#628): its name: the agent's name (one that is a file or a picture, cleaned by the server:
// board_name), else its goal, else its first words, else its id. First words are not a name: an agent's name that
// is only the start of the first request gives way to the goal. x: a live session, a closed one ({sid, name}), an entry
function nameOf(x) {
  if (!x) return "";
  const e = x.entry || x, id = e.id || x.sid || "";
  const first = String(e.first_prompt || "").replace(/\s+/g, " ").trim(), low = first.toLowerCase();
  const own = String(x.board_name ?? (x.name || e.title || e.ai_title || x.title || "")).replace(/^MY CENTER:\s*/, "").trim();
  const firstWords = n => !!first && low.startsWith(n.replace(/\s+/g, " ").replace(/…$/, "").trim().toLowerCase());
  const goal = String(x.focus || x.task || "").trim();  // a recap's task is its goal
  return (own && !firstWords(own) ? own : goal || own) || first.slice(0, 60) || id.slice(0, 8);
}
// S-22 (#628): a session's headline everywhere: Name [key, unless the name holds it] [goal, unless the name holds it];
// where room is short the goal goes first, then the key, never the name. The one place a headline is made.
function partsOf(x) {
  if (!x) return {name: "", key: "", goal: ""};
  const name = nameOf(x), low = name.toLowerCase();
  const lead = String(x.task || x.name || x.entry?.title || "").match(/^\s*([A-Z][A-Z0-9]*-\d+)\b/);
  const key0 = (x.entry && (x.tree || x.linked) ? keyOf(x) : "") || (lead ? lead[1] : "");
  const has = k => new RegExp("(^|[^A-Za-z0-9-])" + k.replace(/[-]/g, "\\-") + "($|[^0-9])", "i").test(name);
  const key = key0 && !has(key0) ? key0 : "";
  let goal = String(x.focus || x.task || "").replace(/\s+/g, " ").trim();
  if (key0) goal = goal.replace(new RegExp("^" + key0 + "[\\s:—–-]*", "i"), "");
  if (goal && low.includes(goal.toLowerCase())) goal = "";
  return {name, key, goal};
}
function titleOf(x, short) { const p = partsOf(x); return [p.name, p.key, short ? "" : p.goal].filter(Boolean).join(" · "); }
// its task: the key it took (take_key), else the key its name begins with among its own tasks, else its own task
// with a branch, else its first own task. Mentions never choose (CARD-41)
function keyOf(s) {
  const roots = [...(s.tree?.roots || []), ...(s.tree?.groups?.done || [])], tasks = roots.filter(n => n.kind === "task");
  const lead = ((s.name || s.entry?.title || "").match(/^\s*([A-Z][A-Z0-9]*-\d+)\b/) || [])[1];
  return s.linked?.[0] || (lead && tasks.find(n => n.ref === lead) ? lead : "") || (tasks.find(n => n.children?.some(c => c.kind === "branch")) || tasks[0])?.ref || "";
}
// M-0f (#627 D): since when a session is in its state, one answer for the Board, its card, the map and Your turn: a
// working one since its turn began; one that waits for me for an object (a PR, a question, a mail) since that object
// came; else since its last words or its state's start, whichever is later
function sinceOf(s) {
  if (s.lane === "busy" || /_waits$/.test((s.label || {}).code || "")) return s.status_since || 0;
  return Math.max(s.status_since || 0, sec((s.entry || {}).last_text_ts));
}
// M-0g (#627 F): whether a session's recap is current, one answer for Your turn, its card, Recaps and the Radar's menu:
// the session is not working, and the recap read its last words (its cutoff; else it came after them) and nothing
// was said or asked since
function recapFresh(s, rc) {
  if (!s || !rc || s.lane === "busy") return false;
  const e = s.entry || {}, read = rc.cutoff ? sec(rc.cutoff) + 1 : (rc.at || 0) + 5;
  return Math.max(sec(e.last_text_ts), sec(e.last_prompt_ts)) <= read;
}
function nowText(e, lane) {
  const paras = (e.last_text || "").split(/\n\s*\n/).map(p => p.trim()).filter(Boolean);
  if (e.away && sec(e.away_ts) >= sec(e.last_text_ts) - 600)
    return lane === "me" ? [...paras, e.away.trim()].join("\n\n") : [e.away.trim(), ...paras].join("\n\n");  // the recap: last before a question, first in a result
  let end = paras.length - 1;
  if (lane === "me") { for (let i = paras.length - 1; i >= 0; i--) if (/\?[\s*_\x60)\]]*$/.test(paras[i])) { end = i; break; } }
  return paras.slice(0, end + 1).join("\n\n");
}
const offerOf = s => { const tm = (s.entry || {}).turn_mark; return tm && tm.mark === "💡" ? String(tm.words || "").replace(/[*`]/g, "").trim() : ""; };
// M-0a (#616): why a session waits for me, as a detail: which permission, which pull request, list item or mail;
// {key, args}, the session's own words ({text}), or null
function whyOf(l) {
  const a = l.arg || "";
  if (l.code === "permission") return a ? {key: "why_perm", args: [a]} : {key: "why_permAny", args: []};
  if (l.code === "pr_waits") return {key: "why_pr", args: [a]};
  if (l.code === "mail_waits") return {key: "why_mail", args: [a]};
  if (l.code === "noterm") return {key: "lbl_noterm", args: []};
  return ["q_waits", "status", "asks"].includes(l.code) && a ? {text: a} : null;
}
// M-0, S-22 (#602): the one place a session's state is decided; the Board's row, the map's leaf and the card word it
// (sessions.js stateOf) and show nothing of their own. M-0a (#616): the word is the status's (the lane's), the same as
// the map's branch and the header's count; what kind of wait for me, an offer, what it waits on are details (the row's
// detail line, the tip, a sign), never the word. TURN-17 (#455): a 💡 is shown, not counted.
//   word: its state's word (a key); words: what it offers or waits for ({text}), or why it waits for me (whyOf);
//   offer: it offers a next step; icon and sign: what marks it; cls: the status's class
const STATE_WORD = {me: "act_question", busy: "act_busy", wait: "act_waits_on", others: "act_waits_for", done: "act_done", snoozed: "act_snoozed"};
function stateOf(s) {
  const label = s.label || {}, lane = STATE_WORD[s.lane] ? s.lane : "done";
  const offer = lane === "done" ? offerOf(s) : "", waits = lane === "wait" || lane === "others";
  const why = lane === "me" && label.code !== "question" ? whyOf(label) : null;
  const words = offer ? {text: offer} : waits && label.arg ? {text: label.arg} : why;
  const [icon, sign] = offer ? ["bulb", "💡"] : lane === "wait" ? ["clock", "⏳"] : lane === "others" ? ["people", "👥"] : [null, ""];
  return {lane, word: STATE_WORD[lane], words, offer: !!offer, icon, sign, cls: offer ? "offer" : waits ? "waits" : ""};
}

const api = Object.freeze({name: nameOf, parts: partsOf, title: titleOf, key: keyOf, since: sinceOf, recapFresh, nowText,
  state: stateOf, why: whyOf, sec});
export default api;
