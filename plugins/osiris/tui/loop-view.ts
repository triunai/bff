// STUB (lane L0). Owned by lane L3b (loop-tui): the LOOP lower tab of `osiris factory` (one line per tile, then a scrollable gate list).
// PURE: no clocks, no I/O. At any width no line is wider than `size.cols`. The signature is frozen.
import type { LoopSnapshot } from "../work/loop-contract.ts";
import { S, type Line, type Size } from "./term.ts";

export type LoopUi = { /** selected gate row (j/k) */ sel: number };
export const initialLoopUi = (): LoopUi => ({ sel: 0 });
/** Until L3b lands this draws one "not connected" line. */
export function renderLoop(_snap: LoopSnapshot | null, _ui: LoopUi, _size: Size): Line[] { return [[S("loop: not connected yet")]]; }
