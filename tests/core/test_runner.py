"""Coordinator/output tests that do not need TCP socket permission."""

from dataclasses import replace
import json
from pathlib import Path
import tempfile
from threading import Barrier, Event, Timer
import time
import unittest

from netbench.clients import bulk, short
from netbench.core.contracts import PluginResult, RunStatus
from netbench.core.runner import check_api, execute
from netbench.core.runtime import CancellationFlag


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.configs = {"short": short.ShortConfig(), "bulk": bulk.BulkConfig()}

    def execute(self, short_run, bulk_run, **kwargs):
        return execute((replace(short.get_plugin(), run=short_run),
                        replace(bulk.get_plugin(), run=bulk_run)),
                       self.configs, results_dir=self.root, **kwargs)

    def test_shared_future_origin_and_contexts(self):
        barrier = Barrier(2)
        contexts = []
        origin = time.monotonic() + 0.05

        def run(context, config):
            contexts.append(context)
            barrier.wait(timeout=2)
            self.assertGreaterEqual(context.clock.monotonic(), origin)
            selected = (config.origin_s if isinstance(config, short.ShortConfig)
                        else config.start_monotonic)
            self.assertEqual(selected, origin)
            return PluginResult(RunStatus.SUCCESS, results={"origin": selected})

        directory, result = self.execute(run, run, start_at=origin)
        self.assertEqual(result.status, RunStatus.SUCCESS)
        self.assertEqual(len(contexts), 2)
        for field in ("clock", "cancellation", "output", "common_config"):
            self.assertIs(getattr(contexts[0], field), getattr(contexts[1], field))
        self.assertEqual(contexts[0].run_id, contexts[1].run_id)
        summary = json.loads((directory / "summary.json").read_text())
        self.assertEqual(summary["config"]["common"]["start_monotonic"], origin)
        self.assertIsNone(summary["results"]["first_problem"])

    def test_first_exception_not_overwritten_by_peer_interruption(self):
        peer_started = Event()

        def fail(context, config):
            self.assertTrue(peer_started.wait(2))
            context.output.emit("short_requests", {})

        def peer(context, config):
            peer_started.set()
            deadline = time.monotonic() + 2
            while not context.cancellation.cancelled:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.001)
            return PluginResult(RunStatus.INTERRUPTED, context.cancellation.reason)

        _, result = self.execute(fail, peer)
        self.assertEqual(result.status, RunStatus.FAILED)
        self.assertEqual(result.results["first_problem"], {
            "plugin": "short", "status": "failed", "stop_reason": "plugin_exception",
        })
        clients = result.results["clients"]
        self.assertEqual(clients["short"]["results"]["exception_type"], "ValueError")
        self.assertEqual(clients["bulk"]["status"], "interrupted")
        self.assertEqual(clients["bulk"]["stop_reason"], "short:plugin_exception")

    def test_external_cancellation_interrupts_future_wait(self):
        flag = CancellationFlag()
        timer = Timer(0.03, flag.cancel, args=("test_stop",))
        timer.start()
        self.addCleanup(timer.join)

        def run(context, config):
            self.assertTrue(context.cancellation.cancelled)
            return PluginResult(RunStatus.INTERRUPTED, context.cancellation.reason)

        started = time.monotonic()
        _, result = self.execute(run, run, start_at=started + 10, cancellation=flag)
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual(result.status, RunStatus.INTERRUPTED)
        self.assertIsNone(result.results["first_problem"]["plugin"])
        self.assertEqual(result.stop_reason, "test_stop")

    def test_client_interruption_cancels_other_client(self):
        def stop(context, config):
            return PluginResult(RunStatus.INTERRUPTED, "client_stop")

        def peer(context, config):
            deadline = time.monotonic() + 2
            while not context.cancellation.cancelled:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.001)
            return PluginResult(RunStatus.INTERRUPTED, "cancelled")

        _, result = self.execute(stop, peer)
        self.assertEqual(result.results["first_problem"]["plugin"], "short")
        self.assertEqual(result.stop_reason, "client_stop")
        self.assertEqual(result.status, RunStatus.INTERRUPTED)

    def test_validation_precedes_output(self):
        self.configs["short"] = replace(self.configs["short"], request_count=-1)
        with self.assertRaises(ValueError):
            self.execute(None, None)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_api_compatibility(self):
        check_api(short.get_plugin())
        for version in ("1.1", "2.0", "invalid", "1.-1", "1.0.0"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                check_api(replace(short.get_plugin(), api_version=version))


if __name__ == "__main__":
    unittest.main()
