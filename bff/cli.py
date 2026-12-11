"""Small, explicit BFF entry points; no hooks or global configuration mutation."""

import argparse
import datetime
import http.client
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
import webbrowser

from . import __version__, osiris, state, trusted_bin
from .paths import active_state_path
from .project import blocks, init_repo, inspect_spine, load_profile, repo_root, run_checks
from .prompt import confirm

OSIRIS_URL = "http://localhost:38886/plugins/tool-observer/overview"
FACTORY_OFF = "The Factory is disabled. Turn it on with: bff config set factory.enabled on"


def doctor():
    components = []
    for name, commands in (("BB", ("bb",)), ("Herdr", ("herdr",)), ("OMC", ("omc",)),
                           ("OMX", ("omx",)), ("Beads", ("bd", "br")), ("aeh", ("aeh",))):
        found = {command: trusted_bin.which(command) for command in commands}
        components.append({"component": name, "executables": found,
                           "availability": "available" if any(found.values()) else "missing",
                           "integration": "unverified"})
    return {"components": components, "hooks": "not-installed-by-bff", "ci": "not-installed-by-bff",
            "note": "Executable availability does not establish a working integration."}


def launch_osiris(url, print_only):
    if print_only:
        print(url)
        return 0
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Osiris launch requires an explicit local HTTP URL")
    check_osiris_plugin()
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=2)
    try:
        try:
            connection.request("GET", parsed.path + ("?" + parsed.query if parsed.query else ""))
        except OSError:
            raise ValueError("BB is not running at " + url + ". Start BB, then run bff osiris again "
                             "(if BB uses another address, pass --url).")
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("BB observer URL unavailable (HTTP " + str(response.status) + ")")
    finally:
        connection.close()
    if not webbrowser.open(url):
        raise ValueError("Browser could not open the reachable observer URL; use --print-url")
    print(url)
    return 0


GATES = {"dev": "this is a source checkout; update it with git pull", "uv": "uv tool upgrade bff",
         "brew": "brew upgrade bff"}
REINSTALL = "curl -fsSLO https://github.com/triunai/bff/releases/latest/download/install.sh && sh install.sh"


def _rollback_plugin(args, paths, state):
    """True when the plugin rollback succeeded (or had nothing to do)."""
    bb = trusted_bin.which("bb")
    if bb is None:
        print("BB not found" if args.plugin else "Osiris plugin: skipped (BB not found)")
        return not args.plugin
    state_file = paths.active_state_path()
    recorded = state.load(state_file).get("plugin")
    if not (isinstance(recorded, dict) and recorded.get("previous_source")):
        print("Osiris plugin: no previous source recorded")
        return True
    return osiris.rollback_plugin(bb, yes=args.yes, state_file=state_file,
                                  stdin=None if args.yes else sys.stdin) == 0


def _rollback_self(args, paths, update):
    prefix = paths.install_prefix()
    if prefix is None:
        print("bff rollback only applies to installs made by install.sh (this one is: " + paths.install_method() + ")")
        return False
    update.rollback(prefix=prefix, state_file=paths.state_path(prefix=prefix), yes=args.yes)
    return True


def run_rollback(args, paths, state, update):
    want_self, want_plugin = not args.plugin, not args.self_only
    ok = True
    if want_plugin:
        ok = _rollback_plugin(args, paths, state)
    if want_self:
        if paths.install_prefix() is None and want_plugin:
            print("bff itself: skipped (not a script install)")
        else:
            ok = _rollback_self(args, paths, update) and ok
    return 0 if ok else 1


def self_update(args):
    from . import paths, state, update
    if args.command == "rollback":
        return run_rollback(args, paths, state, update)
    prefix = paths.install_prefix()
    if prefix is None:
        print(GATES.get(paths.install_method(), "re-run the installer: " + REINSTALL))
        return 1
    state_file = paths.state_path(prefix=prefix)
    base = update.release_base()
    if base != update.DEFAULT_BASE:
        print("release source: " + base)
    latest = update.latest_version(base)
    if args.check:
        if latest is None:
            print("latest release unknown (offline?)")
            return 0
        available = tuple(map(int, latest.split("."))) > tuple(map(int, __version__.split(".")))
        print("bff " + __version__ + (" -> " + latest if available else " is up to date"))
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def record(data):
            check = data.get("update_check") if isinstance(data.get("update_check"), dict) else {}
            check.update({"checked_at": stamp, "current": __version__, "latest": latest, "available": available})
            data["update_check"] = check
        state.update(state_file, record)
        return 0
    target = args.target or latest
    if target is None:
        print("latest release unknown (offline?)")
        return 1
    if target == __version__:
        print("bff " + __version__ + " is up to date")
        return 0
    print(__version__ + " -> " + target)
    if not args.yes:
        if not sys.stdin.isatty():
            print("no changes made; re-run with --yes to apply")
            return 0
        if not confirm("Update bff " + __version__ + " -> " + target + "? [Y/n] ", sys.stdin, sys.stdout):
            print("cancelled")
            return 0
    result = update.apply_with_plugin(target, prefix=prefix, base=base, require_attestation=args.require_attestation)
    if result["changes"]:
        print(result["changes"])
    print("updated bff " + __version__ + " -> " + result["version"])
    print("undo: bff rollback")
    return 1 if result.get("plugin") == "failed" else 0


def run_config(args):
    state_file = active_state_path()
    if args.action == "set":
        state.update(state_file, lambda data: state.set_config(data, args.key, args.value))
        value = state.get_config(state.load(state_file), args.key)
        print(args.key + " = " + str(value).lower())
        if args.key == "update.auto" and value is True:
            print("warning: bff will now install verified updates without asking. Undo with: "
                  "bff config set update.auto false", file=sys.stderr)
        return 0
    data = state.load(state_file)
    if args.action == "get":
        print(str(state.get_config(data, args.key)).lower())
        return 0
    for key in sorted(state.CONFIG_KEYS):
        value = state.get_config(data, key)
        print(key + " = " + str(value).lower() + ("" if value != state.CONFIG_KEYS[key][1] else " (default)"))
    return 0


def check_osiris_plugin():
    executable = trusted_bin.which("bb")
    if executable is None:
        raise ValueError(osiris.NO_BB)
    status = osiris.plugin_status(executable)
    if not status["present"]:
        raise ValueError("Osiris plugin not installed: run bff osiris setup")
    if status["status"] != "running" or not status["enabled"]:
        raise ValueError("Osiris plugin is " + str(status["status"] if status["status"] != "running" else "disabled")
                         + ": enable it in BB, or run bff osiris setup")
    if status["kind"] == "path" and not status["stale_bundled"] and not status["managed_bundle"]:
        print("Osiris dev channel: " + status["display"])
        return
    compat = osiris.load_compat()["osiris"]
    if compat["published"] and status["version"] != compat["version"]:
        print("bff: Osiris " + str(status["version"]) + " is off the pinned " + compat["version"]
              + "; run bff osiris update", file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bff", description="BFF — Built Fucking Fast. Explicit, portable repo tooling.")
    parser.add_argument("--version", action="version", version="bff " + __version__)
    commands = parser.add_subparsers(dest="command", required=True)
    doc = commands.add_parser("doctor", help="Report companion tools; offer to install missing and upgrade outdated ones")
    doc.add_argument("--json", action="store_true", help="Machine-readable availability report; runs nothing")
    doc.add_argument("--yes", action="store_true", help="Run the install/upgrade plan without prompting")
    doc.add_argument("--no-upgrade", action="store_true", help="Install missing tools only; do not upgrade")
    doc.add_argument("--offline", action="store_true", help="Skip the one GitHub call that checks BFF's own latest release")
    start = commands.add_parser("start", help="Show Agent Glass and request an independent Herdr session (with mode harness: run the harness check and open nothing)")
    start.add_argument("--print-plan", action="store_true", help="Print argv and targets without launching or writing")
    shown = commands.add_parser("glass", help="Show Agent Glass: report whether it looks set up, then open it (a loopback glass.url, else the installed app)")
    shown.add_argument("--print", action="store_true", help="Report and print what would open; open nothing")
    shown.add_argument("--repo", type=Path, help="Repository whose .claude settings are checked (default: the current directory)")
    herdr = commands.add_parser("herdr", help="Save metadata (not content) of recent local Claude Code and Codex sessions for Osiris; it cannot tell which Herdr pane a session ran in")
    herdr.add_argument("--once", action="store_true", help="Write the session list once and exit (default: keep refreshing)")
    herdr.add_argument("--latest", type=int, default=8, help="How many of the newest sessions to include (default 8)")
    herdr.add_argument("--session", help="Capture only this session id, as shown by Claude Code or Codex")
    herdr.add_argument("--output", type=Path, default=Path.home() / ".local" / "share" / "bff" / "herdr-feed.json",
                       help="File to write the session list to (default: ~/.local/share/bff/herdr-feed.json)")
    herdr.add_argument("--interval", type=float, default=5, help="Capture interval in seconds, minimum 5")
    for name, help_text in (("init", "Adopt a fresh Git repository; existing files are preserved"),
                            ("check", "Read and validate the bound spine"),
                            ("hydrate", "Print bound context without changing files")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--repo", type=Path, help="Repository to use (default: the one you are in)")
        if name == "check":
            command.add_argument("--run", action="store_true", help="Explicitly execute the profile's named argv checks")
            command.add_argument("--tier", choices=("quick", "full"), help="With --run: quick runs only checks marked quick, full runs all (default: all)")
        elif name == "hydrate":
            command.add_argument("--ws", help="Select one canonical workstream block")
    commands.add_parser("guard", help="Agent hook: read a PreToolUse payload on stdin and refuse a short list of hard-to-undo shell commands (exit 2)")
    from . import gates_cli, harness
    gates_cli.add_parser(commands)
    harness.add_parser(commands)
    stat = commands.add_parser("status", help="One status across repos (gates, CI, the Factory loop); works without Beadboard")
    stat.add_argument("--repo", type=Path, action="append", help="A repository (repeatable; default: the current directory)")
    stat.add_argument("--all", action="store_true", help="Every repo found one or two levels under ~/Repos")
    stat.add_argument("--json", action="store_true", help="Machine-readable report")
    observer = commands.add_parser("osiris", help="Open the BB observer, set up and update the Osiris plugin, or run a terminal app: factory | worktrees | prune | procs")
    observer.add_argument("--url", default=OSIRIS_URL, help="Where BB serves Osiris (default: " + OSIRIS_URL + ")")
    observer.add_argument("--print-url", action="store_true", help="Print only; no connection or browser launch")
    observer.add_argument("--install", action="store_true", help="Deprecated: renamed to bff osiris setup")
    osiris_commands = observer.add_subparsers(dest="osiris_command")
    tui_options = argparse.ArgumentParser(add_help=False)
    tui_options.add_argument("--repo", type=Path, help="Repository for the terminal app (default: the current directory)")
    tui_options.add_argument("--no-color", action="store_true", help="Plain text, every glyph kept")
    tui_options.add_argument("--once", action="store_true", help="Print one frame and exit")
    tui_options.add_argument("--cols", type=int, help="Frame width for --once")
    tui_options.add_argument("--interval", type=float, help="Refresh seconds, minimum 2")
    osiris_commands.add_parser("factory", parents=[tui_options], help="The text Factory in this terminal (read-only; off by default: bff config set factory.enabled on)")
    tui_worktrees = osiris_commands.add_parser("worktrees", parents=[tui_options], help="The worktree list in this terminal (read-only)")
    tui_worktrees.add_argument("--all", action="store_true", help="Every repo Osiris discovers, not just --repo")
    tui_prune = osiris_commands.add_parser("prune", parents=[tui_options], help="Plan which worktrees are safe to remove; a dry run unless --apply")
    tui_prune.add_argument("--apply", action="store_true", help="Remove the SAFE worktrees (asks y/N unless --yes; never forces, never deletes a branch)")
    tui_prune.add_argument("--yes", action="store_true", help="With --apply: do not ask")
    tui_prune.add_argument("--min-idle-days", type=float, help="Days a worktree must be idle to be SAFE (default 3)")
    tui_prune.add_argument("--json", action="store_true", help="Print the plan as JSON")
    tui_procs = osiris_commands.add_parser("procs", help="Your dev servers and test hosts with a stop/check/keep verdict (read-only; never kills)")
    tui_procs.add_argument("--json", action="store_true", help="Print the snapshot as JSON")
    setup = osiris_commands.add_parser("setup", help="Check prerequisites and install the pinned Osiris plugin through BB")
    setup.add_argument("--yes", action="store_true", help="Install without asking (never replaces a path: dev install)")
    setup.add_argument("--dry-run", action="store_true", help="Print the plan; change nothing")
    setup.add_argument("--switch-to-release", action="store_true", help="Replace a path: dev install with the pinned release")
    upgrade = osiris_commands.add_parser("update", help="Move the Osiris plugin to the pinned release or a local build")
    upgrade.add_argument("--version", help="Install this release instead of the pinned one")
    source = upgrade.add_mutually_exclusive_group()
    source.add_argument("--from", dest="from_dir", help="Gate a build directory on a copy, then install it")
    source.add_argument("--from-latest-staged", action="store_true", help="Same, for the newest usable staged install-* build")
    upgrade.add_argument("--switch-to-release", action="store_true", help="Replace a path: dev install with the pinned release")
    upgrade.add_argument("--yes", action="store_true", help="Install without asking")
    upgrade = commands.add_parser("update", help="Update bff itself to the latest verified release")
    upgrade.add_argument("--check", action="store_true", help="Only report the latest release; change nothing")
    upgrade.add_argument("--version", dest="target", metavar="X.Y.Z", help="Install this release instead of the latest")
    upgrade.add_argument("--require-attestation", action="store_true", help="Refuse to update unless gh verifies provenance")
    upgrade.add_argument("--yes", action="store_true", help="Update without prompting")
    back = commands.add_parser("rollback", help="Switch bff and the Osiris plugin back to the previous release")
    which = back.add_mutually_exclusive_group()
    which.add_argument("--self", dest="self_only", action="store_true", help="Roll back bff only")
    which.add_argument("--plugin", action="store_true", help="Roll back the Osiris plugin only")
    back.add_argument("--yes", action="store_true", help="Roll back without prompting")
    observer.add_argument("--no-update-check", action="store_true", help="Skip the once-a-day update notice for this run")
    config = commands.add_parser(
        "config", description="Settings: update.check (daily update notice, default on); update.auto (install verified "
        "updates without asking, default off, needs gh installed); factory.enabled (the Factory views, default off); glass.url "
        "(loopback link for bff glass, default unset); mode (full or harness, default full: with harness, bff start runs "
        "the harness check and opens nothing). Change one with: bff config set <name> <value>",
        help="Read or change bff settings: update.check (daily update notice, default on) and "
        "update.auto (install verified updates without asking, default off; needs gh installed), factory.enabled (Factory views, default off) "
        "and glass.url (loopback link for bff glass), and mode (full or harness)")
    config_actions = config.add_subparsers(dest="action", required=True)
    config_actions.add_parser("list", help="Print every setting")
    config_get = config_actions.add_parser("get", help="Print one setting")
    config_get.add_argument("key")
    config_set = config_actions.add_parser("set", help="Change one setting")
    config_set.add_argument("key")
    config_set.add_argument("value")
    args = parser.parse_args(argv)
    canary_printed = False
    try:
        if args.command == "guard":
            from . import guard
            return guard.main()
        if args.command == "harness":
            return harness.run(args)
        if args.command == "start":
            if not args.print_plan and state.harness_mode(active_state_path()):
                return harness.start()
            from .launch import start
            return start(args)
        if args.command == "glass":
            from . import glass
            return glass.show(args.print, Path(args.repo or Path.cwd()).resolve(), glass.configured_url())
        if args.command == "herdr":
            try:
                from .herdr import capture
            except ImportError as exc:
                raise ValueError("Provider capture unavailable: " + str(exc))
            return capture(args)
        if args.command == "doctor":
            if args.json:
                print(json.dumps(doctor(), indent=2))
                return 0
            from .doctor import run_doctor
            return run_doctor(assume_yes=args.yes, upgrade=not args.no_upgrade, offline=args.offline)
        if args.command in ("update", "rollback"):
            return self_update(args)
        if args.command == "config":
            return run_config(args)
        if args.command == "gates":
            from .gates_cli import run as run_gates
            return run_gates(args)
        if args.command == "status":
            from .status import collect, render, repo_list
            repos = repo_list() if args.all else [Path(r).resolve() for r in (args.repo or [])] or [Path.cwd().resolve()]
            report = collect(repos)
            print(json.dumps(report) if args.json else render(report), end="" if not args.json else "\n")
            return 0
        if args.command == "osiris" and args.osiris_command == "factory" and not state.factory_enabled(active_state_path()):
            raise ValueError(FACTORY_OFF)
        if args.command == "osiris" and args.osiris_command in ("factory", "worktrees", "prune", "procs"):
            from .osiris_tui import run_tui
            return run_tui(args.osiris_command, args)
        if args.command == "osiris":
            if args.osiris_command == "setup":
                return osiris.setup(args.yes, args.dry_run, args.switch_to_release)
            if args.osiris_command == "update":
                return osiris.update(args.version, args.from_dir, args.from_latest_staged, args.switch_to_release, args.yes)
            if args.install:
                if args.print_url:
                    raise ValueError("Choose --install or the read-only --print-url")
                print("bff osiris --install is renamed: use bff osiris setup", file=sys.stderr)
                return osiris.setup()
            if not args.print_url and not args.no_update_check:
                from .update_notice import daily_notice
                daily_notice(current=__version__, state_file=active_state_path(), stdin=sys.stdin, out=sys.stdout)
            return launch_osiris(args.url, args.print_url)
        repo = repo_root(args.repo)
        if args.command == "init":
            print(json.dumps(init_repo(repo, Path(__file__).resolve().parents[1] / "templates" / "repo"), indent=2))
            print("Next: edit hygiene.md, run bff check, then bd init", file=sys.stderr)
            return 0
        profile, paths = load_profile(repo)
        if args.command == "hydrate":
            selected = None
            if args.ws:
                board = paths["board"].read_text(encoding="utf-8")
                selected = [(heading, body) for heading, body in blocks(board)
                            if heading == "### " + args.ws or heading.startswith("### " + args.ws + " — ")]
                if len(selected) != 1:
                    raise ValueError("Select exactly one existing canonical --ws")
            payload = [(str(paths[key].relative_to(repo)), paths[key].read_text(encoding="utf-8"))
                       for key in ("router", "seed", "hot_state")]
            if selected:
                payload.append(("selected " + args.ws, "".join(heading + body for heading, body in selected)))
            for name, content in payload:
                print("--- " + name + " ---\n" + content.rstrip() + "\n")
            return 0
        texts, workstreams, errors = inspect_spine(paths)
        print("Threads read: " + str(len(workstreams)))
        canary_printed = True
        for error in errors:
            print("ERROR: " + error)
        print("Limits: code-header and migration checking are not implemented; hooks/CI are not installed by BFF.")
        if args.tier and not args.run:
            raise ValueError("--tier needs --run")
        results = run_checks(profile, repo, args.tier) if args.run and not errors else []
        configured = bool(profile["checks"])
        if args.run:
            print("Tier: " + (args.tier or "all"))
        if args.run and not errors and not results and configured:
            print("No checks ran: none are marked tier quick (nothing was checked, this is not a pass).")
        print(json.dumps({"spine": "fail" if errors else "pass", "checks": results,
                          "execution": ("blocked-by-spine-errors" if args.run and errors else
                                        "ran" if results else "no-quick-checks" if args.run and configured else
                                        "no-checks-configured" if args.run else "not-requested")}, indent=2))
        return 1 if errors or any(result["status"] != "pass" for result in results) else 0
    except (ValueError, OSError, KeyError, TypeError, UnicodeError, trusted_bin.TimeoutExpired, http.client.HTTPException) as exc:
        if args.command == "check" and not canary_printed:
            print("Threads read: unavailable (validation did not complete)")
        print("bff: " + str(exc), file=sys.stderr)
        return 2
