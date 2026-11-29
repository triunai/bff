// Plain-text rows for the Factory loop and the process list. PURE: no clocks, no I/O. Shared by the BB panels and the TUI so both say the same words.
// A signal that is not connected reads "not connected", never zero. Only fixed phrases and counts are shown.
import type { LoopSnapshot, ProcessSnapshot, SignalState, StageCard } from "./loop-contract.ts";

export const STATE_GLYPH: Record<SignalState, string> = { ok: "ok", warn: "warn", fail: "FAIL", running: "run", unknown: "?", "not-connected": "--" };

/** One line per stage tile: "1 Inputs  ok  3 ready, 2 waiting". */
export function stageLine(s: StageCard): string {
  const vals = s.signals.map(x => `${x.label} ${x.value}`).join(", ");
  return `${s.n ?? "-"} ${s.title}  ${STATE_GLYPH[s.state]}${vals ? `  ${vals}` : ""}`;
}
export function gatesLine(g: LoopSnapshot["gates"]): string {
  if (g.state !== "ok") return `gates: ${g.state === "missing" ? "not scanned yet" : "unreadable"}`;
  return `gates: ${g.pass} pass, ${g.fail} fail, ${g.running} running, ${g.notWired} not wired (${g.total} total)`;
}
export function loopLines(s: LoopSnapshot): string[] {
  const out = s.stages.map(stageLine);
  out.push(gatesLine(s.gates));
  const ag = s.pairs.agentGlass;
  out.push(`agent glass: ${ag.state}${ag.state === "hooks-only" || ag.state === "installed" ? `, ${ag.hooks.commands} hook commands in ${ag.hooks.files} files` : ""}`);
  const nexts = s.stages.filter(x => x.next).map(x => `${x.title}: ${x.next}`);
  for (const n of nexts.slice(0, 3)) out.push(`next  ${n}`);
  return out;
}
export function procLines(s: ProcessSnapshot): string[] {
  if (s.state !== "ok") return [`processes: ${s.state}${s.note ? ` (${s.note})` : ""}`];
  const out = s.rows.map(r => `${String(r.pid).padStart(6)}  ${r.verdict.padEnd(5)} ${r.kind.padEnd(10)} ${r.name}  cpu ${r.cpu.toFixed(0)}%  ${r.rssMb.toFixed(0)} MB${r.ports.length ? `  :${r.ports.join(",")}` : ""}`);
  out.push(`${s.rows.length} listed, ${s.hidden.notYours} not yours, ${s.hidden.protected} protected. Read only: nothing here stops a process.`);
  return out;
}
