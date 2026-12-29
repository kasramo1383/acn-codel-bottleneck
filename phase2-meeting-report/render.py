"""Draw the report's charts and tables as plain HTML/SVG. No script runs in the page."""
Q = [("pfifo", "Drop-tail"), ("codel", "CoDel"), ("fq_codel", "FQ-CoDel")]
N = (1, 2, 4, 8)
LAY = {1: "quic1x8", 2: "quic2x4", 4: "quic4x2", 8: "quic8x1"}
BG = [("tcp+quic", "One TCP and one QUIC"), ("tcp", "One TCP"), ("quic", "One QUIC"),
      ("tcp+tcp", "Two TCP"), ("quic+quic", "Two QUIC")]


def f(x, d=2):
    return f"{x:,.{d}f}"


def sg(x):
    return ("−" if x < 0 else "+") + f(abs(x))


def conns(m):
    return f"{m} connection{'s' if m > 1 else ''}"


def table(head, rows, text_cols=1, merge=True):
    """Rows whose first cell repeats the one above show it once."""
    n = lambda i: ' class="n"' if i >= text_cols else ""
    out = ['<div class="scroll"><table><thead><tr>', *(f"<th{n(i)}>{h}</th>" for i, h in enumerate(head)), "</tr></thead><tbody>"]
    prev = None
    for r in rows:
        group = text_cols > 1 and merge
        first = group and r[0] != prev
        out.append('<tr class="g">' if first else "<tr>")
        for i, c in enumerate(r):
            out.append(f"<td{n(i)}>{'' if i == 0 and group and not first else c}</td>")
        out.append("</tr>")
        prev = r[0]
    return "".join(out) + "</tbody></table></div>"


def bar(v, top, color, label):
    span = f'<u style="left:{v[1]/top*100:.2f}%;width:{(v[2]-v[1])/top*100:.2f}%"></u>' if len(v) == 3 else ""
    return (f'<div class="bar"><div><i style="--c:var(--{color});width:{v[0]/top*100:.2f}%"></i>{span}</div>'
            f"<span>{label}</span></div>")


def matrix(rows, cell, cols=Q, corner=""):
    """One row per condition, one column per queue (or other setting). corner heads the row labels."""
    out = [f'<div class="mx" style="--n:{len(cols)}"><div class="mh"><span>{corner}</span>', *(f"<b>{l}</b>" for _, l in cols), "</div>"]
    for key, label in rows:
        out.append(f'<div class="mr"><b>{label}</b>')
        out += [f'<div><small class="ql">{l}</small>{cell(k, key)}</div>' for k, l in cols]
        out.append("</div>")
    return "".join(out) + "</div>"


def finish(race, k, label):
    W, H, L, R, B, T = 320, 280, 28, 14, 44, 14
    x = lambda i: L + 20 + i * (W - L - R - 34) / 3
    y = lambda v: H - B - v / 36 * (H - B - T)
    o = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{label}: seconds to finish for A and B by number of connections.">']
    for g in (0, 10, 20, 30):
        o.append(f'<line x1="{L}" x2="{W}" y1="{y(g):.1f}" y2="{y(g):.1f}" stroke="var(--rule)"/><text x="{L-8}" y="{y(g)+4:.1f}" text-anchor="end">{g}</text>')
    for i, m in enumerate(N):
        o.append(f'<text x="{x(i):.1f}" y="{H-B+20}" text-anchor="middle">{m}</text>')
    o.append(f'<text x="{(L+W)/2}" y="{H-4}" text-anchor="middle">Connections opened by A</text>')
    for u in "AB":
        v, c = [race[f"{k}|{LAY[m]}"][u] for m in N], f"var(--{u.lower()})"
        pts = " ".join(f"{x(i):.1f},{y(p[0]):.1f}" for i, p in enumerate(v))
        o.append(f'<polyline fill="none" stroke="{c}" stroke-width="2" stroke-linejoin="round" points="{pts}"/>')
        for i, p in enumerate(v):
            o.append(f'<line x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{y(p[1]):.1f}" y2="{y(p[2]):.1f}" stroke="{c}" stroke-width="2"/>'
                     f'<circle cx="{x(i):.1f}" cy="{y(p[0]):.1f}" r="5" fill="{c}" stroke="var(--bg)" stroke-width="2"/>')
            if u == "A":
                pos = f'x="{x(i):.1f}" y="{y(p[2])-10:.1f}" text-anchor="middle"'
            else:
                pos = f'x="{x(i)+(9 if i == 0 else -9):.1f}" y="{y(p[0])+(16 if i == 0 else -5):.1f}" text-anchor="{"start" if i == 0 else "end"}"'
            o.append(f'<text class="v" {pos}>{f(p[0], 1)}</text>')
    return "".join(o) + "</svg>"


def build(D):
    S, ab = D["study1"]["cells"], D["ab"]
    race, out = ab["race"], {}

    out["p95"] = matrix(BG, lambda k, b: "".join(bar(S[f"{k}|{b}"][p], 1550, p, f(S[f"{k}|{b}"][p][0], 0)) for p in ("tcp", "quic")), corner="Bulk traffic")
    rows = []
    for k, l in Q:
        c = S[f"{k}|tcp+quic"]
        rows.append([l, f(c["queue"][0], 1) + " ms", f(c["util"][0] * 100, 1) + "%", f(c["bulk"][0]) + " Mbit/s", f(c["tcp"][0], 0) + " ms", f(c["quic"][0], 0) + " ms"])
    out["cost"] = table(["Queue", "Queue delay", "Link used", "Bulk goodput", "Short TCP p95", "Short QUIC p95"], rows)

    ph = D["study1"]["phases"]

    def phase(k, p):
        a, b, _ = ph[f"{k}|{p}"]
        return (f'<div class="bar wide"><div><i class="t" style="--c:var(--{p});width:{b/650*100:.2f}%"></i><i style="--c:var(--{p});width:{a/650*100:.2f}%"></i></div>'
                f"<span>{f(a, 0)} of {f(b, 0)} ms</span></div>")
    out["phases"] = "".join(f'<div class="hb"><b>{l}</b><div>{phase(k, "tcp")}{phase(k, "quic")}</div></div>' for k, l in [("idle", "No bulk traffic")] + Q)

    rt, ls = D["study1"]["retx"], D["study1"]["loss"]
    out["retx"] = table(["Queue", "Any retransmission", "Two or more", "Done by 350 ms", "Fastest", "Slowest", "p95"],
                        [[l, *(f"{rt[k][x]} of {rt[k]['n']}" for x in ("any", "two", "by350")), f(rt[k]["fastest"], 0) + " ms", f(rt[k]["slowest"], 0) + " ms",
                          f(S[f"{k}|tcp+quic"]["tcp"][0], 0) + " ms"] for k, l in Q])
    pct = lambda v: [x * 100 for x in v]
    half = lambda v, c, label: '<div class="half">' + bar(v, 100, c, label) + "</div>"

    def split(k, b):
        v = pct(S[f"{k}|{b}"]["share" if b == "tcp+quic" else "flow0"])
        return half(v, "tcp" if b == "tcp+tcp" else "quic", f(v[0], 0) + "%")
    out["split"] = matrix([("tcp+quic", "QUIC’s share against TCP"), ("tcp+tcp", "First TCP’s share against TCP"), ("quic+quic", "First QUIC’s share against QUIC")], split)

    E, A2 = D["ecn"], Q[1:]
    out["ecn"] = matrix([("off", "ECN off"), ("ecn", "ECN on")], lambda k, v: "".join(bar(E[f"{k}|{v}"][p], 480, p, f(E[f"{k}|{v}"][p][0], 0)) for p in ("tcp", "quic")), A2)

    var = [("base", "Default settings"), ("quic_nopace", "QUIC pacing off"), ("tcp_fqpace", "TCP pacing on"), ("both_reno", "Both use NewReno")]
    P, PQ = D["ablation"], Q[:2]

    def pace(k, v):
        if f"{k}|{v}" not in P:
            return "<small>Not tested</small>"
        s = pct(P[f"{k}|{v}"]["share"])
        return half(s, "quic", f(s[0], 1) + "%")
    out["pace"] = matrix(var, pace, PQ)

    steady = lambda k, p, m: ab["steady"][f"{k}|{LAY[m] if p == 'quic' else f'tcp{m}x1'}"]

    def shares(k, p):
        o = []
        for m in N:
            s = steady(k, p, m)["share"][0]
            o.append(f'<div class="sh"><span>{m}</span><div><i style="background:var(--a);width:{s}%">{f(s, 1)}%</i><i style="background:var(--b);flex:1;padding:0"></i></div></div>')
        return "".join(o)
    out["share"] = matrix([("quic", "A uses QUIC"), ("tcp", "A uses TCP")], shares)

    out["finish"] = "".join(f"<div><h4>{l}</h4>{finish(race, k, l)}</div>" for k, l in Q)

    def rounds(k, i):
        one, eight = ab["rounds"][k][i]
        return "".join(bar([v], 31, "b", f(v, 1) + " s").replace("<i ", f'<i class="{c}" ', 1) for v, c in ((one, "t"), (eight, "")))
    out["rounds"] = matrix([(i, f"Round {i + 1}") for i in range(5)], rounds)

    T = D["third"]
    out["third"] = matrix([(m, conns(m)) for m in N], lambda p, m: "".join(
        bar([T["sweep|" + (LAY[m] if p == "quic" else f"tcp{m}x1")][f"C_{c}_p95_ms"]], 1100, c, f(T["sweep|" + (LAY[m] if p == "quic" else f"tcp{m}x1")][f"C_{c}_p95_ms"], 0)) for c in ("tcp", "quic")),
        [("quic", "A uses QUIC"), ("tcp", "A uses TCP")], "A opens")
    out["streams"] = matrix([("quic1x1", "1 stream on 1 connection"), ("quic1x8", "8 streams on 1 connection"), ("quic8x1", "8 connections, 1 stream each")],
                            lambda k, l: bar(ab["steady"][f"{k}|{l}"]["B"], 5.6, "b", f(ab["steady"][f"{k}|{l}"]["B"][0])), corner="A uses")
    so = T["solo"]
    out["solo"] = "".join(f'<div class="hb"><b>{conns(m)}</b><div>{bar(so[LAY[m]]["A"], 34, "a", f(so[LAY[m]]["A"][0]) + " s")}</div></div>' for m in (1, 8))
    rl = [("connection", "Normal FQ-CoDel"), ("person", "One queue per person"), ("background", "A marked “background”")]
    out["rules"] = "".join(f'<div class="hb"><b>{l}</b><div>' + "".join(bar(D["rules"][k][u], 36, u.lower(), f(D["rules"][k][u][0], 1) + " s") for u in "AB") + "</div></div>" for k, l in rl)
    U, al = D["auto"], rl + [("automatic", "Automatic")]
    out["auto"] = "".join(f'<div class="hb"><b>{l}</b><div>' + "".join(bar(U["file"][k][u], 36, u.lower(), f(U["file"][k][u][0], 1) + " s") for u in "AB") + "</div></div>" for k, l in al)
    out["autoshare"] = "".join(
        f'<div class="hb"><b>{l}</b><div class="sp"><i style="background:var(--a);width:{s}%">{f(s, 0)}%</i><i style="background:var(--b);width:{100 - s}%">{f(100 - s, 0)}%</i></div></div>'
        for k, l in al for s in [U["share"][k]])
    pairs = lambda n, k: "".join(bar(D["pias"][f"{k}|{n}"][u], 38, u.lower(), f(D["pias"][f"{k}|{n}"][u][0], 1) + " s") for u in "AB")
    ways = [(1, "A uses 1 connection"), (8, "A uses 8 connections")]
    out["pias"] = matrix([("connection", "Normal FQ-CoDel"), ("pias", "PIAS-style, per connection"), ("automatic", "Automatic, per person")], pairs, ways)
    out["shared"] = matrix([("droptail", "Normal drop-tail"), ("pias-droptail", "PIAS-style with drop-tail"),
                            ("codel", "Normal CoDel"), ("pias-codel", "PIAS-style with CoDel")], pairs, ways)
    return out
