# Briefs

One file per lane, written by the lead before the lane starts and kept afterwards. A brief is a contract, not a request. The skill `.agents/skills/bff-agent-task-contract` is the long form; these are the ten parts every brief holds.

| # | Part | What it holds |
| --- | --- | --- |
| 1 | Objective | One outcome |
| 2 | Current state | With `file:line` |
| 3 | Desired state | What is true afterwards |
| 4 | Allowed files | What this lane owns; everything else is off limits |
| 5 | Architecture rules | The rules that bind this change |
| 6 | Acceptance criteria | Yes or no answers only |
| 7 | Validation commands | Literal, ready to paste |
| 8 | Non-goals | What the lane must not do |
| 9 | Stop conditions | When to stop and report |
| 10 | Commit slices | The order of the commits |

Every brief also says: the base sha and the model, verify these premises against the repository before you start, and end your report with "What I could NOT verify, and what would settle it".

A lane works in three phases: inspect, execute, then validate and report deviations.
