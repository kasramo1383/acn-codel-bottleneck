# Module API (1.0)

## Scope

`netbench/core/contracts.py` contains declarations only. This step implements no
registry, CLI, configuration loader, clock, output writer, lifecycle, transport,
or workload. `Clock`, `Cancellation`, and `OutputSink` are typing protocols, not
working services. Importing these modules performs no I/O or background work.
The implementation uses only Python's standard library; Python 3.10+ is required.

## PluginSpec

A future plugin exposes `get_plugin() -> PluginSpec[Config]`. It contains:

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
start threads, open connections, or write files. Core constructs the effective
plugin config in a later step; this contract does not prescribe that mechanism.

## RunContext

- `run_id`: unique run identifier, assigned by core.
- `common_config`: read-only view by contract of effective common JSON settings.
- `clock`: `monotonic()` returns seconds; `utc_now()` returns aware UTC datetime;
  `wait_until(deadline)` accepts an absolute monotonic deadline. These methods
  define an injectable interface only. Cancellation-aware waiting is future work.
- `cancellation`: read-only `cancelled` flag and optional `reason`. Plugins must
  stop new work and clean up in-flight work when cancellation is observed.
- `output`: `emit(stream, record)` accepts plugin fields only. Core adds common
  columns. `register_artifact(name, path, media_type)` declares an existing
  ancillary file with a run-relative path; it does not write that file.
- `logger`: standard-library `logging.Logger` supplied by core.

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

These are requirements for a future sink and lifecycle implementation; the
current protocol provides no locking, writing, or exception handling.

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
is accepted only for nullable fields. Schema/type enforcement belongs to the
future output module; these dataclasses only describe the contract.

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
No runtime compatibility checks exist yet: a future loader must enforce these
rules before calling plugin hooks, and future context additions must preserve
older plugin usage.

See `OUTPUT_SCHEMA.md` for serialization and `METRICS.md` for calculations.
