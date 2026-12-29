import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from netbench.cake.__main__ import main
from netbench.cake.evaluation import evaluate_plan, summarize
from netbench.cake.plan import TARGETS, build_plan, configuration_commands, validate_plan
from netbench.experiments.execution import run_attempt
from netbench.experiments.snapshot import collect
from .fixtures import find_attempt, make_completed


class CampaignTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = build_plan()

    def test_matrix_controls_rates_repetitions_and_phase1_isolation(self):
        validate_plan(self.plan)
        self.assertEqual(len(self.plan["attempts"]), 30)
        self.assertEqual(self.plan["status"], "draft")
        self.assertEqual(len({row["run_id"] for row in self.plan["attempts"]}), 30)
        first = [row["policy"] for row in self.plan["attempts"][:5]]
        second = [row["policy"] for row in self.plan["attempts"][5:10]]
        self.assertEqual(first, second[::-1])
        from netbench.experiments.matrix import make_plan
        self.assertEqual(len(make_plan()["attempts"]), 18)

    def test_invalid_rates_and_malformed_plans(self):
        for rates in ([9], [9, 9], [0, 9], [9, 10], [True, 9], [8, float("nan")],
                      [8, float("inf")], ["9", 8], [-1, 8]):
            with self.subTest(rates=rates), self.assertRaises(ValueError):
                build_plan(rates)
        for field, value in (("run_id", "../escape"), ("load", "light"),
                             ("cake_mbps", 12), ("repetition", True), ("pair_id", "wrong")):
            plan = deepcopy(self.plan)
            find_attempt(plan)[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_plan(plan)
        self.plan["attempts"].pop()
        with self.assertRaises(ValueError):
            validate_plan(self.plan)

    def test_tc_commands_reset_both_routers_preserve_unowned_control(self):
        for attempt in self.plan["attempts"]:
            commands = configuration_commands(attempt)
            self.assertIn("acn-owned", commands[0])
            self.assertIn("acn-unowned", commands[1])
            self.assertFalse(any("sudo" in command or "netem" in command for command in commands))
            if attempt["scenario"] == "unowned":
                downstream = [command for command in commands if "acn-unowned" in command]
                self.assertIn("htb rate 10mbit ceil 10mbit", "\n".join(downstream))
                self.assertTrue(downstream[-1].endswith("pfifo limit 100"))
                self.assertNotIn("cake", "\n".join(downstream))
            if attempt["policy"] == "cake":
                self.assertIn(f"cake bandwidth {attempt['cake_mbps']:g}mbit", commands[-1])
                self.assertIn("raw", commands[-1])
            elif attempt["scenario"] == "owned":
                self.assertIn("parent 1:1", commands[-1])

    def test_rate_precision_at_the_bottleneck_boundary(self):
        for rate in (9.999999, 0.000001, 9.5000001):
            with self.subTest(rate=rate), self.assertRaisesRegex(ValueError, "bytes/s"):
                build_plan([8, rate])
        plan = build_plan([9.999984, 9.999992])
        for rate in plan["rates_mbps"]:
            command = configuration_commands(find_attempt(plan, rate=rate))[-1]
            self.assertIn(f"bandwidth {rate}mbit ", command)

    def test_matched_baseline_gate_metrics_and_owned_comparison(self):
        for scenario in ("owned", "unowned"):
            for policy in ("drop-tail", "codel", "cake"):
                make_completed(self.root, find_attempt(self.plan, scenario, policy))
        rows = evaluate_plan(self.plan, self.root)
        accepted = [row for row in rows if row["acceptance_status"] == "accepted"]
        self.assertEqual(len(accepted), 6, [(row["policy"], row["reasons"]) for row in rows
                                          if row["acceptance_status"] == "rejected"])
        relocated = [row for row in accepted if row["relocation_verified"]]
        self.assertEqual(len(relocated), 1)
        self.assertEqual(relocated[0]["scenario"], "unowned")
        self.assertIsNotNone(relocated[0]["p95_success_ms"])
        report = summarize(self.plan, rows)
        self.assertFalse(report["complete"])
        self.assertEqual(len(report["cells"]), 10)
        cell = next(cell for cell in report["cells"] if cell["policy"] == "cake"
                    and cell["scenario"] == "unowned" and cell["cake_mbps"] == 9)
        self.assertEqual(len(cell["metrics"]["p95_success_ms"]["values"]), 1)

    def test_missing_baseline_or_approval_never_claims_relocation(self):
        attempt = find_attempt(self.plan)
        directory = make_completed(self.root, attempt)
        row = next(row for row in evaluate_plan(self.plan, self.root) if row["run_id"] == attempt["run_id"])
        self.assertIn("matched_heavy_drop_tail_baseline_unverified", row["reasons"])
        self.assertFalse(row["relocation_verified"])
        path = directory / "attempt.json"
        metadata = json.loads(path.read_text())
        metadata.pop("phase2_approvals")
        path.write_text(json.dumps(metadata))
        row = next(row for row in evaluate_plan(self.plan, self.root) if row["run_id"] == attempt["run_id"])
        self.assertIn("missing_phase2_approvals", row["reasons"])

    def test_cli_plan_commands_and_pending_evaluation(self):
        path = self.root / "plan.json"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["plan", "--output", str(path)]), 0)
            self.assertEqual(main(["plan", "--output", str(path)]), 2)
        plan = json.loads(path.read_text())
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["commands", "--plan", str(path), "--run-id",
                                   find_attempt(plan)["run_id"]]), 0)
            self.assertEqual(main(["evaluate", "--plan", str(path), "--root", str(self.root / "runs"),
                                   "--output-dir", str(self.root / "report")]), 1)
        self.assertIn("set -euo pipefail", output.getvalue())
        report = json.loads((self.root / "report/cake-results.json").read_text())
        self.assertEqual(len(report["attempts"]), 30)
        self.assertTrue(all(row["acceptance_status"] == "pending" for row in report["attempts"]))
        self.assertEqual(len(report["plots"]), 14)
        self.assertTrue(all((self.root / "report" / name).is_file() for name in report["plots"]))

    def test_matching_environment_and_origin_are_required(self):
        make_completed(self.root, find_attempt(self.plan, policy="drop-tail"))
        attempt = find_attempt(self.plan)
        directory = make_completed(self.root, attempt)
        environment = directory / "environment.json"
        original = environment.read_text()
        value = json.loads(original)
        value["idle_rtt_ms"] = 12
        environment.write_text(json.dumps(value))
        rows = evaluate_plan(self.plan, self.root)
        row = next(row for row in rows if row["run_id"] == attempt["run_id"])
        self.assertIn("matched_configuration_mismatch", row["reasons"])
        self.assertFalse(row["relocation_verified"])
        environment.write_text(original)
        snapshots = directory / "evidence/snapshots.json"
        value = json.loads(snapshots.read_text())
        value["origin"] += 1
        snapshots.write_text(json.dumps(value))
        row = next(row for row in evaluate_plan(self.plan, self.root) if row["run_id"] == attempt["run_id"])
        self.assertIn("snapshot_origin_mismatch", row["reasons"])
        self.assertFalse(row["relocation_verified"])

    def test_complete_campaign_has_all_repetitions_and_reported_values(self):
        for attempt in self.plan["attempts"]:
            make_completed(self.root, attempt)
        report = summarize(self.plan, evaluate_plan(self.plan, self.root))
        self.assertTrue(report["complete"], [(row["policy"], row["reasons"]) for row in report["attempts"]
                                           if row["acceptance_status"] == "rejected"])
        self.assertEqual(sum(row["relocation_verified"] for row in report["attempts"]), 9)
        self.assertTrue(all(cell["accepted"] == 3 for cell in report["cells"]))
        self.assertTrue(all(len(cell["metrics"]["post_warmup_goodput_mbps"]["values"]) == 3
                            for cell in report["cells"]))

    @patch("netbench.experiments.execution.collect")
    @patch("netbench.experiments.execution.subprocess.Popen", side_effect=OSError("test launch failure"))
    def test_runner_forces_both_router_observations_even_owned(self, popen, observer):
        environment = self.root / "environment.json"
        log = self.root / "server.csv"
        environment.write_text("{}")
        log.write_text("")
        directory = run_attempt(find_attempt(self.plan, "owned"), self.root / "runs",
                                server_url="http://localhost:8080", server_log=log,
                                environment=environment, snapshot_targets=TARGETS)
        self.assertEqual(observer.call_args.kwargs["targets"], TARGETS)
        self.assertIn("launch_error", json.loads((directory / "attempt.json").read_text()))

    def test_collector_explicit_targets_owned(self):
        records = collect(self.root, 0, "owned", targets=TARGETS, clock=lambda: 0,
                          sleep=lambda delay: None, run=Mock(return_value=Mock(returncode=0)))
        self.assertEqual(len(records), 10)
        self.assertEqual({row["namespace"] for row in records}, {"acn-owned", "acn-unowned"})
