"""Compare FQ-CoDel, a PIAS-style rule and our automatic rule, with TCP only (root, in the lab).

python phase2-pias-style/run.py --rounds 3 --out phase2-pias-style/results/main

With --rules droptail pias-droptail, or codel pias-codel, each line holds one shared queue instead.

A downloads 32 MiB on 1 or 8 TCP connections. B arrives 10 s later and downloads 2 MiB on one.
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

RULES = ("connection", "pias", "automatic")
SHARED = {"droptail": "pfifo", "codel": "codel"}  # one queue for everybody in the line
SOURCE = {"A": "10.77.3.2", "B": "10.77.4.2"}
MIB = 1 << 20
ARRIVAL = 10
SEED = 24122028


def plan(rounds, rules):
    rng = random.Random(SEED)
    rows = []
    for r in range(1, rounds + 1):
        cases = [(rule, n) for rule in rules for n in (1, 8)]
        rng.shuffle(cases)
        rows += [dict(id=f"r{r}-{n}conn-{rule}", round=r, rule=rule, connections=n)
                 for rule, n in cases]
    return rows


def tc(*args):
    return sh(*netns("acn-owned", "tc", *args, "dev", "to-unowned"))


def set_rule(rule):
    pias, auto = HERE / "pias-rule.sh", REPO / "phase2-auto-rule/auto-rule.sh"
    sh("bash", str(pias), "off")
    sh("bash", str(auto), "off")
    if rule == "pias":
        sh("bash", str(pias), "on")
    elif rule.startswith("pias-"):
        sh("bash", str(pias), "on", SHARED[rule.removeprefix("pias-")])
    elif rule in SHARED:
        sh("env", "RATE=10mbit", "LIMIT=100", "ECN=0", "bash",
           str(REPO / "scripts/phase2-net.sh"), "qdisc", SHARED[rule])
    elif rule == "automatic":
        sh("bash", str(auto), "on")
    else:
        sh("bash", str(REPO / "phase2-both-win/router.sh"), "rule", rule)


def attempt(row, d, cert, key):
    d.mkdir(parents=True)
    set_rule(row["rule"])
    m = dict(row, started=stamp(), arrival=ARRIVAL, qdisc=tc("qdisc", "show"))
    before = counters()
    with ExitStack() as stack:
        def spawn(name, ns, *args):
            log = stack.enter_context((d / f"{name}.err").open("w"))
            p = subprocess.Popen(netns(ns, sys.executable, *map(str, args)), cwd=REPO,
                                 stdout=subprocess.PIPE, stderr=log, text=True)
            stack.callback(stop, p)
            return p

        server = spawn("server-tcp", "acn-server", "-m", "phase2.server", "--transport", "tcp",
                       "--cert", cert, "--key", key, "--log", d / "server-tcp.jsonl")
        if not server.stdout.readline().startswith("ready"):
            raise RuntimeError(f"server failed to start, see {d}")
        origin = m["origin"] = time.monotonic() + 2.5
        sampler = base.Sampler(origin, d / "qdisc-samples.jsonl")
        sampler.start()
        stack.callback(sampler.join, 3)
        stack.callback(sampler.stop.set)
        clients = {}

        def client(user, start, n, size):
            clients[user] = spawn(user, "acn-client", HERE / "file_client.py", size, "--ca", cert,
                                  "--user", user, "--origin", start, "--source", SOURCE[user],
                                  "--protocol", "tcp", "--kind", "race", "--connections", n,
                                  "--requests", n, "--duration", 30, "--out", d / f"{user}.json")

        def until(t):
            time.sleep(max(0, origin + t - time.monotonic()))

        client("A", origin, row["connections"], 32 * MIB // row["connections"])
        until(ARRIVAL - 2.5)
        client("B", origin + ARRIVAL, 1, 2 * MIB)
        until(ARRIVAL + 0.5)
        m["counters_after_B"] = sh(*netns("acn-owned", "nft", "list", "ruleset"))
        m["classes_after_B"] = tc("-s", "class", "show")
        deadline = origin + 60  # a normal run ends within 35 s
        m["exits"] = {u: p.wait(timeout=max(1, deadline - time.monotonic()))
                      for u, p in clients.items()}
        time.sleep(1)
        sampler.stop.set()
        sampler.join(3)
        m["servers_running"] = server.poll() is None
        stop(server)
        m["server_exit"] = server.returncode
    after = counters()
    m["kernel"] = {ns: {k: v - before[ns].get(k, 0) for k, v in vals.items()
                        if v != before[ns].get(k, 0)} for ns, vals in after.items()}
    m["classes_final"] = tc("-s", "class", "show")
    m["finished"] = stamp()
    (d / "run.json").write_text(json.dumps(m, indent=1))
    if any(m["exits"].values()) or not m["servers_running"] or m["server_exit"]:
        raise RuntimeError(f"process error, see {d}")


def preflight(rules):
    text = ""
    for rule in rules:
        set_rule(rule)
        sh("ip", "-n", "acn-owned", "neigh", "flush", "dev", "to-unowned")
        for ip in SOURCE.values():
            text += f"# {rule}\n" + sh(*netns("acn-client", "ping", "-c", "4", "-i", "0.2",
                                              "-W", "2", "-I", ip, "10.77.1.1"))
        if any(int(n) for n in re.findall(r"dropped (\d+)", tc("-s", "qdisc", "show"))):
            raise RuntimeError(f"rule {rule} drops packets on an idle link")
    return text


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--rules", nargs="+", default=RULES,
                   choices=[*RULES, *SHARED, *(f"pias-{k}" for k in SHARED)])
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    if os.geteuid() != 0:
        p.error("run as root inside the Linux lab")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sh("bash", str(REPO / "phase2-both-win/router.sh"), "second-ip")
    rows = plan(args.rounds, args.rules)
    (out / "plan.json").write_text(json.dumps(rows, indent=1))
    (out / "preflight.txt").write_text(preflight(args.rules))
    with tempfile.TemporaryDirectory() as tmp:
        cert, key = base.ensure_cert(Path(tmp))
        for i, row in enumerate(rows, 1):
            d = out / "runs" / row["id"]
            if (d / "run.json").exists():
                continue
            print(stamp()[11:19], f"{i}/{len(rows)}", row["id"], flush=True)
            attempt(row, d, cert, key)
    set_rule("connection")
    print("done", flush=True)


if __name__ == "__main__":
    main()
