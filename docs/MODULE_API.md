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
| `api_version` | Plugin/core interface version; initially `1.0` |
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

`API_VERSION` and `SCHEMA_VERSION` are independent `major.minor` strings starting
at `1.0`. Plugin output versions follow the same format. Optional additions
increment minor; removing/renaming a field or changing type, unit, or meaning
increments major. Readers ignore unknown fields/columns, read columns by name,
and treat absent optional fields as missing. Unsupported majors must be rejected
explicitly. Runtime compatibility checks belong to later steps.

See `OUTPUT_SCHEMA.md` for serialization and `METRICS.md` for calculations.
