# Phase 1 workload

## D2 Workload and injected faults

Status: Open. Use the [decision register](PHASE_1.md#decision-register) to check prerequisites before finalizing.

- Choose a short object size, request count, and interval. A fixed schedule is enough. Repeat it for each matched run.
- Pick a paced light load and a heavy load that can fill the link. Record when the bulk transfer starts and how long it runs.
- Pick a small, repeatable set of delay and fault requests. Keep them separate from the main queue comparison so their effect is easy to explain.

Record the experiment's workload settings here. Keep the traffic server's HTTP endpoints, arguments, and fault behavior in its component guide.
