"""Synthetic iproute2/nstat/pcap evidence for all six Phase 2 profiles."""

from dataclasses import asdict
import json
import socket
import struct

from netbench.ecn.profile import CHECKPOINTS, ENDPOINTS, RedProfile, shaping_commands
from netbench.experiments.execution import write_json
from tests.experiments.fixtures import completed as phase1_completed


def router_record(attempt, checkpoint, red=None, origin=1000):
    red = red or RedProfile()
    kind = attempt["policy"]
    enabled = attempt["mode"] == "ecn"
    options = "limit 100p"
    if kind == "codel":
        options += " target 5.0ms interval 100.0ms " + ("ecn" if enabled else "noecn")
    elif kind == "red":
        options = f"limit 146Kb min 15000b max 45000b {'ecn' if enabled else ''}"
    marks = checkpoint if enabled and kind != "pfifo" else 0
    stats = f"  ecn_mark {marks} drop_overlimit 0\n" if kind == "codel" else f"  marked {marks} early 1 pdrop 0 other 0\n" if kind == "red" else ""
    backlog = 100 if 0 < checkpoint < 120 else 0
    counter = int(checkpoint * 9.5 * 1000000 / 8)
    qdisc = f"""qdisc htb 1: root refcnt 2 r2q 10 default 0x1 direct_packets_stat 0
 Sent 999999999 bytes 99999 pkt (dropped 99999, overlimits 20 requeues 0)
 backlog 10000b 10p requeues 0
qdisc {kind} 10: parent 1:1 {options}
 Sent {counter} bytes {checkpoint * 1000} pkt (dropped {checkpoint}, overlimits 0 requeues 0)
 backlog {backlog}b {int(backlog > 0)}p requeues 0
{stats}"""
    configuration = json.dumps([dict(kind=kind, handle="10:", parent="1:1",
                                     options=dict(limit=red.limit, min=red.min, max=red.max,
                                                  probability=red.probability, ecn=enabled))])
    return dict(started=origin + checkpoint, finished=origin + checkpoint + 0.02,
                qdisc=qdisc, configuration=configuration,
                classes="class htb 1:1 root leaf 10: prio 0 rate 10Mbit ceil 10Mbit burst 1600b cburst 1600b\n",
                link=f"TX: bytes packets errors dropped carrier collsns\n {counter} 100 0 0 0 0\n")


def nstat_raw(value=0, ce=0):
    return (f"#kernel\nIpExtInECT0Pkts {value} 0.0\nIpExtInECT1Pkts 0 0.0\n"
            f"IpExtInCEPkts {ce} 0.0\nTcpExtTCPDeliveredCE {ce} 0.0\n")


def packet(serverward, flags, ecn=0, data=False, client_port=40000, sequence=1, acknowledgment=2):
    source, destination = ("10.77.3.2", "10.77.1.1") if serverward else ("10.77.1.1", "10.77.3.2")
    source_port, destination_port = (client_port, 8080) if serverward else (8080, client_port)
    tcp = struct.pack("!HHIIBBHHH", source_port, destination_port, sequence, acknowledgment, 5 << 4, flags, 1000, 0, 0)
    body = b"payload" if data else b""
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, ecn, 40 + len(body), 0, 0, 64, 6, 0,
                     socket.inet_aton(source), socket.inet_aton(destination))
    return bytes(12) + b"\x08\x00" + ip + tcp + body


def capture(path, enabled=True, marked=True, endian="<", flows=1, fallback_flows=()):
    packets = [packet(True, 0xc2 if enabled else 2), packet(False, 0x52 if enabled else 0x12),
               packet(False, 0x18, 2 if enabled else 0, data=True)]
    if enabled and marked:
        packets.extend([packet(False, 0x18, 3, data=True), packet(True, 0x50), packet(False, 0x90, 2, data=True)])
    for index in range(1, flows):
        packets.append(packet(True, 0xc2 if enabled else 2, client_port=40000 + index))
        if index in fallback_flows:
            packets.append(packet(True, 2, client_port=40000 + index))
        packets.append(packet(False, 0x12 if not enabled or index in fallback_flows else 0x52,
                              client_port=40000 + index))
    write_capture(path, packets, endian)


def write_capture(path, packets, endian="<"):
    with path.open("wb") as handle:
        handle.write(struct.pack(endian + "IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 128, 1))
        for item in packets:
            handle.write(struct.pack(endian + "IIII", 100, 0, len(item), len(item)))
            handle.write(item)


def completed(root, plan, attempt):
    legacy = dict(attempt, policy="drop-tail" if attempt["policy"] == "pfifo" else "codel")
    directory = phase1_completed(root, legacy)
    red = RedProfile(**plan["red"])
    metadata = dict(attempt, red=asdict(red), origin=1000, client_dir="clients/pair-id",
                    pair_returncode=0, server_returncode=0, capture_returncode=0,
                    restored=True, restore_errors=[], cleanup_errors=[], error=None,
                    previous_tcp_ecn=dict.fromkeys(ENDPOINTS, "2"),
                    effective_tcp_ecn=dict.fromkeys(ENDPOINTS, "1" if attempt["mode"] == "ecn" else "0"),
                    shaping_commands=shaping_commands(attempt, red))
    write_json(directory / "attempt.json", metadata)
    write_json(directory / "network-state.json", metadata)
    write_json(directory / "plan.json", plan)
    write_json(directory / "environment.json", dict(idle_rtt_ms=0.1, kernel="test-kernel", iproute2="test-tc",
               tcp_settings={namespace: dict(tcp_ecn=metadata["effective_tcp_ecn"][namespace],
                                            tcp_congestion_control="cubic", tcp_rmem="1 2 3", tcp_wmem="1 2 3")
                             for namespace in ENDPOINTS}))
    path = directory / "clients/pair-id/summary.json"
    summary = json.loads(path.read_text())
    for name in ("short", "bulk"):
        summary["config"]["plugin"][name]["server_url"] = "http://10.77.1.1:8080"
    write_json(path, summary)
    for name, point in [("before", -1), *((f"{point:03d}", point) for point in CHECKPOINTS), ("after", 121)]:
        write_json(directory / ("router-" + name + ".json"), router_record(attempt, max(0, point), red,
                   origin=999 if point == -1 else 1000))
    enabled = attempt["mode"] == "ecn"
    marked = enabled and attempt["policy"] != "pfifo"
    for name, point in (("before", 998), ("after", 1121)):
        write_json(directory / ("nstat-" + name + ".json"), {
            namespace: dict(started=point, finished=point + 0.02,
                            raw=nstat_raw(1000 if enabled and name == "after" else 0,
                                          10 if marked and name == "after" else 0))
            for namespace in ENDPOINTS})
    capture(directory / "capture.pcap", enabled, marked, flows=201)
    (directory / "capture.stderr").write_text("100 packets captured\n100 packets received by filter\n0 packets dropped by kernel\n")
    return directory
