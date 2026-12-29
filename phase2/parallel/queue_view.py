"""Build the offline A/B policy comparison from verified logs (standard library)."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from .analyze import collect, read, require
from .replay import job_data


def payload(root, *, completed_blocks=False):
    require(read(root / "plan.json")["mode"] == "ab", "use an A/B measurement directory")
    rows, checks, n = collect(root, partial=completed_blocks)
    if completed_blocks:
        counts = Counter(r["block"] for r in rows)
        rows = [r for r in rows if counts[r["block"]] == 39]
        require(rows, "no complete A/B block")
        slots = {r["slot"] for r in rows}
        checks = [c for c in checks if c["attempt"].rsplit("-try", 1)[0] in slots]
    else:
        require(len(rows) == n == 195, "incomplete A/B campaign")
    return pack(root, rows, checks)


def pack(root, rows, checks):
    """Keep actual receiver bins for each race, including the last partial bin."""
    results = []
    fields = ("run_id", "block", "policy", "kind", "layout", "A_mbps", "B_mbps", "A_share_pct",
              "user_jain", "connection_jain", "total_mbps", "A_s", "B_s", "sum_completion_s",
              "job_mbps", "utilization_pct", "tx_mbps", "leaf_drops", "drops_per_s",
              "router_window_s", "drain_ms", "max_sample_gap_s", "max_start_ms")
    for row in rows:
        rec = {k: row[k] for k in fields if k in row}
        if row["kind"] == "race":
            for user in ("A", "B"):
                job = job_data(root / "runs" / row["run_id"], user)
                require(job["t"] == row[user + "_s"], "race timestamp mismatch")
                require(len(job["bytes"]) == int(job["t"] / 0.1) + 2,
                        "last receive bin must contain the last byte")
                rec[user] = job["bytes"]
        results.append(rec)
    return dict(rows=results, attempts=len(checks))


def render(data):
    template = Path(__file__).with_name("queue-template.html").read_text(encoding="utf-8")
    require(template.count("DATA_INSERT") == 1, "unexpected comparison template")
    raw = json.dumps(data, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    return template.replace("DATA_INSERT", raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, default=Path("output/phase2-ab-queues.html"))
    parser.add_argument("--completed-blocks", action="store_true",
                        help="preview only full, verified blocks during collection")
    args = parser.parse_args()
    data = payload(args.root, completed_blocks=args.completed_blocks)
    page = render(data)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(args.out, f"({len(data['rows'])} verified runs)")


if __name__ == "__main__":
    main()
