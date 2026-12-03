import copy
from collections import Counter
import unittest

from netbench.experiments.matrix import make_plan, replacement, validate_plan


class MatrixTests(unittest.TestCase):
    def test_exact_matrix_and_alternating_pairs(self):
        plan = make_plan()
        validate_plan(plan)
        attempts = plan["attempts"]
        self.assertEqual(len(attempts), 18)
        self.assertEqual(len({attempt["run_id"] for attempt in attempts}), 18)
        self.assertFalse({attempt["run_id"] for attempt in attempts} &
                         {attempt["run_id"] for attempt in make_plan()["attempts"]})
        counts = Counter((attempt["scenario"], attempt["load"], attempt["policy"]) for attempt in attempts)
        self.assertEqual(len(counts), 6)
        self.assertEqual(set(counts.values()), {3})
        for index in range(0, 18, 2):
            first, second = attempts[index:index + 2]
            self.assertEqual(first["pair_id"], second["pair_id"])
            self.assertEqual(first["policy"], "codel" if first["repetition"] == 2 else "drop-tail")
            self.assertNotEqual(first["policy"], second["policy"])

    def test_replacement_retains_cell_and_chains(self):
        plan = make_plan()
        original = plan["attempts"][0]
        new = replacement(plan, original["run_id"])
        self.assertEqual(new["replaces"], original["run_id"])
        self.assertNotEqual(new["run_id"], original["run_id"])
        for key in ("scenario", "load", "policy", "pair_id", "repetition"):
            self.assertEqual(original[key], new[key])
        with self.assertRaises(ValueError):
            replacement(plan, original["run_id"])
        replacement(plan, new["run_id"])
        validate_plan(plan)

    def test_invalid_ids_cells_and_links(self):
        plan = make_plan()
        mutations = (
            lambda value: value["attempts"][0].update(run_id="../escape"),
            lambda value: value["attempts"][0].update(run_id=value["attempts"][1]["run_id"]),
            lambda value: value["attempts"][0].update(scenario="unowned", load="light"),
            lambda value: value["attempts"][0].update(replaces=value["attempts"][0]["run_id"]),
            lambda value: value["attempts"][0].update(replaces="absent"),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                value = copy.deepcopy(plan)
                mutate(value)
                with self.assertRaises(ValueError):
                    validate_plan(value)
