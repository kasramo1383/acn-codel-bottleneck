"""Small, real-socket checks for the D3 short client and core output."""

import csv
from dataclasses import asdict, replace
from io import StringIO
import json
import logging
from pathlib import Path
import socket
from socketserver import BaseRequestHandler, ThreadingTCPServer
from tempfile import TemporaryDirectory
from threading import Thread, Timer
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from netbench.clients.short import SPEC, ShortConfig, request_path, run, validate
from netbench.core.contracts import RunContext, RunStatus
from netbench.core.metrics import p95, p95_timeout_penalized
from netbench.core.output import OutputWriter
from netbench.core.runtime import CancellationFlag, SystemClock
from netbench.server import TrafficServer


class ShortTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.log = StringIO()
        self.server = TrafficServer(("127.0.0.1", 0), self.log)
        self.start_server(self.server)
        self.config = ShortConfig(
            server_url=f"http://127.0.0.1:{self.server.server_port}",
            request_count=3, start_delay_s=0, interval_s=0.01,
        )
        self.flag = CancellationFlag()

    def start_server(self, server):
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01},
                        daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def execute(self, config=None, output_error=False):
        config = self.config if config is None else config
        writer = OutputWriter(SPEC, results_dir=self.root,
                              plugin_config=asdict(config))
        ctx = RunContext(
            writer.run_id, {}, SystemClock(), self.flag, writer,
            logging.getLogger("test.short"), writer.artifact_dir,
        )
        if output_error:
            with patch.object(writer, "emit", side_effect=OSError("disk full")):
                return run(ctx, config)
        result = run(ctx, config)
        writer.finalize(result)
        with (writer.artifact_dir / "short_requests.csv").open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        summary = json.loads((writer.artifact_dir / "summary.json").read_text())
        self.assertEqual(summary["results"], result.results)
        return result, rows

    def test_real_server_success_and_separate_connections(self):
        result, rows = self.execute()
        self.assertEqual(result.status, RunStatus.SUCCESS)
        self.assertEqual(result.results["success_count"], 3)
        self.assertEqual(result.results["failure_count"], 0)
        self.assertEqual([row["request_id"] for row in rows], ["s0", "s1", "s2"])
        self.assertEqual([float(row["scheduled_s"]) for row in rows], [0, 0.01, 0.02])
        samples = []
        for row in rows:
            self.assertEqual(row["status"], "success")
            self.assertEqual(row["body_bytes"], "65536")
            self.assertEqual(row["http_status"], "200")
            self.assertEqual(row["completion_ms"], row["elapsed_ms"])
            self.assertEqual(row["plugin_name"], "short")
            samples.append(float(row["completion_ms"]))
        self.assertEqual(result.results["p95_success_ms"], p95(samples))
        self.assertEqual(result.results["p95_timeout_penalized_ms"], p95(samples))
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            server_rows = list(csv.DictReader(StringIO(self.log.getvalue())))
            if len(server_rows) == 3:
                break
            time.sleep(0.001)
        self.assertEqual(len(server_rows), 3)
        self.assertEqual(len({row["client"] for row in server_rows}), 3)

    def test_attempt_prefix_matches_wire_ids_and_csv_across_runs(self):
        prefix = "attempt /&?-"
        _, rows = self.execute(replace(self.config, request_id_prefix=prefix))
        _, other = self.execute(replace(self.config, request_id_prefix="next-"))
        self.assertEqual([row["request_id"] for row in rows], [prefix + f"s{index}" for index in range(3)])
        self.assertFalse({row["request_id"] for row in rows} & {row["request_id"] for row in other})
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            records = list(csv.DictReader(StringIO(self.log.getvalue())))
            if len(records) == 6:
                break
            time.sleep(0.001)
        self.assertEqual({row["request_id"] for row in records},
                         {row["request_id"] for row in rows + other})

    def test_open_loop_does_not_wait_for_prior_response(self):
        def path(index, fault_trial):
            suffix = "&delay_ms=300" if index == 0 else ""
            return request_path(index, fault_trial) + suffix

        with patch("netbench.clients.short.request_path", side_effect=path):
            result, rows = self.execute()
        self.assertEqual(result.results["success_count"], 3)
        first_end = float(rows[0]["started_s"]) + float(rows[0]["completion_ms"]) / 1000
        self.assertLess(float(rows[2]["started_s"]), first_end)
        self.assertLess(float(rows[2]["started_s"]), 0.2)

    def test_operational_failures_are_measured_not_run_failures(self):
        for query, reason in (("fault=truncate", "early_eof"),
                              ("fault=reset", "reset"),
                              ("fault=error", "http_status"),
                              ("size=12", "wrong_length")):
            with self.subTest(reason=reason):
                with patch("netbench.clients.short.request_path",
                           return_value=f"/short?id=s0&{query}"):
                    result, rows = self.execute(replace(self.config, request_count=1))
                self.assertEqual(result.status, RunStatus.SUCCESS)
                self.assertEqual(result.results["failure_reasons"], {reason: 1})
                self.assertEqual(result.results["failure_rate"], 1)
                self.assertIsNone(result.results["p95_success_ms"])
                self.assertEqual(result.results["p95_timeout_penalized_ms"], 3000)
                self.assertEqual(rows[0]["completion_ms"], r"\N")
                self.assertEqual(rows[0]["reason"], reason)

    def test_timeout_and_partial_elapsed_are_separate_from_penalty(self):
        config = replace(self.config, request_count=1, request_timeout_ms=50)
        with patch("netbench.clients.short.request_path",
                   return_value="/short?size=65536&delay_ms=300"):
            result, rows = self.execute(config)
        self.assertEqual(result.results["failure_reasons"], {"timeout": 1})
        self.assertEqual(result.results["p95_timeout_penalized_ms"], 50)
        self.assertGreaterEqual(float(rows[0]["elapsed_ms"]), 45)
        self.assertLess(float(rows[0]["elapsed_ms"]), 250)

    def test_overall_deadline_does_not_restart_on_each_chunk(self):
        class Trickle(BaseRequestHandler):
            def handle(self):
                self.request.recv(4096)
                self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 65536\r\n\r\n")
                try:
                    for chunk in range(30):
                        self.request.sendall(b"x" * 1024)
                        time.sleep(0.01)
                except OSError:
                    pass

        server = ThreadingTCPServer(("127.0.0.1", 0), Trickle)
        server.daemon_threads = True
        self.start_server(server)
        result, rows = self.execute(replace(
            self.config, request_count=1, request_timeout_ms=70,
            server_url=f"http://127.0.0.1:{server.server_address[1]}",
        ))
        self.assertEqual(result.results["failure_reasons"], {"timeout": 1})
        self.assertGreater(int(rows[0]["body_bytes"]), 0)
        self.assertLess(float(rows[0]["elapsed_ms"]), 250)

    def test_connect_failure(self):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            config = replace(self.config, request_count=1,
                             server_url=f"http://127.0.0.1:{reservation.getsockname()[1]}")
            result, rows = self.execute(config)
        self.assertEqual(result.results["failure_reasons"], {"connect_error": 1})
        self.assertEqual(rows[0]["http_status"], r"\N")

    def test_mixed_success_failure_metrics(self):
        def path(index, fault_trial):
            return request_path(index, fault_trial) + ("&fault=error" if index == 1 else "")

        with patch("netbench.clients.short.request_path", side_effect=path):
            result, rows = self.execute()
        samples = [float(row["completion_ms"]) for row in rows if row["status"] == "success"]
        self.assertEqual(result.results["success_count"], 2)
        self.assertEqual(result.results["failure_count"], 1)
        self.assertEqual(result.results["failure_rate"], 1 / 3)
        self.assertEqual(result.results["p95_timeout_penalized_ms"],
                         p95_timeout_penalized(samples, 1, 3000))

    def test_cancellation_excludes_inflight_and_never_started(self):
        timer = Timer(0.04, self.flag.cancel, args=("test_stop",))
        timer.start()
        self.addCleanup(timer.join)
        with patch("netbench.clients.short.request_path",
                   return_value="/short?size=65536&delay_ms=300"):
            result, rows = self.execute(replace(self.config, interval_s=1))
        self.assertEqual(result.status, RunStatus.INTERRUPTED)
        self.assertEqual(result.stop_reason, "test_stop")
        self.assertEqual(result.results["cancelled_count"], 1)
        self.assertEqual(result.results["never_started_count"], 2)
        self.assertEqual(result.results["failure_count"], 0)
        self.assertIsNone(result.results["p95_timeout_penalized_ms"])
        self.assertEqual(rows[0]["status"], "cancelled")

    def test_pre_cancelled_and_empty_runs(self):
        result, rows = self.execute(replace(self.config, request_count=0))
        self.assertEqual(result.status, RunStatus.SUCCESS)
        self.assertEqual(rows, [])
        self.assertIsNone(result.results["failure_rate"])
        self.flag.cancel("before_start")
        result, rows = self.execute()
        self.assertEqual(result.status, RunStatus.INTERRUPTED)
        self.assertEqual(result.results["never_started_count"], 3)
        self.assertEqual(rows, [])

    def test_late_starts_flag_run(self):
        result, rows = self.execute(replace(
            self.config, request_count=1, origin_s=time.monotonic() - 1,
        ))
        self.assertEqual(result.status, RunStatus.INVALID)
        self.assertEqual(result.stop_reason, "late_starts")
        self.assertEqual(result.results["late_start_count"], 1)
        self.assertGreater(float(rows[0]["start_lateness_ms"]), 100)

    def test_output_errors_propagate(self):
        with self.assertRaisesRegex(OSError, "disk full"):
            self.execute(replace(self.config, request_count=1), output_error=True)

    def test_default_settings_and_fault_rotation(self):
        config = ShortConfig()
        self.assertEqual((config.request_count, config.start_delay_s, config.interval_s,
                          config.request_timeout_ms), (200, 10, 0.5, 3000))
        expected = ({"delay_ms": ["300"]}, {"delay_ms": ["5000"]},
                    {"fault": ["truncate"]}, {"fault": ["reset"]}, {"fault": ["error"]})
        for index in range(200):
            query = parse_qs(urlsplit(request_path(index, True)).query)
            self.assertEqual(query.pop("id"), [f"s{index}"])
            self.assertEqual(query.pop("size"), ["65536"])
            self.assertEqual(query, expected[(index // 20) % 5] if index % 20 == 19 else {})
            self.assertNotIn("fault", request_path(index, False))
            self.assertNotIn("delay_ms", request_path(index, False))

    def test_invalid_config(self):
        for changes in ({"request_count": True}, {"request_count": -1},
                        {"interval_s": float("nan")}, {"start_delay_s": -1},
                        {"request_timeout_ms": 0}, {"origin_s": float("inf")},
                        {"server_url": "https://example.com"},
                        {"server_url": "http://localhost:0"},
                        {"server_url": "http://localhost/path"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(replace(self.config, **changes))


class ShortUnitTests(unittest.TestCase):
    """Exercise core integration even where sandbox policy forbids TCP."""

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = ShortConfig(request_count=3, start_delay_s=0, interval_s=0.005)
        self.flag = CancellationFlag()
        self.requests = []

    execute = ShortTests.execute
    test_default_settings_and_fault_rotation = ShortTests.test_default_settings_and_fault_rotation
    test_invalid_config = ShortTests.test_invalid_config
    def test_late_starts_flag_run(self):
        with self.transport():
            ShortTests.test_late_starts_flag_run(self)

    def test_output_errors_propagate(self):
        with self.transport():
            ShortTests.test_output_errors_propagate(self)
    test_pre_cancelled_and_empty_runs = ShortTests.test_pre_cancelled_and_empty_runs

    def transport(self, *, status=200, length="65536", body_size=65536,
                  delay=0, trickle=False):
        import asyncio

        owner = self

        class Writer:
            closed = False

            def write(self, data):
                owner.requests.append(data)

            async def drain(self):
                pass

            def close(self):
                self.closed = True

        async def connect(*args, **kwargs):
            reader = asyncio.StreamReader()

            async def feed():
                await asyncio.sleep(delay)
                reader.feed_data(
                    f"HTTP/1.1 {status} Response\r\nContent-Length: {length}\r\n\r\n".encode()
                )
                if trickle:
                    for chunk in range(64):
                        reader.feed_data(b"x" * 1024)
                        await asyncio.sleep(0.01)
                else:
                    reader.feed_data(b"x" * body_size)
                reader.feed_eof()

            asyncio.create_task(feed())
            return reader, Writer()

        return patch("netbench.clients.short.asyncio.open_connection", side_effect=connect)

    def test_success_and_connection_close(self):
        with self.transport():
            result, rows = self.execute()
        self.assertEqual(result.status, RunStatus.SUCCESS)
        self.assertEqual(result.results["success_count"], 3)
        self.assertEqual(len(self.requests), 3)
        for request in self.requests:
            self.assertIn(b"Connection: close\r\n", request)
        for row in rows:
            self.assertEqual(row["body_bytes"], "65536")
        samples = [float(row["completion_ms"]) for row in rows]
        self.assertEqual(result.results["p95_success_ms"], p95(samples))

    def test_received_response_determines_failure_reason(self):
        for options, reason in (({"status": 503}, "http_status"),
                                ({"length": "10"}, "wrong_length"),
                                ({"body_size": 32768}, "early_eof")):
            with self.subTest(reason=reason), self.transport(**options):
                result, rows = self.execute(replace(self.config, request_count=1))
                self.assertEqual(result.status, RunStatus.SUCCESS)
                self.assertEqual(result.results["failure_reasons"], {reason: 1})
                self.assertEqual(result.results["p95_timeout_penalized_ms"], 3000)
                self.assertIsNone(result.results["p95_success_ms"])
                self.assertEqual(rows[0]["completion_ms"], r"\N")

    def test_deadline_covers_silence_and_trickling_body(self):
        for options in ({"delay": 0.1}, {"trickle": True}):
            with self.subTest(options=options), self.transport(**options):
                result, rows = self.execute(replace(
                    self.config, request_count=1, request_timeout_ms=35,
                ))
                self.assertEqual(result.results["failure_reasons"], {"timeout": 1})
                self.assertEqual(result.results["p95_timeout_penalized_ms"], 35)
                self.assertLess(float(rows[0]["elapsed_ms"]), 100)
                if options.get("trickle"):
                    self.assertGreater(int(rows[0]["body_bytes"]), 0)

    def test_connection_errors(self):
        for error, reason in ((ConnectionRefusedError(), "connect_error"),
                              (ConnectionResetError(), "reset")):
            with self.subTest(reason=reason):
                with patch("netbench.clients.short.asyncio.open_connection", side_effect=error):
                    result, rows = self.execute(replace(self.config, request_count=1))
                self.assertEqual(result.results["failure_reasons"], {reason: 1})

    def test_overlapping_downloads(self):
        with self.transport(delay=0.08):
            result, rows = self.execute()
        self.assertEqual(result.results["success_count"], 3)
        self.assertLess(float(rows[2]["started_s"]), 0.07)
        self.assertGreater(float(rows[0]["completion_ms"]), 70)

    def test_inflight_cancellation_not_penalized(self):
        timer = Timer(0.03, self.flag.cancel, args=("test_stop",))
        timer.start()
        self.addCleanup(timer.join)
        with self.transport(delay=1):
            result, rows = self.execute(replace(self.config, interval_s=1))
        self.assertEqual(result.status, RunStatus.INTERRUPTED)
        self.assertEqual(result.results["cancelled_count"], 1)
        self.assertEqual(result.results["never_started_count"], 2)
        self.assertEqual(result.results["failure_count"], 0)
        self.assertIsNone(result.results["p95_timeout_penalized_ms"])
