// G61 (#745), ARCH-19: the board as the page has it: the last state from the server (LAST), the terminal in front
// (FRONT), the view shown (VIEW: "board" or "map"), the live sessions' ids (LIVE_IDS), the open build chains (CHAINS). Every view reads them; only
// their owners set them, through the setters (board.js: the state, the view; dialogs.js: the terminal in front).
// It imports nothing, so a view below the Board reads them without importing the Board.
let LAST = null, FRONT = {}, VIEW = "board", LIVE_IDS = new Set();
let CHAINS = new Set();  // the build chains open on the cards ("<card>|<chain url>"), kept in this browser; sessions.js owns it
function setChains(x) { CHAINS = x; }
try { CHAINS = new Set(JSON.parse(localStorage.getItem("mc.chains") || "[]")); } catch (_) {}
function setLast(d) { LAST = d; }
function setFront(f) { FRONT = f; }  // G58: the terminal in front, set by its owner
function setViewName(v) { VIEW = v; }
function setLiveIds(x) { LIVE_IDS = x; }

export {CHAINS, FRONT, LAST, LIVE_IDS, VIEW, setChains, setFront, setLast, setLiveIds, setViewName};
