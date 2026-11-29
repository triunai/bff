// Feed readers for the Factory loop that the assembler (factory-loop-feed.ts) cannot own: worktrees and drift (default readers, no BB service
// needed) and the fleet / herdr-pane mappers (the caller passes the BB-service-backed source: server.ts and tui/loop-app.ts do).
// Every mapper returns the LoopInputs piece for ONE feed, or null when that feed has no honest answer (never a zero for a missing feed).
// Read only: git reads go through the guarded prune reader (argv allow-list), bd through bdi.
import { readWorkSnapshot } from "./bdi-feed.ts";
import { driftFindings, type DriftFinding } from "./drift.ts";
import type { GitState } from "./git-worktree-probe.ts";
import type { FleetSnapshot } from "./fleet-types.ts";
import type { LoopInputs } from "./loop-contract.ts";
import type { HerdrPanesResult } from "../herdr-feed.ts";
import { countStatus } from "./git-worktree-probe.ts";
import { LIST_READ, STATUS_PRUNE_READ, TIME_READ, parseListing, planPrune, readGit, type PruneGit } from "../tui/prune-git.ts";
import type { PrunePlan } from "../tui/prune-model.ts";

const ACTIVE_MS = 30 * 60_000; // same windows as the Worktrees tab (tui/worktrees-model.ts stateOf)
const STALE_MS = 7 * 86_400_000;
const FACTS_TTL_MS = 5_000;

type Same = (a: readonly string[], b: readonly string[]) => boolean;
const same: Same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);

/** What one pass over a repo's worktrees learned: the prune plan plus per-worktree dirty count, branch and last commit time. */
export type WorktreeFacts = { plan: PrunePlan; rows: { path: string; branch: string | null; dirty: number | null; lastAt: number | null }[] };

/** One `planPrune` pass (list, status, HEAD, commit time per worktree; the same bounded, allow-listed reads `osiris prune` makes) with the status and
 *  commit time of each worktree recorded as they go by, so the loop needs no second git pass. null when the listing itself fails. */
export async function collectWorktreeFacts(repo: string, now: number, git: PruneGit = readGit): Promise<WorktreeFacts | null> {
  const dirty = new Map<string, number | null>(), at = new Map<string, number | null>();
  let listed: ReturnType<typeof parseListing> = [];
  const spy: PruneGit = async (cwd, args) => {
    const r = await git(cwd, args);
    if (same(args, LIST_READ)) { if (r.ok) listed = parseListing(r.value); }
    else if (same(args, STATUS_PRUNE_READ)) dirty.set(cwd, r.ok ? countStatus(r.value) : null);
    else if (same(args, TIME_READ)) at.set(cwd, r.ok && /^\d+$/.test(r.value.trim()) ? Number(r.value.trim()) * 1000 : null);
    return r;
  };
  const plan = await planPrune(repo, { now, minIdleDays: 3, installed: null }, { git: spy, panes: [] });
  if ("error" in plan) return null;
  const rows = listed.filter(w => !w.prunable && !w.bare).map(w => ({ path: w.path, branch: w.branch, dirty: dirty.get(w.path) ?? null, lastAt: at.get(w.path) ?? null }));
  return { plan, rows };
}

/** Pure. active = a commit in the last 30 min; else dirty = uncommitted changes; else stale = no commit for over 7 days (the Worktrees tab's own states). */
export function worktreesPiece(f: WorktreeFacts, now: number): LoopInputs["worktrees"] {
  let active = 0, dirty = 0, stale = 0;
  for (const r of f.rows) {
    if (r.lastAt !== null && now - r.lastAt < ACTIVE_MS) active++;
    else if ((r.dirty ?? 0) > 0) dirty++;
    else if (r.lastAt !== null && now - r.lastAt > STALE_MS) stale++;
  }
  return { active, dirty, stale, prunableSafe: f.plan.safe.length };
}

/** Pure. Counts of the rules the loop shows; `total` is every finding. */
export function driftPiece(findings: readonly DriftFinding[]): LoopInputs["drift"] {
  return { orphanClaim: findings.filter(d => d.rule === "orphan-claim").length, closedWorktreeDirty: findings.filter(d => d.rule === "closed-worktree-dirty").length, total: findings.length };
}

/** Pure. Lanes live / idle and live lanes by model from the fleet summary. Cost today = priced spend of the lanes last active today (null when
 *  lanes were active today but none could be priced: never a silent $0). null when `f` is absent. */
export function fleetPiece(f: FleetSnapshot | null | undefined, now: number): LoopInputs["fleet"] {
  if (!f) return null;
  const d = new Date(now); d.setHours(0, 0, 0, 0);
  const today = f.lanes.filter(l => l.lastAt !== null && l.lastAt >= d.getTime());
  const priced = today.filter(l => l.costUsd !== null);
  const costTodayUsd = today.length === 0 ? 0 : priced.length === 0 ? null : priced.reduce((s, l) => s + (l.costUsd ?? 0), 0);
  return { live: f.summary.live, idle: f.summary.idle, byModel: f.summary.byModel.filter(m => m.live > 0).map(m => ({ model: m.label, lanes: m.live })), costTodayUsd };
}

/** Pure. Herdr panes by agent. An unreachable herdr is "not connected" (null), but a running herdr with no panes is a real 0. */
export function panesPiece(r: HerdrPanesResult | null | undefined): LoopInputs["panes"] {
  if (!r || r.state === "unreachable") return null;
  const by = new Map<string, number>();
  for (const p of r.panes) by.set(p.agent ?? "other", (by.get(p.agent ?? "other") ?? 0) + 1);
  return { total: r.panes.length, byAgent: [...by].map(([agent, panes]) => ({ agent, panes })).sort((a, b) => b.panes - a.panes || a.agent.localeCompare(b.agent)) };
}

// ---- default readers (LoopFeedReader results: { piece, state }) -----------------------------------------------------------------------------
const facts = new Map<string, { at: number; p: Promise<WorktreeFacts | null> }>();
/** One git pass per repo shared by the worktrees and drift feeds of the same build (5 s window). */
export function worktreeFactsOnce(repo: string, now: number, git?: PruneGit): Promise<WorktreeFacts | null> {
  const hit = facts.get(repo);
  if (hit && Date.now() - hit.at < FACTS_TTL_MS && !git) return hit.p;
  const p = collectWorktreeFacts(repo, now, git);
  if (!git) { facts.set(repo, { at: Date.now(), p }); void p.catch(() => facts.delete(repo)); }
  return p;
}
export const clearWorktreeFacts = (): void => facts.clear();

/** The worktrees piece, or null when git could not list them. */
export async function readWorktrees(repo: string, now: number, git?: PruneGit): Promise<LoopInputs["worktrees"]> {
  const f = await worktreeFactsOnce(repo, now, git);
  return f ? worktreesPiece(f, now) : null;
}

/** The drift piece: the beads snapshot (bdi) plus the worktree facts for `closed-worktree-dirty`. null when there is no beads snapshot (no beads in
 *  this repo, bd missing): drift needs the tracker, so it is not connected rather than zero. A missing git listing only loses the worktree rules. */
export async function readDrift(repo: string, now: number, git?: PruneGit): Promise<LoopInputs["drift"]> {
  const [snap, f] = await Promise.all([readWorkSnapshot(repo, { now }), worktreeFactsOnce(repo, now, git)]);
  if (!snap.ok) return null;
  const state: GitState = new Map((f?.rows ?? []).map(r => [r.path, { dirty: r.dirty, branch: r.branch }]));
  return driftPiece(driftFindings(snap.value, state, now));
}

/** The BB-service-backed readers: the caller passes the telemetry fleet and the herdr pane list it already owns (server.ts, tui/loop-app.ts).
 *  Shape = LoopDeps["read"]: each resolves to a `{ feed: piece }` object, or null when the feed is not connected. A throw is an error, never a zero. */
export type LoopSources = {
  fleet: () => Promise<{ ok: true; value: FleetSnapshot } | { ok: false; reason: string }>;
  panes: () => Promise<HerdrPanesResult>;
  now?: () => number;
};
export function serviceReaders(s: LoopSources): { fleet: (repo: string) => Promise<unknown>; panes: (repo: string) => Promise<unknown> } {
  const now = s.now ?? Date.now;
  return {
    fleet: async () => { const r = await s.fleet(); const p = r.ok ? fleetPiece(r.value, now()) : null; return p ? { fleet: p } : null; },
    panes: async () => { const p = panesPiece(await s.panes()); return p ? { panes: p } : null; },
  };
}
