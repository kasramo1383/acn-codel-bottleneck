"""Strict leaf-only tc parsing and absolute per-namespace nstat deltas."""

import json
import math
import re

from netbench.experiments.snapshot import _duration_us, _quantity
from .profile import HTB_BURST_BYTES

ECN_COUNTERS = ("IpExtInECT0Pkts", "IpExtInECT1Pkts", "IpExtInCEPkts")


def nstat(text):
    result = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        fields = line.split()
        if len(fields) not in (2, 3) or not fields[1].isdigit() or fields[0] in result:
            raise ValueError("malformed or duplicate nstat counter")
        if len(fields) == 3 and not math.isfinite(float(fields[2])):
            raise ValueError("nonfinite nstat rate")
        result[fields[0]] = int(fields[1])
    if not result:
        raise ValueError("empty nstat dump")
    return result


def nstat_delta(before, after):
    missing = set(ECN_COUNTERS) - (before.keys() & after.keys())
    if missing:
        raise ValueError("missing ECN counters: " + ",".join(sorted(missing)))
    if before.keys() != after.keys():
        raise ValueError("nstat counter set changed")
    result = {key: after[key] - value for key, value in before.items()}
    if any(value < 0 for value in result.values()):
        raise ValueError("nstat counter reset/decrease")
    return result


def _field(options, name):
    values = re.findall(rf"\b{re.escape(name)}\s+(\S+)", options)
    if len(values) != 1:
        raise ValueError("missing/duplicate tc option: " + name)
    return values[0]


def _check_red(options, red, expected_ecn):
    if not isinstance(options, dict):
        raise ValueError("missing structured RED options")
    for name in ("limit", "min", "max"):
        if options.get(name) != getattr(red, name):
            raise ValueError("RED byte threshold mismatch: " + name)
    flags = {"ecn": expected_ecn, "harddrop": False, "adaptive": False, "nodrop": False}
    for name, expected in flags.items():
        if name in options and options[name] is not expected:
            raise ValueError("RED flag mismatch: " + name)

    # iproute2 encodes max_P in units of 2^-32 and can print it with %g.
    probability = options.get("probability")
    scale = 1 << 32
    encoded = min(int(red.probability * scale), scale - 1) / scale
    if (type(probability) not in (int, float) or not 0 < probability <= 1
            or probability not in (red.probability, encoded, float(f"{encoded:.6g}"))):
        raise ValueError("RED probability missing or differs from the plan")


def router(qdisc, classes, link, attempt, red, configuration):
    entries = re.findall(r"^qdisc (\S+) (\S+) ([^\n]*)\n(.*?)(?=^qdisc |\Z)",
                         qdisc, re.M | re.S)
    if len(entries) != 2:
        raise ValueError("expected exactly an HTB root and one leaf")
    roots = [entry for entry in entries if entry[0:2] == ("htb", "1:") and "root" in entry[2].split()]
    leaves = [entry for entry in entries if entry[1] == "10:" and "parent 1:1" in entry[2]]
    if len(roots) != 1 or len(leaves) != 1 or _field(roots[0][2], "default") not in ("1", "0x1"):
        raise ValueError("wrong HTB hierarchy/default")
    kind, handle, options, stats = leaves[0]
    if kind != attempt["policy"]:
        raise ValueError("wrong queue policy")
    expected_ecn = kind != "pfifo" and attempt["mode"] == "ecn"
    if ("ecn" in options.split()) != expected_ecn or any(flag in options.split() for flag in ("harddrop", "nodrop", "adaptive", "adaptative", "ce_threshold", "ce_threshold_selector")):
        raise ValueError("wrong router ECN flags")
    if expected_ecn and "noecn" in options.split():
        raise ValueError("conflicting ECN flags")
    if kind in ("pfifo", "codel"):
        if _field(options, "limit") not in ("100", "100p"):
            raise ValueError("queue limit differs from 100 packets")
    else:
        structured = json.loads(configuration)
        if not isinstance(structured, list) or not all(isinstance(entry, dict) for entry in structured):
            raise ValueError("invalid structured RED configuration")
        candidates = [entry for entry in structured if entry.get("kind") == "red"
                      and entry.get("handle") == "10:" and entry.get("parent") == "1:1"]
        if len(candidates) != 1:
            raise ValueError("missing structured RED configuration")
        _check_red(candidates[0].get("options"), red, expected_ecn)
    if kind == "codel":
        for name, value in (("target", 5000), ("interval", 100000)):
            if _duration_us(_field(options, name)) != value:
                raise ValueError("CoDel timing mismatch")
    class_headers = re.findall(r"^class (\S+) (\S+)([^\n]*)$", classes, re.M)
    class_lines = [options.strip() for class_kind, class_id, options in class_headers
                   if (class_kind, class_id) == ("htb", "1:1")]
    allowed = {("htb", "1:1")}
    if kind == "red":
        allowed.add(("red", "10:1"))
    if (len(class_lines) != 1 or any((class_kind, class_id) not in allowed
                                    for class_kind, class_id, _ in class_headers)
            or len(class_headers) != len({(class_kind, class_id)
                                         for class_kind, class_id, _ in class_headers})):
        raise ValueError("expected a unique shaped class and only the selected leaf's internal class")
    for name in ("rate", "ceil"):
        if _quantity(_field(class_lines[0], name)) != 10000000:
            raise ValueError("HTB rate/ceil differs from 10 Mbit/s")
    for name in ("burst", "cburst"):
        if _quantity(_field(class_lines[0], name).split("/")[0]) != HTB_BURST_BYTES:
            raise ValueError(f"HTB {name} differs from {HTB_BURST_BYTES} bytes")
    sent = re.search(r"Sent (\d+) bytes (\d+) pkt \(dropped (\d+),", stats)
    backlog = re.search(r"backlog (\S+) (\d+)p", stats)
    tx = re.search(r"TX:\s+bytes[^\n]*\n\s*(\d+)", link)
    if not sent or not backlog or not tx:
        raise ValueError("missing leaf/link counters")
    marks = 0
    if kind != "pfifo":
        values = re.findall(r"\b" + ("ecn_mark" if kind == "codel" else "marked") + r"\s+(\d+)", stats)
        if len(values) != 1:
            raise ValueError("missing/duplicate leaf mark counter")
        marks = int(values[0])
    return dict(leaf_bytes=int(sent[1]), packets=int(sent[2]), drops=int(sent[3]),
                marks=marks, backlog_bytes=_quantity(backlog[1]),
                backlog_packets=int(backlog[2]), tx_bytes=int(tx[1]), burst_bytes=HTB_BURST_BYTES,
                identity=(kind, handle, options, class_lines[0]))
