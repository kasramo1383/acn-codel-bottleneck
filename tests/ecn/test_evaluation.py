from pathlib import Path
import re
import tempfile
import unittest

from netbench.ecn.evaluation import evaluate_attempt, evaluate_plan, summarize, write_table
from netbench.ecn.profile import RedProfile, make_plan, replace_attempt
from tests.ecn.fixtures import capture, completed, nstat_raw, packet, write_capture
from tests.experiments.fixtures import change_json


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.plan = make_plan(1)

    def evaluate(self, attempt):
        return evaluate_attempt(attempt, self.root, RedProfile())

    def test_complete_twelve_cell_campaign_and_statistics(self):
        for attempt in self.plan["attempts"]:
            completed(self.root, self.plan, attempt)
        rows = evaluate_plan(self.plan, self.root)
        self.assertTrue(all(row["acceptance_status"] == "accepted" for row in rows), rows)
        report = summarize(self.plan, rows)
        self.assertTrue(report["complete"])
        self.assertEqual(len(report["cells"]), 12)
        self.assertTrue(all(cell["accepted"] == 1 for cell in report["cells"]))
        self.assertGreater(rows[0]["p95_success_ms"], 0)
        self.assertEqual(rows[0]["leaf_mark_delta"], 0)
        self.assertEqual(rows[5]["leaf_mark_delta"], 121)
        self.assertTrue(rows[5]["marking_exercised"])
        self.assertGreater(rows[5]["endpoint_deltas"]["acn-client"]["IpExtInCEPkts"], 0)
        write_table(self.root / "table.csv", rows)
        self.assertIn("endpoint_deltas", (self.root / "table.csv").read_text())

    def test_missing_attempts_remain_pending_and_incomplete(self):
        rows = evaluate_plan(self.plan, self.root)
        self.assertEqual({row["acceptance_status"] for row in rows}, {"pending"})
        self.assertFalse(summarize(self.plan, rows)["complete"])

    def test_incomplete_execution_and_metadata_never_accepted(self):
        for update in (dict(pair_returncode=1), dict(restored=False), dict(error="failure"),
                       dict(restore_errors=["denied"]), dict(cleanup_errors=["killed"]),
                       dict(policy="red"), dict(effective_tcp_ecn={}), dict(client_dir="../../elsewhere")):
            attempt = self.plan["attempts"][0]
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                directory = completed(root, self.plan, attempt)
                change_json(directory / "attempt.json", lambda value: value.update(update))
                row = evaluate_attempt(attempt, root, RedProfile())
                self.assertEqual(row["acceptance_status"], "rejected", (update, row))

    def test_bad_evidence_does_not_inherit_optimistic_metrics(self):
        mutations = [
            ("router-060.json", lambda value: value.update(started=1070)),
            ("router-060.json", lambda value: value.update(qdisc=value["qdisc"].replace("ecn_mark 60", "missing 60"))),
            ("router-after.json", lambda value: value.update(qdisc=value["qdisc"].replace("ecn_mark 121", "ecn_mark 1"))),
            ("router-060.json", lambda value: value.update(classes=value["classes"].replace("10Mbit", "20Mbit"))),
            ("nstat-after.json", lambda value: value["acn-client"].update(raw="other 0 0\n")),
            ("nstat-before.json", lambda value: value["acn-client"].update(raw=nstat_raw(2000, 1000))),
            ("nstat-after.json", lambda value: value["acn-client"].update(started=999, finished=999.1)),
            ("clients/pair-id/summary.json", lambda value: value.update(status="failed")),
        ]
        attempt = self.plan["attempts"][3]
        for filename, mutation in mutations:
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                directory = completed(root, self.plan, attempt)
                change_json(directory / filename, mutation)
                row = evaluate_attempt(attempt, root, RedProfile())
                self.assertEqual(row["acceptance_status"], "rejected", row)

    def test_capture_loss_negotiation_and_incomplete_handshakes_reject(self):
        attempt = self.plan["attempts"][5]
        directory = completed(self.root, self.plan, attempt)
        (directory / "capture.stderr").write_text("1 packets dropped by kernel\n")
        self.assertEqual(self.evaluate(attempt)["acceptance_status"], "rejected")
        (directory / "capture.stderr").write_text("0 packets dropped by kernel\n")
        capture(directory / "capture.pcap", enabled=False, marked=False, flows=201)
        self.assertEqual(self.evaluate(attempt)["acceptance_status"], "rejected")
        capture(directory / "capture.pcap", flows=1)
        self.assertEqual(self.evaluate(attempt)["acceptance_status"], "rejected")

    def test_zero_marks_allowed_at_light_load_but_not_heavy(self):
        for index in (5, 11):
            attempt = self.plan["attempts"][index]
            directory = completed(self.root, self.plan, attempt)
            for path in directory.glob("router-*.json"):
                change_json(path, lambda value: value.update(qdisc=re.sub(r"marked \d+", "marked 0", value["qdisc"])))
            for name in ("before", "after"):
                change_json(directory / ("nstat-" + name + ".json"), lambda value: [entry.update(raw=nstat_raw(1000)) for entry in value.values()])
            capture(directory / "capture.pcap", enabled=True, marked=False, flows=201)
            row = self.evaluate(attempt)
            self.assertEqual(row["acceptance_status"], "rejected" if attempt["load"] == "heavy" else "accepted", row)

    def test_pfifo_never_credited_with_external_marking(self):
        attempt = self.plan["attempts"][1]
        directory = completed(self.root, self.plan, attempt)
        capture(directory / "capture.pcap", enabled=True, marked=True, flows=201)
        change_json(directory / "nstat-after.json", lambda value: value["acn-client"].update(raw=nstat_raw(1000, 10)))
        row = self.evaluate(attempt)
        self.assertEqual(row["acceptance_status"], "rejected")
        self.assertIn("unexpected marking", " ".join(row["reasons"]))

    def test_missing_baseline_or_changed_cc_rejects_campaign_comparison(self):
        attempt = self.plan["attempts"][3]
        directory = completed(self.root, self.plan, attempt)
        row = evaluate_plan(self.plan, self.root)[3]
        self.assertIn("heavy_noecn_FIFO_baseline_unverified", row["reasons"])
        completed(self.root, self.plan, self.plan["attempts"][0])
        change_json(directory / "environment.json", lambda value: value["tcp_settings"]["acn-server"].update(tcp_congestion_control="reno"))
        row = evaluate_plan(self.plan, self.root)[3]
        self.assertIn("matched_environment_changed", row["reasons"])

    def test_replacement_retains_rejected_row_and_fills_same_slot(self):
        completed(self.root, self.plan, self.plan["attempts"][0])
        parent = self.plan["attempts"][2]
        directory = completed(self.root, self.plan, parent)
        change_json(directory / "attempt.json", lambda value: value.update(error="interrupted"))
        child = replace_attempt(self.plan, parent["run_id"])
        completed(self.root, self.plan, child)
        rows = evaluate_plan(self.plan, self.root)
        by_id = {row["run_id"]: row for row in rows}
        self.assertEqual(by_id[parent["run_id"]]["acceptance_status"], "rejected")
        self.assertEqual(by_id[child["run_id"]]["acceptance_status"], "accepted", by_id[child["run_id"]])
        self.assertEqual(by_id[child["run_id"]]["replaces"], parent["run_id"])

    def test_missing_required_artifact_rejects_instead_of_crashing(self):
        attempt = self.plan["attempts"][0]
        directory = completed(self.root, self.plan, attempt)
        (directory / "nstat-after.json").unlink()
        self.assertEqual(self.evaluate(attempt)["acceptance_status"], "rejected")

    def test_mixed_negotiated_and_fallback_connections_preserve_marking_evidence(self):
        attempt = self.plan["attempts"][3]
        directory = completed(self.root, self.plan, attempt)
        capture(directory / "capture.pcap", flows=201, fallback_flows=(1, 2))
        row = self.evaluate(attempt)
        self.assertEqual(row["acceptance_status"], "accepted", row)
        self.assertEqual(row["capture"]["negotiated"], 199)
        self.assertEqual(row["capture"]["fallback"], 2)
        self.assertTrue(row["marking_exercised"])

    def test_all_fallback_does_not_pass_as_an_ecn_experiment(self):
        attempt = self.plan["attempts"][3]
        directory = completed(self.root, self.plan, attempt)
        packets = []
        for index in range(201):
            packets.extend([packet(True, 0xc2, client_port=40000 + index),
                            packet(True, 2, client_port=40000 + index),
                            packet(False, 0x12, client_port=40000 + index)])
        write_capture(directory / "capture.pcap", packets)
        row = self.evaluate(attempt)
        self.assertEqual(row["acceptance_status"], "rejected")
        self.assertIn("all completed handshakes fell back", " ".join(row["reasons"]))

    def test_real_red_pseudoclass_is_accepted_in_every_snapshot(self):
        attempt = self.plan["attempts"][5]
        directory = completed(self.root, self.plan, attempt)
        for path in directory.glob("router-*.json"):
            change_json(path, lambda value: value.update(classes=value["classes"] + "class red 10:1 parent 1:1\n"))
        row = self.evaluate(attempt)
        self.assertEqual(row["acceptance_status"], "accepted", row)
        self.assertEqual(row["leaf_mark_delta"], 121)
