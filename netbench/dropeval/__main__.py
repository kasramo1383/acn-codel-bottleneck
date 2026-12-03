"""Offline CLI. No shell, sudo, subprocess, or network execution path exists."""

from argparse import ArgumentParser
import json
from pathlib import Path
import sys

from .evaluation import evaluate, read_json, summarize, validate_plan, write_json, write_table
from .plan import build_plan, evidence_template, retry_plan
from .plots import write_plots


def main(argv=None):
    parser = ArgumentParser(prog="python3 -m netbench.dropeval")
    commands = parser.add_subparsers(dest="command", required=True)
    plan_parser = commands.add_parser("plan", help="print/save a dry-run plan; never execute commands")
    plan_parser.add_argument("--dry-run", action="store_true", default=True,
                             help="always enabled; there is no execution mode")
    plan_parser.add_argument("--server-url", default="http://10.77.1.1:8080")
    plan_parser.add_argument("--server-log", default="drop-server.csv",
                             help="filename base; each attempt gets its own ID-suffixed log")
    plan_parser.add_argument("--results-dir", default="drop-pair-results")
    plan_parser.add_argument("--limit-packets", type=int)
    plan_parser.add_argument("--seed-unsupported", action="store_true")
    plan_parser.add_argument("--from-plan", type=Path)
    plan_parser.add_argument("--retry-of")
    plan_parser.add_argument("--run-id", help="print one run's apply/pair/remove commands")
    plan_parser.add_argument("--evidence-template", type=Path)
    plan_parser.add_argument("--output", type=Path)
    evaluation = commands.add_parser("evaluate", help="offline import of a core pair summary")
    evaluation.add_argument("--plan", type=Path, required=True)
    evaluation.add_argument("--run-id", required=True)
    evaluation.add_argument("--summary", type=Path, required=True)
    evaluation.add_argument("--evidence", type=Path, required=True)
    evaluation.add_argument("--output", type=Path, required=True)
    summary = commands.add_parser("summarize", help="separate attempt table, D5 variation and SVG plots")
    summary.add_argument("--plan", type=Path, required=True)
    summary.add_argument("--attempts", type=Path, nargs="+", required=True)
    summary.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            if args.from_plan:
                plan = read_json(args.from_plan)
                validate_plan(plan)
                if args.limit_packets is not None or args.seed_unsupported:
                    parser.error("do not change loss settings when reading an existing plan")
                if args.retry_of:
                    plan = retry_plan(plan, args.retry_of)
            else:
                if args.retry_of:
                    parser.error("--retry-of requires --from-plan")
                if args.limit_packets is None:
                    parser.error("--limit-packets requires Kasra's explicit proposed queue limit")
                plan = build_plan(server_url=args.server_url, results_dir=args.results_dir,
                                  server_log=args.server_log, limit_packets=args.limit_packets,
                                  seed_supported=not args.seed_unsupported)
            if args.run_id:
                runs = [run for run in plan["runs"] if run["run_id"] == args.run_id]
                if len(runs) != 1:
                    parser.error("--run-id is not in plan")
                run = runs[0]
                print("# DRY RUN ONLY. D1 Kasra / D2 Nima approvals required before lab execution.")
                print("# APPLY (privileged lab operator, not this CLI)")
                print("\n".join(run["netem"]["apply"]))
                print("# PAIR (run inside acn-client, after D1 queue reset)")
                print(run["pair_command"])
                print("# REMOVE (only objects successfully created by this attempt)")
                print("\n".join(run["netem"]["remove"]))
            elif not args.output:
                print(json.dumps(plan, indent=2, allow_nan=False))
            if args.output:
                write_json(args.output, plan)
            if args.evidence_template:
                evidence = evidence_template()
                if args.run_id:
                    evidence["run_id"] = args.run_id
                write_json(args.evidence_template, evidence)
        elif args.command == "evaluate":
            attempt = evaluate(read_json(args.plan), args.run_id, args.summary,
                               read_json(args.evidence), evidence_path=args.evidence)
            write_json(args.output, attempt)
            print(json.dumps(dict(run_id=attempt["run_id"], accepted=attempt["accepted"],
                                  rejection_reasons=attempt["rejection_reasons"])))
            return 0 if attempt["accepted"] else 1
        else:
            report = summarize(read_json(args.plan), [read_json(path) for path in args.attempts])
            args.output_dir.mkdir(parents=True, exist_ok=False)
            write_json(args.output_dir / "drop-results.json", report)
            write_table(args.output_dir / "drop-results.csv", report["rows"])
            write_plots(args.output_dir, report)
            print(json.dumps(dict(complete=report["complete"], output_dir=str(args.output_dir))))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        print(f"dropeval: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
