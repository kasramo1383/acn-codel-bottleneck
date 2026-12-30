# Kasra: network path, CPU isolation and run validation

Read [the shared plan](README.md) first, especially sections 5, 6 and 9.

**Goal.** Every experiment runs on a network and a machine that behave exactly as requested: the right RTT,
real packet sizes and separate CPU cores. Every finished run is checked against fixed rules before anyone uses its
numbers. The setup installs and checks itself on a clean machine.

**You own:** `netbench/lab/{path,cpu,doctor}.py`, `netbench/analysis/acceptance.py`, `scripts/install.sh`, their tests,
`docs/final/INSTALL_TESTS.md`, and the root README's install section.

**You do not own:** the runner, settings file and CLI (Amirreza), traffic and sharing rules (Nima), queue setup and
analysis (Sara).

**Prompt to start your agent**

> Read `AGENTS.md`, `docs/final/README.md` and `docs/final/KASRA.md`. Implement Kasra's part in task order K1 to K6
> on branch `final/kasra`. Edit only the files Kasra owns. Write the tests named in each task first and keep the
> full suite passing. Do not run lab commands that need root without asking me. After each task, report what you
> changed and the test result.

## Interfaces you provide

```python
# A command is an argv list, or {"argv": [...], "stdin": "..."} when it needs standard input.

# path.py
def path_commands(netem_ms: float) -> list                # netem on the return path; none for 0
def offload_commands() -> list
def endpoint_commands(spec) -> list                       # sysctls inside the endpoint namespaces
def verify_path(spec) -> list[str]                        # offloads, netem and sysctls read back
def measure_rtt(count=20, interval_s=0.1) -> list[float]  # individual samples in ms
def calibrate(target_ms) -> dict                          # {target_ms, netem_ms, median_ms, samples}

# cpu.py
def layout(cpus=None) -> dict                             # role -> list of CPU numbers
def prefix(role, plan) -> list[str]                       # ["taskset", "-c", "2"] or []
class CpuSampler(threading.Thread)                        # writes cpu-samples.jsonl

# doctor.py
def report() -> dict

# netbench/analysis/acceptance.py
def evaluate_run(run_dir) -> dict        # {"accepted": bool, "reasons": [codes], "details": {...}}
```

Specs reach you already normalized. Use the `spec-valid.json` fixtures until Amirreza's `spec.py` is merged.

## K1. RTT, offloads and endpoint settings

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
`Q-pfifo-heavy` and `Q-codel-heavy`, 3 runs each. Report p95 and goodput for both. Keep the
return-path delay for the campaign and report any difference as a limitation.

**Offloads.** Turn `tso`, `gso` and `gro` off on all six veth interfaces and read them back with
`ethtool -k`. With offloads on, a 100-packet queue holds super-packets and is not a 100-packet buffer.

**Endpoints**, inside `acn-server` and `acn-client` only: `tcp_congestion_control=cubic`,
`tcp_ecn=1` for ECN specs and `0` otherwise, `tcp_no_metrics_save=1`, and `ip tcp_metrics flush all` before each
run. UDP buffers (`net.core.{r,w}mem_{max,default}`) are host-wide: save the old values, set the ones from
`scripts/phase2-net.sh`, and restore them when the lab goes down.

## K2. CPU control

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
limits cannot detect a problem and must be corrected. Keep this run out of every table.

## K3. Acceptance

- Implement every rule from section 9 under its exact code. Evaluate all rules, not only until the first failure.
- `details` holds the measured value and the limit for each rule, so a reader sees how close a run was.
- Keep all limits in one table at the top of `acceptance.py`, equal to section 9. A test compares the two.
- Rules must not look at completion time, goodput or the hypothesis.
- Before the freeze, plot each limit against the pilot distribution and set the final values. The
  overload run must be rejected.

*Tests:* start from the accepted fixture, break one thing at a time, and expect exactly that code. Include values
exactly on each limit.

Read run files through Sara's `loaders.py`. Until it is merged, read the fixture files directly.

## K4. Capability report

`doctor.report()` returns:

```json
{"schema": "acnlab.doctor", "version": "1.0", "ok": true,
 "system": {"kernel": "...", "iproute2": "...", "python": "...", "cpus": 8, "virtual": "wsl"},
 "queues": {"pfifo": true, "codel": true, "fq_codel": true, "red": false, "cake": false},
 "features": {"netem": true, "nft": true, "ethtool": true, "quic": true},
 "problems": [{"level": "error", "code": "missing_tool", "message": "...", "fix": "..."}]}
```

- Test queues by really adding each one to a dummy interface in a temporary namespace with a random name, then
  deleting only that namespace. Do not guess from module names.
- Check tools: `ip`, `tc`, `ethtool`, `nft`, `ping`, `openssl`, `taskset`, `sysctl`.
- Report existing `acn-*` namespaces, processes inside them, too few CPUs, and missing `aioquic`.
- Without root, report what can be checked and mark the rest `null`.

Known case: the WSL2 kernel 5.15.167.4 we checked has `htb`, `netem`, `codel` and `fq_codel`, but neither
`red` nor `cake`. The tool must stay usable there with those options hidden. Docker Desktop on macOS had
neither `codel` nor `fq_codel`.

*Done when* a missing queue never causes a crash and always produces a clear message with a fix.

## K5. Installation

`scripts/install.sh` supports Ubuntu 22.04 and 24.04, including WSL2.

- Install `iproute2 iputils-ping ethtool nftables openssl util-linux python3-venv`, create `.venv`, install
  `phase2/requirements.txt`, then run `doctor`.
- Ubuntu 22.04 ships Python 3.10; if no Python 3.11 or newer is found, stop with instructions. Do not add
  third-party package sources silently.
- Running it twice is safe. It never changes host network settings and never downloads and executes remote
  scripts. Print each privileged action before doing it. Add `--dry-run`.
- Load `sch_cake` and `sch_red` with `modprobe` when available; failure is a warning.

A container image is optional. It would need `--privileged` and still depends on the host kernel, so it does
not replace this script.

## K6. Prove it on real machines

- With Sara, configure every final cell once on the lab machine without traffic, read it back, and reset. All 41 must
  pass.
- Calibrate RTT 0, 40 and 100 and record the median and spread of 50 pings for each.
- Run the placement check from K1 and the overload check from K2 together with Amirreza's pilot.
- Test installation and `doctor` on at least two systems: native Ubuntu or a VM, and WSL2. Record kernel, results and
  problems in `docs/final/INSTALL_TESTS.md`.
- Write the root README's quick start: install, check, one example, web interface, cleanup.

## Order and hand-offs

- K1 and K2 come first, because Amirreza's runner calls them. Merge each one as soon as its tests pass.
- K3 needs only fixtures. Give `evaluate_run` to Amirreza before the pilot.
- K4 is used by the web interface and the worker. K5 and K6 finish on the integrated version.

## Definition of done

- [ ] Every acceptance rule has a test that passes and one that fails
- [ ] Measured RTT is within the limit for all three targets, before and after traffic
- [ ] Server, clients and samplers run on their assigned cores, and an overloaded core is detected
- [ ] Unsupported queues are detected on WSL2 without a crash
- [ ] A clean machine reaches a finished example using only the README
