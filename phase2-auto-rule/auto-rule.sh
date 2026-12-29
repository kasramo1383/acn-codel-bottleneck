#!/usr/bin/env bash
# The "automatic" router rule: the router itself finds out who is using the link heavily.
#   auto-rule.sh on [limit in KiB]   fresh queues and counters (default limit 4096 KiB)
#   auto-rule.sh off                 remove the counters, so the other rules run without them
# Run as root after scripts/phase2-net.sh up and phase2-both-win/router.sh second-ip.
set -euo pipefail

DEV=to-unowned
tcr() { ip netns exec acn-owned tc "$@"; }
nftr() { ip netns exec acn-owned nft "$@"; }

off() { nftr delete table ip usage 2>/dev/null || true; }

on() {
    local limit=${1:-4096} leaf="fq_codel limit 100 noecn" line
    off
    # Count the bytes sent to each receiver address. Once past the limit, mark its packets.
    # Five quiet seconds remove the counter, so that person starts fresh.
    nftr -f - <<NFT
table ip usage {
    set person {
        type ipv4_addr
        flags dynamic,timeout
        timeout 5s
    }
    chain count {
        type filter hook forward priority 0; policy accept;
        oifname "$DEV" update @person { ip daddr quota over $limit kbytes } meta mark set 1
    }
}
NFT
    # Fast line 1:10, slow line 1:20 (marked). Same split as the "background" rule.
    tcr qdisc del dev $DEV root 2>/dev/null || true
    tcr qdisc add dev $DEV root handle 1: htb default 10
    tcr class add dev $DEV parent 1: classid 1:1 htb rate 10mbit ceil 10mbit
    tcr class add dev $DEV parent 1:1 classid 1:10 htb rate 9500kbit ceil 10mbit prio 0
    tcr class add dev $DEV parent 1:1 classid 1:20 htb rate 500kbit ceil 10mbit prio 1
    tcr filter add dev $DEV parent 1: protocol ip prio 1 handle 1 fw flowid 1:20
    # Inside each line, one queue per person. ARP needs its own filter (see phase2-both-win).
    for line in 10 20; do
        tcr qdisc add dev $DEV parent 1:$line handle $line: $leaf
        tcr filter add dev $DEV parent $line: protocol ip prio 1 \
            handle 1 flow hash keys dst divisor 1024
        tcr filter add dev $DEV parent $line: protocol arp prio 2 matchall classid $line:400
    done
    ip -n acn-server tcp_metrics flush all 2>/dev/null || true
    ip -n acn-client tcp_metrics flush all 2>/dev/null || true
}

case ${1:-} in
    on) on "${2:-}" ;;
    off) off ;;
    *) echo "usage: $0 {on [KiB] | off}" >&2; exit 2 ;;
esac
