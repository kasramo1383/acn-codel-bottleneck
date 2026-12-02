"""Traffic server end to end on localhost."""

import csv
import http.client
import io
import socket
import threading
import time
import unittest

from netbench.server import TrafficServer


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.log = io.StringIO()
        self.server = TrafficServer(("127.0.0.1", 0), self.log)
        thread = threading.Thread(target=self.server.serve_forever,
                                  args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port,
                                          timeout=10)
        self.addCleanup(conn.close)
        conn.request("GET", path)
        return conn, conn.getresponse()

    def rows(self):
        time.sleep(0.1)  # let the handler thread write its row
        return list(csv.DictReader(io.StringIO(self.log.getvalue())))

    def read_for(self, response, seconds):
        start, received = time.monotonic(), 0
        while time.monotonic() - start < seconds:
            received += len(response.read1(65536))
        return received * 8 / (time.monotonic() - start) / 1e6

    def test_short_object_and_log(self):
        _, response = self.get("/short?id=a&size=200000")
        self.assertEqual(len(response.read()), 200_000)
        (row,) = self.rows()
        self.assertEqual((row["endpoint"], row["request_id"], row["outcome"],
                          row["sent_bytes"]), ("/short", "a", "complete", "200000"))

    def test_default_size_and_keep_alive(self):
        conn, response = self.get("/short")
        self.assertEqual(len(response.read()), 65536)
        conn.request("GET", "/short?size=10")  # same connection
        self.assertEqual(len(conn.getresponse().read()), 10)
        self.assertEqual(len({row["client"] for row in self.rows()}), 1)

    def test_delay(self):
        start = time.monotonic()
        _, response = self.get("/short?size=1000&delay_ms=300")
        self.assertEqual(len(response.read()), 1000)
        self.assertGreaterEqual(time.monotonic() - start, 0.29)

    def test_truncate_is_early_eof(self):
        _, response = self.get("/short?size=200000&fault=truncate&after=5000")
        with self.assertRaises(http.client.IncompleteRead) as caught:
            response.read()
        self.assertEqual(len(caught.exception.partial), 5000)
        self.assertEqual(self.rows()[0]["outcome"], "truncated")

    def test_reset_sends_rst(self):
        sock = socket.create_connection(("127.0.0.1", self.server.server_port))
        self.addCleanup(sock.close)
        sock.sendall(b"GET /short?size=200000&fault=reset HTTP/1.1\r\n"
                     b"Host: x\r\n\r\n")
        with self.assertRaises(ConnectionResetError):
            while sock.recv(65536):
                pass
        self.assertEqual(self.rows()[0]["outcome"], "reset")

    def test_error(self):
        self.assertEqual(self.get("/short?fault=error")[1].status, 503)

    def test_bad_requests(self):
        for path in ("/short?size=0", "/short?size=abc", "/short?fault=boom",
                     "/short?sise=10", "/short?size=10&after=10",
                     "/bulk?rate_mbps=-1", "/bulk?duration_s=nan"):
            self.assertEqual(self.get(path)[1].status, 400, path)
        self.assertEqual(self.get("/other")[1].status, 404)

    def test_paced_bulk(self):
        _, response = self.get("/bulk?rate_mbps=8")
        self.assertIsNone(response.getheader("Content-Length"))
        self.assertAlmostEqual(self.read_for(response, 1.0), 8.0, delta=1.0)

    def test_unpaced_bulk(self):
        _, response = self.get("/bulk")
        self.assertGreater(self.read_for(response, 0.3), 50)

    def test_bulk_duration(self):
        start = time.monotonic()
        _, response = self.get("/bulk?rate_mbps=16&duration_s=0.5")
        body = response.read()  # ends when the server closes
        self.assertAlmostEqual(time.monotonic() - start, 0.5, delta=0.15)
        self.assertAlmostEqual(len(body), 1_000_000, delta=60_000)


if __name__ == "__main__":
    unittest.main()
