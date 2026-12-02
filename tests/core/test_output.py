"""Run output encoding, validation, concurrency and ownership checks."""

from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import get_ident
import unittest
from unittest.mock import Mock, patch

from netbench.core.contracts import (
    API_VERSION, CSV_COMMON_COLUMNS, SCHEMA_VERSION,
    CsvColumn, CsvStream, CsvType, PluginKind, PluginResult, PluginSpec, RunStatus,
)
from netbench.core.output import OutputWriter


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "results"
        self.plugin = PluginSpec(
            name="example", kind=PluginKind.TOOL,
            api_version=API_VERSION, output_schema_version="2.3",
            config_type=dict,
            streams=(CsvStream("samples", (
                CsvColumn("text", CsvType.STRING, nullable=True),
                CsvColumn("count", CsvType.INTEGER),
                CsvColumn("elapsed", CsvType.NUMBER, unit="s"),
                CsvColumn("ok", CsvType.BOOLEAN),
            )),),
            configure_parser=lambda parser: None,
            validate=lambda config: None,
            run=lambda context, config: PluginResult(RunStatus.SUCCESS),
        )

    def writer(self, **kwargs):
        return OutputWriter(self.plugin, results_dir=self.root, **kwargs)

    def record(self, **changes):
        return {"text": "sample", "count": 1, "elapsed": 0.25, "ok": True,
                **changes}

    def rows(self, writer):
        with (writer.artifact_dir / "samples.csv").open(
            encoding="utf-8", newline=""
        ) as handle:
            return list(csv.reader(handle))

    def test_csv_null_empty_literal_and_backslashes(self):
        writer = self.writer(label="roundtrip")
        values = [None, "", r"\N", "\\", r"a\b\\c", 'a,"b"\n\u0633\u0644\u0627\u0645']
        for value in values:
            writer.emit("samples", self.record(text=value))
        rows = self.rows(writer)
        self.assertEqual(rows[0], [column.name for column in
                         CSV_COMMON_COLUMNS + self.plugin.streams[0].columns])
        self.assertEqual([row[5] for row in rows[1:]], [
            r"\N", "", r"\\N", "\\\\", r"a\\b\\\\c", 'a,"b"\n\u0633\u0644\u0627\u0645',
        ])
        for row, original in zip(rows[1:], values):
            decoded = None if row[5] == r"\N" else row[5].replace("\\\\", "\\")
            self.assertEqual(decoded, original)
            self.assertEqual(row[:5], [
                writer.run_id, SCHEMA_VERSION, "example", API_VERSION, "2.3",
            ])
            self.assertEqual(row[6:], ["1", "0.25", "true"])
        writer.emit("samples", self.record(elapsed=2, ok=False))
        self.assertEqual(self.rows(writer)[-1][-2:], ["2", "false"])

    def test_invalid_records_write_nothing(self):
        writer = self.writer()
        missing = self.record()
        del missing["text"]
        invalid = [missing, self.record(extra=1), self.record(run_id="spoof"),
                   self.record(text=4), self.record(count=True),
                   self.record(count=1.0), self.record(count=None),
                   self.record(elapsed=True), self.record(elapsed="1"),
                   self.record(elapsed=float("nan")),
                   self.record(elapsed=float("inf")),
                   self.record(elapsed=float("-inf")),
                   self.record(ok=1), self.record(ok=None)]
        for record in invalid:
            with self.subTest(record=record), self.assertRaises(ValueError):
                writer.emit("samples", record)
        with self.assertRaises(ValueError):
            writer.emit("unknown", self.record())
        self.assertEqual(len(self.rows(writer)), 1)

    def test_multiple_threads_write_complete_unique_rows(self):
        writer = self.writer()

        def produce(worker):
            for index in range(80):
                writer.emit("samples", self.record(
                    count=worker * 80 + index, text='long,"text"\n' * 50,
                ))

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(produce, range(8)))
        rows = self.rows(writer)
        self.assertEqual(len(rows), 641)
        self.assertEqual({int(row[6]) for row in rows[1:]}, set(range(640)))
        self.assertTrue(all(len(row) == 9 for row in rows))
        self.assertTrue(all(row[5] == 'long,"text"\n' * 50 for row in rows[1:]))

    def test_artifact_paths_and_reserved_files(self):
        writer = self.writer()
        folder = writer.artifact_dir / "evidence"
        folder.mkdir()
        evidence = folder / "counters.txt"
        evidence.write_text("backlog", encoding="utf-8")
        (writer.artifact_dir / "alias").symlink_to(folder, target_is_directory=True)
        (writer.artifact_dir / "link.txt").symlink_to(evidence)
        (writer.artifact_dir / "dangling").symlink_to(folder / "missing")
        outside = Path(self.temporary.name) / "outside.txt"
        outside.write_text("outside", encoding="utf-8")
        (writer.artifact_dir / "outside-link").symlink_to(outside)
        for path in [str(evidence), "../outside.txt", "evidence/../samples.csv",
                     "summary.json", "samples.csv", "evidence/samples.csv",
                     "alias/counters.txt", "link.txt", "outside-link", "dangling",
                     "missing", "evidence", "", ".", "C:/outside.txt",
                     r"C:\outside.txt", r"evidence\counters.txt"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                writer.register_artifact("bad", path, "text/plain")
        writer.register_artifact("counters", "evidence/counters.txt", "text/plain")
        with self.assertRaises(ValueError):
            writer.register_artifact("duplicate", "evidence/counters.txt", "text/plain")
        writer.finalize(PluginResult(RunStatus.SUCCESS))
        summary = json.loads((writer.artifact_dir / "summary.json").read_text())
        self.assertEqual(summary["artifacts"], [{
            "name": "counters", "path": "evidence/counters.txt",
            "media_type": "text/plain",
        }])

    def test_artifact_symlink_swap_rejected_at_finalize(self):
        writer = self.writer()
        artifact = writer.artifact_dir / "evidence.txt"
        artifact.touch()
        writer.register_artifact("evidence", "evidence.txt", "text/plain")
        artifact.unlink()
        artifact.symlink_to(writer.artifact_dir / "samples.csv")
        with self.assertRaises(ValueError):
            writer.finalize(PluginResult(RunStatus.SUCCESS))

    def test_duplicate_run_directory_raises_without_touching_files(self):
        instant = datetime(2026, 12, 3, 10, 20, 30, tzinfo=timezone.utc)
        with patch("netbench.core.output.datetime") as clock, patch(
            "netbench.core.output.uuid4", return_value=Mock(hex="a" * 32)
        ):
            clock.now.return_value = instant
            writer = self.writer(label="a/label")
            writer.emit("samples", self.record())
            original = (writer.artifact_dir / "samples.csv").read_bytes()
            with self.assertRaises(FileExistsError):
                self.writer(label="a/label")
            clock.now.assert_called_with(timezone.utc)
        self.assertEqual(writer.run_id, "20261203T102030.000000Z-a-label-aaaaaaaaaaaa")
        self.assertEqual((writer.artifact_dir / "samples.csv").read_bytes(), original)
        self.assertNotEqual(writer.run_id, self.writer().run_id)

    def test_summary_envelope_and_terminal_state(self):
        config = {"count": 3}
        label = "\u0633\u0644\u0627\u0645"
        writer = self.writer(label=label, common_config=config,
                             plugin_config={"size": 8}, environment={"host": "local"})
        config["count"] = 99
        writer.finalize(PluginResult(RunStatus.INVALID, "guard", {"metric": None}),
                        warnings=["partial"])
        summary = json.loads((writer.artifact_dir / "summary.json").read_text(
            encoding="utf-8"))
        self.assertEqual(set(summary), {
            "schema_version", "run_id", "plugin", "config", "label",
            "environment", "status", "stop_reason", "warnings", "artifacts",
            "streams", "results",
        })
        self.assertEqual(summary["config"], {"common": {"count": 3}, "plugin": {"size": 8}})
        self.assertEqual(summary["label"], label)
        self.assertEqual(summary["plugin"], {
            "name": "example", "kind": "tool", "api_version": API_VERSION,
            "output_schema_version": "2.3",
        })
        self.assertEqual(summary["results"], {"metric": None})
        self.assertEqual(summary["status"], "invalid")
        self.assertEqual(summary["stop_reason"], "guard")
        self.assertEqual(summary["warnings"], ["partial"])
        self.assertEqual(summary["streams"][0]["path"], "samples.csv")
        self.assertEqual(summary["streams"][0]["columns"][-2], {
            "name": "elapsed", "type": "number", "nullable": False, "unit": "s",
        })
        for operation in [lambda: writer.emit("samples", self.record()),
                          lambda: writer.register_artifact("a", "a", "text/plain"),
                          lambda: writer.finalize(PluginResult(RunStatus.SUCCESS))]:
            with self.assertRaises(ValueError):
                operation()

    def test_nonfinite_json_rejected_before_summary_write(self):
        writer = self.writer()
        for value in [float("nan"), float("inf"), float("-inf")]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    writer.finalize(PluginResult(RunStatus.SUCCESS, results={
                        "nested": [{"value": value}],
                    }))
                self.assertFalse((writer.artifact_dir / "summary.json").exists())
                for field in ["common_config", "plugin_config", "environment"]:
                    with self.assertRaises(ValueError):
                        self.writer(**{field: {"value": value}})
        writer.finalize(PluginResult(RunStatus.SUCCESS))

    def test_write_and_close_failures_reach_calling_worker(self):
        writer = self.writer()
        main_thread = get_ident()
        for failure_point in ["write", "__exit__"]:
            error = OSError("disk failure")
            handle = Mock()
            context = Mock()
            context.__enter__ = Mock(return_value=handle)
            context.__exit__ = Mock(return_value=False)
            getattr(handle if failure_point == "write" else context,
                    failure_point).side_effect = error

            def failing_worker():
                worker_thread = get_ident()
                try:
                    writer.emit("samples", self.record())
                except OSError as caught:
                    return worker_thread, caught
                self.fail("write failure was swallowed")

            with patch.object(writer, "_open", return_value=context):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    thread, caught = pool.submit(failing_worker).result()
            self.assertNotEqual(thread, main_thread)
            self.assertIs(caught, error)
        with patch.object(writer, "_open", side_effect=OSError("open failure")):
            with self.assertRaises(OSError):
                writer.emit("samples", self.record())
            with self.assertRaises(OSError):
                writer.finalize(PluginResult(RunStatus.SUCCESS))

    def test_standard_stream_symlink_is_not_followed(self):
        writer = self.writer()
        stream = writer.artifact_dir / "samples.csv"
        stream.unlink()
        outside = Path(self.temporary.name) / "outside.csv"
        outside.write_text("untouched", encoding="utf-8")
        stream.symlink_to(outside)
        with self.assertRaises(OSError):
            writer.emit("samples", self.record())
        self.assertEqual(outside.read_text(), "untouched")

    def test_summary_is_exclusive_and_write_errors_propagate(self):
        writer = self.writer()
        summary = writer.artifact_dir / "summary.json"
        summary.write_text("existing", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            writer.finalize(PluginResult(RunStatus.SUCCESS))
        self.assertEqual(summary.read_text(), "existing")
        summary.unlink()
        error = OSError("summary write failure")
        handle = Mock()
        handle.write.side_effect = error
        context = Mock()
        context.__enter__ = Mock(return_value=handle)
        context.__exit__ = Mock(return_value=False)
        with patch.object(writer, "_open", return_value=context):
            with self.assertRaises(OSError) as caught:
                writer.finalize(PluginResult(RunStatus.SUCCESS))
        self.assertIs(caught.exception, error)

    def test_multiple_and_empty_streams(self):
        plugin = replace(self.plugin, streams=self.plugin.streams + (
            CsvStream("events", (CsvColumn("message", CsvType.STRING),)),
        ))
        writer = OutputWriter(plugin, results_dir=self.root)
        writer.emit("events", {"message": "event"})
        writer.emit("samples", self.record())
        writer.finalize(PluginResult(RunStatus.SUCCESS))
        summary = json.loads((writer.artifact_dir / "summary.json").read_text())
        self.assertEqual([stream["name"] for stream in summary["streams"]],
                         ["samples", "events"])
        with (writer.artifact_dir / "events.csv").open(newline="") as handle:
            self.assertEqual(list(csv.reader(handle))[-1][-1], "event")
        empty = OutputWriter(replace(self.plugin, streams=()), results_dir=self.root)
        empty.finalize(PluginResult(RunStatus.SUCCESS))
        summary = json.loads((empty.artifact_dir / "summary.json").read_text())
        self.assertEqual(summary["streams"], [])
        self.assertIsNone(summary["label"])

    def test_invalid_json_shapes_and_summary_fields(self):
        writer = self.writer()
        for result in [
            PluginResult(RunStatus.SUCCESS, results={"tuple": (1, 2)}),
            PluginResult(RunStatus.SUCCESS, results={1: "numeric key"}),
            PluginResult(RunStatus.SUCCESS, stop_reason=3),
            PluginResult("other"),
        ]:
            with self.subTest(result=result), self.assertRaises(ValueError):
                writer.finalize(result)
        with self.assertRaises(ValueError):
            writer.finalize(PluginResult(RunStatus.SUCCESS), warnings=[None])
        self.assertFalse((writer.artifact_dir / "summary.json").exists())

    def test_invalid_stream_declarations(self):
        for streams in [
            (CsvStream("../escape", ()),),
            (CsvStream("", ()),),
            (CsvStream("same", ()), CsvStream("same", ())),
            (CsvStream("samples", (CsvColumn("run_id", CsvType.STRING),)),),
            (CsvStream("samples", (CsvColumn("x", CsvType.STRING),) * 2),),
        ]:
            with self.subTest(streams=streams), self.assertRaises(ValueError):
                OutputWriter(replace(self.plugin, streams=streams), results_dir=self.root)
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main()
