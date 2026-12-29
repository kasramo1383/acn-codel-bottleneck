"""One host-side, reversible, explicitly authorized routed ECN attempt."""

from contextlib import contextmanager
from pathlib import Path
import re
import signal
import sys
import time

from netbench.experiments.execution import write_json
from . import counters
from .lab import Lab, configured, defer_interrupts, lab_lock
from .profile import CHECKPOINTS, ENDPOINTS, INTERFACE, ROUTER, RedProfile, validate_plan


def namespace_command(namespace, *command):
    return ["ip", "netns", "exec", namespace, *command]


@contextmanager
def interruptible():
    previous = {}

    def stop(signum, frame):
        for number in (signal.SIGINT, signal.SIGTERM):
            signal.signal(number, signal.SIG_IGN)
        raise InterruptedError(signal.Signals(signum).name)

    try:
        for number in (signal.SIGINT, signal.SIGTERM):
            previous[number] = signal.signal(number, stop)
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)



def snapshot(lab, attempt, red, name):
    started = time.monotonic()
    qdisc = lab.ns(ROUTER, "tc", "-s", "-d", "qdisc", "show", "dev", INTERFACE)
    configuration = lab.ns(ROUTER, "tc", "-j", "-s", "-d", "qdisc", "show", "dev", INTERFACE)
    classes = lab.ns(ROUTER, "tc", "-s", "class", "show", "dev", INTERFACE)
    link = lab.command(["ip", "-n", ROUTER, "-s", "link", "show", "dev", INTERFACE])
    record = dict(started=started, finished=time.monotonic(), qdisc=qdisc,
                  configuration=configuration, classes=classes, link=link)
    write_json(lab.directory / (name + ".json"), record)
    counters.router(qdisc, classes, link, attempt, red, configuration)
    return record


def endpoint_counters(lab, name):
    result = {}
    for namespace in ENDPOINTS:
        started = time.monotonic()
        raw = lab.ns(namespace, "nstat", "-a", "-s", "-z")
        result[namespace] = dict(started=started, finished=time.monotonic(), raw=raw)
        counters.nstat(raw)
    write_json(lab.directory / (name + ".json"), result)
    return result


def environment(lab):
    settings = {}
    for namespace in ENDPOINTS:
        settings[namespace] = {
            name: lab.ns(namespace, "sysctl", "-n", "net.ipv4." + name).strip()
            for name in ("tcp_congestion_control", "tcp_ecn", "tcp_rmem", "tcp_wmem")}
    ping = lab.ns("acn-client", "ping", "-n", "-c", "3", "-W", "2", "10.77.1.1")
    match = re.search(r"=\s*[\d.]+/([\d.]+)/", ping)
    if not match:
        raise ValueError("cannot measure idle RTT")
    value = dict(kernel=lab.command(["uname", "-r"]).strip(),
                 iproute2=lab.command(["tc", "-V"]).strip(), tcp_settings=settings,
                 idle_rtt_ms=float(match[1]), ping=ping)
    write_json(lab.directory / "environment.json", value)
    return value


def wait_ready(lab, process, capture=False):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("capture/server exited before readiness")
        if capture:
            text = (lab.directory / "capture.stderr").read_text()
            if "listening on" in text:
                return
        elif lab.ns("acn-server", "ss", "-Hltn", "sport", "=", ":8080").strip():
            return
        time.sleep(0.05)
    raise RuntimeError("capture/server readiness timeout")


def perform(lab, attempt, red, metadata):
    server = capture = pair = None
    try:
        environment(lab)
        server_command = namespace_command("acn-server", sys.executable, "-m", "netbench.server",
                                           "--host", "10.77.1.1", "--port", "8080", "--log",
                                           str(lab.directory / "server.csv"))
        server = lab.start("server", server_command)
        wait_ready(lab, server)
        capture_command = namespace_command("acn-client", "tcpdump", "-n", "-i", "to-unowned",
                                            "-s", "128", "-U", "-w", str(lab.directory / "capture.pcap"),
                                            "tcp", "port", "8080", "and", "host", "10.77.1.1")
        capture = lab.start("capture", capture_command)
        wait_ready(lab, capture, capture=True)
        endpoint_counters(lab, "nstat-before")
        snapshot(lab, attempt, red, "router-before")
        origin = time.monotonic() + 3
        metadata["origin"] = origin
        pair_command = namespace_command("acn-client", sys.executable, "-m", "netbench", "pair",
                                         "--start-at", str(origin), "--server-url", "http://10.77.1.1:8080",
                                         "--load", attempt["load"], "--request-id", "bulk-" + attempt["run_id"],
                                         "--server-log", str(lab.directory / "server.csv"),
                                         "--label", attempt["run_id"], "--results-dir", str(lab.directory / "clients"))
        write_json(lab.directory / "attempt.json", metadata)
        pair = lab.start("pair", pair_command)
        pending = list(CHECKPOINTS)
        while pair.poll() is None:
            if server.poll() is not None or capture.poll() is not None:
                raise RuntimeError("server/capture exited during workload")
            now = time.monotonic()
            if now > origin + 135:
                raise TimeoutError("paired workload exceeded 135 seconds")
            if pending and now >= origin + pending[0]:
                checkpoint = pending.pop(0)
                snapshot(lab, attempt, red, f"router-{checkpoint:03d}")
            time.sleep(0.05)
        metadata["pair_returncode"] = pair.returncode
        if pair.returncode != 0:
            raise RuntimeError("paired workload failed")
        if pending:
            raise RuntimeError("workload ended before all checkpoints")
        time.sleep(0.25)
        endpoint_counters(lab, "nstat-after")
        snapshot(lab, attempt, red, "router-after")
    finally:
        with defer_interrupts():
            for name, process in (("pair", pair), ("server", server), ("capture", capture)):
                try:
                    metadata[name + "_returncode"] = lab.stop(process)
                except Exception as error:
                    metadata.setdefault("cleanup_errors", []).append(name + ": " + str(error))
            metadata.setdefault("cleanup_errors", []).extend(lab.close() or [])
            clients = sorted((lab.directory / "clients").glob("*"))
            if len(clients) == 1:
                metadata["client_dir"] = str(clients[0].relative_to(lab.directory))


def run_attempt(plan, run_id, root, *, apply=False):
    validate_plan(plan)
    if not apply:
        raise ValueError("run changes lab networking: explicit --apply is required")
    attempt = next((item for item in plan["attempts"] if item["run_id"] == run_id), None)
    if attempt is None:
        raise ValueError("unknown run ID")
    directory = (Path(root) / run_id).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    metadata = dict(attempt, red=plan["red"], pair_returncode=None, client_dir=None,
                    restored=False, restore_errors=[], cleanup_errors=[], error=None)
    write_json(directory / "attempt.json", metadata)
    write_json(directory / "plan.json", plan)
    lab = Lab(directory)
    try:
        with interruptible(), lab_lock():
            lab.preflight()
            with configured(lab, attempt, RedProfile(**plan["red"]), metadata):
                perform(lab, attempt, RedProfile(**plan["red"]), metadata)
    except (Exception, KeyboardInterrupt) as error:
        metadata["error"] = type(error).__name__ + ": " + str(error)
    finally:
        with defer_interrupts():
            metadata["cleanup_errors"].extend(lab.close() or [])
            if not metadata["error"] and any(metadata.get(name + "_returncode") != 0
                                             for name in ("pair", "server", "capture")):
                metadata["error"] = "incomplete_process_exit_status"
            write_json(directory / "attempt.json", metadata)
    return directory
