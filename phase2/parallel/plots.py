"""Make the two static report figures from the primary receiver logs (ReportLab)."""

from __future__ import annotations

import argparse
from itertools import accumulate, chain, zip_longest
from pathlib import Path
from statistics import median

from .analyze import collect, read, require
from .replay import COMPARE

W, H = 1120, 407
INK = "#14323F"
MUTED = "#456170"
GRID = "#D3E1E5"
COLORS = {"A": ("#154FBB", "#B6CDF4"), "B": ("#B14C20", "#F2C2A8")}


def traces(root, group, user):
    """Sum payload over a user's simultaneous responses before forming rates."""
    result = []
    for row in group:
        requests = read(root / "runs" / row["run_id"] / (user + ".json"))["requests"]
        bins = list(map(sum, zip_longest(*(r["bins"] for r in requests), fillvalue=0)))
        if row["kind"] == "steady":
            y = [sum(bins[i:i+10])*8/1e6 for i in range(100, 600, 10)]
            require(abs(sum(y)/50 - row[user+"_mbps"]) < 1e-8, "window mismatch")
            xy = [(10.5+i, v) for i, v in enumerate(y)]
        else:
            end = row[user+"_s"]
            total = row[user+"_bytes"]
            require(sum(bins) == total, "race size mismatch")
            xy = [(0, 0)]
            # Keep each bin at its measured right edge. The final body byte
            # has its own timestamp even when it falls within a partial bin.
            for j, received in enumerate(accumulate(bins), 1):
                t = end if j == len(bins) else j/10
                xy.extend(((t, xy[-1][1]), (t, 100*received/total)))
        result.append(xy)
    return result


def figure(root, rows, kind):
    from reportlab.graphics.shapes import Drawing, Line, PolyLine, Rect, String
    from reportlab.lib.colors import HexColor

    img = Drawing(W, H)
    img.add(Rect(0, 0, W, H, fillColor=HexColor("#FFFFFF"), strokeColor=None))

    def text(x, y, value, size=14, bold=False, color=INK, anchor="start"):
        img.add(String(x, H-y, str(value), fontSize=size, fillColor=HexColor(color),
                       fontName="Helvetica-Bold" if bold else "Helvetica", textAnchor=anchor))

    def line(x1, y1, x2, y2, color=GRID, width=1):
        img.add(Line(x1, H-y1, x2, H-y2, strokeColor=HexColor(color), strokeWidth=width))

    steady = kind == "steady"
    title = "Bulk goodput during the short requests" if steady else "How quickly did each file arrive?"
    text(32, 38, title, size=24, bold=True)
    text(W-32, 36, "Mbit/s" if steady else "Percentage of each user's own file", 15, False, MUTED, "end")
    line(32, 55, W-32, 55, INK, 1.3)
    for i, layout in enumerate(COMPARE):
        group = sorted((r for r in rows if r["kind"] == kind and r["layout"] == layout),
                       key=lambda r: r["block"])
        require(len(group) == 5, "incomplete figure")
        left, right, top, bottom = 65+i*544, 532+i*544, 135, 312
        x0, x1, dx = (10, 60, 10) if steady else (0, 35, 5)
        ymax = 10 if steady else 100
        x = lambda t: left+(right-left)*(t-x0)/(x1-x0)
        y = lambda v: H-bottom+(bottom-top)*v/ymax
        title = "A uses one connection and eight streams" if i == 0 else "A uses eight connections with one stream each"
        text(left, 84, title, 17.5, True)
        for t in range(x0, x1+1, dx):
            line(x(t), top, x(t), bottom)
            text(x(t), bottom+19, t, 13, False, MUTED, "middle")
        for tick in range(6):
            value = tick*ymax//5
            line(left, H-y(value), right, H-y(value))
            text(left-10, H-y(value)+4, value, 13, False, MUTED, "end")
        text((left+right)/2, 353, "Seconds from the common start", 14, False, MUTED, "middle")

        def draw(pts, ink, width):
            coords = list(chain.from_iterable((x(t), y(v)) for t,v in pts))
            img.add(PolyLine(coords, strokeColor=HexColor(ink), strokeWidth=width, fillColor=None))

        foreground = {}
        for j, user in enumerate("AB"):
            color, faint = COLORS[user]
            metric = user + ("_mbps" if steady else "_s")
            value = median(r[metric] for r in group)
            suffix = "Mbit/s" if steady else "s"
            size = "" if steady else (" (32 MiB)" if user == "A" else " (2 MiB)")
            text(left+238*j, 111, f"{user}{size}   {value:.2f} {suffix}", 16, True, color)
            paths = traces(root, group, user)
            for path in paths:
                draw(path, faint, 0.85)
            if steady:
                foreground[user] = [(ps[0][0], median(p[1] for p in ps)) for ps in zip(*paths)]
            else:
                # A single measured trace for the median finish per user.
                foreground[user] = paths[next(ii for ii,r in enumerate(group) if r[metric] == value)]
        for user, path in foreground.items():
            draw(path, COLORS[user][0], 2.6)
    note = ("Thin lines show the five runs. Bold lines show the median in each second. Labels give median rates over the full 50 seconds."
            if steady else "Thin lines show all five races. Each bold line shows the run with that user's median finish. A and B may come from different runs.")
    line(32, 368, W-32, 368)
    text(32, 392, note, 14.5, False, MUTED)
    return img


def main():
    from reportlab.graphics import renderSVG

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Primary campaign directory (main)")
    parser.add_argument("--out", type=Path, default=Path("docs/img"))
    args = parser.parse_args()
    rows, _, n = collect(args.root)
    require(len(rows) == n == 35, "expected the complete primary study")
    args.out.mkdir(parents=True, exist_ok=True)
    titles = {"steady": "Bulk goodput during the short requests",
              "race": "Percentage of each file received over time"}
    for kind, title in titles.items():
        path = args.out / f"phase2-parallel-{kind}.svg"
        svg = renderSVG.drawToString(figure(args.root, rows, kind))
        # Use browser font families and omit the external SVG 1.0 DTD.
        svg = svg[svg.index("<svg "):]
        fonts = "font-family: Helvetica, Arial, sans-serif;"
        svg = svg.replace("font-family: Helvetica-Bold;", fonts+" font-weight: bold;")
        svg = svg.replace("font-family: Helvetica;", fonts).replace("fill: None;", "fill: none;")
        svg = svg.replace("<title>...</title>", f"<title>{title}</title>")
        desc = ("Left, eight streams on one QUIC connection. Right, eight separate QUIC "
                "connections. Blue shows A, the download manager. Orange shows B over TCP.")
        svg = svg.replace("<desc>...</desc>", f"<desc>{desc}</desc>")
        path.write_text(svg, encoding="utf-8")
        print(path)


if __name__ == "__main__":
    main()
