// G61 (#745): the board's config as the page has it (/api/state's cfg), set once a state comes (setCfg). It imports
// nothing: the texts (i18n.js) and the base (util.js) read it, so neither has to import the other's layer (ARCH-19).
let CFG = {issue_bases: []};
function setCfg(c) { CFG = c; }  // G58: the board's config for the page, set here

export {CFG, setCfg};
