"""L1d: `bff gates scan|status|mark|wire` and `bff osiris procs` wiring. Real git repos in a temp dir; no network."""
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from bff import cli, osiris_tui, trusted_bin

HAS_GIT = trusted_bin.which("git") is not None
LEFTHOOK = "pre-push:\n  commands:\n    tests:\n      run: bff gates mark start tests ; true\n"


def run(*argv):
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


@unittest.skipUnless(HAS_GIT, "git unavailable")
class GatesCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name).resolve()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (self.repo / "lefthook.yml").write_text(LEFTHOOK, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_status_before_scan_names_the_command(self):
        code, out = run("gates", "status", "--repo", str(self.repo))
        self.assertEqual(code, 0)
        self.assertIn("bff gates scan", out)

    def test_scan_writes_manifest_and_no_write_does_not(self):
        code, out = run("gates", "scan", "--no-write", "--json", "--repo", str(self.repo))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["v"], 1)
        self.assertFalse(list(self.repo.glob(".git/bff/gates/manifest.json")))
        run("gates", "scan", "--repo", str(self.repo))
        manifest = json.loads((self.repo / ".git/bff/gates/manifest.json").read_text())
        self.assertTrue(manifest["gates"])
        self.assertNotIn("run", json.dumps(manifest))

    def test_mark_records_a_run_and_always_exits_zero(self):
        run("gates", "scan", "--repo", str(self.repo))
        gate = json.loads((self.repo / ".git/bff/gates/manifest.json").read_text())["gates"][0]["id"]
        self.assertEqual(run("gates", "mark", "start", gate, "--repo", str(self.repo))[0], 0)
        self.assertEqual(run("gates", "mark", "end", gate, "--exit", "1", "--repo", str(self.repo))[0], 0)
        code, out = run("gates", "status", "--json", "--repo", str(self.repo))
        data = json.loads(out)
        self.assertEqual(data["state"], "ok")
        self.assertEqual(data["counts"]["fail"], 1)

    def test_mark_outside_a_repo_still_exits_zero(self):
        with tempfile.TemporaryDirectory() as plain:
            self.assertEqual(run("gates", "mark", "end", "x", "--exit", "3", "--repo", plain)[0], 0)

    def test_wire_only_prints(self):
        before = (self.repo / "lefthook.yml").read_text()
        code, out = run("gates", "wire", "--print", "--repo", str(self.repo))
        self.assertEqual(code, 0)
        self.assertIn("bff gates mark", out)
        self.assertEqual(before, (self.repo / "lefthook.yml").read_text())


    def test_wire_kit_without_package_json(self):
        before = sorted(p.name for p in self.repo.iterdir())
        code, out = run("gates", "wire", "--kit", "--repo", str(self.repo))
        self.assertEqual(code, 0)
        self.assertIn("bff check --run --tier quick", out)
        self.assertIn("bff check --run --tier full", out)
        self.assertIn("pre-commit:", out)
        self.assertIn("pre-push:", out)
        self.assertIn("PreToolUse", out)
        self.assertIn("Bash|PowerShell", out)
        self.assertIn("bff guard", out)
        self.assertNotIn("fallow", out)
        self.assertEqual(before, sorted(p.name for p in self.repo.iterdir()))

    def test_wire_kit_with_package_json_adds_fallow_example(self):
        (self.repo / "package.json").write_text("{}", encoding="utf-8")
        code, out = run("gates", "wire", "--kit", "--repo", str(self.repo))
        self.assertEqual(code, 0)
        self.assertIn("npm install --save-dev fallow", out)
        self.assertIn('"--staged"', out)
        self.assertIn('"tier": "quick"', out)
        self.assertIn('"--ci"', out)
        self.assertEqual((self.repo / "package.json").read_text(encoding="utf-8"), "{}")


class ProcsArgv(unittest.TestCase):
    def test_procs_argv_is_fixed_and_has_no_repo(self):
        args = mock.Mock(json=True)
        with mock.patch.object(osiris_tui, "which", return_value="/usr/bin/node"):
            argv = osiris_tui.build_argv("procs", "/p", args)
        self.assertEqual(argv[2:], ["procs", "--once", "--json"])
        self.assertNotIn("--repo", argv)


if __name__ == "__main__":
    unittest.main()
