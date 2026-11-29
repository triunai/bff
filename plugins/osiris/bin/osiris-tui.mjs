#!/usr/bin/env node
// Single entry for the Osiris terminal apps: `osiris-tui.mjs factory|worktrees|prune|loop|procs [--repo <path>] [--all] [--no-color] [--once] [--cols <n>]`.
// Runs from the repo checkout or from the INSTALLED plugin dir (everything it imports ships in the stage). argv only; reads, never writes.
// Windows only: a piped stdout/stderr is asynchronous there, so `process.exit()` can cut off the last write (a truncated `prune --json`). Make both blocking.
// The tty side needs nothing here: libuv enables VT processing on a Windows console, and tui/term.ts only calls setRawMode when stdin.isTTY.
if (process.platform === "win32") for (const stream of [process.stdout, process.stderr]) { try { stream._handle?.setBlocking?.(true); } catch { /* not a handle that can block: leave it */ } }
const [mode, ...rest] = process.argv.slice(2);
const usage = "usage: osiris-tui.mjs prune [--repo <path>] [--apply] [--min-idle-days N] [--installed <dir>] [--json]  (dry run unless --apply)\n       osiris-tui.mjs factory|worktrees [--repo <path>] [--all] [--no-color] [--once] [--cols <n>] [--interval <s>] [--no-mouse]\n       osiris-tui.mjs loop --once [--json] [--repo <path>]\n       osiris-tui.mjs procs [--once] [--json]";
if (mode === "--help" || mode === "-h") { console.log(usage); process.exit(0); }
if (mode === "prune") { const m = await import("../tui/prune-app.ts"); process.exit(await m.runPrune(m.parsePruneArgs(rest))); }
if (mode === "loop") { const m = await import("../tui/loop-app.ts"); process.exit(await m.runLoop(m.parseLoopArgs(rest))); }
if (mode === "procs") { const m = await import("../tui/procs-app.ts"); process.exit(await m.runProcs(m.parseProcsArgs(rest))); }
if (mode !== "factory" && mode !== "worktrees") { console.error(usage); process.exit(2); }
const code = mode === "factory" ? await (await import("../tui/factory-app.ts")).runFactory((await import("../tui/factory-app.ts")).parseArgs(rest))
  : await (await import("../tui/worktrees-app.ts")).runWorktrees((await import("../tui/worktrees-app.ts")).parseWorktreeArgs(rest));
process.exit(code);
