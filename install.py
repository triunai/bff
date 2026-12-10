#!/usr/bin/env python3
"""Install BFF into an isolated, content-addressed namespace (Python 3.9+)."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import sys
import tempfile
import time
import uuid

# Keep startup stdlib-only: release verification precedes any packaged module import.
__version__ = "0.4.1"

SOURCE = Path(__file__).resolve().parent
RELEASE_NAME = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+-[a-f0-9]{12}")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inventory(root):
    """Inventory actual files; caches are not release inputs. Never follow links."""
    files = {}
    for directory, dirs, names in os.walk(str(root), followlinks=False):
        base = Path(directory)
        for name in list(dirs):
            path = base / name
            if path.is_symlink():
                raise ValueError("Symlink directory refused: " + str(path))
            if name == "__pycache__":
                dirs.remove(name)
        for name in names:
            path = base / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("Non-regular release input: " + str(path))
            files[path.relative_to(root).as_posix()] = digest(path.read_bytes())
    return files


def source_files(source):
    """An explicit distribution allowlist, independent of the repository tree."""
    selected = {}
    package = source / "bff"
    if package.is_symlink() or not package.is_dir():
        raise ValueError("Missing regular bff package")
    for name, value in inventory(package).items():
        if "/" in name or not name.endswith(".py"):
            raise ValueError("Unexpected package input: " + name)
        selected["bff/" + name] = value
    if not {"bff/__init__.py", "bff/__main__.py", "bff/cli.py"} <= set(selected):
        raise ValueError("Incomplete bff package")
    templates = source / "templates"
    if templates.is_symlink() or not templates.is_dir():
        raise ValueError("Missing regular templates directory")
    selected.update({"templates/" + name: value for name, value in inventory(templates).items()})
    if not any(name.startswith("templates/repo/") for name in selected):
        raise ValueError("Missing repo templates")
    for name in ("README.md", "LICENSE", "PROVENANCE.md", "ARCHITECTURE.md", "install.sh", "install.ps1", "install.py", "compat.json"):
        path = source / name
        if os.path.lexists(str(path)):
            if path.is_symlink() or not path.is_file():
                raise ValueError(name + " must be a regular file")
            selected[name] = digest(path.read_bytes())
    plugin = source / "plugins" / "osiris"
    if os.path.lexists(str(plugin)):
        if plugin.is_symlink() or not plugin.is_dir() or (source / "plugins").is_symlink():
            raise ValueError("plugins/osiris must be a regular directory")
        for name, value in inventory(plugin).items():
            if not plugin_file_allowed(name):
                raise ValueError("Unreviewed plugin file: plugins/osiris/" + name)
            selected["plugins/osiris/" + name] = value
        if "plugins/osiris/package.json" not in selected:
            raise ValueError("plugins/osiris has no package.json")
    docs = source / "docs"
    if os.path.lexists(str(docs)):
        if docs.is_symlink() or not docs.is_dir():
            raise ValueError("docs must be a regular directory")
        for name, value in inventory(docs).items():
            if "/" not in name and name.endswith(".md"):
                selected["docs/" + name] = value
    return selected


PLUGIN_SUFFIXES = {".js", ".cjs", ".mjs", ".ts", ".tsx", ".css", ".json", ".md", ".txt"}
PLUGIN_BARE_NAMES = {"LICENSE", "NOTICE"}


def plugin_file_allowed(name):
    """May `plugins/osiris/<name>` be in a release? BB rebuilds a path-installed plugin from source and ships no
    dependencies for it, so the vendored node_modules (runtime closure only) must travel; source maps are never shipped."""
    path = Path(name)
    parts = path.parts
    return (bool(parts) and not path.is_absolute() and ".." not in parts and "__pycache__" not in parts
            and not name.endswith(".map")
            and (path.suffix in PLUGIN_SUFFIXES or path.name in PLUGIN_BARE_NAMES))


def verify_source_manifest(source):
    path = source / "release-manifest.json"
    if not os.path.lexists(str(path)):
        return  # A development tree need not carry an archive manifest.
    if path.is_symlink() or not path.is_file():
        raise ValueError("Release archive manifest must be a regular file")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("version") != __version__:
        raise ValueError("Archive manifest version mismatch")
    expected = manifest.get("files")
    if not isinstance(expected, dict) or not {"install.py", "bff/__init__.py", "bff/cli.py"} <= set(expected):
        raise ValueError("Incomplete archive manifest")
    for name, checksum in expected.items():
        if (not isinstance(name, str) or not name or Path(name).is_absolute() or ".." in Path(name).parts
                or name == "release-manifest.json" or not isinstance(checksum, str)
                or not re.fullmatch(r"[a-f0-9]{64}", checksum)):
            raise ValueError("Invalid archive manifest entry")
    actual = inventory(source)
    actual.pop("release-manifest.json", None)
    if actual != expected:
        raise ValueError("Archive manifest integrity mismatch")


def release_id(manifest):
    identity = {key: manifest[key] for key in ("version", "python", "files")}
    return manifest["version"] + "-" + digest(json.dumps(identity, sort_keys=True).encode())[:12]


def _system(system=None):
    return platform.system() if system is None else system


def layout(prefix, system=None):
    """(bin dir, releases dir, command path). POSIX: <prefix>/{bin,share/bff/releases}. Windows: the prefix IS
    the data directory (matches bff/paths.py): <prefix>/{bin,releases} and the command is bin/bff.cmd."""
    prefix = Path(prefix)
    if _system(system) == "Windows":
        return prefix / "bin", prefix / "releases", prefix / "bin" / "bff.cmd"
    return prefix / "bin", prefix / "share" / "bff" / "releases", prefix / "bin" / "bff"


def default_prefix(system=None, env=None, home=None):
    env = os.environ if env is None else env
    if _system(system) == "Windows":
        base = env.get("LOCALAPPDATA")
        return Path(base) / "bff" if base else Path(home or Path.home()) / "AppData" / "Local" / "bff"
    return Path(home or Path.home()) / ".local"


WINDOWS_CODE = "import sys; sys.path.insert(0,sys.argv.pop(1)); from bff.cli import main; raise SystemExit(main())"
SHIM_OWNED = re.compile(r"REM bff-owned release=([0-9]+\.[0-9]+\.[0-9]+-[a-f0-9]{12})")


def _cmd_quote(value):
    """One cmd.exe double-quoted argument. Quotes and line breaks cannot be expressed safely: refuse them."""
    value = str(value)
    if '"' in value or "\n" in value or "\r" in value:
        raise ValueError("Path contains a character the Windows command shim cannot hold: " + repr(value))
    return '"' + value.replace("%", "%%") + '"'


def windows_launcher(interpreter, release_dir=None, release_name=None):
    """Bytes of a bff.cmd (CRLF). Inside a release (release_dir None) it locates itself with %~dp0 so the release
    stays relocatable and its digest cannot depend on its own id; the command shim in <prefix>/bin names the
    release explicitly and carries the ownership marker that activation, disable and bff update read.
    ASCII paths give a pure-ASCII file. A non-ASCII path switches the console to UTF-8 (chcp 65001) first, because
    cmd.exe would otherwise read the bytes in the OEM code page and not find the interpreter."""
    marker = "REM bff-owned release=" + release_name + "\r\n" if release_name else ""
    root = '"%~dp0.."' if release_dir is None else _cmd_quote(release_dir)
    line = _cmd_quote(interpreter) + " -c " + '"' + WINDOWS_CODE + '" ' + root + " %*\r\n"
    # A bare `& exit /b` on the line above this one handed the caller exit code 0 on real Windows (CI run 48569910111),
    # so every failing command looked successful. Own line: %ERRORLEVEL% is expanded after the interpreter has run.
    text = "@echo off\r\n" + marker + line + "exit /b %ERRORLEVEL%\r\n"
    if not text.isascii():
        text = "@echo off\r\nchcp 65001 >nul\r\n" + text[len("@echo off\r\n"):]
    return text.encode("utf-8")


def replace_with_retry(source, destination, attempts=10, delay=0.2, replace=os.replace, sleep=time.sleep):
    """os.replace that waits out a transient PermissionError. On Windows the destination can be briefly held open
    (cmd.exe keeps a running .cmd open, antivirus scans a fresh file); a short retry turns that into a success
    instead of a failed activation. The last error is raised unchanged so the message stays truthful."""
    for attempt in range(attempts):
        try:
            replace(str(source), str(destination))
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            sleep(delay * (attempt + 1))


def shim_release(text):
    """The release id a bff.cmd shim points at, or None when the file is not a bff-owned shim."""
    for line in text.splitlines()[:3]:
        found = SHIM_OWNED.fullmatch(line.strip())
        if found:
            return found.group(1)
    return None


def owned_command(link, releases, system=None):
    if _system(system) == "Windows":
        if link.is_symlink() or not link.is_file():
            return False
        try:
            return shim_release(link.read_text(encoding="utf-8", errors="replace")) is not None
        except OSError:
            return False
    if not link.is_symlink():
        return False
    target = Path(os.path.abspath(str(link.parent / os.readlink(str(link))))).resolve()
    relative = None
    try:
        relative = target.relative_to(releases.resolve())
    except ValueError:
        return False
    return (len(relative.parts) == 3 and RELEASE_NAME.fullmatch(relative.parts[0]) is not None
            and relative.parts[1:] == ("bin", "bff"))


def preflight(prefix, system=None):
    bin_dir, releases, command = layout(prefix, system)
    prefix = Path(prefix)
    for path in ([bin_dir, releases.parent, releases] if _system(system) == "Windows"
                 else [prefix / "bin", prefix / "share", prefix / "share" / "bff", releases]):
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError("Installation directory collision: " + str(path))
    if os.path.lexists(str(command)) and not owned_command(command, releases, system):
        raise ValueError("Refusing unrelated bff command: " + str(command))
    return releases, command


def verify_release(release, system=None):
    if release.is_symlink() or not release.is_dir():
        raise ValueError("Missing regular release directory")
    manifest_path = release / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("Symlink manifest refused")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1 or release_id(manifest) != release.name:
        raise ValueError("Release identity mismatch")
    expected = manifest["files"]
    if not isinstance(expected, dict) or not {"bff/cli.py", "bin/bff"} <= set(expected):
        raise ValueError("Incomplete release manifest")
    for name, checksum in expected.items():
        valid = (name in ("bin/bff", "bin/bff.cmd", "README.md", "LICENSE", "PROVENANCE.md", "ARCHITECTURE.md", "install.sh", "install.ps1", "install.py", "compat.json") or
                 (name.startswith("bff/") and "/" not in name[4:] and name.endswith(".py")) or
                 (name.startswith("docs/") and "/" not in name[5:] and name.endswith(".md")) or
                 (name.startswith("plugins/osiris/") and plugin_file_allowed(name[len("plugins/osiris/"):])) or
                 name.startswith("templates/"))
        if not valid or Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Invalid release manifest path")
        if not isinstance(checksum, str) or not re.fullmatch(r"[a-f0-9]{64}", checksum):
            raise ValueError("Invalid release checksum")
    actual = inventory(release)
    actual.pop("manifest.json", None)
    if actual != expected:
        raise ValueError("Release integrity mismatch; refusing activation")
    if _system(system) == "Windows":
        if "bin/bff.cmd" not in expected:
            raise ValueError("Release has no Windows launcher (bin/bff.cmd)")
    elif not os.access(str(release / "bin" / "bff"), os.X_OK):
        raise ValueError("Release launcher is not executable")
    return manifest


def activate(release, prefix, system=None):
    prefix = prefix.expanduser().resolve()
    release = release.parent.resolve() / release.name
    releases, command = preflight(prefix, system)
    if release.parent != releases or not RELEASE_NAME.fullmatch(release.name):
        raise ValueError("Release must belong to this BFF namespace")
    manifest = verify_release(release, system)
    command.parent.mkdir(parents=True, exist_ok=True)
    temporary = command.with_name(".bff-link-" + uuid.uuid4().hex)
    if _system(system) == "Windows":
        previous = shim_release(command.read_text(encoding="utf-8", errors="replace")) if command.is_file() else None
        try:
            temporary.write_bytes(windows_launcher(manifest["python"], release, release.name))
            replace_with_retry(temporary, command)
        finally:
            if temporary.exists():
                temporary.unlink()
    else:
        previous = os.readlink(str(command)) if command.is_symlink() else None
        try:
            temporary.symlink_to(release / "bin" / "bff")
            os.replace(str(temporary), str(command))
        finally:
            if temporary.is_symlink():
                temporary.unlink()
    available = command.parent in {Path(item).expanduser().resolve()
                                   for item in os.environ.get("PATH", "").split(os.pathsep) if item}
    return {"command": str(command), "release": release.name, "previous_target": previous,
            "path_available": available,
            "path_note": "bff is on PATH" if available else "Use the printed absolute command; bin directory is absent from PATH"}


PATH_MARKER = "# added by the bff installer"


def rc_file(shell, system, home):
    """The startup file a login of `shell` reads; unknown shells fall back to ~/.profile."""
    home = Path(home)
    name = Path(shell or "").name
    if name == "zsh":
        return home / ".zprofile"
    if name == "bash":
        return home / (".bash_profile" if system == "Darwin" else ".bashrc")
    if name == "fish":
        return home / ".config" / "fish" / "conf.d" / "bff.fish"
    return home / ".profile"


def path_line(shell, bin_dir):
    """The one line that puts `bin_dir` first on PATH, quoted for the shell."""
    if Path(shell or "").name == "fish":
        return "fish_add_path " + shlex.quote(str(bin_dir))
    escaped = re.sub(r'([\\"$`])', r"\\\1", str(bin_dir))
    return 'export PATH="' + escaped + ':$PATH"'


def _say(out, text):
    print(text, file=out)


def _answer_is_yes(line):
    # Mirrors bff/prompt.answer_is_yes (EOF "" is never consent); install.py cannot import bff before it is staged.
    return line != "" and line.strip().lower() in ("", "y", "yes")


def offer_path(bin_dir, *, env, stdin, out, home, system, yes=False, no_modify=False):
    """D7: ask ONCE to add bin to PATH. Never edits under --yes, --no-modify-path or a non-TTY."""
    shell = env.get("SHELL", "")
    rc = rc_file(shell, system, home)
    line = path_line(shell, bin_dir)
    hint = "Add this line to " + str(rc) + ": " + line
    if system == "Windows":
        return {"path_modified": False, "path_hint": "Add " + str(bin_dir) + " to your user PATH (install.ps1 does this)."}
    interactive = not yes and not no_modify and bool(getattr(stdin, "isatty", lambda: False)())
    if not interactive:
        _say(out, hint)
        return {"path_modified": False, "path_hint": hint}
    existing = rc.read_text(encoding="utf-8") if rc.is_file() else ""
    if PATH_MARKER in existing:
        return {"path_modified": False, "path_hint": "Already added to " + str(rc)}
    out.write("Add " + str(bin_dir) + " to PATH in " + str(rc) + "? [Y/n] ")
    out.flush()
    if not _answer_is_yes(stdin.readline()):
        _say(out, hint)
        return {"path_modified": False, "path_hint": hint}
    rc.parent.mkdir(parents=True, exist_ok=True)
    separator = "" if not existing or existing.endswith("\n") else "\n"
    with open(str(rc), "a", encoding="utf-8") as handle:
        handle.write(separator + PATH_MARKER + "\n" + line + "\n")
    _say(out, "Added to " + str(rc) + ". Open a new terminal to pick it up.")
    return {"path_modified": True, "path_hint": "Added to " + str(rc)}


def stage(prefix, source=SOURCE, interpreter=None, system=None):
    """Verify and stage a release without activating it. Returns (release dir, created)."""
    if sys.version_info < (3, 9):
        raise ValueError("Python 3.9+ required: install Python 3.9 or newer, then run the installer again")
    prefix = prefix.expanduser().resolve()
    verify_source_manifest(source)
    releases, command = preflight(prefix, system)
    interpreter = str(Path(interpreter or sys.executable).absolute())
    files = source_files(source)
    code = ("import sys; from pathlib import Path; "
            "sys.path.insert(0,str(Path(sys.argv.pop(1)).resolve().parents[1])); "
            "from bff.cli import main; raise SystemExit(main())")
    launcher = ("#!/bin/sh\nexec " + shlex.quote(interpreter) + " -c " + shlex.quote(code)
                + ' "$0" "$@"\n').encode()
    files["bin/bff"] = digest(launcher)
    windows = _system(system) == "Windows"
    cmd_launcher = windows_launcher(interpreter) if windows else None
    if windows:
        files["bin/bff.cmd"] = digest(cmd_launcher)
    manifest = {"schema_version": 1, "version": __version__, "python": interpreter, "files": files}
    release = releases / release_id(manifest)
    created = not os.path.lexists(str(release))
    if not created:
        if verify_release(release, system) != manifest:
            raise ValueError("Existing release differs from source")
    else:
        releases.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".bff-stage-", dir=str(releases)))
        try:
            for name, expected in files.items():
                destination = staging / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                data = (launcher if name == "bin/bff" else cmd_launcher if name == "bin/bff.cmd"
                        else (source / name).read_bytes())
                if digest(data) != expected:
                    raise ValueError("Release input changed during installation")
                destination.write_bytes(data)
            (staging / "bin" / "bff").chmod(0o755)
            (staging / "manifest.json").write_bytes((json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))
            os.rename(str(staging), str(release))
        finally:
            if staging.exists():
                shutil.rmtree(str(staging))
    return release, created


def install(prefix, source=SOURCE, interpreter=None, system=None):
    release, _ = stage(prefix, source, interpreter, system)
    return activate(release, prefix.expanduser().resolve(), system)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=default_prefix())
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--activate", metavar="RELEASE", help="Activate a preserved, verified release")
    action.add_argument("--disable", action="store_true", help="Remove the owned command; preserve releases")
    action.add_argument("--stage-only", action="store_true", help="Verify and stage the release; do not activate it")
    parser.add_argument("--yes", action="store_true", help="Never prompt; PATH is not edited, only printed")
    parser.add_argument("--no-modify-path", action="store_true", help="Never edit a shell startup file; print the PATH line")
    args = parser.parse_args(argv)
    prefix = args.prefix.expanduser().resolve()
    try:
        if args.activate:
            if not RELEASE_NAME.fullmatch(args.activate):
                raise ValueError("Invalid release name")
            result = activate(layout(prefix)[1] / args.activate, prefix)
        elif args.disable:
            releases, command = preflight(prefix)
            if not owned_command(command, releases):
                raise ValueError("No owned BFF command to disable")
            previous = (shim_release(command.read_text(encoding="utf-8", errors="replace"))
                        if _system() == "Windows" else os.readlink(str(command)))
            command.unlink()
            result = {"disabled": str(command), "preserved_target": previous}
        elif args.stage_only:
            release, created = stage(prefix)
            result = {"release": release.name, "path": str(release), "created": created}
        else:
            result = install(prefix)
        if "command" in result:
            result.update({"path_modified": False, "path_hint": ""})
        if "command" in result and not result["path_available"]:
            result.update(offer_path(Path(result["command"]).parent, env=os.environ, stdin=sys.stdin, out=sys.stderr,
                                     home=Path.home(), system=platform.system(), yes=args.yes, no_modify=args.no_modify_path))
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc), "next": "Fix the problem named in error, then run the installer again; "
                          "if it keeps failing, report it at https://github.com/triunai/bff/issues"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
