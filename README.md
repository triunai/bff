# BFF: Built Fucking Fast

**The repository is the memory. The chat is just a process.**

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB)](#install)
[![TypeScript](https://img.shields.io/badge/osiris-TypeScript-3178C6)](plugins/osiris)
[![Node 24 (dev only)](https://img.shields.io/badge/node-24%20(dev%20only)-5FA04E)](#development)
[![MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Release](https://img.shields.io/github/v/release/triunai/bff)](https://github.com/triunai/bff/releases)

BFF is a composition layer for running coding agents without losing the plot. It is not another agent harness. It sits on top of tools that already do their jobs and shows, in one place and with evidence, where your work stands:

- beads for work state (BFF reads it and never keeps a second task database),
- herdr and Gas Town sessions for live panes,
- Claude Code (hooks, skills, subagents) and Codex for agent runs and transcripts,
- lefthook and GitHub Actions for gates,
- Agent Glass for a live, per-session cockpit (the one visual surface `bff start` and `bff glass` open; everything else is the terminal).

Those projects own their features and their credit. BFF adds three things on top: a view of the loop built from recorded evidence, a privacy boundary you can check, and one trusted-binary door for every child process it starts.

The shape of that loop (inputs, orchestration, harness, sandbox, model, testing, review, ship, hygiene) is the "software factory" shape described by Dex Horthy. BFF did not invent it; it tries to make each stage's state checkable.

## Status in 0.4.0: gates and the loop

0.4.0 adds gate recording, a cross-repo status and a read-only Factory loop and process view. Read this table before you rely on anything below it. Anything marked "not run live" passed its tests but has not been exercised in a running BB.

| Piece | State in 0.4.0 |
| --- | --- |
| `bff init / check / hydrate`, `bff check --run` | Shipped |
| `bff doctor`, `bff update`, `bff rollback`, `bff config` | Shipped |
| Harness mode: `bff harness init / check / refs / kit`, `bff config set mode harness` | Unreleased (on `main` after 0.4.1). Tested in temp git repos; not yet run inside a real lefthook hook |
| `bff herdr`, `bff start`, `bff glass`, `bff osiris setup / update` | Shipped. `bff glass` and the Agent Glass launch paths are tested with mocks only; not run against a real Agent Glass |
| `bff osiris factory / worktrees / prune` (terminal apps) | Shipped. `prune` is a dry run unless `--apply`. `factory` is **off by default** (`bff config set factory.enabled on`); `worktrees`, `prune` and `procs` are always on |
| Gate recording: `bff gates scan / status / ci / mark / wire` | Shipped. `scan` and `ci` write only under the repo's git directory; `mark` never lets a recording failure change the exit of the hook it wraps (the wired line also keeps the hook's own exit code); `wire` only prints lefthook lines. Not run against a live lefthook in this release |
| `bff status [--repo P]... [--all] [--json]` (spec in [docs/status-format.md](docs/status-format.md)) | Shipped. Asks the bundled Osiris `loop --once --json` per repo; with no node, no plugin or a failing app a repo gets a gates-only entry and the command still exits 0 |
| Osiris reads gate files, Factory loop, read-only process feed | In the bundled Osiris 0.4.0. Feeds with no input (incidents, spine threads, leases, or a missing `ci.json`, gates manifest or `.beads`) show "not connected", never zero |
| Factory loop panel and Processes panel in BB, `bff osiris procs`, `osiris-tui loop --once` | Shipped (read-only; nothing kills a process). Panels not run live in BB. The LOOP tab in `osiris factory` (key `l`) is shipped, tested with fixtures only. The Factory loop in `bff status` and the Factory panels in BB are off by default too: the loop is skipped and labelled disabled, and the panels are unchanged and not audited. Agent Glass: counts only, see [docs/agent-glass.md](docs/agent-glass.md) |
| Full agent lineage, manual terminal (PTY) recording, enforced hooks and CI adoption, live Beads / Gas / DSH adapters | Not implemented |
| Windows | `bff`, `doctor`, `update`, `check` and the terminal apps run on Windows CI. `herdr` has a Windows build: `bff doctor` detects it and `bff start` opens it in a Windows Terminal tab. BB and `caffeinate` do not run on Windows |

The gate formats are public and pinned by fixtures: [docs/gates-format.md](docs/gates-format.md). [CHANGELOG.md](CHANGELOG.md) is the exact record of what each release shipped; [docs/roadmap.md](docs/roadmap.md) lists candidates, not commitments.

### Which integrations are proven

"Proven" here means exercised by a test in this repository or a CI job, not that it works on every setup.

| Integration | Proven | Not proven |
| --- | --- | --- |
| Claude Code and Codex transcripts | `bff herdr` reads recent local transcripts and writes metadata only (tests) | Which herdr pane a session ran in; BB thread identity |
| beads | Osiris reads it through its CLI (`bd --json`) in the Work surface | Write adapters; live evals |
| lefthook, GitHub Actions | Scan, run log and CI snapshot, against copies of real config files (fixtures) and `bff gates` end to end in a temp git repo | A recorded gate in a real repo with a real lefthook; `gh` against live GitHub |
| herdr / Gas Town | herdr is detected and installable by `bff doctor`; `bff start` asks for a herdr session | Gas Town adapters (opt-in experiments, untested live) |
| Agent Glass | Counts of hook commands from fixtures; a loopback-only link setting; `bff glass` and `bff start` launch plans with mocked processes | Anything against a real Agent Glass install, Agent Glass on Windows |
| BB | Plugin install and update through BB's public plugin SDK, tested baseline BB 0.45+ with SDK 0.6.15 | Newer BB versions |

## Install

**Prerequisites:** Python 3.9+, Git and `curl`. For Osiris you also need [BB](#what-osiris-is), installed separately. No account, no `sudo`; everything lands in your user directory, and the installer verifies `SHA256SUMS` before it installs.

macOS and Linux:

```sh
curl -fsSL https://raw.githubusercontent.com/triunai/bff-install/main/install.sh | sh
```

Windows (PowerShell 5.1 or 7, no admin; installs to `%LOCALAPPDATA%\bff` and writes a `bff.cmd` shim):

```powershell
irm https://raw.githubusercontent.com/triunai/bff-install/main/install.ps1 | iex
```

Re-running either line updates in place. They offer to add the bin directory to your `PATH` (and print the line if you decline), then run `bff osiris setup`. The scripts live in [triunai/bff-install](https://github.com/triunai/bff-install); read them first, they are short.

Prefer download first, then run:

```sh
curl -fsSLO https://raw.githubusercontent.com/triunai/bff/v0.4.1/install.sh
sh install.sh
bff doctor     # what is present, what is missing, what it would do
```

The bootstrap downloads the tagged release archive, verifies its checksum and file inventory, keeps the release under `~/.local/share/bff/releases/`, exposes `~/.local/bin/bff`, and does not edit your shell startup files. Checksum and archive share GitHub's publisher trust boundary; this is not an independently signed distribution. Rehearse without touching the normal prefix with `sh install.sh --prefix /tmp/bff-test`.

Keep it current with `bff update` (`--check` only reports; `--require-attestation` refuses unless `gh` verifies provenance) and go back with `bff rollback`. `bff config list` shows the two settings, `update.check` (daily notice, default on) and `update.auto` (default off).

## What BFF does

Most agent work starts as a prompt and ends as archaeology. BFF expects each step to leave an artifact in the repository:

```text
intent -> hydrate -> contract -> owned lane -> evidence -> independent review -> fitness -> wrap
```

- **Doc-Spine.** Thread-aware durable project state in the repository, not in a context window.
- **`hygiene.md` router.** One file owns the order of operations. Skills execute it; they do not reinvent it.
- **Task contracts.** Objective, allowed files, non-goals, validation commands and stop conditions, written before the agent starts.
- **Fitness before confidence.** `bff check --run` executes the commands you declare in `.bff.json`. A green command is evidence, not proof of correctness.
- **Independent review.** The author does not approve their own work. A separate pass does.
- **A checked context graph.** `bff check` validates the bound spine; `bff hydrate` prints context for one workstream without changing files.

The chat is disposable. The spine, the contracts, the commits and the check output are not.

## Harness mode

The agent harness on its own: the doc spine, decisions and ADRs, lane files and commit links. No BB, no Osiris, no Agent Glass, no Node; it is Python and git.

```sh
bff harness init     # add the files this repo lacks; an existing file is never overwritten
bff harness check    # the spine, plus: every ADR is named by a decision, every "Promote: yes" names an ADR file
bff harness refs F   # commit-msg gate: an agent co-authored commit needs a Refs: trailer that resolves
bff harness kit      # print the lefthook and Claude Code lines to paste; writes nothing
bff config set mode harness   # bff start then runs the harness check and opens nothing
```

`init` adds, beside the `bff init` spine: `AGENTS.md` (the rules), `docs/adr/_template.md`, `docs/branch-ledger.md`, `docs/failure-modes.md`, `docs/ai/briefs/` (the ten-part contract) and `docs/ai/lanes/` (lane status files). A repo that already has a `.bff.json` keeps it, and the spine files it binds are left alone wherever they live; ADRs then sit in an `adr` folder beside the bound decisions file.

`refs` exempts human commits. A commit co-authored by a model must carry, in its last paragraph, `Refs: WS-02, D-014` (every id must exist: a `WS-NN` workstream, a `D-NNN` decision or an `ADR-NNN` file) or `Refs: none (<reason>)`. A repo with no `.bff.json` is an error, not a pass.

Limits: nothing is wired until you paste the `kit` lines, git hooks run on your machine only, and a hot state over 40 lines is a warning, not a failure. `mode` changes `bff start` only; every other command works as before. Not in this mode yet: a secrets scan, the fix-needs-a-test gate, a test-integrity check and a generated commit index.

## What Osiris is

Osiris is BFF's workbench, a plugin for **BB**, a separate desktop workbench app. BFF does not install BB; install it first if you want Osiris (the CLI works without it). The plugin ships inside the BFF release, so `bff osiris setup` installs it into BB with no separate download.

Osiris observes Claude Code and Codex tool calls so you can inspect what happened instead of accepting the agent's recollection of it: native-chat inspection, a searchable Toolcalls surface (`status:error`, `tool:Bash`, `provider:codex`, `duration:>5s`), traces, problem grouping, and a Work surface (board, dependency graph, "decisions waiting on you"). It is evidence-first: a shell exit code is an observation, not necessarily a failure.

Without BB, terminal apps run from the installed plugin and need Node 22.6 or newer: `bff osiris worktrees`, `bff osiris prune` and `bff osiris procs`. `bff osiris factory` is the same kind of app but the Factory is switched off by default; enable it with `bff config set factory.enabled on`.

```text
   your repository                              your machine
+--------------------------+            +-----------------------------+
| hygiene.md  (verb order) |            | Claude Code / Codex         |
| Doc-Spine   (state)      |            | agent lanes (own worktrees) |
| .bff.json   (checks)     |            +--------------+--------------+
+------------+-------------+                           | tool calls
             ^                                          v
             | bff hydrate / check          +-----------------------------+
             v                              | Herdr bridge: bff herdr     |
+--------------------------+                | bounded, metadata only      |
| BFF CLI (Python)         |                +--------------+--------------+
+--------------------------+                               v
                                            +-----------------------------+
 BB retained thread history ------------->  | Osiris (BB plugin, TS)      |
                                            | Work | chat | Trace | Calls |
                                            +-----------------------------+
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for the repo layout, the data BFF writes and the boundaries.

## The gate model

A gate is a check that can block or warn: a lefthook command, a GitHub Actions job, or a `.bff.json` check. The 0.4.0 design is that BFF writes plain metadata files under the repository's git common directory and Osiris only reads them, so the state shown is always a recorded run and never a guess. A gate with no record says "no runs" or "not wired", not "pass". A missing feed says "not connected", never 0.

A lefthook run is recorded only when you add `bff gates mark start/end` lines to that command (`bff gates wire --print` prints them; BFF never edits `lefthook.yml`). Without them a gate reads "not wired" or "no runs". The format, the Python modules and the TypeScript reducer are pinned by the same golden fixtures. Details, schemas and the privacy rules: [docs/gates-format.md](docs/gates-format.md).

## Privacy boundary

Metadata only: no message text, no command output, no commit subjects. Metadata exports exclude prompts, tool inputs and outputs, and credentials. `scripts/privacy_gate.py` scans the tree for personal paths and secrets and runs in the release workflow. Different evidence sources stay different until there is evidence they are the same thing.

## Reference

<details>
<summary><strong>Start the workbench</strong></summary>

```sh
bff start
bff start --print-plan   # the plan without execution
bff glass                # report Agent Glass and open it
bff glass --print        # report and print what would open; opens nothing
bff osiris --print-url   # the BB Osiris URL only (BB is now explicit, not the default)
```

`start` shows Agent Glass (the same path as `bff glass`) and requests an independent herdr session on supported platforms. It installs neither application. `bff glass` reports one of four states (absent, hooks-only, installed, unknown), then opens, in order: the loopback link you set with `bff config set glass.url http://127.0.0.1:<port>` (loopback http only), else the installed app (macOS: `/Applications/agentglass.app`; elsewhere only an `agentglass` executable in a trusted directory), else it prints what is missing and where to get Agent Glass (https://github.com/SirAllap/agentglass/releases). BB Osiris still works as `bff osiris`; it does not run on Windows. Agent Glass has no verified Windows or Linux install location, and its desktop app serves no browser port; none of this has been run against a real Agent Glass.

**The Factory is off by default.** `bff osiris factory` prints "The Factory is disabled" and exits 2, and `bff status` skips the Factory loop and says so. Turn it on with `bff config set factory.enabled on` (off again with `off`); with it on, behaviour is as before.

</details>

<details>
<summary><strong>Doctor: companion tools</strong></summary>

```sh
bff doctor              # inspect, plan, ask once
bff doctor --yes        # execute the plan
bff doctor --no-upgrade # install missing tools only
bff doctor --offline    # skip BFF's release check
bff doctor --json       # report only; machine-readable
```

`doctor` checks BFF, Herdr, Beads, OMC, OMX, BB and aeh, and reports Agent Glass (state plus where to get it; it never installs it). Where a package manager owns a tool it plans the install or upgrade (Herdr: brew; Beads: brew or npm; OMC and OMX: npm); BB and aeh stay manual. Each action is printed before it runs, run independently and verified afterwards. No `sudo`, no piped installers. It compares BFF's own version with the latest release and prints the install command; it never runs it.

</details>

<details>
<summary><strong>Observe Claude Code and Codex</strong></summary>

```sh
bff herdr                # keep running; choose Source -> Herdr / local provider capture in Osiris
bff herdr --once
bff herdr --latest 4
bff herdr --session <exact-session>
```

Osiris receives bounded snapshots of recent local transcripts every five seconds (minimum interval 5). Claude Bash calls and Codex `commandExecution` calls are observable. Herdr pane membership is not proven, and BB thread identity is not guessed. Retained-history caps, scan failures and unknown outcomes are reported as such.

</details>

<details>
<summary><strong>Adopt a repository</strong></summary>

```sh
bff init --repo /path/to/repo
bff check --repo /path/to/repo
bff hydrate --repo /path/to/repo --ws WS-01
bff check --run          # execute the argv checks named in .bff.json
```

`init` preserves existing files; an existing documentation system needs an explicit binding or migration. Installation never rewrites Git hooks, configures branch protection or enables CI; those stay your decisions. Canonical BFF skills live under `.agents/skills/bff-*`.

</details>

## Development

```sh
python3 -m unittest discover -s tests -q
npm ci
npm run test:osiris
python3 scripts/build-bff-release.py --output /tmp/bff-release
```

The terminal apps need Node 22.6 or newer at runtime (declared as `engines.node` in the root `package.json`); Node 24 is what the Osiris development tests are run on, and is not a runtime requirement. Osiris source and prebuilt assets live under `plugins/osiris`. The Python CLI is standard library only.

## Credits

- **Dex Horthy** for the software-factory shape the loop follows.
- **beads**, **herdr** and **Gas Town**, **Claude Code** and **Codex**, **lefthook**, **GitHub Actions** and **Agent Glass**: BFF composes with them, does not bundle them, and does not speak for them. See [PROVENANCE.md](PROVENANCE.md).

## License

MIT for BFF-authored code ([LICENSE](LICENSE)). Osiris carries its own notices for upstream components: [plugins/osiris/third_party/](plugins/osiris/third_party/). BB and Herdr are separate upstream products with their own licenses.
