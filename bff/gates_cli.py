"""`bff gates scan|status|mark|ci|wire`: the command line over gates_scan, gates_log and gates_ci (docs/gates-format.md).

The files live in <git-common-dir>/bff/gates/. `mark` never breaks the hook that calls it: it always exits 0 and the hook keeps its own exit code.
`wire` only prints lefthook lines; nothing here rewrites lefthook.yml.
"""

import json
import os
from pathlib import Path
import sys
import tempfile
import time

from . import gates_ci, gates_log, gates_scan

MANIFEST = "manifest.json"
CI = "ci.json"
MAX_FILE = 256 * 1024


def _repo(args):
    return Path(args.repo or Path.cwd()).resolve()


def _gdir(repo):
    return gates_log.common_dir(repo) / "bff" / "gates"


def _write_atomic(path, payload):
    """Overwrite `path` with `payload` as JSON, atomically. Returns False (writes nothing) when the file would pass MAX_FILE."""
    text = json.dumps(payload, separators=(",", ":"))
    if len(text.encode("utf-8")) > MAX_FILE:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


def _read_json(path):
    try:
        if path.stat().st_size > MAX_FILE:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def views(repo, now_ms=None):
    """(state, hint, gate views, ci dict). state is ok, missing (no manifest yet) or invalid."""
    gdir = _gdir(repo)
    manifest_path = gdir / MANIFEST
    if not manifest_path.exists():
        return "missing", "Run `bff gates scan` in " + str(repo), [], None
    manifest = _read_json(manifest_path)
    if manifest is None or manifest.get("v") != 1:
        return "invalid", "manifest.json is unreadable. Run `bff gates scan` in " + str(repo) + " to rewrite it.", [], None
    ci = _read_json(gdir / CI)
    lines = []
    for name in (gates_log.ROTATED, gates_log.RUNS):
        try:
            lines.extend((gdir / name).read_text(encoding="utf-8", errors="replace").splitlines()[-2000:])
        except OSError:
            pass
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    return "ok", None, gates_log.reduce(manifest, lines, ci, now), ci


def counts(gate_views):
    out = {"pass": 0, "fail": 0, "running": 0, "not_wired": 0}
    for view in gate_views:
        state = view.get("state")
        if state == "not-wired":
            out["not_wired"] += 1
        elif state in out:
            out[state] += 1
    return out


def _scan(args):
    repo = _repo(args)
    manifest = gates_scan.scan(repo)
    written = False
    if not args.no_write:
        written = _write_atomic(_gdir(repo) / MANIFEST, manifest)
    if args.json:
        print(json.dumps(manifest))
    else:
        wired = sum(1 for g in manifest["gates"] if g["wired"])
        print("gates: " + str(len(manifest["gates"])) + " found, " + str(wired) + " wired" + ("" if written else " (not written)"))
        for warning in manifest["warnings"][:3]:
            print("warning: " + warning)
    return 0


def _ci(args):
    repo = _repo(args)
    while True:
        snap = gates_ci.snapshot(repo)
        if not args.no_write:
            _write_atomic(_gdir(repo) / CI, snap)
        if args.watch:
            print("ci: " + snap["state"] + ", " + str(len(snap["runs"])) + " runs")
            sys.stdout.flush()
            time.sleep(max(30, args.interval))
            continue
        if args.json:
            print(json.dumps(snap))
        else:
            print("ci: " + snap["state"] + ", " + str(len(snap["runs"])) + " runs" + ((" (" + snap["reason"] + ")") if snap.get("reason") else ""))
        return 0


def _status(args):
    repo = _repo(args)
    state, hint, gate_views, _ci_file = views(repo)
    if args.json:
        print(json.dumps({"v": 1, "repo": str(repo), "state": state, "hint": hint, "counts": counts(gate_views), "gates": gate_views}))
        return 0
    if state != "ok":
        print("gates: " + hint)
        return 0
    c = counts(gate_views)
    print("gates: " + str(len(gate_views)) + " total, " + str(c["pass"]) + " pass, " + str(c["fail"]) + " fail, "
          + str(c["running"]) + " running, " + str(c["not_wired"]) + " not wired")
    for view in gate_views:
        print("  " + view["state"].ljust(9) + view["name"] + "  (" + view["hook"] + ")")
    return 0


def _mark(args):
    """Never fails the hook: a write problem is swallowed and the exit code is 0."""
    try:
        repo = _repo(args)
        if args.mark == "start":
            gates_log.mark_start(repo, args.gate)
        else:
            gates_log.mark_end(repo, args.gate, args.exit)
    except Exception:  # noqa: BLE001 - a recorder must not change the exit of the gate it watches
        pass
    return 0


def _wire(args):
    repo = _repo(args)
    manifest = gates_scan.scan(repo)
    names = sorted({g["name"] for g in manifest["gates"] if g["source"] == "lefthook" and not g["wired"]})
    print("# Add these two lines to a lefthook command to record it (bff never edits lefthook.yml):")
    print("#   run: bff gates mark start <gate> ; <your command> ; rc=$? ; bff gates mark end <gate> --exit $rc ; exit $rc")
    for name in names:
        print("# not recording yet: " + name)
    return 0


def add_parser(commands):
    gates = commands.add_parser("gates", help="Scan, record and show the gates a repo declares (lefthook, workflows, harness, bff check)")
    actions = gates.add_subparsers(dest="gates_command", required=True)
    for name, helptext in (("scan", "List the gates and write manifest.json under the git dir"), ("status", "Show each gate's last state"),
                           ("ci", "Fetch the latest GitHub Actions runs through gh"), ("wire", "Print lefthook lines that record runs; changes nothing")):
        sub = actions.add_parser(name, help=helptext)
        sub.add_argument("--repo", type=Path, help="Repository (default: the current directory)")
        if name in ("scan", "ci"):
            sub.add_argument("--no-write", action="store_true", help="Print only; write nothing")
        if name in ("scan", "ci", "status"):
            sub.add_argument("--json", action="store_true", help="Machine-readable output")
        if name == "ci":
            sub.add_argument("--watch", action="store_true", help="Repeat until interrupted")
            sub.add_argument("--interval", type=int, default=120, help="Seconds between fetches with --watch (minimum 30)")
        if name == "wire":
            sub.add_argument("--print", dest="print_only", action="store_true", help="Accepted for clarity; wire only ever prints")
    mark = actions.add_parser("mark", help="Record the start or end of a gate run (always exits 0)")
    mark.add_argument("mark", choices=("start", "end"))
    mark.add_argument("gate")
    mark.add_argument("--exit", type=int, default=0, help="With end: the gate's exit code")
    mark.add_argument("--repo", type=Path, help="Repository (default: the current directory)")


def run(args):
    return {"scan": _scan, "status": _status, "ci": _ci, "mark": _mark, "wire": _wire}[args.gates_command](args)
