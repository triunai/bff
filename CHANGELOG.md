# Changelog

All notable changes to BFF are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Versioning policy: [Semantic Versioning](https://semver.org/). While BFF is 0.x, a minor bump (0.Y.0) may change CLI behaviour or the install layout and a patch bump (0.1.Z) is additive or a fix. `bff/__init__.py` is the single version source; see `scripts/release.py`.

## [Unreleased]

### Added
- Harness mode, the agent harness without BB, Osiris or Agent Glass (Python and git only):
  - `bff harness init [--repo P]` adds the files a repo lacks and never overwrites one: the `bff init` spine plus `AGENTS.md`, `docs/adr/_template.md`, `docs/branch-ledger.md`, `docs/failure-modes.md`, `docs/ai/briefs/README.md` and `docs/ai/lanes/README.md`. An existing `.bff.json` is kept and the spine files it binds are not written. Unlike `bff init`, it works in a repo that already has some of these files.
  - `bff harness check [--repo P]` runs the spine check and adds two rules: every `ADR-NNN-*.md` in the `adr` folder beside the decisions file is named in that file, and every `Promote: yes` in a decision names an ADR file that exists. Exit 1 on a finding. A hot state over 40 lines is a warning only.
  - `bff harness refs <commit-msg-file>` is a commit-msg gate: a commit with a `Co-Authored-By` naming a model needs a `Refs:` trailer in its last paragraph whose ids all exist (`WS-NN`, `D-NNN`, `ADR-NNN`), or `Refs: none (<reason of ten characters or more>)`. Human commits, merges, reverts, fixups and squashes are exempt. A repo without a `.bff.json` exits 2.
  - `bff harness kit` prints the lefthook and Claude Code lines to paste; it writes nothing.
  - `bff config set mode harness` (default `full`): `bff start` then runs the harness check and opens nothing. No other command changes.
  - Not run inside a real lefthook hook yet; tested in temp git repos (`tests/test_harness.py`).
- `bff glass [--print] [--repo P]`: shows Agent Glass, the one visual surface. It reports one of four states (absent, hooks-only, installed, unknown) from a Python port of the Osiris plugin's detection (hook commands counted in `~/.claude/settings.json`, `<repo>/.claude/settings.json` and `settings.local.json`; counts only, never its payload store), then opens the loopback `glass.url` if set, else the installed app (macOS `/Applications/agentglass.app`; an `agentglass` executable in a trusted directory elsewhere), else says what is missing and links https://github.com/SirAllap/agentglass/releases. Not run against a real Agent Glass: it is not installed on the machine that wrote this, and its Windows and Linux install locations are unverified.
- `bff config`: `glass.url` (loopback `http://127.0.0.1:<port>` or `http://localhost:<port>` only, empty clears) and `factory.enabled` (default off).
- `bff doctor` prints an Agent Glass row (state, and the release link when it is not installed). It reports only and never installs it.
- `bff guard`: a safe-command guard for agent shell tools, meant as a Claude Code PreToolUse hook. It reads the hook payload on stdin and exits 2 for force push, `--no-verify`, `reset --hard`, forced worktree removal, a download piped into a shell, recursive world-writable permissions, printing an env file, and recursive deletes outside build directories. It covers bash, cmd and PowerShell spellings and is pure Python, so one hook line works on Windows, macOS and Linux. Anything it cannot read is allowed.
- Check tiers: a `.bff.json` check may be `{"argv": [...], "tier": "quick"|"full"}` (a plain argv list stays valid and means full). `bff check --run --tier quick|full` runs the quick checks or all of them; with no `--tier` it runs everything as before, and a quick run with no quick checks says nothing ran. `bff gates wire --kit` prints a starter kit to paste (never installs it): a pre-commit quick entry, a pre-push full entry, the Claude Code `bff guard` hook, and, when the repo has a `package.json`, example fallow checks.

### Changed
- `bff start` now shows Agent Glass (the `bff glass` path) instead of opening BB Osiris first; the Herdr session request is unchanged. `bff osiris` still opens BB explicitly.
- The Factory is off by default (`factory.enabled`). `bff osiris factory` prints one line saying it is disabled and how to enable it, and exits 2; `bff status` skips the Node Factory loop and returns the gates-only entry labelled "The Factory loop is disabled" (`"factory": "disabled"` in `--json`). Turn it on with `bff config set factory.enabled on`; behaviour is then as before. Nothing was deleted and the BB panels are unchanged. `bff osiris worktrees | prune | procs` are not the Factory and stay on.
- The Windows CI smoke step first asserts the disabled refusal (exit 2 and the how-to-enable line), then enables the setting and runs `factory --once` for real, so both paths stay covered.

### Fixed
- Windows: the `bff.cmd` launcher ended in `& exit /b`, which handed the caller exit code 0 on real Windows whatever `bff` returned (found by the Windows CI smoke step that expects `bff osiris factory` to exit 2). On Windows `bff guard`, `bff check --run` and `bff gates` therefore never failed a hook or script. The launcher now ends in its own `exit /b %ERRORLEVEL%` line. Affected: every release with the Windows launcher, v0.2.0 through v0.4.1. Existing Windows users: run `bff update` (activation rewrites `bin\bff.cmd` from the new release) or re-run the installer; until then do not rely on exit codes from `bff.cmd`.

## [0.4.1] - 2026-11-29

Bundled Osiris is unchanged (0.4.0, 5cbb29a, stage stable.3).

### Fixed
- Release: the `privacy` job's archive scan now matches archive members against the repo-relative allowlist (the `bff-<ver>/` prefix is stripped), so accepted hits no longer block a release. The v0.4.0 tag's release run failed here, so it never built, attested or drafted, and `bff update` from an earlier release refuses v0.4.0 (no provenance attestation). 0.4.1 is the first 0.4.x release with an attestation; update to it instead of 0.4.0.

## [0.4.0] - 2026-11-29

Bundled Osiris is now 0.4.0 (5cbb29a, stage stable.3).

### Added
- `bff gates scan | status | ci | mark | wire`: scan the gates a repo declares (lefthook, GitHub workflows, harness.json, `.bff.json`), record gate runs, snapshot GitHub Actions through `gh`, and print lefthook lines that record runs. Files live under the repo's git directory. `mark` never lets a recording failure change the exit of the hook it wraps (the wired line also keeps the hook's own exit code); `wire` only prints.
- `bff status [--repo P]... [--all] [--json]`: one cross-repo status that works without BB. It runs the bundled Osiris `loop --once --json` per repo and falls back to a gates-only entry when node, the plugin or the app is missing.
- `bff osiris procs [--json]`: a read-only list of your own dev servers and test hosts with a stop / check / keep verdict. It never kills or signals anything.
- Bundled Osiris 0.4.0: a LOOP tab in `bff osiris factory` (key `l`: the loop summary plus one row per gate, read only while the tab is open), the Factory loop (ten tiles, gates line, next steps) as a BB panel and as `osiris-tui loop --once`, a Processes panel, a bounded gates reader (cached 10 s per repo), Agent Glass detection as counts only, and the Blast fix.

### Known limits
- Not run live in BB: the Factory loop and Processes panels. Not run against a real lefthook or live GitHub: `bff gates`.
- The LOOP tab was checked with fixtures and golden frames only; no interactive terminal session was run. At 80x24 the LOG shows one line less, because the key legend now wraps by one row.
- Factory loop feeds now read live: work, fleet, herdr panes, worktrees, drift, health, files and Agent Glass counts. Feeds shown as "not connected", never zero: leases, the testing station (no gate wired), and any feed whose input file is missing (no `ci.json`, no gates manifest, no `.beads` directory, no incidents ledger, no spine index). Incidents and spine threads are read when their files exist. `bff status` shows "not scanned" instead of zero counts when a repo has no gates manifest. Fleet can miss the 2 s deadline on a cold start. The worktree safe-to-prune count does not protect the installed plugin directory, so it can be one too high, and a worktree with a live pane and an old commit counts as dirty or stale, not active. The Processes view has no lane join, so it never offers a "stop" verdict. `bff status --all` runs repos one after another (up to 60, 30 s each) with no progress output. If `release.py --publish` creates the release first, the CI draft job skips, so the CI-built `install.sh`, `install.ps1` and `compat.json` are not attached to that release. Loop feed caches in the Osiris server are not size-capped per repo.

### Fixed
- Windows: Herdr is no longer treated as unavailable on Windows. It has a Windows build (installed to `%LOCALAPPDATA%\Programs\Herdr\bin`), so `bff osiris setup` detects it and shows its version, `bff doctor` gives a real install instruction (the installer at `https://herdr.dev/install.ps1`) instead of "no Windows build", and `bff start` launches it in a Windows Terminal tab (or a cmd window). That folder is now in the fixed directory lists in `trusted_bin.py` and `osiris_tui.py`.
- Bundled Osiris: private tracker ids and a private folder path are gone from comments in `scripts/safety-scan.mjs` (comments only), so the public export gate no longer flags them. The one remaining hit is the copyright holder name in `LICENSE`.
- The release version rewrite now moves each rewritten file's mtime into a later whole second, so a same-size `0.3.1` -> `0.3.2` rewrite can no longer leave a stale `.pyc` that every test (and every interpreter it spawns) trusts. This covers timestamp-based bytecode (Python's default); `unchecked-hash` pycs ignore source changes by design and are not covered. The new mtime is verified after it is set and advanced if the filesystem rounds it back (FAT), failing loudly if it cannot move.
- The Windows CI jobs now have timeouts (the unit step 15 minutes), so a hung run fails fast.
- CI: `ubuntu-latest` moved to Ubuntu 26.04, which has no Python 3.9 build in `actions/setup-python`, so the 3.9 Linux leg now runs on `ubuntu-24.04` (in `tests.yml` and `release.yml`); 3.12 stays on the newest image. The no-`gh` installer test now checks links with `os.path.lexists`, so dangling links in `/usr/bin` no longer break it.
- Windows: Node and BB installed through nvm-windows are now found. nvm-windows keeps its versions in `%LOCALAPPDATA%\nvm\v*` and links the active one at `C:\nvm4w\nodejs` (`NVM_SYMLINK`); the version folders were not searched, so `bff osiris setup` reported Node and BB as missing and the version probes were refused under the default policy. The version folders are now in the fixed directory lists in `trusted_bin.py` and `osiris_tui.py`. The `C:\nvm4w\nodejs` link itself is deliberately not listed: it sits under `C:\`, where any signed-in user can create or replace folders by default.
- One Blast worker cap: the dispatch dialog no longer shows the 6-worker team cap beside the 9-worker blast count.
- The Gate blast only takes built beads (status in progress); open beads that carry a review label are no longer blasted. Pinned by `tests/osiris/blast-gate.test.ts`.
- `scripts/privacy_gate.py` now exits 0 on this repository: the recorded home path in `evidence/doctor-fix-2026-10-05.md` is redacted, so the release `privacy` job no longer blocks the tag build. The D4 history rewrite is still pending (out of scope here); the old path remains in git history.
- The release workflow's draft job now skips creating a draft when `scripts/release.py --publish` has already created the release for the tag, instead of failing on the duplicate.

## [0.3.2] - 2026-10-12

Bundled Osiris is now 0.3.2 (711e1fa).

### Fixed (bundled Osiris 0.3.2)
- Cost cards are back on the Overview, even when no tracker is set up.
- The dispatch dialog finds your installed agent programs again.
- "Open full list" now opens the Agents list.
- The transcript check no longer times out.
- Factory: hovering no longer makes the strip jump.

### Changed (bundled Osiris 0.3.2)
- The calendar day view is ordered log, workstreams, neighbouring days, decisions, commits.
- One right-side panel replaces the bottom strip.
- The animated Factory floor is the default again.

### Added (bundled Osiris 0.3.2)
- A "Choose a tracker" button.
- Factory: a clean tree strip, and a Blast button per silo that prefills a team dispatch and asks you to confirm before it runs.

## [0.3.1] - 2026-10-11

Bundled Osiris is now 0.3.1 (c8aa44e).

### Fixed (bundled Osiris 0.3.1)
- Osiris no longer freezes BB on large transcript histories. The cost, telemetry and fleet reads are incremental, async and budgeted, and cost shows "stale since ..." instead of "missing" while a read catches up.

### Added (bundled Osiris 0.3.1)
- A live mod feed and a 5-hour / weekly plan-window tile with a run-out forecast.
- Loop and flip-flop signals, plus metadata-only message rows, from the osiris-bridge mod.
- An outbound fleet pager, OFF by default. Free channels only: ntfy or Telegram, configured in Osiris settings.

## [0.3.0] - 2026-10-11

Osiris now ships inside the bff release, so one install gets bff and the Osiris workbench for BB.

### Added
- Osiris 0.3.0 is bundled in the release archive (`plugins/osiris`, covered by `SHA256SUMS` and the release manifest) and `compat.json` is `published: true`, source `bundled`. `bff osiris setup` copies it to `<bff data dir>/osiris/osiris-<version>-<id>`, verifies every file against the release manifest, then runs `bb plugin install` on that copy, so a bff update or prune never strands BB on a deleted release path. An existing dev-channel path install is left alone unless `--switch-to-release`.

### Fixed (bundled Osiris 0.3.0)
- The Day tab no longer spins forever on "Loading commits…" when the BB host is overloaded: the commit load gives up after 20 seconds with a clear "host is busy, press Refresh" error, and the repo allowlist build has deadlines and runs once at a time.
- A busy host is reported as "could not check" in the seam report, never as "not allowed" (no more false red seams under load); a timeout never admits a repo.
- Model prices: Sonnet 5.5 cache reads are $0.10 per million tokens (they were counted at $0.20), and Haiku 5.5 is priced, including its higher rate for prompts over 100,000 tokens.

### Changed
- macOS and Ubuntu CI run the tests with a private, trusted Python interpreter, so the trusted-binary rules pass on GitHub's runners without being loosened.

## [0.2.1] - 2026-10-11

Native Windows is now proven on real `windows-latest` runners (Windows PowerShell 5.1 and PowerShell 7, Python 3.9 and 3.12): install, activation, `bff doctor`, `bff osiris prune` and `bff osiris factory`. The one-line installers need no login.

### Fixed
- Windows: every text read and write names UTF-8 (the locale codec crashed the release build and `bff update` on non-ASCII); checksums, manifests and version pins are written byte-exact so Windows never turns LF into CRLF inside a hashed file.
- Windows: `bff doctor` and `bff update` crashed when they ran a `.cmd` tool such as `npm.cmd` (the default trust policy was never built for the cmd.exe wrapper).
- Windows: `bff check --run` refused an absolute program path such as `C:\Python\python.exe` (it only recognised `/`).
- Windows: `bff herdr` and the launcher writer called `os.fchmod`, which does not exist there.
- The privacy gate no longer flags invented Windows fixture profiles or documentation placeholders; the one recorded real hit is still reported.

### Changed
- `install.sh` and `install.ps1` in `triunai/bff-install` download the public release over HTTPS (no `gh`, no login); `gh` is used only when installed and signed in. Checksum verification is unchanged and mandatory.
- The `windows` workflow is blocking and installs through the real scripts; the `tests` workflow no longer tolerates a Windows failure.
- Tests whose fixture only exists on POSIX (shell-script fakes, symlink and permission-bit assertions, `execve`) are skipped on Windows with a stated reason (`tests/winskip.py`); the Windows rule for each has its own test.

## [0.2.0] - 2026-10-07

Highlights: a one-line installer through `gh`, native Windows install (untested on real Windows), trusted binaries, the Osiris terminal commands, `bff osiris prune --apply`, and a launcher that attaches your default herdr session.

### Added
- One-line install for the private repository: `install.sh` and `install.ps1` download the release through `gh`, verify `SHA256SUMS`, and offer to add the bin directory to `PATH` (copy-paste lines at the top of the README).
- `bff osiris prune --apply` removes the worktrees the Osiris plugin classifies SAFE. The plugin only plans; each entry is re-checked right before removal (clean, every commit on a remote or main, not locked, not the main worktree, not the installed plugin or the newest three installs), removed with plain `git worktree remove` (never forced), then `git worktree prune`. Branches are never deleted. Dry run by default; `--apply` asks y/N unless `--yes`.
- Trusted binaries: `bff/trusted_bin.py` is the one place that finds and starts a program (fixed directories, ownership and permission checks, minimal environment, no PATH walk). A fitness test fails on any other `subprocess` or `shutil.which` use.
- `bff init` ends with `Next: edit hygiene.md, run bff check, then bd init` (printed on stderr; stdout stays JSON).
- `bff config set update.auto true` prints a one-line warning and how to undo it; `bff config --help` explains `update.check` and `update.auto`.
- `bff osiris setup` and `bff osiris update` exit 4 (not 3) when Osiris is not publicly released yet. Exit 3 still means a prerequisite is missing. The setup plan says what a missing `bd` or `herdr` is needed for.
- Native Windows install: `install.py` stages under `%LOCALAPPDATA%\bff` and activates with an atomically replaced `bin\bff.cmd` shim (ownership marker `REM bff-owned release=<id>`; no symlink), `bff update`/`rollback` read it, and `install.ps1` no longer stops at `PREVIEW: use WSL`. Covered by simulated-OS tests; NOT yet verified on real Windows: cmd.exe running the shim and keeping the exit code (`& exit /b`), `os.replace` over a shim that is currently running, the PATH edit, PowerShell 5.1 parsing of `install.ps1`.

### Changed
- The unpublished-Osiris message reads `Osiris is not publicly released yet; nothing to install.` (no internal decision id).
- Every installer failure (Python version, curl, download, checksum, archive, install) ends with one next action; `install.py` errors carry a `next` key.
- The daily update prompt reads `bff X is available (you have Y). Press Enter to update, n to skip [Y/n]`; the plugin step of `bff update` prints a progress line first; a missing `gh` names `https://cli.github.com` and the way around it.
- `bff osiris` with BB stopped says `BB is not running at <url>. Start BB, then run bff osiris again` instead of `[Errno 61]`.
- `bff herdr` options and `--repo`/`--url` have plain-words help.
- `bff osiris factory`, `bff osiris worktrees` and `bff osiris prune` run the Osiris terminal apps (the text Factory, an Arkham-style worktree list, and the worktree pruner's plan) from the installed plugin. BFF only locates the plugin (`OSIRIS_PLUGIN_DIR`, else the one `bb plugin list` reports) and runs `node <plugin>/bin/osiris-tui.mjs` through `trusted_bin` with a fixed argv.
- `bff start` attaches your default herdr session (plain `herdr`) instead of a hardcoded session named `osiris`.

### Fixed
- `bff rollback --plugin` no longer re-installs the previous plugin when there is no terminal to ask on; it prints `no changes made; re-run with --yes to apply`.
- `tests/test_bff.py` no longer fails on interpreters that write `__pycache__` next to an installed release the first time its launcher runs (found by the first CI run on Python 3.12; the 0.1.1 source tag still contains the old test).

## [0.1.1] - 2026-10-05

### Added
- `bff doctor` now installs missing companion tools and upgrades outdated ones, after showing the plan and asking `Install/update N items? [Y/n]`. `--yes` skips the prompt, `--no-upgrade` installs only, `--json` keeps the old read-only report. Routes are hardcoded and package-manager-only (Homebrew or npm); no sudo, no downloaded scripts. BB and aeh remain manual. Evidence: `evidence/doctor-fix-2026-10-05.md`.
- `bff doctor` also reports BFF's own version against the latest GitHub release (one unauthenticated API call, short timeout, fails soft to "unknown") and prints the pinned one-line install command when a newer release exists. It never runs it. `--offline` skips the call.
- `scripts/release.py`: bumps the version in one place, rewrites the pinned install URLs, runs the tests and the credential canary, builds the archive and prints (or, with `--publish`, runs) the tag and release commands.
- `CHANGELOG.md` (shipped in the archive) and an append-only learning ledger in `docs/ledger/`.
- GitHub Actions workflow running the Python test suite on push and pull request.

### Changed
- `bff/__init__.py` is now the only version source. The release builder reads it and refuses to build when `install.py`, `install.sh`, `release-files.json`, `package.json`, the lockfile or the README install URL disagree. `tests/test_version.py` fails on the same drift.
- `PROVENANCE.md` and the README no longer say BFF installs nothing: doctor may install third-party tools, only with consent.
- The README no longer states a version in prose; only its pinned install URLs carry one, and the release script rewrites them.

### Fixed
- `release-files.json` lists `bff/doctor.py`, so the release builder accepts the new module.

## [0.1.0] - 2026-10-05

First public release (MIT), a bootstrap stage rather than a finished product.

### Added
- Portable `bff` CLI: `init`, `check`, `hydrate` for adopting a fresh repo, `doctor` (read-only availability report), `start`, `herdr` and `osiris`.
- Fresh-repo templates: Doc-Spine files, one `hygiene.md` router and four task/review/wrap skills (task contract, hydrate, thermonuclear quality, thermonuclear wraps).
- Osiris, the BB workbench plugin, prebuilt: native chat in the centre, Work on the left, current-workspace Changes on the right, and a separate Toolcalls sidebar with search such as `status:error tool:Bash provider:codex duration:>5s`.
- `bff herdr`: bounded, metadata-only capture of local Claude Code and Codex transcripts.
- One-line pinned installer (`install.sh` / `install.py`): checksum and inventory verification, versioned releases under `~/.local/share/bff/releases/`, rollback with `--activate` and `--disable`.
- Release builder `scripts/build-bff-release.py` with a declared file list.

### Security
- The release builder rejects machine-specific paths and credential-shaped content (private keys, GitHub and Anthropic tokens, AWS key ids), and `tests/test_release.py` proves it with an archive canary.

### Not yet implemented
- Full agent lineage and worktree joins, manual terminal (PTY) capture, enforced hooks and CI adoption, Beads/Gas/DSH adapters and evals.

[Unreleased]: https://github.com/triunai/bff/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/triunai/bff/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/triunai/bff/releases/tag/v0.1.0
