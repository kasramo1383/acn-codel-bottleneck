"""Check every run, then print and save the results.

python3 phase2-pias-style/analyze.py phase2-pias-style/results/main
"""
import csv
import json
import re
import statistics
import sys
from pathlib import Path

SOURCE = {"A": "10.77.3.2", "B": "10.77.4.2"}
RULES = ("connection", "pias", "automatic", "droptail", "pias-droptail",
         "codel", "pias-codel")
QUEUE = {"droptail": "pfifo", "codel": "codel"}
MIB = 1 << 20


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sent(classes, line):
    """Bytes that went through one line of the router."""
    found = re.search(rf"class htb 1:{line} .*?Sent (\d+) bytes", classes, re.S)
    return int(found[1]) if found else 0


def check(d):
    m = json.loads((d / "run.json").read_text())
    n = m["connections"]
    need(m["exits"] == {"A": 0, "B": 0} and m["servers_running"] and m["server_exit"] == 0,
         "process exit")
    row = {k: m[k] for k in ("id", "round", "rule", "connections")}
    for user, conns, size in (("A", n, 32 * MIB // n), ("B", 1, 2 * MIB)):
        job = json.loads((d / f"{user}.json").read_text())
        reqs = job["requests"]
        need(len(reqs) == len(job["connections"]) == conns, "connection count")
        need(all(c["local"][0] == SOURCE[user] and c["ready"] < 0 and c["protocol"] == "tcp"
                 for c in job["connections"]), "wrong connections, or not ready in time")
        need(all(r["outcome"] == "ok" and r["correct"] and r["body_bytes"] == size
                 and 0 <= r["start"] <= 0.1 for r in reqs), "download failed or started late")
        row[f"{user}_s"] = max(r["last"] for r in reqs)
    counters, final = m["counters_after_B"], m["classes_final"]
    need(("table ip pias" in counters) == m["rule"].startswith("pias")
         and ("table ip usage" in counters) == (m["rule"] == "automatic"), "wrong counters")
    kinds = set(re.findall(r"qdisc (\w+)", m["qdisc"])) - {"htb"}
    need(kinds == {QUEUE.get(m["rule"].removeprefix("pias-"), "fq_codel")}, "wrong kind of queue")
    if m["rule"].startswith("pias"):
        need(all(sent(final, line) for line in (10, 20, 30)), "a line was never used")
        # One connection sends most of the file from the slowest line. Eight almost never reach it.
        need((sent(final, 40) > 16 * MIB) == (n == 1), "unexpected traffic in the slowest line")
    if m["rule"] == "automatic":
        need(sent(final, 20) > 24 * MIB, "A was not moved to the slow line")
    return row


def main():
    root = Path(sys.argv[1])
    planned = json.loads((root / "plan.json").read_text())
    rows, bad = [], 0
    for p in planned:
        try:
            rows.append(check(root / "runs" / p["id"]))
        except (ValueError, KeyError, OSError) as e:
            print("rejected:", p["id"], e)
            bad += 1
    with (root / "runs.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, ["id", "round", "rule", "connections", "A_s", "B_s"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} of {len(planned)} runs passed the checks")
    for n in (1, 8):
        for rule in RULES:
            g = [r for r in rows if (r["connections"], r["rule"]) == (n, rule)]
            if g:
                print(f"{n} conn  {rule:13}", "  ".join(
                    f"{k}={statistics.median(r[k] for r in g):.2f} "
                    f"({min(r[k] for r in g):.2f}-{max(r[k] for r in g):.2f})"
                    for k in ("A_s", "B_s")), f" n={len(g)}")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
