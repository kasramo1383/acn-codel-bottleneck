# Phase 1 workload

## D2 Workload and injected faults

Status: Decided. Owner: Nima. Prerequisite D1 ([network profile](TOPOLOGY.md#d1-network-profile)) is decided: one 10 Mbit/s HTB bottleneck, `pfifo limit 100` (drop-tail) vs `codel limit 100 noecn`.

The [traffic server](TRAFFIC.md) serves every request below. The clients send them. Each matched run repeats exactly this schedule; only the queue policy changes. The number of repetitions belongs to D5.

### Short downloads

| Setting | Value | Why |
| --- | --- | --- |
| Object size | 64 KiB (65,536 B) | About 52 ms to transmit at 10 Mbit/s. That is short enough to be a "short download" and long enough to span several RTTs and feel the queue. A single size makes p95 reflect queueing, not a mix of object sizes. |
| Request count | 200 per run | Gives a p95 based on 200 samples |
| Interval | One request every 0.5 s, on a fixed schedule (open loop) | About 1.05 Mbit/s of body data, roughly 10 % of the link. Short downloads probe the queue without being the main load. Requests start on schedule, even if earlier ones have not finished, so a slower queue policy cannot reduce the offered load. |
| Timing | Request *i* (0–199) starts at t = 10 + 0.5·*i* s, so from 10 s to 109.5 s | The first 10 s let the heavy bulk transfer fill the queue before measurement starts |
| Request | `GET /short?id=s<i>&size=65536` | `id` lets client records be matched to the server log |

### Bulk download and load levels

| Setting | Light load | Heavy load |
| --- | --- | --- |
| Request | `GET /bulk?id=bulk&rate_mbps=5&duration_s=120` | `GET /bulk?id=bulk&duration_s=120` |
| Pacing | Paced at 5 Mbit/s (50 % of the link) | Unpaced: TCP fills the link |
| Offered load | About 6 Mbit/s in total (with short downloads), under the 10 Mbit/s capacity, so the queue stays small | Above capacity, so a standing queue forms at the bottleneck |
| Start and length | Starts at t = 0 s, runs 120 s. The server closes the connection at 120 s. | Same |

t = 0 is the moment the bulk client sends its request. Start both clients together, so that the short schedule above is measured from the same origin. The bulk download covers the whole short-download window (10–109.5 s), plus a margin for the last downloads to finish.

The D1 cases use these loads as follows:

| D1 case | Loads |
| --- | --- |
| Owned bottleneck | Light and heavy, each with drop-tail and with CoDel |
| Unowned bottleneck | Heavy only, each with drop-tail and with CoDel |

### Injected faults (separate trial)

Faults are kept **out of the main queue comparison**: the runs above inject nothing. They are server-side application faults. They are not packet loss: D1 runs the queue comparison without injected loss, and Sara's drop evaluation is a separate trial.

The fault trial reuses the light-load schedule. Every 20th short request (*i* = 19, 39, …, 199, so 10 requests or 5 %) gets one fault, in this fixed rotation:

| Request *i* | Request URL (after `/short?id=s<i>&size=65536`) | Server behaviour | Expected client result |
| --- | --- | --- | --- |
| 19, 119 | `&delay_ms=300` | Waits 300 ms, then sends the full object | Success, about 300 ms slower |
| 39, 139 | `&delay_ms=5000` | Waits 5 s, then sends the full object | A timeout if the D3 timeout is under 5 s; otherwise a slow success |
| 59, 159 | `&fault=truncate` | Sends half the body, then closes the connection | Failure: early EOF |
| 79, 179 | `&fault=reset` | Sends half the body, then aborts with a TCP RST | Failure: connection reset |
| 99, 199 | `&fault=error` | Replies 503 | Failure: error status |

Run the fault trial once per queue policy, at light load on the owned bottleneck. Its results are reported apart from the main table. They are explained against the clean light-load runs: the faulted requests' own outcomes, the failure count, and how success-only and timeout-penalized p95 shift.

### Handoff to D3 and D4

- **D3 (Sara):** short downloads are 64 KiB with `Content-Length`, so "full response arrived" means 65,536 body bytes. In the fault trial, D3's timeout decides whether `delay_ms=5000` counts as a timeout.
- **D4 (Amirreza):** bulk runs for 0–120 s and ends when the server closes the connection. Choose the measurement window inside it, for example 10–110 s, which matches the short-download window. The server log's `/bulk` row (`finished_s`, `sent_bytes`, `outcome`) shows when the transfer actually stopped, for flagging an early EOF.
- **Bottleneck evidence (D5):** in heavy runs, the shaped interface should carry close to 10 Mbit/s and build a backlog. If it doesn't, check the server log. `headers_s − received_s` near zero means the server replied immediately, so any delay is in the network.

### Short-client implementation

`netbench/clients/short.py` exports `ShortConfig`, `SPEC`, and
`run(ctx, config) -> PluginResult`. It uses only the standard library. The
D2/D3 defaults are 200 requests, 0.5 s apart starting at 10 s, 65,536 body bytes,
with a 3000 ms overall deadline and a fresh `Connection: close` connection for
every request. Set `fault_trial=True` for the exact rotation above. Classification
uses received status, headers, body, and socket errors, not the requested fault.

For integration, pass a shared absolute monotonic `origin_s` in `ShortConfig`
when coordinating with the bulk client. If omitted, the origin is sampled on
entry to `run`. Scheduling is open loop: outstanding downloads do not postpone
later starts. Cancellation stops pending work and closes active connections;
cancelled and never-started requests do not enter either p95 or failure rate.
Starts more than 100 ms late are counted and flag the run as `invalid` with
`late_starts`, as required by D3.

Core owns output: create `OutputWriter(SPEC, plugin_config=asdict(config), ...)`,
use its `run_id` and `artifact_dir` in a `RunContext`, then call
`writer.finalize(run(ctx, config))`. `run` does not finalize the writer.
`short_requests.csv` records relative scheduled/start times, lateness, status,
failure reason, HTTP status, body bytes, actual elapsed time, and nullable
successful completion time. Rows are buffered until downloads settle and emitted
through `ctx.output`, so synchronous output I/O does not delay scheduled starts.
The returned results include both p95 metrics, counts, failure rate/reasons,
cancellation/never-started counts, deadline, and late-start count. An operational
request failure alone does not make the entire run fail; output errors propagate.

Count/timing/deadline overrides are for development and fast tests, not changes
to the decided experiment. Matched D3 experiments must retain the 3000 ms deadline.
`SPEC` provides plugin registration metadata and parser hooks, not a standalone CLI.

```sh
python3 -m unittest tests.clients.test_short -v
```

The integration tests use a real local `netbench.server.TrafficServer`, an
ephemeral port, and small schedules. They require permission to create localhost
TCP sockets. `ShortUnitTests` also exercises output, metrics, faults, cancellation,
open-loop overlap, and overall deadlines with an in-memory transport:

```sh
python3 -m unittest tests.clients.test_short.ShortUnitTests -v
```
