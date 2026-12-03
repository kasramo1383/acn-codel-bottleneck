import contextlib
from io import StringIO
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from netbench.experiments.__main__ import main
from netbench.experiments.execution import pair_command, run_attempt, write_json
from netbench.experiments.matrix import make_plan
from .fixtures import completed


class CliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = make_plan()

    def invoke(self, args):
        stdout, stderr = StringIO(), StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = main(args)
        return status, stdout.getvalue(), stderr.getvalue()

    def test_module_entrypoint_and_no_artifacts_on_help(self):
        process = subprocess.run([sys.executable, "-m", "netbench.experiments", "--help"],
                                 capture_output=True, text=True, timeout=5)
        self.assertEqual(process.returncode, 0, process.stderr)
        for command in ("plan", "run", "evaluate", "replace", "summarize"):
            self.assertIn(command, process.stdout)

    def test_plan_refuses_overwrite_evaluate_pending_and_summarize(self):
        plan = self.root / "plan.json"
        table = self.root / "attempts.csv"
        summary = self.root / "summary.csv"
        self.assertEqual(self.invoke(["plan", "--output", str(plan)])[0], 0)
        original = plan.read_text()
        self.assertEqual(self.invoke(["plan", "--output", str(plan)])[0], 1)
        self.assertEqual(plan.read_text(), original)
        status, stdout, stderr = self.invoke(["evaluate", "--plan", str(plan), "--root", str(self.root / "runs"),
                                             "--output", str(table)])
        self.assertEqual(status, 2, stderr)
        self.assertEqual(json.loads(stdout)["pending"], 18)
        self.assertEqual(self.invoke(["summarize", "--table", str(table), "--output", str(summary)])[0], 2)
        self.assertEqual(len(summary.read_text().splitlines()), 31)

    def test_evaluate_all_and_create_replacement_only_for_rejected(self):
        plan = self.root / "plan.json"
        write_json(plan, self.plan)
        for attempt in self.plan["attempts"]:
            completed(self.root, attempt)
        table = self.root / "attempts.csv"
        args = ["--plan", str(plan), "--root", str(self.root)]
        self.assertEqual(self.invoke(["evaluate", *args, "--output", str(table)])[0], 0)
        first = self.plan["attempts"][0]
        replace_args = ["replace", *args, "--run-id", first["run_id"]]
        self.assertEqual(self.invoke(replace_args)[0], 1)
        (self.root / first["run_id"] / "attempt.json").write_text("{}")
        status, stdout, stderr = self.invoke(replace_args)
        self.assertEqual(status, 0, stderr)
        new = json.loads(stdout)
        self.assertEqual(new["replaces"], first["run_id"])
        self.assertEqual(len(json.loads(plan.read_text())["attempts"]), 19)
        self.assertEqual(self.invoke(replace_args)[0], 1)
        self.assertEqual(self.invoke(["summarize", "--table", str(table), "--output", str(self.root / "summary.csv")])[0], 0)

    def test_unknown_run_bad_plan_and_missing_table_are_clean_errors(self):
        plan = self.root / "plan.json"
        write_json(plan, self.plan)
        status, stdout, stderr = self.invoke(["replace", "--plan", str(plan), "--root", str(self.root),
                                             "--run-id", "unknown"])
        self.assertEqual(status, 1)
        self.assertIn("unknown", stderr)
        plan.write_text("{")
        self.assertEqual(self.invoke(["evaluate", "--plan", str(plan), "--root", str(self.root),
                                     "--output", str(self.root / "table.csv")])[0], 1)

    def test_pair_command_shares_origin_and_calls_existing_cli(self):
        attempt = self.plan["attempts"][0]
        command = pair_command(attempt, self.root, 1234, "http://10.77.1.1:8080",
                               self.root / "server.csv", "acn-client")
        self.assertEqual(command[:4], ["ip", "netns", "exec", "acn-client"])
        self.assertEqual(command[5:8], ["-m", "netbench", "pair"])
        self.assertEqual(command[command.index("--start-at") + 1], "1234")
        self.assertEqual(command[command.index("--load") + 1], "heavy")
        self.assertNotIn("sudo", command)
        self.assertNotIn("--fault-trial", command)

    @patch("netbench.experiments.execution.collect")
    @patch("netbench.experiments.execution.subprocess.Popen")
    def test_launch_failure_and_refusal_to_overwrite_attempt(self, popen, collect):
        environment = self.root / "env.json"
        server_log = self.root / "server.csv"
        environment.write_text('{"idle_rtt_ms":1,"tcp_settings":{"cc":"cubic"}}')
        server_log.write_text("header\n")
        popen.side_effect = OSError("cannot enter namespace")
        attempt = self.plan["attempts"][0]
        directory = run_attempt(attempt, self.root, server_url="http://10.77.1.1:8080",
                                server_log=server_log, environment=environment)
        metadata = json.loads((directory / "attempt.json").read_text())
        self.assertIsNone(metadata["pair_returncode"])
        self.assertIn("cannot enter namespace", metadata["launch_error"])
        self.assertEqual((directory / "server.csv").read_text(), "header\n")
        self.assertTrue((directory / "pair.stderr").exists())
        collect.assert_called_once()
        self.assertEqual(collect.call_args.args[1], metadata["origin"])
        with self.assertRaises(FileExistsError):
            run_attempt(attempt, self.root, server_url="http://localhost:8080",
                        server_log=server_log, environment=environment)

    @patch("netbench.experiments.execution.collect")
    @patch("netbench.experiments.execution.subprocess.Popen")
    def test_runner_retains_pair_directory_and_errors(self, popen, collect):
        environment = self.root / "env.json"
        server_log = self.root / "server.csv"
        environment.write_text("{}")
        server_log.write_text("header\n")
        attempt = self.plan["attempts"][0]
        def start(command, **kwargs):
            (self.root / attempt["run_id"] / "clients" / "pair-unique").mkdir(parents=True)
            return Mock(wait=Mock(return_value=1))
        popen.side_effect = start
        collect.side_effect = OSError("counter disk error")
        directory = run_attempt(attempt, self.root, server_url="http://localhost:8080",
                                server_log=server_log, environment=environment, namespace="")
        metadata = json.loads((directory / "attempt.json").read_text())
        self.assertEqual(metadata["client_dir"], "clients/pair-unique")
        self.assertEqual(metadata["pair_returncode"], 1)
        self.assertEqual(metadata["observer_errors"], ["counter disk error"])

    @patch("netbench.experiments.execution.os.killpg")
    @patch("netbench.experiments.execution.collect")
    @patch("netbench.experiments.execution.subprocess.Popen")
    def test_interrupt_stops_pair_and_retains_attempt(self, popen, collect, killpg):
        environment = self.root / "env.json"
        server_log = self.root / "server.csv"
        environment.write_text("{}")
        server_log.write_text("header\n")
        process = Mock(pid=1234)
        process.wait.side_effect = [KeyboardInterrupt(), 130]
        popen.return_value = process
        directory = run_attempt(self.plan["attempts"][0], self.root,
                                server_url="http://localhost:8080", server_log=server_log,
                                environment=environment)
        metadata = json.loads((directory / "attempt.json").read_text())
        self.assertTrue(metadata["interrupted"])
        self.assertEqual(metadata["pair_returncode"], 130)
        killpg.assert_called_once_with(1234, signal.SIGINT)
