// The PURE part of the Factory loop (lane L2b, loop-model). Turns LoopInputs into the 10 StageCards of work/loop-contract.ts.
// No I/O, no clock beyond `now`. Rules: plan section 2.2 (signals per tile), worst-of stage state, and the fixed `next` phrase table below.
// "Never zero for missing": a null input block gives a `not-connected` signal, never a 0.
import { STAGES, type GatesSnapshot, type LoopInputs, type Signal, type SignalSource, type SignalState, type StageCard } from "./loop-contract.ts";

const DAY = 86_400_000;

/** Worst-of ranking: fail > running > warn > ok > unknown > not-connected. */
const RANK: Record<SignalState, number> = { fail: 5, running: 4, warn: 3, ok: 2, unknown: 1, "not-connected": 0 };

/** One fixed phrase per signal id (never built from repo text). Chosen for the first fail or warn signal of a stage that has an entry. */
export const NEXT_BY_SIGNAL: Readonly<Record<string, string>> = {
  "ci-red": "Open the red default-branch CI run: `bff gates ci`",
  "incidents": "Work the open fleet incidents",
  "decisions": "Decide the items waiting on you",
  "orphans": "Check the lane that claims a bead with no pane",
  "files": "Add the missing instruction files",
  "gates": "Run `bff gates wire --print` to wire the gates",
  "worktrees": "Commit or stash the dirty worktrees",
  "closed-dirty": "Commit or discard the dirty worktree of a closed bead",
  "gate-station": "Review the beads held at the Gate",
  "unpushed": "Push the unpushed commits on HEAD",
  "ci": "Open the failing CI run",
  "prunable": "Run `bff osiris prune` to clear the safe worktrees",
  "drift": "Review the drift findings",
  "hot-state": "Update docs/hot-state.md",
};
/** Phrase for a failing gate signal (`gate:<name>`). */
export const NEXT_FAILED_GATE = "Open the failing gate run";

const sig = (id: string, label: string, value: string, state: SignalState, source: SignalSource, at: number | null): Signal =>
  ({ id, label, value, state, source, at });
const notConnected = (id: string, label: string, source: SignalSource): Signal => sig(id, label, "not connected", "not-connected", source, null);

/** Gate state to signal state (the stage tables in 2.2). `cancelled`/`skipped` display as not-pass. */
function gateSignalState(state: string): SignalState {
  switch (state) {
    case "pass": return "ok";
    case "fail": return "fail";
    case "running": return "running";
    case "cancelled":
    case "skipped": return "warn";
    default: return "unknown";
  }
}
/** Age text relative to `now` (passed in, never read from the clock). */
function ageText(at: number, now: number): string {
  const m = Math.max(0, Math.round((now - at) / 60_000));
  if (m < 60) return `${m} m ago`;
  if (m < 60 * 24) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / (60 * 24))} d ago`;
}
const gateSignal = (g: GatesSnapshot["gates"][number], now: number): Signal => {
  const state = gateSignalState(g.state);
  const value = !g.wired && g.state === "not-wired" ? "not wired"
    : g.state === "no-runs" ? "no runs yet"
    : g.state === "off" ? "off"
    : g.lastRun === null ? g.state
    : `${g.state} ${ageText(g.lastRun.at, now)}`;
  return sig(`gate:${g.name}`, g.name, value, state, "gates", g.lastRun?.at ?? null);
};

/** Latest run per CI workflow (newest createdAt wins). */
function latestCi(runs: NonNullable<GatesSnapshot["ci"]>["runs"]): NonNullable<GatesSnapshot["ci"]>["runs"] {
  const by = new Map<string, (typeof runs)[number]>();
  for (const r of runs) {
    const cur = by.get(r.workflow);
    if (!cur || r.createdAt > cur.createdAt) by.set(r.workflow, r);
  }
  return [...by.values()];
}

/** Turn the plain facts into the ten stage cards. A null input block means that feed is not connected. */
export function buildStages(inputs: LoopInputs, now: number): StageCard[] {
  const { gates, work, fleet, panes, drift, incidents, worktrees, health, spine, files, agentGlass } = inputs;
  const ci = gates && gates.state === "ok" ? gates.ci : null;
  const ciLatest = ci ? latestCi(ci.runs.filter(r => ci.defaultBranch === null || r.branch === ci.defaultBranch)) : [];
  const ciFail = ciLatest.filter(r => r.status === "fail").length;
  const ciRunning = ciLatest.filter(r => r.status === "running").length;
  const gateRows = gates && gates.state === "ok" ? gates.gates : [];

  const signals: Record<string, Signal[]> = {};

  // 1 Inputs
  signals.inputs = [
    !ci ? notConnected("ci-red", "CI on the default branch", "ci")
      : ciFail > 0 ? sig("ci-red", "CI on the default branch", `red: ${ciFail} workflow${ciFail === 1 ? "" : "s"}`, "fail", "ci", ci.fetchedAt)
      : ciRunning > 0 ? sig("ci-red", "CI on the default branch", `running: ${ciRunning}`, "running", "ci", ci.fetchedAt)
      : sig("ci-red", "CI on the default branch", "green", "ok", "ci", ci.fetchedAt),
    incidents === null ? notConnected("incidents", "Open incidents", "spine")
      : incidents.open > 0 ? sig("incidents", "Open incidents", `${incidents.open} open`, "warn", "spine", now)
      : sig("incidents", "Open incidents", "0 open", "ok", "spine", now),
    work === null ? notConnected("new-beads", "Beads in the last 24 h", "beads")
      : sig("new-beads", "Beads in the last 24 h", `${work.createdLast24h} new`, "ok", "beads", now),
  ];

  // Stuff to do
  signals.todo = [
    work === null ? notConnected("queue", "Ready / waiting / blocked", "beads")
      : sig("queue", "Ready / waiting / blocked", `${work.ready} ready, ${work.waiting} waiting, ${work.blocked} blocked`, work.blocked > 0 ? "warn" : "ok", "beads", now),
    work === null ? notConnected("decisions", "Decisions waiting on you", "beads")
      : sig("decisions", "Decisions waiting on you", `${work.decisionsWaiting} waiting`, work.decisionsWaiting > 0 ? "warn" : "ok", "beads", now),
    spine === null ? notConnected("threads", "Open spine threads", "spine")
      : sig("threads", "Open spine threads", `${spine.openThreads} open`, "ok", "spine", now),
  ];

  // 2 Orchestration
  signals.orchestration = [
    fleet === null ? notConnected("lanes", "Lanes live / idle", "fleet")
      : sig("lanes", "Lanes live / idle", `${fleet.live} live, ${fleet.idle} idle`, fleet.live > 0 ? "running" : "ok", "fleet", now),
    panes === null ? notConnected("panes", "Herdr panes", "fleet")
      : sig("panes", "Herdr panes", `${panes.total} panes`, "ok", "fleet", now),
    drift === null ? notConnected("orphans", "Claims with no pane", "beads")
      : drift.orphanClaim > 0 ? sig("orphans", "Claims with no pane", `${drift.orphanClaim} with no pane`, "warn", "beads", now)
      : sig("orphans", "Claims with no pane", "none", "ok", "beads", now),
  ];

  // 3 Harness
  signals.harness = [
    files === null ? notConnected("files", "Instruction files", "files")
      : sig("files", "Instruction files", `${files.instructionFiles.filter(f => f.present).length} of ${files.instructionFiles.length} present`,
        files.instructionFiles.some(f => !f.present) ? "warn" : "ok", "files", now),
    gates === null || gates.state !== "ok" ? notConnected("gates", "Gates wired", "gates")
      : (() => {
        const wired = gateRows.filter(g => g.wired).length, expired = gateRows.filter(g => g.expired).length;
        const value = `${wired} of ${gateRows.length} wired${expired > 0 ? `, ${expired} advisory expired` : ""}`;
        return sig("gates", "Gates wired", value, wired < gateRows.length || expired > 0 ? "warn" : "ok", "gates", now);
      })(),
    agentGlass === null ? notConnected("agentglass", "Agent Glass", "agentglass")
      : agentGlass.state === "installed" ? sig("agentglass", "Agent Glass", "installed", "ok", "agentglass", now)
      : agentGlass.state === "hooks-only" ? sig("agentglass", "Agent Glass", "paired, not ingested", "ok", "agentglass", now)
      : agentGlass.state === "absent" ? sig("agentglass", "Agent Glass", "not installed", "unknown", "agentglass", now)
      : sig("agentglass", "Agent Glass", "unknown", "unknown", "agentglass", now),
  ];

  // 4 Sandbox
  signals.sandbox = [
    worktrees === null ? notConnected("worktrees", "Worktrees active / dirty / stale", "git")
      : sig("worktrees", "Worktrees active / dirty / stale", `${worktrees.active} active, ${worktrees.dirty} dirty, ${worktrees.stale} stale`,
        worktrees.dirty > 0 || worktrees.stale > 0 ? "warn" : "ok", "git", now),
    drift === null ? notConnected("closed-dirty", "Dirty worktree of a closed bead", "beads")
      : drift.closedWorktreeDirty > 0 ? sig("closed-dirty", "Dirty worktree of a closed bead", `${drift.closedWorktreeDirty} found`, "warn", "beads", now)
      : sig("closed-dirty", "Dirty worktree of a closed bead", "none", "ok", "beads", now),
    notConnected("leases", "Scope leases", "files"),
  ];

  // 5 Model
  signals.model = [
    fleet === null ? notConnected("models", "Live lanes by model", "fleet")
      : fleet.byModel.length === 0 ? sig("models", "Live lanes by model", "no live lanes", "ok", "fleet", now)
      : sig("models", "Live lanes by model", fleet.byModel.map(m => `${m.lanes} on ${m.model}`).join(", "), "ok", "fleet", now),
    fleet === null || fleet.costTodayUsd === null ? notConnected("cost", "Cost today", "fleet")
      : sig("cost", "Cost today", `$${fleet.costTodayUsd.toFixed(2)}`, "ok", "fleet", now),
  ];

  // 6 Testing and 7 Review (gate signals by stage; a gate read that is not ok is not connected)
  const gateSigs = gates && gates.state === "ok"
    ? gateRows.map(g => ({ stage: g.stage, s: gateSignal(g, now) }))
    : null;
  const byStage = (stage: string): Signal[] => {
    if (!gateSigs) return [notConnected("gate-none", "Gates", "gates")];
    const rows = gateSigs.filter(x => x.stage === stage).map(x => x.s);
    return rows.sort((a, b) => RANK[b.state] - RANK[a.state]).slice(0, 12);
  };
  signals.testing = byStage("testing");
  signals.review = [
    work === null ? notConnected("gate-station", "Held at the Gate", "beads")
      : sig("gate-station", "Held at the Gate", `${work.heldAtGate} held, ${work.underReview} under review`, work.heldAtGate > 0 ? "warn" : "ok", "beads", now),
    ...byStage("review"),
  ];

  // 8 Integrate and ship
  signals.ship = [
    health === null || health.unpushed === null ? notConnected("unpushed", "Unpushed commits", "git")
      : health.unpushed > 0 ? sig("unpushed", "Unpushed commits", `${health.unpushed} on HEAD`, "warn", "git", now)
      : sig("unpushed", "Unpushed commits", "0 on HEAD", "ok", "git", now),
    !ci ? notConnected("ci", "Latest CI per workflow", "ci")
      : ciFail > 0 ? sig("ci", "Latest CI per workflow", `${ciFail} failing`, "fail", "ci", ci.fetchedAt)
      : ciRunning > 0 ? sig("ci", "Latest CI per workflow", `${ciRunning} running`, "running", "ci", ci.fetchedAt)
      : sig("ci", "Latest CI per workflow", "all green", "ok", "ci", ci.fetchedAt),
    work === null ? notConnected("landed", "Landed today", "beads")
      : sig("landed", "Landed today", `${work.landedToday} landed`, "ok", "beads", now),
  ];

  // 9 Hygiene loop
  signals.hygiene = [
    worktrees === null ? notConnected("prunable", "Prunable worktrees", "git")
      : worktrees.prunableSafe > 0 ? sig("prunable", "Prunable worktrees", `${worktrees.prunableSafe} safe to prune`, "warn", "git", now)
      : sig("prunable", "Prunable worktrees", "none", "ok", "git", now),
    files === null ? notConnected("hot-state", "docs/hot-state.md", "files")
      : files.hotStateAgeMs === null ? sig("hot-state", "docs/hot-state.md", "missing", "warn", "files", now)
      : sig("hot-state", "docs/hot-state.md", `updated ${ageText(now - files.hotStateAgeMs, now)}`, files.hotStateAgeMs > DAY ? "warn" : "ok", "files", now),
    drift === null ? notConnected("drift", "Drift findings", "beads")
      : drift.total > 0 ? sig("drift", "Drift findings", `${drift.total} found`, "warn", "beads", now)
      : sig("drift", "Drift findings", "none", "ok", "beads", now),
  ];

  return STAGES.map(s => {
    const list = (signals[s.id] ?? []).slice(0, 12);
    const state: SignalState = list.length === 0 ? "not-connected"
      : list.reduce<SignalState>((w, x) => (RANK[x.state] > RANK[w] ? x.state : w), "not-connected");
    return { id: s.id, n: s.n, title: s.title, state, signals: list, next: nextFor(list) };
  });
}

/** The single most useful fixed phrase for a stage: the first fail or warn signal that has one. Null when none. */
function nextFor(list: readonly Signal[]): string | null {
  for (const x of list) {
    if (x.state !== "fail" && x.state !== "warn") continue;
    if (x.id.startsWith("gate:")) { if (x.state === "fail") return NEXT_FAILED_GATE; continue; }
    const phrase = NEXT_BY_SIGNAL[x.id];
    if (phrase !== undefined) return phrase;
  }
  return null;
}
