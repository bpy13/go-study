"""Install, test and switch the KataGo engine and network (decision D6).

    python -m gostudy.update              first install, or a check for newer versions
    python -m gostudy.update --reselect   benchmark all candidates again and choose afresh
    python -m gostudy.update --rollback   switch back to the previous version

Layout under engine/ (git-ignored):
    <release>-<backend>/      an unpacked KataGo build, e.g. v1.18.1-opencl/
    networks/<name>.bin.gz    networks from katagotraining.org
    current, previous         small JSON pointer files (not links) naming a build and a network
    choice.json               the benchmark choice and the measured numbers
    skip.json                 versions rolled back from, never switched to again

A new version is downloaded beside the current one and must pass KataGo's benchmark and a
short analysis of a fixed position before `current` switches. The previous version is kept;
older ones are deleted. Any failure leaves `current` as it was, logs it and exits non-zero.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import time
import zipfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from gostudy import katago, katrain, sources
from gostudy.sources import BACKENDS, Build, Network

ROOT = Path(__file__).resolve().parents[2]
MIN_VISITS_PER_S = 400  # a network slower than this on this PC is not chosen (Claude's default)
BUILD_MARK = ".gostudy-build"
LOCK_STALE_S = 6 * 3600

log = logging.getLogger("gostudy.update")


class UpdateError(Exception):
    pass


class Paths:
    def __init__(self, root: Path):
        self.root = root
        self.engine = root / "engine"
        self.networks = self.engine / "networks"
        self.current = self.engine / "current"
        self.previous = self.engine / "previous"
        self.choice = self.engine / "choice.json"
        self.skip = self.engine / "skip.json"
        self.lock = self.engine / ".update.lock"
        self.log = root / "logs" / "update.log"
        self.report = root / "docs" / "study-results" / "engine-benchmark.md"

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()


# ---------------------------------------------------------------- pointer files


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def pointer(p: Paths, build: Build, net: Network, bench: katago.BenchResult, check) -> dict:
    bdir = p.engine / build.name
    return {
        "build": build.name,
        "release": build.release,
        "backend": build.backend,
        "network": net.name,
        "network_size": net.size,
        "network_created": net.created,
        "network_strength": net.strength,
        "katago": p.rel(bdir / Path(katago.engine_command(bdir)[-1]).name),
        "model": p.rel(p.networks / f"{net.name}.bin.gz"),
        "gtp_config": p.rel(bdir / "default_gtp.cfg"),
        "analysis_config": p.rel(bdir / "analysis_example.cfg"),
        "overrides": BACKENDS[build.backend]["overrides"],
        "threads": bench.best_threads,
        "visits_per_s": round(bench.visits_per_s, 1),
        "check": {"winrate": round(check.winrate, 3), "best_move": check.best_move},
        "switched_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def switch_to(p: Paths, new: dict) -> None:
    """Make `new` current; the old current becomes previous; delete everything older."""
    old = read_json(p.current)
    if old and (old["build"], old["network"]) != (new["build"], new["network"]):
        write_json(p.previous, old)
    write_json(p.current, new)
    log.info("switched: current is %s with %s", new["build"], new["network"])
    prune(p)


def prune(p: Paths) -> None:
    keep_builds, keep_nets = set(), set()
    for ptr in (read_json(p.current), read_json(p.previous)):
        if ptr:
            keep_builds.add(ptr["build"])
            keep_nets.add(f"{ptr['network']}.bin.gz")
    for d in p.engine.iterdir() if p.engine.exists() else []:
        if d.is_dir() and (d / BUILD_MARK).exists() and d.name not in keep_builds:
            _remove(d)
    for f in p.networks.glob("*.bin.gz") if p.networks.exists() else []:
        if f.name not in keep_nets:
            _remove(f)


def _remove(path: Path) -> None:
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        log.info("deleted %s", path.name)
    except OSError as e:  # e.g. KaTrain still has the engine open; try again next run
        log.warning("could not delete %s yet: %s", path.name, e)


# ---------------------------------------------------------------- downloads


def install_build(p: Paths, http, build: Build) -> Path:
    dest = p.engine / build.name
    if (dest / BUILD_MARK).exists():
        return dest
    p.engine.mkdir(parents=True, exist_ok=True)
    zpath = p.engine / f"{build.name}.zip"
    staging = p.engine / f".staging-{build.name}"
    log.info("downloading build %s", build.name)
    sources.fetch_checked(http, build.url, zpath, build.size, build.sha256)
    shutil.rmtree(staging, ignore_errors=True)
    try:
        with zipfile.ZipFile(zpath) as z:
            for info in z.infolist():
                target = (staging / info.filename).resolve()
                if not target.is_relative_to(staging.resolve()):
                    raise UpdateError(f"unsafe path in {zpath.name}: {info.filename}")
            z.extractall(staging)
        inner = [c for c in staging.iterdir()]
        if len(inner) == 1 and inner[0].is_dir():  # zip with one top folder
            src = inner[0]
        else:
            src = staging
        katago.engine_command(src)  # raises if there is no engine inside
        (src / BUILD_MARK).write_text(json.dumps(asdict(build)) + "\n", encoding="utf-8")
        shutil.rmtree(dest, ignore_errors=True)
        src.replace(dest)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        zpath.unlink(missing_ok=True)
    return dest


def install_network(p: Paths, http, net: Network) -> Path:
    dest = p.networks / f"{net.name}.bin.gz"
    if dest.exists():
        return dest
    p.networks.mkdir(parents=True, exist_ok=True)
    log.info("downloading network %s (%s MB)", net.name, (net.bytes or 0) // 1_000_000)
    sources.fetch_checked(http, net.url, dest, net.bytes, net.sha256)
    return dest


# ---------------------------------------------------------------- testing a candidate


def try_pair(p: Paths, http, build: Build, net: Network):
    """Download, benchmark and check one build with one network. Raises on any failure."""
    bdir = install_build(p, http, build)
    model = install_network(p, http, net)
    overrides = BACKENDS[build.backend]["overrides"]
    t0 = time.monotonic()
    bench = katago.benchmark(bdir, model, overrides)
    log.info(
        "benchmark %s + %s: %s visits/s at %s threads (%.0f s)",
        build.name, net.name, round(bench.visits_per_s, 1), bench.best_threads,
        time.monotonic() - t0,
    )  # fmt: skip
    check = katago.check_analysis(bdir, model, overrides)
    log.info("analysis check passed: win chance %.3f, best move %s", check.winrate, check.best_move)
    return bench, check


def _skipped(p: Paths) -> set[tuple[str, str]]:
    return {tuple(x) for x in read_json(p.skip) or []}


def choose(results: list[dict]) -> dict | None:
    """Pick from passing results: the strongest network that reaches MIN_VISITS_PER_S on its
    fastest build; if none reaches it, the fastest pair."""
    ok = [r for r in results if r.get("passed")]
    if not ok:
        return None
    fast = [r for r in ok if r["visits_per_s"] >= MIN_VISITS_PER_S]
    if fast:
        return max(fast, key=lambda r: (r["network_strength"], r["visits_per_s"]))
    return max(ok, key=lambda r: r["visits_per_s"])


def select(p: Paths, http) -> dict:
    """First install or --reselect: benchmark every candidate build with every network size
    worth trying, choose per D6 and switch to the choice."""
    builds = sources.latest_builds(http.get_json(sources.RELEASES_URL))
    if not builds:
        raise UpdateError("no Windows build for a supported backend in the latest releases")
    best = sources.best_networks(sources.all_networks(http))
    nets = sources.sizes_worth_trying(best)
    if not nets:
        raise UpdateError("no rated network found at katagotraining.org")
    log.info(
        "candidates: builds %s; networks %s",
        ", ".join(b.name for b in builds.values()), ", ".join(n.name for n in nets),
    )  # fmt: skip
    skipped = _skipped(p)
    results, pointers = [], {}
    for net in nets:
        for build in builds.values():
            row = {
                "build": build.name,
                "backend": build.backend,
                "network": net.name,
                "network_size": net.size,
                "network_strength": round(net.strength, 2),
                "network_elo": round(net.elo),
                "network_mb": round((net.bytes or 0) / 1e6),
            }
            if (build.name, net.name) in skipped:
                row.update(passed=False, error="rolled back from earlier; skipped")
                results.append(row)
                continue
            try:
                bench, check = try_pair(p, http, build, net)
            except (katago.EngineError, sources.SourceError, UpdateError, OSError) as e:
                log.warning("candidate %s + %s failed: %s", build.name, net.name, e)
                row.update(passed=False, error=str(e)[:300])
            else:
                row.update(
                    passed=True,
                    visits_per_s=round(bench.visits_per_s, 1),
                    threads=bench.best_threads,
                    by_threads={str(k): round(v, 1) for k, v in bench.by_threads.items()},
                    winrate=round(check.winrate, 3),
                    best_move=check.best_move,
                )
                pointers[(build.name, net.name)] = pointer(p, build, net, bench, check)
            results.append(row)
    chosen = choose(results)
    if chosen is None:
        raise UpdateError("no candidate passed the benchmark and analysis check")
    choice = {
        "chosen": {k: chosen[k] for k in ("build", "backend", "network", "network_size")},
        "rule": (
            f"fastest build by benchmark; strongest network reaching {MIN_VISITS_PER_S} "
            "visits/s on it, else the fastest pair"
        ),
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "benchmark": {
            "threads_tried": katago.BENCH_THREADS,
            "visits": katago.BENCH_VISITS,
            "positions": katago.BENCH_POSITIONS,
        },
        "results": results,
    }
    write_json(p.choice, choice)
    switch_to(p, pointers[(chosen["build"], chosen["network"])])
    choice["disk_mb"] = round(disk_bytes(p.engine) / 1e6)
    write_json(p.choice, choice)
    write_report(p, choice)
    return choice


def check_for_update(p: Paths, http) -> str:
    """Weekly run: fetch only a newer release or network for the chosen backend and size."""
    cur = read_json(p.current)
    builds = sources.latest_builds(http.get_json(sources.RELEASES_URL))
    best = sources.best_networks(sources.all_networks(http))
    build = builds.get(cur["backend"])
    net = best.get(cur["network_size"])
    new_build = build is not None and sources.version_tuple(build.release) > sources.version_tuple(
        cur["release"]
    )
    new_net = (
        net is not None
        and net.name != cur["network"]
        and net.strength > cur.get("network_strength", float("-inf"))
        and net.created > cur.get("network_created", "")
    )
    if not new_build and not new_net:
        log.info("up to date: %s with %s", cur["build"], cur["network"])
        return "up to date"
    if not new_build:
        build = Build(cur["release"], cur["backend"], "", None, None)
    if not new_net:
        net = Network(
            cur["network"], cur["network_size"], "", None, None,
            cur.get("network_strength", 0.0), cur.get("network_created", ""),
        )  # fmt: skip
    if (build.name, net.name) in _skipped(p):
        log.info("newer %s with %s was rolled back from before; not switching", build.name,
                 net.name)  # fmt: skip
        return "skipped"
    log.info("newer version found: %s with %s", build.name, net.name)
    bench, check = try_pair(p, http, build, net)  # on failure run() prunes the download
    switch_to(p, pointer(p, build, net, bench, check))
    return "switched"


def rollback(p: Paths) -> None:
    cur, prev = read_json(p.current), read_json(p.previous)
    if not prev:
        raise UpdateError("no previous version to roll back to")
    skip = read_json(p.skip) or []
    if cur and [cur["build"], cur["network"]] not in skip:
        skip.append([cur["build"], cur["network"]])
        write_json(p.skip, skip)
    write_json(p.current, prev)
    if cur:
        write_json(p.previous, cur)
    log.info("rolled back: current is %s with %s", prev["build"], prev["network"])


def disk_bytes(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


# ---------------------------------------------------------------- report


def write_report(p: Paths, choice: dict) -> None:
    c = choice["chosen"]
    lines = [
        "# Engine benchmark on this PC",
        "",
        (
            "Written by `tools\\update.ps1` (first install or `-Reselect`). NVIDIA RTX 4060 Ti, "
            "16 GB; the graphics card may have been shared with a queue job while measuring."
        ),
        "",
        (
            f"Measured {choice['measured_at']}: KataGo `benchmark`, {katago.BENCH_POSITIONS} "
            f"positions at {katago.BENCH_VISITS} visits, threads {katago.BENCH_THREADS}; best "
            "thread count shown. Strength is the network's rating at katagotraining.org "
            "(lower confidence bound, Elo)."
        ),
        "",
        "| Build | Network | Size MB | Elo | Visits/s | Threads | Check |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in choice["results"]:
        if r.get("passed"):
            speed, threads = f"{r['visits_per_s']:.0f}", str(r["threads"])
            check = f"win {r['winrate']:.2f}, best {r['best_move']}"
        else:
            speed, threads, check = "-", "-", "failed: " + r["error"].split("\n")[0][:80]
        lines.append(
            f"| {r['build']} | {r['network']} | {r['network_mb']} | {r['network_elo']} | "
            f"{speed} | {threads} | {check} |"
        )
    lines += [
        "",
        f"**Chosen:** {c['build']} with {c['network']}. Rule: {choice['rule']}.",
        f"Disk used by `engine/` after the choice: {choice.get('disk_mb', '?')} MB.",
        "",
    ]
    p.report.parent.mkdir(parents=True, exist_ok=True)
    p.report.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------- entry point


def _setup_logging(p: Paths) -> None:
    p.log.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = logging.FileHandler(p.log, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    log.handlers[:] = [fh, sh]
    log.setLevel(logging.INFO)
    log.propagate = False


def report_failure(p: Paths, why: str) -> None:
    """Leave a note in logs/update-failed.txt and, when the workspace's orchestrator keeps an
    events folder for this user (~/.orchestrator/events), raise an event there too."""
    stamp = datetime.now()
    line = f"{stamp.isoformat(timespec='seconds')} go-study update failed: {why}"
    try:
        with open(p.log.with_name("update-failed.txt"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError as e:
        log.warning("could not write update-failed.txt: %s", e)
    events = Path(os.environ.get("ORCHESTRATOR_EVENTS", Path.home() / ".orchestrator" / "events"))
    if events.is_dir():
        try:
            (events / f"{stamp:%Y%m%d-%H%M%S}-go-study-update.evt").write_text(
                f"go-study: the weekly update failed and the working version was kept: {why[:300]}\n",
                encoding="utf-8",
            )
        except OSError as e:
            log.warning("could not raise the event: %s", e)


def _take_lock(p: Paths) -> bool:
    p.engine.mkdir(parents=True, exist_ok=True)
    try:
        if time.time() - p.lock.stat().st_mtime > LOCK_STALE_S:
            p.lock.unlink()
    except FileNotFoundError:
        pass
    try:
        fd = os.open(p.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return True


def _point_katrain(p: Paths) -> None:
    """Point KaTrain's engine command at the new engine/current at once, not only when KaTrain is
    next started through tools/katrain.ps1."""
    try:
        katrain.apply_settings(p.root)
    except Exception as e:  # noqa: BLE001 - the engine switch itself has succeeded
        log.warning("KaTrain settings not updated: %s: %s", type(e).__name__, e)


def run(root: Path, http=None, mode: str = "auto") -> int:
    """Returns 0 when all is well (switched or up to date), 1 when something failed and
    nothing changed, 2 when another update is running."""
    p = Paths(root)
    _setup_logging(p)
    http = http or sources.Http()
    if not _take_lock(p):
        log.error("another update is running (%s); nothing done", p.rel(p.lock))
        return 2
    try:
        if mode == "rollback":
            rollback(p)
            _point_katrain(p)
            return 0
        if mode == "reselect" or read_json(p.current) is None:
            log.info("choosing build and network by benchmark")
            choice = select(p, http)
            log.info("chosen: %s with %s", choice["chosen"]["build"], choice["chosen"]["network"])
            _point_katrain(p)
            return 0
        log.info("checking for a newer release or network")
        errors = []
        try:
            check_for_update(p, http)
        except Exception as e:  # noqa: BLE001 - KaTrain is still checked below
            log.error("engine update failed, nothing changed: %s: %s", type(e).__name__, e)
            errors.append(f"engine: {e}")
            try:
                prune(p)  # drop failed downloads; current and previous are kept
            except OSError as pe:
                log.warning("clean-up after failure: %s", pe)
        try:
            katrain.apply_settings(p.root)
            katrain.upgrade(p.root, http)
        except Exception as e:  # noqa: BLE001
            log.error("KaTrain update failed, working version kept: %s: %s", type(e).__name__, e)
            errors.append(f"KaTrain: {e}")
        if errors:
            report_failure(p, "; ".join(errors))
            return 1
        return 0
    except Exception as e:  # noqa: BLE001 - any failure must leave current as it was
        log.error("update failed, nothing changed: %s: %s", type(e).__name__, e)
        report_failure(p, f"{type(e).__name__}: {e}")
        try:
            prune(p)  # drop failed downloads; current and previous are kept
        except OSError as pe:
            log.warning("clean-up after failure: %s", pe)
        return 1
    finally:
        p.lock.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gostudy.update", description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--rollback", action="store_true", help="switch back to the previous version")
    g.add_argument("--reselect", action="store_true", help="benchmark all candidates again")
    ap.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    mode = "rollback" if a.rollback else "reselect" if a.reselect else "auto"
    return run(a.root, mode=mode)


if __name__ == "__main__":
    sys.exit(main())
