from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from netbench.dropeval.__main__ import main
from netbench.dropeval.evaluation import read_json, write_json
from tests.dropeval.test_evaluation import EvaluationFixture


class CliTests(EvaluationFixture):
    def call_cli(self, args):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(args)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_module_entry_point(self):
        result = subprocess.run([sys.executable, "-m", "netbench.dropeval", "--help"],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("plan", "evaluate", "summarize"):
            self.assertIn(command, result.stdout)

    def test_plan_never_executes_and_prints_selected_commands(self):
        output = self.root / "plan.json"
        template = self.root / "evidence.json"
        with patch("subprocess.run", side_effect=AssertionError("no shell execution")), \
                patch("os.system", side_effect=AssertionError("no shell execution")):
            code, _, error = self.call_cli(["plan", "--limit-packets", "10000", "--dry-run",
                                           "--output", str(output)])
            self.assertEqual(code, 0, error)
            plan = read_json(output)
            run_id = plan["runs"][0]["run_id"]
            code, text, error = self.call_cli(["plan", "--from-plan", str(output),
                                              "--run-id", run_id,
                                              "--evidence-template", str(template)])
        self.assertEqual(code, 0, error)
        self.assertIn("DRY RUN ONLY", text)
        self.assertIn("netbench pair", text)
        self.assertIn("loss random 0%", text)
        self.assertEqual(read_json(template)["run_id"], run_id)
        self.assertFalse(read_json(template)["evidence_complete"])

    def test_plan_without_output_prints_valid_json_and_unsupported_seed(self):
        code, text, error = self.call_cli(["plan", "--limit-packets", "1000", "--seed-unsupported"])
        self.assertEqual(code, 0, error)
        plan = json.loads(text)
        self.assertEqual(len(plan["runs"]), 54)
        self.assertFalse(plan["seed_supported"])

    def test_invalid_cli_options(self):
        for args in (["plan"], ["plan", "--limit-packets", "10", "--execute"],
                     ["plan", "--retry-of", "unknown"]):
            with self.subTest(args=args), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    main(args)
                self.assertEqual(stopped.exception.code, 2)

    def test_evaluate_summarize_end_to_end_and_no_overwrite(self):
        plan_file = self.root / "plan.json"
        evidence_file = self.root / "review.json"
        attempt_file = self.root / "attempt.json"
        write_json(plan_file, self.plan)
        write_json(evidence_file, self.evidence)
        summary = self.write_pair()
        args = ["evaluate", "--plan", str(plan_file), "--run-id", self.run["run_id"],
                "--summary", str(summary), "--evidence", str(evidence_file), "--output", str(attempt_file)]
        code, text, error = self.call_cli(args)
        self.assertEqual(code, 0, error)
        self.assertTrue(json.loads(text)["accepted"])
        self.assertEqual(self.call_cli(args)[0], 2)
        output = self.root / "report"
        args = ["summarize", "--plan", str(plan_file), "--attempts", str(attempt_file),
                "--output-dir", str(output)]
        code, text, error = self.call_cli(args)
        self.assertEqual(code, 0, error)
        self.assertFalse(json.loads(text)["complete"])
        self.assertTrue((output / "drop-results.csv").is_file())
        self.assertTrue((output / "drop-results.json").is_file())
        self.assertEqual(len(list(output.glob("*.svg"))), 12)
        self.assertEqual(self.call_cli(args)[0], 2)

    def test_rejected_attempt_written_with_exit_one(self):
        plan_file, evidence_file = self.root / "plan.json", self.root / "review.json"
        self.evidence["d2_approval"] = None
        write_json(plan_file, self.plan)
        write_json(evidence_file, self.evidence)
        attempt_file = self.root / "rejected.json"
        code, _, error = self.call_cli([
            "evaluate", "--plan", str(plan_file), "--run-id", self.run["run_id"],
            "--summary", str(self.write_pair()), "--evidence", str(evidence_file),
            "--output", str(attempt_file)])
        self.assertEqual(code, 1, error)
        self.assertFalse(read_json(attempt_file)["accepted"])

    def test_retry_cli_retains_prior_plan(self):
        original, output = self.root / "original.json", self.root / "retry.json"
        write_json(original, self.plan)
        code, _, error = self.call_cli(["plan", "--from-plan", str(original),
                                       "--retry-of", self.run["run_id"], "--output", str(output)])
        self.assertEqual(code, 0, error)
        self.assertEqual(len(read_json(original)["runs"]), 54)
        self.assertEqual(len(read_json(output)["runs"]), 55)

    def test_invalid_json_and_unknown_id_have_clean_errors(self):
        invalid = self.root / "invalid.json"
        invalid.write_text('{"bad": NaN}')
        code, _, error = self.call_cli(["plan", "--from-plan", str(invalid)])
        self.assertEqual(code, 2)
        self.assertIn("nonfinite", error)
        valid = self.root / "valid.json"
        write_json(valid, self.plan)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            main(["plan", "--from-plan", str(valid), "--run-id", "unknown"])


if __name__ == "__main__":
    unittest.main()
