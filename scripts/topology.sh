#!/usr/bin/env bash
set -euo pipefail

readonly server=acn-server owned=acn-owned unowned=acn-unowned client=acn-client
readonly -a namespaces=("$server" "$owned" "$unowned" "$client")
readonly marker=acn-codel-bottleneck
readonly server_ip=10.77.1.1 client_ip=10.77.3.2
created=()

fail() {
    printf 'topology: %s\n' "$*" >&2
    exit 1
}

namespace_exists() {
    [[ -e /run/netns/$1 ]]
}

require_owned_namespace() {
    local details
    details=$(ip -n "$1" -d link show dev lo) || fail "cannot inspect namespace $1"
    grep -Eq "^[[:space:]]*alias $marker[[:space:]]*$" <<< "$details" ||
        fail "namespace $1 belongs to another setup"
}

rollback_up() {
    local i
    for ((i = ${#created[@]} - 1; i >= 0; i--)); do
        ip netns del "${created[i]}" ||
            printf 'topology: could not roll back %s\n' "${created[i]}" >&2
    done
}

add_link() {
    local left_ns=$1 left_dev=$2 left_addr=$3
    local right_ns=$4 right_dev=$5 right_addr=$6
    ip link add "$left_dev" netns "$left_ns" type veth peer name "$right_dev" netns "$right_ns"
    ip -n "$left_ns" -4 addr add "$left_addr" dev "$left_dev"
    ip -n "$right_ns" -4 addr add "$right_addr" dev "$right_dev"
    ip -n "$left_ns" link set dev "$left_dev" up
    ip -n "$right_ns" link set dev "$right_dev" up
}

up() {
    local ns
    for ns in "${namespaces[@]}"; do
        if namespace_exists "$ns"; then
            fail "namespace $ns already exists; run down to remove an existing lab"
        fi
    done

    trap rollback_up EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    for ns in "${namespaces[@]}"; do
        ip netns add "$ns"
        created+=("$ns")
        ip -n "$ns" link set dev lo alias "$marker"
        ip -n "$ns" link set dev lo up
    done

    add_link "$server" to-owned "$server_ip/30" "$owned" to-server 10.77.1.2/30
    add_link "$owned" to-unowned 10.77.2.1/30 "$unowned" to-owned 10.77.2.2/30
    add_link "$unowned" to-client 10.77.3.1/30 "$client" to-unowned "$client_ip/30"

    ip netns exec "$owned" sysctl -qw net.ipv4.ip_forward=1
    ip netns exec "$unowned" sysctl -qw net.ipv4.ip_forward=1
    ip -n "$server" -4 route add 10.77.3.0/30 via 10.77.1.2
    ip -n "$owned" -4 route add 10.77.3.0/30 via 10.77.2.2
    ip -n "$unowned" -4 route add 10.77.1.0/30 via 10.77.2.1
    ip -n "$client" -4 route add 10.77.1.0/30 via 10.77.3.1
    trap - EXIT INT TERM
    printf 'Lab up: server %s, client %s\n' "$server_ip" "$client_ip"
}

status() {
    local ns
    for ns in "${namespaces[@]}"; do
        if namespace_exists "$ns"; then
            require_owned_namespace "$ns"
            printf '%s\n' "$ns"
            ip -n "$ns" -br -4 addr show
            ip -n "$ns" -4 route show
        else
            printf '%s (absent)\n' "$ns"
        fi
    done
}

down() {
    local ns pids i
    for ns in "${namespaces[@]}"; do
        if namespace_exists "$ns"; then
            require_owned_namespace "$ns"
            pids=$(ip netns pids "$ns")
            [[ -z $pids ]] || fail "stop processes in $ns before teardown (ip netns pids $ns)"
        fi
    done
    for ((i = ${#namespaces[@]} - 1; i >= 0; i--)); do
        ns=${namespaces[i]}
        if namespace_exists "$ns"; then
            ip netns del "$ns"
        fi
    done
    printf 'Lab down\n'
}

smoke() (
    local ns fixture_dir body response fixture_pid=
    local port=8765
    for ns in "${namespaces[@]}"; do
        namespace_exists "$ns" || fail "namespace $ns is absent; run up first"
        require_owned_namespace "$ns"
    done
    command -v python3 >/dev/null || fail 'smoke requires python3'
    command -v curl >/dev/null || fail 'smoke requires curl'

    fixture_dir=$(mktemp -d)
    trap '
        if [[ -n $fixture_pid ]]; then
            kill "$fixture_pid" 2>/dev/null || true
            wait "$fixture_pid" 2>/dev/null || true
        fi
        rm -f -- "$fixture_dir/probe.txt"
        rmdir -- "$fixture_dir"
    ' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    body="acn probe ${fixture_dir##*/}"
    printf '%s\n' "$body" > "$fixture_dir/probe.txt"
    ip netns exec "$server" python3 -m http.server "$port" --bind "$server_ip" --directory "$fixture_dir" &
    fixture_pid=$!
    response=$(ip netns exec "$client" curl --noproxy '*' --fail --silent \
        --retry 4 --retry-connrefused --retry-delay 1 --max-time 2 \
        "http://$server_ip:$port/probe.txt") || fail "could not fetch the HTTP fixture from $server_ip:$port"
    [[ $response == "$body" ]] || fail 'downloaded fixture did not match'
    printf 'TCP smoke passed: %s fetched the fixture from %s\n' "$client_ip" "$server_ip"
)

case ${1:-} in
    up|status|smoke|down)
        [[ $# == 1 ]] || fail 'usage: topology.sh {up|status|smoke|down}'
        [[ $EUID == 0 ]] || fail 'run in Linux as root (sudo bash scripts/topology.sh ...)'
        command -v ip >/dev/null || fail 'install iproute2 first'
        "$1"
        ;;
    *) fail 'usage: topology.sh {up|status|smoke|down}' ;;
esac
