# Traffic Server

Owner: Nima · Traffic server × offered load.

`netbench/server.py` is a stateless HTTP/1.1 server with two endpoints.
Query parameters say exactly what to send: size, delay, fault, rate and
duration. The clients decide what to request. To keep drop-tail and CoDel
comparable, they must send the same requests at the same times in both runs.

```sh
python3 -m netbench.server --port 8080      # --host 0.0.0.0, --log server_requests.csv
```

Run it on the server side of the bottleneck, so that responses cross the
shaped link toward the clients. In the [routed lab](TOPOLOGY.md), run it from
the repo root:

```sh
sudo ip netns exec acn-server python3 -m netbench.server --host 10.77.1.1 --port 8080
```

The clients, in `acn-client`, use `http://10.77.1.1:8080`. The log file is
owned by root because the server runs under `sudo`.

The experiment's actual sizes, schedule, loads and fault trial are decision
D2 in [WORKLOAD.md](WORKLOAD.md). This guide covers only what the server can
do. Keep injected faults out of the main queue comparison.

## Endpoints

| Request | Response |
| --- | --- |
| `GET /short?size=65536` | One object of `size` bytes (default 65536), with `Content-Length` |
| `&delay_ms=300` | Wait before replying |
| `&fault=truncate&after=5000` | Send `after` bytes (default: half), then close: the client sees an early EOF |
| `&fault=reset&after=5000` | Same, but abort with a TCP RST: the client sees a connection reset |
| `&fault=error` | Reply 503 |
| `GET /bulk?rate_mbps=5&duration_s=60` | Stream paced at `rate_mbps` (omit it for unpaced, as fast as TCP allows) for `duration_s` (omit it to stream until the client disconnects). There is no Content-Length: the body ends when the server closes the connection. |
| `&id=s1` (either endpoint) | Only copied into the log, so client and server records can be matched |

Unknown, repeated or out-of-range parameters return 400. Other paths return
404.

For the clients' metrics ([METRICS.md](METRICS.md)), a delayed response is a
success, unless the delay exceeds the client timeout. Truncate, reset and
error responses are operational failures. Clients must judge success from
what they receive, not from the URL they sent.

```sh
curl -o /dev/null "localhost:8080/short?size=65536&fault=truncate"   # curl exit 18
curl -o /dev/null "localhost:8080/bulk?rate_mbps=4&duration_s=2"     # 1,000,000 bytes
```

## Keeping the server out of the way

- **No disk I/O:** response bodies come from a 64 KiB in-memory buffer.
- **`TCP_NODELAY`:** Nagle's algorithm plus delayed ACKs could hold a
  response's last segment for about 40 ms and inflate completion times.
- **One thread per connection:** a slow or faulted response never delays
  another.
- **Pacing:** paced bulk writes go out about every 5 ms (1448 B–64 KiB per
  write). Time spent blocked in the socket is not banked as credit, so the
  sender never bursts above its rate.

## Log

Each request becomes one row of `--log`:

`received_utc, client, endpoint, request_id, query, status, content_length,
sent_bytes, outcome, received_s, headers_s, finished_s`

- `outcome` is one of `complete`, `truncated`, `reset`, `error`,
  `bad_request`, `not_found` or `client_gone`.
- Times are seconds since the server started.
- `sent_bytes` counts bytes the kernel accepted, not bytes delivered.
- If `headers_s − received_s` stays near zero while client times grow, the
  delay is in the network, not the server. This is evidence for bottleneck
  verification.

## Limitations

- Pacing is done in the application with sleeps. On localhost it matches the
  target rate to within about 1 %. Check it on the VM.
- A close-delimited bulk body cannot distinguish a server crash from a normal
  end. Check the log.
