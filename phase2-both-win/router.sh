#!/usr/bin/env bash
# Router rules for the "can both people win?" test. Run as root after scripts/phase2-net.sh up.
#   router.sh second-ip          give the client machine a second address, used by B
#   router.sh rule <name>        connection | person | background (fresh queues and counters)
# All rules: 10 Mbit/s HTB, FQ-CoDel with a 100-packet limit, ECN off.
set -euo pipefail

B_IP=10.77.4.2
DEV=to-unowned
tcr() { ip netns exec acn-owned tc "$@"; }

second_ip() {
    ip -n acn-client addr replace $B_IP/32 dev to-unowned
    ip -n acn-server route replace $B_IP/32 via 10.77.1.2
    ip -n acn-owned route replace $B_IP/32 via 10.77.2.2
    ip -n acn-unowned route replace $B_IP/32 via 10.77.3.2
}

rule() {
    local leaf="fq_codel limit 100 noecn"
    tcr qdisc del dev $DEV root 2>/dev/null || true
    tcr qdisc add dev $DEV root handle 1: htb default 10
    case $1 in
        connection|person)
            tcr class add dev $DEV parent 1: classid 1:10 htb rate 10mbit ceil 10mbit
            tcr qdisc add dev $DEV parent 1:10 handle 10: $leaf
            # One queue per person: choose the queue from the receiver's IP address only.
            # Once a filter is attached, FQ-CoDel drops whatever no filter matches, so ARP needs
            # its own. Without it the router loses the next hop after about 30 s.
            if [[ $1 == person ]]; then
                tcr filter add dev $DEV parent 10: protocol ip prio 1 \
                    handle 1 flow hash keys dst divisor 1024
                tcr filter add dev $DEV parent 10: protocol arp prio 2 matchall classid 10:400
            fi
            ;;
        background)
            # Normal traffic is served first. Background may use everything left over,
            # and is guaranteed 5% so it can never be shut out completely.
            tcr class add dev $DEV parent 1: classid 1:1 htb rate 10mbit ceil 10mbit
            tcr class add dev $DEV parent 1:1 classid 1:10 htb rate 9500kbit ceil 10mbit prio 0
            tcr class add dev $DEV parent 1:1 classid 1:20 htb rate 500kbit ceil 10mbit prio 1
            tcr qdisc add dev $DEV parent 1:10 handle 10: $leaf
            tcr qdisc add dev $DEV parent 1:20 handle 20: $leaf
            # DSCP 1, "Lower Effort" (RFC 8622), is 0x04 in the IP header's DS field.
            tcr filter add dev $DEV parent 1: protocol ip prio 1 u32 \
                match ip dsfield 0x04 0xfc flowid 1:20
            ;;
        *) echo "unknown rule $1" >&2; exit 2 ;;
    esac
    ip -n acn-server tcp_metrics flush all 2>/dev/null || true
    ip -n acn-client tcp_metrics flush all 2>/dev/null || true
}

case ${1:-} in
    second-ip) second_ip ;;
    rule) rule "$2" ;;
    *) echo "usage: $0 {second-ip | rule <connection|person|background>}" >&2; exit 2 ;;
esac
