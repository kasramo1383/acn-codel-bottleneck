"""Phase 2 ECN campaign and SVG CLI (Linux lab commands are opt-in)."""

from argparse import ArgumentParser
import json
from pathlib import Path
import sys

from netbench.experiments.execution import write_json
from .evaluation import evaluate_plan, summarize, write_table
from .execution import run_attempt
from .plots import write_plots
from .profile import RedProfile, make_plan, replace_attempt, validate_plan


def main(argv=None):
    parser = ArgumentParser(prog="python3 -m netbench.ecn")
    commands = parser.add_subparsers(dest="command", required=True)
    plan_parser = commands.add_parser("plan", help="create owned x light/heavy x 3 queues x 2 modes")
    plan_parser.add_argument("--output", type=Path, required=True)
    plan_parser.add_argument("--repetitions", type=int, default=3)
    defaults = RedProfile()
    for name in ("limit", "min", "max", "avpkt", "burst", "probability"):
        plan_parser.add_argument("--red-" + name, type=float if name == "probability" else int,
                                 default=getattr(defaults, name))
    for name in ("run", "evaluate", "summarize", "replace"):
        command = commands.add_parser(name)
        command.add_argument("--plan", type=Path, required=True)
        command.add_argument("--root", type=Path, required=True)
        if name in ("run", "replace"):
            command.add_argument("--run-id", required=True)
        if name in ("evaluate", "summarize"):
            command.add_argument("--output", type=Path, required=True)
        if name == "run":
            command.add_argument("--apply", action="store_true", help="authorize reversible changes to the pristine project lab")
    plot_parser = commands.add_parser("plot", help="draw accepted-cell median/min-max SVGs from summary JSON")
    plot_parser.add_argument("--summary", type=Path, required=True)
    plot_parser.add_argument("--output", type=Path, required=True, help="directory for six SVG files")
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            red = RedProfile(**{name: getattr(args, "red_" + name) for name in defaults.__dict__})
            plan = make_plan(args.repetitions, red)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x") as handle:
                json.dump(plan, handle, indent=2, allow_nan=False)
                handle.write("\n")
            print(json.dumps(plan, indent=2))
            return 0
        if args.command == "plot":
            report = json.loads(args.summary.read_text())
            paths = write_plots(args.output, report)
            print(json.dumps(dict(complete=report["complete"], output=str(args.output),
                                  plots=[str(path) for path in paths])))
            return 0
        plan = json.loads(args.plan.read_text())
        validate_plan(plan)
        if args.command == "run":
            directory = run_attempt(plan, args.run_id, args.root, apply=args.apply)
            metadata = json.loads((directory / "attempt.json").read_text())
            success = (not metadata["error"] and metadata["restored"]
                       and not metadata["cleanup_errors"] and all(metadata.get(name + "_returncode") == 0
                                                                    for name in ("pair", "server", "capture")))
            print(json.dumps(dict(directory=str(directory), success=success, error=metadata["error"],
                                  restore_errors=metadata["restore_errors"], cleanup_errors=metadata["cleanup_errors"])))
            if metadata["error"] and metadata["error"].startswith("InterruptedError:"):
                return 130
            return 0 if success else 1
        rows = evaluate_plan(plan, args.root)
        if args.command == "replace":
            row = next((row for row in rows if row["run_id"] == args.run_id), None)
            if row is None or row["acceptance_status"] != "rejected":
                raise ValueError("only rejected attempts may be replaced")
            attempt = replace_attempt(plan, args.run_id)
            write_json(args.plan, plan)
            print(json.dumps(attempt, indent=2))
            return 0
        report = summarize(plan, rows)
        if args.command == "evaluate":
            write_table(args.output, rows)
            for row in rows:
                directory = args.root / row["run_id"]
                if directory.is_dir():
                    write_json(directory / "evaluation.json", row)
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            write_json(args.output, report)
        print(json.dumps(dict(complete=report["complete"], output=str(args.output),
                              counts={status: sum(row["acceptance_status"] == status for row in rows)
                                      for status in ("accepted", "rejected", "pending")})))
        return 0 if report["complete"] else 2
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        print(f"ecn: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
