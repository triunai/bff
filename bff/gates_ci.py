"""Lane L1c (gates-ci): the GitHub Actions snapshot behind `bff gates ci` (docs/gates-format.md, ci.json v1).

`snapshot(repo)` asks `gh` for the newest workflow runs and, for the newest default-branch run of each workflow, its jobs. It never reads a
message field: `displayTitle` and `name` are not requested, and the output is built from an explicit allowlist of keys.
`gh` is resolved with trusted_bin.which (a fixed directory list, never PATH) and every call is vetted by trusted_bin.run.
Offline, the previous ci.json (under the git common dir) is kept with its old `fetched_at`, so its age stays visible.
"""

import re
from datetime import datetime, timezone

from bff import trusted_bin

RUN_FIELDS = "databaseId,workflowName,headBranch,headSha,event,status,conclusion,createdAt,updatedAt"
VIEW_TIMEOUT = 20
MAX_VIEWS = 6
MAX_LIMIT = 100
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


def snapshot(repo, runner=None, limit=20):
    """Returns the ci.json v1 dict (docs/gates-format.md). `runner(argv) -> (returncode, stdout)` replaces the real `gh` call in tests. Never raises: offline gives state "unavailable"."""
    return {"v": 1, "fetched_at": 0, "state": "unavailable", "reason": "gates ci is not connected yet", "default_branch": None, "runs": []}
