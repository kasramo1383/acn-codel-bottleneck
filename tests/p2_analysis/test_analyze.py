import json
import math
import tempfile
import unittest
from pathlib import Path

from phase2 import analyze
from phase2.common import parse_target


def _write_run(d: Path, *, late=0.0, udp_err=0, bulk_outcome="ok"):
    meta = {"run_id": "r1", "qdisc": "codel", "bulk": "tcp+quic", "rep": 1,
            "short": {"count": 4, "timeout": 10.0}, "client_rc": [0, 0, 0],
            "counters_delta": {"acn-client": {"Udp.RcvbufErrors": udp_err}},
            "server_cpu_s": {"quic": 1.0}}
    (d / "run.json").write_text(json.dumps(meta))
    shorts = [
        {"i": 0, "id": "s0", "transport": "tcp", "outcome": "ok", "elapsed_ms": 300.0, "late_s": late,
         "syn_retrans": 1, "secure_ms": 1100.0, "headers_ms": 1200.0},
        {"i": 1, "id": "s1", "transport": "quic", "outcome": "ok", "elapsed_ms": 200.0, "late_s": 0.0,
         "client_quic": {"sent": 5, "lost": 0, "pto": 0}, "secure_ms": 50.0, "headers_ms": 100.0},
        {"i": 2, "id": "s2", "transport": "tcp", "outcome": "timeout", "elapsed_ms": 10000.0, "late_s": 0.0},
        {"i": 3, "id": "s3", "transport": "quic", "outcome": "ok", "elapsed_ms": 400.0, "late_s": 0.0,
         "client_quic": {"sent": 5, "lost": 0, "pto": 0}, "secure_ms": 50.0, "headers_ms": 100.0},
    ]
    (d / "short.jsonl").write_text("\n".join(json.dumps(s) for s in shorts) + "\n")
    (d / "server-quic.jsonl").write_text(json.dumps(
        {"path": "/short", "id": "s3", "quic": {"sent": 50, "lost": 2, "pto": 0}}) + "\n")
    (d / "server-tcp.jsonl").write_text(json.dumps(
        {"path": "/short", "id": "s0", "tcp_info": {"total_retrans": 0}}) + "\n")
    # 10 Mbit/s for 70 s, split 6/4 between the two bulk flows.
    for k, (t, mbps) in enumerate((("tcp", 4.0), ("quic", 6.0))):
        bins = [int(mbps * 1e6 / 8 * 0.1)] * 700
        (d / f"bulk{k}-{t}.json").write_text(json.dumps(
            {"flow": f"bulk{k}-{t}", "transport": t, "outcome": bulk_outcome, "bin_s": 0.1, "bins": bins}))
    samples = [{"t": t, "qdisc": [
        {"kind": "htb", "handle": "1:", "bytes": int(t * 10e6 / 8), "drops": 0, "backlog": 0},
        {"kind": "codel", "parent": "1:10", "bytes": 0, "drops": int(t), "backlog": 12500}]}
        for t in [x * 0.25 for x in range(281)]]
    (d / "qdisc-samples.jsonl").write_text("\n".join(json.dumps(s) for s in samples) + "\n")


class AnalyzeTest(unittest.TestCase):
    def test_percentile_nearest_rank(self):
        self.assertEqual(analyze.pct([1, 2, 3, 4], 50), 2)
        self.assertEqual(analyze.pct(list(range(1, 101)), 95), 95)
        self.assertTrue(math.isnan(analyze.pct([], 95)))

    def test_jain(self):
        self.assertAlmostEqual(analyze.jain([5, 5]), 1.0)
        self.assertAlmostEqual(analyze.jain([10, 0]), 0.5)

    def test_parse_target(self):
        self.assertEqual(parse_target("/short?id=s1&size=65536"), ("/short", {"id": "s1", "size": "65536"}))

    def test_run_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            _write_run(d)
            row, reqs = analyze.run_summary(d)
        self.assertEqual(row["valid"], 1, row["reasons"])
        self.assertEqual(row["tcp_fail"], 1)
        self.assertEqual(row["tcp_p95"], 300.0)           # success-only
        self.assertEqual(row["tcp_p95_pen"], 10000.0)     # timeout penalized
        self.assertEqual(row["quic_p95"], 400.0)
        self.assertEqual(row["tcp_hs_loss"], 1)           # SYN retransmission
        self.assertEqual(row["quic_loss_frac"], 0.5)      # server-side loss on s3
        self.assertAlmostEqual(row["bulk_quic_mbps"], 6.0, places=2)
        self.assertAlmostEqual(row["flow0_share"], 0.4, places=3)
        self.assertAlmostEqual(row["queue_delay_median_ms"], 10.0)
        self.assertAlmostEqual(row["tx_mbps_window"], 10.0, places=2)
        self.assertEqual(row["leaf_drops_window"], 50)

    def test_invalid_reasons(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            _write_run(d, late=0.5, udp_err=3, bulk_outcome="error:x")
            row, _ = analyze.run_summary(d)
        self.assertEqual(row["valid"], 0)
        for reason in ("late_start", "udp_socket_drops", "bulk_failed"):
            self.assertIn(reason, row["reasons"])


if __name__ == "__main__":
    unittest.main()
