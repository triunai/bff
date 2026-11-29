// The assembler (lane L2b, loop-model). Runs every feed under its own deadline (work/deadline.ts, 2,000 ms), caches per repo for 15 s,
// allows one build at a time per repo (single flight), reads the gates and Agent Glass through their frozen stubs, and hands the facts to buildStages.
// A feed that is absent, times out or errors leaves its tiles `not-connected`; nothing here ever reports a zero for a missing feed.
import { stat } from "node:fs/promises";
import { join } from "node:path";
import { DeadlineError, withDeadline } from "./deadline.ts";
import { readWorkSnapshot } from "./bdi-feed.ts";
import { decisionsWaiting, kpis } from "./surface-model.ts";
import { readRepoHealth } from "../health-feed.ts";
import { readSpineIndex } from "../spine-feed.ts";
import { readFleetIncidents } from "../ledger-feed.ts";
import { readGatesSnapshot } from "./gates-feed.ts";
import { detectAgentGlass } from "./agent-glass.ts";
import { readDrift, readWorktrees } from "./loop-readers.ts";
import { buildStages } from "./factory-loop-model.ts";
import { NO_AGENT_GLASS, type FeedCoverage, type LoopDeps, type LoopFeedId, type LoopInputs, type LoopSnapshot } from "./loop-contract.ts";
import type { WorkSurfaceSnapshot } from "./surface-types.ts";

const DEFAULT_FEED_DEADLINE_MS = 2_000;
const DEFAULT_CACHE_MS = 15_000;
const DAY = 86_400_000;

/** One feed's answer: the piece of LoopInputs it fills, and its coverage state. */
type FeedOutcome = { piece: Partial<LoopInputs>; state: FeedCoverage["state"] };
type FeedReader = (repo: string) => Promise<FeedOutcome>;

const NOT_CONNECTED: FeedOutcome = { piece: {}, state: "not-connected" };

/** Work feed: counts only. ready/waiting/blocked/review come from the one `kpis()` definition; waiting is the open beads that are not ready. */
async function readWork(repo: string, now: number): Promise<FeedOutcome> {
  const r = await readWorkSnapshot(repo, { now });
  if (!r.ok) return { piece: { work: null }, state: "error" };
  const s: WorkSurfaceSnapshot = r.value;
  const k = kpis(s, now);
  const open = s.issues.filter(i => i.status === "open").length;
  const createdLast24h = s.issues.filter(i => { const t = Date.parse(i.createdAt); return Number.isFinite(t) && now - t <= DAY; }).length;
  const landedToday = s.issues.filter(i => i.status === "closed" && new Date(i.updatedAt).toDateString() === new Date(now).toDateString()).length;
  const underReview = s.issues.filter(i => i.status === "in_progress" && i.labels.includes("review")).length;
  return {
    piece: { work: { ready: k.ready, waiting: Math.max(0, open - k.ready), blocked: k.blocked, createdLast24h, heldAtGate: k.review, underReview, landedToday, decisionsWaiting: decisionsWaiting(s, now).length } },
    state: "ok",
  };
}

/** Health feed: git counts for ship and hygiene. Uncommitted is the sum of staged, unstaged and untracked paths. */
async function readHealth(repo: string): Promise<FeedOutcome> {
  const r = await readRepoHealth(repo);
  if (!r.ok) return { piece: { health: null }, state: "error" };
  const h = r.value;
  const uncommitted = h.uncommitted.staged + h.uncommitted.unstaged + h.uncommitted.untracked;
  return { piece: { health: { unpushed: h.unpushed.count, uncommitted, unremoted: h.unremotedCommits ?? null } }, state: "ok" };
}

/** Spine feed: open threads are the threads whose status is not done. */
async function readSpine(repo: string): Promise<FeedOutcome> {
  const r = await readSpineIndex(repo);
  if (r.state !== "ok") return { piece: { spine: null }, state: r.state === "missing" ? "not-connected" : "error" };
  return { piece: { spine: { openThreads: r.index.threads.filter(t => t.status !== "done").length } }, state: "ok" };
}

/** Incidents feed: the open rows of the fleet incident ledger. */
async function readIncidents(repo: string): Promise<FeedOutcome> {
  const r = await readFleetIncidents(repo);
  if (r.state === "missing") return NOT_CONNECTED;
  if (r.state === "invalid") return { piece: { incidents: null }, state: "error" };
  return { piece: { incidents: { open: r.incidents.filter(i => i.status === "open").length } }, state: "ok" };
}

/** Files feed: presence of the instruction files (hygiene.md at the root or under docs/) and the age of docs/hot-state.md. Stat only. */
async function readFiles(repo: string, now: number): Promise<FeedOutcome> {
  const exists = async (rel: string) => { try { await stat(join(repo, rel)); return true; } catch { return false; } };
  const names: string[] = ["AGENTS.md", "CLAUDE.md", "lefthook.yml", ".bff.json"];
  const instructionFiles = await Promise.all(names.map(async name => ({ name, present: await exists(name) })));
  const hygienePresent = (await exists("hygiene.md")) || (await exists(join("docs", "hygiene.md")));
  instructionFiles.push({ name: "hygiene.md", present: hygienePresent });
  let hotStateAgeMs: number | null = null;
  try { hotStateAgeMs = Math.max(0, now - (await stat(join(repo, "docs", "hot-state.md"))).mtimeMs); } catch { hotStateAgeMs = null; }
  return { piece: { files: { instructionFiles, hotStateAgeMs } }, state: "ok" };
}

/** The feed table. `fleet` and `panes` need a BB service (telemetry, herdr): they stay not-connected unless `deps.read` supplies them (server.ts, tui/loop-app.ts via serviceReaders). `worktrees` and `drift` read git and bdi directly. */
function defaultReaders(now: () => number): Partial<Record<LoopFeedId, FeedReader>> {
  return {
    work: repo => readWork(repo, now()),
    health: readHealth,
    spine: readSpine,
    incidents: readIncidents,
    files: repo => readFiles(repo, now()),
    worktrees: async repo => { const w = await readWorktrees(repo, now()); return w ? { piece: { worktrees: w }, state: "ok" } : NOT_CONNECTED; },
    drift: async repo => { const d = await readDrift(repo, now()); return d ? { piece: { drift: d }, state: "ok" } : NOT_CONNECTED; },
    gates: async repo => {
      const g = await readGatesSnapshot(repo);
      return { piece: { gates: g }, state: g.state === "ok" ? "ok" : "not-connected" };
    },
    agentglass: async repo => ({ piece: { agentGlass: await detectAgentGlass(repo) }, state: "ok" }),
  };
}

type Cached = { at: number; snap: LoopSnapshot };
const cache = new Map<string, Cached>();
const inflight = new Map<string, Promise<LoopSnapshot>>();

/** Build the snapshot: every feed in parallel, each under its own deadline. A timed-out feed never blocks the others. */
async function build(repo: string, deps: LoopDeps, now: () => number): Promise<LoopSnapshot> {
  const at = now();
  const deadline = deps.feedDeadlineMs ?? DEFAULT_FEED_DEADLINE_MS;
  const readers: Partial<Record<LoopFeedId, FeedReader>> = { ...defaultReaders(now) };
  for (const [id, fn] of Object.entries(deps.read ?? {}) as [LoopFeedId, (repo: string) => Promise<unknown>][]) {
    // A test or caller reader resolves to the LoopInputs piece for that feed, or null when the feed is not connected.
    readers[id] = async r => {
      const v = await fn(r);
      return v === null || v === undefined ? NOT_CONNECTED : { piece: v as Partial<LoopInputs>, state: "ok" };
    };
  }

  const inputs: LoopInputs = {
    repo, gates: null, agentGlass: null, work: null, fleet: null, panes: null, drift: null, incidents: null,
    worktrees: null, health: null, spine: null, files: null, feeds: [],
  };
  const feedIds: LoopFeedId[] = ["work", "fleet", "panes", "drift", "incidents", "worktrees", "health", "spine", "files", "gates", "agentglass"];

  const results = await Promise.all(feedIds.map(async (id): Promise<FeedCoverage> => {
    const reader = readers[id];
    const started = now();
    if (!reader) return { id, state: "not-connected", ms: 0 };
    try {
      const out = await withDeadline(reader(repo), deadline, `feed ${id} timed out`);
      Object.assign(inputs, out.piece);
      return { id, state: out.state, ms: Math.max(0, now() - started) };
    } catch (e) {
      const state = e instanceof DeadlineError ? "timeout" : "error";
      return { id, state, ms: Math.max(0, now() - started) };
    }
  }));
  inputs.feeds = results;

  const stages = buildStages(inputs, at);
  const gates = inputs.gates;
  const gatesSummary = gates && gates.state === "ok"
    ? {
      state: "ok" as const, total: gates.gates.length, wired: gates.gates.filter(g => g.wired).length,
      pass: gates.gates.filter(g => g.state === "pass").length, fail: gates.gates.filter(g => g.state === "fail").length,
      running: gates.gates.filter(g => g.state === "running").length, notWired: gates.gates.filter(g => !g.wired).length,
      advisoryExpired: gates.gates.filter(g => g.expired).length,
    }
    : { state: gates?.state ?? ("missing" as const), total: 0, wired: 0, pass: 0, fail: 0, running: 0, notWired: 0, advisoryExpired: 0 };
  return {
    v: 1, repo, at, stages, gates: gatesSummary,
    pairs: { agentGlass: inputs.agentGlass ?? NO_AGENT_GLASS }, coverage: { feeds: results },
  };
}

/** The Factory loop snapshot for one repo. Cached 15 s per repo; concurrent calls share one build. */
export async function readFactoryLoop(repo: string, deps: LoopDeps = {}): Promise<LoopSnapshot> {
  const now = deps.now ?? Date.now;
  const cacheMs = deps.cacheMs ?? DEFAULT_CACHE_MS;
  const hit = cache.get(repo);
  if (hit && cacheMs > 0 && now() - hit.at < cacheMs) return hit.snap;
  const running = inflight.get(repo);
  if (running) return running;
  const p = build(repo, deps, now).then(snap => {
    cache.set(repo, { at: snap.at, snap });
    return snap;
  }).finally(() => { inflight.delete(repo); });
  inflight.set(repo, p);
  return p;
}
