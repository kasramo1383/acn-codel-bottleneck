import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest

from netbench.cake.__main__ import main
from netbench.cake.evaluation import evaluate_plan, summarize
from netbench.cake.plan import CELL_KEYS, build_plan, replacement, validate_plan
from .fixtures import find_attempt, make_completed


class ReplacementTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = build_plan()

    def test_fresh_id_same_condition_and_chained_replacements(self):
        original = find_attempt(self.plan)
        first = replacement(self.plan, original["run_id"])
        second = replacement(self.plan, first["run_id"])
        validate_plan(self.plan)
        self.assertEqual(len({original["run_id"], first["run_id"], second["run_id"]}), 3)
        self.assertEqual(first["replaces"], original["run_id"])
        self.assertEqual(second["replaces"], first["run_id"])
        self.assertTrue(all(original[key] == second[key] for key in CELL_KEYS))
        with self.assertRaises(ValueError):
            replacement(self.plan, original["run_id"])
        with self.assertRaises(ValueError):
            replacement(self.plan, "unknown")

    def test_rejects_missing_parent_changed_cell_branches_and_cycles(self):
        original = find_attempt(self.plan)
        first = replacement(self.plan, original["run_id"])
        for field, value in (("replaces", "absent"), ("cake_mbps", 8), ("replaces", first["run_id"])):
            plan = deepcopy(self.plan)
            plan["attempts"][-1][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate_plan(plan)
        plan = deepcopy(self.plan)
        plan["attempts"].append(dict(first, run_id="another-child"))
        with self.assertRaises(ValueError):
            validate_plan(plan)
        plan = deepcopy(self.plan)
        plan["attempts"][-1]["replaces"] = "cycle-node"
        plan["attempts"].append(dict(first, run_id="cycle-node", replaces=first["run_id"]))
        with self.assertRaises(ValueError):
            validate_plan(plan)

    def test_replaced_baseline_is_not_used_until_fresh_attempt_passes(self):
        baseline = find_attempt(self.plan, policy="drop-tail")
        cake = find_attempt(self.plan)
        make_completed(self.root, baseline)
        make_completed(self.root, cake)
        fresh = replacement(self.plan, baseline["run_id"])
        rows = evaluate_plan(self.plan, self.root)
        by_id = {row["run_id"]: row for row in rows}
        self.assertEqual(by_id[baseline["run_id"]]["replaced_by"], fresh["run_id"])
        self.assertIn("matched_heavy_drop_tail_baseline_unverified", by_id[cake["run_id"]]["reasons"])
        make_completed(self.root, fresh)
        rows = evaluate_plan(self.plan, self.root)
        cake_row = next(row for row in rows if row["run_id"] == cake["run_id"])
        self.assertTrue(cake_row["relocation_verified"])
        self.assertEqual(cake_row["baseline_run_id"], fresh["run_id"])
        cell = next(cell for cell in summarize(self.plan, rows)["cells"]
                    if cell["scenario"] == "unowned" and cell["policy"] == "drop-tail")
        self.assertEqual(cell["accepted"], 1)
        self.assertEqual(cell["superseded"], 1)
        self.assertEqual(len(cell["metrics"]["p95_success_ms"]["values"]), 1)

    def test_cli_only_replaces_current_rejected_attempts_and_keeps_old_artifacts(self):
        attempt = find_attempt(self.plan)
        directory = make_completed(self.root, attempt)
        evidence = (directory / "attempt.json").read_bytes()
        path = self.root / "plan.json"
        path.write_text(json.dumps(self.plan))
        command = ["replace", "--plan", str(path), "--root", str(self.root),
                   "--run-id", attempt["run_id"]]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(command), 0)
            self.assertEqual(main(command), 2)
            pending = find_attempt(self.plan, rate=8)
            self.assertEqual(main(command[:-1] + [pending["run_id"]]), 2)
        plan = json.loads(path.read_text())
        self.assertEqual(len(plan["attempts"]), 31)
        fresh = plan["attempts"][-1]
        self.assertEqual(fresh["replaces"], attempt["run_id"])
        self.assertFalse((self.root / fresh["run_id"]).exists())
        self.assertEqual((directory / "attempt.json").read_bytes(), evidence)

    def test_cli_refuses_accepted_attempt_and_metadata_must_link_to_parent(self):
        baseline = find_attempt(self.plan, policy="drop-tail")
        make_completed(self.root, baseline)
        path = self.root / "plan.json"
        path.write_text(json.dumps(self.plan))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["replace", "--plan", str(path), "--root", str(self.root),
                                   "--run-id", baseline["run_id"]]), 2)
        self.assertEqual(json.loads(path.read_text()), self.plan)
        fresh = replacement(self.plan, baseline["run_id"])
        directory = make_completed(self.root, fresh)
        metadata_path = directory / "attempt.json"
        metadata = json.loads(metadata_path.read_text())
        metadata["replaces"] = None
        metadata_path.write_text(json.dumps(metadata))
        row = next(row for row in evaluate_plan(self.plan, self.root) if row["run_id"] == fresh["run_id"])
        self.assertIn("attempt_replacement_mismatch", row["reasons"])

    def test_complete_replacement_campaign_aggregates_three_not_four_values(self):
        for attempt in self.plan["attempts"]:
            make_completed(self.root, attempt)
        fresh = replacement(self.plan, find_attempt(self.plan)["run_id"])
        make_completed(self.root, fresh)
        report = summarize(self.plan, evaluate_plan(self.plan, self.root))
        self.assertTrue(report["complete"])
        self.assertEqual(len(report["attempts"]), 31)
        self.assertTrue(all(cell["accepted"] == 3 for cell in report["cells"]))
        self.assertEqual(sum(row["relocation_verified"] for row in report["attempts"]), 9)
