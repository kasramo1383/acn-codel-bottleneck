"""Read core-owned pair artifacts and retain every accepted or rejected attempt."""

import csv
import json
import math
from pathlib import Path
from statistics import median
from urllib.parse import parse_qs

from netbench.core.metrics import p95, p95_timeout_penalized
from .plan import CASES, LOSSES, POLICIES, REPETITIONS, VERSION
from .counters import baseline_measurements

METRICS = ("p95_success_ms", "p95_timeout_penalized_ms", "failure_rate",
           "post_warmup_goodput_mbps", "overall_goodput_mbps")


def read_json(path):
    def reject(value):
        raise ValueError(f"nonfinite JSON value: {value}")
    return json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=reject)


def write_json(path, value):
    with Path(path).open("x", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, allow_nan=False)
        handle.write("\n")


def _number(value):
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value))


def _version(value):
    if not isinstance(value, str):
        raise ValueError("missing schema version")
    parts = value.split(".")
    if len(parts) != 2 or not all(part.isascii() and part.isdecimal() for part in parts):
        raise ValueError("malformed schema version")
    if int(parts[0]) != 1:
        raise ValueError("unsupported schema major")


def validate_plan(plan):
    _version(plan.get("version"))
    if plan.get("format") != "netbench.dropeval.plan" or plan.get("repetitions") != 3:
        raise ValueError("expected a D5 drop-evaluation plan")
    seen, logs = set(), set()
    for run in plan["runs"]:
        if not run["run_id"] or run["run_id"] in seen:
            raise ValueError("duplicate or empty attempt ID")
        seen.add(run["run_id"])
        log = run.get("server_log")
        if not isinstance(log, str) or not log or str(Path(log).resolve()) in logs:
            raise ValueError("each attempt requires a unique server log path; regenerate old plans")
        logs.add(str(Path(log).resolve()))
        if ((run["case"], run["load"]) not in CASES
                or run["policy"] not in POLICIES or run["loss_percent"] not in LOSSES
                or type(run["repetition"]) is not int
                or run["repetition"] not in range(1, REPETITIONS + 1)):
            raise ValueError("condition outside the predeclared matrix")


def _records(summary, summary_path):
    streams = [stream for stream in summary["streams"] if stream["name"] == "short_requests"]
    if len(streams) != 1:
        raise ValueError("expected exactly one short_requests stream")
    path = (summary_path.parent / streams[0]["path"]).resolve()
    if not path.is_relative_to(summary_path.parent.resolve()):
        raise ValueError("unsafe stream path")
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        for key, value in row.items():
            if value is not None:
                row[key] = None if value == r"\N" else value.replace("\\\\", "\\")
        if row.get("run_id") != summary["run_id"] or row.get("plugin_name") != "pair":
            raise ValueError("CSV identity does not match pair summary")
        for key in ("schema_version", "plugin_output_schema_version"):
            _version(row.get(key))
    return rows

def _short_log_check(path, rows):
    try:
        with Path(path).open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            required = {"endpoint", "request_id", "query", "status", "content_length",
                        "sent_bytes", "outcome", "received_s", "finished_s"}
            if not required.issubset(reader.fieldnames or []):
                return "unavailable"
            logged = [row for row in reader if row.get("endpoint") == "/short"]
        expected = {row["request_id"]: row for row in rows}
        seen = set()
        for server in logged:
            identity = server["request_id"]
            if identity in seen or identity not in expected:
                return "ambiguous"
            seen.add(identity)
            client = expected[identity]
            if parse_qs(server["query"]) != {"id": [identity], "size": ["65536"]}:
                return "mismatch"
            started, finished = float(server["received_s"]), float(server["finished_s"])
            if not all(_number(value) for value in (started, finished)) or finished < started:
                return "mismatch"
            if (server["status"] != "200" or server["content_length"] != "65536"
                    or server["outcome"] not in ("complete", "client_gone")
                    or not 0 <= int(server["sent_bytes"]) <= 65536):
                return "mismatch"
            if client["status"] == "success" and (server["outcome"] != "complete"
                                                    or int(server["sent_bytes"]) != 65536):
                return "mismatch"
        if any(row["status"] == "success" and row["request_id"] not in seen for row in rows):
            return "missing"
        return "matched"
    except (OSError, ValueError, KeyError, TypeError, csv.Error):
        return "unavailable"


def evaluate(plan, run_id, summary_path, evidence, *, evidence_path=None):
    """Offline only. Missing evidence rejects acceptance, never invents measurements."""
    validate_plan(plan)
    _version(evidence.get("version"))
    if evidence.get("format") != "netbench.dropeval.evidence":
        raise ValueError("unsupported evidence format")
    matches = [run for run in plan["runs"] if run["run_id"] == run_id]
    if len(matches) != 1:
        raise ValueError("run ID is not in this plan")
    run = matches[0]
    summary_path = Path(summary_path)
    summary = read_json(summary_path)
    _version(summary.get("schema_version"))
    _version(summary["plugin"].get("output_schema_version"))
    if summary["plugin"]["name"] != "pair":
        raise ValueError("only core pair summaries are supported")
    reasons = []
    if summary.get("label") != run_id or evidence.get("run_id") != run_id:
        reasons.append("attempt_identity_mismatch")
    if summary.get("status") != "success":
        reasons.append("pair_" + summary.get("status", "missing_status"))
    configs = summary["config"]["plugin"]
    short_config, bulk_config = configs["short"], configs["bulk"]
    expected_short = dict(request_count=200, interval_s=0.5, start_delay_s=10.0,
                          request_timeout_ms=3000.0, fault_trial=False,
                          request_id_prefix=run_id + "-")
    expected_bulk = dict(load=run["load"], warmup_s=10.0, measurement_seconds=110.0,
                         duration_s=120.0, close_tolerance_s=1.0, request_id=run_id)
    if (any(short_config.get(key) != value for key, value in expected_short.items())
            or any(bulk_config.get(key) != value for key, value in expected_bulk.items())
            or short_config.get("server_url") != bulk_config.get("server_url")
            or short_config.get("server_url") != run["pair_argv"][5]
            or bulk_config.get("server_log") != run["server_log"]):
        reasons.append("configuration_mismatch")
    origin = summary["config"]["common"].get("start_monotonic")
    if (not _number(origin) or short_config.get("origin_s") != origin
            or bulk_config.get("start_monotonic") != origin):
        reasons.append("shared_origin_mismatch")
    rows = _records(summary, summary_path)
    ids = [row["request_id"] for row in rows]
    expected_ids = {f"{run_id}-s{index}": index for index in range(200)}
    if len(ids) != 200 or set(ids) != set(expected_ids):
        reasons.append("short_missing_or_duplicate_records")
    counts = dict(success_count=0, failure_count=0, cancelled_count=0,
                  never_started_count=max(0, 200 - len(set(ids))), late_start_count=0)
    successes, failure_reasons = [], {}
    for row in rows:
        status = row["status"]
        if row["request_id"] in expected_ids:
            index = expected_ids[row["request_id"]]
            scheduled = float(row["scheduled_s"])
            if not math.isfinite(scheduled) or scheduled != 10 + index * 0.5:
                reasons.append("short_schedule_mismatch")
        if status not in ("success", "failed", "cancelled"):
            raise ValueError("unknown short status")
        lateness = float(row["start_lateness_ms"])
        if not math.isfinite(lateness) or lateness < 0:
            raise ValueError("invalid short start lateness")
        if lateness > 100:
            counts["late_start_count"] += 1
        if status == "success":
            value = float(row["completion_ms"])
            if not math.isfinite(value) or not 0 <= value <= 3000:
                raise ValueError("invalid short completion")
            if int(row["body_bytes"]) != 65536 or int(row["http_status"]) != 200:
                reasons.append("short_success_payload_mismatch")
            successes.append(value)
            counts["success_count"] += 1
        elif status == "failed":
            counts["failure_count"] += 1
            reason = row["reason"]
            failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
        else:
            counts["cancelled_count"] += 1
    for key in ("cancelled_count", "never_started_count", "late_start_count"):
        if counts[key]:
            reasons.append("short_" + key)
    clients = summary["results"].get("clients", {})
    short_results = clients.get("short", {}).get("results", {})
    if any(short_results.get(key) != value for key, value in counts.items()):
        reasons.append("short_summary_mismatch")
    bulk = clients.get("bulk", {}).get("results", {})
    elapsed = bulk.get("elapsed_s")
    if not _number(elapsed) or not 119 <= elapsed <= 121:
        reasons.append("bulk_close_outside_119_121")
    if _number(elapsed) and elapsed < 110:
        reasons.append("bulk_ended_early")
    if bulk.get("http_status") != 200:
        reasons.append("bulk_http_not_200")
    if bulk.get("server_log_check") != "matched":
        reasons.append("bulk_server_log_not_matched")
    short_log_check = _short_log_check(run["server_log"], rows)
    if short_log_check != "matched":
        reasons.append("short_server_log_" + short_log_check)
    if bulk.get("connection_error") or bulk.get("reason"):
        reasons.append("bulk_connection_unhealthy")
    for name in ("short", "bulk"):
        if clients.get(name, {}).get("status") != "success":
            reasons.append(name + "_not_success")
    for field in ("reviewer", "d1_approval", "d2_approval"):
        if not evidence.get(field):
            reasons.append("missing_" + field)
    for field in ("configuration_matches", "shared_origin_verified", "evidence_complete",
                  "loss_stage_no_overflow", "activation_window_verified", "seed_verified"):
        if evidence.get(field) is not True:
            reasons.append("unverified_" + field)
    evidence_base = Path(evidence_path).resolve().parent if evidence_path else Path.cwd()

    def evidence_file(path):
        return evidence_base / path

    artifacts = evidence.get("artifacts") or []
    if not artifacts or any(not evidence_file(path).is_file() for path in artifacts):
        reasons.append("missing_evidence_artifacts")
    baseline = evidence.get("baseline", {})
    measurements = None
    try:
        measurements = baseline_measurements(baseline, evidence_file)
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        pass
    baseline_rate = measurements["link_mbps"] if measurements else None
    backlog = measurements["interior_backlog_bytes"] if measurements else []
    if (baseline.get("verified") is not True or not baseline.get("reference")
            or not evidence_file(baseline["reference"]).is_file()
            or baseline.get("case") != run["case"]
            or baseline.get("rate_plausible") is not True
            or baseline_rate is None or baseline_rate < 9
            or len(backlog) != 3 or not all(_number(value) and value >= 0 for value in backlog)
            or sum(value > 0 for value in backlog) < 2):
        reasons.append("clean_heavy_drop_tail_baseline_unverified")
    loss_limited = evidence.get("loss_limited") is True
    if loss_limited and (run["loss_percent"] == 0 or not evidence.get("loss_limited_reason")):
        reasons.append("unsupported_loss_limited_classification")
    deltas = {}
    for field in ("queue_drop_delta", "downstream_drop_delta", "netem_drop_delta",
                  "entering_packet_delta"):
        value = evidence.get(field)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError("counter deltas must be nonnegative integers or null")
        deltas[field] = value
    required_deltas = ["queue_drop_delta", "netem_drop_delta"]
    if run["case"] == "unowned":
        required_deltas.append("downstream_drop_delta")
    if any(deltas[field] is None for field in required_deltas):
        reasons.append("missing_drop_counter_deltas")
    if not evidence.get("counter_window"):
        reasons.append("missing_counter_window")
    dropped, entering = deltas["netem_drop_delta"], deltas["entering_packet_delta"]
    if dropped is not None and entering is not None and dropped > entering:
        reasons.append("inconsistent_loss_stage_counters")
    fraction = (dropped / entering if dropped is not None and entering and dropped <= entering
                else None)
    attempted = counts["success_count"] + counts["failure_count"]
    metrics = dict(p95_success_ms=p95(successes),
                   p95_timeout_penalized_ms=p95_timeout_penalized(
                       successes, counts["failure_count"], 3000),
                   failure_rate=counts["failure_count"] / attempted if attempted else None)
    for field in METRICS[3:]:
        value = bulk.get(field)
        if value is not None and (not _number(value) or value < 0):
            raise ValueError("invalid bulk goodput")
        metrics[field] = value if _number(elapsed) and elapsed >= 110 else None
        if metrics[field] is None:
            reasons.append("missing_" + field)
        byte_field = "post_warmup_body_bytes" if field.startswith("post") else "body_bytes"
        body_bytes = bulk.get(byte_field)
        denominator = 100 if field.startswith("post") else 110
        if (type(body_bytes) is not int or body_bytes < 0
                or (metrics[field] is not None and not math.isclose(
                    metrics[field], 8 * body_bytes / denominator / 1_000_000,
                    rel_tol=1e-9, abs_tol=1e-12))):
            reasons.append("bulk_byte_window_mismatch")
    warnings = list(summary.get("warnings", []))
    if _number(elapsed) and 110 <= elapsed < 119 and "bulk:early_eof" not in warnings:
        warnings.append("bulk:early_eof")
    return dict(
        format="netbench.dropeval.attempt", version=VERSION,
        campaign_id=plan["campaign_id"],
        **{key: run[key] for key in ("run_id", "pair_id", "sequence", "case", "load",
                                    "policy", "loss_percent", "repetition", "seed", "replaces")},
        core_run_id=summary["run_id"], accepted=not reasons,
        short_server_log_check=short_log_check, baseline_measurements=measurements,
        rejection_reasons=list(dict.fromkeys(reasons)), loss_limited=loss_limited,
        loss_limited_reason=evidence.get("loss_limited_reason"),
        **counts, attempted_count=attempted, failure_reasons=failure_reasons, **metrics,
        bulk_elapsed_s=elapsed, bulk_http_status=bulk.get("http_status"),
        bulk_body_bytes=bulk.get("body_bytes"),
        bulk_post_warmup_body_bytes=bulk.get("post_warmup_body_bytes"),
        bulk_total_received_bytes=bulk.get("total_received_bytes"),
        bulk_reason=bulk.get("reason"), pair_stop_reason=summary.get("stop_reason"),
        bulk_server_log_check=bulk.get("server_log_check"),
        warnings=warnings, **deltas,
        observed_loss_stage_fraction=fraction, counter_window=evidence.get("counter_window"),
        baseline_link_mbps=baseline_rate, summary_path=str(summary_path.resolve()),
        evidence_path=str(Path(evidence_path).resolve()) if evidence_path else None,
        artifacts=[str(evidence_file(path).resolve()) for path in artifacts],
        notes=evidence.get("notes", []),
    )


def summarize(plan, attempts):
    """Report all attempts, per-cell D5 variation and repetition-matched controls."""
    validate_plan(plan)
    runs = {run["run_id"]: run for run in plan["runs"]}
    seen, accepted = set(), {}
    rows = []
    for attempt in attempts:
        _version(attempt.get("version"))
        if (attempt.get("format") != "netbench.dropeval.attempt"
                or attempt.get("campaign_id") != plan["campaign_id"]):
            raise ValueError("attempt belongs to a different format or campaign")
        run_id = attempt["run_id"]
        if run_id in seen or run_id not in runs:
            raise ValueError("duplicate or unknown attempt")
        seen.add(run_id)
        run = runs[run_id]
        for field in ("case", "load", "policy", "loss_percent", "repetition", "seed", "pair_id"):
            if attempt[field] != run[field]:
                raise ValueError("attempt condition does not match plan")
        row = dict(attempt)
        if row["accepted"]:
            key = tuple(row[field] for field in ("case", "load", "policy", "loss_percent", "repetition"))
            if key in accepted:
                raise ValueError("multiple accepted attempts for the same repetition")
            accepted[key] = row
        rows.append(row)
    for row in rows:
        peer = accepted.get((row["case"], row["load"],
                             "codel" if row["policy"] == "drop-tail" else "drop-tail",
                             row["loss_percent"], row["repetition"]))
        row["matched_policy_run_id"] = peer["run_id"] if peer else None
        for metric in METRICS:
            row[metric + "_delta_vs_other_policy"] = (
                row[metric] - peer[metric] if row["accepted"] and peer
                and row[metric] is not None and peer[metric] is not None else None)
        control = accepted.get((row["case"], row["load"], row["policy"], 0, row["repetition"]))
        row["zero_control_run_id"] = control["run_id"] if control else None
        for metric in METRICS:
            value, reference = row[metric], control[metric] if control else None
            comparable = row["accepted"] and value is not None and reference is not None
            row[metric + "_delta_vs_zero"] = value - reference if comparable else None
            row[metric + "_pct_vs_zero"] = (
                100 * (value - reference) / reference if comparable and reference != 0 else None)
    cells = []
    for case, load in CASES:
        for loss in LOSSES:
            for policy in POLICIES:
                members = [row for row in rows if (row["case"], row["load"], row["policy"], row["loss_percent"])
                           == (case, load, policy, loss)]
                good = sorted((row for row in members if row["accepted"]), key=lambda row: row["repetition"])
                statistics = {}
                for metric in METRICS:
                    values = [row[metric] for row in good if row[metric] is not None]
                    statistics[metric] = dict(values=[row[metric] for row in good],
                                              median=median(values) if values else None,
                                              minimum=min(values) if values else None,
                                              maximum=max(values) if values else None)
                cells.append(dict(case=case, load=load, policy=policy, loss_percent=loss,
                                  accepted_count=len(good), required_count=3,
                                  complete=len(good) == 3, rejected_count=len(members) - len(good),
                                  rejected_attempts=[dict(run_id=row["run_id"], reasons=row["rejection_reasons"])
                                                     for row in members if not row["accepted"]],
                                  statistics=statistics))
    return dict(format="netbench.dropeval.results", version=VERSION,
                campaign_id=plan["campaign_id"], complete=all(cell["complete"] for cell in cells),
                missing_attempt_ids=sorted(set(runs) - seen),
                rows=sorted(rows, key=lambda row: row["sequence"]), cells=cells)


def write_table(path, rows):
    if not rows:
        raise ValueError("no attempts to tabulate")
    with Path(path).open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({key: r"\N" if value is None else
                             json.dumps(value, allow_nan=False) if isinstance(value, (dict, list, bool))
                             else str(value).replace("\\", "\\\\") for key, value in row.items()})
