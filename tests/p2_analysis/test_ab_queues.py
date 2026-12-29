"""A/B-only tests across three queue policies. No Linux networking needed."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from phase2.parallel.analyze import analyze_run, cells, collect, paired, policy_pairs, router_stats
from phase2.parallel.campaign import plan
from phase2.parallel.queue_view import payload, render


class ABQueueTests(unittest.TestCase):
    def test_matched_schedule_and_no_short_workload(self):
        rows = plan("ab", 23122028)
        self.assertEqual(len(rows), 195)
        self.assertEqual(rows, plan("ab", 23122028))
        self.assertNotEqual(rows, plan("ab", 777))
        self.assertEqual(len({r["slot"] for r in rows}), 195)
        for block in range(1, 6):
            sub = [r for r in rows if r["block"] == block]
            self.assertEqual(len(sub), 39)
            for i in range(0, 39, 3):
                group = sub[i:i+3]
                self.assertEqual({r["policy"] for r in group}, {"pfifo", "codel", "fq_codel"})
                self.assertEqual(len({(r["kind"], r["layout"]) for r in group}), 1)
            for r in sub:
                self.assertIsNone(r["short"])
                self.assertEqual(r["duration"], 70)
                if r["kind"] == "race":
                    self.assertIsNone(r["window"])
                    self.assertEqual(r["protocol"], "quic")
                else:
                    self.assertEqual(r["window"], [10, 60])
                if r["protocol"] == "tcp":
                    self.assertEqual(r["streams"], 1)
                elif r["layout"] != "quic1x1":
                    self.assertEqual(r["streams"]*r["connections"], 8)
            self.assertEqual(sum(r["kind"] == "race" for r in sub), 12)

    def test_pairing_dimension(self):
        rows = []
        for policy, low, high in (("pfifo", 4, 9), ("codel", 3, 4), ("fq_codel", 5, 6)):
            for layout, value in (("quic1x8", low), ("quic8x1", high)):
                rows.append(dict(block=1, kind="steady", policy=policy,
                                 layout=layout, A_mbps=value, B_mbps=10-value))
        self.assertEqual(len(cells(rows)), 6)
        self.assertTrue(all("C_overlap" not in r for r in cells(rows)))
        self.assertEqual({p["policy"]: p["A_mbps_delta"] for p in paired(rows)},
                         {"pfifo": 5, "codel": 1, "fq_codel": 1})
        pairs = policy_pairs(rows)
        self.assertEqual(len(pairs), 6)
        delta = {(p["baseline"], p["treatment"], p["layout"]): p["B_mbps_delta"] for p in pairs}
        self.assertEqual(delta["pfifo", "fq_codel", "quic1x8"], -1)
        self.assertEqual(delta["pfifo", "fq_codel", "quic8x1"], 3)
        self.assertEqual(policy_pairs([rows[0], rows[3]]), [])
        with self.assertRaisesRegex(ValueError, "duplicate policy"):
            policy_pairs(rows + rows)

    def test_policies_compared_only_within_the_same_block_and_layout(self):
        rows = [dict(block=block, kind="race", layout=layout, policy=q, B_s=t)
                for block, layout, q, t in [
                    (1, "quic8x1", "pfifo", 12), (1, "quic8x1", "codel", 10),
                    (2, "quic8x1", "codel", 17), (1, "quic1x8", "fq_codel", 3)]]
        self.assertEqual(policy_pairs(rows), [
            dict(block=1, kind="race", layout="quic8x1", baseline="pfifo",
                 treatment="codel", B_s_delta=-2)])

    def test_queue_deltas_use_only_the_sampled_interval(self):
        def packet(t, sent, dropped, backlog):
            return json.dumps(dict(t=t, qdisc=[
                dict(parent="1:10", kind="codel", options={"limit": 100}, bytes=sent,
                     drops=dropped, backlog=backlog)]))

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "samples.jsonl"
            samples = [packet(9.9, 0, 0, 0), packet(10.25, 100, 1, 2000),
                       packet(11.25, 1000100, 3, 3000), packet(12.1, 1250100, 5, 0)]
            path.write_text("\n".join(samples))
            row = router_stats(path, 10, 12, "codel")
            self.assertEqual(row["tx_mbps"], 8)
            self.assertEqual(row["utilization_pct"], 80)
            self.assertEqual(row["router_window_s"], 1)
            self.assertEqual(row["leaf_drops"], 2)
            self.assertEqual(row["drops_per_s"], 2)
            self.assertEqual(row["drain_ms"], 2)
            with self.assertRaisesRegex(ValueError, "router policy changed"):
                router_stats(path, 10, 12, "pfifo")
            samples[2] = packet(11.25, 1000100, 0, 3000)
            path.write_text("\n".join(samples))
            with self.assertRaisesRegex(ValueError, "router counters reset"):
                router_stats(path, 10, 12, "codel")

    def test_view_embeds_verbatim_data_safely(self):
        data = {"rows": [{"run_id": "</script>"}], "attempts": 1}
        page = render(data)
        obj = page.split('id="data">', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("<", obj)
        self.assertEqual(json.loads(obj), data)
        self.assertNotIn("DATA_INSERT", page)

    def test_interim_view_never_displays_unbalanced_blocks(self):
        rows = [dict(r, run_id=r["slot"] + "-try01") for r in plan("ab")[:45]]
        checks = [dict(attempt=r["run_id"]) for r in rows]
        with patch("phase2.parallel.queue_view.read", return_value={"mode": "ab"}), \
                patch("phase2.parallel.queue_view.collect", return_value=(rows, checks, 195)), \
                patch("phase2.parallel.queue_view.pack") as pack:
            with self.assertRaisesRegex(ValueError, "incomplete A/B"):
                payload(Path("."))
            payload(Path("."), completed_blocks=True)
            pack.assert_called_once_with(Path("."), rows[:39], checks[:39])


PILOT = Path(__file__).resolve().parents[2] / "results/phase2-ab-20261223/pilot"


@unittest.skipUnless((PILOT / "plan.json").exists(), "no archived A/B pilot")
class PilotTests(unittest.TestCase):
    def test_replay_excludes_pilot(self):
        with self.assertRaisesRegex(ValueError, "A/B measurement"):
            payload(PILOT)

    def test_three_distinct_policies(self):
        rows, checks, expected = collect(PILOT)
        self.assertEqual(len(rows), expected, checks)
        self.assertEqual(expected, 3)
        self.assertEqual(len(cells(rows)), 3)
        self.assertEqual(paired(rows), [])
        self.assertEqual(len(policy_pairs(rows)), 3)
        for r in rows:
            self.assertAlmostEqual(r["utilization_pct"], 10*r["tx_mbps"])
            job = json.loads((PILOT / "runs" / r["run_id"] / "B.json").read_text())
            self.assertAlmostEqual(r["B_mbps"], sum(job["requests"][0]["bins"][30:90])*8/6e6)

    def test_policy_and_client_validation(self):
        spec = json.loads((PILOT / "plan.json").read_text())["runs"][0]
        with tempfile.TemporaryDirectory() as tmp:
            src = PILOT / "runs" / (spec["slot"] + "-try01")
            dst = Path(tmp) / src.name
            shutil.copytree(src, dst)
            runfile = dst / "run.json"
            original = runfile.read_text()
            metadata = json.loads(original)
            metadata["exits"]["C"] = 0
            runfile.write_text(json.dumps(metadata))
            with self.assertRaisesRegex(ValueError, "process exit"):
                analyze_run(dst, spec)
            metadata = json.loads(original)
            metadata["profile"]["qdisc"][1]["kind"] = "wrong"
            runfile.write_text(json.dumps(metadata))
            with self.assertRaisesRegex(ValueError, "profile"):
                analyze_run(dst, spec)
            runfile.write_text(original)
            (dst / "short.jsonl").write_text("{}")
            with self.assertRaisesRegex(ValueError, "third client"):
                analyze_run(dst, spec)
