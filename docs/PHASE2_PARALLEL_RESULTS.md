# Who waits when a download goes parallel?

**Advanced Computer Networks · Phase 2 · 23 December 2026**

A fetched the same eight pieces of a 32 MiB file in two ways. Moving from one QUIC connection to eight saved A **1.51 seconds**. B, downloading just 2 MiB over TCP, waited **12.68 seconds longer**. Every one of the five matched races showed the same trade-off. When both users had continuous demand, A's share of their combined goodput rose from **52.1% to 89.5%**.

**Recommendation for this link.** Keep the eight HTTP/3 requests on one connection if the goal is to share capacity fairly and keep other clients responsive. If the class wants to explore a compromise, compare one with two. In the follow-up, two connections already delivered almost the same file time for A as eight, while B finished about 11 seconds sooner. Two still disadvantaged B compared with one.

[Replay the five measured races](../output/parallel-download-race.html) · [Class handout](../output/pdf/phase2-parallel-downloads.pdf) · [Reproduce the measurements](../phase2/parallel/README.md) · [Raw evidence](../results/phase2-parallel-20261223)

## A one-minute demonstration

1. Open **File race**. Ask the class to predict how much faster A will finish if it opens eight connections.
2. Select **First B finish**. In block 1, B has received all 2 MiB in 3.61 seconds on the left. On the right, the most recent 100 ms sample shows only 0.44 MiB. The progress indicator reads **21%** at this stop in all five pairs.
3. Select **Finish both** to reveal the individual times. Switch to **Sharing and latency** and compare the two Jain indices for the same nine connections.
4. Open **Short requests**. The same schedule of small downloads produces almost no overlap in one layout and continuous overlap in the other. That is how the extra connections affect a user who is only requesting small files.
5. In **1, 2, 4 or 8 connections**, compare two with eight. Ask which choice makes sense when both users' waiting times matter.

## What the router can see

An HTTP/3 request uses a stream within a QUIC connection. A stream ID identifies that stream inside the connection. A QUIC connection ID helps the endpoint identify a connection and can change over its lifetime. In this lab the eight streams on one connection shared a congestion controller and a UDP port. The eight independent connections used eight different UDP ports. [RFC 9308 §4.1](https://www.rfc-editor.org/rfc/rfc9308.html#section-4.1) and [RFC 9000 §5.1](https://www.rfc-editor.org/rfc/rfc9000.html#section-5.1) explain the distinction.

The default FQ-CoDel classifier hashes the two addresses, two ports and transport protocol into queues. It cannot see encrypted HTTP/3 stream IDs. If nine continuously active flows receive equal service and A owns eight of them, A would receive 8/9 of the service, or 88.9%. We verified the distinct network tuples. Hash collisions remain possible. [RFC 8290 §3](https://www.rfc-editor.org/rfc/rfc8290.html#section-3) and [Liu, Gong and Shenoy, §4.1](https://lass.cs.umass.edu/papers/ps/WSC01.pdf) motivate the comparison.

**Paper for the course.** [Manzoor et al., *Is There a Case for Parallel Connections with Modern Web Protocols?*, IFIP Networking 2018, Figure 7](https://dl.ifip.org/db/conf/networking/networking2018/8B3-1570422313.pdf#page=9) varied the number of connections competing across a 7 Mbit/s link with Google QUIC v39. We adapted their simultaneous-download method to IETF QUIC on our 10 Mbit/s testbed. We kept A’s HTTP/3 requests and B’s TCP connection fixed, changed how A grouped the requests, and measured the effect on a third client. The numerical results below come from this lab.

## Experiment 1 · Who gets the bandwidth?

**A** runs a download manager. **B** continuously downloads over one HTTP/1.1 TCP connection. **C** starts a fresh 64 KiB download every 500 ms, alternating TCP and QUIC. The first number in each layout is A's connections. The second is the concurrent requests per connection.

Each entry below is the median of five runs. Rates are useful body data in Mbit/s. A's share uses only the two continuously active users. C was measured separately.

| A’s layout | A | B | A + B | A’s share | C TCP p95 | C QUIC p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| HTTP/3 1 × 1 | 3.87 | 3.56 | 7.44 | 52.0% | 329 ms | 308 ms |
| HTTP/3 **1 × 8** | **3.89** | **3.58** | 7.44 | **52.1%** | **329 ms** | **318 ms** |
| HTTP/3 **8 × 1** | **7.34** | **0.86** | 8.20 | **89.5%** | **1,042 ms** | **738 ms** |
| HTTP/1.1 1 × 1 | 3.66 | 3.64 | 7.29 | 50.1% | 330 ms | 310 ms |
| HTTP/1.1 8 × 1 | 7.52 | 0.94 | 8.46 | 88.9% | 1,019 ms | 699 ms |

![Five runs of A and B over time. One QUIC connection kept A and B near each other. Eight separated their rates throughout the measurement.](img/phase2-parallel-steady.svg)

**Adding streams on a single QUIC connection** changed B’s goodput by a median +0.7% across matched blocks, with a range from −0.9% to +1.8%. The short QUIC p95 varied substantially even in these baselines. Five repeats cannot establish that the effect of more streams is zero.

**Adding connections** gave A more goodput at B's expense in every block. The following comparisons use treatment minus baseline, or their ratio, within each block. Brackets show the observed minimum and maximum. Independently calculated medians need not add up, and the difference between two medians can differ from the median paired change.

| Within-block comparison | B's original rate retained | Change in A + B | Change in C TCP p95 | Change in C QUIC p95 |
| --- | ---: | ---: | ---: | ---: |
| HTTP/3 1 × 8 → 8 × 1 | 24.0% [23.5–24.3] | +0.73 [0.68–0.76] Mbit/s | +713 [704–725] ms | +424 [215–436] ms |
| HTTP/1.1 1 × 1 → 8 × 1 | 25.8% [25.6–26.2] | +1.16 [1.11–1.19] Mbit/s | +692 [686–697] ms | +388 [374–395] ms |

**Fairness depends on who is counted.** In the HTTP/3 8 × 1 case, Jain’s index was **0.9996** across the nine individual connection rates and **0.6161** across the two user totals. The corresponding indices for HTTP/1.1 8 × 1 were 0.9999 and 0.6232. A value of 1 means equal rates. Both protocols showed that a router can divide capacity evenly among flows while one user gets nearly nine tenths of the bulk goodput.

### What happened to the short downloads?

All **2,500** scheduled short downloads succeeded. The ordinary and timeout-penalized p95 values therefore agree. An additional way to see the effect is to count how often C was still waiting for the last body byte when the next request actually started. For each of five runs there were 99 adjacent request pairs.

| A’s layout | Overlapping pairs out of 495 | Router Mbit/s | Router drops during the measured interval |
| --- | ---: | ---: | ---: |
| HTTP/3 1 × 1 | 4 | 9.06 | 306 |
| HTTP/3 1 × 8 | **8** | 9.06 | 310 |
| HTTP/3 8 × 1 | **495** | 10.00 | 2,689 |
| HTTP/1.1 1 × 1 | 2 | 8.77 | 262 |
| HTTP/1.1 8 × 1 | 493 | 10.00 | 1,855 |

Overlap counts are totals. The two router columns are medians, measured between the first and last in-window queue samples. Router bytes include headers, repeated transmissions and C's traffic. More overlap allows several of C’s requests to compete at once.

Most of C's added delay appeared **after the secure connection was ready**. When A switched from HTTP/3 1 × 8 to 8 × 1, C’s TCP setup p95 changed from 88 to 97 ms and its subsequent delivery p95 from 241 to 948 ms. For C over QUIC the corresponding values were 55 to 75 ms and 257 to 668 ms. We calculated each phase per request before taking percentiles. The two phase percentiles can come from different requests.

The median recorded TCP retransmission count per short response rose from 1 to 8. The QUIC sender's corresponding median count of packets declared lost also rose from 1 to 8. These counters have different meanings. Their changes and the router drops are consistent with more contention and recovery work. They do not identify the cause of each delay.

The one-connection QUIC baselines included occasional slower requests. In block 3 with A using 1 × 1, three short QUIC requests took 510–521 ms. Each recorded a probe timeout at the server and zero packets declared lost. Three slow responses can move the 48th observation of 50. We retained that run, as well as a similar block 4 result with A using 1 × 8. [Client evidence](../results/phase2-parallel-20261223/main/runs/b03-steady-quic1x1-try01/short.jsonl) · [Server evidence](../results/phase2-parallel-20261223/main/runs/b03-steady-quic1x1-try01/server-quic.jsonl)

## Experiment 2 · Which file finishes first?

A always requests eight numbered, non-overlapping 4 MiB objects over HTTP/3, for **32 MiB** total. B requests **2 MiB** over one HTTP/1.1 connection. There is no C. The receiver checks the length and content of every piece. Each clock runs from the common GET release after connection setup to that user’s final body byte.

| A’s layout | A completion, seconds | B completion, seconds | Useful rate for 34 MiB | Router Mbit/s | Router drops |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 × 8 | 32.50 [32.41–32.77] | 3.62 [3.61–3.65] | 8.78 Mbit/s | 9.42 | 65 |
| 8 × 1 | 30.99 [30.95–31.02] | 16.30 [16.20–16.52] | 9.20 Mbit/s | 9.97 | 1,180 |

![Cumulative file completion in the two layouts. B finished much later with eight connections for A, while A's finish moved slightly earlier.](img/phase2-parallel-race.svg)

| Matched block | Time saved by A | Additional wait for B | B completion ratio |
| --- | ---: | ---: | ---: |
| 1 | 1.42 s | 12.91 s | 4.58× |
| 2 | 1.51 s | 12.68 s | 4.51× |
| 3 | 1.82 s | 12.70 s | 4.50× |
| 4 | 1.41 s | 12.60 s | 4.48× |
| 5 | 1.64 s | 12.55 s | 4.44× |
| **Median** | **1.51 s** | **12.68 s** | **4.50×** |

A finished last in every run. Eight connections reduced the time to finish both jobs by a median 4.6%. If both users’ waiting times count equally, **the sum of their waits increased by 11.18 seconds** per pair at the median. These metrics answer different questions.

### Why did A finish any earlier?

On an ideal, fully utilized 10 Mbit/s link, 34 MiB of useful data would take 28.52 seconds regardless of who receives the first bytes. Equal service per active flow would put B’s time at 3.36 seconds with one connection for A and 15.10 seconds with eight. The observed **ratio** was close to that ideal 4.5×. The absolute times include protocol costs and underutilization.

Eight connections raised measured router throughput in every pair, with a median increase of 0.56 Mbit/s. The median spread between A’s first and last completed parts was 0.29 seconds with one connection and 0.23 seconds with eight. Neither layout showed an isolated final chunk delayed by several seconds.

**A alone on the same link.** Because A improved in the race, we ran the [planned control](../results/phase2-parallel-20261223/protocol.md) using the same 32 MiB and no B or C. All ten controls passed. Median A time fell from 30.66 to 29.25 seconds. The paired saving was **1.40 seconds** [1.03–1.50]. Router throughput rose from 9.41 to 9.98 Mbit/s. A similar gain was possible in the complete absence of a competitor. This supports better utilization as an explanation for much of A’s gain. The two batches cannot identify an exact causal split between utilization and competition. [Control runs](../results/phase2-parallel-20261223/solo/runs.csv) · [Paired changes](../results/phase2-parallel-20261223/solo/paired.csv)

**One unusual control.** In [solo block 2 with eight connections](../results/phase2-parallel-20261223/solo/runs/b02-solo-quic8x1-try01/A.json), two parts had received 1.55 and 1.54 MiB after 20 seconds, compared with 3.13–3.17 MiB for each of the other six. The spread between the first and last part completions was 4.42 seconds. From seconds 1 to 25, none of 96 [router samples](../results/phase2-parallel-20261223/solo/runs/b02-solo-quic8x1-try01/qdisc-samples.jsonl) showed more than seven entries across the new and old flow lists. The four other eight-connection controls reached at least eight entries. This pattern is consistent with two flows sharing a queue. Queue assignments were not logged, and this observation alone cannot establish a hash collision. The run is included.

## Follow-up · Do two or four connections help?

We planned this comparison after inspecting the preliminary primary results. It uses the intermediate connection counts in the [original design](phase2-review/parallel-downloads.md) and repeats the endpoints with a new seed. The [follow-up protocol](../results/phase2-parallel-20261223/sweep-protocol.md) specifies five new randomized blocks, each with eight continuous tests and four file races. Its results are kept separate from the primary numbers.

### A’s file time leveled off at two connections

These are medians from the 20 new races. Changes use the one-connection run in the same block. The reference ratio is what equal service per flow predicts for B, given the file sizes in this experiment.

| A's HTTP/3 layout | A finish | B finish | A saved | B waited extra | B time ratio | Reference |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 × 8 | 32.52 s | 3.64 s | — | — | 1.00× | 1.00× |
| 2 × 4 | 30.93 s | 5.44 s | 1.55 s | 1.81 s | 1.50× | 1.50× |
| 4 × 2 | 31.10 s | 8.87 s | 1.44 s | 5.21 s | 2.43× | 2.50× |
| 8 × 1 | 31.02 s | 16.44 s | 1.48 s | 12.77 s | 4.48× | 4.50× |

[Moving directly from two to eight connections](../results/phase2-parallel-20261223/sweep/two_vs_eight.csv) changed A's time by **+0.10 s** at the median. The paired changes ranged from 0.025 s earlier to 0.114 s later. Two connections were faster in three blocks, eight in two. B waited longer in all five blocks, by **11.03 s** [10.70–11.22] at the median.

Even two connections had a cost. Compared with one, they increased the sum of A's and B's waiting times by 0.27 s at the median [0.12–0.29]. Four added 3.75 s and eight added 11.19 s. A user who values an earlier finish for the whole batch and a user who values the sum of both waits can reasonably choose different connection counts.

| Block | A time change, 2 → 8 | B time change, 2 → 8 |
| --- | ---: | ---: |
| 1 | +0.099 s | +10.699 s |
| 2 | +0.103 s | +10.743 s |
| 3 | +0.114 s | +11.027 s |
| 4 | −0.010 s | +11.081 s |
| 5 | −0.025 s | +11.218 s |

Median router throughput in the races rose from 9.42 Mbit/s with one connection to 9.97 with two. The four- and eight-connection medians were 9.93 and 9.95 Mbit/s. By two connections, there was very little unused link capacity left. This helps explain why further changes mostly moved B’s finish time.

### B lost bandwidth at every step

The 40 new continuous tests showed the same direction in every block for **both** protocols. For HTTP/3 the eight requests were split evenly. For HTTP/1.1 each connection carried one request. Rates below are median Mbit/s, and the final two columns give median per-run p95 values for C.

| A's layout | A | B | A’s share | C TCP p95 | C QUIC p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| HTTP/3 1 × 8 | 3.852 | 3.576 | 51.85% | 328 ms | 309 ms |
| HTTP/3 2 × 4 | 5.172 | 2.564 | 66.99% | 347 ms | 389 ms |
| HTTP/3 4 × 2 | 6.603 | 1.599 | 80.45% | 842 ms | 510 ms |
| HTTP/3 8 × 1 | 7.330 | 0.865 | 89.45% | 1,035 ms | 752 ms |
| HTTP/1.1 1 × 1 | 3.691 | 3.670 | 50.14% | 330 ms | 310 ms |
| HTTP/1.1 2 × 1 | 5.141 | 2.566 | 66.81% | 349 ms | 415 ms |
| HTTP/1.1 4 × 1 | 6.561 | 1.649 | 79.88% | 448 ms | 434 ms |
| HTTP/1.1 8 × 1 | 7.508 | 0.933 | 88.96% | 1,015 ms | 705 ms |

With two QUIC connections, B retained 71.4% of its one-connection rate [71.1–72.0%]. With four it retained 44.7% [44.4–45.3%] and with eight just 24.4% [23.8–24.5%]. During these continuous tests A could keep taking a larger share even after the capacity of the link was nearly exhausted. The fixed-size race ended once both files had arrived.

**An exploratory observation at four connections.** B's rate was similar at 1.60 Mbit/s with A on QUIC and 1.65 Mbit/s with A on TCP. C’s median TCP response time was also similar at 439 and 435 ms. But 39 of 250 short TCP downloads exceeded 500 ms with A on QUIC, compared with 7 of 250 with A on TCP. The per-run TCP p95 ranges were 834–845 ms and 442–837 ms, respectively. One TCP block also had a long tail, so attributing this difference to a specific protocol mechanism would require more measurements.

**One technical replacement.** The [attempt log](../results/phase2-parallel-20261223/replacements.md) records a short request launched 506 ms late in the original block 4 eight-connection QUIC test, exceeding the 100 ms limit. The repeat ran at the end of the sequence and passed. As a sensitivity check, excluding the entire fourth block still gives B median rates of 3.57, 2.55, 1.60 and 0.86 Mbit/s as A goes from one to eight QUIC connections. The file races had no replacements.

[Follow-up runs](../results/phase2-parallel-20261223/sweep/runs.csv) · [Medians and ranges](../results/phase2-parallel-20261223/sweep/cells.csv) · [Comparisons against one connection](../results/phase2-parallel-20261223/sweep/paired.csv) · [Attempt checks](../results/phase2-parallel-20261223/sweep/checks.csv)

## How to reproduce and interpret the results

- The [primary protocol](../results/phase2-parallel-20261223/protocol.md) specifies five randomized blocks. Each has five continuous runs and two file races. The [plan](../results/phase2-parallel-20261223/main/plan.json) includes the order, seed 23122026, source checksums and software versions. The three shorter pilot checks are separate. All 35 primary runs passed on the first attempt.
- The lab used the original four Linux namespaces on Ubuntu 24.04, kernel 6.8.0-155, Python 3.12.3 and aioquic 1.10.0. The router used 10 Mbit/s HTB and FQ-CoDel with a 100-packet limit, ECN off. A second router added 20 ms per direction. The preflight mean idle RTT was 47.9 ms. Both transports used CUBIC. [Route and ping](../results/phase2-parallel-20261223/preflight.txt) · [Offload checks](../results/phase2-parallel-20261223/offloads.txt)
- The bulk clients completed full handshakes before the common release. Every HTTP/3 connection rotated active bulk streams after 16 KiB, sharing a 256 KiB application send budget. Opening more connections also creates additional congestion controllers and more aggregate buffering. The observed differences combine these effects with router classification.
- The continuous workload lasted 70 seconds. Goodput sums received body bytes in 100 ms bins covering [10, 60) seconds. C started 100 fresh connections at 0.5-second intervals, alternating the starting protocol by block. Each protocol’s p95 is the 48th of 50 ordered durations from request start through the final byte, including connection setup. The previous request may still be active. A 10-second penalty was specified for failures.
- We computed Jain’s index as `(sum of rates)² / (number of rates × sum of squared rates)`, once per connection and again after aggregating rates by user. C's intermittent requests are excluded from both. The five blocks are the repetitions. The 2,500 short downloads are nested within them.
- No accepted attempt recorded UDP socket errors. In the primary batch, bulk launches were within 8.85 ms of release, short launches within 14.12 ms of schedule and the largest sampling gap was 0.284 s. The longest interval of complete empty 100 ms bins for a single bulk request was 0.5 s. The corresponding four figures across the follow-up were 15.96 ms, 42.18 ms, 0.290 s and 0.7 s. Other streams could still be active. Whole-attempt CPU usage for every measured server or bulk client stayed below 32% of one core. This average can mask short spikes.
- Across 35 primary runs, 10 A-only controls and 60 follow-up runs, all 6,500 short requests succeeded and the receivers checked 1,340 MiB of finite file bodies. Counts exclude the pilots and the late-launch attempt. The [Linux test suite](../results/phase2-parallel-20261223/linux-tests.txt) passed. Independent runs of the analyzer and replay builder on Linux Python 3.12 and macOS Python 3.15 produced identical files.
- A, B and C represent logical users on one client IP. The measurements describe this server, these transport stacks and this fixed FQ-CoDel setting. No host-isolation policy was tested. HTTP/2 can also multiplex on a single TCP connection. Our TCP measurements cover HTTP/1.1 over TLS 1.3. Eight same-origin HTTP/3 connections are a deliberate stress test. [RFC 9114 §3.3](https://www.rfc-editor.org/rfc/rfc9114.html#section-3.3) recommends connection reuse.

[Primary runs](../results/phase2-parallel-20261223/main/runs.csv) · [Per-layout medians and ranges](../results/phase2-parallel-20261223/main/cells.csv) · [Within-block changes](../results/phase2-parallel-20261223/main/paired.csv) · [Validation](../results/phase2-parallel-20261223/main/checks.csv) · [Runner and analysis](../phase2/parallel/README.md)
