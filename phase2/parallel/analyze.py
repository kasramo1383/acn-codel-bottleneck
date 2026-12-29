"""Verify the raw parallel download logs and compute user-level comparisons.

python3 -m phase2.parallel.analyze results/phase2-parallel-20261223/main
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime
from itertools import groupby
from pathlib import Path

from ..analyze import jain, jsonl, pct
from ..common import SERVER_IP
from . import NEIGHBOR_SIZE, PART_SIZE
from .campaign import SOURCE, plan
from .sweep import plan as sweep_plan


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def goodput(requests, lo=10, hi=60):
    """Useful Mbit/s in the half-open interval, summed before any rounding."""
    total = sum(sum(r["bins"][round(lo / r["bin_s"]):round(hi / r["bin_s"])])
                for r in requests)
    return 8 * total / (hi - lo) / 1e6


def empty_bins(request, lo, hi):
    """Longest run of complete receive bins with no body bytes in [lo, hi)."""
    dt = request["bin_s"]
    window = request["bins"][round(lo / dt):round(hi / dt)]
    return max((sum(1 for _ in part) for value, part in groupby(window) if value == 0),
               default=0)


def fairness(rates):
    """Keys identify a connection by (user, connection index)."""
    users = [sum(v for (who, _), v in rates.items() if who == u) for u in ("A", "B")]
    a, b = users
    return dict(A_mbps=a, B_mbps=b, total_mbps=a+b, A_share_pct=100*a/(a+b),
                user_jain=jain(users), connection_jain=jain(list(rates.values())))


def check_short(path, schedule):
    requests = sorted(jsonl(path), key=lambda x: x["i"])
    require(len(requests) == schedule["count"], "missing short requests")
    order = schedule["transports"].split(",")
    for i, r in enumerate(requests):
        require(r["i"] == i and r["id"] == f"s{i}" and r["transport"] == order[i % 2],
                "unexpected short request or transport")
        # The client logs (absolute_deadline - monotonic_origin). Subtracting
        # large timestamps can introduce sub-nanosecond representation error.
        planned = schedule["start"] + i*schedule["interval"]
        require(math.isclose(r["scheduled_s"], planned, abs_tol=1e-8, rel_tol=0),
                "incorrect short deadline")
        require(abs(r["late_s"]) <= 0.1,
                f"short schedule violation for {r['id']}, "
                f"launch offset {r['late_s']*1000:.3f} ms exceeds 100 ms tolerance")
        if r["outcome"] == "ok":
            require(r["status"] == 200 and r["body_bytes"] == schedule["size"],
                    "incorrect short body")
    stats = {"max_short_late_ms": max(r["late_s"] for r in requests)*1000}
    # Descriptive only. Exclude the last request and any failed predecessor.
    # Use the actual launches and last body byte, excluding teardown.
    def launch(r):
        return r["scheduled_s"] + r["late_s"]

    adjacent = [(a, b) for a, b in zip(requests, requests[1:]) if a["outcome"] == "ok"]
    stats["C_adjacent"] = len(adjacent)
    stats["C_overlap"] = sum(launch(a) + a["elapsed_ms"]/1000 > launch(b) for a, b in adjacent)
    for proto in ("tcp", "quic"):
        group = [r for r in requests if r["transport"] == proto]
        success = [r for r in group if r["outcome"] == "ok"]
        ok = [r["elapsed_ms"] for r in success]
        fails = len(group) - len(ok)
        penalized = ok + [schedule["timeout"]*1000] * fails
        stats.update({f"C_{proto}_n": len(group), f"C_{proto}_fail": fails,
                      f"C_{proto}_p50_ms": pct(ok, 50), f"C_{proto}_p95_ms": pct(ok, 95),
                      f"C_{proto}_pen_p95_ms": pct(penalized, 95)})
        # Descriptive decomposition. Compute the difference per request before
        # taking the percentile, since the tail requests need not be the same.
        if success and all("secure_ms" in r for r in success):
            stats[f"C_{proto}_secure_p95_ms"] = pct([r["secure_ms"] for r in success], 95)
            stats[f"C_{proto}_post_secure_p95_ms"] = pct(
                [r["elapsed_ms"] - r["secure_ms"] for r in success], 95)
        # C opens a fresh connection per GET. Do not mix TCP retransmissions
        # with QUIC declared losses, or interpret a timer expiry as packet loss.
        server = {r["id"]: r for r in jsonl(path.parent / f"server-{proto}.jsonl")}
        record, counter = ("tcp_info", "total_retrans") if proto == "tcp" else ("quic", "lost")
        counters = [(server.get(r["id"], {}).get(record) or {}).get(counter) for r in success]
        measured = [number for number in counters if number is not None]
        stats[f"C_{proto}_missing_counters"] = len(success) - len(measured)
        if measured:
            stats[f"C_{proto}_server_{counter}_median"] = statistics.median(measured)
    return stats


def router_stats(path, start, end, policy=None):
    samples = []
    for r in jsonl(path):
        if not start <= r["t"] <= end:
            continue
        leaf = next((q for q in r["qdisc"] or [] if q["kind"] == (policy or "fq_codel")
                     and q.get("parent") == "1:10"), None)
        if policy and r["qdisc"]:
            require(leaf and leaf["options"]["limit"] == 100
                    and not leaf["options"].get("ecn"), "router policy changed")
        if leaf:
            samples.append((r["t"], leaf))
    require(len(samples) > 1, "missing router samples")
    (lo, q0), (hi, q1) = samples[0], samples[-1]
    require(lo-start < 1 and end-hi < 1 and q1["bytes"] > q0["bytes"], "router coverage")
    result = dict(tx_mbps=(q1["bytes"] - q0["bytes"])*8/(hi-lo)/1e6,
                  leaf_drops=q1["drops"] - q0["drops"], router_samples=len(samples),
                  max_sample_gap_s=max(b[0]-a[0] for a, b in zip(samples, samples[1:])))
    if policy:
        require(all(a[0] < b[0] and a[1]["bytes"] <= b[1]["bytes"]
                    and a[1]["drops"] <= b[1]["drops"]
                    for a, b in zip(samples, samples[1:])), "router counters reset")
        # A backlog drain estimate, not the delay of a particular packet.
        result.update(router_window_s=hi-lo, utilization_pct=result["tx_mbps"]*10,
                      drops_per_s=result["leaf_drops"]/(hi-lo),
                      drain_ms=statistics.median(q["backlog"] for _, q in samples)*8/10000)
    return result


def check_profile(m):
    p = m["profile"]
    policy = m.get("policy", "fq_codel")
    leaf = next((q for q in p["qdisc"] if q["kind"] == policy), {})
    if "policy" in m:
        require(policy in ("pfifo", "codel", "fq_codel") and m["short"] is None
                and leaf.get("bytes") == leaf.get("drops") == leaf.get("backlog") == 0,
                "A/B profile or queue reset")
    require(leaf.get("parent") == "1:10" and leaf["options"]["limit"] == 100
            and not leaf["options"].get("ecn") and "rate 10Mbit ceil 10Mbit" in p["classes"]
            and p["delay"].count("delay 20ms") == 2 and p["route"]["prefsrc"] == SOURCE
            and set(p["endpoints"]) == {"acn-server", "acn-client"}
            and all(v == ["cubic", "0", "1"] for v in p["endpoints"].values()), "network profile")
    require(set(m["kernel"]) == {"acn-server", "acn-client"}, "missing kernel counters")
    require(not any(v for ns in m["kernel"].values() for k, v in ns.items()
                    if k.startswith("Udp.") and "Errors" in k), "UDP socket errors")
    expected = "AB" if "policy" in m else {"steady": "ABC", "race": "AB", "solo": "A"}[m["kind"]]
    require(m["exits"] == dict.fromkeys(expected, 0) and m["servers_running"]
            and m["server_exits"] == [0, 0], "process exit")


def analyze_run(folder, spec):
    m = read(folder / "run.json")
    require(m["run_id"] == folder.name and all(m[k] == v for k, v in spec.items()),
            "metadata differs from plan")
    check_profile(m)
    row = {k: m[k] for k in ("run_id", "slot", "block", "kind", "layout")}
    steady = m["kind"] == "steady"
    if "policy" in spec:
        row["policy"] = spec["policy"]
        require(not (folder / "short.jsonl").exists() and not (folder / "C.err").exists(),
                "unexpected third client")
        lo, hi = spec["window"] if steady else (0, 0)
    elif steady:
        row.update(check_short(folder / "short.jsonl", m["short"]))
        lo = m["short"]["start"]
        hi = lo + m["short"]["interval"] * m["short"]["count"]
    else:
        require(not jsonl(folder / "short.jsonl"), "unexpected short workload")
        lo, hi = 0, 0
    logs = [r for t in ("tcp", "quic") for r in jsonl(folder / f"server-{t}.jsonl")]
    senders = [r for r in logs if r.get("id", "").startswith(("A", "B"))]
    if "policy" in spec:
        require(len(logs) == len(senders), "unexpected server request")
    sent = {s["id"]: s for s in senders}
    require(len(sent) == len(senders), "duplicate server record")
    tuples, starts, rates, peers = set(), [], {}, {}
    cpu = list(m["cpu_server_s"].values())
    gaps = []
    for user in ("A" if m["kind"] == "solo" else "AB"):
        job = read(folder / f"{user}.json")
        n, k = (m["connections"], m["streams"]) if user == "A" else (1, 1)
        proto = m["protocol"] if user == "A" else "tcp"
        reqs = job["requests"]
        conns = job["connections"]
        require(job["user"] == user and len(reqs) == n*k and len(conns) == n, "job counts")
        require(sorted(r["id"] for r in reqs) == [f"{user}{i}" for i in range(n*k)],
                "missing or duplicated request")
        cpu.append(job["cpu_s"])
        for ci, c in enumerate(conns):
            require(c["id"] == ci and c["user"] == user and c["protocol"] == proto
                    and c["ready"] < 0 and c["local"][0] == SOURCE
                    and c["remote"] == [SERVER_IP, 8443], "connection identity or readiness")
            address = (proto, *c["local"], *c["remote"])
            require(address not in tuples, "repeated five-tuple")
            tuples.add(address)
            group = [r for r in reqs if r["connection"] == ci]
            require(len(group) == k and len({r["stream"] for r in group}) == k,
                    "wrong stream layout")
            for r in group:
                s = sent.pop(r["id"])
                starts.append(r["start"])
                require(r["user"] == user and r["protocol"] == s["transport"] == proto
                        and r["id"] == user + str(r["index"]), "client/server identity")
                require(r["status"] == 200 and r["outcome"] == s["outcome"] == "ok"
                        and r["correct"] and r["bin_s"] == 0.1
                        and sum(r["bins"]) == s["sent_bytes"] == r["body_bytes"] > 0,
                        "body integrity")
                require(0 <= r["start"] <= 0.1 and r["start"] <= r["first"] <= r["last"]
                        <= r["ended"], "GET timing")
                if proto == "quic":
                    require(c["local"] == s["peer"] and r["stream"] == s["stream"],
                            "server stream or port mismatch")
                    # Server flush repeats connection-wide recovery counters on each row.
                    entry = (s["connection"], s["quic"])
                    require(peers.setdefault((user, ci), entry) == entry, "QUIC connection mismatch")
                if steady:
                    require(s["path"] == "/bulk" and r["first"] <= lo and r["last"] >= hi
                            and s["t_request"]-m["origin"] <= lo
                            and s["t_written"]-m["origin"] >= hi, "workload coverage")
                    gaps.append(empty_bins(r, lo, hi))
                else:
                    require(r["length"] == r["body_bytes"] ==
                            (PART_SIZE if user == "A" else NEIGHBOR_SIZE), "file size")
                    if user == "A":
                        require(s["part"] == r["index"] and s["path"] == "/part", "part identity")
            if steady:
                rates[user, ci] = goodput(group, lo, hi)
        row[f"{user}_bytes"] = sum(r["body_bytes"] for r in reqs)
        if not steady:
            last = [r["last"] for r in reqs]
            row[f"{user}_s"] = max(last)
            row[f"{user}_first_s"] = min(r["first"] for r in reqs)
            row[f"{user}_finish_spread_s"] = max(last)-min(last)
            hi = max(hi, max(last))
    require(not sent, "extra bulk responses")
    require(len({v[0] for v in peers.values()}) == len(peers), "duplicate QUIC connection")
    if peers:
        for name in ("lost", "sent", "pto"):
            row["A_quic_" + name] = sum(v[1][name] for v in peers.values())
    if steady:
        row.update(fairness(rates))
        row["max_empty_bins_per_request"] = max(gaps)
    else:
        row["job_mbps"] = (row["A_bytes"] + row.get("B_bytes", 0))*8/hi/1e6
        if m["kind"] == "race":
            row["sum_completion_s"] = row["A_s"] + row["B_s"]
    row.update(router_stats(folder / "qdisc-samples.jsonl", lo, hi, row.get("policy")))
    elapsed = (datetime.fromisoformat(m["finished"]) - datetime.fromisoformat(m["started"]))
    require(elapsed.total_seconds() > 0, "attempt duration")
    row.update(max_start_ms=1000*max(starts), start_skew_ms=1000*(max(starts)-min(starts)),
               max_process_cpu_s=max(cpu), max_process_cpu_pct=100*max(cpu)/elapsed.total_seconds())
    return row


def paired(rows, baselines=None):
    if baselines is None:
        baselines = {"quic1x8": "quic1x1", "quic2x4": "quic1x8", "quic4x2": "quic1x8",
                     "quic8x1": "quic1x8", "tcp2x1": "tcp1x1", "tcp4x1": "tcp1x1",
                     "tcp8x1": "tcp1x1"}
    by_key = {(r.get("policy", ""), r["block"], r["kind"], r["layout"]): r for r in rows}
    pairs = []
    for (policy, block, kind, layout), new in sorted(by_key.items()):
        baseline = baselines.get(layout)
        ref = by_key.get((policy, block, kind, baseline))
        if not ref:
            continue
        pair = dict(block=block, kind=kind, baseline=baseline, treatment=layout)
        if policy:
            pair["policy"] = policy
        metrics = (("A_mbps", "B_mbps", "total_mbps", "A_share_pct", "user_jain",
                    "C_tcp_p95_ms", "C_quic_p95_ms", "tx_mbps") if kind == "steady"
                   else ("A_s", "B_s", "job_mbps", "sum_completion_s", "tx_mbps"))
        if policy:
            metrics += ("leaf_drops", "utilization_pct", "connection_jain", "drain_ms")
        for k in metrics:
            if k in new:
                pair[k + "_delta"] = new[k] - ref[k]
                if ref[k] and k in ("A_mbps", "B_mbps", "A_s", "B_s"):
                    pair[k + "_ratio"] = new[k] / ref[k]
        pairs.append(pair)
    return pairs


def policy_pairs(rows):
    """Keep A's layout fixed while changing only the queue within a block."""
    groups = defaultdict(dict)
    for r in rows:
        group = groups[r["block"], r["kind"], r["layout"]]
        require(r["policy"] not in group, "duplicate policy in matched group")
        group[r["policy"]] = r
    result = []
    for (block, kind, layout), group in sorted(groups.items()):
        for base, new in (("pfifo", "codel"), ("pfifo", "fq_codel"), ("codel", "fq_codel")):
            if base not in group or new not in group:
                continue
            pair = dict(block=block, kind=kind, layout=layout, baseline=base, treatment=new)
            for metric in ("A_mbps", "B_mbps", "total_mbps", "A_share_pct", "user_jain",
                           "connection_jain", "A_s", "B_s", "job_mbps", "sum_completion_s",
                           "tx_mbps", "utilization_pct", "leaf_drops", "drain_ms", "drops_per_s"):
                if metric in group[base]:
                    pair[metric + "_delta"] = group[new][metric] - group[base][metric]
            result.append(pair)
    return result


def cells(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r.get("policy", ""), r["kind"], r["layout"]].append(r)
    result = []
    for (policy, kind, layout), group in sorted(groups.items()):
        cell = dict(kind=kind, layout=layout, runs=len(group))
        if policy:
            cell["policy"] = policy
        metrics = ("A_mbps", "B_mbps", "total_mbps", "A_share_pct", "user_jain",
                   "connection_jain", "C_tcp_p50_ms", "C_quic_p50_ms",
                   "C_tcp_p95_ms", "C_quic_p95_ms",
                   "C_tcp_secure_p95_ms", "C_quic_secure_p95_ms",
                   "C_tcp_post_secure_p95_ms", "C_quic_post_secure_p95_ms",
                   "C_tcp_pen_p95_ms", "C_quic_pen_p95_ms", "A_s", "B_s",
                   "A_finish_spread_s", "job_mbps", "tx_mbps", "leaf_drops",
                   "sum_completion_s", "max_process_cpu_pct", "max_empty_bins_per_request",
                   "utilization_pct", "drain_ms", "drops_per_s", "router_window_s")
        for k in metrics:
            values = [r[k] for r in group if k in r and math.isfinite(r[k])]
            if values:
                for name, f in (("median", statistics.median), ("min", min), ("max", max)):
                    cell[f"{k}_{name}"] = f(values)
        if kind == "steady" and not policy:
            for k in ("C_tcp_fail", "C_quic_fail", "C_adjacent", "C_overlap"):
                cell[k] = sum(r[k] for r in group)
        result.append(cell)
    return result


def write_csv(path, rows):
    fields = dict.fromkeys(k for row in rows for k in row)
    with path.open("w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        out.writeheader()
        for row in rows:
            out.writerow({k: round(v, 6) if isinstance(v, float) else v for k, v in row.items()})


def collect(root, *, partial=False):
    metadata = read(root / "plan.json")
    mode, seed = metadata["mode"], metadata["seed"]
    require(mode in ("pilot", "main", "solo", "sweep", "ab", "ab-pilot"), "unexpected campaign")
    schedule = sweep_plan(seed) if mode == "sweep" else plan(mode, seed)
    require(schedule == metadata["runs"], "unexpected plan")
    folders = sorted((root / "runs").iterdir())
    if partial:
        folders = [p for p in folders if (p / "run.json").exists()]
    rows, checks = [], []
    for expected in schedule:
        slot = expected["slot"]
        for folder in [d for d in folders if d.name.startswith(slot + "-try")]:
            try:
                row = analyze_run(folder, expected)
            except (OSError, ValueError, TypeError, KeyError, ZeroDivisionError, IndexError) as e:
                checks.append(dict(attempt=folder.name, accepted=0, reason=str(e)))
            else:
                checks.append(dict(attempt=folder.name, accepted=1, reason=""))
                rows.append(row)
    require(len(checks) == len(folders), "unplanned attempt")
    require(len({r["slot"] for r in rows}) == len(rows), "multiple valid attempts for one slot")
    return rows, checks, len(schedule)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--partial", action="store_true", help="print status without writing tables")
    args = parser.parse_args()
    rows, checks, n = collect(args.root, partial=args.partial)
    for check in checks:
        if not check["accepted"]:
            print(check["attempt"], check["reason"])
    print(f"{len(rows)}/{n} planned runs verified, {len(checks)} attempts")
    for cell in cells(rows):
        keys = ("A_mbps", "B_mbps", "C_tcp_p95_ms", "C_quic_p95_ms", "A_s", "B_s")
        print((cell["policy"] + " " if "policy" in cell else "") + cell["kind"], cell["layout"], cell["runs"],
              *(f"{k}={cell[k+'_median']:.3f}" for k in keys if k+"_median" in cell))
    if args.partial:
        return
    write_csv(args.root / "checks.csv", checks)
    require(len(rows) == n, "campaign incomplete")
    mode = read(args.root / "plan.json")["mode"]
    write_csv(args.root / "runs.csv", rows)
    write_csv(args.root / "cells.csv", cells(rows))
    if mode != "ab-pilot":
        write_csv(args.root / "paired.csv", paired(rows))
    if mode in ("ab", "ab-pilot"):
        write_csv(args.root / "queue_pairs.csv", policy_pairs(rows))
    if mode in ("sweep", "ab"):
        extra = paired(rows, {"quic8x1": "quic2x4", "tcp8x1": "tcp2x1"})
        write_csv(args.root / "two_vs_eight.csv", extra)


if __name__ == "__main__":
    main()
