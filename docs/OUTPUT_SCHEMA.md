# Output Schema (1.0)

`netbench/core/output.py` implements this contract with `OutputWriter`.
Only core writes standard CSV streams and `summary.json`. A plugin may create
ancillary artifacts and register them through its context.

## Common JSON envelope

`summary.json` has these top-level fields:

| Field | Type / meaning |
| --- | --- |
| `schema_version` | String, shared envelope version (`1.0`) |
| `run_id` | String, shared run identity |
| `plugin` | Object with `name`, `kind`, `api_version`, `output_schema_version` |
| `config` | Object with `common` and `plugin` effective configuration objects |
| `label` | String or null, experiment label |
| `environment` | Object, captured environment metadata |
| `status` | `success`, `failed`, `interrupted`, or `invalid` |
| `stop_reason` | Machine-readable string or null |
| `warnings` | Array of strings |
| `artifacts` | Array of objects with `name`, `path`, `media_type` |
| `streams` | Array of stream declarations described below |
| `results` | Object, plugin-owned results from PluginResult |

All listed fields are required; nullable fields may be null. No short/bulk
counters are imposed on other plugins. A `streams` entry contains `name`,
run-relative `path`, and the complete ordered `columns`, including core columns.
Each column object has `name`, `type`, `nullable`, and `unit` (string or null).
Artifacts also use run-relative paths. Path safety and file ownership enforcement
are responsibilities of the writer.

JSON must be UTF-8 with finite numeric values only: missing measurements use
`null`, never NaN or Infinity. `JsonValue` describes the allowed value shapes;
type annotations alone do not validate serialization or reject nonfinite floats.

## CSV streams

Each stream has a UTF-8 CSV file with a header. Common non-null string columns
come first, in this order (`CSV_COMMON_COLUMNS`):

1. `run_id`
2. `schema_version`
3. `plugin_name`
4. `plugin_api_version`
5. `plugin_output_schema_version`

Plugin columns follow in declaration order. Core injects these identity/version
values; a plugin must not supply or override them. Every row must follow its
stream schema. Integers exclude booleans; numbers accept finite int/float values
but not booleans. Boolean cells serialize as `true` or `false`. Numbers use a
locale-independent decimal representation. Standard CSV quoting handles commas,
quotes, and embedded newlines.

Explicit serialization choice for this step: nullable cells use the literal
`\N`. Before CSV quoting, every backslash in a string value is doubled; readers
recognize an exact `\N` as null first, then unescape doubled backslashes in
string cells. This distinguishes null, empty string, and a literal `\N` string.
The writer implements this encoding; a reader is not implemented here.

## Versions and readers

`schema_version` versions the shared envelope and common columns;
`plugin.api_version` declares the minimum required core code-interface version;
`plugin.output_schema_version` versions plugin records and results.

Versions use `major.minor`. The following reader rules apply to shared and plugin
output schemas, not API compatibility (see `MODULE_API.md`).
Adding an optional field/column is a minor change;
removing, renaming, or changing type, units, or meaning is a major change.
Optional means a compatible reader can accept its absence in an older minor
schema; nullable separately describes whether an existing cell can contain null.
Readers ignore unknown fields, select CSV columns by name rather than index,
and reject unsupported major versions. A new minor column must be nullable or
have a documented missing-value interpretation. No compatibility reader is
implemented. The writer emits the current schema version.


## D5 experiment artifacts (supplemental)

`netbench.experiments` does not change the client schema. Its unique experiment
attempt ID links to the core pair's `run_id` through `attempt.json` and the
`client_run_id` column in `attempts.csv`. `plan.json` retains original slots and
replacement chains; one attempt directory is reserved exclusively per UUID.
`evidence/snapshots.json` records the shared monotonic origin, checkpoint, target,
actual start/end times relative to origin, raw stdout/stderr paths and command
exit status. Raw snapshot stdout now includes `tc -s class` as well as qdisc and
link counters. A nonzero or missing exit status is incomplete evidence.

The main attempt CSV retains accepted, rejected, and pending rows. It includes
all D5 counts/metrics, reasons and warnings, replacement links, baseline ID,
TX rate/backlog/drop verdict and artifact paths. Lists/maps are JSON CSV fields;
null is `\N`, never zero. `evaluation.json` preserves each attempted run's full
offline verdict and parsed shaped-leaf samples. `cells.csv` reports each metric
per cell, all accepted per-run values, median/minimum/maximum, completeness,
and rejection counts/reasons, without pooling requests across runs. See the
[execution guide](EXPERIMENTS.md) and `netbench/experiments/evaluation.py:COLUMNS`
for the supplemental columns and exact workflow. Keep separate tables for fault
and packet-drop trials.
