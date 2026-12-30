// ASG-21 (#721): the page's assignments, the first of its ES modules. This module alone holds what the page knows of
// them (the server's list, the row each belongs to, the ones this tab made and still tells about); other scripts ask
// it through what it exports and draw. No DOM and no words here: it says what to tell (message keys), the views say
// it. The classic scripts reach it as globalThis.Assignments, once the page has run it ("mc:Assignments").
//
// ASG-6 (#693): a hand-over is an assignment of the board (state.assignments): a row's is the newest that names it, and
// the row shows its state; the page keeps none of its own. This tab tells what becomes of the ones it made (typed in,
// cleared, not delivered), never of another tab's, and never of one made before it loaded.
let list = [];                  // the server's assignments, as the last state had them
let byRow = new Map();          // the row -> its assignment
const mineMap = new Map();      // an assignment this tab made -> {name, state, t, said}
const fresh = new Map();        // one this tab made a moment ago, until a state has it -> {a, t}
const SAY = {delivered: "askTyped", cancelled: "askCleared", failed: "askStranded"};
const ON = ["queued", "delivered", "sent", "copied", "working", "done"];  // handed over; cancelled and failed are not
const FRESH_MS = 60000, WATCH_MS = 86400e3;

// a row's assignment is the one it was handed to last (ASG-12: an older one the task joined, in a queue, counts from
// then); ASG-14: each row by its own last hand-over (an older state.json has one time for all)
const handedAt = (a, r) => (a.handed && typeof a.handed === "object" ? a.handed[r] : a.handed) || a.at;
function put(a) { for (const r of a.rows || []) { const o = byRow.get(r); if (!o || handedAt(o, r) <= handedAt(a, r)) byRow.set(r, a); } }
const sig = () => JSON.stringify([...byRow].map(([k, a]) => [k, a.sid, a.state]));

// the server's answer to a hand-over this tab made (r.assignment), for the session named `name`
export function mine(r, name, now = Date.now()) {
  if (!r || !r.assignment) return;
  put(r.assignment);
  mineMap.set(r.assignment.id, {name, state: r.assignment.state, t: now});
  fresh.set(r.assignment.id, {a: r.assignment, t: now});
}

// a state's assignments: {changed (a row's assignment or state changed), say: [[message key, session name]]}
export function fromState(next, now = Date.now()) {
  const was = sig(), say = [];
  list = next || [];
  byRow = new Map();
  for (const a of list) put(a);
  // one this tab made a moment ago that a state asked for before it does not have yet stays as its answer said
  const ids = new Set(list.map(a => a.id));
  for (const [id, f] of fresh) if (ids.has(id) || now - f.t >= FRESH_MS) fresh.delete(id); else put(f.a);
  // #703: by its history, so a step taken between two polls (queued, typed in, working) is still told; told once; a
  // watch ends once there is nothing more to tell (not queued any more), or after a day
  for (const a of list) {
    const m = mineMap.get(a.id);
    if (!m) continue;
    const s = (a.history || []).map(h => h[0]).find(x => SAY[x]) || (SAY[a.state] && a.state);
    if (s && !m.said) { say.push([SAY[s], m.name]); m.said = true; }
    m.state = a.state;
    if (a.state !== "queued") mineMap.delete(a.id);
  }
  // one still queued is watched until its outcome is known (ASG-12), however long; another one gone from the states
  for (const [id, m] of mineMap) if (m.state !== "queued" && !ids.has(id) && now - m.t > WATCH_MS) mineMap.delete(id);
  return {changed: was !== sig(), say};
}

// the row's assignment while it stands handed over (not cancelled, not failed), else null
export const rowHanded = k => { const a = byRow.get(k); return a && ON.includes(a.state) ? a : null; };
// ASG-9: a session's assignments of the last day (as the server sent them), newest first
export const forSession = sid => list.filter(a => a.sid === sid).sort((a, b) => b.at - a.at);
// ASG-7: the ones that need the user (the server decides which)
export const needing = () => list.filter(a => a.needs);
// whether this tab still watches one it made (to tell what becomes of it)
export const watching = id => mineMap.has(id);
// the page's tests: forget a row's hand-over, or everything
export function forget(row) { byRow.delete(row); }
export function reset() { list = []; byRow = new Map(); mineMap.clear(); fresh.clear(); }

const api = Object.freeze({mine, fromState, rowHanded, forSession, needing, watching, forget, reset});
globalThis.Assignments = api;
if (typeof dispatchEvent === "function") dispatchEvent(new Event("mc:Assignments"));
export default api;
