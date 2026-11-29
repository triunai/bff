"""Lane L1c (gates-ci): the GitHub Actions snapshot behind `bff gates ci` (docs/gates-format.md, ci.json v1).

`snapshot(repo)` asks `gh` for the newest workflow runs and, for the newest default-branch run of each workflow, its jobs. It never reads a
message field: `displayTitle` and `name` are not requested, and the output is built from an explicit allowlist of keys.
`gh` is resolved with trusted_bin.which (a fixed directory list, never PATH) and every call is vetted by trusted_bin.run.
Offline, the previous ci.json (under the git common dir) is kept with its old `fetched_at`, so its age stays visible.
"""

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from bff import gates_log, trusted_bin

RUN_FIELDS = "databaseId,workflowName,headBranch,headSha,event,status,conclusion,createdAt,updatedAt"
VIEW_TIMEOUT = 20
MAX_VIEWS = 6
MAX_LIMIT = 100
MAX_BYTES = 256 * 1024
GH_INHERIT = trusted_bin.TOOL_INHERIT + ("GH_TOKEN", "GITHUB_TOKEN", "GH_HOST", "GH_CONFIG_DIR")
RUNNING = frozenset(("queued", "in_progress", "waiting", "requested", "pending"))
# A GitHub status or conclusion with a fixed meaning. `cancelled` and `skipped` keep their own name: they display as not-pass.
MAPPED = {
    "success": "pass",
    "failure": "fail",
    "timed_out": "fail",
    "startup_failure": "fail",
    "cancelled": "cancelled",
    "skipped": "skipped",
}
SHA = re.compile(r"^[0-9a-f]{40}$")
# Return codes the default runner reports when gh could not run at all (a real gh exit code is never one of these).
RC_MISSING = 127
RC_TIMEOUT = 124
RC_NOT_RUN = 126


def map_state(status, conclusion=None):
    """The ci.json state of a run or job. A `completed` value defers to its conclusion; anything unrecognised is `unknown`."""
    value = conclusion if status == "completed" else status
    if value in RUNNING:
        return "running"
    if value in MAPPED:
        return MAPPED[value]
    return "unknown"


def to_ms(value):
    """An ISO 8601 UTC timestamp from gh as epoch milliseconds. Anything unreadable is 0 (never a guessed time)."""
    if not isinstance(value, str) or not value:
        return 0
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return 0
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp() * 1000)


def _text_or_none(value):
    return value if isinstance(value, str) and value else None


def parse_runs(rows):
    """Allowlisted run dicts from `gh run list --json` rows, with `jobs` empty (the caller fills it). Rows that are not objects are skipped."""
    out = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("databaseId"), int):
            continue
        sha = row.get("headSha")
        out.append({
            "id": row["databaseId"],
            "workflow": _text_or_none(row.get("workflowName")) or "",
            "branch": _text_or_none(row.get("headBranch")),
            "sha": sha if isinstance(sha, str) and SHA.match(sha) else None,
            "event": _text_or_none(row.get("event")) or "",
            "status": map_state(row.get("status"), row.get("conclusion")),
            "created_at": to_ms(row.get("createdAt")),
            "updated_at": to_ms(row.get("updatedAt")),
            "jobs": [],
        })
    return out


def parse_jobs(payload):
    """Allowlisted job dicts from `gh run view <id> --json jobs` (`{"jobs": [...]}`). Anything else gives []."""
    rows = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    out = []
    for job in rows:
        if not isinstance(job, dict) or not isinstance(job.get("name"), str):
            continue
        out.append({
            "name": job["name"],
            "status": map_state(job.get("status"), job.get("conclusion")),
            "started_at": to_ms(job.get("startedAt")),
            "completed_at": to_ms(job.get("completedAt")),
        })
    return out


RUN_KEYS = ("id", "workflow", "branch", "sha", "event", "status", "created_at", "updated_at")
JOB_KEYS = ("name", "status", "started_at", "completed_at")


def _now_ms():
    return int(time.time() * 1000)


def _limit(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 20
    return max(1, min(MAX_LIMIT, number))


def _rc_reason(rc):
    if rc == RC_MISSING:
        return "gh is not installed or not trusted"
    if rc == RC_TIMEOUT:
        return "gh timed out"
    if rc == RC_NOT_RUN:
        return "gh could not be started"
    return "gh exited " + str(rc) + " (offline, or not signed in)"


def _gh_runner(repo):
    """The real runner: `gh` resolved with trusted_bin.which, run in `repo` (so gh reads that repo's remote), 20 s timeout, no prompts, explicit env.
    Returns (returncode, stdout). It never raises: a gh that cannot run is a return code."""
    def runner(argv):
        gh = trusted_bin.which("gh")
        if gh is None:
            return RC_MISSING, ""
        try:
            done = trusted_bin.run([gh] + list(argv[1:]), capture_output=True, text=True, timeout=VIEW_TIMEOUT, stdin=trusted_bin.DEVNULL,
                                   cwd=str(repo), inherit=GH_INHERIT)
        except trusted_bin.TimeoutExpired:
            return RC_TIMEOUT, ""
        except (OSError, ValueError, trusted_bin.SubprocessError):
            return RC_NOT_RUN, ""
        return done.returncode, done.stdout or ""
    return runner


def _default_branch(repo):
    """The default branch name from origin/HEAD (read with the trusted git), or None when it is not set. Never guessed."""
    git = trusted_bin.which("git")
    if git is None:
        return None
    try:
        done = trusted_bin.run([git, "-C", str(repo), "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"], capture_output=True, text=True,
                               timeout=5, stdin=trusted_bin.DEVNULL, inherit=trusted_bin.TOOL_INHERIT)
    except (OSError, ValueError, trusted_bin.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    name = done.stdout.strip()
    if name.startswith("origin/"):
        name = name[len("origin/"):]
    return name or None


def _previous(repo):
    """The last ci.json under the git common dir, or {} when there is none. A snapshot never raises, so any read failure means none."""
    try:
        path = Path(gates_log.common_dir(repo)) / "bff" / "gates" / "ci.json"
        if path.stat().st_size > MAX_BYTES:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # a missing, unreadable or unparseable file all mean "no previous snapshot"
        return {}
    return data if isinstance(data, dict) and data.get("v") == 1 else {}


def _keep_run(row):
    """Re-applies the allowlist to a run read back from a previous ci.json. Anything that is not a run with an integer id gives None."""
    if not isinstance(row, dict) or not isinstance(row.get("id"), int):
        return None
    kept = {key: row.get(key) for key in RUN_KEYS}
    jobs = row.get("jobs")
    kept["jobs"] = [{key: job.get(key) for key in JOB_KEYS} for job in (jobs if isinstance(jobs, list) else []) if isinstance(job, dict)]
    return kept


def _offline(repo, default):
    """The snapshot when gh gave nothing usable: the previous runs and their old fetched_at, so the age shows. state is `unavailable` with a reason."""
    previous = _previous(repo)
    rows = previous.get("runs")
    kept = [run for run in (_keep_run(row) for row in rows) if run] if isinstance(rows, list) else []
    fetched = previous.get("fetched_at")
    prior_default = previous.get("default_branch")
    return {"v": 1, "fetched_at": fetched if isinstance(fetched, int) else 0, "state": "unavailable", "reason": None,
            "default_branch": default or (prior_default if isinstance(prior_default, str) else None), "runs": kept}


def _listing(rc, out):
    """(rows, None) for a readable `gh run list` JSON array, else (None, reason)."""
    if rc != 0:
        return None, _rc_reason(rc)
    try:
        rows = json.loads(out)
    except (TypeError, ValueError):
        return None, "gh returned unreadable JSON"
    if not isinstance(rows, list):
        return None, "gh returned an unexpected shape"
    return rows, None


def _newest_per_workflow(runs, default):
    """The newest default-branch run of each workflow, newest first, at most MAX_VIEWS (the only runs whose jobs are fetched)."""
    if not default:
        return []
    best = {}
    for run in runs:
        if run["branch"] != default:
            continue
        current = best.get(run["workflow"])
        if current is None or run["created_at"] > current["created_at"]:
            best[run["workflow"]] = run
    return sorted(best.values(), key=lambda run: -run["created_at"])[:MAX_VIEWS]


def snapshot(repo, runner=None, limit=20):
    """Returns the ci.json v1 dict (docs/gates-format.md). `runner(argv) -> (returncode, stdout)` replaces the real `gh` call in tests. Never raises: offline gives state "unavailable"."""
    try:
        run = runner if runner is not None else _gh_runner(repo)
        default = _default_branch(repo)
        rc, out = run(["gh", "run", "list", "--limit", str(_limit(limit)), "--json", RUN_FIELDS])
        rows, reason = _listing(rc, out)
        if rows is None:
            snap = _offline(repo, default)
            snap["reason"] = reason
            return snap
        runs = parse_runs(rows)
        for target in _newest_per_workflow(runs, default):
            rc_view, out_view = run(["gh", "run", "view", str(target["id"]), "--json", "jobs"])
            if rc_view != 0:
                continue
            try:
                target["jobs"] = parse_jobs(json.loads(out_view))
            except (TypeError, ValueError):
                target["jobs"] = []
        return {"v": 1, "fetched_at": _now_ms(), "state": "ok", "reason": None, "default_branch": default, "runs": runs}
    except Exception as error:  # a snapshot never raises; anything unexpected is reported as unavailable, with its type only
        snap = _offline(repo, None)
        snap["reason"] = "gates ci failed: " + type(error).__name__
        return snap
