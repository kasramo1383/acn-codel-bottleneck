"""Phase 2 traffic server: HTTP/1.1 over TLS/TCP or HTTP/3 over QUIC.

Endpoints (same for both transports):
  GET /short?id=<id>&size=<bytes>     fixed-size object
  GET /bulk?id=<id>&duration_s=<s>    send as fast as the transport allows for <s> seconds

Each finished request is logged as one JSON line with sender-side loss counters:
TCP_INFO for TCP, aioquic recovery counters for QUIC.
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import socket
from pathlib import Path

from . import common
from .common import JsonlWriter, now, parse_target

CHUNK = 16384
QUIC_SEND_BUFFER = 256 * 1024  # bytes queued in aioquic before the bulk sender waits


# ====================================================================== TCP
class TcpServer:
    def __init__(self, log: JsonlWriter) -> None:
        self.log = log

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        sock = writer.get_extra_info("socket")
        t_accept = now()
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        rec: dict = {"transport": "tcp"}
        try:
            line = await asyncio.wait_for(reader.readline(), 30)
            while True:
                h = await asyncio.wait_for(reader.readline(), 30)
                if h in (b"\r\n", b"\n", b""):
                    break
            method, target, _ = line.decode("latin-1").split(" ", 2)
            path, params = parse_target(target)
            rec.update(id=params.get("id"), path=path, t_request=now(), t_accept=t_accept)
            if path == "/short":
                size = int(params.get("size", 65536))
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\n"
                             b"Content-Length: %d\r\nConnection: close\r\n\r\n" % size)
                writer.write(b"x" * size)
                await writer.drain()
                rec["t_written"] = now()
                rec["sent_bytes"] = size
                # The client closes after the full body. Waiting for it means every byte was
                # acknowledged, so TCP_INFO holds the final retransmission count.
                try:
                    await asyncio.wait_for(reader.read(), 30)
                except (asyncio.TimeoutError, ConnectionError, OSError):
                    rec["eof_wait"] = "timeout"
            elif path == "/bulk":
                duration = float(params.get("duration_s", 60))
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\n"
                             b"Connection: close\r\n\r\n")
                chunk = b"b" * CHUNK
                end = now() + duration
                sent = 0
                while now() < end:
                    writer.write(chunk)
                    sent += CHUNK
                    await writer.drain()
                rec["sent_bytes"] = sent
                rec["t_written"] = now()
            else:
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
            rec["tcp_info"] = common.tcp_info(sock)
            rec["outcome"] = "ok"
        except Exception as exc:  # noqa: BLE001 - logged, never fatal for the server
            rec["outcome"] = f"error:{type(exc).__name__}"
            rec["tcp_info"] = common.tcp_info(sock) if sock else None
        finally:
            rec["t_closed"] = now()
            self.log.write(rec)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass


async def serve_tcp(args, log: JsonlWriter) -> None:
    ctx = common.server_ssl_context(args.cert, args.key)
    srv = TcpServer(log)
    server = await asyncio.start_server(srv.handle, args.bind, args.port, ssl=ctx, backlog=128)
    print(f"ready tcp {args.bind}:{args.port}", flush=True)
    async with server:
        await stop_event().wait()


# ===================================================================== QUIC
# Connections not yet terminated. A closed connection is only reported as terminated after
# its draining period (3 x PTO), so connections still open at shutdown are flushed then.
LIVE: set = set()

def make_quic_protocol(log: JsonlWriter):
    from aioquic.asyncio import QuicConnectionProtocol
    from aioquic.h3.connection import H3Connection
    from aioquic.h3.events import HeadersReceived
    from aioquic.quic.events import ConnectionTerminated, ProtocolNegotiated

    class H3Server(QuicConnectionProtocol):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self._http: H3Connection | None = None
            self._t_accept = now()
            self._requests: list[dict] = []
            self._tasks: set[asyncio.Task] = set()
            LIVE.add(self)

        def quic_event_received(self, event) -> None:
            if isinstance(event, ProtocolNegotiated):
                self._http = H3Connection(self._quic)
            elif isinstance(event, ConnectionTerminated):
                self.flush("terminated")
                for t in self._tasks:
                    t.cancel()
                return
            if self._http is None:
                return
            for ev in self._http.handle_event(event):
                if isinstance(ev, HeadersReceived):
                    self._on_request(ev)

        def flush(self, how: str) -> None:
            """Log this connection's requests with its loss counters (once)."""
            counters = common.quic_counters(self._quic)
            for rec in self._requests:
                rec["quic"] = counters
                rec["t_closed"] = now()
                rec["closed"] = how
                log.write(rec)
            self._requests.clear()
            LIVE.discard(self)

        def _on_request(self, ev) -> None:
            headers = dict(ev.headers)
            path, params = parse_target(headers.get(b":path", b"/").decode())
            sid = ev.stream_id
            rec = {"transport": "quic", "id": params.get("id"), "path": path,
                   "t_accept": self._t_accept, "t_request": now(), "outcome": "ok"}
            self._requests.append(rec)
            if path == "/short":
                size = int(params.get("size", 65536))
                self._http.send_headers(sid, [(b":status", b"200"),
                                              (b"content-length", str(size).encode())])
                self._http.send_data(sid, b"x" * size, end_stream=True)
                rec["sent_bytes"] = size
                rec["t_written"] = now()
                self.transmit()
            elif path == "/bulk":
                self._http.send_headers(sid, [(b":status", b"200")])
                self.transmit()
                task = asyncio.ensure_future(
                    self._bulk(sid, float(params.get("duration_s", 60)), rec))
                self._tasks.add(task)
            else:
                self._http.send_headers(sid, [(b":status", b"404")], end_stream=True)
                self.transmit()

        async def _bulk(self, sid: int, duration: float, rec: dict) -> None:
            chunk = b"b" * CHUNK
            end = now() + duration
            sent = 0
            while now() < end:
                stream = self._quic._streams.get(sid)
                if stream is None:
                    rec["outcome"] = "stream_gone"
                    return
                if len(stream.sender._buffer) < QUIC_SEND_BUFFER:
                    self._http.send_data(sid, chunk, end_stream=False)
                    sent += CHUNK
                    self.transmit()
                    await asyncio.sleep(0)
                else:
                    await asyncio.sleep(0.002)
            self._http.send_data(sid, b"", end_stream=True)
            self.transmit()
            rec["sent_bytes"] = sent
            rec["t_written"] = now()

    return H3Server


async def serve_quic(args, log: JsonlWriter) -> None:
    from aioquic.asyncio import serve

    common.patch_aioquic()
    if args.no_pacing:
        # Ablation: send whenever the congestion window allows, like unpaced Linux CUBIC.
        from aioquic.quic.recovery import QuicPacketPacer
        QuicPacketPacer.next_send_time = lambda self, now: None
    cfg = common.quic_configuration(is_client=False, cert=args.cert, key=args.key, cc=args.cc)
    if args.qlog_dir:
        from aioquic.quic.logger import QuicFileLogger
        args.qlog_dir.mkdir(parents=True, exist_ok=True)
        cfg.quic_logger = QuicFileLogger(str(args.qlog_dir))
    server = await serve(args.bind, args.port, configuration=cfg,
                         create_protocol=make_quic_protocol(log))
    print(f"ready quic {args.bind}:{args.port} cc={args.cc} pacing={not args.no_pacing}", flush=True)
    try:
        await stop_event().wait()
    finally:
        for proto in list(LIVE):
            proto.flush("shutdown")
        server.close()


# ===================================================================== main
_stop: asyncio.Event | None = None


def stop_event() -> asyncio.Event:
    global _stop
    if _stop is None:
        _stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _stop.set)
    return _stop


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--transport", choices=["tcp", "quic"], required=True)
    p.add_argument("--bind", default=common.SERVER_IP)
    p.add_argument("--port", type=int, default=common.TCP_PORT)
    p.add_argument("--cert", type=Path, required=True)
    p.add_argument("--key", type=Path, required=True)
    p.add_argument("--cc", default="cubic", help="QUIC congestion control (aioquic)")
    p.add_argument("--log", type=Path, required=True)
    p.add_argument("--no-pacing", action="store_true", help="disable aioquic's pacer (ablation)")
    p.add_argument("--qlog-dir", type=Path, help="write one qlog per QUIC connection (debugging)")
    args = p.parse_args()
    log = JsonlWriter(args.log)
    try:
        asyncio.run(serve_tcp(args, log) if args.transport == "tcp" else serve_quic(args, log))
    finally:
        log.close()


if __name__ == "__main__":
    main()
