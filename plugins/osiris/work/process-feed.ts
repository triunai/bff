// Owned by lane L4a (process-feed). READ ONLY. Runs the fixed `/bin/ps` and `/usr/sbin/lsof` reads through the trusted-binary primitive
// (root-owned, fixed path, argv only, 3 s deadline), keeps only the current uid's processes, classifies them with work/process-model.ts and
// answers a ProcessSnapshot. 10 s cache. Nothing here signals, stops or spawns anything else.
// Lane join: `ProcDeps` carries no list of allowed repos, so no worktree is joined yet. Verdicts are therefore check or keep only; stop needs a joined lane.
import { resolveTrustedPath, trustedRun } from "./trusted-bin.ts";
import { baseName, classify, listenPort, mayNeedCwd, parseLsof, parsePs } from "./process-model.ts";
import type { ClassifyInput, LsofRow, ProcDeps, ProcessSnapshot, ProcRow } from "./loop-contract.ts";

const DEADLINE_MS = 3000;
const CACHE_MS = 10_000;
const MAX_ROWS = 60;
const MAX_CWD_PIDS = 40;
const PS_BIN = "/bin/ps";
const LSOF_BIN = "/usr/sbin/lsof";
const PS_ARGS = ["-axo", "pid=,ppid=,uid=,pcpu=,rss=,etime=,comm="] as const;
const LISTEN_ARGS = ["-nP", "-iTCP", "-sTCP:LISTEN", "-Fpn"] as const;
const cwdArgs = (pids: readonly number[]): string[] => ["-a", "-d", "cwd", "-p", pids.join(","), "-Fpn"];
const VERDICT_ORDER = { stop: 0, check: 1, keep: 2 } as const;
const LANE_NOTE = "Lanes are not joined yet, so no process is offered as stop. Read only: nothing here stops a process.";

type Snapshot = ProcessSnapshot;
let cache: { at: number; snap: Snapshot } | null = null;
let inFlight: Promise<Snapshot> | null = null;
/** Consecutive high-CPU reads per pid, kept across fresh reads. */
const highCpu = new Map<number, number>();

/** Test seam: forget the cached answer and the CPU history. Production never calls it. */
export function resetProcessCache(): void { cache = null; inFlight = null; highCpu.clear(); }

/** The production runner: the fixed root-owned program, fixed argv, shell-free, through the trusted-binary primitive. */
async function runTrusted(bin: "ps" | "lsof", args: readonly string[]): Promise<string> {
  const path = resolveTrustedPath(bin === "ps" ? PS_BIN : LSOF_BIN, { rootOnly: true });
  if (!path) throw new Error(`${bin} is not a trusted root-owned program`);
  const r = await trustedRun(path, args, { timeoutMs: DEADLINE_MS, label: bin, trust: { rootOnly: true } });
  return r.stdout;
}

const withDeadline = <T>(p: Promise<T>, ms: number): Promise<T> => new Promise<T>((resolve, reject) => {
  const timer = setTimeout(() => reject(new Error("deadline")), ms);
  p.then(v => { clearTimeout(timer); resolve(v); }, e => { clearTimeout(timer); reject(e); });
});

const emptySnap = (state: Snapshot["state"], at: number, note: string | null): Snapshot =>
  ({ v: 1, state, at, rows: [], hidden: { notYours: 0, protected: 0 }, note });

/** Until a process list has been read this answers "error" with the reason; a read never throws. */
export async function readProcessSnapshot(deps: ProcDeps = {}): Promise<ProcessSnapshot> {
  const now = deps.now ?? Date.now;
  if (cache && now() - cache.at < CACHE_MS) return cache.snap;
  if (inFlight) return inFlight;
  inFlight = compute(deps)
    .catch((): Snapshot => emptySnap("error", now(), "Process view failed to read."))
    .then(snap => { cache = { at: now(), snap }; return snap; })
    .finally(() => { inFlight = null; });
  return inFlight;
}

async function compute(deps: ProcDeps): Promise<Snapshot> {
  const at = (deps.now ?? Date.now)();
  const platform = deps.platform ?? process.platform;
  if (platform === "win32") return emptySnap("unsupported", at, "The process view is unsupported on Windows in v1.");
  const uid = deps.uid ?? process.getuid?.();
  if (uid === undefined) return emptySnap("unsupported", at, "The process view needs a user id on this platform.");
  const run = deps.run ?? runTrusted;
  const notes: string[] = [];

  let psText = "";
  try { psText = await withDeadline(run("ps", PS_ARGS), DEADLINE_MS); } catch { return emptySnap("error", at, "Process list unavailable: ps did not answer in time."); }
  const all = parsePs(psText);
  if (all.length === 0) return emptySnap("error", at, "Process list unavailable: ps returned nothing readable.");
  const mine = all.filter(r => r.uid === uid);
  const minePids = new Set(mine.map(r => r.pid));

  const portsByPid = new Map<number, number[]>();
  try {
    const listeners: LsofRow[] = parseLsof(await withDeadline(run("lsof", LISTEN_ARGS), DEADLINE_MS));
    for (const block of listeners) {
      if (!minePids.has(block.pid)) continue;
      const ports = block.names.map(listenPort).filter((p): p is number => p !== null);
      if (ports.length > 0) portsByPid.set(block.pid, [...new Set(ports)]);
    }
  } catch { notes.push("Listening ports unavailable (lsof did not answer in time)."); }

  const cwdByPid = new Map<number, string>();
  const cwdPids = [...new Set([...portsByPid.keys(), ...mine.filter(r => mayNeedCwd(baseName(r.comm))).map(r => r.pid)])].slice(0, MAX_CWD_PIDS);
  if (cwdPids.length > 0) {
    try {
      for (const block of parseLsof(await withDeadline(run("lsof", cwdArgs(cwdPids)), DEADLINE_MS))) {
        const path = block.names.find(n => n.startsWith("/"));
        if (path && minePids.has(block.pid)) cwdByPid.set(block.pid, path);
      }
    } catch { notes.push("Working directories unavailable (lsof did not answer in time)."); }
  }

  const selfPid = process.pid;
  const parentOf = new Map(all.map(r => [r.pid, r.ppid] as const));
  const ancestors: number[] = [];
  for (let cur = selfPid, i = 0; i < 64; i++) {
    const parent = parentOf.get(cur);
    if (parent === undefined || parent <= 0 || ancestors.includes(parent)) break;
    ancestors.push(parent); cur = parent;
  }

  for (const r of mine) highCpu.set(r.pid, r.cpu >= 50 ? (highCpu.get(r.pid) ?? 0) + 1 : 0);
  for (const pid of [...highCpu.keys()]) if (!minePids.has(pid)) highCpu.delete(pid);

  let protectedCount = 0;
  const rows: ProcRow[] = [];
  for (const r of mine) {
    const input: ClassifyInput = {
      ps: r, ports: portsByPid.get(r.pid) ?? [], cwd: cwdByPid.get(r.pid) ?? null, worktrees: [], selfPid, ancestors,
      laneIdleMin: null, highCpuReads: highCpu.get(r.pid) ?? 0,
    };
    const row = classify(input);
    if (row.reasons.includes("protected")) { protectedCount++; continue; }
    if (row.kind === "other" && row.ports.length === 0) continue;
    rows.push(row);
  }
  rows.sort((a, b) => VERDICT_ORDER[a.verdict] - VERDICT_ORDER[b.verdict] || b.cpu - a.cpu || a.pid - b.pid);

  const note = [...notes, LANE_NOTE].join(" ").slice(0, 300);
  return { v: 1, state: "ok", at, rows: rows.slice(0, MAX_ROWS), hidden: { notYours: all.length - mine.length, protected: protectedCount }, note };
}
