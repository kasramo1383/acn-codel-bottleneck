#!/usr/bin/env bash
# Phase 2 network profile on top of the Phase 1 routed lab (scripts/topology.sh).
#
#   sudo bash scripts/phase2-net.sh up              # namespaces + delay + offloads off + sysctls
#   sudo bash scripts/phase2-net.sh qdisc <policy>  # pfifo | codel | fq_codel, fresh counters
#   sudo bash scripts/phase2-net.sh status
#   sudo bash scripts/phase2-net.sh down
#
# Bottleneck: acn-owned:to-unowned, HTB 10 Mbit/s, leaf queue = <policy> with a 100-packet limit.
# Base RTT: 20 ms netem delay each way on acn-unowned (to-client and to-owned), outside the
# bottleneck router, so the queue under test is never a netem queue. Idle RTT about 40 ms.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
readonly rate=${RATE:-10mbit} limit=${LIMIT:-100} one_way=${ONE_WAY_DELAY:-20ms}
# ECN=1: CoDel/FQ-CoDel mark ECN-capable packets instead of dropping them (non-ECT packets are still dropped).
readonly ecn_opt=$([[ ${ECN:-0} == 1 ]] && echo ecn || echo noecn)
readonly bneck_ns=acn-owned bneck_dev=to-unowned

fail() { printf 'phase2-net: %s\n' "$*" >&2; exit 1; }

offloads_off() {
    local ns dev
    for pair in acn-server:to-owned acn-owned:to-server acn-owned:to-unowned \
                acn-unowned:to-owned acn-unowned:to-client acn-client:to-unowned; do
        ns=${pair%%:*} dev=${pair#*:}
        # Without this, TCP hands 64 KB GSO super-packets to the queue, which a packet-count
        # limit counts as one packet. QUIC (aioquic) sends 1500-byte datagrams. Turning
        # segmentation offload off makes both transports enqueue real 1500-byte packets.
        ip netns exec "$ns" ethtool -K "$dev" tso off gso off gro off >/dev/null 2>&1 ||
            ip netns exec "$ns" ethtool -K "$dev" gso off gro off >/dev/null
    done
}

up() {
    bash "$here/topology.sh" up
    offloads_off
    ip netns exec acn-unowned tc qdisc replace dev to-client root netem delay "$one_way" limit 10000
    ip netns exec acn-unowned tc qdisc replace dev to-owned root netem delay "$one_way" limit 10000
    for ns in acn-server acn-client; do
        ip netns exec "$ns" sysctl -qw net.ipv4.tcp_congestion_control=cubic
        ip netns exec "$ns" sysctl -qw net.ipv4.tcp_ecn=0
        # No per-destination ssthresh/RTT cache between short connections or between runs.
        ip netns exec "$ns" sysctl -qw net.ipv4.tcp_no_metrics_save=1
    done
    # Global (not per-namespace): large default UDP socket buffers, so QUIC endpoints never
    # drop datagrams in their own socket buffers (checked per run through UdpRcvbufErrors).
    sysctl -qw net.core.rmem_max=8388608 net.core.wmem_max=8388608 \
        net.core.rmem_default=4194304 net.core.wmem_default=4194304
    qdisc pfifo
    printf 'Phase 2 lab up: %s bottleneck at %s:%s, one-way delay %s\n' "$rate" "$bneck_ns" "$bneck_dev" "$one_way"
}

qdisc() {
    local policy=${1:-} leaf
    case $policy in
        pfifo)    leaf="pfifo limit $limit" ;;
        codel)    leaf="codel limit $limit $ecn_opt" ;;
        fq_codel) leaf="fq_codel limit $limit $ecn_opt" ;;
        *) fail "unknown policy '$policy' (pfifo|codel|fq_codel)" ;;
    esac
    ip netns exec "$bneck_ns" tc qdisc del dev "$bneck_dev" root 2>/dev/null || true
    ip netns exec "$bneck_ns" tc qdisc add dev "$bneck_dev" root handle 1: htb default 10
    ip netns exec "$bneck_ns" tc class add dev "$bneck_dev" parent 1: classid 1:10 htb rate "$rate" ceil "$rate"
    # shellcheck disable=SC2086
    ip netns exec "$bneck_ns" tc qdisc add dev "$bneck_dev" parent 1:10 handle 10: $leaf
    # Fresh TCP metrics on both hosts as well.
    ip -n acn-server tcp_metrics flush all 2>/dev/null || true
    ip -n acn-client tcp_metrics flush all 2>/dev/null || true
}

status() {
    bash "$here/topology.sh" status
    ip netns exec "$bneck_ns" tc -s qdisc show dev "$bneck_dev"
    ip netns exec acn-unowned tc qdisc show
}

case ${1:-} in
    up|down|status) [[ $EUID == 0 ]] || fail 'run as root'; if [[ $1 == down ]]; then bash "$here/topology.sh" down; else "$1"; fi ;;
    qdisc) [[ $EUID == 0 ]] || fail 'run as root'; qdisc "${2:-}" ;;
    *) fail 'usage: phase2-net.sh {up|qdisc <pfifo|codel|fq_codel>|status|down}' ;;
esac
