// G57 (#737): what the page knows of the Radar's sources, as a page module (ARCH-9..ARCH-13): the last snapshots of the
// pull requests, the mail, the calendar and the feeds in the common format; the pull requests by their link; what is
// marked seen (the server's word, M-9) and a mark just made, shown at once until the server has it (RAD-14). No DOM, no
// words, no network: the views load the snapshots through api() and hand them here, and draw what this module says.
// The classic scripts reach it as globalThis.Radar, once the page has run it ("mc:Radar").
let prs = null, mail = null, cal = null;   // the last /api/prs, /api/mail, /api/calendar
let feeds = {};                            // a feed's name -> its last /api/feed/<name>
const byUrl = new Map();                   // a pull request's link -> the pull request
let dismissed = {};                        // M-9: an item's id -> the signature it was marked seen with (the server's)
const pending = new Map();                 // RAD-14: an item's id -> marked (true) or unmarked (false), not yet the server's

// the snapshots, as their views loaded them
export function setPrs(d) {
  prs = d || null;
  byUrl.clear();
  for (const p of allPrs()) byUrl.set(p.url, p);
}
export const getPrs = () => prs;
export const allPrs = () => prs ? [...prs.mine, ...prs.reviews] : [];  // mine and the reviews asked of me
export const prByUrl = url => byUrl.get(url) || null;
export function setMail(d) { mail = d || null; }
export const getMail = () => mail;
export function setCal(d) { cal = d || null; }
export const getCal = () => cal;
export function setFeed(name, d) { feeds[name] = d; }
export const feed = name => feeds[name] || null;
export const allFeeds = () => ({...feeds});

// M-9: the state's list of what is marked seen; true when it changed
export function fromState(next) {
  if (!next || JSON.stringify(next) === JSON.stringify(dismissed)) return false;
  dismissed = next;
  return true;
}
// M-9: an item is hidden until it changes: marked seen with its signature now, or in its other form (alt: a Jira news
// question as an older part of the board signed it)
export const isDismissed = o => (o.did in dismissed && dismissed[o.did] === o.dsig) || !!(o.alt && o.alt.did in dismissed && dismissed[o.alt.did] === o.alt.dsig);
// RAD-14: the user marks an item seen (or not, off): it shows so at once, until settled() says the server has it
export function mark(o, off) {
  if (off) { const {[o.did]: _, ...rest} = dismissed; dismissed = rest; } else dismissed = {...dismissed, [o.did]: o.dsig};
  pending.set(o.did, !off);
}
export function settled(did) { pending.delete(did); }
// RAD-14: a mark not yet the server's: true (marked), false (unmarked), undefined (none)
export const pendingOf = did => pending.get(did);
// RAD-14: what is seen: a mark just made, else the server's word on the item
export const seenNow = (o, did) => pending.has(did) ? pending.get(did) : !!o.seen;

// the page's tests: forget everything
export function reset() { prs = mail = cal = null; feeds = {}; byUrl.clear(); dismissed = {}; pending.clear(); }

const api = Object.freeze({setPrs, getPrs, allPrs, prByUrl, setMail, getMail, setCal, getCal, setFeed, feed, allFeeds,
  fromState, isDismissed, mark, settled, pendingOf, seenNow, reset});
globalThis.Radar = api;
if (typeof dispatchEvent === "function") dispatchEvent(new Event("mc:Radar"));
export default api;
