"""The decided 18-run main matrix; fault trials deliberately live elsewhere."""

from uuid import uuid4


def _attempt(scenario, load, policy, repetition, pair_id, replaces=None):
    return dict(run_id=uuid4().hex, scenario=scenario, load=load, policy=policy,
                repetition=repetition, pair_id=pair_id, replaces=replaces)


def make_plan():
    attempts = []
    for scenario, load in (("owned", "heavy"), ("owned", "light"),
                           ("unowned", "heavy")):
        for repetition in range(1, 4):
            pair_id = f"{scenario}-{load}-{repetition}"
            policies = ("drop-tail", "codel") if repetition % 2 else ("codel", "drop-tail")
            attempts.extend(_attempt(scenario, load, policy, repetition, pair_id)
                            for policy in policies)
    return dict(schema_version="1.0", attempts=attempts)


def validate_plan(plan):
    ids = set()
    for attempt in plan["attempts"]:
        run_id = attempt["run_id"]
        if (not isinstance(run_id, str) or not run_id
                or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
                       for char in run_id) or run_id in ids):
            raise ValueError("unsafe or duplicate run ID")
        ids.add(run_id)
        if ((attempt["scenario"], attempt["load"]) not in
                (("owned", "heavy"), ("owned", "light"), ("unowned", "heavy"))
                or attempt["policy"] not in ("drop-tail", "codel")
                or attempt["repetition"] not in (1, 2, 3)):
            raise ValueError("not a D5 main-matrix cell")
    by_id = {attempt["run_id"]: attempt for attempt in plan["attempts"]}
    children = set()
    for attempt in plan["attempts"]:
        parent = attempt.get("replaces")
        if parent is None:
            continue
        if parent not in by_id or parent in children:
            raise ValueError("missing or multiply replaced attempt")
        children.add(parent)
        previous = by_id[parent]
        if any(attempt[key] != previous[key] for key in
               ("scenario", "load", "policy", "repetition", "pair_id")):
            raise ValueError("replacement must retain the same cell and pair")
        seen = {attempt["run_id"]}
        while parent is not None:
            if parent in seen:
                raise ValueError("replacement cycle")
            seen.add(parent)
            if parent not in by_id:
                raise ValueError("missing replacement ancestor")
            parent = by_id[parent].get("replaces")


def replacement(plan, run_id):
    validate_plan(plan)
    previous = next(attempt for attempt in plan["attempts"] if attempt["run_id"] == run_id)
    if any(attempt.get("replaces") == run_id for attempt in plan["attempts"]):
        raise ValueError("attempt already has a replacement")
    attempt = _attempt(*(previous[key] for key in
                         ("scenario", "load", "policy", "repetition", "pair_id")),
                       replaces=run_id)
    plan["attempts"].append(attempt)
    return attempt
