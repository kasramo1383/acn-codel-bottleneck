# Can eight parallel downloads slow down a neighbor without saving you time?

**Phase 2 experiment proposal · Packet Networks & End-to-End Protocols**

Run the same eight HTTP/3 requests twice. Put all eight streams on one QUIC connection, then give each stream its own connection and UDP source port. A second user downloads over a single TCP connection. Which user finishes sooner, and how much extra time does the other spend waiting?

I would use the timed test below as the main study and the two-file race as the classroom demonstration. Keep the router fixed. This is a transport and resource allocation question, with a latency measurement for a third client. It fits items 1, 4 and 8 on the course slide. All new settings are drafts. No new shaped-link results are claimed.

## The paper to reproduce

Read [Manzoor et al., *Is There a Case for Parallel Connections with Modern Web Protocols?*, IFIP Networking 2018, §V-D and Figure 7](https://dl.ifip.org/db/conf/networking/networking2018/8B3-1570422313.pdf#page=9). Two clients loaded large images through a shared 7 Mbit/s link. The authors compared one Google QUIC connection against one HTTP/2 connection, two parallel HTTP/2 connections and four HTTP/1.1 connections. Their QUIC v39 implementation matched the two-connection case, and the four-connection client took more bandwidth.

**Borrow the competition and the throughput timeline.** Here the same HTTP/3 implementation appears on both sides of the main comparison, the number of requests stays at eight, and the competing user stays on TCP. The experiment adapts their method to IETF QUIC, one server, the existing 10 Mbit/s lab and a different workload. Their old QUIC congestion controller emulated two TCP connections. Its numerical result is specific to that implementation.

### What changes when the client opens another stream?

- A **request** consumes one HTTP/3 request stream. One QUIC **connection** can carry many concurrent streams. A connection can use multiple connection IDs over its lifetime. The IDs help endpoints identify the connection, including when addressing changes. Each stream has its own stream ID within that connection. [RFC 9114 §4.1](https://www.rfc-editor.org/rfc/rfc9114.html#section-4.1) and [RFC 9000 §5.1](https://www.rfc-editor.org/rfc/rfc9000.html#section-5.1)
- On this single stable path, streams in a QUIC connection share the congestion controller. They can still be flow-controlled individually and together. HTTP/2 also multiplexes requests over one TCP connection. A gap in TCP's ordered byte stream can delay all HTTP/2 streams, while QUIC allows delivery on another unaffected stream. [RFC 9002 §7](https://www.rfc-editor.org/rfc/rfc9002.html#section-7), [RFC 9000 §4](https://www.rfc-editor.org/rfc/rfc9000.html#section-4) and [RFC 9113 §5](https://www.rfc-editor.org/rfc/rfc9113.html#section-5)
- Default FQ-CoDel hashes the protocol, two addresses and two ports. A new HTTP/3 stream on an unchanged UDP path gets the same classification. Distinct connections can share a UDP socket in some implementations. Use separate ports here and record them. Even distinct five-tuples can collide in the hash. [RFC 8290 §3](https://www.rfc-editor.org/rfc/rfc8290.html#section-3) and [RFC 9308 §4.1](https://www.rfc-editor.org/rfc/rfc9308.html#section-4.1)
- HTTP/3 generally recommends reusing a connection to a given IP and port. Eight separate HTTP/3 connections are a deliberate experimental control. The repo's TCP side uses HTTP/1.1 and closes after each response. A general claim about multiplexed TCP would require an HTTP/2 arm. [RFC 9114 §3.3](https://www.rfc-editor.org/rfc/rfc9114.html#section-3.3) and [RFC 9112 §9.4](https://www.rfc-editor.org/rfc/rfc9112.html#section-9.4)

## What is already established

**Archived lab measurements.** I recalculated the following from the [Phase 2 logs](../../results/phase2-20261220/runs) and checked them against [runs.csv](../../results/phase2-20261220/runs.csv). Each entry is the median of the per-run statistic. All cells include the same scheduled short downloads. The two bulk clients were logical workloads sharing one client IP.

| FQ-CoDel bulk traffic | Valid runs | Combined bulk Mbit/s | TCP short p95 | QUIC short p95 |
| --- | ---: | ---: | ---: | ---: |
| One TCP | 5 | 7.062 | 261.1 ms | 220.1 ms |
| Two TCP | 3 | 7.314 | 329.1 ms | 311.2 ms |
| One QUIC | 5 | 6.678 | 260.0 ms | 220.3 ms |
| Two QUIC | 3 | 7.327 | 329.3 ms | 306.0 ms |
| One TCP and one QUIC | 5 | 7.450 | 328.0 ms | 307.5 ms |

In the mixed pair, QUIC took **51.65%** of bulk goodput (range 51.03–51.78%). TCP received **3.602 Mbit/s** (3.586–3.628). Median Jain fairness was 0.9989. Across the one- and two-QUIC cells, the short TCP tail changed by 69.3 ms even though the two bulk QUIC flows split their traffic almost exactly equally. This motivates measuring both fairness and short delays. None of these runs held the competitor constant while one client changed its parallelism.

**Local functionality check.** [parallel_smoke.py](parallel_smoke.py) uses the repo's unmodified HTTP/3 client and server classes with the pinned aioquic 1.10.0. On loopback each layout below returned eight HTTP 200 responses of 64 KiB, totaling 524,288 bytes. I checked the number of server connections, distinct client UDP ports, and request stream IDs within each connection. In the one-connection case the stream IDs were 0, 4, 8, 12, 16, 20, 24 and 28. In the eight-connection case each connection used stream 0. A separate check returned eight concurrent time-limited bulk responses on one connection. All 40 client byte counts matched the server logs.

To repeat from the repository root, use Python 3.12 with [the pinned packages](../../phase2/requirements.txt) and OpenSSL 3 or newer on the path.

```bash
python3 docs/phase2-review/parallel_smoke.py
```

The check binds only to loopback, uses a temporary certificate and removes its temporary files. It measures neither sharing nor speed. The extra bulk request duration is only for a quick code check.

## Experiment 1 · How many shares does one user get?

Reuse the [existing testbed](../PHASE2_QUIC.md#testbed) and [router script](../../scripts/phase2-net.sh). Fix HTB at 10 Mbit/s, baseline RTT around 47 ms, FQ-CoDel with a 100-packet limit, ECN off, segmentation offloads disabled and CUBIC on both sides. Linux TCP and aioquic can still differ in pacing and loss recovery.

**A** runs a download manager. **B** keeps one HTTP/1.1 over TLS/TCP download backlogged. **C** makes the current 100 fresh 64 KiB requests, alternating TCP and QUIC every 500 ms from 10 to 59.5 s, with a 10 s timeout. A and B send for 70 s. Count application bytes received during **[10, 60) s**. In this test the senders always have more data, so it answers a sharing question. File completion is measured in Experiment 2.

| A's protocol | Connections × concurrent requests per connection | Purpose |
| --- | --- | --- |
| HTTP/3 | 1 × 1 | Original one-versus-one reference |
| HTTP/3 | **1 × 8** | Add streams while keeping one congestion controller |
| HTTP/3 | 2 × 4, 4 × 2 | Change connections while keeping eight requests |
| HTTP/3 | **8 × 1** | Keep eight requests and use eight distinct UDP ports |
| HTTP/1.1 + TLS | 1 × 1, 2 × 1, 4 × 1, 8 × 1 | Check how parallel TCP behaves with the existing server |

**Compare HTTP/3 1 × 8 with 8 × 1 first.** Compare 1 × 1 with 1 × 8 to isolate the effect of adding streams on one connection. Compare TCP 1 × 1 with TCP 8 × 1 separately. A difference between HTTP/1.1 and HTTP/3 alone cannot isolate the transport. If you want a direct multiplexing comparison, add HTTP/2 over one TCP connection with eight streams, and match the HTTP/3 server's scheduling and request sizes.

**Time budget.** Start with HTTP/3 1 × 1, 1 × 8 and 8 × 1 plus TCP 1 × 1 and 8 × 1. Five randomized blocks give **25 runs**. The complete sweep has nine cases and **45 runs**, roughly an hour at the previous lab pace. Rerun the baselines in each block. Use a recorded seed and the same C schedule within a block. Alternate which short transport goes first across blocks. Inspect per-block changes and report medians and ranges rather than treating 100 requests as independent repetitions. If time allows, repeat the two key HTTP/3 cases against a single QUIC B to test sensitivity to B's stack.

### How to judge the result

1. **Count users first.** Sum all of A's useful bytes once, likewise for B, and convert each sum to Mbit/s over 50 s. Plot `A / (A + B)`, B's absolute goodput and total bulk goodput. Keep C outside this denominator because it has intermittent demand. Report its own performance below.
2. **Measure harm in the same block.** For HTTP/3 report B's goodput in 8 × 1 divided by its goodput in 1 × 8. Report C's change in p95 milliseconds separately for TCP and QUIC, with failure counts and timeouts charged at 10 s in a second p95. Each transport has 50 samples per run, so nearest-rank p95 is observation 48. A stable p95 alongside falling B throughput is a meaningful result.
3. **Show the difference between flow and user fairness.** Under ideal equal service to fully backlogged, separately classified flows, A with `k` flows gets `k/(k+1)` of the two users' service. At eight versus one, every flow can be equal (Jain = 1) while A gets 88.9% and B 11.1%. Jain over the two user totals is then only 0.623. [Liu, Gong and Shenoy, *On the Impact of Concurrent Downloads*, §4.1](https://lass.cs.umass.edu/papers/ps/WSC01.pdf) motivates this reference. Real goodput can differ through idle queues, losses, overhead, pacing, sparse-flow treatment and collisions.

## Experiment 2 · Two users press Download together

**Give A a 32 MiB file and B a 2 MiB file.** Pre-establish connections and release all GETs together from a shared clock. A requests the same eight non-overlapping 4 MiB parts on one HTTP/3 connection or eight separate ones. B makes one TCP GET. Omit C for the first race so the two finish times are easy to interpret. Keep the link settings from Experiment 1. Repeat the two cases in five randomized pairs, for **10 runs**. Two further TCP cases, one 32 MiB GET and eight 4 MiB GETs over separate connections, give an optional comparison.

Time each job from the common release to its last required body byte. Record first byte, each part's end, last part, verified unique bytes and failures. Plot cumulative bytes delivered to each client over time and mark each finish. Use the same files and no compression. For actual ranges, verify `206` and `Content-Range`, offsets and reconstructed content. Alternatively serve eight deterministic numbered objects and label them as chunks. [RFC 9110 §14](https://www.rfc-editor.org/rfc/rfc9110.html#section-14)

**Idealized prediction for the class.** Suppose a 10 Mbit/s link carries only useful bytes, stays full, gives each active flow an equal rate immediately and redistributes capacity instantly. Ignore startup, loss and overhead. While B receives 2 MiB, A gets `2k` MiB, at most 16 MiB here. B always finishes first. A then takes the full link. By A's last byte the same 34 MiB has crossed the link in every case.

| A's connections for eight requests | B's time | A's time | B's slowdown vs one |
| ---: | ---: | ---: | ---: |
| 1 | 3.36 s | 28.52 s | 1× |
| 2 | 5.03 s | 28.52 s | 1.5× |
| 4 | 8.39 s | 28.52 s | 2.5× |
| 8 | 15.10 s | 28.52 s | 4.5× |

The times come from `B = 2(k+1) × 2²⁰ × 8 / 10⁷` seconds and `A = 34 × 2²⁰ × 8 / 10⁷` seconds. **These are model values.** In the archive one QUIC bulk flow with C used about 83% of the link. Several connections could use spare capacity and improve A's actual time. Record total delivered rate and add A-alone 1 × 8 and 8 × 1 runs if A speeds up. Another explanation is a slow final chunk. Inspect the part completion times before attributing the result to congestion control.

### What to show in class

Ask the audience to predict both finish times. Play the one-connection and eight-connection races on the same time axis, then show the measured changes in seconds for A and B in all five pairs. Finish with B's steady goodput and C's p95 from the timed test. If the manager saves A little time but costs B seconds, prefer one multiplexed connection. If it saves A substantial time, quantify which part came from higher total utilization and how much B and C gave up. Agree on any acceptable slowdown with the team before collecting data. Five repeats can expose a large effect, but cannot establish that small differences are harmless.

## Optional remedy · Can the router protect B?

Adapt [Høiland-Jørgensen, Täht and Morton, *Piece of CAKE*, IEEE LANMAN 2018, Figure 3](https://arxiv.org/pdf/1804.07617#page=5). The authors compared flow and host isolation using six TCP flows with two sources and four destinations. Repeat A's 1 × 8 and 8 × 1 cases with the same CAKE shaper at 10 Mbit/s, one best-effort class, same overhead and ACK filtering settings, changing only [`flows` versus `dual-dsthost`](https://manpages.ubuntu.com/manpages/noble/man8/tc-cake.8.html). This asks whether destination isolation moves B closer to its one-connection baseline while preserving C's p95 and combined throughput.

The current [topology](../../scripts/topology.sh#L62-L71) gives every process destination `10.77.3.2` on a /30. **Use distinct routed destination IPs** for A, B and C in both CAKE modes, and verify them at the bottleneck. More processes on the same address cannot test host isolation. Host fairness approximates user fairness only if each user has one address. Check kernel support first. Use one rate limiter and update [queue sampling](../../phase2/analyze.py#L74-L94) if CAKE replaces the HTB root. Keep this comparison separate from the main FQ-CoDel results.

## Implementation checklist

- [Client](../../phase2/client.py#L79-L168) — `quic_get` creates a connection per call. Open the desired number of [aioquic connection contexts](https://aioquic.readthedocs.io/en/latest/asyncio.html) once, submit all `H3Client.get` calls before awaiting the group, and timestamp each stream's completion independently. Stop the job clock before teardown. For timed flows, retain 100 ms receive bins per request. Keep one process for A in every layout.
- [Server](../../phase2/server.py#L133-L189) — each bulk stream can currently buffer 256 KiB. Bound the total pending data per connection and feed active streams in equal turns with the existing 16 KiB chunks. Check the cap is sufficient to fill the path. Stream large fixed parts incrementally. Avoid queuing the entire file via the current short-object handler.
- [Runner](../../phase2/campaign.py#L130-L156) — record user, connection index, request, stream ID, transport, local and remote addresses and ports, scheduled and actual start, and end reason. Stream IDs repeat across connections. Count sessions with a stable run-local identifier. Keep identities separate from QUIC's rotating connection IDs.
- [Analysis](../../phase2/analyze.py#L98-L213) — the current code groups by transport and computes Jain only for exactly two bulk records. Group first by user. The server repeats one set of connection counters in each stream's row, confirmed by the smoke check. Count these once per connection. Group results by experiment, protocol, connections, requests per connection, B's protocol, policy and block.
- **Validation** — verify all expected sessions and responses, overlapping transfer windows, per-stream progress, exact byte counts for finite jobs, router configuration and rate, CPU headroom, scheduling lateness and UDP socket errors. Record stalled streams and failures. Do not select runs by who wins, observed utilization, or whether the queue dropped a packet. Keep the time-limited and finite-job analyses separate.

## Four readings for the team

The [course plan](../../README.md#references-to-start-with) calls for each person to explain a paper's contribution. The following is one possible split.

| Owner | Reading | Decision it informs |
| --- | --- | --- |
| Nima | [Manzoor et al., Figure 7](https://dl.ifip.org/db/conf/networking/networking2018/8B3-1570422313.pdf#page=9) | Compete simultaneous clients and vary connection count. |
| Amirreza | [Liu et al., §4.1](https://lass.cs.umass.edu/papers/ps/WSC01.pdf) | Aggregate bandwidth per user and plot the equal-flow reference. |
| Sara | [Holzinger et al., IFIP Networking 2025, §V-C and Figure 6](https://networking.ifip.org/2025/images/Net25_papers/1571124971.pdf) | Record per-stream delivery and last-part completion. Their scheduler changes delivery inside one connection. C measures a separate user. |
| Kasra | [Høiland-Jørgensen et al., Figure 3](https://arxiv.org/pdf/1804.07617#page=5) | Distinguish flow isolation from destination-host isolation. |

The [Phase 1 register](../PHASE_1.md#decision-register) stays unchanged. The [Phase 2 table](../PHASE2_QUIC.md#phase-2-decisions) still lists proposals. For a new campaign, Kasra owns P1 (network), Nima P2 (workload), Sara P3 (short metrics), and Amirreza P4 and P5 (user fairness and run checks). The minimum study requires no new routing or queue policy.
