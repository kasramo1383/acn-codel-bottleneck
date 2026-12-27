"""Dependency-free SVGs of active accepted attempts, never pooled requests."""

from html import escape
from pathlib import Path
from statistics import median

PLOTS = (("p95_success_ms", "Success-only short p95", "ms"),
         ("p95_timeout_penalized_ms", "Timeout-penalized short p95", "ms"),
         ("failure_rate", "Short failure rate", "fraction"),
         ("post_warmup_goodput_mbps", "Bulk goodput, 10-110 s", "Mbit/s"),
         ("overall_goodput_mbps", "Bulk goodput, 0-110 s", "Mbit/s"),
         ("router-leaf-mbps", "Two-router leaf transmission rate", "Mbit/s"),
         ("router-backlog-count", "Two-router backlogged interior samples", "count / 3"))

def _value(row, metric, router):
    if router is None:
        return row.get(metric)
    key = "leaf_mbps" if metric == "router-leaf-mbps" else "backlog_nonzero_count"
    return row.get("router_evidence", {}).get(router, {}).get(key)

def _plot(scenario, metric, title, unit, cells, rows, maximum):
    series = (("acn-owned", "Owned router", "#136b75"),
              ("acn-unowned", "Downstream router", "#b5492e")) if metric.startswith("router-") else (
                  (None, "Client measurement", "#136b75"),)
    width = max(900, 180 + len(cells) * 145)
    bottom, top, left, right = 370, 115, 85, width - 35
    step = (right - left) / len(cells)

    def ypos(value):
        return bottom - value / maximum * (bottom - top)

    heading = f"{scenario} / heavy: {title} ({unit})"
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="520" '
             f'viewBox="0 0 {width} 520" role="img" aria-labelledby="title description">',
             f'<title id="title">{escape(heading)}</title>',
             '<desc id="description">Only active accepted attempts. Dots are per-run values; '
             'thick ticks are medians; vertical bars show min-max. Missing values are not zero. '
             'Incomplete cells are provisional; superseded attempts are excluded.</desc>',
             f'<rect width="{width}" height="520" fill="#faf8f2"/>',
             '<g font-family="Georgia, serif" fill="#202f30">',
             f'<text x="{left}" y="35" font-size="23">{escape(heading)}</text>',
             f'<text x="{left}" y="63" font-size="13">Accepted runs: dots; median: thick tick; '
             'min-max: bar. Incomplete cells remain provisional.</text>',
             f'<text x="{left}" y="85" font-size="13">Superseded and rejected attempts excluded; '
             'missing measurements are not zero.</text>']
    for tick in range(6):
        value = maximum * tick / 5
        vertical = ypos(value)
        parts.extend([
            f'<path d="M{left} {vertical:.2f} H{right}" stroke="#d7dfdb"/>',
            f'<text x="{left - 12}" y="{vertical + 4:.2f}" text-anchor="end" font-size="12">{value:.3g}</text>',
        ])
    for index, cell in enumerate(cells):
        center = left + (index + 0.5) * step
        label = f"CAKE {cell['cake_mbps']:.7g}" if cell["policy"] == "cake" else cell["policy"]
        matched = [row for row in rows if (row["policy"], row["cake_mbps"])
                   == (cell["policy"], cell["cake_mbps"])]
        if metric == "router-leaf-mbps":
            cap = cell["cake_mbps"] if cell["policy"] == "cake" else 10
            parts.append(f'<path d="M{center - 40:.2f} {ypos(cap):.2f} h80" '
                         'stroke="#687473" stroke-dasharray="4 3"/>')
        for series_index, (router, name, color) in enumerate(series):
            values = [_value(row, metric, router) for row in matched]
            values = [value for value in values if value is not None]
            horizontal = center + (series_index - (len(series) - 1) / 2) * 26
            if not values:
                parts.append(f'<text x="{horizontal:.2f}" y="{bottom - 12}" text-anchor="middle" '
                             f'font-size="11" fill="{color}">n/a</text>')
                continue
            caption = escape(f"{name}; {label}; n={len(values)}; median={median(values):.6g}; "
                             f"min={min(values):.6g}; max={max(values):.6g}")
            parts.append(f'<g fill="{color}" stroke="{color}"><title>{caption}</title>')
            parts.append(f'<path d="M{horizontal:.2f} {ypos(min(values)):.2f} '
                         f'V{ypos(max(values)):.2f}" stroke-width="2"/>')
            parts.append(f'<path d="M{horizontal - 9:.2f} {ypos(median(values)):.2f} '
                         'h18" stroke-width="4"/>')
            for value_index, value in enumerate(values):
                jitter = (value_index - (len(values) - 1) / 2) * 8
                parts.append(f'<circle cx="{horizontal + jitter:.2f}" cy="{ypos(value):.2f}" '
                             'r="3.5" fill-opacity="0.7" stroke="none"/>')
            parts.append('</g>')
        state = "complete" if cell["complete"] else "INCOMPLETE"
        parts.extend([
            f'<text x="{center:.2f}" y="397" text-anchor="middle" font-size="14">{escape(label)}</text>',
            f'<text x="{center:.2f}" y="418" text-anchor="middle" font-size="12">'
            f'n={cell["accepted"]}/3; {state}</text>',
        ])
    for index, (_, name, color) in enumerate(series):
        parts.append(f'<text x="{left + index * 240}" y="455" fill="{color}" font-size="14">{name}</text>')
    note = ('Dashed ticks: configured active cap; link rate is not application goodput.'
            if metric == "router-leaf-mbps" else
            'CAKE rates are in Mbit/s; controls use 10 Mbit/s. This is not a capacity-matched AQM comparison.')
    parts.append(f'<text x="{left}" y="490" font-size="12">{note}</text>')
    parts.append('</g></svg>')
    return "\n".join(parts) + "\n"

def write_plots(directory, report):
    accepted = [row for row in report["attempts"]
                if row["acceptance_status"] == "accepted" and row.get("replaced_by") is None]
    paths = []
    for metric, title, unit in PLOTS:
        routers = ("acn-owned", "acn-unowned") if metric.startswith("router-") else (None,)
        values = [_value(row, metric, router) for row in accepted for router in routers]
        values = [value for value in values if value is not None]
        maximum = max(values, default=0) or 1
        if metric == "router-leaf-mbps":
            maximum = max(maximum, 10)
        maximum *= 1.15
        for scenario in ("unowned", "owned"):
            cells = [cell for cell in report["cells"] if cell["scenario"] == scenario]
            rows = [row for row in accepted if row["scenario"] == scenario]
            path = Path(directory) / f"{scenario}-{metric}.svg"
            with path.open("x", encoding="utf-8") as handle:
                handle.write(_plot(scenario, metric, title, unit, cells, rows, maximum))
            paths.append(path.name)
    return paths
