# Counting per connection or per person: a PIAS-style rule

PIAS (Bai et al., NSDI 2015) moves a connection to a slower line as it sends more, so small files
finish first without anyone knowing the sizes in advance. This test compares a simplified version
with normal FQ-CoDel and with our automatic rule (`phase2-auto-rule/`), which counts per person.

A downloads 32 MiB on 1 or 8 TCP connections. B arrives 10 seconds later and downloads 2 MiB on one
TCP connection. The link is the Phase 2 one: 10 Mbit/s, about 47 ms RTT, ECN off.

| Rule | What it counts | Lines |
|---|---|---|
| `connection` | nothing: normal FQ-CoDel | 1 |
| `pias` | bytes per connection | 4, with limits of 0.25, 1 and 4 MiB |
| `automatic` | bytes per receiver address | 2, with a limit of 4 MiB |

## Results

All 18 runs in `results/main` passed the checks. This is Figure 16 in the meeting report. Times are
medians of three runs, with the lowest and highest in brackets, from each person's own start.

| A's connections | Rule | A finishes 32 MiB | B finishes 2 MiB |
|---|---|---|---|
| 1 | connection | 31.7 s (31.7–31.9) | 3.7 s (3.7–3.8) |
| 1 | pias | 33.7 s (32.6–34.7) | 2.2 s (2.1–2.4) |
| 1 | automatic | 32.5 s (32.2–32.7) | 2.1 s (2.0–2.1) |
| 8 | connection | 30.3 s (30.2–30.5) | 16.0 s (15.8–16.2) |
| 8 | pias | 30.2 s (30.2–31.1) | 8.1 s (7.7–8.3) |
| 8 | automatic | 30.6 s (30.6–32.4) | 2.2 s (2.1–2.2) |

`results/check` holds two earlier runs that tested the PIAS-style rule alone. They are not in the
table. With 8 connections, B took 9.9 s there, slower than in all three main runs.

## The same rule with one shared queue in each line

`results/droptail` and `results/codel`, 12 runs each, all passed the checks. This is Figure 17.
Each line holds one 100-packet queue shared by all its connections, instead of FQ-CoDel.

| A's connections | Rule | A finishes 32 MiB | B finishes 2 MiB |
|---|---|---|---|
| 1 | droptail | 30.1 s (30.0–30.1) | 6.8 s (6.6–7.2) |
| 1 | pias-droptail | 30.1 s (30.1–30.1) | 1.9 s (1.9–2.0) |
| 1 | codel | 31.4 s (31.3–31.5) | 3.5 s (3.2–4.0) |
| 1 | pias-codel | 32.4 s (32.2–32.7) | 2.1 s (2.1–2.1) |
| 8 | droptail | 30.0 s (30.0–30.3) | 16.0 s (12.2–16.4) |
| 8 | pias-droptail | 30.1 s (30.1–30.2) | 5.2 s (4.5–5.5) |
| 8 | codel | 30.2 s (30.1–30.3) | 15.7 s (15.4–17.3) |
| 8 | pias-codel | 30.2 s (30.0–30.6) | 6.0 s (6.0–7.3) |

With 8 connections, B's first MiB took 1.1–1.3 s in every PIAS-style run in the three main sets.
The difference is in B's second MiB, after it joins A's connections in line 3. There B got 1.1–1.3
Mbit/s with FQ-CoDel (one turn in nine), 1.4–1.7 with CoDel and 1.9–2.6 with drop-tail. Line 3 held
about 90 packets with drop-tail, against about 10 with the other two.

The three sets ran one after another, not mixed together.

## This is not the original PIAS

- The original labels packets on the servers. Here the router counts and marks (`pias-rule.sh`).
- The original tunes its limits to data-centre traffic. Our three limits are our own choice, and
  other limits would give other results.
- The original uses strict priority and ECN. Here each lower line has 5% guaranteed, ECN is off, and
  FQ-CoDel runs inside each line. The `droptail` set uses first come, first served, as the original does.
- The original was made for data centres, not to stop one person from opening many connections.

## Run it again

Inside the VM, from the repository root:

    sudo bash scripts/phase2-net.sh up
    sudo ~/venv/bin/python phase2-pias-style/run.py --rounds 3 --out phase2-pias-style/results/new
    python3 phase2-pias-style/analyze.py phase2-pias-style/results/new

This is 18 runs, about 11 minutes. For the other queues, add `--rules droptail pias-droptail` or
`--rules codel pias-codel` (12 runs each, about 7 minutes). Do not run them in parallel: they share one link.
