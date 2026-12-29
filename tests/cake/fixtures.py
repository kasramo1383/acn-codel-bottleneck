import json

from netbench.cake.plan import TARGETS
from netbench.experiments.snapshot import CHECKPOINTS, OWNED, UNOWNED
from tests.experiments.fixtures import completed, router_text


def find_attempt(plan, scenario="unowned", policy="cake", rate=9, repetition=1):
    return next(row for row in plan["attempts"]
                if row["scenario"] == scenario and row["policy"] == policy
                and row["repetition"] == repetition
                and (policy != "cake" or row["cake_mbps"] == rate))


def router_output(checkpoint, target, attempt, *, downstream_busy=False):
    cake = target == OWNED and attempt["policy"] == "cake"
    shaped = ((target == UNOWNED and attempt["scenario"] == "unowned")
              or (target == OWNED and attempt["scenario"] == "owned" and not cake))
    policy = attempt["policy"] if target == OWNED and not cake else "drop-tail"
    busy = cake or (shaped and attempt["policy"] != "cake") or downstream_busy
    rate = (attempt["cake_mbps"] if attempt["policy"] == "cake" else 10) * 0.97
    text = router_text(checkpoint, target, policy, shaped, rate=rate,
                       backlog=100 if busy else 0, drops=checkpoint if busy else 0)
    if cake:
        text = text.replace("qdisc pfifo 10: root refcnt 2 limit 100p",
                            f"qdisc cake 10: root refcnt 2 bandwidth {attempt['cake_mbps']:g}Mbit "
                            "besteffort flows nonat nowash no-ack-filter split-gso rtt 100ms raw overhead 0")
    return text


def make_evidence(directory, attempt, *, downstream_busy=False):
    directory.mkdir(parents=True, exist_ok=True)
    records = []
    for checkpoint in CHECKPOINTS:
        for target in TARGETS:
            stem = f"{checkpoint}-{target[0]}"
            (directory / (stem + ".txt")).write_text(router_output(
                checkpoint, target, attempt, downstream_busy=downstream_busy and target == UNOWNED))
            (directory / (stem + ".err")).write_text("")
            records.append(dict(checkpoint=checkpoint, namespace=target[0], interface=target[1],
                                started_s=checkpoint, finished_s=checkpoint + 0.02,
                                returncode=0, stdout=stem + ".txt", stderr=stem + ".err"))
    (directory / "snapshots.json").write_text(json.dumps(dict(origin=1000, records=records)))


def make_completed(root, attempt):
    completed(root, attempt)
    directory = root / attempt["run_id"]
    make_evidence(directory / "evidence", attempt)
    path = directory / "attempt.json"
    metadata = json.loads(path.read_text())
    metadata["phase2_approvals"] = dict(D1_Kasra="review-D1", D5_Amirreza="review-D5")
    path.write_text(json.dumps(metadata))
    return directory
