// The v0.4.0 contract for the Factory loop, the gates view, the process view and the Agent Glass pairing (lane L0, frozen).
// Every shape the BB panels, the TUI, the demo fixtures and the `bff` CLI exchange lives here, as zod schemas plus the types inferred from them.
// Lanes L2a..L4c FILL stubs against these shapes; none of them may edit this file. Send a contract change to the parent.
// Privacy rules baked into the shapes: counts and states only. No commit subject, no command text, no command output, no settings-file strings.
// The file formats (manifest, run record, CI snapshot) are the ones in bff:docs/gates-format.md; the Python side pins the same fixtures byte for byte.
import { z } from "zod";

// ---------------------------------------------------------------------------------------------------------------------------------
// The ten tiles (owner's diagram, fugue/docs/DEMO.md step 15). Order is the order of the panel's reading: STAGES[i] is tile i.
// ---------------------------------------------------------------------------------------------------------------------------------
export const STAGE_IDS = ["inputs", "todo", "orchestration", "harness", "sandbox", "model", "testing", "review", "ship", "hygiene"] as const;
export type StageId = (typeof STAGE_IDS)[number];
/** `n` is the number on the owner's diagram. "Stuff to do" is the unnumbered box. */
export const STAGES: readonly { id: StageId; n: number | null; title: string }[] = [
  { id: "inputs", n: 1, title: "Inputs" },
  { id: "todo", n: null, title: "Stuff to do" },
  { id: "orchestration", n: 2, title: "Orchestration" },
  { id: "harness", n: 3, title: "Harness" },
  { id: "sandbox", n: 4, title: "Sandbox" },
  { id: "model", n: 5, title: "Model" },
  { id: "testing", n: 6, title: "Testing" },
  { id: "review", n: 7, title: "Review" },
  { id: "ship", n: 8, title: "Integrate and ship" },
  { id: "hygiene", n: 9, title: "Hygiene loop" },
];
export const stageId = z.enum(STAGE_IDS);

/** Signal and stage state. A stage's state is the worst of its signals: fail > running > warn > ok > unknown; all not-connected stays not-connected. */
export const SIGNAL_STATES = ["ok", "warn", "fail", "running", "unknown", "not-connected"] as const;
export type SignalState = (typeof SIGNAL_STATES)[number];
export const signalState = z.enum(SIGNAL_STATES);
export const SIGNAL_SOURCES = ["beads", "fleet", "git", "gates", "ci", "spine", "files", "agentglass"] as const;
export type SignalSource = (typeof SIGNAL_SOURCES)[number];

export const signal = z.object({
  id: z.string().max(64), label: z.string().max(80),
  /** A short display string ("3 ready", "not connected"). Never zero-for-missing: an absent feed says "not connected". */
  value: z.string().max(120),
  state: signalState, source: z.enum(SIGNAL_SOURCES),
  /** When the feed behind this signal was read (epoch ms); null when it was never read. */
  at: z.number().nullable(),
}).strict();
export type Signal = z.infer<typeof signal>;

export const stageCard = z.object({
  id: stageId, n: z.number().int().nullable(), title: z.string().max(40),
  state: signalState, signals: z.array(signal).max(12),
  /** ONE fixed phrase from a table in factory-loop-model.ts, never free text and never built from repo text. */
  next: z.string().max(160).nullable(),
}).strict();
export type StageCard = z.infer<typeof stageCard>;

// ---------------------------------------------------------------------------------------------------------------------------------
// Gates: the files `bff gates ...` writes under <git-common-dir>/bff/gates/, and what Osiris derives from them.
// ---------------------------------------------------------------------------------------------------------------------------------
export const GATE_SOURCES = ["lefthook", "harness-json", "ci", "bff-check"] as const;
export type GateSource = (typeof GATE_SOURCES)[number];
export const GATE_MODES = ["blocking", "advisory", "off", "manual"] as const;
export type GateMode = (typeof GATE_MODES)[number];
/** Which tile a gate belongs to: fixed name/hook rule in bff:docs/gates-format.md. */
export const GATE_STAGES = ["harness", "testing", "review", "ship"] as const;
export type GateStage = (typeof GATE_STAGES)[number];
/** The reduced state of one gate. `cancelled` and `skipped` come from CI and display as not-pass. */
export const GATE_STATES = ["pass", "fail", "running", "unknown", "no-runs", "not-wired", "off", "cancelled", "skipped"] as const;
export type GateState = (typeof GATE_STATES)[number];
export const RUN_STATUSES = ["pass", "fail", "error", "timeout", "interrupted"] as const;
export type RunStatus = (typeof RUN_STATUSES)[number];

/** A bead id as recorded on a run (amendment A2): at most 64 characters of [A-Za-z0-9._-]. */
export const BEAD_REF_RE = /^[A-Za-z0-9._-]{1,64}$/;
const beadRef = z.string().regex(BEAD_REF_RE);

/** manifest.json v1 (written by `bff gates scan`). The `run:` text of a lefthook command is NEVER stored. */
export const manifestGate = z.object({
  id: z.string().max(200), name: z.string().max(120), source: z.enum(GATE_SOURCES),
  /** A git hook name, `ci:<workflow file>`, `harness` or `bff-check`. */
  hook: z.string().max(120),
  mode: z.enum(GATE_MODES), tags: z.array(z.string().max(40)).max(12),
  stage: z.enum(GATE_STAGES), wired: z.boolean(),
  /** `YYYY-MM-DD` (UTC). The gate is `expired` once the END of that day has passed. */
  advisory_until: z.string().max(40).nullable(),
  /** CI gates only: the workflow's display `name:` (the stem of its file name when it has none). A CI run belongs to a gate when `run.workflow` equals this. null for every other source. */
  workflow: z.string().max(200).nullable().optional(),
});
export type ManifestGate = z.infer<typeof manifestGate>;
export const gatesManifest = z.object({
  v: z.literal(1), scanned_at: z.number(),
  sources: z.array(z.object({ kind: z.string().max(40), path: z.string().max(260), sha256: z.string().max(64) })).max(64),
  gates: z.array(manifestGate).max(500), warnings: z.array(z.string().max(300)).max(100),
});
export type GatesManifest = z.infer<typeof gatesManifest>;

/** One line of runs.jsonl. Readers keep only these keys and drop everything else (a planted `stdout` or `displayTitle` must not survive). */
export const runStart = z.object({
  v: z.literal(1), e: z.literal("start"), run: z.string().max(32), gate: z.string().max(200), ts: z.number(),
  sha: z.string().max(40).nullable().optional(), branch: z.string().max(200).nullable().optional(), worktree: z.string().max(4096).nullable().optional(),
  source: z.string().max(40).optional(), pid: z.number().int().optional(),
  /** Amendment A2: optional bead link, from env BFF_BEAD or `bead=<id>` in OTEL_RESOURCE_ATTRIBUTES. */
  bead: beadRef.optional(),
});
export const runEnd = z.object({
  v: z.literal(1), e: z.literal("end"), run: z.string().max(32), gate: z.string().max(200), ts: z.number(),
  status: z.enum(RUN_STATUSES), exit: z.number().int().nullable().optional(), duration_ms: z.number().nullable().optional(),
  /** Always null in v1: output is never stored. */
  out: z.null().optional(),
});
export type RunStart = z.infer<typeof runStart>;
export type RunEnd = z.infer<typeof runEnd>;

/** ci.json v1 (written by `bff gates ci`). `displayTitle` and `name` of a run are deliberately absent: they carry commit-message text. */
export const CI_STATUSES = ["running", "pass", "fail", "cancelled", "skipped", "unknown"] as const;
export type CiStatus = (typeof CI_STATUSES)[number];
export const ciJob = z.object({ name: z.string().max(200), status: z.enum(CI_STATUSES), started_at: z.number().nullable(), completed_at: z.number().nullable() });
export const ciRun = z.object({
  id: z.number(), workflow: z.string().max(200), branch: z.string().max(200), sha: z.string().max(40), event: z.string().max(40),
  status: z.enum(CI_STATUSES), created_at: z.number(), updated_at: z.number(), jobs: z.array(ciJob).max(60),
});
export const ciFile = z.object({
  v: z.literal(1), fetched_at: z.number(), state: z.enum(["ok", "unavailable"]), reason: z.string().max(300).nullable(),
  default_branch: z.string().max(200).nullable(), runs: z.array(ciRun).max(40),
});
export type CiFile = z.infer<typeof ciFile>;

export const gateRecent = z.object({ at: z.number(), state: z.enum(GATE_STATES) });
export const gateLastRun = z.object({
  at: z.number(), durationMs: z.number().nullable(), exit: z.number().int().nullable(), sha: z.string().max(40).nullable(),
  branch: z.string().max(200).nullable(), worktree: z.string().max(4096).nullable(),
  /** Amendment A2: the bead this run was recorded against, or null. */
  bead: beadRef.nullable(),
});
/** What the panels and the TUI show per gate. Produced by the reducer (bff.gates_log.reduce in Python, work/gates-model.ts in TS; same rules, same golden fixtures). */
export const gateView = z.object({
  id: z.string().max(200), name: z.string().max(120), hook: z.string().max(120), source: z.enum(GATE_SOURCES),
  mode: z.enum(GATE_MODES), stage: z.enum(GATE_STAGES), wired: z.boolean(), state: z.enum(GATE_STATES),
  /** advisory_until is in the past. */
  expired: z.boolean(),
  /** A CI snapshot older than 24 h. */
  stale: z.boolean(),
  lastRun: gateLastRun.nullable(), recent: z.array(gateRecent).max(10),
}).strict();
export type GateView = z.infer<typeof gateView>;

export const ciRunView = z.object({
  id: z.number(), workflow: z.string().max(200), branch: z.string().max(200), sha: z.string().max(40), event: z.string().max(40),
  status: z.enum(CI_STATUSES), createdAt: z.number(), updatedAt: z.number(),
  jobs: z.array(z.object({ name: z.string().max(200), status: z.enum(CI_STATUSES), startedAt: z.number().nullable(), completedAt: z.number().nullable() })).max(60),
}).strict();
export const ciView = z.object({
  state: z.enum(["ok", "unavailable"]), reason: z.string().max(300).nullable(), fetchedAt: z.number().nullable(),
  defaultBranch: z.string().max(200).nullable(), stale: z.boolean(), runs: z.array(ciRunView).max(40),
}).strict();
export type CiView = z.infer<typeof ciView>;

export const gatesSnapshot = z.object({
  v: z.literal(1), state: z.enum(["ok", "missing", "invalid"]),
  /** When not ok: the exact command to run ("Run `bff gates scan` in <repo>"). */
  hint: z.string().max(300).nullable(),
  manifestAt: z.number().nullable(), ciAt: z.number().nullable(),
  gates: z.array(gateView).max(500), ci: ciView.nullable(),
  /** Run lines that did not parse or failed the allowlist. */
  malformed: z.number().int().nonnegative(),
}).strict();
export type GatesSnapshot = z.infer<typeof gatesSnapshot>;

export const gatesSummary = z.object({
  state: z.enum(["ok", "missing", "invalid"]), total: z.number().int(), wired: z.number().int(),
  pass: z.number().int(), fail: z.number().int(), running: z.number().int(), notWired: z.number().int(), advisoryExpired: z.number().int(),
}).strict();
export type GatesSummary = z.infer<typeof gatesSummary>;

// ---------------------------------------------------------------------------------------------------------------------------------
// Agent Glass pairing: counts only. Never a string taken from a settings file.
// ---------------------------------------------------------------------------------------------------------------------------------
export const AGENT_GLASS_STATES = ["absent", "hooks-only", "installed", "unknown"] as const;
export const agentGlassInfo = z.object({
  state: z.enum(AGENT_GLASS_STATES),
  hooks: z.object({ files: z.number().int().nonnegative(), commands: z.number().int().nonnegative(), guarded: z.number().int().nonnegative() }).strict(),
  app: z.boolean().nullable(),
  /** The loopback link from the `agentGlassUrl` setting, or null. Only http://127.0.0.1:<port> or http://localhost:<port> is accepted. */
  url: z.string().max(100).nullable(),
}).strict();
export type AgentGlassInfo = z.infer<typeof agentGlassInfo>;
/** The `agentGlassUrl` setting rule (used by the `experimental_schema` in server.ts and by the reader). */
export const AGENT_GLASS_URL_RE = /^http:\/\/(?:127\.0\.0\.1|localhost):[0-9]{2,5}\/?$/;
export const NO_AGENT_GLASS: AgentGlassInfo = { state: "unknown", hooks: { files: 0, commands: 0, guarded: 0 }, app: null, url: null };

// ---------------------------------------------------------------------------------------------------------------------------------
// The Factory loop snapshot.
// ---------------------------------------------------------------------------------------------------------------------------------
export const LOOP_FEED_IDS = ["work", "fleet", "panes", "drift", "incidents", "worktrees", "health", "spine", "files", "gates", "agentglass"] as const;
export type LoopFeedId = (typeof LOOP_FEED_IDS)[number];
export const feedCoverage = z.object({ id: z.enum(LOOP_FEED_IDS), state: z.enum(["ok", "timeout", "error", "not-connected"]), ms: z.number().nonnegative() }).strict();
export type FeedCoverage = z.infer<typeof feedCoverage>;

export const loopSnapshot = z.object({
  v: z.literal(1), repo: z.string().max(4096), at: z.number(),
  stages: z.array(stageCard).length(10), gates: gatesSummary,
  pairs: z.object({ agentGlass: agentGlassInfo }).strict(),
  coverage: z.object({ feeds: z.array(feedCoverage).max(20) }).strict(),
}).strict();
export type LoopSnapshot = z.infer<typeof loopSnapshot>;

/** The plain facts `buildStages` turns into tiles. `null` = that feed is not connected (absent, timed out or errored): never zero. The assembler (factory-loop-feed.ts) fills it; the model is pure. */
export type LoopInputs = {
  repo: string;
  gates: GatesSnapshot | null;
  agentGlass: AgentGlassInfo | null;
  /** From the Beads work snapshot and `factoryAt` station counts. */
  work: { ready: number; waiting: number; blocked: number; createdLast24h: number; heldAtGate: number; underReview: number; landedToday: number; decisionsWaiting: number } | null;
  /** From the telemetry fleet. */
  fleet: { live: number; idle: number; byModel: { model: string; lanes: number }[]; costTodayUsd: number | null } | null;
  /** From the herdr panes. */
  panes: { total: number; byAgent: { agent: string; panes: number }[] } | null;
  /** From driftFindings. */
  drift: { orphanClaim: number; closedWorktreeDirty: number; total: number } | null;
  /** From readFleetIncidents. */
  incidents: { open: number } | null;
  /** From readWorktreeStats and the prune plan. */
  worktrees: { active: number; dirty: number; stale: number; prunableSafe: number } | null;
  /** From readRepoHealth. */
  health: { unpushed: number | null; uncommitted: number | null; unremoted: number | null } | null;
  /** From readSpineIndex. */
  spine: { openThreads: number } | null;
  /** From file stat in the assembler. */
  files: { instructionFiles: { name: string; present: boolean }[]; hotStateAgeMs: number | null } | null;
  feeds: FeedCoverage[];
};

/** Injectable for tests. Every field optional; production passes nothing. */
export type LoopDeps = {
  now?: () => number;
  /** Per-feed deadline. Default 2000. */
  feedDeadlineMs?: number;
  /** Per-repo cache window. Default 15000. */
  cacheMs?: number;
  /** Replace a feed reader. A reader that never resolves must leave that feed `timeout` and the call must still return. */
  read?: Partial<Record<LoopFeedId, (repo: string) => Promise<unknown>>>;
};

/** The file reads `readGatesSnapshot` needs, injectable. */
export type GatesFs = {
  /** The text of a file (at most `maxBytes`; the tail for a log), or null when absent or unreadable. */
  readText(path: string, maxBytes: number, tail?: boolean): Promise<string | null>;
  /** `git rev-parse --git-common-dir` resolved to an absolute path, or null when `repo` is not a git repo. */
  commonDir(repo: string): Promise<string | null>;
};
/** The file reads `detectAgentGlass` needs, injectable. */
export type AgentGlassFs = {
  readText(path: string, maxBytes: number): Promise<string | null>;
  exists(path: string): Promise<boolean>;
  home(): string;
};

// ---------------------------------------------------------------------------------------------------------------------------------
// Process view (v1: read only, recommend never kill).
// ---------------------------------------------------------------------------------------------------------------------------------
export const PROC_KINDS = ["dev-server", "test-host", "container", "agent", "build", "other"] as const;
export type ProcKind = (typeof PROC_KINDS)[number];
export const PROC_VERDICTS = ["stop", "check", "keep"] as const;
export type ProcVerdict = (typeof PROC_VERDICTS)[number];
export const PROC_REASONS = ["worktree-gone", "lane-idle", "stale-no-lane", "port-unknown-owner", "cpu-high", "protected", "in-use", "unknown"] as const;
export type ProcReason = (typeof PROC_REASONS)[number];

export const procRow = z.object({
  pid: z.number().int(), name: z.string().max(120), kind: z.enum(PROC_KINDS),
  cpu: z.number().nonnegative(), rssMb: z.number().nonnegative(), ageSec: z.number().nonnegative(),
  ports: z.array(z.number().int().min(1).max(65535)).max(20),
  worktree: z.string().max(4096).nullable(), lane: z.string().max(120).nullable(),
  verdict: z.enum(PROC_VERDICTS), reasons: z.array(z.enum(PROC_REASONS)).max(6),
  /** A DISPLAY string only (`kill <pid>`). Nothing in the app ever runs it. */
  stopCommand: z.string().max(40),
}).strict();
export type ProcRow = z.infer<typeof procRow>;
export const processSnapshot = z.object({
  v: z.literal(1), state: z.enum(["ok", "unsupported", "error"]), at: z.number(),
  rows: z.array(procRow).max(60), hidden: z.object({ notYours: z.number().int().nonnegative(), protected: z.number().int().nonnegative() }).strict(),
  note: z.string().max(300).nullable(),
}).strict();
export type ProcessSnapshot = z.infer<typeof processSnapshot>;

/** One `ps -axo pid=,ppid=,uid=,pcpu=,rss=,etime=,comm=` row. `comm` only, never args. */
export type PsRow = { pid: number; ppid: number; uid: number; cpu: number; rssKb: number; etimeSec: number; comm: string };
/** One process block of `lsof -Fpn`: the pid and every `n` line under it (a `*:3000` listener or a cwd path). */
export type LsofRow = { pid: number; names: string[] };
/** What `classify` needs to turn one process into a row. `laneIdleMin` is null when the lane or its idle time is unknown. */
export type ClassifyInput = {
  ps: PsRow; ports: number[]; cwd: string | null;
  worktrees: { path: string; name: string }[]; selfPid: number; ancestors: number[];
  laneIdleMin: number | null; highCpuReads: number;
};
export type ProcDeps = {
  now?: () => number; platform?: NodeJS.Platform; uid?: number;
  /** Replace the fixed-argv `ps`/`lsof` runner (tests). Production resolves /bin/ps and /usr/sbin/lsof through resolveRootBin. */
  run?: (bin: "ps" | "lsof", args: readonly string[]) => Promise<string>;
};

// ---------------------------------------------------------------------------------------------------------------------------------
// RPC inputs (server.ts). There is no write RPC.
// ---------------------------------------------------------------------------------------------------------------------------------
export const factoryLoopIn = z.object({ repo: z.string().max(4096) });
export const gatesSnapshotIn = z.object({ repo: z.string().max(4096), recent: z.number().int().min(1).max(10).optional() });
export const processSnapshotIn = z.object({});
