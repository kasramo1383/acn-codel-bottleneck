# Final phase: shared implementation plan

This folder is the working specification for the final phase. It is written so that each member can give
their own file, together with this one, to a coding agent and have the work implemented without guessing.

| Member | Part | Task file |
| --- | --- | --- |
| Kasra | RTT, CPU isolation, run validation, capability checks, installation | [KASRA.md](KASRA.md) |
| Nima | Traffic, sharing rules and web interface | [NIMA.md](NIMA.md) |
| Amirreza | Experiment engine: settings file, runner, job queue, CLI, final campaign | [AMIRREZA.md](AMIRREZA.md) |
| Sara | HTB and queue configuration, metrics, figures, results report | [SARA.md](SARA.md) |

The settings below are final: implement them as written. Packages described as "new" do not exist yet; everything
called "existing" is on `main`.

## 1. What we are building

A lab for studying queue management at a network bottleneck. A user chooses the link rate, RTT, buffer,
queue discipline, ECN mode and traffic, runs the experiment with real TCP and QUIC on Linux network
namespaces, and gets completion times, goodput, queue delay, drops and marks. The same engine runs our own
final campaign, so the tool and our results use one code path.

The question behind the experiments: **how do we stop one large download from making everyone else wait?**
We answer it from three sides:

1. **Where the queue is.** Queue management only helps at the bottleneck. If the bottleneck is not ours,
   shaping slightly below its rate moves the queue to our router.
2. **How the router signals.** Drop packets, or mark them with ECN.
3. **Who gets a share.** Per connection, or per user.

**Out of scope:** arbitrary topologies, several concurrent users, HTTP/2, new AQM algorithms, automatic
bottleneck-rate discovery, public hosting.

## 2. Rules for everyone

1. **Nothing existing is removed or changed in behavior.** `netbench.experiments`, `netbench.ecn`,
   `netbench.cake`, `netbench.dropeval`, `phase2.*`, `phase2-*` and everything under `results/` stay as they
   are. A new option in existing code must default to the old behavior.
2. New code goes in the packages listed in [section 4](#4-code-layout-and-ownership). Edit only the files you own, and
   use the contracts in sections 5 to 8 to connect to the other parts.
3. Work on your own branch (`final/kasra`, `final/nima`, `final/amirreza`, `final/sara`) and merge it into `main` when
   your part works.
4. The full test suite passes before every merge: `python3 -m unittest discover -s tests -t . -v`.
   New tests run without root, without a network lab and without `tc`.
5. Python 3.11 or newer. The runtime uses only the standard library plus the pinned packages in
   `phase2/requirements.txt`. `matplotlib` is allowed only for figures.
6. Never invent, smooth, or drop a measurement. Failed and rejected runs are kept with their reasons.
7. Do not commit TLS private keys, packet captures, virtual environments or absolute personal paths.
   `.gitignore` also ignores `*.log`, `*.out` and `*.tmp`, so never use those suffixes for evidence.
8. Commits carry only their human author. Do not add co-author trailers.
9. Lab commands need root and change namespaces and `tc` state. An agent must ask its user before running
   them, and must only touch the `acn-*` namespaces that carry the project alias.

## 3. What already exists

All Phase 1 and Phase 2 work, including the TCP/QUIC code and results, is on `main`.

| Existing part | Use it for |
| --- | --- |
| `scripts/topology.sh` | Creates `acn-server`, `acn-owned`, `acn-unowned`, `acn-client`; commands `up`, `status`, `smoke`, `down` |
| `scripts/phase2-net.sh` | Lab profile with offloads off, 20 ms netem each way, `pfifo`/`codel`/`fq_codel` on the owned router |
| `phase2/server.py`, `phase2/client.py`, `phase2/common.py` | HTTPS over TCP and HTTP/3 over QUIC, bulk and short downloads, loss counters |
| `phase2/campaign.py` | Reference single-run procedure (`run_one`), 0.25 s qdisc `Sampler`, kernel counters |
| `phase2/parallel/client.py`, `phase2/parallel/server.py` | One user with several connections or streams, file downloads, source-address binding |
| `phase2-both-win/`, `phase2-auto-rule/`, `phase2-pias-style/` | Per-user, background, automatic and per-connection priority rules |
| `netbench/ecn/profile.py` | RED parameters and ECN/noecn leaf options |
| `netbench/cake/plan.py` | CAKE options and exact rate handling (`rate_bits`) |
| `netbench/core/metrics.py` | Percentile and goodput definitions |

### Differences that make the old campaigns hard to compare

| Item | `netbench.*` | `phase2.*` | Final campaign |
| --- | --- | --- | --- |
| Transport | HTTP/1.1 without TLS, port 8080 | TLS 1.3 over TCP, HTTP/3 over QUIC, port 8443 | `phase2` stack |
| Bulk length, window | 120 s, 10 to 110 s | 70 s, 10 to 60 s | 70 s, 10 to 60 s |
| Short downloads | 200, timeout 3 s | 100, timeout 10 s | 100, timeout 10 s |
| Percentile | linear interpolation | nearest rank | linear interpolation (`netbench.core.metrics`) |
| HTB class | `1:1`, `default 1` | `1:10`, `default 10` | `1:10`, `default 10` |
| RTT | near zero | netem, about 47 ms measured for 40 ms requested | 0, 40 and 100 ms, calibrated |
| Segmentation offloads | on | off | off |
| CPU control | none | process CPU time only | pinned cores and whole-system sampling |

Two findings from this comparison matter for the design:

- With near-zero RTT, CoDel cost no measurable bulk throughput. At about 47 ms, one TCP bulk flow lost
  about 16 % (8.457 to 7.075 Mbit/s, medians). RTT must therefore be a controlled variable.
- In the near-zero-RTT ECN data the number of downloads slower than 1 s equals the client's SYN
  retransmissions in all six heavy CoDel and RED runs with ECN. In the TCP/QUIC data under drop-tail only 4
  of 87 TCP downloads slower than 1 s had a SYN retransmission. The cause of slow downloads is still open.

## 4. Code layout and ownership

```text
netbench/lab/                engine
  qdisc.py                   Sara       queue configuration commands and read-back checks
  path.py                    Kasra      RTT, offloads, endpoint settings, RTT measurement
  cpu.py                     Kasra      core assignment and CPU sampling
  doctor.py                  Kasra      capability report
  traffic.py                 Nima       start servers and clients for a spec, collect their output
  sharing.py                 Nima       sharing rules between connections and users
  spec.py                    Amirreza   load, validate and normalize a spec
  runner.py                  Amirreza   execute exactly one run
  jobs.py                    Amirreza   file-based job queue and worker
  cli.py, __main__.py        Amirreza   `python3 -m netbench.lab`
netbench/final/              Amirreza   final matrix and campaign driver
netbench/analysis/           Sara       loaders, metrics, tables, figures, HTML report
  acceptance.py              Kasra      acceptance rules
netbench/web/                Nima       HTTP server, API and static files
scripts/install.sh           Kasra
scripts/acnlab               Amirreza   wrapper for `python3 -m netbench.lab`
examples/*.json              Nima       ready-to-run specs
tests/lab/                   each member, for their own modules
tests/final/  tests/analysis/  tests/web/
tests/fixtures/final/        Amirreza, Sara   contract fixtures (section 10)
```

## 5. Contract A: experiment spec

One JSON file describes one experiment. Unknown keys are an error. Every omitted optional key gets the
default below, and the normalized spec with all keys is what gets saved.

```json
{
  "schema": "acnlab.spec",
  "version": "1.0",
  "name": "codel-owned-heavy-rtt40",
  "network": {"bottleneck": "owned", "rate_mbps": 10, "rtt_ms": 40},
  "queue": {
    "kind": "codel",
    "limit_packets": 100,
    "ecn": false,
    "shaper_mbps": null,
    "sharing": "connection"
  },
  "traffic": {
    "bulk": [
      {"user": "A", "transport": "tcp", "connections": 1, "streams": 1,
       "start_s": 0, "rate_mbps": null, "file_mib": null, "background": false}
    ],
    "short": {
      "transports": ["tcp"], "count": 100, "start_s": 10,
      "interval_s": 0.5, "size_bytes": 65536, "timeout_s": 10
    }
  },
  "timing": {"duration_s": 70, "window_s": [10, 60]},
  "cpu": {"pin": true}
}
```

| Field | Allowed | Default |
| --- | --- | --- |
| `name` | `[a-z0-9][a-z0-9._-]{0,63}` | required |
| `network.bottleneck` | `owned`, `unowned` | `owned` |
| `network.rate_mbps` | 1 to 100 | 10 |
| `network.rtt_ms` | 0 to 300 | 40 |
| `queue.kind` | `pfifo`, `codel`, `fq_codel`, `red`, `cake` | required |
| `queue.limit_packets` | 10 to 10000; ignored by `red` and `cake` | 100 |
| `queue.ecn` | boolean; must be false for `pfifo` and `cake` | false |
| `queue.shaper_mbps` | null, or above 0 and at most `rate_mbps` | null |
| `queue.sharing` | `connection`, `user`, `background`, `automatic`, `pias` | `connection` |
| `bulk[]` | 0 to 4 entries; users `A` to `D`, unique | required, may be `[]` |
| `bulk[].transport` | `tcp`, `quic` | `tcp` |
| `bulk[].connections` | 1 to 16 | 1 |
| `bulk[].streams` | 1 to 16 per connection; above 1 only for `quic` | 1 |
| `bulk[].start_s` | 0 to `duration_s - 10` | 0 |
| `bulk[].rate_mbps` | null for unpaced, or 0.1 to 100 | null |
| `bulk[].file_mib` | null to download until `duration_s`, or a total of 1 to 64 MiB, divisible by connections x streams | null |
| `bulk[].background` | boolean; `quic` only. Labels the packets with DSCP 1 | false |
| `short` | object or null; `transports` holds `tcp` and/or `quic` | null |
| `short.count` | 1 to 1000; the last start must be before `duration_s` | 100 |
| `timing.duration_s` | 15 to 300 | 70 |
| `timing.window_s` | `0 <= start < end <= duration_s` | `[10, 60]` |

Cross-field rules:

- `queue` always describes **our router**, `acn-owned`. With `bottleneck: unowned`, the next router keeps a
  fixed drop-tail bottleneck at `rate_mbps` with a 100-packet limit.
- `shaper_mbps` is allowed with `unowned`. With `owned` it is allowed only for `cake`, which shapes itself.
- `cake` always requires `shaper_mbps`, and the value must pass `netbench.cake.plan.rate_bits`.
- `sharing` other than `connection` requires `fq_codel`, `owned`, no shaper and `ecn: false`.
- `file_mib` requires `rate_mbps: null`, and either every bulk user downloads a file or none does. Such a run ends
  when all files are complete and fails if that takes longer than `duration_s`.
- `background: true` cannot be combined with QUIC short downloads, because they share the labelled server socket.
- At least one of `bulk` and `short` must generate traffic.

## 6. Contract B: run directory

Every run, from any entry point, produces this directory. Files are written atomically (temporary file,
then rename) except the append-only `.jsonl` files.

```text
<root>/runs/<run_id>/
  spec.json              normalized spec
  status.json            live state, rewritten once per second
  run.json               final metadata, written last; its presence means the runner finished
  environment.json       kernel, iproute2, Python and package versions, sysctls, CPU model, git commit
  commands.jsonl         every privileged command: argv, start, end, return code, stdout, stderr
  short.jsonl            one line per short download (format of phase2/client.py)
  bulk-<user>.json       one file per bulk user
  server-tcp.jsonl, server-quic.jsonl
  qdisc-samples.jsonl    active bottleneck, every 0.25 s
  qdisc-samples-other.jsonl   the other router, every 0.25 s
  cpu-samples.jsonl      every 0.5 s
  *.err                  stderr of each process
```

`run_id` is `<YYYYMMDDTHHMMSSZ>-<name>-<6 hex>` and is never reused.

**`status.json`**

```json
{"schema": "acnlab.status", "version": "1.0", "run_id": "...", "state": "running",
 "phase": "traffic", "elapsed_s": 23.4, "duration_s": 70, "message": "", "updated_utc": "..."}
```

`state` is `preparing`, `running`, `cleaning`, `completed`, `failed` or `cancelled`. `phase` is `network`,
`servers`, `rtt`, `traffic`, `collect` or `cleanup`. Accepted or rejected is a decision of the analysis, never
of the runner.

**`run.json`** required keys

| Key | Content |
| --- | --- |
| `schema`, `version` | `acnlab.run`, `1.0` |
| `run_id`, `state`, `error` | final state; `error` is null or a string |
| `started_utc`, `finished_utc` | ISO 8601 UTC |
| `origin_monotonic` | common clock origin of all processes |
| `campaign` | null, or `{campaign_id, cell_id, block, replaces}` |
| `git_commit`, `git_dirty` | code version; `git_dirty` ignores `results/` and `var/` |
| `rtt` | `{target_ms, netem_ms, before_ms: [..], after_ms: [..]}`, individual ping samples |
| `queue_readback` | parsed `tc` state of both routers after configuration |
| `offloads` | per interface: `tso`, `gso`, `gro` |
| `cpu` | core assignment, governor, number of CPUs, `pinned` |
| `exit_codes` | per process |
| `counters_delta` | per endpoint namespace, as in `phase2/campaign.py` |
| `restored`, `cleanup_errors` | result of cleanup |

**`qdisc-samples*.jsonl`**: `{"t": <s from origin>, "ns": "acn-owned", "dev": "to-unowned", "qdisc": [<tc -s -j output>]}`

**`cpu-samples.jsonl`**: `{"t": .., "cpus": {"0": {"busy": 0.31, "softirq": 0.05, "steal": 0.0}, ..}, "procs": {"server-tcp": 0.12, ..}}`.
Values are fractions of one core since the previous sample.

**`bulk-<user>.json`**: `{"user", "transport", "connections": n, "streams", "start_s", "finish_s", "outcome", "body_bytes", "bin_s": 0.1, "bins": [bytes per bin from the run origin], "flows": [{"id", "body_bytes", "bins"}]}`

## 7. Contract C: analysis output

`python3 -m netbench.lab analyze <root>` writes `<root>/analysis/`:

| File | One row or object per |
| --- | --- |
| `runs.csv` | run |
| `requests.csv` | short download |
| `cells.csv` | cell: accepted count, median, min and max of each metric |
| `paired.csv` | block and comparison |
| `report.json` | everything the web interface needs for the root |
| `figures/*.svg` | figure |
| `report.html` | self-contained report |

Required `runs.csv` columns:

```text
run_id, name, cell_id, block, replaces, state, accepted, reasons,
bottleneck, queue, ecn, shaper_mbps, sharing, rate_mbps, rtt_target_ms, rtt_measured_ms, load,
short_n, short_fail, tcp_p50_ms, tcp_p95_ms, quic_p50_ms, quic_p95_ms,
short_over_1s, short_over_3s, connect_p95_ms, syn_retrans_requests,
bulk_total_mbps, bulk_A_mbps, bulk_B_mbps, bulk_A_finish_s, bulk_B_finish_s, user_A_share, jain_users, jain_flows, utilization,
queue_delay_p50_ms, queue_delay_p95_ms, drops, marks, other_drops, other_backlog_fraction,
cpu_max_role_p95, cpu_steal_mean, sampler_max_gap_s, start_late_p99_ms, start_late_max_ms
```

A missing value is an empty CSV cell and `null` in JSON, never `NaN`. `load` is `none`, `light` (paced below
the link rate) or `heavy`.

`report.json`:

```json
{"schema": "acnlab.report", "version": "1.0", "generated_utc": "...", "complete": false,
 "runs": [], "cells": [], "paired": [],
 "series": {"<run_id>": {"t": [], "queue_delay_ms": [], "bulk_mbps": {"A": []}}},
 "cdf": {"<run_id>": {"tcp": [], "quic": []}}, "figures": ["figures/p95-by-queue.svg"]}
```

`runs`, `cells` and `paired` use the CSV column names. `series` is downsampled to at most 300 points per run.

## 8. Contract D: jobs

The web interface and the engine communicate only through files, so each can be built and tested alone.
The root is `var/jobs/` (ignored by git).

| File | Written by | Content |
| --- | --- | --- |
| `<job_id>.json` | client (web or CLI) | `{schema: "acnlab.job", version, job_id, created_utc, spec, repetitions}` |
| `<job_id>.state.json` | worker only | `{job_id, state, run_ids: [], current: 1, total: 3, error}` |
| `<job_id>.cancel` | client | empty marker file |

`job_id` matches `[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}`. Job states are `queued`, `running`, `completed`, `failed`
and `cancelled`. Interactive runs go to `results/lab/`. The worker validates the spec again, holds one lock
and never runs two jobs at once.

## 9. Final experiment

### Fixed conditions

| Item | Setting |
| --- | --- |
| Machine | One Linux machine for all runs, at least 4 logical CPUs, kernel with `htb`, `netem`, `codel`, `fq_codel`, `red`, `cake` |
| Link | 10 Mbit/s HTB, `burst 1600 cburst 1600`, leaf limit 100 packets |
| Offloads | TSO, GSO and GRO off on all six veth interfaces |
| MTU and datagram | 1500 bytes; QUIC payload 1472 bytes |
| Congestion control | CUBIC on both transports |
| RTT | One netem delay on `acn-unowned:to-owned`, the return path, calibrated per target |
| ECN | `tcp_ecn=1` at both endpoints in ECN cells, otherwise 0. aioquic does not send ECN-capable packets |
| Short downloads | 100 fresh connections of 64 KiB, every 0.5 s from t = 10 s |
| Bulk | 70 s; light load is paced at 5 Mbit/s |
| Window | 10 to 60 s, except groups S and P: 20 to 60 s |
| Repetitions | 5 blocks; every block contains every cell once in random order |

The delay sits on the return path because `acn-unowned:to-client` is itself the bottleneck in the unowned
cells, and a netem queue must never replace or hide the queue being measured.

### Matrix: 41 cells, 205 runs

| Group | Cells | Count |
| --- | --- | --- |
| **Q** queue and load | owned, RTT 40, one TCP bulk: {`pfifo`, `codel`, `fq_codel`} x {heavy, light} | 6 |
| **R** RTT | owned, heavy, one TCP bulk: {`pfifo`, `codel`, `fq_codel`} x RTT {0, 100} | 6 |
| **E** ECN | owned, heavy, one TCP bulk: `codel`+ECN, `fq_codel`+ECN, `red`, `red`+ECN at RTT 40; `codel`+ECN at RTT 0 | 5 |
| **B** bottleneck not ours | unowned, heavy, RTT 40, one TCP bulk: unshaped `pfifo`, unshaped `codel`, then shaper 9.5 with `pfifo`, `codel`, `fq_codel`, `cake` | 6 |
| **T** transport | owned, RTT 40, one TCP and one QUIC bulk, short downloads alternate TCP and QUIC: {`pfifo`, `codel`, `fq_codel`} | 3 |
| **P** parallel connections | owned, RTT 40, `fq_codel`, sharing `connection`, no short downloads. User A: 8 QUIC requests over 1 or 2 connections from t = 0. User B: 1 TCP connection from t = 10 | 2 |
| **S** sharing | as P, but user A uses 8 connections. Sharing {`connection`, `user`, `background`, `automatic`, `pias`} | 5 |
| **F** file times | as S, but user A downloads 32 MiB and user B 2 MiB. Same five sharing rules | 5 |
| **C** control | no bulk, `pfifo`, 100 TCP short downloads, RTT {0, 40, 100} | 3 |

Cell IDs are `<group>-<queue>[-ecn][-shaped]-<load>-rtt<ms>`, for example `Q-codel-heavy-rtt40`,
`E-codel-ecn-heavy-rtt0`, `B-cake-shaped-heavy-rtt40`, `P-1x8-rtt40`, `S-user-rtt40`, `F-pias-rtt40`,
`C-idle-rtt0`. User A is labelled as background traffic in every P, S and F cell, so only the router rule changes.

Earlier campaigns took roughly 65 to 85 s per run at this duration, so 205 runs need about 4 to 5 hours.
Measure the real figure in the pilot.

### Comparisons fixed in advance

| ID | Question | Comparison |
| --- | --- | --- |
| H1 | Does AQM cut short-download p95? | Q: `codel` and `fq_codel` against `pfifo`, heavy |
| H2 | What does it cost in bulk goodput, and does that depend on RTT? | Same pairs at RTT 0, 40, 100 |
| H3 | Does ECN reduce the tail? | E: ECN against no ECN for the same queue and RTT |
| H4 | Are downloads slower than 1 s caused by connection setup? | `connected_ms` and `syn_retrans` per request, RTT 0 and 40 |
| H5 | Is unshaped CoDel useless when the bottleneck is not ours? | B: `codel` against `pfifo`, unshaped |
| H6 | How much comes from moving the queue, and how much from the queue discipline? | B: shaped `pfifo`, then `codel`, `fq_codel`, `cake` |
| H7 | Do TCP and QUIC share fairly? | T: QUIC share in each queue |
| H8 | How does the number of connections change a user's share? | P and S-`connection`: 1, 2 and 8 connections |
| H9 | Which rule stops one user with 8 connections from taking the link? | S: user A share and user B goodput |
| H10 | Which rule shortens the small file, and what does the large one pay? | F: finish time of A and B, each from its own start |

Report every comparison, including those that contradict the expectation. If the ranges of two cells
overlap, or the paired differences change sign between blocks, the result is **inconclusive**.

### Acceptance rules

A run counts only if all of these hold. The evaluator records every failed rule by its code.

| Code | Rule |
| --- | --- |
| `runner_failed` | `state` is `completed`, all exit codes are 0, `restored` is true |
| `config_mismatch` | Queue kind, limit, ECN flag, rates and sharing rule read back exactly as requested, on both routers |
| `offloads_on` | TSO, GSO and GRO are off on all six interfaces |
| `rtt_out_of_range` | Median idle RTT before the run is within 3 ms of the target (RTT 0: at most 1 ms) |
| `missing_requests` | All planned short downloads are recorded once and matched in the server log |
| `late_start` | Start lateness p99 at most 20 ms and maximum at most 100 ms |
| `bulk_failed` | Every bulk flow ends normally and delivers data in the window; every file has the exact size and content |
| `sampler_gap` | At least 95 % of the expected queue samples, no gap above 1 s |
| `cpu_overload` | 95th percentile of `busy` on every server or client core at most 0.80, mean steal at most 0.01 |
| `udp_errors` | No UDP socket buffer errors |
| `bottleneck_inactive` | Heavy cells: the active bottleneck has backlog in at least half of the window samples, or drops or marks packets |
| `wrong_bottleneck` | The other router has no drops, and backlog in less than 5 % of the window samples |
| `ecn_not_exercised` | ECN cells: marks above 0 at the router and CE received at the client |

For file runs the window is from user B's start to the last file's end. Completion time, finish time, failures, goodput
and utilization are **results** and never a reason for rejection. The
numeric limits may be adjusted once, after the pilot and before the first final run. After that they stay fixed. A rejected run is replaced by a new run linked through `replaces`; if three
attempts in one slot fail, stop and investigate.

### Metric definitions

| Metric | Definition |
| --- | --- |
| Completion time | From just before the connection attempt to the last body byte, successful downloads only |
| p50, p95 | `netbench.core.metrics.percentile`, linear interpolation, per run and per transport |
| Goodput | Body bytes received in the window x 8 / window length |
| Queue delay | Sampled backlog in bytes x 8 / active bottleneck rate. For `fq_codel` and `cake` it is the total drain time, not one flow's wait |
| Utilization | Bytes sent by the active leaf in the window x 8 / window / active rate |
| Finish time | From the user's own start to the last byte of its last file part |
| User share | User A goodput / total bulk goodput |
| Jain index | `(sum x)^2 / (n * sum x^2)`, over users and separately over connections |
| Cell value | Median and min to max of the accepted per-run values |

Never pool requests from several runs into one percentile and present it as a cell p95.

## 10. Order of work

1. **Fixtures.** Amirreza adds the spec and job fixtures, Sara adds the run and report fixtures, all in
   `tests/fixtures/final/`. This comes first because it lets everyone work alone.
2. **Parallel work.** Each member builds and tests their part with the fixtures and existing data.
3. **First full run.** One spec goes from the command line to an accepted run and a report on the lab machine.
4. **Pilot and freeze.** One run of every cell, then the code and limits stay fixed.
5. **Final campaign.** Five accepted runs in each of the 41 cells.
6. **Integration and release.** The web interface runs real experiments and shows the campaign, the results report is
   finished, installation is tested on a clean machine, and the version is tagged `v1.0`.

Fixtures: `spec-valid.json`, `spec-invalid.json` (a list of `{reason, spec}`), one accepted, one rejected and one
unfinished run directory, `report.json`, and one job in each state. Build the run directories by converting real
files from `results/phase2-20261220/runs/` and mark them `"fixture": true`.

If time runs short, cut live charts first, then the RED cells and group P, then light-load repetitions
from 5 to 3. Keep groups Q, B and C, the acceptance rules and the report.

### Who needs what from whom

| Needs | From | Until it is ready |
| --- | --- | --- |
| Amirreza's runner | Kasra: `path`, `cpu`. Sara: `qdisc`. Nima: `traffic`, `sharing` | stubs with the same signatures |
| Kasra's, Sara's and Nima's lab modules | Amirreza: `spec.normalize` | `spec-valid.json` fixtures |
| Nima's web interface | Amirreza: `jobs`. Sara: `report.json` | fake worker and fixtures |
| Final campaign | everyone's modules, and Kasra's `evaluate_run` | nothing; this is the shared deadline |
| Sara's final tables | the finished campaign | old campaigns and pilot runs |

Merge the small modules early: `spec`, then `qdisc`, `path`, `cpu`, `traffic` and `sharing`, then the runner.

## 11. Finished means

- A person who did not write the installer follows the README on a clean Ubuntu machine, starts the web
  interface, runs a ready example and reads its result.
- The same spec gives the same configuration from the CLI and from the web interface.
- `python3 -m netbench.lab analyze` rebuilds every table and figure of the final campaign from raw files.
- Every number in the results report can be traced to a row in `runs.csv` or `cells.csv`.
- All old commands and tests still work.
- Each member can explain their own part and the results it produced.
