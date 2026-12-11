# BFF and Osiris

BFF is the installable SDK. Osiris is its BB-first workbench. Current release stage is bootstrap plus the BB workbench and separate Toolcalls explorer; full fleet lineage and landing are staged evolution.

BFF is a composition layer, not another harness. It reads beads for work state, herdr and Gas Town for panes, Claude Code and Codex transcripts for runs, lefthook and GitHub Actions for gates, and links to Agent Glass for a live cockpit. It does not replace any of them. Dex Horthy's software-factory shape is the model for the Factory loop.

Normal work is Work list | native chat | contextual Changes. Recorded ancestry will enhance the current list when its source joins are implemented. Trace temporarily replaces the right workbench, preserving conversation and selected workflow. Problems direct attention to recorded failures. Current search filters recorded call metadata. Agent/file/evidence navigation and user-resizable regions remain planned; native host geometry stays host-owned.

Work ancestry, tool timing, task dependencies and Doc-Spine links are distinct relations. Recorded spawn edges are not inferred causality. Completed execution is not independently verified landing. Current workspace changes are not automatically this-agent/this-turn authorship.

The repo owns scope, decisions, evidence and process ordering. hygiene.md is the canonical procedure router. Skills execute it; one orchestrator writes spine state and mints numbers. Obsidian supplies selected additive learning, with provenance and reviewed promotion. Derived views are generated rather than manually duplicated.

Runtime task state stays in an explicitly selected backend. BFF does not create another mutable task database beside an existing authority. Beads/Gas/DSH adapters remain opt-in experiments until tested live.

The self-healing loop uses actual project checks, independent seam review, reproduced findings, verified fixes and invariant pins. Fitness tests assert a nonempty corpus and fail on deliberately broken inputs. Local receipt, completed independent review and remote CI proof remain distinct.

Telemetry must reveal retained-history caps, missing identities, scan failures, unknown outcomes and timing provenance. No complete-fleet percentage without a known denominator; no recovered/root-cause labels without supporting evidence. Selected diagnostics are transient; metadata exports exclude prompts, tool inputs/outputs and credentials.

## Harness mode

`bff harness` is the harness with nothing else attached: `init` adds the files a repo lacks (never overwriting), `check` adds the decision to ADR links to the spine check, `refs` is the commit-msg gate that ties an agent commit to an id that exists, and `kit` prints hook lines. It is one module (`bff/harness.py`) plus `templates/harness/`; it starts no process of its own and reads only the files the profile binds and the `adr` folder beside the decisions file. With `mode` set to `harness`, `bff start` runs the check and launches nothing.

## Gates and the Factory loop (0.4.0)

BFF writes gate metadata; Osiris only reads it. The files live under the git common directory (`<git-common-dir>/bff/gates/`) so every worktree of a repo shares one record and nothing is committed or pushed: `manifest.json`, `runs.jsonl` and `ci.json`. Command output, commit subjects and `run:` text are never stored. A gate shows a state only from a recorded run; a missing feed is "not connected", never zero. Formats and reducer rules: [docs/gates-format.md](docs/gates-format.md). Cross-repo status without BB: [docs/status-format.md](docs/status-format.md).

In 0.4.0 `bff gates scan | status | ci | mark | wire` and `bff status` are wired into the CLI, and the bundled Osiris reads the gate files for its Factory loop and Processes panels (read only). The LOOP tab in `osiris factory` (key `l`) is shipped; Agent Glass pairing ([docs/agent-glass.md](docs/agent-glass.md)) is counts only; `bff glass` and `bff start` show it. The Factory views are off by default (`factory.enabled`). Every child process BFF starts goes through one trusted-binary door (`bff/trusted_bin.py`).
