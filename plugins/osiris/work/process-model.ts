// Owned by lane L4a (process-feed). The PURE process rules of plan section 2.6: `ps` and `lsof` parsing, the kind table, the protected list,
// the verdict and reason codes. No I/O. `comm` only, never args (command lines can hold secrets).
// NEVER a kill: `stopCommand` returns a DISPLAY string and nothing in the app runs it.
import type { ClassifyInput, LsofRow, ProcKind, ProcReason, ProcRow, ProcVerdict, PsRow } from "./loop-contract.ts";
import { PROVIDER_IDS } from "./providers/registry.ts";

const LANE_IDLE_MIN = 60;
const STALE_NO_LANE_SEC = 12 * 3600;
const CPU_HIGH_PCT = 50;
const CPU_HIGH_READS = 2;
const NAME_MAX = 120;

// `ps -axo pid=,ppid=,uid=,pcpu=,rss=,etime=,comm=`: six fixed columns, then comm to the end of the line (comm may hold spaces).
const PS_LINE = /^\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+(?:\.\d+)?)\s+(\d+)\s+(\S+)\s+(\S.*?)\s*$/;
// etime is [[dd-]hh:]mm:ss on macOS and Linux alike.
const ETIME = /^(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)$/;

/** Seconds for a `ps` etime field, or null when it does not parse. */
export function parseEtime(text: string): number | null {
  const m = ETIME.exec(text);
  if (!m) return null;
  const days = Number(m[1] ?? 0), hours = Number(m[2] ?? 0), mins = Number(m[3]), secs = Number(m[4]);
  const total = days * 86400 + hours * 3600 + mins * 60 + secs;
  return Number.isFinite(total) ? total : null;
}

/** The last path segment of a `comm` value (macOS gives the full executable path; Linux gives a short name). */
export function baseName(comm: string): string {
  const i = comm.lastIndexOf("/");
  return (i >= 0 ? comm.slice(i + 1) : comm).trim().slice(0, NAME_MAX);
}

/** Parse `ps -axo pid=,ppid=,uid=,pcpu=,rss=,etime=,comm=` output (macOS full-path comm and Linux 15-character comm). Unparseable lines are dropped. */
export function parsePs(text: string): PsRow[] {
  const out: PsRow[] = [];
  for (const line of text.split(/\r?\n/)) {
    const m = PS_LINE.exec(line);
    if (!m) continue;
    const pid = Number(m[1]), ppid = Number(m[2]), uid = Number(m[3]);
    const cpu = Number(m[4]), rssKb = Number(m[5]);
    const etimeSec = parseEtime(m[6] ?? "");
    if (!(pid > 0) || !Number.isFinite(cpu) || !Number.isFinite(rssKb) || etimeSec === null) continue;
    out.push({ pid, ppid, uid, cpu, rssKb, etimeSec, comm: m[7] ?? "" });
  }
  return out;
}

/** Parse `lsof -nP ... -Fpn` output into one row per pid block (`p` starts a block, `n` adds a name to it). Other field letters are ignored. */
export function parseLsof(text: string): LsofRow[] {
  const out: LsofRow[] = [];
  let cur: LsofRow | null = null;
  for (const line of text.split(/\r?\n/)) {
    if (line.length < 2) continue;
    const tag = line[0], value = line.slice(1);
    if (tag === "p") {
      const pid = Number(value);
      cur = Number.isInteger(pid) && pid > 0 ? { pid, names: [] } : null;
      if (cur) out.push(cur);
    } else if (tag === "n" && cur) {
      cur.names.push(value);
    }
  }
  return out;
}

/** The TCP port of an lsof listener name (`*:3000`, `127.0.0.1:5173`, `[::1]:8080`), or null. */
export function listenPort(name: string): number | null {
  const m = /:(\d{1,5})$/.exec(name.trim());
  if (!m) return null;
  const port = Number(m[1]);
  return port >= 1 && port <= 65535 ? port : null;
}

const DEV_RUNTIMES = new Set(["node", "bun", "deno", "python", "python3", "dotnet"]);
const DEV_TOOLS = new Set(["vite", "next", "webpack", "ng"]);
const TEST_HOSTS = /^(testhost|vstest|vstest\.console|jest|vitest|k6)$/;
const CONTAINERS = /^(docker|dockerd|containerd|colima|podman|com\.docker.*|qemu.*)$/;
/** Agent CLIs are the detected providers (the registry is the one list of them). */
const AGENTS: ReadonlySet<string> = new Set<string>(PROVIDER_IDS);
const BUILDS = new Set(["tsc", "esbuild", "swc", "cargo", "rustc", "make", "gradle", "msbuild"]);
const EDITORS = new Set(["code", "cursor", "nvim", "vim", "zed", "zed-editor"]);
const TERMINALS = /^(herdr|tmux|iterm|terminal|ghostty|alacritty|kitty|wezterm)/;
/** App bundles (macOS) whose helpers are named generically (Electron, Helper): protected by the bundle name, which is part of comm. */
const PROTECTED_BUNDLES = /^(visual studio code|code|cursor|zed|iterm|terminal|ghostty|alacritty|kitty|wezterm|herdr)/;
/** The macOS app bundle names in a comm path (`/Applications/Visual Studio Code.app/...` gives `visual studio code`), lower-case. */
const appBundles = (comm: string): string[] => [...comm.matchAll(/\/([^/]+)\.app\//g)].map(m => (m[1] ?? "").toLowerCase());
const SHELLS = new Set(["bash", "zsh", "sh", "fish", "dash", "ksh", "tcsh", "login"]);
const BB = /^bb($|[ -])/;

/** The kind of a process from its lower-case name. `listening` only matters for the runtimes (a node process is a dev server only when it listens). */
export function kindOf(lowerName: string, listening: boolean): ProcKind {
  if (AGENTS.has(lowerName)) return "agent";
  if (CONTAINERS.test(lowerName)) return "container";
  if (TEST_HOSTS.test(lowerName) || lowerName.includes("playwright")) return "test-host";
  if (DEV_TOOLS.has(lowerName)) return "dev-server";
  if (DEV_RUNTIMES.has(lowerName) && listening) return "dev-server";
  if (BUILDS.has(lowerName)) return "build";
  return "other";
}

/** True when a process of this name could be a dev server, test host or build, so its working directory is worth one `lsof` look. */
export function mayNeedCwd(name: string): boolean {
  const n = name.toLowerCase();
  return DEV_RUNTIMES.has(n) || DEV_TOOLS.has(n) || TEST_HOSTS.test(n) || n.includes("playwright") || BUILDS.has(n);
}

const sanitizePorts = (ports: readonly number[]): number[] =>
  [...new Set(ports.filter(p => Number.isInteger(p) && p >= 1 && p <= 65535))].sort((a, b) => a - b).slice(0, 20);
const finiteNonNeg = (n: number): number => (Number.isFinite(n) && n > 0 ? n : 0);

/** The worktree a working directory sits in (the longest matching path), or null. */
function worktreeOf(cwd: string | null, worktrees: ClassifyInput["worktrees"]): { path: string; name: string } | null {
  if (!cwd) return null;
  let best: { path: string; name: string } | null = null;
  for (const w of worktrees) {
    const path = w.path.replace(/\/+$/, "");
    if (!path) continue;
    if ((cwd === path || cwd.startsWith(`${path}/`)) && (!best || path.length > best.path.length)) best = { path, name: w.name };
  }
  return best;
}

/** Protected processes are always `keep` and are never offered as stop: this process, its ancestors, agents, editors, terminals and multiplexers,
 * BB itself, and shells that are not listening. */
function isProtected(pid: number, comm: string, lowerName: string, kind: ProcKind, listening: boolean, selfPid: number, ancestors: readonly number[]): boolean {
  if (pid === selfPid || ancestors.includes(pid)) return true;
  if (kind === "agent") return true;
  if (EDITORS.has(lowerName) || TERMINALS.test(lowerName) || BB.test(lowerName)) return true;
  if (appBundles(comm).some(b => PROTECTED_BUNDLES.test(b))) return true;
  return SHELLS.has(lowerName.replace(/^-/, "")) && !listening;
}

/** Turn one process into a row: kind, protected list, verdict and reason codes. Never throws. Verdicts: stop (only with a known lane), check, keep. */
export function classify(input: ClassifyInput): ProcRow {
  const pid = Math.trunc(input.ps.pid);
  try {
    const name = baseName(input.ps.comm) || "unknown";
    const lower = name.toLowerCase();
    const ports = sanitizePorts(input.ports);
    const listening = ports.length > 0;
    const kind = kindOf(lower, listening);
    const wt = worktreeOf(input.cwd, input.worktrees);
    const laneLive = wt !== null && input.laneIdleMin !== null && Number.isFinite(input.laneIdleMin);
    const idle = laneLive ? (input.laneIdleMin as number) : null;
    const ageSec = finiteNonNeg(input.ps.etimeSec), cpu = finiteNonNeg(input.ps.cpu);
    const base = {
      pid, name, kind, cpu, rssMb: Math.round((finiteNonNeg(input.ps.rssKb) / 1024) * 10) / 10, ageSec, ports,
      worktree: wt?.path ?? null, lane: wt?.name ?? null, stopCommand: stopCommand(pid),
    };
    const protectedNow = isProtected(pid, input.ps.comm, lower, kind, listening, input.selfPid, input.ancestors);
    let verdict: ProcVerdict = "keep";
    let reasons: ProcReason[] = [laneLive ? "in-use" : "unknown"];
    if (protectedNow) {
      reasons = ["protected"];
    } else {
      const longRunner = kind === "dev-server" || kind === "test-host";
      const stopReasons: ProcReason[] = [];
      if (longRunner && wt !== null && idle !== null && idle > LANE_IDLE_MIN) stopReasons.push("lane-idle");
      if (longRunner && wt !== null && !laneLive && ageSec > STALE_NO_LANE_SEC) stopReasons.push("stale-no-lane");
      const checkReasons: ProcReason[] = [];
      if (listening && !laneLive) checkReasons.push("port-unknown-owner");
      if (cpu >= CPU_HIGH_PCT && input.highCpuReads >= CPU_HIGH_READS) checkReasons.push("cpu-high");
      if (stopReasons.length > 0) { verdict = "stop"; reasons = stopReasons; }
      else if (checkReasons.length > 0) { verdict = "check"; reasons = checkReasons; }
    }
    return { ...base, verdict, reasons };
  } catch {
    return { pid, name: "unknown", kind: "other", cpu: 0, rssMb: 0, ageSec: 0, ports: [], worktree: null, lane: null, verdict: "keep", reasons: ["unknown"], stopCommand: stopCommand(pid) };
  }
}

/** A display string only: `kill <pid>`. Not an argv, never passed to a spawner. */
export function stopCommand(pid: number): string { return `kill ${Math.trunc(pid)}`; }
