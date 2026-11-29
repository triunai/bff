"""Lane L1c pins: the ci.json status mapping, the allowlisted run and job parsing, and the snapshot (fake runner only; no network)."""
import json
import unittest
from datetime import datetime, timezone

from bff import gates_ci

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


if __name__ == "__main__":
    unittest.main()
