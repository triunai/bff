# Agent rules

These rules bind every coding agent in this repository, whatever tool runs it. `hygiene.md` owns where things live and the order of each verb; this file owns the rules. Date a rule when you add one.

## North star

An agent's report is a claim. Git, a fresh test run and the running product are the evidence.

- Read the output of a command, not its exit code. A tool can exit 0 and do nothing.
- A review is evidence, not a verdict: check each finding at its `file:line` before acting on it.
- Unknown stays unknown. Never guess, and never count a gap as zero.
- Verify the premises you were handed against the repository, and end every report with "What I could NOT verify, and what would settle it".

## Hard rules

1. **One writer per fact.** Only the lead writes the spine files (board, hot state, decisions, backlog, journal, seed) and mints `WS-NN`, `D-NNN` and `ADR-NNN` ids. A lane proposes them in its report.
2. **Board first.** An ask becomes a board row before work starts. An ask held only in chat is lost when the context clears.
3. **A contract before a lane.** No agent is dispatched on a request. Write the ten parts first (`docs/ai/briefs/README.md`).
4. **One worktree per write lane**, from an explicit base sha, with a row in `docs/branch-ledger.md` written before `git worktree add` and deleted when the branch merges.
5. **Commit by pathspec** (`git add -- <paths>`, then `git commit -- <paths>`). Never `git add -A` in a shared tree, never amend there, never force, never `--no-verify`.
6. **Agent commits carry a `Refs:` trailer** in the last paragraph, naming ids that exist: `Refs: WS-02, D-014`. No work item applies: `Refs: none (<reason>)`. `bff harness refs` checks it at commit-msg.
7. **Capture a decision the turn it settles**, as a `D-NNN` entry. Promote it to an ADR (`docs/adr/_template.md`) when it changes architecture, a public contract, the data model, the security posture or a cross-cutting convention.
8. **Pin every catch.** A High or Medium review finding closes only with a regression test, a type or a check that fails without the fix.
9. **Author and reviewer are separate.** The lead coordinates and never approves its own lanes. A reviewer that could not run is recorded as owed; nobody invents its verdict.
10. **A trap found is a trap written down** the same turn, in `docs/failure-modes.md`, then turned into a check.
11. **Pass the model explicitly** on every dispatch. A sub-agent inherits its parent's model, and that is how an expensive run happens.
12. **Write state out before the context fills**, then restart from the files (`bff hydrate`).

## What enforces these

Nothing, until you wire it. `bff harness kit` prints the lefthook and Claude Code lines; `bff harness check` and `bff check --run` are the machine checks. Git hooks run on your machine only. A rule with no check beside it is held by habit: say so when you rely on it.
