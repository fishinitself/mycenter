// ARCH-17, G58 (#735): the page's start. Every script above only declares what it has and sets up its own data; what
// it does once at the start (wiring the page, the first loads) is its start function, called here in the scripts'
// order once all of them are read.
startInbox(); startBoard(); startSettings(); startDialogs(); startSearch(); startSummary();
