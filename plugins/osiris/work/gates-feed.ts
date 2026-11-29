// Osiris gates reader (lane L2a, gates-reader). Reads <git-common-dir>/bff/gates/{manifest.json, runs.jsonl, runs.1.jsonl, ci.json} with bounded reads
// (manifest and ci at most 256 KiB each; the runs tail at most 512 KiB across runs.1.jsonl and runs.jsonl) and reduces them with work/gates-model.ts.
// Read only: this file never writes, never runs gh and never parses lefthook.yml (bff:docs/gates-format.md, D1).
import { open, type FileHandle } from "node:fs/promises";
import { join, resolve } from "node:path";
import { runGit } from "../git-feed.ts";
import { ciFile, gatesManifest, type CiFile, type CiView, type GatesFs, type GatesSnapshot } from "./loop-contract.ts";
import { ciViewOf, reduceGatesDetailed } from "./gates-model.ts";

const MANIFEST_MAX_BYTES = 256 * 1024;
const CI_MAX_BYTES = 256 * 1024;
const RUNS_TAIL_MAX_BYTES = 512 * 1024;
const PROBE_MS = 2000;

const scanHint = (repo: string): string => `Gates not connected yet. Run \`bff gates scan\` in ${repo}.`;
const utf8Bytes = (s: string): number => new TextEncoder().encode(s).byteLength;

/** The production reads. Bounded: `maxBytes` is the most read; a tail read takes the last `maxBytes` bytes. Null when absent, not a file or unreadable. */
export const defaultGatesFs: GatesFs = {
  async readText(path, maxBytes, tail = false) {
    let fh: FileHandle | null = null;
    try {
      fh = await open(path, "r");
      const st = await fh.stat();
      if (!st.isFile()) return null;
      const n = Math.min(st.size, maxBytes);
      const buf = Buffer.alloc(n);
      const { bytesRead } = await fh.read(buf, 0, n, tail ? st.size - n : 0);
      return buf.subarray(0, bytesRead).toString("utf8");
    } catch {
      return null;
    } finally {
      await fh?.close().catch(() => undefined);
    }
  },
  async commonDir(repo) {
    const r = await runGit(repo, ["rev-parse", "--git-common-dir"], { timeoutMs: PROBE_MS });
    return r.ok && r.value.trim() !== "" ? resolve(repo, r.value.trim()) : null;
  },
};

/** One tail read of a run log within `budget` bytes. A read that was cut (it filled the budget) may start inside a line, so its first line is dropped. */
async function readTail(io: GatesFs, path: string, budget: number): Promise<{ lines: string[]; bytes: number }> {
  if (budget <= 0) return { lines: [], bytes: 0 };
  const text = await io.readText(path, budget, true);
  if (text === null) return { lines: [], bytes: 0 };
  const bytes = utf8Bytes(text);
  const lines = text.split("\n");
  if (bytes >= budget) lines.shift();
  return { lines, bytes };
}

/** runs.1.jsonl (older) then runs.jsonl, within 512 KiB in total. */
async function readRunLines(io: GatesFs, dir: string): Promise<string[]> {
  const current = await readTail(io, join(dir, "runs.jsonl"), RUNS_TAIL_MAX_BYTES);
  const older = await readTail(io, join(dir, "runs.1.jsonl"), RUNS_TAIL_MAX_BYTES - current.bytes);
  return [...older.lines, ...current.lines];
}

type CiRead = { file: CiFile | null; view: CiView | null };
/** ci.json: absent gives no CI view. Unreadable gives an `unavailable` view that names the command to run. */
async function readCi(io: GatesFs, dir: string, now: number): Promise<CiRead> {
  const text = await io.readText(join(dir, "ci.json"), CI_MAX_BYTES, false);
  if (text === null) return { file: null, view: null };
  let json: unknown;
  try { json = JSON.parse(text); } catch { json = undefined; }
  const parsed = ciFile.safeParse(json);
  if (!parsed.success) {
    return { file: null, view: { state: "unavailable", reason: "ci.json is unreadable. Run `bff gates ci` to rewrite it.", fetchedAt: null, defaultBranch: null, stale: false, runs: [] } };
  }
  return { file: parsed.data, view: ciViewOf(parsed.data, now) };
}

/** Reads the gates files of `repo`. Missing: not scanned yet (names `bff gates scan`). Invalid: the manifest is unreadable. Otherwise the reduced gates. */
export async function readGatesSnapshot(repo: string, io: GatesFs = defaultGatesFs): Promise<GatesSnapshot> {
  const missing: GatesSnapshot = { v: 1, state: "missing", hint: scanHint(repo), manifestAt: null, ciAt: null, gates: [], ci: null, malformed: 0 };
  let common: string | null;
  try { common = await io.commonDir(repo); } catch { common = null; }
  if (common === null) return missing;
  const dir = join(common, "bff", "gates");

  const manifestText = await io.readText(join(dir, "manifest.json"), MANIFEST_MAX_BYTES, false);
  if (manifestText === null) return missing;
  let manifestJson: unknown;
  try { manifestJson = JSON.parse(manifestText); } catch { manifestJson = undefined; }
  const manifest = gatesManifest.safeParse(manifestJson);
  if (!manifest.success) {
    return { v: 1, state: "invalid", hint: `manifest.json is unreadable. Run \`bff gates scan\` in ${repo} to rewrite it.`, manifestAt: null, ciAt: null, gates: [], ci: null, malformed: 0 };
  }

  const now = Date.now();
  const ci = await readCi(io, dir, now);
  const runLines = await readRunLines(io, dir);
  const { gates, malformed } = reduceGatesDetailed(manifest.data, runLines, ci.file, now);
  return { v: 1, state: "ok", hint: null, manifestAt: manifest.data.scanned_at, ciAt: ci.file?.fetched_at ?? null, gates, ci: ci.view, malformed };
}

const CACHE_MS = 10_000;
const cache = new Map<string, { at: number; snap: GatesSnapshot }>();
const inflight = new Map<string, Promise<GatesSnapshot>>();
/** What the `gatesSnapshot` RPC calls: a per-repo cache of 10 s and one read in flight per repo, so a fast poller costs one `git rev-parse` per window. */
export function readGatesSnapshotCached(repo: string, now: () => number = Date.now): Promise<GatesSnapshot> {
  const hit = cache.get(repo);
  if (hit && now() - hit.at < CACHE_MS) return Promise.resolve(hit.snap);
  const running = inflight.get(repo);
  if (running) return running;
  const p = readGatesSnapshot(repo).then(snap => { cache.set(repo, { at: now(), snap }); if (cache.size > 40) cache.delete(cache.keys().next().value as string); return snap; })
    .finally(() => { inflight.delete(repo); });
  inflight.set(repo, p);
  return p;
}
