# Phase 1 Task Breakdown & TA Agreement

This document records the checkpoint and Phase 1 task breakdown agreed with the TA following the First TA Meeting, and maps how those tasks connect to the project goal in [PROJECT_PROPOSAL.md](PROJECT_PROPOSAL.md) and [README.md](../README.md).

## Agreed Checkpoint & Phase 1 Tasks

| Phase | Type | Task | Owner(s) | Scope / Description | Score / Weight |
| --- | --- | --- | --- | --- | ---: |
| Proposal | Checkpoint | Proposal discussion (30 shared + 70 individual) | Team | Initial proposal defense and alignment with the TA | 30 |
| Phase 1 | Task | Create synthetic dataset | Nima | Set size and delay, with faults injected | 100 |
| Phase 1 | Task | Simulated network | Kasra | Create a topology capable of creating multiple links and routing | 100 |
| Phase 1 | Task | Client | Amirreza & Sara | Create a client sending requests and calculating throughput and p95 | 100 |
| Phase 1 | Task | Bottleneck verification | Amirreza | Find evidence to verify that the network is actually the bottleneck | 100 |
| Phase 1 | Task | drop-tail simulation | Nima & Kasra | Design topologies with owned and unowned routers and run experiments with drop-tail | 100 |
| Phase 1 | Task | CoDel simulation | Kasra | Run experiments with CoDel | 100 |
| Phase 1 | Task | Drop evaluation | Sara | Evaluate the effect of drops (along with simulating drops) | 100 |

## How the Tasks Fit Together

These tasks implement and test the core question from [PROJECT_PROPOSAL.md](PROJECT_PROPOSAL.md) (**CoDel vs. drop-tail at a shared TCP bottleneck**, measuring short-download p95 completion time and bulk throughput):

1. **Workload & Faults (`Create synthetic dataset` — Nima):** Defines reproducible request sizes, delays/pacing, and injected faults so experiments run against a controlled workload.
2. **Topology & Routing (`Simulated network` — Kasra):** Builds the virtual network infrastructure supporting multiple links and routing, enabling topologies beyond a single static link.
3. **Clients & Metrics (`Client` — Amirreza & Sara):** Generates requests across the simulated network and computes both bulk throughput and 95th-percentile (p95) short-download completion time.
4. **Sanity Check (`Bottleneck verification` — Amirreza):** Proves with measurement evidence that the intended network link/queue—not client/server CPU, disk, or application overhead—is the active bottleneck.
5. **Baseline & Topology Scenarios (`drop-tail simulation` — Nima & Kasra):** Designs topologies mixing owned routers (under our queue-policy control) and unowned routers (outside our control), and runs the drop-tail baseline across them.
6. **AQM Comparison (`CoDel simulation` — Kasra):** Applies CoDel on the controlled/owned router(s) in the same topologies and runs matched experiments against the drop-tail baseline.
7. **Loss Analysis (`Drop evaluation` — Sara):** Simulates drops and evaluates how packet drops affect short-flow p95 completion time and bulk throughput under both queue policies. See the [drop evaluation plan](DROP_EVALUATION.md) for the separate netem-loss trial and pending setting approvals.

## Integration handoff

Start with the [routed testbed](TOPOLOGY.md). Its HTTP smoke check lets the team verify the path without the project server or clients. Once the workload is ready, run it across the same route at default link settings to check addresses, request handling, and metric output before adding shaping.

For the first drop-tail baseline, apply the [network profile](TOPOLOGY.md#d1-network-profile) and use the accepted workload, measurement, and run criteria from the decision register. Compare CoDel against drop-tail within each bottleneck location.

## Changes Relative to the Initial Proposal (`v0.1`)

Phase 2 adds a separate [ECN task plan, runner and decision register](PHASE_2.md).
It does not change the decided D1-D5 settings or reinterpret Phase 1 results.

Compared with the pre-meeting sketch in [PROJECT_PROPOSAL.md](PROJECT_PROPOSAL.md):

- **Multi-link routed topologies with owned vs. unowned routers:** Scope expanded from a single fixed-capacity bottleneck link to multi-link routed topologies distinguishing routers we control (owned) from external/unmodified routers (unowned).
- **CoDel moved into Phase 1:** CoDel experiments are now part of Phase 1 alongside the drop-tail baseline rather than deferred to Phase 2.
- **Explicit fault injection & drop simulation:** Workload faults (Nima) and drop simulation/evaluation (Sara) are explicit Phase 1 deliverables.
- **Bottleneck verification ownership:** Verifying that the network is the true bottleneck is explicitly assigned to Amirreza.

## Decision register

The owner finalizes the decision in the linked section. Teammates can propose options and implement the decision together. Keep the decision text and its status in that section.

| ID | Decision | Owner | Prerequisites |
| --- | --- | --- | --- |
| D1 | [Network profile](TOPOLOGY.md#d1-network-profile) | Kasra | None |
| D2 | [Workload and injected faults](WORKLOAD.md#d2-workload-and-injected-faults) | Nima | D1 |
| D3 | [Short download measurement](METRICS.md#d3-short-download-measurement) | Sara | D2 |
| D4 | [Bulk download measurement](METRICS.md#d4-bulk-download-measurement) | Amirreza | D2 |
| D5 | [Run acceptance and evidence](#d5-run-acceptance-and-evidence) | Amirreza | D3 and D4 |

Use two statuses: `Open` and `Decided`. An owner can mark an entry `Decided` once all its prerequisites are decided. If an earlier choice changes, reopen the decisions it affects before using them again. Drafting can continue while a prerequisite is open.

### D5 Run acceptance and evidence

Status: Decided. Owner: Amirreza. Prerequisites D3 and D4 in the
[metric definitions](METRICS.md) are decided. This decision fixes the protocol;
it does not claim that lab runs or bottleneck verification have already passed.

Implementation: `python3 -m netbench.experiments` provides planning, one-attempt
pair execution with timed snapshots, offline evaluation, linked replacements,
and per-cell reporting. Follow the [D5 lab execution guide](EXPERIMENTS.md) for
commands, ordering, and retained artifacts. Implementation tests use synthetic
evidence; actual routed verification and the main campaign remain lab work.

#### Matched runs and repetitions

- Collect three accepted repetitions per scenario/load/policy cell: owned
  bottleneck at light and heavy load, and unowned bottleneck at heavy load,
  each with drop-tail and CoDel (18 accepted main runs). Give every attempt a
  unique run ID, scenario, load, policy, and repetition number.
- Pair policies within each scenario/load/repetition and alternate policy order
  between repetitions. Start a fresh workload and reset/reapply the D1 queue
  configuration before each attempt so no traffic or backlog carries over.
  Keep D1 network/TCP settings and idle RTT, D2 schedule, and D3/D4 measurement
  settings matched; save effective settings with each run.
- Keep D2 application-fault trials (once per policy, owned/light) and Sara's
  separate packet-drop evaluation out of the main comparison. Label and report
  them separately, not as clean repetitions.

#### Bottleneck evidence

Verify a heavy drop-tail baseline for each bottleneck location before accepting
its main comparison. Save the configured qdisc/class hierarchy and rate
(`tc -s class show dev <interface>` inside the router namespace), plus timestamped
qdisc and link snapshots at approximately t = 10, 20, 60, 100, and 110 s relative
to the shared workload origin. These are read-only observations, not shaping
commands. Preserve actual timestamps rather than assuming exact intervals.

Use the [router counter script](../scripts/router-counters.sh), which defaults
to `acn-owned:to-unowned`. Run it once per snapshot from the host, saving stdout
and stderr with distinct filenames in the run's evidence directory. For example,
at t = 10 s in an owned-bottleneck run:

```bash
sudo bash scripts/router-counters.sh > "$run_dir/router-10s.txt" 2> "$run_dir/router-10s.err"
```

The caller creates `run_dir` before the run. A nonzero script exit means the
snapshot is incomplete and is not usable evidence. For an unowned bottleneck,
also capture `sudo bash scripts/router-counters.sh acn-unowned to-client` at
the same checkpoints: owned-interface counters alone cannot prove a downstream
bottleneck. Keep owned-interface snapshots to document the upstream queue.

Accept the baseline's bottleneck evidence when all of the following hold:

- The configuration places the D1 10 Mbit/s HTB cap and expected leaf queue on
  the intended download egress. In the unowned case, that leaf stays drop-tail
  and only the unshaped owned egress changes policy.
- The shaped interface's TX byte delta from the 10 s to 110 s snapshots gives
  `8 * (TX_end - TX_start) / elapsed_seconds / 1_000_000` at least 9 Mbit/s,
  close to the configured 10 Mbit/s cap. Use actual snapshot times; counters
  must not reset or decrease. Link bytes include overhead, so this is not D4
  application goodput and need not equal it. An implausibly high rate requires
  checking configuration and timing, not accepting it as saturation.
- The shaped leaf has nonzero backlog in at least two of the three interior
  snapshots (20, 60, 100 s), supporting persistent rather than a single transient
  queue. Record leaf backlog and drop-counter deltas; zero drops alone do not
  invalidate evidence. Do not sum parent and leaf qdisc byte/drop counters.

Collect the same snapshots for subsequent runs to detect configuration changes
or resets, but do not require light load or CoDel to retain a standing backlog.
If the heavy drop-tail baseline fails, mark bottleneck evidence unverified and
do not interpret policy differences yet. Inspect server timing, bulk pacing,
and logs first, then host/client/server CPU and disk if necessary; record the
diagnosis and rerun verification after fixing it. Do not silently change D1-D4
settings to force acceptance; reopen affected decisions with their owners if
settings must change.

#### Run acceptance and incomplete attempts

- Require matching configuration, the common D2 time origin, and all 200 short
  request IDs accounted for exactly once. Report attempted, successful, failed,
  never-started, cancelled, and more-than-100-ms-late starts. Never-started work,
  cancellation, missing/duplicate records, or any late starts make the attempt
  unsuitable for the matched comparison; retain it with an explicit reason.
- Operational short-request failures remain measured outcomes, not grounds for
  discarding a run or retrying until successful. Apply D3's 3000 ms overall
  deadline and report both success-only and timeout-penalized p95, failure rate,
  and reason counts. Exclude never-started work and cancellation from p95;
  preserve missing metrics as null, never zero.
- Apply D4's bulk health and server-log cross-check. A connection ending before
  110 s invalidates the run and yields null goodputs with `bulk_ended_early`.
  An end from 110 s to before 119 s retains complete-window goodputs and the
  `early_eof` warning, but is not accepted as a matched repetition because bulk
  load did not last through the required tail. Require HTTP 200, normal close
  near 120 s (119-123 s), and consistent server/client logs for acceptance;
  retain other errors, missing closes, or discrepancies with their reasons.
- Interrupted/invalid runs, incomplete evidence, and configuration mismatches
  stay in the attempt log and out of accepted-run aggregates. Rerun the same
  cell with a new run ID until it has three accepted repetitions; link each
  replacement to its rejected attempt. Do not reject runs based on whether
  CoDel improves a metric or whether short requests all succeed.

#### Results and retained artifacts

Keep one main results table with one row per attempt, including rejected ones:
run ID/label, scenario, load, policy, repetition/pair, acceptance status and
reasons, short request counts and late-start count, failure rate/reasons,
success-only and timeout-penalized p95 (ms), D4 post-warmup goodput (10-110 s)
and overall goodput (0-110 s) in Mbit/s, bulk end time/health warnings, and
paths to evidence. Keep fault/drop trials in separate tables with the same
measurement definitions.

Retain effective settings and environment/idle RTT, raw per-request timings,
client summaries and bulk byte/window counters, server logs, queue/class
configuration, and timestamped router snapshots with each run. Follow the
[output schema](OUTPUT_SCHEMA.md) for existing client artifacts; the experiment
table and evidence files supplement rather than change that schema. Report
all three accepted per-run values and their median and min-max range per cell;
do not pool requests across repetitions to replace per-run p95. State the
number and reasons of rejected attempts alongside the comparison.
