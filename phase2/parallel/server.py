"""HTTP/3 bulk and numbered-part server. The original TCP server is unchanged."""

from __future__ import annotations

import argparse
import asyncio
import itertools
from collections import deque
from pathlib import Path

from aioquic.asyncio import serve

from .. import common, server
from ..common import JsonlWriter, now, parse_target
from . import BLOCK, PARTS, PART_SIZE, part


def protocol(log, files):
    serial = itertools.count()

    class ParallelServer(server.make_quic_protocol(log)):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.connection = next(serial)
            self.ready = deque()

        def _on_request(self, event):
            path, params = parse_target(dict(event.headers)[b":path"].decode())
            if path not in ("/bulk", "/part"):
                super()._on_request(event)  # Keep the existing short GET handler.
                return
            sid = event.stream_id
            rec = dict(path=path, transport="quic", id=params["id"], stream=sid,
                       connection=self.connection, t_accept=self._t_accept, t_request=now(),
                       peer=self._quic._network_paths[0].addr,
                       sent_bytes=0, outcome="incomplete")
            self._requests.append(rec)
            headers = [(b":status", b"200")]
            if path == "/part":
                rec["part"] = int(params["index"])
                headers.append((b"content-length", str(PART_SIZE).encode()))
            else:
                rec["end"] = rec["t_request"] + float(params["duration_s"])
            self._http.send_headers(sid, headers)
            self.transmit()
            if not self.ready:
                task = asyncio.create_task(self.send_bodies())
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
            self.ready.append(rec)

        async def send_bodies(self):
            # One producer and one outstanding-byte budget per connection. Rotate
            # after every block. Include unacknowledged bytes from finished streams.
            bulk = b"b" * BLOCK
            while self.ready:
                rec = self.ready[0]
                sid = rec["stream"]
                if sid not in self._quic._streams:
                    rec["outcome"] = "stream_gone"
                    self.ready.popleft()
                    continue
                pos = rec["sent_bytes"]
                done = "end" in rec and now() >= rec["end"]
                chunk = b""
                if not done:
                    buffered = sum(len(s.sender._buffer) for s in self._quic._streams.values())
                    # Leave room for the HTTP/3 DATA frame header.
                    if buffered + BLOCK + 8 > server.QUIC_SEND_BUFFER:
                        await asyncio.sleep(0.002)
                        continue
                    if "part" in rec:
                        chunk = files[rec["part"]][pos:pos + BLOCK]
                        done = pos + len(chunk) == PART_SIZE
                    else:
                        chunk = bulk
                    rec["sent_bytes"] += len(chunk)
                self._http.send_data(sid, chunk, end_stream=done)
                self.transmit()
                if done:
                    rec.update(t_written=now(), outcome="ok")
                    self.ready.popleft()
                else:
                    self.ready.rotate(-1)
                await asyncio.sleep(0)

    return ParallelServer


async def run(args):
    common.patch_aioquic()
    cfg = common.quic_configuration(is_client=False, cert=args.cert, key=args.key)
    files = [part(i) for i in range(PARTS)] if args.files else []
    log = JsonlWriter(args.log)
    listener = await serve(common.SERVER_IP, common.QUIC_PORT, configuration=cfg,
                           create_protocol=protocol(log, files))
    print("ready parallel quic", flush=True)
    try:
        await server.stop_event().wait()
    finally:
        for peer in list(server.LIVE):
            peer.flush("shutdown")
        listener.close()
        log.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cert", "key", "log"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--files", action="store_true")
    asyncio.run(run(parser.parse_args()))
