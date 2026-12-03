"""Small offline reader for scripts/router-counters.sh snapshots."""

from datetime import datetime
import re


def parse_snapshot(text, case):
    if case not in ("owned", "unowned"):
        raise ValueError("unknown bottleneck location")
    namespace, interface = (("acn-owned", "to-unowned") if case == "owned"
                            else ("acn-unowned", "to-client"))
    if f"namespace={namespace} interface={interface}\n" not in text:
        raise ValueError("snapshot is not from the shaped interface")
    start = re.search(r"^snapshot_start_utc=(\S+)$", text, re.M)
    end = re.search(r"^snapshot_end_utc=(\S+)$", text, re.M)
    if not start or not end:
        raise ValueError("incomplete snapshot timestamps")
    started_at = datetime.fromisoformat(start[1].replace("Z", "+00:00"))
    finished_at = datetime.fromisoformat(end[1].replace("Z", "+00:00"))
    if started_at.tzinfo is None or finished_at.tzinfo is None:
        raise ValueError("snapshot timestamps require a timezone")
    started, finished = started_at.timestamp(), finished_at.timestamp()
    if finished < started:
        raise ValueError("snapshot timestamps reversed")
    qdiscs, link = text.split("--- ip -s link ---", 1)
    leaves = [block for block in re.split(r"(?m)^qdisc ", qdiscs)[1:]
              if re.match(r"pfifo \S+ .*\bparent \S+", block)]
    if len(leaves) != 1:
        raise ValueError("expected one shaped drop-tail leaf")
    leaf = re.match(r"pfifo (\S+) .*\bparent (\S+)", leaves[0])
    if not re.search(r"(?m)^qdisc htb " + re.escape(leaf[2].split(":")[0] + ":")
                     + r" root\b", qdiscs):
        raise ValueError("drop-tail leaf is not under the HTB root")
    backlog = re.search(r"\bbacklog (\d+(?:\.\d+)?)([KMG]?)b\s", leaves[0])
    drops = re.search(r"\(dropped (\d+),", leaves[0])
    tx = re.search(r"(?m)^\s*TX:\s+bytes[^\n]*\n\s*(\d+)\s", link)
    if not backlog or not drops or not tx:
        raise ValueError("missing leaf backlog, drops or interface TX bytes")
    backlog_bytes = round(float(backlog[1]) * 1024 ** ("", "K", "M", "G").index(backlog[2]))
    return dict(time_s=started, tx_bytes=int(tx[1]), backlog_bytes=backlog_bytes,
                drops=int(drops[1]), leaf_handle=leaf[1], parent=leaf[2])


def baseline_measurements(baseline, resolve):
    snapshots = [parse_snapshot(resolve(baseline["snapshots"][str(second)]).read_text(
        encoding="utf-8"), baseline["case"]) for second in (10, 20, 60, 100, 110)]
    for first, last in zip(snapshots, snapshots[1:]):
        if (last["leaf_handle"] != first["leaf_handle"] or last["parent"] != first["parent"]
                or last["time_s"] <= first["time_s"] or last["tx_bytes"] < first["tx_bytes"]
                or last["drops"] < first["drops"]):
            raise ValueError("snapshot time or counter reset")
    first, last = snapshots[0], snapshots[-1]
    rate = 8 * (last["tx_bytes"] - first["tx_bytes"]) / (last["time_s"] - first["time_s"]) / 1e6
    return dict(link_mbps=rate,
                interior_backlog_bytes=[row["backlog_bytes"] for row in snapshots[1:-1]],
                leaf_drop_delta=last["drops"] - first["drops"], snapshots=snapshots)
