from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from netbench.ecn.evaluation import evaluate_plan, summarize
from netbench.ecn.plots import PLOTS, write_plots
from netbench.ecn.profile import make_plan
from tests.ecn.fixtures import completed

NAMESPACE = {"svg": "http://www.w3.org/2000/svg"}


class PlotTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.plan = make_plan(1)

    def report(self, populated=False):
        if populated:
            for attempt in self.plan["attempts"]:
                completed(self.root / "runs", self.plan, attempt)
        return summarize(self.plan, evaluate_plan(self.plan, self.root / "runs"))

    def test_six_valid_complete_svgs_compare_both_loads_and_all_modes(self):
        paths = write_plots(self.root / "plots", self.report(populated=True))
        self.assertEqual(len(paths), 6)
        self.assertEqual({path.stem for path in paths}, {metric for metric, _, _ in PLOTS})
        for path in paths:
            document = ET.parse(path)
            cells = document.findall('.//svg:g[@class="cell"]', NAMESPACE)
            self.assertEqual(len(cells), 12)
            self.assertEqual({cell.attrib["data-load"] for cell in cells}, {"heavy", "light"})
            self.assertEqual({cell.attrib["data-mode"] for cell in cells}, {"ecn", "noecn"})
            self.assertTrue(all(cell.attrib["data-missing"] == "false" for cell in cells))
            self.assertEqual(len(document.findall('.//svg:path[@class="range"]', NAMESPACE)), 12)
            self.assertIn("COMPLETE", path.read_text())

    def test_zero_marks_have_zero_bars_not_missing_labels(self):
        paths = write_plots(self.root / "plots", self.report(populated=True))
        document = ET.parse(next(path for path in paths if path.stem == "leaf_mark_delta"))
        for cell in document.findall('.//svg:g[@class="cell"]', NAMESPACE):
            if cell.attrib["data-policy"] == "pfifo":
                self.assertEqual(cell.attrib["data-missing"], "false")
                self.assertEqual(cell.find('svg:rect[@class="median"]', NAMESPACE).attrib["height"], "0.00")

    def test_pending_cells_are_provisional_and_never_graphed_as_zero(self):
        paths = write_plots(self.root / "plots", self.report())
        for path in paths:
            document = ET.parse(path)
            self.assertEqual(len(document.findall('.//svg:rect[@class="median"]', NAMESPACE)), 0)
            text = " ".join(document.getroot().itertext())
            self.assertEqual(text.count("n/a"), 12)
            self.assertIn("PROVISIONAL", text)
            self.assertIn("n=0/1*", text)

    def test_partial_cells_show_only_accepted_values_and_counts(self):
        attempt = self.plan["attempts"][0]
        completed(self.root / "runs", self.plan, attempt)
        paths = write_plots(self.root / "plots", self.report())
        document = ET.parse(paths[0])
        bars = document.findall('.//svg:rect[@class="median"]', NAMESPACE)
        self.assertEqual(len(bars), 1)
        self.assertIn("PROVISIONAL", paths[0].read_text())

    def test_invalid_summary_fails_before_creating_plots(self):
        original = self.report()
        for mutate in (
                lambda report: report.update(schema_version="1.0"),
                lambda report: report["cells"].pop(),
                lambda report: report["cells"].append(deepcopy(report["cells"][0])),
                lambda report: report.update(complete=True),
                lambda report: report["cells"][0].update(accepted=-1),
                lambda report: report["cells"][0].update(p95_success_ms=dict(min=0, median=1, max=float("nan"))),
                lambda report: report["cells"][0].update(p95_success_ms=dict(min=0, median=1, max=2))):
            report = deepcopy(original)
            mutate(report)
            with self.assertRaises(ValueError):
                write_plots(self.root / "plots", report)
            self.assertFalse((self.root / "plots").exists())

    def test_existing_plot_is_not_overwritten_or_partially_replaced(self):
        directory = self.root / "plots"
        directory.mkdir()
        existing = directory / (PLOTS[-1][0] + ".svg")
        existing.write_text("keep this")
        with self.assertRaisesRegex(ValueError, "overwrite"):
            write_plots(directory, self.report())
        self.assertEqual(existing.read_text(), "keep this")
        self.assertEqual(list(directory.iterdir()), [existing])
