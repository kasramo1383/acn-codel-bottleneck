"""Short real-TCP bulk tests, including the project traffic server and core sink."""

from argparse import ArgumentParser
import csv
from dataclasses import asdict, replace
import json
import logging
from pathlib import Path
import socket
import struct
import tempfile
import threading
import time
import unittest
from urllib.parse import parse_qs

from netbench.clients.bulk import BulkConfig, get_plugin, run, validate
from netbench.core.contracts import RunContext, RunStatus
from netbench.core.output import OutputWriter
from netbench.core.runtime import CancellationFlag, SystemClock
from netbench.server import Handler, TrafficServer


class FaultHandler(Handler):
    def bulk(self, params):
        mode = self.server.mode
        if mode == "status":
            self.reply(503, b"unavailable", "error")
        elif mode == "silent":
            self.head(200, None)
            time.sleep(0.9)
        elif mode == "reset":
            self.head(200, None)
            self.send(1024)
            time.sleep(0.03)
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                       struct.pack("ii", 1, 0))
            self.rfile.close()
            self.connection.close()
            self.close_connection = True
        else:
            params["duration_s"] = "0.03" if mode == "early" else "0.26"
            super().bulk(params)


class BulkTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.log_path = self.root / "server.csv"
        log = self.log_path.open("w", newline="", encoding="utf-8")
        self.addCleanup(log.close)
        self.server = TrafficServer(("127.0.0.1", 0), log)
        self.server.daemon_threads = False
        thread = threading.Thread(target=self.server.serve_forever,
                                  args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.config = BulkConfig(
            server_url=f"http://127.0.0.1:{self.server.server_port}",
            load="light", warmup_s=0.05, measurement_seconds=0.2,
            duration_s=0.4, close_tolerance_s=0.08, timeout_s=0.25)
        self.cancel = CancellationFlag()

    def execute(self, config=None):
        config = config or self.config
        settings = asdict(config)
        if settings["server_log"] is not None:
            settings["server_log"] = str(settings["server_log"])
        writer = OutputWriter(get_plugin(), results_dir=self.root / "results",
                              plugin_config=settings)
        ctx = RunContext(
            run_id=writer.run_id,
            common_config={},
            clock=SystemClock(),
            cancellation=self.cancel,
            output=writer,
            logger=logging.getLogger("bulk-test"),
            artifact_dir=writer.artifact_dir,
        )
        result = run(ctx, config)
        writer.finalize(result, warnings=result.results["warnings"])
        summary = json.loads((writer.artifact_dir / "summary.json").read_text())
        with (writer.artifact_dir / "bulk.csv").open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["run_id"], writer.run_id)
        self.assertEqual(summary["results"], result.results)
        return result, rows[0], summary

    def fault(self, mode):
        self.server.mode = mode
        self.server.RequestHandlerClass = FaultHandler

    def test_light_body_windows_drain_and_server_cross_check(self):
        result, row, summary = self.execute(
            replace(self.config, server_log=self.log_path))
        self.assertEqual(result.status, RunStatus.SUCCESS)
        metrics = result.results
        self.assertEqual(metrics["server_log_check"], "matched")
        self.assertGreater(metrics["total_received_bytes"], metrics["body_bytes"])
        self.assertGreater(metrics["body_bytes"], metrics["post_warmup_body_bytes"])
        self.assertAlmostEqual(metrics["overall_goodput_mbps"], 5, delta=0.7)
        self.assertAlmostEqual(metrics["post_warmup_goodput_mbps"], 5, delta=0.7)
        self.assertAlmostEqual(metrics["overall_goodput_mbps"],
                               8 * metrics["body_bytes"] / 0.2 / 1e6)
        self.assertAlmostEqual(metrics["post_warmup_goodput_mbps"],
                               8 * metrics["post_warmup_body_bytes"] / 0.15 / 1e6)
        self.assertEqual(summary["warnings"], [])
        self.assertGreaterEqual(float(row["elapsed_s"]), 0.4)
        with self.log_path.open(newline="") as handle:
            (logged,) = list(csv.DictReader(handle))
        query = parse_qs(logged["query"])
        self.assertEqual(query["rate_mbps"], ["5"])
        self.assertEqual(query["id"], ["bulk"])
        self.assertEqual(query["duration_s"], ["0.4"])

    def test_heavy_is_unpaced_and_uses_one_request(self):
        result, _, _ = self.execute(replace(self.config, load="heavy"))
        self.assertEqual(result.status, RunStatus.SUCCESS)
        self.assertGreater(result.results["body_bytes"], 0)
        with self.log_path.open(newline="") as handle:
            (logged,) = list(csv.DictReader(handle))
        self.assertNotIn("rate_mbps", parse_qs(logged["query"]))

    def test_early_eof_invalidates_both_metrics(self):
        self.fault("early")
        result, row, _ = self.execute()
        self.assertEqual(result.status, RunStatus.INVALID)
        self.assertEqual(result.stop_reason, "bulk_ended_early")
        self.assertIsNone(result.results["overall_goodput_mbps"])
        self.assertIsNone(result.results["post_warmup_goodput_mbps"])
        self.assertEqual(row["overall_goodput_mbps"], "\\N")

    def test_eof_after_measurement_preserves_metrics_with_warning(self):
        self.fault("after")
        result, _, summary = self.execute()
        self.assertEqual(result.status, RunStatus.SUCCESS)
        self.assertIsNotNone(result.results["post_warmup_goodput_mbps"])
        self.assertEqual(summary["warnings"], ["early_eof"])

    def test_non_200_and_reset_are_invalid(self):
        for mode in ("status", "reset"):
            with self.subTest(mode=mode):
                self.fault(mode)
                result, _, _ = self.execute()
                self.assertEqual(result.status, RunStatus.INVALID)
                self.assertEqual(result.stop_reason, "bulk_ended_early")
                self.assertIsNone(result.results["overall_goodput_mbps"])
                self.assertIsNotNone(result.results["connection_error"])

    def test_cancellation_interrupts_silent_socket(self):
        self.fault("silent")
        timer = threading.Timer(0.06, self.cancel.cancel, args=("test stop",))
        timer.start()
        self.addCleanup(timer.join)
        started = time.monotonic()
        result, _, _ = self.execute()
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertEqual(result.status, RunStatus.INTERRUPTED)
        self.assertEqual(result.results["cancellation_reason"], "test stop")
        self.assertIsNone(result.results["post_warmup_goodput_mbps"])

    def test_silent_socket_has_bounded_deadline(self):
        self.fault("silent")
        started = time.monotonic()
        result, _, _ = self.execute()
        self.assertLess(time.monotonic() - started, 0.9)
        self.assertEqual(result.status, RunStatus.INVALID)
        self.assertEqual(result.stop_reason, "bulk_close_timeout")
        self.assertEqual(result.results["overall_goodput_mbps"], 0.0)

    def test_cancelled_before_start_sends_no_request(self):
        self.cancel.cancel()
        result, _, _ = self.execute()
        self.assertEqual(result.status, RunStatus.INTERRUPTED)
        with self.log_path.open(newline="") as handle:
            self.assertEqual(list(csv.DictReader(handle)), [])

    def test_server_log_disagreement_flags_run_but_keeps_metrics(self):
        wrong_log = self.root / "wrong.csv"
        wrong_log.write_text(
            "endpoint,request_id,status,outcome,sent_bytes,received_s,finished_s\n"
            "/bulk,bulk,200,complete,0,0,0.4\n", encoding="utf-8")
        result, _, _ = self.execute(replace(self.config, server_log=wrong_log))
        self.assertEqual(result.status, RunStatus.INVALID)
        self.assertEqual(result.stop_reason, "server_log_mismatch")
        self.assertIsNotNone(result.results["overall_goodput_mbps"])



class BulkConfigTests(unittest.TestCase):
    def test_output_errors_propagate(self):
        class BrokenSink:
            def emit(self, stream, record):
                raise OSError("disk full")

        cancellation = CancellationFlag()
        cancellation.cancel()
        ctx = RunContext(
            run_id="test",
            common_config={},
            clock=SystemClock(),
            cancellation=cancellation,
            output=BrokenSink(),
            logger=logging.getLogger("bulk-test"),
            artifact_dir=Path("."),
        )
        with self.assertRaisesRegex(OSError, "disk full"):
            run(ctx, BulkConfig())


    def test_validation_and_parser_defaults(self):
        parser = ArgumentParser()
        get_plugin().configure_parser(parser)
        self.assertEqual(BulkConfig(**vars(parser.parse_args([]))), BulkConfig())
        validate(BulkConfig())
        for changes in ({"warmup_s": True}, {"measurement_seconds": float("nan")},
                        {"warmup_s": 110}, {"duration_s": 100},
                        {"chunk_size": 0}, {"chunk_size": True},
                        {"load": "medium"}, {"timeout_s": 0},
                        {"server_url": "https://localhost"},
                        {"server_url": "http://localhost/bulk"},
                        {"server_url": "http://localhost:0"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(replace(BulkConfig(), **changes))


if __name__ == "__main__":
    unittest.main()
