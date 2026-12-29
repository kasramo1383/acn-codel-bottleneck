"""Host-side pair orchestration. No shaping and no privilege escalation."""

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from threading import Event, Thread
import time

from .snapshot import collect


def write_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def pair_command(attempt, directory, origin, server_url, server_log, namespace):
    command = [sys.executable, "-m", "netbench", "pair", "--start-at", str(origin),
               "--server-url", server_url, "--load", attempt["load"],
               "--request-id", "bulk-" + attempt["run_id"],
               "--server-log", str(Path(server_log).resolve()),
               "--label", attempt["run_id"], "--results-dir", str(directory / "clients")]
    return ["ip", "netns", "exec", namespace, *command] if namespace else command


def run_attempt(attempt, root, *, server_url, server_log, environment,
                namespace="acn-client", lead_s=3, snapshot_targets=None):
    """Reserve an attempt directory before launch and retain failed launches too."""
    directory = (Path(root) / attempt["run_id"]).resolve()
    environment = Path(environment).resolve()
    server_log = Path(server_log).resolve()
    if not environment.is_file() or not server_log.is_file():
        raise ValueError("start a fresh logged server and provide an environment JSON first")
    directory.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(environment, directory / "environment.json")
    origin = time.monotonic() + lead_s
    metadata = dict(attempt, origin=origin, pair_returncode=None, client_dir=None)
    command = pair_command(attempt, directory, origin, server_url, server_log, namespace)
    metadata["command"] = command
    write_json(directory / "attempt.json", metadata)
    cancel = Event()
    observer_errors = []

    def observe():
        try:
            options = {} if snapshot_targets is None else {"targets": snapshot_targets}
            collect(directory / "evidence", origin, attempt["scenario"], cancel=cancel,
                    **options)
        except Exception as error:
            observer_errors.append(str(error))

    observer = Thread(target=observe, name="router-snapshots")
    observer.start()
    process = None
    interrupted = False
    try:
        with (directory / "pair.stdout").open("w") as stdout, \
                (directory / "pair.stderr").open("w") as stderr:
            process = subprocess.Popen(command, stdout=stdout, stderr=stderr,
                                       start_new_session=True)
            try:
                metadata["pair_returncode"] = process.wait(timeout=origin - time.monotonic() + 135)
            except (KeyboardInterrupt, subprocess.TimeoutExpired):
                interrupted = True
                os.killpg(process.pid, signal.SIGINT)
                try:
                    metadata["pair_returncode"] = process.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    metadata["pair_returncode"] = process.wait()
    except OSError as error:
        metadata["launch_error"] = str(error)
    finally:
        cancel.set()
        observer.join()
        metadata["observer_errors"] = observer_errors
        metadata["interrupted"] = interrupted
        candidates = sorted((directory / "clients").glob("*"))
        if len(candidates) == 1:
            metadata["client_dir"] = str(candidates[0].relative_to(directory))
        try:
            shutil.copyfile(server_log, directory / "server.csv")
        except OSError as error:
            metadata["server_log_copy_error"] = str(error)
        write_json(directory / "attempt.json", metadata)
    return directory
