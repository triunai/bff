# Agent Glass pairing

Status: **detection and `bff glass` ship as counts and a launcher; nothing here has been run against a real Agent Glass.** Agent Glass is not installed on the machine that wrote this, so every launch path is covered by mocked tests only. Facts about Agent Glass below were read from its own repository on 2026-12-10; anything marked UNVERIFIED could not be confirmed and BFF does not rely on it.

## What it is

Agent Glass ([github.com/SirAllap/agentglass](https://github.com/SirAllap/agentglass), MIT, one maintainer) is a separate, local desktop cockpit for a coding-agent session. BFF does not bundle it, ship it, or speak for it. The relationship BFF wants is **pairing, not ingestion**: BFF reports whether Agent Glass looks set up and opens it; BFF reads none of its data. Agent Glass is now the one visual surface BFF opens (`bff glass`, `bff start`); everything else is the terminal.

## What was verified from its repository

- Latest release: v1.1.1 (2026-11-18). Assets: `agentglass_1.1.1_arm64.dmg`, `agentglass_1.1.1_x64.dmg`, `agentglass_1.1.1_x64.exe` (NSIS installer), `agentglass_1.1.1_x86_64.AppImage`, `agentglass_1.1.1_amd64.deb`, an Android `.apk` and `SHA256SUMS` ([releases](https://github.com/SirAllap/agentglass/releases)).
- Install ([docs/INSTALL.md](https://github.com/SirAllap/agentglass/blob/main/docs/INSTALL.md)): macOS drag the app from the `.dmg` to Applications (the build is unsigned; if macOS says it is damaged, `xattr -dr com.apple.quarantine /Applications/agentglass.app`). Windows runs the `.exe` installer. Linux makes the AppImage executable (needs FUSE) or installs the `.deb`.
- Launch: from its icon; built from source, `agentglass` from a shell or `agentglass <dir>`.
- Ports: the desktop app loads its UI from its own `agentglass://` origin, which a browser cannot reach; its bundled server serves only the API. Built from source, `bun run dev` serves the UI on `http://localhost:6180`, and after `bun run build` the server serves dashboard and API together on `:4000` (`AGENTGLASS_PORT` changes it).
- Hooks: Settings > Hooks in the app, or `python3 hooks/install_hooks.py` (`--project <dir>` for one repo), write commands into `~/.claude/settings.json` (backup `*.bak.agentglass.<timestamp>`). The forwarder commands are `python3 "<hooks dir>/send_event.py" --event-type <Event> || exit 0` (a PowerShell form on Windows); they contain the word "agentglass" only if the checkout path does.
- Windows: the README marks it "Not verified on real metal" (builds and passes CI). The terminal, tmux panes, notification mirror and self-update are off there by design.
- Install locations: only macOS `/Applications/agentglass.app` is stated. Windows and Linux install paths are **UNVERIFIED**.

## Why pair instead of ingest

Agent Glass stores raw payloads: its forwarder sends whole hook payloads, prompts and tool results included, to a local SQLite store. BFF's boundary is metadata only: no message text, no command output, no commit subjects (see the privacy section of the [README](../README.md)). Ingesting that store would break the boundary, so the two stay separate. For a durable record that respects the boundary, use the built-in OpenTelemetry output of Claude Code with prompts redacted.

## Behaviour

- `bff glass [--print] [--repo P]` prints the state in plain words, then opens, in order: (1) the `glass.url` setting, (2) the installed app, (3) nothing, printing what is missing and the release link, exit 1. `--print` reports the action and opens nothing. `bff start` runs the same path, then requests the Herdr session as before.
- **Detection returns counts only.** `bff/glass.py` (a Python port of the TypeScript detection in the Osiris plugin, which is the origin) reads only the `hooks` commands in `~/.claude/settings.json`, `<repo>/.claude/settings.json` and `<repo>/.claude/settings.local.json`, 256 KiB per file, and counts the Agent Glass hook commands (below) and how many are guarded. It never returns a string from those files, never reads `env`, never opens Agent Glass's payload store, and makes no network probe.
- **Four states:** `absent`, `hooks-only`, `installed`, `unknown`. On macOS the app check is a fixed list of paths. On Windows and Linux there is no verified location, so only an `agentglass` executable found in a trusted directory (never PATH) counts as the app, and with no hooks and no executable the answer is `unknown`, not `absent`.
- **What counts as an Agent Glass hook command:** a command containing the word `agentglass`, or one shaped like what `install_hooks.py` writes: the script name `send_event.py` followed by `--event-type` (POSIX `python3 "<dir>/send_event.py" --event-type <Event> || exit 0`; Windows PowerShell `try { & '<py>' '<dir>\send_event.py' --event-type <Event> } catch {}; exit 0`, read from the repository's `hooks/install_hooks.py`). Guarded means `|| exit 0` or the PowerShell `catch {}; exit 0`. A settings file with a UTF-8 BOM (PowerShell 5.1) is read normally. Only these shapes are matched; a hand-written forwarder with other names is not counted.
- **The link.** `bff config set glass.url http://127.0.0.1:<port>` accepts only `http://127.0.0.1:<port>` or `http://localhost:<port>` (no path, query or credentials; an empty value clears it). It is useful for a source build (`:4000` or `:6180`) because the desktop app exposes no browser port. Do not tunnel or forward Agent Glass's loopback API to another machine.
- **BFF never installs Agent Glass or edits your hooks for it.** `bff doctor` prints an Agent Glass row (state and the release link) and offers no install: no package-manager route was verified, so it reports only.
- **Pin the version.** The notes above are for v1.1.1; it is opt-in only.

## Not verified

A real launch on macOS, Windows or Linux; the Windows and Linux install paths; the `agentglass` executable name for an installed (not source-built) app; the hook count against a real `install_hooks.py` install (the command shapes were read from its source, not from a run).
