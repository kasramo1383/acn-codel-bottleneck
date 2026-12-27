import json
import unittest

from netbench.ecn.counters import nstat, nstat_delta, router
from netbench.ecn.profile import RedProfile, make_plan
from tests.ecn.fixtures import nstat_raw, router_record


class CounterTests(unittest.TestCase):
    def parse(self, record, attempt):
        return router(record["qdisc"], record["classes"], record["link"], attempt,
                      RedProfile(), record["configuration"])

    def test_all_six_leaf_profiles_ignore_parent_counters(self):
        for attempt in make_plan(1)["attempts"][:6]:
            with self.subTest(policy=attempt["policy"], mode=attempt["mode"]):
                sample = self.parse(router_record(attempt, 20), attempt)
                self.assertEqual(sample["drops"], 20)
                self.assertEqual(sample["marks"], 20 if attempt["policy"] != "pfifo" and attempt["mode"] == "ecn" else 0)
                self.assertEqual(sample["backlog_packets"], 1)
                self.assertEqual(sample["tx_bytes"], 23750000)

    def test_red_uses_unrounded_json_byte_thresholds(self):
        attempt = make_plan(1)["attempts"][4]
        record = router_record(attempt, 20)
        self.parse(record, attempt)
        config = json.loads(record["configuration"])
        config[0]["options"]["limit"] = 100
        record["configuration"] = json.dumps(config)
        with self.assertRaisesRegex(ValueError, "RED byte"):
            self.parse(record, attempt)

    def test_rejects_bad_effective_configuration_and_missing_statistics(self):
        attempt = make_plan(1)["attempts"][3]
        for key, old, new in (("qdisc", "ecn\n", "noecn\n"),
                              ("qdisc", "limit 100p", "limit 101p"),
                              ("qdisc", "target 5.0ms", "target 6ms"),
                              ("qdisc", "interval 100.0ms", "interval 101ms"),
                              ("qdisc", "ecn_mark", "unavailable"),
                              ("qdisc", "parent 1:1", "parent 2:1"),
                              ("classes", "rate 10Mbit", "rate 100Mbit"),
                              ("classes", " burst 1600b", " burst 3200b"),
                              ("classes", " cburst 1600b", " cburst 3200b"),
                              ("classes", " cburst 1600b", ""),
                              ("link", "TX:", "RX:")):
            record = router_record(attempt, 20)
            record[key] = record[key].replace(old, new)
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.parse(record, attempt)

    def test_red_rejects_missing_or_inconsistent_readback(self):
        attempt = make_plan(1)["attempts"][5]
        record = router_record(attempt, 20)
        original = record["configuration"]
        for field, value in (("probability", None), ("probability", 0.25),
                             ("probability", "0.1"), ("probability", True),
                             ("ecn", False), ("adaptive", True)):
            config = json.loads(original)
            if value is None:
                del config[0]["options"][field]
            else:
                config[0]["options"][field] = value
            record["configuration"] = json.dumps(config)
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, field):
                self.parse(record, attempt)

    def test_red_accepts_tc_precision_for_custom_probability(self):
        attempt = make_plan(1)["attempts"][4]
        red = RedProfile(probability=0.123456789)
        record = router_record(attempt, 20, red)
        config = json.loads(record["configuration"])
        config[0]["options"]["probability"] = 0.123457
        router(record["qdisc"], record["classes"], record["link"], attempt,
               red, json.dumps(config))

    def test_unknown_mark_counter_is_not_zero(self):
        attempt = make_plan(1)["attempts"][5]
        record = router_record(attempt, 20)
        record["qdisc"] = record["qdisc"].replace("marked 20", "missing 20")
        with self.assertRaises(ValueError):
            self.parse(record, attempt)

    def test_nstat_absolute_deltas_and_optional_tcp_counters(self):
        delta = nstat_delta(nstat(nstat_raw(10, 2)), nstat(nstat_raw(30, 7)))
        self.assertEqual(delta["IpExtInECT0Pkts"], 20)
        self.assertEqual(delta["IpExtInCEPkts"], 5)
        self.assertEqual(delta["TcpExtTCPDeliveredCE"], 5)
        self.assertEqual(nstat_delta(nstat(nstat_raw()), nstat(nstat_raw()))["IpExtInCEPkts"], 0)

    def test_missing_reset_duplicate_and_malformed_nstat_fail_closed(self):
        for raw in ("", "IpExtInCEPkts -1 0.0", "counter 1 0\ncounter 2 0", "counter nope 0", "counter 1 nan"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                nstat(raw)
        with self.assertRaises(ValueError):
            nstat_delta(nstat(nstat_raw(10)), nstat(nstat_raw(5)))
        with self.assertRaises(ValueError):
            nstat_delta(nstat("other 0 0"), nstat("other 0 0"))
        with self.assertRaises(ValueError):
            nstat_delta(nstat(nstat_raw()), nstat(nstat_raw() + "new 0 0\n"))

    def test_red_internal_class_does_not_count_as_an_extra_shaper(self):
        for attempt in make_plan(1)["attempts"][4:6]:
            record = router_record(attempt, 20)
            expected = self.parse(record, attempt)
            record["classes"] += ("class red 10:1 parent 1:1\n"
                                  " Sent 999999 bytes 999 pkt (dropped 999, overlimits 0 requeues 0)\n")
            self.assertEqual(self.parse(record, attempt), expected)

    def test_extra_shaped_or_unrelated_leaf_classes_still_reject(self):
        for index, extra in ((4, "class htb 1:2 parent 1: rate 10Mbit ceil 10Mbit"),
                             (4, "class red 20:1 parent 1:1"),
                             (4, "class codel 10:1 parent 1:1"),
                             (4, "class red 10:1\nclass red 10:1"),
                             (0, "class red 10:1 parent 1:1"),
                             (4, "class htb 1:10 root rate 10Mbit ceil 10Mbit burst 1600b")):
            attempt = make_plan(1)["attempts"][index]
            record = router_record(attempt, 20)
            record["classes"] += extra + "\n"
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.parse(record, attempt)
