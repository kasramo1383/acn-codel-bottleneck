"""Run client plugins with shared timing, output, and cooperative cancellation."""

from dataclasses import asdict, fields, replace
import logging
from pathlib import Path
from threading import Lock, Thread
import time

from .contracts import API_VERSION, PluginResult, RunContext, RunStatus
from .output import OutputWriter
from .runtime import CancellationFlag, SystemClock


def check_api(plugin):
    provided = tuple(int(part) for part in API_VERSION.split("."))
    parts = plugin.api_version.split(".")
    if len(parts) != 2 or any(not part.isascii() or not part.isdecimal() for part in parts):
        raise ValueError(f"unsupported plugin API: {plugin.name} {plugin.api_version}")
    required = tuple(int(part) for part in parts)
    if required[0] != provided[0] or required[1] > provided[1]:
        raise ValueError(f"unsupported plugin API: {plugin.name} {plugin.api_version}")


def config_from_namespace(plugin, namespace):
    return plugin.config_type(**{
        field.name: getattr(namespace, field.name)
        for field in fields(plugin.config_type)
    })


def _json_config(config):
    return {name: str(value) if isinstance(value, Path) else value
            for name, value in asdict(config).items()}


def execute(plugins, configs, *, results_dir="results", label=None,
            start_at=None, cancellation=None):
    """Return (run directory, result), after joining every client worker."""
    clock = SystemClock()
    cancellation = cancellation if cancellation is not None else CancellationFlag()
    origin = clock.monotonic() if start_at is None else start_at
    effective = {}
    for plugin in plugins:
        check_api(plugin)
        config = configs[plugin.name]
        timing_field = "origin_s" if plugin.name == "short" else "start_monotonic"
        config = replace(config, **{timing_field: origin})
        plugin.validate(config)
        effective[plugin.name] = config
    paired = len(plugins) > 1
    output_spec = (replace(plugins[0], name="pair", streams=tuple(
        stream for plugin in plugins for stream in plugin.streams
    )) if paired else plugins[0])
    common = {"start_monotonic": origin}
    settings = {name: _json_config(config) for name, config in effective.items()}
    output = OutputWriter(output_spec, results_dir=results_dir, label=label,
                          common_config=common,
                          plugin_config=settings if paired else settings[plugins[0].name])
    lock = Lock()
    completed = {}
    first_problem = None

    def external_problem():
        return {"plugin": None, "status": RunStatus.INTERRUPTED.value,
                "stop_reason": cancellation.reason}

    def worker(plugin):
        nonlocal first_problem
        context = RunContext(
            output.run_id, common, clock, cancellation, output,
            logging.getLogger("netbench." + plugin.name), output.artifact_dir,
        )
        try:
            while not cancellation.cancelled and clock.monotonic() < origin:
                time.sleep(min(0.01, max(0.0, origin - clock.monotonic())))
            result = plugin.run(context, effective[plugin.name])
        except BaseException as error:
            result = PluginResult(
                RunStatus.INTERRUPTED if isinstance(error, KeyboardInterrupt)
                else RunStatus.FAILED, "plugin_exception",
                {"exception_type": type(error).__name__, "exception": str(error)},
            )
        with lock:
            if first_problem is None and cancellation.cancelled:
                first_problem = external_problem()
            if result.status != RunStatus.SUCCESS and first_problem is None:
                first_problem = {"plugin": plugin.name, "status": result.status.value,
                                 "stop_reason": result.stop_reason}
                cancellation.cancel(f"{plugin.name}:{result.stop_reason or result.status.value}")
            completed[plugin.name] = result

    workers = [Thread(target=worker, args=(plugin,), name="netbench-" + plugin.name)
               for plugin in plugins]
    for thread in workers:
        thread.start()
    for thread in workers:
        thread.join()
    if first_problem is None and cancellation.cancelled:
        first_problem = external_problem()
    status = (RunStatus(first_problem["status"]) if first_problem else RunStatus.SUCCESS)
    reason = first_problem["stop_reason"] if first_problem else None
    if paired:
        results = {name: {"status": result.status.value,
                          "stop_reason": result.stop_reason,
                          "results": dict(result.results)}
                   for name, result in completed.items()}
        result = PluginResult(status, reason, {
            "start_monotonic": origin, "first_problem": first_problem,
            "clients": results,
        })
    else:
        result = completed[plugins[0].name]
        if first_problem and result.status == RunStatus.SUCCESS:
            result = replace(result, status=status, stop_reason=reason)
    warnings = [f"{name}:{warning}" if paired else warning
                for name, client_result in completed.items()
                for warning in client_result.results.get("warnings", [])]
    output.finalize(result, warnings=warnings)
    return output.artifact_dir, result
