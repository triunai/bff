"""STUB (lane L0). Owned by lane L1b (gates-log): the recorder and the reducer of docs/gates-format.md.

`mark_start` / `mark_end` append one run record each to `<git-common-dir>/bff/gates/runs.jsonl` (one os.write on an O_APPEND fd, a line at most 2 KiB,
rotation at 1 MiB to runs.1.jsonl). Command output is NEVER stored. `reduce` is the one rule set the TS reducer (Osiris work/gates-model.ts) repeats;
both are pinned by tests/fixtures/gates/golden-*.json. The signatures are frozen. Until L1b lands the writers do nothing.
"""

from pathlib import Path


def common_dir(repo):
    """The git common dir of `repo` (resolved with the trusted git, never PATH). The gates live in <common dir>/bff/gates/."""
    return Path(repo) / ".git"


def append(path, record):
    """Append one record (a dict) to the JSONL file at `path` as a single atomic write, rotating at 1 MiB. Returns True when written."""
    return False


def mark_start(repo, gate, source="lefthook"):
    """Record that gate `gate` started in `repo`; returns the new run id (12 hex), which is also printed by `bff gates mark start`.
    The bead link (amendment A2) comes from env BFF_BEAD, else `bead=<id>` in OTEL_RESOURCE_ATTRIBUTES, and is written only when it matches [A-Za-z0-9._-]{1,64}."""
    return ""


def mark_end(repo, gate, exit_code):
    """Record the end of the latest open run of `gate` in this worktree with the shell exit code. Returns the end record (a dict), or {} when nothing was written."""
    return {}


def reduce(manifest, lines, ci, now_ms):
    """The five reducer rules of docs/gates-format.md. manifest: manifest v1 dict; lines: raw runs.jsonl lines, oldest first; ci: ci.json v1 dict or None;
    now_ms: epoch milliseconds. Returns a list of GateView dicts (same keys as the TS GateView), one per manifest gate, in manifest order."""
    return []
