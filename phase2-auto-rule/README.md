# A router that finds the heavy user by itself

A starts a big QUIC download on 8 connections, and B arrives 10 seconds later. Four router rules
are compared on the Phase 2 link (10 Mbit/s, about 47 ms RTT, FQ-CoDel with a 100-packet limit,
ECN off). The first three come from `phase2-both-win/`.

| Rule | How the router chooses |
|---|---|
| `connection` | normal FQ-CoDel: one queue per connection |
| `person` | one queue per receiver IP address |
| `background` | A's server labels its packets, and labelled packets wait |
| `automatic` | the router counts the bytes sent to each address and makes heavy users wait |

The automatic rule (`auto-rule.sh`) uses `nftables` to count per receiver address. After 4 MiB, the
router marks that person's packets, and `tc` puts them in the slow line, which has 5% guaranteed.
Five quiet seconds remove the counter. Inside each line there is one queue per person.

A is labelled "background" in every run, but only the `background` rule reads the label.

## Results

All 16 runs in `results/main` passed the checks. These are Figures 14 and 15 in the meeting report.
Finish times are medians of three runs, with the lowest and highest in brackets, counted from each
person's own start. The share is one run per rule, from 5 to 20 s after B arrives.

| Rule | A finishes 32 MiB | B finishes 2 MiB | A's share if B keeps downloading |
|---|---|---|---|
| connection | 31.0 s (31.0–31.0) | 16.1 s (15.9–16.4) | 89% |
| person | 31.1 s (31.0–31.3) | 3.8 s (3.7–3.8) | 51% |
| background | 31.1 s (31.1–31.5) | 2.1 s (2.0–2.1) | 9% |
| automatic | 31.2 s (31.1–31.7) | 2.1 s (2.0–2.1) | 51% |

`results/check` holds two earlier runs that only tested the counters. They are not in the table.

## Limits

- The 4 MiB limit is one choice. Other limits were not tested.
- The counter only resets after five quiet seconds, so a light but constant user, such as a video
  call, would also pass 4 MiB in time and move to the slow line.
- A person is one IP address. People behind a shared address count as one.
- If both start together, neither has a history, so the rule cannot tell them apart at first.

## Run it again

Inside the VM, from the repository root:

    sudo bash scripts/phase2-net.sh up
    sudo ~/venv/bin/python phase2-auto-rule/run.py --files 3 --shares 1 --out phase2-auto-rule/results/new
    python3 phase2-auto-rule/analyze.py phase2-auto-rule/results/new

This is 16 runs, about 10 minutes. Do not run them in parallel: they share one link.
