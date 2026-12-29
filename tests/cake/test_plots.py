from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree

from netbench.cake.evaluation import evaluate_plan, summarize
from netbench.cake.plan import build_plan, replacement
from netbench.cake.plots import PLOTS, write_plots
from .fixtures import find_attempt, make_completed

NS = {"svg": "http://www.w3.org/2000/svg"}


class PlotTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = build_plan()

    def test_pending_cells_have_no_fake_zero_points(self):
        report = summarize(self.plan, evaluate_plan(self.plan, self.root))
        names = write_plots(self.root, report)
        self.assertEqual(len(names), 2 * len(PLOTS))
        for name in names:
            tree = ElementTree.parse(self.root / name)
            self.assertEqual(tree.getroot().tag, "{" + NS["svg"] + "}svg")
            self.assertEqual(tree.findall(".//svg:circle", NS), [])
            self.assertIn("INCOMPLETE", "".join(tree.getroot().itertext()))
            self.assertIn("n/a", "".join(tree.getroot().itertext()))
        with self.assertRaises(FileExistsError):
            write_plots(self.root, report)

    def test_per_run_dots_shared_scale_and_superseded_values_excluded(self):
        for attempt in self.plan["attempts"]:
            make_completed(self.root, attempt)
        original = find_attempt(self.plan)
        fresh = replacement(self.plan, original["run_id"])
        make_completed(self.root, fresh)
        report = summarize(self.plan, evaluate_plan(self.plan, self.root))
        old = next(row for row in report["attempts"] if row["run_id"] == original["run_id"])
        old["p95_success_ms"] = 9999999
        write_plots(self.root, report)
        for scenario in ("unowned", "owned"):
            path = self.root / f"{scenario}-p95_success_ms.svg"
            tree = ElementTree.parse(path)
            self.assertEqual(len(tree.findall(".//svg:circle", NS)), 15)
            self.assertNotIn("9999999", path.read_text())
            self.assertIn("n=3/3; complete", "".join(tree.getroot().itertext()))
            router = ElementTree.parse(self.root / f"{scenario}-router-leaf-mbps.svg")
            self.assertEqual(len(router.findall(".//svg:circle", NS)), 30)
            self.assertIn("Downstream router", "".join(router.getroot().itertext()))
        owned = ElementTree.parse(self.root / "owned-p95_success_ms.svg")
        unowned = ElementTree.parse(self.root / "unowned-p95_success_ms.svg")
        self.assertEqual([node.text for node in owned.findall(".//svg:text", NS)][3:9],
                         [node.text for node in unowned.findall(".//svg:text", NS)][3:9])

    def test_null_metric_is_omitted_but_true_zero_is_plotted(self):
        baseline = find_attempt(self.plan, policy="drop-tail")
        make_completed(self.root, baseline)
        rows = evaluate_plan(self.plan, self.root)
        row = next(row for row in rows if row["run_id"] == baseline["run_id"])
        row.update(p95_success_ms=None, failure_rate=0)
        write_plots(self.root, summarize(self.plan, rows))
        missing = ElementTree.parse(self.root / "unowned-p95_success_ms.svg")
        zero = ElementTree.parse(self.root / "unowned-failure_rate.svg")
        self.assertEqual(len(missing.findall(".//svg:circle", NS)), 0)
        self.assertEqual(len(zero.findall(".//svg:circle", NS)), 1)
