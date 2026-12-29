"""Shared settings and instrumentation for the Phase 2 TCP/QUIC experiments.

Both transports carry HTTP over TLS 1.3 with the same certificate:
HTTP/1.1 over TLS over TCP, and HTTP/3 over QUIC (aioquic). Both use CUBIC.
"""

from __future__ import annotations

import json
import socket
import ssl
import struct
import time
from pathlib import Path
from typing import Any

SERVER_IP = "10.77.1.1"
SERVER_NAME = "acn-server"
TCP_PORT = 8443
QUIC_PORT = 8443
# 1472-byte UDP payload -> 1500-byte IP packets, the same size as a full TCP segment.
QUIC_MAX_DATAGRAM = 1472

now = time.monotonic


# ---------------------------------------------------------------- TLS
def server_ssl_context(cert: Path, key: Path) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(str(cert), str(key))
    ctx.set_alpn_protocols(["http/1.1"])
    return ctx


def client_ssl_context(ca: Path) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_verify_locations(str(ca))
    ctx.set_alpn_protocols(["http/1.1"])
    # No session cache is shared between connections: every request is a full handshake,
    # matching QUIC, which also gets no session ticket (1-RTT, no 0-RTT).
    return ctx


# ---------------------------------------------------------------- TCP_INFO
# struct tcp_info (linux/tcp.h): 8 x u8, then u32 fields. Indices of the u32 fields we use.
_TCPI_U32 = {"rto": 0, "lost": 6, "retrans": 7, "rtt": 15, "rttvar": 16,
             "snd_ssthresh": 17, "snd_cwnd": 18, "total_retrans": 23}


def tcp_info(sock: Any) -> dict[str, int] | None:
    try:
        raw = sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 104)
    except OSError:
        return None
    if len(raw) < 104:
        return None
    u32 = struct.unpack_from("24I", raw, 8)
    info = {name: u32[i] for name, i in _TCPI_U32.items()}
    info["backoff"] = raw[4]
    return info


# ---------------------------------------------------------------- aioquic
_patched = False


def patch_aioquic() -> None:
    """Add per-connection loss counters and pin the datagram size.

    * acn_sent / acn_lost / acn_pto on QuicPacketRecovery: packets sent, packets
      declared lost by loss detection (congestion events only), and PTO expiries.
    * Path MTU discovery is disabled so every connection uses QUIC_MAX_DATAGRAM from
      the first packet, as TCP uses its full MSS from the handshake. (The lab path MTU
      is a known 1500 bytes.)
    """
    global _patched
    if _patched:
        return
    from aioquic.quic import recovery as rec
    from aioquic.quic.connection import QuicConnection

    cls = rec.QuicPacketRecovery
    orig_lost = cls._on_packets_lost
    orig_timeout = cls.on_loss_detection_timeout
    orig_sent = cls.on_packet_sent

    def on_packets_lost(self, *, packets, congestion_event=True, **kw):
        packets = list(packets)
        if congestion_event:
            self.acn_lost = getattr(self, "acn_lost", 0) + sum(
                1 for p in packets if p.in_flight)
        return orig_lost(self, packets=packets, congestion_event=congestion_event, **kw)

    def on_loss_detection_timeout(self, *, now):
        before = self._pto_count
        orig_timeout(self, now=now)
        if self._pto_count > before:
            self.acn_pto = getattr(self, "acn_pto", 0) + 1

    def on_packet_sent(self, *, packet, space):
        self.acn_sent = getattr(self, "acn_sent", 0) + 1
        return orig_sent(self, packet=packet, space=space)

    cls._on_packets_lost = on_packets_lost
    cls.on_loss_detection_timeout = on_loss_detection_timeout
    cls.on_packet_sent = on_packet_sent
    QuicConnection.enable_path_mtu_discovery = lambda self: None
    _patched = True


def quic_counters(quic_connection: Any) -> dict[str, int]:
    loss = quic_connection._loss
    return {"sent": getattr(loss, "acn_sent", 0), "lost": getattr(loss, "acn_lost", 0),
            "pto": getattr(loss, "acn_pto", 0)}


def quic_configuration(*, is_client: bool, cert: Path | None = None, key: Path | None = None,
                       ca: Path | None = None, cc: str = "cubic"):
    from aioquic.h3.connection import H3_ALPN
    from aioquic.quic.configuration import QuicConfiguration

    cfg = QuicConfiguration(is_client=is_client, alpn_protocols=H3_ALPN,
                            congestion_control_algorithm=cc,
                            max_datagram_size=QUIC_MAX_DATAGRAM, idle_timeout=30.0)
    if is_client:
        cfg.server_name = SERVER_NAME
        cfg.load_verify_locations(str(ca))
    else:
        cfg.load_cert_chain(str(cert), str(key))
    return cfg


# ---------------------------------------------------------------- output
class JsonlWriter:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._f = path.open("a", buffering=1)

    def write(self, record: dict[str, Any]) -> None:
        self._f.write(json.dumps(record, separators=(",", ":")) + "\n")

    def close(self) -> None:
        self._f.close()


def parse_target(target: str) -> tuple[str, dict[str, str]]:
    path, _, query = target.partition("?")
    params = {}
    for part in query.split("&"):
        if part:
            k, _, v = part.partition("=")
            params[k] = v
    return path, params
