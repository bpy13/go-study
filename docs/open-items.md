# Open items

As of 2026-12-08. Tick off, or move to `decisions.md` when settled. A bug that will be fixed goes
here; a limit or trap we live with goes in `known-issues.md`. Each item in one place only.

## Blockers

## Waiting on the user
- Copy the game records (SGF files) from the Mac into `games/` (any time; the tools work with an
  empty folder).
- For use away from home: install Tailscale on the PC and the phone and sign in (steps come with
  Task 6).

## Pending work
- See `docs/plans/2026-12-08-katrain-and-phone-review.md`.
- Review speed beside a gpu queue job: measure it when a real gpu job next runs beside the server
  and add the column to `docs/study-results/review-speed.md` (Task 4 measured the card alone).
- `tools\update.ps1 -Rollback` blocks only the build-and-network pair rolled back from: a new
  network next week with the same bad build is tried again, and only the benchmark and test
  position stand in its way. Record the bad build and the bad network separately in `skip.json`
  (end-of-run review, 2026-12-08).

## Later
- Play a full game against KataGo on the phone page.
- Interface language choice (English now).
