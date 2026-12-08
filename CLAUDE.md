# go-study – notes for Claude

A personal Go (圍棋) study tool for one user on one Windows PC with an NVIDIA graphics card:
KaTrain set up on a KataGo engine that keeps itself up to date, and a phone page that reviews the
user's own game records with the PC as the engine.

Read these before substantial changes:

- `docs/decisions.md` – what was decided and why (don't re-litigate without a reason)
- `docs/open-items.md` – pending work and questions waiting on the user
- `docs/plans/` – the latest plan
- `docs/architecture.md` – modules, data flow, where things live (once it exists)
- `docs/known-issues.md` – limits and traps found so far (once it exists)
- `README.md` – user-facing setup and commands

## Environment
- Install: conda env `go-study` (Python 3.12); `pip install -e .[dev]` (Task 1 creates it)
- Run: `tools\update.ps1` (updater), `tools\serve.ps1` (phone page), `tools\katrain.ps1` (KaTrain)
- Tests: `python -m pytest -q`
- Lint: `ruff check .`; format: `ruff format .` (CI fails on `ruff format --check .`)
- **Before every push run `tools\check.ps1`**: it runs CI's steps in CI's order (lint, format check, tests) and must say `check PASSED`. After the push, read the CI run until it is green.

## Project rules
- **This repository is public.** Never commit: game records (`games/`), anything in `local/` or
  `local.json`, access tokens, private links or addresses (Tailscale names, LAN addresses, phone
  names), the Windows user name or absolute paths that contain it, opponents' names. Write paths
  relative to the repo or with `%USERPROFILE%`. `tests/test_no_personal.py` (Task 1) scans tracked
  files for these and must pass before every push.
- Downloads come only from the three sources in D6, over HTTPS, and nothing else is ever
  downloaded or run by the updater.
- Engines and networks live in `engine/` (git-ignored); never commit a binary.
- The graphics card is shared with the PC job queue's gpu lane: analysis must work, slower, while
  a queue job runs; never stop or pause a queue job.

## Conventions
- Python package `gostudy` in `src/`; PowerShell entry points in `tools/` are thin wrappers.
- Plain HTML/CSS/JS for the phone page (no build step), phone width first.
