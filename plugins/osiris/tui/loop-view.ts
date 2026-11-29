// The LOOP view of `osiris loop`: one line per tile, then the gates line and the next steps. PURE: no clocks, no I/O.
// At any width no line is wider than `size.cols`.
import type { LoopSnapshot } from "../work/loop-contract.ts";
import { loopLines } from "../work/factory-loop-text.ts";
import { S, clipLine, type Line, type Size } from "./term.ts";

export type LoopUi = { /** selected gate row (j/k) */ sel: number };
export const initialLoopUi = (): LoopUi => ({ sel: 0 });
export function renderLoop(snap: LoopSnapshot | null, _ui: LoopUi, size: Size): Line[] {
  if (!snap) return [clipLine([S("loop: reading")], size.cols)];
  return loopLines(snap).map(t => clipLine([S(t)], size.cols));
}
