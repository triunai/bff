"""STUB (lane L0, amendment A1). Owned by lane L1e (status): `bff status`, one cross-repo status that works WITHOUT Beadboard (BB).

It runs `node <plugin>/bin/osiris-tui.mjs loop --once --json --repo <path>` per repo through trusted_bin, the same way `bff osiris factory` launches the TUI, and
folds the LoopSnapshots into the report of docs/status-format.md. With no node or a failing TUI it falls back to a gates-only status (bff.gates_log.reduce + git).
The signatures are frozen. Until L1e lands these answer valid empty values.
"""

import time


def repo_list():
    """The repos `bff status --all` covers (see docs/status-format.md for where Osiris keeps its list). A list of pathlib.Path."""
    return []


def collect(repos, runner=None):
    """repos: list of pathlib.Path. `runner(argv) -> (returncode, stdout)` replaces the TUI launch in tests. Returns the report dict of docs/status-format.md."""
    return {"v": 1, "at": int(time.time() * 1000), "repos": [], "next": []}


def render(report):
    """The report as human text (one block per repo, then the ranked next list). Returns a str."""
    return "status: not connected yet\n"
