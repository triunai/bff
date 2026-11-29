// Lane L4c (agent-glass). Counts the Agent Glass hook commands in ~/.claude/settings.json, <repo>/.claude/settings.json and
// <repo>/.claude/settings.local.json (walks only `hooks.*[].hooks[].command`, 256 KiB per file) and checks a fixed list of app paths.
// COUNTS ONLY: it never returns a string from a settings file and never reads `env`. No network probe and no ingestion.
// The signature is frozen by lane L0.
import { open, stat } from "node:fs/promises";
import { homedir } from "node:os";
import { join } from "node:path";
import type { AgentGlassFs, AgentGlassInfo } from "./loop-contract.ts";

/** Per-file read bound for every settings file. */
export const SETTINGS_MAX_BYTES = 256 * 1024;

/** Matches any hook command that names Agent Glass (case-insensitive). */
const AGENT_GLASS_COMMAND_RE = /agentglass/i;
/** A hook command is "guarded" when its failure path ends in `|| exit 0`, so a missing Agent Glass never blocks the agent. */
const GUARD_RE = /\|\|\s*exit\s+0\b/;

/**
 * Candidate install paths for the Agent Glass desktop app. A leading "~/" means the home directory.
 * Names follow the SirAllap/agentglass v1.1.1 macOS release (a .dmg). The installed bundle name is NOT verified
 * (the .dmg was not downloaded), so a false "not found" here means "app not found", never proof of absence.
 */
export const APP_CANDIDATES: readonly string[] = [
  "/Applications/AgentGlass.app",
  "/Applications/Agent Glass.app",
  "~/Applications/AgentGlass.app",
  "~/Applications/Agent Glass.app",
];

type SettingsRead =
  | { status: "absent" }
  | { status: "unreadable" }
  | { status: "read"; commands: number; guarded: number };

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** Counts Agent Glass hook commands under `hooks.<Event>[].hooks[].command`. Nothing else in the document is read. */
function countHookCommands(doc: unknown): { commands: number; guarded: number } {
  let commands = 0;
  let guarded = 0;
  const hooks = isRecord(doc) ? doc.hooks : undefined;
  if (!isRecord(hooks)) return { commands, guarded };
  for (const matchers of Object.values(hooks)) {
    if (!Array.isArray(matchers)) continue;
    for (const matcher of matchers) {
      if (!isRecord(matcher) || !Array.isArray(matcher.hooks)) continue;
      for (const hook of matcher.hooks) {
        if (!isRecord(hook) || typeof hook.command !== "string") continue;
        if (!AGENT_GLASS_COMMAND_RE.test(hook.command)) continue;
        commands++;
        if (GUARD_RE.test(hook.command)) guarded++;
      }
    }
  }
  return { commands, guarded };
}

async function readSettings(fs: AgentGlassFs, path: string): Promise<SettingsRead> {
  let present: boolean;
  try {
    present = await fs.exists(path);
  } catch {
    return { status: "unreadable" };
  }
  if (!present) return { status: "absent" };
  let text: string | null;
  try {
    text = await fs.readText(path, SETTINGS_MAX_BYTES);
  } catch {
    return { status: "unreadable" };
  }
  // Too large, vanished after the exists check, or not JSON: the file is there but its hooks cannot be counted.
  if (text === null || Buffer.byteLength(text, "utf8") > SETTINGS_MAX_BYTES) return { status: "unreadable" };
  let doc: unknown;
  try {
    doc = JSON.parse(text);
  } catch {
    // The parse error is dropped on purpose: its message can quote settings content.
    return { status: "unreadable" };
  }
  return { status: "read", ...countHookCommands(doc) };
}

function expandHome(candidate: string, home: string): string {
  return candidate.startsWith("~/") ? join(home, candidate.slice(2)) : candidate;
}

/** true when a candidate exists; false when every candidate was checked and none exists; null when a check failed and none was found. */
async function appPresent(fs: AgentGlassFs, home: string): Promise<boolean | null> {
  let failed = false;
  for (const candidate of APP_CANDIDATES) {
    try {
      if (await fs.exists(expandHome(candidate, home))) return true;
    } catch {
      failed = true;
    }
  }
  return failed ? null : false;
}

/**
 * Production file access, bounded. `readText` returns null when the file is larger than `maxBytes` (it reads at most
 * maxBytes + 1 bytes), when it is missing, or when it cannot be read.
 */
export function makeNodeAgentGlassFs(home: string = homedir()): AgentGlassFs {
  return {
    async readText(path, maxBytes) {
      try {
        const handle = await open(path, "r");
        try {
          const buffer = Buffer.alloc(maxBytes + 1);
          const { bytesRead } = await handle.read(buffer, 0, maxBytes + 1, 0);
          if (bytesRead > maxBytes) return null;
          return buffer.subarray(0, bytesRead).toString("utf8");
        } finally {
          await handle.close();
        }
      } catch {
        return null;
      }
    },
    async exists(path) {
      try {
        await stat(path);
        return true;
      } catch {
        return false;
      }
    },
    home: () => home,
  };
}

/**
 * Detects Agent Glass from its hooks and app presence. `url` is always null here: the server fills it from the
 * `agentGlassUrl` setting (server.ts withAgentGlassUrl).
 */
export async function detectAgentGlass(repo: string, fs: AgentGlassFs = makeNodeAgentGlassFs()): Promise<AgentGlassInfo> {
  const home = fs.home();
  const settingsPaths = [
    join(home, ".claude", "settings.json"),
    join(repo, ".claude", "settings.json"),
    join(repo, ".claude", "settings.local.json"),
  ];
  const reads = await Promise.all(settingsPaths.map((path) => readSettings(fs, path)));
  const app = await appPresent(fs, home);

  let files = 0;
  let commands = 0;
  let guarded = 0;
  let unreadable = false;
  for (const read of reads) {
    if (read.status === "unreadable") unreadable = true;
    if (read.status !== "read" || read.commands === 0) continue;
    files++;
    commands += read.commands;
    guarded += read.guarded;
  }
  const hooks = { files, commands, guarded };

  if (app === true) return { state: "installed", hooks, app, url: null };
  if (commands > 0) return { state: "hooks-only", hooks, app, url: null };
  // No hooks counted. "absent" needs every settings file read (or missing) and a conclusive app check; anything else is unknown.
  if (app === false && !unreadable) return { state: "absent", hooks, app, url: null };
  return { state: "unknown", hooks, app, url: null };
}
