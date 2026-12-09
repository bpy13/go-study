"""Run a KataGo build: its benchmark, and a short analysis of a fixed position.

The engine runs at below-normal priority and off CPUs 0-3, which stay free for other work.
The graphics card may be shared with a queue job; KataGo then simply runs slower.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

RESERVED_CPUS = 4  # CPUs 0-3 stay free
POLITE = True  # engine runs below normal priority and off the reserved CPUs (tests turn it off)
BENCH_THREADS = "8,16,24"
BENCH_VISITS = 400
BENCH_POSITIONS = 5
BENCH_TIMEOUT = 3600  # OpenCL tunes itself on first use of a network width: minutes
ANALYSIS_TIMEOUT = 900

_FINAL = re.compile(
    r"numSearchThreads\s*=\s*(\d+):\s*(\d+)\s*/\s*(\d+)\s*positions,\s*visits/s\s*=\s*([\d.]+)"
    r"\s+nnEvals/s"
)

# A quiet, even opening: four corner stones. A sane engine gives either side a fair chance.
FIXED_POSITION = [["B", "Q16"], ["W", "D4"], ["B", "Q3"], ["W", "D16"]]
FIXED_KOMI = 7.5
WINRATE_RANGE = (0.2, 0.8)
_COLUMNS = "ABCDEFGHJKLMNOPQRST"


class EngineError(Exception):
    """The engine failed a check."""


def engine_command(build_dir: Path) -> list[str]:
    """How to start the engine in build_dir (a test fake is a Python script)."""
    exe = build_dir / "katago.exe"
    if exe.exists():
        return [str(exe)]
    posix = build_dir / "katago"
    if posix.exists():
        return [str(posix)]
    fake = build_dir / "katago.py"
    if fake.exists():
        return [sys.executable, "-S", str(fake)]  # the fake needs no site-packages: starts faster
    raise EngineError(f"no katago executable in {build_dir.name}")


def _spawn(cmd: list[str], cwd: Path) -> subprocess.Popen:
    # CREATE_NO_WINDOW: started from the windowless server (pythonw), KataGo would otherwise
    # get a console window of its own, and closing that window stops the engine.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if POLITE:
        flags |= getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if "benchmark" in cmd else subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=flags,
    )
    if POLITE:
        _keep_off_reserved_cpus(proc.pid)
    return proc


def _keep_off_reserved_cpus(pid: int) -> None:
    n = os.cpu_count() or 0
    if n <= RESERVED_CPUS or n > 64:
        return
    mask = ((1 << n) - 1) & ~((1 << RESERVED_CPUS) - 1)
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x0200 | 0x0400, False, pid)  # SET_INFORMATION | QUERY
        if handle:
            k32.SetProcessAffinityMask(handle, ctypes.c_size_t(mask))
            k32.CloseHandle(handle)
    elif hasattr(os, "sched_setaffinity"):
        try:
            os.sched_setaffinity(pid, {c for c in range(n) if mask >> c & 1})
        except OSError:
            pass


def _run(cmd: list[str], cwd: Path, stdin: str, timeout: float) -> tuple[int, str, str]:
    proc = _spawn(cmd, cwd)
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise EngineError(f"engine did not finish within {timeout:.0f} s") from None
    return proc.returncode, out or "", err or ""


@dataclass
class BenchResult:
    by_threads: dict[int, float] = field(default_factory=dict)

    @property
    def best_threads(self) -> int:
        return max(self.by_threads, key=lambda t: self.by_threads[t])

    @property
    def visits_per_s(self) -> float:
        return self.by_threads[self.best_threads]


def parse_benchmark(text: str) -> BenchResult:
    res = BenchResult()
    for m in _FINAL.finditer(text):
        threads, done, total, vps = int(m[1]), int(m[2]), int(m[3]), float(m[4])
        if done == total and vps > 0:
            res.by_threads[threads] = max(vps, res.by_threads.get(threads, 0.0))
    return res


def benchmark(build_dir: Path, model: Path, overrides: str = "") -> BenchResult:
    build_dir, model = build_dir.resolve(), model.resolve()
    cmd = engine_command(build_dir) + [
        "benchmark",
        "-model", str(model),
        "-config", str(build_dir / "default_gtp.cfg"),
        "-t", BENCH_THREADS,
        "-v", str(BENCH_VISITS),
        "-n", str(BENCH_POSITIONS),
        "-no-server-thread-test",
        "-no-half-batch-size-test",
    ]  # fmt: skip
    if overrides:
        cmd += ["-override-config", overrides]
    code, out, _ = _run(cmd, build_dir, "", BENCH_TIMEOUT)
    res = parse_benchmark(out)
    if code != 0 or not res.by_threads:
        tail = " | ".join(out.strip().splitlines()[-3:])
        raise EngineError(f"benchmark failed (exit {code}): {tail[:400]}")
    return res


@dataclass
class AnalysisCheck:
    winrate: float
    score_lead: float
    best_move: str


def _occupied() -> set[str]:
    return {m for _, m in FIXED_POSITION}


def is_legal_point(move: str) -> bool:
    m = re.fullmatch(r"([A-HJ-T])(\d{1,2})", move or "")
    return bool(m) and 1 <= int(m[2]) <= 19 and move not in _occupied()


def check_analysis(build_dir: Path, model: Path, overrides: str = "", visits: int = 100):
    """Analyse FIXED_POSITION; pass when the win chance is sane and the best move is legal."""
    build_dir, model = build_dir.resolve(), model.resolve()
    query = {
        "id": "gostudy-check",
        "moves": FIXED_POSITION,
        "rules": "japanese",
        "komi": FIXED_KOMI,
        "boardXSize": 19,
        "boardYSize": 19,
        "maxVisits": visits,
    }
    cmd = engine_command(build_dir) + [
        "analysis",
        "-model", str(model),
        "-config", str(build_dir / "analysis_example.cfg"),
    ]  # fmt: skip
    if overrides:
        cmd += ["-override-config", overrides]
    code, out, err = _run(cmd, build_dir, json.dumps(query) + "\n", ANALYSIS_TIMEOUT)
    reply = None
    for line in out.splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if obj.get("id") == "gostudy-check":
            reply = obj
    if reply is None or "error" in reply:
        tail = " | ".join(err.strip().splitlines()[-3:])
        detail = reply.get("error") if reply else tail[:400]
        raise EngineError(f"analysis gave no answer (exit {code}): {detail}")
    winrate = float(reply["rootInfo"]["winrate"])
    infos = sorted(reply.get("moveInfos", []), key=lambda i: i.get("order", 0))
    best = infos[0]["move"] if infos else ""
    if not WINRATE_RANGE[0] <= winrate <= WINRATE_RANGE[1]:
        raise EngineError(f"analysis win chance {winrate:.3f} is not sane for an even opening")
    if not is_legal_point(best):
        raise EngineError(f"analysis best move {best!r} is not a legal point")
    return AnalysisCheck(winrate, float(reply["rootInfo"].get("scoreLead", 0.0)), best)
