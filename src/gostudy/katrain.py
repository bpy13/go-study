"""KaTrain on the engine chosen by the updater (decision D6).

    python -m gostudy.katrain            write KaTrain's settings from engine/current, then start it
    python -m gostudy.katrain --apply    only write the settings
    python -m gostudy.katrain --smoke    write the settings, start KaTrain, check it stays up, close it

KaTrain keeps its own settings in `~/.katrain/config.json` (outside this repository). We set
the engine to a custom command that names the build, network and analysis config under
`engine/current` (a custom command, not KaTrain's own engine fields, so the build's own
`homeDataDir` and its OpenCL tuning are reused), and the default folder for opening records to
`games/`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from gostudy import katago

ROOT = Path(__file__).resolve().parents[2]
SMOKE_SECONDS = 20
log = logging.getLogger("gostudy.update")


class KaTrainError(Exception):
    pass


def user_config_path(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".katrain" / "config.json"


def package_config_path() -> Path:
    import importlib.util

    spec = importlib.util.find_spec("katrain")
    if spec is None or not spec.submodule_search_locations:
        raise KaTrainError("katrain is not installed in this environment")
    return Path(next(iter(spec.submodule_search_locations))) / "config.json"


def engine_args(root: Path, ptr: dict) -> list[str]:
    cmd = katago.engine_command((root / ptr["katago"]).parent)
    args = cmd + [
        "analysis",
        "-model", str((root / ptr["model"]).resolve()),
        "-config", str((root / ptr["analysis_config"]).resolve()),
    ]  # fmt: skip
    if ptr.get("overrides"):
        args += ["-override-config", ptr["overrides"]]
    return args


def apply_settings(root: Path, home: Path | None = None, base: dict | None = None) -> Path:
    """Write the engine and default load folder into KaTrain's user config."""
    cur = root / "engine" / "current"
    if not cur.exists():
        raise KaTrainError("no engine yet: run tools/update.ps1 first")
    ptr = json.loads(cur.read_text(encoding="utf-8"))
    path = user_config_path(home)
    if path.exists():
        cfg = json.loads(path.read_text(encoding="utf-8"))
    else:
        cfg = base if base is not None else json.loads(package_config_path().read_text("utf-8"))
    games = root / "games"
    games.mkdir(exist_ok=True)
    engine = cfg.setdefault("engine", {})
    engine["backend"] = "custom"
    engine["altcommand"] = subprocess.list2cmdline(engine_args(root, ptr))
    engine["katago"] = str((root / ptr["katago"]).resolve())
    engine["model"] = str((root / ptr["model"]).resolve())
    engine["config"] = str((root / ptr["analysis_config"]).resolve())
    cfg.setdefault("general", {})["sgf_load"] = str(games.resolve())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(cfg, indent=4) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def installed_version() -> str | None:
    from importlib import metadata

    try:
        return metadata.version("katrain")
    except metadata.PackageNotFoundError:
        return None


def smoke_test(python: str | None = None, seconds: float = SMOKE_SECONDS, cmd=None) -> None:
    """Start KaTrain; it passes if still running after `seconds`. Then close it."""
    cmd = cmd or [python or sys.executable, "-m", "katrain"]
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=flags,
    )
    try:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out = (proc.stdout.read() or b"").decode("utf-8", "replace")
                tail = " | ".join(out.strip().splitlines()[-3:])
                raise KaTrainError(f"KaTrain exited with code {proc.returncode}: {tail[:400]}")
            time.sleep(0.5)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if proc.stdout:
            proc.stdout.close()


def launch(root: Path) -> int:
    apply_settings(root)
    return subprocess.call([sys.executable, "-m", "katrain"], cwd=root)


def _pip(*args: str) -> None:
    r = subprocess.run(
        [sys.executable, "-m", "pip", *args, "--disable-pip-version-check"],
        check=False, capture_output=True, text=True,
    )  # fmt: skip
    if r.returncode != 0:
        raise KaTrainError(f"pip {' '.join(args[:2])} failed: {(r.stdout + r.stderr)[-300:]}")


def newest_on_pypi(http) -> str:
    return http.get_json("https://pypi.org/pypi/katrain/json")["info"]["version"]


def _vt(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split(".") if x.isdigit())


def upgrade(root: Path, http, install=_pip, smoke=smoke_test) -> str:
    """Upgrade the katrain package when PyPI has a newer release; fall back to the old one
    if the new one no longer starts. Returns 'up to date', 'upgraded' or raises KaTrainError."""
    have = installed_version()
    if have is None:
        raise KaTrainError("katrain is not installed (pip install katrain)")
    newest = newest_on_pypi(http)
    if _vt(newest) <= _vt(have):
        log.info("KaTrain %s is up to date", have)
        return "up to date"
    log.info("newer KaTrain %s found (have %s)", newest, have)
    install("install", f"katrain=={newest}")
    try:
        apply_settings(root)
        smoke()
    except Exception as e:
        log.warning("KaTrain %s does not start (%s); going back to %s", newest, e, have)
        install("install", f"katrain=={have}")
        apply_settings(root)
        raise KaTrainError(f"KaTrain {newest} failed its start-up test: {e}") from e
    log.info("KaTrain upgraded to %s", newest)
    return "upgraded"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gostudy.katrain")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--apply", action="store_true", help="only write the settings")
    g.add_argument("--smoke", action="store_true", help="start KaTrain, check it stays up, close")
    ap.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        if a.apply:
            print(apply_settings(a.root))
        elif a.smoke:
            apply_settings(a.root)
            smoke_test()
            print("KaTrain started and stayed up")
        else:
            return launch(a.root)
    except KaTrainError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main())
