import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK))
from bff import cli, harness, state  # noqa: E402
from bff.project import PROFILE, load_profile  # noqa: E402

AGENT = "\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n"


class Repo(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="bff harness ")
        self.addCleanup(self.temporary.cleanup)
        self.repo = Path(self.temporary.name).resolve() / "git repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.state_file = Path(self.temporary.name) / "state.json"

    def command(self, args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr), \
                mock.patch.dict(os.environ, {"BFF_NO_UPDATE_CHECK": "1"}), \
                mock.patch("bff.cli.active_state_path", return_value=self.state_file):
            code = cli.main(args)
        return code, stdout.getvalue(), stderr.getvalue()

    def tree(self):
        return {str(path.relative_to(self.repo)): path.read_bytes() for path in self.repo.rglob("*")
                if path.is_file() and ".git" not in path.relative_to(self.repo).parts}

    def paths(self):
        return load_profile(self.repo)[1]

    def decisions(self, text):
        path = self.repo / "docs" / "decisions.md"
        path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


class Latch(Repo):
    def test_a_fresh_repo_gets_the_spine_the_harness_files_and_a_passing_check(self):
        result = harness.latch(self.repo)
        self.assertEqual((result["status"], result["profile"], result["kept"]), ("latched", "written", []))
        for name in ("AGENTS.md", "hygiene.md", ".bff.json", "docs/adr/_template.md", "docs/branch-ledger.md",
                     "docs/failure-modes.md", "docs/ai/briefs/README.md", "docs/ai/lanes/README.md", "docs/decisions.md"):
            self.assertIn(name, result["written"])
            self.assertTrue((self.repo / name).is_file(), name)
        self.assertEqual(json.loads((self.repo / ".bff.json").read_text(encoding="utf-8")), PROFILE)
        report = harness.check(self.repo)
        self.assertEqual(report["errors"], [])
        self.assertGreater(report["threads"], 0)  # the check read something: an empty board would pass nothing

    def test_a_second_run_writes_nothing(self):
        harness.latch(self.repo)
        before = self.tree()
        result = harness.latch(self.repo)
        self.assertEqual((result["status"], result["written"]), ("already-latched", []))
        self.assertEqual(self.tree(), before)

    def test_an_existing_file_is_kept_byte_for_byte(self):
        (self.repo / "AGENTS.md").write_bytes(b"mine\r\n")
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "decisions.md").write_bytes(b"old decisions\n")
        result = harness.latch(self.repo)
        self.assertEqual((self.repo / "AGENTS.md").read_bytes(), b"mine\r\n")
        self.assertEqual((self.repo / "docs" / "decisions.md").read_bytes(), b"old decisions\n")
        self.assertIn("AGENTS.md", result["kept"])
        self.assertIn("docs/decisions.md", result["kept"])
        self.assertNotIn("AGENTS.md", result["written"])

    def test_an_existing_profile_is_trusted_and_its_spine_is_never_written(self):
        profile = dict(PROFILE, spine={key: "notes/" + Path(value).name for key, value in PROFILE["spine"].items()})
        (self.repo / ".bff.json").write_text(json.dumps(profile), encoding="utf-8")
        result = harness.latch(self.repo)
        self.assertEqual(result["profile"], "kept")
        self.assertEqual(json.loads((self.repo / ".bff.json").read_text(encoding="utf-8")), profile)
        for name in list(PROFILE["spine"].values()) + [PROFILE["router"]]:
            self.assertFalse((self.repo / name).exists(), name)
        # the ADR template follows the bound decisions file, where the check looks for ADRs
        self.assertIn("notes/adr/_template.md", result["written"])
        self.assertFalse((self.repo / "docs" / "adr").exists())

    def test_a_symlinked_target_is_refused_and_nothing_is_written(self):
        outside = Path(self.temporary.name) / "outside"
        outside.mkdir()
        try:
            os.symlink(str(outside), str(self.repo / "docs"))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ValueError):
            harness.latch(self.repo)
        self.assertEqual(self.tree(), {})
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_directory_where_a_file_belongs_is_refused_before_anything_is_written(self):
        (self.repo / "AGENTS.md").mkdir()
        with self.assertRaises(ValueError):
            harness.latch(self.repo)
        self.assertEqual(self.tree(), {})

    def test_bff_init_is_unchanged_by_the_harness_templates(self):
        from bff.project import init_repo
        written = init_repo(self.repo, SDK / "templates" / "repo")["written"]
        self.assertNotIn("AGENTS.md", written)
        self.assertFalse((self.repo / "docs" / "adr").exists())


class AdrCheck(Repo):
    def setUp(self):
        super().setUp()
        harness.latch(self.repo)

    def adr(self, name):
        (self.repo / "docs" / "adr" / name).write_text("# " + name + "\n", encoding="utf-8")

    def test_an_adr_no_decision_names_is_a_finding(self):
        self.adr("ADR-001-storage.md")
        report = harness.check(self.repo)
        self.assertEqual(report["adrs"], 1)
        self.assertTrue(any("ADR-001 is not named" in error for error in report["errors"]), report["errors"])

    def test_a_linked_adr_is_clean_and_the_template_is_not_counted(self):
        self.adr("ADR-001-storage.md")
        self.decisions("\n### D-002 — Storage\nWS: WS-01\nSettled.\nPromote: yes (ADR-001)\n")
        report = harness.check(self.repo)
        self.assertEqual((report["adrs"], report["errors"]), (1, []))

    def test_promote_yes_without_an_adr_and_with_a_missing_adr_are_findings(self):
        self.decisions("\n### D-002 — Bare\nWS: WS-01\nPromote: yes\n\n### D-003 — Missing\nWS: WS-01\nPromote: yes (ADR-009)\n")
        errors = harness.check(self.repo)["errors"]
        self.assertTrue(any(error.startswith("D-002 says Promote: yes but names no ADR") for error in errors), errors)
        self.assertTrue(any(error.startswith("D-003 promotes to ADR-009") for error in errors), errors)

    def test_promote_no_is_not_a_finding(self):
        self.decisions("\n### D-002 — Small\nWS: WS-01\nPromote: no\n")
        self.assertEqual(harness.check(self.repo)["errors"], [])

    def test_a_long_hot_state_warns_and_does_not_fail(self):
        path = self.repo / "docs" / "hot-state.md"
        path.write_text(path.read_text(encoding="utf-8") + "line\n" * 60, encoding="utf-8")
        report = harness.check(self.repo)
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(report["warnings"]), 1)
        code, out, _ = self.command(["harness", "check", "--repo", str(self.repo)])
        self.assertEqual(code, 0)
        self.assertIn("WARN: hot state is", out)
        self.assertIn("harness: pass", out)

    def test_the_cli_exits_1_on_a_finding(self):
        self.adr("ADR-001-storage.md")
        code, out, _ = self.command(["harness", "check", "--repo", str(self.repo)])
        self.assertEqual(code, 1)
        self.assertIn("ERROR: ADR-001", out)
        self.assertIn("harness: fail", out)


class Refs(Repo):
    def setUp(self):
        super().setUp()
        harness.latch(self.repo)
        (self.repo / "docs" / "adr" / "ADR-001-storage.md").write_text("# ADR\n", encoding="utf-8")

    def verdict(self, message):
        return harness.refs_check(message, self.paths())

    def test_a_human_commit_is_exempt(self):
        self.assertTrue(self.verdict("fix: a thing\n\nNo trailers here.\n")["ok"])
        self.assertTrue(self.verdict("fix: a thing\n")["ok"])

    def test_an_agent_commit_without_refs_fails(self):
        result = self.verdict("fix: a thing" + AGENT)
        self.assertFalse(result["ok"])
        self.assertIn("no `Refs:` trailer", result["errors"][0])

    def test_refs_above_the_last_paragraph_does_not_count(self):
        self.assertFalse(self.verdict("fix: a thing\n\nRefs: WS-01\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n")["ok"])

    def test_ids_that_exist_resolve(self):
        message = "fix: a thing\n\nRefs: WS-01, D-001; ADR-001\nCo-Authored-By: Claude Sonnet <noreply@anthropic.com>\n"
        self.assertEqual(self.verdict(message), {"ok": True, "errors": []})

    def test_every_id_must_resolve(self):
        result = self.verdict("fix: a thing\n\nRefs: WS-01, WS-77, D-999, ADR-002, td-abc\nCo-Authored-By: Codex <codex@example.invalid>\n")
        self.assertFalse(result["ok"])
        self.assertEqual(sorted(error.rsplit(": ", 1)[1] for error in result["errors"]), ["ADR-002", "D-999", "WS-77", "td-abc"])

    def test_none_needs_a_real_reason(self):
        self.assertTrue(self.verdict("chore: bump\n\nRefs: none (dependency bump only)\nCo-Authored-By: Claude <c@example.invalid>\n")["ok"])
        self.assertFalse(self.verdict("chore: bump\n\nRefs: none (x)\nCo-Authored-By: Claude <c@example.invalid>\n")["ok"])
        self.assertFalse(self.verdict("chore: bump\n\nRefs: none\nCo-Authored-By: Claude <c@example.invalid>\n")["ok"])

    def test_merges_and_comment_lines_are_handled(self):
        self.assertTrue(self.verdict("Merge branch 'lane'" + AGENT)["ok"])
        commented = "fix: a thing\n\nRefs: WS-01\nCo-Authored-By: Claude <c@example.invalid>\n# Please enter the commit message\n#\n# On branch main\n"
        self.assertTrue(self.verdict(commented)["ok"])

    def test_the_cli_gate_exits_1_with_the_format_and_0_when_it_resolves(self):
        message = self.repo / "MSG"
        message.write_text("fix: a thing" + AGENT, encoding="utf-8")
        code, _, err = self.command(["harness", "refs", str(message), "--repo", str(self.repo)])
        self.assertEqual(code, 1)
        self.assertIn("Refs: WS-02, D-014", err)
        message.write_text("fix: a thing\n\nRefs: WS-01\nCo-Authored-By: Claude <c@example.invalid>\n", encoding="utf-8")
        self.assertEqual(self.command(["harness", "refs", str(message), "--repo", str(self.repo)])[0], 0)

    def test_an_unadopted_repo_is_an_error_not_a_pass(self):
        (self.repo / ".bff.json").unlink()
        message = self.repo / "MSG"
        message.write_text("fix: a thing" + AGENT, encoding="utf-8")
        self.assertEqual(self.command(["harness", "refs", str(message), "--repo", str(self.repo)])[0], 2)


class Cli(Repo):
    def test_init_then_kit_prints_and_writes_nothing(self):
        code, out, _ = self.command(["harness", "init", "--repo", str(self.repo)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "latched")
        before = self.tree()
        code, out, _ = self.command(["harness", "kit", "--repo", str(self.repo)])
        self.assertEqual(code, 0)
        self.assertIn("bff harness refs {1}", out)
        self.assertIn("bff guard", out)
        self.assertEqual(self.tree(), before)
        self.assertFalse((self.repo / "lefthook.yml").exists())

    def test_mode_is_full_by_default_and_refuses_unknown_values(self):
        self.assertEqual(self.command(["config", "get", "mode"])[1].strip(), "full")
        self.assertFalse(state.harness_mode(self.state_file))
        code, _, err = self.command(["config", "set", "mode", "turbo"])
        self.assertEqual(code, 2)
        self.assertIn("allowed: full, harness", err)
        self.assertEqual(self.command(["config", "set", "mode", "harness"])[0], 0)
        self.assertTrue(state.harness_mode(self.state_file))

    def test_start_in_harness_mode_runs_the_check_and_launches_nothing(self):
        harness.latch(self.repo)
        self.command(["config", "set", "mode", "harness"])
        with mock.patch("bff.launch.start", side_effect=AssertionError("launched")), \
                mock.patch("bff.harness.repo_root", return_value=self.repo):
            code, out, _ = self.command(["start"])
        self.assertEqual(code, 0)
        self.assertIn("harness: pass", out)

    def test_start_in_harness_mode_on_an_unadopted_repo_says_how_to_adopt(self):
        self.command(["config", "set", "mode", "harness"])
        with mock.patch("bff.launch.start", side_effect=AssertionError("launched")), \
                mock.patch("bff.harness.repo_root", return_value=self.repo):
            code, out, _ = self.command(["start"])
        self.assertEqual(code, 1)
        self.assertIn("bff harness init", out)

    def test_every_harness_file_is_in_the_release_inventory(self):
        listed = set(json.loads((SDK / "release-files.json").read_text(encoding="utf-8"))["files"])
        shipped = {"templates/harness/" + path.relative_to(SDK / "templates" / "harness").as_posix()
                   for path in (SDK / "templates" / "harness").rglob("*") if path.is_file()}
        self.assertTrue(shipped)  # the scan found files: an empty folder would pass for the wrong reason
        self.assertEqual(shipped - listed, set())
        self.assertIn("bff/harness.py", listed)


if __name__ == "__main__":
    unittest.main()
