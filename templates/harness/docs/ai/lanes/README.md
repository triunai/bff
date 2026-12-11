# Lane status files

Each lane commits one file here, `<lane>-status.md`, at the end of its run. It is the lane's report; the lead reads it and then checks it against git. A lane never writes the spine files: it proposes decisions and board changes here, and the lead folds them in.

A status file holds:

- Branch, base sha and head sha.
- The commits, one line each.
- Each validation command and its result, copied from the output, not retyped.
- Deviations from the brief, and why.
- Proposed decisions (the lead mints the numbers).
- What I could NOT verify, and what would settle it.

The lane's reply in chat is one line: `WROTE docs/ai/lanes/<lane>-status.md`.
