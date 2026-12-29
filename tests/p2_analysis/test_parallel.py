"""Regression checks for the parallel-download experiments. No VM needed."""

import json
import tempfile
import unittest
from pathlib import Path

from phase2.parallel import BLOCK, PART_SIZE, part
from phase2.parallel.analyze import (
    analyze_run, cells, check_short, collect, empty_bins, fairness, goodput, paired,
)
from phase2.parallel.campaign import plan
from phase2.parallel.plots import traces
from phase2.parallel.replay import job_data
from phase2.parallel.sweep import plan as sweep_plan


class ParallelTest(unittest.TestCase):
    def test_sweep_has_its_own_controls_and_fixed_work(self):
        extra = sweep_plan()
        self.assertEqual(len(extra), 60)
        self.assertEqual(extra, sweep_plan())
        self.assertNotEqual(extra, sweep_plan(10))
        self.assertEqual(len({r["slot"] for r in extra + plan("main")}), 95)
        for b in range(1, 6):
            block = [r for r in extra if r["block"] == b]
            for kind, proto in (("steady", "tcp"), ("steady", "quic"), ("race", "quic")):
                cases = [r for r in block if r["kind"] == kind and r["protocol"] == proto]
                self.assertEqual(sorted(r["connections"] for r in cases), [1, 2, 4, 8])
                for r in cases:
                    if proto == "quic":
                        self.assertEqual(r["connections"] * r["streams"], 8)
                    else:
                        self.assertEqual(r["streams"], 1)
                    if kind == "race":
                        self.assertIsNone(r["short"])
                    else:
                        self.assertEqual(r["short"]["transports"], "tcp,quic" if b % 2 else "quic,tcp")
        # Compare each case only to its own block's one-connection run.
        race = [dict(r, A_s=31, B_s=4*r["connections"]) for r in extra if r["kind"] == "race"]
        comparisons = paired(race)
        self.assertEqual(len(comparisons), 15)
        self.assertEqual({p["baseline"] for p in comparisons}, {"quic1x8"})
        self.assertEqual({p["B_s_ratio"] for p in comparisons}, {2, 4, 8})
        direct = paired(race, {"quic8x1": "quic2x4"})
        self.assertEqual(len(direct), 5)
        self.assertEqual({p["B_s_delta"] for p in direct}, {24})
        self.assertEqual({p["B_s_ratio"] for p in direct}, {4})

    def test_schedule(self):
        main = plan("main")
        self.assertEqual(len(main), 35)
        self.assertEqual(main, plan("main"))
        self.assertNotEqual(main, plan("main", seed=1))
        self.assertEqual(len({r["slot"] for r in main}), 35)
        self.assertEqual(len(plan("solo")), 10)
        for block in range(1, 6):
            sub = [r for r in main if r["block"] == block]
            steady = [r for r in sub if r["kind"] == "steady"]
            race = [r for r in sub if r["kind"] == "race"]
            self.assertEqual({r["layout"] for r in steady},
                             {"tcp1x1", "tcp8x1", "quic1x1", "quic1x8", "quic8x1"})
            self.assertEqual({(r["connections"], r["streams"]) for r in race}, {(1, 8), (8, 1)})
            self.assertTrue(all(r["short"] is None for r in race))
            for row in steady:
                self.assertEqual(row["duration"], 70)
                self.assertEqual(row["short"]["count"], 100)
                self.assertEqual(row["short"]["transports"], "tcp,quic" if block % 2 else "quic,tcp")

    def test_object_positions(self):
        data = part(7)
        self.assertEqual(len(data), PART_SIZE)
        self.assertEqual(int.from_bytes(data[:4], "big"), 7 * PART_SIZE)
        self.assertEqual(int.from_bytes(data[-4:], "big"), 8 * PART_SIZE - BLOCK)
        with self.assertRaises(ValueError):
            part(8)

    def test_user_and_connection_fairness(self):
        parallel = fairness({**{("A", i): 1 for i in range(8)}, ("B", 0): 1})
        self.assertEqual(parallel["connection_jain"], 1)
        self.assertAlmostEqual(parallel["user_jain"], 81 / 130)
        self.assertAlmostEqual(parallel["A_share_pct"], 800 / 9)
        shared = fairness({("A", 0): 8, ("B", 0): 8})
        self.assertEqual(shared["connection_jain"], 1)
        self.assertEqual(shared["user_jain"], 1)
        self.assertEqual(shared["A_share_pct"], 50)

    def test_useful_bytes_exclude_warmup_and_drain(self):
        bins = [1000] * 100 + [12500] * 500 + [2000] * 100
        requests = [{"bins": bins, "bin_s": 0.1} for _ in range(8)]
        self.assertEqual(goodput(requests), 8)
        bins[100] = 0
        self.assertAlmostEqual(goodput(requests), 7.984)
        bins[600] = 0
        self.assertAlmostEqual(goodput(requests), 7.984)
        self.assertEqual(empty_bins(requests[0], 10, 60), 1)
        bins[597:600] = [0, 0, 0]
        self.assertEqual(empty_bins(requests[0], 10, 60), 3)
        self.assertEqual(empty_bins(requests[0], 11, 59), 0)

    def test_timeline_sums_streams_in_the_selected_seconds(self):
        requests = [{"bins": [9000] * 100 + [5000] * 500 + [9000] * 100},
                    {"bins": [5000] * 100 + [7500] * 500 + [5000] * 100}]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run = root / "runs" / "example"
            run.mkdir(parents=True)
            (run / "A.json").write_text(json.dumps({"requests": requests}))
            group = [dict(kind="steady", run_id="example", A_mbps=1)]
            line, = traces(root, group, "A")
            self.assertEqual(line, [(10.5 + j, 1.0) for j in range(50)])
            group[0]["A_mbps"] = 2
            with self.assertRaisesRegex(ValueError, "window"):
                traces(root, group, "A")

    def test_short_failure_is_an_outcome(self):
        cfg = plan("main")[0]["short"]
        reqs = []
        for i in range(100):
            reqs.append(dict(id=f"s{i}", i=i, status=200, scheduled_s=10+i*0.5,
                             transport="tcp" if i % 2 == 0 else "quic",
                             elapsed_ms=100+i, secure_ms=100-i, late_s=0.005, body_bytes=65536,
                             outcome="timeout" if i in (0, 2, 4) else "ok"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "short.jsonl"
            reqs[11]["scheduled_s"] = 15.499999999999943
            path.write_text("\n".join(map(json.dumps, reversed(reqs))))
            (path.parent / "server-quic.jsonl").write_text(json.dumps(
                {"id": "s1", "quic": {"lost": 2, "pto": 5}}))
            stats = check_short(path, cfg)
            self.assertEqual(stats["C_tcp_fail"], 3)
            self.assertEqual(stats["C_adjacent"], 96)
            self.assertEqual(stats["C_overlap"], 0)
            self.assertEqual(stats["C_tcp_pen_p95_ms"], 10000)
            self.assertEqual(stats["C_tcp_p95_ms"], 194)
            self.assertEqual(stats["C_quic_p95_ms"], 195)
            self.assertEqual(stats["C_quic_secure_p95_ms"], 95)
            self.assertEqual(stats["C_quic_post_secure_p95_ms"], 190)
            self.assertEqual(stats["C_quic_server_lost_median"], 2)
            self.assertEqual(stats["C_quic_missing_counters"], 49)
            reqs[7]["elapsed_ms"] = 520
            reqs[8]["late_s"] = 0.045  # More than 500 ms between actual launches.
            reqs[9]["elapsed_ms"] = 520
            reqs[99]["elapsed_ms"] = 700  # No next launch.
            path.write_text("\n".join(map(json.dumps, reversed(reqs))))
            self.assertEqual(check_short(path, cfg)["C_overlap"], 1)
            reqs[0]["late_s"] = 0.2
            path.write_text("\n".join(map(json.dumps, reqs)))
            with self.assertRaisesRegex(ValueError, "schedule"):
                check_short(path, cfg)
            reqs[0]["late_s"] = 0.005
            reqs[11]["scheduled_s"] = 15.49
            path.write_text("\n".join(map(json.dumps, reqs)))
            with self.assertRaisesRegex(ValueError, "deadline"):
                check_short(path, cfg)

    def test_pairing_uses_block_and_experiment(self):
        def row(block, kind, layout, a, b):
            return dict(block=block, kind=kind, layout=layout, A_s=a, B_s=b)
        runs = [row(3, "race", "quic8x1", 31, 16), row(2, "race", "quic1x8", 35, 4),
                row(3, "race", "quic1x8", 33, 3), row(3, "solo", "quic1x8", 34, 0)]
        p, = paired(runs)
        self.assertEqual(p["A_s_delta"], -2)
        self.assertEqual(p["B_s_delta"], 13)
        self.assertAlmostEqual(p["B_s_ratio"], 16 / 3)
        self.assertEqual(len(cells(runs)), 3)


PILOT = Path(__file__).resolve().parents[2] / "results/phase2-parallel-20261223/pilot"


@unittest.skipUnless((PILOT / "plan.json").exists(), "archived pilot not available")
class ArchivedPilotTest(unittest.TestCase):
    def test_replay_progress_and_last_byte(self):
        rows, _, _ = collect(PILOT)
        race, = (r for r in rows if r["kind"] == "race")
        for user, size in (("A", 32), ("B", 2)):
            path = PILOT / "runs" / race["run_id"]
            job = job_data(path, user)
            self.assertEqual(job["bytes"][0], 0)
            self.assertEqual(job["bytes"][-1], size * 2**20)
            self.assertEqual(job["bytes"], sorted(job["bytes"]))
            self.assertEqual(job["t"], race[user + "_s"])
            line, = traces(PILOT, [race], user)
            self.assertEqual(line[-1], (job["t"], 100))
            self.assertEqual([t for t, _ in line], sorted(t for t, _ in line))
            self.assertTrue(all(y < 100 for _, y in line[:-1]))

    def test_logged_recovery_counters_once(self):
        rows, checks, expected = collect(PILOT)
        self.assertEqual(len(rows), expected, checks)
        self.assertEqual(expected, 3)
        race, = (r for r in rows if r["kind"] == "race")
        folder = PILOT / "runs" / race["run_id"]
        records = [json.loads(s) for s in (folder / "server-quic.jsonl").read_text().splitlines()]
        self.assertEqual(len(records), 8)
        self.assertEqual(race["A_quic_sent"], records[0]["quic"]["sent"])
        self.assertEqual(race["A_bytes"], 32 * 2**20)

    def test_reject_duplicate_stream_and_wrong_body(self):
        import shutil
        spec = next(r for r in plan("pilot") if r["kind"] == "race")
        actual = PILOT / "runs" / (spec["slot"] + "-try01")
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / actual.name
            shutil.copytree(actual, copy)
            path = copy / "A.json"
            original = path.read_text()
            for field, change, reason in [
                ("stream", 4, "stream layout"), ("correct", False, "body integrity"),
                ("body_bytes", 0, "body integrity"), ("start", 1.0, "timing")
            ]:
                with self.subTest(field=field):
                    job = json.loads(original)
                    job["requests"][0][field] = change
                    path.write_text(json.dumps(job))
                    with self.assertRaisesRegex(ValueError, reason):
                        analyze_run(copy, spec)


if __name__ == "__main__":
    unittest.main()
