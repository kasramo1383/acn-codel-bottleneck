"""D2/D3 open-loop short downloads, using only the standard library."""

import asyncio
from argparse import ArgumentParser
from dataclasses import dataclass
from http.client import HTTPException, parse_headers
from io import BytesIO
import math
from urllib.parse import urlencode, urlsplit

from netbench.core.contracts import (
    API_VERSION, CsvColumn, CsvStream, CsvType, PluginKind, PluginResult,
    PluginSpec, RequestStatus, RunContext, RunStatus,
)
from netbench.core.metrics import p95, p95_timeout_penalized


@dataclass(frozen=True)
class ShortConfig:
    """D2/D3 defaults; timing/count overrides support small development runs."""

    server_url: str = "http://127.0.0.1:8080"
    request_count: int = 200
    interval_s: float = 0.5
    start_delay_s: float = 10.0
    request_timeout_ms: float = 3000.0
    fault_trial: bool = False
    origin_s: float | None = None
    request_id_prefix: str = ""


STREAM = CsvStream("short_requests", (
    CsvColumn("request_id", CsvType.STRING),
    CsvColumn("scheduled_s", CsvType.NUMBER, unit="s"),
    CsvColumn("started_s", CsvType.NUMBER, unit="s"),
    CsvColumn("start_lateness_ms", CsvType.NUMBER, unit="ms"),
    CsvColumn("status", CsvType.STRING),
    CsvColumn("reason", CsvType.STRING, nullable=True),
    CsvColumn("http_status", CsvType.INTEGER, nullable=True),
    CsvColumn("body_bytes", CsvType.INTEGER, unit="B"),
    CsvColumn("elapsed_ms", CsvType.NUMBER, unit="ms"),
    CsvColumn("completion_ms", CsvType.NUMBER, nullable=True, unit="ms"),
))


def validate(config: ShortConfig) -> None:
    """Reject invalid settings before scheduling or opening connections."""
    url = urlsplit(config.server_url)
    if (url.scheme != "http" or not url.hostname or url.username is not None
            or url.password is not None or url.path not in ("", "/")
            or url.query or url.fragment):
        raise ValueError("server_url must be an HTTP origin without credentials")
    if url.port is not None and not 1 <= url.port <= 65535:
        raise ValueError("invalid server port")
    if (isinstance(config.request_count, bool)
            or not isinstance(config.request_count, int)
            or config.request_count < 0):
        raise ValueError("request_count must be a nonnegative integer")
    for name in ("interval_s", "start_delay_s", "request_timeout_ms", "origin_s"):
        value = getattr(config, name)
        if name == "origin_s" and value is None:
            continue
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value)):
            raise ValueError(f"{name} must be finite")
        if name != "origin_s" and value < 0:
            raise ValueError(f"{name} must be nonnegative")
    if config.request_timeout_ms == 0:
        raise ValueError("request_timeout_ms must be positive")
    if not isinstance(config.fault_trial, bool):
        raise ValueError("fault_trial must be boolean")
    if not isinstance(config.request_id_prefix, str):
        raise ValueError("request_id_prefix must be a string")


def request_path(index: int, fault_trial: bool) -> str:
    """Build D2's repeatable fault rotation, without predicting its outcome."""
    params = {"id": f"s{index}", "size": 65536}
    if fault_trial and index % 20 == 19:
        key, value = (
            ("delay_ms", 300), ("delay_ms", 5000), ("fault", "truncate"),
            ("fault", "reset"), ("fault", "error"),
        )[(index // 20) % 5]
        params[key] = value
    return "/short?" + urlencode(params)


async def _download(ctx, config, index, row, started):
    url = urlsplit(config.server_url)
    writer = None
    connected = False
    try:
        reader, writer = await asyncio.open_connection(url.hostname, url.port or 80)
        connected = True
        path = request_path(index, config.fault_trial)
        if config.request_id_prefix:
            path = path.replace(f"id=s{index}&", urlencode({"id": row["request_id"]}) + "&", 1)
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {url.netloc}\r\nConnection: close\r\n\r\n"
        )
        writer.write(request.encode("ascii"))
        await writer.drain()
        try:
            header = await reader.readuntil(b"\r\n\r\n")
        except asyncio.IncompleteReadError:
            return "early_eof"
        status_line, headers = header.split(b"\r\n", 1)
        parts = status_line.split()
        if len(parts) < 2 or parts[0] not in (b"HTTP/1.0", b"HTTP/1.1"):
            return "http_status"
        try:
            row["http_status"] = int(parts[1])
        except ValueError:
            return "http_status"
        if row["http_status"] != 200:
            return "http_status"
        headers = parse_headers(BytesIO(headers))
        lengths = headers.get_all("Content-Length", [])
        if (headers.defects or lengths != ["65536"]
                or headers.get("Transfer-Encoding") is not None):
            return "wrong_length"
        while row["body_bytes"] < 65536:
            chunk = await reader.read(65536 - row["body_bytes"])
            if not chunk:
                return "early_eof"
            row["body_bytes"] += len(chunk)
        elapsed_ms = (ctx.clock.monotonic() - started) * 1000
        if elapsed_ms >= config.request_timeout_ms:
            return "timeout"
        row["completion_ms"] = elapsed_ms
        return None
    except ConnectionResetError:
        return "reset"
    except (HTTPException, asyncio.LimitOverrunError, ValueError):
        return "wrong_length"
    except OSError:
        return "reset" if connected else "connect_error"
    finally:
        if writer is not None:
            writer.close()


async def _one(ctx, config, origin, index):
    scheduled = config.start_delay_s + config.interval_s * index
    await asyncio.sleep(max(0.0, origin + scheduled - ctx.clock.monotonic()))
    if ctx.cancellation.cancelled:
        return None
    started = ctx.clock.monotonic()
    row = dict(
        request_id=f"{config.request_id_prefix}s{index}", scheduled_s=scheduled, started_s=started - origin,
        start_lateness_ms=max(0.0, (started - origin - scheduled) * 1000),
        status=RequestStatus.FAILED.value, reason=None, http_status=None,
        body_bytes=0, elapsed_ms=0.0, completion_ms=None,
    )
    try:
        reason = await asyncio.wait_for(
            _download(ctx, config, index, row, started),
            timeout=max(0.0, config.request_timeout_ms / 1000
                        - (ctx.clock.monotonic() - started)),
        )
        row["reason"] = reason
        if reason is None:
            row["status"] = RequestStatus.SUCCESS.value
    except TimeoutError:
        row["reason"] = "timeout"
    except asyncio.CancelledError:
        row["status"] = RequestStatus.CANCELLED.value
        row["reason"] = ctx.cancellation.reason
    row["elapsed_ms"] = (row["completion_ms"] if row["completion_ms"] is not None
                         else (ctx.clock.monotonic() - started) * 1000)
    return row


async def _collect(ctx, config, origin):
    tasks = [asyncio.create_task(_one(ctx, config, origin, index))
             for index in range(config.request_count)]

    async def watch_cancellation():
        while not ctx.cancellation.cancelled:
            await asyncio.sleep(0.01)
        for task in tasks:
            task.cancel()

    watcher = asyncio.create_task(watch_cancellation())
    try:
        if tasks:
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
            for task in done:
                if not task.cancelled() and task.exception() is not None:
                    raise task.exception()
        rows = await asyncio.gather(*tasks, return_exceptions=True)
        for row in rows:
            if isinstance(row, BaseException) and not isinstance(row, asyncio.CancelledError):
                raise row
        return [row for row in rows if isinstance(row, dict)]
    finally:
        watcher.cancel()
        for task in tasks:
            task.cancel()
        await asyncio.gather(watcher, *tasks, return_exceptions=True)


def run(ctx: RunContext, config: ShortConfig) -> PluginResult:
    """Run the workload; leave CSV/summary ownership and finalization to core."""
    validate(config)
    origin = ctx.clock.monotonic() if config.origin_s is None else config.origin_s
    rows = asyncio.run(_collect(ctx, config, origin))
    for row in rows:
        ctx.output.emit(STREAM.name, row)
    successes = [row["completion_ms"] for row in rows
                 if row["status"] == RequestStatus.SUCCESS.value]
    failures = [row for row in rows if row["status"] == RequestStatus.FAILED.value]
    reasons = {}
    for row in failures:
        reasons[row["reason"]] = reasons.get(row["reason"], 0) + 1
    late = sum(row["start_lateness_ms"] > 100 for row in rows)
    attempts = len(successes) + len(failures)
    status = RunStatus.SUCCESS
    stop_reason = None
    if ctx.cancellation.cancelled:
        status, stop_reason = RunStatus.INTERRUPTED, ctx.cancellation.reason
    elif late:
        status, stop_reason = RunStatus.INVALID, "late_starts"
    return PluginResult(status, stop_reason, dict(
        success_count=len(successes), failure_count=len(failures),
        failure_rate=len(failures) / attempts if attempts else None,
        failure_reasons=reasons, late_start_count=late,
        cancelled_count=sum(row["status"] == RequestStatus.CANCELLED.value for row in rows),
        never_started_count=config.request_count - len(rows),
        p95_success_ms=p95(successes),
        p95_timeout_penalized_ms=p95_timeout_penalized(
            successes, len(failures), config.request_timeout_ms),
        request_timeout_ms=config.request_timeout_ms,
    ))


def configure_parser(parser: ArgumentParser) -> None:
    """Expose the workload settings to the core CLI loader."""
    parser.add_argument("--server-url", default="http://127.0.0.1:8080")
    parser.add_argument("--request-count", type=int, default=200)
    parser.add_argument("--interval-s", type=float, default=0.5)
    parser.add_argument("--start-delay-s", type=float, default=10.0)
    parser.add_argument("--request-timeout-ms", type=float, default=3000.0)
    parser.add_argument("--fault-trial", action="store_true")
    parser.add_argument("--request-id-prefix", default="")
    parser.add_argument("--origin-s", type=float)


SPEC = PluginSpec(
    name="short", kind=PluginKind.WORKLOAD, api_version=API_VERSION,
    output_schema_version="1.0", config_type=ShortConfig, streams=(STREAM,),
    configure_parser=configure_parser, validate=validate, run=run,
)

def get_plugin() -> PluginSpec[ShortConfig]:
    return SPEC
