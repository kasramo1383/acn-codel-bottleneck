# Follow-up within Experiments 1 and 2

The primary [campaign protocol](protocol.md) fixes the comparison between one and eight connections. This separate follow-up was planned **after inspecting preliminary primary results**. It uses the two- and four-connection cases from the [design](../../docs/phase2-review/parallel-downloads.md), and repeats both endpoints for a matched comparison. Keep these repeats out of the primary estimates.

## Questions

1. How early does B lose goodput and C see slower downloads as A adds connections?
2. Can two or four connections obtain much of the file-time saving for A with less delay for B than eight connections?
3. How closely do A’s share and B’s completion time track an ideal link that gives every continuously active flow equal service?

## Design

Use [the same acquisition path](../../phase2/parallel/campaign.py), profile, acceptance checks, durations, release, byte checks, metrics and short schedule. The [additional plan](../../phase2/parallel/sweep.py) shuffles 12 cases in each of five blocks using seed 23122027. Its 60 attempts are in a distinct directory and have unique slot names starting with `s`. Complete this batch after the primary and A-only controls. For each of 1, 2, 4 and 8 connections run all three workloads below.

- Continuous HTTP/3 traffic from A with exactly eight concurrent requests distributed evenly. Keep B on one TCP connection and include C.
- Continuous HTTP/1.1 traffic from A with one request per connection. Keep the same B and C as above.
- The HTTP/3 file race with A’s same eight numbered 4 MiB objects divided evenly among connections. B gets 2 MiB over one TCP connection. No C.

For each protocol and workload compare each of 2, 4 and 8 with 1 within the same follow-up block. Show medians, ranges, and the five individual paired results. Also compare the intermediate file-time changes to the eight-connection change within each block. The analytical reference for A’s share is `k/(k+1)`. When both files start at the same time and B finishes first, the reference slowdown factor for B is `(k+1)/2` relative to a single connection for A. Neither reference includes protocol overhead, congestion-window dynamics, idle time, or interference from C. Do not select or exclude observations based on agreement with either prediction.
