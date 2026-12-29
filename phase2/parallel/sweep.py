"""Follow-up to the main experiments. Vary A's connection count in matched blocks.

The original pilot, main and solo acquisition code stays frozen. This module
only expands the plan, reusing the same attempt, clients, servers and router.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import tempfile
from pathlib import Path

from . import campaign, PARTS

SEED = 23122027
COUNTS = (1, 2, 4, 8)


def plan(seed=SEED):
    rng = random.Random(seed)
    rows = []
    # Inherit the reference workload and counterbalancing for each block.
    for ref in campaign.plan("main", seed):
        if ref["kind"] != "steady" or ref["layout"] != "quic1x8":
            continue
        block = ref["block"]
        cases = []
        for n in COUNTS:
            for kind, proto in (("steady", "tcp"), ("steady", "quic"), ("race", "quic")):
                k = PARTS // n if proto == "quic" else 1
                layout = f"{proto}{n}x{k}"
                cases.append(dict(ref, slot=f"s{block:02}-{kind}-{layout}", kind=kind,
                                  protocol=proto, connections=n, streams=k, layout=layout,
                                  short=ref["short"] if kind == "steady" else None))
        rng.shuffle(cases)
        rows.extend(cases)
    return rows


def manifest(seed):
    frozen = campaign.manifest("main", seed)
    source = Path(__file__).resolve()
    rel = str(source.relative_to(campaign.REPO))
    frozen["files"][rel] = hashlib.sha256(source.read_bytes()).hexdigest()
    frozen.update(mode="sweep", runs=plan(seed))
    return frozen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--retry", action="append", default=[], metavar="SLOT")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Use sudo inside the Linux lab")
    root = args.out.resolve()
    root.mkdir(exist_ok=True, parents=True)
    file = root / "plan.json"
    frozen = manifest(args.seed)
    if file.exists() and json.loads(file.read_text()) != frozen:
        parser.error("Different settings or source files. Choose a new output directory.")
    if not file.exists():
        file.write_text(json.dumps(frozen, indent=2))
    rows = frozen["runs"]
    if set(args.retry) - {r["slot"] for r in rows}:
        parser.error("Unknown retry slot")
    with tempfile.TemporaryDirectory() as temp:
        cert, key = campaign.base.ensure_cert(Path(temp))
        for i, row in enumerate(rows, 1):
            slot = row["slot"]
            if args.retry and slot not in args.retry:
                continue
            existing = sorted((root / "runs").glob(f"{slot}-try*"))
            if not args.retry and any((p / "run.json").exists() for p in existing):
                continue
            directory = root / "runs" / f"{slot}-try{len(existing)+1:02}"
            print(campaign.stamp(), i, "/", len(rows), directory.name, flush=True)
            m = campaign.attempt(row, directory, cert, key)
            if any(m["exits"].values()) or not m["servers_running"] or any(m["server_exits"]):
                raise RuntimeError(f"Inspect process errors in {directory}")
    print(campaign.stamp(), "Campaign complete", flush=True)


if __name__ == "__main__":
    main()
