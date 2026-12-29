# Who gets the bandwidth?

**Advanced Computer Networks · Phase 2 · 23 December 2026**

[Full PDF report](../../output/pdf/phase2-full-report.pdf) · [Read offline with interactive replay](../../output/phase2-full-report.html) · [Run the file race](../../output/parallel-download-race.html)

A fetched eight pieces of one file. Sending the same requests over eight QUIC connections instead of one made A’s download slightly faster. B’s smaller TCP download took 4.5 times as long.

- A    /    LARGE FILE · **1.51 s** saved with 8 connections
- B    /    SMALLER FILE · **12.68 s** of extra waiting
- C    /    SHORT REQUESTS · **3.2×** as long for slow TCP replies

![For A, completion falls from 32.50 to 30.99 seconds. B takes 3.62 seconds with A on one connection and 16.30 with A on eight. Five matched blocks.](figures/01-finish-times.svg)

**Figure 1** &nbsp; Medians of five paired races. The short-request result above comes from a separate continuous test. Its p95 describes the slow end of the response times.

> **The practical choice on our 10 Mbit/s link**
>
> For fair sharing on this link, keep the eight HTTP/3 requests on one connection. Two connections gave A nearly all the measured speedup, but B still paid a cost. Eight gave A no consistent advantage over two.

### Reading guide

- [02 - 04 · The testbed, streams and connections, and how to read the measurements](#p02)
- [05 - 07 · Experiment 1   /   Which user gets the bandwidth? What happens to short requests?](#p05)
- [08 - 11 · Experiment 2   /   File completion, the control test and the follow-up with 1, 2, 4 and 8](#p08)
- [12 - 15 · Earlier work   /   Queue policies, setup time, retransmissions, pacing and ECN](#p12)
- [16 - 20 · Run checks, code guide, classroom walkthrough and paper references](#p16)

*Packet Networks & End-to-End Protocols    /    Measurements from 20 and 23 December 2026*

<a id="p02"></a>

## 02 · A shared link and three clients

**Lab setup**

We built a small network inside one Linux virtual machine. Real TCP and QUIC implementations carried the traffic. The routers let us control the capacity and the delay separately.

![A server sends TCP and QUIC through a 10 Mbit/s router and a delay router. Three logical clients run at the receiving end.](figures/02-testbed.svg)

**Figure 2** &nbsp; The upper arrows show response data. Each box is a Linux network namespace with its own interfaces and routes. The clients are separate workloads on one host.

### The three jobs in the parallel-download experiments

| User | Continuous test | File race |
| --- | --- | --- |
| A  Large download | One or more TCP or QUIC connections | Eight 4 MiB objects over QUIC |
| B  Other download | One TCP connection stays busy | One 2 MiB file over TCP |
| C  Short requests | One fresh 64 KiB request every 0.5 s | Absent |

Following the concurrent-client method in Manzoor et al. [1], we kept A and B busy through the same bottleneck. We added C to see how this competition affected an application that periodically requests small objects.

### What changed after Phase 1?

The first phase used TCP on a path with a 0.124 ms round trip. Phase 2 added HTTP/3 over QUIC, a third queue policy and 20 ms of delay in each direction. The idle round-trip time measured before the parallel tests was 47.9 ms, including the rest of the virtual path.

> **Settings held fixed for both parallel experiments**
>
> Linux’s Hierarchical Token Bucket (HTB) limited downloads to 10 Mbit/s. FQ-CoDel used a 100-packet limit with congestion marking off. Both transports used CUBIC congestion control. Packet offloads were disabled on all six virtual interfaces.

Software used for the parallel study included Ubuntu 24.04, kernel 6.8.0-155, Python 3.12.3 and aioquic 1.10.0. All three client roles shared IP address 10.77.3.2.

*Testbed    /    scripts/topology.sh, scripts/phase2-net.sh and the 23 December preflight log*

<a id="p03"></a>

## 03 · How eight requests can share one connection

**Concepts**

A connection carries data between two endpoints. Inside a QUIC connection, each HTTP/3 request and response uses a stream. The streams share one controller that adjusts the sending rate as the network gets busy.

![In the first run eight request streams share UDP port 40748. In the other, eight unique UDP ports each carry one request stream. B has one TCP connection in each run.](figures/03-streams.svg)

**Figure 3** &nbsp; Actual client ports and request stream IDs from block 1. A different connection can start again at stream ID 0. Each distinct set of network addresses, ports and protocol counts as one flow.

### How to read 1 × 8 and 8 × 1

The first number is A’s connection count. The second is the number of simultaneous requests on each connection. In 1 × 8, all eight streams used one UDP port. In 8 × 1, each request had a separate connection, its own UDP port and its own congestion controller.

> **Where the connection ID fits**
>
> A QUIC connection ID helps an endpoint find the right connection. A single connection can use several IDs over time. Streams have their own IDs inside that connection. A common connection ID does not combine independent connections. [7]

### What could the router distinguish?

By default, FQ-CoDel hashes a packet’s source and destination IP addresses, source and destination ports, and transport protocol into a queue. These five fields form its flow key. Encrypted stream IDs play no part. Different keys can still land in the same queue. [6, 8]

Our TCP runs used HTTP/1.1 over TLS 1.3, with one active request per connection. HTTP/2 can also carry concurrent requests on one TCP connection. Testing eight HTTP/3 connections to one server was a stress test. HTTP/3 normally favors connection reuse. [9, 10]

*Evidence    /    Block 1 continuous tests, A.json and B.json    /    References [1], [6] to [10]*

<a id="p04"></a>

## 04 · How we measured each download

**Method**

The two experiments answer different questions. A fixed time window tells us who gets the capacity. A fixed number of bytes tells us how long a person waits.

![Two long downloads start together. The middle 50 seconds supply bulk rates. Client C starts 100 small requests at half-second intervals within that window.](figures/04-clock.svg)

**Figure 4** &nbsp; A and B complete full handshakes, the exchange that sets up a secure connection, before the common start. The 100 green ticks show C’s scheduled starts. The last request starts at 59.5 s and can finish after the measurement window.

### Goodput counts useful bytes at the receiver

For A and B, add the response body bytes in 100 ms bins from 10 s up to 60 s. Multiply by eight to convert bytes to bits and divide by 50 seconds. In the first 8 × 1 run, B received 5,390,336 bytes. That gives 5,390,336 × 8 / 50,000,000 = 0.862 Mbit/s.

KiB and MiB measure file size in units of 1,024 and 1,048,576 bytes. Mbit/s measures millions of bits per second. The router also counts headers, repeated transmissions and C’s traffic, so its total can be near 10 Mbit/s even when A and B receive less useful data.

### The 95th percentile, or p95, describes a slow request

C alternates fresh connections, starting with TCP in odd blocks and QUIC in even blocks. Time runs from actual start to the last body byte, including setup and excluding teardown. Sort the 50 times for one transport from fastest to slowest. The 48th is the nearest-rank p95.

> **Try it with the first 8 × 1 run**
>
> The five slowest TCP requests took 1,016.4, 1,033.7, 1,034.0, 1,050.1 and 1,050.4 ms. They occupy positions 46 to 50. Position 48 gives 1,034.0 ms for this run. The median of five such p95 values was 1,042 ms.

A block is one round of all the planned tests in random order. We ran five rounds, compared layouts within each, then took the median of those changes. Ranges give observed extremes, without assigning a confidence level.

*Method    /    protocol.md, phase2/parallel/client.py and phase2/parallel/analyze.py*

<a id="p05"></a>

## 05 · Who got the useful bandwidth?

**Experiment 1    /    Continuous load**

A kept the same eight HTTP/3 requests active. Moving them from one connection to eight changed A’s share of the two bulk downloads from 52.1% to 89.5%.

![Median shares for A are 52.0, 52.1 and 89.5 percent for QUIC 1 by 1, 1 by 8 and 8 by 1. TCP follows a similar pattern at 50.1 and 88.9 percent.](figures/05-bulk-share.svg)

**Figure 5** &nbsp; Every bar represents 100% of A and B’s combined goodput. A longer blue section means less of that total goes to B. The total rate can also change.

### Measured goodput and short-download latency

| A’s layout | A | B | A + B | A share | C TCP p95 | C QUIC p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| HTTP/3  1 × 1 | 3.866 | 3.557 | 7.443 | 52.0% | 329 ms | 308 ms |
| **HTTP/3  1 × 8** | **3.889** | **3.581** | **7.442** | **52.1%** | **329 ms** | **318 ms** |
| **HTTP/3  8 × 1** | **7.342** | **0.860** | **8.198** | **89.5%** | **1,042 ms** | **738 ms** |
| HTTP/1.1  1 × 1 | 3.657 | 3.641 | 7.293 | 50.1% | 330 ms | 310 ms |
| HTTP/1.1  8 × 1 | 7.518 | 0.941 | 8.457 | 88.9% | 1,019 ms | 699 ms |

Rates are in Mbit/s. Each value is the median of five runs, calculated separately. The median of a sum can differ from the sum of the two medians.

### Adding streams had a small measured effect on B

On one QUIC connection, going from one to eight streams changed B’s rate by a median +0.7% across matched blocks. The range went from -0.9% to +1.8%. Five blocks cannot establish that the effect is exactly zero.

> **Adding connections changed the result for both protocols**
>
> With eight QUIC connections, B kept only 24.0% of its former rate across paired runs. The range was 23.5% to 24.3%. With eight TCP connections, B kept 25.8%. The repeated pattern points to connection count as an important factor on this link.

*Primary study    /    main/cells.csv, main/paired.csv and 25 continuous runs*

<a id="p06"></a>

## 06 · How can the router look almost fair?

**Experiment 1    /    Fairness**

Count each connection separately and the rates look nearly equal. Count each person once and A has eight rates to add together, while B has only one.

![In block 1 each of the nine connections received approximately 0.9 Mbit/s. After grouping by user, A received 7.33 and B 0.86 Mbit/s.](figures/06-fairness.svg)

**Figure 6** &nbsp; The top bars show the nine measured connection rates for one run. The lower bars regroup those same bytes by owner. Both panels start at zero and use different scales.

### Jain’s fairness index in one example

Add the rates and square that total. Divide by the number of rates multiplied by the sum of their individual squares. Equal rates give 1. We include the continuously busy A and B and measure the intermittent requests from C separately. [5]

> **Suppose each connection received exactly one unit**
>
> Across nine connections the index is 9² / (9 × 9) = 1. Group the rates by owner and they become 8 and 1. The index becomes (8 + 1)² / [2 × (8² + 1²)] = 81 / 130 = 0.623. A’s predicted share is 8/9, or 88.9%.

### Did that pattern repeat?

Yes. Across five HTTP/3 8 × 1 runs, the median index was 0.9996 per connection and 0.6161 per user. With HTTP/1.1 8 × 1 it was 0.9999 and 0.6232. A’s observed shares were close to the equal-flow prediction.

This is a simple reference calculation. Controller dynamics, other traffic and classification collisions can shift actual rates. We recorded distinct ports and per-connection bytes, without tracing the internal queue assignments.

*Worked example    /    b01-steady-quic8x1-try01, bytes recorded during seconds 10 to 60    /    [5, 6]*

<a id="p07"></a>

## 07 · What happened to the third client?

**Experiment 1    /    Short downloads**

C started another 64 KiB request every half second, even when the previous one was still active. With A on eight QUIC connections, every consecutive pair overlapped.

![Each row runs from one start to its last byte. In the second layout, C starts the next request while the previous one is still active.](figures/07-overlap.svg)

**Figure 7** &nbsp; Each horizontal bar lasts from the actual start to the last byte. Read from top to bottom. When a bar extends past the next start, C is waiting for two or more responses at once.

### Where did the extra time appear?

| A’s layout | C uses | Setup p95 | After setup p95 | Total p95 |
| --- | --- | ---: | ---: | ---: |
| 1 × 8 | TCP | 88 ms | 241 ms | 329 ms |
| **8 × 1** | **TCP** | **97 ms** | **948 ms** | **1,042 ms** |
| 1 × 8 | QUIC | 55 ms | 257 ms | 318 ms |
| **8 × 1** | **QUIC** | **75 ms** | **668 ms** | **738 ms** |

For each request, subtract the secure-connection time from its total to obtain the time after setup. Take each column’s percentile separately. The slowest setup and slowest delivery can occur on different requests, so their p95s do not add.

Across five runs there were 495 adjacent pairs per layout. Overlap rose from 8 to 495. All 2,500 short requests across the five primary layouts succeeded. The change was in waiting time, with paired p95 increases of 713 ms for TCP and 424 ms for QUIC.

> **The link got busier while C got slower**
>
> Router transmission rose from 9.06 to 10.00 Mbit/s. Median queue drops rose from 310 to 2,689 per measured window. Most extra delay came after setup. Contention and recovery are plausible contributors, but the counters cannot identify why a particular request waited.

*Primary study    /    short.jsonl, sender counters, router samples and main/cells.csv*

<a id="p08"></a>

## 08 · Would the large file finish much sooner?

**Experiment 2    /    File race**

A requested eight numbered 4 MiB objects over HTTP/3, a total of 32 MiB. B requested 2 MiB over one TCP connection. Both started together after setup. C sat out this test.

![Cumulative percent of file received, for two actual runs in the first block. B finishes in 3.61 and 16.52 seconds, A in 32.41 and 30.99 seconds.](figures/08-file-progress.svg)

**Figure 8** &nbsp; Both plots use block 1. The curves show each file’s own completion percentage from 100 ms receiver samples. The endpoint uses the exact timestamp of the last required byte.

At 3.61 s, B had finished in the upper run. At the last full sample before that instant in the lower run, B had received 458,752 bytes, just 0.44 MiB of its 2 MiB file. A kept downloading alone after B finished.

### Completion times across all five pairs

| A’s layout | A finish (s) | B finish (s) | Useful rate | Router rate |
| --- | ---: | ---: | ---: | ---: |
| 1 × 8 | 32.50  (32.41 to 32.77) | 3.62  (3.61 to 3.65) | 8.78 | 9.42 |
| 8 × 1 | 30.99  (30.95 to 31.02) | 16.30  (16.20 to 16.52) | 9.20 | 9.97 |

Times are medians with observed ranges in parentheses. Rates are Mbit/s. The useful rate divides all 34 MiB by the time until both jobs finish. The router includes overhead and repeated data.

> **The files were identical between layouts**
>
> The server returned deterministic objects with distinct content. Each receiver checked the expected length and bytes. A ran eight concurrent HTTP/3 requests in both cases. This models a segmented download with numbered objects, without HTTP Range requests.

[Replay the measured file races](../../output/parallel-download-race.html)

*Primary study    /    10 file races, main/runs.csv and the two block 1 client traces*

<a id="p09"></a>

## 09 · Who benefited from the faster finish?

**Experiment 2    /    Interpretation**

A finished last every time. Starting eight connections reduced the time until both jobs were done by 4.6% at the median. Adding up each person’s wait gave a different answer.

![Across five paired races, A saves between 1.41 and 1.82 seconds. B waits between 12.55 and 12.91 seconds longer.](figures/09-five-pairs.svg)

**Figure 9** &nbsp; Each pair compares 8 × 1 with 1 × 8 in the same block. Blue is the time A saved. Orange is the extra time B waited. In all five pairs B’s cost was much larger than A’s saving.

A saved a median 1.51 s while B waited an extra 12.68 s. For each pair, subtract A’s saving from B’s extra wait. The median of those five differences is 11.18 s of additional waiting. Subtracting separately rounded medians gives 11.17 s.

### Why did B take about 4.5 times as long?

Suppose every active connection gets the same rate. With one connection each, B gets half the link. With eight for A and one for B, B gets one ninth. The ratio of completion times is (1/2) / (1/9) = 4.5. We measured a median ratio of 4.50 across the five pairs.

B has 2 × 1,048,576 bytes to fetch. At one half or one ninth of 10 Mbit/s, that takes 3.36 s or 15.10 s. Sending all 34 MiB at full capacity takes 28.52 s in either order. Protocol overhead and idle intervals increase the measured times.

> **We removed B to test why A got faster**
>
> A alone took 30.66 s with one connection and 29.25 s with eight. The median paired saving was 1.40 s across five controls. Router throughput rose from 9.41 to 9.98 Mbit/s. A could gain time even alone, so better use of the link plausibly explains much of the gain.

We cannot separate the exact contributions of link use, congestion control and scheduling. In one retained control two parts lagged and A’s first and last parts finished 4.42 s apart. The logs do not establish why.

*Primary study    /    main/paired.csv, solo/paired.csv and solo/runs.csv    /    Reference [2]*

<a id="p10"></a>

## 10 · Was there a reason to go past two?

**Follow-up    /    File race**

After seeing the primary results, we ran five new randomized blocks. This time A split the same eight HTTP/3 requests across one, two, four or eight connections.

![Relative to one connection, A saves 1.55, 1.44 and 1.48 seconds at two, four and eight. B waits 1.81, 5.21 and 12.77 seconds longer.](figures/10-sweep-waits.svg)

**Figure 10** &nbsp; Each row compares a layout with 1 × 8 in the same follow-up block. Bars show median paired changes. A’s saving stayed close to 1.5 s while B’s cost kept rising.

### Completion times and link use in the new runs

| A’s layout | A finish | B finish | B time ratio | Equal-flow model | Router rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 × 8 | 32.52 s | 3.64 s | 1.00× | 1.00× | 9.42 |
| **2 × 4** | **30.93 s** | **5.44 s** | **1.50×** | **1.50×** | **9.97** |
| 4 × 2 | 31.10 s | 8.87 s | 2.43× | 2.50× | 9.93 |
| 8 × 1 | 31.02 s | 16.44 s | 4.48× | 4.50× | 9.95 |

Router rates are Mbit/s. With k connections for A, equal service per active flow predicts a slowdown of (k + 1) / 2 for B relative to the one-connection run. All four settings use the new data, including the endpoints.

### Compare two directly with eight

Eight changed A’s time by a median +0.10 s, ranging from 0.025 s earlier to 0.114 s later. Two won three pairs and eight won two. Meanwhile B waited longer in all five pairs, by a median 11.03 s and a range of 10.70 to 11.22 s.

> **Two connections already kept the router nearly full**
>
> Going from one to two raised the measured router rate from 9.42 to 9.97 Mbit/s. That left little capacity for four or eight to unlock. Even two had a cost. Compared with one, the median sum of both users’ waits increased by 0.27 s.

*Exploratory follow-up    /    20 file races, sweep/paired.csv and sweep/two_vs_eight.csv*

<a id="p11"></a>

## 11 · B lost bandwidth at every step

**Follow-up    /    Continuous load**

With continuous demand, A could keep taking a larger share even after the router was busy nearly all the time. This pattern appeared in all five blocks with both HTTP versions.

![With A on either HTTP/3 or HTTP/1.1, the rate received by B falls at every increase of the connection count in every block.](figures/11-b-rate.svg)

**Figure 11** &nbsp; The steps double A’s connection count. B always uses one HTTP/1.1 connection. The markers are slightly offset so that both series remain visible. Each shows a median over five runs.

| A’s layout | A rate | B rate | A share | C TCP p95 | C QUIC p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| HTTP/3  1 × 8 | 3.852 | 3.576 | 51.85% | 328 ms | 309 ms |
| **HTTP/3  2 × 4** | **5.172** | **2.564** | **66.99%** | **347 ms** | **389 ms** |
| HTTP/3  4 × 2 | 6.603 | 1.599 | 80.45% | 842 ms | 510 ms |
| HTTP/3  8 × 1 | 7.330 | 0.865 | 89.45% | 1,035 ms | 752 ms |
| HTTP/1.1  1 × 1 | 3.691 | 3.670 | 50.14% | 330 ms | 310 ms |
| **HTTP/1.1  2 × 1** | **5.141** | **2.566** | **66.81%** | **349 ms** | **415 ms** |
| HTTP/1.1  4 × 1 | 6.561 | 1.649 | 79.88% | 448 ms | 434 ms |
| HTTP/1.1  8 × 1 | 7.508 | 0.933 | 88.96% | 1,015 ms | 705 ms |

A and B rates are Mbit/s. HTTP/3 always uses eight requests in total. HTTP/1.1 uses one request on each connection. A p95 summarizes the slow end of C’s response times for that transport.

Relative to a single QUIC connection for A, B kept 71.4% of its rate at two connections, 44.7% at four and 24.4% at eight. So two is a compromise for a file transfer, and one still shares continuous bandwidth more equally.

> **One detail needs more runs**
>
> At four connections, 39 of 250 short TCP downloads exceeded 500 ms when A used QUIC, compared with 7 of 250 when A used TCP. One TCP block also had a long tail. Five blocks leave the cause uncertain.

*Exploratory follow-up    /    40 continuous runs, sweep/cells.csv, sweep/paired.csv and short.jsonl*

<a id="p12"></a>

## 12 · Why use FQ-CoDel for the new tests?

**Earlier study    /    Queue policies**

The earlier study compared three queues. With one long TCP flow and one long QUIC flow, FQ-CoDel kept the short TCP p95 low and the two long flows’ rates close.

![Mixed TCP and QUIC background traffic. TCP short p95 falls from 905 to 328 milliseconds between drop-tail and FQ-CoDel. Total bulk goodput falls from 8.334 to 7.450 Mbit/s.](figures/12-queues.svg)

**Figure 12** &nbsp; Each bar shows the median of five runs with one TCP and one QUIC bulk transfer plus short requests. A shorter bar is better for time. A longer bar is better for goodput.

### Three ways the router handled congestion

Drop-tail queues packets in arrival order and drops arrivals when full. CoDel (Controlled Delay) signals congestion when queuing delay stays high. FQ-CoDel (Fair Queuing with CoDel) schedules among flow queues and runs CoDel within each. [6, 12]

| Queue | Drain time | Link used | QUIC share | TCP p50 | QUIC p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Drop-tail | 77.3 ms | 99.9% | 58.9% | 576.0 ms | 794.2 ms |
| CoDel | 7.4 ms | 96.2% | 51.9% | 295.9 ms | 357.9 ms |
| **FQ-CoDel** | **2.4 ms** | **90.7%** | **51.6%** | **324.9 ms** | **307.5 ms** |

Drain time estimates how long the recorded queue backlog would take to send at 10 Mbit/s. An individual packet can wait a different time. QUIC share covers bulk traffic only. The p50 is the median short-request time.

Compared with drop-tail, FQ-CoDel cut TCP p95 by 64% while combined bulk goodput fell 10.6%. CoDel delivered another 0.536 Mbit/s over FQ-CoDel and a lower TCP median, but its TCP p95 was 34.6 ms longer.

> **This led to a new question**
>
> With one busy connection each, the QUIC bulk share was 58.9% under drop-tail and 51.6% under FQ-CoDel. Holding FQ-CoDel fixed let us test whether that near-even split survived when one person opened more connections.

*20 December    /    phase2-20261220/cells.csv, mixed background workload    /    References [6, 12]*

<a id="p13"></a>

## 13 · How much did setup explain?

**Earlier study    /    Full baseline**

QUIC had a lower short-download p95 in 59 of 66 original runs. Without a bulk transfer, the median secure setup took about 95 ms over TCP and 56 ms over QUIC across the individual requests.

![With a single TCP bulk download and drop-tail, p95 after setup was 906 ms for TCP and 664 ms for QUIC. The gap was smaller under CoDel and FQ-CoDel.](figures/13-after-setup.svg)

**Figure 13** &nbsp; One TCP bulk flow was active. For each request, we measured from secure setup to the last byte, then took the run p95. Each bar is the median of five runs.

A faster handshake helped QUIC. The remaining gap under drop-tail was still about 243 ms after setup. That interval includes sending the request, queuing, delivering the response and any recovery. These measurements do not identify a single cause.

### All 66 baseline runs by background traffic

| Background | Runs each | Drop-tail | CoDel | FQ-CoDel |
| --- | ---: | ---: | ---: | ---: |
| No bulk | 3 | 247.4 / 210.5 | Untested | Untested |
| One TCP | 5 | 1,194.2 / 818.3 | 270.6 / 225.6 | 261.1 / 220.1 |
| One QUIC | 5 | 868.0 / 700.2 | 285.2 / 236.6 | 260.0 / 220.3 |
| **TCP + QUIC** | **5** | **905.0 / 794.2** | **362.6 / 357.9** | **328.0 / 307.5** |
| TCP + TCP | 3 | 1,224.2 / 873.6 | 352.5 / 310.8 | 329.1 / 311.2 |
| QUIC + QUIC | 3 | 780.3 / 715.9 | 355.8 / 377.2 | 329.3 / 306.0 |

Each pair is the median p95 in milliseconds for short TCP / QUIC requests. The no-bulk baseline used drop-tail only. There were 45 main loaded runs, 18 same-transport controls and 3 idle runs.

> **What the controls tell us**
>
> With just one TCP bulk flow, FQ-CoDel used 85.4% of the link, against 99.9% for drop-tail. Also, two identical TCP flows under drop-tail once split about 41% to 59%. A single uneven split cannot show an inherent protocol advantage.

*20 December    /    phase2-20261220/cells.csv and per-request timing records    /    References [3, 4]*

<a id="p14"></a>

## 14 · Can every transfer retransmit and win?

**Earlier study    /    Deadlines**

In the mixed-load tests, every short TCP connection under FQ-CoDel recorded one server retransmission. The slowest of those downloads still finished in 332.47 ms. The fastest under drop-tail took 455.22 ms.

| Queue | Any retransmission | Two or more | Done by 350 ms | TCP p95 |
| --- | ---: | ---: | ---: | ---: |
| Drop-tail | 70 / 250 | 59 / 250 | 0 / 250 | 905.0 ms |
| CoDel | 95 / 250 | 12 / 250 | 223 / 250 | 362.6 ms |
| **FQ-CoDel** | **250 / 250** | **0 / 250** | **250 / 250** | **328.0 ms** |

Counts pool short TCP requests across five runs. The p95 is the median of five run statistics. The drop-tail server recorded 325 retransmissions across just 70 connections. Counting affected connections misses repeated recovery and time spent in a queue.

![Empirical cumulative distribution for 250 TCP and 250 QUIC responses with FQ-CoDel and mixed background traffic. QUIC leads at 300 ms, TCP at 350 ms.](figures/14-deadlines.svg)

**Figure 14** &nbsp; Under FQ-CoDel, pick a deadline on the horizontal axis and read up to each curve. The height is the share that finished on time. Each curve covers 250 requests from the same five mixed-load runs.

At 300 ms, 154 QUIC downloads and no TCP downloads had finished. At 350 ms, all 250 TCP downloads and 244 QUIC downloads had finished. The leading transport switched in all five runs. A lower p95 can coexist with more misses at a different deadline.

> **These cutoffs illustrate a choice**
>
> We chose 300 and 350 ms after seeing the results. The actual timeout was 10 s. The six slower QUIC responses had a server probe timeout and zero packets declared lost. A probe timeout prompts a check for progress and does not by itself establish loss. [11]

*20 December    /    Mixed-load short.jsonl and server logs, five runs per queue    /    Reference [11]*

<a id="p15"></a>

## 15 · Did pacing or congestion marking help?

**Earlier study    /    Controls**

We ran two separate checks with one TCP and one QUIC bulk download. The first changed how senders spaced packets. The second allowed the router to signal congestion using marks.

### Pacing and congestion control   /   21 runs

| Queue | Baseline | QUIC pacing off | TCP paced | Both Reno |
| --- | ---: | ---: | ---: | ---: |
| Drop-tail | 55.8% | 59.3% | 59.8% | 54.1% |
| CoDel | 52.7% | 51.8% | 52.1% | Untested |

Entries show how much of the combined goodput went to QUIC. Each tested setting had three repetitions. The TCP pacing variant used Linux fq at the sender. The Reno test used Linux Reno and QUIC NewReno.

Neither pacing change reduced QUIC’s drop-tail share. With Reno, the range was 51.5% to 63.1%, overlapping the baseline. This small test left the reason for the original imbalance unresolved.

### Explicit Congestion Notification (ECN)   /   16 runs

An ECN-capable packet can carry a congestion mark and still arrive. The receiver reports the signal so the sender can slow down. We enabled marking and TCP ECN together. This QUIC implementation sent traffic without ECN capability. [13]

![In mixed traffic on FQ-CoDel, all 200 short TCP responses had a retransmission with ECN off. None did with ECN on.](figures/15-ecn.svg)

**Figure 15** &nbsp; Each square represents one TCP short request under FQ-CoDel. Four runs per setting supplied 200 connections each. We counted server retransmissions separately from router drops.

| Queue | ECN | TCP p95 | QUIC p95 | QUIC share | Marks | Drops |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| CoDel | Off | 353.40 | 329.05 | 54.2% | 0.0 | 235.0 |
| CoDel | On | 311.60 | 312.95 | 53.1% | 95.5 | 136.5 |
| FQ-CoDel | Off | 326.85 | 303.40 | 52.1% | 0.0 | 308.5 |
| **FQ-CoDel** | **On** | **303.60** | **302.25** | **52.6%** | **134.0** | **176.0** |

Times are in ms. Marks and drops are median router counts during the window. Four runs can yield half counts. FQ-CoDel’s TCP p95 improved by 23.25 ms. Its QUIC share changed by only 0.5 percentage points. The parallel tests kept ECN off.

*20 December    /    phase2-20261220-ablation and phase2-20261220-ecn    /    Reference [13]*

<a id="p16"></a>

## 16 · Did one unusual run drive the result?

**Evidence    /    Variation**

In all five blocks, switching A from one QUIC connection to eight reduced B’s goodput and increased C’s p95 for both transports.

![With eight connections, C’s QUIC p95 was higher in all five blocks. The difference narrowed to 215 milliseconds in block 4, where the one-connection run had three slow requests.](figures/16-variation.svg)

**Figure 16** &nbsp; The dots pair tests in one block. The distance between them shows the extra time at the p95. The gap narrowed in block 4 because the one-connection result was unusually slow.

### Why the fourth block stands out

With A on one connection, three QUIC downloads took 518 to 522 ms. That was enough to push up the 48th of 50 times. Each had one probe timeout and zero packets declared lost. We kept the run. [11]

### Changes across the five matched comparisons

| Change from 1 × 8 to 8 × 1 | Minimum | Median | Maximum |
| --- | ---: | ---: | ---: |
| A goodput (Mbit/s) | +3.43 | +3.44 | +3.50 |
| **B goodput (Mbit/s)** | **-2.75** | **-2.73** | **-2.69** |
| Combined goodput (Mbit/s) | +0.68 | +0.73 | +0.76 |
| A share (percentage points) | +37.19 | +37.54 | +37.80 |
| C TCP p95 (ms) | +704 | +713 | +725 |
| **C QUIC p95 (ms)** | **+215** | **+424** | **+436** |

Subtract the one-connection value from the eight-connection value in each block. The median QUIC p95 increase was 424 ms. Subtracting separate medians on page 5 gives 420 ms because that calculation ignores the pairing.

> **What the recovery counters add**
>
> The median TCP retransmission count per short response rose from one to eight. The QUIC sender’s median count of packets declared lost also rose from one to eight. The counters describe different events.

*Evidence    /    main/paired.csv, block 4 short.jsonl and server-quic.jsonl    /    Reference [11]*

<a id="p17"></a>

## 17 · Which runs count?

**Evidence    /    Quality checks**

We kept 208 of 211 recorded study attempts. Three late-start attempts were replaced. The counts exclude pilots and keep the two studies separate.

| Study and batch | Attempts | Used | Short requests | Finite data |
| --- | ---: | ---: | ---: | ---: |
| 20 Dec    Queue comparison | 68 | 66 | 6,600 | - |
| 20 Dec    Pacing and Reno | 21 | 21 | 2,100 | - |
| 20 Dec    ECN | 16 | 16 | 1,600 | - |
| 23 Dec    Two primary experiments | 35 | 35 | 2,500 | 340 MiB |
| 23 Dec    A alone | 10 | 10 | 0 | 320 MiB |
| 23 Dec    Follow-up | 61 | 60 | 4,000 | 680 MiB |
| **Total** | **211** | **208** | **16,800** | **1,340 MiB** |

Every scheduled short request in the accepted runs succeeded. The finite-data column counts verified file bodies from races and controls. The 16,800 requests are clustered within runs, so they cannot be treated as 16,800 independent repetitions.

### Replacements and validation rules

A launch more than 100 ms late changes the intended workload. Two earlier attempts were late by about 120 and 126 ms. In the follow-up, one request started 506 ms late. Its replacement ran after the randomized sequence. B’s falling rate remained visible when we removed that entire block.

The earlier analysis dropped a 9 Mbit/s minimum because it excluded valid runs with unused capacity. It required a drop or mark under load. Parallel tests checked the configuration, clocks, stream and connection counts, traffic coverage and socket health. There was no performance cutoff.

In one earlier run a QUIC sender loss counter was missing. Client byte totals were intact. A long wall-clock pause in another run left the guest’s sample sequence intact. In the parallel study, peak whole-run CPU use per measured process was below 32% of one core.

### Limits on the conclusions

All parallel runs used one virtual machine and one path. The three roles shared an address. Adding connections changed buffering and congestion-control state as well as router classification. We tested one implementation per transport and no per-host scheduler.

> **How much confidence to claim**
>
> The same direction in five matched pairs is useful evidence for this lab. Three to five repetitions per setting leave uncertainty about effect sizes and rare delays. The follow-up was planned after inspecting the initial data. Its results are exploratory.

*Run records    /    Original runs.csv files, parallel checks.csv files, protocol.md and replacements.md*

<a id="p18"></a>

## 18 · Follow one number back to the code

**Evidence    /    Implementation**

The lab records both ends of a transfer and samples the router roughly every 250 ms. Start with one client trace, then check the run table, the per-layout summary and the paired comparisons.

### What the programs do

| Location in the repository | Role |
| --- | --- |
| scripts/phase2-net.sh | Configures the rate, delay, queue and endpoint settings. |
| phase2/client.py and server.py | Run the original downloads and log short-request events. |
| phase2/parallel/campaign.py | Schedules blocks and starts A and B on a shared clock. |
| phase2/parallel/client.py | Opens connections, tracks streams and checks file bytes. |
| phase2/parallel/server.py | Rotates HTTP/3 streams and serves the numbered parts. |
| phase2/parallel/analyze.py | Validates attempts, sums bytes and compares blocks. |
| phase2/parallel/replay.py | Builds the classroom replay from receiver traces. |

The HTTP/3 server rotates active streams after each 16 KiB block. They share a 256 KiB application send budget per connection. Eight independent connections therefore get eight such budgets, along with separate congestion controllers.

### Reproduce the 89.5% result from block 1

In results/phase2-parallel-20261223/main/runs/b01-steady-quic8x1-try01, open A.json and B.json. Sum body bytes in bins 100 through 599 across each user’s requests. A received 45,810,716 bytes and B received 5,390,336.

Divide A’s bytes by their sum. That gives 89.4722% for this run. Check A_share_pct in runs.csv and the corresponding median in cells.csv. This run happens to be the median. For a change within each block, use paired.csv.

### Check the archive without rerunning the network

```sh
d=results/phase2-parallel-20261223
python3 -m phase2.parallel.analyze "$d/main" --partial
python3 -m phase2.parallel.analyze "$d/solo" --partial
python3 -m phase2.parallel.analyze "$d/sweep" --partial
python3 docs/phase2-review/review.py
```

Run these commands from the repository root with Python 3.10 or later. They read the saved evidence. The expected parallel counts are 35, 10 and 60. The last command checks the earlier study and prints the deadline results.

*Implementation    /    phase2/parallel/README.md and docs/phase2-review/review.py*

<a id="p19"></a>

## 19 · How to explain the result in class

**Discussion    /    Class guide**

Start with the two files. Ask the audience to predict how much faster a 32 MiB download will finish if it uses eight connections, and what the person downloading 2 MiB will notice.

### A one-minute demonstration

**1    Start with File race and select First B finish.**

“The files are identical in both runs. When B finishes on the left, the latest sample on the right shows just 0.44 MiB. Both users started together.”

**2    Select Finish both, then open Sharing and latency.**

“Across five races, A saved about a second and a half. B waited almost thirteen seconds longer. In a separate continuous test, the router split capacity almost equally between connections. A owned eight of them.”

**3    Open Short requests, then compare 1, 2, 4 and 8 connections.**

“Even C started waiting for several responses at once. Two connections gave A nearly the same finish time as eight. For shared access, I would keep the eight requests on one connection.”

### Questions to expect

**Did the experiment prove that QUIC is unfair?**

Parallel TCP connections produced a similar split. The evidence concerns connection count on this particular router. One QUIC connection carrying eight streams shared the link much more evenly.

**Why can a user’s rate nearly double while their file time barely improves?**

A’s biggest advantage comes while B is active. With one connection each, B finishes quickly and A then has the link to itself. For a fixed 34 MiB total, the last finish depends heavily on the total useful rate.

**What would you test next?**

Give A and B separate client addresses and compare a per-host scheduler with this per-flow setup. Keep the files, release times and checks fixed. That would directly test whether a router can protect B as A adds connections.

> **The conclusion to defend**
>
> A router can share bandwidth evenly among connections while people receive very different service. On this testbed, multiplexing eight requests on one QUIC connection kept the two large users close to an even split and kept the small requests responsive.

*Class demonstration    /    Open output/parallel-download-race.html locally    /    Figures 5 to 11*

<a id="p20"></a>

## 20 · The paper behind the experiments

**Reading    /    References**

Manzoor and colleagues asked how connection count affects competing web clients. Their Figure 7 motivated our simultaneous-download test. [1]

On a 7 Mbit/s path, one Google QUIC v39 connection roughly matched two HTTP/2 TCP connections in their test. We adapted the method to IETF QUIC on a 10 Mbit/s path. We held eight HTTP/3 requests fixed, varied their grouping and measured a third client. Their numerical result was specific to that earlier implementation.

### Papers and measurement methods

[1] [Manzoor et al.   /   Is There a Case for Parallel Connections with Modern Web Protocols?](https://dl.ifip.org/db/conf/networking/networking2018/8B3-1570422313.pdf#page=9)  
IFIP Networking, 2018. Section V-D and Figure 7 compare simultaneous clients.

[2] [Liu, Gong and Shenoy   /   On the Impact of Concurrent Downloads](https://informs-sim.org/wsc01papers/177.PDF)  
Winter Simulation Conference, 2001. Section 4.1 motivates the equal-flow model.

[3] [Langley et al.   /   The QUIC Transport Protocol](https://courses.cs.duke.edu/compsci514/cps214/current/readings/QUIC-sigcomm2017.pdf#page=7)  
SIGCOMM, 2017. Connection setup motivated separate setup and delivery timing.

[4] [Kakhki et al.   /   Taking a Long Look at QUIC](https://www.ccs.neu.edu/home/amislove/publications/QUIC-IMC.pdf#page=7)  
IMC, 2017. Section 5.1 and Figure 4 motivated the mixed TCP and QUIC baseline.

[5] [Jain, Chiu and Hawe   /   A Quantitative Measure of Fairness and Discrimination](https://www.cs.wustl.edu/~jain/papers/ftp/fairness.pdf)  
DEC Research Report TR-301, 1984. The fairness index used on page 6.

### Transport and queue standards

[6] [RFC 8290   /   Section 3   /   FQ-CoDel](https://www.rfc-editor.org/rfc/rfc8290.html#section-3)  
How flow classification and queue scheduling work.

[7] [RFC 9000   /   Section 5.1   /   QUIC connection IDs](https://www.rfc-editor.org/rfc/rfc9000.html#section-5.1)  
How endpoints associate packets with a connection.

[8] [RFC 9308   /   Section 4.1   /   Using QUIC streams](https://www.rfc-editor.org/rfc/rfc9308.html#section-4.1)  
Multiplexing requests on the same connection.

[9] [RFC 9113   /   Section 5   /   HTTP/2 streams](https://www.rfc-editor.org/rfc/rfc9113.html#section-5)  
Multiple streams can share a TCP connection.

[10] [RFC 9114   /   Section 3.3   /   HTTP/3 connection reuse](https://www.rfc-editor.org/rfc/rfc9114.html#section-3.3)  
Guidance on opening connections to the same endpoint.

[11] [RFC 9002   /   Section 6.2   /   QUIC loss detection](https://www.rfc-editor.org/rfc/rfc9002.html#section-6.2)  
What the probe timeout means.

[12] [RFC 8289   /   CoDel](https://www.rfc-editor.org/rfc/rfc8289.html)  
Why persistent queue delay matters.

[13] [RFC 3168   /   Explicit Congestion Notification](https://www.rfc-editor.org/rfc/rfc3168.html)  
How a router can signal congestion by marking packets.

*Reading guide    /    Select a blue title to open its source. All measurements in this report are local.*
