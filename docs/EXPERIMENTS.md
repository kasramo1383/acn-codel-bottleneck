# D5 lab campaign: plan, collect, evaluate, summarize

This is the execution handoff for Amirreza's **D5 and bottleneck verification**.
[D1-D5 are decided](PHASE_1.md#decision-register); this tooling implements them,
not new experimental settings. No real network evidence is claimed by the tests.
The remaining work for this handoff is to execute and diagnose the lab campaign.
Application-fault and packet-drop trials remain separate, with their respective
owners and [drop-evaluation prerequisites](DROP_EVALUATION.md).

All Python tools use the standard library. Run from the repository root on the
same Linux/WSL host as the namespaces. Use Python 3.10 or later. The host runner
launches the existing `python3 -m netbench pair` in `acn-client`, and invokes
`bash scripts/router-counters.sh` on the host. It never escalates privileges,
changes qdiscs, or silently retries workloads. Namespace setup, inspection, and
shaping need an already-authorized lab shell with the necessary network
permissions. Do not start the experiment runner inside `acn-client`: router
namespace inspection belongs on the host. Monotonic time is shared by the host
and these network namespaces; do not use separate machines or time namespaces.

## 1. Check the code and routed lab

Use the merged main containing `netbench run` and `netbench pair`. If fetching or
switching branches is unavailable, have the repository owner update the checkout
first. Do not commit generated results. Validate the unprivileged tooling:

```bash
python3 -m unittest discover -v
python3 -m netbench.experiments --help
bash -n scripts/router-counters.sh
```

In the authorized lab shell, follow [TOPOLOGY.md](TOPOLOGY.md), stopping any
previous client/server processes before setup or teardown:

```bash
bash scripts/topology.sh up
bash scripts/topology.sh status
bash scripts/topology.sh smoke
```

Require `TCP smoke passed`. Do not start the main campaign on loopback.

## 2. Create and retain the plan and environment

Choose a new campaign directory. `plan` refuses to overwrite an existing plan.

```bash
campaign="$PWD/results/phase1-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$campaign/server" "$campaign/preflight"
python3 -m netbench.experiments plan --output "$campaign/plan.json" \
  > "$campaign/plan-display.json"
bash scripts/topology.sh status > "$campaign/preflight/topology.txt" 2>&1
uname -a > "$campaign/preflight/kernel.txt"
ip netns exec acn-client ping -n -c 10 10.77.1.1 \
  > "$campaign/preflight/idle-rtt.txt" 2>&1
for ns in acn-server acn-client; do
  ip netns exec "$ns" sysctl net.ipv4.tcp_congestion_control \
    net.ipv4.tcp_ecn net.ipv4.tcp_rmem net.ipv4.tcp_wmem \
    > "$campaign/preflight/$ns-tcp.txt" 2>&1
done
```

Create `$campaign/environment.json` from the measured idle RTT and saved TCP
settings. The minimum JSON shape is:

```json
{
  "idle_rtt_ms": 0.123,
  "tcp_settings": {
    "server": {"congestion_control": "ACTUAL_VALUE", "ecn": "ACTUAL_VALUE"},
    "client": {"congestion_control": "ACTUAL_VALUE", "ecn": "ACTUAL_VALUE"}
  },
  "notes": "Replace all example values with observations; retain preflight files"
}
```

`0.123` and the strings above are placeholders, not approved RTT/TCP choices.
Include the actual memory-buffer values and any relevant host/CPU/disk facts.
Reuse this recorded environment for matched repetitions while settings stay
unchanged. The evaluator compares `idle_rtt_ms`, all `tcp_settings`, and the
server URL within each scenario to its first valid heavy/drop-tail baseline.
Annotations such as `notes` are retained but do not affect matching. If settings
change, start a new campaign and, where necessary, reopen the affected decision
with its owner; do not edit old evidence to make it match. Retain the preflight
files with the campaign when moving it.

The main plan has six cells and 18 original attempts. Each attempt has a UUID,
scenario, load, policy, repetition, pair ID, and optional `replaces` ID. Owned
heavy runs come first to verify the baseline before light runs. Within each
scenario/load, policy order is drop-tail/CoDel, CoDel/drop-tail,
drop-tail/CoDel for repetitions 1, 2, 3. The first unowned attempt similarly
verifies the downstream heavy/drop-tail baseline. Fault/drop trials must use
separate plans/tables; they are not repetitions in this main plan.

List the exact execution order (including newly appended replacements):

```bash
python3 - "$campaign/plan.json" <<'PY'
import json
import sys
for attempt in json.load(open(sys.argv[1]))["attempts"]:
    print(attempt["run_id"], attempt["scenario"], attempt["load"],
          attempt["policy"], attempt["repetition"], attempt["pair_id"],
          attempt.get("replaces"))
PY
```

## 3. Before EACH attempt: stop old traffic and reapply D1

Choose the next attempt's `run_id`, `scenario`, and `policy` from the plan.
Confirm no previous workload is active. These commands are an explicit
application of Kasra's decided [D1 profile](TOPOLOGY.md#d1-network-profile),
not something the measurement tool executes. Keep every other network/TCP
setting unchanged. The temporary root handle `99:` replaces the previous root
and removes its classes/leaf, so queue state is not carried into the next run.
Execute the entire block without traffic, then save configuration before launch.
Do not reuse handle `99:` for the final measurement leaf.

```bash
run_id=REPLACE_WITH_PLAN_RUN_ID
scenario=owned                 # owned or unowned, from this attempt
policy=drop-tail               # drop-tail or codel, from this attempt

ip netns exec acn-owned tc qdisc replace dev to-unowned root handle 99: pfifo limit 100
ip netns exec acn-unowned tc qdisc replace dev to-client root handle 99: pfifo limit 100

if [ "$scenario" = owned ]; then
  shaped_ns=acn-owned
  shaped_dev=to-unowned
  leaf_policy="$policy"
else
  shaped_ns=acn-unowned
  shaped_dev=to-client
  leaf_policy=drop-tail
  if [ "$policy" = codel ]; then
    ip netns exec acn-owned tc qdisc replace dev to-unowned root handle 10: codel limit 100 noecn
  else
    ip netns exec acn-owned tc qdisc replace dev to-unowned root handle 10: pfifo limit 100
  fi
fi

ip netns exec "$shaped_ns" tc qdisc replace dev "$shaped_dev" root handle 1: htb default 1
ip netns exec "$shaped_ns" tc class replace dev "$shaped_dev" parent 1: classid 1:1 \
  htb rate 10mbit ceil 10mbit
if [ "$leaf_policy" = codel ]; then
  ip netns exec "$shaped_ns" tc qdisc replace dev "$shaped_dev" parent 1:1 handle 10: \
    codel limit 100 noecn
else
  ip netns exec "$shaped_ns" tc qdisc replace dev "$shaped_dev" parent 1:1 handle 10: \
    pfifo limit 100
fi

bash scripts/router-counters.sh \
  > "$campaign/preflight/$run_id-owned.txt" 2> "$campaign/preflight/$run_id-owned.err"
bash scripts/router-counters.sh acn-unowned to-client \
  > "$campaign/preflight/$run_id-unowned.txt" 2> "$campaign/preflight/$run_id-unowned.err"
```

Require successful commands and inspect the saved configuration. Owned shaping
is exactly one 10 Mbit/s HTB class `1:1` under root `1:` with the selected leaf,
limit 100 packets. CoDel uses default target 5 ms, interval 100 ms, no ECN.
Unowned shaping stays drop-tail at `acn-unowned:to-client`; only the unshaped
owned root policy changes. Do not add netem to this main comparison. If a
command fails, stop and diagnose with Kasra (D1); do not launch anyway.

## 4. Start a fresh server, then run ONE attempt

Start the server in a separate authorized host terminal with the same campaign
and run ID, keeping stdout/stderr. A separate server log per attempt is mandatory:
short IDs repeat between runs, while the bulk ID is `bulk-<attempt UUID>` to make
its match unambiguous. Never point multiple attempts at one appended server log.
The server opens its log in write mode, so never reuse an old filename.

```bash
ip netns exec acn-server python3 -m netbench.server --host 10.77.1.1 --port 8080 \
  --log "$campaign/server/$run_id.csv" \
  > "$campaign/server/$run_id.stdout" 2> "$campaign/server/$run_id.stderr"
```

Wait until the server is listening (check the process/listening socket without
making workload requests that pollute its CSV). In the original host terminal:

```bash
python3 -m netbench.experiments run \
  --plan "$campaign/plan.json" --root "$campaign/runs" --run-id "$run_id" \
  --server-url http://10.77.1.1:8080 \
  --server-log "$campaign/server/$run_id.csv" \
  --environment "$campaign/environment.json"
```

The runner reserves `runs/<run_id>/` exclusively and refuses reuse. It records
an origin three seconds ahead, passes that exact `--start-at` to `netbench pair`,
and schedules router observations at 10, 20, 60, 100, 110 seconds from it. Both
clients use the same origin. Unowned runs observe both routers, using downstream
counters for the bottleneck proof, not the upstream owned counters. The runner
saves these artifacts even when launching the pair fails:

```text
runs/<attempt UUID>/
  attempt.json              # cell, pair, replacement, origin, command, exit/errors
  environment.json          # retained copy of measured campaign environment
  pair.stdout / pair.stderr # independent streams from the existing pair CLI
  server.csv                # retained copy of this attempt's server log
  clients/<client run ID>/
    summary.json
    short_requests.csv
    bulk.csv
  evidence/
    snapshots.json          # origin, target, checkpoint, actual start/end, exit code
    <checkpoint>-<namespace>-<interface>.txt
    <checkpoint>-<namespace>-<interface>.err
  evaluation.json           # written by evaluate, including detailed counter verdict
```

The experiment UUID and the core's unique client-run ID are both in the results
table; they are different identifiers linked by the retained metadata. Do not
rename core artifacts or change their [schema](OUTPUT_SCHEMA.md).

Wait for `run` to finish (about 123 seconds), then stop that attempt's server
with Ctrl-C in its terminal. Do not overlap attempts. Ctrl-C in the runner
forwards interruption to the pair process group and retains partial evidence;
missing final records make the attempt rejected, never silently forgotten.
A launched pair failing is exit 1. The launcher's success is NOT D5 acceptance.

## 5. Evaluate, inspect the baseline, and replace rejected attempts

```bash
python3 -m netbench.experiments evaluate \
  --plan "$campaign/plan.json" --root "$campaign/runs" \
  --output "$campaign/attempts.csv"
```

Exit 0 means the complete six-cell campaign has three accepted repetitions per
cell; exit 2 means the table was written but the campaign is still incomplete;
exit 1 is an input/output error. Pending planned slots are included as `pending`
rows, not counted as rejected attempts. Every started attempt, even a launch
failure, appears as accepted or rejected with reasons. Re-evaluation rebuilds
the entire table idempotently; keep the plan and every attempt directory.

**Baseline gate:** first inspect the owned heavy/drop-tail verdict before the
rest of owned runs, and the unowned heavy/drop-tail verdict before the rest of
unowned runs. An accepted heavy/drop-tail baseline for that location must have:

- Correct target and D1 configuration in every snapshot; success exit status and
  all five checkpoints are mandatory. Raw stderr is retained even on success.
- TX delta between 10 and 110 s giving at least 9 Mbit/s, using the difference of
  actual monotonic snapshot midpoints, not an assumed 100-second interval.
- Nonzero shaped-leaf byte or packet backlog in at least two of 20, 60, 100 s.
- No decrease in TX bytes, leaf bytes, or leaf drops between any adjacent
  snapshots, and no change of queue identity/configuration. Zero drops is valid.

Rates above the physical 10 Mbit/s rate plus the recorded HTB burst allowance
`8 * burst_bytes / elapsed / 1e6` fail as implausible evidence. Link rate includes
overhead and is not bulk application goodput. Root/class statistics are retained
but never added to leaf counters. All other runs need complete, consistent
snapshots but do not have to meet the 9 Mbit/s or standing-backlog tests. The
verifier conservatively flags snapshots outside checkpoint minus 1 / plus 5
seconds as incomplete timing evidence; this is a collection guard, not a new
load setting. Slow/hung counter commands time out after five seconds.
A scenario without a verified, otherwise accepted heavy/drop-tail baseline is
reported `heavy_drop_tail_baseline_unverified`; policy results are not accepted
for comparison until this is fixed. Each accepted row names its baseline UUID.

**Run acceptance:** the evaluator checks effective D2/D3/D4 defaults and common
origin; recomputes short counts/p95 from the 200 raw IDs `s0` through `s199`;
rejects duplicates, omissions, cancellations, wrong schedules, and starts more
than 100 ms late. A start at exactly 100 ms is permitted. Operational short
failures are outcomes, not a reason to cherry-pick or repeat a run. Their penalty
is 3000 ms; cancellations/never-started work are excluded from p95. Successful
short responses must be HTTP 200, 65536 body bytes, and match the server log.
For bulk, HTTP 200, normal close at 119-123 s inclusive, matching bytes/status/
close duration and workload parameters in the dedicated server CSV are required.
Missing or duplicate bulk log rows fail. Before 110 s, both goodputs are null
with `bulk_ended_early`; at 110 to below 119 s, full-window goodputs remain in the
row with `early_eof`, but the attempt is rejected as a matched repetition.
Other bulk errors/missing closes also fail; invalid/missing values are never zero.

If a baseline fails, inspect pacing/server timing and logs, then CPU/disk/client
limits and network configuration. Retain a diagnosis text file in the failed
attempt directory. Do not change D1-D4 to force acceptance. Needed changes must
be reopened with Kasra (D1), Nima (D2), Sara (D3), or Amirreza (D4/D5).

For an actually rejected attempt, generate a fresh replacement UUID:

```bash
python3 -m netbench.experiments replace \
  --plan "$campaign/plan.json" --root "$campaign/runs" --run-id "$run_id"
```

This appends a slot with the same scenario/load/policy/repetition/pair ID and a
`replaces` link. The rebuilt table also sets the old row's `replaced_by`. A
rejected replacement can itself be replaced; an accepted or pending attempt
cannot. Do not edit an old attempt or reuse its directory. Execute the new UUID
by repeating steps 3-5 **before proceeding to the next original planned slot**.
That preserves the alternating order of matched policy pairs. Do not automate
indefinite retries, or retry merely because a short request failed or CoDel did
not improve a metric. Continue until each cell has repetitions 1, 2, 3 accepted.

## 6. Summarize and archive the campaign

Always evaluate again after a new attempt or a replacement, then summarize:

```bash
python3 -m netbench.experiments evaluate \
  --plan "$campaign/plan.json" --root "$campaign/runs" --output "$campaign/attempts.csv"
python3 -m netbench.experiments summarize \
  --table "$campaign/attempts.csv" --output "$campaign/cells.csv"
```

The attempt table includes D5 metadata, acceptance/rejection reasons, attempted/
successful/failed/never-started/cancelled/late counts, failure rate/reasons, both
short p95 values, D4 10-110 s and 0-110 s goodputs, bulk close time/HTTP/health,
baseline/queue evidence, and artifact paths. Structured fields are JSON in CSV
cells; missing values use `\N` consistently with client outputs.

`cells.csv` has one row per cell and metric (30 rows): accepted/rejected/pending
counts, rejection reason counts, all accepted per-run values with IDs/repetition,
non-null sample count, median, minimum, maximum, and a `complete` flag. There is
no pooling of requests across runs. Rejected attempts never contribute metrics
to the aggregates. Partial aggregates are explicitly incomplete, not evidence
for a final comparison; exit 2 indicates this. Null success-only p95 when all
shorts fail is preserved, alongside the timeout-penalized p95 and failure rate.

Archive the entire campaign tree, not just CSVs. On another host rerun evaluate
with the new `--root` to refresh path columns. Document rejected attempt counts
and diagnoses next to the comparison. Keep fault/drop results separate and
retain the same measurement definitions. After all server/client processes have
stopped, tear down only this project's lab:

```bash
bash scripts/topology.sh down
bash scripts/topology.sh status
```

## Unprivileged regression tests

```bash
python3 -m unittest discover -s tests/experiments -t . -v
python3 -m unittest discover -v
```

Tests synthesize Linux `tc`/`ip` output and full client/server artifacts, exercise
boundaries, replacements, CLI/report round trips, failed launches and interrupts.
They do not run namespace, shaping, or privileged commands. Existing pair tests
exercise real loopback clients; only the real routed lab can establish saturation.
