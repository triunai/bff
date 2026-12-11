# Branch ledger

One row per live branch or worktree. Add the row BEFORE `git worktree add` or `git switch -c`; delete it when the branch merges or is abandoned. This is not history: that is the journal and git. A lane edits only its own Status cell; the lead owns the rest.

Before deleting a branch, prove nothing is left on it: `git log <main>..<branch>` prints nothing.

| Branch | Worktree path | Base sha | Owner (lane) | WS | Status |
| --- | --- | --- | --- | --- | --- |
| `main` | repo root | - | lead | - | integration branch; the only tree that writes spine files |
