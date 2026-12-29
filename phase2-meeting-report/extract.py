"""Recompute every figure used in index.html from the saved Phase 2 evidence.

Read-only on results/ and on the results/ folders of phase2-both-win, phase2-auto-rule and phase2-pias-style. Run from the repository root:
    python3 phase2-meeting-report/extract.py            # print the numbers
    python3 phase2-meeting-report/extract.py --build    # also rebuild index.html
"""
import base64, csv, json, math, sys
from collections import defaultdict
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
RES = HERE.parent / "results"
MAIN, ABL, ECN = (RES / f"phase2-20261220{s}" for s in ("", "-ablation", "-ecn"))
PAR, AB = RES / "phase2-parallel-20261223", RES / "phase2-ab-20261223/main"
BOTH = HERE.parent / "phase2-both-win/results/main"
AUTO = HERE.parent / "phase2-auto-rule/results/main"
PIAS = [HERE.parent / "phase2-pias-style/results" / d for d in ("main", "droptail", "codel")]
QUEUES = ("pfifo", "codel", "fq_codel")
LAYOUTS = ("quic1x8", "quic2x4", "quic4x2", "quic8x1")


def rows(path):
    with open(path, newline="") as f:
        out = list(csv.DictReader(f))
    for r in out:
        for k, v in r.items():
            try:
                r[k] = float(v)
            except (TypeError, ValueError):
                pass
    return out


def mmm(values):
    """Median, lowest, highest. Rounding happens once, when the number is shown."""
    v = list(values)
    return [median(v), min(v), max(v)]


def p95(values):
    v = sorted(values)
    return v[math.ceil(0.95 * len(v)) - 1]


def study1():
    out = {}
    valid = [r for r in rows(MAIN / "runs.csv") if r["valid"] == 1]
    cells = defaultdict(list)
    for r in valid:
        cells[r["qdisc"], r["bulk"]].append(r)
    out["cells"] = {
        f"{q}|{b}": dict(
            n=len(rs), tcp=mmm((r["tcp_p95"] for r in rs)), quic=mmm((r["quic_p95"] for r in rs)),
            tcp50=mmm((r["tcp_p50"] for r in rs)), quic50=mmm((r["quic_p50"] for r in rs)),
            queue=mmm((r["queue_delay_median_ms"] for r in rs)), util=mmm((r["utilization"] for r in rs)),
            bulk=mmm(r["bulk_total_mbps"] or 0 for r in rs) if b != "none" else None,
            share=mmm(r["quic_share"] for r in rs) if b == "tcp+quic" else None,
            flow0=mmm(r["flow0_share"] for r in rs) if b in ("tcp+tcp", "quic+quic") else None)
        for (q, b), rs in cells.items()}
    out["quic_lower"] = [sum(r["quic_p95"] < r["tcp_p95"] for r in valid), len(valid)]
    ok_runs = {r["run_id"] for r in valid}
    req = [r for r in rows(MAIN / "requests.csv") if r["run_id"] in ok_runs]
    after = defaultdict(lambda: defaultdict(list))
    for r in req:
        after[r["qdisc"], r["bulk"], r["transport"]][r["run_id"]].append(r["elapsed_ms"] - r["secure_ms"])
    out["after_setup_1tcp"] = {f"{q}|{t}": round(median(p95(v) for v in after[q, "tcp", t].values()), 1)
                               for q in QUEUES for t in ("tcp", "quic")}
    idle = [r for r in req if r["bulk"] == "none"]
    out["idle_secure"] = {t: round(median(r["secure_ms"] for r in idle if r["transport"] == t), 1) for t in ("tcp", "quic")}
    # Milestones and loss, pooled over the bulk-loaded runs of each queue
    out["phases"], out["loss"] = {}, {}
    for q in ("idle",) + QUEUES:
        for t in ("tcp", "quic"):
            rs = [r for r in req if r["transport"] == t and
                  (r["bulk"] == "none" if q == "idle" else r["qdisc"] == q and r["bulk"] != "none")]
            out["phases"][f"{q}|{t}"] = [median(r["secure_ms"] for r in rs), median(r["elapsed_ms"] for r in rs),
                                         median(r["elapsed_ms"] - r["secure_ms"] for r in rs)]
            if q != "idle":
                lost = lambda r: r["client_loss"] == 1 or r["server_loss"] == 1
                slow = sorted(rs, key=lambda r: r["elapsed_ms"])[-math.ceil(len(rs) * .05):]
                out["loss"][f"{q}|{t}"] = [100 * sum(map(lost, rs)) / len(rs), 100 * sum(map(lost, slow)) / len(slow)]
    out["retx"] = {}
    for q in QUEUES:
        t = [r for r in req if r["qdisc"] == q and r["bulk"] == "tcp+quic" and r["transport"] == "tcp"]
        out["retx"][q] = dict(n=len(t), any=sum(r["server_lost_pkts"] > 0 for r in t),
                              two=sum(r["server_lost_pkts"] > 1 for r in t),
                              by350=sum(r["elapsed_ms"] <= 350 for r in t),
                              fastest=min(r["elapsed_ms"] for r in t), slowest=max(r["elapsed_ms"] for r in t))
    out["requests"] = [len(req), sum(r["outcome"] == "ok" for r in req)]
    return out


def ablation():
    g = defaultdict(list)
    for r in rows(ABL / "runs.csv"):
        g[r["qdisc"], r["variant"] or "base"].append(r)
    return {f"{q}|{v}": dict(n=len(rs), share=mmm(r["quic_share"] for r in rs),
                             tcp_loss=median(r["bulk_tcp_loss_pct"] for r in rs), quic_loss=median(r["bulk_quic_loss_pct"] for r in rs),
                             queue=median(r["queue_delay_median_ms"] for r in rs)) for (q, v), rs in g.items()}


def ecn():
    g = defaultdict(list)
    for r in rows(ECN / "runs.csv"):
        g[r["qdisc"], r["variant"] or "off"].append(r)
    out = {}
    for (q, v), rs in g.items():
        ids = {r["run_id"] for r in rs}
        t = [r for r in rows(ECN / "requests.csv") if r["run_id"] in ids and r["transport"] == "tcp"]
        out[f"{q}|{v}"] = dict(tcp=mmm((r["tcp_p95"] for r in rs)), quic=mmm((r["quic_p95"] for r in rs)),
                               share=mmm(r["quic_share"] for r in rs), drops=median(r["leaf_drops_window"] for r in rs),
                               marks=median(r["leaf_marks_window"] for r in rs), util=median(r["utilization"] for r in rs),
                               tcp50=mmm(r["tcp_p50"] for r in rs), quic50=mmm(r["quic_p50"] for r in rs),
                               tcp_loss=median(r["bulk_tcp_loss_pct"] for r in rs), quic_loss=median(r["bulk_quic_loss_pct"] for r in rs),
                               retx=[sum(r["server_lost_pkts"] > 0 for r in t), len(t)])
    return out


def paired(rs, field, base, treat):
    a = {r["block"]: r[field] for r in rs if r["layout"] == base}
    b = {r["block"]: r[field] for r in rs if r["layout"] == treat}
    assert a.keys() == b.keys() and len(a) == 5
    return [b[k] - a[k] for k in sorted(a)]


def ab():
    rs = rows(AB / "runs.csv")
    out = dict(n=len(rs), steady={}, race={}, d_race={}, d_steady={}, blocks={}, curves={}, queue_change={}, rounds={})
    for q in QUEUES:
        st = [r for r in rs if r["policy"] == q and r["kind"] == "steady"]
        ra = [r for r in rs if r["policy"] == q and r["kind"] == "race"]
        for l in sorted({r["layout"] for r in st}):
            c = [r for r in st if r["layout"] == l]
            out["steady"][f"{q}|{l}"] = dict(A=mmm(r["A_mbps"] for r in c), B=mmm(r["B_mbps"] for r in c),
                share=mmm((r["A_share_pct"] for r in c)), uj=mmm(r["user_jain"] for r in c),
                cj=mmm(r["connection_jain"] for r in c), util=mmm((r["utilization_pct"] for r in c)),
                drain=mmm((r["drain_ms"] for r in c)), drops=median(r["leaf_drops"] for r in c))
        for l in LAYOUTS:
            c = [r for r in ra if r["layout"] == l]
            out["race"][f"{q}|{l}"] = dict(A=mmm(r["A_s"] for r in c), B=mmm(r["B_s"] for r in c),
                                           sum=mmm(r["sum_completion_s"] for r in c))
            if l != "quic1x8":
                out["d_race"][f"{q}|{l}"] = {k: mmm(paired(ra, f, "quic1x8", l)) for k, f in
                                             (("A", "A_s"), ("B", "B_s"), ("sum", "sum_completion_s"))}
        out["blocks"][q] = dict(A=[round(x, 2) for x in paired(ra, "A_s", "quic1x8", "quic8x1")],
                                B=[round(x, 2) for x in paired(ra, "B_s", "quic1x8", "quic8x1")])
        out["rounds"][q] = [[next(r["B_s"] for r in ra if r["block"] == b and r["layout"] == l) for l in ("quic1x8", "quic8x1")] for b in range(1, 6)]
        out["d_steady"][q] = dict(B=mmm(paired(st, "B_mbps", "quic1x8", "quic8x1")),
                                  streams_B=mmm(paired(st, "B_mbps", "quic1x1", "quic1x8")))
        if q != "pfifo":                                    # same block, A on eight connections, other queue
            change = lambda kind, field: mmm(
                next(r[field] for r in rs if (r["block"], r["kind"], r["layout"], r["policy"]) == (b, kind, "quic8x1", q)) -
                next(r[field] for r in rs if (r["block"], r["kind"], r["layout"], r["policy"]) == (b, kind, "quic8x1", "pfifo"))
                for b in range(1, 6))
            out["queue_change"][q] = dict(B_rate=change("steady", "B_mbps"), B_s=change("race", "B_s"))
        for l in LAYOUTS:                                   # block 1 receiver curves
            d = AB / "runs" / f"ab01-race-{l}-{q}-try01"
            rec = {}
            for u in "AB":
                reqs = json.loads((d / f"{u}.json").read_text())["requests"]
                n = max(len(r["bins"]) for r in reqs)
                tot, cum = 0, [0]
                for i in range(n):
                    tot += sum(r["bins"][i] for r in reqs if i < len(r["bins"]))
                    cum.append(tot)
                size = sum(r["body_bytes"] for r in reqs)
                assert tot == size == (33554432 if u == "A" else 2097152), (d, u, tot, size)
                rec[u] = [round(100 * c / size, 1) for c in cum]
                rec[u + "_s"] = round(max(r["last"] for r in reqs), 3)
            row = next(r for r in ra if r["layout"] == l and r["block"] == 1)
            assert abs(row["A_s"] - rec["A_s"]) < .002 and abs(row["B_s"] - rec["B_s"]) < .002
            out["curves"][f"{q}|{l}"] = rec
    return out


def third_client():
    out = {}
    for name in ("main", "sweep"):
        for c in rows(PAR / name / "cells.csv"):
            if c["kind"] == "steady":
                out[f"{name}|{c['layout']}"] = {k: c[k + "_median"] for k in
                    ("C_tcp_p95_ms", "C_quic_p95_ms", "A_share_pct", "A_mbps", "B_mbps", "tx_mbps")}
    for name in ("main", "sweep"):
        ra = [r for r in rows(PAR / name / "runs.csv") if r["kind"] == "race"]
        out[f"{name}|race"] = {k: mmm(paired(ra, f, "quic1x8", "quic8x1")) for k, f in (("A", "A_s"), ("B", "B_s"))}
    solo = rows(PAR / "solo/runs.csv")
    out["solo"] = {l: dict(A=mmm(r["A_s"] for r in solo if r["layout"] == l),
                           tx=median(r["tx_mbps"] for r in solo if r["layout"] == l)) for l in ("quic1x8", "quic8x1")}
    out["solo"]["change"] = mmm(paired(solo, "A_s", "quic1x8", "quic8x1"))
    ov = {}
    for l in ("quic1x8", "quic8x1"):
        n = tot = 0
        for d in sorted((PAR / "main/runs").glob(f"b*-steady-{l}-try*")):
            s = sorted((json.loads(x) for x in (d / "short.jsonl").read_text().splitlines()), key=lambda r: r["i"])
            start = [r["scheduled_s"] + r["late_s"] for r in s]
            tot += len(s) - 1
            n += sum(start[i] + s[i]["elapsed_ms"] / 1000 > start[i + 1] for i in range(len(s) - 1))
        ov[l] = [n, tot]
    out["overlap"] = ov
    return out


def rules():
    rs = [r for r in rows(BOTH / "runs.csv") if r["kind"] == "race" and r["connections"] == 8]
    return {k: {u: mmm(r[f"{u}_s"] for r in rs if r["rule"] == k) for u in "AB"}
            for k in ("connection", "person", "background")}


def auto():
    rs = rows(AUTO / "runs.csv")
    names = ("connection", "person", "background", "automatic")
    return dict(file={k: {u: mmm(r[f"{u}_s"] for r in rs if r["rule"] == k and r["kind"] == "file") for u in "AB"} for k in names},
                share={k: median(r["A_share_pct"] for r in rs if r["rule"] == k and r["kind"] == "share") for k in names})


def pias():
    rs = [r for d in PIAS for r in rows(d / "runs.csv")]
    return {f"{k}|{n}": {u: mmm(r[f"{u}_s"] for r in rs if r["rule"] == k and r["connections"] == n) for u in "AB"}
            for k in ("connection", "pias", "automatic", "droptail", "pias-droptail", "codel", "pias-codel") for n in (1, 8)}


def counts():
    out = {}
    out["queues"] = [len(rows(MAIN / "runs.csv")), sum(r["valid"] == 1 for r in rows(MAIN / "runs.csv"))]
    for k, d in (("pacing", ABL), ("ecn", ECN)):
        r = rows(d / "runs.csv"); out[k] = [len(r), sum(x["valid"] == 1 for x in r)]
    for k, d in (("par", PAR / "main"), ("solo", PAR / "solo"), ("sweep", PAR / "sweep"), ("ab", AB)):
        r = rows(d / "checks.csv"); out[k] = [len(r), sum(x["accepted"] == 1 for x in r)]
    out["rules"] = [len(json.loads((BOTH / "plan.json").read_text())), len(rows(BOTH / "runs.csv"))]
    out["auto"] = [len(json.loads((AUTO / "plan.json").read_text())), len(rows(AUTO / "runs.csv"))]
    out["pias"] = [sum(len(json.loads((d / "plan.json").read_text())) for d in PIAS), sum(len(rows(d / "runs.csv")) for d in PIAS)]
    out["total"] = [sum(v[i] for v in out.values()) for i in (0, 1)]
    return out


if __name__ == "__main__":
    data = dict(study1=study1(), ablation=ablation(), ecn=ecn(), ab=ab(), third=third_client(), rules=rules(), auto=auto(), pias=pias(), counts=counts())
    if "--build" in sys.argv:
        sys.dont_write_bytecode = True
        from render import build
        t = (HERE / "template.html").read_text(encoding="utf-8")
        parts = {"{{%s}}" % k: v for k, v in build(data).items()}
        parts["/*FONT*/"] = base64.b64encode((HERE / "figtree.woff2").read_bytes()).decode()
        for key, value in parts.items():
            assert t.count(key) == 1, key
            t = t.replace(key, value)
        assert "{{" not in t
        (HERE / "index.html").write_text(t, encoding="utf-8")
        print("wrote", HERE / "index.html", len(t) // 1024, "KiB")
    else:
        show = {**data, "ab": {k: v for k, v in data["ab"].items() if k != "curves"}}
        print(json.dumps(show, indent=1))
