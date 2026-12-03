"""One attempt per row, and per-run rather than pooled-request aggregates."""

from collections import Counter
import csv
import json
from pathlib import Path
from statistics import median

from .evaluation import COLUMNS, METRICS, number


def write_table(path, rows, columns=COLUMNS):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: r"\N" if value is None else
                             json.dumps(value, sort_keys=True) if isinstance(value, (dict, list))
                             else value for key, value in row.items() if key in columns})
    temporary.replace(path)


def summarize(rows):
    cells = []
    for scenario, load in (("owned", "heavy"), ("owned", "light"), ("unowned", "heavy")):
        for policy in ("drop-tail", "codel"):
            attempts = [row for row in rows if (row["scenario"], row["load"], row["policy"])
                        == (scenario, load, policy)]
            accepted = [row for row in attempts if row["acceptance_status"] == "accepted"]
            rejected = [row for row in attempts if row["acceptance_status"] == "rejected"]
            pending = sum(row["acceptance_status"] == "pending" for row in attempts)
            reasons = Counter()
            for row in rejected:
                reasons.update(json.loads(row["reasons"]) if isinstance(row["reasons"], str)
                               else row["reasons"])
            repetitions = Counter(int(row["repetition"]) for row in accepted)
            complete = repetitions == Counter({1: 1, 2: 1, 3: 1})
            for metric in METRICS:
                samples = [dict(run_id=row["run_id"], repetition=int(row["repetition"]),
                                value=number(row[metric]) if row[metric] is not None else None)
                           for row in accepted]
                values = [sample["value"] for sample in samples if sample["value"] is not None]
                cells.append(dict(scenario=scenario, load=load, policy=policy, metric=metric,
                                  accepted_count=len(accepted), rejected_count=len(rejected),
                                  pending_count=pending, complete=complete, values=samples,
                                  nonnull_count=len(values), median=median(values) if values else None,
                                  minimum=min(values) if values else None,
                                  maximum=max(values) if values else None,
                                  rejection_reasons=dict(reasons)))
    return cells
