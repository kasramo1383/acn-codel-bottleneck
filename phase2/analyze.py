"""Phase 2 analysis: per-run metrics, validity checks, per-cell summaries, plots.

  python -m phase2.analyze results/phase2-20261220            # runs.csv, cells.csv, requests.csv
  python -m phase2.analyze results/phase2-20261220 --plots    # + plots/*.svg (needs matplotlib)

Standard library only, except for --plots.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics as st
from pathlib import Path

WINDOW = (10.0, 60.0)        # measurement window (s from origin) for goodput and queue
LINK_BPS = 10e6
LATE_LIMIT_S = 0.1
TRANSPORTS = ("tcp", "quic")
QDISCS = ("pfifo", "codel", "fq_codel")
QDISC_LABEL = {"pfifo": "drop-tail", "codel": "CoDel", "fq_codel": "FQ-CoDel"}


def pct(values: list[float], q: float) -> float:
    """Nearest-rank percentile (the Phase 1 METRICS.md rule)."""
    if not values:
        return math.nan
    v = sorted(values)
    return v[max(0, math.ceil(q / 100 * len(v)) - 1)]


def jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open() as f:
        return [json.loads(line) for line in f]


# ------------------------------------------------------------------ one run
def request_rows(rdir: Path, meta: dict) -> list[dict]:
    """One row per short request, joined with the server log (sender-side loss)."""
    server = {}
    for t in TRANSPORTS:
        for r in jsonl(rdir / f"server-{t}.jsonl"):
            if r.get("path") == "/short":
                server[(t, r["id"])] = r
    rows = []
    for r in jsonl(rdir / "short.jsonl"):
        s = server.get((r["transport"], r["id"]), {})
        if r["transport"] == "tcp":
            hs_loss = (r.get("syn_retrans") or 0) > 0
            ti = s.get("tcp_info") or {}
            data_loss = (ti.get("total_retrans") or 0) > 0
            retrans = ti.get("total_retrans")
        else:
            cq = r.get("client_quic") or {}
            sq = s.get("quic") or {}
            hs_loss = (cq.get("pto", 0) + cq.get("lost", 0)) > 0
            data_loss = (sq.get("lost", 0) + sq.get("pto", 0)) > 0
            retrans = sq.get("lost")
        rows.append({
            "run_id": meta["run_id"], "qdisc": meta["qdisc"], "bulk": meta["bulk"], "rep": meta["rep"],
            "i": r["i"], "transport": r["transport"], "outcome": r["outcome"],
            "elapsed_ms": round(r["elapsed_ms"], 2), "late_s": round(r["late_s"], 4),
            "secure_ms": r.get("secure_ms"), "headers_ms": r.get("headers_ms"),
            "client_loss": int(hs_loss), "server_loss": int(data_loss), "server_lost_pkts": retrans,
            "server_matched": int(bool(s)),
        })
    return rows


def qdisc_stats(rdir: Path) -> dict:
    samples = jsonl(rdir / "qdisc-samples.jsonl")
    leaf = []
    for s in samples:
        q = s.get("qdisc") or []
        lq = next((x for x in q if x.get("parent") == "1:10"), None)
        root = next((x for x in q if x.get("kind") == "htb"), None)
        if lq and root:
            leaf.append((s["t"], lq, root))
    win = [x for x in leaf if WINDOW[0] <= x[0] <= WINDOW[1]]
    if len(win) < 2:
        return {}
    delays = [x[1]["backlog"] * 8 / LINK_BPS * 1000 for x in win]
    (t0, l0, r0), (t1, l1, r1) = win[0], win[-1]
    return {
        "queue_delay_median_ms": round(st.median(delays), 1),
        "queue_delay_p95_ms": round(pct(delays, 95), 1),
        "leaf_drops_window": l1["drops"] - l0["drops"],
        "leaf_marks_window": l1.get("ecn_mark", 0) - l0.get("ecn_mark", 0),
        "tx_mbps_window": round((r1["bytes"] - r0["bytes"]) * 8 / (t1 - t0) / 1e6, 3),
        "samples_window": len(win),
    }


def bulk_stats(rdir: Path) -> list[dict]:
    """Per bulk flow: goodput in the window, and the sender's loss rate over the whole transfer.

    TCP: retransmitted segments / segments needed for the bytes sent (1448-byte MSS).
    QUIC: packets declared lost / packets sent (aioquic recovery counters).
    """
    senders = {}
    for t in TRANSPORTS:
        for r in jsonl(rdir / f"server-{t}.jsonl"):
            if r.get("path") == "/bulk":
                senders[r["id"]] = r
    flows = []
    for f in sorted(rdir.glob("bulk*.json")):
        b = json.loads(f.read_text())
        s = senders.get(b["flow"], {})
        if b["transport"] == "tcp" and s.get("tcp_info") and s.get("sent_bytes"):
            loss_pct = 100 * s["tcp_info"]["total_retrans"] / (s["sent_bytes"] / 1448)
        elif b["transport"] == "quic" and s.get("quic", {}).get("sent"):
            loss_pct = 100 * s["quic"]["lost"] / s["quic"]["sent"]
        else:
            loss_pct = math.nan
        lo, hi = (int(round(x / b["bin_s"])) for x in WINDOW)
        win = b["bins"][lo:hi]
        flows.append({"flow": b["flow"], "transport": b["transport"], "outcome": b["outcome"],
                      "goodput_mbps": round(sum(win) * 8 / (WINDOW[1] - WINDOW[0]) / 1e6, 3),
                      "loss_pct": round(loss_pct, 3), "t_end": b.get("t_end"),
                      "bins": b["bins"], "bin_s": b["bin_s"]})
    return flows


def jain(xs: list[float]) -> float:
    return sum(xs) ** 2 / (len(xs) * sum(x * x for x in xs)) if xs and any(xs) else math.nan


def run_summary(rdir: Path) -> tuple[dict, list[dict]]:
    meta = json.loads((rdir / "run.json").read_text())
    reqs = request_rows(rdir, meta)
    row = {k: meta[k] for k in ("run_id", "qdisc", "bulk", "rep")}
    row["variant"] = meta.get("variant", "")
    for t in TRANSPORTS:
        rs = [r for r in reqs if r["transport"] == t]
        ok = [r["elapsed_ms"] for r in rs if r["outcome"] == "ok"]
        pen = [r["elapsed_ms"] if r["outcome"] == "ok" else meta["short"]["timeout"] * 1000 for r in rs]
        row.update({
            f"{t}_n": len(rs), f"{t}_fail": len(rs) - len(ok),
            f"{t}_p50": round(pct(ok, 50), 1), f"{t}_p95": round(pct(ok, 95), 1),
            f"{t}_p99": round(pct(ok, 99), 1), f"{t}_p95_pen": round(pct(pen, 95), 1),
            f"{t}_secure_med": round(st.median([r["secure_ms"] for r in rs if r["secure_ms"]]), 1) if ok else math.nan,
            f"{t}_loss_frac": round(sum(r["client_loss"] or r["server_loss"] for r in rs) / len(rs), 3) if rs else math.nan,
            f"{t}_hs_loss": sum(r["client_loss"] for r in rs),
        })
    flows = bulk_stats(rdir)
    by_t = {}
    for f in flows:
        by_t.setdefault(f["transport"], []).append(f["goodput_mbps"])
    row["bulk_total_mbps"] = round(sum(f["goodput_mbps"] for f in flows), 3)
    row["bulk_tcp_mbps"] = round(sum(by_t.get("tcp", [])), 3)
    row["bulk_quic_mbps"] = round(sum(by_t.get("quic", [])), 3)
    for t in TRANSPORTS:
        losses = [f["loss_pct"] for f in flows if f["transport"] == t and not math.isnan(f["loss_pct"])]
        row[f"bulk_{t}_loss_pct"] = round(st.mean(losses), 3) if losses else math.nan
    if by_t.get("tcp") and by_t.get("quic"):
        row["quic_share"] = round(row["bulk_quic_mbps"] / row["bulk_total_mbps"], 4)
    if len(flows) == 2:
        g = [f["goodput_mbps"] for f in flows]
        row["jain"] = round(jain(g), 4)
        row["flow0_share"] = round(g[0] / sum(g), 4) if sum(g) else math.nan
    row.update(qdisc_stats(rdir))
    c = meta.get("counters_delta", {})
    udp_err = sum(v for ns in c.values() for k, v in ns.items() if k.startswith("Udp.") and "Errors" in k)
    row["udp_errors"] = udp_err
    srv = c.get("acn-server", {})
    row["tcp_ce_delivered"] = srv.get("TcpExt.TCPDeliveredCE", 0)
    row["tcp_ecn_negotiated"] = int(any("ECN" in k for k in srv) or row["tcp_ce_delivered"] > 0)
    row["server_cpu_quic_s"] = meta.get("server_cpu_s", {}).get("quic")
    # ---------------------------------------------------------------- validity
    reasons = []
    if any(rc != 0 for rc in meta.get("client_rc", [])):
        reasons.append("client_exit")
    if any(r["late_s"] > LATE_LIMIT_S for r in reqs):
        reasons.append("late_start")
    if any(f["outcome"] != "ok" for f in flows):
        reasons.append("bulk_failed")
    if udp_err:
        reasons.append("udp_socket_drops")
    # Bottleneck evidence: the leaf queue under test must be the one regulating the bulk flows,
    # i.e. it drops packets during the window. Link utilization is reported, not gated: with
    # one flow at a ~47 ms RTT, CoDel and FQ-CoDel keep the queue so short that the link is
    # not always full, and that utilization cost is a result.
    if meta["bulk"] != "none" and not (row.get("leaf_drops_window") or row.get("leaf_marks_window")):
        reasons.append("bottleneck_not_active")
    row["utilization"] = round(row.get("tx_mbps_window", math.nan) / (LINK_BPS / 1e6), 4)
    if len(reqs) != meta["short"]["count"]:
        reasons.append("missing_requests")
    row["valid"] = int(not reasons)
    row["reasons"] = ";".join(reasons)
    return row, reqs


# ------------------------------------------------------------------ cells
def cell_table(runs: list[dict]) -> list[dict]:
    metrics = ["tcp_p50", "tcp_p95", "tcp_p99", "tcp_p95_pen", "quic_p50", "quic_p95", "quic_p99",
               "quic_p95_pen", "tcp_fail", "quic_fail", "tcp_loss_frac", "quic_loss_frac",
               "bulk_total_mbps", "bulk_tcp_mbps", "bulk_quic_mbps", "jain", "flow0_share", "quic_share",
               "bulk_tcp_loss_pct", "bulk_quic_loss_pct", "tcp_hs_loss", "quic_hs_loss",
               "queue_delay_median_ms", "queue_delay_p95_ms", "leaf_drops_window", "leaf_marks_window",
               "tcp_ce_delivered", "tx_mbps_window",
               "utilization"]
    cells = {}
    for r in runs:
        if r["valid"]:
            cells.setdefault((r["qdisc"], r["bulk"], r.get("variant", "")), []).append(r)
    out = []
    for (q, b, v), rs in sorted(cells.items()):
        row = {"qdisc": q, "bulk": b, "variant": v, "runs": len(rs)}
        for m in metrics:
            vals = [r[m] for r in rs if isinstance(r.get(m), (int, float)) and not math.isnan(r[m])]
            if vals:
                row[f"{m}_med"] = round(st.median(vals), 3)
                row[f"{m}_min"] = round(min(vals), 3)
                row[f"{m}_max"] = round(max(vals), 3)
        out.append(row)
    return out


def write_csv(path: Path, rows: list[dict]) -> None:
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, keys)
        w.writeheader()
        w.writerows(rows)


def analyze(campaign: Path) -> tuple[list[dict], list[dict], list[dict]]:
    runs, reqs = [], []
    for rdir in sorted((campaign / "runs").iterdir()):
        if (rdir / "run.json").exists():
            r, q = run_summary(rdir)
            runs.append(r)
            reqs += q
    plan_path = campaign / "plan.json"
    if plan_path.exists():
        links = {r["run_id"]: r for r in json.loads(plan_path.read_text())["runs"]}
        for r in runs:
            r["replaced_by"] = links.get(r["run_id"], {}).get("replaced_by", "")
            r["replaces"] = links.get(r["run_id"], {}).get("replaces", "")
    cells = cell_table(runs)
    write_csv(campaign / "runs.csv", runs)
    write_csv(campaign / "requests.csv", reqs)
    write_csv(campaign / "cells.csv", cells)
    return runs, reqs, cells


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("campaign", type=Path)
    p.add_argument("--plots", action="store_true")
    a = p.parse_args()
    runs, reqs, cells = analyze(a.campaign)
    bad = [r for r in runs if not r["valid"]]
    print(f"{len(runs)} runs, {len(runs) - len(bad)} valid; invalid: "
          + ", ".join(f"{r['run_id']}({r['reasons']})" for r in bad))
    if a.plots:
        from . import plots
        plots.make_all(a.campaign, runs, reqs, cells)


if __name__ == "__main__":
    main()
