import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

from netbench.experiments.snapshot import (
    CHECKPOINTS, OWNED, UNOWNED, collect, parse_snapshot, verify_bottleneck,
)
from .fixtures import change_json, evidence, router_text


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_parser_selects_leaf_not_parent_or_class(self):
        parsed = parse_snapshot(router_text(10), OWNED, "drop-tail")
        self.assertEqual(parsed["tx_bytes"], 11875000)
        self.assertEqual(parsed["leaf_bytes"], 11875000)
        self.assertEqual(parsed["drops"], 10)
        self.assertEqual(parsed["backlog_bytes"], 100)
        self.assertEqual(parsed["burst_bytes"], 1600)
        parse_snapshot(router_text(10, shaped=False), OWNED, "drop-tail", False)
        parse_snapshot(router_text(10, policy="codel"), OWNED, "codel")
        parse_snapshot(router_text(10, policy="codel", shaped=False), OWNED, "codel", False)

    def test_configuration_rejections(self):
        text = router_text(10)
        alternatives = (text.replace("10Mbit", "20Mbit"), text.replace("limit 100p", "limit 200p"),
                        text.replace("default 0x1", "default 0x2"),
                        text.replace("acn-owned", "acn-unowned"),
                        text.replace("class htb 1:1", "class htb 1:2"))
        for candidate in alternatives:
            with self.subTest(candidate=candidate):
                with self.assertRaises(ValueError):
                    parse_snapshot(candidate, OWNED, "drop-tail")
        for option in ("ecn", "target 10ms", "interval 200ms"):
            candidate = router_text(10, policy="codel")
            candidate = candidate.replace("target 5.0ms", option) if option != "interval 200ms" else candidate.replace("interval 100.0ms", option)
            with self.assertRaises(ValueError):
                parse_snapshot(candidate, OWNED, "codel")

    def test_codel_time_units_and_decimal_formats(self):
        for target, interval in (("5.0ms", "100.0ms"), ("5ms", "100ms"),
                                 ("5000us", "100000us"), ("0.005s", "0.1s"),
                                 ("5000000ns", "100ms")):
            for shaped in (False, True):
                with self.subTest(target=target, interval=interval, shaped=shaped):
                    text = router_text(10, policy="codel", shaped=shaped)
                    text = text.replace("5.0ms", target).replace("100.0ms", interval)
                    parsed = parse_snapshot(text, OWNED, "codel", shaped)
                    self.assertEqual(parsed["tx_bytes"], 11875000)
                    self.assertEqual(parsed["leaf_bytes"], 11875000)
                    self.assertEqual(parsed["drops"], 10)

    def test_codel_rejects_wrong_or_malformed_durations(self):
        for field, value in (("target", "5.01ms"), ("target", "5us"),
                             ("interval", "100.01ms"), ("interval", "100us"),
                             ("target", "5msjunk"), ("target", "5"),
                             ("target", "NaNms"), ("interval", "-100ms")):
            with self.subTest(field=field, value=value):
                text = router_text(10, policy="codel")
                original = "5.0ms" if field == "target" else "100.0ms"
                with self.assertRaises(ValueError):
                    parse_snapshot(text.replace(original, value), OWNED, "codel")

    def test_codel_requires_unique_timings_and_no_ecn(self):
        text = router_text(10, policy="codel")
        for replacement in ("", "target 5.0ms target 5ms", "target 5.0ms ecn"):
            with self.subTest(replacement=replacement):
                with self.assertRaises(ValueError):
                    parse_snapshot(text.replace("target 5.0ms", replacement), OWNED, "codel")
        parse_snapshot(text.replace("target 5.0ms", "target 5.0ms noecn"), OWNED, "codel")

    def test_equivalent_codel_time_formats_do_not_change_configuration(self):
        evidence(self.root, policy="codel")
        path = self.root / "60-acn-owned.txt"
        path.write_text(path.read_text().replace("5.0ms", "5000us")
                        .replace("100.0ms", "0.1s"))
        result = verify_bottleneck(self.root, "owned", "codel")
        self.assertTrue(result["verified"], result)

    def test_saturated_baseline_and_zero_drops_valid(self):
        evidence(self.root)
        result = verify_bottleneck(self.root, "owned")
        self.assertTrue(result["verified"], result)
        self.assertAlmostEqual(result["tx_mbps"], 9.5)
        self.assertEqual(result["backlog_nonzero_count"], 3)
        self.assertEqual(result["leaf_drop_delta"], 100)
        for path in self.root.glob("*.txt"):
            path.write_text(path.read_text().replace(f"dropped {int(path.name.split('-')[0])},", "dropped 0,"))
        self.assertTrue(verify_bottleneck(self.root, "owned")["verified"])

    def test_low_rate_and_backlog_and_overspeed(self):
        for rate, backlog, reason in ((8.9, 100, "tx_rate_below_9_mbps"),
                                     (9.5, 0, "insufficient_persistent_backlog"),
                                     (12, 100, "tx_rate_exceeds_cap_and_burst")):
            with self.subTest(rate=rate, backlog=backlog):
                evidence(self.root, rate=rate, backlog=backlog)
                self.assertIn(reason, verify_bottleneck(self.root, "owned")["reasons"])
        evidence(self.root, policy="codel", rate=6, backlog=0)
        self.assertTrue(verify_bottleneck(self.root, "owned", "codel", require_saturation=False)["verified"])

    def test_backlog_two_of_three_and_rate_boundary(self):
        evidence(self.root, rate=9)
        path = self.root / "20-acn-owned.txt"
        path.write_text(path.read_text().replace("backlog 100b 1p", "backlog 0b 0p"))
        result = verify_bottleneck(self.root, "owned")
        self.assertTrue(result["verified"], result)
        self.assertEqual(result["backlog_nonzero_count"], 2)
        path = self.root / "60-acn-owned.txt"
        path.write_text(path.read_text().replace("backlog 100b 1p", "backlog 0b 0p"))
        self.assertFalse(verify_bottleneck(self.root, "owned")["verified"])

    def test_actual_times_not_assumed_intervals(self):
        evidence(self.root, rate=9.5)
        def mutate(value):
            value["records"][-1].update(started_s=114, finished_s=114.02)
        change_json(self.root / "snapshots.json", mutate)
        result = verify_bottleneck(self.root, "owned")
        self.assertAlmostEqual(result["tx_mbps"], 9.5 * 100 / 104)
        self.assertTrue(result["verified"], result)

    def test_counter_reset_configuration_change_or_failed_snapshot(self):
        for kind in ("tx", "leaf", "drops", "config", "exit", "missing", "late"):
            evidence(self.root)
            path = self.root / "60-acn-owned.txt"
            if kind in ("tx", "leaf"):
                text = path.read_text()
                path.write_text(text.replace("71250000", "1", 1) if kind == "leaf" else
                                text.replace("    71250000 100", "    1 100"))
            elif kind == "drops":
                path.write_text(path.read_text().replace("dropped 60,", "dropped 0,"))
            elif kind == "config":
                path.write_text(path.read_text().replace("pfifo 10:", "pfifo 20:"))
            elif kind == "exit":
                change_json(self.root / "snapshots.json", lambda value: value["records"][2].update(returncode=1))
            elif kind == "missing":
                change_json(self.root / "snapshots.json", lambda value: value["records"].pop())
            else:
                change_json(self.root / "snapshots.json", lambda value: value["records"][2].update(finished_s=70))
            with self.subTest(kind=kind):
                self.assertFalse(verify_bottleneck(self.root, "owned")["verified"])

    def test_unowned_requires_downstream_counters_and_fixed_drop_tail(self):
        evidence(self.root, "unowned", "codel")
        result = verify_bottleneck(self.root, "unowned", "codel")
        self.assertTrue(result["verified"], result)
        self.assertAlmostEqual(result["tx_mbps"], 9.5)
        path = self.root / "60-acn-unowned.txt"
        path.write_text(path.read_text().replace("pfifo", "codel"))
        self.assertFalse(verify_bottleneck(self.root, "unowned", "codel")["verified"])
        evidence(self.root, "unowned", "codel")
        change_json(self.root / "snapshots.json", lambda value: value.update(
            records=[record for record in value["records"] if record["namespace"] == "acn-owned"]))
        self.assertFalse(verify_bottleneck(self.root, "unowned", "codel")["verified"])

    def test_collector_schedule_stream_separation_and_exit_codes(self):
        now = [1000]
        calls = []
        def sleep(delay):
            now[0] += delay
        def run(command, **kwargs):
            calls.append((now[0], command))
            kwargs["stdout"].write("raw output")
            kwargs["stderr"].write("warning")
            now[0] += 0.02
            return Mock(returncode=1 if len(calls) == 3 else 0)
        records = collect(self.root, 1000, "unowned", clock=lambda: now[0], sleep=sleep, run=run)
        self.assertEqual(len(records), 10)
        for index, checkpoint in enumerate(CHECKPOINTS):
            self.assertAlmostEqual(calls[2 * index][0], 1000 + checkpoint)
            self.assertEqual(calls[2 * index][1][-2:], list(OWNED))
            self.assertEqual(calls[2 * index + 1][1][-2:], list(UNOWNED))
        self.assertEqual(records[2]["returncode"], 1)
        for record in records:
            self.assertEqual((self.root / record["stdout"]).read_text(), "raw output")
            self.assertEqual((self.root / record["stderr"]).read_text(), "warning")
        self.assertEqual(json.loads((self.root / "snapshots.json").read_text())["origin"], 1000)

    def test_command_timeout_is_retained_and_cancel_stops_collection(self):
        records = collect(self.root, 0, "owned", clock=lambda: 0, sleep=lambda delay: None,
                          run=Mock(side_effect=subprocess.TimeoutExpired("bash", 5)))
        self.assertTrue(all(record["returncode"] is None for record in records))
        self.assertTrue((self.root / records[0]["stderr"]).read_text())
        cancel = Mock()
        cancel.wait.return_value = True
        self.assertEqual(collect(self.root, 0, "owned", cancel=cancel), [])
