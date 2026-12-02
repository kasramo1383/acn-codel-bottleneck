"""Traffic server: two stateless endpoints configured by query parameters.

    python3 -m netbench.server --port 8080

GET /short?size=65536[&delay_ms=300][&fault=truncate|reset|error][&after=N][&id=s1]
    One object of ``size`` bytes. ``delay_ms`` waits before replying.
    fault=truncate sends ``after`` bytes (default: half) then closes, so the
    client sees an early EOF; fault=reset does the same but aborts with a TCP
    RST; fault=error replies 503.
GET /bulk[?rate_mbps=5][&duration_s=60][&id=bulk]
    Streams for ``duration_s`` (default: until the client disconnects), paced
    at ``rate_mbps`` (default: unpaced, as fast as TCP allows). There is no
    Content-Length: the body ends when the server closes the connection.

``id`` is only copied into the log. Every request is one row of the CSV log.
"""

import argparse
import csv
import os
import socket
import struct
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from urllib.parse import parse_qs, urlsplit

CHUNK = 64 * 1024
MAX_SIZE = 1 << 30
# Bodies come from memory, never disk, so the server is not the bottleneck.
PAYLOAD = memoryview(os.urandom(CHUNK))
FAULTS = ("truncate", "reset", "error")
LOG_COLUMNS = ("received_utc", "client", "endpoint", "request_id", "query",
               "status", "content_length", "sent_bytes", "outcome",
               "received_s", "headers_s", "finished_s")


class BadRequest(Exception):
    pass


def _params(query, allowed):
    params = parse_qs(query, keep_blank_values=True)
    if set(params) - allowed or any(len(v) != 1 for v in params.values()):
        raise BadRequest("allowed once each: " + ", ".join(sorted(allowed)))
    return {name: values[0] for name, values in params.items()}


def _number(params, name, default, low, high, cast=float):
    if name not in params:
        return default
    try:
        value = cast(params[name])
    except ValueError:
        value = None
    if value is None or not low <= value <= high:  # also rejects nan and inf
        raise BadRequest(f"{name} must be a number in [{low}, {high}]")
    return value


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # Nagle + delayed ACK can hold a response's last segment ~40 ms and
    # inflate short-download completion times.
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass  # the CSV log replaces stderr access logs

    def do_GET(self):
        server = self.server
        url = urlsplit(self.path)
        self.row = dict.fromkeys(LOG_COLUMNS, "")
        self.row.update(received_utc=datetime.now(timezone.utc).isoformat(),
                        client="%s:%s" % self.client_address[:2],
                        endpoint=url.path, query=url.query,
                        received_s=server.elapsed(), sent_bytes=0)
        try:
            if url.path == "/short":
                self.short(_params(url.query,
                                   {"id", "size", "delay_ms", "fault", "after"}))
            elif url.path == "/bulk":
                self.bulk(_params(url.query, {"id", "rate_mbps", "duration_s"}))
            else:
                self.reply(404, b"use /short or /bulk\n", "not_found")
        except BadRequest as error:
            self.reply(400, f"{error}\n".encode(), "bad_request")
        except OSError:  # broken pipe, reset or timeout: the client left
            self.row["outcome"] = "client_gone"
            self.close_connection = True
        finally:
            self.row["finished_s"] = server.elapsed()
            server.log(self.row)

    def short(self, params):
        size = _number(params, "size", 65536, 1, MAX_SIZE, int)
        delay_ms = _number(params, "delay_ms", 0.0, 0.0, 60_000.0)
        fault = params.get("fault", "")
        if fault and fault not in FAULTS:
            raise BadRequest("fault must be one of: " + ", ".join(FAULTS))
        after = _number(params, "after", size // 2, 0, size - 1, int)
        self.row["request_id"] = params.get("id", "")
        time.sleep(delay_ms / 1000)
        if fault == "error":
            self.reply(503, b"injected fault\n", "error")
            return
        self.head(200, size)
        if fault in ("truncate", "reset"):
            # Announce the full length, send part of it, then end early.
            self.send(after)
            self.close_connection = True
            if fault == "reset":
                # SO_LINGER 0 + close sends RST instead of FIN.
                self.request.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                        struct.pack("ii", 1, 0))
                self.rfile.close()
                self.request.close()
            self.row["outcome"] = "truncated" if fault == "truncate" else "reset"
            return
        self.send(size)
        self.row["outcome"] = "complete"

    def bulk(self, params):
        rate = _number(params, "rate_mbps", None, 0.001, 100_000.0)
        duration = _number(params, "duration_s", None, 0.001, 86_400.0)
        self.row["request_id"] = params.get("id", "")
        self.head(200, None)
        end = None if duration is None else time.monotonic() + duration
        if rate is None:
            chunk = CHUNK
        else:  # about one write per 5 ms keeps each burst to a few packets
            chunk = max(1448, min(CHUNK, round(rate * 1e6 / 8 * 0.005)))
        next_send = time.monotonic()
        while end is None or time.monotonic() < end:
            if rate is not None:
                wake = next_send if end is None else min(next_send, end)
                time.sleep(max(0.0, wake - time.monotonic()))
                if end is not None and time.monotonic() >= end:
                    break
            self.send(chunk)
            if rate is not None:
                # Time spent blocked in the socket is not banked as credit,
                # so the sender never bursts above its rate.
                next_send = max(next_send + chunk * 8 / (rate * 1e6),
                                time.monotonic())
        self.row["outcome"] = "complete"

    def head(self, status, length, content_type="application/octet-stream"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if length is None:  # close-delimited body
            self.send_header("Connection", "close")
            self.close_connection = True
        else:
            self.send_header("Content-Length", str(length))
        self.end_headers()
        self.row.update(status=status, content_length="" if length is None
                        else length, headers_s=self.server.elapsed())

    def send(self, length):
        """Write ``length`` body bytes; counts bytes the kernel accepted."""
        while length > 0:
            n = min(length, CHUNK)
            self.wfile.write(PAYLOAD[:n])
            self.row["sent_bytes"] += n
            length -= n

    def reply(self, status, body, outcome):
        self.head(status, len(body), "text/plain")
        self.wfile.write(body)
        self.row["sent_bytes"] += len(body)
        self.row["outcome"] = outcome


class TrafficServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, address, log_file):
        self.started = time.monotonic()
        self._lock = threading.Lock()
        self._log_file = log_file
        self._log = csv.DictWriter(log_file, LOG_COLUMNS)
        self._log.writeheader()
        super().__init__(address, Handler)

    def server_bind(self):
        # Skip HTTPServer's reverse DNS lookup, which can stall startup.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def elapsed(self):
        return round(time.monotonic() - self.started, 6)

    def log(self, row):
        with self._lock:
            self._log.writerow(row)
            self._log_file.flush()  # keep rows even if the process is killed


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m netbench.server",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--log", default="server_requests.csv",
                        help="CSV log path (server_requests.csv)")
    args = parser.parse_args(argv)
    with open(args.log, "w", newline="", encoding="utf-8") as log_file:
        server = TrafficServer((args.host, args.port), log_file)
        print(f"serving /short and /bulk on {args.host}:{server.server_port}, "
              f"logging to {args.log}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
