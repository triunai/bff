"""Lane L1c pins: the ci.json status mapping, the allowlisted run and job parsing, and the snapshot (fake runner only; no network)."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from bff import gates_ci
from bff.gates_ci import RUN_FIELDS

SHA = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"


def run_row(number, workflow="tests", branch="main", status="completed", conclusion="success", created="2026-11-29T10:00:00Z", **extra):
    row = {"databaseId": number, "workflowName": workflow, "headBranch": branch, "headSha": SHA, "event": "push", "status": status,
           "conclusion": conclusion, "createdAt": created, "updatedAt": "2026-11-29T10:05:00Z"}
    row.update(extra)
    return row


class StatusMapping(unittest.TestCase):
    def test_running_values(self):
        for value in ("queued", "in_progress", "waiting", "requested", "pending"):
            self.assertEqual(gates_ci.map_state(value), "running", value)

    def test_conclusions_of_a_completed_run(self):
        expected = {"success": "pass", "failure": "fail", "timed_out": "fail", "startup_failure": "fail", "cancelled": "cancelled", "skipped": "skipped"}
        for conclusion, state in expected.items():
            self.assertEqual(gates_ci.map_state("completed", conclusion), state, conclusion)

    def test_cancelled_and_skipped_stay_their_own_name(self):
        self.assertEqual(gates_ci.map_state("cancelled"), "cancelled")
        self.assertEqual(gates_ci.map_state("skipped"), "skipped")

    def test_unknown_and_missing_values_are_unknown(self):
        self.assertEqual(gates_ci.map_state("completed", "neutral"), "unknown")
        self.assertEqual(gates_ci.map_state("completed", None), "unknown")
        self.assertEqual(gates_ci.map_state("completed", "action_required"), "unknown")
        self.assertEqual(gates_ci.map_state("something-new"), "unknown")
        self.assertEqual(gates_ci.map_state(None), "unknown")


class Timestamps(unittest.TestCase):
    def test_utc_iso_to_epoch_ms(self):
        expected = int(datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(gates_ci.to_ms("2026-11-29T10:00:00Z"), expected)
        self.assertEqual(gates_ci.to_ms("2026-11-29T10:00:00"), expected, "a naive time is read as UTC")

    def test_unreadable_is_zero(self):
        for value in (None, "", "not a time", 12):
            self.assertEqual(gates_ci.to_ms(value), 0, repr(value))


class RunParsing(unittest.TestCase):
    def test_keeps_only_the_allowlisted_keys(self):
        rows = [run_row(7, displayTitle="fix: leaks the commit subject", name="secret name", stdout="SECRET-OUTPUT")]
        parsed = gates_ci.parse_runs(rows)
        self.assertEqual(sorted(parsed[0]), ["branch", "created_at", "event", "id", "jobs", "sha", "status", "updated_at", "workflow"])
        self.assertNotIn("displayTitle", json.dumps(parsed))
        self.assertNotIn("SECRET-OUTPUT", json.dumps(parsed))

    def test_row_values(self):
        parsed = gates_ci.parse_runs([run_row(42, workflow="tests", branch="main", conclusion="failure")])[0]
        self.assertEqual(parsed["id"], 42)
        self.assertEqual(parsed["workflow"], "tests")
        self.assertEqual(parsed["branch"], "main")
        self.assertEqual(parsed["sha"], SHA)
        self.assertEqual(parsed["status"], "fail")
        self.assertEqual(parsed["jobs"], [])

    def test_bad_rows_are_skipped_and_bad_sha_is_dropped(self):
        rows = ["not a dict", {"workflowName": "no id"}, dict(run_row(5), headSha="XYZ")]
        parsed = gates_ci.parse_runs(rows)
        self.assertEqual([r["id"] for r in parsed], [5])
        self.assertIsNone(parsed[0]["sha"])

    def test_in_progress_run_is_running(self):
        parsed = gates_ci.parse_runs([run_row(9, status="in_progress", conclusion="")])[0]
        self.assertEqual(parsed["status"], "running")


class JobParsing(unittest.TestCase):
    def test_jobs_keep_the_allowlist(self):
        payload = {"jobs": [{"name": "test (ubuntu-latest, 3.12)", "status": "completed", "conclusion": "success", "startedAt": "2026-11-29T10:00:00Z",
                             "completedAt": "2026-11-29T10:01:00Z", "steps": [{"name": "SECRET"}]},
                            {"name": "build", "status": "completed", "conclusion": "cancelled"}, "junk"]}
        jobs = gates_ci.parse_jobs(payload)
        self.assertEqual([j["name"] for j in jobs], ["test (ubuntu-latest, 3.12)", "build"])
        self.assertEqual(jobs[0]["status"], "pass")
        self.assertEqual(jobs[0]["completed_at"] - jobs[0]["started_at"], 60000)
        self.assertEqual(jobs[1]["status"], "cancelled")
        self.assertNotIn("SECRET", json.dumps(jobs))

    def test_anything_else_is_no_jobs(self):
        for payload in (None, [], {}, {"jobs": "x"}):
            self.assertEqual(gates_ci.parse_jobs(payload), [])


class Fake:
    """A runner that answers `gh run list` with `rows` and `gh run view` from `views` (run id -> jobs payload); it records every argv it was given."""

    def __init__(self, rows=None, views=None, list_rc=0, list_out=None):
        self.rows = rows if rows is not None else []
        self.views = views or {}
        self.list_rc = list_rc
        self.list_out = list_out
        self.calls = []

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[:3] == ["gh", "run", "list"]:
            if self.list_out is not None:
                return self.list_rc, self.list_out
            return self.list_rc, json.dumps(self.rows)
        if argv[:3] == ["gh", "run", "view"]:
            payload = self.views.get(int(argv[3]))
            return (0, json.dumps(payload)) if payload is not None else (1, "")
        raise AssertionError("unexpected argv " + repr(argv))

    def views_called(self):
        return [int(a[3]) for a in self.calls if a[:3] == ["gh", "run", "view"]]


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        # gates_log.common_dir is a stub until L1b lands; pin it here so the previous-snapshot path is exercised either way.
        patcher = mock.patch.object(gates_ci.gates_log, "common_dir", lambda repo: Path(repo) / ".git")
        patcher.start()
        self.addCleanup(patcher.stop)
        branch = mock.patch.object(gates_ci, "_default_branch", lambda repo: "main")
        branch.start()
        self.addCleanup(branch.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def write_previous(self, body):
        folder = self.repo / ".git" / "bff" / "gates"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "ci.json").write_text(json.dumps(body), encoding="utf-8")

    def test_happy_path_builds_the_allowlisted_snapshot(self):
        rows = [
            dict(run_row(3, workflow="tests", branch="feature/x", created="2026-11-29T12:00:00Z"), displayTitle="SECRET commit subject"),
            run_row(2, workflow="tests", branch="main", created="2026-11-29T11:00:00Z", conclusion="failure", name="SECRET name"),
            run_row(1, workflow="tests", branch="main", created="2026-11-28T11:00:00Z"),
            run_row(5, workflow="docs", branch="main", created="2026-11-29T09:00:00Z"),
        ]
        views = {
            2: {"jobs": [{"name": "build", "status": "completed", "conclusion": "success"},
                         {"name": "test (windows-latest, 3.12)", "status": "completed", "conclusion": "failure"}]},
            5: {"jobs": [{"name": "pages", "status": "completed", "conclusion": "skipped"}]},
        }
        fake = Fake(rows, views)
        snap = gates_ci.snapshot(self.repo, runner=fake)
        self.assertEqual(snap["state"], "ok")
        self.assertIsNone(snap["reason"])
        self.assertEqual(snap["default_branch"], "main")
        self.assertGreater(snap["fetched_at"], 0)
        by_id = {r["id"]: r for r in snap["runs"]}
        self.assertEqual(sorted(by_id), [1, 2, 3, 5])
        self.assertEqual([j["name"] for j in by_id[2]["jobs"]], ["build", "test (windows-latest, 3.12)"])
        self.assertEqual(by_id[2]["jobs"][1]["status"], "fail")
        self.assertEqual(by_id[5]["jobs"][0]["status"], "skipped")
        self.assertEqual(by_id[3]["jobs"], [], "a feature-branch run is not expanded")
        self.assertEqual(by_id[1]["jobs"], [], "an older default-branch run of a workflow is not expanded")
        self.assertEqual(sorted(fake.views_called()), [2, 5], "one view per workflow, on its newest default-branch run")
        text = json.dumps(snap)
        for planted in ("displayTitle", "SECRET", "\"title\""):
            self.assertNotIn(planted, text)
        for run in snap["runs"]:
            self.assertFalse({"name", "title", "displayTitle"} & set(run), "a run carries no name key (job names are the only name fields)")

    def test_the_list_argv_is_frozen_and_asks_for_no_message_fields(self):
        fake = Fake([])
        gates_ci.snapshot(self.repo, runner=fake)
        self.assertEqual(fake.calls[0], ["gh", "run", "list", "--limit", "20", "--json", RUN_FIELDS])
        fields = RUN_FIELDS.split(",")
        self.assertEqual(sorted(fields), sorted(["databaseId", "workflowName", "headBranch", "headSha", "event", "status", "conclusion", "createdAt", "updatedAt"]))
        self.assertFalse({"displayTitle", "name", "title"} & set(fields))

    def test_view_calls_are_capped_at_six(self):
        rows = [run_row(100 + i, workflow="wf" + str(i), branch="main", created="2026-11-29T1%d:00:00Z" % i) for i in range(8)]
        fake = Fake(rows)
        snap = gates_ci.snapshot(self.repo, runner=fake)
        self.assertEqual(len(fake.views_called()), gates_ci.MAX_VIEWS)
        self.assertEqual(gates_ci.MAX_VIEWS, 6)
        self.assertEqual(len(snap["runs"]), 8)

    def test_a_failed_view_leaves_that_run_without_jobs(self):
        fake = Fake([run_row(4, branch="main")], views={})
        snap = gates_ci.snapshot(self.repo, runner=fake)
        self.assertEqual(snap["state"], "ok")
        self.assertEqual(snap["runs"][0]["jobs"], [])

    def test_no_default_branch_means_no_views(self):
        with mock.patch.object(gates_ci, "_default_branch", lambda repo: None):
            fake = Fake([run_row(4, branch="main")])
            snap = gates_ci.snapshot(self.repo, runner=fake)
        self.assertEqual(fake.views_called(), [])
        self.assertIsNone(snap["default_branch"])
        self.assertEqual(snap["state"], "ok")

    def test_offline_keeps_the_previous_runs_and_their_age(self):
        self.write_previous({"v": 1, "fetched_at": 1000, "state": "ok", "reason": None, "default_branch": "main",
                             "runs": [{"id": 9, "workflow": "tests", "branch": "main", "sha": None, "event": "push", "status": "pass",
                                       "created_at": 1, "updated_at": 2, "jobs": [{"name": "build", "status": "pass", "started_at": 1, "completed_at": 2,
                                                                                    "extra": "dropped"}], "displayTitle": "dropped"}]})
        snap = gates_ci.snapshot(self.repo, runner=Fake(list_rc=1, list_out=""))
        self.assertEqual(snap["state"], "unavailable")
        self.assertIn("exited 1", snap["reason"])
        self.assertEqual(snap["fetched_at"], 1000, "the old fetch time is kept so the age shows")
        self.assertEqual(snap["default_branch"], "main")
        self.assertEqual([r["id"] for r in snap["runs"]], [9])
        self.assertEqual(snap["runs"][0]["jobs"], [{"name": "build", "status": "pass", "started_at": 1, "completed_at": 2}])
        self.assertNotIn("displayTitle", json.dumps(snap))

    def test_offline_without_a_previous_file_is_zero_and_empty(self):
        snap = gates_ci.snapshot(self.repo, runner=Fake(list_rc=124, list_out=""))
        self.assertEqual(snap["state"], "unavailable")
        self.assertEqual(snap["fetched_at"], 0)
        self.assertEqual(snap["runs"], [])
        self.assertIn("timed out", snap["reason"])

    def test_unreadable_json_is_unavailable(self):
        snap = gates_ci.snapshot(self.repo, runner=Fake(list_out="not json"))
        self.assertEqual(snap["state"], "unavailable")
        self.assertIn("unreadable JSON", snap["reason"])

    def test_a_non_list_answer_is_unavailable(self):
        snap = gates_ci.snapshot(self.repo, runner=Fake(list_out=json.dumps({"runs": []})))
        self.assertEqual(snap["state"], "unavailable")
        self.assertIn("unexpected shape", snap["reason"])

    def test_a_raising_runner_never_escapes(self):
        def boom(argv):
            raise RuntimeError("no")
        snap = gates_ci.snapshot(self.repo, runner=boom)
        self.assertEqual(snap["state"], "unavailable")
        self.assertEqual(snap["reason"], "gates ci failed: RuntimeError")

    def test_limit_is_clamped_and_defaults_to_twenty(self):
        for given, sent in ((500, "100"), (0, "1"), ("x", "20"), (7, "7")):
            fake = Fake([])
            gates_ci.snapshot(self.repo, runner=fake, limit=given)
            self.assertEqual(fake.calls[0][4], sent, given)


class RealRunnerTests(unittest.TestCase):
    def test_gh_is_resolved_with_which_and_run_vetted_with_a_timeout(self):
        seen = {}

        def fake_run(argv, **kwargs):
            seen["argv"] = argv
            seen["kwargs"] = kwargs
            return mock.Mock(returncode=0, stdout="[]")

        with mock.patch.object(gates_ci.trusted_bin, "which", lambda name, policy=None: "/opt/homebrew/bin/gh" if name == "gh" else None), \
                mock.patch.object(gates_ci.trusted_bin, "run", fake_run):
            rc, out = gates_ci._gh_runner(Path("/tmp/repo"))(["gh", "run", "list", "--limit", "20", "--json", RUN_FIELDS])
        self.assertEqual((rc, out), (0, "[]"))
        self.assertEqual(seen["argv"][0], "/opt/homebrew/bin/gh")
        self.assertEqual(seen["argv"][1:], ["run", "list", "--limit", "20", "--json", RUN_FIELDS])
        self.assertEqual(seen["kwargs"]["timeout"], 20)
        self.assertNotIn("shell", seen["kwargs"])
        self.assertIn("GH_TOKEN", seen["kwargs"]["inherit"])
        self.assertEqual(seen["kwargs"]["cwd"], str(Path("/tmp/repo")))

    def test_missing_gh_is_a_return_code_not_an_exception(self):
        with mock.patch.object(gates_ci.trusted_bin, "which", lambda name, policy=None: None):
            self.assertEqual(gates_ci._gh_runner(Path("/tmp/repo"))(["gh", "run", "list"]), (gates_ci.RC_MISSING, ""))

    def test_timeout_is_a_return_code(self):
        def slow(argv, **kwargs):
            raise gates_ci.trusted_bin.TimeoutExpired(argv, 20)
        with mock.patch.object(gates_ci.trusted_bin, "which", lambda name, policy=None: "/opt/homebrew/bin/gh"), \
                mock.patch.object(gates_ci.trusted_bin, "run", slow):
            self.assertEqual(gates_ci._gh_runner(Path("/tmp/repo"))(["gh", "run", "view", "1"]), (gates_ci.RC_TIMEOUT, ""))


if __name__ == "__main__":
    unittest.main()
