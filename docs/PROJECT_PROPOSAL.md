# Student Project Proposal (First TA Meeting)

**Course** · Advanced Computer Networks, Fall 2026  
**Selected project area** · Packet Networks & End-to-End Protocols  
**Working title** · CoDel and Drop-Tail at a Shared TCP Bottleneck  
**Date and version** · November 12, 2026 · v0.1

## Team members

- کسری منتظری (402106575)
- سارا قضاوی (402106348)
- امیررضا جعفری (402105835)
- نیما نجفی (405207052)

## 1. Problem and motivation

Short TCP downloads can slow down when they share a bottleneck with a long download. A drop-tail queue discards incoming packets when the buffer fills, so short transfers can spend time behind packets already queued. CoDel uses the time packets spend in the queue to detect persistent delay and drops packets to signal congestion when that delay stays above its target. We want to measure how switching the queue policy affects short downloads and how much throughput the long download retains. [RFC 8289](https://datatracker.ietf.org/doc/html/rfc8289)

**Initial boundary.** We will generate traffic between virtual hosts on a Linux VM and compare CoDel with drop-tail at one fixed-capacity bottleneck under two levels of background load. We will keep the TCP congestion-control algorithm fixed so we can attribute differences to the queue policy within each load condition. Multiple bottlenecks, other queue policies and tests on physical routers are outside the initial scope.

## 2. Project matrix

**Technology and context tags.** TCP, active queue management, Linux traffic control.

**P** marks a primary investigation, **C** a comparison or supporting check, and **—** an intersection outside the study.

| Design aspect ↓ / Domain → | Short-download client | Bulk-download client | Bottleneck router | Traffic server |
| --- | --- | --- | --- | --- |
| Short-transfer completion time | P | — | C | — |
| Bulk throughput | — | P | C | — |
| Queue management | — | — | P | — |
| Offered load | C | C | — | C |

These domains follow the path through the experiment: server, two clients and the shared bottleneck. The primary cells connect the queue decision to the outcomes it may affect: short-transfer completion time and bulk throughput. Offered load is a supporting condition, not a separate outcome. Drop-tail is the simplest queue baseline; we are not adding other queue disciplines at this stage.

The router applies the queue policy, which affects how long packets wait and when TCP sees a drop. The short-download client measures completion time, and the bulk-download client measures throughput. The server varies background load between conditions and repeats the same workload for both policies within each condition. Router backlog and drop counts help explain the client measurements.

| Member | Proposed domain | Proposed design aspect | What the member will explain |
| --- | --- | --- | --- |
| کسری منتظری | Bottleneck router | Queue management | Where the queue forms and how each policy reacts when it builds up |
| سارا قضاوی | Short-download client | Short-transfer completion time | How the timing is measured and how to interpret the 95th percentile |
| امیررضا جعفری | Bulk-download client | Bulk throughput | How much useful TCP data arrives per second under each policy |
| نیما نجفی | Traffic server | Offered load | How object sizes, request timing and bulk pacing keep the workload comparable |

## 3. Initial research question

**RQ1. How does CoDel affect the 95th-percentile completion time of short TCP downloads and the throughput of a competing bulk download, compared with drop-tail under light and heavy background load?**

| Question | Matrix cells | Baseline | Evidence |
| --- | --- | --- | --- |
| RQ1 | Router × queue management, short-download client × completion time, bulk-download client × throughput | Drop-tail FIFO at the same bottleneck | Per-run 95th-percentile short-download completion time and bulk application throughput, with queue statistics as a diagnostic |

We will use Linux traffic control to set up one shared bottleneck for downloads from the server to both clients. In the light-load case, we will pace the bulk sender below link capacity. In the heavy-load case, we will let the bulk transfer saturate the link. Within each load case we will hold the link rate, baseline round-trip time, packet limit, TCP settings and short-request schedule fixed across queue policies. We will repeat each condition and report how much the results vary between runs.

We expect the difference in short-transfer times to be largest when the link stays busy. A smaller 95th percentile together with lower bulk throughput would show a trade-off. If the difference in completion time is comparable to the variation between runs, we will report it as inconclusive for that load. The first uncertainty is whether the traffic generator and shaper create a sustained queue at the intended router interface. In Phase 1 we will set up the bottleneck and check the drop-tail baseline. In Phase 2 we will compare the two policies. In Phase 3 we will repeat the measurements and explain the results and limitations.

## 4. Research directions and potential references

| Candidate reference | How it will inform the project |
| --- | --- |
| [RFC 8289, Controlled Delay Active Queue Management](https://datatracker.ietf.org/doc/html/rfc8289) | Explains how CoDel uses queue residence time and which queue statistics can help interpret its behavior. |
| [RFC 7567, IETF Recommendations Regarding Active Queue Management](https://datatracker.ietf.org/doc/html/rfc7567) | Describes limitations of drop-tail and the motivation for evaluating delay and throughput together. |
| [Nichols and Jacobson, Controlling Queue Delay (ACM Queue, 2012)](https://doi.org/10.1145/2208917.2209336) | Introduces CoDel’s design and its motivation against persistent queues; useful for explaining the mechanism and the intended delay/utilization trade-off. |
| [Kuhn et al., Operating ranges, tunability and performance of CoDel and PIE (2017)](https://abdn.elsevierpure.com/en/publications/operating-ranges-tunability-and-performance-of-codel-and-pie/) | Examines how CoDel responds to load, round-trip time and link capacity. It helps justify varying load while holding the other two fixed. |

Each member will study at least one project-specific paper per phase and explain how it informs the experiment or the interpretation of the results.

## 5. For the first TA discussion

For the first experiment, we will run drop-tail under both load levels and check whether the configured interface is the bottleneck. We will look for sustained backlog under heavy load and confirm that the two clients can record completion time and throughput.

- Is a single bottleneck with one TCP congestion-control algorithm enough to answer this question?
- Is a matched packet limit a fair baseline for this workload, and should we use the Linux CoDel defaults for the initial comparison?

### Decisions to record with the TA

| Decision | Agreed outcome |
| --- | --- |
| Approved or revised matrix and research question | To record with the TA |
| Scope changes | To record with the TA |
| Phase 1 tasks, owners and definitions of done | To record with the TA |
| Evidence to bring to the next meeting | To record with the TA |

## 6. How the first TA meeting is scored

The meeting awards 30 shared points and 70 individual points. Each member should be ready to explain the proposal and defend their own domain and design aspect.
