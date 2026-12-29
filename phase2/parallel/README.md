# Parallel download experiments

## Two clients across three queue policies

The [A/B-only protocol](../../results/phase2-ab-20261223/protocol.md) keeps B on a single TCP connection and runs A and B alone under drop-tail (`pfifo`), CoDel and FQ-CoDel. Both clients start on the same clock after their handshakes. Each block contains 13 layouts and three queue policies per layout. The controller shuffles the layouts and then each triplet of policies. A fresh queue and servers are used for each attempt.

To collect a new batch, use the same dedicated Ubuntu lab and preflight checks described below. Once the network is up, choose a fresh directory. Set aside about 3.5 hours for 195 sequential trials on the test VM.

```bash
LAB=results/phase2-ab-new
sudo ~/venv/bin/python -m phase2.parallel.campaign --mode ab-pilot --seed 23122028 --out "$LAB/pilot"
python3 -m phase2.parallel.analyze "$LAB/pilot" --partial
sudo ~/venv/bin/python -m phase2.parallel.campaign --mode ab --seed 23122028 --out "$LAB/main"
python3 -m phase2.parallel.analyze "$LAB/main" --partial
sudo bash scripts/phase2-net.sh down
```

The three brief pilot runs use seconds 3 to 9 and are only a setup check. The main sharing runs use seconds 10 to 60 of 70. There is no short-request client in either mode. A race uses the interval from release until both downloads finish for the router counters. The number of sampled seconds is recorded in `router_window_s`. Rates are sampled at the router and may fluctuate slightly around the configured link rate. `drain_ms` is the median sampled backlog in bits divided by 10 Mbit/s, an estimate of the time needed to empty the queue.

Recheck the archived results without a VM by running the following commands at the repository root. Omit `--partial` to rebuild the CSVs in a writable copy.

```bash
python3 -m phase2.parallel.analyze results/phase2-ab-20261223/main --partial
python3 -m phase2.parallel.queue_view results/phase2-ab-20261223/main
python3 -m unittest tests.p2_analysis.test_ab_queues
shasum -a 256 -c results/phase2-ab-20261223/linux-output.sha256
```

The second command regenerates the [offline A/B comparison](../../output/phase2-ab-queues.html). The **Replay** tab uses the raw 100 ms receive bins for both clients and marks completion at the exact last byte. The default build requires all 195 runs to pass validation. For a labeled interim view during a long run, add `--completed-blocks --out preview.html`. This includes a block only when all 39 of its trials have passed. The final command checks the archived CSVs and HTML against the Linux build. The [report](../../docs/PHASE2_AB_RESULTS.md) explains the paired changes.

In A/B mode, `cells.csv` groups by policy, workload and A's layout. `paired.csv` changes the layout within one policy and block. `two_vs_eight.csv` specifically uses two connections as the baseline. `queue_pairs.csv` changes the policy while holding block, workload and layout fixed. All deltas are treatment minus baseline. Use the paired rows to compare changes directly. All times and rates for the three-client campaign remain in the original archive.

## Original parallel study

This runner uses the existing Phase 2 topology, TLS and QUIC configuration, TCP server, short clients, handshake settings, and queue sampler. It keeps both A and B preconnected and tracks users separately from network connections. The [run protocol](../../results/phase2-parallel-20261223/protocol.md) specifies the comparisons, repeated blocks, analysis windows and validation. The [design](../../docs/phase2-review/parallel-downloads.md) maps the experiments to four papers. A [separate follow-up](../../results/phase2-parallel-20261223/sweep-protocol.md) measures the intermediate connection counts and repeats both endpoints.

## Recalculate the measurements

From the repository root, no VM or extra Python packages are needed for analysis.

```bash
python3 -m phase2.parallel.analyze results/phase2-parallel-20261223/main
python3 -m phase2.parallel.analyze results/phase2-parallel-20261223/solo
python3 -m phase2.parallel.analyze results/phase2-parallel-20261223/sweep
python3 -m phase2.parallel.replay results/phase2-parallel-20261223 --sweep
python3 -m unittest tests.p2_analysis.test_parallel tests.p2_analysis.test_analyze
```

Pass `--partial` to inspect completed runs during collection without writing CSVs. The regular command checks each attempt against the archived plan and writes these tables.

- `checks.csv` contains one record per attempt, including the reason for any exclusion.
- `runs.csv` contains one record per accepted run. A and B byte totals include drain time. Steady Mbit/s columns use only the common 10–60 s interval. The rate in a finite run uses all requested bytes divided by the last job’s completion time.
- `cells.csv` contains medians, minima and maxima of per-run values. Each median is calculated independently.
- `paired.csv` holds within-block changes. The delta is treatment minus baseline, and the ratio is treatment divided by baseline. `A_share_pct_delta` is in percentage points. For a file race, negative `A_s_delta` means A finished earlier. Compare medians of these changes separately from differences between the medians in `cells.csv`.
- `sweep/two_vs_eight.csv` compares eight connections directly with two within each follow-up block. Each block has two continuous comparisons and one file race.

The [replay builder](replay.py) reads the receiver logs and writes a single offline file using [the bundled template](replay-template.html). Omit `--sweep` for the primary experiments alone. Use `--out another-file.html` to keep the archived version unchanged.

The two static report figures are already included. To redraw them, run `python3 -m phase2.parallel.plots results/phase2-parallel-20261223/main` in an environment with ReportLab (tested with 4.4.9). This optional dependency is used only for the figures.

Each `runs/<slot>-tryNN` directory contains the client, server, router and process logs. `A.json` and `B.json` store 100 ms receive bins starting at the shared release, plus first and last byte timestamps for each response. The steady receiver rates sum only bins 100 through 599. The finite transfer uses each job’s latest `last` timestamp. A’s HTTP/3 server counters repeat across streams and are counted once per connection.

The router rate `tx_mbps` measures changes in the FQ-CoDel byte counter divided by the time between the first and last in-window samples. It includes headers, retransmissions and traffic to C. In contrast, `total_mbps` uses only useful A and B body bytes. In a race, `sum_completion_s` is the sum of both users' waits. The time to finish both jobs is the larger of `A_s` and `B_s`.

The diagnostic `max_empty_bins_per_request` counts consecutive full 100 ms bins without body bytes on the most interrupted individual bulk request. Other streams may receive data in the same interval. The CPU estimate `max_process_cpu_pct` divides the largest recorded process CPU time by whole-attempt wall time. This covers the A and B clients and both servers. It excludes C and the sampler and can hide short bursts.

`C_overlap` counts how often a short download's last body byte arrived after the next request actually started. `C_adjacent` counts eligible pairs. The last request has no successor and failed predecessors have no successful body completion. The cell table sums both counts across runs. This diagnostic uses actual start times and excludes connection teardown.

## Collect new runs

Use an isolated Linux lab or VM (the campaigns ran on Ubuntu 24.04) with the [existing dependencies](../requirements.txt). The network setup changes system networking settings, so use the dedicated lab. Choose a new output directory. Commands below assume the project’s Linux virtual environment at `~/venv`.

```bash
LAB=results/phase2-parallel-new
sudo bash scripts/phase2-net.sh up
sudo bash scripts/topology.sh smoke
sudo bash scripts/phase2-net.sh qdisc fq_codel
sudo bash scripts/phase2-net.sh status
sudo ip netns exec acn-client ping -q -c 10 -i 0.2 10.77.1.1

sudo ~/venv/bin/python -m phase2.parallel.campaign --mode pilot --out "$LAB/pilot"
python3 -m phase2.parallel.analyze "$LAB/pilot" --partial
sudo ~/venv/bin/python -m phase2.parallel.campaign --mode main --out "$LAB/main"
python3 -m phase2.parallel.analyze "$LAB/main" --partial

# A-only controls, run separately after the main batch
sudo ~/venv/bin/python -m phase2.parallel.campaign --mode solo --out "$LAB/solo"

# Separate follow-up with 1, 2, 4 and 8 connections
sudo ~/venv/bin/python -m phase2.parallel.sweep --out "$LAB/sweep"
sudo bash scripts/phase2-net.sh down
sudo bash scripts/topology.sh status
```

The campaign can resume by repeating the same command with the original acquisition source and plan. Completed attempts are preserved. For a documented technical rejection, add `--retry SLOT` to the matching campaign command, using the slot name from `plan.json`. A retry gets a new directory. The analyzer rejects duplicate valid attempts. Use a user-writable copy of the output for CSV generation if the VM created root-owned directories.

## Implementation notes

- [campaign.py](campaign.py) fixes the random order, starts fresh servers, resets the selected queue per attempt and verifies rate, delays, CUBIC, ECN and source address. Temporary TLS keys stay out of the results.
- [sweep.py](sweep.py) reuses the same attempt function and gives the follow-up its own seed, plan, slot identifiers and output directory.
- [client.py](client.py) launches a single process per bulk user. TCP uses one GET per session. HTTP/3 issues all streams on a connection before waiting for responses. The client records source ports and checks the contents and lengths of every finite response.
- [server.py](server.py) rotates active bulk streams after each 16 KiB block and limits the outstanding application data on a connection to a shared 256 KiB budget. Each 4 MiB part has a deterministic offset pattern. B’s 2 MiB file uses the original fixed-size HTTP/1.1 handler.
- [analyze.py](analyze.py) treats failures of the short workload as outcomes, enforces the timing rules, and calculates Jain's index separately over connection rates and user totals. One IP address is sufficient for these logical clients. Host isolation would require a distinct topology.
