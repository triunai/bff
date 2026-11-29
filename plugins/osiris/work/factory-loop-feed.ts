// STUB (lane L0). Owned by lane L2b (loop-model): the assembler. Runs every feed with its own 2 s deadline (work/deadline.ts), caches per repo for 15 s,
// allows one build at a time per repo, calls readGatesSnapshot and detectAgentGlass, and hands the facts to buildStages. The signature is frozen.
import { NO_AGENT_GLASS, type LoopDeps, type LoopSnapshot } from "./loop-contract.ts";
import { buildStages } from "./factory-loop-model.ts";

/** Until L2b lands this answers a valid snapshot in which every tile is not-connected. */
export async function readFactoryLoop(repo: string, deps: LoopDeps = {}): Promise<LoopSnapshot> {
  const at = (deps.now ?? Date.now)();
  return {
    v: 1, repo, at, stages: buildStages({ repo, gates: null, agentGlass: null, work: null, fleet: null, panes: null, drift: null, incidents: null, worktrees: null, health: null, spine: null, files: null, feeds: [] }, at),
    gates: { state: "missing", total: 0, wired: 0, pass: 0, fail: 0, running: 0, notWired: 0, advisoryExpired: 0 },
    pairs: { agentGlass: NO_AGENT_GLASS }, coverage: { feeds: [] },
  };
}
