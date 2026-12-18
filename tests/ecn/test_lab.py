from contextlib import nullcontext
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from netbench.ecn.execution import interruptible, run_attempt
from netbench.ecn.lab import Lab, configured
from netbench.ecn.profile import RedProfile, make_plan


class FakeLab:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.values = {"acn-server": "2", "acn-client": "0"}
        self.commands = []
        self.fail_write = None
        self.fail_restore = None
        self.fail_shape = False
        self.closed = False

    def ns(self, namespace, *command):
        self.commands.append([namespace, *command])
        if command[:2] == ("sysctl", "-n"):
            return self.values[namespace] + "\n"
        if command[:2] == ("sysctl", "-w"):
            value = command[2].split("=")[1]
            if self.fail_write == namespace and value == "1":
                raise RuntimeError("write failed")
            if self.fail_restore == namespace and value == "2":
                raise RuntimeError("restore failed")
            self.values[namespace] = value
        if command[:2] == ("tc", "-j"):
            return '[{"kind":"noqueue","root":true}]'
        return ""

    def command(self, command):
        self.commands.append(command)
        if self.fail_shape and "class" in command:
            raise RuntimeError("shape failed")
        return ""

    def preflight(self):
        self.commands.append(["preflight"])

    def close(self):
        self.closed = True


class LabTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.plan = make_plan(1)
        self.attempt = self.plan["attempts"][1]

    def test_namespace_only_setup_and_restore_original_different_values(self):
        lab, state = FakeLab(self.directory), {}
        with configured(lab, self.attempt, RedProfile(), state):
            self.assertEqual(lab.values, {"acn-server": "1", "acn-client": "1"})
            journal = json.loads((self.directory / "network-state.json").read_text())
            self.assertEqual(journal["previous_tcp_ecn"], {"acn-server": "2", "acn-client": "0"})
            self.assertFalse(journal["restored"])
        self.assertEqual(lab.values, {"acn-server": "2", "acn-client": "0"})
        self.assertTrue(state["restored"])
        for command in lab.commands:
            if "sysctl" in command:
                self.assertIn(command[0], ("acn-server", "acn-client"))
        self.assertTrue(any("del" in command for command in lab.commands))

    def test_partial_endpoint_write_restores_both_values_without_touching_queue(self):
        lab, state = FakeLab(self.directory), {}
        lab.fail_write = "acn-client"
        with self.assertRaises(RuntimeError):
            with configured(lab, self.attempt, RedProfile(), state):
                self.fail("must not enter workload")
        self.assertEqual(lab.values, {"acn-server": "2", "acn-client": "0"})
        self.assertTrue(state["restored"])
        self.assertFalse(any("tc" in command for command in lab.commands))

    def test_partial_shaping_failure_removes_our_root_and_restores_endpoints(self):
        lab, state = FakeLab(self.directory), {}
        lab.fail_shape = True
        with self.assertRaises(RuntimeError):
            with configured(lab, self.attempt, RedProfile(), state):
                self.fail("must not enter workload")
        self.assertTrue(state["restored"])
        self.assertEqual(lab.values["acn-server"], "2")
        self.assertTrue(any("del" in command for command in lab.commands))

    def test_first_shape_failure_does_not_delete_a_root_we_did_not_install(self):
        lab, state = FakeLab(self.directory), {}
        lab.command = lambda command: (_ for _ in ()).throw(RuntimeError("first add failed"))
        with self.assertRaises(RuntimeError):
            with configured(lab, self.attempt, RedProfile(), state):
                pass
        self.assertFalse(any("del" in command for command in lab.commands))
        self.assertEqual(lab.values["acn-server"], "2")

    def test_restore_failure_is_explicit_and_does_not_skip_other_endpoint(self):
        lab, state = FakeLab(self.directory), {}
        lab.fail_restore = "acn-server"
        with configured(lab, self.attempt, RedProfile(), state):
            pass
        self.assertFalse(state["restored"])
        self.assertIn("acn-server", state["restore_errors"][0])
        self.assertEqual(lab.values["acn-client"], "0")

    def test_sigterm_and_keyboard_interrupt_restore_settings(self):
        for actual_signal in (False, True):
            lab, state = FakeLab(self.directory), {}
            previous = signal.getsignal(signal.SIGTERM)
            with self.assertRaises((InterruptedError, KeyboardInterrupt)):
                with interruptible(), configured(lab, self.attempt, RedProfile(), state):
                    if actual_signal:
                        os.kill(os.getpid(), signal.SIGTERM)
                    else:
                        raise KeyboardInterrupt()
            self.assertEqual(signal.getsignal(signal.SIGTERM), previous)
            self.assertTrue(state["restored"])
            self.assertEqual(lab.values["acn-server"], "2")

    def test_run_requires_apply_before_creating_output(self):
        with self.assertRaises(ValueError):
            run_attempt(self.plan, self.attempt["run_id"], self.directory)
        self.assertFalse((self.directory / self.attempt["run_id"]).exists())

    def test_run_restores_after_workload_failure_and_retains_attempt(self):
        lab = FakeLab(self.directory)
        def construct(directory):
            lab.directory = directory
            return lab
        with patch("netbench.ecn.execution.Lab", side_effect=construct), \
                patch("netbench.ecn.execution.lab_lock", return_value=nullcontext()), \
                patch("netbench.ecn.execution.perform", side_effect=RuntimeError("launch failure")):
            directory = run_attempt(self.plan, self.attempt["run_id"], self.directory, apply=True)
        metadata = json.loads((directory / "attempt.json").read_text())
        self.assertIn("launch failure", metadata["error"])
        self.assertTrue(metadata["restored"])
        self.assertTrue(lab.closed)
        self.assertEqual(lab.values["acn-server"], "2")
        with self.assertRaises(FileExistsError):
            run_attempt(self.plan, self.attempt["run_id"], self.directory, apply=True)

    def test_command_audit_retains_stdout_stderr_and_return_code(self):
        lab = Lab(self.directory)
        with patch("netbench.ecn.lab.subprocess.run", return_value=SimpleNamespace(returncode=1, stdout="partial", stderr="denied")):
            with self.assertRaises(RuntimeError):
                lab.command(["tc", "-V"])
        events = json.loads((self.directory / "commands.json").read_text())
        self.assertEqual(events[0]["returncode"], 1)
        self.assertEqual((self.directory / events[0]["stdout"]).read_text(), "partial")
        self.assertEqual((self.directory / events[0]["stderr"]).read_text(), "denied")

    def test_command_timeout_is_audited(self):
        lab = Lab(self.directory)
        with patch("netbench.ecn.lab.subprocess.run", side_effect=subprocess.TimeoutExpired("tc", 10)):
            with self.assertRaises(subprocess.TimeoutExpired):
                lab.command(["tc", "-V"])
        self.assertIn("error", json.loads((self.directory / "commands.json").read_text())[0])

    def test_preflight_checks_topology_marker_mtu_and_pristine_queues(self):
        def stat_value(path):
            inodes = {"/proc/self/ns/net": 1, "/run/netns/acn-server": 2,
                      "/run/netns/acn-owned": 3, "/run/netns/acn-unowned": 4,
                      "/run/netns/acn-client": 5}
            return SimpleNamespace(st_ino=inodes[path])
        for bad in (None, "marker", "mtu", "queue", "connections", "pids", "inside"):
            lab = Lab(self.directory)
            def command(arguments):
                if arguments == ["ip", "netns", "identify"]:
                    return "acn-client" if bad == "inside" else ""
                if arguments[:3] == ["ip", "netns", "pids"]:
                    return "123" if bad == "pids" else ""
                if arguments[:2] == ["ip", "-n"]:
                    if arguments[-1] == "lo":
                        return json.dumps([dict(ifalias="wrong" if bad == "marker" else "acn-codel-bottleneck")])
                    return json.dumps([dict(mtu=9000 if bad == "mtu" else 1500, flags=["UP"])])
                if "tc" in arguments:
                    return json.dumps([dict(kind="htb" if bad == "queue" else "noqueue", root=True)])
                if "ss" in arguments:
                    return "ESTAB" if bad == "connections" else ""
                self.fail(arguments)
            lab.command = command
            with self.subTest(bad=bad), patch("netbench.ecn.lab.shutil.which", return_value="/bin/tool"), \
                    patch("netbench.ecn.lab.os.stat", side_effect=stat_value):
                if bad:
                    with self.assertRaises(ValueError):
                        lab.preflight()
                else:
                    lab.preflight()

    def test_missing_lab_binary_fails_before_network_mutation(self):
        lab = Lab(self.directory)
        with patch("netbench.ecn.lab.shutil.which", return_value=None), \
                patch.object(lab, "command") as command:
            with self.assertRaisesRegex(ValueError, "required lab command"):
                lab.preflight()
            command.assert_not_called()

    def test_child_registry_reaps_process_if_start_fails_after_popen(self):
        lab = Lab(self.directory)
        process = SimpleNamespace(pid=1234, poll=lambda: None)
        with patch("netbench.ecn.lab.subprocess.Popen", return_value=process), \
                patch("netbench.ecn.lab.write_json", side_effect=[None, OSError("disk error")]):
            with self.assertRaises(OSError):
                lab.start("server", ["python3", "-m", "netbench.server"])
        self.assertIs(lab.processes["server"], process)
        with patch.object(lab, "stop") as stop:
            self.assertEqual(lab.close(), [])
            stop.assert_called_once_with(process)
        self.assertTrue(all(handle.closed for handle in lab.handles))

    def test_spawned_process_does_not_inherit_blocked_interrupts(self):
        import sys
        lab = Lab(self.directory)
        process = lab.start("signals", [sys.executable, "-c",
                            "import signal; mask=signal.pthread_sigmask(signal.SIG_BLOCK, []); "
                            "print(signal.SIGINT in mask, signal.SIGTERM in mask)"])
        self.assertEqual(process.wait(timeout=5), 0)
        self.assertEqual(lab.close(), [])
        self.assertEqual((self.directory / "signals.stdout").read_text().strip(), "False False")

    def test_signal_during_restoration_is_delayed_until_both_endpoints_restore(self):
        lab, state = FakeLab(self.directory), {}
        original = lab.ns
        def ns(namespace, *command):
            value = original(namespace, *command)
            if namespace == "acn-server" and command == ("sysctl", "-w", "net.ipv4.tcp_ecn=2"):
                os.kill(os.getpid(), signal.SIGTERM)
            return value
        lab.ns = ns
        with self.assertRaises(InterruptedError):
            with interruptible(), configured(lab, self.attempt, RedProfile(), state):
                pass
        self.assertTrue(state["restored"])
        self.assertEqual(lab.values, {"acn-server": "2", "acn-client": "0"})

    def test_signal_during_spawn_keeps_child_registered_for_cleanup(self):
        lab = Lab(self.directory)
        process = SimpleNamespace(pid=1234, poll=lambda: None)
        def spawn(*args, **kwargs):
            os.kill(os.getpid(), signal.SIGTERM)
            return process
        with patch("netbench.ecn.lab.subprocess.Popen", side_effect=spawn):
            with self.assertRaises(InterruptedError):
                with interruptible():
                    lab.start("server", ["python3", "-m", "netbench.server"])
        with patch.object(lab, "stop") as stop:
            lab.close()
            stop.assert_called_once_with(process)

    def test_interrupt_immediately_after_root_add_still_removes_our_queue(self):
        lab, state = FakeLab(self.directory), {}
        original = lab.command
        def command(arguments):
            value = original(arguments)
            os.kill(os.getpid(), signal.SIGTERM)
            return value
        lab.command = command
        with self.assertRaises(InterruptedError):
            with interruptible(), configured(lab, self.attempt, RedProfile(), state):
                pass
        self.assertTrue(state["restored"])
        self.assertTrue(any("del" in command for command in lab.commands))
