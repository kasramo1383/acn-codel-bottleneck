"""Plugin interfaces and versioned data definitions; no service implementations."""

from argparse import ArgumentParser
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from logging import Logger
from pathlib import Path
from typing import Callable, Generic, Mapping, Protocol, TypeAlias, TypeVar


API_VERSION = "1.0"
SCHEMA_VERSION = "1.0"
JsonValue: TypeAlias = (
    str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]
)
CsvValue: TypeAlias = str | int | float | bool | None
Config = TypeVar("Config")


class PluginKind(str, Enum):
    """Describe a plugin's responsibility."""

    WORKLOAD = "workload"
    ANALYSIS = "analysis"
    TOOL = "tool"


class RunStatus(str, Enum):
    """Describe the terminal state of the complete run."""

    SUCCESS = "success"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    INVALID = "invalid"


class RequestStatus(str, Enum):
    """Separate completed requests, operational failures, and cancellation."""

    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CsvType(str, Enum):
    """Name the supported logical CSV cell types."""

    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"


@dataclass(frozen=True)
class CsvColumn:
    """Declare a CSV column's name, type, nullability, and optional unit."""

    name: str
    type: CsvType
    nullable: bool = False
    unit: str | None = None


@dataclass(frozen=True)
class CsvStream:
    """Declare a named CSV stream and its ordered plugin-owned columns."""

    name: str
    columns: tuple[CsvColumn, ...]


CSV_COMMON_COLUMNS = (
    CsvColumn("run_id", CsvType.STRING),
    CsvColumn("schema_version", CsvType.STRING),
    CsvColumn("plugin_name", CsvType.STRING),
    CsvColumn("plugin_api_version", CsvType.STRING),
    CsvColumn("plugin_output_schema_version", CsvType.STRING),
)


class Clock(Protocol):
    """Describe replaceable time services without providing a real clock."""

    def monotonic(self) -> float:
        """Return monotonic seconds in this clock's local time domain."""
        ...

    def utc_now(self) -> datetime:
        """Return a timezone-aware UTC datetime."""
        ...

    def wait_until(self, deadline: float) -> None:
        """Wait until an absolute monotonic deadline."""
        ...


class Cancellation(Protocol):
    """Expose a read-only cancellation signal to a plugin."""

    @property
    def cancelled(self) -> bool:
        """Return whether the run has been asked to stop."""
        ...

    @property
    def reason(self) -> str | None:
        """Return the cancellation reason, or None before cancellation."""
        ...


class OutputSink(Protocol):
    """Describe the core-owned output boundary without implementing writes."""

    def emit(self, stream: str, record: Mapping[str, CsvValue]) -> None:
        """Accept one plugin-owned record matching a declared stream."""
        ...

    def register_artifact(
        self, name: str, path: str, media_type: str
    ) -> None:
        """Register an existing ancillary file with a run-relative path."""
        ...


@dataclass(frozen=True)
class RunContext:
    """Carry shared run metadata and injected service interfaces."""

    run_id: str
    common_config: Mapping[str, JsonValue]
    clock: Clock
    cancellation: Cancellation
    output: OutputSink
    logger: Logger
    artifact_dir: Path


@dataclass(frozen=True)
class PluginResult:
    """Return terminal status and plugin-owned JSON results to the core."""

    status: RunStatus
    stop_reason: str | None = None
    results: Mapping[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True)
class PluginSpec(Generic[Config]):
    """Declare plugin metadata, configuration, streams, and entry points."""

    name: str
    kind: PluginKind
    api_version: str
    output_schema_version: str
    config_type: type[Config]
    streams: tuple[CsvStream, ...]
    configure_parser: Callable[[ArgumentParser], None]
    validate: Callable[[Config], None]
    run: Callable[[RunContext, Config], PluginResult]
