# Sara: validation and analysis

Read [the shared plan](README.md) first, especially sections 6, 7 and 9.

**Goal.** Turn raw run directories into numbers we can defend: decide which runs are valid, calculate every
metric once and correctly, and produce the tables, figures and results report.

**You own:** `netbench/analysis/`, `tests/analysis/`, `docs/final/RESULTS.md`, `docs/final/findings.json`.

**You do not own:** traffic generation, lab control, or the web interface.

**Prompt to start your agent**

> Read `AGENTS.md`, `docs/final/README.md` and `docs/final/SARA.md`. Implement Sara's part in task order S1 to
> S7 on branch `final/sara`. Edit only the files Sara owns. Work from raw files and never edit anything in
> `results/`. Reproduce the known numbers in S2 before analyzing new data. Use the metric definitions in the
> shared plan and `netbench/core/metrics.py`. Do not claim a cause that the data does not show. Report every
> mismatch instead of adjusting a tolerance.

## Interfaces you provide

```python
# netbench/analysis/__init__.py
def evaluate_run(run_dir) -> dict        # {"accepted": bool, "reasons": [codes], "details": {...}}
def summarize_run(run_dir) -> dict       # one runs.csv row, also for rejected runs
def build(root) -> Path                  # write <root>/analysis/ and return its path
```

`evaluate_run` is used by Amirreza's campaign driver, and `report.json` by Nima's interface. Both functions work
without root, never modify a run directory, and give the same output for the same input.

```text
netbench/analysis/loaders.py      strict readers for the new format
netbench/analysis/legacy.py       read-only adapters for old campaigns
netbench/analysis/acceptance.py   one function per rule in section 9
netbench/analysis/metrics.py      per-run metrics
netbench/analysis/compare.py      cells, paired comparisons, verdicts
netbench/analysis/figures.py      SVG figures
netbench/analysis/report.py       report.json and report.html
```

## S1. Loaders

- Read JSON and JSONL strictly: UTF-8, finite numbers, required keys, supported `version`. Name the file and line
  in every error.
- A missing or broken file makes the run rejected with a reason; it never stops the analysis of other runs. An
  unfinished run (no `run.json`) is listed as such.
- Join short downloads with the server log by transport and ID. Report missing, duplicate and unexpected IDs.
- Queue counters: use the leaf for HTB setups and the root for CAKE. For
  `background`, `automatic` and `pias` sharing, sum all leaves.
  Never add an HTB root to its own leaf. Marks are `ecn_mark` for CoDel and FQ-CoDel, and `marked` for RED. A
  counter that decreases is an error.

## S2. Reproduce known results first

Adapters turn old campaigns into the `runs.csv` columns; columns that do not exist stay empty. This proves that
the new code is right before it judges new data. Put the values below in a test.

| Source | Check | Expected |
| --- | --- | --- |
| `results/phase1-20261203T123542Z/attempts.csv` | owned heavy median p95, drop-tail and CoDel | 1977 and 165 ms |
| same | owned heavy median goodput | 8.500 and 8.494 Mbit/s |
| `results/phase2-cake/report/cake-results.csv` | unowned median p95: drop-tail, CoDel, CAKE 9.5 | 2468, 2567, 117.9 ms |
| same | unowned median goodput: drop-tail, CAKE 9.5 | 8.558 and 8.000 Mbit/s |
| `results/phase2-ecn/attempts.csv` | heavy CoDel median p95, no ECN and ECN | 359.9 and 162.5 ms |
| same | heavy CoDel leaf drops, no ECN and ECN; marks with ECN | 1425 and 25; 1430 |
| `results/phase2-20261220/runs.csv` | one TCP bulk, TCP p95: `pfifo`, `codel`, `fq_codel` | 1194.2, 270.6, 261.1 ms |
| same | one TCP bulk, `codel`: utilization | 0.855 |
| `results/phase2-ab-20261223/main` | FQ-CoDel, 8 QUIC connections: user A share | 88.8 % |
| `phase2-auto-rule/results/main` | 8 QUIC connections, user B file time: `connection`, `person`, `automatic` | 16.1, 3.8, 2.1 s |

- Use accepted runs only and ignore replaced attempts. Compare after rounding to the precision shown.
- The TCP/QUIC campaign used nearest-rank percentiles and the older ones use linear interpolation. Adapters
  reproduce each campaign with **its own** rule. New data uses linear interpolation only.
- `results/phase2-ecn` was captured with packet traces that are not in git, so rerunning its evaluator rejects
  every run. Use the stored `attempts.csv` and `evaluation.json`.
- Old campaigns differ in RTT, traffic, offloads and machine. They may appear next to each other as history,
  never in one statistical comparison.

## S3. Acceptance

- Implement every rule from section 9 under its exact code. Evaluate all rules, not only until the first failure.
- `details` holds the measured value and the limit for each rule, so a reader sees how close a run was.
- Keep all limits in one table at the top of `acceptance.py`, equal to section 9. A test compares the two.
- Rules must not look at completion time, goodput or the hypothesis.
- Before the freeze, plot each limit against the pilot distribution and set the final values. The
  overload run must be rejected.

*Tests:* start from the accepted fixture, break one thing at a time, and expect exactly that code. Include values
exactly on each limit.

## S4. Metrics and comparisons

- Calculate every column in section 7 from raw files. Window rule: include `start <= t < end`. For counters, use
  the first and last sample inside the window and divide by their real time difference.
- `connect_p95_ms` comes from `connected_ms`. `syn_retrans_requests` counts downloads with `syn_retrans > 0`.
- Cells: median, min and max of accepted runs, with the number of runs. A cell with fewer than 5 is marked
  incomplete.
- Paired comparison: subtract baseline from treatment **within each block**, then give the median, min and max of
  the differences.
- Verdict per comparison:
  - `clear`: all block differences have the same sign and the two ranges do not overlap.
  - `consistent`: same sign in all blocks, but ranges overlap.
  - `inconclusive`: anything else.
- With five repetitions, do not report p-values or call a result "statistically significant". Show all points.
- p95 of 100 downloads depends on about five requests. Always show the CDF and the counts over 1 s and 3 s with
  it. Earlier RED data shows why: median p95 rose from 502 to 1166 ms with ECN, while both modes had 29
  downloads over 1 s in total.

*Tests:* hand-calculated small examples for each metric, an empty window, failures in the short downloads, one user
with zero goodput, missing blocks.

## S5. Slow downloads

Answer H4 with per-request data for RTT 0 and 40, separately for each queue:

1. For each download over 1 s, split the time into connection (`connected_ms`), TLS (`secure_ms - connected_ms`),
   waiting for headers, and body.
2. Classify it as `setup` when connection and TLS take more than half of the time, otherwise `transfer`. Mark
   whether a SYN retransmission or a server retransmission was recorded.
3. Give a table of counts and the share of each class. Do not merge the RTT values.
4. State clearly whether the near-zero-RTT finding (setup losses) and the 47 ms finding (transfer recovery) both
   hold, only one holds, or neither does.

A lost SYN and a lost SYN-ACK look the same in the client counter. Say so.

## S6. Figures

SVG with `matplotlib`, one function per figure, fixed file names, units on every axis, all runs as points and the
median as a line. Same color per queue everywhere and readable in grayscale. No figure title may claim more
than the verdict.

| File | Content |
| --- | --- |
| `testbed.svg` | Path, both possible bottlenecks, delay position |
| `p95-by-queue.svg` | Group Q: p95 per queue, heavy and light |
| `cdf-by-queue.svg` | Completion-time CDF for Q heavy |
| `rtt-tradeoff.svg` | Group R with Q: p95 and utilization against RTT |
| `ecn.svg` | Group E: p95, drops and marks |
| `relocation.svg` | Group B: p95 and goodput for the six conditions |
| `queue-location.svg` | Group B: queue delay over time on both routers, one representative run |
| `tcp-quic.svg` | Group T: share and p95 per transport |
| `sharing.svg` | Groups P and S: goodput of users A and B |
| `finish-times.svg` | Group F: finish time of A and B under each rule |
| `slow-downloads.svg` | Result of S5 |

The representative run is the one whose p95 is closest to the cell median. Print its run ID in the caption.

`report.html` is one self-contained file: conditions, accepted and rejected runs, each comparison with table,
figure and verdict, then limitations. Escape all text. The same input gives the same bytes except `generated_utc`.

## S7. Results report

`docs/final/RESULTS.md` follows this structure:

1. Question, scope and the three sides of the answer
2. Testbed, traffic and conditions
3. How runs were validated, with attempts, rejections and reasons
4. Where the queue is: groups Q, R and B
5. How the router signals: group E and the slow downloads
6. Who gets a share: groups T, P, S and F
7. Comparison with our earlier campaigns, and why numbers differ
8. Limitations
9. Conclusion and practical recommendations

- Start each result with its answer and number, then the evidence. Separate **measured**, **likely explanation**
  and **unknown**.
- Write `findings.json` with one sentence, comparison IDs and verdict for each of the three questions; Nima
  displays it.
- The limitations must cover: one machine and virtual links, one bottleneck, 10 Mbit/s, CUBIC only, one QUIC
  implementation, no ECN in QUIC, five repetitions, shared kernel work across namespaces, and RED tested with
  one parameter set.
- Each member reviews the section on their own part and must be able to explain it.
- Verify at the end: a script extracts every number in the tables of `RESULTS.md` and compares it with
  `cells.csv` and `paired.csv`.

## Order and hand-offs

- S1 to S4 need only fixtures and old results. Start immediately.
- Give `evaluate_run` to Amirreza before the pilot, and `report.json` to Nima as early as possible, even with
  few fields filled.
- Write sections 1 to 3 of the report during the campaign. Fill in results only after the final campaign.

## Definition of done

- [ ] All known numbers in S2 are reproduced by tests
- [ ] Every acceptance rule has a test that passes and one that fails
- [ ] One command rebuilds all tables, figures and the report from raw data
- [ ] H1 to H10 each have a number, a range and a verdict, including inconclusive ones
- [ ] No number in the report lacks a source row
