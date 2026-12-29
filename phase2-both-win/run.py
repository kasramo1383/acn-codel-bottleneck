"""Run the "can both people win?" test inside the Linux lab (root).

python phase2-both-win/run.py --rounds 1 --out phase2-both-win/results/trial

A downloads 32 MiB over QUIC and B downloads 2 MiB over TCP, starting together.
Only the router rule and A's number of connections change.
"""
import argparse
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))
from phase2 import campaign as base  # noqa: E402
from phase2.campaign import netns, sh  # noqa: E402
from phase2.parallel.campaign import counters, stamp, stop  # noqa: E402

RULES = ("connection", "person", "background")
SOURCE = {"A": "10.77.3.2", "B": "10.77.4.2"}
SEED = 24122026
DURATION = 30  # seconds, for the "steady" share runs only


def plan(rounds, race8=False):
    rng = random.Random(SEED)
    rows = []
    for r in range(1, rounds + 1):
        cases = [("race", n, rule) for n in (1, 8) for rule in RULES]
        cases += [("steady", 8, rule) for rule in RULES]
        if race8:  # the main comparison only: A with 8 connections, fixed file sizes
            cases = [("race", 8, rule) for rule in RULES]
        rng.shuffle(cases)
        rows += [dict(id=f"r{r:02}-{kind}-{n}conn-{rule}", round=r, kind=kind,
                      connections=n, rule=rule) for kind, n, rule in cases]
    return rows


def tc(*args):
    return sh(*netns("acn-owned", "tc", *args, "dev", "to-unowned"))


def attempt(row, d, cert, key):
    d.mkdir(parents=True)
    sh("bash", str(HERE / "router.sh"), "rule", row["rule"])
    m = dict(row, started=stamp(), classes=tc("class", "show"),
             qdisc=tc("qdisc", "show"),
             filters=tc("filter", "show") + sh(*netns(
                 "acn-owned", "tc", "filter", "show", "dev", "to-unowned", "parent", "10:")))
    before = counters()
    with ExitStack() as stack:
        def spawn(name, ns, *args):
            log = stack.enter_context((d / f"{name}.err").open("w"))
            p = subprocess.Popen(netns(ns, sys.executable, *map(str, args)), cwd=REPO,
                                 stdout=subprocess.PIPE, stderr=log, text=True)
            stack.callback(stop, p)
            return p

        tls = ("--cert", cert, "--key", key)
        servers = [
            spawn("server-tcp", "acn-server", "-m", "phase2.server", "--transport", "tcp", *tls,
                  "--log", d / "server-tcp.jsonl"),
            spawn("server-quic", "acn-server", HERE / "labelled_server.py", *tls,
                  "--log", d / "server-quic.jsonl", *(["--files"] if row["kind"] == "race" else []))]
        for p in servers:
            if not p.stdout.readline().startswith("ready"):
                raise RuntimeError(f"server failed to start, see {d}")
        origin = m["origin"] = time.monotonic() + 2.5
        sampler = base.Sampler(origin, d / "qdisc-samples.jsonl")
        sampler.start()
        stack.callback(sampler.join, 3)
        stack.callback(sampler.stop.set)
        clients = {}
        for user, proto, n, requests in (("A", "quic", row["connections"], 8), ("B", "tcp", 1, 1)):
            clients[user] = spawn(user, "acn-client", "-m", "phase2.parallel.client",
                                  "--ca", cert, "--user", user, "--origin", origin,
                                  "--source", SOURCE[user], "--protocol", proto,
                                  "--kind", row["kind"], "--connections", n, "--requests", requests,
                                  "--duration", DURATION, "--out", d / f"{user}.json")
        # Which queues are really in use while both people download?
        time.sleep(max(0, origin + 1.2 - time.monotonic()))
        m["classes_at_1s"] = tc("-s", "class", "show")
        deadline = origin + 60  # a normal run ends within 35 s
        m["exits"] = {u: p.wait(timeout=max(1, deadline - time.monotonic()))
                      for u, p in clients.items()}
        time.sleep(1)
        sampler.stop.set()
        sampler.join(3)
        m["servers_running"] = all(p.poll() is None for p in servers)
        for p in servers:
            stop(p)
        m["server_exits"] = [p.returncode for p in servers]
    after = counters()
    m["kernel"] = {ns: {k: v - before[ns].get(k, 0) for k, v in vals.items()
                        if v != before[ns].get(k, 0)} for ns, vals in after.items()}
    m["classes_final"] = tc("-s", "class", "show")
    m["finished"] = stamp()
    (d / "run.json").write_text(json.dumps(m, indent=1))
    if any(m["exits"].values()) or not m["servers_running"] or any(m["server_exits"]):
        raise RuntimeError(f"process error, see {d}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rounds", type=int, default=1)
    p.add_argument("--race8", action="store_true", help="only A with 8 connections, fixed file sizes")
    p.add_argument("--minutes", type=float, help="start no new run that would pass this limit")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    if os.geteuid() != 0:
        p.error("run as root inside the Linux lab")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sh("bash", str(HERE / "router.sh"), "second-ip")
    rows = plan(args.rounds, args.race8)
    began = time.monotonic()
    (out / "plan.json").write_text(json.dumps(rows, indent=1))
    checks = ""
    for rule in RULES:
        sh("bash", str(HERE / "router.sh"), "rule", rule)
        # Forget the next hop, so the ping only works if ARP passes through this rule.
        sh("ip", "-n", "acn-owned", "neigh", "flush", "dev", "to-unowned")
        for ip in SOURCE.values():
            checks += f"# {rule}\n" + sh(*netns("acn-client", "ping", "-c", "8", "-i", "0.2",
                                               "-W", "2", "-I", ip, "10.77.1.1"))
        if any(int(n) for n in re.findall(r"dropped (\d+)", tc("-s", "qdisc", "show"))):
            raise RuntimeError(f"rule {rule} drops packets on an idle link")
    (out / "preflight.txt").write_text(checks)
    with tempfile.TemporaryDirectory() as tmp:
        cert, key = base.ensure_cert(Path(tmp))
        for i, row in enumerate(rows, 1):
            d = out / "runs" / row["id"]
            if (d / "run.json").exists():
                continue
            if args.minutes and time.monotonic() - began > args.minutes * 60 - 40:
                print("time limit reached", flush=True)
                break
            print(stamp()[11:19], f"{i}/{len(rows)}", row["id"], flush=True)
            attempt(row, d, cert, key)
    print("done", flush=True)


if __name__ == "__main__":
    main()
