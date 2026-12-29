"""Conservative two-router, leaf-only tc evidence for the draft CAKE experiment."""

import json
import math
from pathlib import Path
import re

from netbench.experiments.snapshot import CHECKPOINTS, OWNED, UNOWNED, parse_snapshot
from .plan import rate_bits

LINK_LEAF_RATE_TOLERANCE = 0.05


def quantity(text):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([kKmMgG]?)(?:bit|b|B)?", text)
    if not match:
        raise ValueError("unrecognized tc quantity: " + text)
    return float(match[1]) * {"": 1, "k": 1000, "m": 1000000, "g": 1000000000}[match[2].lower()]


def parse_router(text, target, attempt):
    scenario, policy = attempt["scenario"], attempt["policy"]
    cake = target == OWNED and policy == "cake"
    qdiscs = re.findall(r"^qdisc (\S+) (\S+) ([^\n]*)\n(.*?)(?=^qdisc |^---|\Z)",
                        text, re.M | re.S)
    if cake:
        if f"namespace={target[0]} interface={target[1]}" not in text:
            raise ValueError("wrong counter target")
        if len(qdiscs) != 1 or qdiscs[0][0] != "cake" or "root" not in qdiscs[0][2].split():
            raise ValueError("expected a unique CAKE root without another qdisc")
        kind, handle, options, stats = qdiscs[0]
        bandwidth = re.findall(r"\bbandwidth (\S+)", options)
        expected = rate_bits(attempt["cake_mbps"])
        valid_display = {expected}
        # tc may truncate the text rate to whole Kbit/s. New snapshots also
        # record the exact bytes/s in JSON. Older snapshots require an exact match.
        _, marker, raw = text.partition("--- tc -j qdisc ---")
        if marker:
            config = json.loads(raw.partition("snapshot_end_utc=")[0])
            if (not isinstance(config, list) or len(config) != 1 or not isinstance(config[0], dict)
                    or config[0].get("kind") != kind or config[0].get("handle") != handle
                    or config[0].get("root") is not True):
                raise ValueError("CAKE root mismatch in JSON")
            actual = config[0]["options"]["bandwidth"]
            if type(actual) is not int or actual * 8 != expected:
                raise ValueError("CAKE bandwidth mismatch in JSON")
            if expected >= 1_000_000:
                valid_display.add(expected // 1000 * 1000)
        if len(bandwidth) != 1 or quantity(bandwidth[0]) not in valid_display:
            raise ValueError("CAKE bandwidth mismatch")
        for token in ("besteffort", "flows", "nonat", "nowash", "no-ack-filter", "split-gso"):
            if token not in options.split():
                raise ValueError("CAKE option missing: " + token)
        for field, expected in (("rtt", ("100ms", "100.0ms", "100000us", "0.1s")),
                                ("overhead", ("0",))):
            if re.findall(rf"\b{field} (\S+)", options) not in [[value] for value in expected]:
                raise ValueError("CAKE " + field + " mismatch")
        for field in ("mpu", "memlimit"):
            values = re.findall(rf"\b{field} (\S+)", options)
            if values and (field == "memlimit" or values != ["0"]):
                raise ValueError("unexpected CAKE " + field)
        if any(token in options.split() for token in
               ("atm", "ptm", "nat", "wash", "ack-filter", "ack-filter-aggressive",
                "autorate-ingress", "ingress", "diffserv3", "diffserv4", "diffserv8",
                "dual-srchost", "dual-dsthost", "triple-isolate")):
            raise ValueError("unexpected CAKE mode")
        sent = re.search(r"Sent (\d+) bytes \d+ pkt \(dropped (\d+), overlimits (\d+)", stats)
        backlog = re.search(r"backlog (\S+) (\d+)p", stats)
        tx = re.search(r"TX:\s+bytes[^\n]*\n\s*(\d+)", text)
        if not sent or not backlog or not tx:
            raise ValueError("missing CAKE/link counters")
        sample = dict(tx_bytes=int(tx[1]), leaf_bytes=int(sent[1]), drops=int(sent[2]),
                      overlimits=int(sent[3]), backlog_bytes=quantity(backlog[1]),
                      backlog_packets=int(backlog[2]), burst_bytes=0,
                      identity=(kind, handle, options))
    else:
        shaped = (target == UNOWNED and scenario == "unowned"
                  or target == OWNED and scenario == "owned")
        leaf_policy = policy if target == OWNED and policy != "cake" else "drop-tail"
        sample = parse_snapshot(text, target, leaf_policy, shaped)
        if len(qdiscs) != (2 if shaped else 1):
            raise ValueError("unexpected extra qdisc")
        if shaped:
            classes = re.findall(r"^class [^\n]+", text, re.M)
            if len(classes) != 1:
                raise ValueError("unexpected class hierarchy")
            sample["class_identity"] = classes[0]
        sample["overlimits"] = 0
    return sample


def _read_file(directory, name):
    path = (directory / name).resolve()
    if not path.is_relative_to(directory.resolve()):
        raise ValueError("unsafe evidence path")
    return path.read_text()


def _router_samples(directory, metadata, target, attempt):
    records = [row for row in metadata["records"]
               if (row["namespace"], row["interface"]) == target]
    if sorted(row["checkpoint"] for row in records) != list(CHECKPOINTS):
        raise ValueError("missing/duplicate snapshots for " + target[0])
    samples = []
    for record in sorted(records, key=lambda row: row["checkpoint"]):
        if record["returncode"] != 0:
            raise ValueError("snapshot command failed")
        start, end = record["started_s"], record["finished_s"]
        if (not all(isinstance(value, (int, float)) and not isinstance(value, bool)
                    and math.isfinite(value) for value in (start, end))
                or end < start or start < record["checkpoint"] - 1
                or end > record["checkpoint"] + 5):
            raise ValueError("snapshot outside checkpoint window")
        _read_file(directory, record["stderr"])
        sample = parse_router(_read_file(directory, record["stdout"]), target, attempt)
        sample.update(time_s=(start + end) / 2, checkpoint=record["checkpoint"])
        samples.append(sample)
    for previous, current in zip(samples, samples[1:]):
        if (current["time_s"] <= previous["time_s"]
                or any(current.get(key) != previous.get(key) for key in
                       ("identity", "class_identity", "burst_bytes"))):
            raise ValueError("configuration or time changed")
        if any(current[key] < previous[key] for key in
               ("tx_bytes", "leaf_bytes", "drops", "overlimits")):
            raise ValueError("counter reset/decrease")
    first, last = samples[0], samples[-1]
    elapsed = last["time_s"] - first["time_s"]
    return dict(samples=samples,
                tx_mbps=8 * (last["tx_bytes"] - first["tx_bytes"]) / elapsed / 1000000,
                leaf_mbps=8 * (last["leaf_bytes"] - first["leaf_bytes"]) / elapsed / 1000000,
                leaf_drop_delta=last["drops"] - first["drops"],
                overlimit_delta=last["overlimits"] - first["overlimits"],
                backlog_nonzero_count=sum(sample["backlog_bytes"] > 0 or sample["backlog_packets"] > 0
                                          for sample in samples[1:-1]))


def verify_evidence(directory, attempt):
    """Evidence only: client validity and a matched baseline are additional gates."""
    reasons = []
    result = dict(verified=False, reasons=reasons, origin=None, routers={},
                  tx_mbps=None, leaf_drop_delta=None, backlog_nonzero_count=None,
                  relocation_candidate=False)
    try:
        directory = Path(directory)
        metadata = json.loads((directory / "snapshots.json").read_text())
        origin = metadata["origin"]
        if isinstance(origin, bool) or not isinstance(origin, (int, float)) or not math.isfinite(origin):
            raise ValueError("invalid snapshot origin")
        result["origin"] = origin
        for target in (OWNED, UNOWNED):
            result["routers"][target[0]] = _router_samples(directory, metadata, target, attempt)
        owned, downstream = (result["routers"][target[0]] for target in (OWNED, UNOWNED))
        active = downstream if attempt["scenario"] == "unowned" and attempt["policy"] != "cake" else owned
        result.update({key: active[key] for key in
                       ("tx_mbps", "leaf_drop_delta", "backlog_nonzero_count")})
        cap = attempt["cake_mbps"] if attempt["policy"] == "cake" else 10
        for name, stats in result["routers"].items():
            stats["link_leaf_delta_mbps"] = stats["tx_mbps"] - stats["leaf_mbps"]
            stats["link_leaf_tolerance_mbps"] = LINK_LEAF_RATE_TOLERANCE * cap
            if not 0.9 * cap <= stats["leaf_mbps"] <= 1.02 * cap:
                reasons.append(name + ":leaf_rate_outside_cap_tolerance")
            if abs(stats["link_leaf_delta_mbps"]) > stats["link_leaf_tolerance_mbps"]:
                reasons.append(name + ":link_leaf_rate_mismatch")
        if abs(owned["leaf_mbps"] - downstream["leaf_mbps"]) > 0.02 * cap:
            reasons.append("router_rates_disagree")
        if attempt["policy"] == "drop-tail" and active["backlog_nonzero_count"] < 2:
            reasons.append("baseline_without_persistent_backlog")
        if attempt["policy"] == "cake":
            if not (owned["backlog_nonzero_count"] or owned["leaf_drop_delta"]
                    or owned["overlimit_delta"]):
                reasons.append("no_owned_queue_or_shaper_activity")
            if downstream["backlog_nonzero_count"] >= 2 or downstream["leaf_drop_delta"]:
                reasons.append("downstream_queue_not_relieved")
            if attempt["scenario"] == "unowned" and downstream["leaf_mbps"] >= 9.8:
                reasons.append("downstream_still_near_10_mbps")
            result["relocation_candidate"] = attempt["scenario"] == "unowned" and not reasons
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        reasons.append("incomplete_evidence:" + str(error))
    result["verified"] = not reasons
    return result
