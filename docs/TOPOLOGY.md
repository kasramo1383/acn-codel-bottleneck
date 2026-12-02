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

Status: Decided, r1. This is the experiment profile to implement on top of the routed testbed.

Use the same route for both scenarios. Shape only the two router interfaces that send download traffic toward the clients. Use one HTB class per interface with equal rate and ceiling.

| Bottleneck location | `acn-owned:to-unowned` | `acn-unowned:to-client` |
| --- | ---: | ---: |
| Owned router | 10 Mbit/s | 100 Mbit/s |
| Unowned router | 100 Mbit/s | 10 Mbit/s |

- In each scenario, compare `pfifo limit 100` against `codel limit 100 target 5ms interval 100ms noecn` on the owned router. Leave the unowned router on `pfifo limit 100` for both runs. The second scenario asks what changing the upstream queue does when the persistent bottleneck is downstream.
- Add 20 ms of delay on the return path with netem on `acn-owned:to-server`. This delays requests and acknowledgments before they reach the server and keeps netem off the download path. Use a 1,000-packet netem limit and zero jitter or configured loss. Keep this asymmetry the same in both scenarios, record the measured idle RTT, and check that netem itself does not drop packets.
- Keep MTU at 1,500 bytes. Disable GRO, GSO, and TSO on the lab interfaces for experiment runs so offload behavior does not change the packet counts seen by the queues. Use TCP CUBIC and disable ECN on the server and client. Keep these settings and the effective shaper parameters fixed within each matched pair.
- Run the initial queue comparison with no injected packet loss. Keep any later packet-loss trials identifiable as separate conditions and log the injected drops separately from queue drops.

Record the effective `tc` settings before running the workload. Check that the faster shaper does not become a second persistent bottleneck. Use the [run acceptance decision](PHASE_1.md#d5-run-acceptance-and-evidence) for the evidence and criteria. See [HTB](https://man7.org/linux/man-pages/man8/tc-htb.8.html), [CoDel](https://man7.org/linux/man-pages/man8/tc-codel.8.html), and [netem](https://man7.org/linux/man-pages/man8/tc-netem.8.html).
