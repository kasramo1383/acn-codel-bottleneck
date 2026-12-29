"""phase2.parallel.client, with a chosen file size per connection, for TCP downloads."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from phase2.parallel import client  # noqa: E402

SIZE = int(sys.argv.pop(1))


class FileResponse(client.Response):
    def __init__(self, args, index, conn):
        super().__init__(args, index, conn)
        self.expected = memoryview(b"x" * SIZE)
        self.path = self.rec["path"] = f"/short?id={args.user}{index}&size={SIZE}"


if __name__ == "__main__":
    client.Response = FileResponse
    p = client.argparse.ArgumentParser()
    for name, kind in (("out", Path), ("ca", Path), ("origin", float), ("source", str),
                       ("user", str), ("protocol", str), ("kind", str), ("connections", int),
                       ("requests", int), ("duration", float)):
        p.add_argument("--" + name, type=kind, required=True)
    asyncio.run(client.run(p.parse_args()))
