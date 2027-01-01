// G61 (#745): what an object is (a pull request, an issue, a mail, a chat, a build, a meeting, an item) and what can be
// done with it, decided once for every view (#626, M-0o): its type, the key of its open word, the tasks it names and
// its actions. No DOM, no words (ARCH-11): the view words the key and makes the links. The page's scripts import it as Objects.
const OBJ_OPEN = {pr: "rsOpenPr", issue: "rsOpenIssue", mail: "rsOpenMail", chat: "rsOpenItem", build: "rsOpenItem", meeting: "rsOpenItem", item: "rsOpenItem"};
// o: an object as a source or a session names it ({type, src|kind, key, state, to, refs}) ->
//   {type, open: its open word's key, related: the keys of the tasks it names (a key is not a task), issue: a session
//   can be set up for it by the issue dialog (a Jira issue), fix: Fix it (a failed build), reply: Reply (a Teams chat
//   the board can write to)}
function objectOf(o) {
  const type = OBJ_OPEN[o.type] ? o.type : "item";
  const open = type === "chat" && (o.src === "teams" || o.kind === "teams") ? "rsOpenTeams" : OBJ_OPEN[type];
  const related = (o.refs || []).filter(r => r.type === "issue" && r.key).map(r => r.key);
  const issue = type === "issue" && (o.src || "jira") === "jira" && !!o.key;
  const fix = type === "build" && o.state === "failed", reply = open === "rsOpenTeams" && !!o.to;
  return {type, open, related, issue, fix, reply};
}

const api = Object.freeze({of: objectOf});
export default api;
