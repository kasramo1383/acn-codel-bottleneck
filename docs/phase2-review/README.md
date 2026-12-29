# Can every download retransmit and still finish faster?

**Keep the Phase 2 testbed and change the question you lead with.** The [original proposal](../PROJECT_PROPOSAL.md) places the project in *Packet Networks & End-to-End Protocols*. It spans transport and congestion control, scheduling and resource allocation, and latency optimization (items 1, 4 and 8 on the course slide). Phase 1 showed a large delay reduction. Phase 2 gives the audience a harder choice. Would they deploy the queue with the best tail if every short TCP connection retransmitted and bulk downloads slowed down?

[Open the offline classroom demo](classroom.html) in a browser and use the arrow keys or the buttons. The [six-page PDF](../../output/pdf/phase2-queue-tradeoffs.pdf) works as a projector backup. The final page is a **proposal**. The first five use archived measurements and explicitly labeled reanalysis.

## A five-minute presentation

**1. Take a vote.** Show only the retransmission patterns. Ask which queue had the lowest p95. Fix the scenario throughout the reveal. One TCP and one QUIC bulk download shared a 10 Mbit/s link with fresh 64 KiB HTTPS downloads at about 47 ms base RTT. Each queue had a 100-packet limit and ECN was off.

| Queue | Short TCP downloads with a retransmission | With two or more | TCP p50 | TCP p95 (run range) | Combined bulk goodput |
| --- | ---: | ---: | ---: | ---: | ---: |
| Drop-tail | 70/250 | 59 | 576.0 ms | 905.0 (882.5–1089.1) ms | 8.334 Mbit/s |
| CoDel | 95/250 | 12 | **295.9 ms** | 362.6 (354.5–392.6) ms | 7.986 Mbit/s |
| FQ-CoDel | 250/250 | 0 | 324.9 ms | **328.0 (326.5–328.9) ms** | 7.450 Mbit/s |

**2. Reveal the result.** Press **Reveal times**, then **Replay**. Each square fills at the recorded completion time relative to that request's own start. Drag to **350 ms** and count the finished downloads. There are 250 for FQ-CoDel, 223 for CoDel and zero for drop-tail. The replay aligns requests from separate runs.

The slowest FQ-CoDel download took **332.47 ms**. The fastest drop-tail download took **455.22 ms**. Every FQ-CoDel connection recorded exactly one server retransmission. Drop-tail recorded 325 in total, concentrated in 70 connections. Counting affected connections alone hides both repeated recovery and time spent waiting in a queue. These observations do not establish that retransmitting improves performance.

FQ-CoDel cut p95 by 64% relative to drop-tail, at a 10.6% bulk goodput cost. **CoDel is a defensible compromise.** Compared with FQ-CoDel it delivered another 0.536 Mbit/s and a 29 ms faster median, while its p95 was 34.6 ms slower. All times and rates in the table are medians of five run statistics. The p95 is observation 48 of 50 per run. Counts describe downloads clustered in those runs.

**3. Move the deadline.** On FQ-CoDel, QUIC had a lower p95 than TCP (307.5 vs 328.0 ms). At 300 ms, 154/250 QUIC and 0/250 TCP downloads finished on time. At 350 ms, TCP led 250 to 244. **The winner flipped in all five runs.** The six remaining QUIC downloads took 495–520 ms. Both cutoffs are retrospective examples. Every request met the real 10 s timeout.

**4. Change the congestion signal.** Use the [separate ECN campaign](../../results/phase2-20261220-ecn/runs.csv) with its own four baseline runs and four ECN runs for FQ-CoDel. Enabling marking and TCP ECN reduced short TCP connections with retransmissions from 200/200 to 0/200. Median TCP p95 fell from 326.9 to 303.6 ms. QUIC's median share of bulk goodput stayed close to 52–53%. This separates the benefit to short transfers from who gets the bandwidth.

**5. Let the class choose a priority.** The demo implements a post-campaign adaptation of [McClure et al., course paper 2, §4.2, Eq. 1](https://drops.dagstuhl.de/storage/01oasics/oasics-vol139-nines2026/html/OASIcs.NINeS.2026.12/OASIcs.NINeS.2026.12.html#S4.SS2). They trained congestion controllers with different signals, using normalized per-flow throughput and mean packet delay. Here the alternatives are queues. Each run gets a score using combined bulk goodput G in Mbit/s and short p95 L in ms for one transport.

`score = wG × log₂(G / 10) − wL × log₂(L / 1000)`

The paper supplies the formula and five weight pairs. The two fixed divisors shift all scores equally within a setting. Rank queues by their median run score. For TCP, equal weights select FQ-CoDel (wins all five blocks), twice the weight on bulk selects CoDel (four), and the extreme 100× bulk preference selects drop-tail (five). For QUIC at 2× bulk, FQ-CoDel wins by median but only wins two blocks. Omitting one block changes the winner in two of five checks. Treat this as a sensitivity analysis. The experiment did not train a controller or measure in-network telemetry.

## What to fix before defending the results

The [design](../PHASE2_QUIC.md) makes unusually useful controls available. Keep the same-transport bulk pairs, separate delay router, disabled segmentation offloads, last-byte timing and randomized blocks. Move pacing and NewReno to backup slides. Five hypotheses and seven summary findings in the [current report](../PHASE2_RESULTS.md) compete for attention.

1. **Narrow the handshake claim.** The [milestone table](../PHASE2_RESULTS.md#short-download-completion-time-rq-a) subtracts pooled medians. Compute each request's duration first. With one TCP bulk flow under drop-tail, the median run p95 of `elapsed_ms − secure_ms` was **906 ms for TCP vs 664 ms for QUIC**. The remaining tail differed in all five blocks. Setup matters, but the data cannot assign the entire gap to it. A matched warm-connection comparison would test that explanation. [Langley et al., Fig. 7](https://web.mit.edu/6.829/www/currentsemester/papers/quic.pdf#page=7) includes extensive 0-RTT use. This lab used fresh connections.
2. **Separate recovery counters.** [The analyzer](../../phase2/analyze.py#L58-L62) combines QUIC declared losses and probe timeouts (PTOs). Each of the six late QUIC downloads at 350 ms had one server PTO and zero declared losses. [RFC 9002 §6.2](https://www.rfc-editor.org/rfc/rfc9002.html#section-6.2) explains why PTO expiry alone cannot establish loss. The [client counter](../../phase2/client.py#L122-L133) spans the download, so it cannot identify handshake losses on its own. Preserve Phase 1 loss recovery as a hypothesis given the changes in host, RTT and offloads.
3. **Separate queue observations from explanations.** [Sampled backlog divided by link rate](../../phase2/analyze.py#L74-L94) estimates aggregate drain time. A flow's wait under FQ-CoDel can differ. The `drop_overlimit` counter never increased across 10–60 s in the five mixed FQ-CoDel runs or the eight corresponding ECN study runs. Warm-up overflow can affect whole-transfer counts. A single crossing of the 5 ms target is insufficient to identify a CoDel drop. [Linux CoDel checks persistence and backlog](https://github.com/torvalds/linux/blob/v6.8/include/net/codel_impl.h#L109-L133).
4. **For future runs, reduce the risk of bias.** [TCP always goes first](../../phase2/client.py#L206-L230), and the client spacing is exactly twice the router sampling interval. Balance start order and retain actual timestamps. [Acceptance](../../phase2/analyze.py#L174-L193) currently requires a drop or mark under load. Validate the installed queue, rate, client IDs, bulk coverage and socket health independently. Keep zero drops or marks as a possible successful outcome.
5. **Pin the ablation variants.** The [two documented planning commands](../PHASE2_QUIC.md#how-to-run) now produce 33 attempts because [the default includes every variant](../../phase2/campaign.py#L188-L200). In a fresh directory, add `--variants ",quic_nopace,tcp_fqpace" --seed 2027` to the first ablation command. Keep the separate `both_reno` command with seed 2028. I checked that this recreates the [archived 21 scenarios in order](../../results/phase2-20261220-ablation/plan.json), excluding random run IDs. Planning appends to existing plans.

## The replacement experiment I would run

**Can making three replies wait help all four finish sooner?** Imagine a map that needs four tiles before the user can see the full intersection. The last tile sets the wait. [Hosseini et al., course paper 6](https://doi.org/10.1145/3727126) found that application burst patterns affect which mitigations work. Their [datacenter study](https://mohammad-hosseini.com/research/microbursts/) concerns sub-millisecond bursts. One 1,500-byte packet takes 1.2 ms on this link. Adapt the application-level idea at lab scale. The staggered response is our proposed intervention.

Use two TCP and two QUIC requests in each two-second cycle, repeated 25 times starting at 10 s. Keep the mixed bulk pair, object size, fresh connections and ECN-off profile fixed. Every condition requests 6.25 MiB over 50 s, about 1.049 Mbit/s of short object payload.

| Condition | Client schedule per cycle | Server action |
| --- | --- | --- |
| A · Regular | 0, 500, 1000, 1500 ms | Reply immediately |
| B · Burst | All four start together | Reply immediately |
| C · Stagger | Same starts as B | Wait 0, 50, 100 or 150 ms after each GET before replying |

A 64 KiB object takes at least 52.4 ms to serialize at line rate, motivating the 50 ms step. Rotate the slots across transports. Use a shared schedule in [the client](../../phase2/client.py#L175-L231), and asynchronous timers in [both server handlers](../../phase2/server.py). Log group, slot, planned and actual starts, GET arrival, first write and last byte. Different handshake times can separate requests before the intervention. Check actual spacing with timestamps, since 250 ms router samples cannot resolve it.

**Compare B with C.** Measure time from the common scheduled start to the last of four completions, including intentional waiting. Count incomplete groups and score them at 10 s. Compare the median of 25 groups per run, then plot paired C minus B differences by block. Use A to compare individual p95s because its starts span 1.5 s. Report bulk goodput alongside. Staggering may avoid costly recovery under drop-tail, while FQ-CoDel may already isolate flows enough that waiting only adds delay. Either outcome answers the question.

A small version uses B and C under drop-tail and FQ-CoDel in five randomized blocks (20 runs). Adding A and CoDel gives 45 runs. The [Phase 2 table](../PHASE2_QUIC.md#phase-2-decisions) still lists proposals. Confirm P1 with Kasra, P2 with Nima, P3 with Sara, and P4/P5 with Amirreza before changing the campaign.

**Lower-effort alternative.** Test where FQ-CoDel's priority for sparse traffic stops helping. The archive has 0/500 TCP downloads with retransmissions alongside one bulk flow, versus 148/150 with two TCP, 150/150 with two QUIC and 250/250 with a mixed pair. [Høiland-Jørgensen's sparse-flow analysis](https://doi.org/10.1109/LCOMM.2018.2871457) motivates varying the number of backlogged flows. Compare one and two TCP bulk flows while cycling balanced 32, 64 and 96 KiB requests under FQ-CoDel. Plot retransmission fraction against size, with a line for each load. This tests where the pattern changes. Packet traces would be needed to identify the drop mechanism.

## How to verify and divide the reading

Run `python3 docs/phase2-review/review.py` from the repository root with Python 3.10+ and no extra packages. The [script](review.py) checks raw logs against the recorded run summaries and the demo. It reads the [main](../../results/phase2-20261220/runs.csv), [ablation](../../results/phase2-20261220-ablation/runs.csv) and ECN archives. It starts no network processes.

Of 105 attempts, 103 were accepted (66 + 21 + 16). Two main attempts started late and were replaced. All 10,300 accepted short transfers completed with matched sender records. One bulk sender record is missing for `r1-pfifo-tcp+quic-b2e925/bulk1-quic`. Its client bins support goodput, while its sender loss rate is unavailable.

The [course rule in the README](../../README.md#references-to-start-with) asks **each student** to study a project paper per phase and connect it to a decision or interpretation. A workable split is Hosseini for workload timing, Høiland-Jørgensen for queue isolation, Langley for short-transfer timing, and [Kakhki et al., Fig. 5](https://conferences.sigcomm.org/imc/2017/papers/imc17-final39.pdf#page=8) for bulk sharing. Their congestion-window traces illustrate what evidence would help explain the observed 59% QUIC share under drop-tail.
