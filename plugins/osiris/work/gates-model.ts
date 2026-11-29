// Osiris gates reducer (lane L2a, gates-reader). The same rules as bff.gates_log.reduce (bff:docs/gates-format.md, "The reducer"), pinned by the golden
// fixtures in work/__tests__/fixtures/gates/ (byte-identical in the bff repo). Pure: no I/O. Output objects carry exactly the GateView keys (the schema is strict),
// so a planted key in a run line or a CI run never reaches the output.
import {
  BEAD_REF_RE, RUN_STATUSES, type CiFile, type CiStatus, type CiView, type GateState, type GateView, type GatesManifest, type ManifestGate, type RunStatus,
} from "./loop-contract.ts";

/** A run with no end record that started less than this long ago is `running`; older is `unknown` (no end record). */
export const RUNNING_WINDOW_MS = 30 * 60 * 1000;
/** A CI snapshot older than this sets `stale: true` on every CI gate. */
export const CI_STALE_MS = 24 * 60 * 60 * 1000;
/** A run line longer than this (UTF-8 bytes) is malformed. */
export const RUN_LINE_MAX_BYTES = 2048;
const DAY_MS = 24 * 60 * 60 * 1000;
const RECENT_MAX = 10;

export type StartLine = { kind: "start"; run: string; gate: string; ts: number; sha: string | null; branch: string | null; worktree: string | null; bead: string | null };
export type EndLine = { kind: "end"; run: string; gate: string; ts: number; status: RunStatus; exit: number | null; durationMs: number | null };
export type RunLine = StartLine | EndLine;

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const textOf = (v: unknown, max: number): string | null => (typeof v === "string" && v.length > 0 && v.length <= max ? v : null);
const optionalText = (v: unknown, max: number): string | null => (v === undefined || v === null ? null : textOf(v, max));

/** One runs.jsonl line. Returns null when the line is malformed (not JSON, not an object, v != 1, unknown e, a missing run/gate/ts, an end status outside the list, or over 2 KiB). Only the allowlisted keys are kept. */
export function parseRunLine(line: string): RunLine | null {
  if (new TextEncoder().encode(line).byteLength > RUN_LINE_MAX_BYTES) return null;
  let parsed: unknown;
  try { parsed = JSON.parse(line); } catch { return null; }
  if (!isObj(parsed) || parsed.v !== 1) return null;
  const run = textOf(parsed.run, 32);
  const gate = textOf(parsed.gate, 200);
  const ts = parsed.ts;
  if (run === null || gate === null || typeof ts !== "number" || !Number.isFinite(ts)) return null;
  if (parsed.e === "start") {
    // A bead that does not match the id rule is dropped, not stored; the record itself is kept.
    const bead = typeof parsed.bead === "string" && BEAD_REF_RE.test(parsed.bead) ? parsed.bead : null;
    return { kind: "start", run, gate, ts, sha: optionalText(parsed.sha, 40), branch: optionalText(parsed.branch, 200), worktree: optionalText(parsed.worktree, 4096), bead };
  }
  if (parsed.e === "end") {
    const status = RUN_STATUSES.find(s => s === parsed.status);
    if (status === undefined) return null;
    const exit = typeof parsed.exit === "number" && Number.isInteger(parsed.exit) ? parsed.exit : null;
    const durationMs = typeof parsed.duration_ms === "number" && Number.isFinite(parsed.duration_ms) ? parsed.duration_ms : null;
    return { kind: "end", run, gate, ts, status, exit, durationMs };
  }
  return null;
}

type RunGroup = { run: string; start: StartLine | null; end: EndLine | null; gateRef: string };
/** The time a run is shown at: its end record when it has one, else its start. */
const runAt = (r: RunGroup): number => r.end?.ts ?? r.start?.ts ?? 0;
/** The time a run is ordered by: its start, else its end. */
const runKey = (r: RunGroup): number => r.start?.ts ?? r.end?.ts ?? 0;

/** A local gate's run state: the end status (pass stays pass, anything else fails), or running / unknown while there is no end record. */
function localRunState(r: RunGroup, now: number): GateState {
  if (r.end !== null) return r.end.status === "pass" ? "pass" : "fail";
  return r.start !== null && now - r.start.ts < RUNNING_WINDOW_MS ? "running" : "unknown";
}

function localLastRun(r: RunGroup): NonNullable<GateView["lastRun"]> {
  return {
    at: runAt(r), durationMs: r.end?.durationMs ?? null, exit: r.end?.exit ?? null,
    sha: r.start?.sha ?? null, branch: r.start?.branch ?? null, worktree: r.start?.worktree ?? null, bead: r.start?.bead ?? null,
  };
}

/** Advisory gate whose advisory_until day has ended: now >= the start of the next UTC day. A malformed date is not expired. */
export function advisoryExpired(g: ManifestGate, now: number): boolean {
  if (g.mode !== "advisory" || g.advisory_until === null) return false;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(g.advisory_until);
  if (m === null) return false;
  const year = Number(m[1]), month = Number(m[2]), day = Number(m[3]);
  const start = new Date(Date.UTC(year, month - 1, day));
  if (start.getUTCFullYear() !== year || start.getUTCMonth() !== month - 1 || start.getUTCDate() !== day) return false;
  return now >= start.getTime() + DAY_MS;
}

function gateView(g: ManifestGate, state: GateState, lastRun: GateView["lastRun"], recent: GateView["recent"], stale: boolean, now: number): GateView {
  return {
    id: g.id, name: g.name, hook: g.hook, source: g.source, mode: g.mode, stage: g.stage, wired: g.wired,
    state, expired: advisoryExpired(g, now), stale, lastRun, recent,
  };
}

const CI_RANK: Record<CiStatus, number> = { pass: 0, unknown: 1, skipped: 2, cancelled: 3, running: 4, fail: 5 };
/** The worst leg: fail > running > cancelled > skipped > unknown > pass. */
function worstCi(statuses: readonly CiStatus[]): CiStatus {
  return statuses.reduce((a, b) => (CI_RANK[b] > CI_RANK[a] ? b : a));
}

/** The default-branch run of this gate's workflow, newest by created_at (ties by id). A CI gate's state is its worst matching job; with none, the run's own status. */
function ciGateView(g: ManifestGate, ci: CiFile | null, now: number): GateView {
  const workflow = g.workflow ?? null;
  const branch = ci?.default_branch ?? null;
  const runs = ci === null || workflow === null || branch === null
    ? []
    : ci.runs.filter(r => r.workflow === workflow && r.branch === branch).sort((a, b) => a.created_at - b.created_at || a.id - b.id);
  const latest = runs.at(-1) ?? null;
  const legs = latest !== null && g.name !== "" ? latest.jobs.filter(j => j.name === g.name || j.name.startsWith(g.name)) : [];
  const state: GateState = latest === null ? "no-runs" : legs.length > 0 ? worstCi(legs.map(j => j.status)) : latest.status;
  const lastRun: GateView["lastRun"] = latest === null
    ? null
    : { at: latest.updated_at, durationMs: latest.updated_at - latest.created_at, exit: null, sha: latest.sha, branch: latest.branch, worktree: null, bead: null };
  const recent: GateView["recent"] = runs.slice(-RECENT_MAX).map(r => ({ at: r.updated_at, state: r.status }));
  return gateView(g, state, lastRun, recent, ci !== null && now - ci.fetched_at > CI_STALE_MS, now);
}

/** Reduce the manifest, the run lines (oldest first) and the CI snapshot (or null) at `now` (epoch ms). Also counts the malformed run lines. */
export function reduceGatesDetailed(manifest: GatesManifest, runLines: readonly string[], ci: CiFile | null, now: number): { gates: GateView[]; malformed: number } {
  const byId = new Map<string, ManifestGate>();
  const byName = new Map<string, ManifestGate[]>();
  for (const g of manifest.gates) {
    if (!byId.has(g.id)) byId.set(g.id, g);
    byName.set(g.name, [...(byName.get(g.name) ?? []), g]);
  }
  // A record names a gate by id, or by name when exactly one gate has that name. Anything else is ignored (not malformed).
  const resolve = (ref: string): ManifestGate | null => {
    const hit = byId.get(ref);
    if (hit !== undefined) return hit;
    const named = byName.get(ref);
    return named !== undefined && named.length === 1 ? named[0] : null;
  };

  let malformed = 0;
  const groups = new Map<string, RunGroup>();
  for (const raw of runLines) {
    if (raw.trim() === "") continue;
    const line = parseRunLine(raw);
    if (line === null) { malformed++; continue; }
    const grp: RunGroup = groups.get(line.run) ?? { run: line.run, start: null, end: null, gateRef: line.gate };
    if (line.kind === "start") { grp.start = line; grp.gateRef = line.gate; }
    else { grp.end = line; if (grp.start === null) grp.gateRef = line.gate; }
    groups.set(line.run, grp);
  }

  const perGate = new Map<string, RunGroup[]>();
  for (const grp of groups.values()) {
    const g = resolve(grp.gateRef);
    if (g === null) continue;
    perGate.set(g.id, [...(perGate.get(g.id) ?? []), grp]);
  }
  for (const list of perGate.values()) list.sort((a, b) => runKey(a) - runKey(b));

  const gates = manifest.gates.map((g): GateView => {
    if (g.source === "ci") return ciGateView(g, ci, now);
    const runs = perGate.get(g.id) ?? [];
    const latest = runs.at(-1) ?? null;
    const state: GateState = g.mode === "off" ? "off" : latest === null ? (g.wired ? "no-runs" : "not-wired") : localRunState(latest, now);
    const recent: GateView["recent"] = runs.slice(-RECENT_MAX).map(r => ({ at: runAt(r), state: localRunState(r, now) }));
    return gateView(g, state, latest === null ? null : localLastRun(latest), recent, false, now);
  });
  return { gates, malformed };
}

export function reduceGates(manifest: GatesManifest, runLines: readonly string[], ci: CiFile | null, now: number): GateView[] {
  return reduceGatesDetailed(manifest, runLines, ci, now).gates;
}

/** ci.json as the panels show it. `stale` is a snapshot older than 24 h. */
export function ciViewOf(ci: CiFile, now: number): CiView {
  return {
    state: ci.state, reason: ci.reason, fetchedAt: ci.fetched_at, defaultBranch: ci.default_branch,
    stale: now - ci.fetched_at > CI_STALE_MS,
    runs: ci.runs.map(r => ({
      id: r.id, workflow: r.workflow, branch: r.branch, sha: r.sha, event: r.event, status: r.status, createdAt: r.created_at, updatedAt: r.updated_at,
      jobs: r.jobs.map(j => ({ name: j.name, status: j.status, startedAt: j.started_at, completedAt: j.completed_at })),
    })),
  };
}
