"""Harness mode: the agent harness on its own. Docs, decisions, ADRs and commit links; no BB, Osiris or Agent Glass.

    bff harness init    add the harness files a repo lacks (never overwrites a file, never edits hooks)
    bff harness check   the bound spine plus the decision <-> ADR links (exit 1 on a finding)
    bff harness refs F  commit-msg gate: an agent co-authored commit needs a `Refs:` trailer that resolves
    bff harness kit     print the lefthook and Claude Code lines to paste (writes nothing)

Standard library only. No process is started here except through project.repo_root (the trusted-binary door).
"""
import json
import os
from pathlib import Path
import re
import sys

from .project import CANONICAL_WS, PROFILE, blocks, contained, inspect_spine, load_profile, repo_root

HOT_STATE_MAX_LINES = 40
ADR_FILE = re.compile(r"^(ADR-\d+)-.+\.md$")
PROMOTE = re.compile(r"^Promote:\s*yes\b(?:\s*\((ADR-\d+)\))?", re.IGNORECASE | re.MULTILINE)
DECISION = re.compile(r"^### (D-\d+)\b")
TRAILER = re.compile(r"^([A-Za-z][A-Za-z0-9-]*)\s*:\s*(.*)$")
AGENT = re.compile(r"claude|codex|sonnet|opus|haiku|fable|gpt|gemini|kimi", re.IGNORECASE)
NO_REFS = re.compile(r"^none\s*\((.{10,})\)$", re.IGNORECASE)
SKIP_SUBJECT = re.compile(r"^(Merge |Revert |fixup! |squash! )")
REFS_HELP = """Expected a trailer in the FINAL paragraph of the commit message:

  Refs: WS-02, D-014            (several ids are fine; every one must resolve)

Ids: WS-NN (a workstream on the board or claimed in the journal), D-NNN (a decision heading), ADR-NNN (a file in the adr folder).
No work item applies: Refs: none (<a reason of ten characters or more>)
A "Refs:" line above the last paragraph does not count. Trailers go last, for example:

  Refs: WS-02
  Co-Authored-By: Claude <noreply@anthropic.com>"""

KIT_LEFTHOOK = """pre-commit:
  commands:
    bff-quick:
      run: bff check --run --tier quick
commit-msg:
  commands:
    bff-refs:
      run: bff harness refs {1}
pre-push:
  commands:
    bff-harness:
      run: bff harness check
    bff-full:
      run: bff check --run --tier full"""
KIT_CLAUDE = {"hooks": {"PreToolUse": [{"matcher": "Bash|PowerShell", "hooks": [{"type": "command", "command": "bff guard"}]}]}}


def templates_root():
    return Path(__file__).resolve().parents[1] / "templates"


def _payload(templates):
    """Relative path -> bytes for every regular file under a templates folder; a symlink anywhere is refused."""
    if templates.is_symlink() or not templates.is_dir():
        raise ValueError("Harness templates unavailable in this distribution: " + templates.name)
    payload = {}
    for directory, dirs, files in os.walk(str(templates), followlinks=False):
        base = Path(directory)
        for name in dirs:
            if (base / name).is_symlink():
                raise ValueError("Symlink template refused")
        for name in files:
            source = base / name
            if source.is_symlink() or not source.is_file():
                raise ValueError("Non-regular template refused")
            payload[source.relative_to(templates).as_posix()] = source.read_bytes()
    return payload


def latch(repo, templates=None):
    """Add the harness files the repo lacks. An existing file is kept as it is, whatever it holds.

    With a `.bff.json` already there, its bindings are trusted: the spine files it names are never written,
    wherever they live. Without one, the default layout is used and `.bff.json` is written last.
    """
    repo = Path(repo).resolve()
    templates = templates_root() if templates is None else Path(templates)
    payload = _payload(templates / "repo")
    payload.update(_payload(templates / "harness"))
    payload.pop(".bff.json", None)
    bound = os.path.lexists(str(repo / ".bff.json"))
    if bound:
        _profile, paths = load_profile(repo)  # an unreadable or partial profile stops here, before anything is written
        for name in [PROFILE["router"]] + list(PROFILE["spine"].values()):
            payload.pop(name, None)
        # the ADR template follows the bound decisions file, because that is where the check looks for ADRs
        folder = adr_dir(paths).relative_to(repo).as_posix()
        for name in [item for item in payload if item.startswith("docs/adr/")]:
            payload[folder + name[len("docs/adr"):]] = payload.pop(name)
    else:
        payload[".bff.json"] = (json.dumps(PROFILE, indent=2) + "\n").encode()
    written, kept, todo = [], [], []
    for name in sorted(payload, key=lambda item: (item == ".bff.json", item)):
        target = contained(repo, name)
        if os.path.lexists(str(target)):
            if not target.is_file():
                raise ValueError("Harness path exists and is not a file; refusing changes: " + name)
            kept.append(name)
            continue
        parent = target.parent
        while parent != repo:
            if os.path.lexists(str(parent)) and not parent.is_dir():
                raise ValueError("Harness parent is not a directory: " + str(parent.relative_to(repo)))
            parent = parent.parent
        todo.append((name, target))
    created, directories = [], []
    try:
        for name, target in todo:
            missing, parent = [], target.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for parent in reversed(missing):
                parent.mkdir()
                directories.append(parent)
            with open(str(target), "xb") as handle:  # exclusive: a file that appeared meanwhile is never replaced
                created.append(target)
                handle.write(payload[name])
            written.append(name)
    except BaseException:
        for target in reversed(created):
            target.unlink()
        for directory in reversed(directories):
            directory.rmdir()
        raise
    return {"repo": str(repo), "status": "latched" if written else "already-latched", "profile": "kept" if bound else "written",
            "written": written, "kept": kept}


def adr_dir(paths):
    """ADRs live in an `adr` folder beside the bound decisions file (docs/adr with the default layout)."""
    return paths["decisions"].parent / "adr"


def adr_ids(paths):
    folder = adr_dir(paths)
    if folder.is_symlink() or not folder.is_dir():
        return []
    return sorted(match.group(1) for match in (ADR_FILE.match(entry.name) for entry in folder.iterdir()) if match)


def adr_findings(decisions, ids):
    """1. Every ADR file is named in the decisions file. 2. Every `Promote: yes` names an ADR that exists."""
    findings = []
    for identifier in ids:
        if not re.search(r"\b" + re.escape(identifier) + r"\b", decisions):
            findings.append(identifier + " is not named by any decision (add `Promote: yes (" + identifier + ")` to its D entry)")
    for heading, body in blocks(decisions):
        entry = DECISION.match(heading)
        promote = PROMOTE.search(body)
        if not entry or not promote:
            continue
        if not promote.group(1):
            findings.append(entry.group(1) + " says Promote: yes but names no ADR (write the ADR, then `Promote: yes (ADR-NNN)`)")
        elif promote.group(1) not in ids:
            findings.append(entry.group(1) + " promotes to " + promote.group(1) + ", but no " + promote.group(1) + "-*.md exists in the adr folder")
    return findings


def check(repo):
    """Errors fail the check; warnings never do (a new rule starts advisory)."""
    _profile, paths = load_profile(repo)
    texts, workstreams, errors = inspect_spine(paths)
    ids = adr_ids(paths)
    errors = list(errors) + adr_findings(texts["decisions"], ids)
    warnings = []
    lines = len(texts["hot_state"].splitlines())
    if lines > HOT_STATE_MAX_LINES:
        warnings.append("hot state is " + str(lines) + " lines (cap " + str(HOT_STATE_MAX_LINES)
                        + "): keep one resume block and move the older ones to the journal")
    return {"threads": len(workstreams), "adrs": len(ids), "errors": errors, "warnings": warnings}


def trailers(message):
    """(key, value) pairs from the last paragraph, when that paragraph is not the subject itself."""
    lines = [line.rstrip() for line in message.splitlines() if not line.startswith("#")]
    while lines and not lines[-1]:
        lines.pop()
    if "" not in lines:
        return []
    last = len(lines) - 1 - lines[::-1].index("")
    found = []
    for line in lines[last + 1:]:
        match = TRAILER.match(line)
        if match:
            found.append((match.group(1), match.group(2).strip()))
    return found


def resolves(identifier, paths):
    def read(key):
        try:
            return paths[key].read_text(encoding="utf-8")
        except OSError:
            return ""
    if re.fullmatch(r"WS-\d{2,}", identifier):
        on_board = any(CANONICAL_WS.fullmatch(heading) and heading.split()[1] == identifier for heading, _ in blocks(read("board")))
        claimed = any(identifier in re.findall(r"WS-\d{2,}", body.strip().splitlines()[0])
                      for _, body in blocks(read("journal")) if body.strip())
        return on_board or claimed
    if re.fullmatch(r"D-\d+", identifier):
        number = int(identifier[2:])
        return any(DECISION.match(heading) and int(DECISION.match(heading).group(1)[2:]) == number
                   for heading, _ in blocks(read("decisions")))
    if re.fullmatch(r"ADR-\d+", identifier):
        return identifier in adr_ids(paths)
    return False


def refs_check(message, paths):
    """Human commits are exempt. An agent co-authored commit must carry a Refs trailer whose every id resolves."""
    subject = next((line for line in message.splitlines() if not line.startswith("#")), "")
    if SKIP_SUBJECT.match(subject):
        return {"ok": True, "note": "skipped (merge, revert, fixup or squash)"}
    found = trailers(message)
    if not any(key.lower() == "co-authored-by" and AGENT.search(re.sub(r"<.*>", "", value)) for key, value in found):
        return {"ok": True, "note": "not an agent commit"}
    values = [value for key, value in found if key.lower() == "refs"]
    if not values:
        return {"ok": False, "errors": ["agent commit has no `Refs:` trailer in its last paragraph"]}
    if len(values) == 1 and NO_REFS.match(values[0]):
        return {"ok": True, "note": "no work item: " + NO_REFS.match(values[0]).group(1)}
    ids = [part.rstrip(".") for value in values for part in re.split(r"[,;\s]+", value) if part.rstrip(".")]
    if not ids:
        return {"ok": False, "errors": ["`Refs:` trailer has no ids"]}
    errors = ["Refs id does not resolve: " + identifier for identifier in sorted(set(ids)) if not resolves(identifier, paths)]
    return {"ok": not errors, "errors": errors}


def print_check(repo, out=None):
    out = sys.stdout if out is None else out
    report = check(repo)
    print("Threads read: " + str(report["threads"]) + "  ADRs read: " + str(report["adrs"]), file=out)
    for error in report["errors"]:
        print("ERROR: " + error, file=out)
    for warning in report["warnings"]:
        print("WARN: " + warning, file=out)
    print("harness: " + ("fail" if report["errors"] else "pass"), file=out)
    return 1 if report["errors"] else 0


def start(repo=None):
    """What `bff start` does when `mode` is harness: the check and the next command. Nothing is opened or launched."""
    root = repo_root(repo)
    if not (root / ".bff.json").is_file():
        print("Harness mode: this repository is not adopted yet. Run: bff harness init")
        return 1
    code = print_check(root)
    print("Next: bff hydrate (seed, hot state and the router), then pick a workstream off the board.")
    return code


def add_parser(commands):
    harness = commands.add_parser("harness", help="Harness mode: decisions, ADRs, the doc spine and commit links, without BB, Osiris or Agent Glass")
    actions = harness.add_subparsers(dest="harness_command", required=True)
    for name, helptext in (("init", "Add the harness files this repo lacks; never overwrites a file and never edits hooks"),
                           ("check", "Check the bound spine and the decision to ADR links (exit 1 on a finding)"),
                           ("kit", "Print the lefthook and Claude Code lines to paste; writes nothing")):
        sub = actions.add_parser(name, help=helptext)
        sub.add_argument("--repo", type=Path, help="Repository (default: the one you are in)")
    refs = actions.add_parser("refs", help="commit-msg gate: an agent co-authored commit needs a Refs: trailer that resolves (WS-NN, D-NNN, ADR-NNN)")
    refs.add_argument("message_file", type=Path, help="The commit message file git passes to the commit-msg hook")
    refs.add_argument("--repo", type=Path, help="Repository (default: the one you are in)")


def run(args):
    if args.harness_command == "kit":
        print("# Harness kit. bff prints these; it never edits lefthook.yml or agent settings.")
        print("# 1. lefthook.yml: quick checks on commit, the Refs gate on the message, the spine and the full checks on push")
        print(KIT_LEFTHOOK)
        print("# 2. Claude Code settings JSON (.claude/settings.json): refuse a short list of hard-to-undo shell commands")
        print(json.dumps(KIT_CLAUDE, indent=2))
        print("# Git hooks run on your machine only and --no-verify skips them; bff guard blocks that flag for agents.")
        return 0
    repo = repo_root(args.repo)
    if args.harness_command == "init":
        print(json.dumps(latch(repo), indent=2))
        print("Next: read AGENTS.md and hygiene.md, run bff harness check, then bff harness kit for the hook lines", file=sys.stderr)
        return 0
    if args.harness_command == "check":
        return print_check(repo)
    _profile, paths = load_profile(repo)
    result = refs_check(args.message_file.read_text(encoding="utf-8"), paths)
    if result["ok"]:
        return 0
    for error in result["errors"]:
        print("refs: " + error, file=sys.stderr)
    print("\n" + REFS_HELP, file=sys.stderr)
    return 1
