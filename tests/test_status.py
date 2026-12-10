"""L1e: `bff status` folds Osiris LoopSnapshots and falls back to a gates-only entry."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bff import status

ROOT = Path(__file__).resolve().parents[1]
DEMO = (ROOT / "tests" / "fixtures" / "status" / "demo-loop.json").read_text(encoding="utf-8").strip()


class Status(unittest.TestCase):
    def setUp(self):
        # The Factory loop is off by default; these tests are about the loop itself, so they turn it on.
        patcher = mock.patch("bff.status.state.factory_enabled", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_loop_report_ranks_and_counts(self):
        report = status.collect([Path("/r/a"), Path("/r/b")], runner=lambda argv: (0, DEMO + "\n"))
        self.assertEqual(report["v"], 1)
        self.assertEqual([r["source"] for r in report["repos"]], ["loop", "loop"])
        self.assertEqual(len(report["repos"][0]["stages"]), 10)
        states = [n["state"] for n in report["next"]]
        order = {"fail": 0, "running": 1, "warn": 2, "unknown": 3}
        self.assertEqual(states, sorted(states, key=order.get))
        for entry in report["repos"]:
            self.assertEqual(entry["worst"] is None, not report["next"])
        self.assertTrue(all("_k" not in n for n in report["next"]))

    def test_failing_tui_falls_back_to_gates_only_and_exit_is_not_raised(self):
        with tempfile.TemporaryDirectory() as d:
            report = status.collect([Path(d)], runner=lambda argv: (1, ""))
        entry = report["repos"][0]
        self.assertEqual(entry["source"], "gates-only")
        self.assertEqual(entry["stages"], [])
        self.assertIn("note", entry)

    def test_bad_json_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            report = status.collect([Path(d)], runner=lambda argv: (0, "not json"))
        self.assertEqual(report["repos"][0]["source"], "gates-only")

    def test_render_has_a_block_per_repo(self):
        text = status.render(status.collect([Path("/r/a")], runner=lambda argv: (0, DEMO)))
        self.assertIn(str(Path("/r/a")), text)
        self.assertIn("gates:", text)

    def test_missing_gates_feed_is_null_not_zero(self):
        snap = json.loads(DEMO)
        snap["gates"] = {**snap.get("gates", {}), "state": "missing", "pass": 0, "fail": 0, "running": 0, "notWired": 0}
        report = status.collect([Path("/r/a")], runner=lambda argv: (0, json.dumps(snap)))
        gates = report["repos"][0]["gates"]
        self.assertEqual(gates["state"], "missing")
        self.assertIsNone(gates["pass"])
        text = status.render(report)
        self.assertIn("not scanned", text)
        self.assertNotIn("0 pass", text)

    def test_gates_only_without_manifest_is_not_scanned(self):
        with tempfile.TemporaryDirectory() as d:
            report = status.collect([Path(d)], runner=lambda argv: (1, ""))
        self.assertIsNone(report["repos"][0]["gates"]["pass"])
        self.assertIn("not scanned", status.render(report))

    def test_repo_list_finds_one_and_two_levels(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / "Repos" / "a" / ".git").mkdir(parents=True)
            (Path(home) / "Repos" / "g" / "b" / ".git").mkdir(parents=True)
            (Path(home) / "Repos" / ".hid" / ".git").mkdir(parents=True)
            names = [p.name for p in status._repos_under(home)]
        self.assertEqual(names, ["a", "b"])


class FactoryOff(unittest.TestCase):
    def test_disabled_loop_is_not_run_and_is_labelled_not_missing_or_zero(self):
        calls = []
        with tempfile.TemporaryDirectory() as d, mock.patch("bff.status.state.factory_enabled", return_value=False):
            report = status.collect([Path(d)], runner=lambda argv: calls.append(argv) or (0, DEMO))
            text = status.render(report)
        self.assertEqual(calls, [])
        entry = report["repos"][0]
        self.assertEqual(entry["source"], "gates-only")
        self.assertEqual(entry["factory"], "disabled")
        self.assertEqual(entry["stages"], [])
        self.assertIn("Factory loop is disabled", entry["note"])
        self.assertIn("bff config set factory.enabled on", entry["note"])
        self.assertNotIn("unavailable", entry["note"])
        self.assertIn("Factory loop is disabled", text)
        self.assertIsNone(entry["gates"]["pass"])


if __name__ == "__main__":
    unittest.main()
