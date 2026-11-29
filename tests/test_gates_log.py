"""Lane L1b: the gate run recorder and the Python reducer (bff/gates_log.py) and the `bff check --run` end records (bff/project.py).
The golden fixtures are the same bytes Osiris pins its TypeScript reducer against."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bff import gates_log, project, trusted_bin

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures" / "gates"
HAS_GIT = trusted_bin.which("git") is not None
DAY_MS = 24 * 60 * 60 * 1000
NOW = 1795953600000
SECRET = "SECRET-OUTPUT-MUST-NOT-APPEAR"


def load(name):
    return json.loads((FX / name).read_text(encoding="utf-8"))


def line(**fields):
    base = {"v": 1}
    base.update(fields)
    return json.dumps(base, separators=(",", ":"))


def manifest(*gates):
    return {"v": 1, "scanned_at": 0, "sources": [], "gates": list(gates), "warnings": []}


def gate(gid, name=None, **over):
    base = {"id": gid, "name": name or gid.split(":")[-1], "source": "lefthook", "hook": "pre-push", "mode": "blocking",
            "tags": [], "stage": "testing", "wired": True, "advisory_until": None, "workflow": None}
    base.update(over)
    return base


def ci_gate(gid, name, workflow):
    return gate(gid, name, source="ci", hook="ci:" + workflow + ".yml", stage="testing", workflow=workflow)


def ci_snapshot(runs, fetched_at=NOW, branch="main"):
    return {"v": 1, "fetched_at": fetched_at, "state": "ok", "reason": None, "default_branch": branch, "runs": runs}


def ci_run(rid, workflow, status, created, updated, jobs=(), branch="main"):
    return {"id": rid, "workflow": workflow, "branch": branch, "sha": "a" * 40, "event": "push", "status": status,
            "created_at": created, "updated_at": updated, "jobs": list(jobs)}


def job(name, status):
    return {"name": name, "status": status, "started_at": 0, "completed_at": 0}


class GoldenReduce(unittest.TestCase):
    def test_reduce_equals_the_golden_expected_gates(self):
        expected = load("golden-expected.json")
        views = gates_log.reduce(load("golden-manifest.json"), load("golden-runs.json"), load("golden-ci.json"), expected["now"])
        self.assertEqual(views, expected["gates"])

    def test_the_malformed_count_matches_the_golden_expectation(self):
        _, malformed = gates_log.parse_lines(load("golden-runs.json"))
        self.assertEqual(malformed, load("golden-expected.json")["malformed"])

    def test_planted_keys_never_reach_the_output(self):
        expected = load("golden-expected.json")
        views = gates_log.reduce(load("golden-manifest.json"), load("golden-runs.json"), load("golden-ci.json"), expected["now"])
        dumped = json.dumps(views)
        for planted in ("stdout", "displayTitle", SECRET, "a commit subject that must not appear"):
            self.assertNotIn(planted, dumped)


class ReducerRules(unittest.TestCase):
    def test_an_open_run_is_running_for_30_minutes_then_unknown(self):
        start = {"v": 1, "e": "start", "run": "aaaaaaaaaaaa", "gate": "lefthook:pre-push:build", "ts": NOW - 5 * 60 * 1000, "source": "lefthook"}
        young = gates_log.reduce(manifest(gate("lefthook:pre-push:build")), [line(**dict(start, e="start"))], None, NOW)
        self.assertEqual(young[0]["state"], "running")
        old_start = dict(start, ts=NOW - 31 * 60 * 1000)
        old = gates_log.reduce(manifest(gate("lefthook:pre-push:build")), [json.dumps(old_start)], None, NOW)
        self.assertEqual(old[0]["state"], "unknown")

    def test_error_timeout_and_interrupted_end_statuses_are_fail(self):
        for status in ("error", "timeout", "interrupted"):
            end = line(e="end", run="bbbbbbbbbbbb", gate="g", ts=NOW, status=status, exit=None, duration_ms=1, out=None)
            views = gates_log.reduce(manifest(gate("g")), [end], None, NOW)
            self.assertEqual(views[0]["state"], "fail", status)

    def test_no_run_gives_not_wired_or_no_runs_and_off_always_gives_off(self):
        views = gates_log.reduce(manifest(gate("a"), gate("b", wired=False), gate("c", mode="off")), [], None, NOW)
        self.assertEqual([v["state"] for v in views], ["no-runs", "not-wired", "off"])
        self.assertEqual(views[2]["lastRun"], None)

    def test_expiry_applies_only_to_advisory_gates_past_the_end_of_their_day(self):
        expired = gate("s", mode="advisory", advisory_until="2026-11-28")
        live = gate("t", mode="advisory", advisory_until="2026-11-29")
        blocking = gate("u", advisory_until="2026-01-01")
        views = gates_log.reduce(manifest(expired, live, blocking), [], None, NOW)
        self.assertEqual([v["expired"] for v in views], [True, False, False])

    def test_a_ci_gate_takes_the_worst_leg_of_the_newest_default_branch_run(self):
        ci = ci_snapshot([
            ci_run(1, "tests", "pass", NOW - 3000, NOW - 2000, [job("test (a)", "pass")]),
            ci_run(2, "tests", "fail", NOW - 1000, NOW - 500,
                   [job("test (a)", "pass"), job("test (b)", "cancelled"), job("test (c)", "fail"), job("build", "pass")]),
            ci_run(3, "tests", "pass", NOW - 9000, NOW - 8000, [], branch="feature/x"),
        ])
        view = gates_log.reduce(manifest(ci_gate("ci:tests.yml:test", "test", "tests")), [], ci, NOW)[0]
        self.assertEqual(view["state"], "fail")
        self.assertEqual(view["lastRun"], {"at": NOW - 500, "durationMs": 500, "exit": None, "sha": "a" * 40, "branch": "main",
                                           "worktree": None, "bead": None})
        self.assertEqual([r["state"] for r in view["recent"]], ["pass", "fail"])

    def test_leg_ranking_puts_cancelled_above_skipped_and_unknown_above_pass(self):
        ci = ci_snapshot([ci_run(1, "tests", "pass", NOW - 100, NOW - 50,
                                 [job("test (a)", "skipped"), job("test (b)", "cancelled"), job("test (c)", "pass")])])
        self.assertEqual(gates_log.reduce(manifest(ci_gate("ci:tests.yml:test", "test", "tests")), [], ci, NOW)[0]["state"], "cancelled")
        ci = ci_snapshot([ci_run(1, "tests", "pass", NOW - 100, NOW - 50, [job("test (a)", "weird"), job("test (b)", "pass")])])
        self.assertEqual(gates_log.reduce(manifest(ci_gate("ci:tests.yml:test", "test", "tests")), [], ci, NOW)[0]["state"], "unknown")

    def test_a_ci_gate_with_no_run_is_no_runs_and_an_old_snapshot_is_stale(self):
        ci = ci_snapshot([], fetched_at=NOW - DAY_MS - 1)
        views = gates_log.reduce(manifest(ci_gate("ci:nightly.yml:soak", "soak", "nightly"), gate("local")), [], ci, NOW)
        self.assertEqual(views[0]["state"], "no-runs")
        self.assertTrue(views[0]["stale"])
        self.assertFalse(views[1]["stale"], "non-CI gates are never stale")
        fresh = gates_log.reduce(manifest(ci_gate("ci:nightly.yml:soak", "soak", "nightly")), [], ci_snapshot([], fetched_at=NOW - DAY_MS), NOW)
        self.assertFalse(fresh[0]["stale"])

    def test_a_missing_ci_snapshot_is_unknown_not_zero(self):
        view = gates_log.reduce(manifest(ci_gate("ci:tests.yml:test", "test", "tests")), [], None, NOW)[0]
        self.assertEqual((view["state"], view["lastRun"], view["stale"]), ("unknown", None, False))

    def test_records_for_unknown_gates_are_ignored_not_malformed(self):
        ghost = line(e="end", run="cccccccccccc", gate="lefthook:pre-push:ghost", ts=NOW, status="pass", exit=0, duration_ms=1, out=None)
        _, malformed = gates_log.parse_lines([ghost])
        self.assertEqual(malformed, 0)
        views = gates_log.reduce(manifest(gate("lefthook:pre-push:unit")), [ghost], None, NOW)
        self.assertEqual(views[0]["state"], "no-runs")

    def test_a_bare_gate_name_matches_only_when_it_is_unique(self):
        gates = manifest(gate("lefthook:pre-push:build", "build"), ci_gate("ci:tests.yml:build", "build", "tests"))
        end = line(e="end", run="dddddddddddd", gate="build", ts=NOW, status="pass", exit=0, duration_ms=1, out=None)
        views = gates_log.reduce(gates, [end], None, NOW)
        self.assertEqual(views[0]["state"], "no-runs", "two gates are named build, so a bare name matches neither")

    def test_a_malformed_or_oversized_line_is_counted_and_skipped(self):
        big = line(e="end", run="eeeeeeeeeeee", gate="g", ts=NOW, status="pass", exit=0, duration_ms=1, out=None, pad="x" * 2100)
        records, malformed = gates_log.parse_lines([big, "", "{not json", line(e="end", run="f", gate="g", ts=NOW, status="weird")])
        self.assertEqual((records, malformed), ([], 3))


class Parsing(unittest.TestCase):
    def test_a_bool_is_not_a_version_or_a_timestamp(self):
        records, malformed = gates_log.parse_lines([json.dumps({"v": True, "e": "start", "run": "a", "gate": "g", "ts": 1})])
        self.assertEqual((records, malformed), ([], 1))


class Bead(unittest.TestCase):
    def test_env_bead_is_used_and_an_invalid_one_is_dropped(self):
        self.assertEqual(gates_log._bead({"BFF_BEAD": "td-7"}), "td-7")
        self.assertIsNone(gates_log._bead({"BFF_BEAD": "not valid!"}))
        self.assertIsNone(gates_log._bead({"BFF_BEAD": "x" * 65}))

    def test_otel_resource_attribute_is_the_fallback(self):
        env = {"OTEL_RESOURCE_ATTRIBUTES": "service.name=osiris, bead=td-42 ,x=y"}
        self.assertEqual(gates_log._bead(env), "td-42")
        self.assertIsNone(gates_log._bead({"OTEL_RESOURCE_ATTRIBUTES": "bead=a/b"}))


class Append(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="gates-log-"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_a_line_over_2_kib_is_refused_and_nothing_is_written(self):
        path = self.dir / "runs.jsonl"
        self.assertFalse(gates_log.append(path, {"v": 1, "pad": "x" * 2100}))
        self.assertFalse(path.exists())

    def test_one_record_is_one_line(self):
        path = self.dir / "runs.jsonl"
        self.assertTrue(gates_log.append(path, {"v": 1, "e": "start"}))
        self.assertEqual(path.read_bytes(), b'{"v":1,"e":"start"}\n')

    def test_rotation_at_1_mib_keeps_one_older_generation(self):
        path = self.dir / "runs.jsonl"
        payload = "y" * 2000
        with open(str(path), "w") as handle:
            for _ in range(600):
                handle.write(json.dumps({"v": 1, "pad": payload}) + "\n")
        self.assertGreaterEqual(path.stat().st_size, 1024 * 1024)
        self.assertTrue(gates_log.append(path, {"v": 1, "e": "start", "run": "newest"}))
        rotated = self.dir / "runs.1.jsonl"
        self.assertTrue(rotated.exists())
        self.assertGreaterEqual(rotated.stat().st_size, 1024 * 1024)
        self.assertEqual(path.read_text().strip(), '{"v":1,"e":"start","run":"newest"}')

    def test_twenty_processes_appending_fifty_lines_each_lose_nothing(self):
        # Total stays under the 1 MiB rotation bound, so no rotation can split the lines across two files.
        path = self.dir / "runs.jsonl"
        script = ("import sys\n"
                  "sys.path.insert(0, sys.argv[1])\n"
                  "from pathlib import Path\n"
                  "from bff.gates_log import append\n"
                  "for i in range(50):\n"
                  "    append(Path(sys.argv[2]), {'v': 1, 'e': 'start', 'run': sys.argv[3] + str(i).zfill(4), 'gate': 'g' * 600, 'ts': i})\n")
        procs = [subprocess.Popen([sys.executable, "-c", script, str(ROOT), str(path), "p%02d" % n]) for n in range(20)]
        self.assertEqual([p.wait() for p in procs], [0] * 20)
        lines = path.read_text().splitlines()
        records, malformed = gates_log.parse_lines(lines)
        self.assertEqual((len(records), malformed), (1000, 0))
        self.assertEqual(len({r["run"] for r in records}), 1000)


@unittest.skipUnless(HAS_GIT, "git is not installed in a trusted location")
class GitBacked(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="gates-repo-")).resolve()
        self.repo = self.dir / "repo"
        self.repo.mkdir()
        git = trusted_bin.which("git")
        subprocess.run([git, "-C", str(self.repo), "init", "-q"], check=True)
        subprocess.run([git, "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "commit", "-q", "--allow-empty", "-m", "init"], check=True)
        self.records = lambda: [json.loads(x) for x in (self.repo / ".git" / "bff" / "gates" / "runs.jsonl").read_text().splitlines()]

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_mark_start_then_end_pairs_and_records_the_exit(self):
        run = gates_log.mark_start(self.repo, "stack-check")
        self.assertRegex(run, r"^[0-9a-f]{12}$")
        end = gates_log.mark_end(self.repo, "stack-check", 1)
        self.assertEqual((end["status"], end["exit"], end["run"], end["out"]), ("fail", 1, run, None))
        start, last = self.records()
        self.assertEqual((start["e"], start["gate"], start["source"]), ("start", "stack-check", "lefthook"))
        self.assertRegex(start["sha"] or "", r"^$|^[0-9a-f]{40,64}$")
        self.assertEqual(last["e"], "end")
        self.assertNotIn("stdout", json.dumps(self.records()))

    def test_a_mark_end_with_no_open_start_writes_nothing(self):
        self.assertEqual(gates_log.mark_end(self.repo, "never-started", 0), {})
        self.assertFalse((self.repo / ".git" / "bff" / "gates" / "runs.jsonl").exists())

    def test_a_zero_exit_is_pass_and_a_start_pairs_only_once(self):
        gates_log.mark_start(self.repo, "typecheck")
        self.assertEqual(gates_log.mark_end(self.repo, "typecheck", 0)["status"], "pass")
        self.assertEqual(gates_log.mark_end(self.repo, "typecheck", 0), {}, "the second end has no open start")

    def test_an_open_start_in_another_worktree_is_not_closed_here(self):
        other = self.dir / "other"
        git = trusted_bin.which("git")
        subprocess.run([git, "-C", str(self.repo), "worktree", "add", "-q", "-b", "lane", str(other)], check=True)
        gates_log.mark_start(self.repo, "unit-tests")
        self.assertEqual(gates_log.mark_end(other, "unit-tests", 0), {})
        self.assertEqual(gates_log.mark_end(self.repo, "unit-tests", 0)["status"], "pass")

    def test_the_bead_from_env_reaches_the_start_record(self):
        with mock.patch.dict(os.environ, {"BFF_BEAD": "td-9"}):
            gates_log.mark_start(self.repo, "lint")
        self.assertEqual(self.records()[0]["bead"], "td-9")

    def test_a_run_of_bff_check_writes_one_end_record_per_check(self):
        profile = {"checks": {"missing": ["no-such-bff-check-tool-xyz"], "gitver": ["git", "--version"]}}
        results = project.run_checks(profile, self.repo)
        self.assertEqual([r["status"] for r in results], ["missing-executable", "pass"])
        ends = self.records()
        self.assertEqual([e["gate"] for e in ends], ["bff-check:missing", "bff-check:gitver"])
        self.assertEqual((ends[0]["status"], ends[0]["exit"]), ("error", 127))
        self.assertEqual((ends[1]["status"], ends[1]["exit"], ends[1]["out"]), ("pass", 0, None))
        self.assertIsInstance(ends[1]["duration_ms"], int)


class StatusFor(unittest.TestCase):
    def test_exit_codes_map_to_statuses(self):
        cases = {0: ("pass", 0), 1: ("fail", 1), 127: ("error", 127), 124: ("timeout", 124), 130: ("interrupted", 130), -2: ("interrupted", -2)}
        for code, want in cases.items():
            self.assertEqual(gates_log.status_for(code), want, code)
        self.assertEqual(gates_log.status_for("1"), ("error", None))


if __name__ == "__main__":
    unittest.main()
