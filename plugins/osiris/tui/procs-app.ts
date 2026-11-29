// `osiris-tui.mjs procs [--once] [--json]`. READ ONLY: lists your own dev servers, test hosts and containers
// with a stop / check / keep verdict and a copyable command. It never kills, signals or spawns anything but the fixed `ps` and `lsof` reads in work/process-feed.ts.
import { readProcessSnapshot } from "../work/process-feed.ts";
import { termSafe } from "./sanitize.ts";
import { procLines } from "../work/factory-loop-text.ts";

export type ProcsArgs = { once: boolean; json: boolean; help?: boolean };
export const parseProcsArgs = (argv: readonly string[]): ProcsArgs => ({ once: argv.includes("--once"), json: argv.includes("--json"), help: argv.includes("--help") || argv.includes("-h") });

export async function runProcs(a: ProcsArgs, log: (s: string) => void = console.log): Promise<number> {
  if (a.help) { log("usage: osiris-tui.mjs procs [--once] [--json]  (read only; lists your dev processes with a stop/check/keep verdict, never kills)"); return 0; }
  try {
    const snap = await readProcessSnapshot();
    if (a.json) { log(JSON.stringify(snap)); return 0; }
    for (const l of procLines(snap)) log(termSafe(l));
    return 0;
  } catch (e) { console.error(termSafe(`procs: ${(e as Error).message}`)); return 1; }
}
