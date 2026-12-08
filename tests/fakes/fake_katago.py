"""A fake KataGo for the updater tests. It reads behavior.json beside it:
{"vps": 900, "vps_by_model": {"<part of model name>": 300}, "bench_exit": 0,
 "winrate": 0.48, "move": "R14"}"""

import json
import sys
from pathlib import Path

cfg = json.loads((Path(__file__).with_name("behavior.json")).read_text())
args = sys.argv[1:]
model = args[args.index("-model") + 1] if "-model" in args else ""

if args[0] == "benchmark":
    vps = cfg.get("vps", 900)
    for part, v in cfg.get("vps_by_model", {}).items():
        if part in model:
            vps = v
    if cfg.get("bench_exit", 0):
        print("Uncaught exception: fake failure")
        sys.exit(cfg["bench_exit"])
    for i, t in enumerate(args[args.index("-t") + 1].split(",")):
        n = 5
        print(
            f"numSearchThreads = {t}: 0 / {n} positions, visits/s = -nan(ind) (0.0 secs)      "
            f"numSearchThreads = {t}: {n} / {n} positions, visits/s = {vps + 10 * i:.2f} "
            f"nnEvals/s = 1.0 nnBatches/s = 1.0 avgBatchSize = 1.0 (1.0 secs)"
        )
    sys.exit(0)

if args[0] == "analysis":
    for line in sys.stdin:
        q = json.loads(line)
        print(
            json.dumps(
                {
                    "id": q["id"],
                    "rootInfo": {"winrate": cfg.get("winrate", 0.48), "scoreLead": 0.3},
                    "moveInfos": [{"move": cfg.get("move", "R14"), "order": 0}],
                }
            )
        )
    sys.exit(0)

sys.exit(3)
