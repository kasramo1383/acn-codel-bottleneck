# Phase 2 results: TCP and QUIC at an AQM bottleneck

Design, papers, hypotheses, and method: [PHASE2_QUIC.md](PHASE2_QUIC.md). Data:
[`results/phase2-20261220/`](../results/phase2-20261220/) (main campaign),
[`results/phase2-20261220-ablation/`](../results/phase2-20261220-ablation/) (mechanism ablation), and
[`results/phase2-20261220-ecn/`](../results/phase2-20261220-ecn/) (CoDel with ECN).
All numbers below come from `runs.csv` / `cells.csv` produced by `python3 -m phase2.analyze`.

## Summary

At a 10 Mbit/s bottleneck with a ~47 ms base RTT:

1. **AQM helps QUIC as much as it helps TCP.** CoDel and FQ-CoDel cut the short-download p95 by 1.9–4.6x
   for both transports (one TCP bulk flow: TCP 1194 → 271 ms, QUIC 818 → 226 ms). The cause is the same
   as in Phase 1: the standing queue the bulk flow builds, about 75–95 ms under drop-tail and 0–10 ms
   under AQM.
2. **QUIC's short downloads are faster, and only because of the handshake.** QUIC's per-run p95 is lower
   than TCP's in 59 of 66 runs, including all 24 drop-tail runs (21 loaded, 3 idle-path; median gap 149 ms). Body transfer time is
   the same for both transports. The whole difference is the one RTT that QUIC's combined handshake saves,
   and that RTT is worth more when a standing queue inflates it, as Langley et al. predict.
3. **QUIC takes a modestly larger share than TCP at drop-tail, and the imbalance is smaller under AQM.**
   QUIC gets a median 0.59 of the bulk goodput and more than half in every run, the direction Kakhki et
   al. reported but much weaker than their 2x. The size is uncertain: single runs of two identical TCP
   flows were split as unevenly as 0.41/0.59. Under CoDel and FQ-CoDel the median share is 0.52. That AQM
   can improve sharing is known for TCP ([Rüth et al. (TMA 2019)](https://www.comsys.rwth-aachen.de/fileadmin/papers/2019/2019-rueth-ccfness.pdf), [Kunze et al. (IEEE TNSM)](https://www.comsys.rwth-aachen.de/fileadmin/papers/2019/2019-kunze-ccwild-tnsm.pdf)); we observe
   it for one QUIC stack against Linux TCP.
4. **We found no evidence that pacing is the cause.** Turning QUIC's pacing off, or pacing TCP with `fq`,
   did not lower QUIC's drop-tail share (0.59–0.60, against 0.56 for that ablation's baseline). With 3
   runs per cell the ablation can miss small effects, and its NewReno variant (0.54, range 0.52–0.63) is
   inconclusive. The cause is unexplained.
5. **AQM costs throughput at a realistic RTT.** With one bulk flow, CoDel and FQ-CoDel leave the link
   only 83–86 % utilized, against 99.9 % with drop-tail. Phase 1 could not see this at a 0.1 ms RTT.
6. **The Phase 1 open question is answered.** The slowest 5 % of short downloads had a packet loss in
   94–100 % of cases. Handshake losses were rare. The tail is loss recovery on top of the queue, not SYN
   timeouts.
7. **ECN helps TCP's tail but does not shift the share.** With ECN-marking CoDel, TCP gets marks while
   QUIC, which sends non-ECN-capable packets, still gets drops. TCP's bulk loss rate falls from 0.47 % to
   0.01 %, but the QUIC share stays at 0.53 (0.54 without ECN): TCP treats a mark exactly like a loss for
   its window. What ECN removes is retransmission delay: TCP short downloads almost stop losing packets.
   Under FQ-CoDel their p95 falls from 327 to 304 ms, with no overlap between runs. Under CoDel the median
   p95 falls from 353 to 312 ms, but the ranges overlap slightly (4 runs per cell).

## What was run

- **When and where.** 2026-12-20, Ubuntu 24.04 (kernel 6.8.0-155) in a QEMU/HVF VM with 4 vCPUs,
  aioquic 1.10.0, Python 3.12. Phase 1 namespaces; profile from [PHASE2_QUIC.md](PHASE2_QUIC.md#testbed).
- **Main campaign.** 68 attempts, 66 accepted. The 2 rejected attempts each had one short request start
  more than 100 ms late (120 and 126 ms). Both were replaced with linked fresh attempts (`plan.json`:
  `replaced_by` / `replaces`), as in Phase 1.
- **Ablation.** 21 attempts, all accepted. Bulk was 1 TCP + 1 QUIC; variants were baseline, QUIC
  unpaced, and TCP paced, at drop-tail and CoDel, plus NewReno on both transports at drop-tail; 3
  repetitions each.
- **ECN experiment.** 16 attempts, all accepted. CoDel and FQ-CoDel, each with `noecn` (drops) and
  `ecn` (marks) leaves, bulk 1 TCP + 1 QUIC, 4 repetitions. In the `ecn` runs both TCP endpoints set
  `tcp_ecn=1`.
- **Health of all 103 accepted runs.**
  - No short-download failures or timeouts in any of the 10,300 short downloads.
  - No UDP socket-buffer errors.
  - Maximum start lateness 34 ms.
  - Every bulk-loaded run's bottleneck leaf was dropping packets in the window.
  - The QUIC server used at most 21 CPU-seconds per 74 s run (29 % of one core), so it never limited the
    sender.
- **Rule change.** The acceptance rule was corrected during analysis. The first draft carried over
  Phase 1's "link TX ≥ 9 Mbit/s" check. That check rejected every single-bulk AQM run, whose
  underutilization is a result (finding 5), not a faulty run. The bottleneck is now verified by active
  leaf drops, and utilization is reported. The rule is the same for every policy.
- **One stalled run.** `r5-fq_codel-tcp` took 21 minutes of wall time, probably because the host slept.
  Its 0.25 s router samples have no gap over the 74 s measurement and its values are typical, so it is
  kept.

## Short-download completion time (RQ a)

p95 in ms, median of per-run values (min–max). Queue = median bottleneck queue delay, 10–60 s.
Util. = bottleneck TX / 10 Mbit/s. Idle path: TCP 247 (246–264), QUIC 210 (202–218).

| Queue | Bulk | Runs | TCP p95 | QUIC p95 | Queue (ms) | Util. |
| --- | --- | --- | --- | --- | --- | --- |
| drop-tail | 1 TCP | 5 | 1194 (1125–1510) | 818 (758–1315) | 87.7 | 0.999 |
| CoDel | 1 TCP | 5 | 271 (267–299) | 226 (224–247) | 1.2 | 0.855 |
| FQ-CoDel | 1 TCP | 5 | 261 (260–264) | 220 (218–226) | 0.6 | 0.854 |
| drop-tail | 1 QUIC | 5 | 868 (843–905) | 700 (640–772) | 75.1 | 0.999 |
| CoDel | 1 QUIC | 5 | 285 (282–289) | 237 (228–259) | 0.0 | 0.828 |
| FQ-CoDel | 1 QUIC | 5 | 260 (259–261) | 220 (216–223) | 0.0 | 0.831 |
| drop-tail | TCP + QUIC | 5 | 905 (882–1089) | 794 (746–872) | 77.3 | 0.999 |
| CoDel | TCP + QUIC | 5 | 363 (354–393) | 358 (308–462) | 7.4 | 0.962 |
| FQ-CoDel | TCP + QUIC | 5 | 328 (326–329) | 308 (306–318) | 2.4 | 0.907 |
| drop-tail | 2 TCP | 3 | 1224 (1209–1227) | 874 (792–876) | 93.3 | 1.000 |
| CoDel | 2 TCP | 3 | 352 (346–357) | 311 (310–361) | 6.1 | 0.967 |
| FQ-CoDel | 2 TCP | 3 | 329 (328–336) | 311 (310–503) | 2.4 | 0.880 |
| drop-tail | 2 QUIC | 3 | 780 (778–796) | 716 (638–716) | 63.7 | 0.999 |
| CoDel | 2 QUIC | 3 | 356 (352–429) | 377 (322–458) | 9.9 | 0.952 |
| FQ-CoDel | 2 QUIC | 3 | 329 (329–334) | 306 (304–514) | 2.1 | 0.905 |

![Short-download p95 by cell](../results/phase2-20261220/plots/p95-by-cell.svg)

**H2 (AQM carries over): supported.** Ranges never overlap between drop-tail and either AQM, for either
transport and any bulk mix. The improvement factor is similar for both transports: 2.2–4.6x for TCP and
1.9–3.7x for QUIC. QUIC's factor is a little smaller because its drop-tail baseline is already lower. Short
downloads sample the queue the bulk flow builds, and that queue does not depend on which transport the
short download uses.

**H1 (handshake): supported.** The TCP and QUIC short downloads in a run alternate every 0.5 s, so they
see the same queue. Per run, QUIC's p95 is lower in 24/24 drop-tail runs (median gap 149 ms), 16/21 CoDel
runs (41 ms), and 19/21 FQ-CoDel runs (24 ms). The median milestones show where the gap comes from. The
first table pools all bulk-loaded runs; the figure uses the TCP + QUIC bulk cell.

| Path | TCP: secure / headers / done | QUIC: secure / headers / done | Body (TCP / QUIC) |
| --- | --- | --- | --- |
| idle | 95 / 140 / 243 | 56 / 101 / 198 | 103 / 98 |
| drop-tail | 220 / 328 / 612 | 136 / 245 / 541 | 284 / 296 |
| CoDel | 89 / 133 / 277 | 52 / 96 / 233 | 143 / 137 |
| FQ-CoDel | 87 / 129 / 322 | 51 / 94 / 291 | 193 / 197 |

The body times match within about 12 ms everywhere. The difference is the secure-connection milestone:
TCP + TLS 1.3 needs 2 RTTs (TCP handshake, then TLS) and QUIC needs 1. The gap is 39 ms on the idle
path and 84 ms under drop-tail, where the standing queue inflates each round trip. This is Langley et
al.'s Fig. 7 argument ("TCP/TLS trends upwards linearly [with RTT], while QUIC stays almost flat")
reproduced with the RTT increase coming from queueing. It also matches Kakhki et al.'s finding that
QUIC's small-object gain comes from connection establishment. An AQM reduces the gap because it removes
the queueing that inflated the RTT.

![Completion-time breakdown](../results/phase2-20261220/plots/completion-breakdown.svg)
![Short-download CDF, TCP + QUIC bulk](../results/phase2-20261220/plots/short-cdf-mixed.svg)

**H4 (isolation): supported with one bulk flow, not with two.**
- With one bulk flow, FQ-CoDel short downloads finish within 14 ms (TCP) and 10 ms (QUIC) of their idle
  p95.
- With two bulk flows they are about 80–100 ms slower. A short download is a third flow and receives about
  a third of the link (~3.3 Mbit/s) once it leaves FQ-CoDel's new-flow priority. 64 KiB then takes about
  160 ms instead of about 52 ms.
- CoDel does not isolate flows. With one bulk flow it still comes close to FQ-CoDel (271 vs 261 ms),
  because CoDel leaves spare capacity (utilization 0.83–0.86).

**What makes the tail.** For each short download we know whether any packet was retransmitted: the
client's SYN retransmissions and the server's TCP_INFO for TCP; aioquic's loss and PTO counters on both
ends for QUIC.

| Queue | Transport | Requests with loss | p95 with loss | p95 without | Slowest 5 % with loss | Handshake losses |
| --- | --- | --- | --- | --- | --- | --- |
| drop-tail | TCP | 27 % | 1229 | 675 | 100 % | 4 of 1050 |
| drop-tail | QUIC | 27 % | 965 | 612 | 100 % | 11 of 1050 |
| CoDel | TCP | 20 % | 414 | 302 | 100 % | 0 of 1050 |
| CoDel | QUIC | 24 % | 436 | 263 | 94 % | 1 of 1050 |
| FQ-CoDel | TCP | 52 % | 329 | 261 | 100 % | 0 of 1050 |
| FQ-CoDel | QUIC | 52 % | 312 | 220 | 100 % | 1 of 1050 |

(Successful requests pooled over the accepted bulk-loaded runs, from `requests.csv`: `client_loss` or
`server_loss` set. "Handshake losses" counts `client_loss`: a TCP SYN retransmission, or a QUIC client
loss or PTO.)

Phase 1 hypothesized that its 2-second drop-tail tail came from short flows losing a packet and waiting
for a retransmission timeout. This answers that question for Phase 2's setting. Essentially every
request in the slowest 5 % had a loss, and handshake losses (SYN, QUIC Initial) are rare. The tail is
loss recovery stacked on a full queue: each recovery round trip costs base RTT plus about 80 ms of queue.

The 52 % for FQ-CoDel is an average of two very different cases:
- **One bulk flow:** no short download loses a packet (0 % in all 10 runs).
- **Two bulk flows:** essentially every short download loses one (96–100 % per run).

Even so, the loss is cheap: p95 with loss is 312–329 ms. Our reading, not verified with packet captures:
with two bulk flows, a short flow's slow-start burst sits in its own sub-queue, which drains at about a
third of the link. Its sojourn time crosses CoDel's 5 ms target, so the flow's own CoDel instance drops a
packet. Recovery is fast because the RTT is near the base RTT.

## Bottleneck sharing (RQ b)

Share of bulk goodput (10–60 s). For TCP + QUIC this is the QUIC share; for the controls it is flow 0's
share.

| Queue | TCP + QUIC: QUIC share | 2 TCP | 2 QUIC | Bulk loss rate, TCP / QUIC (%) in TCP + QUIC |
| --- | --- | --- | --- | --- |
| drop-tail | **0.59** (0.54–0.62) | 0.46 (0.41–0.49) | 0.50 (0.48–0.55) | 0.34 / 0.23 |
| CoDel | 0.52 (0.47–0.55) | 0.50 (0.50–0.51) | 0.52 (0.50–0.52) | 0.45 / 0.47 |
| FQ-CoDel | 0.52 (0.51–0.52) | 0.50 (0.50–0.50) | 0.50 (0.50–0.50) | 0.60 / 0.48 |

![Bulk share](../results/phase2-20261220/plots/bulk-share.svg)
![Bulk goodput over time](../results/phase2-20261220/plots/bulk-timeline.svg)

**H3 (fairness): partly supported.**
- At drop-tail, QUIC takes the larger share in all 5 runs (0.54–0.62), and in all 3 baseline runs of the
  ablation (0.54–0.59). Eight of eight supports the direction. Kakhki et al. measured about 0.67 (2x) with
  Google QUIC.
- The size is uncertain. The controls are not perfectly even either: the larger flow got 0.51–0.59 in the
  TCP-vs-TCP runs and 0.50–0.55 in the QUIC-vs-QUIC runs, so a single run at 0.59 is not unusual for
  identical flows. What differs is that the same transport wins every time.
- The TCP-vs-TCP control is also uneven at startup. Flow 0 got only 0.31 of the goodput in the first 10 s
  of all 3 runs. That is before the measurement window, but the flows may still be converging inside it.
- aioquic's CUBIC is a different implementation from Google's, so the size of the effect differs; the
  direction is the same.
- We predicted that CoDel, with its single queue, would not restore parity. The data do not support that
  prediction: both AQMs bring the median share to 0.52, with FQ-CoDel's runs spread only 0.51–0.52.
  Pooling the baseline runs of all three campaigns, the median is 0.57 at drop-tail (8 runs, 0.54–0.62)
  and 0.53 under CoDel (12 runs, 0.46–0.55), so the two ranges still overlap slightly.
- This fits earlier TCP work at almost the same setting (10 Mbit/s, 50 ms, drop-tail, CoDel, FQ-CoDel).
  [Rüth et al. (TMA 2019)](https://www.comsys.rwth-aachen.de/fileadmin/papers/2019/2019-rueth-ccfness.pdf) and [Kunze et al. (IEEE TNSM)](https://www.comsys.rwth-aachen.de/fileadmin/papers/2019/2019-kunze-ccwild-tnsm.pdf) found that
  CoDel mainly improves sharing between flows using the same congestion-control algorithm, and that
  FQ-CoDel also helps when the algorithms differ. Both of our bulk flows use CUBIC. Our addition is QUIC
  against TCP, for one QUIC implementation.
- A likely reason for CoDel: it keeps the queue short, so both flows see almost the same RTT and a
  similar drop rate (0.45 vs 0.47 %). At drop-tail the TCP flow loses more packets than the QUIC flow
  (0.34 vs 0.23 %).

## Why does QUIC get more at drop-tail? Ablation

The first explanation we tested was pacing. aioquic paces its packets at cwnd/RTT, while Linux CUBIC
without `fq` sends line-rate bursts, and at a full drop-tail queue bursts lose more. That would explain
TCP's higher loss rate. Two variants test it, and a third tests the congestion controllers. 3 runs per
cell; bulk TCP + QUIC.

| Queue | Variant | QUIC share | TCP loss % | QUIC loss % | Queue (ms) |
| --- | --- | --- | --- | --- | --- |
| drop-tail | baseline | 0.56 (0.54–0.59) | 0.30 | 0.20 | 77.0 |
| drop-tail | QUIC unpaced | 0.59 (0.57–0.60) | 0.28 | 0.34 | 76.7 |
| drop-tail | TCP paced (`fq` on server egress) | 0.60 (0.56–0.60) | 0.27 | 0.24 | 75.4 |
| drop-tail | both NewReno | 0.54 (0.52–0.63) | 0.47 | 0.14 | 82.9 |
| CoDel | baseline | 0.53 (0.49–0.54) | 0.49 | 0.45 | 5.9 |
| CoDel | QUIC unpaced | 0.52 (0.50–0.53) | 0.39 | 0.53 | 7.1 |
| CoDel | TCP paced | 0.52 (0.49–0.53) | 0.43 | 0.47 | 6.4 |

![Pacing ablation](../results/phase2-20261220-ablation/plots/pacing-ablation.svg)

- **No evidence for the pacing hypothesis.** Unpaced QUIC loses more packets than TCP (0.34 vs 0.28 %), yet
  its share does not fall (0.59). Pacing TCP lowers TCP's loss rate, yet QUIC's share does not fall
  either (0.60). In these runs the flow that loses more packets is not the one that gets less. The ranges
  overlap and there are only 3 runs per cell, so a small pacing effect cannot be excluded.
- **The congestion-controller test is inconclusive.** With NewReno on both sides the median share is 0.54,
  but the range (0.52–0.63) covers the baseline's (0.54–0.59). Under NewReno QUIC loses far fewer packets than
  TCP (0.14 vs 0.47 %), which suggests the two stacks react to the same drop-tail losses differently. Our
  candidates are loss detection (QUIC's packet-number and time thresholds against Linux RACK/SACK) and
  how often each stack enters recovery.
- **Unresolved.** Kakhki et al. settled the same question by tracing the congestion window over time
  (their Fig. 5). That is the natural next step: aioquic's qlog plus `ss -ti` sampling for TCP. We did not
  run it.

## CoDel with ECN: marks for TCP, drops for QUIC

**Question.** With ECN, CoDel marks packets instead of dropping them, but only packets that say they are
ECN-capable. Linux TCP negotiates ECN when `tcp_ecn=1`. aioquic does not: it parses ACK_ECN frames but
discards the counts, and its packets are Not-ECT (checked in the aioquic 1.10.0 source). Sander et al.
(IMC 2023) report that most deployed QUIC stacks are in the same position. So an ECN-enabled AQM gives TCP
gentle marks and QUIC real drops.

**H5 (written before the runs).** TCP keeps its packets while QUIC keeps losing them, so the share should
tilt toward TCP.

16 runs, bulk 1 TCP + 1 QUIC, 4 per cell. Drops and marks are counted at the leaf over 10–60 s.

| Queue | Signal | QUIC share | TCP / QUIC short p95 (ms) | TCP / QUIC short p99 (ms) | TCP / QUIC bulk loss % | Leaf drops / marks | Util. |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CoDel | drops | 0.54 (0.52–0.55) | 353 / 329 | 639 / 391 | 0.47 / 0.43 | 235 / 0 | 0.955 |
| CoDel | **ECN** | 0.53 (0.52–0.55) | **312** / 313 | **428** / 424 | **0.01** / 0.43 | 136 / 96 | 0.960 |
| FQ-CoDel | drops | 0.52 (0.52–0.53) | 327 / 303 | 328 / 308 | 0.60 / 0.48 | 308 / 0 | 0.912 |
| FQ-CoDel | **ECN** | 0.53 (0.52–0.53) | **304** / 302 | **309** / 305 | **0.13** / 0.52 | 176 / 134 | 0.911 |

p95/p99: medians of per-run values. Each run has 50 short downloads per transport, so p99 (nearest rank)
is the single slowest request of the run and is too noisy to compare here. The CoDel no-ECN cell reproduces the main campaign's TCP + QUIC
cell (QUIC share 0.52, TCP p95 363 ms there).

![CoDel and FQ-CoDel with ECN](../results/phase2-20261220-ecn/plots/ecn.svg)

**H5 not supported: we see no change in the share.**
- The mechanism is visible in the leaf counters. Without ECN, CoDel signals congestion 235 times in the
  window, all as drops. With ECN it signals 232 times: 96 marks, all on TCP packets (only ECN-capable
  packets can be marked), and 136 drops, almost all QUIC's. The TCP server retransmitted only 1–6
  segments per CoDel-ECN run. Under FQ-CoDel with ECN it retransmitted 25–39, because FQ-CoDel still
  drops from the largest flow when the 100-packet limit overflows.
- The AQM sends both flows the same amount of congestion signal either way; only the form changes.
- TCP's congestion control treats a CE mark like a loss (RFC 3168): it cuts its window once per RTT. Its
  throughput therefore follows the same signal rate, and the share does not move (0.53 vs 0.54; FQ-CoDel
  0.53 vs 0.52).
- The bulk TCP sender's retransmissions almost disappear (0.47 → 0.01 %). Goodput does not change,
  because it was never limited by retransmissions.

**ECN does help TCP short downloads.** The evidence is clear under FQ-CoDel and weaker under CoDel.
- Under CoDel almost no TCP short download lost a packet with ECN (0–2 % per run, against 27 % with
  drops). TCP's median p95 fell from 353 to 312 ms, but the ranges overlap slightly (349–439 ms with
  drops, 309–353 ms with ECN). The p99 values support no conclusion: 391–1763 ms with drops and
  363–1364 ms with ECN.
- The median did not move (291 ms either way). At the median QUIC is still ahead by its handshake RTT
  (254 ms).
- Under FQ-CoDel, where every short download lost a packet with two bulk flows, no TCP short download
  lost one with ECN. TCP's p95 fell from 327 (326–328) to 304 (304–305) ms and its median from 324 to
  300 ms, close to QUIC's 294 ms. The ranges do not overlap.
- So ECN removes almost all loss recovery from TCP short downloads, the delay identified in the Phase 1
  question above, and brings TCP's p95 to about QUIC's level. QUIC keeps its median advantage.
- QUIC short downloads get no benefit. They still lose packets (36 % under CoDel and essentially all
  under FQ-CoDel) because their packets are not ECN-capable.

**Interpretation.** In this setting ECN is a latency feature for the transport that supports it, not a
throughput or fairness lever. A non-ECN QUIC stack competing with ECN TCP loses nothing in bandwidth, but
gives up the latency benefit that TCP gains. This suggests that QUIC could gain from ECN support too, but we
did not test a QUIC stack that has it.

## AQM's throughput cost at a realistic RTT

With one bulk flow, CoDel and FQ-CoDel leave the link 83–86 % utilized. It is about 0.83 with a QUIC
bulk flow and 0.85 with a TCP bulk flow.

A rough calculation agrees. The path holds about 39 full-size packets (10 Mbit/s × 47 ms, the
bandwidth-delay product). CoDel holds the queue near its 5 ms target, about 4 packets. So when a CUBIC
flow loses a packet its window is about 43 packets, and the cut to 0.7x leaves about 30. That is below
the 39 the path needs, so the link runs partly idle until the window grows back.

- With two flows, the cuts happen at different times and utilization recovers: 0.95–0.97 under CoDel.
  It stays at 0.88–0.91 under FQ-CoDel, which gives each flow its own CoDel-controlled queue.
- Drop-tail keeps the link full (0.999) because its ~80 ms queue covers the cut. That queue is exactly
  what makes short downloads slow.
- This is the AQM trade-off discussed by Kuhn et al. (2017): CoDel's operating range depends on RTT and
  the number of flows.
- Phase 1 saw no throughput cost at a 0.124 ms RTT, where the bandwidth-delay product is a fraction of a
  packet.
- **Practical implication.** At this RTT and link rate, CoDel's 5 ms target is aggressive for a single
  flow. A larger target (for example 15–20 ms) might trade a little delay for utilization. We did not test
  this. ECN marking did not change utilization in our two-flow runs (0.960 against 0.955 under CoDel).

## Hypotheses: outcome

| Hypothesis | Outcome |
| --- | --- |
| H1 QUIC saves about 1 RTT; more under a standing queue | Supported: 39 ms gap on the idle path, 84 ms under drop-tail; body times equal |
| H2 AQM benefit carries over to QUIC | Supported: 1.9–4.6x p95 reduction for both transports, no overlapping ranges |
| H3 QUIC unfair at drop-tail; CoDel does not fix it; FQ-CoDel does | Partly: QUIC gets more than half in every drop-tail run (median 0.59), but the size is uncertain; *both* AQMs give 0.52 |
| H4 FQ-CoDel isolates short downloads | Supported with one bulk flow; with two, short downloads get a 1/3 share |
| H5 ECN-marking CoDel tilts the share toward TCP | Not supported: 0.53 with ECN vs 0.54 without (4 runs each); ECN removes most TCP retransmissions |

## Threats to validity

- **One QUIC implementation.** aioquic is a Python research-grade stack. Kakhki et al. showed that QUIC
  results move with implementation details. Our fairness numbers describe aioquic 1.10.0 CUBIC against
  Linux 6.8 CUBIC, not QUIC in general.
- **Emulated path.** A virtual machine with veth links. The idle RTT varies by about 2.4 ms (ping mdev)
  because of VM timer jitter. The base RTT is netem delay without jitter or reordering. Kakhki et al.
  show QUIC is sensitive to reordering, which this setup excludes.
- **Repetitions.** 5 runs per main cell, 4 per ECN cell, and 3 per control and ablation cell. Ranges are reported, but
  no significance tests were run. The ablation's spread (for example NewReno 0.52–0.63) limits what can
  be concluded from it.
- **Full handshakes only.** No 0-RTT and no TLS resumption on either side. With resumption, TCP + TLS
  1.3 still needs one extra RTT for the TCP handshake, while QUIC 0-RTT needs none. The handshake gap
  would likely grow.
- **Loss attribution.** Per-request loss comes from sender counters (TCP_INFO, aioquic recovery). These
  count declared losses, including any spurious retransmissions; we did not capture packets.
- **QUIC bulk loss counters.** The QUIC bulk loss rate is missing for 1 of 39 main runs with a QUIC bulk
  flow (a logging gap fixed during the campaign; traffic unchanged).
- **Mid-campaign logging fix.** The first five main runs ran before a logging-only change to the QUIC
  server, which now flushes connection counters at shutdown. The traffic code did not change.

## Suggested next steps

1. **ECN in QUIC.** aioquic parses ACK_ECN frames but discards the counts and never marks its packets
   ECN-capable. A QUIC stack with ECN (for example quiche or msquic) would show whether QUIC short
   downloads gain the same tail improvement TCP did.
2. **Congestion-window traces** for the drop-tail TCP + QUIC cell (aioquic qlog plus `ss -ti`), to close
   the open mechanism question in the same way as Kakhki et al. Fig. 5.
3. **A larger CoDel target** (15–20 ms) at this RTT, to measure the delay-for-utilization trade-off.

## Files

| Path | Content |
| --- | --- |
| `results/phase2-20261220/plan.json` | 68 planned attempts (seeded order), with replacement links |
| `…/runs.csv`, `…/cells.csv`, `…/requests.csv` | Per-run metrics and acceptance; per-cell median/min/max; one row per short download |
| `…/runs/<run_id>/` | `run.json` (settings, kernel counter deltas, final `tc -s`), `short.jsonl`, `bulk*.json`, `server-{tcp,quic}.jsonl`, `qdisc-samples.jsonl` |
| `…/plots/*.svg` | Figures above |
| `results/phase2-20261220-ablation/` | Same layout for the 21 ablation runs |
| `results/phase2-20261220-ecn/` | Same layout for the 16 ECN runs |

To reproduce, see [PHASE2_QUIC.md § How to run](PHASE2_QUIC.md#how-to-run). The TLS key generated per campaign
is not committed; `campaign.py` creates a new one.
