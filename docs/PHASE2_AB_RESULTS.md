# Can the queue keep parallel downloads fair?

**Advanced Computer Networks · Phase 2 · Two-client follow-up · 23 December 2026**

**For fair sharing on this link, keep A’s eight HTTP/3 downloads on one QUIC connection.** Moving them to eight connections made B slower in all 15 matched file comparisons. Even with FQ-CoDel, A saved **1.50 seconds** while B waited **12.93 seconds longer**. Under drop-tail, both clients took longer.

[Open the offline comparison and replay](../output/phase2-ab-queues.html) · [Read the illustrated report](../output/pdf/phase2-ab-queues.pdf) · [Get the graphs and tables](../output/phase2-ab-materials.zip) · [Inspect the measurements](../results/phase2-ab-20261223/main/) · [Reproduce the study](../phase2/parallel/README.md#two-clients-across-three-queue-policies)

## Two clients share one 10 Mbit/s link

A makes eight HTTP/3 requests. With one QUIC connection all eight streams share its congestion controller. With eight connections, each stream has its own connection and UDP port. B keeps a single HTTP/1.1 connection over TCP and TLS 1.3. We ran all three queues again with only A and B. We excluded all measurements from the [earlier study](PHASE2_PARALLEL_RESULTS.md).

**How to read the tables.** A block is one round of all 39 settings. We ran five rounds. In the first two experiments, arrows compare the medians for one and eight connections. For a change we subtract within each block, then find the median of those five differences. This can differ from subtracting two medians. Parentheses give the smallest and largest paired changes. Rates, totals and shares are summarized separately.

## 1. Who gets the bandwidth while both keep downloading?

Both clients requested data continuously for 70 seconds. We counted useful body bytes in the 50-second window starting at second 10 and ending just before second 60. Each client’s rate in Mbit/s is bytes received × 8 / 50,000,000. A’s share is A / (A + B).

| Queue | A share, % | A, Mbit/s | B, Mbit/s | B change, Mbit/s |
| --- | ---: | ---: | ---: | ---: |
| Drop-tail | 62.9 → 92.3 | 5.92 → 8.49 | 3.18 → 0.71 | -2.47 (-2.92 to -2.08) |
| CoDel | 50.4 → 91.4 | 4.47 → 8.46 | 4.65 → 0.79 | -3.86 (-4.26 to -2.60) |
| FQ-CoDel | 49.4 → 88.8 | 4.57 → 8.23 | 4.68 → 1.04 | -3.65 (-3.70 to -3.53) |

B’s rate fell in all 15 paired comparisons. With A on a single QUIC connection, CoDel and FQ-CoDel both kept the median split close to half. With eight connections, A’s median share ranged from 88.8% to 92.3% across the policies.

### Two ways to measure fairness

Jain’s index equals `(sum of rates)² / (number of rates × sum of squared rates)`. A value of 1 means equal rates. We calculated it over the two clients’ totals and again over the set of connections, grouping streams on the same connection. Eight equally served connections for A and one for B would give A 8/9 of the useful bytes, or 88.9%.

| Queue | User fairness at 1 | User fairness at 8 | Connection fairness at 8 | B change with 8 streams on 1 connection, Mbit/s |
| --- | ---: | ---: | ---: | ---: |
| Drop-tail | 0.938 | 0.583 | 0.986 | -0.46 (-1.10 to -0.03) |
| CoDel | 0.998 | 0.593 | 0.992 | +0.28 (-0.82 to +0.84) |
| FQ-CoDel | 1.000 | 0.624 | 1.000 | -0.02 (-0.12 to +0.02) |

Under FQ-CoDel, moving from one to eight streams on one connection changed A’s share by a median **+0.11 percentage points**. Moving the eight streams onto eight connections raised A’s share by **39.47 points**. With nine connections including B’s, fairness across connections rounded to 1.000 while fairness across clients fell to 0.624.

The last column compares one HTTP/3 stream with eight on a **single** QUIC connection. A stream ID identifies a stream within its connection. A QUIC connection can use multiple connection IDs during its lifetime. Each independent connection here uses a separate UDP port. [RFC 9000 on streams](https://www.rfc-editor.org/rfc/rfc9000.html#section-2) and [connection IDs](https://www.rfc-editor.org/rfc/rfc9000.html#section-5.1) explain the distinction.

## 2. How much time does each client spend waiting?

A downloaded eight numbered 4 MiB parts, 32 MiB in total. B downloaded 2 MiB. Both clients finished their handshakes before the common start. Each timer stopped when that client received its last byte. The sum adds the clients’ two waits. The time to finish both downloads is the longer wait.

| Queue | A finish, s | B finish, s | A change, s | B change, s | Sum change, s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Drop-tail | 30.49 → 30.98 | 4.00 → 22.90 | +0.44 (+0.23 to +0.49) | +18.90 (+16.95 to +25.67) | +19.36 |
| CoDel | 32.48 → 31.12 | 3.67 → 22.51 | -1.40 (-1.52 to -0.44) | +18.66 (+16.62 to +20.57) | +17.41 |
| FQ-CoDel | 32.50 → 31.00 | 3.61 → 16.58 | -1.50 (-1.65 to -0.10) | +12.93 (+12.64 to +13.01) | +11.40 |

**The combined wait grew in every one of the 15 comparisons.** With drop-tail, A took longer in all five blocks. With CoDel and FQ-CoDel, A saved time in every block, yet B’s extra wait was larger than A’s saving each time. With FQ-CoDel, B’s median paired time ratio was 4.55. A file that took B about 3.6 seconds with one connection for A took about 16.6 seconds with eight.

The two files contain 34 MiB in total. Sending those useful bytes alone takes at least 28.52 seconds at 10 Mbit/s. Once B finishes, A can use the remaining capacity. This helps explain why A’s larger share during competition can have a small effect on its final time.

## 3. What happened at two and four connections?

In this table A starts eight requests in every QUIC trial. The TCP comparison uses one active request per connection, so both counts change. The two rate columns identify A’s protocol. B always uses one TCP connection. The file test uses QUIC for A throughout.

| Queue | A connections | QUIC A / B, Mbit/s | TCP A / B, Mbit/s | A file, s | B file, s | Sum, s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Drop-tail | 1 | 5.92 / 3.18 | 4.90 / 4.65 | 30.49 | 4.00 | 34.73 |
| Drop-tail | 2 | 7.43 / 1.93 | 5.93 / 3.61 | 30.69 | 5.85 | 36.54 |
| Drop-tail | 4 | 7.97 / 1.26 | 7.55 / 1.76 | 30.96 | 11.47 | 42.43 |
| Drop-tail | 8 | 8.49 / 0.71 | 8.34 / 1.21 | 30.98 | 22.90 | 53.90 |
| CoDel | 1 | 4.47 / 4.65 | 4.57 / 4.95 | 32.48 | 3.67 | 36.22 |
| CoDel | 2 | 6.44 / 2.84 | 6.60 / 2.91 | 31.04 | 5.90 | 36.90 |
| CoDel | 4 | 7.73 / 1.55 | 7.64 / 1.79 | 31.42 | 10.80 | 42.26 |
| CoDel | 8 | 8.46 / 0.79 | 8.46 / 1.07 | 31.12 | 22.51 | 53.63 |
| FQ-CoDel | 1 | 4.57 / 4.68 | 4.78 / 4.74 | 32.50 | 3.61 | 36.11 |
| FQ-CoDel | 2 | 6.17 / 3.11 | 6.36 / 3.18 | 30.92 | 5.46 | 36.37 |
| FQ-CoDel | 4 | 7.36 / 1.90 | 7.63 / 1.91 | 31.07 | 8.89 | 39.93 |
| FQ-CoDel | 8 | 8.23 / 1.04 | 8.48 / 1.06 | 31.00 | 16.58 | 47.54 |

**One versus two connections.** Under FQ-CoDel, moving from one to two connections saved A 1.57 seconds while B waited another 1.81 seconds. One connection best protected B. Two gave A its shortest median file time under this policy.

**Two versus eight connections.** Under FQ-CoDel, A finished 0.13 seconds later and B waited another 11.09 seconds when A moved from two to eight. All five pairs went in that direction. A’s median paired wait also increased by 0.26 seconds under drop-tail and 0.10 seconds under CoDel.

**TCP also showed the imbalance.** With eight TCP connections for A and one for B, A’s median share was 87.3% under drop-tail, 88.8% under CoDel and 88.9% under FQ-CoDel. B’s rate fell in every comparison with the single TCP connection baseline.

## 4. Change only the queue

Drop-tail accepts packets until the queue fills. [CoDel](https://www.rfc-editor.org/rfc/rfc8289.html#section-3) reacts to sustained time in the queue. [FQ-CoDel](https://www.rfc-editor.org/rfc/rfc8290.html#section-3) groups packets by flow and applies CoDel within queues. Its default classifier uses addresses, ports and protocol. Different flows can hash to the same queue.

With A on **eight QUIC connections**, we held the workload and block fixed and subtracted the first queue from the second. Positive changes in rate mean more useful data per second. Positive changes in time mean a longer wait.

| Policy change | B rate, Mbit/s | A file, s | B file, s | User fairness |
| --- | ---: | ---: | ---: | ---: |
| Drop-tail → CoDel | +0.07 (+0.03 to +0.12) | +0.18 (+0.09 to +0.75) | -0.39 (-9.85 to +3.20) | +0.008 |
| Drop-tail → FQ-CoDel | +0.30 (+0.28 to +0.36) | +0.09 (-0.05 to +1.13) | -6.33 (-13.53 to -4.48) | +0.039 |
| CoDel → FQ-CoDel | +0.25 (+0.18 to +0.30) | -0.09 (-0.26 to +0.38) | -5.93 (-7.68 to -3.68) | +0.032 |

### Router counters during continuous QUIC downloads

| Queue | A connections | Useful Mbit/s | Sent Mbit/s | Link use | Dropped packets | Drops/s | Drain, ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Drop-tail | 1 | 9.42 | 9.99 | 99.9% | 82 | 1.65 | 91.5 |
| Drop-tail | 8 | 9.23 | 9.99 | 99.9% | 1597 | 32.10 | 68.7 |
| CoDel | 1 | 9.29 | 9.86 | 98.6% | 172 | 3.46 | 6.6 |
| CoDel | 8 | 9.24 | 10.00 | 100.0% | 2609 | 52.44 | 16.5 |
| FQ-CoDel | 1 | 9.26 | 9.86 | 98.6% | 182 | 3.66 | 4.9 |
| FQ-CoDel | 8 | 9.27 | 10.00 | 100.0% | 1732 | 34.81 | 15.6 |

The router counts headers and retransmissions. Link use divides that rate by 10 Mbit/s. Small sampling differences can produce values just above 100%. Drops and sent rates use the first and last router samples within the measurement window. Drain time divides each run’s median sampled backlog in bits by 10 Mbit/s. It estimates the time to empty the queue, which can differ from the delay of an individual packet.

With A on eight connections, FQ-CoDel gave B a higher steady rate and a shorter wait than drop-tail in all five blocks. Switching from drop-tail to CoDel reduced the backlog, but the file result for B went in both directions. The number of drops alone cannot tell us how evenly the users shared the link.

### Could one unusual run explain the result?

We kept all valid runs, including two drop-tail trials with A’s eight streams on one connection where the link ran at 73.8% and 68.6% of capacity. Both clients slowed during parts of those transfers. The cause is uncertain. We repeated the one-to-eight analysis five times, leaving out a different block each time and taking the median of the other four paired changes. B’s rate fell and the combined wait rose in every check.

| Queue | B rate change, Mbit/s | A time change, s | B time change, s | Sum change, s |
| --- | ---: | ---: | ---: | ---: |
| Drop-tail | -2.61 to -2.39 | +0.43 to +0.45 | +18.63 to +19.11 | +18.97 to +19.56 |
| CoDel | -3.93 to -3.73 | -1.40 to -1.32 | +17.76 to +19.51 | +16.44 to +18.18 |
| FQ-CoDel | -3.66 to -3.65 | -1.52 to -1.49 | +12.87 to +12.97 | +11.37 to +11.45 |

These ranges show sensitivity to leaving out a block. They are descriptive and do not estimate population confidence intervals.

## One-minute demonstration

1. Select **Replay** in the [offline comparison](../output/phase2-ab-queues.html). Choose **FQ-CoDel**, **8 connections** and **Block 1**. Ask how much time A can save on a 32 MiB file.
2. Select **Jump to B’s first finish**. On the left, B is done at 3.61 seconds. At the same instant in the other trial, the latest complete 100 ms interval shows 0.42 MiB out of 2 MiB, about **21%**. That fraction ranged from 20% to 22% across all five FQ-CoDel pairs.
3. Select **Finish both runs**. Compare B’s 3.61 and 16.42 seconds with A’s 32.40 and 30.93 seconds. Switch the comparison to **2 connections** to see how quickly the benefit levels off for A.
4. Open **Bandwidth split**. Switch A between one and eight connections. Ask why nine connections can receive almost equal rates while the two clients do not.

## Method, evidence and limits

- The [protocol](../results/phase2-ab-20261223/protocol.md) specifies five blocks. Each block contains nine continuous layouts and four file layouts. We randomized the layout order and ran the three queue policies consecutively in random order for each layout. The [frozen plan](../results/phase2-ab-20261223/main/plan.json) includes the seed, software versions and source hashes.
- The [checks](../results/phase2-ab-20261223/main/checks.csv) accepted **195 of 195 main attempts** covering 135 continuous runs and 60 file races. Three short pilot runs were kept separate. The latest request launch was 49.7 ms after release, within the 100 ms limit. The largest gap between in-window router samples was 1.767 s.
- We recalculated body rates, completion times, both fairness indices and router counters from the raw records. The six CSVs and offline replay produced from the same raw logs on Linux and macOS matched [byte for byte](../results/phase2-ab-20261223/linux-output.sha256).
- Each run used a fresh 100-packet queue on a Linux 10 Mbit/s bottleneck, ECN off, CUBIC, and 20 ms of added delay each way. The [idle ping](../results/phase2-ab-20261223/preflight.txt) averaged 47.6 ms. A and B are separate client processes on one IP address. This tests competition between connections. Host-based fairness would need a different topology.
- Five blocks describe repeatability in one lab. The results can change with other delays, bottleneck speeds, congestion controllers, flow hashing or implementations. Linux TCP and aioquic differ in more than transport protocol. The TCP comparison uses HTTP/1.1. We did not test HTTP/2 multiplexing.
- [Manzoor et al., *Is There a Case for Parallel Connections with Modern Web Protocols?*, IFIP Networking 2018, Figure 7](https://dl.ifip.org/db/conf/networking/networking2018/8B3-1570422313.pdf#page=9) used simultaneous downloads to study competing connections. We adapted that idea to the project’s Linux router, held the eight HTTP/3 requests fixed and measured the effect of queue policy on both clients.

[Run measurements](../results/phase2-ab-20261223/main/runs.csv) · [Medians and ranges](../results/phase2-ab-20261223/main/cells.csv) · [Connection changes](../results/phase2-ab-20261223/main/paired.csv) · [Two versus eight](../results/phase2-ab-20261223/main/two_vs_eight.csv) · [Queue changes](../results/phase2-ab-20261223/main/queue_pairs.csv)
