// `osiris-tui.mjs loop --once [--json] --repo <path>` (amendment A1). Owned by lane L3b (loop-tui) beyond this stub. Prints ONE LoopSnapshot as JSON
// (or a text summary) and exits; read only, writes nothing. `bff status` runs this per repo (bff/status.py), so the JSON shape is the contract.
import { resolve } from "node:path";
import { readFactoryLoop } from "../work/factory-loop-feed.ts";
import { termSafe } from "./sanitize.ts";
import { loopLines } from "../work/factory-loop-text.ts";
import { readWorkSnapshot } from "../work/bdi-feed.ts";
import { createTelemetryService } from "../work/telemetry-rpc.ts";
import { defaultDeps } from "../work/dispatch.ts";
import { readHerdrFeed, readHerdrPanes, resolveHerdrBin } from "../herdr-feed.ts";
import { serviceReaders } from "../work/loop-readers.ts";

/** The same fleet and herdr sources `osiris factory` reads, for the loop's Orchestration and Model tiles. */
export function liveLoopReaders() {
  const svc = createTelemetryService({ readSnapshot: r => readWorkSnapshot(r) }), herdr = defaultDeps({ herdrBin: () => resolveHerdrBin() }).herdr;
  return serviceReaders({ fleet: () => svc.fleet(), panes: () => readHerdrPanes(herdr, () => readHerdrFeed()) });
}

export type LoopArgs = { repo: string; once: boolean; json: boolean; help?: boolean };
export function parseLoopArgs(argv: readonly string[]): LoopArgs {
  const i = argv.indexOf("--repo");
  return { repo: resolve((i >= 0 ? argv[i + 1] : undefined) ?? process.cwd()), once: argv.includes("--once"), json: argv.includes("--json"), help: argv.includes("--help") || argv.includes("-h") };
}

/** Exit 0 with a snapshot; 2 for a missing --once (the live loop view is the LOOP tab of `factory`); 1 when the read fails. */
export async function runLoop(a: LoopArgs, log: (s: string) => void = console.log, readers?: ReturnType<typeof liveLoopReaders>): Promise<number> {
  if (a.help) { log("usage: osiris-tui.mjs loop --once [--json] [--repo <path>]  (read only; prints the Factory loop of one repo)"); return 0; }
  if (!a.once) { console.error("usage: osiris-tui.mjs loop --once [--json] [--repo <path>]  (the live view is the LOOP tab of `factory`)"); return 2; }
  try {
    const snap = await readFactoryLoop(a.repo, { read: readers ?? liveLoopReaders() });
    if (a.json) { log(JSON.stringify(snap)); return 0; }
    for (const l of loopLines(snap)) log(termSafe(l));
    return 0;
  } catch (e) { console.error(termSafe(`loop: ${(e as Error).message}`)); return 1; }
}
