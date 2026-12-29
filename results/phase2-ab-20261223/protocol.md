# Phase 2 · Two users across three queues

This separate campaign excludes client C entirely. It reruns all shared conditions including FQ-CoDel. Keep the 11 s smoke tests in pilot/ separate from the main results in main/.

## Comparisons

Use five blocks with seed 23122028. Within each block randomly order the 13 workload layouts. For each layout run the three policies consecutively in randomized order. Reset HTB, the leaf and the endpoint TCP metrics for every run. Compare policies for the same layout in the same block. Compare connection counts within the same block and policy. Report medians of run measurements, ranges and paired changes. No effect size or measured rate determines whether a run qualifies.

- Continuous sharing uses 70 seconds of A and B traffic. Count only body bytes in seconds [10, 60). A uses HTTP/1.1 over 1, 2, 4 or 8 TCP connections with one active request each, or HTTP/3 with eight requests spread evenly over 1, 2, 4 or 8 QUIC connections. An additional one-stream QUIC control keeps A on a single connection.
- File races use eight numbered 4 MiB objects over 1, 2, 4 or 8 QUIC connections for A and 2 MiB over one TCP connection for B. Measure until the last byte for each user. Check the content and length.
- B always uses HTTP/1.1 over one TCP connection. Both complete full handshakes before the common GET release. No short workload and no solo run.

Use the Phase 2 10 Mbit/s HTB, 100-packet leaf, ECN off, CUBIC, disabled offloads and 20 ms netem delay per direction. Compare pfifo (drop-tail), codel and fq_codel. Check both work and router coverage, process exits, socket errors, unique connections, client and server bytes, and GET launches within 100 ms of release. Keep technical failures and repeat their slots separately. Review long delays and idle gaps as outcomes.

For continuous tests compare A and B body goodput, A share, Jain fairness per user and per connection. For races compare A time saved, B extra time and the sum of waits. Include router throughput, window duration and queue drops. The key contrast is QUIC 1 × 8 versus 8 × 1. Treat the other layouts as controls or follow-up. Do not mix in earlier results with three users.
