"""Check every run, then print and save the results.

python3 phase2-both-win/analyze.py phase2-both-win/results/trial
"""
import csv
import json
import re
import statistics
import sys
from pathlib import Path

SOURCE = {"A": "10.77.3.2", "B": "10.77.4.2"}
WINDOW = (5, 30)  # seconds used for the bandwidth share


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sent(classes, classid):
    """Bytes that went through one HTB class."""
    found = re.search(rf"class htb {classid} .*?Sent (\d+) bytes", classes, re.S)
    return int(found[1]) if found else 0


def queues(classes, handle):
    """FQ-CoDel queues that were active when the snapshot was taken."""
    return len(re.findall(rf"class fq_codel {handle}:", classes))


def check(d):
    m = json.loads((d / "run.json").read_text())
    need(m["exits"] == {"A": 0, "B": 0} and m["servers_running"] and m["server_exits"] == [0, 0],
         "process exit")
    need(not any(v for ns in m["kernel"].values() for k, v in ns.items()
                 if k.startswith("Udp.") and "Errors" in k), "UDP socket errors")
    row = {k: m[k] for k in ("id", "round", "kind", "connections", "rule")}
    rates = {}
    for user in "AB":
        job = json.loads((d / f"{user}.json").read_text())
        reqs, conns = job["requests"], job["connections"]
        need(len(conns) == (m["connections"] if user == "A" else 1), "connection count")
        need(all(c["local"][0] == SOURCE[user] and c["ready"] < 0 for c in conns),
             "wrong address, or connection not ready at the start")
        need(all(r["outcome"] == "ok" and r["correct"] and 0 <= r["start"] <= 0.1 for r in reqs),
             "download failed or started late")
        if m["kind"] == "race":
            need(sum(r["body_bytes"] for r in reqs) == (32 if user == "A" else 2) << 20, "file size")
            row[f"{user}_s"] = max(r["last"] for r in reqs)
        else:
            lo, hi = WINDOW
            need(all(r["last"] >= hi - 0.1 for r in reqs), "download ended inside the window")
            rates[user] = sum(sum(r["bins"][round(lo / r["bin_s"]):round(hi / r["bin_s"])])
                              for r in reqs) * 8 / (hi - lo) / 1e6
    if rates:
        row.update(A_mbps=rates["A"], B_mbps=rates["B"],
                   A_share_pct=100 * rates["A"] / sum(rates.values()))
    now = m["classes_at_1s"]
    if m["rule"] == "background":
        a, b = sent(m["classes_final"], "1:20"), sent(m["classes_final"], "1:10")
        need(a > 0 and b > 0, "the label did not separate the traffic")
        if m["kind"] == "race":
            need(a > 32 << 20 and (2 << 20) < b < (4 << 20), "traffic in the wrong line")
    else:
        row["queues_at_1s"] = queues(now, 10)
        if m["rule"] == "person":
            need(row["queues_at_1s"] <= 2, "more than one queue per person")
    return row


def main():
    root = Path(sys.argv[1])
    planned = json.loads((root / "plan.json").read_text())
    rows, bad = [], 0
    for p in planned:
        d = root / "runs" / p["id"]
        if not (d / "run.json").exists():
            print("not finished:", p["id"])
            bad += 1
            continue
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
    print(f"{len(rows)} of {len(planned)} runs passed the checks\n")
    for kind, keys in (("race", ("A_s", "B_s")), ("steady", ("A_share_pct", "A_mbps", "B_mbps"))):
        for n in (1, 8):
            for rule in ("connection", "person", "background"):
                group = [r for r in rows if (r["kind"], r["connections"], r["rule"]) == (kind, n, rule)]
                if group:
                    print(f"{kind:7}{n} conn  {rule:11}", "  ".join(
                        f"{k}={statistics.median(r[k] for r in group):.2f}" for k in keys),
                        f" queues={group[0].get('queues_at_1s', '-')}  n={len(group)}")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
