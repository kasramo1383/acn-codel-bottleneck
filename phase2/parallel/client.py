"""One bulk user's concurrent connections, GETs and byte accounting."""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
import time
from pathlib import Path

from aioquic.asyncio import QuicConnectionProtocol, connect
from aioquic.h3.connection import H3Connection
from aioquic.h3.events import DataReceived, HeadersReceived
from aioquic.quic.events import ConnectionTerminated

from .. import common
from ..client import BIN_S
from ..common import now
from . import NEIGHBOR_SIZE, part


class Response:
    def __init__(self, args, index, conn):
        self.origin = args.origin
        self.expected = None
        name = f"{args.user}{index}"
        if args.kind == "steady":
            self.path = f"/bulk?id={name}&duration_s={args.duration}"
        elif args.user == "A":
            self.expected = memoryview(part(index))
            self.path = f"/part?id={name}&index={index}"
        else:
            self.expected = memoryview(b"x" * NEIGHBOR_SIZE)
            self.path = f"/short?id={name}&size={NEIGHBOR_SIZE}"
        self.rec = dict(id=name, user=args.user, protocol=args.protocol, connection=conn,
                        index=index, path=self.path, outcome="incomplete", body_bytes=0,
                        bin_s=BIN_S, bins=[], correct=True)

    def start(self, stream=None):
        self.rec.update(stream=stream, start=now() - self.origin)

    def receive(self, data: bytes):
        if not data:
            return
        t = now() - self.origin
        r = self.rec
        r.setdefault("first", t)
        r["last"] = t
        pos = r["body_bytes"]
        r["body_bytes"] += len(data)
        if self.expected is not None and data != self.expected[pos:pos + len(data)]:
            r["correct"] = False
        bins = r["bins"]
        slot = max(0, int(t / BIN_S))
        if slot >= len(bins):
            bins.extend([0] * (1 + slot - len(bins)))
        bins[slot] += len(data)

    def finish(self):
        r = self.rec
        r["ended"] = now() - self.origin
        ok = r.get("status") == 200 and r["correct"] and r["body_bytes"] > 0
        if self.expected is not None:
            ok &= len(self.expected) == r["body_bytes"] == r.get("length")
        r["outcome"] = "ok" if ok else "bad_response"


class H3Transfers(QuicConnectionProtocol):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.http = H3Connection(self._quic)
        self.waiting = {}

    def request(self, response):
        sid = self._quic.get_next_available_stream_id()
        future = asyncio.get_running_loop().create_future()
        self.waiting[sid] = (response, future)
        response.start(sid)
        self.http.send_headers(sid, [(b":method", b"GET"), (b":scheme", b"https"),
                                    (b":authority", common.SERVER_NAME.encode()),
                                    (b":path", response.path.encode())], end_stream=True)
        self.transmit()
        return future

    def quic_event_received(self, event):
        if isinstance(event, ConnectionTerminated):
            for _, future in self.waiting.values():
                if not future.done():
                    future.set_exception(ConnectionError(str(event.error_code)))
            self.waiting.clear()
            return
        for item in self.http.handle_event(event):
            sid = getattr(item, "stream_id", None)
            if sid not in self.waiting:
                continue
            response, future = self.waiting[sid]
            if isinstance(item, HeadersReceived):
                fields = dict(item.headers)
                response.rec.update(status=int(fields[b":status"]),
                                    length=int(fields.get(b"content-length", -1)))
            elif isinstance(item, DataReceived):
                response.receive(item.data)
            if getattr(item, "stream_ended", False):
                self.waiting.pop(sid)
                response.finish()
                if not future.done():
                    future.set_result(None)


async def release(conn, origin, sock, peer):
    conn.update(local=list(sock[:2]), remote=list(peer[:2]), ready=now() - origin)
    await asyncio.sleep(max(0, origin - now()))


async def quic_job(args, conn, responses):
    cfg = common.quic_configuration(is_client=True, ca=args.ca)
    async with connect(common.SERVER_IP, common.QUIC_PORT, configuration=cfg,
                       create_protocol=H3Transfers) as c:
        local = c._transport.get_extra_info("sockname")
        # aioquic binds INADDR_ANY. The lab route has one IPv4 source address.
        await release(conn, args.origin, (args.source, local[1]),
                      (common.SERVER_IP, common.QUIC_PORT))
        futures = [c.request(r) for r in responses]
        await asyncio.gather(*futures)
        conn["quic"] = common.quic_counters(c._quic)


async def tcp_job(args, conn, responses):
    response, = responses
    reader, writer = await asyncio.open_connection(
        common.SERVER_IP, common.TCP_PORT, local_addr=(args.source, 0),
        ssl=common.client_ssl_context(args.ca), server_hostname=common.SERVER_NAME)
    try:
        sock = writer.get_extra_info("socket")
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        await release(conn, args.origin, sock.getsockname(), sock.getpeername())
        response.start()
        writer.write((f"GET {response.path} HTTP/1.1\r\nHost: {common.SERVER_NAME}\r\n"
                      "Connection: close\r\n\r\n").encode())
        await writer.drain()
        head = (await reader.readuntil(b"\r\n\r\n")).split(b"\r\n")
        response.rec["status"] = int(head[0].split()[1])
        for h in head[1:]:
            k, _, v = h.partition(b":")
            if k.lower() == b"content-length":
                response.rec["length"] = int(v)
        while response.rec.get("length") != response.rec["body_bytes"]:
            data = await reader.read(65536)
            if not data:
                break
            response.receive(data)
        response.finish()
    finally:
        writer.close()
        await writer.wait_closed()


async def run(args):
    common.patch_aioquic()
    connections = [dict(id=i, user=args.user, protocol=args.protocol)
                   for i in range(args.connections)]
    jobs = [Response(args, i, i % args.connections) for i in range(args.requests)]
    fetch = tcp_job if args.protocol == "tcp" else quic_job
    calls = [fetch(args, c, jobs[c["id"]::args.connections]) for c in connections]
    try:
        await asyncio.wait_for(asyncio.gather(*calls), args.duration + 100)
    finally:
        args.out.write_text(json.dumps(dict(
            user=args.user, connections=connections, requests=[r.rec for r in jobs],
            cpu_s=time.process_time(), exited=now() - args.origin)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ca", type=Path, required=True)
    parser.add_argument("--origin", type=float, required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--user", choices=("A", "B"), required=True)
    parser.add_argument("--protocol", choices=("tcp", "quic"), required=True)
    parser.add_argument("--kind", choices=("steady", "race", "solo"), required=True)
    parser.add_argument("--connections", type=int, required=True)
    parser.add_argument("--requests", type=int, required=True)
    parser.add_argument("--duration", type=float, default=70)
    asyncio.run(run(parser.parse_args()))
