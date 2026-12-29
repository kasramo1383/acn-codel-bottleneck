"""Reproduce the Phase 2 review from the archived runs, without running a network.

Run from the repository root with Python 3.10+. No packages are required.
The default is read-only. --refresh only replaces the data in classroom.html.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from phase2 import analyze  # noqa: E402

POLICIES = analyze.QDISCS
MIX = "tcp+quic"
# Throughput and delay weights from McClure et al., NINeS 2026, section 4.2.
WEIGHTS = ((1, 100), (1, 2), (1, 1), (2, 1), (100, 1))


def check(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def utility(run: dict, transport: str, throughput: int, delay: int) -> float:
    """Local adaptation of Eq. 1 with aggregate bulk goodput and short p95."""
    return (throughput * math.log2(run["goodput"] / 10)
            - delay * math.log2(run[transport] / 1000))


def compare(mixed: list[dict], transport: str, wt: int, wd: int) -> dict:
    by_queue = {}
    for q in POLICIES:
        runs = sorted((r for r in mixed if r["queue"] == q), key=lambda r: r["rep"])
        check([r["rep"] for r in runs] == [1, 2, 3, 4, 5], f"Incomplete blocks for {q}")
        by_queue[q] = [utility(r, transport, wt, wd) for r in runs]
    scores = {q: median(values) for q, values in by_queue.items()}
    best = max(scores, key=scores.get)
    wins = [max(POLICIES, key=lambda q: by_queue[q][i]) for i in range(5)]
    leave_out = [max(POLICIES, key=lambda q: median(by_queue[q][:i] + by_queue[q][i+1:]))
                 for i in range(5)]
    # Keep the exported numbers stable across platform math libraries.
    return {"scores": {q: round(value, 10) for q, value in scores.items()},
            "best": best, "blocks": wins, "leave_out": leave_out}


def overlimit(folder: Path) -> int:
    samples = analyze.jsonl(folder / "qdisc-samples.jsonl")
    values = [(s["t"], next(x["drop_overlimit"] for x in s["qdisc"]
                             if x.get("parent") == "1:10" and x["kind"] == "fq_codel"))
              for s in samples]
    check(all(a <= b for (_, a), (_, b) in zip(values, values[1:])), f"Reset in {folder}")
    # Bracket both boundaries with the samples OUTSIDE the window as a conservative check.
    before = max(v for t, v in values if t <= analyze.WINDOW[0])
    after = min(v for t, v in values if t >= analyze.WINDOW[1])
    return after - before


def read_campaign(suffix: str) -> list[dict]:
    path = ROOT / "results" / ("phase2-20261220" + suffix)
    with (path / "runs.csv").open(newline="") as stream:
        saved = list(csv.DictReader(stream))
    planned = json.loads((path / "plan.json").read_text())["runs"]
    check(len(planned) == len(saved) == len({r["run_id"] for r in saved})
          and {r["run_id"] for r in planned} == {r["run_id"] for r in saved},
          f"Plan mismatch in {path}")
    accepted = []
    missing_bulk = []
    for recorded in saved:
        name = recorded["run_id"]
        folder = path / "runs" / name
        summary, rows = analyze.run_summary(folder)
        for key, value in recorded.items():
            if key not in ("replaces", "replaced_by"):
                check(value == str(summary.get(key, "")), f"{name} disagrees on {key}")
        if not summary["valid"]:
            print(f"Excluded {name} ({summary['reasons']})")
            continue
        rows.sort(key=lambda r: r["i"])
        check([r["i"] for r in rows] == list(range(100)), f"Request IDs in {name}")
        clients = analyze.jsonl(folder / "short.jsonl")
        senders = [s for t in analyze.TRANSPORTS for s in analyze.jsonl(folder / f"server-{t}.jsonl")]
        replies = [s for s in senders if s.get("path") == "/short"]
        check(all(c["id"] == f"s{c['i']}" and c["body_bytes"] == 65536 for c in clients)
              and Counter((c["transport"], c["id"]) for c in clients)
              == Counter((s["transport"], s["id"]) for s in replies)
              and all(s["sent_bytes"] == 65536 and s["outcome"] == "ok" for s in replies),
              f"Unmatched or incomplete short transfers in {name}")
        check(all(r["outcome"] == "ok" and r["server_matched"] and r["server_lost_pkts"] is not None
                  and r["transport"] == ("tcp" if r["i"] % 2 == 0 else "quic") for r in rows),
              f"Unexpected request or missing counter in {name}")
        bulk, queue = summary["bulk"], summary["qdisc"]
        expected = [] if bulk == "none" else bulk.split("+")
        observed = [json.loads(f.read_text()) for f in sorted(folder.glob("bulk*.json"))]
        logged = {(s["transport"], s["id"]) for s in senders if s.get("path") == "/bulk"}
        missing_bulk.extend((name, b["flow"]) for b in observed
                            if (b["transport"], b["flow"]) not in logged)
        check([b["transport"] for b in observed] == expected
              and all(b["status"] == 200 and b["t_done"] >= 60
                      and len(b["bins"]) * b["bin_s"] >= 60
                      and sum(b["bins"]) == b["body_bytes"] for b in observed),
              f"Bulk coverage in {name}")
        run = dict(id=name, queue=queue, bulk=bulk, variant=summary["variant"], rep=summary["rep"],
                   goodput=summary["bulk_total_mbps"], tcp=summary["tcp_p95"], quic=summary["quic_p95"],
                   share=summary.get("quic_share"), marks=summary["leaf_marks_window"])
        if queue == "fq_codel":
            run["overlimit"] = overlimit(folder)
            if not suffix and bulk != MIX:
                run["affected"] = sum(r["server_lost_pkts"] > 0 for r in rows[::2])
        if bulk == MIX and suffix != "-ablation":
            # One entry per short TCP connection, in schedule order.
            run["short"] = [[r["elapsed_ms"], r["server_lost_pkts"]] for r in rows[::2]]
            run["tcp_p50"] = summary["tcp_p50"]
            if queue == "fq_codel":
                counters = {s["id"]: s["quic"] for s in replies if s["transport"] == "quic"}
                run["h3"] = [[r["elapsed_ms"], counters[f"s{r['i']}"]["lost"],
                              counters[f"s{r['i']}"]["pto"]] for r in rows[1::2]]
        if not suffix and bulk == "tcp" and queue == "pfifo":
            run["after_secure"] = [round(analyze.pct([r["elapsed_ms"] - r["secure_ms"]
                                                      for r in rows if r["transport"] == t], 95), 2)
                                   for t in analyze.TRANSPORTS]
        accepted.append(run)
    print(f"{path.name}  {len(accepted)} of {len(saved)} accepted")
    for name, flow in missing_bulk:
        print(f"Missing sender log for {name}/{flow}. Using client goodput only.")
    return accepted


def report() -> dict:
    main = read_campaign("")
    ablation = read_campaign("-ablation")
    ecn = read_campaign("-ecn")
    check((len(main), len(ablation), len(ecn)) == (66, 21, 16), "Unexpected campaign size")
    mixed = [r for r in main if r["bulk"] == MIX]
    marking = [r for r in ecn if r["queue"] == "fq_codel"]
    for q in POLICIES:
        runs = [r for r in mixed if r["queue"] == q]
        times, counts = zip(*(point for r in runs for point in r["short"]))
        print(f"{q:9}  {len(counts)} TCP, {sum(x > 0 for x in counts)} affected, "
              f"{sum(x > 1 for x in counts)} multiple, {sum(counts)} retransmissions, "
              f"{min(times)}–{max(times)} ms, p50 {median(r['tcp_p50'] for r in runs)} ms, "
              f"p95 {median(r['tcp'] for r in runs)} ms, "
              f"bulk {median(r['goodput'] for r in runs)} Mbit/s")
    fq = [r for r in mixed if r["queue"] == "fq_codel"]
    for load in ("tcp", "quic", "tcp+tcp", "quic+quic"):
        counts = [r["affected"] for r in main if r["queue"] == "fq_codel" and r["bulk"] == load]
        print(f"FQ-CoDel {load}: {sum(counts)}/{50 * len(counts)} TCP downloads with retransmissions")
    for deadline in (300, 350):
        for transport, key in (("TCP", "short"), ("QUIC", "h3")):
            on_time = [sum(pt[0] <= deadline for pt in r[key]) for r in fq]
            print(f"FQ-CoDel by {deadline} ms: {transport} {sum(on_time)}/250, by run {on_time}")
    quic = [point for r in fq for point in r["h3"]]
    print("QUIC (declared lost, PTO)", Counter((lost, pto) for _, lost, pto in quic))
    print("QUIC above 350 ms (ms, declared lost, PTO)", sorted(p for p in quic if p[0] > 350))
    print("Post-handshake p95, drop-tail with one TCP bulk",
          [median(x) for x in zip(*(r["after_secure"] for r in main if "after_secure" in r))])
    print("FQ-CoDel overlimit deltas, main mixed + ECN", [r["overlimit"] for r in fq + marking])
    for variant in ("", "ecn"):
        rs = [r for r in marking if r["variant"] == variant]
        check(len(rs) == 4, "Missing FQ-CoDel ECN run")
        print("FQ-CoDel", variant or "noecn", "TCP affected",
              sum(n > 0 for r in rs for _, n in r["short"]), "p95", median(r["tcp"] for r in rs),
              "QUIC share", median(r["share"] for r in rs))
    choices = {}
    for t in analyze.TRANSPORTS:
        choices[t] = []
        for wt, wd in WEIGHTS:
            result = compare(mixed, t, wt, wd)
            winner = result["best"]
            print(f"{t} {wt:3}/{wd:<3} {winner:9}  {result['blocks'].count(winner)}/5 blocks, "
                  f"{result['leave_out'].count(winner)}/5 leave-one-block-out selections")
            choices[t].append(result)
    return {"runs": mixed, "ecn": marking, "weights": WEIGHTS, "choices": choices}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Update the demo's embedded data")
    args = parser.parse_args()
    payload = json.dumps(report(), separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    demo = HERE / "classroom.html"
    start, opening, rest = demo.read_text().partition('<script id="observations" type="application/json">')
    current, closing, end = rest.partition("</script>")
    check(bool(opening and closing), "Missing data slot")
    if args.refresh:
        demo.write_text(start + opening + "\n" + payload + "\n" + closing + end)
    else:
        check(json.loads(current) == json.loads(payload), "Demo differs from the archives")
        print("Embedded data and scores match the archives.")


if __name__ == "__main__":
    main()
