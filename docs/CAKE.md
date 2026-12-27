# Phase 2 draft: CAKE shaping and bottleneck relocation

This is a separate experiment, not an amendment to the decided Phase 1 matrix.
Start with [README](../README.md), the [decision register](PHASE_1.md#decision-register),
and the [D1 topology](TOPOLOGY.md#d1-network-profile).

## Decision handoff

The Phase 1 D1-D5 decisions are decided. Their settings remain unchanged there.
The Phase 2 additions below are **draft options**, not finalized owner decisions:

| Prerequisite | Owner | Phase 2 review needed |
| --- | --- | --- |
| D1 | Kasra | CAKE availability, candidate rates, root placement, explicit options, raw virtual-link accounting, reset/offload settings |
| D5 | Amirreza | Two-router rate tolerances, queue-relief criterion, matched baseline and repetition protocol |
| D2 | Nima | Existing heavy workload is reused unchanged; reopen if it must change to saturate a candidate rate |
| D3/D4 | Sara / Amirreza | Existing completion-time and goodput definitions are reused unchanged |

`plan` and `commands` are usable for review without approvals. `run` requires
nonempty `--d1-approval` and `--d5-approval` references and archives them in
`attempt.json`. These are human review references, not authentication or an
automatic change of decision status. The plan stays labeled `draft`.
Do not run the proposed settings until the owners approve them. If a Phase 1
prerequisite changes, reopen its dependent decisions with their owners first.

## Paper rationale and scope

Reference: *Piece of CAKE: A
Comprehensive Queue Management Solution for Home Gateways*, Toke
Hoiland-Jorgensen, Dave Taht, Jonathan Morton, arXiv:1804.07617
(v2, 25 May 2018).
Section II-A explains moving a bottleneck into a controllable gateway by shaping
below the inaccessible link's capacity, with a capacity/headroom trade-off.
Section III-A describes CAKE's rate-based shaper and virtual transmission clock.
This module tests that mechanism; it is not a reproduction of the whole paper.

The routed path is unchanged:

```text
server -> acn-owned:to-unowned -> acn-unowned:to-client -> clients
```

For `unowned`, the downstream HTB 10 Mbit/s / pfifo limit 100 bottleneck stays
identical in every condition. Only the owned root changes: unshaped pfifo,
unshaped CoDel, or root CAKE with a rate strictly below 10 Mbit/s. The downstream
router is configured to simulate an external bottleneck, not tuned per CAKE rate.

For `owned`, controls retain the D1 10 Mbit/s HTB cap with pfifo/CoDel leaves;
CAKE is a standalone owned root shaper at the same candidate rates, with the
downstream root unshaped pfifo. Never put CAKE under an HTB leaf for this test.
This comparison measures the combined shaping/AQM/fairness trade-off, **not**
a capacity-matched isolation of the AQM algorithm. An owned CAKE success does
not mean the bottleneck moved: it was already on the owned router.

## Draft matrix and configuration

Defaults: heavy D2 load, two scenarios, three repetitions, five conditions:
drop-tail, CoDel, CAKE 8, CAKE 9, CAKE 9.5 Mbit/s (30 attempts). Condition order
reverses in repetition 2; IDs are unique. Baselines are required in each
scenario/repetition, independent of execution order. Evaluating a CAKE run before
its baseline exists rejects it provisionally; reevaluate after completing both.

Custom rates must be strictly between 0 and 10 Mbit/s in steps of 0.000008 Mbit/s
(one byte/s). The planner rejects fractional bytes/s. CAKE snapshots include
the exact bandwidth from `tc -j qdisc` because text output can truncate to whole
Kbit/s. Earlier text-only snapshots require an exact bandwidth match.

CAKE options are explicit: `besteffort flows nonat nowash no-ack-filter
split-gso rtt 100ms raw`. This avoids enabling DiffServ, NAT-dependent host
isolation, ACK filtering or autorate. `raw` uses zero additional link-layer
overhead for the namespace/veth testbed, not a model of DSL/ATM/Ethernet wire
framing. Keep MTU, offloads, TCP settings and idle RTT consistent and archive
them; another link model requires D1 review. CAKE retains its own queue/memory
defaults, not the controls' 100-packet limit; archive kernel and iproute2 versions.
The experiment is labeled CAKE, never silently substituted with fq_codel/CoDel.

## Lab procedure

The module uses only the Python standard library. `plan`, `commands`, offline
evaluation and unit tests need neither privileges nor kernel CAKE support.
Actual routed runs need the topology from `scripts/topology.sh`, `ip`, `tc`
with CAKE support, and sufficient existing namespace privileges. No command
automatically escalates privileges. No network experiment was run during
implementation.

```bash
python3 -m netbench.cake plan --output results/cake/plan.json
# Optional, reviewed alternatives: --rates-mbps 8 9 9.5
python3 -m netbench.cake --help
```

Select the next attempt's ID from `plan.json`, stop old traffic, then generate
and inspect a complete reset/configuration script for that attempt:

```bash
run_id=REPLACE_WITH_PLAN_ATTEMPT_ID
python3 -m netbench.cake commands --plan results/cake/plan.json \
  --run-id "$run_id" > /tmp/cake-apply.sh
cat /tmp/cake-apply.sh
# Only in the dedicated lab, after owner review:
sudo bash /tmp/cake-apply.sh
```

The script uses `set -euo pipefail`, resets both lab download roots to pfifo
before applying the complete condition, and prints both router snapshots. A
missing CAKE qdisc or failed `tc` command stops the script; do not launch the
workload or substitute another queue. Archive the script and preflight output
under a separate `preflight/<run_id>/` directory. Only touch these dedicated
namespaces; this script deliberately replaces their root queues. Do not pipe
unreviewed output directly to a privileged shell.

Follow the [campaign guide](EXPERIMENTS.md) to start a **fresh** server and log
for each attempt, and create `environment.json` with at least `idle_rtt_ms` and
`tcp_settings`. Retain the same server URL and environment across the matched
group. Use unique log paths to prevent mixing request IDs between runs.

```bash
python3 -m netbench.cake run --plan results/cake/plan.json \
  --run-id "$run_id" --root results/cake/runs \
  --server-log results/cake/server-FRESH.csv --environment environment.json \
  --d1-approval 'Kasra: actual Phase 2 review reference' \
  --d5-approval 'Amirreza: actual Phase 2 review reference'

python3 -m netbench.cake evaluate --plan results/cake/plan.json \
  --root results/cake/runs --output-dir results/cake/report-1
```

Run with the same lab privilege context as the existing pair runner if namespace
entry requires it. `run` never executes the shaping commands: it launches the
existing `pair` CLI with one common monotonic origin, and observes **both**
routers even for `owned`. It retains failed launches and refuses to overwrite
attempt directories. Exit zero from `run` means pair completion, not acceptance.
`evaluate` returns 1 for an incomplete/rejected campaign, 2 for invalid inputs,
and 0 only when all 30 matrix slots have accepted active attempts. Use a fresh
report directory when reevaluating; JSON, CSV and SVGs are generated together.

After the campaign, stop traffic and reapply the complete D1 reset/profile from
the campaign guide before any Phase 1 work. Do not leave a CAKE root in place
and assume a later Phase 1 run still has its original settings.

## Replacing rejected attempts

Reevaluate first using the current validator, rather than retrying everything
listed as rejected in an old report. In particular, CAKE attempts rejected only
because a baseline was unverified can become accepted without rerunning traffic.
Keep the old report and write the new evaluation into a fresh directory:

```bash
python3 -m netbench.cake evaluate --plan results/cake/plan.json \
  --root results/cake/runs --output-dir results/cake/report-2

python3 -m netbench.cake replace --plan results/cake/plan.json \
  --root results/cake/runs --run-id REJECTED_ATTEMPT_ID
```

`replace` reevaluates from the original artifacts, refuses accepted/pending
attempts or an already replaced parent, appends a fresh unique ID to the plan,
and prints that attempt as JSON. It never runs traffic or edits old evidence.
The new attempt retains scenario, policy, CAKE rate, repetition and pair, with
`replaces` pointing to its parent. Set `run_id` to the new ID, reapply its complete
`commands` configuration and start a fresh logged server before using `run` as
above. Existing D1/D5 approval references are still required for the fresh run.
Replacing a failed replacement is supported; branching or cyclic chains are not.

Both old and new attempts remain in reports with `replaces`/`replaced_by` links.
Only the latest attempt in each chain counts toward baselines, accepted-run
aggregates and charts, even if a later validator would accept an old ancestor.
Historical rejections remain visible; `superseded` counts identify retired
attempts. A pending replacement does not complete its repetition slot.

If the rejected attempt is a baseline, rerun that baseline first, then reevaluate
its dependent attempts. Do not retry every CAKE attempt merely because its
baseline failed. Workload, bulk-close, configuration, origin and queue-evidence
failures remain grounds for rejection; replacement does not bypass those checks.

## Evidence and interpretation

At t=10,20,60,100,110 s, retain `tc -s qdisc`, `tc -s class`, and `ip -s link`
for both targets, command exit codes/stderr, and actual monotonic start/end
times in `evidence/snapshots.json`. Rates use midpoint elapsed time over the
10-110 s interval, not assumed timing. Only the chosen leaf/root CAKE `Sent`
counter is used; never add HTB parent, class, leaf or CAKE tin counters together.
The output includes per-router leaf/link rates, backlog samples, drop deltas,
overlimit deltas and configuration identities.

Draft checks (all subject to D5 review):

- Exactly five successful, timely observations of each router; no missing or
  duplicate checkpoints, changing configuration, wrong rate or decreasing counters.
- Expected queue hierarchy/options throughout; the downstream 10 Mbit/s pfifo
  remains unchanged for every unowned run, including CAKE.
- Both routers' leaf rates fall in 90-102% of the active cap (10 Mbit/s for
  controls, chosen CAKE rate otherwise). Inter-router leaf-rate differences must
  be at most 2% of that cap. Link/leaf rate differences have a separate **5% of
  active cap** allowance: 0.5 Mbit/s for the 10 Mbit/s controls. The observed
  roughly 0.29 Mbit/s HTB-path discrepancy is within this accounting allowance.
  Link and qdisc byte counters can use different accounting domains; the observed
  difference alone does not identify a specific L2/GSO cause. Both signed
  `link_leaf_delta_mbps` and `link_leaf_tolerance_mbps` are retained per router.
  This change does not relax leaf utilization, inter-router agreement, backlog,
  drop, configuration, counter-reset, workload or bulk-close checks. These are
  link statistics, not application goodput. The revised allowance is a Phase 2
  D5 review item, not a change to Phase 1 acceptance.
- Each heavy drop-tail baseline has backlog in at least two of the three interior
  samples at its expected bottleneck. All reused D3/D4 workload and server-log
  checks must also pass; missing metrics stay null, failures remain outcomes.
- CAKE needs owned queue or shaper activity (an interior backlog, positive drop
  delta or positive overlimit delta) plus near-cap utilization. A standing CAKE
  queue is **not** required: AQM should control queueing.
- The downstream router must have fewer than two backlogged interior samples and
  zero new drops over the measurement interval. For unowned CAKE its leaf rate
  must also be below 9.8 Mbit/s. Nonzero downstream drops conservatively reject
  the relocation evidence even if they might be transient.

`relocation_verified=true` is only assigned to an accepted **unowned CAKE**
attempt with complete two-router evidence and an accepted heavy drop-tail baseline
from the same scenario/repetition, matching environment and server URL. Without
that reference, a locally plausible CAKE trace is only a relocation candidate.
Finite snapshots support the relocation hypothesis; they cannot prove that the
downstream queue was empty at every instant. Reduced p95 alone is never evidence
that the bottleneck moved. Check kernel/link/offload accounting with D1 before
relaxing any threshold after a rejection.

`cake-results.json` retains every pending/accepted/rejected attempt with reasons,
both-router evidence, and per-cell accepted metric values plus median/min/max.
`cake-results.csv` has one row per attempt, including p95, failure rate, goodput,
chosen rate, evidence status and relocation verdict. Do not mix it into Phase 1
or packet-loss tables, pool requests across repetitions, or claim a CAKE win
without reporting the loss in effective capacity.

## SVG charts

Every `evaluate` writes 14 dependency-free SVGs alongside the JSON/CSV and lists
their filenames in the JSON `plots` field. For each of `owned` and `unowned`:

- `<scenario>-p95_success_ms.svg` and `<scenario>-p95_timeout_penalized_ms.svg`.
- `<scenario>-failure_rate.svg`.
- `<scenario>-post_warmup_goodput_mbps.svg` and `<scenario>-overall_goodput_mbps.svg`.
- `<scenario>-router-leaf-mbps.svg`: owned/downstream transmission rates, with
  dashed ticks at each condition's configured active cap.
- `<scenario>-router-backlog-count.svg`: owned/downstream backlogged samples
  among the three interior observations, supporting the relocation interpretation.

Categories are drop-tail, CoDel and the individual CAKE rates, not a continuous
axis connecting controls to arbitrary bandwidth values. Dots show accepted
per-run values, thick ticks show medians, and bars show min/max. Both scenarios
share a y-axis scale for each metric. Only active accepted attempts are plotted;
rejected and superseded attempts remain in the tables. Missing metrics show
`n/a`, not fake zeros; genuine zero failure rates/backlogs are plotted. Incomplete
cells show `INCOMPLETE` with their accepted repetition counts and are provisional.
Reduced capacity and CAKE fairness/AQM remain confounded as described above.

## Tests

```bash
python3 -m unittest discover -s tests/cake -t . -v
python3 -m unittest discover -v
```

Fixtures are synthetic tc/client/server artifacts, not lab results. Tests cover
matrix isolation, generated commands, both-router collection in both scenarios,
CAKE parsing and configuration rejection, leaf-only accounting, baseline gates,
queue relief versus persistent downstream backlog/drops, missing/late/failed
snapshots, resets/drift, approvals, pending reports and D3/D4 metric reuse.
Regression tests cover the HTB link/leaf allowance and larger mismatches,
replacement chains/validation/CLI refusal rules, active-baseline selection,
three-repetition aggregation without double counting, and valid SVG XML with
accepted-only points, shared scales and missing-versus-zero handling.
