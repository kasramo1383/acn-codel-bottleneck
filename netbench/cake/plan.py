"""Draft matrix and printable router commands, never privileged execution."""

from decimal import Decimal
from uuid import uuid4

RATES = (8, 9, 9.5)
REPETITIONS = 3
TARGETS = (("acn-owned", "to-unowned"), ("acn-unowned", "to-client"))
CELL_KEYS = ("scenario", "load", "policy", "cake_mbps", "repetition", "pair_id")


def rate_bits(rate):
    """Convert planned Mbit/s exactly. tc stores CAKE bandwidth in whole bytes/s."""
    if type(rate) not in (int, float) or not 0 < rate < 10:
        raise ValueError("CAKE rate must be finite and strictly below 10 Mbit/s")
    bits = Decimal(str(rate)) * 1_000_000
    if bits % 8:
        raise ValueError("CAKE rate must represent a whole number of bytes/s (steps of 0.000008 Mbit/s)")
    return int(bits)


def validate_rates(rates):
    if len(rates) < 2 or len({rate_bits(rate) for rate in rates}) != len(rates):
        raise ValueError("choose at least two distinct finite rates strictly below 10 Mbit/s")


def configuration_commands(attempt):
    """Reset both dedicated lab egresses, then apply one complete configuration."""
    scenario, policy = attempt["scenario"], attempt["policy"]
    rate = attempt.get("cake_mbps")
    if scenario not in ("owned", "unowned") or policy not in ("drop-tail", "codel", "cake"):
        raise ValueError("unknown CAKE experiment condition")
    if policy == "cake":
        bits = rate_bits(rate)
    elif rate is not None:
        raise ValueError("controls must not have a CAKE rate")
    commands = [f"ip netns exec {namespace} tc qdisc replace dev {interface} "
                "root handle 99: pfifo limit 100" for namespace, interface in TARGETS]
    if scenario == "unowned" or policy != "cake":
        namespace, interface = TARGETS[scenario == "unowned"]
        prefix = f"ip netns exec {namespace} tc "
        leaf = "codel limit 100 noecn" if scenario == "owned" and policy == "codel" else "pfifo limit 100"
        commands.extend([
            prefix + f"qdisc replace dev {interface} root handle 1: htb default 1",
            prefix + f"class replace dev {interface} parent 1: classid 1:1 "
            "htb rate 10mbit ceil 10mbit",
            prefix + f"qdisc replace dev {interface} parent 1:1 handle 10: {leaf}",
        ])
    prefix = "ip netns exec acn-owned tc qdisc replace dev to-unowned root handle 10: "
    if policy == "cake":
        # Keep readable Mbit units when tc's floating-point conversion is exact.
        bandwidth = f"{rate:.7g}mbit" if rate * 1_000_000 == bits else f"{bits}bit"
        commands.append(prefix + f"cake bandwidth {bandwidth} besteffort flows nonat "
                        "nowash no-ack-filter split-gso rtt 100ms raw")
    elif scenario == "unowned":
        leaf = "codel limit 100 noecn" if policy == "codel" else "pfifo limit 100"
        commands.append(prefix + leaf)
    return commands


def build_plan(rates=RATES):
    rates = tuple(rates)
    validate_rates(rates)
    attempts = []
    conditions = [("drop-tail", None), ("codel", None), *[("cake", rate) for rate in rates]]
    for scenario in ("unowned", "owned"):
        for repetition in range(1, REPETITIONS + 1):
            order = conditions if repetition % 2 else list(reversed(conditions))
            for policy, rate in order:
                attempts.append(dict(run_id="cake-" + uuid4().hex, scenario=scenario,
                                     load="heavy", policy=policy, cake_mbps=rate,
                                     repetition=repetition, pair_id=f"{scenario}-heavy-{repetition}",
                                     replaces=None))
    return dict(format="netbench.cake.plan", version="1.0", status="draft",
                approvals_needed={"D1": "Kasra", "D5": "Amirreza"},
                rates_mbps=list(rates), repetitions=REPETITIONS, attempts=attempts)


def validate_plan(plan):
    if (plan.get("format") != "netbench.cake.plan" or plan.get("version") != "1.0"
            or plan.get("status") != "draft" or plan.get("repetitions") != REPETITIONS):
        raise ValueError("expected a draft Phase 2 CAKE plan")
    validate_rates(plan["rates_mbps"])
    ids, cells = set(), set()
    for attempt in plan["attempts"]:
        run_id = attempt["run_id"]
        if (not isinstance(run_id, str) or not run_id or run_id in ids
                or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
                       for char in run_id)):
            raise ValueError("unsafe or duplicate attempt ID")
        ids.add(run_id)
        configuration_commands(attempt)
        if (attempt["load"] != "heavy" or type(attempt["repetition"]) is not int
                or attempt["repetition"] not in range(1, REPETITIONS + 1)
                or attempt["pair_id"] != f"{attempt['scenario']}-heavy-{attempt['repetition']}"
                or (attempt["policy"] == "cake" and attempt["cake_mbps"] not in plan["rates_mbps"])):
            raise ValueError("condition outside the draft matrix")
        cell = tuple(attempt[key] for key in ("scenario", "policy", "cake_mbps", "repetition"))
        if attempt.get("replaces") is None:
            if cell in cells:
                raise ValueError("duplicate original matrix cell")
            cells.add(cell)
    if len(cells) != 2 * REPETITIONS * (2 + len(plan["rates_mbps"])):
        raise ValueError("incomplete draft matrix")
    by_id = {attempt["run_id"]: attempt for attempt in plan["attempts"]}
    children = set()
    for attempt in plan["attempts"]:
        parent = attempt.get("replaces")
        if parent is None:
            continue
        if parent not in by_id or parent in children:
            raise ValueError("missing or multiply replaced attempt")
        children.add(parent)
        if any(attempt[key] != by_id[parent][key] for key in CELL_KEYS):
            raise ValueError("replacement must retain the same condition and pair")
        seen = {attempt["run_id"]}
        while parent is not None:
            if parent in seen:
                raise ValueError("replacement cycle")
            if parent not in by_id:
                raise ValueError("missing replacement ancestor")
            seen.add(parent)
            parent = by_id[parent].get("replaces")

def replacement(plan, run_id):
    """Append a fresh attempt in the same slot without removing prior evidence."""
    validate_plan(plan)
    previous = next((attempt for attempt in plan["attempts"] if attempt["run_id"] == run_id), None)
    if previous is None:
        raise ValueError("unknown attempt ID")
    if any(attempt.get("replaces") == run_id for attempt in plan["attempts"]):
        raise ValueError("attempt already has a replacement")
    attempt = dict(previous, run_id="cake-" + uuid4().hex, replaces=run_id)
    plan["attempts"].append(attempt)
    return attempt
