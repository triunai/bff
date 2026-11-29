// STUB (lane L0). Owned by lane L2b (loop-model): the PURE part of the Factory loop. Turns LoopInputs into the 10 StageCards of work/loop-contract.ts
// (signals per the table in the plan section 2.2, worst-of stage state, the fixed `next` phrase table). No I/O, no clock beyond `now`. The signature is frozen.
import { STAGES, type LoopInputs, type StageCard } from "./loop-contract.ts";

/** Until L2b lands every tile reads "not connected" (never a zero). */
export function buildStages(_inputs: LoopInputs, _now: number): StageCard[] {
  return STAGES.map(s => ({ id: s.id, n: s.n, title: s.title, state: "not-connected" as const, signals: [], next: null }));
}
