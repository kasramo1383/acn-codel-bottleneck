from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from netbench.ecn.__main__ import main
from netbench.ecn.profile import make_plan
from netbench.experiments.execution import write_json
from tests.ecn.fixtures import completed
from tests.experiments.fixtures import change_json


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.plan_path = self.root / "plan.json"
        self.plan = make_plan(1)
        write_json(self.plan_path, self.plan)

    def call(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = main(list(map(str, args)))
        return result, stdout.getvalue(), stderr.getvalue()

    def test_plan_is_unprivileged_and_does_not_overwrite(self):
        target = self.root / "other.json"
        with patch("netbench.ecn.lab.subprocess.run", side_effect=AssertionError("no network")):
            self.assertEqual(self.call("plan", "--output", target)[0], 0)
        self.assertEqual(len(json.loads(target.read_text())["attempts"]), 36)
        self.assertEqual(self.call("plan", "--output", target)[0], 1)
        self.assertEqual(self.call("plan", "--output", self.root / "bad.json", "--red-min", "50000")[0], 1)

    def test_run_without_apply_rejects_without_system_calls(self):
        with patch("netbench.ecn.lab.subprocess.run", side_effect=AssertionError("no network")):
            result = self.call("run", "--plan", self.plan_path, "--root", self.root / "runs",
                               "--run-id", self.plan["attempts"][0]["run_id"])
        self.assertEqual(result[0], 1)
        self.assertIn("--apply", result[2])

    def test_evaluate_pending_and_summarize_exit_two(self):
        result = self.call("evaluate", "--plan", self.plan_path, "--root", self.root / "runs",
                           "--output", self.root / "table.csv")
        self.assertEqual(result[0], 2)
        self.assertEqual(json.loads(result[1])["counts"]["pending"], 12)
        result = self.call("summarize", "--plan", self.plan_path, "--root", self.root / "runs",
                           "--output", self.root / "summary.json")
        self.assertEqual(result[0], 2)
        self.assertFalse(json.loads((self.root / "summary.json").read_text())["complete"])

    def test_complete_campaign_evaluate_and_summarize(self):
        for attempt in self.plan["attempts"]:
            completed(self.root / "runs", self.plan, attempt)
        for command, output in (("evaluate", "table.csv"), ("summarize", "summary.json")):
            result = self.call(command, "--plan", self.plan_path, "--root", self.root / "runs",
                               "--output", self.root / output)
            self.assertEqual(result[0], 0, result)
            self.assertTrue(json.loads(result[1])["complete"])
        self.assertTrue((self.root / "runs" / self.plan["attempts"][0]["run_id"] / "evaluation.json").is_file())

    def test_only_rejected_attempt_can_be_replaced(self):
        attempt = self.plan["attempts"][0]
        arguments = ("replace", "--plan", self.plan_path, "--root", self.root / "runs", "--run-id", attempt["run_id"])
        self.assertEqual(self.call(*arguments)[0], 1)
        directory = completed(self.root / "runs", self.plan, attempt)
        self.assertEqual(self.call(*arguments)[0], 1)
        change_json(directory / "attempt.json", lambda value: value.update(error="broken"))
        result = self.call(*arguments)
        self.assertEqual(result[0], 0, result)
        child = json.loads(result[1])
        self.assertEqual(child["replaces"], attempt["run_id"])
        self.assertEqual(len(json.loads(self.plan_path.read_text())["attempts"]), 13)

    def test_run_reports_restore_failure_as_nonzero(self):
        attempt = self.plan["attempts"][0]
        directory = self.root / "fake"
        directory.mkdir()
        write_json(directory / "attempt.json", dict(error=None, restored=False, pair_returncode=0,
                                                    restore_errors=["denied"], cleanup_errors=[]))
        with patch("netbench.ecn.__main__.run_attempt", return_value=directory):
            result = self.call("run", "--plan", self.plan_path, "--root", self.root,
                               "--run-id", attempt["run_id"], "--apply")
        self.assertEqual(result[0], 1)
        self.assertIn("denied", result[1])

    def test_run_success_requires_all_processes_to_finish_cleanly(self):
        attempt = self.plan["attempts"][0]
        directory = self.root / "fake"
        directory.mkdir()
        for capture_status in (0, 1):
            write_json(directory / "attempt.json", dict(error=None, restored=True, pair_returncode=0,
                        server_returncode=0, capture_returncode=capture_status,
                        restore_errors=[], cleanup_errors=[]))
            with patch("netbench.ecn.__main__.run_attempt", return_value=directory):
                result = self.call("run", "--plan", self.plan_path, "--root", self.root,
                                   "--run-id", attempt["run_id"], "--apply")
            self.assertEqual(result[0], 0 if capture_status == 0 else 1)

    def test_plot_summary_needs_no_privileges_and_marks_incomplete_data(self):
        summary = self.root / "summary.json"
        self.assertEqual(self.call("summarize", "--plan", self.plan_path, "--root", self.root / "runs",
                                   "--output", summary)[0], 2)
        with patch("netbench.ecn.lab.subprocess.run", side_effect=AssertionError("no network")):
            result = self.call("plot", "--summary", summary, "--output", self.root / "plots")
        self.assertEqual(result[0], 0, result)
        printed = json.loads(result[1])
        self.assertFalse(printed["complete"])
        self.assertEqual(len(printed["plots"]), 6)
        self.assertEqual(len(list((self.root / "plots").glob("*.svg"))), 6)
        self.assertEqual(self.call("plot", "--summary", summary, "--output", self.root / "plots")[0], 1)

    def test_plot_refuses_invalid_or_missing_summary(self):
        self.assertEqual(self.call("plot", "--summary", self.root / "missing.json", "--output", self.root / "plots")[0], 1)
        invalid = self.root / "invalid.json"
        invalid.write_text('{"schema_version":"unknown"}')
        self.assertEqual(self.call("plot", "--summary", invalid, "--output", self.root / "plots")[0], 1)
