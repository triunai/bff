"""`bff status`: one cross-repo status that works WITHOUT Beadboard (docs/status-format.md).

Per repo it runs `node <plugin>/bin/osiris-tui.mjs loop --once --json --repo <path>` through trusted_bin and folds the LoopSnapshots into one report.
With no node, no installed plugin or a failing TUI a repo gets a gates-only entry (bff.gates_cli.views). Never raises for one bad repo.
"""

import json
from pathlib import Path
import time

from . import state, trusted_bin

STAGES = ("inputs", "todo", "orchestration", "harness", "sandbox", "model", "testing", "review", "ship", "hygiene")
RANK = {"fail": 0, "running": 1, "warn": 2, "unknown": 3}
MAX_REPOS = 60
TUI_TIMEOUT = 30


def repo_list():
    """Every directory with a .git one or two levels under ~/Repos (see docs/status-format.md)."""
    return _repos_under(Path.home())


def _repos_under(home):
    """Hidden folders and node_modules are skipped; sorted, at most 60."""
    root = Path(home) / "Repos"
    found = []

    def skip(path):
        return path.name.startswith(".") or path.name == "node_modules"

    try:
        for first in sorted(p for p in root.iterdir() if p.is_dir() and not skip(p)):
            if (first / ".git").exists():
                found.append(first)
                continue
            try:
                for second in sorted(p for p in first.iterdir() if p.is_dir() and not skip(p)):
                    if (second / ".git").exists():
                        found.append(second)
            except OSError:
                pass
    except OSError:
        return []
    return sorted(found)[:MAX_REPOS]


def _tui_runner(argv):
    result = trusted_bin.run(argv, stdout=trusted_bin.PIPE, stderr=trusted_bin.DEVNULL, text=True, timeout=TUI_TIMEOUT)
    return result.returncode, result.stdout


def _loop_argv(repo):
    from .osiris_tui import locate_plugin, which, SCRIPT
    node = which("node")
    if node is None:
        raise ValueError("node executable unavailable")
    return [node, str(Path(locate_plugin()) / SCRIPT), "loop", "--once", "--json", "--repo", str(repo)]


def _ranked(repo, snap):
    rows = []
    for index, stage in enumerate(snap.get("stages", [])):
        if stage.get("next") and stage.get("state") in RANK:
            rows.append({"repo": str(repo), "stage": stage["id"], "state": stage["state"], "next": stage["next"], "_k": (RANK[stage["state"]], index)})
    rows.sort(key=lambda r: r["_k"])
    return rows


NO_COUNTS = {"pass": None, "fail": None, "running": None, "not_wired": None}


def _gates_entry(state, counted, repo):
    """Counts only when the gates feed is ok; otherwise null counts and a hint, never a zero for a missing feed."""
    if state != "ok":
        return {"state": state, **NO_COUNTS, "hint": "Run `bff gates scan` in " + str(repo)}
    return {"state": "ok", **counted}


def _from_loop(repo, snap):
    ranked = _ranked(repo, snap)
    gates = snap.get("gates", {})
    entry = {"repo": str(repo), "source": "loop",
             "worst": {k: ranked[0][k] for k in ("stage", "state", "next")} if ranked else None,
             "stages": [{"id": s["id"], "state": s["state"]} for s in snap.get("stages", [])],
             "gates": _gates_entry(gates.get("state", "missing"), {"pass": gates.get("pass", 0), "fail": gates.get("fail", 0), "running": gates.get("running", 0), "not_wired": gates.get("notWired", 0)}, repo)}
    return entry, ranked


def _gates_only(repo, note):
    from . import gates_cli
    try:
        state, _hint, gate_views, _ci = gates_cli.views(Path(repo))
        counted = gates_cli.counts(gate_views)
    except (ValueError, OSError, trusted_bin.TimeoutExpired):
        state, counted = "missing", {}
    return {"repo": str(repo), "source": "gates-only", "worst": None, "stages": [], "gates": _gates_entry(state, counted, repo), "note": note}


FACTORY_OFF_NOTE = "The Factory loop is disabled (turn it on with: bff config set factory.enabled on)"


def collect(repos, runner=None):
    run = runner or _tui_runner
    entries, ranked = [], []
    factory = state.factory_enabled()
    for repo in repos:
        repo = Path(repo)
        if not factory:
            entry = _gates_only(repo, FACTORY_OFF_NOTE)
            entry["factory"] = "disabled"
            entries.append(entry)
            continue
        try:
            argv = _loop_argv(repo) if runner is None else ["loop", "--once", "--json", "--repo", str(repo)]
            code, out = run(argv)
            if code != 0:
                raise ValueError("the Osiris terminal app exited " + str(code))
            entry, rows = _from_loop(repo, json.loads(out.strip().splitlines()[-1]))
        except (ValueError, OSError, IndexError, KeyError, TypeError, trusted_bin.TimeoutExpired) as exc:
            entry, rows = _gates_only(repo, "Osiris loop unavailable: " + str(exc)), []
        entries.append(entry)
        ranked.extend(rows)
    ranked.sort(key=lambda r: r["_k"])
    return {"v": 1, "at": int(time.time() * 1000), "repos": entries,
            "next": [{k: v for k, v in r.items() if k != "_k"} for r in ranked]}


def render(report):
    lines = []
    for entry in report["repos"]:
        g = entry["gates"]
        lines.append(entry["repo"] + "  [" + entry["source"] + "]")
        if g.get("state", "ok") == "ok":
            lines.append("  gates: " + str(g["pass"]) + " pass, " + str(g["fail"]) + " fail, " + str(g["running"]) + " running, " + str(g["not_wired"]) + " not wired")
        else:
            lines.append("  gates: not scanned (" + g.get("hint", "Run `bff gates scan`") + ")")
        if entry["worst"]:
            lines.append("  worst: " + entry["worst"]["stage"] + " " + entry["worst"]["state"] + " - " + entry["worst"]["next"])
        if entry.get("note"):
            lines.append("  note: " + entry["note"])
    if report["next"]:
        lines.append("next:")
        for item in report["next"][:10]:
            lines.append("  " + item["state"] + "  " + Path(item["repo"]).name + " / " + item["stage"] + ": " + item["next"])
    return "\n".join(lines) + "\n" if lines else "status: no repositories\n"
