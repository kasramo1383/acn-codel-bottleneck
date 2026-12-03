"""Plan, launch the existing pair CLI, evaluate, replace, and summarize D5 runs."""

from argparse import ArgumentParser
import json
from pathlib import Path
import sys

from .evaluation import evaluate_plan, read_csv, read_json
from .execution import run_attempt, write_json
from .matrix import make_plan, replacement, validate_plan
from .report import summarize, write_table


def main(argv=None):
    parser = ArgumentParser(prog="python3 -m netbench.experiments")
    commands = parser.add_subparsers(dest="command", required=True)
    plan_parser = commands.add_parser("plan", help="create the 18-slot main campaign")
    plan_parser.add_argument("--output", type=Path, required=True)
    for name in ("run", "evaluate", "replace"):
        command = commands.add_parser(name)
        command.add_argument("--plan", type=Path, required=True)
        command.add_argument("--root", type=Path, required=True)
        if name != "evaluate":
            command.add_argument("--run-id", required=True)
        if name == "evaluate":
            command.add_argument("--output", type=Path, required=True)
        elif name == "run":
            command.add_argument("--server-url", default="http://10.77.1.1:8080")
            command.add_argument("--server-log", type=Path, required=True)
            command.add_argument("--environment", type=Path, required=True)
            command.add_argument("--client-namespace", default="acn-client")
    summary_parser = commands.add_parser("summarize")
    summary_parser.add_argument("--table", type=Path, required=True)
    summary_parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            if args.output.exists():
                raise ValueError("refusing to overwrite an existing plan")
            plan = make_plan()
            args.output.parent.mkdir(parents=True, exist_ok=True)
            write_json(args.output, plan)
            print(json.dumps(plan, indent=2))
            return 0
        if args.command == "summarize":
            cells = summarize(read_csv(args.table))
            write_table(args.output, cells, tuple(cells[0]))
            complete = all(cell["complete"] for cell in cells)
            print(json.dumps(dict(complete=complete, output=str(args.output))))
            return 0 if complete else 2
        plan = read_json(args.plan)
        validate_plan(plan)
        if args.command == "evaluate":
            rows = evaluate_plan(plan, args.root)
            write_table(args.output, rows)
            for row in rows:
                directory = args.root / row["run_id"]
                if directory.exists():
                    write_json(directory / "evaluation.json", row)
            counts = {status: sum(row["acceptance_status"] == status for row in rows)
                      for status in ("accepted", "rejected", "pending")}
            complete = all(cell["complete"] for cell in summarize(rows))
            print(json.dumps(dict(counts, complete=complete, output=str(args.output))))
            return 0 if complete else 2
        attempt = next((attempt for attempt in plan["attempts"]
                        if attempt["run_id"] == args.run_id), None)
        if attempt is None:
            raise ValueError("unknown run ID")
        if args.command == "replace":
            rows = evaluate_plan(plan, args.root)
            row = next(row for row in rows if row["run_id"] == args.run_id)
            if row["acceptance_status"] != "rejected":
                raise ValueError("only rejected attempts may be replaced")
            new_attempt = replacement(plan, args.run_id)
            write_json(args.plan, plan)
            print(json.dumps(new_attempt, indent=2))
            return 0
        directory = run_attempt(attempt, args.root, server_url=args.server_url,
                                server_log=args.server_log, environment=args.environment,
                                namespace=args.client_namespace)
        print(directory)
        return 0 if read_json(directory / "attempt.json")["pair_returncode"] == 0 else 1
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"experiments: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
