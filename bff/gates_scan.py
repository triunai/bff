"""Lane L1a (gates-scan): `scan(repo)` lists the gates a repo declares, as manifest v1 (docs/gates-format.md).

Standard library only (no PyYAML). A small indentation-scoped reader turns lefthook.yml and GitHub workflow files into a tree; only the keys the
spec names are read, and any other key becomes a deduplicated warning. A lefthook `run:` text is checked once for the `bff gates mark` marker and is
never stored. harness.json and .bff.json are read as JSON; their check argv is never stored. Nothing is run and nothing is written here (the CLI
writes the manifest). The parser never raises: a file it cannot read adds a warning and contributes no gates.
"""

import hashlib
import json
import os
import re
import time
from datetime import date
from pathlib import Path

MAX_READ = 512 * 1024
MAX_GATES = 500
MAX_WARNINGS = 100
MARK = "bff gates mark"
LEFTHOOK_NAMES = ("lefthook.yml", "lefthook.yaml", ".lefthook.yml", ".lefthook.yaml")
HARNESS_NAMES = ("tool/harness.json", "harness.json")
GIT_HOOKS = frozenset({
    "applypatch-msg", "pre-applypatch", "post-applypatch", "pre-commit", "pre-merge-commit", "prepare-commit-msg", "commit-msg", "post-commit",
    "pre-rebase", "post-checkout", "post-merge", "pre-push", "pre-receive", "update", "post-receive", "post-update", "push-to-checkout",
    "pre-auto-gc", "post-rewrite", "sendemail-validate", "fsmonitor-watchman", "post-index-change", "reference-transaction", "proc-receive",
    "p4-pre-submit", "p4-prepare-snapshot", "p4-changelist", "p4-prepare-changelist", "p4-post-changelist",
})
HOOK_BODY_KEYS = frozenset({"commands", "jobs", "scripts"})
COMMAND_KEYS = frozenset({"tags", "skip", "run", "name"})
WORKFLOW_KEYS = frozenset({"name", "on", "jobs"})
JOB_KEYS = frozenset({"name"})
HARNESS_MODES = ("blocking", "advisory", "off")
REVIEW_RE = re.compile(r"review|codex|seam", re.IGNORECASE)
TEST_RE = re.compile(r"test|stack-check|typecheck|build|vitest|jest|analy[sz]e|lint", re.IGNORECASE)
BLOCK_RE = re.compile(r"^[|>][+-]?[0-9]*$")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
QUOTED_KEY_RE = re.compile(r"""^(["'])(.*?)\1\s*:(?=\s|$)""")
PLAIN_KEY_RE = re.compile(r"^([^\s#:'\"][^:#]*?)\s*:(?=\s|$)")
INLINE_COMMENT_RE = re.compile(r"\s+#.*$")


def _unquote(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _scalar(rest):
    value = rest.strip()
    if value.startswith("[") and value.endswith("]"):
        return [_unquote(item.strip()) for item in value[1:-1].split(",") if item.strip()]
    return _unquote(INLINE_COMMENT_RE.sub("", value).strip())


def _split_key(content):
    """(key, rest) for a `key: value` or `key:` line, else None."""
    match = QUOTED_KEY_RE.match(content)
    if match:
        return match.group(2), content[match.end():]
    match = PLAIN_KEY_RE.match(content)
    if match:
        return match.group(1).strip(), content[match.end():]
    return None


def _is_dash(content):
    return content == "-" or content.startswith("- ")


class _Yaml:
    """Block-style YAML subset: mappings, sequences, plain/quoted scalars, short flow lists, and block scalars (| and >)."""

    def __init__(self, text, notes):
        self.lines = text.replace("\r\n", "\n").split("\n")
        self.i = 0
        self.notes = notes

    @staticmethod
    def _ind(line):
        return len(line) - len(line.lstrip(" "))

    def _sig(self):
        """Index of the next significant line (not blank, not a comment), without consuming it."""
        j = self.i
        while j < len(self.lines):
            text = self.lines[j].strip()
            if text and not text.startswith("#") and text not in ("---", "..."):
                return j
            j += 1
        return None

    def document(self):
        root = {}
        while True:
            j = self._sig()
            if j is None:
                return root
            part = self._map(self._ind(self.lines[j]))
            if isinstance(part, dict):
                root.update(part)
            if self._sig() == j:
                self.i = j + 1
                self.notes.append("a line was not read")

    def _node(self):
        j = self._sig()
        if j is None:
            return None
        line = self.lines[j]
        content = line.strip()
        if _is_dash(content):
            return self._seq(self._ind(line))
        if _split_key(content) is not None:
            return self._map(self._ind(line))
        self.i = j + 1
        return _scalar(content)

    def _map(self, ind):
        out = {}
        while True:
            j = self._sig()
            if j is None:
                break
            line = self.lines[j]
            line_ind = self._ind(line)
            content = line.strip()
            if line_ind < ind or (line_ind == ind and _is_dash(content)):
                break
            self.i = j + 1
            if line_ind > ind:
                self.notes.append("a line was not read")
                continue
            split = _split_key(content)
            if split is None:
                self.notes.append("a line was not read")
                continue
            key, rest = split
            rest = rest.strip()
            if rest == "":
                k = self._sig()
                child_ind = self._ind(self.lines[k]) if k is not None else -1
                child_dash = k is not None and _is_dash(self.lines[k].strip())
                if k is not None and (child_ind > ind or (child_ind == ind and child_dash)):
                    out[key] = self._node()
                else:
                    out[key] = None
            elif BLOCK_RE.match(rest):
                out[key] = self._block(ind)
            else:
                out[key] = _scalar(rest)
        return out

    def _block(self, ind):
        buf = []
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if raw.strip() == "":
                buf.append("")
                self.i += 1
                continue
            if self._ind(raw) <= ind:
                break
            buf.append(raw.strip())
            self.i += 1
        return "\n".join(buf)

    def _seq(self, ind):
        out = []
        while True:
            j = self._sig()
            if j is None:
                break
            line = self.lines[j]
            content = line.strip()
            if self._ind(line) != ind or not _is_dash(content):
                break
            after = line[ind + 1:].lstrip(" ")
            if after == "":
                self.i = j + 1
                k = self._sig()
                out.append(self._node() if k is not None and self._ind(self.lines[k]) > ind else None)
            else:
                # The item's own keys sit at the column just after "- ": rewrite the line there and parse it as a node.
                self.lines[j] = " " * (len(line) - len(after)) + after
                self.i = j
                out.append(self._node())
        return out


def _parse_yaml(text, notes):
    try:
        return _Yaml(text, notes).document()
    except RecursionError:
        notes.append("file nests too deeply; not read")
        return {}


def _stage(name, source, hook):
    if REVIEW_RE.search(name):
        return "review"
    if source == "bff-check":
        return "testing"
    if source == "lefthook" and hook in ("pre-commit", "commit-msg"):
        return "harness"
    if source in ("ci", "harness-json") or hook == "pre-push":
        if TEST_RE.search(name):
            return "testing"
    if source == "ci" or hook == "pre-push":
        return "ship"
    # harness-json gates, and local hooks the spec does not name (e.g. post-commit), are harness.
    return "harness"


def _gate(gate_id, name, source, hook, mode, tags, stage, wired, advisory_until, workflow):
    return {"id": gate_id, "name": name, "source": source, "hook": hook, "mode": mode, "tags": tags, "stage": stage,
            "wired": wired, "advisory_until": advisory_until, "workflow": workflow}


def _tags(value):
    if value is None:
        return []
    if isinstance(value, list):
        raw = [str(item) for item in value]
    else:
        raw = re.split(r"[,\s\[\]]+", str(value))
    return [item.strip().strip("\"'") for item in raw if item.strip().strip("\"'")]


def _text(value):
    if isinstance(value, list):
        return " ".join(str(item) for item in value)
    return "" if value is None else str(value)


def _valid_date(value):
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _safe(name):
    return re.sub(r"[^\w.\-]", "?", str(name))[:64]


class _Report:
    def __init__(self):
        self.gates = []
        self.sources = []
        self.warnings = []
        self._ids = set()

    def warn(self, message):
        if message not in self.warnings and len(self.warnings) < MAX_WARNINGS:
            self.warnings.append(message)

    def add(self, gate):
        if gate["id"] in self._ids:
            self.warn("duplicate gate id '" + _safe(gate["id"]) + "' ignored")
            return
        self._ids.add(gate["id"])
        self.gates.append(gate)

    def source(self, kind, rel, data):
        self.sources.append({"kind": kind, "path": rel, "sha256": hashlib.sha256(data).hexdigest()})


def _read(path, rel, report):
    if path.is_symlink():
        report.warn(rel + ": symlink not read")
        return None
    try:
        data = path.read_bytes()
    except OSError:
        report.warn(rel + ": could not be read")
        return None
    if len(data) > MAX_READ:
        report.warn(rel + ": larger than 512 KiB; not read")
        return None
    return data


def _first_existing(root, names):
    for name in names:
        if os.path.lexists(str(root / name)):
            return name
    return None


def _flush(notes, report, rel):
    for note in notes:
        report.warn(rel + ": " + note)
    notes.clear()


def _lefthook_command(report, rel, hook, name, command):
    command = command if isinstance(command, dict) else {}
    for key in command:
        if key not in COMMAND_KEYS:
            report.warn(rel + ": key '" + _safe(key) + "' not read")
    tags = _tags(command.get("tags"))
    wired = MARK in _text(command.get("run"))
    mode = "advisory" if {"guardrail", "advisory"} & set(tags) else "blocking"
    return _gate("lefthook:" + hook + ":" + name, name, "lefthook", hook, mode, tags, _stage(name, "lefthook", hook), wired, None, None)


def _lefthook(root, report):
    rel = _first_existing(root, LEFTHOOK_NAMES)
    if rel is None:
        return
    data = _read(root / rel, rel, report)
    if data is None:
        return
    report.source("lefthook", rel, data)
    notes = []
    tree = _parse_yaml(data.decode("utf-8", errors="replace"), notes)
    _flush(notes, report, rel)
    for hook, body in tree.items():
        if hook not in GIT_HOOKS:
            report.warn(rel + ": key '" + _safe(hook) + "' not read")
            continue
        if not isinstance(body, dict):
            continue
        for key, section in body.items():
            if key == "commands" and isinstance(section, dict):
                for name, command in section.items():
                    report.add(_lefthook_command(report, rel, hook, str(name), command))
            elif key == "jobs" and isinstance(section, list):
                for item in section:
                    if isinstance(item, dict) and item.get("name") not in (None, ""):
                        report.add(_lefthook_command(report, rel, hook, str(item["name"]), item))
                    else:
                        report.warn(rel + ": jobs entry without a name not read")
            elif key == "scripts" and isinstance(section, dict):
                report.warn(rel + ": scripts gates are not checked for the mark marker")
                for name in section:
                    report.add(_gate("lefthook:" + hook + ":" + str(name), str(name), "lefthook", hook, "blocking", [],
                                     _stage(str(name), "lefthook", hook), False, None, None))
            elif key in HOOK_BODY_KEYS:
                continue
            else:
                report.warn(rel + ": key '" + _safe(key) + "' not read")


def _harness(root, report):
    rel = _first_existing(root, HARNESS_NAMES)
    if rel is None:
        return
    data = _read(root / rel, rel, report)
    if data is None:
        return
    report.source("harness-json", rel, data)
    try:
        profile = json.loads(data.decode("utf-8", errors="replace"))
    except ValueError:
        report.warn(rel + ": not valid JSON; no gates read")
        return
    gates = profile.get("gates") if isinstance(profile, dict) else None
    if not isinstance(gates, dict):
        report.warn(rel + ": no gates object; no gates read")
        return
    for name, config in gates.items():
        if not isinstance(config, dict):
            report.warn(rel + ": gate entry is not an object; not read")
            continue
        mode = config.get("mode")
        if mode not in HARNESS_MODES:
            report.warn(rel + ": gate '" + _safe(name) + "' has no valid mode; read as blocking")
            mode = "blocking"
        until = config.get("advisory_until")
        if until is not None and not _valid_date(until):
            report.warn(rel + ": gate '" + _safe(name) + "' has an invalid advisory_until; ignored")
            until = None
        report.add(_gate("harness-json:" + str(name), str(name), "harness-json", "harness", mode, [],
                         _stage(str(name), "harness-json", "harness"), True, until, None))


def _bff_check(root, report):
    rel = ".bff.json"
    if not os.path.lexists(str(root / rel)):
        return
    data = _read(root / rel, rel, report)
    if data is None:
        return
    report.source("bff-check", rel, data)
    try:
        profile = json.loads(data.decode("utf-8", errors="replace"))
    except ValueError:
        report.warn(rel + ": not valid JSON; no checks read")
        return
    checks = profile.get("checks") if isinstance(profile, dict) else None
    if not isinstance(profile, dict) or profile.get("schema_version") != 1 or not isinstance(checks, dict):
        report.warn(rel + ": not a schema 1 profile with named checks; no checks read")
        return
    for name in checks:
        report.add(_gate("bff-check:" + str(name), str(name), "bff-check", "bff-check", "blocking", [],
                         _stage(str(name), "bff-check", "bff-check"), True, None, None))


def _triggers(on):
    if isinstance(on, str):
        return {on.strip()}
    if isinstance(on, list):
        return {str(item) for item in on}
    if isinstance(on, dict):
        return {str(key) for key in on}
    return set()


def _workflows(root, report):
    wdir = root / ".github" / "workflows"
    if wdir.is_symlink() or not wdir.is_dir():
        return
    try:
        entries = sorted(entry for entry in wdir.iterdir() if entry.suffix in (".yml", ".yaml"))
    except OSError:
        report.warn(".github/workflows: could not be listed")
        return
    for entry in entries:
        name = entry.name
        rel = ".github/workflows/" + name
        if not entry.is_file() and not entry.is_symlink():
            continue
        data = _read(entry, rel, report)
        if data is None:
            continue
        report.source("workflow", rel, data)
        notes = []
        tree = _parse_yaml(data.decode("utf-8", errors="replace"), notes)
        _flush(notes, report, rel)
        display = tree.get("name")
        workflow = display if isinstance(display, str) and display else entry.stem
        mode = "manual" if _triggers(tree.get("on")) == {"workflow_dispatch"} else "blocking"
        for key in tree:
            if key not in WORKFLOW_KEYS:
                report.warn(name + ": key '" + _safe(key) + "' not read")
        jobs = tree.get("jobs")
        if not isinstance(jobs, dict):
            if jobs is not None:
                report.warn(name + ": jobs is not a mapping; no jobs read")
            continue
        for job, body in jobs.items():
            if isinstance(body, dict):
                for key in body:
                    if key not in JOB_KEYS:
                        report.warn(name + ": job key '" + _safe(key) + "' not read")
            job_name = str(job)
            report.add(_gate("ci:" + name + ":" + job_name, job_name, "ci", "ci:" + name, mode, [],
                             _stage(job_name, "ci", "ci:" + name), True, None, workflow))


def scan(repo):
    """repo: pathlib.Path of a git work tree. Returns the manifest v1 dict (not written to disk; the CLI writes it)."""
    root = Path(repo)
    report = _Report()
    for source in (_lefthook, _harness, _bff_check, _workflows):
        try:
            source(root, report)
        except Exception:  # the scanner must never crash the CLI; a broken source adds one warning and no gates
            report.warn("gates scan could not read " + source.__name__.lstrip("_") + " sources")
    gates = report.gates
    if len(gates) > MAX_GATES:
        report.warn("more than " + str(MAX_GATES) + " gates; the rest are not listed")
        gates = gates[:MAX_GATES]
    return {"v": 1, "scanned_at": int(time.time() * 1000), "sources": report.sources, "gates": gates, "warnings": report.warnings}
