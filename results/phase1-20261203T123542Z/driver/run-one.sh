#!/bin/bash
set -euo pipefail
run_id=$1
[ -n "${campaign:-}" ] || { echo "campaign is not set"; exit 1; }
read scenario policy < <(python3 - "$campaign/plan.json" "$run_id" <<'PY'
import json, sys
for a in json.load(open(sys.argv[1]))["attempts"]:
    if a["run_id"] == sys.argv[2]:
        print(a["scenario"], a["policy"])
PY
)
[ -n "${scenario:-}" ] || { echo "run id not found in plan"; exit 1; }
echo "== $run_id scenario=$scenario policy=$policy"

ip netns exec acn-owned tc qdisc replace dev to-unowned root handle 99: pfifo limit 100
ip netns exec acn-unowned tc qdisc replace dev to-client root handle 99: pfifo limit 100
if [ "$scenario" = owned ]; then
  shaped_ns=acn-owned; shaped_dev=to-unowned; leaf_policy="$policy"
else
  shaped_ns=acn-unowned; shaped_dev=to-client; leaf_policy=drop-tail
  if [ "$policy" = codel ]; then
    ip netns exec acn-owned tc qdisc replace dev to-unowned root handle 10: codel limit 100 noecn
  else
    ip netns exec acn-owned tc qdisc replace dev to-unowned root handle 10: pfifo limit 100
  fi
fi
ip netns exec "$shaped_ns" tc qdisc replace dev "$shaped_dev" root handle 1: htb default 1
ip netns exec "$shaped_ns" tc class replace dev "$shaped_dev" parent 1: classid 1:1 htb rate 10mbit ceil 10mbit
if [ "$leaf_policy" = codel ]; then
  ip netns exec "$shaped_ns" tc qdisc replace dev "$shaped_dev" parent 1:1 handle 10: codel limit 100 noecn
else
  ip netns exec "$shaped_ns" tc qdisc replace dev "$shaped_dev" parent 1:1 handle 10: pfifo limit 100
fi
bash scripts/router-counters.sh > "$campaign/preflight/$run_id-owned.txt" 2> "$campaign/preflight/$run_id-owned.err"
bash scripts/router-counters.sh acn-unowned to-client > "$campaign/preflight/$run_id-unowned.txt" 2> "$campaign/preflight/$run_id-unowned.err"

ip netns exec acn-server python3 -m netbench.server --host 10.77.1.1 --port 8080 \
  --log "$campaign/server/$run_id.csv" > "$campaign/server/$run_id.stdout" 2> "$campaign/server/$run_id.stderr" &
srv=$!
trap 'kill $srv 2>/dev/null || true' EXIT
for i in $(seq 1 20); do
  ip netns exec acn-server ss -ltn | grep -q ':8080' && break
  sleep 0.5
done
python3 -m netbench.experiments run --plan "$campaign/plan.json" --root "$campaign/runs" \
  --run-id "$run_id" --server-url http://10.77.1.1:8080 \
  --server-log "$campaign/server/$run_id.csv" --environment "$campaign/environment.json"
echo "== finished $run_id"
