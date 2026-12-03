"""Predeclared matrix and printable commands; never execute network commands."""

import shlex
from pathlib import Path
from uuid import uuid4

VERSION = "1.0"
CASES = (("owned", "light"), ("owned", "heavy"), ("unowned", "heavy"))
LOSSES = (0, 0.1, 1)
POLICIES = ("drop-tail", "codel")
REPETITIONS = 3

def pair_command(argv):
    return ('ip netns exec acn-client ' + shlex.join(argv[:-1])
            + ' "${START:?set START to a future time.monotonic() origin}"')


def netem_commands(loss_percent, *, seed, limit_packets):
    """Return shell text only, with teardown of our dedicated receiver IFB.

    A fresh IFB and ingress hook must be available. Using add rather than replace
    makes collisions fail rather than overwrite existing configuration.
    """
    if isinstance(loss_percent, bool) or loss_percent not in LOSSES:
        raise ValueError("loss_percent must be one of the proposed 0, 0.1, 1")
    if seed is not None and (type(seed) is not int or not 0 <= seed <= 4294967295):
        raise ValueError("seed must be uint32 or None (unsupported)")
    if type(limit_packets) is not int or limit_packets <= 0:
        raise ValueError("explicit positive loss-stage limit required for Kasra's review")
    prefix = "ip netns exec acn-client "
    netem = (prefix + "tc qdisc add dev ifb-drop root handle 10: netem "
             f"limit {limit_packets} loss random {loss_percent:g}%")
    if seed is not None:
        netem += f" seed {seed}"
    return {
        "apply": [
            "modprobe ifb",
            "ip -n acn-client link add ifb-drop type ifb",
            "ip -n acn-client link set ifb-drop up",
            netem,
            prefix + "tc qdisc add dev to-unowned handle ffff: ingress",
            prefix + "tc filter add dev to-unowned parent ffff: protocol ip "
            "pref 49152 u32 match u32 0 0 action mirred egress redirect dev ifb-drop",
        ],
        "remove": [
            prefix + "tc filter del dev to-unowned parent ffff: protocol ip pref 49152",
            prefix + "tc qdisc del dev to-unowned handle ffff: ingress",
            prefix + "tc qdisc del dev ifb-drop root",
            "ip -n acn-client link del ifb-drop",
        ],
    }


def build_plan(*, server_url, results_dir, server_log, limit_packets,
               seed_supported=True):
    """Build 54 fresh attempt IDs, paired seeds and alternating policy order."""
    from netbench.clients.short import ShortConfig, validate

    validate(ShortConfig(server_url=server_url))
    campaign_id = "drop-" + uuid4().hex
    runs = []
    for repetition in range(1, REPETITIONS + 1):
        seed = 1000 + repetition if seed_supported else None
        policies = POLICIES if repetition % 2 else tuple(reversed(POLICIES))
        for case, load in CASES:
            for loss in LOSSES:
                pair_id = f"{campaign_id}-{case}-{load}-r{repetition}-loss{loss:g}"
                for policy in policies:
                    run_id = pair_id + "-" + policy + "-" + uuid4().hex
                    log = Path(server_log)
                    log = str(log.with_name(log.stem + "." + run_id + log.suffix))
                    command = [
                        "python3", "-m", "netbench", "pair",
                        "--server-url", server_url, "--load", load,
                        "--request-id", run_id, "--label", run_id,
                        "--results-dir", str(results_dir) + "/" + run_id,
                        "--server-log", log, "--request-id-prefix", run_id + "-",
                        "--start-at", "$START",
                    ]
                    runs.append(dict(
                        run_id=run_id, pair_id=pair_id, sequence=len(runs) + 1,
                        case=case, load=load, policy=policy, loss_percent=loss,
                        repetition=repetition, seed=seed, replaces=None,
                        netem=netem_commands(loss, seed=seed, limit_packets=limit_packets),
                        server_log=log, pair_argv=command, pair_command=pair_command(command),
                    ))
    return dict(format="netbench.dropeval.plan", version=VERSION,
                campaign_id=campaign_id, dry_run=True,
                loss_settings_status="proposed_pending_Nima_D2",
                placement_status="pending_Kasra_D1",
                limit_packets=limit_packets, seed_supported=seed_supported,
                repetitions=REPETITIONS, runs=runs)


def evidence_template():
    """Client success alone is not D5 acceptance: require explicit human review."""
    return dict(
        format="netbench.dropeval.evidence", version=VERSION,
        run_id=None, reviewer=None, d1_approval=None, d2_approval=None,
        configuration_matches=False, shared_origin_verified=False,
        evidence_complete=False, loss_stage_no_overflow=False,
        activation_window_verified=False, seed_verified=False,
        baseline=dict(verified=False, reference=None, case=None,
                      snapshots={str(second): None for second in (10, 20, 60, 100, 110)},
                      rate_plausible=False),
        artifacts=[], loss_limited=False, loss_limited_reason=None,
        counter_window=None, queue_drop_delta=None,
        downstream_drop_delta=None, netem_drop_delta=None,
        entering_packet_delta=None, notes=[],
    )


def retry_plan(plan, run_id):
    """Append a replacement without mutating or losing any original attempt."""
    from copy import deepcopy
    from .evaluation import validate_plan

    validate_plan(plan)
    matches = [run for run in plan["runs"] if run["run_id"] == run_id]
    if len(matches) != 1:
        raise ValueError("retry ID is not in this plan")
    result = deepcopy(plan)
    run = deepcopy(matches[0])
    new_id = run_id.split("-retry-")[0] + "-retry-" + uuid4().hex
    old_results = run["pair_argv"][run["pair_argv"].index("--results-dir") + 1]
    old_log = run["server_log"]
    run.update(run_id=new_id, replaces=run_id, sequence=len(result["runs"]) + 1)
    run["server_log"] = old_log.replace(run_id, new_id)
    run["pair_argv"] = [new_id if value == run_id else
                        new_id + "-" if value == run_id + "-" else
                        run["server_log"] if value == old_log else
                        old_results.rsplit("/", 1)[0] + "/" + new_id if value == old_results
                        else value for value in run["pair_argv"]]
    run["pair_command"] = pair_command(run["pair_argv"])
    result["runs"].append(run)
    return result
