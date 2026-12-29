from copy import deepcopy
from dataclasses import replace
import math
import unittest

from netbench.ecn.profile import RedProfile, leaf_options, make_plan, replace_attempt, shaping_commands, validate_plan


class ProfileTests(unittest.TestCase):
    def test_default_matrix_and_alternating_order(self):
        plan = make_plan()
        validate_plan(plan)
        self.assertEqual(len(plan["attempts"]), 36)
        self.assertEqual(len({item["run_id"] for item in plan["attempts"]}), 36)
        first = [(item["policy"], item["mode"]) for item in plan["attempts"][:6]]
        second = [(item["policy"], item["mode"]) for item in plan["attempts"][6:12]]
        self.assertEqual(first, list(reversed(second)))
        self.assertTrue(all(item["scenario"] == "owned" for item in plan["attempts"]))

    def test_red_profiles_validate_before_commands(self):
        for options in (dict(limit=0), dict(min=45000), dict(max=150000), dict(avpkt=True),
                        dict(burst=1), dict(probability=0), dict(probability=math.nan),
                        dict(probability=math.inf), dict(probability=True)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                replace(RedProfile(), **options).validate()
        replace(RedProfile(), min=20000, max=50000, burst=30).validate()
        for count in (0, -1, True, 101):
            with self.assertRaises(ValueError):
                make_plan(count)

    def test_pfifo_is_never_a_marking_queue(self):
        self.assertEqual(leaf_options("pfifo", "ecn", RedProfile()), ["pfifo", "limit", "100"])
        self.assertEqual(leaf_options("pfifo", "ecn", RedProfile()), leaf_options("pfifo", "noecn", RedProfile()))

    def test_explicit_codel_and_red_modes(self):
        self.assertEqual(leaf_options("codel", "ecn", RedProfile())[-1], "ecn")
        self.assertEqual(leaf_options("codel", "noecn", RedProfile())[-1], "noecn")
        red = leaf_options("red", "ecn", RedProfile())
        self.assertEqual(red[-1], "ecn")
        self.assertIn("150000", red)
        self.assertNotIn("ecn", leaf_options("red", "noecn", RedProfile()))
        attempt = make_plan()["attempts"][0]
        for command in shaping_commands(attempt, RedProfile()):
            self.assertEqual(command[:5], ["ip", "netns", "exec", "acn-owned", "tc"])
            self.assertIn("to-unowned", command)
        with self.assertRaises(ValueError):
            leaf_options("red", "bogus", RedProfile())

    def test_plan_rejects_missing_duplicate_unsafe_and_malformed_cells(self):
        for mutation in (
                lambda plan: plan["attempts"].pop(),
                lambda plan: plan["attempts"].append(deepcopy(plan["attempts"][0])),
                lambda plan: plan["attempts"][0].update(run_id="../../etc"),
                lambda plan: plan["attempts"][0].update(mode="maybe"),
                lambda plan: plan["attempts"][0].update(scenario="unowned"),
                lambda plan: plan["attempts"][0].update(repetition=True),
                lambda plan: plan["attempts"][0].update(pair_id="wrong"),
                lambda plan: plan.update(schema_version="1.0")):
            plan = make_plan()
            mutation(plan)
            with self.subTest(plan=plan["schema_version"]), self.assertRaises(ValueError):
                validate_plan(plan)

    def test_replacements_retain_cell_and_cannot_branch(self):
        plan = make_plan(1)
        parent = plan["attempts"][0]
        child = replace_attempt(plan, parent["run_id"])
        validate_plan(plan)
        self.assertEqual(child["replaces"], parent["run_id"])
        with self.assertRaises(ValueError):
            replace_attempt(plan, parent["run_id"])
        replace_attempt(plan, child["run_id"])
        validate_plan(plan)
        plan["attempts"][-1]["mode"] = "ecn"
        with self.assertRaises(ValueError):
            validate_plan(plan)
