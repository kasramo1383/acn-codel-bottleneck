# Phase 1 drop evaluation

Owner: Sara, for **Drop evaluation** in [PHASE_1.md](PHASE_1.md).
Status: Draft evaluation plan; proposed loss settings are not finalized.
This document specifies a separate trial, not an implemented runner or a new
output schema. The main queue comparison remains free of injected packet loss.

## Question and decision dependencies

How does controlled packet loss change short-download completion time,
request failures, and bulk goodput under drop-tail and CoDel, relative to
each policy's own zero-injected-loss control?

Keep three experiments separate: the main D1/D2 queue comparison, D2's
server-side application-fault trial, and this packet-loss trial. Application
faults are disabled here; netem loss is the only added impairment.

The [decision register](PHASE_1.md#decision-register) remains authoritative:

| Decision | Current status | Required handoff |
| --- | --- | --- |
| D1, Kasra | Decided | Validate the proposed loss placement and counter isolation without changing the accepted shaping/queue arrangement. |
| D2, Nima | Decided | Approve loss levels, model, and activation window as a separate trial in the workload decision; proposals here do not silently amend D2. |
| D3, Sara | Decided | Reuse short measurement rules and the same deadline under loss. |
| D4, Amirreza | Decided | Reuse bulk windows and connection-health rules. |
| D5, Amirreza | Open | Finalize repetition count, acceptance criteria, and evidence, including treatment of loss-limited runs. |

If approval changes D1 or D2, follow the register's reopening rule: reopen
affected downstream decisions and obtain their owners' reconfirmation before
execution. Drafting this plan does not itself reopen or finalize decisions.

## Proposed matrix and controls

Reuse the [D1 cases](TOPOLOGY.md#d1-network-profile) and the clean
[D2 workload](WORKLOAD.md#d2-workload-and-injected-faults). Run both policies
at every approved loss level in each row:

| Case | Load | Policy change |
| --- | --- | --- |
| Owned bottleneck | Light | Swap the HTB leaf on `acn-owned:to-unowned`. |
| Owned bottleneck | Heavy | Swap the same HTB leaf. |
| Unowned bottleneck | Heavy only | Swap the unshaped owned egress root; the downstream shaped queue remains drop-tail. |

The unowned case is not CoDel at the downstream bottleneck: it tests changing
an upstream queue while the bottleneck remains outside our policy control.

Proposed starting levels for Nima's review: **0%, 0.1%, and 1%** independent
random loss, without correlation or burst-loss modeling. These are exploratory
options, not accepted defaults. Zero means no injected loss; natural queue
drops may still occur. Keep the same loss-stage arrangement for the zero
control rather than assuming an older main-comparison run is interchangeable.
With these levels there are 18 conditions per repetition; D5 sets the repeat
count. Do not tune loss separately for each queue after inspecting results.

Keep the following unchanged across matched runs:

- One 10 Mbit/s HTB bottleneck; `pfifo limit 100` versus
  `codel limit 100 noecn`, with default CoDel timing, exactly as D1 specifies.
- Routes, existing idle RTT, TCP settings, and host/offload configuration.
- 200 short requests of 65,536 body bytes every 0.5 s from 10 to 109.5 s;
  fresh connections and the D3 3000 ms overall deadline.
- Bulk from 0 to 120 s: paced at 5 Mbit/s for light load, unpaced for heavy.
- No application faults or extra delay, corruption, duplication, reordering,
  rate shaping, or ECN marking at the loss stage.

Proposed activation window: configure loss before the bulk request at t = 0
and leave it unchanged through workload completion and evidence capture.
Do not enable it only after warmup or disable it at 110 s.

## Placement and reproducibility

Propose a separate observable loss stage downstream of both candidate
bottleneck locations, on the download direction into
`acn-client:to-unowned`: receiver ingress redirected through an IFB with
netem. Kasra must validate feasibility and record the precise attachment
before execution. This leaves the compared HTB leaf/root intact and does not
inject loss into the reverse request/ACK direction.

The upstream iproute2 `tc-netem(8)` manual documents independent `loss random`,
seed control, receiver-ingress placement for TCP testing, and qdisc-combination
limitations (see Reference). Check the installed version before implementing.
Do not replace the tested leaf with netem or introduce an undocumented nested
queue hierarchy. Record the loss stage's own queue limit and verify that it
adds no second bottleneck or overflow drops.

Predeclare a seed per repetition if the installed kernel/iproute2 supports
it, reuse it across matched policies, and vary it across repetitions. Record
unsupported seed control explicitly. The same seed does not guarantee the
same TCP packets are lost: arrivals and retransmissions can differ between
policies. Save the effective model, probability, seed, placement, versions,
and offload settings rather than only a trial label. Treat packet counters
as counts of the units actually exposed by the stack; do not assume one
segmented/coalesced packet equals one wire packet.

## Measurements under both queues

Apply [METRICS.md](METRICS.md) unchanged and report per-run results:

| Measurement | Definition and purpose |
| --- | --- |
| Short success-only p95 (ms) | D3 connect-to-last-body-byte completion time using the existing interpolated percentile; `null` with no successes. |
| Short timeout-penalized p95 (ms) | Successful durations plus one 3000 ms penalty per operational failure; `null` with no attempts. Not actual failed-request elapsed time. |
| Short outcomes | Success/failure counts, failure rate and reason counts, and actual elapsed times; keep cancelled/never-started counts separate. |
| Schedule health | Scheduled/actual starts and count more than 100 ms late; preserve D3 invalid-run flags. |
| Primary bulk goodput (Mbit/s) | Useful received body bytes in 10-110 s divided by the fixed 100 s window, following D4's whole-chunk receipt-time rule. |
| Overall bulk goodput (Mbit/s) | Useful received body bytes in 0-110 s divided by 110 s, including silence. |
| Bulk health | HTTP outcome, connection end, received bytes, and server-log cross-check; retain D4 early-end reasons and warnings. |
| Network evidence | Time-aligned backlog, interface byte counters, and separate drop deltas for the compared queue, downstream bottleneck where applicable, and netem stage. |

Operational short failures are observations, not automatically invalid runs.
Follow D3/D4 and finalized D5 for validity. If bulk ends before 110 s, both
goodputs are `null` with `bulk_ended_early` and the run is invalid; do not
shorten the denominator to hide the failure. Continue receiving after 110 s
until the expected server close near 120 s, as D4 requires.

Record configured probability separately from observed drops. Save counters
before/after the run and, where feasible, at measurement-window boundaries;
label every snapshot's time window. Parent/class counters may include child
drops: do not sum them or call their total injected loss. Do not label every
CoDel drop an intentional AQM drop unless detailed counters distinguish it
from queue-limit drops.

Only report an observed loss-stage drop fraction if a trustworthy count of
packets entering that stage over the same interval is available:

```text
observed loss-stage drop fraction = loss-stage drop delta / entering-packet delta
```

Use `null` if the denominator is unavailable or zero. If overflow cannot be
excluded, label this total loss-stage drops, not purely random loss. Do not
divide by application requests, bulk bytes, or packets at a different
interface. TCP recovery can conceal drops from HTTP outcomes; client failures
alone do not identify the stage responsible for packet loss.

## Procedure and acceptance evidence

1. Obtain the D1/D2 confirmations and finalized D5 criteria. Run the topology
   smoke check and verify a clean workload without application faults.
2. Select case, load, queue, approved loss level, and repetition/seed. Save
   effective qdisc configuration and initial counters. Check for leftover
   loss stages or additional rate caps from previous runs.
3. Start clients against the shared D2 origin. Collect short records, bulk
   measurements, server log, and timestamped queue/loss-stage evidence.
4. Save final counters and validity reasons. Run the matched policy without
   changing other settings; predeclare or alternate policy order across
   repetitions to limit order bias.
5. Remove the injected-loss stage after the trial and verify its removal
   before returning to the main no-injected-loss comparison.

First establish D5 bottleneck evidence on the clean heavy drop-tail control.
Under external loss, lower utilization and backlog can be outcomes rather
than setup failures. Preserve evidence and let D5 distinguish misconfiguration
from loss-limited TCP; do not discard runs merely for worse performance.
Keep invalid attempts and reasons separate from accepted comparisons.

## Reporting and interpretation

Maintain a separate packet-loss results table with one row per run: identity,
case/load/policy, configured loss, seed/repetition, both short p95 values,
outcome counts and failure rate, both bulk goodputs, separate queue/netem drop
deltas, and validity/warnings. Link configurations, raw client records,
server logs, and counter snapshots.

This is an analysis-table requirement, not a new standard CSV stream.
Use core-owned outputs and ancillary artifacts following
[MODULE_API.md](MODULE_API.md) and [OUTPUT_SCHEMA.md](OUTPUT_SCHEMA.md).
Future machine-readable additions must be declared/versioned there; this
plan does not claim that collection or analysis is already implemented.
Missing numeric measurements remain `null`, never zero or NaN.

For each case/load, plot short p95, failure rate, and primary bulk goodput
against configured loss with separate curves for each queue. Show per-run
points and between-run variation using D5's repetition count. Compare queues
at the same loss and each queue against its own zero-injected-loss control.
Report absolute changes with units; percentage changes are undefined for a
zero or missing reference. Do not pool all requests across repetitions into
one p95 or call an average of run p95s a pooled p95.

Interpret latency and goodput together. A lower success-only p95 with more
failures may reflect selection bias. Fewer queue drops under external loss
may simply accompany reduced TCP traffic. Do not claim CoDel prevents
externally injected loss or infer packet-loss rates from request failures.
Report inconclusive differences when comparable to run-to-run variation;
keep owned and unowned bottleneck conclusions separate.

## Reference

Technical basis: upstream iproute2 manual, `man/man8/tc-netem.8`, sections
LOSS, SEED, and LIMITATIONS, in the `iproute2/iproute2` repository on GitHub.
Check the installed `tc-netem(8)` manual when implementing the approved setup.
