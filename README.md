# go-study

A personal Go (圍棋) study setup for one Windows PC with an NVIDIA graphics card:

- [KaTrain](https://github.com/sanderland/katrain) running on a [KataGo](https://github.com/lightvector/KataGo)
  engine that checks for new releases and networks every week and updates itself when the new
  one passes a test;
- a phone page that reviews your own game records, with the PC doing the analysis.

Status: being built. Commands and setup steps are added here as each part lands.

## The engine: install, update, roll back

Needs the conda env `go-study` (Python 3.12, `pip install -e .[dev]`) and the NVIDIA driver.

```powershell
tools\update.ps1             # first time: downloads KataGo and networks, benchmarks them, picks one
tools\update.ps1             # later: fetches only a newer release or network, tests it, switches
tools\update.ps1 -Rollback   # back to the previous version (and never switch to that one again)
tools\update.ps1 -Reselect   # benchmark all candidates again and choose afresh
```

Downloads come only from KataGo's GitHub releases and katagotraining.org, over HTTPS, with size
and checksum checks. A new version must pass KataGo's benchmark and a short analysis of a fixed
position before `engine\current` (a small JSON file naming the build and network) switches; the
previous version is kept, older ones are deleted, and a failure changes nothing. Everything is
logged to `logs\update.log`; the measured numbers are in `engine\choice.json` and
`docs/study-results/engine-benchmark.md`.

Game records, local settings and downloaded engines are never part of this repository.

## KaTrain

```powershell
pip install -e .[dev]        # installs KaTrain (the `katrain` package) into the go-study env
tools\katrain.ps1            # start KaTrain on the engine in engine\current
tools\katrain.ps1 -Shortcut  # add "KaTrain (go-study)" to the Start menu (a window-less launcher)
```

Each start writes KaTrain's own settings (`%USERPROFILE%\.katrain\config.json`) from
`engine\current`: the engine command, network and analysis config, and `games\` as the folder
that File > Open starts in. Put the game records you copy from the Mac into `games\` (it is
git-ignored and never committed).

### Weekly update

`tools\schedule.ps1` registers the Task Scheduler entry `go-study-update` (Sundays 04:00, your
account, no window; it runs `tools\update.ps1`). That run checks KataGo, the network and the
`katrain` package on PyPI. A new engine or network switches only after its benchmark and
analysis check pass; a new KaTrain is installed, started once as a smoke test (opened and closed
for 20 seconds) and rolled back to the old version if it does not stay up. On any failure the
working version stays, `logs\update-failed.txt` gets a line, and (if `%USERPROFILE%\.orchestrator\events`
exists) an event file is written there.

```powershell
tools\schedule.ps1 -Run      # run the scheduled task now
tools\schedule.ps1 -Remove   # turn the weekly run off
tools\update.ps1 -Rollback   # engine/network back to the previous version
```

To go back to an older KaTrain by hand: `pip install katrain==<version>`, then `tools\katrain.ps1`.

## Personal-detail scan

`tests/test_no_personal.py` fails on personal details in tracked files. To also catch the owner's first
name, put it in the untracked `local.json` (`{"owner_first_name": "..."}`) or set the environment
variable `GOSTUDY_OWNER_NAME`. A clone without either skips that one rule and the test output says so
(run `pytest -s`); the other checks still run.

## Review server (for the phone page)

```powershell
tools\serve.ps1          # start it in the background (no window), port 8030 on all interfaces
tools\serve.ps1 -Status  # does it run?
tools\serve.ps1 -Stop    # stop it (and its engine)
```

- On first start it writes `local.json` (never committed) with an access token. Every request
  needs it, as `Authorization: Bearer <token>`; the phone page asks for it once.
- It lists the records in `games/` (sub-folders too; nothing outside `games/` is read) and says
  why a file it cannot read was skipped. Board sizes up to 19, handicap, komi and rules come
  from the record.
- A whole-game review takes about a minute for 250 moves at the default 160 visits per position
  (`visits` in `local.json`; numbers in `docs/study-results/review-speed.md`). It is kept under
  `cache/review/`, so a game is analysed once per engine version and visits setting.
- The engine runs below normal priority and shares the graphics card with queue jobs (slower,
  never stopping them). After a weekly engine update the server switches to the new engine by
  itself; if the engine crashes it starts it again.
- Log: `logs\server.log` (players by initials only).
