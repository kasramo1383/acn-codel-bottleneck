#!/usr/bin/env bash
set -euo pipefail
# DRAFT: review with D1/Kasra and D5/Amirreza before applying.
ip netns exec acn-owned tc qdisc replace dev to-unowned root handle 99: pfifo limit 100
ip netns exec acn-unowned tc qdisc replace dev to-client root handle 99: pfifo limit 100
ip netns exec acn-owned tc qdisc replace dev to-unowned root handle 10: cake bandwidth 9.5mbit besteffort flows nonat nowash no-ack-filter split-gso rtt 100ms raw
# Read-only preflight; archive both outputs before starting workload.
bash scripts/router-counters.sh acn-owned to-unowned
bash scripts/router-counters.sh acn-unowned to-client
