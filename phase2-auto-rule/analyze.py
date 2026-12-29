"""Check every run, then print and save the results.

python3 phase2-auto-rule/analyze.py phase2-auto-rule/results/main
"""
import csv
import json
import re
import statistics
import sys
from pathlib import Path

SOURCE = {"A": "10.77.3.2", "B": "10.77.4.2"}
RULES = ("connection", "person", "background", "automatic")
WINDOW = (5, 20)  # seconds after B arrived, used for the bandwidth share
MIB = 1 << 20


def need(ok, message):
    if not ok:
        raise ValueError(message)


def over_limit(listing):
    """Addresses the router had marked as heavy: their counter reached the 4 MiB limit."""
    return {ip for ip, n, unit in re.findall(
        r"(10\.77\.\d\.2) quota over 4 mbytes(?: used (\d+) (\w+))?", listing)
        if unit == "mbytes" and int(n) >= 4}


def check(d):
    m = json.loads((d / "run.json").read_text())
    need(m["exits"] == {"A": 0, "B": 0} and m["servers_running"] and m["server_exits"] == [0, 0],
         "process exit")
    need(not any(v for ns in m["kernel"].values() for k, v in ns.items()
                 if k.startswith("Udp.") and "Errors" in k), "UDP socket errors")
    share = m["kind"] == "share"
    row = {k: m[k] for k in ("id", "kind", "round", "rule")}
    rates = {}
    for user, n in (("A", 8), ("B", 1)):
        job = json.loads((d / f"{user}.json").read_text())
        reqs, conns = job["requests"], job["connections"]
        need(len(conns) == n and all(c["local"][0] == SOURCE[user] and c["ready"] < 0
                                     for c in conns), "wrong connections, or not ready in time")
        need(all(r["outcome"] == "ok" and r["correct"] and 0 <= r["start"] <= 0.1 for r in reqs),
             "download failed or started late")
        if share:
            lo, hi = (t + (m["arrival"] if user == "A" else 0) for t in WINDOW)
            need(all(r["last"] >= hi - 0.1 for r in reqs), "download ended inside the window")
            rates[user] = sum(sum(r["bins"][round(lo / r["bin_s"]):round(hi / r["bin_s"])])
                              for r in reqs) * 8 / (hi - lo) / 1e6
        else:
            need(sum(r["body_bytes"] for r in reqs) == (32 if user == "A" else 2) * MIB, "file size")
            row[f"{user}_s"] = max(r["last"] for r in reqs)
    if share:
        row.update(A_mbps=rates["A"], B_mbps=rates["B"],
                   A_share_pct=100 * rates["A"] / sum(rates.values()))
    if m["rule"] == "automatic":
        need(over_limit(m["usage_1s_after_B"]) == {SOURCE["A"]}, "only A should be over the limit")
        if share:
            need(over_limit(m["usage_12s_after_B"]) == set(SOURCE.values()),
                 "both should be over the limit")
    else:
        need(not m["usage_1s_after_B"], "the counters were left on")
    return row


def main():
    root = Path(sys.argv[1])
    planned = json.loads((root / "plan.json").read_text())
    rows, bad = [], 0
    for p in planned:
        d = root / "runs" / p["id"]
        try:
            rows.append(check(d))
        except (ValueError, KeyError, OSError) as e:
            print("rejected:", p["id"], e)
            bad += 1
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with (root / "runs.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fields)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} of {len(planned)} runs passed the checks")
    for kind, keys in (("file", ("A_s", "B_s")), ("share", ("A_share_pct", "A_mbps", "B_mbps"))):
        for rule in RULES:
            group = [r for r in rows if (r["kind"], r["rule"]) == (kind, rule)]
            if group:
                print(f"{kind:6}{rule:11}", "  ".join(
                    f"{k}={statistics.median(r[k] for r in group):.2f} "
                    f"({min(r[k] for r in group):.2f}-{max(r[k] for r in group):.2f})"
                    for k in keys), f" n={len(group)}")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
