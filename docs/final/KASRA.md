# Kasra: engine

Read [the shared plan](README.md) first. It defines the spec, run directory, job files and rules this part
must follow.

**Goal.** One command and one settings file control every experiment. The engine checks what the machine
supports, configures the queues, runs queued jobs, and installs on a clean machine.

**You own:** `netbench/lab/{__init__,__main__,cli,spec,qdisc,jobs,doctor}.py`, `scripts/install.sh`,
`scripts/acnlab`, `tests/lab/test_{spec,qdisc,jobs,doctor,cli}.py`, and the root README's install section.

**You do not own:** `path.py`, `cpu.py`, `runner.py` (Amirreza), analysis (Sara), web (Nima).

**Prompt to start your agent**

> Read `AGENTS.md`, `docs/final/README.md` and `docs/final/KASRA.md`. Implement Kasra's part in task order
> K1 to K7 on branch `final/kasra`. Edit only the files Kasra owns. Write the tests named in each task first
> and keep the full suite passing. Do not run lab commands that need root without asking me. After each task,
> report what you changed, the test result, and anything in the spec that is ambiguous.

## Interfaces you provide

```python
# spec.py
class SpecError(ValueError): ...            # .problems: list[str], each "path: message"
def load_spec(path) -> dict                 # read, validate, normalize
def normalize(raw: dict) -> dict            # validate and fill every default
def active_bottleneck(spec) -> tuple[str, str]   # (namespace, device)
def active_rate_mbps(spec) -> float         # shaper_mbps if set, else network.rate_mbps

# qdisc.py: pure functions, no side effects
# A command is an argv list, or {"argv": [...], "stdin": "..."} when it needs standard input.
def configure_commands(spec) -> list
def reset_commands() -> list
def verify_readback(spec, owned: dict, unowned: dict) -> list[str]   # problems, empty when correct

# jobs.py
def submit(jobs_root, spec, repetitions=1) -> str
def read_job(jobs_root, job_id) -> dict     # job and state merged
def list_jobs(jobs_root) -> list[dict]
def request_cancel(jobs_root, job_id) -> None
def work(jobs_root, results_root, run=None, once=False) -> None

# doctor.py
def report() -> dict
```

You call Amirreza's runner as:

```python
from netbench.lab.runner import run_spec
run_spec(spec, root, *, run_id=None, campaign=None, cancel=None, on_status=None) -> Path
```

Until it exists, pass a fake `run` function to `work()` that copies the accepted fixture run.

## K1. Spec

- Implement section 5 of the shared plan exactly, including cross-field rules. Collect **all** problems before
  raising, so a user sees them together.
- Reject booleans where numbers are expected, NaN, infinities, unknown keys and duplicate users.
- `normalize(normalize(x)) == normalize(x)` and the input is not modified.
- Use `netbench.cake.plan.rate_bits` for the CAKE rate. It accepts rates below 10 Mbit/s only. For links
  faster than 10 Mbit/s, apply the same whole-bytes-per-second rule in a helper in `spec.py`; do not change
  the existing function.

*Tests:* every row of the field table (lowest, highest, just outside), every cross-field rule, all fixtures,
idempotence, and all 32 cells of the final matrix written out as specs.

*Done when* invalid input can never reach a privileged command.

## K2. Queue configuration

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

**Sharing.** Port the working rules, do not invent new ones:

- `user`: the two filters from the `person` rule in `phase2-both-win/router.sh`. The ARP filter is required;
  without it FQ-CoDel drops ARP and traffic stops after about 30 s.
- `automatic`: the nftables table and two-class HTB from `phase2-auto-rule/auto-rule.sh` with its 4096 KiB
  limit. Express the ruleset as standard input to `nft -f -`; use the
  `{"argv": [...], "stdin": "..."}` command form for it. The runner accepts both forms.
- Both need the second client address `10.77.4.2`, as in `router.sh second-ip`. Add the address and routes
  when the spec uses sharing or a second user, and remove them on reset.

`verify_readback` receives `tc -s -d -j qdisc show`, `tc -j class show` and, for sharing, filter and nft
output from both routers. Compare kind, handle, parent, limit, ECN flag, RED thresholds and probability, CoDel
target and interval, CAKE bandwidth and options, HTB rate and burst. `tc` reports 5 ms as 4999 µs, so allow
1 µs. Reuse the comparisons in `netbench/ecn/counters.py` and `netbench/cake/evidence.py` instead of
rewriting them. Any unexpected extra qdisc is a problem.

*Tests:* golden command lists for all five cases, all kinds, ECN on and off, and all sharing rules; read-back
tests using real JSON captured in existing results, each with one altered field that must be detected.

*Done when* every final-matrix cell has a golden test.

## K3. Capability report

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

## K4. Command line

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

## K5. Job queue and worker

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

## K6. Installation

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

## K7. Documentation and compatibility

- Root README: a short "Quick start" with install, `doctor`, one example, the web interface and cleanup.
- Check that the old commands in `docs/EXPERIMENTS.md`, `docs/PHASE_2.md`, `docs/CAKE.md` and
  `docs/PHASE2_QUIC.md` still parse (`--help`) after your changes.
- Test on at least two systems: native Ubuntu or a VM, and WSL2. Record kernel and `doctor` output in
  `docs/final/INSTALL_TESTS.md`.

## Order and hand-offs

1. K1 and K2 first; Amirreza's runner calls them. Until they are merged, that work uses stubs with the same
   signatures.
2. K3 and K4, then K5. Nima develops against job fixtures and needs K5 only at integration.
3. K6 and K7 last, on the integrated version.

## Definition of done

- [ ] All 32 final cells validate, produce golden commands and pass read-back on the lab machine
- [ ] Unsupported queues are detected on WSL2 without a crash
- [ ] `run`, `submit`, `worker` and `cancel` work with the real runner and leave a clean lab
- [ ] A clean machine reaches a finished example using only the README
- [ ] Old commands and the full test suite pass
