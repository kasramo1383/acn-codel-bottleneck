import csv
from dataclasses import asdict, replace
import json
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree
from urllib.parse import urlencode

from netbench.clients import bulk, short
from netbench.core.contracts import PluginResult, RunStatus
from netbench.core.output import OutputWriter
from netbench.dropeval.evaluation import evaluate, read_json, summarize, write_json, write_table
from netbench.dropeval.plan import evidence_template, retry_plan
from netbench.dropeval.plots import write_plots
from tests.dropeval.test_plan import make_plan


from netbench.server import LOG_COLUMNS

def snapshot_text(second, case="owned", *, tx_bytes=None, backlog=1000, drops=0):
    namespace, interface = (("acn-owned", "to-unowned") if case == "owned"
                            else ("acn-unowned", "to-client"))
    minute, seconds = divmod(second, 60)
    timestamp = f"2026-12-03T00:{minute:02d}:{seconds:02d}.000000000Z"
    return (f"snapshot_start_utc={timestamp}\nnamespace={namespace} interface={interface}\n"
            "\n--- tc -s qdisc ---\nqdisc htb 1: root refcnt 2\n"
            " Sent 999999999 bytes 99999 pkt (dropped 999, overlimits 0 requeues 0)\n"
            " backlog 999999b 999p requeues 0\n"
            "qdisc pfifo 10: parent 1:10 limit 100p\n"
            f" Sent 1000 bytes 10 pkt (dropped {drops}, overlimits 0 requeues 0)\n"
            f" backlog {backlog}b 1p requeues 0\n"
            f"\n--- ip -s link ---\n3: {interface}: <UP>\n"
            "    RX: bytes packets errors dropped missed mcast\n    500 5 0 0 0 0\n"
            "    TX: bytes packets errors dropped carrier collsns\n"
            f"    {second * 1250000 if tx_bytes is None else tx_bytes} 1000 0 0 0 0\n"
            f"\nsnapshot_end_utc={timestamp}\n")

class EvaluationFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = make_plan(server_log=str(self.root / "server.csv"))
        self.run = self.plan["runs"][0]
        self.rows = [dict(request_id=f"s{index}", scheduled_s=10 + index * 0.5,
                          started_s=10 + index * 0.5, start_lateness_ms=0,
                          status="success", reason=None, http_status=200,
                          body_bytes=65536, elapsed_ms=20, completion_ms=20)
                     for index in range(200)]
        self.short_results = dict(success_count=200, failure_count=0,
                                  never_started_count=0, cancelled_count=0, late_start_count=0)
        self.bulk_results = dict(body_bytes=110000000, post_warmup_body_bytes=100000000,
                                 total_received_bytes=120000000, elapsed_s=120,
                                 http_status=200, post_warmup_goodput_mbps=8,
                                 overall_goodput_mbps=8, server_log_check="matched",
                                 reason=None, connection_error=None, warnings=[])
        evidence_file = self.root / "snapshots.txt"
        evidence_file.write_text("Fixture only: not real lab evidence.\n")
        self.evidence = evidence_template()
        self.evidence.update(run_id=self.run["run_id"], reviewer="test reviewer",
                             d1_approval="fixture Kasra review", d2_approval="fixture Nima review",
                             configuration_matches=True, shared_origin_verified=True,
                             evidence_complete=True, loss_stage_no_overflow=True,
                             activation_window_verified=True, seed_verified=True,
                             artifacts=[str(evidence_file)],
                             queue_drop_delta=0, netem_drop_delta=0,
                             counter_window={"start_s": 0, "end_s": 121})
        self.evidence["baseline"].update(verified=True, reference=str(evidence_file),
                                        case="owned", rate_plausible=True,
                                        snapshots=self.snapshot_paths("owned"))

    def snapshot_paths(self, case):
        paths = {}
        for second in (10, 20, 60, 100, 110):
            path = self.root / f"{case}-{second}.txt"
            if not path.exists():
                path.write_text(snapshot_text(second, case))
            paths[str(second)] = str(path)
        return paths

    def write_pair(self, **overrides):
        spec = replace(short.get_plugin(), name="pair",
                       streams=(short.STREAM, bulk.BULK_STREAM))
        for row in self.rows:
            suffix = row["request_id"].rsplit("-", 1)[-1]
            if suffix.startswith("s") and suffix[1:].isdigit():
                row["request_id"] = self.run["run_id"] + "-" + suffix
        short_config = asdict(short.ShortConfig(server_url=self.run["pair_argv"][5], origin_s=123,
                                               request_id_prefix=self.run["run_id"] + "-"))
        bulk_config = asdict(bulk.BulkConfig(server_url=self.run["pair_argv"][5], load=self.run["load"],
                                           request_id=self.run["run_id"], start_monotonic=123))
        bulk_config["server_log"] = self.run["server_log"]
        with Path(self.run["server_log"]).open("w", newline="") as handle:
            log = csv.DictWriter(handle, LOG_COLUMNS)
            log.writeheader()
            for row in self.rows:
                log.writerow(dict(endpoint="/short", request_id=row["request_id"],
                                  query=urlencode({"id": row["request_id"], "size": 65536}),
                                  status=200, content_length=65536, sent_bytes=65536,
                                  outcome="complete", received_s=10, finished_s=10.02))
        short_config.update(overrides.pop("short_config", {}))
        bulk_config.update(overrides.pop("bulk_config", {}))
        writer = OutputWriter(spec, results_dir=self.root / "pairs", label=self.run["run_id"],
                              common_config={"start_monotonic": 123},
                              plugin_config={"short": short_config, "bulk": bulk_config})
        for row in self.rows:
            writer.emit("short_requests", row)
        result = {"clients": {"short": dict(status="success", results=self.short_results),
                              "bulk": dict(status="success", results=self.bulk_results)}}
        result.update(overrides.pop("results", {}))
        writer.finalize(PluginResult(overrides.pop("status", RunStatus.SUCCESS),
                                     overrides.pop("stop_reason", None), result),
                        warnings=overrides.pop("warnings", []))
        self.assertFalse(overrides)
        return writer.artifact_dir / "summary.json"

    def evaluate(self, path=None):
        return evaluate(self.plan, self.run["run_id"], path or self.write_pair(), self.evidence)


class EvaluationTests(EvaluationFixture):
    def test_real_core_output_is_accepted(self):
        record = self.evaluate()
        self.assertTrue(record["accepted"], record["rejection_reasons"])
        self.assertNotEqual(record["run_id"], record["core_run_id"])
        self.assertEqual(record["p95_success_ms"], 20)
        self.assertEqual(record["p95_timeout_penalized_ms"], 20)
        self.assertEqual(record["attempted_count"], 200)
        self.assertEqual(record["baseline_link_mbps"], 10)
        self.assertIsNone(record["observed_loss_stage_fraction"])

    def test_short_log_is_checked_independently_of_bulk(self):
        for corruption, reason in (("missing", "missing"), ("duplicate", "ambiguous"),
                                   ("foreign", "ambiguous"), ("bytes", "mismatch"),
                                   ("fault", "mismatch"), ("status", "mismatch"),
                                   ("empty", "unavailable"), ("absent", "unavailable")):
            with self.subTest(corruption=corruption):
                summary = self.write_pair()
                log_path = Path(self.run["server_log"])
                with log_path.open(newline="") as handle:
                    records = list(csv.DictReader(handle))
                if corruption == "missing":
                    records.pop()
                elif corruption == "duplicate":
                    records.append(records[0])
                elif corruption == "foreign":
                    records[0]["request_id"] = "other-attempt-s0"
                elif corruption == "bytes":
                    records[0]["sent_bytes"] = "1"
                elif corruption == "status":
                    records[0]["status"] = "503"
                elif corruption == "fault":
                    records[0]["query"] += "&fault=reset"
                with log_path.open("w", newline="") as handle:
                    writer = csv.DictWriter(handle, LOG_COLUMNS)
                    writer.writeheader()
                    writer.writerows(records)
                if corruption == "empty":
                    log_path.write_text("")
                elif corruption == "absent":
                    log_path.unlink()
                record = self.evaluate(summary)
                self.assertIn("short_server_log_" + reason, record["rejection_reasons"])
                self.assertEqual(self.bulk_results["server_log_check"], "matched")

    def test_missing_failed_request_log_remains_an_operational_outcome(self):
        self.rows[-1].update(status="failed", reason="timeout", completion_ms=None)
        self.short_results.update(success_count=199, failure_count=1)
        summary = self.write_pair()
        path = Path(self.run["server_log"])
        lines = path.read_text().splitlines(keepends=True)
        path.write_text("".join(lines[:-1]))
        record = self.evaluate(summary)
        self.assertTrue(record["accepted"], record["rejection_reasons"])
        self.assertEqual(record["failure_count"], 1)

    def test_raw_baseline_failures_cannot_be_overridden_by_manual_numbers(self):
        paths = self.evidence["baseline"]["snapshots"]
        self.evidence["baseline"].update(tx_start_bytes=0, tx_end_bytes=125000000,
                                         start_s=10, end_s=110,
                                         interior_backlog_bytes=[1000, 1000, 1000])
        for corruption in ("rate", "backlog", "reset", "drop_reset", "wrong_router", "missing"):
            originals = {key: Path(value).read_text() for key, value in paths.items()}
            with self.subTest(corruption=corruption):
                if corruption == "rate":
                    Path(paths["110"]).write_text(snapshot_text(110, tx_bytes=120000000))
                elif corruption == "backlog":
                    for second in (20, 60):
                        Path(paths[str(second)]).write_text(snapshot_text(second, backlog=0))
                elif corruption == "reset":
                    Path(paths["60"]).write_text(snapshot_text(60, tx_bytes=0))
                elif corruption == "drop_reset":
                    Path(paths["20"]).write_text(snapshot_text(20, drops=1))
                elif corruption == "wrong_router":
                    Path(paths["60"]).write_text(snapshot_text(60, "unowned"))
                else:
                    Path(paths["60"]).unlink()
                self.assertIn("clean_heavy_drop_tail_baseline_unverified",
                              self.evaluate()["rejection_reasons"])
            for key, value in originals.items():
                Path(paths[key]).write_text(value)

    def test_operational_failures_are_outcomes_not_rejections(self):
        for row in self.rows[-20:]:
            row.update(status="failed", reason="timeout", completion_ms=None)
        self.short_results.update(success_count=180, failure_count=20)
        record = self.evaluate()
        self.assertTrue(record["accepted"], record["rejection_reasons"])
        self.assertEqual(record["p95_success_ms"], 20)
        self.assertEqual(record["p95_timeout_penalized_ms"], 3000)
        self.assertEqual(record["failure_rate"], 0.1)
        self.assertEqual(record["failure_reasons"], {"timeout": 20})

    def test_all_failures_keep_null_success_p95(self):
        for row in self.rows:
            row.update(status="failed", reason="connection_error", completion_ms=None)
        self.short_results.update(success_count=0, failure_count=200)
        record = self.evaluate()
        self.assertTrue(record["accepted"], record["rejection_reasons"])
        self.assertIsNone(record["p95_success_ms"])
        self.assertEqual(record["p95_timeout_penalized_ms"], 3000)
        self.assertEqual(record["failure_rate"], 1)

    def test_late_cancelled_duplicate_and_missing_rows(self):
        mutations = ("late", "cancelled", "duplicate", "missing", "wrong_id")
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                original = self.rows.copy()
                first = self.rows[0].copy()
                if mutation == "late":
                    self.rows[0] = dict(first, start_lateness_ms=100.001)
                elif mutation == "cancelled":
                    self.rows[0] = dict(first, status="cancelled", completion_ms=None)
                elif mutation == "duplicate":
                    self.rows[-1] = self.rows[0]
                elif mutation == "missing":
                    self.rows = self.rows[:-1]
                else:
                    self.rows[0] = dict(first, request_id="unexpected")
                record = self.evaluate()
                self.assertFalse(record["accepted"])
                self.assertTrue(any("short_" in reason for reason in record["rejection_reasons"]))
                self.rows = original

    def test_exact_lateness_boundary(self):
        self.rows[0]["start_lateness_ms"] = 100
        self.assertTrue(self.evaluate()["accepted"])

    def test_d3_d4_config_mismatch(self):
        for overrides in (dict(short_config={"request_timeout_ms": 4000}),
                          dict(short_config={"fault_trial": True}),
                          dict(bulk_config={"measurement_seconds": 100}),
                          dict(bulk_config={"load": "heavy"}),
                          dict(bulk_config={"server_url": "http://wrong"})):
            with self.subTest(overrides=overrides):
                record = self.evaluate(self.write_pair(**overrides))
                self.assertIn("configuration_mismatch", record["rejection_reasons"])
        record = self.evaluate(self.write_pair(short_config={"origin_s": 124}))
        self.assertIn("shared_origin_mismatch", record["rejection_reasons"])

    def test_d4_early_ends_and_normal_close_boundaries(self):
        for elapsed, accepted, null_goodput in ((109.99, False, True), (110, False, False),
                                              (118.99, False, False), (119, True, False),
                                              (121, True, False), (123, True, False),
                                              (123.01, False, False)):
            with self.subTest(elapsed=elapsed):
                self.bulk_results["elapsed_s"] = elapsed
                record = self.evaluate()
                self.assertEqual(record["accepted"], accepted, record["rejection_reasons"])
                self.assertEqual(record["overall_goodput_mbps"] is None, null_goodput)
                if null_goodput:
                    self.assertIn("bulk_ended_early", record["rejection_reasons"])

    def test_server_log_required_and_warnings_retained(self):
        self.bulk_results["server_log_check"] = "not_checked"
        record = self.evaluate(self.write_pair(warnings=["bulk:early_eof"]))
        self.assertIn("bulk_server_log_not_matched", record["rejection_reasons"])
        self.assertIn("bulk:early_eof", record["warnings"])

    def test_goodput_window_consistency(self):
        self.bulk_results["post_warmup_goodput_mbps"] = 9
        self.assertIn("bulk_byte_window_mismatch", self.evaluate()["rejection_reasons"])

    def test_interrupted_pair_with_client_exception_remains_an_attempt(self):
        path = self.write_pair(status=RunStatus.FAILED, stop_reason="plugin_exception",
                               results={"clients": {"short": dict(status="failed", results={}),
                                                    "bulk": dict(status="interrupted", results={})}})
        record = self.evaluate(path)
        self.assertFalse(record["accepted"])
        self.assertIn("pair_failed", record["rejection_reasons"])
        self.assertEqual(record["pair_stop_reason"], "plugin_exception")
        self.assertIsNone(record["overall_goodput_mbps"])

    def test_missing_approval_and_evidence_rejects_not_fabricates(self):
        for field in ("d1_approval", "d2_approval", "reviewer", "artifacts", "evidence_complete",
                      "configuration_matches", "activation_window_verified", "seed_verified",
                      "loss_stage_no_overflow", "shared_origin_verified", "netem_drop_delta"):
            with self.subTest(field=field):
                old = self.evidence[field]
                self.evidence[field] = None
                record = self.evaluate()
                self.assertFalse(record["accepted"])
                self.evidence[field] = old

    def test_baseline_requires_right_location_saturation_backlog_and_review(self):
        for field, value in (("case", "unowned"), ("verified", False), ("rate_plausible", False),
                             ("reference", "absent"), ("snapshots", {})):
            with self.subTest(field=field):
                old = self.evidence["baseline"][field]
                self.evidence["baseline"][field] = value
                self.assertIn("clean_heavy_drop_tail_baseline_unverified",
                              self.evaluate()["rejection_reasons"])
                self.evidence["baseline"][field] = old

    def test_loss_limited_nonzero_run_is_not_rejected_for_low_goodput(self):
        self.run = self.plan["runs"][2]
        self.evidence.update(run_id=self.run["run_id"], loss_limited=True,
                             loss_limited_reason="reviewed clean baseline, TCP limited under loss")
        self.bulk_results.update(overall_goodput_mbps=0.8, post_warmup_goodput_mbps=0.8,
                                 body_bytes=11000000, post_warmup_body_bytes=10000000)
        record = self.evaluate()
        self.assertTrue(record["accepted"], record["rejection_reasons"])
        self.assertTrue(record["loss_limited"])
        self.evidence["loss_limited_reason"] = None
        self.assertIn("unsupported_loss_limited_classification", self.evaluate()["rejection_reasons"])

    def test_zero_control_cannot_be_classified_as_external_loss_limited(self):
        self.evidence.update(loss_limited=True, loss_limited_reason="not supported")
        self.assertIn("unsupported_loss_limited_classification", self.evaluate()["rejection_reasons"])

    def test_counter_fraction_and_validation(self):
        for entering, expected in ((None, None), (0, None), (1000, 0.01)):
            self.evidence.update(netem_drop_delta=10, entering_packet_delta=entering)
            self.assertEqual(self.evaluate()["observed_loss_stage_fraction"], expected)
        self.evidence["entering_packet_delta"] = 2
        self.assertIn("inconsistent_loss_stage_counters", self.evaluate()["rejection_reasons"])
        self.evidence["netem_drop_delta"] = -1
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_unowned_needs_downstream_counter(self):
        self.run = self.plan["runs"][12]
        self.evidence["run_id"] = self.run["run_id"]
        self.evidence["baseline"]["case"] = "unowned"
        self.evidence["baseline"]["snapshots"] = self.snapshot_paths("unowned")
        self.assertIn("missing_drop_counter_deltas", self.evaluate()["rejection_reasons"])
        self.evidence["downstream_drop_delta"] = 0
        self.assertTrue(self.evaluate()["accepted"])

    def test_relative_artifacts_resolve_against_evidence_file(self):
        evidence_path = self.root / "review.json"
        self.evidence["artifacts"] = ["snapshots.txt"]
        self.evidence["baseline"]["reference"] = "snapshots.txt"
        self.evidence["baseline"]["snapshots"] = {
            key: Path(value).name for key, value in self.evidence["baseline"]["snapshots"].items()}
        record = evaluate(self.plan, self.run["run_id"], self.write_pair(), self.evidence,
                          evidence_path=evidence_path)
        self.assertTrue(record["accepted"], record["rejection_reasons"])

    def test_reject_unsafe_paths_nonfinite_json_and_unsupported_schema(self):
        for kind in ("stream_path", "version", "plugin", "identity", "nan"):
            with self.subTest(kind=kind):
                path = self.write_pair()
                data = read_json(path)
                if kind == "stream_path":
                    data["streams"][0]["path"] = "../../outside.csv"
                elif kind == "version":
                    data["schema_version"] = "2.0"
                elif kind == "plugin":
                    data["plugin"]["name"] = "short"
                elif kind == "identity":
                    data["run_id"] = "other"
                else:
                    data["results"]["bad"] = float("nan")
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    self.evaluate(path)


class SummaryTests(EvaluationFixture):
    def make_attempt(self, run, value=20, accepted=True):
        self.run = run
        self.evidence["run_id"] = run["run_id"]
        self.evidence["baseline"]["case"] = run["case"]
        self.evidence["baseline"]["snapshots"] = self.snapshot_paths(run["case"])
        self.evidence["downstream_drop_delta"] = 0
        for row in self.rows:
            row.update(completion_ms=value, elapsed_ms=value)
        record = self.evaluate()
        if not accepted:
            record.update(accepted=False, rejection_reasons=["test_rejection"])
        return record

    def test_matched_controls_own_policy_and_repetition_and_peer(self):
        zero_tail, zero_codel, loss_tail, loss_codel = self.plan["runs"][:4]
        records = [self.make_attempt(zero_tail, 20), self.make_attempt(zero_codel, 10),
                   self.make_attempt(loss_tail, 40), self.make_attempt(loss_codel, 30)]
        report = summarize(self.plan, records)
        rows = report["rows"]
        self.assertEqual(rows[2]["zero_control_run_id"], zero_tail["run_id"])
        self.assertEqual(rows[3]["zero_control_run_id"], zero_codel["run_id"])
        self.assertEqual(rows[2]["p95_success_ms_delta_vs_zero"], 20)
        self.assertEqual(rows[2]["p95_success_ms_pct_vs_zero"], 100)
        self.assertEqual(rows[3]["p95_success_ms_pct_vs_zero"], 200)
        self.assertEqual(rows[2]["p95_success_ms_delta_vs_other_policy"], 10)
        self.assertIsNone(rows[2]["failure_rate_pct_vs_zero"])
        self.assertFalse(report["complete"])
        self.assertEqual(len(report["missing_attempt_ids"]), 50)
        self.assertEqual(len(report["cells"]), 18)

    def test_missing_or_rejected_control_does_not_compare(self):
        records = [self.make_attempt(self.plan["runs"][0], accepted=False),
                   self.make_attempt(self.plan["runs"][2])]
        report = summarize(self.plan, records)
        self.assertIsNone(report["rows"][1]["zero_control_run_id"])
        self.assertIsNone(report["rows"][1]["p95_success_ms_delta_vs_zero"])
        self.assertEqual(report["cells"][0]["rejected_count"], 1)
        self.assertEqual(report["cells"][0]["rejected_attempts"][0]["reasons"], ["test_rejection"])

    def test_three_values_median_range_not_pooled(self):
        runs = [run for run in self.plan["runs"] if run["case"] == "owned" and run["load"] == "light"
                and run["policy"] == "drop-tail" and run["loss_percent"] == 0]
        report = summarize(self.plan, [self.make_attempt(run, value) for run, value in zip(runs, (10, 40, 20))])
        stats = report["cells"][0]["statistics"]["p95_success_ms"]
        self.assertEqual(stats, dict(values=[10, 40, 20], median=20, minimum=10, maximum=40))
        self.assertTrue(report["cells"][0]["complete"])

    def test_complete_campaign(self):
        records = [self.make_attempt(run) for run in self.plan["runs"]]
        report = summarize(self.plan, records)
        self.assertTrue(report["complete"])
        self.assertFalse(report["missing_attempt_ids"])
        self.assertEqual(len(report["rows"]), 54)

    def test_replacement_retains_rejected_attempt(self):
        first = self.make_attempt(self.run, accepted=False)
        self.plan = retry_plan(self.plan, self.run["run_id"])
        replacement = self.make_attempt(self.plan["runs"][-1])
        report = summarize(self.plan, [first, replacement])
        self.assertEqual(len(report["rows"]), 2)
        self.assertEqual(report["rows"][1]["replaces"], first["run_id"])
        self.assertEqual(report["cells"][0]["accepted_count"], 1)
        self.assertEqual(report["cells"][0]["rejected_count"], 1)

    def test_duplicate_attempt_or_two_accepted_replacements_rejected(self):
        record = self.make_attempt(self.run)
        with self.assertRaises(ValueError):
            summarize(self.plan, [record, record])
        self.plan = retry_plan(self.plan, self.run["run_id"])
        replacement = self.make_attempt(self.plan["runs"][-1])
        with self.assertRaises(ValueError):
            summarize(self.plan, [record, replacement])
        replacement["campaign_id"] = "other"
        with self.assertRaises(ValueError):
            summarize(self.plan, [replacement])

    def test_separate_tables_null_encoding_and_svg(self):
        report = summarize(self.plan, [self.make_attempt(self.run)])
        target = self.root / "drop-results.csv"
        write_table(target, report["rows"])
        with target.open(newline="") as handle:
            row = next(csv.DictReader(handle))
        self.assertEqual(row["observed_loss_stage_fraction"], r"\N")
        self.assertEqual(row["loss_percent"], "0")
        self.assertEqual(row["accepted"], "true")
        write_json(self.root / "report.json", report)
        self.assertEqual(read_json(self.root / "report.json"), report)
        with self.assertRaises(FileExistsError):
            write_table(target, report["rows"])
        write_plots(self.root, report)
        plots = list(self.root.glob("*.svg"))
        self.assertEqual(len(plots), 12)
        for plot in plots:
            ElementTree.parse(plot)
