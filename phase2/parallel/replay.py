"""Build the standalone class demo from the archived client logs, offline."""

from __future__ import annotations

import argparse
import itertools
import json
from pathlib import Path

from .analyze import cells, collect, jsonl, paired, read, require

PRIMARY = ("quic1x1", "quic1x8", "quic8x1", "tcp1x1", "tcp8x1")
COMPARE = ("quic1x8", "quic8x1")


def job_data(path, user):
    requests = read(path / (user + ".json"))["requests"]
    windows = itertools.zip_longest(*(r["bins"] for r in requests), fillvalue=0)
    cumulative = list(itertools.accumulate(map(sum, windows), initial=0))
    require(cumulative[-1] == (32 if user == "A" else 2) * 2**20, "replay file size")
    return dict(t=max(r["last"] for r in requests), bytes=cumulative)


def short_data(path):
    ordered = sorted(jsonl(path / "short.jsonl"), key=lambda r: r["i"])
    return [dict(id=r["id"], start=r["scheduled_s"] + r["late_s"],
                 protocol=r["transport"], secure=r.get("secure_ms"),
                 ms=r["elapsed_ms"], outcome=r["outcome"]) for r in ordered]


def checked(root, mode):
    rows, checks, n = collect(root / mode)
    require(len(rows) == n and read(root / mode / "plan.json")["mode"] == mode,
            f"incomplete or unexpected {mode} dataset")
    return rows


def payload(root, *, sweep=False):
    rows = checked(root, "main")
    index = {(r["block"], r["kind"], r["layout"]): r for r in rows}
    stats = {c["layout"]: c for c in cells(rows) if c["kind"] == "steady"}
    data = dict(cases=[], pairs=[], short=[], sweep=None)
    keys = ("A_mbps", "B_mbps", "A_share_pct", "C_tcp_p95_ms", "C_quic_p95_ms",
            "connection_jain", "user_jain")
    for layout in PRIMARY:
        c = stats[layout]
        data["cases"].append(dict(layout=layout, n=c["runs"], overlap=c["C_overlap"],
                                  adjacent=c["C_adjacent"], fail=c["C_tcp_fail"] + c["C_quic_fail"],
                                  **{k: c[k + "_median"] for k in keys}))
    for block in range(1, 6):
        pair, short = [], []
        for layout in COMPARE:
            race = index[block, "race", layout]
            folder = root / "main" / "runs" / race["run_id"]
            pair.append(dict(id=folder.name, a=job_data(folder, "A"), b=job_data(folder, "B")))
            load = index[block, "steady", layout]
            folder = root / "main" / "runs" / load["run_id"]
            short.append(dict(id=folder.name, requests=short_data(folder)))
        data["pairs"].append(pair)
        data["short"].append(short)
    if sweep:
        extra = checked(root, "sweep")
        metrics = ("A_s", "B_s", "A_share_pct", "A_mbps", "B_mbps", "C_tcp_p95_ms",
                   "C_quic_p95_ms")
        data["sweep"] = dict(
            results=[{k: r[k] for k in ("block", "kind", "layout", *metrics) if k in r}
                     for r in extra],
            comparisons=[{k: r[k] for k in ("block", "treatment", "A_s_delta", "B_s_delta",
                                             "B_s_ratio")} for r in paired(extra) if r["kind"] == "race"])
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, default=Path("output/parallel-download-race.html"))
    parser.add_argument("--sweep", action="store_true", help="include completed follow-up blocks")
    args = parser.parse_args()
    source = Path(__file__).with_name("replay-template.html").read_text(encoding="utf-8")
    require(source.count("DATA_INSERT") == 1, "unexpected replay template")
    obj = payload(args.root, sweep=args.sweep)
    serialized = json.dumps(obj, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(source.replace("DATA_INSERT", serialized), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
