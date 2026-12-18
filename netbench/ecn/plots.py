"""Dependency-free SVG comparisons of accepted ECN campaign cells."""

from html import escape
import math
from pathlib import Path

from .profile import MODES, POLICIES, RedProfile

PLOTS = (("p95_success_ms", "Short-download p95", "ms"),
         ("p95_timeout_penalized_ms", "Timeout-penalized p95", "ms"),
         ("post_warmup_goodput_mbps", "Bulk goodput, 10-110 s", "Mbit/s"),
         ("failure_rate", "Short-request failure rate", "fraction"),
         ("leaf_drop_delta", "Router leaf drops, whole workload", "packets"),
         ("leaf_mark_delta", "Router leaf marks, whole workload", "packets"))
COLORS = {"noecn": "#24768c", "ecn": "#c76031"}
LABELS = {"pfifo": "FIFO", "codel": "CoDel", "red": "RED"}


def _validate(report):
    if report["schema_version"] != "ecn-report-1":
        raise ValueError("plot requires an ECN summary JSON")
    RedProfile(**report["red"]).validate()
    repetitions = report["repetitions"]
    if type(repetitions) is not int or repetitions <= 0:
        raise ValueError("invalid summary repetition count")
    indexed = {}
    expected = {(load, policy, mode) for load in ("heavy", "light")
                for policy in POLICIES for mode in MODES}
    for cell in report["cells"]:
        key = cell["load"], cell["policy"], cell["mode"]
        if key not in expected or key in indexed:
            raise ValueError("duplicate or unexpected plot cell")
        accepted = cell["accepted"]
        if (type(accepted) is not int or not 0 <= accepted <= repetitions
                or type(cell["complete"]) is not bool or cell["complete"] != (accepted == repetitions)):
            raise ValueError("invalid plot acceptance count/completeness")
        for metric, _, _ in PLOTS:
            stats = cell[metric]
            if stats is None:
                continue
            values = [stats[name] for name in ("min", "median", "max")]
            if (not accepted or any(type(value) not in (int, float) or not math.isfinite(value)
                                    or value < 0 for value in values)
                    or not values[0] <= values[1] <= values[2]
                    or (metric == "failure_rate" and values[2] > 1)):
                raise ValueError("invalid plot statistics: " + metric)
        indexed[key] = cell
    if indexed.keys() != expected:
        raise ValueError("missing plot cells")
    if (type(report["complete"]) is not bool
            or report["complete"] != all(cell["complete"] for cell in indexed.values())):
        raise ValueError("inconsistent campaign completeness")
    return indexed


def _svg(report, indexed, metric, title, unit):
    maxima = [cell[metric]["max"] for cell in indexed.values() if cell[metric] is not None]
    maximum = max(maxima, default=0) or 1
    maximum *= 1.15
    if metric == "failure_rate":
        maximum = min(maximum, 1)

    def ycoord(value):
        return 440 - value / maximum * 270

    heading = title + " (" + unit + ")"
    status = "COMPLETE" if report["complete"] else "PROVISIONAL - incomplete campaign"
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="640" '
             'viewBox="0 0 1080 640" role="img" aria-labelledby="title description">',
             f'<title id="title">{escape(heading)}</title>',
             '<desc id="description">Heavy and light load; FIFO, CoDel and RED; ECN off/on. '
             'Bars show accepted-run medians; whiskers show min-max. Missing data are not zero. '
             'Asterisks identify incomplete cells.</desc>',
             '<rect width="1080" height="640" fill="#fcfaf5"/>',
             '<g font-family="Georgia, serif" fill="#242e34">',
             f'<text x="40" y="42" font-size="25">{escape(heading)}</text>',
             f'<text x="40" y="70" font-size="14">{escape(status)}</text>',
             '<text x="40" y="98" font-size="13">Median bars; min-max whiskers; accepted runs only. '
             '* Incomplete cell. Both panels share one linear scale.</text>']
    for index, mode in enumerate(MODES):
        xpos = 730 + index * 160
        parts.extend([f'<rect x="{xpos}" y="54" width="16" height="16" fill="{COLORS[mode]}"/>',
                      f'<text x="{xpos + 24}" y="68" font-size="14">{mode}</text>'])
    for panel, load in enumerate(("heavy", "light")):
        left = 85 + panel * 525
        right = left + 410
        parts.append(f'<text x="{left}" y="142" font-size="20">{load.title()} load</text>')
        for tick in range(6):
            value = maximum * tick / 5
            ypos = ycoord(value)
            parts.extend([f'<path d="M{left} {ypos:.2f} H{right}" stroke="#d7ddd9" fill="none"/>',
                          f'<text x="{left - 10}" y="{ypos + 4:.2f}" text-anchor="end" font-size="12">{value:.3g}</text>'])
        parts.append(f'<path d="M{left} 170 V440 H{right}" fill="none" stroke="#46565e"/>')
        for group, policy in enumerate(POLICIES):
            center = left + 70 + group * 135
            for index, mode in enumerate(MODES):
                cell = indexed[load, policy, mode]
                stats = cell[metric]
                xpos = center - 27 if index == 0 else center + 27
                suffix = "" if cell["complete"] else "*"
                parts.append(f'<g class="cell" data-load="{load}" data-policy="{policy}" '
                             f'data-mode="{mode}" data-accepted="{cell["accepted"]}" '
                             f'data-missing="{str(stats is None).lower()}">')
                parts.append(f'<title>{policy}/{mode}: n={cell["accepted"]}/{report["repetitions"]}{suffix}</title>')
                if stats is None:
                    parts.append(f'<text x="{xpos}" y="423" text-anchor="middle" font-size="12">n/a</text>')
                else:
                    ypos = ycoord(stats["median"])
                    opacity = "1" if cell["complete"] else "0.55"
                    parts.append(f'<rect class="median" x="{xpos - 20}" y="{ypos:.2f}" width="40" '
                                 f'height="{440 - ypos:.2f}" fill="{COLORS[mode]}" fill-opacity="{opacity}"/>')
                    minimum, maximum_y = ycoord(stats["min"]), ycoord(stats["max"])
                    parts.append(f'<path class="range" d="M{xpos} {minimum:.2f} V{maximum_y:.2f} '
                                 f'M{xpos - 6} {minimum:.2f} h12 M{xpos - 6} {maximum_y:.2f} h12" '
                                 'fill="none" stroke="#24343e" stroke-width="1.5"/>')
                    parts.append(f'<text x="{xpos}" y="{maximum_y - 9:.2f}" text-anchor="middle" '
                                 f'font-size="12">{stats["median"]:.3g}</text>')
                parts.append(f'<text x="{xpos}" y="464" text-anchor="middle" font-size="11">'
                             f'n={cell["accepted"]}/{report["repetitions"]}{suffix}</text></g>')
            parts.append(f'<text x="{center}" y="494" text-anchor="middle" font-size="16">{LABELS[policy]}</text>')
    red = report["red"]
    parts.extend(['<text x="40" y="545" font-size="13">FIFO does not mark, even in endpoint ECN mode. '
                  'Compare ECN off/on within each policy before comparing policies.</text>',
                  f'<text x="40" y="570" font-size="13">RED byte thresholds: '
                  f'min={red["min"]}; max={red["max"]}; limit={red["limit"]}; probability={red["probability"]}.</text>',
                  '<text x="40" y="600" font-size="12">Source: netbench.ecn summary; '
                  'rejected and pending attempts never contribute numeric values.</text>', '</g></svg>'])
    return "\n".join(parts) + "\n"


def write_plots(directory, report):
    indexed = _validate(report)
    directory = Path(directory)
    paths = [directory / (metric + ".svg") for metric, _, _ in PLOTS]
    if any(path.exists() or path.is_symlink() for path in paths):
        raise ValueError("refusing to overwrite existing ECN SVG plots")
    documents = [_svg(report, indexed, *plot) for plot in PLOTS]
    directory.mkdir(parents=True, exist_ok=True)
    for path, document in zip(paths, documents):
        with path.open("x", encoding="utf-8") as handle:
            handle.write(document)
    return paths
