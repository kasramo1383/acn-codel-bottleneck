# Phase 1 drop evaluation: results

Owner: Sara (D3 short client, drop evaluation). Procedure: [DROP_EVALUATION.md](DROP_EVALUATION.md).
Data: [`results/drop-eval/`](../results/drop-eval/). All numbers below were recomputed from
`results/drop-eval/drop-results.csv` (one row per attempt) and match `drop-summary-medians.csv` and `drop-summary-ranges.csv`.

## What was run

- Campaign `drop-916b505c3ad840fbb604f3b7ae1ebade`, 2026-12-03, about 2.5 h (13:55 to 16:27 UTC) on a Linux host (kernel 6.8, iproute2 6.1.0), everything inside `acn-*` network namespaces.
- netem random loss of **0 / 0.1 / 1 %** on an IFB device (`ifb-drop`) inside `acn-client`, netem `limit 10000` packets.
- 18 cells (owned light, owned heavy, unowned heavy; drop-tail and CoDel; three loss levels) x 3 repetitions = **54 accepted runs**, plus **12 rejected attempts** (66 attempts in total). `complete: true`.
- Clean heavy drop-tail baseline: shaped link measured at 9.707 Mbit/s.
- Short client: 200 requests of 64 KiB, one every 0.5 s from t = 10 s, 3000 ms penalty per failure for the penalized p95.

## Results (median of 3 accepted runs; min to max in brackets)

p95 = short-download p95, success only, in ms. Failure = failure rate. Goodput = post-warmup (10 to 110 s) bulk goodput in Mbit/s.

| Case | Loss | drop-tail p95 | drop-tail failure | CoDel p95 | CoDel failure | drop-tail goodput | CoDel goodput |
| --- | --- | --- | --- | --- | --- | --- | --- |
| owned heavy | 0 % | 2655 (2521 to 2673) | 0.145 (0.100 to 0.175) | 346 (205 to 356) | 0 | 8.597 (8.570 to 8.606) | 8.493 (8.486 to 8.504) |
| owned heavy | 0.1 % | 1046 (982 to 1858) | 0.045 (0.045 to 0.130) | 360 (356 to 433) | 0 | 8.529 (8.529 to 8.576) | 8.485 (8.476 to 8.491) |
| owned heavy | 1 % | 290 (276 to 463) | 0 | 408 (357 to 1198) | 0 | 8.399 (8.394 to 8.439) | 8.372 (8.344 to 8.375) |
| unowned heavy | 0 % | 2642 (2465 to 2793) | 0.125 (0.075 to 0.160) | 2540 (2481 to 2592) | 0.160 (0.155 to 0.180) | 8.566 (8.545 to 8.586) | 8.555 (8.439 to 8.593) |
| unowned heavy | 0.1 % | 1696 (656 to 2165) | 0.060 (0.045 to 0.105) | 1149 (1001 to 2070) | 0.105 (0.045 to 0.110) | 8.545 (8.533 to 8.553) | 8.575 (8.524 to 8.590) |
| unowned heavy | 1 % | 322 (263 to 598) | 0 | 271 (271 to 321) | 0 | 8.392 (8.382 to 8.432) | 8.417 (8.400 to 8.418) |
| owned light | 0 % | 66.6 (66.5 to 66.6) | 0 | 66.5 (65.9 to 66.5) | 0 | 4.994 (4.993 to 4.997) | 4.997 (4.994 to 4.997) |
| owned light | 0.1 % | 66.6 (66.6 to 66.8) | 0 | 66.7 (66.5 to 66.8) | 0 | 4.996 (4.992 to 4.998) | 4.992 (4.991 to 4.995) |
| owned light | 1 % | 91.1 (89.8 to 96.9) | 0 | 86.7 (75.9 to 99.6) | 0 | 4.991 (4.974 to 4.993) | 4.988 (4.981 to 4.991) |

Timeout-penalized p95 (median) is 3000 ms in these cells: owned heavy drop-tail 0 %, unowned heavy both policies at 0 % and 0.1 %. Owned heavy drop-tail at 0.1 % is 2293 ms; it equals the success-only p95 in every cell with no failures. See the CSV for every per-run value.

### Plots

Each plot shows the accepted runs as dots, the median as a line and min to max as bars, against configured loss.

Owned heavy: success-only p95 and failure rate.

![Owned heavy, success-only p95](../results/drop-eval/plots/owned-heavy-p95_success_ms.svg)
![Owned heavy, failure rate](../results/drop-eval/plots/owned-heavy-failure_rate.svg)

Unowned heavy and owned light: success-only p95.

![Unowned heavy, success-only p95](../results/drop-eval/plots/unowned-heavy-p95_success_ms.svg)
![Owned light, success-only p95](../results/drop-eval/plots/owned-light-p95_success_ms.svg)

Owned heavy: bulk goodput (10 to 110 s).

![Owned heavy, bulk goodput](../results/drop-eval/plots/owned-heavy-post_warmup_goodput_mbps.svg)

The other seven plots (timeout-penalized p95, and failure rate and goodput for the other cases) are in
[`results/drop-eval/plots/`](../results/drop-eval/plots/).

## Interpretation

- **Owned heavy, no loss:** CoDel's median p95 is about 2309 ms lower than drop-tail's (346 vs 2655) with no failures; ranges do not overlap. The clear difference persists at 0.1 % loss.
- **Owned heavy, 1 % loss:** the medians (290 vs 408) favour drop-tail, but the ranges overlap (one CoDel run was 1198 ms) with only three repetitions: **inconclusive**, not a drop-tail win.
- Injected loss itself shortens the standing queue (TCP backs off), so the policy difference shrinks as loss grows. Mechanism not measured directly.
- **Unowned heavy:** ranges overlap at every loss level; changing the upstream queue does not help when the bottleneck is downstream drop-tail.
- **Owned light:** the queue is nearly empty, policy makes no difference; 1 % loss adds about 20 to 25 ms to both.
- **Goodput:** heavy 8.34 to 8.61 Mbit/s in every accepted run, light about 5.0. CoDel cost about 0.1 Mbit/s at zero loss (owned heavy).
- CoDel does not prevent externally injected loss. Queue-drop counts in the CSV (for example owned heavy at 0 % loss, median 1418 for CoDel vs 531 for drop-tail) mix AQM and limit drops and were not separated.

## Observed vs configured loss

Observed loss-stage fraction (netem drops / packets entering the stage) over the 18 accepted runs at each configured level: 0.1 % configured gave 0.023 % to 0.043 %; 1 % configured gave 0.29 % to 0.51 %; 0 % gave 0. Configured and observed values are recorded separately; the reason for the gap was not investigated (counting unit or segmentation effects are possible but unverified).

## Rejected attempts (12), all kept in the CSV

- 2 x `unverified_configuration_matches` (owned light, CoDel, 0 % loss, repetition 1): a bug in the CoDel configuration check, fixed mid-run; the next retry was accepted.
- 10 x bulk connection closed 123.1 to 123.6 s after start, outside the 119 to 123 s window (reasons include `bulk_close_outside_119_123`, `pair_invalid`, `unverified_shared_origin_verified`, `unverified_evidence_complete`). All heavy load; 5 drop-tail, 5 CoDel. Accepted runs closed between 120.0 and 123.0 s.
- No run was rejected for its latency or failure outcome. One more attempt (seq 56) was interrupted by hand while the driver was being patched and produced no attempt record.

## Deviations and limits

- **Seed is null in every run:** the installed tc (iproute2 6.1.0) does not support a netem seed, so plans were generated with `--seed-unsupported`. The identical loss pattern cannot be replayed. (`plans/` holds the used plan; the seeded plan was not used.)
- **D2 (Nima) loss-level approval and D1 (Kasra) IFB placement/limit approval were NOT OBTAINED.** Repo defaults were used and "NOT OBTAINED" is recorded in the evidence.
- **loss_limited flag:** all 12 owned-light runs at 0.1 % and 1 % loss are flagged automatically (shaped-interface TX 6.17 to 6.27 Mbit/s over 10 to 110 s, below the 9 Mbit/s clean-baseline gate). Light load offers about 6 Mbit/s, so the gate is expected to trip; goodput stayed about 5.0 Mbit/s. The flag was not confirmed by a reviewer.
- Only three repetitions per cell; between-run spread is large in some cells (for example CoDel owned heavy at 1 %).
- Short-client deadline and metrics follow D3 and were not changed.

## Files in `results/drop-eval/`

| File | Content |
| --- | --- |
| `drop-results.csv`, `drop-results.json` | Full per-attempt table (66 rows) and results JSON (`netbench.dropeval.results` 1.0) |
| `drop-summary-medians.csv` | Median per cell (18 rows) |
| `drop-summary-ranges.csv` | Median, min and max per cell for both p95 values, failure rate and both goodputs, plus total failures and loss-limited runs (18 rows) |
| `plots/*.svg` | The 12 generated plots (4 metrics x 3 case/load) |
| `plans/plan.json`, `plans/plan-retry13-final.json` | Original plan and the final plan with all replacement links |
| `progress-log.txt` | Orchestrator log (`progress.log`; renamed because `*.log` is git-ignored) |
| `lab/attempts/` | One attempt record per attempt (66 JSON files) |
| `lab/evidence/<run_id>/` | Per-attempt evidence: timed router, class, netem and ingress snapshots, pre-run reset and link state, pair command and stdout/stderr, server stdout/stderr (6752 files) |
| `lab/results.tar.gz` | Client records per attempt (`short_requests.csv`, `bulk.csv`, `summary.json`; 207 files), archived because their paths are longer than the 260-character Windows limit. Extract with `tar -xzf lab/results.tar.gz -C lab` |
| `lab/server/` | Server request log (JSON Lines) per attempt and per baseline run |
| `lab/baseline/`, `lab/baseline-owned-out.txt` | Raw clean heavy drop-tail baseline runs (owned and unowned) and the baseline output (`.out` renamed to `.txt` because `*.out` is git-ignored) |
| `lab/plan.json`, `lab/plan-retry1.json` to `lab/plan-retry13.json`, `lab/plan-seeded-NOT-USED.json`, `lab/plan-printed.txt` | Original plan, the 13 retry plans, the seeded plan that was not used, and the printed plan |
| `lab/environment.txt`, `lab/driver-out.txt`, `lab/driver-state.json` | tc version, idle RTT, interface features and kernel; driver output (`driver.out` renamed); final driver state |
| `lab/report-1/` | An earlier intermediate report (superseded by the files above) |

The complete raw campaign (`drop-campaign.tar.gz`) is in `lab/`, except `progress.log`, which is already here as `progress-log.txt`. All paths in the CSV, JSON and plan files are relative to `results/drop-eval/`; the summary and evidence paths in `drop-results.csv` point to files in `lab/` (client summaries inside `lab/results.tar.gz`). The orchestrator script `orch.py` appears in a traceback in `driver-out.txt` but is not part of the archive.
