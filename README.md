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
