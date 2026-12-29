"""Phase 2 clients: bulk receivers and the open-loop short-download schedule.

  python -m phase2.client bulk  --transport quic --origin <monotonic s> --duration 70 --out bulk.json
  python -m phase2.client short --origin <monotonic s> --out short.jsonl

All processes in the run receive the same absolute CLOCK_MONOTONIC origin (network
namespaces share one clock), so the schedules line up across processes.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
from pathlib import Path

from . import common
from .common import JsonlWriter, now

BIN_S = 0.1


# ================================================================ TCP side
async def tcp_get(path: str, ca: Path, *, on_data=None, rec: dict | None = None,
                  host: str = common.SERVER_IP, port: int = common.TCP_PORT) -> int:
    """One HTTP/1.1 GET on a fresh TCP+TLS connection. Returns body bytes."""
    rec = rec if rec is not None else {}
    loop = asyncio.get_running_loop()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setblocking(False)
    # Explicit, as in production HTTPS clients: without it Nagle holds the request behind the
    # unacknowledged TLS Finished record for one RTT.
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    try:
        await loop.sock_connect(sock, (host, port))
        rec["t_connected"] = now()
        info = common.tcp_info(sock)
        rec["syn_retrans"] = info["total_retrans"] if info else None
        reader, writer = await asyncio.open_connection(
            sock=sock, ssl=common.client_ssl_context(ca), server_hostname=common.SERVER_NAME)
    except BaseException:
        sock.close()
        raise
    try:
        rec["t_secure"] = now()
        writer.write(f"GET {path} HTTP/1.1\r\nHost: {common.SERVER_NAME}\r\n"
                     f"Connection: close\r\n\r\n".encode())
        status = await reader.readline()
        rec["status"] = int(status.split()[1]) if status else None
        length = None
        while True:
            line = await reader.readline()
            if line in (b"\r\n", b"\n", b""):
                break
            k, _, v = line.decode("latin-1").partition(":")
            if k.strip().lower() == "content-length":
                length = int(v)
        rec["t_headers"] = now()
        got = 0
        while length is None or got < length:
            data = await reader.read(65536)
            if not data:
                break
            got += len(data)
            if on_data:
                on_data(len(data))
        rec["t_done"] = now()  # last body byte; connection teardown is not timed
        return got
    finally:
        writer.close()
        try:
            await asyncio.wait_for(writer.wait_closed(), 2)
        except Exception:  # noqa: BLE001
            pass


# =============================================================== QUIC side
def _h3_client_class():
    from aioquic.asyncio import QuicConnectionProtocol
    from aioquic.h3.connection import H3Connection
    from aioquic.h3.events import DataReceived, HeadersReceived

    class H3Client(QuicConnectionProtocol):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self._http = H3Connection(self._quic)
            self._done: dict[int, asyncio.Future] = {}
            self._state: dict[int, dict] = {}

        def get(self, path: str, rec: dict, on_data=None) -> asyncio.Future:
            sid = self._quic.get_next_available_stream_id()
            self._http.send_headers(sid, [
                (b":method", b"GET"), (b":scheme", b"https"),
                (b":authority", common.SERVER_NAME.encode()), (b":path", path.encode())],
                end_stream=True)
            fut = asyncio.get_running_loop().create_future()
            self._done[sid] = fut
            self._state[sid] = {"rec": rec, "got": 0, "on_data": on_data}
            self.transmit()
            return fut

        def quic_event_received(self, event) -> None:
            for ev in self._http.handle_event(event):
                st = self._state.get(getattr(ev, "stream_id", -1))
                if st is None:
                    continue
                if isinstance(ev, HeadersReceived):
                    st["rec"]["status"] = int(dict(ev.headers).get(b":status", b"0"))
                    st["rec"]["t_headers"] = now()
                elif isinstance(ev, DataReceived):
                    st["got"] += len(ev.data)
                    if st["on_data"]:
                        st["on_data"](len(ev.data))
                if getattr(ev, "stream_ended", False):
                    fut = self._done.pop(ev.stream_id, None)
                    if fut and not fut.done():
                        fut.set_result(st["got"])

    return H3Client


async def quic_get(path: str, ca: Path, *, on_data=None, rec: dict | None = None,
                   host: str = common.SERVER_IP, port: int = common.QUIC_PORT) -> int:
    from aioquic.asyncio import connect

    rec = rec if rec is not None else {}
    cfg = common.quic_configuration(is_client=True, ca=ca, cc=rec.pop("_cc", "cubic"))
    async with connect(host, port, configuration=cfg, create_protocol=_h3_client_class()) as c:
        rec["t_secure"] = now()
        got = await c.get(path, rec, on_data)
        # Last body byte. Leaving the context closes the connection and waits out the
        # RFC 9000 draining period (3 x PTO); that teardown is not part of the download.
        rec["t_done"] = now()
        rec["client_quic"] = common.quic_counters(c._quic)
        return got


# ==================================================================== bulk
async def run_bulk(args) -> None:
    await asyncio.sleep(max(0.0, args.origin + args.start - now()))
    bins: dict[int, int] = {}

    def on_data(n: int) -> None:
        b = int((now() - args.origin) / BIN_S)
        bins[b] = bins.get(b, 0) + n

    rec: dict = {"transport": args.transport, "flow": args.flow, "t_start": now() - args.origin}
    path = f"/bulk?id={args.flow}&duration_s={args.duration}"
    try:
        if args.transport == "tcp":
            got = await tcp_get(path, args.ca, on_data=on_data, rec=rec)
        else:
            rec["_cc"] = args.cc
            got = await asyncio.wait_for(
                quic_get(path, args.ca, on_data=on_data, rec=rec), args.duration + 30)
        rec["outcome"] = "ok"
    except Exception as exc:  # noqa: BLE001
        got = sum(bins.values())
        rec["outcome"] = f"error:{type(exc).__name__}:{exc}"
    rec["t_end"] = now() - args.origin
    rec["body_bytes"] = got
    rec["bin_s"] = BIN_S
    rec["bins"] = [bins.get(i, 0) for i in range(max(bins) + 1)] if bins else []
    for k in ("t_connected", "t_secure", "t_headers", "t_done"):
        if k in rec:
            rec[k] -= args.origin
    args.out.write_text(json.dumps(rec))


# =================================================================== short
async def one_short(i: int, transport: str, args, log: JsonlWriter) -> None:
    sched = args.origin + args.start + i * args.interval
    await asyncio.sleep(max(0.0, sched - now()))
    t0 = now()
    rec: dict = {"i": i, "id": f"s{i}", "transport": transport,
                 "scheduled_s": sched - args.origin, "late_s": t0 - sched}
    path = f"/short?id=s{i}&size={args.size}"
    try:
        if transport == "tcp":
            coro = tcp_get(path, args.ca, rec=rec)
        else:
            rec["_cc"] = args.cc
            coro = quic_get(path, args.ca, rec=rec)
        got = await asyncio.wait_for(coro, args.timeout)
        rec["body_bytes"] = got
        rec["outcome"] = "ok" if got == args.size and rec.get("status") == 200 else "short_body"
    except asyncio.TimeoutError:
        rec["outcome"] = "timeout"
    except Exception as exc:  # noqa: BLE001
        rec["outcome"] = f"error:{type(exc).__name__}"
    t1 = now()
    # Completion time = request start to last body byte (D3 definition). Failures use the
    # time at which they were detected.
    rec["elapsed_ms"] = ((rec["t_done"] if rec.get("outcome") == "ok" else t1) - t0) * 1000
    rec["teardown_ms"] = (t1 - rec["t_done"]) * 1000 if "t_done" in rec else None
    for k in ("t_connected", "t_secure", "t_headers", "t_done"):
        if k in rec:
            rec[k.replace("t_", "") + "_ms"] = (rec.pop(k) - t0) * 1000
    rec.pop("_cc", None)
    log.write(rec)


async def run_short(args) -> None:
    log = JsonlWriter(args.out)
    order = args.transports.split(",")
    tasks = [asyncio.ensure_future(one_short(i, order[i % len(order)], args, log))
             for i in range(args.count)]
    await asyncio.gather(*tasks)
    log.close()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("bulk", "short"):
        s = sub.add_parser(name)
        s.add_argument("--origin", type=float, required=True)
        s.add_argument("--ca", type=Path, required=True)
        s.add_argument("--out", type=Path, required=True)
        s.add_argument("--cc", default="cubic")
    b = sub.choices["bulk"]
    b.add_argument("--transport", choices=["tcp", "quic"], required=True)
    b.add_argument("--flow", default="bulk")
    b.add_argument("--start", type=float, default=0.0)
    b.add_argument("--duration", type=float, default=70.0)
    s = sub.choices["short"]
    s.add_argument("--transports", default="tcp,quic", help="rotation, request i uses item i %% n")
    s.add_argument("--count", type=int, default=100)
    s.add_argument("--start", type=float, default=10.0)
    s.add_argument("--interval", type=float, default=0.5)
    s.add_argument("--size", type=int, default=65536)
    s.add_argument("--timeout", type=float, default=10.0)
    args = p.parse_args()
    common.patch_aioquic()
    asyncio.run(run_bulk(args) if args.cmd == "bulk" else run_short(args))


if __name__ == "__main__":
    main()
