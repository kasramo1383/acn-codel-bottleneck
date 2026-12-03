"""Real loopback integration tests for standalone and coordinated client runs."""

import csv
from dataclasses import replace
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import Mock, patch

from netbench.clients import bulk, short
from netbench.core.contracts import PluginResult, RunStatus
from netbench.core.runner import execute
from netbench.core.runtime import CancellationFlag
from netbench.server import Handler, TrafficServer


class ObservedHandler(Handler):
    def short(self, params):
        self.server.short_started.set()
        if self.server.delay_short:
            params["delay_ms"] = "300"
        super().short(params)

    def bulk(self, params):
        self.server.bulk_started.set()
        if self.server.fail_bulk:
            self.reply(503, b"unavailable", "error")
        else:
            super().bulk(params)


class CliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.log_path = self.root / "server.csv"
        log = self.log_path.open("w", newline="", encoding="utf-8")
        self.addCleanup(log.close)
        self.server = TrafficServer(("127.0.0.1", 0), log)
        self.server.RequestHandlerClass = ObservedHandler
        self.server.daemon_threads = False
        self.server.short_started = Event()
        self.server.bulk_started = Event()
        self.server.fail_bulk = False
        self.server.delay_short = False
        thread = Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.short_args = ["--request-count", "4", "--interval-s", "0.03",
                           "--start-delay-s", "0.03"]
        self.bulk_args = ["--load", "light", "--warmup-s", "0.04",
                          "--measurement-seconds", "0.2", "--duration-s", "0.4",
                          "--close-tolerance-s", "0.08", "--timeout-s", "0.3"]

    def command(self, *args):
        return [sys.executable, "-m", "netbench", *args,
                "--server-url", self.url, "--results-dir", str(self.root / "results")]

    def invoke(self, *args, expected=0):
        process = subprocess.run(self.command(*args), capture_output=True,
                                 text=True, timeout=5)
        self.assertEqual(process.returncode, expected, process.stderr)
        directory = Path(process.stdout.strip())
        self.assertTrue(directory.is_dir(), process.stdout)
        return directory, json.loads((directory / "summary.json").read_text())

    def rows(self, path):
        with path.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def start_process(self, *args):
        process = subprocess.Popen(self.command(*args), stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)

        def cleanup():
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=5)

        self.addCleanup(cleanup)
        return process

    def interrupted_summary(self, process):
        stdout, stderr = process.communicate(timeout=3)
        self.assertEqual(process.returncode, 130, stderr)
        directory = Path(stdout.strip())
        summary = json.loads((directory / "summary.json").read_text())
        self.assertEqual(summary["status"], "interrupted")
        self.assertIsNone(summary["results"]["first_problem"]["plugin"])
        self.assertEqual(summary["results"]["first_problem"]["stop_reason"], "SIGINT")
        for result in summary["results"]["clients"].values():
            self.assertEqual(result["status"], "interrupted")
        return directory, summary

    def test_run_short(self):
        directory, summary = self.invoke("run", "short", *self.short_args,
                                         "--label", "smoke")
        self.assertEqual(summary["plugin"]["name"], "short")
        self.assertEqual(summary["results"]["success_count"], 4)
        self.assertEqual(len(self.rows(directory / "short_requests.csv")), 4)
        self.assertEqual(summary["config"]["plugin"]["origin_s"],
                         summary["config"]["common"]["start_monotonic"])

    def test_run_bulk(self):
        directory, summary = self.invoke("run", "bulk", *self.bulk_args,
                                         "--server-log", str(self.log_path))
        self.assertEqual(summary["plugin"]["name"], "bulk")
        self.assertEqual(summary["results"]["server_log_check"], "matched")
        self.assertGreater(summary["results"]["body_bytes"], 0)
        self.assertEqual(len(self.rows(directory / "bulk.csv")), 1)
        self.assertEqual(summary["config"]["plugin"]["server_log"], str(self.log_path))

    def test_pair_shared_future_origin_and_overlapping_transfers(self):
        origin = time.monotonic() + 0.5
        directory, summary = self.invoke(
            "pair", *self.short_args, *self.bulk_args, "--start-at", str(origin))
        self.assertEqual(summary["plugin"]["name"], "pair")
        self.assertIsNone(summary["results"]["first_problem"])
        settings = summary["config"]["plugin"]
        self.assertEqual(settings["short"]["origin_s"], origin)
        self.assertEqual(settings["bulk"]["start_monotonic"], origin)
        clients = summary["results"]["clients"]
        self.assertEqual(clients["bulk"]["results"]["start_monotonic"], origin)
        self.assertEqual(clients["short"]["results"]["success_count"], 4)
        records = self.rows(self.log_path)
        bulk_row = next(row for row in records if row["endpoint"] == "/bulk")
        bulk_start = self.server.started + float(bulk_row["received_s"])
        bulk_end = self.server.started + float(bulk_row["finished_s"])
        self.assertGreaterEqual(bulk_start, origin - 0.001)
        short_rows = self.rows(directory / "short_requests.csv")
        for row in short_rows:
            started = origin + float(row["started_s"])
            self.assertGreaterEqual(started, origin + float(row["scheduled_s"]))
            self.assertLess(started, bulk_end)
            request = next(record for record in records
                           if record["request_id"] == row["request_id"])
            received = self.server.started + float(request["received_s"])
            self.assertGreaterEqual(received, started - 0.001)
            self.assertLess(received - started, 0.15)
            self.assertEqual(row["run_id"], summary["run_id"])

    def test_pair_without_explicit_origin(self):
        _, summary = self.invoke("pair", *self.short_args, *self.bulk_args)
        self.assertEqual(summary["status"], "success")
        settings = summary["config"]["plugin"]
        self.assertEqual(settings["short"]["origin_s"], settings["bulk"]["start_monotonic"])

    def test_signal_cancels_both_inflight(self):
        self.server.delay_short = True
        process = self.start_process("pair", *self.short_args, *self.bulk_args,
                                     "--duration-s", "2")
        self.assertTrue(self.server.bulk_started.wait(2))
        self.assertTrue(self.server.short_started.wait(2))
        process.send_signal(signal.SIGINT)
        _, summary = self.interrupted_summary(process)
        result = summary["results"]["clients"]["short"]["results"]
        self.assertGreater(result["cancelled_count"], 0)
        self.assertEqual(result["failure_count"], 0)

    def test_signal_before_future_origin_sends_no_requests(self):
        process = self.start_process("pair", *self.short_args, *self.bulk_args,
                                     "--start-at", str(time.monotonic() + 10))
        deadline = time.monotonic() + 2
        while not list((self.root / "results").glob("*/bulk.csv")):
            self.assertIsNone(process.poll())
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)
        process.send_signal(signal.SIGINT)
        _, summary = self.interrupted_summary(process)
        self.assertFalse(self.server.bulk_started.is_set())
        self.assertFalse(self.server.short_started.is_set())
        self.assertEqual(summary["results"]["clients"]["short"]["results"]
                         ["never_started_count"], 4)

    def test_bulk_failure_cancels_short_and_preserves_first_problem(self):
        self.server.fail_bulk = True
        started = time.monotonic()
        _, summary = self.invoke("pair", *self.short_args, *self.bulk_args,
                                 "--start-delay-s", "10", expected=1)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(summary["status"], "invalid")
        first = summary["results"]["first_problem"]
        self.assertEqual(first["plugin"], "bulk")
        self.assertEqual(first["stop_reason"], "bulk_ended_early")
        self.assertEqual(summary["results"]["clients"]["short"]["status"], "interrupted")
        self.assertFalse(self.server.short_started.is_set())

    def configs(self):
        return {"short": short.ShortConfig(server_url=self.url, request_count=2,
                                            interval_s=0.01, start_delay_s=0.02),
                "bulk": bulk.BulkConfig(server_url=self.url, load="light",
                                        warmup_s=0.04, measurement_seconds=0.2,
                                        duration_s=2, close_tolerance_s=0.08)}

    def test_short_output_exception_cancels_bulk(self):
        plugin = short.get_plugin()

        def fail_output(context, config):
            sink = Mock()
            sink.emit.side_effect = OSError("disk failure")
            return plugin.run(replace(context, output=sink), config)

        directory, result = execute(
            (replace(plugin, run=fail_output), bulk.get_plugin()), self.configs(),
            results_dir=self.root / "results")
        self.assertTrue(self.server.bulk_started.is_set())
        self.assertTrue(self.server.short_started.is_set())
        self.assertEqual(result.status, RunStatus.FAILED)
        self.assertEqual(result.results["first_problem"]["plugin"], "short")
        clients = result.results["clients"]
        self.assertEqual(clients["short"]["results"]["exception_type"], "OSError")
        self.assertEqual(clients["bulk"]["status"], "interrupted")
        self.assertEqual(json.loads((directory / "summary.json").read_text())
                         ["status"], "failed")

    def test_client_interruption_cancels_peer(self):
        plugin = short.get_plugin()

        def interrupted(context, config):
            result = plugin.run(context, config)
            return replace(result, status=RunStatus.INTERRUPTED, stop_reason="client_stop")

        _, result = execute((replace(plugin, run=interrupted), bulk.get_plugin()),
                            self.configs(), results_dir=self.root / "results")
        self.assertEqual(result.status, RunStatus.INTERRUPTED)
        self.assertEqual(result.results["first_problem"]["plugin"], "short")
        self.assertEqual(result.results["clients"]["bulk"]["status"], "interrupted")

    def test_precancelled_pair(self):
        flag = CancellationFlag()
        flag.cancel("before_run")
        _, result = execute((short.get_plugin(), bulk.get_plugin()), self.configs(),
                            results_dir=self.root / "results", cancellation=flag)
        self.assertEqual(result.status, RunStatus.INTERRUPTED)
        self.assertIsNone(result.results["first_problem"]["plugin"])
        self.assertFalse(self.server.bulk_started.is_set())
        self.assertFalse(self.server.short_started.is_set())

class CliParserTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.url = "http://127.0.0.1:8080"

    command = CliTests.command

    def test_invalid_cli_config_creates_no_run(self):
        for options in (("--start-at", "nan"), ("--start-at", "inf"),
                        ("--request-count", "-1"), ("--origin-s", "1"),
                        ("--start-monotonic", "1")):
            with self.subTest(options=options):
                result = subprocess.run(self.command("pair", *options),
                                        capture_output=True, text=True, timeout=3)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse((self.root / "results").exists())

    def test_plugins_supply_cli_options(self):
        from netbench.__main__ import main

        short_parser = Mock(wraps=short.configure_parser)
        bulk_parser = Mock(wraps=bulk.configure_parser)
        short_spec = replace(short.get_plugin(), configure_parser=short_parser)
        bulk_spec = replace(bulk.get_plugin(), configure_parser=bulk_parser)
        with patch.object(short, "get_plugin", return_value=short_spec) as get_short:
            with patch.object(bulk, "get_plugin", return_value=bulk_spec) as get_bulk:
                with self.assertRaises(SystemExit) as stopped:
                    with patch("sys.stdout"):
                        main(["pair", "--help"])
        self.assertEqual(stopped.exception.code, 0)
        get_short.assert_called_once_with()
        get_bulk.assert_called_once_with()
        self.assertEqual(short_parser.call_count, 2)
        self.assertEqual(bulk_parser.call_count, 2)

    def test_parser_builds_typed_configs_and_passes_shared_origin(self):
        from netbench.__main__ import main

        with patch("netbench.__main__.execute", return_value=(
                self.root, PluginResult(RunStatus.SUCCESS))) as run:
            with patch("sys.stdout"):
                code = main(["pair", "--server-url", self.url,
                             "--request-count", "7", "--load", "light",
                             "--server-log", str(self.root / "server.csv"),
                             "--start-at", "123.5"])
        self.assertEqual(code, 0)
        configs = run.call_args.args[1]
        self.assertIsInstance(configs["short"], short.ShortConfig)
        self.assertIsInstance(configs["bulk"], bulk.BulkConfig)
        self.assertEqual(configs["short"].request_count, 7)
        self.assertEqual(configs["bulk"].load, "light")
        self.assertEqual(configs["bulk"].server_log, self.root / "server.csv")
        self.assertEqual(run.call_args.kwargs["start_at"], 123.5)
        self.assertEqual(configs["short"].server_url, configs["bulk"].server_url)

    def test_standalone_origin_aliases(self):
        from netbench.__main__ import main

        for client, option in (("short", "--origin-s"), ("bulk", "--start-monotonic")):
            with self.subTest(client=client):
                with patch("netbench.__main__.execute", return_value=(
                        self.root, PluginResult(RunStatus.SUCCESS))) as run:
                    with patch("sys.stdout"):
                        self.assertEqual(main(["run", client, option, "123.5"]), 0)
                self.assertEqual(len(run.call_args.args[0]), 1)
                self.assertEqual(run.call_args.kwargs["start_at"], 123.5)


if __name__ == "__main__":
    unittest.main()
