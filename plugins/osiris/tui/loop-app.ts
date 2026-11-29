// `osiris-tui.mjs loop --once [--json] --repo <path>` (amendment A1). Owned by lane L3b (loop-tui) beyond this stub. Prints ONE LoopSnapshot as JSON
// (or a text summary) and exits; read only, writes nothing. `bff status` runs this per repo (bff/status.py), so the JSON shape is the contract.
import { resolve } from "node:path";
import { readFactoryLoop } from "../work/factory-loop-feed.ts";
import { termSafe } from "./sanitize.ts";

export type LoopArgs = { repo: string; once: boolean; json: boolean };
export function parseLoopArgs(argv: readonly string[]): LoopArgs {
  const i = argv.indexOf("--repo");
  return { repo: resolve((i >= 0 ? argv[i + 1] : undefined) ?? process.cwd()), once: argv.includes("--once"), json: argv.includes("--json") };
}

/** Exit 0 with a snapshot; 2 for a missing --once (the live loop view is the LOOP tab of `factory`); 1 when the read fails. */
export async function runLoop(a: LoopArgs, log: (s: string) => void = console.log): Promise<number> {
  if (!a.once) { console.error("usage: osiris-tui.mjs loop --once [--json] [--repo <path>]  (the live view is the LOOP tab of `factory`)"); return 2; }
  try {
    const snap = await readFactoryLoop(a.repo);
    if (a.json) { log(JSON.stringify(snap)); return 0; }
    for (const s of snap.stages) log(termSafe(`${s.n ?? "-"} ${s.title}  ${s.state}`));
    return 0;
  } catch (e) { console.error(termSafe(`loop: ${(e as Error).message}`)); return 1; }
}
