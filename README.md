# Team Project · CoDel and Drop-Tail at a Shared TCP Bottleneck

This README is the working guide for our team project. The [proposal](docs/PROJECT_PROPOSAL.md) has the initial research question, method, candidate references, and questions for the first TA meeting. The TA-agreed checkpoint and Phase 1 task breakdown are recorded in [PHASE_1.md](docs/PHASE_1.md).

## Project at a glance

**Area:** Packet Networks & End-to-End Protocols  
**Question:** Under light and heavy background load, how does CoDel compared with drop-tail affect the 95th-percentile completion time of short TCP downloads and the throughput of a competing bulk download?

We plan to create a shared, fixed-capacity bottleneck in a Linux VM. The server sends a short-download workload and a competing bulk transfer through that bottleneck. We compare CoDel and drop-tail at both load levels, keeping TCP settings, link capacity, base RTT, packet limit, and request schedule matched between policies. We repeat runs and report variation. Queue backlog and drop counts help explain client measurements.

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

### Kasra’s role: bottleneck router and queue management

Your part is the shared constrained link and the queue in front of it. You configure whether that queue uses drop-tail or CoDel, verify that the interface is actually the bottleneck, and collect backlog/drop evidence. Nima creates the traffic; Sara measures short-download completion times; Amirreza measures bulk throughput. Your router evidence helps explain why those outcomes changed or did not change.

**First proposed deliverable (pre-meeting):** run the drop-tail baseline under both load levels and show that the intended interface limits throughput and develops sustained backlog under heavy load. For the confirmed Phase 1 task assignments (including multi-link/routing, owned vs. unowned routers, and CoDel simulation), see [PHASE_1.md](docs/PHASE_1.md).

## References to start with

- Nichols and Jacobson, [*Controlling Queue Delay* (2012)](https://doi.org/10.1145/2208917.2209336): introduces CoDel and the distinction between short-lived useful bursts and persistent queueing delay.
- Kuhn et al., [*Operating ranges, tunability and performance of CoDel and PIE* (2017)](https://doi.org/10.1016/j.comcom.2016.07.013): examines how conditions such as RTT, capacity, and congestion affect AQM behavior; supports testing under controlled loads.
- [RFC 8289](https://datatracker.ietf.org/doc/html/rfc8289): CoDel’s experimental specification and technical details.
- [RFC 7567](https://datatracker.ietf.org/doc/html/rfc7567): general IETF guidance about active queue management.

These project references are separate from the course’s four shared class papers. During each of the three project phases, each student must study at least one project-specific research paper and explain how it informs a decision or interpretation.

## First TA meeting

Present the problem, question, selected matrix cells, baseline, metrics, and why the single-bottleneck scope is feasible. Discuss alternatives and the largest uncertainty: whether the testbed creates a sustained queue at the intended interface. Ask the TA to confirm the comparison and queue limits, the Phase 1 owners and checkable deliverables, and the evidence required at the next meeting. Agreed Phase 1 decisions are recorded in [PHASE_1.md](docs/PHASE_1.md).

The first-meeting score is **30 shared points + 70 individual points**. Each student may be asked about the whole proposal, with emphasis on their domain and design aspect. Completed code is not required for that meeting.

## Project files

- [Phase 1 task breakdown](docs/PHASE_1.md)
- [Proposal](docs/PROJECT_PROPOSAL.md)
- [Traffic server](docs/TRAFFIC.md)
- [Workload: D2 sizes, schedule, loads and faults](docs/WORKLOAD.md)
- [Module API](docs/MODULE_API.md) · [Output schema](docs/OUTPUT_SCHEMA.md) · [Metrics](docs/METRICS.md)

## Quick start

```sh
python3 -m netbench.server --port 8080      # serve /short and /bulk
python3 -m unittest discover -s tests -v    # tests
```
