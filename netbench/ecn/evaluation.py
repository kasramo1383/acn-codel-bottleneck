"""Fail-closed offline validation and per-cell Phase 2 comparison."""

import csv
import json
from pathlib import Path
import re
from statistics import median

from netbench.experiments.evaluation import (
    METRICS, _bulk_metrics, _check_config, _short_metrics, number, read_csv, read_json, reject,
)
from . import counters
from .pcap import inspect_capture
from .profile import CHECKPOINTS, ENDPOINTS, MODES, POLICIES, RedProfile, shaping_commands, validate_plan


def _timed(record):
    start, end = number(record["started"]), number(record["finished"])
    if start <= 0 or end < start or end - start > 45:
        raise ValueError("invalid evidence timestamps")
    return start, end


def router_evidence(directory, attempt, red, origin):
    records, samples = [], []
    names = ["before", *(f"{point:03d}" for point in CHECKPOINTS), "after"]
    for name in names:
        record = read_json(directory / ("router-" + name + ".json"))
        start, end = _timed(record)
        if name == "before" and end > origin:
            raise ValueError("initial router evidence after origin")
        if name == "after" and not origin + 119 <= start <= end <= origin + 150:
            raise ValueError("final router evidence outside run end")
        if name not in ("before", "after") and not origin + int(name) - 1 <= start <= end <= origin + int(name) + 5:
            raise ValueError("router evidence outside checkpoint")
        sample = counters.router(record["qdisc"], record["classes"], record["link"],
                                 attempt, red, record["configuration"])
        if samples:
            if sample["identity"] != samples[0]["identity"]:
                raise ValueError("queue/class configuration changed")
            if start < records[-1]["finished"]:
                raise ValueError("router evidence not sequential")
            for key in ("leaf_bytes", "packets", "drops", "marks", "tx_bytes"):
                if sample[key] < samples[-1][key]:
                    raise ValueError("router counter reset/decrease: " + key)
        samples.append(sample)
        records.append(record)
    if samples[0]["backlog_packets"] or samples[-1]["backlog_packets"]:
        raise ValueError("workload did not start/end with an empty queue")
    first, last = samples[1], samples[-2]
    elapsed = records[-2]["started"] - records[1]["started"]
    rate = 8 * (last["tx_bytes"] - first["tx_bytes"]) / elapsed / 1000000
    if rate > 10 + 8 * max(sample["burst_bytes"] for sample in samples) / elapsed / 1000000 + 0.01:
        raise ValueError("TX rate exceeds cap/burst")
    queued = sum(sample["backlog_packets"] > 0 for sample in samples[2:5])
    saturated = rate >= 9 and queued >= 2
    return dict(tx_mbps=rate, backlog_nonzero_count=queued, saturated=saturated,
                leaf_drop_delta=samples[-1]["drops"] - samples[0]["drops"],
                leaf_mark_delta=samples[-1]["marks"] - samples[0]["marks"],
                measurement_drop_delta=last["drops"] - first["drops"],
                measurement_mark_delta=last["marks"] - first["marks"],
                window="whole workload (router-before to router-after)")


def _clients(directory, metadata, attempt, row):
    relative = Path(metadata["client_dir"])
    if relative.is_absolute() or ".." in relative.parts or len(relative.parts) != 2 or relative.parts[0] != "clients":
        raise ValueError("unsafe client artifact path")
    client = directory / relative
    summary = read_json(client / "summary.json")
    row["client_run_id"] = summary["run_id"]
    row["server_url"] = _check_config(summary, attempt, metadata["origin"])
    if row["server_url"] != "http://10.77.1.1:8080":
        raise ValueError("not the routed Phase 2 server")
    if summary["status"] != "success" or summary["results"]["start_monotonic"] != metadata["origin"]:
        raise ValueError("incomplete pair or common origin mismatch")
    server_rows = read_csv(directory / "server.csv")
    short_rows = read_csv(client / "short_requests.csv")
    if any(record["run_id"] != summary["run_id"] for record in short_rows):
        raise ValueError("short stream run ID mismatch")
    _short_metrics(row, short_rows, server_rows)
    clients = summary["results"]["clients"]
    if any(clients[name]["status"] != "success" for name in ("short", "bulk")):
        raise ValueError("client incomplete")
    bulk = clients["bulk"]["results"]
    if (bulk["request_id"] != "bulk-" + attempt["run_id"]
            or bulk["request_id"] != summary["config"]["plugin"]["bulk"]["request_id"]
            or bulk["start_monotonic"] != metadata["origin"]):
        raise ValueError("bulk identity/origin mismatch")
    _bulk_metrics(row, bulk, server_rows)
    stream = read_csv(client / "bulk.csv")
    if len(stream) != 1 or stream[0]["run_id"] != summary["run_id"]:
        raise ValueError("bulk stream identity/count mismatch")
    for key in ("body_bytes", "post_warmup_body_bytes", "total_received_bytes", "elapsed_s", "http_status"):
        if number(stream[0][key]) != number(bulk[key]):
            raise ValueError("bulk stream/summary mismatch")


def evaluate_attempt(attempt, root, red):
    directory = Path(root) / attempt["run_id"]
    row = dict(attempt, red=red.__dict__, endpoint_ecn=1 if attempt["mode"] == "ecn" else 0,
               router_marking=attempt["mode"] == "ecn" and attempt["policy"] != "pfifo",
               acceptance_status="pending", reasons=[], attempt_dir=str(directory),
               baseline_run_id=None, bottleneck_verified=False, marking_exercised=False)
    if not directory.exists():
        return row
    row["acceptance_status"] = "accepted"
    try:
        metadata = read_json(directory / "attempt.json")
        if any(metadata[key] != value for key, value in attempt.items()) or metadata["red"] != red.__dict__:
            raise ValueError("attempt metadata/profile mismatch")
        if (metadata.get("error") or metadata["pair_returncode"] != 0
                or metadata["server_returncode"] != 0 or metadata["capture_returncode"] != 0
                or metadata["cleanup_errors"] or metadata["restore_errors"] or not metadata["restored"]):
            raise ValueError("execution/cleanup failed")
        mode = "1" if attempt["mode"] == "ecn" else "0"
        if metadata["effective_tcp_ecn"] != dict.fromkeys(ENDPOINTS, mode):
            raise ValueError("effective endpoint ECN mismatch")
        if metadata["shaping_commands"] != shaping_commands(attempt, red):
            raise ValueError("requested shaping profile mismatch")
        saved_plan = read_json(directory / "plan.json")
        validate_plan(saved_plan)
        if saved_plan["red"] != metadata["red"] or attempt not in saved_plan["attempts"]:
            raise ValueError("saved plan mismatch")
        state = read_json(directory / "network-state.json")
        for key in ("restored", "restore_errors", "previous_tcp_ecn", "effective_tcp_ecn", "shaping_commands"):
            if state[key] != metadata[key]:
                raise ValueError("network-state journal mismatch")
        origin = number(metadata["origin"])
        _clients(directory, metadata, attempt, row)
        environment = read_json(directory / "environment.json")
        if number(environment["idle_rtt_ms"]) < 0 or not environment["kernel"] or not environment["iproute2"]:
            raise ValueError("missing environment/idle RTT")
        settings = environment["tcp_settings"]
        for namespace in ENDPOINTS:
            if settings[namespace]["tcp_ecn"] != mode or not settings[namespace]["tcp_congestion_control"]:
                raise ValueError("environment ECN/CC mismatch")
        row["matched_settings"] = {namespace: {key: settings[namespace][key] for key in
                                             ("tcp_congestion_control", "tcp_rmem", "tcp_wmem")}
                                   for namespace in ENDPOINTS}
        row["kernel"] = environment["kernel"]
        row["iproute2"] = environment["iproute2"]
        row.update(router_evidence(directory, attempt, red, origin))
        baseline = attempt["policy"] == "pfifo" and attempt["load"] == "heavy"
        row["bottleneck_verified"] = row["saturated"] if baseline else False
        if baseline and not row["saturated"]:
            raise ValueError("heavy FIFO baseline not saturated/persistently queued")
        before, after = (read_json(directory / (name + ".json")) for name in ("nstat-before", "nstat-after"))
        deltas = {}
        for namespace in ENDPOINTS:
            _, first_end = _timed(before[namespace])
            last_start, last_end = _timed(after[namespace])
            if first_end > origin or not origin + 119 <= last_start <= last_end <= origin + 150:
                raise ValueError("nstat evidence outside whole-workload window")
            deltas[namespace] = counters.nstat_delta(counters.nstat(before[namespace]["raw"]),
                                                    counters.nstat(after[namespace]["raw"]))
        row["endpoint_deltas"] = deltas
        row["nstat_window"] = "before first workload connection to after pair exit"
        capture_stderr = (directory / "capture.stderr").read_text()
        dropped = re.findall(r"^(\d+) packets dropped by kernel$", capture_stderr, re.M)
        if dropped != ["0"]:
            raise ValueError("missing tcpdump statistics or capture loss")
        trace = inspect_capture(directory / "capture.pcap")
        row["capture"] = trace
        if trace["complete_handshakes"] < row["success_count"] + 1:
            raise ValueError("missing completed workload handshakes in capture")
        if attempt["mode"] == "ecn":
            if trace["negotiated"] + trace["fallback"] != trace["complete_handshakes"]:
                raise ValueError("completed handshakes lack classic ECN negotiation or observed fallback")
            if not trace["negotiated"]:
                raise ValueError("all completed handshakes fell back; ECN was not exercised")
            if trace["ect"] + trace["ce"] == 0:
                raise ValueError("no ECN-capable data")
        elif (trace["disabled"] != trace["complete_handshakes"]
              or any(trace[key] for key in ("ect", "ce", "ece", "cwr"))):
            raise ValueError("ECN traffic in disabled control")
        marks = row["leaf_mark_delta"]
        ce = deltas["acn-client"]["IpExtInCEPkts"]
        marking_queue = attempt["mode"] == "ecn" and attempt["policy"] != "pfifo"
        if not marking_queue and (marks or ce or trace["ce"]):
            raise ValueError("unexpected marking in non-marking control")
        exercised = marks > 0 and ce > 0 and all(trace[key] > 0 for key in ("ce", "ece", "cwr"))
        row["marking_exercised"] = exercised
        if marking_queue and attempt["load"] == "heavy" and not exercised:
            raise ValueError("heavy marking profile not exercised end-to-end")
        if marking_queue and marks and not exercised:
            raise ValueError("router marks lack receiver CE/TCP feedback evidence")
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, csv.Error) as error:
        reject(row, "invalid_evidence:" + str(error))
    return row


def evaluate_plan(plan, root):
    validate_plan(plan)
    red = RedProfile(**plan["red"])
    rows = [evaluate_attempt(attempt, root, red) for attempt in plan["attempts"]]
    by_id = {row["run_id"]: row for row in rows}
    baselines = [row for row in rows if row["acceptance_status"] == "accepted" and row["bottleneck_verified"]]
    baseline = next((row for row in baselines if row["mode"] == "noecn"), None)
    slots = set()
    for row in rows:
        if row["acceptance_status"] == "pending":
            continue
        if row["replaces"] and by_id[row["replaces"]]["acceptance_status"] != "rejected":
            reject(row, "replacement_parent_not_rejected")
        if baseline is None:
            reject(row, "heavy_noecn_FIFO_baseline_unverified")
        else:
            row["baseline_run_id"] = baseline["run_id"]
            if any(row.get(key) != baseline.get(key) for key in ("matched_settings", "server_url", "kernel", "iproute2")):
                reject(row, "matched_environment_changed")
        if row["acceptance_status"] == "accepted":
            slot = tuple(row[key] for key in ("load", "policy", "mode", "repetition"))
            if slot in slots:
                reject(row, "duplicate_accepted_repetition")
            slots.add(slot)
    return rows


def summarize(plan, rows):
    cells = []
    for load in ("heavy", "light"):
        for policy in POLICIES:
            for mode in MODES:
                attempts = [row for row in rows if (row["load"], row["policy"], row["mode"]) == (load, policy, mode)]
                accepted = [row for row in attempts if row["acceptance_status"] == "accepted"]
                cell = dict(load=load, policy=policy, mode=mode, accepted=len(accepted),
                            rejected=sum(row["acceptance_status"] == "rejected" for row in attempts),
                            pending=sum(row["acceptance_status"] == "pending" for row in attempts),
                            complete={row["repetition"] for row in accepted} == set(range(1, plan["repetitions"] + 1)))
                for key in (*METRICS, "leaf_drop_delta", "leaf_mark_delta"):
                    values = [number(row[key]) for row in accepted if row.get(key) is not None]
                    cell[key] = dict(median=median(values), min=min(values), max=max(values)) if values else None
                cell["runs"] = [row["run_id"] for row in accepted]
                cells.append(cell)
    comparisons = []
    by_cell = {(cell["load"], cell["policy"], cell["mode"]): cell for cell in cells}
    for load in ("heavy", "light"):
        for policy in POLICIES:
            control, treatment = (by_cell[load, policy, mode] for mode in MODES)
            comparison = dict(load=load, policy=policy, contrast="ecn minus noecn",
                              complete=control["complete"] and treatment["complete"], deltas={})
            for key in (*METRICS, "leaf_drop_delta", "leaf_mark_delta"):
                comparison["deltas"][key] = (treatment[key]["median"] - control[key]["median"]
                                               if control[key] and treatment[key] else None)
            comparisons.append(comparison)
    return dict(schema_version="ecn-report-1", red=plan["red"], repetitions=plan["repetitions"],
                complete=all(cell["complete"] for cell in cells), cells=cells,
                comparisons=comparisons)


def write_table(path, rows):
    path = Path(path)
    columns = list(dict.fromkeys(key for row in rows for key in row))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: r"\N" if value is None else json.dumps(value, sort_keys=True)
                             if isinstance(value, (dict, list)) else value for key, value in row.items()})
