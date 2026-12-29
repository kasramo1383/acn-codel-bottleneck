"""Static SVG figures for the Phase 2 report (matplotlib)."""

from __future__ import annotations

import math
import statistics as st
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402,F401

from .analyze import QDISC_LABEL, QDISCS, pct  # noqa: E402

# Validated categorical slots 1-2 (dataviz reference palette, light surface).
COLOR = {"tcp": "#257de0", "quic": "#f47230"}
LABEL = {"tcp": "TCP + TLS 1.3 (HTTP/1.1)", "quic": "QUIC (HTTP/3)"}
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
BULK_LABEL = {"tcp": "Bulk: 1 TCP", "quic": "Bulk: 1 QUIC", "tcp+quic": "Bulk: 1 TCP + 1 QUIC",
              "tcp+tcp": "Bulk: 2 TCP", "quic+quic": "Bulk: 2 QUIC"}

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT, "xtick.color": TEXT2,
    "ytick.color": TEXT2, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "svg.fonttype": "none", "legend.frameon": False, "text.color": TEXT,
})


def _save(fig, path: Path) -> None:
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


def _cell(cells, q, b):
    return next((c for c in cells if c["qdisc"] == q and c["bulk"] == b and not c.get("variant")), None)


def p95_by_cell(out: Path, runs, cells) -> None:
    bulks = ["tcp", "quic", "tcp+quic"]
    idle = {t: st.median([r[f"{t}_p95"] for r in runs if r["bulk"] == "none" and r["valid"]] or [math.nan])
            for t in ("tcp", "quic")}
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.8), sharey=True)
    w = 0.36
    for ax, b in zip(axes, bulks):
        for k, t in enumerate(("tcp", "quic")):
            xs, ys, lo, hi = [], [], [], []
            for i, q in enumerate(QDISCS):
                c = _cell(cells, q, b)
                if not c or f"{t}_p95_med" not in c:
                    continue
                xs.append(i + (k - 0.5) * (w + 0.04))
                ys.append(c[f"{t}_p95_med"])
                lo.append(c[f"{t}_p95_med"] - c[f"{t}_p95_min"])
                hi.append(c[f"{t}_p95_max"] - c[f"{t}_p95_med"])
            ax.bar(xs, ys, w, color=COLOR[t], label=LABEL[t], edgecolor="white", linewidth=1)
            ax.errorbar(xs, ys, yerr=[lo, hi], fmt="none", ecolor=TEXT, elinewidth=1, capsize=3)
            for x, y in zip(xs, ys):
                ax.text(x, y + 25, f"{y:.0f}", ha="center", va="bottom", fontsize=8, color=TEXT)
            ax.axhline(idle[t], color=COLOR[t], ls="--", lw=1)
        ax.set_xticks(range(3), [QDISC_LABEL[q] for q in QDISCS])
        ax.set_title(BULK_LABEL[b], fontsize=10, color=TEXT)
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("Short download p95 (ms)")
    axes[0].legend(loc="upper right", fontsize=8)
    fig.text(0.01, -0.04, "Bars: median of per-run p95 (5 runs); whiskers: min-max. Dashed: idle-link p95 per "
             "transport. 64 KiB objects, 10 Mbit/s bottleneck, ~47 ms base RTT.", fontsize=8, color=TEXT2)
    _save(fig, out / "p95-by-cell.svg")


def cdf_mixed(out: Path, reqs) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.4), sharey=True, sharex=True)
    for ax, q in zip(axes, QDISCS):
        for t in ("tcp", "quic"):
            v = sorted(r["elapsed_ms"] for r in reqs if r["qdisc"] == q and r["bulk"] == "tcp+quic"
                       and r["transport"] == t and r["outcome"] == "ok" and r["_valid"])
            if not v:
                continue
            ys = [(i + 1) / len(v) for i in range(len(v))]
            p95 = pct(v, 95)
            ax.plot(v, ys, color=COLOR[t], lw=2,
                    label=f"{'TCP' if t == 'tcp' else 'QUIC'} (pooled p95 {p95:.0f} ms)")
            ax.axvline(p95, color=COLOR[t], ls="--", lw=1)
        ax.set_title(QDISC_LABEL[q], fontsize=10)
        ax.set_xscale("log")
        ticks = [200, 300, 500, 1000, 2000]
        ax.set_xticks(ticks, [str(x) for x in ticks])
        ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
        ax.set_xlabel("Completion time (ms, log scale)")
        ax.legend(loc="upper left", fontsize=7.5)
    axes[0].set_ylabel("Fraction of requests")
    fig.text(0.01, -0.06, "Bulk: 1 TCP + 1 QUIC. Short requests of all accepted runs pooled for display "
             "(dashed: pooled p95); report tables use per-run p95.", fontsize=8, color=TEXT2)
    _save(fig, out / "short-cdf-mixed.svg")


def bulk_share(out: Path, runs) -> None:
    groups = [("tcp+quic", "QUIC share\n(TCP vs QUIC)", COLOR["quic"]),
              ("tcp+tcp", "Flow-0 share\n(TCP vs TCP)", COLOR["tcp"]),
              ("quic+quic", "Flow-0 share\n(QUIC vs QUIC)", COLOR["quic"])]
    fig, ax = plt.subplots(figsize=(9, 3.8))
    for gi, (b, _, col) in enumerate(groups):
        for qi, q in enumerate(QDISCS):
            vals = []
            for r in runs:
                if r["bulk"] != b or r["qdisc"] != q or not r["valid"]:
                    continue
                if b == "tcp+quic":
                    vals.append(r["bulk_quic_mbps"] / r["bulk_total_mbps"])
                else:
                    vals.append(r["flow0_share"])
            x = gi * 4 + qi
            if vals:
                ax.scatter([x] * len(vals), vals, s=36, color=col, edgecolor="white", linewidth=1, zorder=3,
                           marker="o" if b == "tcp+quic" else "s")
                m = st.median(vals)
                ax.plot([x - 0.3, x + 0.3], [m, m], color=TEXT, lw=2, zorder=4)
                ax.text(x + 0.33, m, f"{m:.2f}", va="center", fontsize=8)
    ax.axhline(0.5, color=TEXT2, ls="--", lw=1)
    ax.text(11.6, 0.505, "fair share", fontsize=8, color=TEXT2, ha="right", va="bottom")
    ax.set_xticks([g * 4 + q for g in range(3) for q in range(3)],
                  [QDISC_LABEL[q] for _ in groups for q in QDISCS], fontsize=8)
    for gi, (_, title, _) in enumerate(groups):
        ax.text(gi * 4 + 1, -0.16, title, ha="center", va="top", fontsize=9, transform=ax.get_xaxis_transform())
    ax.set_ylabel("Share of bulk goodput (10-60 s)")
    ax.set_ylim(0.2, 0.85)
    ax.grid(axis="x", visible=False)
    fig.text(0.01, -0.22, "Dots: individual runs; bar: median. Short downloads run alongside in every cell.",
             fontsize=8, color=TEXT2)
    _save(fig, out / "bulk-share.svg")


def queue_delay(out: Path, cells) -> None:
    bulks = ["tcp", "quic", "tcp+quic"]
    seq = {"tcp": "#a7c8f2", "quic": "#5b9be8", "tcp+quic": "#1d5fae"}  # one hue, light -> dark
    fig, ax = plt.subplots(figsize=(7, 3.4))
    w = 0.26
    for k, b in enumerate(bulks):
        xs, ys, lo, hi = [], [], [], []
        for i, q in enumerate(QDISCS):
            c = _cell(cells, q, b)
            if c and "queue_delay_median_ms_med" in c:
                xs.append(i + (k - 1) * (w + 0.03))
                ys.append(c["queue_delay_median_ms_med"])
                lo.append(ys[-1] - c["queue_delay_median_ms_min"])
                hi.append(c["queue_delay_median_ms_max"] - ys[-1])
        ax.bar(xs, ys, w, color=seq[b], label=BULK_LABEL[b], edgecolor="white", linewidth=1)
        ax.errorbar(xs, ys, yerr=[lo, hi], fmt="none", ecolor=TEXT, elinewidth=1, capsize=2)
        for x, y in zip(xs, ys):
            ax.text(x, y + 1.5, f"{y:.0f}", ha="center", fontsize=8)
    ax.set_xticks(range(3), [QDISC_LABEL[q] for q in QDISCS])
    ax.set_ylabel("Median bottleneck queue delay (ms)")
    ax.legend(fontsize=8)
    ax.grid(axis="x", visible=False)
    fig.text(0.01, -0.06, "Backlog sampled every 0.25 s from 10 to 60 s, converted at 10 Mbit/s.",
             fontsize=8, color=TEXT2)
    _save(fig, out / "queue-delay.svg")


def breakdown(out: Path, reqs) -> None:
    """Median time to secure connection, to response headers, and to last byte (mixed bulk)."""
    phases = [("secure_ms", "Connection + TLS handshake", "#c9dcf5"),
              ("headers_ms", "Request to response headers", "#7fb0ea"),
              ("elapsed_ms", "Response body", "#1d5fae")]
    fig, ax = plt.subplots(figsize=(8, 3.6))
    labels = []
    x = 0
    for q in ("none",) + QDISCS:
        for t in ("tcp", "quic"):
            rs = [r for r in reqs if r["transport"] == t and r["outcome"] == "ok" and r["_valid"] and
                  ((q == "none" and r["bulk"] == "none") or (r["qdisc"] == q and r["bulk"] == "tcp+quic"))]
            if not rs:
                continue
            prev = 0
            for key, name, col in phases:
                m = st.median(r[key] for r in rs if r[key] is not None)
                ax.bar(x, m - prev, 0.7, bottom=prev, color=col, edgecolor="white", linewidth=1,
                       label=name if x == 0 else None)
                prev = m
            ax.text(x, prev + 10, f"{prev:.0f}", ha="center", fontsize=8)
            labels.append(f"{'TCP' if t == 'tcp' else 'QUIC'}\n{'idle' if q == 'none' else QDISC_LABEL[q]}")
            x += 1
        x += 0.4
    ax.set_xticks([i + (i // 2) * 0.4 for i in range(len(labels))], labels, fontsize=8)
    ax.set_ylabel("Median time from request start (ms)")
    ax.legend(fontsize=8, loc="upper left")
    ax.grid(axis="x", visible=False)
    fig.text(0.01, -0.08, "Loaded bars: bulk = 1 TCP + 1 QUIC. Stacked medians of cumulative milestones; "
             "segments are differences of medians.", fontsize=8, color=TEXT2)
    _save(fig, out / "completion-breakdown.svg")


def timeline(out: Path, campaign: Path, runs) -> None:
    import json
    fig, axes = plt.subplots(3, 1, figsize=(9, 6.4), sharex=True, sharey=True)
    for ax, q in zip(axes, QDISCS):
        r = next((r for r in sorted(runs, key=lambda r: r["rep"]) if r["qdisc"] == q
                  and r["bulk"] == "tcp+quic" and r["valid"]), None)
        if not r:
            continue
        for f in sorted((campaign / "runs" / r["run_id"]).glob("bulk*.json")):
            b = json.loads(f.read_text())
            per_s = int(round(1 / b["bin_s"]))
            bins = b["bins"]
            ys = [sum(bins[i:i + per_s]) * 8 / 1e6 for i in range(0, len(bins) - per_s + 1, per_s)]
            ax.plot(range(len(ys)), ys, color=COLOR[b["transport"]], lw=2,
                    label=("TCP bulk" if b["transport"] == "tcp" else "QUIC bulk"))
        ax.set_title(f"{QDISC_LABEL[q]} ({r['run_id'].split('-')[0]})", fontsize=9, loc="left")
        ax.set_ylabel("Mbit/s")
    axes[0].legend(fontsize=8, loc="upper right", ncol=2)
    axes[-1].set_xlabel("Time since bulk start (s), 1 s bins")
    _save(fig, out / "bulk-timeline.svg")


def make_all(campaign: Path, runs, reqs, cells) -> None:
    out = campaign / "plots"
    out.mkdir(exist_ok=True)
    if any(r.get("variant") == "ecn" for r in runs):
        ecn(out, runs)
        print(f"ecn plot written to {out}")
        return
    if any(r.get("variant") for r in runs):
        ablation(out, runs)
        print(f"ablation plot written to {out}")
        return
    valid = {r["run_id"] for r in runs if r["valid"]}
    for r in reqs:
        r["_valid"] = r["run_id"] in valid
    p95_by_cell(out, runs, cells)
    cdf_mixed(out, reqs)
    bulk_share(out, runs)
    queue_delay(out, cells)
    breakdown(out, reqs)
    timeline(out, campaign, runs)
    print(f"plots written to {out}")


VARIANT_LABEL = {"": "base-\nline", "quic_nopace": "QUIC\nunpaced",
                 "tcp_fqpace": "TCP\npaced", "both_reno": "both\nNewReno",
                 "ecn": "ECN\nmarking"}


def ablation(out: Path, runs) -> None:
    """Pacing ablation (bulk = 1 TCP + 1 QUIC): QUIC share and per-flow sender loss rate."""
    variants = [v for v in ("", "quic_nopace", "tcp_fqpace", "both_reno", "ecn") if any(
        r.get("variant", "") == v for r in runs)]
    qdiscs = [q for q in QDISCS if any(r["qdisc"] == q for r in runs)]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(13, 4))
    xt, xl = [], []
    for qi, q in enumerate(qdiscs):
        for vi, v in enumerate(variants):
            rs = [r for r in runs if r["qdisc"] == q and r.get("variant", "") == v and r["valid"]]
            x = qi * (len(variants) + 1) + vi
            xt.append(x)
            xl.append(VARIANT_LABEL[v])
            share = [r["quic_share"] for r in rs if "quic_share" in r]
            if share:
                a1.scatter([x] * len(share), share, s=36, color=COLOR["quic"], edgecolor="white", zorder=3)
                m = st.median(share)
                a1.plot([x - 0.3, x + 0.3], [m, m], color=TEXT, lw=2, zorder=4)
                a1.text(x + 0.32, m, f"{m:.2f}", va="center", fontsize=8)
            for k, t in enumerate(("tcp", "quic")):
                vals = [r[f"bulk_{t}_loss_pct"] for r in rs
                        if isinstance(r.get(f"bulk_{t}_loss_pct"), float) and not math.isnan(r[f"bulk_{t}_loss_pct"])]
                if vals:
                    a2.bar(x + (k - 0.5) * 0.36, st.median(vals), 0.34, color=COLOR[t],
                           label=("TCP bulk" if t == "tcp" else "QUIC bulk") if qi == 0 and vi == 0 else None,
                           edgecolor="white")
                    a2.scatter([x + (k - 0.5) * 0.36] * len(vals), vals, s=10, color=TEXT, zorder=3)
    for ax in (a1, a2):
        ax.set_xticks(xt, xl, fontsize=7.5)
        ax.grid(axis="x", visible=False)
        for qi, q in enumerate(qdiscs):
            ax.text(qi * (len(variants) + 1) + (len(variants) - 1) / 2, -0.33, QDISC_LABEL[q], ha="center", fontsize=10, transform=ax.get_xaxis_transform())
    a1.axhline(0.5, color=TEXT2, ls="--", lw=1)
    a1.set_ylabel("QUIC share of bulk goodput")
    a2.set_ylabel("Sender loss rate (% of packets)")
    a2.legend(fontsize=8)
    fig.text(0.01, -0.2, "Bulk: 1 TCP + 1 QUIC with short downloads alongside. Baseline: QUIC paced (aioquic), "
             "TCP unpaced, both CUBIC. TCP paced = fq qdisc on the server egress. Dots: runs; bars/lines: medians.\n"
             "Loss: TCP retransmitted segments / segments sent; QUIC packets declared lost / packets sent.",
             fontsize=8, color=TEXT2)
    _save(fig, out / "pacing-ablation.svg")


def ecn(out: Path, runs) -> None:
    """CoDel / FQ-CoDel with and without ECN marking (bulk = 1 TCP + 1 QUIC)."""
    qdiscs = [q for q in ("codel", "fq_codel") if any(r["qdisc"] == q for r in runs)]
    variants = ["", "ecn"]
    vlabel = {"": "drops\n(noecn)", "ecn": "ECN\nmarks"}
    fig, axes = plt.subplots(1, 3, figsize=(13, 3.8))
    xt, xl = [], []
    for qi, q in enumerate(qdiscs):
        for vi, v in enumerate(variants):
            x = qi * 3 + vi
            xt.append(x)
            xl.append(vlabel[v])
            rs = [r for r in runs if r["qdisc"] == q and r.get("variant", "") == v and r["valid"]]
            if not rs:
                continue
            share = [r["quic_share"] for r in rs]
            axes[0].scatter([x] * len(share), share, s=36, color=COLOR["quic"], edgecolor="white", zorder=3)
            m = st.median(share)
            axes[0].plot([x - 0.3, x + 0.3], [m, m], color=TEXT, lw=2, zorder=4)
            axes[0].text(x + 0.32, m, f"{m:.2f}", va="center", fontsize=8)
            for k, t in enumerate(("tcp", "quic")):
                for ax, key in ((axes[1], f"{t}_p95"), (axes[2], f"bulk_{t}_loss_pct")):
                    vals = [r[key] for r in rs if isinstance(r.get(key), float) and not math.isnan(r[key])]
                    if not vals:
                        continue
                    xx = x + (k - 0.5) * 0.36
                    ax.bar(xx, st.median(vals), 0.34, color=COLOR[t], edgecolor="white",
                           label=(LABEL[t] if ax is axes[1] else f"{t.upper()} bulk") if qi == 0 and vi == 0 else None)
                    ax.scatter([xx] * len(vals), vals, s=10, color=TEXT, zorder=3)
    titles = ["QUIC share of bulk goodput", "Short download p95 (ms)", "Bulk sender loss rate (%)"]
    for ax, title in zip(axes, titles):
        ax.set_xticks(xt, xl, fontsize=8)
        ax.set_title(title, fontsize=10)
        ax.grid(axis="x", visible=False)
        for qi, q in enumerate(qdiscs):
            ax.text(qi * 3 + 0.5, -0.25, QDISC_LABEL[q], ha="center", fontsize=10, transform=ax.get_xaxis_transform())
    axes[0].axhline(0.5, color=TEXT2, ls="--", lw=1)
    axes[0].set_ylim(0.40, 0.65)  # same scale as the main fairness figure's useful range
    axes[1].set_ylim(0, 560)
    axes[1].legend(fontsize=7.5, loc="upper center", ncol=1)
    axes[2].legend(fontsize=7.5)
    fig.text(0.01, -0.14, "Bulk: 1 TCP + 1 QUIC. With ECN, TCP (tcp_ecn=1) gets CE marks; aioquic sends Not-ECT "
             "packets, which the AQM still drops. Dots: runs; bars/lines: medians.", fontsize=8, color=TEXT2)
    _save(fig, out / "ecn.svg")
