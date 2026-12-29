#!/usr/bin/env bash
# A simplified, PIAS-style router rule: every connection starts in line 1 and moves down
# as it sends more. Counts are per connection, not per person.
#   pias-rule.sh on [fq_codel|codel|pfifo]   fresh queues and counters, with this queue in each line
#   pias-rule.sh off   remove the counters
# Not the original PIAS (Bai et al., NSDI 2015): that one labels packets on the servers, tunes its
# limits to data-centre traffic, and uses plain strict-priority queues with ECN.
set -euo pipefail

DEV=to-unowned
tcr() { ip netns exec acn-owned tc "$@"; }
nftr() { ip netns exec acn-owned nft "$@"; }

off() { nftr delete table ip pias 2>/dev/null || true; }

on() {
    local leaf i line key='ip saddr . tcp sport . ip daddr . tcp dport'
    local limits=(256 1024 4096)  # KiB: the ends of lines 1, 2 and 3
    case ${1:-fq_codel} in
        fq_codel) leaf="fq_codel limit 100 noecn" ;;
        codel) leaf="codel limit 100 noecn" ;;
        pfifo) leaf="pfifo limit 100" ;;
        *) echo "unknown queue $1" >&2; exit 2 ;;
    esac
    off
    {
        echo "table ip pias {"
        for i in 1 2 3; do
            echo "  set over$i { type ipv4_addr . inet_service . ipv4_addr . inet_service;"
            echo "    flags dynamic,timeout; timeout 60s; }"
        done
        echo "  chain count { type filter hook forward priority 0; policy accept;"
        for i in 1 2 3; do
            echo "    oifname \"$DEV\" update @over$i { $key quota over ${limits[i-1]} kbytes } meta mark set $i"
        done
        echo "  }"
        echo "}"
    } | nftr -f -
    tcr qdisc del dev $DEV root 2>/dev/null || true
    tcr qdisc add dev $DEV root handle 1: htb default 10
    tcr class add dev $DEV parent 1: classid 1:1 htb rate 10mbit ceil 10mbit
    # Higher lines are served first. Each lower line has 5% guaranteed, as in the other rules.
    for i in 0 1 2 3; do
        line=$(((i + 1) * 10))
        tcr class add dev $DEV parent 1:1 classid 1:$line htb \
            rate $([[ $i == 0 ]] && echo 8500kbit || echo 500kbit) ceil 10mbit prio $i
        tcr qdisc add dev $DEV parent 1:$line handle $line: $leaf
        [[ $i == 0 ]] || tcr filter add dev $DEV parent 1: protocol ip prio 1 handle $i fw flowid 1:$line
    done
    ip -n acn-server tcp_metrics flush all 2>/dev/null || true
    ip -n acn-client tcp_metrics flush all 2>/dev/null || true
}

case ${1:-} in
    on) on "${2:-}" ;;
    off) off ;;
    *) echo "usage: $0 {on [fq_codel|codel|pfifo] | off}" >&2; exit 2 ;;
esac
