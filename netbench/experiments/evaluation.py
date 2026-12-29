"""Offline D3/D4/D5 acceptance using original artifacts, not optimistic summaries."""

from collections import Counter
import csv
import json
import math
from pathlib import Path
from urllib.parse import parse_qs

from netbench.core.metrics import p95, p95_timeout_penalized
from .snapshot import verify_bottleneck

METRICS = ("p95_success_ms", "p95_timeout_penalized_ms", "failure_rate",
           "post_warmup_goodput_mbps", "overall_goodput_mbps")
COLUMNS = ("run_id", "client_run_id", "scenario", "load", "policy", "repetition",
           "pair_id", "replaces", "replaced_by", "acceptance_status", "reasons",
           "attempted_count", "success_count", "failure_count", "never_started_count",
           "cancelled_count", "late_start_count", "failure_rate", "failure_reasons",
           "p95_success_ms", "p95_timeout_penalized_ms", "post_warmup_goodput_mbps",
           "overall_goodput_mbps", "bulk_end_s", "bulk_http_status", "bulk_warnings",
           "server_log_check", "bottleneck_verified", "baseline_run_id", "tx_mbps",
           "backlog_nonzero_count", "leaf_drop_delta", "attempt_dir", "client_dir",
           "server_log", "snapshots", "environment", "summary")


def read_json(path):
    return json.loads(Path(path).read_text())


def read_csv(path):
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return [{key: None if value == r"\N" else value for key, value in row.items()}
                for row in csv.DictReader(handle)]


def number(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("nonfinite measurement")
    return result


def reject(row, reason):
    if reason not in row["reasons"]:
        row["reasons"].append(reason)
    row["acceptance_status"] = "rejected"


def _short_metrics(row, records, server_rows):
    ids = Counter(record["request_id"] for record in records)
    expected = {f"s{index}" for index in range(200)}
    if set(ids) != expected or any(count != 1 for count in ids.values()):
        reject(row, "missing_duplicate_or_unexpected_short_ids")
    row["never_started_count"] = len(expected - set(ids))
    success = [record for record in records if record["status"] == "success"]
    failed = [record for record in records if record["status"] == "failed"]
    cancelled = [record for record in records if record["status"] == "cancelled"]
    if len(success) + len(failed) + len(cancelled) != len(records):
        reject(row, "unknown_short_status")
    row.update(success_count=len(success), failure_count=len(failed),
               cancelled_count=len(cancelled), attempted_count=len(success) + len(failed),
               late_start_count=0,
               failure_reasons=dict(Counter(record["reason"] or "unspecified" for record in failed)))
    durations = [number(record["completion_ms"]) for record in success]
    if any(value < 0 or value > 3000 for value in durations):
        reject(row, "short_completion_outside_deadline")
    row.update(p95_success_ms=p95(durations),
               p95_timeout_penalized_ms=p95_timeout_penalized(durations, len(failed), 3000),
               failure_rate=len(failed) / row["attempted_count"] if row["attempted_count"] else None)
    for record in records:
        index = int(record["request_id"][1:])
        scheduled = 10 + 0.5 * index
        started = number(record["started_s"])
        reported = number(record["start_lateness_ms"])
        if abs(number(record["scheduled_s"]) - scheduled) > 0.000001 or started < scheduled - 0.000001:
            reject(row, "short_schedule_mismatch")
        if abs(max(0, (started - scheduled) * 1000) - reported) > 0.001:
            reject(row, "short_lateness_mismatch")
        row["late_start_count"] += reported > 100 or (started - scheduled) * 1000 > 100.000001
    if row["never_started_count"]:
        reject(row, "never_started")
    if cancelled:
        reject(row, "cancelled")
    if row["late_start_count"]:
        reject(row, "late_starts")
    for record in success:
        matches = [entry for entry in server_rows if entry["endpoint"] == "/short"
                   and entry["request_id"] == record["request_id"]]
        if (record["http_status"] != "200" or int(record["body_bytes"]) != 65536
                or len(matches) != 1 or matches[0]["status"] != "200"
                or matches[0]["outcome"] != "complete"
                or int(matches[0]["sent_bytes"]) != 65536):
            reject(row, "short_server_log_mismatch")
    logged = [entry for entry in server_rows if entry["endpoint"] == "/short"]
    logged_ids = Counter(entry["request_id"] for entry in logged)
    if any(count != 1 or request_id not in expected for request_id, count in logged_ids.items()):
        reject(row, "ambiguous_short_server_log")
    for entry in logged:
        query = parse_qs(entry["query"])
        if query != {"id": [entry["request_id"]], "size": ["65536"]}:
            reject(row, "server_workload_mismatch")


def _bulk_metrics(row, bulk, server_rows):
    end = number(bulk["elapsed_s"])
    status = bulk["http_status"]
    row.update(bulk_end_s=end, bulk_http_status=status, bulk_warnings=[])
    if end < 110:
        reject(row, "bulk_ended_early")
    else:
        body, post, total = (int(bulk[key]) for key in
                             ("body_bytes", "post_warmup_body_bytes", "total_received_bytes"))
        if not 0 <= post <= body <= total:
            reject(row, "invalid_bulk_byte_windows")
        else:
            row.update(overall_goodput_mbps=8 * body / 110 / 1000000,
                       post_warmup_goodput_mbps=8 * post / 100 / 1000000)
        if end < 119:
            row["bulk_warnings"].append("early_eof")
    if not 119 <= end <= 123:
        reject(row, "bulk_close_outside_119_123")
    if status != 200 or bulk.get("reason") is not None or bulk.get("connection_error") is not None:
        reject(row, "bulk_unhealthy")
    rows = [entry for entry in server_rows if entry["endpoint"] == "/bulk"]
    matched = False
    if len(rows) == 1:
        entry = rows[0]
        duration = number(entry["finished_s"]) - number(entry["received_s"])
        query = parse_qs(entry["query"])
        expected = {"id": [bulk["request_id"]], "duration_s": ["120.0"]}
        if row["load"] == "light":
            expected["rate_mbps"] = ["5"]
        query_matches = set(query) == set(expected) and query.get("id") == expected["id"]
        query_matches = query_matches and all(
            len(query[key]) == 1 and number(query[key][0]) == number(expected[key][0])
            for key in expected if key != "id")
        matched = (entry["request_id"] == bulk["request_id"]
                   and entry["status"] == "200" and entry["outcome"] == "complete"
                   and int(entry["sent_bytes"]) == int(bulk["total_received_bytes"])
                   and abs(duration - end) <= 3 and query_matches)
    row["server_log_check"] = "matched" if matched else "mismatch"
    if not matched:
        reject(row, "bulk_server_log_mismatch")


def _check_config(summary, attempt, origin):
    if summary["plugin"]["name"] != "pair":
        raise ValueError("pair output required")
    config = summary["config"]
    short = config["plugin"]["short"]
    bulk = config["plugin"]["bulk"]
    if (config["common"]["start_monotonic"] != origin
            or short["origin_s"] != origin or bulk["start_monotonic"] != origin):
        raise ValueError("common_origin_mismatch")
    expected_short = dict(request_count=200, interval_s=0.5, start_delay_s=10,
                          request_timeout_ms=3000, fault_trial=False)
    expected_bulk = dict(load=attempt["load"], warmup_s=10, measurement_seconds=110,
                         duration_s=120, close_tolerance_s=3)
    if (any(short[key] != value for key, value in expected_short.items())
            or any(bulk[key] != value for key, value in expected_bulk.items())
            or short["server_url"] != bulk["server_url"]):
        raise ValueError("D2_D3_D4_configuration_mismatch")
    return short["server_url"]


def evaluate_attempt(attempt, root, *, bottleneck_verifier=verify_bottleneck):
    """Return one row even for absent, interrupted, or malformed attempts."""
    directory = Path(root) / attempt["run_id"]
    row = {key: None for key in COLUMNS}
    row.update({key: attempt.get(key) for key in
                ("run_id", "scenario", "load", "policy", "repetition", "pair_id", "replaces")})
    row.update(acceptance_status="pending", reasons=[], attempt_dir=str(directory),
               snapshots=str(directory / "evidence"), server_log=str(directory / "server.csv"),
               environment=str(directory / "environment.json"))
    if not directory.exists():
        return row
    row["acceptance_status"] = "accepted"
    metadata = {}
    try:
        metadata = read_json(directory / "attempt.json")
        if any(metadata[key] != attempt[key] for key in
               ("run_id", "scenario", "load", "policy", "repetition", "pair_id")):
            reject(row, "attempt_metadata_mismatch")
        if metadata.get("pair_returncode") != 0:
            reject(row, "pair_incomplete_or_failed")
        origin = number(metadata["origin"])
        client_dir = directory / metadata["client_dir"]
        row.update(client_dir=str(client_dir), summary=str(client_dir / "summary.json"))
        summary = read_json(client_dir / "summary.json")
        row["client_run_id"] = summary["run_id"]
        row["_server_url"] = _check_config(summary, attempt, origin)
        environment = read_json(directory / "environment.json")
        if number(environment["idle_rtt_ms"]) < 0 or not environment["tcp_settings"]:
            raise ValueError("missing environment/idle RTT")
        row["_environment"] = {key: environment[key] for key in
                               ("idle_rtt_ms", "tcp_settings")}
        if summary["status"] != "success":
            reject(row, "pair_status:" + summary["status"])
        server_rows = read_csv(directory / "server.csv")
        short_rows = read_csv(client_dir / "short_requests.csv")
        if any(record.get("run_id") != summary["run_id"] for record in short_rows):
            reject(row, "short_client_run_id_mismatch")
        _short_metrics(row, short_rows, server_rows)
        clients = summary["results"]["clients"]
        bulk = clients["bulk"]["results"]
        if bulk["request_id"] != summary["config"]["plugin"]["bulk"]["request_id"]:
            reject(row, "bulk_request_id_mismatch")
        if (summary["results"]["start_monotonic"] != origin
                or bulk["start_monotonic"] != origin):
            reject(row, "common_origin_mismatch")
        _bulk_metrics(row, bulk, server_rows)
        bulk_rows = read_csv(client_dir / "bulk.csv")
        if len(bulk_rows) != 1 or bulk_rows[0].get("run_id") != summary["run_id"]:
            reject(row, "missing_duplicate_bulk_record")
        else:
            for key in ("body_bytes", "post_warmup_body_bytes", "total_received_bytes",
                        "elapsed_s", "http_status"):
                if number(bulk_rows[0][key]) != number(bulk[key]):
                    reject(row, "bulk_summary_stream_mismatch")
        if clients["bulk"]["status"] != "success":
            reject(row, "bulk_status:" + clients["bulk"]["status"])
        if clients["short"]["status"] != "success":
            reject(row, "short_status:" + clients["short"]["status"])
    except (OSError, ValueError, KeyError, TypeError, IndexError, csv.Error) as error:
        reject(row, "incomplete_artifacts:" + str(error))
    baseline = attempt["load"] == "heavy" and attempt["policy"] == "drop-tail"
    evidence = bottleneck_verifier(directory / "evidence", attempt["scenario"],
                                  attempt["policy"], require_saturation=baseline)
    row.update({key: evidence[key] for key in
                ("tx_mbps", "backlog_nonzero_count", "leaf_drop_delta")})
    row["bottleneck_verified"] = evidence["verified"] if baseline else None
    row["_evidence"] = evidence
    if not evidence["verified"]:
        for reason in evidence["reasons"]:
            reject(row, reason)
    if evidence.get("origin") != metadata.get("origin"):
        reject(row, "snapshot_origin_mismatch")
    return row


def evaluate_plan(plan, root):
    from .matrix import validate_plan
    validate_plan(plan)
    rows = [evaluate_attempt(attempt, root) for attempt in plan["attempts"]]
    by_id = {row["run_id"]: row for row in rows}
    for row in rows:
        if row["replaces"]:
            by_id[row["replaces"]]["replaced_by"] = row["run_id"]
            if by_id[row["replaces"]]["acceptance_status"] != "rejected":
                reject(row, "replacement_parent_not_rejected")
    for scenario in ("owned", "unowned"):
        baselines = [row for row in rows if row["scenario"] == scenario
                     and row["acceptance_status"] == "accepted"
                     and row["bottleneck_verified"] is True]
        reference = baselines[0] if baselines else None
        for row in rows:
            if row["scenario"] != scenario or row["acceptance_status"] == "pending":
                continue
            if reference is None:
                reject(row, "heavy_drop_tail_baseline_unverified")
            else:
                row["baseline_run_id"] = reference["run_id"]
                if (row.get("_environment") != reference.get("_environment")
                        or row.get("_server_url") != reference.get("_server_url")):
                    reject(row, "matched_configuration_mismatch")
    slots = set()
    for row in rows:
        if row["acceptance_status"] != "accepted":
            continue
        slot = tuple(row[key] for key in ("scenario", "load", "policy", "repetition"))
        if slot in slots:
            reject(row, "duplicate_accepted_repetition")
        slots.add(slot)
    return rows
