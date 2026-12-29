# Phase 2 CAKE: results at a glance

Amirreza · Team 3 · Full report: [CAKE_RESULTS.md](CAKE_RESULTS.md)

**Question:** when the bottleneck is on a router we do not control, can we still cut latency, and at what cost?

## 1. Idea: move the queue to our router

| | Our router | Next router (10 Mbit/s) |
| --- | --- | --- |
| **Before:** drop-tail or CoDel | no limit, empty queue | **queue is here** |
| **After:** CAKE at 8 / 9 / 9.5 Mbit/s | **queue is here** | empty queue |

30 accepted runs: 2 bottleneck locations x 5 conditions x 3 repetitions, heavy load.

## 2. Main result: latency when the bottleneck is not ours

| Unowned | p95 (ms) | Failed downloads | Bulk goodput (Mbit/s) |
| --- | ---: | ---: | ---: |
| drop-tail | 2468 | 14.5 % | 8.558 |
| CoDel | 2567 | 14.0 % | 8.563 |
| CAKE 8 | 139.8 | 0 | 6.575 |
| CAKE 9 | 124.3 | 0 | 7.528 |
| **CAKE 9.5** | **117.9** | **0** | **8.000** |

![Unowned: p95 of short downloads](../results/phase2-cake/report/unowned-p95_success_ms.svg)

## 3. Evidence: the queue really moved

| Per run | Our router: drops | Our router: queue seen | Next router: drops | Next router: queue seen |
| --- | ---: | ---: | ---: | ---: |
| drop-tail / CoDel | 0 | 0 of 3 | 467 to 640 | 3 of 3 |
| **CAKE (all 9 runs)** | **2403 to 2990** | **3 of 3** | **0** | **0 of 3** |

![Unowned: how often each router had a queue](../results/phase2-cake/report/unowned-router-backlog-count.svg)

## 4. Cost: throughput

| CAKE rate | p95 (ms) | Goodput vs drop-tail |
| --- | ---: | ---: |
| 8 | 139.8 | -23.2 % |
| 9 | 124.3 | -12.0 % |
| **9.5** | **117.9** | **-6.5 %** |

![Unowned: bulk goodput](../results/phase2-cake/report/unowned-post_warmup_goodput_mbps.svg)

## 5. When the bottleneck is ours

| Owned | p95 (ms), min to max | Goodput (Mbit/s) |
| --- | ---: | ---: |
| drop-tail | 2409 (2303 to 2506) | 8.582 |
| CoDel | 487 (341 to 1198) | 8.468 |
| **CAKE 9.5** | **117.7 (117.7 to 117.8)** | **7.992** |

![Owned: p95 of short downloads](../results/phase2-cake/report/owned-p95_success_ms.svg)

## 6. Limits

- 33 attempts: 30 accepted, 3 rejected (bulk download closed late) and replaced.
- One counter check was relaxed from 2 % to 5 % after seeing the data. It does not change any latency or goodput value.
- CAKE combines shaping, flow isolation and AQM. This campaign does not separate them.
- One Linux host, near-zero RTT, 3 repetitions, a fixed and known 10 Mbit/s link.
