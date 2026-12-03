"""Standard-library command line entry point for client runs."""

from argparse import ArgumentParser
import math
import signal
import sys

from netbench.clients import bulk, short
from netbench.core.contracts import RunStatus
from netbench.core.runner import check_api, config_from_namespace, execute
from netbench.core.runtime import CancellationFlag


def main(argv=None):
    parser = ArgumentParser(prog="python3 -m netbench")
    commands = parser.add_subparsers(dest="command", required=True)
    plugins = (short.get_plugin(), bulk.get_plugin())
    for plugin in plugins:
        check_api(plugin)

    def common_options(command):
        command.add_argument("--results-dir", default="results")
        command.add_argument("--label")
        command.add_argument("--start-at", type=float,
                             help="absolute time.monotonic() seconds; wait until this origin")

    run = commands.add_parser("run")
    clients = run.add_subparsers(dest="client", required=True)
    for plugin in plugins:
        command = clients.add_parser(plugin.name)
        common_options(command)
        plugin.configure_parser(command)
    pair = commands.add_parser("pair", conflict_handler="resolve")
    common_options(pair)
    for plugin in plugins:
        plugin.configure_parser(pair)
    args = parser.parse_args(argv)
    selected = plugins if args.command == "pair" else tuple(
        plugin for plugin in plugins if plugin.name == args.client)
    if args.start_at is not None and not math.isfinite(args.start_at):
        parser.error("--start-at must be finite")
    origins = [getattr(args, name, None) for name in ("origin_s", "start_monotonic")]
    if args.command == "pair" and any(origin is not None for origin in origins):
        parser.error("pair uses --start-at, not --origin-s or --start-monotonic")
    explicit = next((origin for origin in origins if origin is not None), None)
    if args.start_at is not None and explicit is not None:
        parser.error("use --start-at or the client origin option, not both")
    origin = args.start_at if args.start_at is not None else explicit
    configs = {plugin.name: config_from_namespace(plugin, args) for plugin in selected}
    try:
        for plugin in selected:
            plugin.validate(configs[plugin.name])
    except ValueError as error:
        parser.error(str(error))
    cancellation = CancellationFlag()
    previous = {}

    def stop(signum, frame):
        cancellation.cancel(signal.Signals(signum).name)

    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, stop)
        directory, result = execute(
            selected, configs, results_dir=args.results_dir, label=args.label,
            start_at=origin, cancellation=cancellation,
        )
    except OSError as error:
        print(f"netbench: output error: {error}", file=sys.stderr)
        return 1
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    print(directory)
    if result.status == RunStatus.INTERRUPTED:
        return 130
    return 0 if result.status == RunStatus.SUCCESS else 1


if __name__ == "__main__":
    sys.exit(main())
