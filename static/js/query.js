import {$, api, prRef} from "./util.js";
// G61 (#745), ARCH-19, PANE-9: what the search box asks and what matches it, for every panel: the counts per panel
// (SEARCH), one rule of a hit (qHit, qExact), the query's words, and the sessions' and recaps' whole text the server
// matched (MATCH, #613). It reads the search box; it draws nothing.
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

export {MATCH, SEARCH, qFirst, qHit, qWords, searchMatch, sessHit};
