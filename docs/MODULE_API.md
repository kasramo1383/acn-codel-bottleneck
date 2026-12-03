# Module API (1.0)

## Scope

`netbench/core/contracts.py` contains declarations only. The separate
`netbench/core/output.py` implements `OutputWriter`, the synchronous output sink.
`netbench/core/runtime.py` implements `SystemClock` and `CancellationFlag`.
`netbench/__main__.py` loads the two built-in client plugins; the client
coordinator lives in `netbench/core/runner.py`. There is no dynamic registry or
external configuration loader. `Clock`, `Cancellation`, and `OutputSink` are typing protocols.
Importing these modules performs no I/O or background work.
The implementation uses only Python's standard library; Python 3.10+ is required.

## PluginSpec

A plugin exposes `get_plugin() -> PluginSpec[Config]`. It contains:

| Field | Contract |
| --- | --- |
| `name` | Unique command name, independent of other plugins |
| `kind` | `PluginKind.WORKLOAD`, `ANALYSIS`, or `TOOL` |
| `api_version` | Minimum required core API version; initially `1.0` |
| `output_schema_version` | Plugin-owned records/results version; initially `1.0` |
| `config_type` | Plugin-owned configuration class |
| `streams` | Tuple of `CsvStream` declarations |
| `configure_parser(parser)` | Add plugin-specific argparse options only; no execution or I/O |
| `validate(config)` | Return None for valid config; raise readable ValueError otherwise; no workload execution |
| `run(context, config)` | Return PluginResult; no direct standard CSV/JSON writes |

A plugin must not import another plugin. Its import and `get_plugin()` must not
start threads, open connections, or write files. The CLI calls each client's
`configure_parser`, constructs its dataclass from matching argparse fields,
and validates settings before creating output or starting work.

## Client CLI and coordination

Run from the repository root, without sudo:

```sh
python3 -m netbench run short --server-url http://127.0.0.1:8080
python3 -m netbench run bulk --server-url http://127.0.0.1:8080 --load light
python3 -m netbench pair --server-url http://127.0.0.1:8080 --load heavy --label baseline
python3 -m netbench pair --help
```

`run short` and `run bulk` expose their plugin's parser options. `pair` exposes
both sets, with one shared `--server-url`. All commands support `--results-dir`
(default `results`), `--label`, and `--start-at SECONDS`. The latter is a finite
**absolute `time.monotonic()` value**, not UTC or a relative delay. Both clients
wait cooperatively until that origin before starting work. A past origin is
not rebased; the short schedule and bulk windows retain their original bounds.
Without it, the coordinator samples one origin before launching workers.
Standalone runs also accept the existing `--origin-s` (short) or
`--start-monotonic` (bulk), but not together with `--start-at`. Pair runs reject
these independent origin options: only `--start-at` controls their shared origin.

`execute(plugins, configs, *, results_dir="results", label=None,
start_at=None, cancellation=None)` returns `(artifact_dir, PluginResult)`.
It builds `RunContext` and `OutputWriter`, then runs each client on its own
thread in the **same process**, sharing the clock, cancellation flag, output,
run ID, directory, and exact origin. It injects that origin into
`ShortConfig.origin_s` and `BulkConfig.start_monotonic`. `configs` is a mapping
keyed by client name; effective settings, including the injected origin, are
saved in the output configuration. The coordinator joins every client before
finalizing output; it does not kill threads or retry requests.

Each invocation creates one fresh run directory and prints its absolute path
on completion. Standalone runs retain their plugin's standard CSV/summary
format. A pair is a composite `pair` output plugin with `short_requests.csv`,
`bulk.csv`, and one `summary.json`; CSV common `plugin_name` is `pair` for both
streams. `config.plugin.short` and `config.plugin.bulk` retain each effective
configuration. `config.common.start_monotonic` and `results.start_monotonic`
record the shared origin. `results.clients.short` and `results.clients.bulk`
each contain `status`, `stop_reason`, and the unchanged plugin-owned `results`.
Client warnings are retained there and prefixed by client name in the common
warnings envelope.

The first observed non-success client result (`failed`, `invalid`, or
`interrupted`), or exception escaping a client, requests cancellation of its
peer. `results.first_problem` preserves the initiating client's `plugin`,
`status`, and `stop_reason`; a peer's subsequent interruption cannot replace
it. Exceptions become `failed` / `plugin_exception` with their type and message
in that client's results. The aggregate status follows the first problem,
not the order in which threads are joined. Successful completion sets
`first_problem` to null. SIGINT/SIGTERM request shared cancellation and retain
partial results; external cancellation uses `plugin: null` and the signal name
as `stop_reason`. An injected `CancellationFlag` also supports programmatic
cancellation. Plugins must observe cancellation cooperatively.

Exit codes are 0 for success, 1 for failed/invalid runs or output errors,
2 for argument/configuration errors, and 130 for interruption (including
SIGTERM). An output error during finalization cannot guarantee a complete
summary; existing partial artifacts remain. Operational short-request failures
remain measured outcomes, not coordinator failures. CLI success does not imply
that D5 run acceptance/evidence requirements have passed.

## RunContext

- `run_id`: unique run identifier, assigned by core.
- `common_config`: read-only view by contract of effective common JSON settings.
- `clock`: `monotonic()` returns seconds; `utc_now()` returns aware UTC datetime;
  `wait_until(deadline)` accepts an absolute monotonic deadline. These methods
  are implemented by `SystemClock`; nonfinite deadlines raise `ValueError`, and
  elapsed deadlines return immediately. `SystemClock.wait_until` itself is not
  cancellation-aware; the coordinator polls shared-origin waits every 10 ms.
- `cancellation`: read-only `cancelled` flag and optional `reason`. Plugins must
  stop new work and clean up in-flight work when cancellation is observed.
  `CancellationFlag.cancel(reason=None)` is thread-safe and preserves the first
  request, including an absent or empty reason; later calls do nothing.
- `output`: `emit(stream, record)` accepts plugin fields only. Core adds common
  columns. `register_artifact(name, path, media_type)` declares an existing
  ancillary file with a run-relative path; it does not write that file.
- `logger`: standard-library `logging.Logger` supplied by core.
- `artifact_dir`: `pathlib.Path` of the run directory, supplied by core from
  `OutputWriter.artifact_dir`. Plugins may create ancillary files here, then
  register their run-relative paths; standard CSV files and `summary.json`
  remain core-owned. This field completes the initial API 1.0 contract; the
  API version remains `1.0`.

`Mapping` annotations express ownership; frozen dataclasses prevent field
reassignment but do not recursively freeze nested dictionaries or JSON lists.
Plugins must not mutate supplied context mappings.

## OutputSink.emit concurrency and failures

Multiple worker threads may call the same sink's `emit` concurrently, even for
one stream. The sink must be thread-safe and serialize writes without interleaving
records; ordering between concurrent calls is unspecified. `emit` is synchronous
and may block for serialization or output I/O. Plugins must account for this delay
and must not mutate a record during its call.

A successful return means the record was written, not necessarily durably synced
to disk. Write failures must raise an exception in the calling thread, not be
silently dropped or deferred to a background writer. Failed writes may leave
partial output; no rollback or safe retry is guaranteed. The plugin must forward
worker failures to its run coordinator, stop new work, clean up workers/resources,
and return `PluginResult` with `RunStatus.FAILED` (suggested `stop_reason`:
`output_error`), or let the exception escape `run` for core to mark the run failed.
It must not report success after an output failure.

`OutputWriter` implements these sink guarantees; the protocol itself provides
no locking, writing, or exception handling. The client coordinator converts
escaping exceptions to failed results and cancels the peer before finalization.

## OutputWriter

Construct `OutputWriter(plugin, *, results_dir="results", label=None,
common_config=None, plugin_config=None, environment=None)` with a `PluginSpec`
and JSON configuration/metadata objects. Construction creates a fresh directory
and each declared CSV header. `run_id` combines a UTC timestamp, sanitized label
(or `run`), and a random suffix. An existing run directory raises
`FileExistsError`; it is never reused. `run_id` and the absolute `artifact_dir`
are available to the caller for constructing `RunContext`.

`emit` checks exact fields, nullability and logical cell types, then writes and
closes the stream file synchronously under a shared lock. Validation raises
`ValueError`; I/O exceptions propagate unchanged in the calling thread. It uses
the null/backslash encoding in `OUTPUT_SCHEMA.md`.

`register_artifact` accepts existing regular files at relative POSIX paths only.
Absolute paths (including Windows paths), parent traversal, symlink components,
and the reserved standard filenames are rejected. Names and paths must be unique.
Artifact paths are rechecked during finalization.

`finalize(result, *, warnings=None)` builds every required summary field from
the captured metadata and `PluginResult`, validates finite JSON values, and
creates `summary.json` exclusively. It accepts a list of string warnings. After
successful finalization, further emits, registrations and finalizations raise
`ValueError`. Failed I/O may leave partial files; no rollback is promised.

## Results and statuses

`PluginResult(status, stop_reason=None, results={})` contains only the plugin's
terminal status, optional machine-readable reason, and plugin-specific JSON
results. Each default results mapping is independent. Core builds the common
summary envelope. Reasons are extensible strings, not a closed enum.

| RunStatus | Meaning |
| --- | --- |
| `success` | Run completed its intended work with valid measurements |
| `failed` | Execution failed, including unexpected plugin errors |
| `interrupted` | Explicit cancellation/manual stop prevented completion |
| `invalid` | Experimental validity was lost, e.g. a resource guard was hit |

Operational request failures do not necessarily make the whole run `failed`:
a completed experiment can legitimately measure failed requests.
`RequestStatus` separates `success`, `failed`, and `cancelled`. A never-started
scheduled request is not an attempted request. Cancellation is not a network
failure and must not enter timeout-penalized p95. Partial/invalid runs must not
silently be pooled with completed experiments.

## CSV declarations and versions

`CsvStream(name, columns)` defines an ordered tuple of
`CsvColumn(name, type, nullable=False, unit=None)`. Types are `string`, `integer`,
`number`, and `boolean`; use explicit units such as `ms`, `s`, `bytes`, `Mbps`.
Stream names and column names must be nonempty and unique in their scope;
plugin columns must not reuse names in `CSV_COMMON_COLUMNS`.
`emit` must supply every declared field; unknown fields are invalid, and `None`
is accepted only for nullable fields. Schema/type enforcement belongs to
`OutputWriter`; these dataclasses only describe the contract.

`SCHEMA_VERSION` and plugin output versions use `major.minor`, independently of
the API version. Optional output additions increment minor; removing/renaming a
field or changing type, unit, or meaning increments major. Readers ignore unknown
fields/columns, read columns by name, and treat absent optional fields as missing.
Unsupported schema majors must be rejected explicitly.

## API version compatibility

`API_VERSION` is the core's provided `major.minor` interface version.
`PluginSpec.api_version` is the minimum core API required, not the newest version
it was tested against. Core accepts a plugin only when majors match and the core
minor is at least the required minor (compare version components numerically).

| Core API | Plugin `api_version` | Decision |
| --- | --- | --- |
| `1.0` | `1.0` | Accept |
| `1.0` | `1.1` | Reject: required capability may be absent |
| `1.1` | `1.0` | Accept: older plugin remains supported |
| `1.1` | `1.1` | Accept |
| `2.0` | `1.0` | Reject: different major |

An API minor adds capabilities without breaking existing plugins, e.g. a context
service that older plugins need not use. Removing/renaming interfaces, changing
signatures incompatibly, or changing existing behavioral guarantees requires a
major bump. These rules are separate from output schema reader compatibility.

Simple recommendation: use the existing `api_version` as the minimum requirement;
no extra metadata field is needed. A plugin requiring a context capability added
in API `1.1` must declare `api_version="1.1"`, even if its output schema stays
`1.0`. Merely testing on core `1.1` does not require raising the minimum.
The CLI checks built-in plugin API compatibility before calling parser hooks;
the coordinator checks it again before validating effective configurations.
Future context additions must preserve older plugin usage.

See `OUTPUT_SCHEMA.md` for serialization and `METRICS.md` for calculations.
