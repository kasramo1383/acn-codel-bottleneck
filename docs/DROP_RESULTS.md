# Phase 1 drop evaluation: results

Owner: Sara (D3 short client, drop evaluation). Procedure: [DROP_EVALUATION.md](DROP_EVALUATION.md).
Data: [`results/drop-eval/`](../results/drop-eval/). All numbers below were recomputed from
`results/drop-eval/drop-results.csv` (one row per attempt) and match `drop-summary-medians.csv`.

## What was run

- Campaign `drop-916b505c3ad840fbb604f3b7ae1ebade`, 2026-12-03, about 2.5 h (13:55 to 16:27 UTC) on one shared Linux server (kernel 6.8, iproute2 6.1.0), everything inside `acn-*` network namespaces.
- netem random loss of **0 / 0.1 / 1 %** on an IFB device (`ifb-drop`) inside `acn-client`, netem `limit 10000` packets.
- 18 cells (owned light, owned heavy, unowned heavy; drop-tail and CoDel; three loss levels) x 3 repetitions = **54 accepted runs**, plus **12 rejected attempts** (66 attempts in total). `complete: true`.
- Clean heavy drop-tail baseline: shaped link measured at 9.707 Mbit/s.
- Short client: 200 requests of 64 KiB, one every 0.5 s from t = 10 s, 3000 ms penalty per failure for the penalized p95.

## Results (median of 3 accepted runs; min to max in brackets)

p95 = short-download p95, success only, in ms. Failure = failure rate. Goodput = post-warmup (10 to 110 s) bulk goodput in Mbit/s.

| Case | Loss | drop-tail p95 | drop-tail failure | CoDel p95 | CoDel failure | drop-tail goodput | CoDel goodput |
| --- | --- | --- | --- | --- | --- | --- | --- |
| owned heavy | 0 % | 2655 (2521 to 2673) | 0.145 | 346 (205 to 356) | 0 | 8.597 | 8.493 |
| owned heavy | 0.1 % | 1046 (982 to 1858) | 0.045 | 360 (356 to 433) | 0 | 8.529 | 8.485 |
| owned heavy | 1 % | 290 (276 to 463) | 0 | 408 (357 to 1198) | 0 | 8.399 | 8.372 |
| unowned heavy | 0 % | 2642 (2465 to 2793) | 0.125 | 2540 (2481 to 2592) | 0.160 | 8.566 | 8.555 |
| unowned heavy | 0.1 % | 1696 (656 to 2165) | 0.060 | 1149 (1001 to 2070) | 0.105 | 8.545 | 8.575 |
| unowned heavy | 1 % | 322 (263 to 598) | 0 | 271 (271 to 321) | 0 | 8.392 | 8.417 |
| owned light | 0 % | 66.6 (66.5 to 66.6) | 0 | 66.5 (65.9 to 66.5) | 0 | 4.994 | 4.997 |
| owned light | 0.1 % | 66.6 (66.6 to 66.8) | 0 | 66.7 (66.5 to 66.8) | 0 | 4.996 | 4.992 |
| owned light | 1 % | 91.1 (89.8 to 96.9) | 0 | 86.7 (75.9 to 99.6) | 0 | 4.991 | 4.988 |

Timeout-penalized p95 (median) is 3000 ms in these cells: owned heavy drop-tail 0 %, unowned heavy both policies at 0 % and 0.1 %. Owned heavy drop-tail at 0.1 % is 2293 ms; it equals the success-only p95 in every cell with no failures. See the CSV for every per-run value.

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

- **Seed is null in every run:** the server's tc (iproute2 6.1.0) does not support a netem seed, so plans were generated with `--seed-unsupported`. The identical loss pattern cannot be replayed. (`plans/` holds the used plan; the seeded plan was not used.)
- **D2 (Nima) loss-level approval and D1 (Kasra) IFB placement/limit approval were NOT OBTAINED.** Repo defaults were used and "NOT OBTAINED" is recorded in the evidence.
- **loss_limited flag:** all 12 owned-light runs at 0.1 % and 1 % loss are flagged automatically (shaped-interface TX 6.17 to 6.27 Mbit/s over 10 to 110 s, below the 9 Mbit/s clean-baseline gate). Light load offers about 6 Mbit/s, so the gate is expected to trip; goodput stayed about 5.0 Mbit/s. The flag was not confirmed by a reviewer.
- Only three repetitions per cell; between-run spread is large in some cells (for example CoDel owned heavy at 1 %).
- Short-client deadline and metrics follow D3 and were not changed.

## Safety on the shared server

All work ran in `acn-*` namespaces. A before/after baseline of the default namespace (addresses, routes, qdisc, iptables, nft structure, listening TCP ports, namespaces, ifb) was compared: see [`baseline-check.txt`](../results/drop-eval/baseline-check.txt). The raw captures contain server addresses and service details and are not in the repository.

## Files in `results/drop-eval/`

| File | Content |
| --- | --- |
| `drop-results.csv`, `drop-results.json` | Full per-attempt table (66 rows) and results JSON (`netbench.dropeval.results` 1.0) |
| `drop-summary-medians.csv` | Median per cell (18 rows) |
| `plots/*.svg` | The 12 generated plots (4 metrics x 3 case/load) |
| `plans/plan.json`, `plans/plan-retry13-final.json` | Original plan and the final plan with all replacement links |
| `progress-log.txt` | Orchestrator log (`progress.log`; renamed because `*.log` is git-ignored) |
| `baseline-check.txt` | Sanitized before/after server comparison |

Not in git (too large; kept in `drop-campaign.tar.gz` outside the repo): raw `attempts/`, `evidence/` (about 6800 files), `results/` client records, server logs, the 12 intermediate retry plans, driver output, raw baseline captures.
