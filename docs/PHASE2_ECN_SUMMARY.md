# Phase 2 ECN: results at a glance

Sara · Team 3 · Full report: [ECN_RESULTS.md](ECN_RESULTS.md)

**Question:** if the router marks packets instead of dropping them, do short downloads get faster?

## 1. What was compared

| Queue on our router | Without ECN | With ECN |
| --- | --- | --- |
| pfifo (drop-tail, "FIFO" in the charts) | drops | drops: it cannot mark |
| CoDel | drops | marks |
| RED | drops | marks |

36 accepted runs: 3 queues x ECN off/on x light/heavy load x 3 repetitions, owned 10 Mbit/s bottleneck.

## 2. Evidence: drops became marks

| Heavy load | Drops, no ECN | Drops, ECN | Marks, ECN |
| --- | ---: | ---: | ---: |
| pfifo | 526 | 461 | 0 |
| **CoDel** | **1425** | **25** | **1430** |
| RED | 1289 | 51 | 1470 |

All 201 of 201 connections negotiated ECN in every ECN run, and none in the runs without ECN.

![Router drops](../results/phase2-ecn/plots/leaf_drop_delta.svg)

![Router marks](../results/phase2-ecn/plots/leaf_mark_delta.svg)

## 3. Main result: effect on latency

| Heavy load | p95, no ECN (ms) | p95, ECN (ms) | Goodput, no ECN / ECN (Mbit/s) |
| --- | ---: | ---: | ---: |
| pfifo | 2600.8 | 2614.4 | 8.558 / 8.555 |
| **CoDel** | **359.9** | **162.5** | 8.468 / 8.473 |
| RED | 501.9 | 1166.2 | 8.476 / 8.475 |

Light load: every p95 is between 66.6 and 67.8 ms, so ECN changes nothing measurable.

![p95 of short downloads](../results/phase2-ecn/plots/p95_success_ms.svg)

## 4. Why did RED p95 go up?

Short downloads slower than 1 second, out of 200 per run:

| Heavy load | Run 1 | Run 2 | Run 3 | Total |
| --- | ---: | ---: | ---: | ---: |
| RED, no ECN | 15 | 6 | 8 | **29** |
| RED, ECN | 11 | 7 | 11 | **29** |
| CoDel, no ECN | 8 | 7 | 14 | 29 |
| CoDel, ECN | 3 | 6 | 8 | **17** |

- The RED total is the same. p95 jumps above 1 s when more than about 10 of 200 downloads are slow.
- In all six CoDel and RED runs with ECN, the number of slow downloads equals the client's SYN retransmissions
  (`TcpExtTCPSynRetrans`: CoDel 3 / 6 / 8, RED 11 / 7 / 11). This suggests lost connection-setup packets.
  It is a match of counts, not a per-request trace.

Counted from `elapsed_ms` in each run's `short_requests.csv` and from the `nstat` snapshots.

## 5. Limits

- 39 attempts: 36 accepted, 3 rejected (bulk download closed late) and replaced.
- One Linux host, near-zero RTT, 3 repetitions, owned bottleneck only.
- ECN was switched on the router and both endpoints together, so this measures the whole system.
