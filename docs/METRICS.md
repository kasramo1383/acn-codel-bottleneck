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
no attempts. Failure reasons are counted by the future plugin, not this module.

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
future plugin must report JSON `null` with `insufficient_measurement_window`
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

Status: Open. Use the [decision register](PHASE_1.md#decision-register) to check prerequisites before finalizing.

- Pick a fixed client measurement window within the bulk interval. Measure goodput from the bytes the client receives. Set a warmup only if reporting post-warmup goodput.
- Decide how to flag early EOF. A fixed client window or the existing server log is enough to check when the transfer stopped.

## Tests

Run from the repository root using only the standard library:

```sh
python3 -m unittest discover -s tests -v
```
