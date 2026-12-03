"""Reconstructed iproute2-format and client/server fixtures, not lab captures."""

import csv
from dataclasses import asdict
import json
from pathlib import Path

from netbench.clients.bulk import BulkConfig
from netbench.clients.short import ShortConfig
from netbench.experiments.execution import write_json
from netbench.experiments.snapshot import CHECKPOINTS, OWNED, UNOWNED


def router_text(checkpoint, target=OWNED, policy="drop-tail", shaped=True,
                rate=9.5, backlog=100, drops=None):
    counter = int(checkpoint * rate * 1000000 / 8)
    drops = checkpoint if drops is None else drops
    kind = "pfifo" if policy == "drop-tail" else "codel"
    options = "limit 100p" if kind == "pfifo" else "limit 100p target 5.0ms interval 100.0ms"
    root = """qdisc htb 1: root refcnt 2 r2q 10 default 0x1 direct_packets_stat 0 direct_qlen 1000
 Sent 999999999 bytes 99999 pkt (dropped 9999, overlimits 20 requeues 0)
 backlog 10000b 10p requeues 0
""" if shaped else ""
    parent = "parent 1:1" if shaped else "root refcnt 2"
    classes = """class htb 1:1 root leaf 10: prio 0 rate 10Mbit ceil 10Mbit burst 1600b cburst 1600b
 Sent 999999999 bytes 99999 pkt (dropped 9999, overlimits 0 requeues 0)
 rate 0bit 0pps backlog 10000b 10p requeues 0
 lended: 100 borrowed: 0 giants: 0
 tokens: 20000 ctokens: 20000
""" if shaped else ""
    extra_stats = "  count 0 lastcount 0 ldelay 0us\n  maxpacket 1514 ecn_mark 0 drop_overlimit 0\n" if kind == "codel" else ""
    return f"""snapshot_start_utc=2026-12-03T10:00:00.000000000Z
namespace={target[0]} interface={target[1]}

--- tc -s qdisc ---
{root}qdisc {kind} 10: {parent} {options}
 Sent {counter} bytes 100 pkt (dropped {drops}, overlimits 0 requeues 0)
 backlog {backlog}b {int(backlog > 0)}p requeues 0
{extra_stats}
--- tc -s class ---
{classes}
--- ip -s link ---
2: {target[1]}@if3: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue state UP mode DEFAULT group default qlen 1000
    link/ether 02:00:00:00:00:02 brd ff:ff:ff:ff:ff:ff link-netnsid 0
    RX:  bytes packets errors dropped  missed   mcast
          1000      10      0       0       0       0
    TX:  bytes packets errors dropped carrier collsns
    {counter} 100 0 0 0 0
snapshot_end_utc=2026-12-03T10:00:00.010000000Z
"""


def evidence(directory, scenario="owned", policy="drop-tail", rate=9.5, backlog=100):
    directory.mkdir(parents=True, exist_ok=True)
    records = []
    targets = (OWNED, UNOWNED) if scenario == "unowned" else (OWNED,)
    for checkpoint in CHECKPOINTS:
        for target in targets:
            stem = f"{checkpoint}-{target[0]}"
            shaped = scenario == "owned" or target == UNOWNED
            text = router_text(checkpoint, target, "drop-tail" if target == UNOWNED else policy,
                               shaped, rate=rate if shaped else 1, backlog=backlog if shaped else 0)
            (directory / (stem + ".txt")).write_text(text)
            (directory / (stem + ".err")).write_text("")
            records.append(dict(checkpoint=checkpoint, namespace=target[0], interface=target[1],
                                started_s=checkpoint, finished_s=checkpoint + 0.02,
                                returncode=0, stdout=stem + ".txt", stderr=stem + ".err"))
    write_json(directory / "snapshots.json", dict(origin=1000, records=records))


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=tuple(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({key: r"\N" if value is None else value for key, value in row.items()})


def completed(root, attempt, *, end=120, failure=False, rate=9.5, backlog=100):
    directory = root / attempt["run_id"]
    client = directory / "clients" / "pair-id"
    client.mkdir(parents=True)
    client_run_id = "pair-" + attempt["run_id"]
    write_json(directory / "attempt.json", dict(attempt, origin=1000,
                                              client_dir="clients/pair-id", pair_returncode=0))
    write_json(directory / "environment.json", dict(idle_rtt_ms=0.1,
                                                   tcp_settings={"congestion_control": "cubic"}))
    records = []
    server = []
    for index in range(200):
        failed = failure and index % 20 == 0
        scheduled = 10 + 0.5 * index
        records.append(dict(run_id=client_run_id, request_id=f"s{index}", scheduled_s=scheduled,
                            started_s=scheduled, start_lateness_ms=0,
                            status="failed" if failed else "success", reason="timeout" if failed else None,
                            http_status=200, body_bytes=0 if failed else 65536,
                            completion_ms=None if failed else 50 + index, elapsed_ms=3000 if failed else 50 + index))
        if not failed:
            server.append(dict(endpoint="/short", request_id=f"s{index}", status=200,
                               outcome="complete", sent_bytes=65536, received_s=1000 + scheduled,
                               finished_s=1000 + scheduled + 0.1,
                               query=f"id=s{index}&size=65536"))
    write_csv(client / "short_requests.csv", records)
    bulk = dict(request_id="bulk-" + attempt["run_id"], elapsed_s=end,
                body_bytes=100000000, post_warmup_body_bytes=90000000,
                total_received_bytes=110000000, http_status=200, reason=None,
                connection_error=None, start_monotonic=1000)
    stream = dict(run_id=client_run_id, **bulk)
    write_csv(client / "bulk.csv", [stream])
    server.append(dict(endpoint="/bulk", request_id=bulk["request_id"], status=200,
                       outcome="complete", sent_bytes=110000000, received_s=1000,
                       finished_s=1000 + end,
                       query=f"id={bulk['request_id']}&duration_s=120.0" +
                       ("&rate_mbps=5" if attempt["load"] == "light" else "")))
    write_csv(directory / "server.csv", server)
    short_config = asdict(ShortConfig(origin_s=1000))
    bulk_config = asdict(BulkConfig(load=attempt["load"], start_monotonic=1000, request_id=bulk["request_id"]))
    bulk_config["server_log"] = None
    summary = dict(run_id=client_run_id, status="success", plugin={"name": "pair"},
                   config=dict(common={"start_monotonic": 1000},
                               plugin=dict(short=short_config, bulk=bulk_config)),
                   results=dict(start_monotonic=1000, clients=dict(
                       short=dict(status="success", results={}),
                       bulk=dict(status="success", results=bulk))))
    write_json(client / "summary.json", summary)
    evidence(directory / "evidence", attempt["scenario"], attempt["policy"], rate, backlog)
    return directory


def change_json(path, mutate):
    value = json.loads(path.read_text())
    mutate(value)
    write_json(path, value)
