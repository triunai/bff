# Agent Glass pairing

Status: **detection ships in 0.4.0 as counts only; the pairing is not run against a real Agent Glass.** `plugins/osiris/work/agent-glass.ts` returns counts and one of four states, the Factory loop panel shows one line for it, and a loopback-only `agentGlassUrl` setting supplies the link. Nothing on this page describes behaviour beyond that unless it says so. Details about Agent Glass itself come from the Osiris 0.4.0 plan and have not been re-checked against Agent Glass; check its own documentation before relying on them.

## What it is

Agent Glass is a separate, local live cockpit for a coding-agent session. BFF does not bundle it, ship it, or speak for it. The relationship BFF wants is **pairing, not ingestion**: BFF shows whether Agent Glass looks set up and links to it; Osiris reads none of its data.

## Why pair instead of ingest

Agent Glass stores raw payloads (the plan's description). BFF's boundary is metadata only: no message text, no command output, no commit subjects (see the privacy section of the [README](../README.md)). Ingesting a raw-payload store would break that boundary, so the two stay separate. For a durable record that respects the boundary, use the built-in OpenTelemetry output of Claude Code with prompts redacted, which the plan names as the durable record.

## Behaviour

- **Detection returns counts only.** It reads only the `hooks` commands in `~/.claude/settings.json`, `<repo>/.claude/settings.json` and `<repo>/.claude/settings.local.json` and count the commands that mention Agent Glass and how many of those are guarded with `|| exit 0`. It never returns a string from those files and never read other keys such as `env`, which can hold tokens.
- **Four states:** `absent`, `hooks-only`, `installed`, `unknown`. Whether the app is installed is a check of a fixed list of candidate paths; the exact names are unverified.
- **No network probe and no ingestion.**
- **A link, only when you ask for one.** The `agentGlassUrl` setting accepts only `http://127.0.0.1:<port>` or `http://localhost:<port>`. Osiris links to it and nothing else. Do not tunnel or forward Agent Glass's loopback API to another machine.
- **Pin the version.** The plan targets Agent Glass v1.1.1. It is opt-in only; BFF never installs it or edits your hooks for it.

## Today

Agent Glass is optional. `bff doctor` does not check for it.
