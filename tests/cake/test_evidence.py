import json
from pathlib import Path
import re
import tempfile
import unittest

from netbench.cake.evidence import parse_router, verify_evidence
from netbench.cake.plan import build_plan
from netbench.experiments.snapshot import CHECKPOINTS, OWNED
from .fixtures import find_attempt, make_evidence, router_output


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = build_plan()

    def test_positive_evidence_all_conditions_uses_both_routers(self):
        for attempt in self.plan["attempts"]:
            directory = self.root / attempt["run_id"]
            make_evidence(directory, attempt)
            result = verify_evidence(directory, attempt)
            self.assertTrue(result["verified"], result)
            self.assertEqual(set(result["routers"]), {"acn-owned", "acn-unowned"})
            self.assertEqual(result["relocation_candidate"],
                             attempt["policy"] == "cake" and attempt["scenario"] == "unowned")

    def test_cake_parser_rejects_wrong_settings_and_uses_leaf_not_tins(self):
        attempt = find_attempt(self.plan)
        text = router_output(10, OWNED, attempt)
        parsed = parse_router(text + "\n  Tin 0 sent 999999999 bytes\n", OWNED, attempt)
        self.assertEqual(parsed["leaf_bytes"], int(10 * 9 * 0.97 * 1000000 / 8))
        for old, new in (("9Mbit", "10Mbit"), ("flows", "triple-isolate"),
                         ("nonat", "nat"), ("overhead 0", "overhead 38"),
                         ("rtt 100ms", "rtt 20ms"), ("no-ack-filter", "ack-filter"),
                         ("raw", "atm"), ("split-gso", ""),
                         ("namespace=acn-owned", "namespace=wrong")):
            with self.subTest(new=new), self.assertRaises(ValueError):
                parse_router(text.replace(old, new), OWNED, attempt)

    def test_precise_bandwidth_requires_matching_json_when_tc_truncates(self):
        attempt = find_attempt(build_plan([8, 9.999992]), rate=9.999992)
        text = re.sub(r"bandwidth \S+", "bandwidth 9999Kbit", router_output(10, OWNED, attempt))
        with self.assertRaisesRegex(ValueError, "bandwidth"):
            parse_router(text, OWNED, attempt)
        config = [dict(kind="cake", handle="10:", root=True, options=dict(bandwidth=1249999))]
        header = text + "\n--- tc -j qdisc ---\n"
        parse_router(header + json.dumps(config) + "\nsnapshot_end_utc=...", OWNED, attempt)
        config[0]["options"]["bandwidth"] = 1250000
        with self.assertRaisesRegex(ValueError, "bandwidth"):
            parse_router(header + json.dumps(config), OWNED, attempt)

    def test_cake_needs_activity_not_a_standing_queue(self):
        attempt = find_attempt(self.plan)
        make_evidence(self.root, attempt)
        for checkpoint in CHECKPOINTS:
            path = self.root / f"{checkpoint}-acn-owned.txt"
            path.write_text(path.read_text().replace("backlog 100b 1p", "backlog 0b 0p"))
        self.assertTrue(verify_evidence(self.root, attempt)["verified"])
        for checkpoint in CHECKPOINTS:
            path = self.root / f"{checkpoint}-acn-owned.txt"
            path.write_text(path.read_text().replace(f"dropped {checkpoint},", "dropped 0,"))
        self.assertIn("no_owned_queue_or_shaper_activity", verify_evidence(self.root, attempt)["reasons"])

    def test_downstream_queue_or_drops_disprove_relocation(self):
        attempt = find_attempt(self.plan)
        make_evidence(self.root, attempt, downstream_busy=True)
        result = verify_evidence(self.root, attempt)
        self.assertFalse(result["relocation_candidate"])
        self.assertIn("downstream_queue_not_relieved", result["reasons"])

    def test_missing_failed_late_reset_and_configuration_drift_rejected(self):
        attempt = find_attempt(self.plan)
        for mutation in ("missing", "failed", "late", "nan", "reset", "drift", "path"):
            make_evidence(self.root, attempt)
            path = self.root / "snapshots.json"
            metadata = json.loads(path.read_text())
            row = metadata["records"][-1]
            if mutation == "missing":
                metadata["records"].pop()
            elif mutation == "failed":
                row["returncode"] = 1
            elif mutation == "late":
                row["finished_s"] += 8
            elif mutation == "nan":
                metadata["origin"] = float("nan")
            elif mutation == "path":
                row["stdout"] = "../outside.txt"
            else:
                raw = self.root / row["stdout"]
                text = raw.read_text()
                text = re.sub(r"Sent \d+ bytes", "Sent 1 bytes", text) if mutation == "reset" else text.replace("10Mbit", "20Mbit")
                raw.write_text(text)
            path.write_text(json.dumps(metadata))
            with self.subTest(mutation=mutation):
                self.assertFalse(verify_evidence(self.root, attempt)["verified"])

    def test_underload_overcap_and_router_rate_disagreement(self):
        attempt = find_attempt(self.plan)
        for factor in (0.5, 1.2):
            for namespace in ("acn-owned", "acn-unowned"):
                make_evidence(self.root, attempt)
                for checkpoint in CHECKPOINTS:
                    path = self.root / f"{checkpoint}-{namespace}.txt"
                    text = re.sub(r"Sent (\d+) bytes",
                                  lambda match: f"Sent {int(int(match[1]) * factor)} bytes",
                                  path.read_text())
                    path.write_text(text)
                with self.subTest(factor=factor, namespace=namespace):
                    result = verify_evidence(self.root, attempt)
                    self.assertFalse(result["verified"])
                    self.assertIn("router_rates_disagree", result["reasons"])

    def test_baseline_requires_persistent_queue_on_expected_router(self):
        for scenario in ("owned", "unowned"):
            attempt = find_attempt(self.plan, scenario, "drop-tail")
            make_evidence(self.root, attempt)
            namespace = "acn-" + scenario
            for checkpoint in CHECKPOINTS:
                path = self.root / f"{checkpoint}-{namespace}.txt"
                path.write_text(path.read_text().replace("backlog 100b 1p", "backlog 0b 0p"))
            result = verify_evidence(self.root, attempt)
            self.assertIn("baseline_without_persistent_backlog", result["reasons"])

    def test_link_leaf_tolerance_covers_accounting_difference_not_real_mismatch(self):
        for scenario in ("owned", "unowned"):
            for policy in ("drop-tail", "codel", "cake"):
                attempt = find_attempt(self.plan, scenario, policy)
                cap = attempt["cake_mbps"] or 10
                for fraction in (0.029, -0.029, 0.051, -0.051):
                    make_evidence(self.root, attempt)
                    for checkpoint in CHECKPOINTS:
                        for namespace in ("acn-owned", "acn-unowned"):
                            path = self.root / f"{checkpoint}-{namespace}.txt"
                            delta = int(checkpoint * fraction * cap * 1000000 / 8)
                            text = re.sub(r"(TX:\s+bytes[^\n]*\n\s*)(\d+)",
                                          lambda match: match[1] + str(int(match[2]) + delta),
                                          path.read_text())
                            path.write_text(text)
                    result = verify_evidence(self.root, attempt)
                    with self.subTest(scenario=scenario, policy=policy, fraction=fraction):
                        self.assertEqual(result["verified"], abs(fraction) < 0.05, result)
                        stats = result["routers"]["acn-owned"]
                        self.assertAlmostEqual(stats["link_leaf_delta_mbps"], fraction * cap, places=6)
                        self.assertAlmostEqual(stats["link_leaf_tolerance_mbps"], 0.05 * cap)
