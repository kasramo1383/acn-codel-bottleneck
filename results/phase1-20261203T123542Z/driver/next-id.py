import json, os
c = os.environ["campaign"]
for a in json.load(open(c + "/plan.json"))["attempts"]:
    if not os.path.isdir(f"{c}/runs/{a['run_id']}"):
        print(a["run_id"])
        break
