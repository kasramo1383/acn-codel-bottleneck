# Nima: traffic, sharing rules and web interface

Read [the shared plan](README.md) first, especially sections 5, 7, 8 and 9.

**Goal.** The engine can generate every kind of traffic we studied, including parallel connections and file downloads
over TCP and QUIC, and can apply every sharing rule we tested. A person who has never used `tc` can define an
experiment, run it, watch it and compare results in the browser.

**You own:** `netbench/lab/{traffic,sharing}.py`, the additive options in `phase2/{server,client}.py` and
`phase2/parallel/`, `netbench/web/`, `examples/`, and their tests in `tests/lab/` and `tests/web/`.

**You do not own:** queue and network setup (Kasra), runner and job worker (Amirreza), metric calculation (Sara).

**Prompt to start your agent**

> Read `AGENTS.md`, `docs/final/README.md` and `docs/final/NIMA.md`. Implement Nima's part in task order N1 to N9 on
> branch `final/nima`. Edit only the files Nima owns. Reuse the working code in `phase2/`, `phase2-both-win/`,
> `phase2-auto-rule/` and `phase2-pias-style/`; keep its defaults and command lines unchanged. For the web interface
> use only the Python standard library and plain HTML, CSS and JavaScript, with no build step and no external
> requests. Never compute a metric in the browser that the analysis already provides. Do not run lab commands that
> need root without asking me.

## Interfaces you provide

```python
# traffic.py
def start_servers(spec, run_dir, tls_dir, cpu_plan) -> list    # returns after every server is ready
def start_clients(spec, run_dir, tls_dir, origin, cpu_plan) -> list
def collect(spec, run_dir, origin) -> None                     # writes bulk-<user>.json

# sharing.py: pure functions; a command is an argv list or {"argv": [...], "stdin": "..."}
def commands(spec) -> list                                     # replaces the HTB setup for this rule
def address_commands(spec) -> list                             # second client address and routes
def reset_commands() -> list                                   # remove tables, addresses and routes
def verify(spec, state: dict) -> list[str]                     # problems, empty when correct
```

Process objects come with a name, so the runner can record exit codes. Kasra's `cpu.prefix(role, plan)` gives the core
for each process; without it, use an empty prefix.

## N1. Traffic

Add these without changing any default:

- `/bulk?rate_mbps=<x>` in `phase2/server.py` for TCP and QUIC, and `--rate-mbps` in `phase2/client.py bulk`.
  Pace with an absolute schedule, as `netbench/server.py` does, so a late chunk never causes a burst. Without
  the parameter, behavior and the request path stay identical.
- Reject zero, negative, NaN and infinite rates with status 400.

**Choosing the program**

| Spec | Client and server |
| --- | --- |
| One connection and stream per user, no file, sharing `connection` | `phase2.client bulk` and `phase2.server` |
| Anything else | `phase2.parallel.client` for all bulk users, `phase2.server` for TCP, `phase2.parallel.server` for QUIC |
| Short downloads | always `phase2.client short` |

- User A binds to `10.77.3.2` and user B to `10.77.4.2` in the second case.
- `connections x streams` requests are spread evenly over the connections. TCP carries one request per connection.
- **Files.** Today user A always gets eight 4 MiB parts and user B one 2 MiB file. Make the size an option: each request
  gets `file_mib / (connections x streams)`. Keep the content check, so a wrong or missing byte fails the run.
- **Background label.** `phase2-both-win/labelled_server.py` marks a QUIC server's packets with DSCP 1. Use it when a user
  has `background: true`.
- `collect` converts both output formats to the contract file, with bins and `finish_s` measured from the run origin.
  Keep the original client files too.

*Tests:* unchanged request path without new options; pacing arithmetic with a fake clock; a loopback transfer at
5 Mbit/s for 3 s within 3 %; file sizes for 1, 2 and 8 connections; a corrupted byte is detected; conversion of real
records from `results/phase2-20261220` and `results/phase2-ab-20261223`.

## N2. Sharing rules

Port the working rules into pure functions. Do not redesign them.

| Rule | Behavior | Source |
| --- | --- | --- |
| `connection` | Normal FQ-CoDel, one queue per connection | Kasra's `qdisc.py` |
| `user` | One FQ-CoDel queue per receiver address | `phase2-both-win/router.sh`, `person` |
| `background` | Labelled packets wait until other traffic is served, 5 % guaranteed | same file, `background` |
| `automatic` | After 4 MiB a user moves to a slow line, one queue per user in each line, 5 % guaranteed | `phase2-auto-rule/auto-rule.sh` |
| `pias` | Each connection moves down four lines after 0.25, 1 and 4 MiB | `phase2-pias-style/pias-rule.sh`, `fq_codel` |

- Take the rate from the spec instead of the fixed `10mbit`, keep the same proportions, and use `burst 1600 cburst 1600`
  for the parent class.
- The ARP filters in `user` and `automatic` are required. Without them FQ-CoDel drops ARP and traffic stops after about
  30 s.
- `pias` counts by TCP source and destination port. QUIC packets do not match those fields, so extend the key to UDP
  before using it with user A's QUIC connections, and test that both protocols are counted.
- Every rule starts with empty counters and removes its nftables table on reset.

*Tests:* golden commands for each rule at 10 and 20 Mbit/s; reset removes everything that was added; read-back detects a
missing filter, a wrong limit and a leftover table. On the lab machine, ping both client addresses for 40 s under each
rule and confirm that no packet is dropped.

## Web interface: architecture

```text
browser  --HTTP on 127.0.0.1-->  netbench.web  --files-->  var/jobs/   --> worker (root, Amirreza)
                                      |--reads-->  results/lab/, results/final-*/  (run files, report.json)
```

The web process runs **without root**. It writes job files and reads results. It never calls `ip`, `tc`,
`sudo` or a shell.

```text
netbench/web/__init__.py     serve(host="127.0.0.1", port=8088, jobs_root=..., results_roots=[...])
netbench/web/server.py       ThreadingHTTPServer, routing, security checks
netbench/web/api.py          request handling as plain functions, testable without HTTP
netbench/web/store.py        safe access to jobs, runs and reports
netbench/web/fake_worker.py  development worker that replays a fixture run in real or faster time
netbench/web/static/         index.html, app.css, app.js, charts.js
```

Provide `python3 -m netbench.web --fake-worker` for development and demonstrations.

## N3. API

| Method and path | Result |
| --- | --- |
| `GET /api/capabilities` | `doctor` report, spec limits and defaults |
| `GET /api/examples` | example specs with title and description |
| `POST /api/validate` | `{valid, normalized, problems[]}` |
| `POST /api/jobs` `{spec, repetitions}` | 201 with `{job_id}` |
| `GET /api/jobs`, `GET /api/jobs/<id>` | job with state, run IDs and progress |
| `POST /api/jobs/<id>/cancel` | 202 |
| `GET /api/runs?root=<name>` | run summaries from `report.json`, plus unfinished runs |
| `GET /api/runs/<root>/<run_id>` | spec, status, metrics, accepted flag, reasons, series, CDF |
| `GET /api/runs/<root>/<run_id>/live?after=<t>` | new queue and completion points since `t` |
| `GET /api/runs/<root>/<run_id>/spec` | spec as a download |
| `GET /api/campaigns`, `GET /api/campaigns/<name>` | final campaign report |

- Errors are `{error: {code, message, problems?}}` with 400, 403, 404, 409 or 500. Never return a traceback.
- Validate with `netbench.lab.spec.normalize`. Do not write a second validator in Python; the browser may do
  simple checks for comfort, but the server decides.
- Repetitions are limited to 10. Body size is limited to 64 KiB.
- Capabilities may be cached for 60 s. If `doctor` cannot check something without root, show it as unknown.
- `live` reads only complete lines at the end of the `.jsonl` files and returns at most 300 points.

## N4. Security

The worker behind this interface has root, so treat every request as untrusted.

- Bind to `127.0.0.1` only. There is no option for a public address.
- Accept only `Host` values `127.0.0.1:<port>` and `localhost:<port>`. This stops DNS rebinding.
- Every `POST` needs `Content-Type: application/json`, an `Origin` that matches when present, and a random token
  created at start and delivered in the page. Send no CORS headers.
- Match run and job IDs against their patterns, resolve paths, and confirm they stay inside the configured root.
  Reject symbolic links that leave it.
- Serve only the known static files. Insert text with `textContent`, never `innerHTML`.
- Send `Content-Security-Policy: default-src 'self'`, `X-Content-Type-Options: nosniff` and
  `Cache-Control: no-store` for API answers.

*Tests:* wrong host, wrong origin, missing token, oversized body, `../` and encoded traversal, unknown root,
script text in a run name.

## N5. New experiment page

- Three groups: **Network** (link rate, RTT, bottleneck ours or next router), **Queue** (discipline, limit, ECN,
  shaper, sharing), **Traffic** (bulk users, transport, connections, streams, load or file size, short downloads, duration).
- Start with an example, not an empty form. Advanced fields are closed by default.
- Explain each choice in one short sentence, for example: "CoDel drops or marks packets when they stay in the
  queue too long."
- Turn off options that contradict each other and say why. Hide or disable queues that `doctor` reports as
  missing, with the reason.
- Show the expected duration (`repetitions x (duration + about 15 s)`), warn when it is over 10 minutes, and
  show the normalized spec on request.
- Show server validation problems next to their fields.

## N6. Progress page

- Show the state, phase, elapsed time, repetition number and a cancel button. Poll once per second and slow down
  to 5 s when the tab is hidden.
- Live charts: backlog in packets, and completion time of each short download as points. Label them "live,
  not validated".
- Handle every state: waiting for a worker, running, cleaning up, cancelled, failed with its message, finished.
  If a job stays queued for 10 s with no worker lock, show the command that starts the worker.
- Reloading the page or restarting the web server must not lose a job.

## N7. Result and comparison pages

**One run:** accepted or rejected with a plain explanation of each reason code; the spec in one line; p50, p95,
failures, goodput, queue delay, drops, marks; the completion-time CDF; queue delay and goodput over time.
File runs show the progress of both users on one time axis and their finish times.

**Compare 2 to 6 runs:**

- List the settings that differ first. If more than one setting differs, say that the difference has no single
  cause.
- Same axes and units, zero-based axes for bars, the same color for the same queue everywhere.
- With several repetitions, show each run as a point with the median. Never average percentiles.
- Rejected runs can be shown but are clearly marked and are left out of medians.
- State the difference in numbers. With overlapping ranges, write "No clear difference in these runs".

**Final campaign:** three sections matching the three questions in the shared plan, each with its main figure,
a table from `cells.csv`, and one sentence supplied by Sara in `docs/final/findings.json`. Show number of
accepted runs and conditions. The page works without root and without a worker.

Draw charts as SVG in `charts.js`. Each chart has a title, axis labels with units, and a table alternative.
`phase2/parallel/queue-template.html` and `replay-template.html` are useful starting points.

## N8. Ready examples

Create in `examples/`, each with a `.json` spec and an entry in `examples/index.json` (`title`, `description`,
`expect`, `minutes`):

| File | Shows |
| --- | --- |
| `quick-check.json` | 20 s run to confirm that the lab works |
| `droptail-heavy.json`, `codel-heavy.json` | The basic comparison |
| `codel-ecn.json` | Marks instead of drops |
| `next-router-codel.json` | CoDel on a router that is not the bottleneck |
| `next-router-cake.json` | Moving the bottleneck with CAKE at 9.5 Mbit/s |
| `tcp-and-quic.json` | One TCP and one QUIC bulk flow |
| `eight-connections.json`, `eight-connections-per-user.json` | Per-connection and per-user sharing |
| `small-file-connection.json`, `small-file-automatic.json` | How long a small file waits behind a large one |

`quick-check` uses a 20 s duration, window 5 to 18 s, and 20 short downloads from t = 5 s. `expect` describes the
direction to look for and never promises a number. A test validates every example with `normalize`.

## N9. Quality

- Works at 1280 px and at 375 px width, by keyboard, and with visible focus. Status is never shown by color
  alone. Text contrast is at least 4.5:1.
- Interface text is English and uses the terms of the shared plan.
- Works offline. Test current Chrome and Firefox.
- Empty, loading and error states exist for every page.
- API tests use a temporary directory and an ephemeral port. A browser check covers: open example, validate,
  start, watch, finish, compare, cancel.

## Order and hand-offs

- N1 and N2 first, because Amirreza's runner calls them. Most of this code exists and needs a clean interface.
- N3 to N8 need only the fixtures, the fake worker and Amirreza's `spec.py`. Until `spec.py` is merged, use a stub that
  accepts the fixture specs.
- Integration: replace the fake worker with `python3 -m netbench.lab worker`, run three examples on the lab machine,
  cancel one, and compare the page's numbers with `runs.csv`.

## Definition of done

- [ ] Every traffic mix and sharing rule in the final matrix works on the lab machine
- [ ] Earlier parallel-download and sharing commands behave exactly as before
- [ ] A new user runs `quick-check` and reads its result without help
- [ ] The web process has no root and all security tests pass
- [ ] The page's numbers equal `runs.csv` and `cells.csv`
- [ ] Cancel, failure, missing worker and unsupported queue are all handled clearly
