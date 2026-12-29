"""Audited commands, lab ownership checks and reversible endpoint/queue setup."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import time

from netbench.experiments.execution import write_json
from .profile import ENDPOINTS, INTERFACE, ROUTER, shaping_commands

DEVICES = {"acn-server": ("to-owned",), "acn-owned": ("to-server", "to-unowned"),
           "acn-unowned": ("to-owned", "to-client"), "acn-client": ("to-unowned",)}


class Lab:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.events = []
        self.handles = []
        self.processes = {}
        self.environment = dict(os.environ, LC_ALL="C",
                                PATH=os.environ.get("PATH", os.defpath) + ":/usr/sbin:/sbin")

    def command(self, command, *, timeout=10):
        stem = f"command-{len(self.events):04d}"
        event = dict(command=command, started=time.monotonic(), stdout=stem + ".out",
                     stderr=stem + ".err", returncode=None)
        self.events.append(event)
        for stream in ("stdout", "stderr"):
            (self.directory / event[stream]).write_text("")
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                    start_new_session=True, env=self.environment)
            event["returncode"] = result.returncode
            (self.directory / event["stdout"]).write_text(result.stdout)
            (self.directory / event["stderr"]).write_text(result.stderr)
            if result.returncode:
                raise RuntimeError(f"command failed ({result.returncode}): {command!r}: {result.stderr.strip()}")
            return result.stdout
        except (OSError, subprocess.TimeoutExpired) as error:
            event["error"] = str(error)
            if isinstance(error, subprocess.TimeoutExpired):
                for stream in ("stdout", "stderr"):
                    value = getattr(error, stream, None) or ""
                    if isinstance(value, bytes):
                        value = value.decode("utf-8", errors="replace")
                    (self.directory / event[stream]).write_text(value)
            raise
        finally:
            event["finished"] = time.monotonic()
            write_json(self.directory / "commands.json", self.events)

    def ns(self, namespace, *command):
        if namespace not in DEVICES:
            raise ValueError("not a project namespace")
        return self.command(["ip", "netns", "exec", namespace, *command])

    def start(self, name, command):
        with defer_interrupts():
            stdout = (self.directory / (name + ".stdout")).open("w")
            self.handles.append(stdout)
            stderr = (self.directory / (name + ".stderr")).open("w")
            self.handles.append(stderr)
            write_json(self.directory / (name + "-command.json"), command)
            process = subprocess.Popen(command, stdout=stdout, stderr=stderr, start_new_session=True,
                                       env=self.environment)
            self.processes[name] = process
            write_json(self.directory / "processes.json", {key: value.pid for key, value in self.processes.items()})
            return process

    def stop(self, process):
        if process is not None and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGINT)
            except ProcessLookupError:
                pass
            try:
                return process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=5)
                raise RuntimeError("child required SIGKILL")
        return None if process is None else process.returncode

    def close(self):
        errors = []
        for name, process in reversed(tuple(self.processes.items())):
            try:
                if process.poll() is None:
                    self.stop(process)
            except Exception as error:
                errors.append(name + ": " + str(error))
        for handle in self.handles:
            try:
                handle.close()
            except OSError as error:
                errors.append("log close: " + str(error))
        return errors

    def preflight(self):
        for binary in ("ip", "tc", "nstat", "tcpdump", "sysctl", "ss", "ping"):
            if shutil.which(binary, path=self.environment["PATH"]) is None:
                raise ValueError("required lab command not found: " + binary)
        if self.command(["ip", "netns", "identify"]).strip():
            raise ValueError("run from the host, not from a network namespace")
        host = os.stat("/proc/self/ns/net").st_ino
        inodes = [os.stat("/run/netns/" + name).st_ino for name in DEVICES]
        if host in inodes or len(set(inodes)) != len(inodes):
            raise ValueError("lab namespaces must be distinct from each other and the host")
        for namespace, devices in DEVICES.items():
            links = json.loads(self.command(["ip", "-n", namespace, "-j", "-d", "link", "show", "dev", "lo"]))
            if len(links) != 1 or links[0].get("ifalias") != "acn-codel-bottleneck":
                raise ValueError("namespace is not owned by scripts/topology.sh: " + namespace)
            for device in devices:
                details = json.loads(self.command(["ip", "-n", namespace, "-j", "link", "show", "dev", device]))
                if len(details) != 1 or details[0]["mtu"] != 1500 or "UP" not in details[0]["flags"]:
                    raise ValueError("lab requires up interfaces with MTU 1500")
                qdiscs = json.loads(self.ns(namespace, "tc", "-j", "qdisc", "show", "dev", device))
                if len(qdiscs) != 1 or qdiscs[0]["kind"] != "noqueue" or not qdiscs[0].get("root"):
                    raise ValueError("requires a pristine noqueue lab; recreate topology before Phase 2")
            if self.ns(namespace, "ss", "-Htn", "state", "established").strip():
                raise ValueError("existing established TCP connections in " + namespace)
        for namespace in ENDPOINTS:
            if self.command(["ip", "netns", "pids", namespace]).strip():
                raise ValueError("stop existing endpoint processes before running: " + namespace)


@contextmanager
def lab_lock():
    inode = os.stat("/run/netns/" + ROUTER).st_ino
    path = f"/tmp/netbench-ecn-{inode}.lock"
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        details = os.fstat(descriptor)
        if not stat.S_ISREG(details.st_mode) or details.st_uid != os.geteuid():
            raise ValueError("unsafe ECN lock file")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("another ECN run owns this lab") from None
        yield
    finally:
        os.close(descriptor)


@contextmanager
def defer_interrupts():
    """Delay parent interrupts without passing a blocked signal mask to children."""
    previous, pending = {}, []

    def remember(signum, frame):
        pending.append((signum, frame))

    try:
        for number in (signal.SIGINT, signal.SIGTERM):
            previous[number] = signal.signal(number, remember)
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
        if pending:
            number, frame = pending[0]
            handler = previous[number]
            if callable(handler):
                handler(number, frame)
            elif handler == signal.SIG_DFL:
                os.kill(os.getpid(), number)


@contextmanager
def configured(lab, attempt, red, state):
    previous = {}
    touched_queue = False
    state.update(restore_errors=[], restored=False)
    try:
        for namespace in ENDPOINTS:
            value = lab.ns(namespace, "sysctl", "-n", "net.ipv4.tcp_ecn").strip()
            if not value.isdigit():
                raise ValueError("invalid tcp_ecn read-back")
            previous[namespace] = value
        state["previous_tcp_ecn"] = dict(previous)
        mode = "1" if attempt["mode"] == "ecn" else "0"
        state["effective_tcp_ecn"] = {}
        write_json(lab.directory / "network-state.json", state)
        for namespace in ENDPOINTS:
            lab.ns(namespace, "sysctl", "-w", "net.ipv4.tcp_ecn=" + mode)
            value = lab.ns(namespace, "sysctl", "-n", "net.ipv4.tcp_ecn").strip()
            state["effective_tcp_ecn"][namespace] = value
            if value != mode:
                raise ValueError("tcp_ecn write did not take effect")
        commands = shaping_commands(attempt, red)
        state["shaping_commands"] = commands
        for command in commands:
            with defer_interrupts():
                lab.command(command)
                touched_queue = True
        yield
    finally:
        with defer_interrupts():
            if touched_queue:
                try:
                    lab.ns(ROUTER, "tc", "qdisc", "del", "dev", INTERFACE, "root")
                    value = json.loads(lab.ns(ROUTER, "tc", "-j", "qdisc", "show", "dev", INTERFACE))
                    if len(value) != 1 or value[0]["kind"] != "noqueue":
                        raise ValueError("queue did not return to noqueue")
                except Exception as error:
                    state["restore_errors"].append("queue: " + str(error))
            for namespace, value in previous.items():
                try:
                    lab.ns(namespace, "sysctl", "-w", "net.ipv4.tcp_ecn=" + value)
                    if lab.ns(namespace, "sysctl", "-n", "net.ipv4.tcp_ecn").strip() != value:
                        raise ValueError("tcp_ecn restoration read-back mismatch")
                except Exception as error:
                    state["restore_errors"].append(namespace + ": " + str(error))
            state["restored"] = not state["restore_errors"]
            write_json(lab.directory / "network-state.json", state)
