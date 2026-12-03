from collections import Counter
from copy import deepcopy
import subprocess
import os
import unittest
from unittest.mock import patch

from netbench.dropeval.evaluation import validate_plan
from netbench.dropeval.plan import (
    CASES, LOSSES, POLICIES, build_plan, netem_commands, retry_plan,
)


def make_plan(**overrides):
    settings = dict(server_url="http://10.77.1.1:8080", results_dir="pair results",
                    server_log="server log.csv", limit_packets=10000)
    settings.update(overrides)
    return build_plan(**settings)


class PlanTests(unittest.TestCase):
    def test_exact_matrix_and_three_repetitions(self):
        plan = make_plan()
        validate_plan(plan)
        self.assertEqual(len(plan["runs"]), 54)
        cells = Counter((run["case"], run["load"], run["policy"], run["loss_percent"])
                        for run in plan["runs"])
        self.assertEqual(set(cells.values()), {3})
        self.assertEqual(len(cells), 18)
        self.assertTrue(plan["dry_run"])
        self.assertIn("Nima", plan["loss_settings_status"])
        self.assertIn("Kasra", plan["placement_status"])

    def test_order_and_paired_seeds(self):
        runs = make_plan()["runs"]
        expected = [(repetition, case, load, loss, policy)
                    for repetition in (1, 2, 3) for case, load in CASES for loss in LOSSES
                    for policy in (POLICIES if repetition % 2 else tuple(reversed(POLICIES)))]
        self.assertEqual([(run["repetition"], run["case"], run["load"], run["loss_percent"], run["policy"])
                          for run in runs], expected)
        self.assertEqual([run["sequence"] for run in runs], list(range(1, 55)))
        for first, second in zip(runs[::2], runs[1::2]):
            self.assertEqual(first["seed"], second["seed"])
            self.assertEqual(first["pair_id"], second["pair_id"])
        self.assertEqual(len({run["seed"] for run in runs}), 3)

    def test_ids_are_unique_across_plans(self):
        first, second = make_plan(), make_plan()
        ids = [run["run_id"] for plan in (first, second) for run in plan["runs"]]
        self.assertEqual(len(set(ids)), 108)
        self.assertNotEqual(first["campaign_id"], second["campaign_id"])

    def test_pair_command_is_real_cli_and_safely_quoted(self):
        from netbench.__main__ import main
        from netbench.core.contracts import PluginResult, RunStatus

        for run in make_plan()["runs"][::7]:
            self.assertTrue(run["pair_command"].startswith("ip netns exec acn-client "))
            self.assertIn('${START:?', run["pair_command"])
            argv = run["pair_argv"][:-1] + ["123"]
            with patch("netbench.__main__.execute", return_value=("run-dir", PluginResult(RunStatus.SUCCESS))) as execute:
                with patch("sys.stdout"):
                    self.assertEqual(main(argv[3:]), 0)
            configs = execute.call_args.args[1]
            self.assertEqual(configs["bulk"].request_id, run["run_id"])
            self.assertEqual(configs["bulk"].load, run["load"])
            self.assertFalse(configs["short"].fault_trial)
            self.assertEqual(configs["short"].request_count, 200)
            self.assertEqual(configs["short"].request_id_prefix, run["run_id"] + "-")
            self.assertEqual(str(configs["bulk"].server_log), run["server_log"])
            self.assertEqual(execute.call_args.kwargs["start_at"], 123)
            self.assertEqual(execute.call_args.kwargs["label"], run["run_id"])

    def test_printed_command_expands_start_and_quotes_literal_arguments(self):
        run = make_plan(server_log="log 'with spaces.csv", results_dir="pairs $(false)")["runs"][0]
        shell = 'ip() { printf "%s\\n" "$@"; }; ' + run["pair_command"]
        environment = dict(os.environ, START="123.5")
        result = subprocess.run(["bash", "-c", shell], env=environment,
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(),
                         ["netns", "exec", "acn-client"] + run["pair_argv"][:-1] + ["123.5"])
        environment.pop("START")
        missing = subprocess.run(["bash", "-c", shell], env=environment,
                                 capture_output=True, text=True)
        self.assertNotEqual(missing.returncode, 0)
        self.assertFalse(missing.stdout)

    def test_shared_log_in_saved_plan_is_rejected(self):
        plan = make_plan()
        plan["runs"][1]["server_log"] = plan["runs"][0]["server_log"]
        with self.assertRaises(ValueError):
            validate_plan(plan)

    def test_log_paths_unique_across_campaigns_and_retries(self):
        plans = [make_plan(), make_plan()]
        plans[0] = retry_plan(plans[0], plans[0]["runs"][0]["run_id"])
        plans[0] = retry_plan(plans[0], plans[0]["runs"][-1]["run_id"])
        logs = [run["server_log"] for plan in plans for run in plan["runs"]]
        self.assertEqual(len(logs), len(set(logs)))

    def test_seed_unsupported_is_explicit(self):
        plan = make_plan(seed_supported=False)
        self.assertFalse(plan["seed_supported"])
        for run in plan["runs"]:
            self.assertIsNone(run["seed"])
            self.assertNotIn(" seed ", " ".join(run["netem"]["apply"]))

    def test_retry_retains_original_and_condition(self):
        original = make_plan()
        snapshot = deepcopy(original)
        first = original["runs"][0]
        updated = retry_plan(original, first["run_id"])
        self.assertEqual(original, snapshot)
        retry = updated["runs"][-1]
        self.assertEqual(updated["runs"][:-1], original["runs"])
        self.assertEqual(retry["replaces"], first["run_id"])
        self.assertEqual(retry["sequence"], 55)
        for key in ("pair_id", "seed", "repetition", "netem", "policy", "loss_percent"):
            self.assertEqual(retry[key], first[key])
        self.assertIn(retry["run_id"], retry["pair_command"])
        self.assertNotIn(first["run_id"], retry["pair_argv"])
        self.assertNotEqual(first["server_log"], retry["server_log"])
        self.assertIn(retry["run_id"] + "-", retry["pair_argv"])
        self.assertNotIn(first["run_id"] + "-", retry["pair_argv"])
        validate_plan(updated)
        with self.assertRaises(ValueError):
            retry_plan(original, "unknown")

    def test_reject_bad_plan(self):
        for field, value in (("case", "unknown"), ("load", "invalid"), ("policy", "fq_codel"),
                             ("loss_percent", 2), ("repetition", 4)):
            with self.subTest(field=field):
                plan = make_plan()
                plan["runs"][0][field] = value
                with self.assertRaises(ValueError):
                    validate_plan(plan)
        plan = make_plan()
        plan["runs"].append(deepcopy(plan["runs"][0]))
        with self.assertRaises(ValueError):
            validate_plan(plan)


class NetemTests(unittest.TestCase):
    def test_commands_only_touch_receiver_stage_and_have_zero_control(self):
        with patch("subprocess.run", side_effect=AssertionError("must not execute")), \
                patch("os.system", side_effect=AssertionError("must not execute")):
            for loss in LOSSES:
                commands = netem_commands(loss, seed=1001, limit_packets=10000)
                apply = "\n".join(commands["apply"])
                self.assertIn(f"loss random {loss:g}% seed 1001", apply)
                self.assertIn("netem limit 10000", apply)
                self.assertIn("dev to-unowned handle ffff: ingress", apply)
                self.assertIn("mirred egress redirect dev ifb-drop", apply)
                self.assertNotIn("acn-owned", apply)
                self.assertNotIn("acn-unowned", apply)
                self.assertNotIn("sudo", apply)
                self.assertNotIn(" replace ", apply)
                self.assertIn("ifb-drop", commands["remove"][-1])

    def test_reject_invalid_settings(self):
        for loss in (True, -1, 100, float("nan"), "1"):
            with self.assertRaises(ValueError):
                netem_commands(loss, seed=1, limit_packets=100)
        for seed in (-1, 2**32, True, 1.1):
            with self.assertRaises(ValueError):
                netem_commands(0, seed=seed, limit_packets=100)
        for limit in (0, -1, True, 1.1):
            with self.assertRaises(ValueError):
                netem_commands(0, seed=1, limit_packets=limit)
