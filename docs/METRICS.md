# Metrics

`netbench/core/metrics.py` contains pure functions. It does not read clocks,
receive chunks, write files, or depend on a plugin. Functions accept iterables
where documented, do not mutate inputs, and raise `ValueError` for invalid
measurements. Numeric inputs exclude booleans and nonfinite values.

## Percentile and p95

`percentile(values, probability)` accepts a probability in `[0, 1]`, not a
percentage in `[0, 100]`. Sort samples ascending, then use:

```text
position = (n - 1) * probability
lower = floor(position)
fraction = position - lower
result = (1 - fraction) * samples[lower] + fraction * samples[ceil(position)]
```

An integer position selects that exact sample. Empty input returns `None`;
one sample returns that sample. Unsorted and repeated values are valid.
Generic percentile permits finite negative samples; completion times do not.
`p95(values)` is `percentile(values, 0.95)`.

## Timeout-penalized completion

`p95_timeout_penalized(success_samples_ms, failure_count, request_timeout_ms)`
adds one full timeout value per operational failure, then computes p95. Successful
completion times are finite nonnegative milliseconds; timeout is finite and
strictly positive. Failure count is a nonnegative integer. Success values are
used as supplied, not clipped to the penalty value.

```text
success -> measured completion_ms
failure -> request_timeout_ms
```

All operational failures, including early disconnects, invalid responses, and
timeouts, receive the same penalty. Real failure duration belongs in a separate
`elapsed_ms` record. Caller excludes never-started work and cancellation.
Timeout is an overall per-request deadline, not a per-read timeout.

Success-only p95 is `p95(success_samples_ms)`, or `None` with no successes.
Penalized p95 is `None` with no attempts; all failures produce the timeout value.
This is a comparison metric, not an estimate of actual failed completion time.
Comparisons require identical timeout settings. Always report success/failure
counts alongside both p95 values; a small failure fraction may barely affect p95.
Failure rate is `failure_count / (success_count + failure_count)`, or null with
no attempts. Failure reasons are counted by the short client, not this module.

## Overall and post-warmup goodput

`goodput_mbps(body_bytes, duration_s)` uses:

```text
8 * body_bytes / duration_s / 1_000_000
```

Bytes are nonnegative integers counting useful response-body data, not headers,
TCP overhead, retransmissions, or target file size. Duration is finite,
nonnegative seconds from immediately before connection start to measurement end,
including silent periods. Positive duration with zero bytes returns `0.0`.
A zero duration with zero bytes returns `None`; positive bytes in zero time,
negative duration, and nonfinite duration are invalid and raise `ValueError`.

`post_warmup_goodput_mbps(post_warmup_body_bytes, measurement_seconds, warmup_s)`
uses `max(0, measurement_seconds - warmup_s)` as its duration. Both durations
must be finite and nonnegative. Zero warmup gives the overall window. A run
ending at or before warmup returns `None` when post-warmup bytes are zero; the
caller must report JSON `null` with `insufficient_measurement_window`
as the reason.
Nonzero post-warmup bytes without a positive window are inconsistent and rejected.

Caller counts post-warmup bytes during receipt, with a common origin before
connection start. Only when `measurement_seconds > warmup_s` does each chunk
delivered at or after `start + warmup_s` and no later than measurement end
belong entirely to the second counter. If measurement ends at or before the
warmup boundary, the post-warmup window is empty and its counter must stay zero,
even for a chunk delivered exactly at that boundary. Overall body bytes still
include that chunk. No packet-level timing or proportional splitting is inferred,
and rows must not simply be subtracted from sampled CSV data. Both windows share
the same end, including trailing silence. This function accepts already-counted
bytes: it does not implement receipt or a clock, reset counters, or return a
reason field; the caller applies this counting rule and reports the reason.
A fixed warmup does not guarantee steady state, so the metric is named post-warmup.

For example, with times in seconds relative to start, a 100-byte chunk received
at `2`, measurement ending at `2`, and `warmup_s = 2` all coincide. Overall body
bytes are `100`, but post-warmup body bytes are `0` because the post-warmup
window is empty. `post_warmup_goodput_mbps(0, 2, 2)` returns `None`, reported as
`null` with reason `insufficient_measurement_window`, without an error.
Passing `(100, 2, 2)` instead violates the counting rule and still raises
`ValueError`; the function must not silently accept positive bytes in zero time.

## Merging statistics

`CompletionStats(success_samples_ms, failure_count, request_timeout_ms)` saves
raw successful samples as an immutable tuple plus failure count and timeout.
`merge_completion_stats(batches)` concatenates samples and sums failures. It
rejects differing timeouts, including for empty batches. Empty input returns
`None` because no timeout is known. Compute both p95 metrics again from the
merged data; averaging per-batch percentiles is incorrect. Retaining samples is
an explicit simplicity/memory tradeoff for this step, not a streaming estimator.

`TrafficStats(body_bytes, duration_s)` validates one measurement window.
`merge_traffic_stats(batches)` sums bytes and durations; empty input is
`TrafficStats(0, 0)`. Calculate goodput from these totals, never the arithmetic
mean of per-window rates. This duration-weighted pooling includes zero-byte
intervals and unequal durations. Callers must supply nonoverlapping intervals
(or intentionally pool separate runs by exposure time); it does not compute
simultaneous-flow aggregate goodput or check timestamps. Do not mix overall and
post-warmup windows, or include one interval twice.

These pools describe aggregate observations, not uncertainty across experiment
repetitions. Callers remain responsible for compatible configurations, windows,
and valid run statuses; do not silently pool interrupted/invalid runs.

## D3 Short download measurement

Status: Decided.

- Connection policy: open a new TCP connection for each request with
  `Connection: close`; no keep-alive or connection pool. Each download starts
  with a handshake and slow start and experiences the queue. Open-loop requests
  can overlap, so a shared connection would let one slow request delay others.
  Include connect time in the measurement.
- Request timeout: use a 3 s (3000 ms) overall deadline per request, not a
  per-read timeout, for all runs. Comparisons with different timeouts are not
  allowed. A 100-packet queue at 10 Mbit/s adds about 120 ms, and a 64 KiB
  download should finish well within 3 s even under heavy load. In the fault
  trial, `delay_ms=5000` must time out because 3 s is less than 5 s;
  `delay_ms=300` remains a success, only slower.
- Timing: start a monotonic clock immediately before socket creation and
  connect; stop when the last body byte arrives, excluding connection close.
  Record each request's scheduled time separately from its actual start.
  Count and report starts more than 100 ms late, and flag the run with that
  count because the offered load is no longer matched.
- Success: require status 200 and exactly 65536 body bytes matching
  `Content-Length`. Anything else is an operational failure with reason
  `timeout`, `connect_error`, `reset`, `early_eof`, `http_status`, or
  `wrong_length`. Classify only from what the client receives, not the URL.
  Apply the existing p95 and failure rules above.

In the fault trial, about 8 of 200 requests fail (4%); since p95 marks the
upper 5% tail, timeout-penalized p95 may barely change, so always report failure
counts alongside both p95 values.

## D4 Bulk download measurement

Status: Decided.

- Connection and origin: use one TCP connection for bulk and send `GET /bulk`
  at t = 0, the same origin D2 uses for the short-download schedule. Start the
  short and bulk clients together in each run.
- Measurement window: use 10-110 s relative to t = 0, a 100 s window aligned
  with the short-download schedule at 10-109.5 s. Exclude the first 10 s while
  TCP fills the queue. The primary metric is `post_warmup_goodput_mbps` with
  `warmup_s = 10` and `measurement_seconds = 110`; also report
  `overall_goodput_mbps` for 0-110 s. Count only received body bytes, assigning
  each whole chunk by its receipt time to the overall counter and, when
  eligible, the post-warmup counter, following the counting rule above.
- After measurement: stop counting at 110 s but keep the connection open and
  continue receiving until the server closes it at 120 s. This keeps bulk
  load active through the last short downloads and allows early EOF detection.
- Bulk health: require status 200 and a normal server close near 120 s, with
  a 3 s close tolerance. If EOF, reset, or another error ends the connection
  before 110 s, the measurement window is incomplete: report both goodput
  metrics as `null` with reason `bulk_ended_early` and flag the run as invalid.
  If the connection ends from 110 s up to 119 s, retain the valid goodput
  measurements but record an `early_eof` warning.
- Cross-check the client's received data and connection end against the
  server log's `/bulk` row (`finished_s`, `sent_bytes`, `outcome`); flag the run
  if they disagree.

Expect goodput around 5 Mbit/s for light load and slightly below 10 Mbit/s for
heavy load because headers and overhead are excluded; if heavy goodput is much
lower, check the server log and router counters first under D5.

## Tests

Run from the repository root using only the standard library:

```sh
python3 -m unittest discover -s tests -v
```

## Bulk client implementation

`netbench/clients/bulk.py` exposes `BulkConfig`, `validate(config)`,
`run(ctx, config) -> PluginResult`, and `get_plugin()`. It uses one HTTP/TCP
connection and never retries. Pass `BulkConfig(start_monotonic=...)` (or
`--start-monotonic`) to use the same origin as the short-download schedule,
in the context clock's monotonic time domain. The client waits until a future
origin before connecting; a past origin retains the original window boundaries
and denominators. With no supplied origin, it samples the context clock before
connecting. The effective origin is returned as `results.start_monotonic`,
including when it was selected automatically. This module does not launch
another client; `python3 -m netbench pair` provides that coordination.

Defaults implement D2/D4: light requests carry `rate_mbps=5`; heavy requests
omit pacing; both request `duration_s=120`. Counting ends at 110 s, independently
of subsequent reads. `body_bytes` covers 0-110 s;
`post_warmup_body_bytes` covers 10-110 s; `total_received_bytes` includes the
post-measurement drain. Chunk receipt time is recorded after each `read1`,
without proportional splitting or counting HTTP headers. Metrics use the core
functions and fixed window denominators, including silent periods.

The declared `bulk` CSV stream is emitted only through `ctx.output.emit`.
The caller owns `OutputWriter` construction and `finalize`; the plugin returns
its JSON results through `PluginResult`. Pass `result.results["warnings"]` to
`writer.finalize(result, warnings=...)` to populate the common warning envelope.
An EOF before measurement ends makes both metrics null with `bulk_ended_early`;
a normal EOF after measurement but before the close tolerance produces
`early_eof` while retaining measurements. HTTP errors, resets, unexpected body
framing, and late/missing closes invalidate the run. Cancellation interrupts
in-flight socket reads, returns `interrupted`, and leaves metrics null. It also
stops waiting promptly during connect (including DNS lookup), without waiting
for the connect timeout. An abandoned daemon connector closes its connection
when it finishes and never sends an HTTP request. Connect
and response headers have `timeout_s` timeouts; the total connection deadline
is `duration_s + close_tolerance_s + timeout_s` from the client origin, so a
silent body cannot hang forever. There are no per-read body timeouts.

If a server log is available locally, set `server_log=Path(...)`. The client
looks for exactly one `/bulk` row with `request_id`, checks status/outcome,
compares `sent_bytes` to the complete received body, and compares server
`finished_s - received_s` to client elapsed time within the close tolerance.
It briefly waits for a row flushed just after EOF. Missing, ambiguous, unreadable,
or disagreeing logs flag the run invalid without discarding complete-window
measurements. Use a unique request ID when reusing a log across runs. With no
log supplied, results explicitly say `server_log_check="not_checked"`; this is
not evidence that the cross-check or the decided
[D5 acceptance protocol](PHASE_1.md#d5-run-acceptance-and-evidence) passed.

Timing and chunk settings are configurable for smoke tests, not alternative
experiment decisions. `tests/clients/test_bulk.py` uses the real project server
on an ephemeral loopback port, short 0.4 s transfers, and real TCP fault handlers.
It verifies the core-written CSV/JSON, pacing, drain, early EOF, reset, HTTP
errors, cancellation, deadline, and server-log disagreement. Controlled-clock
tests additionally verify exact byte attribution before, at, and after 10 s
and 110 s, fixed denominators, shared origins, and cancellation during a blocked
connect with eventual cleanup. Run with:

```sh
python3 -m unittest tests.clients.test_bulk -v
```

## Running clients together

The core CLI now constructs client contexts, runs the plugins, and finalizes
their output. Use `python3 -m netbench run short`, `python3 -m netbench run bulk`,
or `python3 -m netbench pair`; append `--help` for plugin-specific settings.
Pair runs use two threads in one process and **one exact monotonic origin**,
injected as `ShortConfig.origin_s` and `BulkConfig.start_monotonic`. Short
`scheduled_s` / `started_s` and bulk byte windows are relative to that same
value, not independent samples taken at thread entry.

`--start-at` takes absolute `time.monotonic()` seconds. A future origin holds
both clients before any request; a past origin preserves the schedule/window
boundaries and can produce late short starts or insufficient bulk coverage.
When omitted, the coordinator chooses the origin immediately before output
setup and worker launch. Thread scheduling, connection setup, and HTTP request
latency are not subtracted from elapsed time or the goodput denominators.
This coordinates application timing; it cannot guarantee simultaneous network
events or replace D5 evidence checks.

One run directory contains both client CSVs and a common summary. Effective
client settings record the shared origin. Pair metrics remain separated under
`results.clients.short.results` and `results.clients.bulk.results`; no
percentiles or byte counters are pooled. `results.first_problem` identifies
the first observed non-success client and its reason, or external cancellation
(`plugin: null`), and cannot be overwritten by the peer's cancellation. Escaping
exceptions fail the attempt; other non-success client results also cancel
the peer. Ordinary failed short requests remain D3 outcomes and do not by
themselves trigger cancellation. Cancelled and never-started requests remain
excluded from p95, and interrupted bulk goodputs remain null. SIGINT/SIGTERM
preserve partial output after both clients stop.

A short, **development-only** loopback smoke run (server in another terminal):

```sh
python3 -m netbench.server --host 127.0.0.1 --port 8080
python3 -m netbench pair --server-url http://127.0.0.1:8080 --load light \
  --request-count 4 --interval-s 0.03 --start-delay-s 0.03 \
  --warmup-s 0.04 --measurement-seconds 0.2 --duration-s 0.4 \
  --close-tolerance-s 0.08 --timeout-s 0.3 --label smoke
python3 -m unittest tests.test_cli -v
```

The integration tests use the real traffic server on ephemeral loopback ports,
short transfers, future shared origins, in-flight and pre-start signal
cancellation, and failure propagation in both directions. They require ordinary
TCP socket permission but no sudo, namespaces, or router configuration. See
`MODULE_API.md` for the composite output layout and exit codes. The decided
D2-D5 defaults and acceptance criteria are unchanged.
