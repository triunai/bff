import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import winskip  # noqa: E402
from bff import __version__, cli, paths
from bff.project import PROFILE, init_repo, load_profile, repo_root

spec = importlib.util.spec_from_file_location("bff_installer", SDK / "install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


def tree(root):
    # The interpreter may write __pycache__ beside an installed release the first time its launcher
    # runs (some Pythons do, some redirect the cache). Bytecode is not release content, and the
    # installer's own inventory skips it, so a before/after comparison must too.
    return {str(path.relative_to(root)): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file() and not path.is_symlink() and "__pycache__" not in path.parts}


class Scratch(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="bff tests ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.repo = self.root / "git repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.prefix = self.root / "prefix with spaces"
        self.source = self.root / "release source"
        self.source.mkdir()
        for name in ("bff", "templates"):
            shutil.copytree(str(SDK / name), str(self.source / name), ignore=shutil.ignore_patterns("__pycache__"))
        (self.source / "README.md").write_text("BFF scratch release\n", encoding="utf-8")

    def command(self, args):
        stdout, stderr = io.StringIO(), io.StringIO()
        # hermetic: the osiris update notice must never reach the network or the real home
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr), \
                mock.patch.dict(os.environ, {"BFF_NO_UPDATE_CHECK": "1"}):
            code = cli.main(args)
        return code, stdout.getvalue(), stderr.getvalue()

    def init(self):
        return init_repo(self.repo, self.source / "templates" / "repo")

    def write_profile(self, **changes):
        path = self.repo / ".bff.json"
        profile = json.loads(path.read_text(encoding="utf-8"))
        profile.update(changes)
        path.write_text(json.dumps(profile), encoding="utf-8")


class InstallationTests(Scratch):
    @winskip.posix_only('builds bin/bff as a symlink; Windows activates bin/bff.cmd, pinned by test_windows_install and the real-Windows smoke')
    def test_install_reinstall_disable_activate(self):
        first = installer.install(self.prefix, source=self.source)
        before = tree(self.prefix)
        second = installer.install(self.prefix, source=self.source)
        self.assertEqual(first["release"], second["release"])
        self.assertEqual(before, tree(self.prefix))
        command = self.prefix / "bin" / "bff"
        run = subprocess.run([str(command), "--version"], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "bff " + __version__)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(installer.main(["--prefix", str(self.prefix), "--disable"]), 0)
        self.assertFalse(command.exists())
        release = Path(str(paths.releases_dir(prefix=self.prefix))) / first["release"]
        installer.activate(release, self.prefix)
        self.assertTrue(command.is_symlink())
        self.assertEqual(before, tree(self.prefix))

    @winskip.posix_only('builds bin/bff as a symlink; Windows activates bin/bff.cmd, pinned by test_windows_install and the real-Windows smoke')
    def test_collision_has_no_writes(self):
        (self.prefix / "bin").mkdir(parents=True)
        (self.prefix / "bin" / "bff").write_text("unrelated", encoding="utf-8")
        before = tree(self.prefix)
        with self.assertRaisesRegex(ValueError, "unrelated"):
            installer.install(self.prefix, source=self.source)
        self.assertEqual(before, tree(self.prefix))
        self.assertFalse((self.prefix / "share").exists())

    @winskip.posix_only('builds bin/bff as a symlink; Windows activates bin/bff.cmd, pinned by test_windows_install and the real-Windows smoke')
    def test_unrelated_symlink_and_directory_collision(self):
        (self.prefix / "bin").mkdir(parents=True)
        command = self.prefix / "bin" / "bff"
        command.symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            installer.install(self.prefix, source=self.source)
        command.unlink()
        (self.prefix / "share").symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, "directory collision"):
            installer.install(self.prefix, source=self.source)

    def test_tamper_reinstall_and_activation_refused(self):
        result = installer.install(self.prefix, source=self.source)
        release = Path(str(paths.releases_dir(prefix=self.prefix))) / result["release"]
        target = release / "bff" / "cli.py"
        target.write_text(target.read_text(encoding="utf-8") + "\n# mutation\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "integrity"):
            installer.install(self.prefix, source=self.source)
        with self.assertRaisesRegex(ValueError, "integrity"):
            installer.activate(release, self.prefix)

    @winskip.posix_only('creates a symlink inside a release; a normal Windows account cannot')
    def test_complete_inventory_rejects_extra_missing_and_links(self):
        result = installer.install(self.prefix, source=self.source)
        release = Path(str(paths.releases_dir(prefix=self.prefix))) / result["release"]
        extra = release / "unmanifested.txt"
        extra.write_text("unexpected", encoding="utf-8")
        with self.assertRaises(ValueError):
            installer.activate(release, self.prefix)
        extra.unlink()
        target = release / "bff" / "cli.py"
        original = target.read_bytes()
        target.unlink()
        with self.assertRaises(ValueError):
            installer.activate(release, self.prefix)
        copy = self.root / "copied cli"
        copy.write_bytes(original)
        target.symlink_to(copy)
        with self.assertRaisesRegex(ValueError, "Non-regular"):
            installer.activate(release, self.prefix)

    @winskip.posix_only('builds bin/bff as a symlink; Windows activates bin/bff.cmd, pinned by test_windows_install and the real-Windows smoke')
    def test_python_interpreter_with_spaces(self):
        interpreter = self.root / "python interpreter with spaces"
        import shlex
        interpreter.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable) + ' "$@"\n', encoding="utf-8")
        interpreter.chmod(0o755)
        installer.install(self.prefix, source=self.source, interpreter=interpreter)
        result = subprocess.run([str(self.prefix / "bin" / "bff"), "--version"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "bff " + __version__)

    def test_source_allowlist_and_no_symlink_vendoring(self):
        for name in ("LICENSE", "PROVENANCE.md", "install.sh"):
            (self.source / name).write_text(name, encoding="utf-8")
        (self.source / "docs").mkdir()
        (self.source / "docs" / "portable.md").write_text("portable docs", encoding="utf-8")
        (self.source / "private.txt").write_text("exclude", encoding="utf-8")
        result = installer.install(self.prefix, source=self.source)
        release = Path(str(paths.releases_dir(prefix=self.prefix))) / result["release"]
        self.assertFalse((release / "private.txt").exists())
        self.assertTrue((release / "LICENSE").is_file())
        self.assertTrue((release / "docs" / "portable.md").is_file())
        (self.source / "templates" / "escaped").symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Symlink"):
            installer.install(self.prefix, source=self.source)

    @winskip.posix_only('compares the bin/bff symlink target; Windows activates bin/bff.cmd, pinned by test_windows_install')
    def test_new_release_preserves_old_and_rollback(self):
        first = installer.install(self.prefix, source=self.source)
        (self.source / "README.md").write_text("new README", encoding="utf-8")
        second = installer.install(self.prefix, source=self.source)
        self.assertNotEqual(first["release"], second["release"])
        releases = Path(str(paths.releases_dir(prefix=self.prefix)))
        self.assertTrue((releases / first["release"]).exists())
        installer.activate(releases / first["release"], self.prefix)
        self.assertEqual((self.prefix / "bin" / "bff").resolve(), (releases / first["release"] / "bin" / "bff").resolve())

    def test_archive_manifest_tamper_extra_and_traversal_refusal(self):
        shutil.copy2(str(SDK / "install.py"), str(self.source / "install.py"))
        manifest = {"version": installer.__version__, "files": installer.inventory(self.source)}
        path = self.source / "release-manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        installer.verify_source_manifest(self.source)
        (self.source / "README.md").write_text("tamper", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "integrity"):
            installer.install(self.prefix, source=self.source)
        self.assertFalse(self.prefix.exists())
        (self.source / "README.md").write_text("BFF scratch release\n", encoding="utf-8")
        (self.source / "unexpected.txt").write_text("extra", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "integrity"):
            installer.verify_source_manifest(self.source)
        (self.source / "unexpected.txt").unlink()
        manifest["files"]["../escape"] = "0" * 64
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid"):
            installer.verify_source_manifest(self.source)

    def make_plugin(self):
        plugin = self.source / "plugins" / "osiris"
        (plugin / "node_modules" / "dep").mkdir(parents=True)
        (plugin / "package.json").write_text('{"version": "0.3.0"}', encoding="utf-8")
        (plugin / "server.ts").write_text("export default {};\n", encoding="utf-8")
        (plugin / "node_modules" / "dep" / "index.js").write_text("module.exports = 1;\n", encoding="utf-8")
        (plugin / "node_modules" / "dep" / "LICENSE").write_text("MIT\n", encoding="utf-8")
        (self.source / "compat.json").write_text((SDK / "compat.json").read_text(encoding="utf-8"), encoding="utf-8")
        return plugin

    def test_release_bundles_the_plugin_with_its_vendored_dependencies(self):
        self.make_plugin()
        result = installer.install(self.prefix, source=self.source)
        release = Path(str(paths.releases_dir(prefix=self.prefix))) / result["release"]
        manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
        bundled = sorted(name for name in manifest["files"] if name.startswith("plugins/"))
        self.assertEqual(bundled, ["plugins/osiris/node_modules/dep/LICENSE", "plugins/osiris/node_modules/dep/index.js",
                                   "plugins/osiris/package.json", "plugins/osiris/server.ts"])
        self.assertTrue((release / "plugins" / "osiris" / "node_modules" / "dep" / "index.js").is_file())
        self.assertTrue((release / "bff" / "osiris.py").is_file())
        installer.verify_release(release)
        (release / "plugins" / "osiris" / "server.ts").write_text("tampered", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "integrity"):
            installer.verify_release(release)

    def test_release_refuses_unreviewed_plugin_files(self):
        plugin = self.make_plugin()
        for name in ("dist/app.js.map", "setup.py", "node_modules/dep/native.node"):
            (plugin / name).parent.mkdir(parents=True, exist_ok=True)
            (plugin / name).write_text("x", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unreviewed plugin file"):
                installer.install(self.prefix, source=self.source)
            (plugin / name).unlink()
        (plugin / "package.json").unlink()
        with self.assertRaisesRegex(ValueError, "no package.json"):
            installer.install(self.prefix, source=self.source)
        self.assertFalse(self.prefix.exists())


class ProjectTests(Scratch):
    def test_init_repeat_preserves_edited_router(self):
        self.assertEqual(self.init()["status"], "initialized")
        router = self.repo / "hygiene.md"
        router.write_text(router.read_text(encoding="utf-8") + "\nProject addition\n", encoding="utf-8")
        before = tree(self.repo)
        self.assertEqual(self.init()["status"], "already-initialized")
        self.assertEqual(before, tree(self.repo))
        self.assertEqual(json.loads((self.repo / ".bff.json").read_text(encoding="utf-8")), PROFILE)

    def test_init_collision_preflight_no_writes(self):
        for name in ("hygiene.md", "docs/workstreams.md", ".bff.json", ".agents/skills/bff-hydrate/SKILL.md"):
            with self.subTest(name=name):
                target = self.repo / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("existing", encoding="utf-8")
                before = tree(self.repo)
                with self.assertRaises((ValueError, json.JSONDecodeError)):
                    self.init()
                self.assertEqual(before, tree(self.repo))
                target.unlink()

    def test_partial_init_is_refused(self):
        self.init()
        (self.repo / "docs" / "decisions.md").unlink()
        before = tree(self.repo)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.init()
        self.assertEqual(before, tree(self.repo))

    def test_init_rolls_back_midwrite_failure(self):
        before = tree(self.repo)
        original = os.link
        calls = []
        def fail(source, target):
            calls.append(target)
            if len(calls) == 3:
                raise OSError("injected")
            return original(source, target)
        with mock.patch("bff.project.os.link", side_effect=fail):
            with self.assertRaisesRegex(OSError, "injected"):
                self.init()
        self.assertEqual(before, tree(self.repo))
        self.assertFalse((self.repo / "docs").exists())
        self.assertFalse((self.repo / ".agents").exists())

    def test_check_fresh_spine_and_hydrate_are_read_only(self):
        self.init()
        before = tree(self.repo)
        code, stdout, stderr = self.command(["check", "--repo", str(self.repo)])
        self.assertEqual(code, 0, stderr + stdout)
        self.assertIn("Threads read: 1", stdout)
        self.assertIn('"execution": "not-requested"', stdout)
        code, stdout, stderr = self.command(["hydrate", "--repo", str(self.repo), "--ws", "WS-01"])
        self.assertEqual(code, 0, stderr)
        self.assertIn("selected WS-01", stdout)
        self.assertIn("hygiene.md", stdout)
        self.assertEqual(before, tree(self.repo))

    def test_checker_teeth_real_bad_mutations(self):
        self.init()
        board = self.repo / "docs" / "workstreams.md"
        original = board.read_text(encoding="utf-8")
        mutations = (("empty", "# Empty\n", "no canonical"),
                     ("duplicate", original + original, "Duplicate workstream"),
                     ("malformed", original.replace("### WS-01", "### WS-1"), "Malformed"),
                     ("wrong-first-line", original.replace("WS: WS-01", "Owner: somebody\nWS: WS-01"), "First body"),
                     ("bad-reference", original + "\nDepends: WS-99\n", "Unresolved"),
                     ("malformed-reference", original + "\nDepends: WS-1\n", "Malformed"))
        for name, content, message in mutations:
            with self.subTest(name=name):
                board.write_text(content, encoding="utf-8")
                code, stdout, stderr = self.command(["check", "--repo", str(self.repo)])
                self.assertEqual(code, 1, stderr)
                self.assertIn(message, stdout)
                self.assertIn("Threads read:", stdout)
        board.write_text(original, encoding="utf-8")
        self.assertEqual(self.command(["check", "--repo", str(self.repo)])[0], 0)

    def test_duplicate_decision_backlog_journal_ids(self):
        self.init()
        for filename, heading in (("decisions.md", "D-001"), ("state-backlog.md", "#001"),
                                  ("project-log.md", "2026-10-05#1")):
            path = self.repo / "docs" / filename
            original = path.read_text(encoding="utf-8")
            if filename == "project-log.md":
                path.write_text(original + original, encoding="utf-8")
            else:
                path.write_text("### " + heading + " — one\nWS: WS-01\n\n### " + heading + " — two\nWS: WS-01\n", encoding="utf-8")
            code, stdout, stderr = self.command(["check", "--repo", str(self.repo)])
            self.assertEqual(code, 1, stderr)
            self.assertIn("Duplicate", stdout)
            path.write_text(original, encoding="utf-8")

    def test_first_bodyline_and_done_journal_claim(self):
        self.init()
        journal = self.repo / "docs" / "project-log.md"
        journal.write_text("### 2026-10-05#1 — bad\nOwner: somebody\nWS: WS-01\n", encoding="utf-8")
        board = self.repo / "docs" / "workstreams.md"
        board.write_text(board.read_text(encoding="utf-8").replace("Status: 🟢 ACTIVE", "Status: DONE"), encoding="utf-8")
        code, stdout, _ = self.command(["check", "--repo", str(self.repo)])
        self.assertEqual(code, 1)
        self.assertIn("First body line", stdout)
        self.assertIn("lacks journal claim", stdout)
        journal.write_text("### 2026-10-05#1 — done\nWS: WS-01\nDone.\n", encoding="utf-8")
        self.assertEqual(self.command(["check", "--repo", str(self.repo)])[0], 0)

    def test_paths_and_symlink_escape_are_refused_with_canary(self):
        self.init()
        self.write_profile(router="../outside.md")
        code, stdout, _ = self.command(["check", "--repo", str(self.repo)])
        self.assertEqual(code, 2)
        self.assertIn("Threads read:", stdout)
        self.write_profile(router="hygiene.md")
        router = self.repo / "hygiene.md"
        router.unlink()
        external = self.root / "outside.md"
        external.write_text("outside", encoding="utf-8")
        router.symlink_to(external)
        self.assertEqual(self.command(["check", "--repo", str(self.repo)])[0], 2)
        self.assertEqual(self.command(["hydrate", "--repo", str(self.repo)])[0], 2)

    def test_named_argv_only_on_explicit_run_and_result_statuses(self):
        self.init()
        marker = self.repo / "argv result.txt"
        checks = {"argv": [sys.executable, "-c", "import pathlib,sys;pathlib.Path(sys.argv[1]).write_text(sys.argv[2], encoding='utf-8')", str(marker), "literal $(touch injected)"],
                  "failure": [sys.executable, "-c", "raise SystemExit(7)"],
                  "missing": ["bff-test-missing-executable-4f887"]}
        self.write_profile(checks=checks)
        self.assertEqual(self.command(["check", "--repo", str(self.repo)])[0], 0)
        self.assertFalse(marker.exists())
        code, stdout, _ = self.command(["check", "--repo", str(self.repo), "--run"])
        self.assertEqual(code, 1)
        self.assertTrue(marker.exists(), stdout)  # the output names the status that explains a missing marker
        self.assertEqual(marker.read_text(encoding="utf-8"), "literal $(touch injected)")
        self.assertFalse((self.repo / "injected").exists())
        self.assertIn('"status": "nonzero"', stdout)
        self.assertIn('"status": "missing-executable"', stdout)
        denied = self.repo / "not executable"
        denied.write_text("not executable", encoding="utf-8")
        self.write_profile(checks={"denied": [str(denied)]})
        code, stdout, _ = self.command(["check", "--repo", str(self.repo), "--run"])
        self.assertEqual(code, 1)
        self.assertIn('"status": "tool-error"', stdout)

    def test_check_tiers(self):
        self.init()
        py = sys.executable
        mk = lambda name: [py, "-c", "import pathlib;pathlib.Path(%r).write_text('x')" % str(self.repo / name)]
        self.write_profile(checks={"fast": {"argv": mk("fast.txt"), "tier": "quick"}, "slow": mk("slow.txt"), "explicit": {"argv": mk("explicit.txt"), "tier": "full"}})
        code, stdout, _ = self.command(["check", "--repo", str(self.repo), "--run", "--tier", "quick"])
        self.assertEqual(code, 0, stdout)
        self.assertIn("Tier: quick", stdout)
        self.assertTrue((self.repo / "fast.txt").exists())
        self.assertFalse((self.repo / "slow.txt").exists() or (self.repo / "explicit.txt").exists())
        code, stdout, _ = self.command(["check", "--repo", str(self.repo), "--run"])
        self.assertEqual(code, 0, stdout)
        self.assertIn("Tier: all", stdout)
        self.assertTrue((self.repo / "slow.txt").exists() and (self.repo / "explicit.txt").exists())
        self.assertEqual(self.command(["check", "--repo", str(self.repo), "--tier", "quick"])[0], 2)

    def test_tier_quick_with_no_quick_checks_says_nothing_ran(self):
        self.init()
        self.write_profile(checks={"slow": [sys.executable, "-c", "raise SystemExit(1)"]})
        code, stdout, _ = self.command(["check", "--repo", str(self.repo), "--run", "--tier", "quick"])
        self.assertEqual(code, 0)
        self.assertIn("No checks ran", stdout)
        self.assertIn("no-quick-checks", stdout)
        self.assertNotIn('"status": "pass"', stdout)

    def test_bad_check_tier_is_rejected(self):
        self.init()
        for bad in ({"argv": ["x"], "tier": "fast"}, {"argv": ["x"], "tier": 1}, {"tier": "quick"}, {"argv": ["x"], "extra": 1}):
            self.write_profile(checks={"c": bad})
            code, _, stderr = self.command(["check", "--repo", str(self.repo)])
            self.assertEqual(code, 2, bad)
            self.assertIn("Invalid", stderr)

    def test_default_root_current_git_and_subdir(self):
        sub = self.repo / "nested"
        sub.mkdir()
        self.assertEqual(repo_root(sub), self.repo.resolve())
        with mock.patch("bff.project.Path.cwd", return_value=sub):
            self.assertEqual(repo_root(), self.repo.resolve())

    def test_doctor_does_not_execute_or_read_configs(self):
        with mock.patch("bff.cli.trusted_bin.which", return_value="/mock/available"), mock.patch("subprocess.run") as run:
            code, stdout, _ = self.command(["doctor", "--json"])
            self.assertEqual(code, 0)
            self.assertIn('"integration": "unverified"', stdout)
            run.assert_not_called()

    def test_osiris_print_only_and_unreachable(self):
        running = {"present": True, "enabled": True, "status": "running", "kind": "git", "stale_bundled": False,
                   "version": "0.3.0", "display": "git:example"}
        with mock.patch("bff.cli.http.client.HTTPConnection") as connection, mock.patch("bff.cli.webbrowser.open") as browser, \
                mock.patch("bff.cli.trusted_bin.which", return_value="/fake/bb"), \
                mock.patch("bff.osiris.plugin_status", return_value=running):
            code, stdout, _ = self.command(["osiris", "--print-url"])
            self.assertEqual(code, 0)
            self.assertEqual(stdout.strip(), cli.OSIRIS_URL)
            connection.assert_not_called()
            browser.assert_not_called()
            connection.return_value.request.side_effect = ConnectionRefusedError("unreachable")
            self.assertEqual(self.command(["osiris"])[0], 2)
            browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
