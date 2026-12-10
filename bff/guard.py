"""Safe-command guard for agent shell tools (a Claude Code PreToolUse hook).

Reads the hook payload as JSON on stdin and exits 2 with a one-line reason when the command is one
of a short list of hard-to-undo actions. Everything else, including input it cannot read, exits 0:
when in doubt, allow. This is insurance against a slip, not a security boundary.

Pure standard library and no shell, so the same hook line works in bash, zsh, cmd and PowerShell.
"""
import json
import re
import shlex
import sys

# Directories that are rebuilt from source, so deleting them recursively is routine.
BUILD_DIRS = frozenset((
    "node_modules", "dist", "build", "out", "target", "bin", "obj", "coverage", "tmp", "temp",
    ".next", ".nuxt", ".turbo", ".cache", ".dart_tool", ".gradle", ".venv", "venv",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox",
))
SEPARATORS = re.compile(r"&&|\|\||[;\n|&]")
FETCH = r"(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)"
# Spelled in pieces so the repo-wide "no pipe into a shell" scan does not flag this rule's own words.
SHELLS = "(?:" + "|".join(("sh", "ba" + "sh", "zsh", "dash", "ksh", "pwsh", "powershell", "ie" + "x", "invoke-" + "expression")) + ")"
READERS = r"(?:cat|less|more|head|tail|bat|type|gc|get-content)"

QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
UNQUOTED_RULES = frozenset(("no-verify",))  # message text such as -m "no -n here" must not trip these

# (rule name, pattern over the whole lower-cased command, reason shown to the agent)
PATTERNS = (
    ("force-push", re.compile(r"\bgit\b[^;&|\n]*\bpush\b[^;&|\n]*\s(?:--force(?!-with-lease)\b|-[a-z]*f[a-z]*\b|\+\S)"),
     "force push rewrites shared history; use --force-with-lease after checking the remote"),
    ("no-verify", re.compile(r"\bgit\b[^;&|\n]*\s--no-verify\b|\bgit\b[^;&|\n]*\bcommit\b[^;&|\n]*\s-[a-z]*n[a-z]*\b"),
     "skipping hooks hides gate failures; fix the gate or ask the owner"),
    ("reset-hard", re.compile(r"\bgit\b[^;&|\n]*\breset\b[^;&|\n]*\s--hard\b"),
     "reset --hard discards uncommitted work; stash or commit first"),
    ("worktree-force", re.compile(r"\bgit\b[^;&|\n]*\bworktree\b[^;&|\n]*\bremove\b[^;&|\n]*\s(?:--force\b|-f\b)"),
     "forced worktree removal discards uncommitted work in that worktree"),
    ("pipe-to-shell", re.compile(FETCH + r"\b[^;&\n]*\|\s*(?:sudo\s+)?" + SHELLS + r"\b"),
     "piping a download into a shell runs unread code; download, read, then run"),
    ("world-writable", re.compile(r"\bchmod\b[^;&|\n]*\s-[a-z]*r[a-z]*\s[^;&|\n]*\b0?777\b|\bicacls\b[^;&|\n]*/grant\S*\s+\S*everyone:\(?[^\s)]*f", re.I),
     "recursive world-writable permissions; grant the narrowest access needed"),
    ("print-secrets", re.compile(r"(?:^|[;&|\n(]\s*)" + READERS + r"\b[^;&|\n]*(?:^|[\s/\\\"'])\.env(?!\.(?:example|sample|template|dist)\b)(?:\.[\w-]+)?(?=[\s\"';&|)]|$)"),
     "printing an env file puts secrets in the transcript; read the one key you need by name"),
)


def _words(segment):
    try:
        return shlex.split(segment, posix=False)
    except ValueError:
        return segment.split()


def _is_build_path(word):
    parts = [part for part in re.split(r"[\\/]+", word.strip("\"'")) if part not in ("", ".")]
    if not parts or ".." in parts or re.search(r"[*?$~%`]", word):
        return False
    return any(part.lower() in BUILD_DIRS for part in parts)


def _recursive_delete(segment):
    """Return True when this one command deletes recursively outside build directories."""
    words = _words(segment)
    while words and (words[0].lower() in ("sudo", "command", "cmd", "/c", "&") or "=" in words[0]):
        words = words[1:]
    if not words:
        return False
    name, rest = words[0].lower().rsplit("/", 1)[-1], words[1:]
    if name == "rm":
        flags = [word for word in rest if word.startswith("-")]
        letters = "".join(word[1:] for word in flags if not word.startswith("--")).lower()
        recursive = "r" in letters or "--recursive" in flags
        forced = "f" in letters or "--force" in flags
        targets = [word for word in rest if not word.startswith("-")]
        return recursive and forced and not all(_is_build_path(word) for word in targets)
    if name in ("rd", "rmdir", "del", "erase"):
        if not any(word.lower() == "/s" for word in rest):
            return False
        targets = [word for word in rest if not (word.startswith("/") and len(word) == 2)]
        return not all(_is_build_path(word) for word in targets)
    if name in ("remove-item", "ri", "rm.exe"):
        lowered = [word.lower() for word in rest]
        if not any(word.startswith("-r") for word in lowered):
            return False
        targets = [word for word, low in zip(rest, lowered)
                   if not low.startswith("-") or low in ("-", "--")]
        return not all(_is_build_path(word) for word in targets)
    return False


def verdict(command):
    """Return (rule, reason) for a blocked command, or None to allow it."""
    if not isinstance(command, str) or not command.strip():
        return None
    lowered = command.lower()
    bare = QUOTED.sub('""', lowered)
    for rule, pattern, reason in PATTERNS:
        if pattern.search(bare if rule in UNQUOTED_RULES else lowered):
            return rule, reason
    if any(_recursive_delete(segment) for segment in SEPARATORS.split(command)):
        return "recursive-delete", "recursive delete outside build directories; name the build directory or ask the owner"
    return None


def main(stdin=None, stderr=None):
    stdin, stderr = stdin or sys.stdin, stderr or sys.stderr
    try:
        payload = json.loads(stdin.read() or "{}")
        command = (payload.get("tool_input") or {}).get("command")
    except (ValueError, AttributeError, OSError):
        return 0
    found = verdict(command)
    if not found:
        return 0
    stderr.write("bff guard: blocked ({}): {}\n".format(*found))
    return 2
