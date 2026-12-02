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
