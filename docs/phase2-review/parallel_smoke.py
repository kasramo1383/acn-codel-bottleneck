"""Verify concurrent HTTP/3 requests using the Phase 2 protocols on loopback.

Run from the repository root with phase2/requirements.txt and OpenSSL 3+.
There is no bandwidth shaping here. The only outputs are counts and byte checks.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from contextlib import AsyncExitStack
from pathlib import Path

from aioquic.asyncio import connect, serve

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from phase2 import client, common, server  # noqa: E402
from phase2.campaign import ensure_cert  # noqa: E402

HOST = "127.0.0.1"
REQUESTS = 8
SIZE = 64 * 1024


async def check_layout(n: int, cert: Path, key: Path, log: common.JsonlWriter,
                       *, bulk: bool = False) -> dict[str, int]:
    peers = []

    class ObservedServer(server.make_quic_protocol(log)):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.ids: list[int] = []
            peers.append(self)

        def _on_request(self, event):
            self.ids.append(event.stream_id)
            super()._on_request(event)

    listener = await serve(
        HOST, 0, configuration=common.quic_configuration(is_client=False, cert=cert, key=key),
        create_protocol=ObservedServer,
    )
    try:
        port = listener._transport.get_extra_info("sockname")[1]
        async with AsyncExitStack() as stack:
            sessions = []
            for _ in range(n):
                session = await stack.enter_async_context(connect(
                    HOST, port, configuration=common.quic_configuration(is_client=True, ca=cert),
                    create_protocol=client._h3_client_class(),
                ))
                sessions.append(session)
            ports = {c._transport.get_extra_info("sockname")[1] for c in sessions}
            records = [{} for _ in range(REQUESTS)]
            kind = "bulk" if bulk else "short"
            params = "duration_s=0.15" if bulk else f"size={SIZE}"
            ids = [f"demo-{kind}-{n}-{i}" for i in range(REQUESTS)]
            # get() schedules a request immediately. Submit the full batch before yielding.
            futures = [sessions[i % n].get(f"/{kind}?id={ids[i]}&{params}", record)
                       for i, record in enumerate(records)]
            if any(f.done() for f in futures):
                raise RuntimeError("The requests were not all pending at once")
            received = await asyncio.wait_for(asyncio.gather(*futures), timeout=15)
            valid_sizes = all(v > 0 for v in received) if bulk else received == [SIZE] * REQUESTS
            if not valid_sizes or any(r.get("status") != 200 for r in records):
                raise RuntimeError(f"Unexpected response lengths or status codes in {n} connections")
            seen = [peer.ids for peer in peers]
            if len(ports) != n or len(seen) != n or any(
                len(sids) != REQUESTS // n or len(set(sids)) != len(sids) for sids in seen
            ):
                raise RuntimeError(f"Unexpected stream placement: {seen}, UDP ports {ports}")
            print(f"/{kind}, connections={n}, client UDP ports={len(ports)}, {sum(received)} bytes, "
                  f"request stream IDs per server connection {seen}")
            return dict(zip(ids, received, strict=True))
    finally:
        listener.close()
        # A server can still be draining when the client has already closed.
        await asyncio.gather(*(peer.wait_closed() for peer in peers))


async def main() -> None:
    common.patch_aioquic()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        cert, key = ensure_cert(root)
        log = common.JsonlWriter(root / "requests.jsonl")
        expected = {}
        try:
            for n in (1, 2, 4, 8):
                expected.update(await asyncio.wait_for(check_layout(n, cert, key, log), timeout=30))
            expected.update(await asyncio.wait_for(check_layout(1, cert, key, log, bulk=True), 30))
        finally:
            log.close()
        rows = [json.loads(line) for line in (root / "requests.jsonl").read_text().splitlines()]
        if (len(rows) != len(expected) or any(row["outcome"] != "ok" for row in rows)
                or {r["id"]: r["sent_bytes"] for r in rows} != expected):
            raise RuntimeError("Server logs and downloaded bytes disagree")
        bulk_records = [r for r in rows if r["path"] == "/bulk"]
        if len(bulk_records) != REQUESTS or any(
            r["quic"] != bulk_records[0]["quic"] for r in bulk_records
        ):
            raise RuntimeError("Unexpected bulk connection counters")
        print(f"Verified {len(rows)} responses. The {REQUESTS} bulk rows repeat one connection's counters.")


if __name__ == "__main__":
    asyncio.run(main())
