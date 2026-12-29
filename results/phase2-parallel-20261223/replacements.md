# Follow-up attempt log

The [follow-up protocol](sweep-protocol.md) applies the primary [run checks](protocol.md#checks). A short request must launch within 100 ms of its scheduled start. A late launch changes the traffic offered to the router. A short download that starts on schedule but fails or finishes slowly is a measured outcome.

## Block 4, continuous HTTP/3 with eight connections

**Excluded attempt** `s04-steady-quic8x1-try01`, started 13:36:54 UTC. TCP request `s71` was scheduled for 45.5 seconds after release. Its logged launch offset was +506.474 ms. All 100 scheduled requests completed, but that offset violated the pre-existing 100 ms timing tolerance. The queue sampler also had a 0.554-second gap around that time. The logs do not establish its cause. [Short log](sweep/runs/s04-steady-quic8x1-try01/short.jsonl) · [Router samples](sweep/runs/s04-steady-quic8x1-try01/qdisc-samples.jsonl) · [Run record](sweep/runs/s04-steady-quic8x1-try01/run.json)

**Replacement plan** recorded before the next attempt. After the 60 scheduled runs, repeat this slot with the same block, same alternating request order, same network profile and frozen acquisition source. Keep all attempt directories. The delayed replacement is outside the initial random order. The analysis uses only attempts that pass the same checks.

```bash
sudo ~/venv/bin/python -m phase2.parallel.sweep --out evidence/sweep --retry s04-steady-quic8x1
```

**Accepted replacement** [`s04-steady-quic8x1-try02`](sweep/runs/s04-steady-quic8x1-try02/run.json) ran from 13:59:47 to 14:01:04 UTC after the original sequence. All 100 short downloads completed, the maximum launch offset was +12.843 ms and all checks passed. The [attempt ledger](sweep/checks.csv) has 61 entries for 60 accepted runs. The primary and A-only batches had no exclusions.
