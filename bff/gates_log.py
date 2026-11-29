"""Gate run recorder and reducer: the Python half of docs/gates-format.md (lane L1b).

mark_start, mark_end and record_check append run records to <git-common-dir>/bff/gates/runs.jsonl.
Command output is never stored: every end record carries "out": null.
reduce() is the rule set that Osiris work/gates-model.ts repeats. Both are pinned by tests/fixtures/gates/golden-*.json.
"""

import calendar
import datetime
import json
import os
from collections import Counter
from pathlib import Path
import re
import secrets
import time

from . import trusted_bin

RUNS = "runs.jsonl"
ROTATED = "runs.1.jsonl"
MAX_LINE = 2048
MAX_RUNS_BYTES = 1024 * 1024
READ_TAIL = 512 * 1024
OPEN_WINDOW_MS = 30 * 60 * 1000
DAY_MS = 24 * 60 * 60 * 1000
RECENT = 10
END_STATUSES = ("pass", "fail", "error", "timeout", "interrupted")
# A CI gate takes the leg with the highest rank.
RANK = {"fail": 5, "running": 4, "cancelled": 3, "skipped": 2, "unknown": 1, "pass": 0}
BEAD = re.compile(r"[A-Za-z0-9._-]{1,64}")
SHA = re.compile(r"[0-9a-f]{40,64}")
_GIT_FAILURES = (OSError, ValueError, trusted_bin.TimeoutExpired)


def _now_ms():
    return int(time.time() * 1000)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _int(value, default=None):
    return value if _is_int(value) else default


def _text(value):
    return value if isinstance(value, str) else None


def _bead_text(value):
    return value if isinstance(value, str) and BEAD.fullmatch(value) else None


def _git(repo, *args):
    """Run the trusted git in `repo` and return its stripped stdout. Raises ValueError when git is missing or fails."""
    git = trusted_bin.which("git")
    if git is None:
        raise ValueError("git was not found in a trusted location")
    result = trusted_bin.run([git, "-C", str(repo)] + list(args), stdout=trusted_bin.PIPE, stderr=trusted_bin.DEVNULL, text=True, timeout=15)
    if result.returncode:
        raise ValueError("git " + args[0] + " failed")
    return result.stdout.strip()


def _git_or_none(repo, *args):
    try:
        return _git(repo, *args) or None
    except _GIT_FAILURES:
        return None


def common_dir(repo):
    """The git common dir of `repo`, absolute (git's answer is resolved against `repo`). The gates live in <common dir>/bff/gates/."""
    raw = Path(_git(repo, "rev-parse", "--git-common-dir"))
    if not raw.is_absolute():
        raw = Path(repo) / raw
    return raw.resolve()


def _toplevel(repo):
    return str(Path(_git(repo, "rev-parse", "--show-toplevel")).resolve())


def _gate_dir(repo):
    return common_dir(repo) / "bff" / "gates"


def _bead(env=None):
    """The bead link (amendment A2): env BFF_BEAD, else `bead=<id>` in OTEL_RESOURCE_ATTRIBUTES. None unless the value matches."""
    env = os.environ if env is None else env
    value = env.get("BFF_BEAD")
    if value is None:
        for part in (env.get("OTEL_RESOURCE_ATTRIBUTES") or "").split(","):
            key, _, candidate = part.partition("=")
            if key.strip() == "bead":
                value = candidate.strip()
                break
    return _bead_text(value)


def append(path, record):
    """Append one record (a dict) to the JSONL file at `path` as a single atomic write, rotating at 1 MiB. Returns True when written.
    A line over 2 KiB is refused (False), so nothing oversized reaches the file."""
    path = Path(path)
    try:
        data = (json.dumps(record, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
    except (TypeError, ValueError):
        return False
    if len(data) > MAX_LINE:
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_fd = os.open(str(path) + ".lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        try:
            # One writer at a time across processes: O_APPEND alone is atomic per write on POSIX but not on Windows,
            # and two writers could both rotate. A lock that cannot be taken (msvcrt gives up after about 10 s) is an
            # OSError, so the record is dropped (False) and the gate itself is never blocked.
            _lock(lock_fd)
            try:
                try:
                    if path.stat().st_size >= MAX_RUNS_BYTES:
                        os.replace(str(path), str(path.with_name(path.stem + ".1" + path.suffix)))
                except FileNotFoundError:
                    pass
                flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
                fd = os.open(str(path), flags, 0o600)
                try:
                    written = os.write(fd, data)
                finally:
                    os.close(fd)
            finally:
                _unlock(lock_fd)
        finally:
            os.close(lock_fd)
    except OSError:
        return False
    return written == len(data)


def _lock(fd):
    """Exclusive, blocking lock on an open lock-file descriptor (msvcrt byte lock on Windows, flock elsewhere)."""
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX)


def _unlock(fd):
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


def status_for(exit_code):
    """(status, exit) for a shell exit code: 0 pass; 126 and 127 error (not runnable); 124 timeout; 130, 143, -2 and -15 interrupted;
    any other integer fail. A non-integer gives ("error", None)."""
    if not _is_int(exit_code):
        return "error", None
    if exit_code == 0:
        return "pass", 0
    if exit_code in (126, 127):
        return "error", exit_code
    if exit_code == 124:
        return "timeout", exit_code
    if exit_code in (130, 143, -2, -15):
        return "interrupted", exit_code
    return "fail", exit_code


def mark_start(repo, gate, source="lefthook"):
    """Record that gate `gate` started in `repo`; returns the new run id (12 hex), or "" when nothing could be written.
    The bead comes from env BFF_BEAD, else `bead=<id>` in OTEL_RESOURCE_ATTRIBUTES, and is stored only when it matches [A-Za-z0-9._-]{1,64}."""
    try:
        gdir = _gate_dir(repo)
        worktree = _toplevel(repo)
    except _GIT_FAILURES:
        return ""
    sha = _git_or_none(repo, "rev-parse", "HEAD")
    branch = _git_or_none(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if sha is not None and not SHA.fullmatch(sha):
        sha = None
    if branch == "HEAD":
        branch = None
    run = secrets.token_hex(6)
    record = {"v": 1, "e": "start", "run": run, "gate": str(gate), "ts": _now_ms(), "sha": sha, "branch": branch,
              "worktree": worktree, "source": str(source), "pid": os.getpid()}
    bead = _bead()
    if bead is not None:
        record["bead"] = bead
    return run if append(gdir / RUNS, record) else ""


def mark_end(repo, gate, exit_code):
    """Record the end of the latest open run of `gate` in this worktree, with the shell exit code. Returns the end record (a dict),
    or {} when there is no open start in this worktree or nothing was written."""
    try:
        gdir = _gate_dir(repo)
        worktree = _toplevel(repo)
        records, _ = parse_lines(_read_runs(gdir))
    except _GIT_FAILURES:
        return {}
    ended = {r["run"] for r in records if r["e"] == "end"}
    opened = [r for r in records if r["e"] == "start" and r["gate"] == gate and r.get("worktree") == worktree and r["run"] not in ended]
    if not opened:
        return {}
    start = sorted(opened, key=lambda r: r["ts"])[-1]
    status, code = status_for(exit_code)
    now = _now_ms()
    end = {"v": 1, "e": "end", "run": start["run"], "gate": gate, "ts": now, "status": status, "exit": code,
           "duration_ms": max(0, now - start["ts"]), "out": None}
    return end if append(gdir / RUNS, end) else {}


def record_check(repo, name, status, exit_code, started):
    """Append the end record of one `bff check --run` check (gate `bff-check:<name>`, no start record). `started` is the
    time.monotonic() value taken before the check. Never raises: the check's own output must not change."""
    try:
        gdir = _gate_dir(repo)
        duration = max(0, int((time.monotonic() - started) * 1000)) if started is not None else None
        record = {"v": 1, "e": "end", "run": secrets.token_hex(6), "gate": "bff-check:" + str(name), "ts": _now_ms(),
                  "status": status, "exit": exit_code, "duration_ms": duration, "out": None}
        return append(gdir / RUNS, record)
    except _GIT_FAILURES:
        return False


def _tail(path, budget):
    """The last `budget` bytes of `path` as lines (a leading partial line is dropped). Returns (lines, bytes read)."""
    if budget <= 0:
        return [], 0
    try:
        with open(str(path), "rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            start = max(0, size - budget)
            handle.seek(start)
            data = handle.read(size - start)
    except OSError:
        return [], 0
    if start > 0:
        newline = data.find(b"\n")
        data = data[newline + 1:] if newline >= 0 else b""
    return data.decode("utf-8", "replace").split("\n"), len(data)


def _read_runs(gdir):
    """The run lines, oldest first, bounded to READ_TAIL bytes across runs.1.jsonl then runs.jsonl."""
    current, used = _tail(gdir / RUNS, READ_TAIL)
    older, _ = _tail(gdir / ROTATED, READ_TAIL - used)
    return older + current


def _valid(record):
    if not isinstance(record, dict) or not _is_int(record.get("v")) or record["v"] != 1:
        return False
    if record.get("e") not in ("start", "end"):
        return False
    if not isinstance(record.get("run"), str) or not isinstance(record.get("gate"), str) or not _is_int(record.get("ts")):
        return False
    return record["e"] == "start" or record.get("status") in END_STATUSES


def parse_lines(lines):
    """Parse raw runs.jsonl lines, oldest first. Returns (records, malformed): the valid v1 objects in order, and how many non-blank lines were
    rejected (not JSON, not an object, v != 1, unknown e, a missing run/gate/ts, an end whose status is not allowed, or over 2 KiB)."""
    records, malformed = [], 0
    for line in lines:
        if not isinstance(line, str) or not line.strip():
            continue
        if len(line.encode("utf-8", "replace")) > MAX_LINE:
            malformed += 1
            continue
        try:
            record = json.loads(line)
        except ValueError:
            malformed += 1
            continue
        if _valid(record):
            records.append(record)
        else:
            malformed += 1
    return records, malformed


def _pair(records):
    """Group records into runs by run id, each {start, end, order}. Runs are sorted by start ts (an end with no start uses its own ts)."""
    by_id = {}
    for order, record in enumerate(records):
        slot = by_id.setdefault(record["run"], {"start": None, "end": None, "order": order})
        slot[record["e"]] = record
    runs = list(by_id.values())
    runs.sort(key=lambda s: ((s["start"] or s["end"])["ts"], s["order"]))
    return runs


def _owner_of(gates):
    """Maps a record's gate string to a manifest gate id: the id itself, else the name when exactly one gate has that name, else None."""
    ids = {g["id"] for g in gates}
    names = Counter(g.get("name") for g in gates)
    by_name = {g.get("name"): g["id"] for g in gates}

    def owner(raw):
        if raw in ids:
            return raw
        if names.get(raw) == 1:
            return by_name[raw]
        return None
    return owner


def _run_at(run):
    return (run["end"] or run["start"])["ts"]


def _run_state(run, now):
    end = run["end"]
    if end is not None:
        return "pass" if end["status"] == "pass" else "fail"
    return "running" if now - run["start"]["ts"] < OPEN_WINDOW_MS else "unknown"


def _last_run(run):
    start, end = run["start"] or {}, run["end"] or {}
    return {"at": _run_at(run), "durationMs": _int(end.get("duration_ms")), "exit": _int(end.get("exit")),
            "sha": _text(start.get("sha")), "branch": _text(start.get("branch")), "worktree": _text(start.get("worktree")),
            "bead": _bead_text(start.get("bead"))}


def _local_part(gate, runs, now):
    recent = [{"at": _run_at(r), "state": _run_state(r, now)} for r in runs[-RECENT:]]
    if runs:
        state, last = _run_state(runs[-1], now), _last_run(runs[-1])
    else:
        state, last = ("no-runs" if gate.get("wired") else "not-wired"), None
    if gate.get("mode") == "off":
        state = "off"
    return state, last, recent


def _ci_state(status):
    return status if status in RANK else "unknown"


def _is_leg(job_name, gate_name):
    return isinstance(job_name, str) and isinstance(gate_name, str) and (job_name == gate_name or job_name.startswith(gate_name))


def _ci_part(gate, ci):
    if ci is None:
        return "unknown", None, []
    default = ci.get("default_branch")
    listed = ci.get("runs") if isinstance(ci.get("runs"), list) else []
    runs = [r for r in listed if isinstance(r, dict) and gate.get("workflow") is not None
            and r.get("workflow") == gate.get("workflow") and r.get("branch") == default]
    runs.sort(key=lambda r: _int(r.get("created_at"), 0))
    recent = [{"at": _int(r.get("updated_at"), 0), "state": _ci_state(r.get("status"))} for r in runs[-RECENT:]]
    if not runs:
        return "no-runs", None, recent
    newest = runs[-1]
    jobs = newest.get("jobs") if isinstance(newest.get("jobs"), list) else []
    legs = [j for j in jobs if isinstance(j, dict) and _is_leg(j.get("name"), gate.get("name"))]
    statuses = [_ci_state(j.get("status")) for j in legs] or [_ci_state(newest.get("status"))]
    state = max(statuses, key=lambda s: RANK[s])
    created, updated = _int(newest.get("created_at")), _int(newest.get("updated_at"))
    last = {"at": updated, "durationMs": updated - created if created is not None and updated is not None else None, "exit": None,
            "sha": _text(newest.get("sha")), "branch": _text(newest.get("branch")), "worktree": None, "bead": None}
    return state, last, recent


def _expired(gate, now):
    until = gate.get("advisory_until")
    if gate.get("mode") != "advisory" or not isinstance(until, str):
        return False
    try:
        day = datetime.datetime.strptime(until, "%Y-%m-%d")
    except ValueError:
        return False
    return now >= calendar.timegm((day + datetime.timedelta(days=1)).timetuple()) * 1000


def _view(gate, runs, ci, now):
    if gate.get("source") == "ci":
        state, last, recent = _ci_part(gate, ci)
        stale = ci is not None and now - _int(ci.get("fetched_at"), 0) > DAY_MS
    else:
        state, last, recent = _local_part(gate, runs, now)
        stale = False
    return {"id": gate["id"], "name": gate.get("name"), "hook": gate.get("hook"), "source": gate.get("source"), "mode": gate.get("mode"),
            "stage": gate.get("stage"), "wired": bool(gate.get("wired")), "state": state, "expired": _expired(gate, now), "stale": stale,
            "lastRun": last, "recent": recent}


def reduce(manifest, lines, ci, now_ms):
    """The five reducer rules of docs/gates-format.md. manifest: manifest v1 dict; lines: raw runs.jsonl lines, oldest first; ci: ci.json v1 dict or None;
    now_ms: epoch milliseconds. Returns a list of GateView dicts (same keys as the TS GateView), one per manifest gate, in manifest order."""
    gates = [g for g in manifest.get("gates", []) if isinstance(g, dict) and isinstance(g.get("id"), str)]
    records, _ = parse_lines(lines or [])
    owner = _owner_of(gates)
    runs_by_gate = {}
    for run in _pair(records):
        gid = owner((run["start"] or run["end"])["gate"])
        if gid is not None:
            runs_by_gate.setdefault(gid, []).append(run)
    return [_view(gate, runs_by_gate.get(gate["id"], []), ci, now_ms) for gate in gates]
