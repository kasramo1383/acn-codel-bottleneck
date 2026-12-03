import asyncio
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

from netbench.clients.short import ShortConfig, _one, validate
from netbench.core.runtime import CancellationFlag, SystemClock


class ShortIdentityTests(unittest.IsolatedAsyncioTestCase):
    async def test_attempt_prefix_matches_wire_and_csv_id(self):
        identities = []
        for prefix in ("attempt /&?-", "next-"):
            reader = asyncio.StreamReader()
            reader.feed_data(b"HTTP/1.1 200 OK\r\nContent-Length: 65536\r\n\r\n" + b"x" * 65536)
            reader.feed_eof()
            writer = Mock(drain=AsyncMock(), wait_closed=AsyncMock())
            clock = SystemClock()
            context = SimpleNamespace(clock=clock, cancellation=CancellationFlag())
            config = ShortConfig(start_delay_s=0, request_id_prefix=prefix)
            with patch("netbench.clients.short.asyncio.open_connection", new=AsyncMock(
                    return_value=(reader, writer))):
                row = await _one(context, config, clock.monotonic(), 0)
            self.assertEqual(row["status"], "success")
            self.assertEqual(row["request_id"], prefix + "s0")
            path = writer.write.call_args.args[0].decode("ascii").split()[1]
            self.assertEqual(parse_qs(urlsplit(path).query),
                             {"id": [row["request_id"]], "size": ["65536"]})
            identities.append(row["request_id"])
        self.assertNotEqual(*identities)

    def test_prefix_validation(self):
        for prefix in (None, 42, False):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                validate(replace(ShortConfig(), request_id_prefix=prefix))
