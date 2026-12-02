# Phase 1 routed testbed

Run the lab in Linux or Ubuntu on WSL 2. On Windows, open Ubuntu with `wsl -d Ubuntu` and change to the project root. Install `iproute2`, `python3`, and `curl` if they are missing.

```bash
sudo bash scripts/topology.sh up
sudo bash scripts/topology.sh status
sudo bash scripts/topology.sh smoke
sudo bash scripts/topology.sh down
```

`smoke` starts a temporary HTTP server on port `8765` in `acn-server`, fetches a fixture from `acn-client`, and checks the response body. Look for `TCP smoke passed`. The smoke check stops its server and removes its fixture on exit.

Run `status` after `down` to confirm that all four namespaces are absent. If teardown reports a running process, stop the workload you started in that namespace and retry. If setup reports a name collision, use `down` for an existing copy of this lab. It leaves namespaces from other setups alone.

## Route and interface map

Download data travels from server to client. Requests and TCP acknowledgments travel back through the same two routers. Each row is a direct link between the two named interfaces.

| From | To | Subnet |
| --- | --- | --- |
| `acn-server:to-owned` (`10.77.1.1`) | `acn-owned:to-server` (`10.77.1.2`) | `10.77.1.0/30` |
| `acn-owned:to-unowned` (`10.77.2.1`) | `acn-unowned:to-owned` (`10.77.2.2`) | `10.77.2.0/30` |
| `acn-unowned:to-client` (`10.77.3.1`) | `acn-client:to-unowned` (`10.77.3.2`) | `10.77.3.0/30` |

The script creates static routes for the two end networks and enables IPv4 forwarding on both routers. The lab has no link to the host network. The current `up` and `smoke` commands leave link rates and queue policies at their defaults.

To confirm traffic takes the intended path, run these commands before and after the smoke check. The RX and TX byte counters should increase on both interfaces.

```bash
sudo ip -n acn-owned -s link show dev to-unowned
sudo ip -n acn-unowned -s link show dev to-client
```

## Use with the project workload

For a routed run, start the server with `sudo ip netns exec acn-server <server command>` and bind it to `10.77.1.1`. Start each client with `sudo ip netns exec acn-client <client command>` and point it to `http://10.77.1.1:<port>`. Both client processes use the same path.

For application development, run the same server and clients directly on Windows or Linux with `127.0.0.1`. Use loopback for HTTP behavior and metric calculations. Use the routed lab to check interface traffic and queue behavior.

## D1 Network profile

Status: Decided. This profile is for the queue experiments that follow the routing smoke check.

Reuse the same route and shape one download interface at 10 Mbit/s with a single HTB class. Run the main comparison on the owned router at light and heavy load. Use one heavy-load comparison with the bottleneck on the unowned router to check what changing the upstream queue does.

| Case | Shaped interface | Queue policy |
| --- | --- | --- |
| Owned bottleneck | `acn-owned:to-unowned` | Swap the HTB leaf between drop-tail and CoDel. |
| Unowned bottleneck | `acn-unowned:to-client` | Keep drop-tail on the HTB leaf. Swap the root queue on the unshaped owned egress between drop-tail and CoDel. |

Use `pfifo limit 100` for drop-tail and `codel limit 100 noecn` with the default CoDel timing. Keep the existing lab RTT and TCP settings for both policies, and note the idle RTT. Run the queue comparison without injected packet loss. Use a separate trial for the required drop evaluation so its results stay distinguishable from natural queue drops.

Use the [run acceptance decision](PHASE_1.md#d5-run-acceptance-and-evidence) to check where the bottleneck formed. See [HTB](https://man7.org/linux/man-pages/man8/tc-htb.8.html) and [CoDel](https://man7.org/linux/man-pages/man8/tc-codel.8.html).
