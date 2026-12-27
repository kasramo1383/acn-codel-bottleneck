#!/usr/bin/env bash
set -euo pipefail

if (( $# != 0 && $# != 2 )); then
    printf 'Usage: %s [namespace interface]\n' "$0" >&2
    exit 2
fi

readonly namespace=${1:-acn-owned}
readonly interface=${2:-to-unowned}

for tool in ip tc date; do
    command -v "$tool" >/dev/null 2>&1 || {
        printf 'router-counters: required command not found: %s\n' "$tool" >&2
        exit 1
    }
done

printf 'snapshot_start_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)"
printf 'namespace=%s interface=%s\n' "$namespace" "$interface"
printf '\n--- tc -s qdisc ---\n'
qdiscs=$(ip netns exec "$namespace" tc -s qdisc show dev "$interface")
printf '%s\n' "$qdiscs"
printf '\n--- tc -s class ---\n'
ip netns exec "$namespace" tc -s class show dev "$interface"
printf '\n--- ip -s link ---\n'
ip -n "$namespace" -s link show dev "$interface"
if [[ $qdiscs == "qdisc cake "* ]]; then
    printf '\n--- tc -j qdisc ---\n'
    ip netns exec "$namespace" tc -j qdisc show dev "$interface"
fi
printf '\nsnapshot_end_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)"
