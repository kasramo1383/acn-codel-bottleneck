# Phase 1 workload

## D2 Workload and injected faults

Status: Open. Use the [decision register](PHASE_1.md#decision-register) to check prerequisites before finalizing.

- Choose the short object sizes, request counts, and request timing. Specify how to reproduce the same schedule in each matched run.
- Define the light and heavy bulk load settings against the selected bottleneck rate. Record the bulk start time and offered duration so the bulk client can choose a measurement window within that interval.
- Choose any application delays and faults, and specify which requests receive them. Keep those requests identical across the two queue policies. Keep application faults, later injected packet loss, and natural queue drops identifiable as separate sources.

Record the experiment's workload settings here. Keep the traffic server's HTTP endpoints, arguments, and fault behavior in its component guide.
