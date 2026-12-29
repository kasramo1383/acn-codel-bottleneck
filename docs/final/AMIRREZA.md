# Amirreza: final experiments

Read [the shared plan](README.md) first, especially sections 5, 6 and 9.

**Goal.** Run every scenario under the same controlled conditions and deliver one complete, trustworthy data
set: 32 cells with 5 accepted runs each.

**You own:** `netbench/lab/{path,cpu,runner}.py`, `netbench/final/`, `tests/lab/test_{path,cpu,runner}.py`,
`tests/final/`, `results/final-*`, and the small traffic options in A1.

**You do not own:** queue commands and the CLI (Kasra), acceptance decisions (Sara), web (Nima).

**Prompt to start your agent**

> Read `AGENTS.md`, `docs/final/README.md` and `docs/final/AMIRREZA.md`. Implement Amirreza's part in task
> order A1 to A7 on branch `final/amirreza`. Edit only the files Amirreza owns, plus the additive options in
> A1. Reuse the logic in `phase2/campaign.py` instead of redesigning it. Write tests with fake commands
> first. Never run lab commands, start the campaign, or delete results without asking me. Stop and report if
> a measurement contradicts the plan.

## Interfaces you provide

```python
# path.py
def path_commands(netem_ms: float) -> list[list[str]]     # netem on the return path; none for 0
def offload_commands() -> list[list[str]]
def endpoint_commands(spec) -> list[list[str]]            # sysctls inside the endpoint namespaces
def measure_rtt(count=20, interval_s=0.1) -> list[float]  # individual samples in ms
def calibrate(target_ms) -> dict                          # {target_ms, netem_ms, median_ms, samples}

# cpu.py
def layout(cpus=None) -> dict                             # role -> list of CPU numbers
def prefix(role, plan) -> list[str]                       # ["taskset", "-c", "2"] or []
class CpuSampler(threading.Thread)                        # writes cpu-samples.jsonl

# runner.py
def run_spec(spec, root, *, run_id=None, campaign=None, cancel=None, on_status=None) -> Path
```

You use `configure_commands`, `reset_commands`, `verify_readback`, `active_bottleneck` and `active_rate_mbps`
from Kasra. Until they are merged, write stubs with the same signatures inside your tests.

## A1. Traffic options

Add these without changing any default:

- `/bulk?rate_mbps=<x>` in `phase2/server.py` for TCP and QUIC, and `--rate-mbps` in `phase2/client.py bulk`.
  Pace with an absolute schedule, as `netbench/server.py` does, so a late chunk never causes a burst. Without
  the parameter, behavior and the request path stay identical.
- Reject zero, negative, NaN and infinite rates with status 400.

*Tests:* unchanged request path without the option; schedule arithmetic with a fake clock; a loopback transfer
at 5 Mbit/s for 3 s that lands within 3 %.

## A2. RTT, offloads and endpoint settings

**RTT.** Put one netem qdisc on `acn-unowned:to-owned`:

```text
ip netns exec acn-unowned tc qdisc replace dev to-owned root netem delay <netem_ms>ms limit 10000
```

- Target 0 means no netem at all.
- Do not call `scripts/phase2-net.sh up`: it adds 20 ms in each direction and one of those delays sits on the
  unowned bottleneck's device. Use `scripts/topology.sh up` and your own commands.
- The earlier TCP/QUIC campaign asked for 40 ms and measured about 47 ms. So calibrate: measure 50 pings, set
  `netem_ms = netem_ms + (target - median)`, repeat at most 5 times, and accept a median within 1 ms. If the
  machine cannot hold that, report it; do not widen the limit yourself.
- Calibrate once per target at the start of a campaign and freeze the values. Every run still records 20 pings
  before traffic and 20 after the queue has drained.

**Placement check, once in the pilot.** Compare the return-path delay with a symmetric 20 + 20 ms delay for
`Q-pfifo-heavy` and `Q-codel-heavy`, 3 runs each. Report p95 and goodput for both. If the medians differ by
more than the spread of the runs, bring it to the team before freezing.

**Offloads.** Turn `tso`, `gso` and `gro` off on all six veth interfaces and read them back with
`ethtool -k`. With offloads on, a 100-packet queue holds super-packets and is not a 100-packet buffer.

**Endpoints**, inside `acn-server` and `acn-client` only: `tcp_congestion_control=cubic`,
`tcp_ecn=1` for ECN specs and `0` otherwise, `tcp_no_metrics_save=1`, and `ip tcp_metrics flush all` before each
run. UDP buffers (`net.core.{r,w}mem_{max,default}`) are host-wide: save the old values, set the ones from
`scripts/phase2-net.sh`, and restore them when the lab goes down.

## A3. CPU control

- Read CPU count and sibling threads from `/sys/devices/system/cpu/`. Prefer different physical cores.

| CPUs | Layout |
| --- | --- |
| 4 or 5 | 0: controller and samplers; 1: both servers; 2: bulk clients; 3: short client |
| 6 or more | 0: controller and samplers; 1: TCP server; 2: QUIC server; 3: bulk user A; 4: other bulk users; 5: short client |

- Start each process as `ip netns exec <ns> taskset -c <n> <python> ...` and read the real affinity back from
  `/proc/<pid>/status`. With fewer than 4 CPUs, continue unpinned, record `pinned: false`, and refuse to run a
  final campaign.
- Sample `/proc/stat` every 0.5 s for each CPU (busy, softirq, steal) and `/proc/<pid>/stat` for each process.
- Record the frequency governor. Do not change it automatically.
- Pinning does not isolate kernel work: veth and HTB processing run in softirq on whichever CPU triggers them.
  Describe this as "CPU use was controlled and measured", never as "CPU had no effect".

**Overload check, once in the pilot.** Run one `Q-codel-heavy-rtt40` with a busy loop pinned to the short
client's core. The recorded data must exceed the `cpu_overload` or `late_start` limit. If it does not, the
limits cannot detect a problem and must be reconsidered with Sara. Keep this run out of every table.

## A4. Runner

`run_spec` performs exactly one run. Follow `phase2/campaign.py:run_one`, with these steps:

1. Normalize the spec, take the lab lock (`flock`), create the run directory, write `spec.json`.
2. Preflight: namespaces belong to the project, no foreign processes inside, no established connections.
3. `reset_commands()`, offloads, endpoint sysctls, path delay, then `configure_commands(spec)`.
4. Read back `tc` state from both routers and call `verify_readback`. Any problem ends the run as `failed`.
5. Ping before traffic. Then clear counters by configuring the queue again, and flush TCP metrics.
6. Create a TLS key in a temporary directory outside the results. Start the servers and wait for `ready`.
7. Set `origin = monotonic() + 2.5`. Start the queue samplers for both routers, the CPU sampler, then clients.
8. Update `status.json` every second and call `on_status`. Check `cancel` at least twice per second.
9. Wait for clients with a deadline of `duration_s + 60`. Then stop servers with SIGTERM, then SIGKILL.
10. Ping after traffic, save counters, write `run.json` last.
11. In `finally`: stop processes, restore endpoint settings, reset queues and netem, and record every cleanup
    error. The lab must be clean after success, failure, timeout, SIGINT and SIGTERM.

Client selection: use `phase2.client bulk` when every user has one connection and sharing is `connection`.
Otherwise use `phase2.parallel.client` and `phase2.parallel.server` for all bulk users, with source `10.77.3.2`
for user A and `10.77.4.2` for user B. Convert both outputs to `bulk-<user>.json` with bins relative to the
run origin.

The runner **records**. It never decides that a run is accepted, never retries, and never deletes a run.

*Tests with fake subprocesses:* order of steps, cleanup after a failure injected at each step, cancel in every
phase, server that never becomes ready, client timeout, read-back mismatch, no TLS key in the run directory.

## A5. Campaign driver

`python3 -m netbench.final <command> --campaign results/final-<YYYYMMDD>`

| Command | Behavior |
| --- | --- |
| `plan --seed N` | Write `plan.json`: 5 blocks, each with all 32 cells in random order. Refuse to overwrite |
| `calibrate` | Write `calibration.json` for RTT 0, 40 and 100 |
| `freeze` | Write `freeze.json`: git commit, file hashes, calibration, CPU layout, kernel and package versions. Requires a clean git tree, ignoring `results/` and `var/` |
| `pilot` | One run of every cell into `<campaign>/pilot/`, the placement check and the overload check |
| `run [--limit N]` | Continue with the next missing slot. Refuse if the current state differs from `freeze.json` |
| `replace RUN_ID --reason CODE` | Add a linked attempt for a run that the analysis rejected |
| `status` | Accepted, rejected and missing per cell, and estimated time left |

- Build the matrix from section 9 in `matrix.py` as normalized specs. A test must count 32 unique cells, check
  each group's size, and compare every cell ID.
- Block order: shuffle the cells inside each block with `random.Random(seed + block)`.
- A slot is complete when it has an accepted run according to `netbench.analysis.evaluate_run`. After three
  rejected attempts in one slot, stop the campaign with a clear message.
- Never run two experiments at once. Wait at least 3 s between runs.

## A6. Pilot and freeze (gate G4)

1. Run `doctor`. Run everything on the chosen machine with other work stopped and automatic sleep disabled.
2. Run `C-idle-rtt0`, `C-idle-rtt40` and `C-idle-rtt100` three times each. Completion times should be tight and
   close to the theoretical minimum: about 52 ms to send 64 KiB at 10 Mbit/s, plus handshakes and slow start.
   This is the baseline cost of the machine.
3. Run `pilot`. Review every cell with Sara: configuration, active bottleneck, marks in ECN cells, queue
   location in group B, CPU load, start lateness.
4. Fix problems, decide the limits, set F3 and F4 to *Decided*, commit, then `freeze`.
5. Pilot data never enters final tables.

## A7. Final campaign (gate G5)

- Start `run` in a terminal that survives disconnection. Check the first block completely before continuing.
- Do not look at the direction of results to decide on repetitions, limits or replacements.
- After the last block: `analyze`, replace rejected runs, `analyze` again until every cell has 5.
- If code must change after `freeze`, start a new campaign directory. Do not mix versions.
- Write `docs/final/CAMPAIGN.md`: machine, dates, versions, calibration, number of attempts, every rejection
  with its reason, and every deviation from this plan.
- Check the size before committing results. Commit raw files needed by the analysis; exclude keys and captures.

## Order and hand-offs

- A1, A2 and A3 need nobody. Start there.
- A4 needs Kasra's K1 and K2 for real runs. Use stubs until then.
- Sara can start with the first real run directory from A4. Send one as soon as it exists.
- Sara's tables wait for A7, so keep the pilot early. The campaign itself needs a few hours, not days.

## Definition of done

- [ ] Measured RTT is within the limit for all three targets, before and after traffic
- [ ] The overload check is detected by the acceptance rules
- [ ] A failure or Ctrl+C at any point leaves the lab clean
- [ ] 32 cells have 5 accepted runs, from one frozen version, on one machine
- [ ] Every attempt, including rejected ones, is kept and explained in `CAMPAIGN.md`
