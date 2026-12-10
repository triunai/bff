"""`bff glass`: detect Agent Glass (counts and one of four states) and show it. Agent Glass is a separate, optional app; BFF never installs it,
never edits your hooks for it and never reads its data (see docs/agent-glass.md).

The detection below is a Python port of agent-glass.ts (the Osiris plugin's work/ directory), which is the origin: same three settings files, only
`hooks.<Event>[].hooks[].command` is walked, counts only, 256 KiB per file, no `env`, no payload store, no network probe. Keep the two in step.
Not run against a real Agent Glass (none is installed where this was written); the launch paths are covered by mocked tests only.
"""

import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
import webbrowser

from . import osiris_tui, state, trusted_bin
from .paths import active_state_path

SETTINGS_MAX_BYTES = 256 * 1024
AGENT_GLASS_COMMAND_RE = re.compile(r"agentglass", re.IGNORECASE)
# What Agent Glass's own hooks/install_hooks.py writes (read from github.com/SirAllap/agentglass): POSIX `python3 "<dir>/send_event.py" --event-type <Event> || exit 0`,
# Windows (PowerShell) `try { & '<py>' '<dir>\\send_event.py' --event-type <Event> } catch {}; exit 0`. The path need not contain the word agentglass.
AGENT_GLASS_FORWARDER_RE = re.compile(r"send_event\.py\W.*--event-type\b", re.IGNORECASE | re.DOTALL)
GUARD_RE = re.compile(r"\|\|\s*exit\s+0\b|\bcatch\s*\{\s*\}\s*;\s*exit\s+0\b")
DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: the app must outlive this command
RELEASES_URL = "https://github.com/SirAllap/agentglass/releases"
INSTALL_URL = "https://github.com/SirAllap/agentglass/blob/main/docs/INSTALL.md"
# macOS only. /Applications/agentglass.app is the path its README gives (xattr step); the other spellings are carried over from the TypeScript origin.
# Windows and Linux install locations are UNVERIFIED, so nothing is guessed for them: only an `agentglass` executable in a trusted directory counts there.
MAC_APP_CANDIDATES = ("/Applications/agentglass.app", "/Applications/AgentGlass.app", "/Applications/Agent Glass.app",
                      "~/Applications/agentglass.app", "~/Applications/AgentGlass.app", "~/Applications/Agent Glass.app")
STATE_WORDS = {
    "absent": "not installed (no hook commands found, app not found)",
    "hooks-only": "hooks found but the app was not found",
    "installed": "installed (app found)",
    "unknown": "unknown (not everything could be checked; the app location is only known on macOS)",
}


def valid_url(raw):
    """The one accepted link: http://127.0.0.1:<port> or http://localhost:<port>. Returns it normalised or raises ValueError."""
    text = str(raw).strip()
    message = "Agent Glass url must be loopback http, like http://127.0.0.1:4000 or http://localhost:4000"
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise ValueError(message)
    if (parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "localhost") or port is None or not 1 <= port <= 65535
            or parts.netloc != parts.hostname + ":" + str(port) or parts.path not in ("", "/") or parts.query or parts.fragment):
        raise ValueError(message)
    return "http://" + parts.hostname + ":" + str(port)


def configured_url():
    return state.get_config(state.load(active_state_path()), "glass.url") or ""


def _is_record(value):
    return isinstance(value, dict)


def _count_hook_commands(doc):
    commands = guarded = 0
    hooks = doc.get("hooks") if _is_record(doc) else None
    if not _is_record(hooks):
        return 0, 0
    for matchers in hooks.values():
        if not isinstance(matchers, list):
            continue
        for matcher in matchers:
            if not _is_record(matcher) or not isinstance(matcher.get("hooks"), list):
                continue
            for hook in matcher["hooks"]:
                command = hook.get("command") if _is_record(hook) else None
                if not isinstance(command, str) or not (AGENT_GLASS_COMMAND_RE.search(command) or AGENT_GLASS_FORWARDER_RE.search(command)):
                    continue
                commands += 1
                if GUARD_RE.search(command):
                    guarded += 1
    return commands, guarded


def _read_settings(path):
    """("absent",) | ("unreadable",) | ("read", commands, guarded)."""
    try:
        if not os.path.exists(path):
            return ("absent",)
        with open(path, "rb") as handle:
            raw = handle.read(SETTINGS_MAX_BYTES + 1)
        if len(raw) > SETTINGS_MAX_BYTES:
            return ("unreadable",)
        doc = json.loads(raw.decode("utf-8-sig"))  # PowerShell 5.1 writes a BOM
    except (OSError, ValueError):  # the parse error is dropped on purpose: its message can quote settings content
        return ("unreadable",)
    return ("read",) + _count_hook_commands(doc)


def _find_app(home, platform, which):
    """(app, path): True when found, False when every candidate was checked and none exists, None when it cannot be told."""
    if platform.startswith("darwin"):
        failed = False
        for candidate in MAC_APP_CANDIDATES:
            candidate = str(Path(home) / candidate[2:]) if candidate.startswith("~/") else candidate
            try:
                if os.path.exists(candidate):
                    return True, candidate
            except OSError:
                failed = True
        return (None if failed else False), None
    found = which("agentglass")
    return (True, found) if found else (None, None)


def detect(repo, home=None, platform=None, which=None):
    """{"state": absent|hooks-only|installed|unknown, "hooks": {files, commands, guarded}, "app": True|False|None, "app_path": str|None}."""
    home = Path(home) if home is not None else Path.home()
    platform = platform or sys.platform
    reads = [_read_settings(str(path)) for path in (home / ".claude" / "settings.json", Path(repo) / ".claude" / "settings.json",
                                                    Path(repo) / ".claude" / "settings.local.json")]
    app, app_path = _find_app(home, platform, which or osiris_tui.which)
    files = commands = guarded = 0
    unreadable = False
    for read in reads:
        if read[0] == "unreadable":
            unreadable = True
        if read[0] == "read" and read[1]:
            files, commands, guarded = files + 1, commands + read[1], guarded + read[2]
    hooks = {"files": files, "commands": commands, "guarded": guarded}
    if app is True:
        name = "installed"
    elif commands > 0:
        name = "hooks-only"
    elif app is False and not unreadable:
        name = "absent"
    else:
        name = "unknown"
    return {"state": name, "hooks": hooks, "app": app, "app_path": app_path}


def describe(info):
    line = "Agent Glass: " + STATE_WORDS[info["state"]]
    hooks = info["hooks"]
    if hooks["commands"]:
        line += "; %d hook commands in %d files, %d guarded" % (hooks["commands"], hooks["files"], hooks["guarded"])
    return line + "."


def missing_text():
    return ("Agent Glass is not set up here, so nothing was opened. Get it: " + RELEASES_URL + " (install notes: " + INSTALL_URL + ").\n"
            "If you already run it in a browser, tell bff where: bff config set glass.url http://127.0.0.1:<port>")


def make_plan(info, url, platform=None):
    """What `bff glass` would do: open the configured url, launch the found app, or report what is missing."""
    platform = platform or sys.platform
    if url:
        return {"action": "open-url", "url": url}
    path = info.get("app_path")
    if info["app"] is True and path:
        argv = ["/usr/bin/open", path] if platform.startswith("darwin") and path.endswith(".app") else [path]
        return {"action": "launch", "argv": argv}
    return {"action": "missing"}


def current_plan(repo=None, platform=None):
    """The plan for this machine and setting; reads files, runs nothing."""
    info = detect(repo or Path.cwd(), platform=platform)
    return {"state": info["state"], **make_plan(info, configured_url(), platform)}


def show(print_only, repo, url, platform=None, out=None):
    """Say what state Agent Glass is in and open it. print_only reports the action and does nothing. 0 opened (or would), 1 nothing to open."""
    out = out or sys.stdout
    platform = platform or sys.platform
    url = valid_url(url) if url else ""
    info = detect(repo, platform=platform)
    out.write(describe(info) + "\n")
    plan = make_plan(info, url, platform)
    if plan["action"] == "missing":
        out.write(missing_text() + "\n")
        return 1
    if plan["action"] == "open-url":
        out.write(("Would open " if print_only else "Opening ") + plan["url"] + "\n")
        if not print_only and not webbrowser.open(plan["url"]):
            raise ValueError("Browser could not open " + plan["url"] + "; open it by hand")
        return 0
    argv = plan["argv"]
    out.write(("Would launch: " if print_only else "Launching: ") + " ".join(argv) + "\n")
    if print_only:
        return 0
    if platform.startswith("darwin") and argv[0] == "/usr/bin/open":
        if trusted_bin.run(argv, timeout=10, inherit=trusted_bin.TOOL_INHERIT).returncode:
            raise ValueError("Agent Glass launch request failed")
    elif osiris_tui.is_windows(platform):
        trusted_bin.popen(argv, creationflags=DETACHED, inherit=osiris_tui.tool_inherit(platform))
    else:
        trusted_bin.popen(argv, start_new_session=True, inherit=trusted_bin.TOOL_INHERIT)
    out.write("Requested Agent Glass; startup is unverified.\n")
    return 0


def doctor_text(info):
    """The `bff doctor` row: the state in words plus, when it is not installed, where to get it. Report only; doctor never installs it."""
    text = describe(info) + " [state: " + info["state"] + "]\n"
    if info["state"] != "installed":
        text += "  get it: " + RELEASES_URL + " (BFF reports this and does not install it)\n"
    return text
