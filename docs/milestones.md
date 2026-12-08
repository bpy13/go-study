# Milestones

Approved by the owner, 2026-12-08 ("then still proceed to build the repo that includes the PC engine
phone screen/app feature"). Workers build only toward the current milestone.
Plan: `docs/plans/2026-12-08-katrain-and-phone-review.md`.

## Current: 1. KaTrain on a self-updating KataGo
Done when:
- One command installs or refreshes the engine: the newest KataGo release and network from the
  sources in D6, chosen by benchmark, under `engine/current`, with the previous one kept.
- KaTrain starts from one command or shortcut, uses that engine, and opens `games/` by default.
- A weekly scheduled check applies a new KaTrain, engine or network by itself only when its test
  passes, and a planted failure leaves the working version in place and raises an event.
- The public repository holds no personal detail (`tests/test_no_personal.py` passes).

## 2. Phone review page
Done when:
- One command starts the page; a phone on the home network, after entering the token once, lists
  the records in `games/`, steps through a game and shows what D3 lists.
- A whole-game review of a 250-move game finishes within a time measured and written in the
  README, and still works while a gpu queue job runs.
- The README gives the owner's own steps for use away from home.
