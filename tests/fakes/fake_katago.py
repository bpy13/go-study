"""A fake KataGo for the updater and server tests. It reads behavior.json beside it:
{"vps": 900, "vps_by_model": {"<part of model name>": 300}, "bench_exit": 0,
 "winrate": 0.48, "move": "R14",
 "silent": false, "delay": 0.0}  (silent: no answer to a review; delay: seconds per turn)"""

import json
import sys
import time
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
    # Server tests: answers every turn of analyzeTurns, scores that drift with the turn, a
    # refusal for a stone on an occupied point, and an optional crash once after N answers
    # ("crash_after"; the marker file "crashed" beside this script makes it happen only once).
    crash_after = cfg.get("crash_after")
    marker = Path(__file__).with_name("crashed")
    sent = 0
    for line in sys.stdin:
        q = json.loads(line)
        with Path(__file__).with_name("queries.log").open("a") as log:
            log.write(line)
        if "boardXSize" in q and "analyzeTurns" in q:
            moves = q.get("moves", [])
            seen = [p for _, p in q.get("initialStones", [])]
            bad = None
            for _, p in moves:
                if p != "pass" and p in seen:
                    bad = p
                seen.append(p)
            if bad:
                print(json.dumps({"id": q["id"], "error": f"Illegal move {bad}"}), flush=True)
                continue
            if cfg.get("silent"):
                continue
            for t in q["analyzeTurns"]:
                if crash_after is not None and sent >= crash_after and not marker.exists():
                    marker.write_text("1")
                    sys.exit(1)
                time.sleep(cfg.get("delay", 0.0))
                lead = cfg.get("lead", 1.0) - 0.5 * t
                ans = {
                    "id": q["id"],
                    "turnNumber": t,
                    "isDuringSearch": False,
                    "rootInfo": {"winrate": 0.5, "scoreLead": lead, "visits": q["maxVisits"]},
                    "moveInfos": [
                        {
                            "move": "D4",
                            "order": 1,
                            "winrate": 0.4,
                            "scoreLead": lead - 1,
                            "visits": 3,
                            "pv": ["D4", "Q16"],
                        },
                        {
                            "move": "C3",
                            "order": 0,
                            "winrate": 0.5,
                            "scoreLead": lead,
                            "visits": 9,
                            "pv": ["C3", "D4", "E5"],
                        },
                    ],
                }
                print(json.dumps(ans), flush=True)
                sent += 1
            continue
        print(
            json.dumps(
                {
                    "id": q["id"],
                    "rootInfo": {"winrate": cfg.get("winrate", 0.48), "scoreLead": 0.3},
                    "moveInfos": [{"move": cfg.get("move", "R14"), "order": 0}],
                }
            ),
            flush=True,
        )
    sys.exit(0)

sys.exit(3)
