"""A's QUIC server (phase2.parallel.server), with every packet labelled "background".

The label is on in every run, so the packets are the same and only the router rule changes.
"""
import argparse
import asyncio
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from phase2.parallel import server  # noqa: E402

LOWER_EFFORT = 1 << 2  # DSCP 1 in the upper six bits of the DS field
original_serve = server.serve


async def serve(*args, **kwargs):
    listener = await original_serve(*args, **kwargs)
    sock = listener._transport.get_extra_info("socket")
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_TOS, LOWER_EFFORT)
    return listener


if __name__ == "__main__":
    server.serve = serve
    p = argparse.ArgumentParser()
    for name in ("cert", "key", "log"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--files", action="store_true")
    asyncio.run(server.run(p.parse_args()))
