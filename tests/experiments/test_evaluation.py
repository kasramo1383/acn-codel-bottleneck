import json
from pathlib import Path
import tempfile
import unittest

from netbench.experiments.evaluation import evaluate_attempt, evaluate_plan, read_csv
from netbench.experiments.matrix import make_plan, replacement
from netbench.experiments.report import summarize, write_table
from .fixtures import change_json, completed, write_csv


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = make_plan()
        self.attempt = self.plan["attempts"][0]

    def test_complete_run_and_operational_failures_are_measured_not_rejected(self):
        for failure in (False, True):
            with self.subTest(failure=failure):
                root = self.root / str(failure)
                completed(root, self.attempt, failure=failure)
                row = evaluate_attempt(self.attempt, root)
                self.assertEqual(row["acceptance_status"], "accepted", row["reasons"])
                self.assertEqual(row["attempted_count"], 200)
                self.assertEqual(row["failure_count"], 10 if failure else 0)
                self.assertEqual(row["failure_rate"], 0.05 if failure else 0)
                self.assertEqual(row["post_warmup_goodput_mbps"], 7.2)
                self.assertEqual(row["server_log_check"], "matched")
                self.assertIsNotNone(row["p95_success_ms"])
                self.assertGreater(row["p95_timeout_penalized_ms"], row["p95_success_ms"]) if failure else None

    def test_missing_duplicate_unexpected_cancelled_or_late_rejected(self):
        for kind in ("missing", "duplicate", "unexpected", "cancelled", "late", "schedule", "wrong_run_id"):
            with self.subTest(kind=kind):
                root = self.root / kind
                directory = completed(root, self.attempt)
                path = directory / "clients/pair-id/short_requests.csv"
                records = read_csv(path)
                if kind == "missing":
                    records.pop()
                elif kind == "duplicate":
                    records.append(records[0])
                elif kind == "unexpected":
                    records[0]["request_id"] = "s999"
                elif kind == "cancelled":
                    records[0]["status"] = "cancelled"
                    records[0]["completion_ms"] = None
                elif kind == "late":
                    records[0].update(started_s=10.101, start_lateness_ms=101)
                elif kind == "schedule":
                    records[0]["scheduled_s"] = 0
                else:
                    records[0]["run_id"] = "different"
                write_csv(path, records)
                row = evaluate_attempt(self.attempt, root)
                self.assertEqual(row["acceptance_status"], "rejected")
                self.assertTrue(row["reasons"])
                if kind == "missing":
                    self.assertEqual(row["never_started_count"], 1)

    def test_exact_lateness_boundary(self):
        directory = completed(self.root, self.attempt)
        path = directory / "clients/pair-id/short_requests.csv"
        records = read_csv(path)
        records[0].update(started_s=10.1, start_lateness_ms=100)
        write_csv(path, records)
        row = evaluate_attempt(self.attempt, self.root)
        self.assertEqual(row["acceptance_status"], "accepted", row["reasons"])

    def test_bulk_closing_boundaries_and_retained_windows(self):
        for end in (109.999, 110, 118.999, 119, 120, 121, 123, 123.001):
            root = self.root / str(end)
            completed(root, self.attempt, end=end)
            row = evaluate_attempt(self.attempt, root)
            with self.subTest(end=end):
                self.assertEqual(row["acceptance_status"] == "accepted", 119 <= end <= 123, row)
                if end < 110:
                    self.assertIsNone(row["overall_goodput_mbps"])
                    self.assertIn("bulk_ended_early", row["reasons"])
                else:
                    self.assertIsNotNone(row["overall_goodput_mbps"])
                if 110 <= end < 119:
                    self.assertIn("early_eof", row["bulk_warnings"])

    def test_wrong_bulk_http_and_server_log_bytes_status_duration_or_duplicates(self):
        for kind in ("http", "bytes", "status", "duration", "duplicate", "short_missing", "short_bytes", "fault"):
            root = self.root / kind
            directory = completed(root, self.attempt)
            if kind == "http":
                change_json(directory / "clients/pair-id/summary.json", lambda value:
                            value["results"]["clients"]["bulk"]["results"].update(http_status=503))
            else:
                rows = read_csv(directory / "server.csv")
                if kind == "bytes":
                    rows[-1]["sent_bytes"] = "1"
                elif kind == "status":
                    rows[-1]["status"] = "503"
                elif kind == "duration":
                    rows[-1]["finished_s"] = "1100"
                elif kind == "duplicate":
                    rows.append(rows[-1])
                elif kind == "short_missing":
                    rows.pop(0)
                elif kind == "short_bytes":
                    rows[0]["sent_bytes"] = "1"
                else:
                    rows[0]["query"] += "&fault=error"
                write_csv(directory / "server.csv", rows)
            row = evaluate_attempt(self.attempt, root)
            with self.subTest(kind=kind):
                self.assertEqual(row["acceptance_status"], "rejected", row)

    def test_incomplete_corrupt_and_interrupted_attempts_still_have_rows(self):
        for kind in ("empty", "bad_json", "missing_file", "interrupted", "bad_number", "bad_origin", "config"):
            root = self.root / kind
            directory = completed(root, self.attempt)
            summary = directory / "clients/pair-id/summary.json"
            if kind == "empty":
                (directory / "attempt.json").unlink()
            elif kind == "bad_json":
                summary.write_text("{")
            elif kind == "missing_file":
                (directory / "clients/pair-id/bulk.csv").unlink()
            elif kind == "interrupted":
                change_json(summary, lambda value: value.update(status="interrupted"))
            elif kind == "bad_number":
                change_json(summary, lambda value: value["results"]["clients"]["bulk"]["results"].update(elapsed_s="NaN"))
            elif kind == "bad_origin":
                change_json(summary, lambda value: value["config"]["plugin"]["short"].update(origin_s=999))
            else:
                change_json(summary, lambda value: value["config"]["plugin"]["short"].update(fault_trial=True))
            row = evaluate_attempt(self.attempt, root)
            with self.subTest(kind=kind):
                self.assertEqual(row["acceptance_status"], "rejected", row)
                self.assertEqual(row["run_id"], self.attempt["run_id"])
        row = evaluate_attempt(self.attempt, self.root / "absent")
        self.assertEqual(row["acceptance_status"], "pending")

    def test_missing_environment_evidence_and_common_origin(self):
        directory = completed(self.root, self.attempt)
        change_json(directory / "evidence/snapshots.json", lambda value: value.update(origin=999))
        row = evaluate_attempt(self.attempt, self.root)
        self.assertIn("snapshot_origin_mismatch", row["reasons"])
        (directory / "environment.json").unlink()
        row = evaluate_attempt(self.attempt, self.root)
        self.assertEqual(row["acceptance_status"], "rejected")

    def test_all_failures_null_success_metric_and_penalized_3000(self):
        directory = completed(self.root, self.attempt)
        path = directory / "clients/pair-id/short_requests.csv"
        records = read_csv(path)
        for record in records:
            record.update(status="failed", reason="timeout", completion_ms=None)
        write_csv(path, records)
        row = evaluate_attempt(self.attempt, self.root)
        self.assertEqual(row["acceptance_status"], "accepted", row)
        self.assertIsNone(row["p95_success_ms"])
        self.assertEqual(row["p95_timeout_penalized_ms"], 3000)
        self.assertEqual(row["failure_rate"], 1)

    def test_campaign_requires_heavy_drop_tail_baseline_per_location(self):
        codel = self.plan["attempts"][1]
        completed(self.root, codel, rate=6, backlog=0)
        rows = evaluate_plan(self.plan, self.root)
        self.assertIn("heavy_drop_tail_baseline_unverified", rows[1]["reasons"])
        completed(self.root, self.attempt)
        rows = evaluate_plan(self.plan, self.root)
        self.assertEqual(rows[1]["acceptance_status"], "accepted", rows[1])
        self.assertEqual(rows[1]["baseline_run_id"], self.attempt["run_id"])
        unowned = self.plan["attempts"][13]
        completed(self.root, unowned)
        rows = evaluate_plan(self.plan, self.root)
        self.assertIn("heavy_drop_tail_baseline_unverified", rows[13]["reasons"])

    def test_full_campaign_replacement_csv_and_per_cell_summaries(self):
        for attempt in self.plan["attempts"]:
            completed(self.root, attempt)
        directory = self.root / self.attempt["run_id"]
        change_json(directory / "attempt.json", lambda value: value.update(pair_returncode=1))
        new = replacement(self.plan, self.attempt["run_id"])
        completed(self.root, new)
        rows = evaluate_plan(self.plan, self.root)
        self.assertEqual(sum(row["acceptance_status"] == "accepted" for row in rows), 18)
        self.assertEqual(rows[0]["replaced_by"], new["run_id"])
        self.assertEqual(rows[-1]["replaces"], self.attempt["run_id"])
        table = self.root / "attempts.csv"
        write_table(table, rows)
        reread = read_csv(table)
        self.assertEqual(len(reread), 19)
        cells = summarize(reread)
        self.assertEqual(len(cells), 30)
        self.assertTrue(all(cell["complete"] for cell in cells))
        first = cells[0]
        self.assertEqual(first["accepted_count"], 3)
        self.assertEqual(first["rejected_count"], 1)
        self.assertEqual(first["median"], first["minimum"])
        self.assertEqual(first["median"], first["maximum"])
        self.assertEqual(len(first["values"]), 3)
        self.assertEqual(first["rejection_reasons"]["pair_incomplete_or_failed"], 1)

    def test_configuration_mismatch_and_duplicate_repetition(self):
        completed(self.root, self.attempt)
        other = self.plan["attempts"][1]
        directory = completed(self.root, other)
        change_json(directory / "environment.json", lambda value: value.update(idle_rtt_ms=99))
        rows = evaluate_plan(self.plan, self.root)
        self.assertIn("matched_configuration_mismatch", rows[1]["reasons"])
        new = dict(self.attempt, run_id="another-id")
        self.plan["attempts"].append(new)
        completed(self.root, new)
        rows = evaluate_plan(self.plan, self.root)
        self.assertIn("duplicate_accepted_repetition", rows[-1]["reasons"])

    def test_environment_annotations_do_not_affect_matched_configuration(self):
        baseline = completed(self.root, self.attempt)
        directory = completed(self.root, self.plan["attempts"][3])
        change_json(baseline / "environment.json", lambda value: value.update(notes="baseline"))
        for annotations in ({"notes": "CoDel run", "operator": "another operator"}, {}):
            with self.subTest(annotations=annotations):
                path = directory / "environment.json"
                environment = json.loads(path.read_text())
                environment = {key: environment[key] for key in ("idle_rtt_ms", "tcp_settings")}
                path.write_text(json.dumps(dict(environment, **annotations)))
                rows = evaluate_plan(self.plan, self.root)
                self.assertEqual(rows[3]["acceptance_status"], "accepted", rows[3]["reasons"])

    def test_tcp_settings_still_affect_matched_configuration(self):
        completed(self.root, self.attempt)
        directory = completed(self.root, self.plan["attempts"][3])
        change_json(directory / "environment.json", lambda value:
                    value["tcp_settings"].update(congestion_control="reno"))
        rows = evaluate_plan(self.plan, self.root)
        self.assertIn("matched_configuration_mismatch", rows[3]["reasons"])

    def test_nulls_not_zero_and_no_pooled_p95(self):
        row = dict(self.attempt, acceptance_status="accepted", reasons=[],
                   p95_success_ms=None, p95_timeout_penalized_ms=3000, failure_rate=1,
                   post_warmup_goodput_mbps=None, overall_goodput_mbps=None)
        cells = summarize([row])
        self.assertIsNone(cells[0]["median"])
        self.assertFalse(cells[0]["complete"])
        values = []
        for repetition, value in ((1, 10), (2, 100), (3, 300)):
            values.append(dict(row, run_id=str(repetition), repetition=repetition, p95_success_ms=value))
        first = summarize(values)[0]
        self.assertEqual((first["median"], first["minimum"], first["maximum"]), (100, 10, 300))
