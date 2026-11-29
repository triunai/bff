"""Lane L0 contract pins for 0.4.0: the gates fixtures parse, carry their planted must-drop keys, and every frozen signature in docs/gates-format.md exists with that shape.
The fixtures are byte-identical copies of the Osiris ones (checked from the Osiris side with `cmp`; here we pin their content and the signatures)."""
import inspect
import json
import re
import unittest
from pathlib import Path

from bff import gates_ci, gates_log, gates_scan, status

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures" / "gates"
GATE_STATES = {"pass", "fail", "running", "unknown", "no-runs", "not-wired", "off", "cancelled", "skipped"}
BEAD = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# (callable, parameter names with defaults as written in docs/gates-format.md)
SIGNATURES = [
    (gates_scan.scan, [("repo", None)]),
    (gates_log.common_dir, [("repo", None)]),
    (gates_log.append, [("path", None), ("record", None)]),
    (gates_log.mark_start, [("repo", None), ("gate", None), ("source", "lefthook")]),
    (gates_log.mark_end, [("repo", None), ("gate", None), ("exit_code", None)]),
    (gates_log.reduce, [("manifest", None), ("lines", None), ("ci", None), ("now_ms", None)]),
    (gates_ci.snapshot, [("repo", None), ("runner", None), ("limit", 20)]),
    (status.repo_list, []),
    (status.collect, [("repos", None), ("runner", None)]),
    (status.render, [("report", None)]),
]


def load(name):
    return json.loads((FX / name).read_text(encoding="utf-8"))


class Fixtures(unittest.TestCase):
    def test_golden_files_parse_and_agree(self):
        manifest, ci, lines, expected = load("golden-manifest.json"), load("golden-ci.json"), load("golden-runs.json"), load("golden-expected.json")
        self.assertEqual(manifest["v"], 1)
        self.assertEqual(ci["v"], 1)
        self.assertTrue(isinstance(lines, list) and all(isinstance(line, str) for line in lines))
        self.assertEqual([g["id"] for g in expected["gates"]], [g["id"] for g in manifest["gates"]])
        for view in expected["gates"]:
            self.assertIn(view["state"], GATE_STATES)
            self.assertLessEqual(len(view["recent"]), 10)
            if view["lastRun"]:
                self.assertEqual(sorted(view["lastRun"]), ["at", "bead", "branch", "durationMs", "exit", "sha", "worktree"])
                self.assertTrue(view["lastRun"]["bead"] is None or BEAD.match(view["lastRun"]["bead"]))
        self.assertTrue(any(g["lastRun"] and g["lastRun"]["bead"] == "demo-7" for g in expected["gates"]), "a bead rides on one last run (A2)")
        self.assertTrue(all(g["advisory_until"] is None or re.fullmatch(r"\d{4}-\d{2}-\d{2}", g["advisory_until"]) for g in manifest["gates"]))
        self.assertTrue(all((g["workflow"] is not None) == (g["source"] == "ci") for g in manifest["gates"]))
        seen = {g["state"] for g in expected["gates"]}
        self.assertTrue({"pass", "fail", "running", "unknown", "no-runs", "not-wired", "off"} <= seen, seen)

    def test_planted_keys_are_in_the_input_and_absent_from_the_output(self):
        planted = ["stdout", "displayTitle", "SECRET-OUTPUT-MUST-NOT-APPEAR", "a commit subject that must not appear"]
        inputs = "\n".join(load("golden-runs.json"))
        output = (FX / "golden-expected.json").read_text(encoding="utf-8")
        for key in planted:
            self.assertIn(key, inputs)
            self.assertNotIn(key, output)

    def test_malformed_count_matches_the_lines(self):
        lines, expected = load("golden-runs.json"), load("golden-expected.json")
        bad = 0
        for line in lines:
            try:
                d = json.loads(line)
                ok = isinstance(d, dict) and d.get("v") == 1 and d.get("e") in ("start", "end") and all(k in d for k in ("run", "gate", "ts"))
                if ok and d["e"] == "end":
                    ok = d.get("status") in ("pass", "fail", "error", "timeout", "interrupted")
            except ValueError:
                ok = False
            bad += 0 if ok else 1
        self.assertEqual(bad, expected["malformed"])

    def test_real_file_inputs_for_the_scanner_exist_and_are_clean(self):
        for name in ("lefthook-fugue.yml", "lefthook-showroom.yml", "harness-uniku.json", "ci-fugue.yml", "ci-showroom.yml"):
            text = (FX / name).read_text(encoding="utf-8")
            self.assertGreater(len(text), 100, name)
            self.assertNotRegex(text, r"/Users/|C:\\\\Users|@[\w.-]+\.(com|dev|io)\b", name)
        harness = load("harness-uniku.json")
        self.assertEqual(len(harness["gates"]), 19)
        self.assertEqual(harness["gates"]["agentglass"]["mode"], "off")

    def test_status_fixture_is_one_valid_loop_snapshot(self):
        text = (ROOT / "tests" / "fixtures" / "status" / "demo-loop.json").read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n") and text.count("\n") == 1, "one compact line, like `loop --once --json`")
        snap = json.loads(text)
        self.assertEqual(snap["v"], 1)
        self.assertEqual([s["id"] for s in snap["stages"]], ["inputs", "todo", "orchestration", "harness", "sandbox", "model", "testing", "review", "ship", "hygiene"])
        self.assertEqual(sorted(snap), ["at", "coverage", "gates", "pairs", "repo", "stages", "v"])


class Signatures(unittest.TestCase):
    def test_every_frozen_signature_matches(self):
        for fn, params in SIGNATURES:
            actual = [(p.name, None if p.default is inspect.Parameter.empty else p.default) for p in inspect.signature(fn).parameters.values()]
            self.assertEqual(actual, params, fn.__module__ + "." + fn.__name__)

    def test_signatures_are_listed_in_the_spec(self):
        spec = (ROOT / "docs" / "gates-format.md").read_text(encoding="utf-8")
        block = spec[spec.index("## Python signatures (frozen)"):]
        for fn, _ in SIGNATURES:
            self.assertIn("def " + fn.__name__ + "(", block, fn.__name__)

    def test_readers_answer_valid_shapes(self):
        manifest = gates_scan.scan(ROOT)
        self.assertEqual(manifest["v"], 1)
        self.assertIsInstance(manifest["gates"], list)
        self.assertIsInstance(gates_log.reduce(manifest, [], None, 0), list)
        ci = gates_ci.snapshot(ROOT, runner=lambda argv: (1, ""))
        self.assertEqual((ci["v"], ci["state"]), (1, "unavailable"))
        report = status.collect([])
        self.assertEqual((report["v"], report["repos"], report["next"]), (1, [], []))
        self.assertIsInstance(status.render(report), str)
        self.assertIsInstance(status.repo_list(), list)


if __name__ == "__main__":
    unittest.main()
