# Gates format v1

The public spec for `bff gates`: where gate results live, what each file looks like, and the rules that turn them into one state per gate.
Osiris (the Beadboard plugin) reads these files; it never runs `gh`, never parses `lefthook.yml` and never writes here.

Status: frozen by lane L0 for 0.4.0. The Python (`bff.gates_log.reduce`) and TypeScript (Osiris `work/gates-model.ts`) reducers follow this
page and are pinned by the same golden fixtures (`tests/fixtures/gates/golden-*.json`, byte-identical in both repos).

## Privacy

- Counts, states and names only. **Command output is never stored** (`out` is always `null`).
- A lefthook `run:` text is read once to look for the `bff gates mark` marker and is **never stored**.
- GitHub runs are fetched without `displayTitle` or `name` (they carry commit-message text).
- Readers keep only the keys listed below and drop everything else. A planted `stdout` or `displayTitle` key must not appear in any output.
- Nothing here is pushed: the files live under the git common dir, which git never commits or pushes.

## Where the files live

`G = <git-common-dir>/bff/gates/` (`git rev-parse --git-common-dir`, resolved to an absolute path). Runs from every lane worktree of a repo land in one place.

| File | Writer | Shape | Bound |
|---|---|---|---|
| `G/manifest.json` | `bff gates scan` (refreshed by `mark` when a source file's sha256 changed) | overwrite, atomic `os.replace` | 256 KiB |
| `G/runs.jsonl` (+ `G/runs.1.jsonl`) | `bff gates mark`, `bff check --run` | append, one `os.write` per line on an `O_APPEND` fd under an exclusive lock on `runs.jsonl.lock` (flock; msvcrt on Windows), a line at most 2 KiB | rotate at 1 MiB to `runs.1.jsonl` (one generation) |
| `G/ci.json` | `bff gates ci [--watch --interval 120]` | overwrite, atomic | 256 KiB |

Readers read at most 256 KiB of a manifest or ci file and the last 512 KiB across `runs.1.jsonl` then `runs.jsonl`. Missing manifest means "not scanned yet".

## manifest.json v1

```json
{"v":1,"scanned_at":1795953600000,
 "sources":[{"kind":"lefthook","path":"lefthook.yml","sha256":"<hex>"}],
 "gates":[{"id":"lefthook:pre-push:unit-tests","name":"unit-tests","source":"lefthook","hook":"pre-push",
           "mode":"blocking","tags":["baseline"],"stage":"testing","wired":true,"advisory_until":null,"workflow":null}],
 "warnings":["lefthook.yml: key 'extends' not read"]}
```

- `id` is `<source>:<hook>:<name>`. For a CI gate `<hook>` is `ci:<workflow file>`, so the id reads `ci:tests.yml:test`.
- `source`: `lefthook | harness-json | ci | bff-check`.
- `hook`: a git hook name, `ci:<workflow file>`, `harness` or `bff-check`.
- `mode`: `blocking | advisory | off | manual`.
  - lefthook: a tag `guardrail` or `advisory` gives `advisory`; anything else gives `blocking`.
  - `tool/harness.json` (uniku style) gates keep their own mode and `advisory_until`.
  - A workflow whose only trigger is `workflow_dispatch` gives `manual`.
- `advisory_until`: `YYYY-MM-DD` (UTC) or `null`. The gate is **expired** once the end of that day has passed (`now >= start of the next UTC day`).
- `wired`: the lefthook `run:` text calls `bff gates mark`. CI gates and `.bff.json` checks are always wired. The `run:` text itself is not stored.
- `workflow` (CI gates only, else `null`): the workflow's display `name:` (the file-name stem when it has none). A CI run belongs to a gate when `run.workflow == gate.workflow`.
- Parsing is stdlib only (no PyYAML) and indentation-scoped. It reads these keys and nothing else:
  - lefthook: top-level hook names, then `commands:` (map), `jobs:` (list with `name:`) and `scripts:` (map), then `tags`, `skip`, `run` (scanned for the marker only);
  - workflows: the `on:` keys, `name:`, and `jobs:` keys plus each job's `name:`;
  - Anything else becomes a warning. The parser never crashes. The `on:` block is never read as jobs.
- A manifest holds at most 500 gates.

### Stage rule (fixed in v1)

A gate belongs to one tile of the Factory loop. Apply the first rule that matches:

1. Name matches `/review|codex|seam/` gives `review` (every source).
2. A `.bff.json` check gives `testing`.
3. Hooks `pre-commit` and `commit-msg` give `harness`.
4. Hook `pre-push`, a CI job, or a `harness-json` gate whose name matches `/test|stack-check|typecheck|build|vitest|jest|analy[sz]e|lint/` gives `testing`.
5. Otherwise a `pre-push` gate or a CI job gives `ship`, and a `harness-json` gate gives `harness`.

(So `message-lint` on `commit-msg` is `harness`, `typecheck` on `pre-push` is `testing`, and a `pre-push` gate named `deploy` or a CI job named `soak` is `ship`.)

## runs.jsonl v1

One JSON object per line, two kinds.

```json
{"v":1,"e":"start","run":"a1b2c3d4e5f6","gate":"lefthook:pre-push:unit-tests","ts":1795953600000,"sha":"<40hex>","branch":"main","worktree":"/abs/path","source":"lefthook","pid":4242,"bead":"td-7"}
{"v":1,"e":"end","run":"a1b2c3d4e5f6","gate":"lefthook:pre-push:unit-tests","ts":1795953690000,"status":"fail","exit":1,"duration_ms":90000,"out":null}
```

- `run` is 12 hex characters; `mark start` prints it on stdout. `mark end <name>` pairs with that gate's latest open start **in the same worktree**.
- `gate` is the gate **id** when the manifest knows the name; otherwise the raw name as typed. A reader matches `record.gate == gate.id`, else `record.gate == gate.name` when exactly one gate has that name. Records for unknown gates are ignored (not counted as malformed).
- `status`: `pass | fail | error | timeout | interrupted`.
- `bead` (optional, amendment A2): at most 64 characters of `[A-Za-z0-9._-]`. `mark start` takes it from env `BFF_BEAD`; failing that from `bead=<id>` inside `OTEL_RESOURCE_ATTRIBUTES` (Osiris dispatch sets it). A value that does not match is dropped, not stored.
- `out` is always `null`. A line longer than 2 KiB is malformed.
- **Malformed** = not JSON, not an object, `v != 1`, unknown `e`, a missing `run`/`gate`/`ts`, or an `end` whose `status` is not in the list. Malformed lines are skipped and counted.

### Recording from lefthook (the wired form)

```yaml
run: bff gates mark start stack-check; bash scripts/spine/stack-check.sh --test; rc=$?; bff gates mark end stack-check --exit $rc; exit $rc
```

`bff` starts no child process, so the gate's exit code is kept by the shell. A missing or broken `bff` prints an error and changes nothing about whether the gate blocks.

## ci.json v1

```json
{"v":1,"fetched_at":1795953600000,"state":"ok","reason":null,"default_branch":"main",
 "runs":[{"id":123,"workflow":"tests","branch":"main","sha":"<40hex>","event":"push","status":"fail",
          "created_at":0,"updated_at":0,"jobs":[{"name":"test (ubuntu-latest, 3.12)","status":"pass","started_at":0,"completed_at":0}]}]}
```

- Source: `gh run list --limit 20 --json databaseId,workflowName,headBranch,headSha,event,status,conclusion,createdAt,updatedAt` (no `displayTitle`, no `name`), then `gh run view <id> --json jobs` for the newest default-branch run of each workflow (at most 6 calls, 20 s timeout each).
- Status mapping: `queued | in_progress | waiting | requested | pending` give `running`; `success` gives `pass`; `failure | timed_out | startup_failure` give `fail`; `cancelled` and `skipped` stay as themselves (they display as not-pass: a summary was once green over a red matrix); anything else is `unknown`.
- Offline: `state: "unavailable"` with a `reason`, and the previous runs are kept with their age.

## The reducer (one rule set, two implementations)

Input: manifest, run lines (oldest first), ci (or none), `now` (epoch ms). Output: one `GateView` per manifest gate, in manifest order.

**Local gates** (`lefthook`, `harness-json`, `bff-check`). Pair records into runs by `run` id. A run is ordered by its start `ts` (an end with no start uses its own `ts`).

1. The latest run decides. A run with no end that started less than 30 minutes ago is `running`; an older one is `unknown` ("no end record").
2. A run with an end: `pass` gives `pass`; `fail`, `error`, `timeout` or `interrupted` gives `fail`.
3. No run at all: `no-runs` when the gate is `wired`, `not-wired` when it is not. Mode `off` always gives `off` (and still shows the last run when there is one).
4. Advisory gates keep their state. `expired` is `true` for an advisory gate whose `advisory_until` has passed (shown as a warning by the UI).

**CI gates.**

5. Take the newest run (by `created_at`) of the gate's workflow on the **default branch**. Its legs are the jobs whose name equals the gate name or starts with it (`test` matches `test (ubuntu-latest, 3.12)`). The gate state is the worst leg, ranked `fail > running > cancelled > skipped > unknown > pass`. With no legs the run's own status is used. No such run: `no-runs`. A snapshot with `fetched_at` older than 24 h sets `stale: true` on every CI gate (non-CI gates are never stale).

**GateView**

```
{ id, name, hook, source, mode, stage, wired, state, expired, stale,
  lastRun: { at, durationMs, exit, sha, branch, worktree, bead } | null,
  recent: [{ at, state }]   // at most 10, oldest first
}
```

- `state` is one of `pass | fail | running | unknown | no-runs | not-wired | off | cancelled | skipped`.
- Local `lastRun`: `at` is the end `ts` (the start `ts` for an open run); `durationMs` and `exit` come from the end record (else `null`); `sha`, `branch`, `worktree` and `bead` come from the start record (else `null`).
- CI `lastRun`: `at = updated_at`, `durationMs = updated_at - created_at`, `exit = null`, `sha`/`branch` from the run, `worktree = null`, `bead = null`.
- `recent` lists the last 10 runs oldest first, each as `{at, state}` (for a CI gate: the workflow's default-branch runs by their run-level status).

## Python signatures (frozen)

```python
# bff/gates_scan.py        (lane L1a)
def scan(repo: Path) -> dict                                   # manifest v1
# bff/gates_log.py         (lane L1b)
def common_dir(repo) -> Path
def append(path, record) -> bool
def mark_start(repo, gate, source="lefthook") -> str           # run id; honours BFF_BEAD / OTEL_RESOURCE_ATTRIBUTES (A2)
def mark_end(repo, gate, exit_code) -> dict
def reduce(manifest, lines, ci, now_ms) -> list                # list of GateView dicts
# bff/gates_ci.py          (lane L1c)
def snapshot(repo, runner=None, limit=20) -> dict              # ci.json v1
# bff/status.py            (lane L1e, see docs/status-format.md)
def repo_list() -> list
def collect(repos, runner=None) -> dict
def render(report) -> str
```

`tests/test_gates_contract.py` imports each of them and fails when a signature drifts from this block.

## Golden fixtures

`tests/fixtures/gates/` holds `golden-manifest.json`, `golden-runs.json` (a JSON array of line strings, because release archives drop `*.jsonl`), `golden-ci.json` and `golden-expected.json`
(`{now, malformed, gates}`). `reduce(manifest, runs, ci, expected.now)` must equal `expected.gates` and count `expected.malformed` bad lines. The runs file carries planted keys
(`stdout`, `displayTitle`) that must not survive. Real-file inputs for the scanner: `lefthook-fugue.yml`, `lefthook-showroom.yml`, `harness-uniku.json`, `ci-fugue.yml`, `ci-showroom.yml`.
Every file is a byte-identical copy of the one in the Osiris repo.
