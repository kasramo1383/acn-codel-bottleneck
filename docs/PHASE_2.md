# Phase 2: Router ECN Marking and TCP Response

Status: Implemented; routed lab verification pending. At the collaborator's
explicit request, this document selects executable implementation defaults;
it does not claim a new TA agreement or approval by the individual domain owners.
Those owners remain responsible for reviewing/revising their settings. Phase 1's
decided D1-D5 settings, tooling, and results remain unchanged.

The independent entry point is `python3 -m netbench.ecn`. It owns a fresh server,
one paired workload, router configuration, endpoint TCP ECN settings, read-only
observations, capture, cleanup, and offline evaluation for each attempt. It never
runs `sudo`, creates namespaces, or changes the host/router TCP ECN sysctl.

## Task breakdown

| ID | Task | Owner(s) | Implementation / remaining lab work |
| --- | --- | --- | --- |
| E1 | Router marking and queue profiles | Kasra | `netbench/ecn/profile.py` defines `pfifo`, `codel`, and RED with matched ECN/noecn modes and an HTB bottleneck. Review the defaults and verify effective settings in the lab. |
| E2 | Endpoint ECN and workload | Nima | `netbench/ecn/lab.py` saves, applies, reads back and restores `tcp_ecn` only in `acn-server` and `acn-client`; `execution.py` starts fresh server/client processes with unchanged D2 workload. |
| E3 | ECN evidence and bottleneck verification | Amirreza | `counters.py`, `pcap.py`, and `execution.py` collect/parse router statistics, endpoint `nstat`, and TCP captures. Validate the first heavy FIFO baseline and marking profiles on the actual lab kernel. |
| E4 | Drop/mark effects and short-download analysis | Sara | `evaluation.py` uses the existing D3 definitions for p95, penalized p95, failures, and server-log checks, plus separate mark/drop and endpoint evidence. Interpret the routed results and their variation. |
| E5 | Matched campaign and bulk analysis | Amirreza | The independent CLI plans, runs, evaluates, replaces and summarizes attempts with D4 goodput. `tests/ecn/` provides unprivileged synthetic and orchestration tests; actual network results are not supplied by these tests. |

## Decision register

`Decided` here means the runnable defaults explicitly requested by the
collaborator, not a retroactive change to Phase 1 or a claim of owner sign-off.
Use `Open` for subsequent revisions and reopen dependent Phase 2 decisions if a
prerequisite changes. Normal owner review still follows the Phase 1 register.

| ID | Decision / section to edit | Owner | Prerequisites | Status |
| --- | --- | --- | --- | --- |
| P2-D1 | [Router profiles and thresholds](#p2-d1-router-profiles-and-thresholds) | Kasra | Phase 1 D1 | Decided |
| P2-D2 | [Endpoint mode and workload](#p2-d2-endpoint-mode-and-workload) | Nima | P2-D1; Phase 1 D2 | Decided |
| P2-D3 | [Evidence and acceptance](#p2-d3-evidence-and-acceptance) | Amirreza | P2-D1, P2-D2; Phase 1 D3, D4 | Decided |
| P2-D4 | [Comparison and reporting](#p2-d4-comparison-and-reporting) | Sara | P2-D3; Phase 1 D5 | Decided |

## P2-D1 Router profiles and thresholds

Status: Decided (implementation defaults requested by collaborator). Owner: Kasra.

Use the existing routed topology with the owned bottleneck only:
`acn-owned:to-unowned`, one HTB root `1:`, default class `1:1`, rate/ceil
10 Mbit/s, burst/cburst 1600 bytes, and leaf `10:`. All six veth interfaces must
be up, MTU 1500, and initially have only their default `noqueue` root. Refuse an
already-shaped Phase 1 lab rather than trying to overwrite or reconstruct its
configuration. The unowned router stays unshaped and unmodified.

Default matrix: **3 policies x 2 endpoint/router modes x 2 loads x 3 repetitions
= 36 original attempts** (12 cells). All scenarios are `owned`, with light/heavy
D2 load. Each load/repetition shares a pair ID across all six treatments; reverse
the entire six-treatment order on even repetitions. The first attempt is heavy
FIFO/noecn so the campaign starts with its required bottleneck reference.

| Policy | `noecn` mode | `ecn` mode |
| --- | --- | --- |
| `pfifo` | `pfifo limit 100`, both endpoints `tcp_ecn=0` | Same FIFO, both endpoints `tcp_ecn=1`; router does not mark |
| `codel` | `codel limit 100 target 5ms interval 100ms noecn`, endpoints `0` | Same limits/timing with `ecn`, endpoints `1` |
| `red` | RED profile below, omit `ecn`, endpoints `0` | Identical RED profile plus `ecn`, endpoints `1` |

`pfifo` has no marking option. It is the non-marking drop-tail reference, not
"pfifo ECN". RED is a separate threshold-based AQM comparator, not drop-tail
with an ECN flag. These are paired end-to-end modes; changing endpoint and queue
flags together does not isolate a router-only causal effect.

### RED defaults

| Parameter | Default | Rationale |
| --- | --- | --- |
| `limit` | 150000 bytes | Roughly 100 full-sized 1500-byte IP packets, for approximate comparison to FIFO/CoDel's 100-packet cap; not an exact buffer equivalence. |
| `min` | 15000 bytes | Averaged-backlog marking/drop region starts at roughly 12 ms of serialization at 10 Mbit/s. |
| `max` | 45000 bytes | Upper threshold is roughly 36 ms; leaves headroom below the hard byte cap. |
| `avpkt` | 1000 bytes | Explicit average-size estimate for mixed TCP data/ACK traffic, not a measured result. |
| `burst` | 25 packets | `(2 * min + max) / (3 * avpkt)`, above `min / avpkt + 1`; allows short bursts in the averaged queue. |
| `probability` | 0.1 | Initial maximum early-action probability; no adaptive RED tuning during the comparison. |
| `bandwidth` | 10mbit | RED idle-decay parameter; the actual rate cap is provided separately by HTB. |

Effective leaf command, beneath the HTB class (the runner supplies the namespace):

```bash
tc qdisc add dev to-unowned parent 1:1 handle 10: red \
  limit 150000 min 15000 max 45000 avpkt 1000 burst 25 \
  probability 0.1 bandwidth 10mbit ecn
```

Omit only the trailing `ecn` for RED/noecn. Never pass FIFO's `limit 100` to RED:
RED thresholds and limit are bytes, not packets, and thresholds concern averaged,
not instantaneous, backlog. Neither marking AQM promises zero drops. No
`harddrop`, `nodrop`, adaptive RED, extra marking stages or injected loss is used.

`plan` accepts `--red-limit`, `--red-min`, `--red-max`, `--red-avpkt`,
`--red-burst`, `--red-probability`, and `--repetitions`. Validate values before
writing a plan; all runs in that plan share one RED profile. Use a separate
campaign to compare different threshold profiles. Capacity, CoDel timings,
FIFO/CoDel cap, namespaces, port, and workload are intentionally fixed.

## P2-D2 Endpoint mode and workload

Status: Decided (implementation defaults requested by collaborator). Owner: Nima.

- Save each endpoint's original `net.ipv4.tcp_ecn` separately before any write, including a durable `network-state.json` recovery journal.
- Apply `0` for noecn or `1` for ecn through `ip netns exec acn-server sysctl -w ...` and the corresponding `acn-client` command; read back both. Never write this sysctl on the host or either router.
- Reject pre-existing endpoint processes/established lab TCP connections; create a fresh logged server at `10.77.1.1:8080` and fresh workload connections for every attempt.
- Preserve D2-D4 defaults: 200 short 64 KiB downloads at 0.5 s intervals from t=10 s, 3000 ms timeout; bulk light=5 Mbit/s or heavy=unpaced, duration 120 s, measurement through 110 s with 10 s warmup. No application faults or injected loss.
- Record endpoint congestion control, socket-buffer settings, ECN read-back, kernel, iproute2 and idle RTT. Match CC/buffers/kernel/tool version across accepted comparisons; do not silently change other TCP settings.
- Stop owned child process groups, remove the newly installed HTB root back to `noqueue`, and restore/read back both original endpoint values after success, setup/launch failure, timeout, SIGINT, or SIGTERM. Continue other restoration steps when one fails, recording each error.

Normal cleanup is not a guarantee against SIGKILL, power loss or namespace removal.
If interrupted that way, use the saved journal and raw commands to restore both
endpoint values and remove only this module's root queue; stop remaining owned
processes first. Do not retry after any cleanup failure until the lab is inspected.
An advisory per-router-namespace lock prevents concurrent cooperating ECN runs;
it does not lock out external `tc`, sysctl or Phase 1 commands.

## P2-D3 Evidence and acceptance

Status: Decided (implementation defaults requested by collaborator). Owner: Amirreza.

Each unique attempt directory retains `plan.json`, `attempt.json`,
`network-state.json`, `environment.json`, full command stdout/stderr and timings,
process commands/logs and `processes.json` PID registry, `server.csv`, existing paired client CSV/summary artifacts,
router snapshots, `nstat` dumps, and `capture.pcap`. No overwrite or silent retry.
Failed attempts keep their artifacts and a nonzero run result.

Parser compatibility follows the collaborator's server-smoke feedback: CoDel ECN
marking was reported working; RED's internal class and TCP SYN ECN fallback are
covered by regression fixtures. This is not a claim of a completed lab campaign.

Router snapshots are taken before workload launch, at t=10, 20, 60, 100, 110 s
relative to the shared monotonic origin, and after completion. Preserve full
`tc -s -d qdisc`, `tc -j -s -d qdisc`, `tc -s class` and `ip -s link` output.
Validate the unique HTB/class/leaf, rate/ceil, 1600-byte burst and cburst, configured mode, caps/thresholds,
CoDel timing, unchanged configuration and monotonic counters. `tc class show`
may also list RED's internal `class red 10:1`; allow this only for the selected
RED leaf, while still requiring exactly one HTB class `1:1`. Do not add its
counters to the leaf or accept unrelated/duplicate classes. Use numeric JSON
for RED byte thresholds and probability. The probability check allows the
32-bit fixed-point value and its six-significant-digit `tc` display. Preserve exact
requested RED commands too: parameters used to derive EWMA/idle decay may not
be recoverable as original inputs from kernel read-back.

Read leaf-only counters: CoDel `ecn_mark`, RED `marked`, and each leaf's drop and
backlog counts. Never sum HTB parent and child counters. Missing mark statistics
are not zero. FIFO's marking capability is explicitly absent, so its mark count
is zero by definition. Empty queues are required before and after the workload.
Snapshots must fall within [-1,+5] seconds of each checkpoint; final observations
must start no earlier than t=119 s and finish by t=150 s.

Use the actual t=10/110 snapshot timestamps for TX rate. Reject implausible rates
above 10 Mbit/s plus the configured burst allowance and 0.01 Mbit/s observation
tolerance. Heavy FIFO runs must reach at least 9 Mbit/s and show backlog at two
of the three interior checkpoints. At least one accepted heavy FIFO/noecn run
is required as the campaign-wide reference. AQM/light runs need correct shaping
and complete evidence, not the FIFO standing-backlog requirement.

Run `nstat -a -s -z` inside **both endpoints**, before workload connections and
after pair exit. Use absolute before/after deltas without updating nstat history.
Require `IpExtInECT0Pkts`, `IpExtInECT1Pkts`, and `IpExtInCEPkts`; retain all
available TCP/IP counters, including any kernel-supported TCP ECN counters.
Reject missing required counters, changed counter sets, or counter decreases.
Whole-workload endpoint/router deltas include warmup/teardown, not just D4's
10-110 s window. Report the t=10/110 leaf deltas separately. Do not demand exact
agreement between router marks, received CE and TCP feedback counts: aggregation,
retransmission, sampling windows and offloads differ.

A client-side `tcpdump` runs for the bounded workload duration, captures Ethernet
headers with snaplen 128, and must report zero kernel capture drops. The built-in
classic-pcap reader checks handshakes, server-to-client ECT/CE data, client ECE,
and server CWR without requiring tshark/scapy. Require captured completed
handshakes for at least all successful short requests plus the bulk transfer;
failed connections may have incomplete handshakes. In enabled mode, completed
handshakes must either negotiate classic ECN or show an observed downgrade after
an ECN-capable SYN/SYN-ACK retransmission. Linux clearing ECN flags on a retry is
recorded separately as `capture.fallback` when the SYN-ACK also disables ECN,
not counted as `capture.negotiated` or an initially disabled connection. If an
ECN SYN-ACK answering the original offer arrives after a plain SYN retry, the
connection still counts as negotiated. Connections are identified by endpoint
ports and the client's initial sequence number; SYN-ACK acknowledgment numbers
match replies to that connection, so port reuse does not merge handshakes.
Mixed negotiated/fallback runs are allowed; all-fallback runs still fail because
ECN was never exercised. An unexplained
non-ECN handshake or an upgrade of flags on a retransmission still fails.
Noecn mode requires disabled handshakes, without fallback. Enabled runs must
contain ECN-capable data and all heavy marking/feedback checks below still apply.
Unsupported capture/link/negotiation formats fail closed instead of being
interpreted as no ECN.

Heavy CoDel/RED ecn runs must exercise marking end-to-end: positive leaf marks,
client CE delta, captured CE, ECE and CWR. Light ecn runs may have zero marks;
if marks occur they still need receiver/feedback evidence. FIFO and noecn
controls must not receive CE or be credited with marking elsewhere on the path.
A passing sysctl write alone never proves ECN negotiation or congestion response.

D3/D4 configuration, request identity, schedules, late starts, client CSV/summary,
server workload/log correspondence, healthy bulk completion, and shared-origin
checks reuse the existing metric helpers, without calling or loosening Phase 1's
qdisc parser/evaluator. Any malformed/incomplete evidence, workload failure, or
cleanup/restoration error rejects the attempt.

## P2-D4 Comparison and reporting

Status: Decided (implementation defaults requested by collaborator). Owner: Sara.

`evaluate` keeps one CSV row per planned attempt, including pending and rejected
attempts with reasons, explicit policy/mode/RED profile, endpoint settings,
metrics, router drops/marks, endpoint counter deltas, and capture findings.
`summarize` reevaluates original artifacts and writes 12 per-cell reports with
accepted run IDs, accepted/rejected/pending counts and median/min/max for D3/D4
metrics and router mark/drop deltas. It also reports six within-policy contrasts
as enabled median minus disabled median. Missing values stay missing, not zero;
incomplete cells are explicit. Do not pool requests across runs to compute p95.

A replacement gets a new ID, retains its cell/repetition/pair and links to a
rejected parent. Retain the rejected row; forbid branches, accepted-parent
replacement and duplicate accepted repetitions. A complete report requires
three accepted repetitions per default cell, not merely 36 attempted runs.

Compare off/on within each policy first, then compare policy cells, using FIFO
as the non-marking reference and labelling RED explicitly. Lower drops alone do
not prove improved p95/goodput, and the reported differences are descriptive,
not significance tests. Keep Phase 1 artifacts/results, injected-loss trials and
application-fault trials separate.

## Lab execution

Requirements: Linux, Python 3.10+, iproute2 (`ip`, `tc`, `ss`, `nstat`), procps
(`sysctl`), iputils (`ping`), and `tcpdump`. Commands below run from the repo root
in an **already-authorized lab shell** with permissions for namespaces, shaping,
endpoint sysctls and packet capture. The runner adds `/usr/sbin:/sbin` to child
PATH only, so installed administration tools need not be in the caller's PATH.
There is no privilege escalation or topology creation inside the Python module.

Start with a fresh topology using [TOPOLOGY.md](TOPOLOGY.md). If a Phase 1 lab
already exists, stop its processes and explicitly tear it down/recreate it first;
do not remove an unrelated queue to satisfy preflight.

```bash
bash scripts/topology.sh up
bash scripts/topology.sh smoke
python3 -m netbench.ecn plan --output results/phase2/plan.json
python3 -m netbench.ecn --help
```

Run one attempt, taking its ID from the printed plan (no separately started server):

```bash
python3 -m netbench.ecn run --plan results/phase2/plan.json \
  --root results/phase2/runs --run-id RUN_ID --apply
```

Alternatively, for a newly created campaign with no attempts yet, run the plan
in its recorded order and stop on the first failure:

```bash
python3 -c 'import json; print("\n".join(a["run_id"] for a in json.load(open("results/phase2/plan.json"))["attempts"]))' > results/phase2/run-ids.txt
while IFS= read -r run_id; do
  python3 -m netbench.ecn run --plan results/phase2/plan.json \
    --root results/phase2/runs --run-id "$run_id" --apply || break
done < results/phase2/run-ids.txt
```

Evaluate even after a failure, retain reasons, inspect cleanup, then create a
replacement rather than overwriting an attempt:

```bash
python3 -m netbench.ecn evaluate --plan results/phase2/plan.json \
  --root results/phase2/runs --output results/phase2/attempts.csv
python3 -m netbench.ecn replace --plan results/phase2/plan.json \
  --root results/phase2/runs --run-id REJECTED_ID
# Run the returned replacement ID using the same run command.
python3 -m netbench.ecn summarize --plan results/phase2/plan.json \
  --root results/phase2/runs --output results/phase2/summary.json
```

Do not change a plan's RED/matrix settings after starting its runs. `plan` refuses
to overwrite; run directories are exclusive. Exit codes: `0` successful command
(or complete evaluated campaign), `1` execution/configuration/cleanup failure,
`2` incomplete evaluated campaign, `130` handled interruption of a run.
A run exit of zero means execution/cleanup completed, not offline acceptance.

## SVG plots

After `summarize`, generate six dependency-free SVG comparisons:

```bash
python3 -m netbench.ecn plot --summary results/phase2/summary.json \
  --output results/phase2/plots
```

This reads the existing summary only; no privileges, namespaces, network access,
matplotlib or other packages are needed. For completed attempts rejected only
by offline capture parsing, re-run `evaluate`/`summarize` on archived artifacts
after updating the parsers, without repeating the workload. An attempt aborted
during router collection remains incomplete: retain its rejection, create a
linked replacement and run it again. Do not edit acceptance status by hand or
mix summaries from different plans.

Files: `p95_success_ms.svg`, `p95_timeout_penalized_ms.svg`,
`post_warmup_goodput_mbps.svg`, `failure_rate.svg`, `leaf_drop_delta.svg`, and
`leaf_mark_delta.svg`. Each chart compares FIFO/CoDel/RED with noecn/ecn bars in
heavy/light panels sharing a linear scale. Bars show accepted-run medians,
whiskers show min-max, and each cell displays its accepted/planned run count.
Drops/marks cover the whole workload, not just D4's goodput window. ECN labels
refer to the configured mode; per-attempt `capture` fields retain actual
negotiation/fallback counts.

Pending/rejected attempts do not contribute numeric values. Missing metrics show
`n/a`, not zero; zero is a genuine zero-height bar with a numeric label.
Incomplete campaigns are visibly marked `PROVISIONAL`, with asterisks on
incomplete cells, so partial smoke data are not presented as final comparisons.
Plotting a valid provisional report succeeds with exit code `0`; the summary's
`complete` flag is preserved in the command's JSON output. Existing SVGs are
never overwritten: use a new output directory for an updated summary.

## Tests and verification limits

```bash
python3 -m unittest discover -s tests/ecn -v
python3 -m unittest discover -v
```

The dedicated tests cover all six queue/mode profiles, matrix validation,
RED units/JSON read-back, counters, classic-pcap parsing, offline D3/D4 checks,
rejections/replacements, CLI behavior, timed orchestration, partial setup,
failed capture, workload timeout, namespace ownership/pristine-lab checks,
SIGTERM/KeyboardInterrupt and restoration failures using fake commands/processes.
They require no namespace privileges or TCP sockets. No routed lab execution is
claimed; actual marking, captures, kernel compatibility, capacity and workload
performance still need the authorized Linux lab. The existing full suite also
contains socket-based tests that require ordinary TCP socket permission.

## Technical references

- [iproute2 RED manual source](https://github.com/iproute2/iproute2/blob/main/man/man8/tc-red.8): RED parameters, ECN and drop behavior.
- [iproute2 CoDel manual source](https://github.com/iproute2/iproute2/blob/main/man/man8/tc-codel.8): ECN flag and queue statistics.
- [Linux IP sysctl documentation](https://docs.kernel.org/networking/ip-sysctl.html): installed-kernel TCP ECN controls.
- [iproute2 nstat manual source](https://github.com/iproute2/iproute2/blob/main/man/man8/nstat.8): absolute counters and history options.
- [RFC 3168](https://www.rfc-editor.org/rfc/rfc3168): classic IP/TCP ECN signaling.
