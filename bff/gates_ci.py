"""STUB (lane L0). Owned by lane L1c (gates-ci): `snapshot(repo)` fetches the latest GitHub Actions runs through `gh` (resolved with trusted_bin.which, never PATH).

Frozen argv: `gh run list --limit 20 --json databaseId,workflowName,headBranch,headSha,event,status,conclusion,createdAt,updatedAt` (NO `displayTitle` and NO `name`:
they carry commit-message text) and at most 6 `gh run view <id> --json jobs` for the newest default-branch run of each workflow, 20 s timeout each.
The signature is frozen. Until L1c lands this answers a valid "unavailable" snapshot.
"""

import time


def snapshot(repo, runner=None, limit=20):
    """Returns the ci.json v1 dict (docs/gates-format.md). `runner(argv) -> (returncode, stdout)` replaces the real `gh` call in tests. Never raises: offline gives state "unavailable"."""
    return {"v": 1, "fetched_at": int(time.time() * 1000), "state": "unavailable", "reason": "gates ci is not connected yet", "default_branch": None, "runs": []}
