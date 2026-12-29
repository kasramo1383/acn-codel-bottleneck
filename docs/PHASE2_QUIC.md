# Phase 2 · TCP and QUIC at an AQM bottleneck

Status: design fixed and campaign run (2026-12-20). Results are in [PHASE2_RESULTS.md](PHASE2_RESULTS.md).
Drafted by Nima (traffic server × offered load) with Claude; the settings below are proposals for the
team to confirm in the [Phase 2 decision table](#phase-2-decisions).

## Why this question

Phase 1 showed that CoDel at our own bottleneck cuts the short-download p95 about 12x (1977 → 165 ms)
at no measurable bulk-throughput cost ([Phase 1 results](PHASE1_RESULTS.md)). Two limits of that study
point to Phase 2:

1. **Only TCP.** A large and growing share of web traffic now uses QUIC (HTTP/3), a user-space
   transport over UDP with its own handshake, loss recovery, and congestion control implementation.
   Whether an AQM result for TCP carries over to QUIC is not obvious.
2. **A 0.124 ms RTT.** With a near-zero RTT, handshakes and slow start cost nothing, so the
   transport differences that matter for short downloads could not appear.

Phase 2 keeps the Phase 1 bottleneck (10 Mbit/s HTB, 100-packet leaf queue, owned router), adds a
realistic RTT, runs both transports through it, and adds FQ-CoDel as the third queue discipline.

**Research question.** At a shared 10 Mbit/s bottleneck with a ~47 ms base RTT, how do drop-tail,
CoDel, and FQ-CoDel affect (a) the completion time of short HTTPS downloads over TCP + TLS 1.3 vs
QUIC, and (b) how a TCP bulk flow and a QUIC bulk flow share the link?

## Papers and how they shape the design

Each student must study at least one project paper per phase. These two are the Phase 2 papers.

**Langley et al., "The QUIC Transport Protocol: Design and Internet-Scale Deployment", ACM SIGCOMM
2017, [doi:10.1145/3098822.3098842](https://doi.org/10.1145/3098822.3098842).** Google's design and
deployment paper. Relevant points:

- QUIC combines the transport and cryptographic handshakes. A first connection takes 1 RTT; a
  repeat connection can send data in 0-RTT. TLS over TCP needs 2–3 RTTs (§3.1, Fig. 7: "TCP/TLS
  trends upwards linearly [with RTT], while QUIC stays almost flat").
- Loss recovery (§3.4): every QUIC packet, including retransmissions, carries a new packet number, which
  removes TCP's retransmission ambiguity. ACKs carry the receiver's ACK delay. The paper notes that in
  TCP "the loss of a retransmitted segment is commonly detected via an expensive timeout".
- Congestion control (§3.6): Google ran CUBIC for both TCP and QUIC, so performance differences are
  attributed to the protocol machinery rather than the controller.
- It reports latency gains mostly at high RTT and in the tail, and says handshake latency is "well under
  20%" of search latency (§6.2).

*How it informs us.* We compare **full handshakes on both sides** (no 0-RTT, no TLS resumption), so the
handshake gap we expect is exactly one RTT. Both transports use **CUBIC**, following the paper's own
methodology. We record the handshake time separately from the body time so a latency difference can be
attributed to the handshake or to data delivery. On a loaded drop-tail link, each RTT includes the
standing queue, so the one-RTT handshake saving should grow with queue delay. AQM shrinks that queue.

**Kakhki et al., "Taking a Long Look at QUIC", ACM IMC 2017,
[doi:10.1145/3131365.3131368](https://doi.org/10.1145/3131365.3131368).** An independent emulation study
of Google QUIC against TCP. Relevant points:

- Methodology (§3.2): network emulation on a separate router, not on an endpoint, because local
  `tc`/`netem` causes "bursty traffic" and lets the sender see local drops. Bandwidth caps use token
  buckets; the authors checked that queue and bucket settings favour neither protocol; at least 10
  measurements per scenario.
- Fairness (§5.1, Table 4, Fig. 4): on a 5 Mbit/s, 36 ms RTT, 30 KB-buffer drop-tail bottleneck, "QUIC
  is unfair to TCP ... and consumes approximately twice the bottleneck bandwidth of TCP", even though
  both use CUBIC. Changing the buffer size "did not [have] any significant effect on fairness". The
  cause found by instrumentation was that QUIC grew its window more aggressively.
- Small objects (§6): QUIC's gain for small objects comes mainly from the faster handshake.
- Pitfalls: QUIC is sensitive to packet reordering. Results depend on implementation details that change
  between versions, so versions must be pinned and reported.

*How it informs us.* Kakhki et al. varied buffer *size* but never the queue *discipline*. [Rüth et al. (TMA 2019)](https://www.comsys.rwth-aachen.de/fileadmin/papers/2019/2019-rueth-ccfness.pdf)
and [Kunze et al. (IEEE TNSM)](https://www.comsys.rwth-aachen.de/fileadmin/papers/2019/2019-kunze-ccwild-tnsm.pdf) did compare drop-tail, CoDel, and FQ-CoDel, but for TCP
traffic from content providers. (We found these two papers after the campaign; they did not shape the
hypotheses.) Our question is the combination: does an AQM (CoDel) or flow queuing (FQ-CoDel) change
TCP/QUIC sharing? We
copy their methodology where it applies. Shaping and delay sit on the two routers, never on the end
hosts. Delay is on a different router from the bottleneck, without jitter, so netem never reorders. We
run TCP-vs-TCP and QUIC-vs-QUIC controls, pin the QUIC implementation (aioquic 1.10.0) and Linux
kernel (6.8), and check that the settings let either protocol fill the link alone.

## Hypotheses (written before the main campaign)

- **H1 (handshake).** On an idle path QUIC completes a 64 KiB download about one RTT faster than
  TCP + TLS 1.3. Under a drop-tail standing queue the gap widens, because each handshake round trip
  carries the queueing delay.
- **H2 (AQM carries over).** CoDel reduces the short-download tail for *both* transports by a similar
  factor, because the dominant delay is the standing queue built by the bulk flow, whichever transport
  sends it.
- **H3 (fairness).** At drop-tail, a QUIC bulk flow takes more than half of the bulk goodput against a
  TCP bulk flow (Kakhki et al.). CoDel, which signals all flows through one queue, does not restore
  parity by design. FQ-CoDel's per-flow round robin does.
- **H4 (isolation).** Under FQ-CoDel, short downloads of either transport complete close to their
  idle-path time, whatever the bulk transport.
- **H5 (ECN, added after the main campaign, written before its runs).** With ECN-marking CoDel, TCP
  receives marks while aioquic's non-ECN-capable packets are still dropped. TCP therefore avoids loss and
  should gain bulk share against QUIC.

Five smoke runs preceded the main campaign (idle, drop-tail, and CoDel with both bulk flows). They were
used to debug the harness (pitfalls below) and are not part of the results. H3's CoDel prediction was
written before any CoDel fairness data existed. The mechanism ablation (pacing, NewReno) was added after
the main campaign showed the drop-tail imbalance.

## Testbed

The Phase 1 four-namespace route is unchanged: `acn-server → acn-owned → acn-unowned → acn-client`
([TOPOLOGY.md](TOPOLOGY.md)). `scripts/phase2-net.sh` applies the Phase 2 profile on top of it.

![Phase 2 testbed topology](img/phase2-topology.svg)

| Setting | Phase 1 | Phase 2 | Why |
| --- | --- | --- | --- |
| Host | WSL2, kernel 5.15 | Ubuntu 24.04 VM (QEMU/HVF on macOS), kernel 6.8.0, 4 vCPU | Docker Desktop's kernel has no `codel`/`fq_codel` |
| Bottleneck | HTB 10 Mbit/s on `acn-owned:to-unowned` | same | continuity |
| Leaf queue | `pfifo limit 100` / `codel limit 100 noecn` | + `fq_codel limit 100 noecn` | flow isolation as third policy; equal 100-packet limit |
| Base RTT | 0.124 ms | `netem delay 20ms` each way on `acn-unowned` (to-client, to-owned); idle ping 42–50 ms, ~47 ms mean | realistic WAN RTT, like Kakhki's 36 ms; delay on a different router from the bottleneck |
| Offloads | default (TSO/GSO/GRO on) | off on all six veths | see pitfall 1 below |
| TCP | CUBIC, `tcp_ecn=2` | CUBIC (HyStart on), `tcp_ecn=0`, `tcp_no_metrics_save=1`, metrics flushed per run | no ECN on either transport; no cached ssthresh between connections |
| QUIC | – | aioquic 1.10.0, CUBIC, 1472-byte datagrams (1500-byte packets), PMTUD off, pacing on (aioquic default) | same packet size as full TCP segments |
| UDP buffers | – | `rmem/wmem_default` 4 MiB | no endpoint socket drops (checked per run) |

**Bufferbloat scale.** A 100-packet queue of 1500-byte packets drains in 120 ms at 10 Mbit/s, about
2.5x the base RTT. The bandwidth-delay product is about 59 KB (39 packets).

## Workload

Both transports speak HTTPS with the same certificate: HTTP/1.1 over TLS 1.3 over TCP, and HTTP/3 over
QUIC. Every short download opens a fresh connection with a full handshake on both sides: TLS has no
session cache and QUIC has no 0-RTT. `TCP_NODELAY` is set on both TCP endpoints, as production HTTPS
stacks do.

| Item | Setting |
| --- | --- |
| Short downloads | 100 per run, 64 KiB each, open loop, one every 0.5 s from t = 10 s to 59.5 s. **Even *i* over TCP, odd *i* over QUIC**: both transports sample the same queue in the same run, 0.5 s apart. |
| Short timeout | 10 s (failures reported separately and in a timeout-penalized p95) |
| Bulk download | starts at t = 0, the server sends for 70 s as fast as the transport allows |
| Bulk mixes | `tcp`, `quic`, `tcp+quic` (main), `tcp+tcp`, `quic+quic` (fairness controls), `none` (idle baseline) |
| Measurement window | 10–60 s for goodput and queue statistics |

**Matrix.** 3 queue policies × 3 main bulk mixes × 5 repetitions = 45 runs; 3 × 2 controls × 3
repetitions = 18 runs; idle baseline 3 runs. That is **66 runs**, in randomized order within each
repetition block (seed 2026, `plan.json`).

**Follow-up experiments** (same profile; bulk 1 TCP + 1 QUIC; randomized within repetition blocks):
- **Mechanism ablation:** 21 runs. Variants are QUIC pacing off, TCP paced by `fq` on the server egress,
  and NewReno on both transports, plus baselines.
- **ECN:** 16 runs. CoDel and FQ-CoDel, each with `noecn` and `ecn` leaves; `tcp_ecn=1` on both TCP
  endpoints in the `ecn` runs.

```bash
sudo ~/venv/bin/python -m phase2.campaign plan-ablation --campaign results/phase2-<date>-ecn \
    --qdiscs codel,fq_codel --variants ",ecn" --reps 4 --seed 2029
```

## Measurements per run

- **Client** (`short.jsonl`, `bulk*.json`): per short request the schedule, lateness, time to TCP
  connect, time to secure connection (TLS or QUIC handshake complete), time to response headers, and
  completion time (request start to last body byte). For TCP, `syn_retrans` from the client's TCP_INFO.
  For QUIC, client-side packets sent, packets declared lost, and PTO expiries. Bulk goodput in 0.1 s bins.
- **Server** (`server-{tcp,quic}.jsonl`): per request the sender-side loss counters. For TCP, TCP_INFO
  `total_retrans` read after the client's FIN, when all data is acknowledged. For QUIC, aioquic recovery
  counters.
- **Router** (`qdisc-samples.jsonl`): `tc -s -j qdisc` on the bottleneck every 0.25 s, giving backlog,
  drops, and bytes sent.
- **Kernel counters** (`run.json`): `/proc/net/{snmp,netstat}` deltas in the server and client
  namespaces (TCP retransmissions, SYN retransmissions, UDP buffer errors), and server CPU time.

**Run acceptance** (`phase2/analyze.py`). A run is valid when all clients exit cleanly, no short request
starts more than 100 ms late, every bulk flow ends normally, no UDP socket-buffer error occurs, all 100
requests are recorded, and, when bulk is present, the bottleneck leaf queue drops packets during
10–60 s (the queue under test is the one regulating the flows). Link utilization is reported, not gated.
A draft rule required ≥ 9 Mbit/s as in Phase 1; it was replaced during analysis because at this RTT a
single flow under CoDel cannot fill the link, and that is a result ([results](PHASE2_RESULTS.md#what-was-run)).

**Metrics.** Short-download p50/p95/p99 per transport over successful requests (nearest rank, as in
Phase 1), timeout-penalized p95, and failure count. Bulk goodput per flow over 10–60 s, the QUIC share
`quic / (tcp + quic)`, and Jain's index. Queue delay = sampled backlog × 8 / 10 Mbit/s (median and p95
over 10–60 s). Leaf drops over the window. Cell values are the median and min–max of per-run values,
as in Phase 1.

## Measurement pitfalls found while building the harness

Kakhki et al. stress that emulation studies of QUIC are easy to get wrong. We hit four such problems
during smoke testing. Each would have biased the comparison, and each is fixed and documented here.

1. **Segmentation offload vs a packet-count queue.** With TSO/GSO on, Linux TCP hands the veth
   64 KB super-packets that cross the routers unsplit. `pfifo limit 100` then counts each as *one*
   packet, so TCP effectively gets a buffer many times larger than QUIC's (aioquic sends
   individual datagrams). Offloads are now off on every link.
2. **Timing QUIC connection teardown.** The first idle smoke run showed QUIC short downloads
   at 578 ms versus 327 ms for TCP. A server-side qlog showed the last byte delivered around 190 ms.
   The client had been timing `connect()`'s context exit, which waits out the RFC 9000 closing period
   (3 × PTO, about 350 ms). Completion time is now request start to last body byte for both transports,
   and teardown is recorded separately (`teardown_ms`).
3. **Nagle and the TLS Finished record.** In the idle check, TCP's request-to-headers time was 2 RTTs
   instead of 1. The server received each request one RTT after the TLS handshake completed: Nagle held
   the small request segment behind the client's unacknowledged Finished record. `TCP_NODELAY` removes
   it (idle TCP p50 282 → 242 ms). Without the fix, TCP would have been charged an extra RTT that
   production stacks do not pay.
4. **aioquic defaults.** aioquic defaults to NewReno, 1200-byte datagrams with path-MTU probing, and an
   initial RTT of 100 ms (RFC 9002 suggests 333 ms). We set CUBIC and 1472-byte datagrams (PMTUD off) to
   match TCP. We keep the 100 ms initial RTT and report it: it makes QUIC's first handshake retransmission
   fire after about 0.3 s, while Linux waits 1 s for a lost SYN.

## How to run

```bash
# on Linux (native or a VM; the kernel needs codel and fq_codel), from the repository root
sudo apt-get install -y python3-venv tcpdump ethtool
python3 -m venv ~/venv && ~/venv/bin/pip install -r phase2/requirements.txt
sudo bash scripts/phase2-net.sh up
sudo ~/venv/bin/python -m phase2.campaign plan --campaign results/phase2-<date>
sudo ~/venv/bin/python -m phase2.campaign run  --campaign results/phase2-<date>   # resumable, ~85 min
sudo ~/venv/bin/python -m phase2.campaign one  --campaign /tmp/try --qdisc codel --bulk tcp+quic --run-id t1
sudo ~/venv/bin/python -m phase2.campaign replace --campaign results/phase2-<date> --run-id <rejected> --reason late_start
sudo ~/venv/bin/python -m phase2.campaign plan-ablation --campaign results/phase2-<date>-ablation   # pacing variants
sudo ~/venv/bin/python -m phase2.campaign plan-ablation --campaign results/phase2-<date>-ablation --qdiscs pfifo --variants both_reno --seed 2028

# analysis (anywhere; matplotlib for plots)
python3 -m phase2.analyze results/phase2-<date> --plots
python3 -m unittest tests.p2_analysis.test_analyze
```

`phase2/server.py --qlog-dir DIR` writes one qlog per QUIC connection for debugging (not used in the
campaign).

## Phase 2 decisions

Same status rules as the [Phase 1 register](PHASE_1.md#decision-register). These are proposals until
their owners confirm them.

| ID | Decision | Proposed setting | Suggested owner | Status |
| --- | --- | --- | --- | --- |
| P1 | Network profile | the testbed table above | Kasra (router × queue) | Proposed |
| P2 | Workload and transports | the workload table above | Nima (server × load) | Proposed, implemented |
| P3 | Short-download metric | completion = start to last body byte; p95 per transport per run; 10 s timeout | Sara (short client) | Proposed |
| P4 | Bulk and fairness metric | goodput 10–60 s per flow, QUIC share, Jain's index | Amirreza (bulk client) | Proposed |
| P5 | Run acceptance | the acceptance rule above | Amirreza | Proposed |
