from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from netbench.ecn.execution import endpoint_counters, perform, snapshot
from netbench.ecn.profile import RedProfile, make_plan
from tests.ecn.fixtures import nstat_raw, router_record


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, duration):
        self.now += duration


class Process:
    def __init__(self, clock, end=None):
        self.clock, self.end = clock, end
        self.returncode = None

    def poll(self):
        if self.end is not None and self.clock.now >= self.end:
            self.returncode = 0
        return self.returncode


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.attempt = make_plan(1)["attempts"][5]

    def test_snapshot_retains_raw_structured_config_and_separate_link_stats(self):
        record = router_record(self.attempt, 20)
        lab = SimpleNamespace(directory=self.directory)
        def ns(namespace, *command):
            self.assertEqual(namespace, "acn-owned")
            if "class" in command:
                return record["classes"]
            return record["configuration"] if "-j" in command else record["qdisc"]
        lab.ns = ns
        lab.command = lambda command: record["link"]
        result = snapshot(lab, self.attempt, RedProfile(), "router-020")
        self.assertEqual(result["qdisc"], record["qdisc"])
        self.assertTrue((self.directory / "router-020.json").is_file())

    def test_endpoint_dump_is_absolute_read_only_and_namespace_scoped(self):
        calls = []
        def ns(namespace, *command):
            calls.append((namespace, command))
            return nstat_raw()
        value = endpoint_counters(SimpleNamespace(directory=self.directory, ns=ns), "nstat-before")
        self.assertEqual(set(value), {"acn-server", "acn-client"})
        self.assertTrue(all(command == ("nstat", "-a", "-s", "-z") for _, command in calls))

    def simulate(self, failure=None):
        clock, processes, commands, stopped = Clock(), {}, {}, []
        lab = SimpleNamespace(directory=self.directory)
        def start(name, command):
            commands[name] = command
            end = clock.now + 124 if name == "pair" else None
            if failure == "capture" and name == "capture":
                end = clock.now + 60
            if failure == "timeout" and name == "pair":
                end = None
            process = Process(clock, end)
            processes[name] = process
            return process
        def stop(process):
            if process is not None:
                stopped.append(next(name for name, value in processes.items() if value is process))
                process.returncode = 0
                return 0
        lab.start, lab.stop = start, stop
        lab.close = lambda: []
        (self.directory / "clients" / "pair-id").mkdir(parents=True)
        metadata = dict(self.attempt)
        with patch("netbench.ecn.execution.time.monotonic", side_effect=clock.monotonic), \
                patch("netbench.ecn.execution.time.sleep", side_effect=clock.sleep), \
                patch("netbench.ecn.execution.environment"), \
                patch("netbench.ecn.execution.wait_ready"), \
                patch("netbench.ecn.execution.endpoint_counters") as endpoints, \
                patch("netbench.ecn.execution.snapshot") as snapshots:
            if failure:
                with self.assertRaises((RuntimeError, TimeoutError)):
                    perform(lab, self.attempt, RedProfile(), metadata)
            else:
                perform(lab, self.attempt, RedProfile(), metadata)
        return metadata, commands, stopped, endpoints, snapshots

    def test_full_workload_schedule_and_process_cleanup(self):
        metadata, commands, stopped, endpoints, snapshots = self.simulate()
        self.assertEqual(stopped, ["pair", "server", "capture"])
        self.assertEqual(metadata["pair_returncode"], 0)
        self.assertEqual(metadata["client_dir"], "clients/pair-id")
        self.assertEqual([call.args[-1] for call in snapshots.call_args_list],
                         ["router-before", "router-010", "router-020", "router-060", "router-100", "router-110", "router-after"])
        self.assertEqual([call.args[-1] for call in endpoints.call_args_list], ["nstat-before", "nstat-after"])
        self.assertEqual(commands["server"][:4], ["ip", "netns", "exec", "acn-server"])
        self.assertEqual(commands["capture"][:4], ["ip", "netns", "exec", "acn-client"])
        self.assertEqual(commands["pair"][:4], ["ip", "netns", "exec", "acn-client"])
        self.assertIn("--start-at", commands["pair"])
        self.assertNotIn("sudo", commands["pair"])

    def test_failed_capture_and_timeout_still_stop_all_children(self):
        for failure in ("capture", "timeout"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temporary:
                self.directory = Path(temporary)
                _, _, stopped, endpoints, _ = self.simulate(failure)
                self.assertEqual(stopped, ["pair", "server", "capture"])
                self.assertEqual(endpoints.call_count, 1)
