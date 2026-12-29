# Nima: web interface

Read [the shared plan](README.md) first, especially sections 5, 7 and 8.

**Goal.** A person who has never used `tc` can define an experiment, run it, watch it, and compare its result
with others in the browser. The interface also presents our final campaign.

**You own:** `netbench/web/`, `examples/`, `tests/web/`, and gate G0 (merging `phase-2`).

**You do not own:** the runner, queue configuration, job worker, or any metric calculation.

**Prompt to start your agent**

> Read `AGENTS.md`, `docs/final/README.md` and `docs/final/NIMA.md`. Implement Nima's part in task order
> N1 to N7 on branch `final/nima`. Edit only the files Nima owns. Use the fixtures and the fake worker, so no
> root or network lab is needed. Use only the Python standard library and plain HTML, CSS and JavaScript,
> with no build step and no external requests. Never compute a metric in the browser that the analysis
> already provides. Check every screen in a real browser and report what you tested.

## N0. Merge the TCP/QUIC work (gate G0)

- `phase-2` already contains `main` at `7d8842f`. If `main` has moved, merge it into `phase-2` first.
- Before opening the pull request, consider removing generated archives (`output/*.zip`): the raw data and the
  scripts that build them are already in the repository.
- Confirm that no `key.pem` is tracked and that both suites pass, including `tests/p2_analysis`.

## Architecture

```text
browser  --HTTP on 127.0.0.1-->  netbench.web  --files-->  var/jobs/   --> worker (root, Kasra)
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

## N1. API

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

## N2. Security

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

## N3. New experiment page

- Three groups: **Network** (link rate, RTT, bottleneck ours or next router), **Queue** (discipline, limit, ECN,
  shaper, sharing), **Traffic** (bulk users, transport, connections, load, short downloads, duration).
- Start with an example, not an empty form. Advanced fields are closed by default.
- Explain each choice in one short sentence, for example: "CoDel drops or marks packets when they stay in the
  queue too long."
- Turn off options that contradict each other and say why. Hide or disable queues that `doctor` reports as
  missing, with the reason.
- Show the expected duration (`repetitions x (duration + about 15 s)`), warn when it is over 10 minutes, and
  show the normalized spec on request.
- Show server validation problems next to their fields.

## N4. Progress page

- Show the state, phase, elapsed time, repetition number and a cancel button. Poll once per second and slow down
  to 5 s when the tab is hidden.
- Live charts: backlog in packets, and completion time of each short download as points. Label them "live,
  not validated".
- Handle every state: waiting for a worker, running, cleaning up, cancelled, failed with its message, finished.
  If a job stays queued for 10 s with no worker lock, show the command that starts the worker.
- Reloading the page or restarting the web server must not lose a job.

## N5. Result and comparison pages

**One run:** accepted or rejected with a plain explanation of each reason code; the spec in one line; p50, p95,
failures, goodput, queue delay, drops, marks; the completion-time CDF; queue delay and goodput over time.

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

## N6. Ready examples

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

`quick-check` uses a 20 s duration, window 5 to 18 s, and 20 short downloads from t = 5 s. `expect` describes the
direction to look for and never promises a number. A test validates every example with `normalize`.

## N7. Quality

- Works at 1280 px and at 375 px width, by keyboard, and with visible focus. Status is never shown by color
  alone. Text contrast is at least 4.5:1.
- Interface text is English and uses the terms of the shared plan.
- Works offline. Test current Chrome and Firefox.
- Empty, loading and error states exist for every page.
- API tests use a temporary directory and an ephemeral port. A browser check covers: open example, validate,
  start, watch, finish, compare, cancel.

## Order and hand-offs

- N0 first, because everyone depends on it.
- N1 to N6 need only the fixtures, the fake worker and Kasra's `spec.py`. Until `spec.py` is merged, use a
  stub that accepts the fixture specs.
- Integration at G6: replace the fake worker with `python3 -m netbench.lab worker`, run three examples on the lab
  machine, cancel one, and compare the page's numbers with `runs.csv`.

## Definition of done

- [ ] A new user runs `quick-check` and reads its result without help
- [ ] The web process has no root and all security tests pass
- [ ] The page's numbers equal `runs.csv` and `cells.csv`
- [ ] Cancel, failure, missing worker and unsupported queue are all handled clearly
- [ ] The final campaign can be explored on a machine without the lab
