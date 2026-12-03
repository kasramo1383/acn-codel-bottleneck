"""Dependency-free SVG plots of accepted run values, median and min-max."""

from html import escape
from pathlib import Path

from .plan import CASES, LOSSES, POLICIES

PLOTS = (("p95_success_ms", "Success-only short p95 (ms)"),
         ("p95_timeout_penalized_ms", "Timeout-penalized short p95 (ms)"),
         ("failure_rate", "Short failure rate (fraction)"),
         ("post_warmup_goodput_mbps", "Bulk goodput 10-110 s (Mbit/s)"))


def write_plots(directory, report):
    for case, load in CASES:
        cells = [cell for cell in report["cells"] if (cell["case"], cell["load"]) == (case, load)]
        for metric, title in PLOTS:
            values = [value for cell in cells for value in cell["statistics"][metric]["values"]
                      if value is not None]
            maximum = max(values, default=1) or 1
            maximum *= 1.1

            def xcoord(loss):
                return 90 + loss * 650

            def ycoord(value):
                return 330 - value / maximum * 250

            parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="820" height="430" '
                     'viewBox="0 0 820 430" role="img">',
                     f'<title>{escape(case + "/" + load + ": " + title)}</title>',
                     '<rect width="820" height="430" fill="white"/>',
                     '<g font-family="serif" font-size="14" fill="#222">',
                     f'<text x="40" y="28">{escape(case + "/" + load + ": " + title)}</text>',
                     '<text x="40" y="50">Accepted runs: dots; median: line; min-max: bars. Incomplete cells remain provisional.</text>',
                     '<path d="M90 75 V330 H750" fill="none" stroke="#333"/>',
                     '<text x="310" y="390">Configured loss (%) - linear axis</text>']
            for tick in range(6):
                value = maximum * tick / 5
                ypos = ycoord(value)
                parts.append(f'<text x="8" y="{ypos:.2f}">{value:.3g}</text>')
            for loss in LOSSES:
                xpos = xcoord(loss)
                parts.append(f'<text x="{xpos:.2f}" y="355">{loss:g}</text>')
            for policy, color in zip(POLICIES, ("#ac4424", "#176c83")):
                points = []
                for loss in LOSSES:
                    cell = next(cell for cell in cells if cell["policy"] == policy and cell["loss_percent"] == loss)
                    stats = cell["statistics"][metric]
                    if stats["median"] is None:
                        if points:
                            parts.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}"/>')
                            points = []
                        continue
                    xpos = xcoord(loss)
                    points.append(f'{xpos:.2f},{ycoord(stats["median"]):.2f}')
                    parts.append(f'<path d="M{xpos:.2f} {ycoord(stats["minimum"]):.2f} '
                                 f'V{ycoord(stats["maximum"]):.2f}" stroke="{color}"/>')
                    for value in stats["values"]:
                        if value is not None:
                            parts.append(f'<circle cx="{xpos:.2f}" cy="{ycoord(value):.2f}" '
                                         f'r="3" fill="{color}" fill-opacity="0.65"/>')
                if points:
                    parts.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}"/>')
                legend_x = 90 if policy == "drop-tail" else 290
                parts.append(f'<text x="{legend_x}" y="415" fill="{color}">{policy}</text>')
            parts.append('</g></svg>')
            path = Path(directory) / f"{case}-{load}-{metric}.svg"
            with path.open("x", encoding="utf-8") as handle:
                handle.write("\n".join(parts) + "\n")
