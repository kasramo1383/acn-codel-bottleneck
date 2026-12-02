"""Synchronous, schema-checked run output using only the standard library."""

import csv
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
from threading import Lock
from typing import Mapping
from uuid import uuid4

from .contracts import (
    CSV_COMMON_COLUMNS,
    SCHEMA_VERSION,
    CsvColumn,
    CsvType,
    CsvValue,
    JsonValue,
    OutputSink,
    PluginResult,
    PluginSpec,
    RunStatus,
)


def _validate_json(value: JsonValue) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        pass
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("JSON numbers must be finite")
    elif isinstance(value, list):
        for item in value:
            _validate_json(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("JSON object keys must be strings")
            _validate_json(item)
    else:
        raise ValueError("unsupported JSON value")


def _json_text(value: JsonValue) -> str:
    _validate_json(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)


def _cell(column: CsvColumn, value: CsvValue) -> str:
    if value is None:
        if column.nullable:
            return r"\N"
        raise ValueError(f"{column.name}: null is not allowed")
    valid = {
        CsvType.STRING: isinstance(value, str),
        CsvType.INTEGER: isinstance(value, int) and not isinstance(value, bool),
        CsvType.NUMBER: isinstance(value, (int, float))
        and not isinstance(value, bool)
        and (not isinstance(value, float) or math.isfinite(value)),
        CsvType.BOOLEAN: isinstance(value, bool),
    }
    if not valid[column.type]:
        raise ValueError(f"{column.name}: expected {column.type.value}")
    if isinstance(value, str):
        return value.replace("\\", "\\\\")
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class OutputWriter(OutputSink):
    """Own one run directory and its standard files; perform no plugin execution."""

    def __init__(
        self,
        plugin: PluginSpec,
        *,
        results_dir: str | Path = "results",
        label: str | None = None,
        common_config: Mapping[str, JsonValue] | None = None,
        plugin_config: Mapping[str, JsonValue] | None = None,
        environment: Mapping[str, JsonValue] | None = None,
    ) -> None:
        if label is not None and not isinstance(label, str):
            raise ValueError("label must be a string or null")
        self._lock = Lock()
        self._finalized = False
        self._streams = {}
        common_names = {column.name for column in CSV_COMMON_COLUMNS}
        for stream in plugin.streams:
            if (
                not isinstance(stream.name, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", stream.name)
                or stream.name in self._streams
            ):
                raise ValueError("stream names must be safe, nonempty and unique")
            names = set(common_names)
            for column in stream.columns:
                if (
                    not isinstance(column.name, str)
                    or not column.name
                    or column.name in names
                    or not isinstance(column.type, CsvType)
                    or not isinstance(column.nullable, bool)
                    or (column.unit is not None and not isinstance(column.unit, str))
                ):
                    raise ValueError("invalid or duplicate stream column")
                names.add(column.name)
            self._streams[stream.name] = stream
        self._metadata = json.loads(_json_text({
            "schema_version": SCHEMA_VERSION,
            "plugin": {
                "name": plugin.name,
                "kind": plugin.kind.value,
                "api_version": plugin.api_version,
                "output_schema_version": plugin.output_schema_version,
            },
            "config": {
                "common": dict(common_config or {}),
                "plugin": dict(plugin_config or {}),
            },
            "label": label,
            "environment": dict(environment or {}),
        }))
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        safe_label = re.sub(r"[^A-Za-z0-9_-]+", "-", label or "run").strip("-")
        self.run_id = f"{stamp}-{safe_label[:80] or 'run'}-{uuid4().hex[:12]}"
        root = Path(results_dir)
        root.mkdir(parents=True, exist_ok=True)
        self.artifact_dir = root.resolve() / self.run_id
        self.artifact_dir.mkdir(exist_ok=False)
        self._common = (
            self.run_id, SCHEMA_VERSION, plugin.name, plugin.api_version,
            plugin.output_schema_version,
        )
        self._artifacts = []
        self._reserved = {"summary.json"} | {
            f"{name}.csv" for name in self._streams
        }
        for stream in self._streams.values():
            with self._open(f"{stream.name}.csv", exclusive=True) as handle:
                csv.writer(handle).writerow([
                    column.name for column in CSV_COMMON_COLUMNS + stream.columns
                ])

    def _open(self, name: str, *, exclusive: bool = False):
        flags = os.O_WRONLY | os.O_NOFOLLOW
        flags |= os.O_CREAT | os.O_EXCL if exclusive else os.O_APPEND
        descriptor = os.open(self.artifact_dir / name, flags, 0o666)
        return os.fdopen(descriptor, "w", encoding="utf-8", newline="")

    def _ensure_active(self) -> None:
        if self._finalized:
            raise ValueError("run output is already finalized")

    def emit(self, stream: str, record: Mapping[str, CsvValue]) -> None:
        """Validate and write one complete row in the calling thread."""
        with self._lock:
            self._ensure_active()
            if stream not in self._streams:
                raise ValueError(f"unknown stream: {stream}")
            columns = self._streams[stream].columns
            if set(record) != {column.name for column in columns}:
                raise ValueError("record fields must exactly match stream columns")
            row = [
                _cell(column, value)
                for column, value in zip(CSV_COMMON_COLUMNS, self._common)
            ] + [_cell(column, record[column.name]) for column in columns]
            with self._open(f"{stream}.csv") as handle:
                csv.writer(handle).writerow(row)

    def _artifact_path(self, path: str) -> Path:
        if not isinstance(path, str) or not path or "\\" in path:
            raise ValueError("artifact path must be a relative POSIX file path")
        relative = Path(path)
        if (
            relative.is_absolute()
            or PureWindowsPath(path).drive
            or ".." in relative.parts
            or relative.name in self._reserved
        ):
            raise ValueError("unsafe or reserved artifact path")
        candidate = self.artifact_dir
        for component in relative.parts:
            candidate = candidate / component
            if candidate.is_symlink():
                raise ValueError("artifact paths must not contain symlinks")
        if not candidate.is_file():
            raise ValueError("artifact must be an existing regular file")
        return relative

    def register_artifact(self, name: str, path: str, media_type: str) -> None:
        """Register an existing ancillary file without writing it."""
        with self._lock:
            self._ensure_active()
            if not isinstance(name, str) or not name:
                raise ValueError("artifact name must be a nonempty string")
            if not isinstance(media_type, str) or not media_type:
                raise ValueError("artifact media_type must be a nonempty string")
            relative = self._artifact_path(path).as_posix()
            if any(item["name"] == name or item["path"] == relative
                   for item in self._artifacts):
                raise ValueError("artifact name and path must be unique")
            self._artifacts.append({
                "name": name, "path": relative, "media_type": media_type,
            })

    def finalize(
        self, result: PluginResult, *, warnings: list[str] | None = None
    ) -> None:
        """Write the complete summary envelope and finish this output sink."""
        with self._lock:
            self._ensure_active()
            if not isinstance(result.status, RunStatus):
                raise ValueError("invalid run status")
            if result.stop_reason is not None and not isinstance(result.stop_reason, str):
                raise ValueError("stop_reason must be a string or null")
            if warnings is not None and (
                not isinstance(warnings, list)
                or any(not isinstance(warning, str) for warning in warnings)
            ):
                raise ValueError("warnings must be an array of strings")
            for artifact in self._artifacts:
                self._artifact_path(artifact["path"])
            streams = [{
                "name": stream.name,
                "path": f"{stream.name}.csv",
                "columns": [{
                    "name": column.name, "type": column.type.value,
                    "nullable": column.nullable, "unit": column.unit,
                } for column in CSV_COMMON_COLUMNS + stream.columns],
            } for stream in self._streams.values()]
            text = _json_text({
                **self._metadata,
                "run_id": self.run_id,
                "status": result.status.value,
                "stop_reason": result.stop_reason,
                "warnings": warnings if warnings is not None else [],
                "artifacts": self._artifacts,
                "streams": streams,
                "results": dict(result.results),
            })
            with self._open("summary.json", exclusive=True) as handle:
                handle.write(text + "\n")
            self._finalized = True
