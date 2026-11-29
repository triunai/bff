// `osiris-tui.mjs procs [--once] [--json]`. Owned by lane L4b (process-panel) beyond this stub. READ ONLY: lists your own dev servers, test hosts and containers
// with a stop / check / keep verdict and a copyable command. It never kills, signals or spawns anything but the fixed `ps` and `lsof` reads in work/process-feed.ts.
import { readProcessSnapshot } from "../work/process-feed.ts";
import { termSafe } from "./sanitize.ts";

export type ProcsArgs = { once: boolean; json: boolean };
export const parseProcsArgs = (argv: readonly string[]): ProcsArgs => ({ once: argv.includes("--once"), json: argv.includes("--json") });

export async function runProcs(a: ProcsArgs, log: (s: string) => void = console.log): Promise<number> {
  try {
    const snap = await readProcessSnapshot();
    if (a.json) { log(JSON.stringify(snap)); return 0; }
    log(termSafe(`processes: ${snap.state}${snap.note ? ` (${snap.note})` : ""}, ${snap.rows.length} listed`));
    return 0;
  } catch (e) { console.error(termSafe(`procs: ${(e as Error).message}`)); return 1; }
}
