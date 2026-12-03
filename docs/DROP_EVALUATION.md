# Phase 1 drop evaluation

Owner: Sara, for **Drop evaluation** in [PHASE_1.md](PHASE_1.md).
Status: Phase 1 offline tooling implemented in `netbench/dropeval`; lab validation
and D1/D2 loss-trial approvals remain pending. Loss settings are still proposals,
not finalized experiment defaults. The main queue comparison remains free of
injected packet loss. No dropeval command executes netem, sudo, a shell, or clients;
it prints a plan and imports the existing `python3 -m netbench pair` outputs.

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
| D5, Amirreza | Decided | Reuse three accepted repetitions per condition, alternating policy order, acceptance checks, baseline evidence, and retained rejected attempts; classify loss-limited trials separately as described below. |

If approval changes D1 or D2, follow the register's reopening rule: reopen
affected downstream decisions and obtain their owners' reconfirmation before
execution. Drafting this plan does not itself reopen or finalize decisions.

## Proposed matrix and controls

Reuse the [D1 cases](TOPOLOGY.md#d1-network-profile) and the clean
[D2 workload](WORKLOAD.md#d2-workload-and-injected-faults). Run both policies
at every approved loss level in each row:

| Case | Load | Policies | Proposed loss levels | D5 accepted repetitions per cell | Accepted attempts | Policy change |
| --- | --- | --- | --- | --- | --- | --- |
| Owned bottleneck | Light | drop-tail, CoDel | 0%, 0.1%, 1% | 3 | 18 | Swap the HTB leaf on `acn-owned:to-unowned`. |
| Owned bottleneck | Heavy | drop-tail, CoDel | 0%, 0.1%, 1% | 3 | 18 | Swap the same HTB leaf. |
| Unowned bottleneck | Heavy only | drop-tail, CoDel | 0%, 0.1%, 1% | 3 | 18 | Swap the unshaped owned egress root; the downstream shaped queue remains drop-tail. |

Total: **18 conditions x 3 accepted repetitions = 54 accepted drop-trial runs**,
separate from D5's 18 main-comparison runs. Rejected attempts increase the number
of actual attempts, not the target count. Loss levels/model/window remain
**proposed, awaiting Nima's D2 approval**; IFB placement and queue limit await
Kasra's D1 validation. Tool availability is not approval.

The unowned case is not CoDel at the downstream bottleneck: it tests changing
an upstream queue while the bottleneck remains outside our policy control.

Proposed starting levels for Nima's review: **0%, 0.1%, and 1%** independent
random loss, without correlation or burst-loss modeling. These are exploratory
options, not accepted defaults. Zero means no injected loss; natural queue
drops may still occur. Keep the same loss-stage arrangement for the zero
control rather than assuming an older main-comparison run is interchangeable.
With these levels there are 18 conditions per repetition; D5 sets the repeat
count (three accepted repetitions). Order is fixed: repetitions 1, 2, 3;
within each repetition owned/light, owned/heavy, unowned/heavy; within each case
loss 0, 0.1, 1%; within each loss drop-tail then CoDel in repetitions 1 and 3,
CoDel then drop-tail in repetition 2. Seeds 1001, 1002, 1003 are predeclared
proposals, shared across matched policies and loss levels within a repetition.
Do not tune loss separately for each queue after inspecting results.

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

1. Obtain the D1/D2 loss-trial confirmations; D5 criteria are Decided. Run the topology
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

This is a separate ancillary analysis table, not a new standard CSV stream.
Core continues to own client CSV and `summary.json`, unchanged under
[MODULE_API.md](MODULE_API.md) and [OUTPUT_SCHEMA.md](OUTPUT_SCHEMA.md).
The implemented analysis format is versioned below and declared in the output
schema document. Missing numeric measurements remain `null`, never zero or NaN.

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

## Implemented offline interface (version 1.0)

The package is independent of `netbench/experiments`. Python standard library
only; no root access, external Python packages, or network access are needed for
planning, evaluation, reports, or tests. `plan --dry-run` is the only mode
(`--dry-run` is always enabled); there is deliberately no `--execute` option.
`evaluate` imports existing pair output, **it does not launch pair**. A human
lab operator performs privileged network setup and starts the printed pair
command. Do not pipe printed plans into a shell.

Files are exclusive-create: use a new filename/report directory rather than
silently overwrite evidence. All JSON uses finite values, numeric absence is
`null`; table CSV uses core's `\N` null/backslash convention. Nested counts,
reasons, warnings and artifact lists in the analysis CSV are JSON cells. This
is not a core/plugin CSV stream and has no injected core identity columns.

| Artifact | `format` / version | Contents |
| --- | --- | --- |
| Plan JSON | `netbench.dropeval.plan` / `1.0` | Campaign ID, proposal status, IFB limit, seed support, ordered attempts, identity/condition/repetition/pair/seed, replacement link, printable netem and pair commands. |
| Evidence JSON | `netbench.dropeval.evidence` / `1.0` | Run ID, reviewer, D1/D2 approval references, checklist, clean baseline, counters/window, artifact paths, loss-limited classification/reason and notes. |
| Attempt JSON | `netbench.dropeval.attempt` / `1.0` | One accepted or rejected attempt, core run ID, metrics/counts, rejection reasons, warnings, evidence links and loss-stage counters. |
| `drop-results.json` | `netbench.dropeval.results` / `1.0` | All attempt rows, missing attempt IDs, 18 cell summaries, completeness, accepted per-run values and median/min/max, rejected IDs/reasons. |
| `drop-results.csv` | Analysis projection of results `1.0` | One row per attempt, including rejected/replaced ones; never the main comparison table. |
| Twelve SVG plots | Derived presentation | Four metrics (both short p95s, failure rate, primary bulk goodput) for three case/load combinations; accepted points, policy median curves and min-max bars. |

Readers accept `1.x` and ignore unknown fields; unsupported major versions are
rejected. CLI exit codes: `0` successful operation (summary may still be
incomplete), `1` evaluated attempt retained but rejected, `2` input/output error.
An incomplete report says `complete: false`; it never invents missing runs.
Attempt and campaign IDs differ from core's generated run ID: the plan ID is
passed as pair `--label` and bulk `--request-id`, and both IDs are retained.

Every row includes `loss_percent`, `seed`, `repetition`, `pair_id`, `replaces`,
`accepted`, `rejection_reasons`, `loss_limited` and `loss_limited_reason`.
The five metrics have `*_delta_vs_zero` (same units; failure-rate change is a
fraction, multiply by 100 for percentage points) and `*_pct_vs_zero` columns.
The reference is the **accepted run of the same policy, case, load and
repetition at zero loss**, linked by `zero_control_run_id`. Rejected/missing
controls yield null comparisons; zero references yield null percentage changes.
`matched_policy_run_id` and `*_delta_vs_other_policy` compare to the other
accepted policy at the same loss/repetition (row value minus reference value).
Rejected rows retain measurements but never contribute to comparisons or cell
aggregates. Cell summaries are per-run statistics, not pooled-request p95s.

### Evidence review contract

`plan --evidence-template` emits a versioned checklist with every approval
unset. Fill it only from actual evidence; an empty template rejects the attempt.
Paths in `artifacts`, `baseline.reference` and `baseline.snapshots` may be absolute
or relative to the evidence JSON's directory. Use absolute server-log paths in
plans, so capture and evaluation do not depend on the caller's working directory. Keep the referenced files, not just filenames.

- `d1_approval`: Kasra's confirmation of ingress/IFB placement, explicit netem
  queue limit, no extra cap/overflow, download-only action, offloads and seed
  support. `d2_approval`: Nima's acceptance of levels, independent model, seed
  scheme and full activation window. `reviewer` names the person checking this
  specific attempt. References should identify dated decisions or saved review
  documents; nonempty strings are not a substitute for obtaining approval.
- The evaluator reads the attempt's server log independently of bulk's
  `server_log_check`. Short IDs must be `<run_id>-s0` through `<run_id>-s199`
  in both client CSV and server requests. Duplicate/foreign short rows, missing
  successful requests, wrong clean query/size/status/bytes/outcome, unreadable
  logs and malformed timestamps reject the attempt. A failed short request may
  have no server row (e.g. connect timeout); server completion does not prove
  client receipt, so operational failures remain measured outcomes.
- `configuration_matches`: review saved effective D1 hierarchy, 10 Mbit/s rate,
  selected policy/location, 100-packet policy queue, unchanged RTT/TCP/offloads,
  D2 object sizes/pacing, lack of faults, actual loss model/probability/limit,
  environment, queue reset and absence of leftover stages. The evaluator also
  checks effective client settings from core's summary against D2-D4.
- `shared_origin_verified`, `activation_window_verified`, `seed_verified`:
  confirm a common monotonic origin, loss applied before t=0 through completion
  and final evidence, and effective seed. With `--seed-unsupported`, seed is
  explicitly null: retain installed-version evidence and explain lack of support
  in `notes`; verify that the effective configuration omits seed rather than
  pretending it was applied. Do not change seed support between matched runs.
- `evidence_complete`: raw short CSV, pair summary, bulk counters, server log,
  environment/idle RTT, qdisc/class configuration, initial/final counters and
  timestamped snapshots at approximately 10, 20, 60, 100 and 110 s are retained;
  all capture commands succeeded. For unowned trials include both routers.
  Include IFB/ingress counters and same-window evidence for any packet denominator.
- `loss_stage_no_overflow`: verify the IFB adds no second bottleneck or queue
  overflow. Otherwise retain total stage drops but reject configuration validity;
  do not call those drops purely random. No new queue limit is silently selected:
  `--limit-packets` is required input for Kasra's review, not a default decision.
- `baseline`: link the **previously verified clean heavy drop-tail baseline for
  this location**, not the lossy run being evaluated. Set `case` to `owned` or
  `unowned`. In `snapshots`, set keys `"10"`, `"20"`, `"60"`, `"100"`, `"110"`
  to the corresponding raw `scripts/router-counters.sh` output paths for that
  baseline's shaped interface. Do not copy TX/backlog numbers into JSON: the
  evaluator parses actual UTC timestamps, interface TX bytes, shaped `pfifo`
  leaf backlog and drops. Parent counters are never added to leaf counters.
  Missing/truncated snapshots, wrong interfaces/hierarchies, counter decreases,
  less than 9 Mbit/s, or fewer than two nonzero interior backlogs reject evidence.
  Parsed measurements and the leaf drop delta are retained in the attempt.
  Set `verified` and `rate_plausible` only after reviewing the clean heavy
  drop-tail run, D1 placement/cap, timestamps and plausibility; no new numerical
  upper-rate tolerance is imposed beyond D5's human plausibility check.
  Amirreza's parser is not present in the local `main` tree at this handoff;
  `netbench/dropeval/counters.py` is a small temporary reader for this runbook's
  raw format. Coordinate its fixture/field mapping with Amirreza (D5 owner)
  and reuse his shared parser when integrated; this does not change D5.
- `queue_drop_delta`, `netem_drop_delta`, and (for unowned) `downstream_drop_delta`
  are separate nonnegative leaf/stage counters, not summed parent counters.
  `counter_window` labels the common measured start/end interval and counter
  source/units. `entering_packet_delta` is optional and must count packets entering
  the **same netem stage in the same interval**, or remain null. Zero/unavailable
  denominator yields a null observed fraction. Counter resets invalidate deltas.
- `loss_limited` is a reviewed classification, not a utilization threshold.
  For a nonzero-loss run with verified clean baseline, unchanged setup and valid
  D3/D4 health, low throughput/backlog alone does not reject the attempt. Set
  the flag and explain the evidence in `loss_limited_reason`; keep these runs in
  accepted drop-trial results with that column visible. A zero-loss run cannot
  receive this external-loss classification. Do not infer it from HTTP failures.

All 200 request IDs (`s0`-`s199`) must appear exactly once. Cancellation,
never-started work, >100 ms late starts, client configuration mismatch, missing
baseline/evidence or unhealthy bulk reject an attempt. Operational short failures
do not. D3 p95s are recomputed from raw rows using the core metric functions;
D4 goodputs and byte-window denominators are checked. Bulk ending before 110 s
has null goodputs; a 110-119 s end retains goodputs and `early_eof` but is rejected
by D5. Acceptance requires HTTP 200, no connection error, close in 119-123 s and
core's `server_log_check: matched`. A reviewer still checks server log/provenance
and router evidence: the tool cannot prove a physical topology from client CSV.

## Step-by-step lab runbook

These are instructions for a later lab operator, not commands run by dropeval.
Privileged commands below assume an authorized root lab shell. Do not run that
shell or sudo during development/testing. Keep other workloads off the lab.

1. **Approve before executing.** Obtain Nima's D2 approval for proposed 0%, 0.1%,
   1%, model, seeds and activation window, and Kasra's D1 approval for IFB,
   queue limit and counter isolation. D3/D4/D5 are already Decided. Record those
   references in the per-attempt review. If settings change, reopen downstream
   decisions using the register; update the declared matrix/code/tests rather
   than silently editing effective lab settings.
2. **Prepare the routed testbed.** From the repository root, an authorized lab
   operator runs `bash scripts/topology.sh up`, `status`, then `smoke`, requiring
   `TCP smoke passed`. Check installed `tc -V`, `uname -r`, `man tc-netem`, IFB
   availability, `loss random ... seed ...` support and offloads. Confirm no
   existing `ifb-drop`, ingress/clsact hook/filter, injected loss or foreign
   configuration on `acn-client:to-unowned`. The generator uses `add`, never
   replaces a foreign qdisc. Do not run teardown blindly on a naming collision.
3. **Configure D1 and verify clean heavy baselines, one per location.** Reuse
   Kasra's accepted D1 setup (not topology's unshaped defaults). Owned case:
   one HTB root/class on `acn-owned:to-unowned`, rate/ceil 10 Mbit/s and leaf
   `pfifo limit 100` or `codel limit 100 noecn`. Unowned case: the same shaped
   HTB/drop-tail leaf on `acn-unowned:to-client`, while the owned unshaped root
   alone changes between those policies. There is only one cap. Before every
   attempt reset/reapply the appropriate queue; do not carry backlog/state over.
   First run the clean heavy drop-tail controls using pair with no loss injection
   and save D5 evidence for each case. If utilization/backlog checks fail, diagnose
   and rerun baseline verification before interpreting policy differences.
4. **Create and save the dry-run plan.** Use an absolute directory shared by
   server/client namespaces. Set the IFB limit to the value Kasra proposes for
   review; the example `10000` is illustrative, **not an approved setting**.
   `--server-log` is a filename base, not a shared output file. The plan inserts
   each attempt's full ID before its suffix and records `runs[].server_log`.
   Every attempt/retry has a distinct path and short-ID prefix. Regenerate old
   plans that used shared server logs; they cannot satisfy the revised checks.

   ```bash
   LAB="$PWD/drop-lab"
   mkdir -p "$LAB/attempts" "$LAB/evidence"
   python3 -m netbench.dropeval plan --dry-run \
     --server-url http://10.77.1.1:8080 --limit-packets 10000 \
     --server-log "$LAB/server.csv" --results-dir "$LAB/pairs" \
     --output "$LAB/plan.json"
   ```

   Add `--seed-unsupported` only after verifying that limitation, documenting it
   and obtaining the owners' confirmation. Keep the saved plan; regenerating it
   creates new campaign/attempt IDs. List its `runs` in `sequence` order.
5. **Select an attempt and start its D2 server.** In the authorized lab shell,
   choose the next `run_id` from the saved plan. Stop any previous attempt's
   server before starting this one: the server opens its log with `w`, so never
   restart it on an old attempt's path. An interrupted attempt needs a fresh
   retry ID/log path, not a restart that truncates its evidence:

   ```bash
   RUN_ID=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["runs"][0]["run_id"])' "$LAB/plan.json")
   SERVER_LOG=$(python3 -c 'import json,sys; print(next(r["server_log"] for r in json.load(open(sys.argv[1]))["runs"] if r["run_id"] == sys.argv[2]))' "$LAB/plan.json" "$RUN_ID")
   mkdir -p "$LAB/evidence/$RUN_ID" "$(dirname "$SERVER_LOG")"
   test ! -e "$SERVER_LOG" || { echo "Existing attempt log: use a fresh retry" >&2; exit 1; }
   python3 -m netbench.dropeval plan --from-plan "$LAB/plan.json" \
     --run-id "$RUN_ID" --evidence-template "$LAB/evidence/$RUN_ID/review.json"
   ```

   In a separate authorized terminal, use that exact `SERVER_LOG` value:

   ```bash
   ip netns exec acn-server python3 -m netbench.server --host 10.77.1.1 \
     --port 8080 --log "$SERVER_LOG"
   ```

   The plan command prints APPLY, PAIR and REMOVE; it executes none.
   Inspect case/load/policy, reset D1 accordingly, then the authorized operator **manually** applies the
   displayed APPLY commands. Zero loss still gets the same IFB/netem arrangement
   with `loss random 0%`. Save effective qdisc/filter/class configurations and
   initial counters after setup. If setup partially fails, stop; remove only
   successfully created objects belonging to this attempt, never foreign hooks.
6. **Run pair on one future origin and collect evidence concurrently.** For
   reliable snapshot scheduling choose a shared Linux monotonic origin, e.g.
   `START=$(python3 -c 'import time; print(time.monotonic()+15)')`. Copy the printed
   PAIR command unchanged: it already includes `ip netns exec acn-client` and
   `--start-at "${START:?...}"`, expanding START at execution, not plan creation.
   If START is unset/empty, the shell refuses to launch the client. The saved
   `pair_argv` ends in literal `$START` for inspection, not direct subprocess use.
   Run the printed command in the foreground in the workload terminal;
   record the printed core output directory even on nonzero exit. The pair
   command already fixes `--load`, unique bulk ID/label, short-ID prefix and
   per-attempt server log path; do not override decided schedule/deadline/windows or enable `--fault-trial`.

   In the evidence terminal, use that same numeric START. At t=10,20,60,100,110 s
   save `bash scripts/router-counters.sh acn-owned to-unowned` output/error and
   actual timestamps. For unowned save the downstream interface too. For example,
   the following loop is a **read-only lab capture example**, not part of the CLI:

   ```bash
   for T in 10 20 60 100 110; do
     python3 -c 'import sys,time; time.sleep(max(0,float(sys.argv[1])+float(sys.argv[2])-time.monotonic()))' "$START" "$T"
     E="$LAB/evidence/$RUN_ID"
     python3 -c 'import time; print(time.monotonic())' > "$E/actual-$T.txt"
     bash scripts/router-counters.sh acn-owned to-unowned > "$E/owned-$T.txt" 2> "$E/owned-$T.err"
     # For unowned trials also capture acn-unowned to-client at each checkpoint.
     ip netns exec acn-client tc -s qdisc show dev ifb-drop > "$E/netem-$T.txt"
     ip netns exec acn-client tc -s filter show dev to-unowned parent ffff: > "$E/ingress-$T.txt"
   done
   ```

   Check and retain every command's exit status; incomplete snapshots fail
   `evidence_complete`. Also save `tc -s class show` for the shaped interface,
   initial/final qdisc and link snapshots, environment/idle RTT and server log.
   Label times/counter sources; the pre-redirect filter's statistics are not
   automatically a trustworthy same-window entering-packet denominator.
   Continue reception through the normal close near 120 s. Leave loss active
   through final evidence capture, not just the 110 s measurement boundary.
7. **Clean up and evaluate.** Save final counters/configuration first; the
   authorized operator manually performs the displayed REMOVE commands for
   this owned stage. Verify `ifb-drop`, redirect filter and ingress qdisc are gone
   and D1's tested leaf/root is intact. Do this after failed/interrupted attempts
   as well. If a collision/pre-existing hook existed, do not delete it.
   Stop this attempt's server after its final requests have logged, retain its
   unique log unchanged, and review artifacts. Fill `review.json`, including
   the correct location's clean baseline. Then, without root:

   ```bash
   python3 -m netbench.dropeval evaluate --plan "$LAB/plan.json" \
     --run-id "$RUN_ID" --summary /absolute/path/from-pair/summary.json \
     --evidence "$LAB/evidence/$RUN_ID/review.json" \
     --output "$LAB/attempts/$RUN_ID.json"
   ```

   Exit `1` retains a rejected attempt with reasons. Do not discard it or replace
   nulls with zeros. If core output is unreadable/corrupt (exit `2`), preserve the
   original files and diagnose/recover the output before evaluation; do not
   manufacture a successful summary.
8. **Retry invalid attempts, never operational failures alone.** Preserve the
   old plan, append a linked replacement with fresh run ID and identical
   condition/repetition/seed, then use the updated plan for all later imports:

   ```bash
   python3 -m netbench.dropeval plan --from-plan "$LAB/plan.json" \
     --retry-of "$RUN_ID" --output "$LAB/plan-retry1.json"
   ```

   The replacement is the last `runs` entry; repeat steps 5-7 for it. Keep prior
   evaluated attempts and use the latest plan path thereafter. The report refuses
   two accepted attempts for the same condition/repetition rather than silently
   choosing a favorable one. Continue until each of 18 cells has three accepted
   repetitions, honoring the original alternating policy order for matched pairs.
9. **Report separately and return to a clean testbed.** After including every
   evaluated attempt (accepted and rejected), generate a new report directory:

   ```bash
   python3 -m netbench.dropeval summarize --plan "$LAB/plan.json" \
     --attempts "$LAB"/attempts/*.json --output-dir "$LAB/report-1"
   python3 -m unittest discover -s tests -v
   ```

   Substitute the latest retry plan if applicable. Confirm `complete: true`,
   18 cells with three accepted repetitions each, retained rejected-attempt
   reasons, correct own-policy zero references, and separate loss-limited flags.
   Inspect `drop-results.csv`, `drop-results.json` and SVGs; report inconclusive
   differences rather than treating overlapping variation as a policy win.
   Keep the main results table untouched. Verify no injected loss or client
   processes remain before any main comparison; stop the server, then the lab
   operator runs `bash scripts/topology.sh down` and `status` when finished.

Phase 1 software completion is covered by offline tests of the exact matrix,
real pair CLI/config compatibility and core writer artifacts, D3/D4/D5 validity,
loss-limited classification, retries, controls, tables, plots, and CLI errors.
Remaining handoffs are **D1 Kasra placement/limit validation**, **D2 Nima loss
approval**, and actual privileged lab runs/evidence; this document does not
claim those owner decisions or physical verification have already happened.

## Reference

Technical basis: upstream iproute2 manual, `man/man8/tc-netem.8`, sections
LOSS, SEED, and LIMITATIONS, in the `iproute2/iproute2` repository on GitHub.
Check the installed `tc-netem(8)` manual when implementing the approved setup.
