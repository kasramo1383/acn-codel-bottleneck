"""Single-connection D4 bulk measurement; standard output belongs to core."""

from argparse import ArgumentParser
import csv
from dataclasses import dataclass
import http.client
import math
from pathlib import Path
import socket
from threading import Event, Thread
from urllib.parse import urlencode, urlsplit

from netbench.core.contracts import (
    CsvColumn, CsvStream, CsvType, PluginKind, PluginResult, PluginSpec,
    RunContext, RunStatus,
)
from netbench.core.metrics import goodput_mbps, post_warmup_goodput_mbps


@dataclass(frozen=True)
class BulkConfig:
    server_url: str = "http://127.0.0.1:8080"
    load: str = "heavy"
    request_id: str = "bulk"
    warmup_s: float = 10.0
    measurement_seconds: float = 110.0
    duration_s: float = 120.0
    close_tolerance_s: float = 3.0
    timeout_s: float = 5.0
    chunk_size: int = 65536
    server_log: Path | None = None
    start_monotonic: float | None = None


BULK_STREAM = CsvStream("bulk", (
    CsvColumn("body_bytes", CsvType.INTEGER, unit="B"),
    CsvColumn("post_warmup_body_bytes", CsvType.INTEGER, unit="B"),
    CsvColumn("total_received_bytes", CsvType.INTEGER, unit="B"),
    CsvColumn("elapsed_s", CsvType.NUMBER, unit="s"),
    CsvColumn("http_status", CsvType.INTEGER, nullable=True),
    CsvColumn("overall_goodput_mbps", CsvType.NUMBER, nullable=True, unit="Mbit/s"),
    CsvColumn("post_warmup_goodput_mbps", CsvType.NUMBER, nullable=True, unit="Mbit/s"),
    CsvColumn("reason", CsvType.STRING, nullable=True),
))


def validate(config: BulkConfig) -> None:
    """Reject invalid settings before any network or output activity."""
    if config.start_monotonic is not None:
        value = config.start_monotonic
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value)):
            raise ValueError("start_monotonic must be finite or None")
    url = urlsplit(config.server_url)
    if (url.scheme != "http" or not url.hostname or url.username is not None
            or url.password is not None or url.path not in ("", "/")
            or url.query or url.fragment):
        raise ValueError("server_url must be an HTTP origin without credentials")
    if url.port is not None and not 1 <= url.port <= 65535:
        raise ValueError("server_url port must be in [1, 65535]")
    if config.load not in ("light", "heavy"):
        raise ValueError("load must be light or heavy")
    if not isinstance(config.request_id, str) or not config.request_id:
        raise ValueError("request_id must be a nonempty string")
    for name in ("warmup_s", "measurement_seconds", "duration_s",
                 "close_tolerance_s", "timeout_s"):
        value = getattr(config, name)
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0):
            raise ValueError(f"{name} must be finite and nonnegative")
    if not 0 <= config.warmup_s < config.measurement_seconds < config.duration_s:
        raise ValueError("require warmup_s < measurement_seconds < duration_s")
    if not 0.001 <= config.duration_s <= 86400 or config.timeout_s <= 0:
        raise ValueError("duration_s must be in [0.001, 86400]; timeout_s must be positive")
    if config.close_tolerance_s >= config.duration_s - config.measurement_seconds:
        raise ValueError("close tolerance must fit after the measurement window")
    if (isinstance(config.chunk_size, bool) or not isinstance(config.chunk_size, int)
            or not 1 <= config.chunk_size <= 1048576):
        raise ValueError("chunk_size must be an integer in [1, 1048576]")


def _cross_check(ctx, config, total, elapsed):
    if config.server_log is None:
        return "not_checked"
    deadline = ctx.clock.monotonic() + 0.2
    while True:
        try:
            with Path(config.server_log).open(newline="", encoding="utf-8") as handle:
                rows = [row for row in csv.DictReader(handle)
                        if row.get("endpoint") == "/bulk"
                        and row.get("request_id") == config.request_id]
            if len(rows) == 1:
                row = rows[0]
                duration = float(row["finished_s"]) - float(row["received_s"])
                if (row["status"] != "200" or row["outcome"] != "complete"
                        or int(row["sent_bytes"]) != total
                        or not math.isfinite(duration)
                        or abs(duration - elapsed) > config.close_tolerance_s):
                    return "mismatch"
                return "matched"
            if len(rows) > 1:
                return "ambiguous"
        except (OSError, ValueError, KeyError, TypeError, csv.Error):
            return "unavailable"
        if ctx.cancellation.cancelled or ctx.clock.monotonic() >= deadline:
            return "missing"
        Event().wait(0.01)


def run(ctx: RunContext, config: BulkConfig) -> PluginResult:
    """Receive one bulk body, emit through core, and return D4 health/results."""
    validate(config)
    url = urlsplit(config.server_url)
    query = {"id": config.request_id, "duration_s": config.duration_s}
    if config.load == "light":
        query["rate_mbps"] = 5
    connection = http.client.HTTPConnection(url.hostname, url.port,
                                             timeout=config.timeout_s)
    body_bytes = post_bytes = total = 0
    http_status = None
    reason = error = None
    warnings = []
    response = transport = None
    done = Event()
    timed_out = Event()
    start = (ctx.clock.monotonic() if config.start_monotonic is None
             else config.start_monotonic)
    deadline = start + config.duration_s + config.close_tolerance_s + config.timeout_s
    connect_finished = Event()
    connect_abandoned = Event()
    connect_errors = []

    def connect():
        try:
            connection.connect()
        except Exception as exc:
            connect_errors.append(exc)
        finally:
            connect_finished.set()
            if connect_abandoned.is_set():
                connection.close()

    def watch():
        while not done.wait(0.01):
            if ctx.cancellation.cancelled or ctx.clock.monotonic() >= deadline:
                if not ctx.cancellation.cancelled:
                    timed_out.set()
                active = transport or connection.sock
                if active is not None:
                    try:
                        active.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                return

    watcher = Thread(target=watch, daemon=True)
    watcher.start()
    try:
        while not ctx.cancellation.cancelled and ctx.clock.monotonic() < start:
            ctx.clock.wait_until(min(start, ctx.clock.monotonic() + 0.01))
        if not ctx.cancellation.cancelled and not timed_out.is_set():
            connector = Thread(target=connect, daemon=True)
            connector.start()
            while not connect_finished.wait(0.01):
                if ctx.cancellation.cancelled or timed_out.is_set():
                    break
            if not ctx.cancellation.cancelled and not timed_out.is_set():
                if connect_errors:
                    raise connect_errors[0]
                transport = connection.sock
                connection.request("GET", "/bulk?" + urlencode(query))
                response = connection.getresponse()
                http_status = response.status
                if http_status != 200:
                    error = "http_status"
                elif (response.getheader("Content-Length") is not None
                      or response.getheader("Transfer-Encoding") is not None):
                    error = "invalid_bulk_response"
                else:
                    transport.settimeout(None)
                    while not ctx.cancellation.cancelled and not timed_out.is_set():
                        chunk = response.read1(config.chunk_size)
                        received_s = ctx.clock.monotonic() - start
                        if not chunk:
                            break
                        total += len(chunk)
                        if received_s <= config.measurement_seconds:
                            body_bytes += len(chunk)
                            if received_s >= config.warmup_s:
                                post_bytes += len(chunk)
    except (OSError, http.client.HTTPException) as exc:
        error = type(exc).__name__
        ctx.logger.warning("bulk connection failed: %s", exc)
    finally:
        elapsed = max(0.0, ctx.clock.monotonic() - start)
        done.set()
        watcher.join()
        connect_abandoned.set()
        if response is not None:
            response.close()
        if connect_finished.is_set():
            connection.close()
        if transport is not None:
            transport.close()

    overall = post = None
    status = RunStatus.SUCCESS
    if ctx.cancellation.cancelled:
        status, reason = RunStatus.INTERRUPTED, "cancelled"
    elif elapsed < config.measurement_seconds:
        status, reason = RunStatus.INVALID, "bulk_ended_early"
    elif http_status != 200 or error == "invalid_bulk_response":
        status, reason = RunStatus.INVALID, error or "invalid_bulk_response"
    else:
        overall = goodput_mbps(body_bytes, config.measurement_seconds)
        post = post_warmup_goodput_mbps(
            post_bytes, config.measurement_seconds, config.warmup_s)
        if timed_out.is_set():
            status, reason = RunStatus.INVALID, "bulk_close_timeout"
        elif error:
            status, reason = RunStatus.INVALID, "bulk_connection_error"
        elif elapsed < config.duration_s - config.close_tolerance_s:
            warnings.append("early_eof")
        elif elapsed > config.duration_s + config.close_tolerance_s:
            status, reason = RunStatus.INVALID, "bulk_closed_late"

    cross_check = _cross_check(ctx, config, total, elapsed)
    if cross_check not in ("matched", "not_checked"):
        warnings.append("server_log_" + cross_check)
        if status == RunStatus.SUCCESS:
            status, reason = RunStatus.INVALID, "server_log_" + cross_check
    record = dict(body_bytes=body_bytes, post_warmup_body_bytes=post_bytes,
                  total_received_bytes=total, elapsed_s=elapsed,
                  http_status=http_status, overall_goodput_mbps=overall,
                  post_warmup_goodput_mbps=post, reason=reason)
    ctx.output.emit("bulk", record)
    return PluginResult(status, reason, {
        **record, "request_id": config.request_id, "warnings": warnings,
        "server_log_check": cross_check, "connection_error": error,
        "cancellation_reason": ctx.cancellation.reason,
        "warmup_s": config.warmup_s,
        "measurement_seconds": config.measurement_seconds,
        "start_monotonic": start,
    })


def configure_parser(parser: ArgumentParser) -> None:
    parser.add_argument("--server-url", default=BulkConfig.server_url)
    parser.add_argument("--load", choices=("light", "heavy"), default="heavy")
    parser.add_argument("--request-id", default="bulk")
    parser.add_argument("--server-log", type=Path)
    parser.add_argument("--start-monotonic", type=float)
    for name in ("warmup_s", "measurement_seconds", "duration_s",
                 "close_tolerance_s", "timeout_s"):
        parser.add_argument("--" + name.replace("_", "-"), type=float,
                            default=getattr(BulkConfig, name))
    parser.add_argument("--chunk-size", type=int, default=BulkConfig.chunk_size)


def get_plugin() -> PluginSpec[BulkConfig]:
    return PluginSpec("bulk", PluginKind.WORKLOAD, "1.0", "1.0", BulkConfig,
                      (BULK_STREAM,), configure_parser, validate, run)
