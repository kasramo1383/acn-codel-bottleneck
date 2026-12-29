# Parallel download campaign · run protocol

The [design](../../docs/phase2-review/parallel-downloads.md) specifies the two experiments. This is a separate campaign alongside the original Phase 2 study. All times use the same VM monotonic clock. The driver records the plan, source checksums, configuration and randomized order before starting the first attempt. The pilot has shorter loads and is excluded from all main comparisons.

## Cases and comparisons

Five blocks use seed 23122026. Each block contains the following seven cases in random order. All protocols use the same certificate within a batch. All of A's connections run in one process. B has its own process. Both preconnect with a full handshake, then issue GETs at a common release time. Connection teardown is outside the measurement.

1. For the steady workload, A opens one or eight HTTP/1.1 connections (one GET per connection), or HTTP/3 with one connection and one stream, one connection and eight streams, or eight connections and one stream each. B opens one HTTP/1.1 connection. A and B request 70 seconds of continuous data. C runs the existing 100 fresh 64 KiB downloads at 500 ms intervals starting at 10 seconds. C alternates transport and starts with TCP in odd blocks and QUIC in even blocks. Measure useful bulk bytes in [10, 60) seconds. Compare HTTP/3 8 × 1 against 1 × 8 first. Use TCP 8 × 1 against 1 × 1 as the TCP parallelism comparison. Inspect extra streams on one QUIC connection against the single-stream baseline.
2. In the file race, A requests eight numbered 4 MiB objects composing a unique 32 MiB payload over HTTP/3 1 × 8 or 8 × 1. B requests 2 MiB over HTTP/1.1. No C. Check each body against its expected bytes. Compare last required byte times from release in the two layouts. If A is faster in the eight-connection case, run five separate A-only pairs with the same files to measure how much speedup is possible in the absence of B.

Compare within each block and report median per-run values, ranges and paired changes. C's p95 is nearest rank separately for each protocol per run, with failures counted and assigned 10 seconds in a separate penalized p95. Fairness uses only backlogged A and B. Sum bytes across streams before calculating connection rates and across connections before calculating user rates. Keep throughput, utilization, delay, drops and failures visible regardless of direction.

## Checks

Confirm 10 Mbit/s HTB, FQ-CoDel limit 100 with ECN off, 20 ms netem per direction, CUBIC, source address and disabled offloads. Verify counts, identifiers, connection and stream membership, unique transport five-tuples, pre-established sessions, starting within 100 ms of release, successful bulk responses with matching server counts, finite file contents and uninterrupted workload coverage spanning the measurement window. Require the planned C schedule, at most 100 ms of launch lateness, no kernel UDP errors, clean process exits and router evidence. C failures are outcomes. Report CPU usage and idle gaps as diagnostics. Preserve incomplete attempts and retry only documented technical failures. No drop count, throughput minimum, or treatment effect determines inclusion.
