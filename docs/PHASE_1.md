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
7. **Loss Analysis (`Drop evaluation` — Sara):** Simulates drops and evaluates how packet drops affect short-flow p95 completion time and bulk throughput under both queue policies.

## Integration handoff

Start with the [routed testbed](TOPOLOGY.md). Its HTTP smoke check lets the team verify the path without the project server or clients. Once the workload is ready, run it across the same route at default link settings to check addresses, request handling, and metric output before adding shaping.

For the first drop-tail baseline, apply the [network profile](TOPOLOGY.md#d1-network-profile) and use the accepted workload, measurement, and run criteria from the decision register. Compare CoDel against drop-tail within each bottleneck location.

## Changes Relative to the Initial Proposal (`v0.1`)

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

A decision can be finalized only when every prerequisite is finalized and still current. D3 and D4 can proceed in parallel once D2 is final. To finalize an entry, record its revision (`Decided, r1` for the first version) and the prerequisite revisions it used. For example, D3 would record `Based on D2 r1`. If an upstream revision changes, downstream entries that depend on the old revision become stale until their owners review and record a new revision. Drafts are fine while prerequisites are open. Use only a current set of decisions for reported experiments.

### D5 Run acceptance and evidence

Status: Open.

- Set the acceptance criteria for showing that the chosen link limits throughput and where queues form. Specify what to collect from both routers, unloaded and loaded RTT, and whether CPU, socket, or server logs are needed to rule out another bottleneck.
- Decide which run failures require rejection or repetition. Use the client rules in D3 and D4. Distinguish planned application failures, injected link drops, and natural queue drops.
- Define the repeats and the records needed to compare matched policies. Give each run its own ID and log files so it can be traced to its network profile and workload.
