"""Read-only router observations scheduled against the pair's monotonic origin."""

from decimal import Decimal
import json
import math
from pathlib import Path
import re
import subprocess
import time

CHECKPOINTS = (10, 20, 60, 100, 110)
OWNED = ("acn-owned", "to-unowned")
UNOWNED = ("acn-unowned", "to-client")
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "router-counters.sh"


def collect(directory, origin, scenario, *, clock=time.monotonic,
            sleep=time.sleep, run=subprocess.run, cancel=None, targets=None):
    """Keep raw stdout/stderr and timing/exit status even on command failure."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if targets is None:
        targets = (OWNED, UNOWNED) if scenario == "unowned" else (OWNED,)
    records = []
    for checkpoint in CHECKPOINTS:
        delay = max(0, origin + checkpoint - clock())
        if cancel is not None:
            if cancel.wait(delay):
                break
        else:
            sleep(delay)
        for namespace, interface in targets:
            stem = f"{checkpoint:03d}-{namespace}-{interface}"
            record = dict(checkpoint=checkpoint, namespace=namespace, interface=interface,
                          started_s=clock() - origin, stdout=stem + ".txt",
                          stderr=stem + ".err", returncode=None)
            with (directory / record["stdout"]).open("w") as stdout, \
                    (directory / record["stderr"]).open("w") as stderr:
                try:
                    process = run(["bash", str(SCRIPT), namespace, interface],
                                  stdout=stdout, stderr=stderr, timeout=5, check=False)
                    record["returncode"] = process.returncode
                except (OSError, subprocess.TimeoutExpired) as error:
                    stderr.write(str(error) + "\n")
            record["finished_s"] = clock() - origin
            records.append(record)
            (directory / "snapshots.json").write_text(json.dumps(
                dict(origin=origin, records=records), indent=2) + "\n")
    return records


def _quantity(text):
    match = re.fullmatch(r"([0-9.]+)([kKmMgG]?)(?:bit|b|B)?", text)
    if not match:
        raise ValueError("unrecognized tc quantity: " + text)
    return float(match[1]) * {"": 1, "k": 1000, "m": 1000000,
                              "g": 1000000000}[match[2].lower()]

def _duration_us(text):
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(ns|us|ms|s)", text)
    if not match:
        raise ValueError("unrecognized tc duration: " + text)
    return Decimal(match[1]) * {"ns": Decimal("0.001"), "us": 1,
                                "ms": 1000, "s": 1000000}[match[2]]


def parse_snapshot(text, target, policy, shaped=True):
    """Read only the selected leaf, never sum HTB parent and leaf counters."""
    namespace, interface = target
    if f"namespace={namespace} interface={interface}" not in text:
        raise ValueError("wrong counter target")
    qdiscs = re.findall(r"^qdisc (\S+) (\S+) ([^\n]*)\n(.*?)(?=^qdisc |^---|\Z)",
                        text, re.M | re.S)
    expected = "pfifo" if policy == "drop-tail" else "codel"
    leaves = [entry for entry in qdiscs if entry[0] == expected
              and (("parent 1:1" in entry[2]) if shaped else ("root" in entry[2]))]
    if len(leaves) != 1:
        raise ValueError("expected unique D1 leaf")
    kind, handle, options, stats = leaves[0]
    if not re.search(r"\blimit 100p?\b", options):
        raise ValueError("queue limit is not 100 packets")
    if kind == "codel":
        if "ecn" in options.split():
            raise ValueError("CoDel timing or ECN differs from D1")
        for field, expected_us in (("target", 5000), ("interval", 100000)):
            pattern = rf"\b{field}\s+(\S+)"
            values = re.findall(pattern, options)
            if len(values) != 1 or _duration_us(values[0]) != expected_us:
                raise ValueError("CoDel timing or ECN differs from D1")
            options = re.sub(pattern, f"{field} {expected_us}us", options)
    burst = 0
    if shaped:
        roots = [entry for entry in qdiscs if entry[0] == "htb"
                 and entry[1] == "1:" and "root" in entry[2]]
        if len(roots) != 1 or not re.search(r"default (?:0x)?1\b", roots[0][2]):
            raise ValueError("expected HTB root/default class")
        classes = re.findall(r"^class htb 1:1 [^\n]*", text, re.M)
        if len(classes) != 1:
            raise ValueError("missing shaped class configuration")
        rate = re.search(r"\brate (\S+).*?\bceil (\S+)", classes[0])
        if not rate or any(_quantity(value) != 10000000 for value in rate.groups()):
            raise ValueError("HTB rate/ceil is not 10 Mbit/s")
        match = re.search(r"\bburst (\S+)", classes[0])
        if not match:
            raise ValueError("missing HTB burst")
        burst = _quantity(match[1].split("/")[0])
    elif any(entry[0] in ("htb", "tbf", "netem") for entry in qdiscs):
        raise ValueError("owned egress must be unshaped")
    if any(entry[0] == "netem" for entry in qdiscs):
        raise ValueError("netem is outside the main comparison")
    sent = re.search(r"Sent (\d+) bytes \d+ pkt \(dropped (\d+),", stats)
    backlog = re.search(r"backlog (\S+) (\d+)p", stats)
    tx = re.search(r"TX:\s+bytes[^\n]*\n\s*(\d+)", text)
    if not sent or not backlog or not tx:
        raise ValueError("missing leaf/link counters")
    return dict(tx_bytes=int(tx[1]), leaf_bytes=int(sent[1]), drops=int(sent[2]),
                backlog_bytes=_quantity(backlog[1]), backlog_packets=int(backlog[2]),
                burst_bytes=burst, identity=(kind, handle, options))


def verify_bottleneck(directory, scenario, policy="drop-tail", *, require_saturation=True):
    """Check every observation; standing backlog is required only for baselines."""
    reasons = []
    result = dict(verified=False, reasons=reasons, tx_mbps=None,
                  backlog_nonzero_count=None, leaf_drop_delta=None, snapshots=[])
    try:
        directory = Path(directory)
        metadata = json.loads((directory / "snapshots.json").read_text())
        origin = metadata["origin"]
        if not math.isfinite(origin):
            raise ValueError("invalid snapshot origin")
        targets = (OWNED, UNOWNED) if scenario == "unowned" else (OWNED,)
        shaped_samples = None
        for target in targets:
            shaped = scenario == "owned" or target == UNOWNED
            leaf_policy = "drop-tail" if target == UNOWNED else policy
            records = [row for row in metadata["records"]
                       if (row["namespace"], row["interface"]) == target]
            if sorted(row["checkpoint"] for row in records) != list(CHECKPOINTS):
                raise ValueError("missing/duplicate snapshots")
            records.sort(key=lambda row: row["checkpoint"])
            samples = []
            for record in records:
                if record["returncode"] != 0:
                    raise ValueError("snapshot command failed")
                start, end = record["started_s"], record["finished_s"]
                if (not all(math.isfinite(value) for value in (start, end))
                        or end < start or start < record["checkpoint"] - 1
                        or end > record["checkpoint"] + 5):
                    raise ValueError("snapshot outside checkpoint window")
                (directory / record["stderr"]).read_text()
                sample = parse_snapshot((directory / record["stdout"]).read_text(),
                                        target, leaf_policy, shaped)
                sample["time_s"] = (start + end) / 2
                sample["checkpoint"] = record["checkpoint"]
                samples.append(sample)
            for previous, current in zip(samples, samples[1:]):
                if current["time_s"] <= previous["time_s"]:
                    raise ValueError("nonincreasing snapshot times")
                if current["identity"] != previous["identity"]:
                    raise ValueError("queue configuration changed")
                if current["burst_bytes"] != previous["burst_bytes"]:
                    raise ValueError("HTB configuration changed")
                if any(current[key] < previous[key] for key in
                       ("tx_bytes", "leaf_bytes", "drops")):
                    raise ValueError("counter reset/decrease")
            if shaped:
                shaped_samples = samples
        first, last = shaped_samples[0], shaped_samples[-1]
        elapsed = last["time_s"] - first["time_s"]
        rate = 8 * (last["tx_bytes"] - first["tx_bytes"]) / elapsed / 1000000
        queued = sum(sample["backlog_bytes"] > 0 or sample["backlog_packets"] > 0
                     for sample in shaped_samples[1:-1])
        result.update(tx_mbps=rate, backlog_nonzero_count=queued,
                      leaf_drop_delta=last["drops"] - first["drops"],
                      snapshots=shaped_samples, origin=origin)
        if rate > 10 + 8 * max(sample["burst_bytes"] for sample in shaped_samples) / elapsed / 1000000:
            reasons.append("tx_rate_exceeds_cap_and_burst")
        if require_saturation:
            if rate < 9:
                reasons.append("tx_rate_below_9_mbps")
            if queued < 2:
                reasons.append("insufficient_persistent_backlog")
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        reasons.append("incomplete_evidence:" + str(error))
    result["verified"] = not reasons
    return result
