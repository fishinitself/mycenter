// G56 (#736): what Your turn's notifications know, as a page module (ARCH-9..ARCH-13): the waits seen so far, which of
// them are news (NOTE-1), which this tab may tell among the board's tabs (NOTE-4) and what the one notification is
// (NOTE-2, #680). No DOM, no words, no storage: the view shows and closes the browser's notifications and keeps the
// tabs' shared record (localStorage, under their lock); this module decides. The classic scripts reach it as
// globalThis.Notifications, once the page has run it ("mc:Notifications").
let seen = null;          // a session's id -> when its wait began, as the last look saw it; null before the first look
const FRONT_MS = 20000;   // NOTE-4: a tab that said it was in front less than this ago still is
const CLAIM_MS = 3600e3;  // NOTE-4: a claim older than this is forgotten

// NOTE-1: Your turn's rows ({id, since, tty}) -> {news: the ids whose wait is new, waits: id -> its wait's key}. What
// waits at the first look is not news (it only learns), nor a wait seen before, nor one I see: the board in front
// (ctx.visible) or the session's own terminal tab in front (ctx.front: {front, tty}).
export function look(rows, ctx) {
  const next = new Map(rows.map(r => [r.id, r.since || 0])), was = seen;
  seen = next;
  if (!was) return {news: [], waits: {}};
  const mine = r => ctx.visible || !!(r.tty && ctx.front && ctx.front.front && ctx.front.tty === r.tty);
  const news = rows.filter(r => was.get(r.id) !== next.get(r.id) && !mine(r)).map(r => r.id);
  return {news, waits: Object.fromEntries(news.map(id => [id, id + "@" + next.get(id)]))};
}

// NOTE-4: whether another board tab is in front: it said so at focusAt (ms), less than FRONT_MS before now
export const inFront = (focusAt, now) => now - (Number(focusAt) || 0) < FRONT_MS;

// NOTE-4: of these waits, the ones no board tab has claimed (tags: wait -> when claimed, as the tabs share them) ->
// {mine, tags}: the tags to keep, old ones forgotten and this tab's added
export function claim(keys, tags, now) {
  const kept = {};
  for (const [k, at] of Object.entries(tags || {})) if (now - at <= CLAIM_MS) kept[k] = at;
  const mine = keys.filter(k => !kept[k]);
  for (const k of mine) kept[k] = now;
  return {mine, tags: kept};
}

// NOTE-2: the notification for these news (ids, with their waits' keys): one session's, or one for several ("*"),
// each set of waits with a tag of its own (#680: macOS shows no banner for a notification that only replaces one) ->
// {key, one: the session's id or null, tag}, or null when there is nothing to tell
export function plan(ids, waits) {
  if (!ids.length) return null;
  const key = ids.length === 1 ? ids[0] : "*";
  return {key, one: ids.length === 1 ? ids[0] : null, tag: "turn:" + key + ":" + ids.map(id => waits[id]).sort().join(",")};
}

// the page's tests: forget what was seen (looked: as a tab that has looked once and saw nothing)
export function reset(looked = false) { seen = looked ? new Map() : null; }

const api = Object.freeze({look, inFront, claim, plan, reset});
globalThis.Notifications = api;
if (typeof dispatchEvent === "function") dispatchEvent(new Event("mc:Notifications"));
export default api;
