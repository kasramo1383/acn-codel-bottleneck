"""Phase 2 campaign driver (run as root inside the Linux VM, after `phase2-net.sh up`).

  python -m phase2.campaign plan --campaign results/phase2-X [--reps 5 --control-reps 3]
  python -m phase2.campaign run  --campaign results/phase2-X       # resumable
  python -m phase2.campaign one  --campaign ... --qdisc codel --bulk tcp+quic --run-id test

Per attempt: reset the bottleneck qdisc (fresh counters), start fresh TCP and QUIC servers,
sample the bottleneck qdisc every 0.25 s, start bulk and short clients on one shared origin,
then save server logs, client records, router samples, and kernel counters.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

QDISCS = ["pfifo", "codel", "fq_codel"]
MAIN_BULKS = ["tcp", "quic", "tcp+quic"]
CONTROL_BULKS = ["tcp+tcp", "quic+quic"]
DURATION_S = 70.0           # bulk transfer length
SHORT = {"count": 100, "start": 10.0, "interval": 0.5, "size": 65536, "timeout": 10.0}
SAMPLE_PERIOD_S = 0.25
REPO = Path(__file__).resolve().parent.parent
PY = sys.executable


def sh(*cmd: str, check: bool = True, capture: bool = True) -> str:
    out = subprocess.run(cmd, check=check, capture_output=capture, text=True)
    return out.stdout if capture else ""


def netns(ns: str, *cmd: str) -> list[str]:
    return ["ip", "netns", "exec", ns, *cmd]


def ensure_cert(d: Path) -> tuple[Path, Path]:
    cert, key = d / "cert.pem", d / "key.pem"
    if not cert.exists():
        d.mkdir(parents=True, exist_ok=True)
        sh("openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
           "-nodes", "-days", "365", "-subj", "/CN=acn-server", "-keyout", str(key), "-out", str(cert),
           "-addext", "subjectAltName=DNS:acn-server,IP:10.77.1.1")
    return cert, key


def kernel_counters(ns: str) -> dict[str, int]:
    """Flatten /proc/net/snmp and /proc/net/netstat (Tcp, TcpExt, Udp, Ip) of a namespace."""
    out: dict[str, int] = {}
    for f in ("/proc/net/snmp", "/proc/net/netstat"):
        lines = sh(*netns(ns, "cat", f)).splitlines()
        for head, vals in zip(lines[::2], lines[1::2]):
            proto, *names = head.split()
            _, *nums = vals.split()
            if proto.rstrip(":") in ("Tcp", "TcpExt", "Udp", "Ip"):
                for n, v in zip(names, nums):
                    out[f"{proto.rstrip(':')}.{n}"] = int(v)
    return out


def proc_cpu_s(pid: int) -> float:
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, IndexError):
        return float("nan")


class Sampler(threading.Thread):
    def __init__(self, origin: float, out: Path) -> None:
        super().__init__(daemon=True)
        self.origin, self.out, self.stop = origin, out, threading.Event()

    def run(self) -> None:
        with self.out.open("w") as f:
            nxt = time.monotonic()
            while not self.stop.is_set():
                t = time.monotonic()
                raw = subprocess.run(netns("acn-owned", "tc", "-s", "-j", "qdisc", "show", "dev",
                                           "to-unowned"), capture_output=True, text=True).stdout
                try:
                    qd = json.loads(raw)
                except json.JSONDecodeError:
                    qd = None
                f.write(json.dumps({"t": t - self.origin, "qdisc": qd}) + "\n")
                nxt += SAMPLE_PERIOD_S
                time.sleep(max(0.0, nxt - time.monotonic()))


VARIANTS = {
    "": "baseline",
    "quic_nopace": "QUIC sender pacing disabled",
    "tcp_fqpace": "TCP sender paced by an fq qdisc on the server egress",
    "both_reno": "NewReno on both transports (Linux reno, aioquic reno) instead of CUBIC",
    "ecn": "CoDel/FQ-CoDel with ECN marking; TCP negotiates ECN (tcp_ecn=1); aioquic sends Not-ECT",
}


def run_one(campaign: Path, run_id: str, qdisc: str, bulk: str, rep: int = 0, variant: str = "") -> dict:
    rdir = campaign / "runs" / run_id
    if rdir.exists():
        sh("rm", "-rf", str(rdir))
    rdir.mkdir(parents=True)
    cert, key = ensure_cert(campaign / "tls")
    subprocess.run(["bash", str(REPO / "scripts/phase2-net.sh"), "qdisc", qdisc], check=True,
                   env=dict(os.environ, ECN="1" if variant == "ecn" else "0"))
    # Server egress (not the bottleneck): veth default is noqueue; fq paces TCP at sk_pacing_rate.
    sh(*netns("acn-server", "tc", "qdisc", "del", "dev", "to-owned", "root"), check=False)
    if variant == "tcp_fqpace":
        sh(*netns("acn-server", "tc", "qdisc", "add", "dev", "to-owned", "root", "fq"))
    tcp_cc = "reno" if variant == "both_reno" else "cubic"
    for ns in ("acn-server", "acn-client"):
        sh(*netns(ns, "sysctl", "-qw", f"net.ipv4.tcp_congestion_control={tcp_cc}"))
        sh(*netns(ns, "sysctl", "-qw", f"net.ipv4.tcp_ecn={1 if variant == 'ecn' else 0}"))
    meta = {"run_id": run_id, "qdisc": qdisc, "bulk": bulk, "rep": rep, "variant": variant,
            "duration_s": DURATION_S, "short": SHORT, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    env = dict(os.environ, PYTHONPATH=str(REPO))
    counters_before = {ns: kernel_counters(ns) for ns in ("acn-server", "acn-client")}

    servers = {}
    for transport in ("tcp", "quic"):
        p = subprocess.Popen(netns("acn-server", PY, "-m", "phase2.server", "--transport", transport,
                                   "--cert", str(cert), "--key", str(key),
                                   "--log", str(rdir / f"server-{transport}.jsonl"),
                                   *(["--no-pacing"] if transport == "quic" and variant == "quic_nopace" else []),
                                   "--cc", "reno" if variant == "both_reno" else "cubic"),
                             stdout=subprocess.PIPE, stderr=(rdir / f"server-{transport}.err").open("w"),
                             text=True, env=env)
        line = p.stdout.readline()
        if not line.startswith("ready"):
            raise RuntimeError(f"{transport} server failed: {line!r}")
        servers[transport] = p

    origin = time.monotonic() + 2.0
    sampler = Sampler(origin, rdir / "qdisc-samples.jsonl")
    sampler.start()
    clients = []
    flows = [] if bulk == "none" else bulk.split("+")
    for k, transport in enumerate(flows):
        clients.append(subprocess.Popen(netns(
            "acn-client", PY, "-m", "phase2.client", "bulk", "--transport", transport,
            "--flow", f"bulk{k}-{transport}", "--origin", repr(origin), "--duration", str(DURATION_S),
            "--ca", str(cert), "--out", str(rdir / f"bulk{k}-{transport}.json")),
            env=env, stderr=(rdir / f"bulk{k}.err").open("w")))
    clients.append(subprocess.Popen(netns(
        "acn-client", PY, "-m", "phase2.client", "short", "--origin", repr(origin),
        "--ca", str(cert), "--out", str(rdir / "short.jsonl"),
        *[f"--{k}={v}" for k, v in SHORT.items()]),
        env=env, stderr=(rdir / "short.err").open("w")))
    deadline = origin + DURATION_S + 60
    rc = [c.wait(timeout=max(1.0, deadline - time.monotonic())) for c in clients]
    time.sleep(2.0)  # let servers see the clients' closes before they are stopped
    sampler.stop.set()
    sampler.join()
    meta["server_cpu_s"] = {t: proc_cpu_s(p.pid) for t, p in servers.items()}
    for p in servers.values():
        p.send_signal(signal.SIGTERM)
    for p in servers.values():
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
    counters_after = {ns: kernel_counters(ns) for ns in ("acn-server", "acn-client")}
    meta["counters_delta"] = {
        ns: {k: counters_after[ns][k] - v for k, v in counters_before[ns].items()
             if counters_after[ns].get(k, v) != v} for ns in counters_before}
    meta["client_rc"] = rc
    meta["tc_final"] = sh(*netns("acn-owned", "tc", "-s", "qdisc", "show", "dev", "to-unowned"))
    meta["tc_server_egress"] = sh(*netns("acn-server", "tc", "-s", "qdisc", "show", "dev", "to-owned"))
    sh(*netns("acn-server", "tc", "qdisc", "del", "dev", "to-owned", "root"), check=False)
    for ns in ("acn-server", "acn-client"):
        sh(*netns(ns, "sysctl", "-qw", "net.ipv4.tcp_congestion_control=cubic"))
        sh(*netns(ns, "sysctl", "-qw", "net.ipv4.tcp_ecn=0"))
    meta["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (rdir / "run.json").write_text(json.dumps(meta, indent=1))
    return meta


def plan_ablation(campaign: Path, reps: int, qdiscs: list[str], seed: int,
                  variants: list[str] | None = None) -> None:
    """Ablation: bulk tcp+quic with one variant at a time. Appends to an existing plan."""
    rng = random.Random(seed)
    path = campaign / "plan.json"
    runs = json.loads(path.read_text())["runs"] if path.exists() else []
    for r in range(1, reps + 1):
        block = [(q, v) for q in qdiscs for v in (variants if variants is not None else VARIANTS)]
        rng.shuffle(block)
        runs += [{"run_id": f"a{r}-{q}-{v or 'base'}-{uuid.uuid4().hex[:6]}", "rep": r, "qdisc": q,
                  "bulk": "tcp+quic", "variant": v} for q, v in block]
    campaign.mkdir(parents=True, exist_ok=True)
    (campaign / "plan.json").write_text(json.dumps({"seed": seed, "ablation": True, "runs": runs}, indent=1))
    print(f"{len(runs)} ablation runs planned in {campaign / 'plan.json'}")


def plan(campaign: Path, reps: int, control_reps: int, idle_reps: int, seed: int) -> None:
    rng = random.Random(seed)
    runs = []
    for r in range(1, max(reps, control_reps, idle_reps) + 1):
        block = []
        if r <= reps:
            block += [(q, b) for q in QDISCS for b in MAIN_BULKS]
        if r <= control_reps:
            block += [(q, b) for q in QDISCS for b in CONTROL_BULKS]
        if r <= idle_reps:
            block += [("pfifo", "none")]
        rng.shuffle(block)  # randomized order inside each repetition block
        runs += [{"run_id": f"r{r}-{q}-{b}-{uuid.uuid4().hex[:6]}", "rep": r, "qdisc": q, "bulk": b}
                 for q, b in block]
    campaign.mkdir(parents=True, exist_ok=True)
    (campaign / "plan.json").write_text(json.dumps({"seed": seed, "runs": runs}, indent=1))
    print(f"{len(runs)} runs planned in {campaign / 'plan.json'}")


def replace(campaign: Path, run_id: str, reason: str) -> None:
    """Append a fresh attempt for a rejected run (same cell and repetition), linked both ways."""
    path = campaign / "plan.json"
    plan_ = json.loads(path.read_text())
    old = next(r for r in plan_["runs"] if r["run_id"] == run_id)
    if old.get("replaced_by"):
        sys.exit(f"{run_id} is already replaced by {old['replaced_by']}")
    new = {k: v for k, v in old.items() if k in ("rep", "qdisc", "bulk", "variant")}
    new["run_id"] = f"{run_id.rsplit('-', 1)[0]}-{uuid.uuid4().hex[:6]}"
    new["replaces"] = run_id
    old["replaced_by"], old["rejected_reason"] = new["run_id"], reason
    plan_["runs"].append(new)
    path.write_text(json.dumps(plan_, indent=1))
    print(f"{run_id} -> {new['run_id']}")


def run_campaign(campaign: Path) -> None:
    runs = json.loads((campaign / "plan.json").read_text())["runs"]
    for n, r in enumerate(runs, 1):
        if (campaign / "runs" / r["run_id"] / "run.json").exists():
            continue
        t = time.time()
        print(f"[{n}/{len(runs)}] {r['run_id']} ...", end=" ", flush=True)
        meta = run_one(campaign, r["run_id"], r["qdisc"], r["bulk"], r["rep"], r.get("variant", ""))
        print(f"rc={meta['client_rc']} {time.time() - t:.0f}s", flush=True)
        time.sleep(2)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("plan")
    a.add_argument("--campaign", type=Path, required=True)
    a.add_argument("--reps", type=int, default=5)
    a.add_argument("--control-reps", type=int, default=3)
    a.add_argument("--idle-reps", type=int, default=3)
    a.add_argument("--seed", type=int, default=2026)
    ab = sub.add_parser("plan-ablation")
    ab.add_argument("--campaign", type=Path, required=True)
    ab.add_argument("--reps", type=int, default=3)
    ab.add_argument("--qdiscs", default="pfifo,codel")
    ab.add_argument("--seed", type=int, default=2027)
    ab.add_argument("--variants", help="comma-separated subset of variants")
    rp = sub.add_parser("replace")
    rp.add_argument("--campaign", type=Path, required=True)
    rp.add_argument("--run-id", required=True)
    rp.add_argument("--reason", required=True)
    b = sub.add_parser("run")
    b.add_argument("--campaign", type=Path, required=True)
    c = sub.add_parser("one")
    c.add_argument("--campaign", type=Path, required=True)
    c.add_argument("--qdisc", choices=QDISCS, required=True)
    c.add_argument("--bulk", required=True)
    c.add_argument("--run-id", required=True)
    c.add_argument("--duration", type=float)
    c.add_argument("--variant", default="", choices=list(VARIANTS))
    args = p.parse_args()
    if os.geteuid() != 0:
        sys.exit("run as root inside the Linux VM")
    if args.cmd == "plan":
        plan(args.campaign, args.reps, args.control_reps, args.idle_reps, args.seed)
    elif args.cmd == "plan-ablation":
        plan_ablation(args.campaign, args.reps, args.qdiscs.split(","), args.seed,
                      args.variants.split(",") if args.variants is not None else None)
    elif args.cmd == "replace":
        replace(args.campaign, args.run_id, args.reason)
    elif args.cmd == "run":
        run_campaign(args.campaign)
    else:
        global DURATION_S
        if args.duration:
            DURATION_S = args.duration
        m = run_one(args.campaign, args.run_id, args.qdisc, args.bulk, variant=args.variant)
        print(json.dumps({k: m[k] for k in ("client_rc", "server_cpu_s", "counters_delta")}, indent=1))


if __name__ == "__main__":
    main()
