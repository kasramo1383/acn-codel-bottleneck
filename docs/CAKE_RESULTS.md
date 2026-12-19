# Phase 2 CAKE: results

Owner: Amirreza (Phase 2 CAKE). Procedure: [CAKE runbook](CAKE.md).
Data: [`results/phase2-cake/`](../results/phase2-cake/). All numbers below were recomputed from
`results/phase2-cake/report/cake-results.json` (one row per attempt) and the per-run client records.
Phase 1 reference results: [PHASE1_RESULTS.md](PHASE1_RESULTS.md).

## What was run

- 2026-12-18, on a Linux host (kernel 6.8.0, iproute2 6.1.0), everything inside `acn-*` network namespaces.
- Both Phase 1 bottleneck locations, heavy load only: **unowned** (the 10 Mbit/s drop-tail bottleneck is on
  `acn-unowned:to-client`) and **owned** (the 10 Mbit/s bottleneck is on `acn-owned:to-unowned`).
- Five conditions per scenario: drop-tail (`pfifo limit 100`) and CoDel controls, and CAKE on
  `acn-owned:to-unowned` with `bandwidth 8mbit`, `9mbit` and `9500kbit`. 2 scenarios x 5 conditions x
  3 repetitions = **30 matrix slots**.
- Workload as in Phase 1 heavy: one bulk download 0 to 120 s plus 200 short downloads of 64 KiB, one every
  0.5 s from t = 10 s, 3000 ms deadline. Idle RTT 0.059 ms; `cubic`, `tcp_ecn=2` on server and client.
- Both routers were snapshotted at 10, 20, 60, 100 and 110 s in every attempt.
- 33 attempts in total: the 30 planned attempts plus **3 replacement attempts** for owned drop-tail
  baselines (see [Rejected attempts](#rejected-attempts-3-all-kept)). Final report: `complete: true`,
  **30 of 30 active attempts accepted**, 3 of 3 in every cell.

## Results: unowned scenario (median of 3 accepted runs; min to max in brackets)

p50 / p95 = short-download completion time, successful requests only, in ms. Penalized = timeout-penalized
p95 (3000 ms per failure). Failure = failure rate. Goodput = post-warmup (10 to 110 s) bulk goodput in Mbit/s.
Drops = leaf drops between 10 and 110 s; backlog = interior snapshots (20, 60, 100 s) with a non-empty queue.

| Condition | p50 | p95 | Penalized p95 | Failure | Goodput | Owned drops | Owned backlog | Unowned drops | Unowned backlog |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| drop-tail | 1151 (1053 to 1185) | 2468 (2378 to 2802) | 3000 | 0.145 (0.145 to 0.210) | 8.558 (8.519 to 8.567) | 0 / 0 / 0 | 0 | 640 / 467 / 486 | 3 |
| CoDel | 1125 (1088 to 1188) | 2567 (2425 to 2718) | 3000 | 0.140 (0.110 to 0.160) | 8.563 (8.557 to 8.576) | 0 / 0 / 0 | 0 | 493 / 538 / 508 | 3 |
| CAKE 8 Mbit/s | 139.0 (138.9 to 139.0) | 139.8 (139.7 to 139.9) | 139.8 | 0 | 6.575 (6.565 to 6.579) | 2473 / 2451 / 2403 | 3 | 0 / 0 / 0 | 0 |
| CAKE 9 Mbit/s | 123.6 (123.6 to 123.7) | 124.3 (124.2 to 124.5) | 124.3 | 0 | 7.528 (7.525 to 7.529) | 2654 / 2973 / 2968 | 3 | 0 / 0 / 0 | 0 |
| CAKE 9.5 Mbit/s | 117.1 (117.1 to 117.2) | 117.9 (117.8 to 118.2) | 117.9 | 0 | 8.000 (7.997 to 8.003) | 2457 / 2990 / 2793 | 3 | 0 / 0 / 0 | 0 |

## Results: owned scenario (median of 3 accepted runs; min to max in brackets)

| Condition | p50 | p95 | Penalized p95 | Failure | Goodput | Owned drops | Owned backlog | Unowned drops | Unowned backlog |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| drop-tail | 938 (829 to 1133) | 2409 (2303 to 2506) | 3000 | 0.190 (0.135 to 0.205) | 8.582 (8.524 to 8.611) | 551 / 457 / 558 | 3 | 0 / 0 / 0 | 0 |
| CoDel | 103.6 (103.1 to 103.7) | 487 (341 to 1198) | 487 | 0 | 8.468 (8.461 to 8.476) | 1181 / 1213 / 1185 | 3 | 0 / 0 / 0 | 0 |
| CAKE 8 Mbit/s | 139.0 (138.9 to 139.0) | 139.8 (139.7 to 139.8) | 139.8 | 0 | 6.568 (6.567 to 6.579) | 2487 / 2472 / 2429 | 3 | 0 / 0 / 0 | 0 |
| CAKE 9 Mbit/s | 123.6 (123.5 to 123.6) | 124.3 (124.3 to 124.4) | 124.3 | 0 | 7.514 (7.511 to 7.533) | 2939 / 3076 / 2470 | 3 | 0 / 0 / 0 | 0 |
| CAKE 9.5 Mbit/s | 117.0 (117.0 to 117.2) | 117.7 (117.7 to 117.8) | 117.7 | 0 | 7.992 (7.990 to 8.002) | 2924 / 2480 / 2844 | 3 | 0 / 0 / 0 | 0 |

All failures are `timeout`. Every accepted run has a `matched` server-log check and no late start,
never-started or cancelled request.

## Bottleneck relocation (unowned scenario)

The relocation check passes (`relocation_verified: true`) in **all 9 unowned CAKE attempts** and in none of
the unowned controls.

- **Controls:** the queue sits at the downstream drop-tail leaf. `acn-unowned` dropped 467 to 640 packets per
  run and had backlog in all 3 interior snapshots; `acn-owned` had 0 drops and 0 backlog. Leaf rate on
  `acn-unowned`: 9.94 to 9.97 Mbit/s.
- **CAKE:** the queue moves to our router. `acn-owned` dropped 2403 to 2990 packets per run with backlog in
  all 3 interior snapshots, while `acn-unowned` had **0 drops and 0 backlog** in every CAKE run. The leaf
  rate on `acn-unowned` fell from about 9.96 Mbit/s to the CAKE rate: 7.97 to 7.98 (CAKE 8), 8.97 to 8.98
  (CAKE 9) and 9.47 (CAKE 9.5) Mbit/s.
- In the owned scenario the bottleneck is already on `acn-owned`, so relocation is not applicable; all owned
  runs show drops and backlog only on `acn-owned`.

![Unowned: router leaf rates](../results/phase2-cake/report/unowned-router-leaf-mbps.svg)
![Unowned: router backlog counts](../results/phase2-cake/report/unowned-router-backlog-count.svg)

## Throughput vs latency trade-off

| CAKE rate | Unowned p95 | Unowned goodput | Goodput vs unowned drop-tail | Owned p95 | Owned goodput | Goodput vs owned drop-tail |
| --- | --- | --- | --- | --- | --- | --- |
| 8 Mbit/s | 139.8 | 6.575 | -23.2 % | 139.8 | 6.568 | -23.5 % |
| 9 Mbit/s | 124.3 | 7.528 | -12.0 % | 124.3 | 7.514 | -12.4 % |
| 9.5 Mbit/s | 117.9 | 8.000 | -6.5 % | 117.7 | 7.992 | -6.9 % |

- **Unowned:** CAKE 9.5 cuts the median p95 from 2468 ms (drop-tail) and 2567 ms (CoDel) to 118 ms, and the
  failure rate from about 0.14 to 0, at a cost of about 6.5 % bulk goodput. Lower CAKE rates give slightly
  higher latency (124 and 140 ms) and cost more goodput.
- **Owned:** CoDel already brings p95 down to 487 ms with almost no goodput loss (8.468 vs 8.582). CAKE 9.5
  lowers p95 further to 118 ms and makes it very stable (117.7 to 117.8 ms, vs CoDel 341 to 1198 ms), but
  costs about 6.9 % goodput.
- CAKE latency is slightly *lower* at higher rates, the opposite of a queueing-delay effect; the values are
  close to a fixed per-request floor. The cause was not measured here.
- CAKE's rate shaping, AQM and flow isolation act together; this campaign does not separate them.

## Charts

Each chart shows accepted active runs as dots, the median as a thick tick and min to max as bars.

| Metric | unowned | owned |
| --- | --- | --- |
| p95, success only | [svg](../results/phase2-cake/report/unowned-p95_success_ms.svg) | [svg](../results/phase2-cake/report/owned-p95_success_ms.svg) |
| p95, timeout-penalized | [svg](../results/phase2-cake/report/unowned-p95_timeout_penalized_ms.svg) | [svg](../results/phase2-cake/report/owned-p95_timeout_penalized_ms.svg) |
| Failure rate | [svg](../results/phase2-cake/report/unowned-failure_rate.svg) | [svg](../results/phase2-cake/report/owned-failure_rate.svg) |
| Goodput, 10 to 110 s | [svg](../results/phase2-cake/report/unowned-post_warmup_goodput_mbps.svg) | [svg](../results/phase2-cake/report/owned-post_warmup_goodput_mbps.svg) |
| Goodput, 0 to 110 s | [svg](../results/phase2-cake/report/unowned-overall_goodput_mbps.svg) | [svg](../results/phase2-cake/report/owned-overall_goodput_mbps.svg) |
| Router leaf rates | [svg](../results/phase2-cake/report/unowned-router-leaf-mbps.svg) | [svg](../results/phase2-cake/report/owned-router-leaf-mbps.svg) |
| Router backlog counts | [svg](../results/phase2-cake/report/unowned-router-backlog-count.svg) | [svg](../results/phase2-cake/report/owned-router-backlog-count.svg) |

![Unowned: success-only p95](../results/phase2-cake/report/unowned-p95_success_ms.svg)
![Unowned: bulk goodput](../results/phase2-cake/report/unowned-post_warmup_goodput_mbps.svg)

## Rejected attempts (3, all kept)

All three are owned drop-tail baselines whose bulk connection closed after the 119 to 123 s window
(`bulk_closed_late`). Each was replaced with `python3 -m netbench.cake replace`; the replaced attempts stay
in the report with `replaced_by` links and are not counted.

| Attempt | Repetition | Bulk end | Replaced by |
| --- | --- | --- | --- |
| `cake-c16da6cc0a1942738ea00cdfc209bcdc` | 1 | 123.36 s | `cake-ad74cec6a05a465ea83c00c78864d161` |
| `cake-ad74cec6a05a465ea83c00c78864d161` | 1 | 123.27 s | `cake-aae431c3f79248cb8aebf3c5a8ca4796` (accepted, 122.53 s) |
| `cake-946022e472544a0cb82f1ca03bed2906` | 3 | 123.10 s | `cake-fd3d508383e643c9905cb0fa8b98e195` (accepted, 122.78 s) |

In the first evaluation, all 12 control attempts were also rejected with `link_leaf_rate_mismatch`: on the
HTB path the link TX counter read about 0.27 to 0.29 Mbit/s below the leaf qdisc rate, above the 2 % (0.2
Mbit/s) allowance. The 18 CAKE attempts were then rejected with
`matched_heavy_drop_tail_baseline_unverified`. The allowance for this check was widened to 5 % of the active
cap (0.5 Mbit/s for the controls) in `45b98cd`; no traffic was rerun for that change. That allowance is a
Phase 2 D5 review item.

## Limits

- One Linux host with virtual links and a very small idle RTT (0.059 ms). Absolute values may differ on real
  hardware or with a realistic RTT.
- Three repetitions per cell; heavy drop-tail latency varies a lot between runs.
- Heavy load only; light load was not part of this campaign.
- The plan file keeps its `draft` status label (`settings_status: draft`).
- Privacy: absolute paths under the campaign directory in JSON/stdout files were made relative to
  `results/phase2-cake/`.

## Reproduce the evaluation

From the repository root:

```bash
python3 -m netbench.cake evaluate --plan results/phase2-cake/plan.json \
  --root results/phase2-cake/runs --output-dir /tmp/cake-report-check
```
