# Can both people win? (trial)

A downloads 32 MiB over QUIC and B downloads 2 MiB over TCP, starting together, on the Phase 2
link (10 Mbit/s, about 47 ms RTT, FQ-CoDel with a 100-packet limit, ECN off). Only the router rule
and A's number of connections change.

| Rule | How the router chooses |
|---|---|
| `connection` | normal FQ-CoDel: one queue per connection |
| `person` | FQ-CoDel with one queue per receiver IP address |
| `background` | packets labelled DSCP 1 (Lower Effort) wait until normal traffic is served, with 5% guaranteed |

A uses 10.77.3.2 and B uses 10.77.4.2 in every run. A's packets carry the label in every run, so
only the router differs.

## Main result: five runs per rule, A on 8 connections

Medians, with the lowest and highest run in brackets. All 15 runs passed the checks
(`results/main`). This is Figure 13 in the meeting report.

| Rule | A finishes | B finishes |
|---|---|---|
| connection | 31.0 s (31.0–31.4) | 16.2 s (14.8–16.5) |
| person | 31.3 s (31.0–31.3) | 3.8 s (3.8–3.8) |
| background | 31.1 s (31.1–31.2) | 2.0 s (2.0–2.1) |

## Trial result: one run per setting (`results/trial`)

The 1-connection rows and the shares have only this one run.

| A's connections | Rule | A finishes | B finishes | A's share while both keep downloading |
|---|---|---|---|---|
| 1 | connection | 32.6 s | 3.8 s | not run |
| 1 | person | 32.5 s | 3.6 s | not run |
| 1 | background | 33.1 s | 2.1 s | not run |
| 8 | connection | 31.0 s | 16.0 s | 88.8% |
| 8 | person | 31.1 s | 3.8 s | 51.1% |
| 8 | background | 31.1 s | 2.1 s | 8.7% |

The share comes from separate 30 s runs, measured from 5 to 30 s.

`results/invalid-first-attempt` is not used. Its `person` filter matched only IP packets, so
FQ-CoDel dropped ARP and traffic stopped after about 30 s. `router.sh` now has an ARP filter, and
`run.py` tests for this before the runs.

## Run it again

Inside the VM, from the repository root:

    sudo bash scripts/phase2-net.sh up
    sudo ~/venv/bin/python phase2-both-win/run.py --rounds 5 --race8 --out phase2-both-win/results/new
    python3 phase2-both-win/analyze.py phase2-both-win/results/new

This is 15 runs, about 9 minutes. Without `--race8` it is all nine settings, 45 runs. Do not run them in parallel: they share one link.
