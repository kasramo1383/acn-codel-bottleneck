import unittest

from netbench.dropeval.counters import parse_snapshot
from tests.dropeval.test_evaluation import snapshot_text


class CounterTests(unittest.TestCase):
    def test_interface_tx_and_leaf_only_not_parent_counters(self):
        row = parse_snapshot(snapshot_text(20, backlog=0, drops=7), "owned")
        self.assertEqual(row["tx_bytes"], 25000000)
        self.assertEqual(row["backlog_bytes"], 0)
        self.assertEqual(row["drops"], 7)

    def test_tc_scaled_byte_backlog(self):
        for value, expected in (("2Kb", 2048), ("1.5Mb", 1572864), ("1Gb", 1073741824)):
            with self.subTest(value=value):
                row = parse_snapshot(snapshot_text(20).replace("backlog 1000b", "backlog " + value), "owned")
                self.assertEqual(row["backlog_bytes"], expected)

    def test_unowned_selects_downstream(self):
        self.assertEqual(parse_snapshot(snapshot_text(20, "unowned"), "unowned")["tx_bytes"], 25000000)
        with self.assertRaises(ValueError):
            parse_snapshot(snapshot_text(20), "unowned")

    def test_reject_incomplete_ambiguous_or_wrong_hierarchy(self):
        text = snapshot_text(20)
        for broken in (text.split("snapshot_end_utc=")[0], text.replace("TX:", "no-TX"),
                       text.replace("qdisc htb", "qdisc netem"),
                       text.replace("parent 1:10", "root"),
                       text.replace("backlog 1000b", "backlog unknown"),
                       text.replace(".000000000Z", ".000000000"),
                       text.replace("--- ip -s link ---", "qdisc pfifo 20: parent 1:20 limit 100p\n--- ip -s link ---")):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                parse_snapshot(broken, "owned")
