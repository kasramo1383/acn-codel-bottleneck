"""Plan, print tc configuration, run a pair, and evaluate the separate CAKE campaign."""

from argparse import ArgumentParser
import json
from pathlib import Path
import shlex
import sys

from netbench.experiments.evaluation import COLUMNS
from netbench.experiments.execution import run_attempt, write_json
from netbench.experiments.report import write_table
from .evaluation import evaluate_plan, summarize
from .plan import RATES, TARGETS, build_plan, configuration_commands, replacement, validate_plan
from .plots import write_plots


def main(argv=None):
    parser = ArgumentParser(prog="python3 -m netbench.cake")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("plan", help="write a draft, separate Phase 2 matrix")
    create.add_argument("--rates-mbps", type=float, nargs="+", default=RATES)
    create.add_argument("--output", type=Path, required=True)
    for name in ("commands", "run", "evaluate", "replace"):
        command = commands.add_parser(name)
        command.add_argument("--plan", type=Path, required=True)
        if name != "commands":
            command.add_argument("--root", type=Path, required=True)
        if name in ("commands", "run", "replace"):
            command.add_argument("--run-id", required=True)
        if name == "evaluate":
            command.add_argument("--output-dir", type=Path, required=True)
        elif name == "run":
            command.add_argument("--server-url", default="http://10.77.1.1:8080")
            command.add_argument("--server-log", type=Path, required=True)
            command.add_argument("--environment", type=Path, required=True)
            command.add_argument("--d1-approval", required=True, help="Kasra's Phase 2 approval reference")
            command.add_argument("--d5-approval", required=True, help="Amirreza's evidence approval reference")
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            plan = build_plan(args.rates_mbps)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x") as handle:
                json.dump(plan, handle, indent=2, allow_nan=False)
                handle.write("\n")
            print(json.dumps(dict(plan=str(args.output), attempts=len(plan["attempts"]), status="draft")))
            return 0
        plan = json.loads(args.plan.read_text())
        validate_plan(plan)
        if args.command == "evaluate":
            rows = evaluate_plan(plan, args.root)
            report = summarize(plan, rows)
            args.output_dir.mkdir(parents=True, exist_ok=False)
            report["plots"] = write_plots(args.output_dir, report)
            write_json(args.output_dir / "cake-results.json", report)
            columns = (*COLUMNS, "cake_mbps", "evidence_verified", "relocation_verified", "router_evidence")
            write_table(args.output_dir / "cake-results.csv", rows, columns)
            print(json.dumps(dict(complete=report["complete"], output_dir=str(args.output_dir))))
            return 0 if report["complete"] else 1
        attempt = next((row for row in plan["attempts"] if row["run_id"] == args.run_id), None)
        if attempt is None:
            raise ValueError("unknown attempt ID")
        if args.command == "replace":
            rows = evaluate_plan(plan, args.root)
            row = next(row for row in rows if row["run_id"] == args.run_id)
            if row["acceptance_status"] != "rejected":
                raise ValueError("only currently rejected attempts may be replaced; reevaluate first")
            new_attempt = replacement(plan, args.run_id)
            write_json(args.plan, plan)
            print(json.dumps(new_attempt, indent=2))
            return 0
        if args.command == "commands":
            print("#!/usr/bin/env bash\nset -euo pipefail\n# DRAFT: review with D1/Kasra and D5/Amirreza before applying.")
            print("\n".join(configuration_commands(attempt)))
            print("# Read-only preflight; archive both outputs before starting workload.")
            for namespace, interface in TARGETS:
                print(shlex.join(["bash", "scripts/router-counters.sh", namespace, interface]))
            return 0
        if not args.d1_approval.strip() or not args.d5_approval.strip():
            raise ValueError("nonempty Phase 2 approval references required")
        attempt = dict(attempt, phase2_approvals={"D1_Kasra": args.d1_approval,
                                                 "D5_Amirreza": args.d5_approval})
        directory = run_attempt(attempt, args.root, server_url=args.server_url,
                                server_log=args.server_log, environment=args.environment,
                                snapshot_targets=TARGETS)
        print(directory)
        return 0 if json.loads((directory / "attempt.json").read_text())["pair_returncode"] == 0 else 1
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        print(f"cake: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
