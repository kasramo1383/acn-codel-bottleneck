"""Run the Phase 2 parallel-download campaign inside the routed Ubuntu lab.

sudo ~/venv/bin/python -m phase2.parallel.campaign --mode pilot --out results/parallel-pilot
sudo ~/venv/bin/python -m phase2.parallel.campaign --mode main --out results/parallel
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from .. import campaign as base
from .. import common
from ..campaign import netns, sh
from . import NEIGHBOR_SIZE, PART_SIZE, PARTS

STEADY = ("tcp1x1", "tcp8x1", "quic1x1", "quic1x8", "quic8x1")
RACE = ("quic1x8", "quic8x1")
SEED = 23122026
SOURCE = "10.77.3.2"
REPO = base.REPO


def ab_plan(seed, pilot=False):
    """Keep A/B layouts together across policies. No third client in any trial."""
    rng = random.Random(seed)
    cases = [("steady", "quic", 1, 1)]
    for n in (1, 2, 4, 8):
        cases.extend([("steady", "tcp", n, 1), ("steady", "quic", n, PARTS // n),
                      ("race", "quic", n, PARTS // n)])
    if pilot:
        cases = [("steady", "quic", 8, 1)]
    rows = []
    for block in range(1, 2 if pilot else 6):
        rng.shuffle(cases)
        for kind, proto, n, k in cases:
            layout = f"{proto}{n}x{k}"
            policies = base.QDISCS.copy()
            rng.shuffle(policies)
            for policy in policies:
                window = [3, 9] if pilot else [10, 60]
                rows.append(dict(slot=f"ab{block:02}-{kind}-{layout}-{policy}",
                                 kind=kind, layout=layout, policy=policy, protocol=proto,
                                 connections=n, streams=k, block=block, short=None,
                                 window=window if kind == "steady" else None,
                                 duration=11 if pilot else int(base.DURATION_S)))
    return rows


def plan(mode: str, seed: int = SEED) -> list[dict]:
    if mode in ("ab", "ab-pilot"):
        return ab_plan(seed, pilot=mode == "ab-pilot")
    rng = random.Random(seed)
    rows = []
    for block in range(1, 6):
        short_order = "tcp,quic" if block % 2 else "quic,tcp"
        if mode == "pilot":
            cases = [("steady", "tcp8x1"), ("steady", "quic8x1"), ("race", "quic1x8")]
        elif mode == "solo":
            cases = [("solo", x) for x in RACE]
        else:
            cases = [("steady", x) for x in STEADY] + [("race", x) for x in RACE]
        if mode != "pilot":
            rng.shuffle(cases)
        for kind, layout in cases:
            proto = "tcp" if layout.startswith("tcp") else "quic"
            n, m = map(int, layout.removeprefix(proto).split("x"))
            scheduled = dict(base.SHORT, transports=short_order)
            if mode == "pilot":
                scheduled.update(count=12, start=3.0)
            rows.append(dict(slot=f"b{block:02}-{kind}-{layout}", kind=kind, layout=layout,
                             protocol=proto, connections=n, streams=m, block=block,
                             duration=11 if mode == "pilot" else int(base.DURATION_S),
                             short=scheduled if kind == "steady" else None))
        if mode == "pilot":
            break
    return rows


def profile(policy="fq_codel"):
    """Confirm and save the exact profile independently of the measured result."""
    q = json.loads(sh(*netns("acn-owned", "tc", "-s", "-j", "qdisc", "show",
                             "dev", "to-unowned")))
    leaf = next(x for x in q if x["kind"] == policy and x.get("parent") == "1:10")
    root = next(x for x in q if x["kind"] == "htb")
    classes = sh(*netns("acn-owned", "tc", "class", "show", "dev", "to-unowned"))
    delay = sh(*netns("acn-unowned", "tc", "qdisc", "show"))
    route = json.loads(sh("ip", "-n", "acn-client", "-j", "route", "get", common.SERVER_IP))[0]
    endpoints = {ns: sh(*netns(ns, "sysctl", "-n", "net.ipv4.tcp_congestion_control",
                               "net.ipv4.tcp_ecn", "net.ipv4.tcp_no_metrics_save")).split()
                 for ns in ("acn-server", "acn-client")}
    if not (root["options"]["default"] == "0x10" and leaf["options"]["limit"] == 100
            and leaf["bytes"] == leaf["drops"] == leaf["backlog"] == 0
            and not leaf["options"].get("ecn") and "rate 10Mbit ceil 10Mbit" in classes
            and delay.count("delay 20ms") == 2 and route["prefsrc"] == SOURCE
            and all(v == ["cubic", "0", "1"] for v in endpoints.values())):
        raise RuntimeError(f"Unexpected link configuration {q} {classes} {delay} {route} {endpoints}")
    return dict(qdisc=q, classes=classes, delay=delay, route=route, endpoints=endpoints)


def manifest(mode, seed):
    paths = [*sorted((REPO / "phase2").glob("*.py")),
             *(REPO / "phase2/parallel" / f for f in
               ("__init__.py", "campaign.py", "client.py", "server.py")),
             REPO / "scripts/phase2-net.sh", REPO / "scripts/topology.sh"]
    return dict(mode=mode, seed=seed, files={str(f.relative_to(REPO)):
                hashlib.sha256(f.read_bytes()).hexdigest() for f in paths},
                kernel=platform.release(), python=platform.python_version(),
                packages={p: version(p) for p in ("aioquic", "cryptography", "pylsqpack")},
                bytes_per_part=PART_SIZE, parts=PARTS, neighbor_bytes=NEIGHBOR_SIZE,
                runs=plan(mode, seed))


def stamp():
    return datetime.now(timezone.utc).isoformat()


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=8)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def counters():
    return {ns: base.kernel_counters(ns) for ns in ("acn-server", "acn-client")}


def attempt(row, directory, cert, key):
    directory.mkdir(parents=True, exist_ok=False)
    m = dict(row, started=stamp(), run_id=directory.name, profile=None)
    policy = row.get("policy", "fq_codel")
    subprocess.run(["bash", str(REPO / "scripts/phase2-net.sh"), "qdisc", policy],
                   check=True, env=dict(os.environ, ECN="0", RATE="10mbit", LIMIT="100"))
    m["profile"] = profile(policy)
    before = counters()
    processes = {}
    with ExitStack() as stack:
        def spawn(name, ns, module, *args):
            log = stack.enter_context((directory / f"{name}.err").open("w"))
            p = subprocess.Popen(netns(ns, sys.executable, "-m", module, *map(str, args)),
                                 cwd=REPO, stdout=subprocess.PIPE, stderr=log, text=True)
            stack.callback(stop, p)
            processes[name] = p
            return p

        servers = []
        for proto in ("tcp", "quic"):
            module = "phase2.server" if proto == "tcp" else "phase2.parallel.server"
            opts = ["--transport", "tcp"] if proto == "tcp" else (
                ["--files"] if row["kind"] != "steady" else [])
            p = spawn("server-" + proto, "acn-server", module, "--cert", cert, "--key", key,
                      "--log", directory / f"server-{proto}.jsonl", *opts)
            if not p.stdout.readline().startswith("ready"):
                raise RuntimeError(f"{proto} server failed to start, see {directory}")
            servers.append(p)

        origin = m["origin"] = time.monotonic() + 2.5
        sampler = base.Sampler(origin, directory / "qdisc-samples.jsonl")
        sampler.start()
        stack.callback(sampler.join, 3)
        stack.callback(sampler.stop.set)
        clients = {}
        for u in (("A",) if row["kind"] == "solo" else ("A", "B")):
            n, k = (row["connections"], row["streams"]) if u == "A" else (1, 1)
            clients[u] = spawn(u, "acn-client", "phase2.parallel.client",
                               "--ca", cert, "--user", u, "--origin", origin, "--source", SOURCE,
                               "--protocol", row["protocol"] if u == "A" else "tcp",
                               "--kind", row["kind"], "--connections", n, "--requests", n*k,
                               "--duration", row["duration"], "--out", directory / f"{u}.json")
        if row["short"]:
            clients["C"] = spawn("C", "acn-client", "phase2.client", "short",
                                 "--origin", origin, "--ca", cert, "--out", directory / "short.jsonl",
                                 *(f"--{k}={v}" for k, v in row["short"].items()))
        deadline = origin + row["duration"] + 110
        m["exits"] = {u: p.wait(timeout=max(1, deadline - time.monotonic()))
                      for u, p in clients.items()}
        time.sleep(1.0)  # let the server observe client close
        sampler.stop.set()
        sampler.join(3)
        m["cpu_server_s"] = {t: base.proc_cpu_s(p.pid) for t, p in zip(("tcp", "quic"), servers)}
        m["servers_running"] = all(p.poll() is None for p in servers)
        for p in servers:
            stop(p)
        m["server_exits"] = [p.returncode for p in servers]
    after = counters()
    m["kernel"] = {ns: {k: v - before[ns].get(k, 0) for k, v in values.items()
                        if v != before[ns].get(k, 0)} for ns, values in after.items()}
    m["tc_final"] = sh(*netns("acn-owned", "tc", "-s", "qdisc", "show", "dev", "to-unowned"))
    m["finished"] = stamp()
    (directory / "run.json").write_text(json.dumps(m, indent=2))
    return m


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("pilot", "main", "solo", "ab-pilot", "ab"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--retry", action="append", default=[], metavar="SLOT",
                        help="rerun only the specified slot, retaining all prior attempts")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Use sudo inside the Linux lab")
    root = args.out.resolve()
    root.mkdir(exist_ok=True, parents=True)
    path = root / "plan.json"
    frozen = manifest(args.mode, args.seed)
    if path.exists() and json.loads(path.read_text()) != frozen:
        parser.error("Different settings or source files. Choose a new output directory.")
    if not path.exists():
        path.write_text(json.dumps(frozen, indent=2))
    if set(args.retry) - {r["slot"] for r in frozen["runs"]}:
        parser.error("Unknown retry slot")
    runs = root / "runs"
    with tempfile.TemporaryDirectory() as temp:
        cert, key = base.ensure_cert(Path(temp))
        for i, row in enumerate(frozen["runs"], 1):
            slot = row["slot"]
            if args.retry and slot not in args.retry:
                continue
            existing = sorted(runs.glob(f"{slot}-try*"))
            if not args.retry and any((p / "run.json").exists() for p in existing):
                continue
            directory = runs / f"{slot}-try{len(existing)+1:02}"
            print(stamp(), i, "/", len(frozen["runs"]), directory.name, flush=True)
            m = attempt(row, directory, cert, key)
            if any(m["exits"].values()) or not m["servers_running"] or any(m["server_exits"]):
                raise RuntimeError(f"Inspect process errors in {directory}")
    print(stamp(), "Campaign complete", flush=True)


if __name__ == "__main__":
    main()
