# Phase 2 ECN comparison: results

Owner: Sara (Phase 2 ECN work).
Procedure: [Phase 2 ECN runner and runbook](PHASE_2.md). Data: [`results/phase2-ecn/`](../results/phase2-ecn/).
All numbers below come from `summary.json` and `attempts.csv` (one row per attempt). The short-download p50
is not stored in those tables; it was recomputed per accepted run from `clients/*/short_requests.csv` with the
same linearly interpolated percentile used for p95, then summarized as the median of the 3 accepted runs.

## What was run

- Campaign `results/phase2-ecn`, 2026-12-18, about 83 minutes (first attempt 20:35 UTC, last replacement ended
  about 21:58 UTC) on Linux (kernel 6.8.0-111-generic, iproute2 6.1.0), everything inside `acn-*` network namespaces.
- Owned bottleneck: HTB 10 Mbit/s on `acn-owned:to-unowned` with one of three leaves: `pfifo limit 100`,
  CoDel (`limit 100`, default target/interval) or RED (`limit 150000 min 15000 max 45000 avpkt 1000 burst 25
  probability 0.1`), each with `ecn` or `noecn`. `cubic`; endpoint `tcp_ecn` set to 1 (`ecn`) or 0 (`noecn`)
  inside the client and server namespaces only. Idle RTT 0.031 ms.
- Workload: one bulk download 0 to 120 s (unpaced for heavy, paced at 5 Mbit/s for light) plus 200 short
  downloads of 64 KiB, one every 0.5 s from t = 10 s to 109.5 s, 3000 ms deadline.
- 12 cells (3 queues x `noecn`/`ecn` x heavy/light) x 3 repetitions = **36 accepted runs**, plus **3 rejected
  attempts** (39 attempts in total). `summary.json` reports `complete: true` and every cell has 3 of 3 accepted runs.
- Per attempt the runner saved router snapshots (before, 10, 20, 60, 100, 110 s, after), endpoint `nstat`
  before and after the workload, and a `tcpdump` capture on the client side (excluded from git by `.gitignore`;
  the parsed counts are kept in `attempts.csv` under `capture`).

## Results (median of 3 accepted runs; min to max in brackets)

p50 / p95 = short-download completion time percentiles in ms. Penalized = timeout-penalized p95.
Timeouts = failed short requests summed over the 3 runs (600 requests). Goodput = post-warmup bulk goodput
(10 to 110 s) in Mbit/s. Drops / marks = leaf counter deltas over the whole workload.

| Load | Queue | Mode | p50 | p95 | Penalized p95 | Timeouts | Goodput | Leaf drops | Leaf marks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| heavy | pfifo | noecn | 1026.9 (1002.7 to 1103.5) | 2600.8 (2541.5 to 2638.7) | 3000.0 (3000.0 to 3000.0) | 61 | 8.558 (8.557 to 8.565) | 526 (523 to 605) | 0 |
| heavy | pfifo | ecn | 1128.3 (1078.0 to 1181.8) | 2614.4 (2493.5 to 2667.6) | 3000.0 (3000.0 to 3000.0) | 76 | 8.555 (8.553 to 8.573) | 461 (365 to 489) | 0 |
| heavy | codel | noecn | 101.2 (100.7 to 102.7) | 359.9 (354.6 to 1188.7) | 359.9 (354.6 to 1188.7) | 0 | 8.468 (8.461 to 8.471) | 1425 (1413 to 1444) | 0 |
| heavy | codel | ecn | 100.7 (99.6 to 101.0) | **162.5 (145.5 to 167.9)** | 162.5 (145.5 to 167.9) | 0 | 8.473 (8.472 to 8.476) | 25 (23 to 33) | 1430 (1427 to 1442) |
| heavy | red | noecn | 165.0 (157.2 to 170.1) | 501.9 (438.6 to 1269.2) | 501.9 (438.6 to 1269.2) | 0 | 8.476 (8.457 to 8.479) | 1289 (1273 to 1304) | 0 |
| heavy | red | ecn | 144.6 (141.9 to 144.8) | 1166.2 (305.2 to 1184.5) | 1166.2 (305.2 to 1184.5) | 0 | 8.475 (8.474 to 8.490) | 51 (29 to 56) | 1470 (1463 to 1528) |
| light | pfifo | noecn | 64.6 (48.2 to 65.2) | 66.6 (66.6 to 66.6) | 66.6 (66.6 to 66.6) | 0 | 4.986 (4.981 to 4.991) | 0 | 0 |
| light | pfifo | ecn | 65.1 (65.1 to 65.4) | 66.7 (66.6 to 67.0) | 66.7 (66.6 to 67.0) | 0 | 4.984 (4.982 to 4.990) | 0 | 0 |
| light | codel | noecn | 64.2 (64.1 to 64.8) | 66.8 (66.6 to 67.0) | 66.8 (66.6 to 67.0) | 0 | 4.987 (4.986 to 4.989) | 20 (19 to 27) | 0 |
| light | codel | ecn | 65.1 (64.9 to 66.5) | 66.8 (66.6 to 67.4) | 66.8 (66.6 to 67.4) | 0 | 4.987 (4.984 to 4.989) | 0 (0 to 1) | 19 (8 to 19) |
| light | red | noecn | 64.6 (64.0 to 64.6) | 67.8 (66.8 to 71.8) | 67.8 (66.8 to 71.8) | 0 | 4.989 (4.982 to 4.990) | 74 (70 to 77) | 0 |
| light | red | ecn | 64.9 (64.8 to 65.1) | 66.7 (66.7 to 67.1) | 66.7 (66.7 to 67.1) | 0 | 4.983 (4.979 to 4.987) | 4 (3 to 6) | 64 (62 to 68) |

All failures are `timeout` and occur only in heavy `pfifo` cells, where the penalized p95 is 3000 ms in every run.
Every accepted run has `server_log_check` = `matched`. The heavy `pfifo noecn` baseline runs are saturated
(TX 9.680 to 9.701 Mbit/s) with `bottleneck_verified` = `True`; baseline run `5342c291…`.

![Short-download p95](../results/phase2-ecn/plots/p95_success_ms.svg)

![Timeout-penalized p95](../results/phase2-ecn/plots/p95_timeout_penalized_ms.svg)

![Post-warmup bulk goodput](../results/phase2-ecn/plots/post_warmup_goodput_mbps.svg)

![Short-download failure rate](../results/phase2-ecn/plots/failure_rate.svg)

## ECN effect (ecn minus noecn, difference of cell medians)

| Load | Queue | p50 (ms) | p95 (ms) | Penalized p95 (ms) | Failure rate | Goodput (Mbit/s) | Leaf drops | Leaf marks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| heavy | pfifo | +101.5 | +13.6 | 0.0 | +0.040 | -0.003 | -65 | 0 |
| heavy | codel | -0.4 | **-197.4** | -197.4 | 0 | +0.005 | -1400 | +1430 |
| heavy | red | -20.4 | +664.2 | +664.2 | 0 | -0.001 | -1238 | +1470 |
| light | pfifo | +0.5 | +0.1 | +0.1 | 0 | -0.001 | 0 | 0 |
| light | codel | +0.9 | -0.0 | -0.0 | 0 | +0.000 | -20 | +19 |
| light | red | +0.3 | -1.1 | -1.1 | 0 | -0.006 | -70 | +64 |

(Values other than p50 are the `comparisons` entries of `summary.json`.)

## Marking and endpoint evidence

Median per cell (min to max). Client CE = `IpExtInCEPkts` on `acn-client`; server delivered CE =
`TcpExtTCPDeliveredCE` on `acn-server`; capture columns are packet counts from the client-side `tcpdump`.

| Load | Queue | Mode | Leaf drops | Leaf marks | Client CE | Server delivered CE | Capture CE | Capture ECE | Capture CWR | Negotiated handshakes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| heavy | pfifo | noecn | 526 | 0 | 0 | 0 | 0 | 0 | 0 | 0 of 201 (disabled) |
| heavy | pfifo | ecn | 461 | 0 | 0 | 0 | 0 | 0 | 41 (41 to 44) | 201 of 201 |
| heavy | codel | noecn | 1425 (1413 to 1444) | 0 | 0 | 0 | 0 | 0 | 0 | 0 of 201 (disabled) |
| heavy | codel | ecn | 25 (23 to 33) | 1430 (1427 to 1442) | 4197 (4155 to 4261) | 14355 (14179 to 14421) | 1430 (1427 to 1442) | 4956 (4882 to 5009) | 1345 (1344 to 1356) | 201 of 201 |
| heavy | red | noecn | 1289 (1273 to 1304) | 0 | 0 | 0 | 0 | 0 | 0 | 0 of 201 (disabled) |
| heavy | red | ecn | 51 (29 to 56) | 1470 (1463 to 1528) | 3631 (3609 to 3671) | 13892 (13826 to 13909) | 1469 (1463 to 1528) | 5366 (5353 to 5385) | 798 (787 to 800) | 201 of 201 |
| light | pfifo | noecn | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 of 201 (disabled) |
| light | pfifo | ecn | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 201 of 201 |
| light | codel | noecn | 20 (19 to 27) | 0 | 0 | 0 | 0 | 0 | 0 | 0 of 201 (disabled) |
| light | codel | ecn | 0 (0 to 1) | 19 (8 to 19) | 57 (24 to 58) | 145 (87 to 150) | 19 (8 to 19) | 49 (29 to 53) | 19 (8 to 19) | 201 of 201 |
| light | red | noecn | 74 (70 to 77) | 0 | 0 | 0 | 0 | 0 | 0 | 0 of 201 (disabled) |
| light | red | ecn | 4 (3 to 6) | 64 (62 to 68) | 152 (135 to 153) | 817 (769 to 845) | 64 (62 to 68) | 353 (323 to 357) | 55 (54 to 60) | 201 of 201 |

- Handshake negotiation: every `ecn` run negotiated classic ECN on all 201 completed handshakes with no
  fallback; every `noecn` run had all 201 handshakes without ECN and no ECT/CE/ECE/CWR packets.
- Router marks and the capture agree: in CoDel and RED `ecn` runs the capture CE count matches the leaf mark
  delta (heavy CoDel 1430, heavy RED 1469 vs 1470 median marks).
- Client `IpExtInCEPkts` is larger than the router mark count (for example heavy CoDel ECN 4197 vs 1430).
  The counters cover different points and windows (nstat runs from before the first workload connection to
  after the pair exits), and CE-marked packets can be counted more than once when retransmitted or forwarded;
  the cause was not measured.
- `pfifo` never marks: heavy `pfifo ecn` negotiated ECN and carried ECT data (median 32324 ECT packets) but
  shows 0 marks and 0 CE. It does show a median of 41 CWR packets with 0 ECE.
- Light-load CoDel and RED `ecn` runs also marked a few packets (median 19 and 64), with matching CE/ECE/CWR.

![Leaf drops](../results/phase2-ecn/plots/leaf_drop_delta.svg)

![Leaf marks](../results/phase2-ecn/plots/leaf_mark_delta.svg)

## Interpretation

- **Heavy CoDel with ECN:** median p95 fell from 359.9 to 162.5 ms and the ranges do not overlap
  (354.6 to 1188.7 vs 145.5 to 167.9). Most congestion signals became marks instead of drops
  (drops 1425 to 25, marks 1430), and the bulk goodput did not change (8.468 vs 8.473 Mbit/s).
- **Heavy RED with ECN:** marks replaced most drops (1289 drops to 51 drops and 1470 marks), and p50 fell
  from 165.0 to 144.6 ms. The median p95, however, rose from 501.9 to 1166.2 ms. Both RED ECN and RED noecn
  have one run far above the other two (1166.2 and 1184.5 vs 305.2 for RED ECN; 1269.2 vs 438.6 and 501.9
  for RED noecn), so with three repetitions the median p95 is sensitive to a single run. No latency benefit
  of ECN for RED is shown by this campaign.
- **Heavy pfifo:** ECN cannot help because `pfifo` drops rather than marks. p95 is about 2.6 s in both modes,
  with 61 and 76 timeouts. The p50 difference (+101.5 ms) is within the spread of the runs.
- **Light load:** all cells are between 66.6 and 67.8 ms p95 and about 4.98 to 4.99 Mbit/s goodput; ECN
  changes nothing measurable.
- **Throughput:** ECN changed bulk goodput by at most 0.006 Mbit/s in any cell.

## Rejected attempts (3), all kept in `attempts.csv`

All three are heavy `pfifo ecn`. The bulk connection closed after 123 s (`bulk_closed_late`: 123.34 s,
123.29 s and 123.15 s), outside the 119 to 123 s close window, so the workload was recorded as failed
(`invalid_evidence:execution/cleanup failed`). Endpoint settings were restored in every case.

- `df6ccc52…` (repetition 1), replaced by `e8f6f7e3…`, which was also rejected and replaced by `98719bc6…` (accepted).
- `8ef1ce4a…` (repetition 2), replaced by `7e70b4dd…` (accepted).

The accepted heavy `pfifo` runs closed between 122.66 and 122.87 s, close to the 123 s limit. No run was
rejected for its latency, failure or goodput outcome.

## Limits

- One Linux host with virtual links and a very small idle RTT (0.031 ms). Absolute values may differ on real
  hardware or with a realistic RTT.
- Only three repetitions per cell; heavy RED p95 varies widely between runs.
- Only the owned bottleneck and classic ECN (RFC 3168) were tested.
- Packet captures (`*.pcap`) are not stored in git; the parsed capture counts are in `attempts.csv` and each
  `evaluation.json`.
- Absolute paths recorded during the runs were rewritten to paths relative to the repository root.

## Files in `results/phase2-ecn/`

| File | Content |
| --- | --- |
| `plan.json` | Plan with the 36 original attempts and the 3 linked replacements |
| `attempts.csv` | One row per attempt (39): acceptance and reasons, metrics, router drops/marks, endpoint `nstat` deltas, capture counts |
| `summary.json` | Per-cell accepted counts, median/min/max, and ecn-minus-noecn comparisons |
| `<run_id>/` | Per attempt: `attempt.json`, `evaluation.json`, `environment.json`, router snapshots, `nstat` snapshots, client records, server log, command logs |
| `plots/*.svg` | The six charts linked above |
