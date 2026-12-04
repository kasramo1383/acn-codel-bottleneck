# Phase 1 main comparison: results

Owner: Amirreza (D4 bulk measurement, D5 run acceptance, bottleneck verification).
Procedure: [D5 run acceptance and evidence](PHASE_1.md#d5-run-acceptance-and-evidence) and the
[D5 lab execution guide](EXPERIMENTS.md). Data: [`results/phase1-20261203T123542Z/`](../results/phase1-20261203T123542Z/).
All numbers below were recomputed from `attempts.csv` (one row per attempt) and match `cells.csv`.

## What was run

- Campaign `phase1-20261203T123542Z`, 2026-12-03, about 70 minutes (first attempt 12:57 UTC, last attempt
  ended about 14:08 UTC) on WSL2 (kernel 5.15.167.4-microsoft-standard-WSL2) on one Windows host, everything
  inside `acn-*` network namespaces.
- D1 profile: HTB 10 Mbit/s on the bottleneck egress; leaf `pfifo limit 100` (drop-tail) or
  `codel limit 100 noecn` (default 5 ms target, 100 ms interval). Idle RTT 0.124 ms; `cubic`, `tcp_ecn=2`
  on server and client (`preflight/`, `environment.json`).
- Two bottleneck locations: **owned** (HTB leaf on `acn-owned:to-unowned` switches policy) and **unowned**
  (HTB leaf on `acn-unowned:to-client` stays drop-tail; only the unshaped root qdisc on `acn-owned:to-unowned`
  switches policy).
- D2 workload: one bulk download 0 to 120 s (paced at 5 Mbit/s for light load, unpaced for heavy) plus
  200 short downloads of 64 KiB, one every 0.5 s from t = 10 s to 109.5 s, 3000 ms deadline (D3).
- 6 cells (owned light, owned heavy, unowned heavy; drop-tail and CoDel) x 3 repetitions = **18 accepted runs**,
  plus **2 rejected attempts** (20 attempts in total). Every cell is `complete` in `cells.csv`.
- Policy order alternates between repetitions inside each pair. Before every attempt
  [`driver/run-one.sh`](../results/phase1-20261203T123542Z/driver/run-one.sh) resets both router qdiscs,
  applies the cell's queue configuration, saves pre-run router counters, and starts a fresh server with its
  own log. Then it calls `python3 -m netbench.experiments run`. `evaluate` and `summarize` produced the two tables.

## Bottleneck evidence (D5)

Heavy drop-tail runs, TX rate on the shaped interface between the 10 s and 110 s snapshots:

| Bottleneck | Baseline run | Accepted heavy drop-tail runs: TX | Leaf backlog > 0 (20/60/100 s) | Leaf drops 10 to 110 s |
| --- | --- | --- | --- | --- |
| owned (`acn-owned:to-unowned`) | `3765b996…` | 9.775 to 9.787 Mbit/s | 3 of 3 in every run | 92 to 136 |
| unowned (`acn-unowned:to-client`) | `1158ff64…` | 9.786 to 9.789 Mbit/s | 3 of 3 in every run | 129 to 182 |

- All criteria hold for both locations: correct HTB/leaf identity on the intended egress, TX at least 9 Mbit/s
  (0.2 Mbit/s under the cap), a standing queue in all interior snapshots, and no counter resets.
  `bottleneck_verified` is `True` on every heavy drop-tail row.
- In all 6 accepted unowned runs, the owned router's root qdisc (`pfifo` or `codel`) showed **0 B backlog and
  0 drops in all five snapshots**. In that scenario the queue builds only at the downstream drop-tail leaf.
- Link accounting (owned heavy, median): bulk goodput 8.50 + short downloads about 1.05 + headers, ACKs and
  retransmissions = 9.78 Mbit/s TX. The link is full and the application receives what it asks for: light-load
  goodput is exactly 5.000 Mbit/s.

![Link accounting on the shaped interface](../results/phase1-20261203T123542Z/plots/link-accounting.svg)

## Results (median of 3 accepted runs; min to max in brackets)

p95 = short-download completion time p95 in ms. Penalized = timeout-penalized p95 (3000 ms per failure).
Timeouts = failed short requests summed over the 3 runs (600 requests). Goodput = D4 post-warmup bulk goodput
(10 to 110 s) in Mbit/s.

| Cell | drop-tail p95 | CoDel p95 | drop-tail penalized | CoDel penalized | Timeouts DT / CoDel | drop-tail goodput | CoDel goodput |
| --- | --- | --- | --- | --- | --- | --- | --- |
| owned heavy | 1977 (1716 to 2215) | **165 (148 to 191)** | 1977 (1716 to 2262) | 165 (148 to 191) | 2 / 0 | 8.500 (8.496 to 8.511) | 8.494 (8.493 to 8.507) |
| owned light | 68 (67 to 69) | 67 (66 to 67) | 68 (67 to 69) | 67 (66 to 67) | 0 / 0 | 5.000 (5.000 to 5.000) | 5.000 (5.000 to 5.000) |
| unowned heavy | 1912 (1658 to 2248) | 1869 (1585 to 1873) | 2191 (1707 to 2395) | 1869 (1585 to 2085) | 10 / 1 | 8.520 (8.508 to 8.522) | 8.509 (8.507 to 8.514) |

Overall goodput (0 to 110 s), median: owned heavy 8.594 / 8.588, owned light 5.000 / 5.000, unowned heavy
8.614 / 8.604 (drop-tail / CoDel). All failures are `timeout`. No accepted run had a late start, a
never-started or cancelled request, or a bulk health warning. Every server-log check is `matched`.

![p95 per cell](../results/phase1-20261203T123542Z/plots/p95-by-cell.svg)

## Interpretation

- **Owned heavy:** CoDel's median p95 is about 12x lower than drop-tail's (165 vs 1977 ms), and the ranges do
  not overlap. The standing queue explains it. Snapshot backlog converted to delay on the 10 Mbit/s link is
  about 193 ms with drop-tail and about 27 ms with CoDel (`plots/standing-queue-delay.svg`).
- **No throughput cost was measured:** bulk goodput 8.494 vs 8.500 Mbit/s. The 0.006 Mbit/s gap is inside the
  run-to-run spread. CoDel dropped more packets at the leaf (1163 to 1179 vs 92 to 136 between 10 and 110 s),
  but with a 0.124 ms RTT the bandwidth-delay product is tiny, and CUBIC refills the link quickly.
- **Owned light:** the link is not saturated (TX 6.18 Mbit/s), the queue stays short, and the policy makes
  no difference (68 vs 67 ms).
- **Unowned heavy:** the ranges overlap (1658 to 2248 vs 1585 to 1873). CoDel on our router has nothing to
  manage because our egress never queues. The queue (about 190 ms either way) sits at the unowned drop-tail
  leaf. This is the expected negative result, not a failure of the run.
- **p95 tail vs queue delay:** the drop-tail p95 (about 2 s) is much larger than the standing queue (about
  0.2 s). The mechanism was not measured. One hypothesis is that some short flows lose a packet at the full
  tail-drop queue and wait for a retransmission timeout. Checking this needs packet captures (Phase 2).
- **Bulk close time is a side signal:** light 120.005 to 120.011 s, owned heavy CoDel 120.29 to 120.80 s,
  and every heavy run with a drop-tail bottleneck 121.06 to 121.66 s (`plots/bulk-close-times.svg`). It is
  consistent with data still queued after the server stops at 120 s, but it was not measured directly.
- Sara's separate [drop evaluation](DROP_RESULTS.md) ran on a different host (Linux, kernel 6.8).
  At 0 % loss it shows the same direction for owned heavy (2655 vs 346 ms). It is not pooled with this campaign.

Standing queue at the bottleneck (backlog in the 20, 60 and 100 s snapshots, as delay on the 10 Mbit/s link):

![Standing-queue delay](../results/phase1-20261203T123542Z/plots/standing-queue-delay.svg)

Short-download completion times, owned heavy (three accepted runs pooled for display only; p95 values above
are per run):

![Short-download completion CDF](../results/phase1-20261203T123542Z/plots/short-completion-cdf.svg)

Bulk connection close times in all 20 attempts, with the old and new D4 windows:

![Bulk close times](../results/phase1-20261203T123542Z/plots/bulk-close-times.svg)

## Rejected attempts (2), both kept in `attempts.csv`

- `802bb636…` (owned heavy, drop-tail, repetition 1) and its first replacement `fe5dc520…`. The bulk
  connection closed at 121.07 s and 121.12 s. That is outside the original D4 close window of 119 to 121 s
  (1 s tolerance), so the client stopped with `bulk_closed_late`. Short downloads and bottleneck evidence were
  otherwise complete (`bottleneck_verified` is `True`).
- D4 owner decision: the close tolerance was widened to 3 s (119 to 123 s) in `8be8d11`. The evaluator's
  server-log duration check was aligned in `6a4a57a`. The second replacement `49bb6137…` was accepted.
  Under the current settings, the two attempts evaluate as `matched_configuration_mismatch` /
  `D2_D3_D4_configuration_mismatch`, because they ran with `close_tolerance_s = 1.0`. Each row links to its
  replacement (`replaced_by`).
- No run was rejected for its latency, failure or goodput outcome.

## Deviations and limits

- **D4 close tolerance changed mid-campaign** (1 s to 3 s), by the D4 owner. The goodput windows (10 to 110 s
  and 0 to 110 s) and the D2/D3 settings did not change, and the rule is identical for both policies. Under the
  old rule, every heavy run with a drop-tail bottleneck (121.06 to 121.66 s) would have been rejected, but owned
  CoDel runs would not. The old rule was biased against one policy. The reasoning and the measured close times
  are in the `8be8d11` commit message.
- One WSL2 host with virtual links and a very small RTT (0.124 ms). Absolute values may differ on real
  hardware or with a realistic RTT.
- Only three repetitions per cell. Spread is large in the heavy drop-tail cells (about 500 to 600 ms).
- D2 application-fault trials are not part of this campaign and are not reported here.
- Privacy: the machine hostname in `preflight/kernel.txt` is replaced with `<host>`. Absolute paths inside JSON
  and CSV files point to the WSL mount of this repository (`/mnt/d/...`); the relative layout is unchanged.

## Files in `results/phase1-20261203T123542Z/`

| File | Content |
| --- | --- |
| `attempts.csv` | Full D5 attempt table (20 rows): acceptance and reasons, counts, both p95 values, goodputs, bulk health, bottleneck evidence, paths |
| `cells.csv` | Per-cell values, median, min and max for each metric (30 rows) |
| `plan.json`, `plan-display.json` | Final plan (20 attempts, with replacement links) and the original 18-attempt plan |
| `environment.json`, `preflight/` | Idle RTT, TCP settings, topology, kernel, and pre-run router counters per attempt |
| `runs/<run_id>/` | Per attempt: `attempt.json`, `evaluation.json`, `environment.json`, `server.csv`, client records (`short_requests.csv`, `bulk.csv`, `summary.json`), timed router snapshots (`evidence/` at 10, 20, 60, 100, 110 s), pair stdout/stderr |
| `server/` | Server request log and stdout/stderr per attempt |
| `driver/run-one.sh`, `driver/next-id.py` | The per-attempt driver used for this campaign, and the helper that prints the next planned run without a directory |
| `plots/*.svg` | p95 per cell, short-download CDF (owned heavy), standing-queue delay, link accounting, bulk close times |

The whole campaign directory (617 files including `driver/` and `plots/`, about 3.4 MB) is in git; nothing was left out. To repeat one attempt
from the repository root inside WSL as root: `export campaign=results/phase1-20261203T123542Z` and
`bash "$campaign/driver/run-one.sh" <run_id>`. Then evaluate and summarize as in [EXPERIMENTS.md](EXPERIMENTS.md).
