"""Reuse D3/D4 artifact checks; add Phase 2 configuration and baseline gates."""

import json
from pathlib import Path
from statistics import median

from netbench.experiments.evaluation import METRICS, evaluate_attempt, reject
from .evidence import verify_evidence
from .plan import validate_plan


def evaluate_plan(plan, root):
    validate_plan(plan)
    children = {attempt["replaces"]: attempt["run_id"] for attempt in plan["attempts"]
                if attempt.get("replaces") is not None}
    rows = []
    for attempt in plan["attempts"]:
        def verify(directory, scenario, policy, *, require_saturation):
            return verify_evidence(directory, attempt)

        row = evaluate_attempt(attempt, root, bottleneck_verifier=verify)
        row.update(cake_mbps=attempt["cake_mbps"], relocation_verified=False,
                   replaced_by=children.get(attempt["run_id"]))
        evidence = row.get("_evidence", {})
        row["router_evidence"] = evidence.get("routers", {})
        row["evidence_verified"] = evidence.get("verified", False)
        if row["acceptance_status"] != "pending":
            try:
                metadata = json.loads((Path(root) / attempt["run_id"] / "attempt.json").read_text())
                if not isinstance(metadata, dict):
                    raise ValueError("attempt metadata must be an object")
                if metadata.get("cake_mbps") != attempt["cake_mbps"]:
                    reject(row, "attempt_rate_mismatch")
                if metadata.get("replaces") != attempt.get("replaces"):
                    reject(row, "attempt_replacement_mismatch")
                approvals = metadata.get("phase2_approvals", {})
                if (not isinstance(approvals, dict)
                        or not all(isinstance(approvals.get(key), str) and approvals[key].strip()
                                   for key in ("D1_Kasra", "D5_Amirreza"))):
                    reject(row, "missing_phase2_approvals")
            except (OSError, ValueError, TypeError) as error:
                reject(row, "incomplete_phase2_metadata:" + str(error))
        rows.append(row)
    baselines = {(row["scenario"], row["repetition"]): row for row in rows
                 if row["policy"] == "drop-tail" and row["acceptance_status"] == "accepted"
                 and row["replaced_by"] is None}
    for row in rows:
        if (row["acceptance_status"] != "accepted" or row["policy"] == "drop-tail"
                or row["replaced_by"] is not None):
            continue
        baseline = baselines.get((row["scenario"], row["repetition"]))
        if baseline is None:
            reject(row, "matched_heavy_drop_tail_baseline_unverified")
            continue
        row["baseline_run_id"] = baseline["run_id"]
        if (row.get("_environment") != baseline.get("_environment")
                or row.get("_server_url") != baseline.get("_server_url")):
            reject(row, "matched_configuration_mismatch")
            continue
        row["relocation_verified"] = row["_evidence"]["relocation_candidate"]
    return rows


def summarize(plan, rows):
    cells = []
    for scenario in ("unowned", "owned"):
        for policy, rate in [("drop-tail", None), ("codel", None),
                             *[("cake", rate) for rate in plan["rates_mbps"]]]:
            attempts = [row for row in rows if (row["scenario"], row["policy"], row["cake_mbps"])
                        == (scenario, policy, rate)]
            active = [row for row in attempts if row["replaced_by"] is None]
            accepted = [row for row in active if row["acceptance_status"] == "accepted"]
            cell = dict(scenario=scenario, policy=policy, cake_mbps=rate,
                        accepted=len(accepted), rejected=sum(row["acceptance_status"] == "rejected"
                                                            for row in attempts),
                        pending=sum(row["acceptance_status"] == "pending" for row in active),
                        superseded=len(attempts) - len(active),
                        complete={row["repetition"] for row in accepted}
                        == set(range(1, plan["repetitions"] + 1)), metrics={})
            for metric in METRICS:
                values = [row[metric] for row in accepted if row[metric] is not None]
                cell["metrics"][metric] = dict(values=values, median=median(values) if values else None,
                                              min=min(values) if values else None,
                                              max=max(values) if values else None)
            cells.append(cell)
    return dict(format="netbench.cake.report", version="1.0", settings_status=plan["status"],
                complete=all(cell["complete"] for cell in cells), cells=cells, attempts=rows)
