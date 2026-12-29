"""Explicit, serializable Phase 2 settings and matched campaign matrix."""

from dataclasses import asdict, dataclass
import math
import re
from uuid import uuid4

POLICIES = ("pfifo", "codel", "red")
MODES = ("noecn", "ecn")
ENDPOINTS = ("acn-server", "acn-client")
ROUTER = "acn-owned"
INTERFACE = "to-unowned"
HTB_BURST_BYTES = 1600
CHECKPOINTS = (10, 20, 60, 100, 110)


@dataclass(frozen=True)
class RedProfile:
    limit: int = 150000
    min: int = 15000
    max: int = 45000
    avpkt: int = 1000
    burst: int = 25
    probability: float = 0.1

    def validate(self):
        for name in ("limit", "min", "max", "avpkt", "burst"):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= 4294967295:
                raise ValueError(f"RED {name} must be an unsigned 32-bit positive integer")
        if not self.avpkt <= self.min < self.max < self.limit:
            raise ValueError("RED requires avpkt <= min < max < limit (bytes)")
        if (type(self.probability) not in (int, float)
                or not math.isfinite(self.probability) or not 0 < self.probability <= 1):
            raise ValueError("RED probability must be finite and in (0, 1]")
        if self.burst < self.min / self.avpkt + 1:
            raise ValueError("RED burst must exceed min / avpkt")


def leaf_options(policy, mode, red):
    red.validate()
    if policy not in POLICIES or mode not in MODES:
        raise ValueError("unknown queue policy or ECN mode")
    if policy == "pfifo":
        return ["pfifo", "limit", "100"]
    if policy == "codel":
        return ["codel", "limit", "100", "target", "5ms", "interval", "100ms", mode]
    options = ["red", "limit", str(red.limit), "min", str(red.min), "max", str(red.max),
               "avpkt", str(red.avpkt), "burst", str(red.burst),
               "probability", str(red.probability), "bandwidth", "10mbit"]
    return options + (["ecn"] if mode == "ecn" else [])


def shaping_commands(attempt, red):
    prefix = ["ip", "netns", "exec", ROUTER, "tc"]
    return [
        prefix + ["qdisc", "add", "dev", INTERFACE, "root", "handle", "1:",
                  "htb", "default", "1"],
        prefix + ["class", "add", "dev", INTERFACE, "parent", "1:", "classid", "1:1",
                  "htb", "rate", "10mbit", "ceil", "10mbit",
                  "burst", str(HTB_BURST_BYTES), "cburst", str(HTB_BURST_BYTES)],
        prefix + ["qdisc", "add", "dev", INTERFACE, "parent", "1:1", "handle", "10:",
                  *leaf_options(attempt["policy"], attempt["mode"], red)],
    ]


def make_plan(repetitions=3, red=None):
    red = red or RedProfile()
    red.validate()
    if type(repetitions) is not int or not 1 <= repetitions <= 100:
        raise ValueError("repetitions must be an integer in [1, 100]")
    attempts = []
    cells = [(policy, mode) for policy in POLICIES for mode in MODES]
    for load in ("heavy", "light"):
        for repetition in range(1, repetitions + 1):
            order = cells if repetition % 2 else list(reversed(cells))
            for policy, mode in order:
                attempts.append(dict(run_id=uuid4().hex, scenario="owned", load=load,
                                     policy=policy, mode=mode, repetition=repetition,
                                     pair_id=f"owned-{load}-{repetition}", replaces=None))
    return dict(schema_version="ecn-1", red=asdict(red), repetitions=repetitions,
                attempts=attempts)


def validate_plan(plan):
    if plan["schema_version"] != "ecn-1":
        raise ValueError("not a Phase 2 ECN plan")
    RedProfile(**plan["red"]).validate()
    repetitions = plan["repetitions"]
    if type(repetitions) is not int or not 1 <= repetitions <= 100:
        raise ValueError("invalid repetition count")
    ids, originals = {}, set()
    for attempt in plan["attempts"]:
        run_id = attempt["run_id"]
        if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", run_id) or run_id in ids:
            raise ValueError("unsafe or duplicate run ID")
        if (attempt["scenario"] != "owned" or attempt["load"] not in ("light", "heavy")
                or attempt["policy"] not in POLICIES or attempt["mode"] not in MODES
                or type(attempt["repetition"]) is not int
                or not 1 <= attempt["repetition"] <= repetitions
                or attempt["pair_id"] != f"owned-{attempt['load']}-{attempt['repetition']}"):
            raise ValueError("invalid Phase 2 cell")
        slot = tuple(attempt[key] for key in ("load", "policy", "mode", "repetition"))
        parent = attempt["replaces"]
        if parent is None:
            if slot in originals:
                raise ValueError("duplicate original slot")
            originals.add(slot)
        else:
            if parent not in ids or any(attempt[key] != ids[parent][key] for key in
                                       ("scenario", "load", "policy", "mode", "repetition", "pair_id")):
                raise ValueError("replacement must follow its parent and retain its cell")
            if any(previous["replaces"] == parent for previous in ids.values()):
                raise ValueError("attempt already replaced")
        ids[run_id] = attempt
    if len(originals) != 12 * repetitions:
        raise ValueError("missing original matrix slots")


def replace_attempt(plan, run_id):
    validate_plan(plan)
    previous = next((item for item in plan["attempts"] if item["run_id"] == run_id), None)
    if previous is None or any(item["replaces"] == run_id for item in plan["attempts"]):
        raise ValueError("unknown or already replaced attempt")
    new = dict(previous, run_id=uuid4().hex, replaces=run_id)
    plan["attempts"].append(new)
    return new
