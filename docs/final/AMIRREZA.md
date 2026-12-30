# Amirreza: experiment engine and final campaign

Read [the shared plan](README.md) first, especially sections 5, 6, 8 and 9.

**Goal.** One settings file and one command run any experiment from start to finish, and the final campaign delivers a
complete, trustworthy data set: 41 cells with 5 accepted runs each.

**You own:** `netbench/lab/{__init__,__main__,spec,runner,jobs,cli}.py`, `scripts/acnlab`, `netbench/final/`, their tests
in `tests/lab/` and `tests/final/`, the spec and job fixtures, and `results/final-*`.

**You do not own:** RTT, CPU setup and acceptance rules (Kasra), queue setup and analysis (Sara), traffic, sharing
rules and web (Nima).

**Prompt to start your agent**

> Read `AGENTS.md`, `docs/final/README.md` and `docs/final/AMIRREZA.md`. Implement Amirreza's part in task order A1 to
> A7 on branch `final/amirreza`. Edit only the files Amirreza owns. Reuse the logic in `phase2/campaign.py` instead of
> redesigning it. Write tests with fake commands first. Never run lab commands, start the campaign, or delete results
> without asking me. Stop and report if a measurement contradicts the plan.

## Interfaces you provide

```python
# spec.py
class SpecError(ValueError): ...            # .problems: list[str], each "path: message"
def load_spec(path) -> dict                 # read, validate, normalize
def normalize(raw: dict) -> dict            # validate and fill every default

# runner.py
def run_spec(spec, root, *, run_id=None, campaign=None, cancel=None, on_status=None) -> Path

# jobs.py
def submit(jobs_root, spec, repetitions=1) -> str
def read_job(jobs_root, job_id) -> dict     # job and state together
def list_jobs(jobs_root) -> list[dict]
def request_cancel(jobs_root, job_id) -> None
def work(jobs_root, results_root, run=None, once=False) -> None
```

You call Kasra's `path`, `cpu`, `doctor` and `evaluate_run`, Sara's `qdisc`, and Nima's `traffic` and `sharing`. Their
signatures are in their task files. Until they are merged, use stubs in your tests.

## A1. Spec

- Implement section 5 of the shared plan exactly, including cross-field rules. Collect **all** problems before
  raising, so a user sees them together.
- Reject booleans where numbers are expected, NaN, infinities, unknown keys and duplicate users.
- `normalize(normalize(x)) == normalize(x)` and the input is not modified.
- Use `netbench.cake.plan.rate_bits` for the CAKE rate. It accepts rates below 10 Mbit/s only. For links
  faster than 10 Mbit/s, apply the same whole-bytes-per-second rule in a helper in `spec.py`; do not change
  the existing function.

*Tests:* every row of the field table (lowest, highest, just outside), every cross-field rule, all fixtures,
idempotence, and all 41 cells of the final matrix written out as specs.

*Done when* invalid input can never reach a privileged command.

## A2. Runner

`run_spec` performs exactly one run. Follow `phase2/campaign.py:run_one`, with these steps:

1. Normalize the spec, take the lab lock (`flock`), create the run directory, write `spec.json`.
2. Preflight: namespaces belong to the project, no foreign processes inside, no established connections.
3. `reset_commands()`, `offload_commands()`, `endpoint_commands(spec)`, `path_commands(...)`,
   `sharing.address_commands(spec)`, then `configure_commands(spec)`.
4. Call `verify_path` and `verify_readback`. Any problem ends the run as `failed`.
5. Ping before traffic. Then clear counters by configuring the queue again, and flush TCP metrics.
6. Create a TLS key in a temporary directory outside the results, then `traffic.start_servers(...)`.
7. Set `origin = monotonic() + 2.5`. Start the queue samplers for both routers, the CPU sampler, then
   `traffic.start_clients(...)`.
8. Update `status.json` every second and call `on_status`. Check `cancel` at least twice per second.
9. Wait for clients with a deadline of `duration_s + 60`. Then stop the servers and call `traffic.collect(...)`.
10. Ping after traffic, save counters, write `run.json` last.
11. In `finally`: stop processes, restore endpoint settings, reset queues and netem, and record every cleanup
    error. The lab must be clean after success, failure, timeout, SIGINT and SIGTERM.

The runner **records**. It never decides that a run is accepted, never retries, and never deletes a run.

*Tests with fake subprocesses:* order of steps, cleanup after a failure injected at each step, cancel in every
phase, server that never becomes ready, client timeout, read-back mismatch, no TLS key in the run directory.

## A3. Job queue and worker

- Follow section 8 of the shared plan. Create files with exclusive open or atomic rename. Reject any job ID
  that does not match the pattern, before building a path from it.
- Process jobs by creation time. Hold `flock` on `var/jobs/worker.lock` for the worker's lifetime.
- Before a run, validate again and compare the queue kind with `doctor`. An unsupported queue is a failed job
  with a readable error.
- Cancel sets a `threading.Event` passed as `cancel`. The worker waits for cleanup and only then marks the job
  `cancelled`.
- On start, a job left in `running` by a crashed worker becomes `failed` with `worker_restarted`. Do not resume
  it, and do not touch the lab without checking that it is clean.
- A failed repetition stops the job and keeps completed runs.

*Tests with a fake runner:* order, second worker refused, cancel while queued and while running, corrupt JSON,
path traversal in IDs, crash recovery, three repetitions.

## A4. Command line

`python3 -m netbench.lab <command>`; `scripts/acnlab` finds the repository and `.venv` and calls it.

| Command | Purpose |
| --- | --- |
| `doctor [--json]` | capability report |
| `up`, `down`, `status` | lab lifecycle through `scripts/topology.sh` |
| `validate SPEC` | print the normalized spec, or all problems |
| `commands SPEC` | print the exact configuration commands; never executes |
| `run SPEC [--root DIR] [--repeat N]` | run in the foreground |
| `submit SPEC [--repeat N]`, `jobs`, `cancel JOB` | job queue |
| `worker [--once]` | process jobs |
| `analyze ROOT` | call `netbench.analysis.build(root)` |
| `web [--port 8088]` | call `netbench.web.serve(...)` |
| `legacy {experiments,ecn,cake,dropeval,phase2} ARGS...` | pass arguments unchanged to the existing module |

Exit codes: 0 success, 1 run or environment failure, 2 invalid input, 130 interrupted. Messages go to stderr,
data to stdout, and `--json` prints only JSON. Import analysis and web lazily so the engine works without them.

*Tests:* parsing, exit codes, `commands` output equals `configure_commands`, and `legacy` passes arguments and
the exit code through unchanged.

Also check that the old commands in `docs/EXPERIMENTS.md`, `docs/PHASE_2.md`, `docs/CAKE.md` and `docs/PHASE2_QUIC.md` still
parse (`--help`) after your changes.

## A5. Campaign driver

`python3 -m netbench.final <command> --campaign results/final-<YYYYMMDD>`

| Command | Behavior |
| --- | --- |
| `plan --seed N` | Write `plan.json`: 5 blocks, each with all 41 cells in random order. Refuse to overwrite |
| `calibrate` | Call Kasra's `path.calibrate` for RTT 0, 40 and 100 and write `calibration.json` |
| `freeze` | Write `freeze.json`: git commit, file hashes, calibration, CPU layout, kernel and package versions. Requires a clean git tree, ignoring `results/` and `var/` |
| `pilot` | One run of every cell into `<campaign>/pilot/`, the placement check and the overload check |
| `run [--limit N]` | Continue with the next missing slot. Refuse if the current state differs from `freeze.json` |
| `replace RUN_ID --reason CODE` | Add a linked attempt for a run that the analysis rejected |
| `status` | Accepted, rejected and missing per cell, and estimated time left |

- Build the matrix from section 9 in `matrix.py` as normalized specs. A test must count 41 unique cells, check
  each group's size, and compare every cell ID.
- Block order: shuffle the cells inside each block with `random.Random(seed + block)`.
- A slot is complete when it has an accepted run according to `netbench.analysis.acceptance.evaluate_run`. After three
  rejected attempts in one slot, stop the campaign with a clear message.
- Never run two experiments at once. Wait at least 3 s between runs.

## A6. Pilot and freeze

1. Run `doctor`. Run everything on the chosen machine with other work stopped and automatic sleep disabled.
2. Run `C-idle-rtt0`, `C-idle-rtt40` and `C-idle-rtt100` three times each. Completion times should be tight and
   close to the theoretical minimum: about 52 ms to send 64 KiB at 10 Mbit/s, plus handshakes and slow start.
   This is the baseline cost of the machine.
3. Run `pilot`. Review every cell with Kasra: configuration, active bottleneck, marks in ECN cells, queue
   location in group B, CPU load, start lateness.
4. Fix problems, set the limits, commit, then `freeze`.
5. Pilot data never enters final tables.

## A7. Final campaign

- Start `run` in a terminal that survives disconnection. Check the first block completely before continuing.
- Do not look at the direction of results to decide on repetitions, limits or replacements.
- After the last block: `analyze`, replace rejected runs, `analyze` again until every cell has 5.
- If code must change after `freeze`, start a new campaign directory. Do not mix versions.
- Write `docs/final/CAMPAIGN.md`: machine, dates, versions, calibration, number of attempts, every rejection
  with its reason, and every deviation from this plan.
- Check the size before committing results. Commit raw files needed by the analysis; exclude keys and captures.

## Order and hand-offs

- A1 first, with the spec and job fixtures. Everyone else uses them.
- A2 to A4 can be finished with stubs. The first real run needs Kasra's K1 and K2, Sara's S1 and Nima's N1.
- Give Sara the first real run directory as soon as it exists.
- Sara's final tables wait for A7, so keep the pilot early. The campaign itself needs a few hours, not days.

## Definition of done

- [ ] The same spec gives the same run from the CLI, a job and the campaign driver
- [ ] A failure, cancel or Ctrl+C at any point leaves the lab clean
- [ ] 41 cells have 5 accepted runs, from one frozen version, on one machine
- [ ] Every attempt, including rejected ones, is kept and explained in `CAMPAIGN.md`
- [ ] Old commands and the full test suite pass
