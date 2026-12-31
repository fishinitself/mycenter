// G61 (#745): the board's config as the page has it (/api/state's cfg and what it says of the file), set as a state
// comes. It imports
// nothing: the texts (i18n.js) and the base (util.js) read it, so neither has to import the other's layer (ARCH-19).
let CFG = {issue_bases: []};
function setCfg(c) { CFG = c; }  // G58: the board's config for the page, set here
// what the state says of the config file: a change made outside (CFGCH), the file's mark (CFGVER), its problems (CFGPROB)
let CFGCH = null, CFGVER = null, CFGPROB = [];
function setCfgNews(ch) { CFGCH = ch; }
function setCfgVer(v) { CFGVER = v; }
function setCfgProb(p) { CFGPROB = p; }

export {CFG, CFGPROB, CFGVER, setCfg, setCfgNews, setCfgProb, setCfgVer};
