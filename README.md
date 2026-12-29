# Team Project · CoDel and Drop-Tail at a Shared TCP Bottleneck

The [Phase 1 agreement](docs/PHASE_1.md) records the current scope, task owners, and open experiment decisions. The [original proposal](docs/PROJECT_PROPOSAL.md) preserves the design we brought to the first TA meeting.

## Final phase

The [final phase plan](docs/final/README.md) defines the shared contracts, the final experiment and one task file per member.

## Phase 2: TCP, QUIC and parallel downloads

**Phase 2 with A and B only.** [Two clients, three queues](docs/PHASE2_AB_RESULTS.md) compares drop-tail, CoDel and FQ-CoDel across 195 runs. When A moved eight HTTP/3 downloads from one QUIC connection to eight, B waited longer in all 15 matched file comparisons. Open the [interactive replay](output/phase2-ab-queues.html), [four-page PDF](output/pdf/phase2-ab-queues.pdf) or [class materials with PNGs and data](output/phase2-ab-materials.zip).

**Phase 2 full report.** [Who gets the bandwidth?](docs/phase2-report/README.md) explains the TCP and QUIC experiments, walks through the calculations and connects the results to the course papers. Read the [PDF](output/pdf/phase2-full-report.pdf), open the [offline report with replay](output/phase2-full-report.html) or use the [graphs and data for class](output/phase2-report-materials.zip).

**Phase 2: TCP and QUIC at an AQM bottleneck.** The [Phase 2 design](docs/PHASE2_QUIC.md) extends the Phase 1 bottleneck to QUIC (HTTP/3, aioquic) against TCP + TLS 1.3, at a ~47 ms RTT, under drop-tail, CoDel, and FQ-CoDel, with its two papers and proposed decisions. Results are in [Phase 2 results](docs/PHASE2_RESULTS.md). The code is in `phase2/`, with `scripts/phase2-net.sh`.

**Phase 2 parallel downloads.** The [measurement report](docs/PHASE2_PARALLEL_RESULTS.md) compares eight HTTP/3 streams sharing one connection with eight separate connections and includes parallel HTTP/1.1. Open the [file race replay](output/parallel-download-race.html) for the classroom demo or use the [runner guide](phase2/parallel/README.md) to reproduce the measurements.

## Start here

- Develop the server and clients over `127.0.0.1` with native Python. Give the server a configurable bind address and port, and give the clients a configurable server URL so the same programs can run in the lab. Record the shared request schedule and load settings in the [workload guide](docs/WORKLOAD.md).
- For routing and queue work, follow the [routed testbed runbook](docs/TOPOLOGY.md) on Linux or Ubuntu on WSL 2. Run its HTTP smoke check before bringing in the project workload.
- For measurements and integration, use the [metric definitions](docs/METRICS.md) for calculation rules, the [module API](docs/MODULE_API.md) for Python interfaces, and the [output schema](docs/OUTPUT_SCHEMA.md) for record formats.

## D5 experiment handoff

The main experiment tooling is ready for lab execution; no lab verification is
claimed yet. Follow the [step-by-step campaign guide](docs/EXPERIMENTS.md) for
setup, per-attempt D1 reset, fresh server logs, baseline verification, rejection
and replacement handling, and archival. The runner uses the existing `pair` CLI
with one shared origin and read-only timed router snapshots; it never escalates
privileges or changes the queue configuration.

```bash
python3 -m netbench.experiments plan --output results/phase1/plan.json
python3 -m netbench.experiments --help
python3 -m unittest discover -v
```

`plan` creates the 18 original main attempts (three repetitions in six cells),
with alternating policy order and unique attempt IDs. `run` launches one pair
and collects evidence. `evaluate` retains one CSV row for every attempt,
including rejections; `replace` links a fresh attempt to its rejected predecessor;
`summarize` reports accepted per-run values and median/min-max per cell. Pending
slots and incomplete cells are explicit. Fault and packet-drop trials stay out
of the main table. See the guide for complete commands and artifact paths.

## Phase 2 ECN campaign

Use the independent [ECN runner and runbook](docs/PHASE_2.md) for owned-router
`pfifo`, CoDel and RED comparisons with explicit `ecn`/`noecn` modes. The default
matrix has 36 attempts (three queues, two modes, two loads, three repetitions).
Unlike the Phase 1 runner, this module configures a pristine project lab with
explicit `--apply`, starts its own server, restores endpoint-only `tcp_ecn` and
its queue, and retains router marks/drops, endpoint `nstat` and TCP captures.
Offline evaluation rejects missing evidence or cleanup errors. Follow the runbook
for privileges and dependencies. The results of the 36-attempt campaign are in
[Phase 2 ECN results](docs/ECN_RESULTS.md).

```bash
python3 -m netbench.ecn plan --output results/phase2/plan.json
python3 -m netbench.ecn --help
python3 -m unittest discover -s tests/ecn -v
```

After `summarize`, generate six SVG comparisons (accepted medians and min-max,
with incomplete cells labelled) without extra dependencies:

```bash
python3 -m netbench.ecn plot --summary results/phase2/summary.json --output results/phase2/plots
```

## Phase 2 CAKE draft

`python3 -m netbench.cake` adds a **separate** heavy-load CAKE shaping campaign:
drop-tail/CoDel controls and proposed 8, 9, 9.5 Mbit/s CAKE rates, on both owned
and unowned scenarios. It records both routers and checks for downstream queue
relief against a matched drop-tail baseline, reusing D3/D4 client validation.
`replace` links rejected attempts to fresh IDs; `evaluate` writes JSON/CSV and
accepted-run SVG charts without counting superseded attempts twice.
See the [CAKE runbook](docs/CAKE.md) for the paper rationale, pending D1/D5 owner
approvals, printable `tc` commands, evidence rules, and tests. Phase 1 settings
and its 18-attempt matrix are unchanged.
The campaign results are in [CAKE results](docs/CAKE_RESULTS.md).

## Project at a glance

**Area:** Packet Networks & End-to-End Protocols  
**Question:** Under light and heavy background load, how does CoDel compared with drop-tail affect the 95th-percentile completion time of short TCP downloads and the throughput of a competing bulk download?

We plan to create a shared, fixed-capacity bottleneck in the routed Linux testbed, which runs on Ubuntu under WSL 2. The server sends a short-download workload and a competing bulk transfer through that bottleneck. We compare CoDel and drop-tail at both load levels, keeping TCP settings, link capacity, base RTT, packet limit, and request schedule matched between policies. We repeat runs and report variation. Queue backlog and drop counts help explain client measurements.

```text
Server → Shared bottleneck router/queue → Limited-capacity link → Client-side network
                                                            ├─ Short-download client
                                                            └─ Bulk-download client
```

## Matrix logic

Columns are **domains**, the parts of the system. Rows are **design aspects**, the decisions or outcomes considered across those parts. **P** is a primary investigation; **C** is a supporting influence or check; **—** is outside the current scope.

| Design aspect | Short-download client | Bulk-download client | Bottleneck router | Traffic server |
| --- | --- | --- | --- | --- |
| Short-transfer completion time | **P:** measure the short downloads here | — | **C:** queueing can affect their delay | — |
| Bulk throughput | — | **P:** measure useful data per second here | **C:** queue policy can affect delivery | — |
| Queue management | — | — | **P:** compare CoDel with drop-tail here | — |
| Offered load | **C:** requests add traffic | **C:** bulk sender sets background load | — | **C:** serve and pace a repeatable workload |

The primary cells form the core question: change the router’s queue policy and measure its effect on both client outcomes. Supporting cells capture workload and router behavior needed to interpret those outcomes. They are not separate research questions.

## Team responsibilities

| Member | Owned domain × design aspect | Practical contribution |
| --- | --- | --- |
| کسری منتظری (402106575) | Bottleneck router × queue management | Configure the shared limited link and queue policy; verify backlog and record queue/drop statistics. |
| سارا قضاوی (402106348) | Short-download client × completion time | Record each short download’s completion time and calculate the 95th percentile. |
| امیررضا جعفری (402105835) | Bulk-download client × throughput | Measure useful data delivered per second by the competing long transfer. |
| نیما نجفی (405207052) | Traffic server × offered load | Serve files and keep object sizes, request timing, and bulk pacing comparable across runs. |

Each member owns one domain and one design aspect to understand and defend. These roles guide preparation and integration; they are not independent subprojects. Everyone should understand how the router, workload, and client measurements fit together.

## References to start with

- Nichols and Jacobson, [*Controlling Queue Delay* (2012)](https://doi.org/10.1145/2208917.2209336): introduces CoDel and the distinction between short-lived useful bursts and persistent queueing delay.
- Kuhn et al., [*Operating ranges, tunability and performance of CoDel and PIE* (2017)](https://doi.org/10.1016/j.comcom.2016.07.013): examines how conditions such as RTT, capacity, and congestion affect AQM behavior; supports testing under controlled loads.
- [RFC 8289](https://datatracker.ietf.org/doc/html/rfc8289): CoDel’s experimental specification and technical details.
- [RFC 7567](https://datatracker.ietf.org/doc/html/rfc7567): general IETF guidance about active queue management.

These project references are separate from the course’s four shared class papers. During each of the three project phases, each student must study at least one project-specific research paper and explain how it informs a decision or interpretation.

## Keeping the docs current

Record changes to scope or ownership in the Phase 1 agreement. Use its [decision register](docs/PHASE_1.md#decision-register) to find the owner, prerequisites, and component guide for each experiment decision. Keep commands and troubleshooting with the component they describe. Link new component guides from this README.

## Project files

- [Phase 1 task breakdown](docs/PHASE_1.md)
- [Phase 2 ECN tasks and decision register](docs/PHASE_2.md) (implemented; routed lab verification pending)
- [Proposal](docs/PROJECT_PROPOSAL.md)
- [Traffic server](docs/TRAFFIC.md)
- [Workload: D2 sizes, schedule, loads and faults](docs/WORKLOAD.md)
- [Module API](docs/MODULE_API.md) · [Output schema](docs/OUTPUT_SCHEMA.md) · [Metrics](docs/METRICS.md)

## Quick start

```sh
python3 -m netbench.server --port 8080      # serve /short and /bulk
python3 -m netbench pair --load light       # another terminal; shared client origin
python3 -m netbench run short --help        # standalone client options
python3 -m unittest discover -s tests -v    # tests
```

Client commands create a fresh directory under `results/` (override with
`--results-dir`) containing CSV records and `summary.json`. Pair runs share one
process, time origin, and cancellation signal. See the [module API](docs/MODULE_API.md#client-cli-and-coordination)
for `--start-at`, exit codes, and the paired summary layout; shortened loopback
examples in [metrics](docs/METRICS.md#running-clients-together) are development
checks, not replacements for the decided experiment settings.
