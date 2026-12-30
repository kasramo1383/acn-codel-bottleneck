# Kasra: network infrastructure

Read [the shared plan](README.md) first, especially sections 5, 6 and 9.

**Goal.** Every experiment runs on a network and a machine that behave exactly as requested: the right queue at the
right router, the right RTT, real packet sizes, and separate CPU cores. The setup installs and checks itself on a
clean machine.

**You own:** `netbench/lab/{qdisc,path,cpu,doctor}.py`, `scripts/install.sh`, their tests in `tests/lab/`,
`docs/final/INSTALL_TESTS.md`, and the root README's install section.

**You do not own:** the runner, settings file and CLI (Amirreza), traffic and sharing rules (Nima), analysis (Sara).

**Prompt to start your agent**

> Read `AGENTS.md`, `docs/final/README.md` and `docs/final/KASRA.md`. Implement Kasra's part in task order K1 to K6
> on branch `final/kasra`. Edit only the files Kasra owns. Write the tests named in each task first and keep the
> full suite passing. Do not run lab commands that need root without asking me. After each task, report what you
> changed and the test result.

## Interfaces you provide

```python
# A command is an argv list, or {"argv": [...], "stdin": "..."} when it needs standard input.

# qdisc.py: pure functions, no side effects
def configure_commands(spec) -> list
def reset_commands() -> list
def active_bottleneck(spec) -> tuple[str, str]            # (namespace, device)
def active_rate_mbps(spec) -> float                       # shaper_mbps if set, else network.rate_mbps
def verify_readback(spec, owned: dict, unowned: dict) -> list[str]   # problems, empty when correct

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
```

Specs reach you already normalized. Use the `spec-valid.json` fixtures until Amirreza's `spec.py` is merged.

## K1. Queue configuration

`configure_commands` returns argv lists, never shell strings. Always reset both routers first, so no state is
left from the previous run. Names: root `1:`, class `1:10`, leaf `10:`.

Let `R` be the link rate, `S` the shaper rate, `L` the packet limit. Every command starts with
`ip netns exec <ns> tc`.

**HTB with a leaf** (used for the owned bottleneck, the fixed next-router bottleneck, and our shaper):

```text
qdisc replace dev <dev> root handle 1: htb default 10
class replace dev <dev> parent 1: classid 1:10 htb rate <rate> ceil <rate> burst 1600 cburst 1600
qdisc replace dev <dev> parent 1:10 handle 10: <leaf>
```

| Case | `acn-owned:to-unowned` | `acn-unowned:to-client` |
| --- | --- | --- |
| `owned`, not CAKE | HTB at `R` + leaf | no qdisc (`noqueue`) |
| `owned`, CAKE | CAKE at root, `bandwidth S` | no qdisc |
| `unowned`, no shaper | leaf at root, handle `10:` | HTB at `R` + `pfifo limit 100` |
| `unowned`, shaper, not CAKE | HTB at `S` + leaf | HTB at `R` + `pfifo limit 100` |
| `unowned`, CAKE | CAKE at root, `bandwidth S` | HTB at `R` + `pfifo limit 100` |

| Kind | Leaf |
| --- | --- |
| `pfifo` | `pfifo limit L` |
| `codel` | `codel limit L target 5ms interval 100ms ecn` or `noecn` |
| `fq_codel` | `fq_codel limit L flows 1024 quantum 1514 target 5ms interval 100ms ecn` or `noecn` |
| `red` | `red limit 150000 min 15000 max 45000 avpkt 1000 burst 25 probability 0.1 bandwidth <rate>` plus `ecn` when enabled |
| `cake` | `cake bandwidth <S> besteffort flows nonat nowash no-ack-filter split-gso rtt 100ms raw` |

Write rates as whole `bit` values (for example `9500000bit`) to avoid rounding.

Sharing rules other than `connection` replace the HTB setup with commands from Nima's `sharing.py`; call it from
`configure_commands` so the runner has one entry point.

`verify_readback` receives `tc -s -d -j qdisc show`, `tc -j class show` from both routers. For
sharing rules, pass the filter and nft output to `sharing.verify`. Compare kind, handle, parent, limit, ECN flag, RED thresholds and probability, CoDel
target and interval, CAKE bandwidth and options, HTB rate and burst. `tc` reports 5 ms as 4999 µs, so allow
1 µs. Reuse the comparisons in `netbench/ecn/counters.py` and `netbench/cake/evidence.py` instead of
rewriting them. Any unexpected extra qdisc is a problem.

*Tests:* golden command lists for all five cases, all kinds, and ECN on and off; read-back
tests using real JSON captured in existing results, each with one altered field that must be detected.

*Done when* every final-matrix cell has a golden test.

## K2. RTT, offloads and endpoint settings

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

## K3. CPU control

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

- On the lab machine, configure every final cell once without traffic, read it back, and reset. All 41 must pass.
- Calibrate RTT 0, 40 and 100 and record the median and spread of 50 pings for each.
- Run the placement check from K2 and the overload check from K3 together with Amirreza's pilot.
- Test installation and `doctor` on at least two systems: native Ubuntu or a VM, and WSL2. Record kernel, results and
  problems in `docs/final/INSTALL_TESTS.md`.
- Write the root README's quick start: install, check, one example, web interface, cleanup.

## Order and hand-offs

- K1, K2 and K3 come first, because Amirreza's runner calls them. Merge each one as soon as its tests pass.
- K1 calls Nima's `sharing.py`. Until it exists, support `connection` only.
- K4 is used by the web interface and the worker. K5 and K6 finish on the integrated version.

## Definition of done

- [ ] All 41 final cells configure, read back correctly and reset on the lab machine
- [ ] Measured RTT is within the limit for all three targets, before and after traffic
- [ ] Server, clients and samplers run on their assigned cores, and an overloaded core is detected
- [ ] Unsupported queues are detected on WSL2 without a crash
- [ ] A clean machine reaches a finished example using only the README
