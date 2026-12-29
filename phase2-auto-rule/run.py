"""B arrives 10 s after A's big download began. Compare four router rules (root, in the lab).

python phase2-auto-rule/run.py --files 3 --shares 1 --out phase2-auto-rule/results/main

file:  A downloads 32 MiB on 8 QUIC connections, B downloads 2 MiB on one TCP connection.
share: the same, but both keep downloading until 20 s after B arrived.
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
BOTH = REPO / "phase2-both-win"
sys.path.insert(0, str(REPO))
from phase2 import campaign as base  # noqa: E402
from phase2.campaign import netns, sh  # noqa: E402
from phase2.parallel.campaign import counters, stamp, stop  # noqa: E402

RULES = ("connection", "person", "background", "automatic")
SOURCE = {"A": "10.77.3.2", "B": "10.77.4.2"}
ARRIVAL = 10  # seconds between A's start and B's start
STAY = 20     # seconds B keeps downloading in a share run
SEED = 24122027


def plan(files, shares, rules=RULES):
    rng = random.Random(SEED)
    rows = []
    for kind, rounds in (("file", files), ("share", shares)):
        for r in range(1, rounds + 1):
            order = list(rules)
            rng.shuffle(order)
            rows += [dict(id=f"{kind}{r}-{rule}", kind=kind, round=r, rule=rule) for rule in order]
    return rows


def tc(*args):
    return sh(*netns("acn-owned", "tc", *args, "dev", "to-unowned"))


def set_rule(rule):
    if rule == "automatic":
        sh("bash", str(HERE / "auto-rule.sh"), "on")
    else:
        sh("bash", str(HERE / "auto-rule.sh"), "off")
        sh("bash", str(BOTH / "router.sh"), "rule", rule)


def usage():
    """The router's own counters, one per person."""
    p = subprocess.run(netns("acn-owned", "nft", "list", "set", "ip", "usage", "person"),
                       capture_output=True, text=True)
    return p.stdout


def attempt(row, d, cert, key):
    d.mkdir(parents=True)
    set_rule(row["rule"])
    share = row["kind"] == "share"
    m = dict(row, started=stamp(), arrival=ARRIVAL, qdisc=tc("qdisc", "show"))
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
            spawn("server-quic", "acn-server", BOTH / "labelled_server.py", *tls,
                  "--log", d / "server-quic.jsonl", *([] if share else ["--files"]))]
        for p in servers:
            if not p.stdout.readline().startswith("ready"):
                raise RuntimeError(f"server failed to start, see {d}")
        origin = m["origin"] = time.monotonic() + 2.5
        sampler = base.Sampler(origin, d / "qdisc-samples.jsonl")
        sampler.start()
        stack.callback(sampler.join, 3)
        stack.callback(sampler.stop.set)
        clients = {}

        def client(user, start, proto, n, requests, duration):
            clients[user] = spawn(user, "acn-client", "-m", "phase2.parallel.client",
                                  "--ca", cert, "--user", user, "--origin", start,
                                  "--source", SOURCE[user], "--protocol", proto,
                                  "--kind", "steady" if share else "race",
                                  "--connections", n, "--requests", requests,
                                  "--duration", duration, "--out", d / f"{user}.json")

        def until(t):
            time.sleep(max(0, origin + t - time.monotonic()))

        client("A", origin, "quic", 8, 8, ARRIVAL + STAY)
        until(ARRIVAL - 2.5)
        client("B", origin + ARRIVAL, "tcp", 1, 1, STAY)
        until(ARRIVAL + 1)
        m["usage_1s_after_B"], m["classes_1s_after_B"] = usage(), tc("-s", "class", "show")
        if share:
            until(ARRIVAL + 12)
            m["usage_12s_after_B"] = usage()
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
    p.add_argument("--files", type=int, default=3, help="rounds of the file test")
    p.add_argument("--shares", type=int, default=1, help="rounds of the share test")
    p.add_argument("--rules", nargs="+", choices=RULES, default=RULES)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    if os.geteuid() != 0:
        p.error("run as root inside the Linux lab")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sh("bash", str(BOTH / "router.sh"), "second-ip")
    rows = plan(args.files, args.shares, args.rules)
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
