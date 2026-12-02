"""Public declarations and a minimal executable plugin contract."""

from argparse import ArgumentParser
from logging import Logger
from pathlib import Path
import unittest
from unittest.mock import Mock

from netbench.core.contracts import (
    API_VERSION,
    CSV_COMMON_COLUMNS,
    SCHEMA_VERSION,
    Cancellation,
    Clock,
    CsvColumn,
    CsvStream,
    CsvType,
    OutputSink,
    PluginKind,
    PluginResult,
    PluginSpec,
    RunContext,
    RunStatus,
)


class ContractTests(unittest.TestCase):
    """Check stable column order, result ownership, and plugin entry points."""

    def test_common_csv_column_order(self):
        """Common CSV metadata retains its documented order."""
        self.assertEqual(
            tuple(column.name for column in CSV_COMMON_COLUMNS),
            (
                "run_id",
                "schema_version",
                "plugin_name",
                "plugin_api_version",
                "plugin_output_schema_version",
            ),
        )

    def test_default_results_are_independent(self):
        """Updating one default results mapping leaves another result unchanged."""
        first = PluginResult(RunStatus.SUCCESS)
        second = PluginResult(RunStatus.SUCCESS)
        self.assertIsNot(first.results, second.results)
        first.results["count"] = 1
        self.assertEqual(first.results, {"count": 1})
        self.assertEqual(second.results, {})

    def test_minimal_plugin_with_fake_context(self):
        """A plugin can parse, validate, emit through injected services, and return."""
        def configure_parser(parser):
            """Declare a single plugin-owned option."""
            parser.add_argument("--count", type=int, default=1)

        def validate(count):
            """Require a positive count."""
            if count <= 0:
                raise ValueError("count must be positive")

        def run(context, count):
            """Emit one record unless cancellation has been requested."""
            if context.cancellation.cancelled:
                return PluginResult(RunStatus.INTERRUPTED, context.cancellation.reason)
            context.output.emit("samples", {
                "count": count,
                "elapsed_s": context.clock.monotonic(),
            })
            return PluginResult(RunStatus.SUCCESS, results={"count": count})

        plugin = PluginSpec(
            name="example",
            kind=PluginKind.TOOL,
            api_version=API_VERSION,
            output_schema_version=SCHEMA_VERSION,
            config_type=int,
            streams=(CsvStream("samples", (
                CsvColumn("count", CsvType.INTEGER),
                CsvColumn("elapsed_s", CsvType.NUMBER, unit="s"),
            )),),
            configure_parser=configure_parser,
            validate=validate,
            run=run,
        )
        clock = Mock(spec=Clock)
        clock.monotonic.return_value = 12.5
        cancellation = Mock(spec=Cancellation)
        cancellation.cancelled = False
        cancellation.reason = None
        output = Mock(spec=OutputSink)
        context = RunContext(
            run_id="test-run",
            common_config={},
            clock=clock,
            cancellation=cancellation,
            output=output,
            logger=Logger("test-plugin"),
            artifact_dir=Path("results/test-run"),
        )
        parser = ArgumentParser()
        plugin.configure_parser(parser)
        config = plugin.config_type(parser.parse_args(["--count", "3"]).count)
        self.assertIsNone(plugin.validate(config))
        with self.assertRaises(ValueError):
            plugin.validate(0)
        result = plugin.run(context, config)
        self.assertEqual(result.status, RunStatus.SUCCESS)
        self.assertIsNone(result.stop_reason)
        self.assertEqual(result.results, {"count": 3})
        output.emit.assert_called_once_with("samples", {"count": 3, "elapsed_s": 12.5})


if __name__ == "__main__":
    unittest.main()
