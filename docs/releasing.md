# Making a release

How MY CENTER is released. [Back to the guide](guide.md#releases-and-updates)

## Versions

- **`main`** gets every merged pull request. Each one adds one to the last part of the version in
  `.claude-plugin/plugin.json`: `0.2.1`, `0.2.2`, … (the builds after release `0.2`).
- **`release`** gets only releases. A release's version has two parts: `0.2`, `0.3`, … The next one is the minor
  part of `main`'s version plus one: with `main` at `0.3.14`, the next release is `0.4`.
- After a release, the next pull request to `main` sets the version to `<release>.1` (after `0.3`: `0.3.1`).
- Claude Code compares the version string to see an update; the board's own checks compare versions as numbers.

## Steps

1. **Pick the commit.** The head of `main`, green in CI, tried on a real board for a while.
2. **Release notes.** The merged pull requests since the last release:
   `gh pr list --state merged --search "merged:>YYYY-MM-DD" --json number,title`.
   Write them for the people who use the board, grouped (Sessions, Radar, Setup, Updates, Fixes), in plain words: what
   changed for them, not how. Leave out what only touched tests, CI or the demo.
3. **Move `release`** to the picked commit, through a pull request like any change:
   - a branch from that commit, `release-0.N`, with one commit: the version `0.N` in `.claude-plugin/plugin.json`;
   - `git merge -s ours origin/release` in that branch: `release` becomes exactly that commit and the version, and the
     pull request has no conflicts (0.2 was squashed into `release`, so its history differs from `main`'s);
   - a pull request from it into `release`; merge it once CI is green, as a merge commit (not squashed), so the next
     release follows `main` the same way.
4. **Tag and publish:** `git tag v0.N <release's head>`, push the tag, then
   `gh release create v0.N --target release --title "MY CENTER 0.N" --notes-file notes.md`.
5. **Next on `main`:** the next pull request sets the version to `0.N.1`.

Users of the `release` channel learn of it from the board itself: within a day its strip says "MY CENTER 0.N is out",
with the release notes and **Update** (CFG-18). With Claude Code's auto-update on, they get it at their next Claude Code
session, and the strip offers "Restart now" meanwhile.
