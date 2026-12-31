// G61 (#745), ARCH-19: the board as the page has it: the last state from the server (LAST), the terminal in front
// (FRONT), the view shown (VIEW: "board" or "map"), the live sessions' ids (LIVE_IDS). Every view reads them; only
// their owners set them, through the setters (board.js: the state, the view; dialogs.js: the terminal in front).
// It imports nothing, so a view below the Board reads them without importing the Board.
let LAST = null, FRONT = {}, VIEW = "board", LIVE_IDS = new Set();
function setLast(d) { LAST = d; }
function setFront(f) { FRONT = f; }  // G58: the terminal in front, set by its owner
function setViewName(v) { VIEW = v; }
function setLiveIds(x) { LIVE_IDS = x; }

export {FRONT, LAST, LIVE_IDS, VIEW, setFront, setLast, setLiveIds, setViewName};
