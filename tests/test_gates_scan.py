"""Lane L1a: bff/gates_scan.py reads lefthook, workflow, harness.json and .bff.json inputs into manifest v1, stdlib only, never storing run text."""
import collections
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from bff.gates_scan import scan

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures" / "gates"
FUGUE = Path.home() / "Repos" / "personal-work" / "fugue"


def fixture(name):
    return (FX / name).read_bytes()


class Repo:
    """A temporary git-free work tree with the given files (relative path -> bytes or str)."""

    def __init__(self, files):
        self.dir = Path(tempfile.mkdtemp(prefix="gates-scan-"))
        for rel, data in files.items():
            path = self.dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))

    def scan(self):
        return scan(self.dir)

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class FugueFixture(unittest.TestCase):
    def setUp(self):
        self.repo = Repo({"lefthook.yml": fixture("lefthook-fugue.yml"), ".github/workflows/ci.yml": fixture("ci-fugue.yml")})
        self.addCleanup(self.repo.close)
        self.manifest = self.repo.scan()
        self.gates = {g["id"]: g for g in self.manifest["gates"]}

    def test_counts_per_hook_and_ci_jobs(self):
        counts = collections.Counter(g["hook"] for g in self.manifest["gates"] if g["source"] == "lefthook")
        self.assertEqual(counts, {"pre-commit": 4, "commit-msg": 4, "pre-push": 7})
        self.assertEqual(sum(1 for g in self.manifest["gates"] if g["source"] == "ci"), 4)

    def test_stage_rules(self):
        self.assertEqual(self.gates["lefthook:pre-push:stack-check"]["stage"], "testing")
        self.assertEqual(self.gates["lefthook:pre-push:ledger-check"]["stage"], "ship")
        self.assertEqual(self.gates["lefthook:pre-push:codex-gate"]["stage"], "review")
        self.assertEqual(self.gates["lefthook:pre-commit:secrets-scan"]["stage"], "harness")
        # test-integrity matches the testing regex, but pre-commit always gives harness (rule 3 before rule 4)
        self.assertEqual(self.gates["lefthook:pre-commit:test-integrity"]["stage"], "harness")
        self.assertEqual(self.gates["ci:ci.yml:backend"]["stage"], "ship")

    def test_modes_tags_and_workflow(self):
        self.assertEqual(self.gates["lefthook:pre-push:codex-gate"]["mode"], "advisory")
        self.assertEqual(self.gates["lefthook:pre-push:codex-gate"]["tags"], ["guardrail"])
        self.assertEqual(self.gates["lefthook:pre-commit:secrets-scan"]["mode"], "blocking")
        self.assertEqual(self.gates["lefthook:pre-commit:secrets-scan"]["tags"], ["baseline"])
        self.assertEqual(self.gates["ci:ci.yml:backend"]["workflow"], "ci")
        self.assertEqual(self.gates["ci:ci.yml:backend"]["mode"], "blocking")

    def test_no_mark_means_not_wired(self):
        self.assertTrue(all(g["wired"] is False for g in self.manifest["gates"] if g["source"] == "lefthook"))
        self.assertTrue(all(g["wired"] is True for g in self.manifest["gates"] if g["source"] == "ci"))

    def test_block_scalar_content_is_not_read(self):
        # dotnet-format's run block contains "dotnet-format: no solution yet", which must not become a key or a warning
        self.assertFalse(any("no solution" in w for w in self.manifest["warnings"]))
        self.assertFalse(any(":" in g["name"] for g in self.manifest["gates"]))

    def test_sources_and_envelope(self):
        self.assertEqual(self.manifest["v"], 1)
        self.assertEqual(sorted(s["kind"] for s in self.manifest["sources"]), ["lefthook", "workflow"])
        for source in self.manifest["sources"]:
            self.assertRegex(source["sha256"], r"^[0-9a-f]{64}$")
        self.assertIn("kit-commit-msg", " ".join(self.gates))
        for key in ("advisory_until",):
            self.assertTrue(all(g[key] is None for g in self.manifest["gates"]))


class RunTextNeverStored(unittest.TestCase):
    PLANT = "PLANTED-RUN-TEXT-MUST-NOT-APPEAR"

    def test_marker_sets_wired_and_the_text_is_dropped(self):
        text = (
            "pre-push:\n"
            "  commands:\n"
            "    unit-tests:\n"
            "      tags: baseline\n"
            "      run: bff gates mark start unit-tests; bash scripts/" + self.PLANT + ".sh; rc=$?; "
            "bff gates mark end unit-tests --exit $rc; exit $rc\n"
            "    lint:\n"
            "      run: |\n"
            "        echo " + self.PLANT + "\n"
            "        npm run lint\n"
        )
        repo = Repo({"lefthook.yml": text})
        self.addCleanup(repo.close)
        manifest = repo.scan()
        gates = {g["name"]: g for g in manifest["gates"]}
        self.assertTrue(gates["unit-tests"]["wired"])
        self.assertFalse(gates["lint"]["wired"])
        self.assertNotIn(self.PLANT, json.dumps(manifest))

    def test_planted_words_in_keys_are_not_read_as_gates(self):
        text = "pre-push:\n  commands:\n    real:\n      run: echo ok\n  " + self.PLANT + ": nonsense\n"
        repo = Repo({"lefthook.yml": text})
        self.addCleanup(repo.close)
        manifest = repo.scan()
        self.assertEqual([g["name"] for g in manifest["gates"]], ["real"])


class OtherSources(unittest.TestCase):
    def test_showroom_ci_jobs_are_manual_and_on_is_not_a_job(self):
        repo = Repo({"lefthook.yml": fixture("lefthook-showroom.yml"), ".github/workflows/ci.yml": fixture("ci-showroom.yml")})
        self.addCleanup(repo.close)
        manifest = repo.scan()
        jobs = [g for g in manifest["gates"] if g["source"] == "ci"]
        self.assertEqual(len(jobs), 15)
        self.assertTrue(all(g["mode"] == "manual" for g in jobs))
        self.assertTrue(all(g["workflow"] == "CI" for g in jobs))
        self.assertFalse({"push", "pull_request", "workflow_dispatch"} & {g["name"] for g in manifest["gates"]})
        lefthook = [g for g in manifest["gates"] if g["source"] == "lefthook"]
        self.assertEqual(len(lefthook), 13)
        self.assertEqual({g["mode"] for g in lefthook if g["name"] == "guardrails"}, {"advisory"})
        self.assertEqual({g["stage"] for g in lefthook if g["name"] == "seam-review"}, {"review"})
        self.assertIn("lefthook:post-commit:spine-index", {g["id"] for g in lefthook})
        self.assertIn("parallel", " ".join(manifest["warnings"]))

    def test_uniku_harness_gates(self):
        repo = Repo({"tool/harness.json": fixture("harness-uniku.json")})
        self.addCleanup(repo.close)
        manifest = repo.scan()
        gates = {g["name"]: g for g in manifest["gates"]}
        self.assertEqual(len(manifest["gates"]), 19)
        self.assertEqual(gates["agentglass"]["mode"], "off")
        self.assertEqual(gates["agentglass"]["stage"], "harness")
        self.assertEqual(gates["tests"]["stage"], "testing")
        self.assertEqual(gates["g2-test-integrity"]["stage"], "testing")
        self.assertEqual(gates["architecture"]["stage"], "harness")
        self.assertTrue(all(g["wired"] for g in manifest["gates"]))
        self.assertEqual(gates["agentglass"]["hook"], "harness")

    def test_harness_advisory_until_is_kept_and_bad_dates_dropped(self):
        body = {"gates": {"a": {"mode": "advisory", "advisory_until": "2026-11-01"},
                          "b": {"mode": "advisory", "advisory_until": "soon"},
                          "c": {"mode": "weird"}}}
        repo = Repo({"tool/harness.json": json.dumps(body)})
        self.addCleanup(repo.close)
        manifest = repo.scan()
        gates = {g["name"]: g for g in manifest["gates"]}
        self.assertEqual(gates["a"]["advisory_until"], "2026-11-01")
        self.assertIsNone(gates["b"]["advisory_until"])
        self.assertEqual(gates["c"]["mode"], "blocking")
        self.assertTrue(any("invalid advisory_until" in w for w in manifest["warnings"]))

    def test_bff_check_names_only_and_argv_never_stored(self):
        argv = ["/usr/bin/" + "SECRET-ARGV-MUST-NOT-APPEAR", "--flag"]
        profile = {"schema_version": 1, "router": "AGENTS.md", "checks": {"lint": argv, "tests": ["npm", "test"]}}
        repo = Repo({".bff.json": json.dumps(profile)})
        self.addCleanup(repo.close)
        manifest = repo.scan()
        self.assertEqual([g["id"] for g in manifest["gates"]], ["bff-check:lint", "bff-check:tests"])
        self.assertTrue(all(g["stage"] == "testing" and g["wired"] and g["source"] == "bff-check" for g in manifest["gates"]))
        self.assertNotIn("SECRET-ARGV", json.dumps(manifest))

    def test_bff_check_reads_object_form(self):
        profile = {"schema_version": 1, "router": "AGENTS.md", "checks": {"lint": {"argv": ["x"], "tier": "quick"}, "tests": ["npm", "test"]}}
        repo = Repo({".bff.json": json.dumps(profile)})
        self.addCleanup(repo.close)
        self.assertEqual([g["id"] for g in repo.scan()["gates"]], ["bff-check:lint", "bff-check:tests"])

    def test_jobs_and_scripts_and_guardrail_tags(self):
        text = (
            "pre-push:\n"
            "  jobs:\n"
            "    - name: typecheck\n"
            "      run: bff gates mark start typecheck; npm run typecheck; rc=$?; bff gates mark end typecheck --exit $rc; exit $rc\n"
            "      tags: guardrail, advisory\n"
            "    - name: deploy\n"
            "      run: ./deploy.sh\n"
            "  scripts:\n"
            "    \"verify.sh\":\n"
            "      runner: bash\n"
        )
        repo = Repo({"lefthook.yml": text})
        self.addCleanup(repo.close)
        gates = {g["name"]: g for g in repo.scan()["gates"]}
        self.assertEqual(gates["typecheck"]["mode"], "advisory")
        self.assertEqual(gates["typecheck"]["tags"], ["guardrail", "advisory"])
        self.assertTrue(gates["typecheck"]["wired"])
        self.assertEqual(gates["typecheck"]["stage"], "testing")
        self.assertEqual(gates["deploy"]["stage"], "ship")
        self.assertEqual(gates["verify.sh"]["hook"], "pre-push")
        self.assertFalse(gates["verify.sh"]["wired"])

    def test_empty_repo_has_no_gates_and_no_crash(self):
        repo = Repo({"README.md": "hello"})
        self.addCleanup(repo.close)
        manifest = repo.scan()
        self.assertEqual((manifest["v"], manifest["gates"], manifest["sources"]), (1, [], []))

    def test_symlinked_lefthook_is_refused(self):
        repo = Repo({"real.yml": fixture("lefthook-fugue.yml")})
        self.addCleanup(repo.close)
        os.symlink(str(repo.dir / "real.yml"), str(repo.dir / "lefthook.yml"))
        manifest = repo.scan()
        self.assertEqual(manifest["gates"], [])
        self.assertTrue(any("symlink not read" in w for w in manifest["warnings"]))


class Robustness(unittest.TestCase):
    def test_garbage_inputs_never_raise(self):
        samples = {
            "lefthook.yml": b"\x00\xff\xfe garbage: : :\n\t\t- - - [[[ {{{\n  - x\n: : :\n" * 50,
            ".github/workflows/bad.yml": b"jobs: [oops\n  - }\n on: {push\n",
            "tool/harness.json": b"{not json",
            ".bff.json": b"[]",
        }
        repo = Repo(samples)
        self.addCleanup(repo.close)
        manifest = repo.scan()
        self.assertEqual(manifest["v"], 1)
        self.assertIsInstance(manifest["warnings"], list)

    def test_deep_nesting_is_refused_not_crashed(self):
        deep = "".join(" " * i + "k" + str(i) + ":\n" for i in range(0, 900, 1))
        repo = Repo({"lefthook.yml": deep})
        self.addCleanup(repo.close)
        manifest = repo.scan()
        self.assertEqual(manifest["v"], 1)

    def test_gate_cap_and_warning_cap(self):
        commands = "pre-push:\n  commands:\n" + "".join("    gate-%d:\n      run: echo %d\n" % (i, i) for i in range(600))
        repo = Repo({"lefthook.yml": commands})
        self.addCleanup(repo.close)
        manifest = repo.scan()
        self.assertEqual(len(manifest["gates"]), 500)
        self.assertTrue(any("more than 500 gates" in w for w in manifest["warnings"]))
        self.assertLessEqual(len(manifest["warnings"]), 100)

    def test_duplicate_gate_ids_are_reported_once(self):
        text = "pre-push:\n  commands:\n    dup:\n      run: a\n  jobs:\n    - name: dup\n      run: b\n"
        repo = Repo({"lefthook.yml": text})
        self.addCleanup(repo.close)
        manifest = repo.scan()
        self.assertEqual([g["id"] for g in manifest["gates"]], ["lefthook:pre-push:dup"])
        self.assertTrue(any("duplicate gate id" in w for w in manifest["warnings"]))


@unittest.skipUnless(FUGUE.joinpath("lefthook.yml").is_file(), "the fugue checkout is not present on this machine")
class LiveFugue(unittest.TestCase):
    def test_fugue_repo_gives_fifteen_lefthook_and_four_ci_gates(self):
        manifest = scan(FUGUE)
        counts = collections.Counter(g["hook"] for g in manifest["gates"] if g["source"] == "lefthook")
        self.assertEqual(counts, {"pre-commit": 4, "commit-msg": 4, "pre-push": 7})
        self.assertEqual(sum(1 for g in manifest["gates"] if g["source"] == "ci"), 4)


if __name__ == "__main__":
    unittest.main()
