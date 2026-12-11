# Plan: KaTrain on a self-updating KataGo, and a phone review page

Approved by the owner, 2026-12-08 ("then still proceed to build the repo that includes the PC engine
phone screen/app feature").

## Goal
The owner reviews his own Go games: on the PC in KaTrain, on his phone through a page served by the
PC. The KataGo engine, its network and KaTrain keep themselves up to date.

## Approach
A small Python package `gostudy` (conda env `go-study`) with thin PowerShell entry points in
`tools/`. Milestone 1: an updater that fetches the newest KataGo release and network, tests them
and switches `engine/current`; KaTrain pointed at that engine; a weekly scheduled run.
Milestone 2: a FastAPI server that drives KataGo's analysis engine (its JSON protocol over
stdin/stdout) and a plain HTML/CSS/JS board page for the phone.

## Constraints (from `docs/decisions.md`; read it whole first)
- D1, D2, D3: personal study tool; KaTrain on the desktop; the phone page reviews his own games.
- D4, D5: this one Windows PC; port 8030 on the home network; access token in `local.json`.
- D6: downloads only from `github.com/lightvector/KataGo`, `github.com/sanderland/katrain`
  (PyPI `katrain`) and `katagotraining.org`, over HTTPS; test before switching; keep the previous
  version; a failure changes nothing.
- D7: game records live in `games/`, git-ignored, read-only to the tools.
- D8: the repository is public: nothing personal in any commit (rules in `CLAUDE.md`).
- The graphics card is shared with the PC job queue; never stop a queue job. CPUs 0-3 stay free.
- Nothing is installed system-wide except through conda/pip into the `go-study` env; if a build
  needs a system-wide library (CUDA, cuDNN, TensorRT), do not install it: use the build that
  runs with the NVIDIA driver alone and say what the faster build would need.

## Milestone 1: KaTrain on a self-updating KataGo

- [x] **Task 1: project skeleton, environment and the personal-detail scan** (sonnet) (slot 1 only) <!-- task id=1 slot=1 model=sonnet -->
  - What: conda env `go-study` (Python 3.12) through the python-env skill; `pyproject.toml`
    (package `gostudy` in `src/`, dev extras pytest and ruff); `tests/test_no_personal.py`, which
    scans every git-tracked file and fails on: the Windows user name or a `Users\<name>` path, an
    email address, a `ts.net` name or other private link, a LAN address (10.x, 192.168.x,
    172.16-31.x), a token-like string of 24+ hex or base64 characters outside test fixtures, and
    any `.sgf` file. Give it a small allow-list file for false alarms, each with its reason. A
    GitHub Actions workflow runs pytest and ruff on every push.
  - Done when: `python -m pytest -q` and `ruff check .` pass locally and in CI, and a planted
    address in a scratch file makes the scan fail (show it, then remove it).

- [x] **Task 1b: the personal-detail scan fails on GitHub because the build machine's user is called "runner"** (sonnet) <!-- task id=1b model=sonnet -->
  - Why: every CI run since Task 1 fails (`tests/test_no_personal.py`: "docs/known-issues.md:3: Windows user name: runner"). The scan reads the current machine's user name and searches for it as a word; on GitHub Actions that name is the common word "runner". The owner, 2026-12-08: "Also CI for go-study is failing".
  - What: make the user-name check mean what it should: the name of the PC user must not appear. Keep the check for any `Users\<name>` or `/Users/<name>` or `/home/<name>` path whatever the name. Search for the current user's name as a bare word only when it is not a generic account name (`runner`, `root`, `user`, `admin`, `administrator`, `ubuntu`, `codespace`, `vscode`) and has at least 4 letters; say so in the scan's docstring. Add tests: a planted `Users\<name>` path fails under any user name; the word "runner" in a document passes when the user is `runner`; a planted bare real-looking user name fails. Do not weaken any other rule and do not reword documents to dodge the scan.
  - Done when: pytest and ruff pass locally and the CI run on the pushed commit is green (wait for it and say its run id).

- [x] **Task 2: the updater: fetch, test and switch the engine and network** (opus) (slot 1 only) needs: Task 1 <!-- task id=2 slot=1 needs=1 model=opus -->
  - What: `gostudy.update` and `tools\update.ps1`. Read the latest KataGo release from the GitHub
    API and pick the Windows builds; read the networks list at katagotraining.org and pick the
    newest strongest network of each size worth trying (say which sizes and why). Download into
    `engine/<version>/` with size and checksum checks where the source gives one. First install:
    benchmark the candidate builds and networks on this PC (KataGo's `benchmark` command) and
    choose per D6; write the choice and the measured numbers to `engine/choice.json` and to
    `docs/study-results/engine-benchmark.md` (no personal detail). Later runs: only a newer
    release or network is fetched; it must pass the benchmark and a short analysis of a fixed
    position (a sane win chance and a legal best move) before `engine/current` (a small pointer
    file, not a link) switches; keep exactly one previous version; `tools\update.ps1 -Rollback`
    switches back. Everything is logged to `logs/update.log`. Tests use a fake release server
    and a fake engine: newer passes and switches; newer fails and nothing changes; network
    error changes nothing; rollback works.
  - Done when: a real first install leaves a working engine under `engine/current`, the tests
    pass, and the Result says which build and network were chosen, the benchmark numbers, how
    much disk it uses and what a faster build would need.
  - Result (2026-12-08): chosen KataGo v1.18.1 OpenCL with kata1-tf3-b10c512-s3203M-d5937M,
    441 visits/s at 24 threads (b28c512nbt 531, tf3-b11c768 211; DirectML 53-114). Sizes tried:
    those within 4 log-gamma of the strongest and under 400 MB (tf3-b11c768, tf3-b10c512,
    b28c512nbt); rule: strongest network reaching 400 visits/s. `engine/` uses 110 MB. A faster
    build (CUDA or TensorRT) needs CUDA and cuDNN 9 (or TensorRT 10) installed system-wide: the
    CUDA build exits 0xC0000135 here. Numbers: `docs/study-results/engine-benchmark.md`.

- [x] **Task 3: KaTrain installed on that engine, weekly update task** (sonnet) (slot 1 only) (checkpoint) needs: Task 2 <!-- task id=3 slot=1 needs=2 model=sonnet -->
  - What: install KaTrain into the env (`pip install katrain`); `tools\katrain.ps1` writes
    KaTrain's own settings so its engine path, network path and default load folder (`games/`)
    come from `engine/current`, then starts it; a Start-menu or desktop shortcut for it. The
    updater also upgrades the `katrain` package when PyPI has a newer release, re-applies the
    settings, and falls back to the previous version if KaTrain no longer starts (a start-up
    smoke test that opens and closes it). Register the weekly run (Sunday 04:00) with Task
    Scheduler for the current user, hidden window, per the framework's rule for scheduled runs;
    on failure it writes an orchestrator event (see how other projects in this workspace raise
    one; if this repo cannot depend on that, write `logs/update-failed.txt` and say so). README:
    how to start KaTrain, where to put the records from the Mac, how updates work, how to roll
    back and how to turn the weekly run off.
  - Done when: KaTrain opens from the shortcut with the chosen engine analysing a position
    (screenshot in the board file, no personal detail in it), a dry run of the scheduled task
    succeeds, and a planted failing release leaves the working version in place. Checkpoint:
    the owner opens one of his own games in KaTrain.

## Milestone 2: Phone review page

- [x] **Task 3b: no personal detail anywhere in this public repo, the owner's first name included** (sonnet) <!-- task id=3b model=sonnet -->
  - Why: the owner, 2026-12-08: "there should never be any personal info from public repo". The docs still call the owner by his first name (decisions, plan, CLAUDE.md, README, board), which the scan does not catch.
  - What: replace the first name everywhere in the working tree with "the owner" (quotes stay as quotes, attributed to "the owner"); add a scan rule that fails on that first name as a whole word, reading the name from an untracked local file (`local.json`, already ignored) or an environment variable so the name itself is never written into the repo or the test, and say in the README how a clone without that file behaves (rule skipped, said in the test output). Check commit messages and author fields in the history for the name or any other personal detail and LIST what you find in the Result; do not rewrite history (that needs the owner's word). Check the GitHub repo description and topics too.
  - Done when: a search of the working tree for the first name finds nothing, pytest and ruff pass, CI is green, and the Result lists any history findings.

- [x] **Task 3c: rewrite the history so no commit holds the owner's first name** (opus) (slot 1 only) <!-- task id=3c slot=1 model=opus -->
  - Why: Task 3b cleaned the files but "the name is in the content of 4 old commits". The owner, 2026-12-08, asked "Rewrite go-study's history to remove your first name from the 4 old commits?": "Yes, rewrite". His rule: "there should never be any personal info from public repo".
  - What: this runs alone in the project folder (slot 1) with no other go-study worker alive; if one is, end blocked and say so. Read the name from `local.json` / `GOSTUDY_OWNER_NAME`; never write it into a commit, a message, a log line you push or this plan. Make a backup first outside the repo and outside OneDrive (a `git bundle` of all refs in a new folder under the user profile; say its path in the Result so the orchestrator can ask the owner to delete it). Rewrite every commit on every branch so that file contents and commit messages replace the name as a whole word with "the owner" (`git filter-repo --replace-text` and `--replace-message`, or the equivalent; install `git-filter-repo` into the go-study env if missing). Keep authors, dates and the commit order. Check with `git log --all -S<name>` and `git grep <name> $(git rev-list --all)` that nothing remains, compare the final tree with the tree before (identical files), run pytest and ruff, then force-push `main` (`--force-with-lease`) and any other remote branch, and delete remote branches or tags that still point at old commits. Bring the orchestrator's checkout `repo\.worktrees\go-study-orch` and any worker worktree to the new `origin/main` (detached checkout; they hold no own work). Say in the Result that GitHub may keep the old commits reachable by their full hash for a while and that only GitHub support can purge them.
  - Done when: both searches find nothing on a fresh clone, CI on the new head is green, and the Result gives the old and new head hashes and the backup's path.
  - Result (2026-12-08): rewritten with git-filter-repo (16 commits, authors and dates kept, final tree identical: eb81496). Old head 055e28f, new head 4389056, force-pushed with lease; the remote had no other branch or tag. Both searches find nothing on a fresh clone; CI green on 4389056 (run 48041464286); pytest 57 passed, ruff clean. Backup: `%USERPROFILE%\go-study-history-backup-2026-12-08\go-study-all-refs.bundle` (the owner may delete it). GitHub may keep old commits reachable by full hash for a while; only GitHub support can purge them. Local main, the orch and slot-2 worktrees now sit on 4389056.

- [x] **Task 4: analysis server** (opus) (slot 1 only) needs: Task 2 <!-- task id=4 slot=1 needs=2 model=opus -->
  - What: `gostudy.server` (FastAPI) and `tools\serve.ps1` (start detached, `-Stop`). One
    long-lived KataGo analysis-engine process from `engine/current`; it restarts by itself after
    an engine update or a crash. Endpoints: list the records under `games/` (name, date, players
    as initials only in logs, result, size, move count; read with `sgfmill`, handling handicap,
    komi, rules and board sizes 9, 13 and 19, and skipping broken files with a reason); one
    game's moves; whole-game review (per move: win chance, score lead, points lost against the
    engine's best, the best few moves with their continuations) cached on disk under `cache/`
    by file hash, engine version and visits; analysis of one position after a move the user
    tries. Every request needs the token of D5 (constant-time compare; generated on first start);
    listen on port 8030 on all interfaces; no directory outside `games/` is ever read. Measure
    visits per move against time for a 250-move game, alone and while a gpu queue job runs, and
    set the default so a whole-game review takes about a minute alone; write the numbers to
    `docs/study-results/review-speed.md`. Tests use a fake engine and sample records made for
    the tests (never the owner's).
  - Done when: tests pass, a real record (or a public sample if `games/` is empty) is reviewed
    end to end through the API, and the speed table is written.
  - Result (2026-12-08): `gostudy.records`, `gostudy.engine`, `gostudy.review`, `gostudy.server`,
    `tools\serve.ps1`; 19 server tests on a fake engine. A 250-move self-play sample (games/ was
    empty) was reviewed end to end through the API in 51.8 s at the default 160 visits (16
    analysis threads x 2); cached answer 0.05 s; try-a-move 2-5 s. The column beside a gpu queue
    job was not measured: the queue held the load job (hk-games hold); Orchestrator's call, left
    in `docs/open-items.md`. Numbers: `docs/study-results/review-speed.md`.

- [x] **Task 5: the phone board page** (opus) (slot 1 only) needs: Task 4 <!-- task id=5 slot=1 needs=4 model=opus -->
  - What: plain HTML/CSS/JS served by the server, phone width first (read the ui-design skill):
    token entry once (kept on the phone), game list with search, a board that steps by tap,
    swipe and a slider, the win-chance and score graph (tap to jump), the biggest mistakes
    list (tap to jump), the engine's best moves drawn on the board with win chance and score,
    try-a-move with its verdict and a way back to the game, review progress while the first
    analysis runs. Can be added to the phone's home screen (manifest and icon). Check in a
    headless browser at phone size against the real server.
  - Done when: a full game can be reviewed at 390 x 844 with screenshots of each screen in the
    board file (sample record, no personal detail), and the page works with `games/` empty.
  - Result (2026-12-08): `src/gostudy/web/` served by `gostudy.server` at `/`; every screen checked in
    headless Chrome at 390 x 844 against the real server with a public self-play sample, screenshots
    in `docs/board/2026-12-08-5.md`; empty `games/` shows its own message. Also fixed: KataGo from
    the windowless server opened a console window (`CREATE_NO_WINDOW`, known issue).

- [x] **Task 6: run it as a service, away-from-home steps** (sonnet) (slot 1 only) (checkpoint) needs: Task 5 <!-- task id=6 slot=1 needs=5 model=sonnet -->
  - What: start the server at sign-in (Task Scheduler, current user, hidden) and register it
    with the workspace's service tool if this project is given an entry (ask the orchestrator in
    the Result; do not edit the framework). Windows Firewall: say exactly what rule the home
    network needs and let the owner add it (do not change firewall settings). README: how to open
    the page on home Wi-Fi, where the token is, and the owner's own steps to use it away from home
    with Tailscale (install on the PC and the phone, sign in, open the PC's Tailscale name with
    port 8030), written without any real name or address.
  - Done when: after a sign-out and sign-in the page answers on the PC, the README steps are
    complete, and the scan test passes. Checkpoint: the owner reviews a game on his phone.

- [x] **Task 6b: the review server as a workspace service, and game records added from the phone** (sonnet) <!-- task id=6b model=sonnet -->
  - Why: Task 6's worker asked whether the workspace service tool should know the server; yes (orchestrator, 2026-12-08), so it can be started, stopped and checked like the other projects' services. Also the games folder is empty until the owner copies records from the Mac, so the phone page has nothing to review; adding a record from the phone removes that step.
  - What: a `service.json` in the form the workspace tool `.claude/tools/svc.ps1` reads (see another project's file, for example hk-games), one service `server` on port 8030 run by `tools/serve.ps1`, no window. On the phone page, an "Add a game" control that takes an SGF file from the phone (or pasted SGF text), checks it parses, and saves it into the games folder (never committed; same token check as every request; size limit; file name made safe).
  - Done when: `svc.ps1 status -Project go-study -Service server` works, tests cover the upload (good file, bad file, no token), the scan test passes, pushed.
- [x] **Task 7: end-of-run review** (opus) needs: Task 3, Task 6 <!-- task id=7 needs=3,6 model=opus -->
  - Done when: the pre-release-reviewer agent has reviewed this plan's commit range at medium
    effort, with a second pass over every tracked file for personal detail (the repository is
    public); real findings are fixed or listed in `docs/open-items.md`, and the docs match the
    code (wrap-up skill).
- [x] **Task 6c: one start-up task for the review server, known to the health watch** (sonnet) (slot 1 only) <!-- task id=6c slot=1 model=sonnet -->
  - Why: Task 6 registered the sign-in task `go-study-serve` and Task 6b added `service.json` without installing its task (it would clash on port 8030). The workspace health watch now reports every round: "go-study server has no scheduled task named go-study-server, so it cannot be watched" (2026-12-08).
  - What: keep exactly one start-up task. Either make `service.json` name the existing task, if the service tool allows a task name, or install the service tool's task and remove `go-study-serve` (and point `tools/autostart.ps1` and the README at the one that stays). The server must still start at sign-in with no window, and the health watch must stop reporting it.
  - Done when: the health check (`.claude/orchestrator/health.ps1`, or the command the README of the service tool names) prints no go-study line, `svc.ps1 status -Project go-study -Service server` works, tests and the scan pass, pushed.

- [x] **Task 8: the phone page becomes one analysis page** (opus) (slot 1 only) (checkpoint) <!-- task id=8 slot=1 model=opus -->
  - Why: the owner opened the phone page (2026-12-08): "it doesn't look like anything that I'd like to use", then: "for phone katago I only want the analysis page basically, a switch to turn on/off solver, and can save the file as .sgf".
  - What: the page opens straight on one analysis board, like KaTrain's analysis screen: place stones by tap (both colours in turn), step back and forward, and the engine's best moves with win chance and score drawn on the board. One clear switch turns the engine ("solver") on and off; off means no engine calls and a plain board. A "Save .sgf" button downloads the current game (moves and any variation being shown) as a standard .sgf file to the phone; opening a .sgf from the phone or from `games/` stays possible but is secondary. Remove or hide the other screens (game list as the start page, mistakes list, progress screen) unless they sit behind one small menu. Read the ui-design skill; phone width first.
  - Done when: at 390 x 844 in a headless browser against the real server: a new game can be played out on the board, the switch stops and resumes the engine's marks, the saved .sgf reopens in KaTrain with the same moves; screenshots in the board file (no personal detail); tests and the scan pass; pushed.

- [x] **Task 9: phone page: saving that works, with a name the owner types; a shorter settings menu** (opus) (slot 1 only) (checkpoint) <!-- task id=9 slot=1 model=opus -->
  - What: the owner, 2026-12-09, after trying Task 8's page on his phone: "new Go page is fine, from the setting menu, please remove \"open a game\", \"save to the PC's game folder\" (I expect the one on the analysis page already does that, also I tried but it seems to have failed? with pop up saying \"File can't be downloaded securely\", can you check if saved? Also I expect the file name to let me type. Also remove Use a different access token". So: (1) remove the three settings-menu items "open a game", "save to the PC's game folder" and "Use a different access token"; (2) the analysis page's Save .sgf must work on his phone: Chrome on Android blocks a download from a page not served over https ("File can't be downloaded securely"), so find the cause on the real page and fix it (for example save the record into the PC's game folder through the server and confirm on screen, and offer the phone download only where the browser allows it); (3) before saving, he types the file name (a sensible default filled in, `.sgf` added if missing, unsafe characters refused); (4) check whether his try on 9 Dec saved anything on the PC and say so in the board file (count and file names only, no game content in git).
  - Done when: tested on the phone-sized page against the real server: save with a typed name puts the file in the PC's game folder and the page says where; the three menu items are gone; no "can't be downloaded securely" pop-up in the tested path; tests and lint pass; the board file answers whether the earlier try saved.
- [x] **Task 10: the phone page works away from home** (opus) (slot 1 only) (checkpoint) needs: Task 9 (done 2026-12-09: the owner ran the steps and confirmed on his phone: "works") <!-- task id=10 slot=1 model=opus -->
  - What: the owner, 2026-12-09: "the current setup for the katago mobile is that I cannot access it when away from home". Today the page is served by the home PC and only reachable on the home network. Make it reachable from his phone anywhere, without opening the PC to the internet: compare a private device network (for example Tailscale: phone and PC join one private network, nothing public, free for personal use) with a public tunnel behind a login (for example Cloudflare Tunnel with Access), on safety, cost (must be free), set-up steps for him, https (which would also end the "cannot be downloaded securely" message from Task 9) and what happens when the PC sleeps. Default: the private device network. Build everything that needs no sign-in of his (server binding, allowed hosts, https if the choice gives it, tests), and write him the few steps only he can do (install the app on phone and PC, sign in), each with what he should see. The access token stays required. Never put addresses, device names or tokens in git.
  - Done when: the board file has the comparison in a short table, the choice, and his steps; the server side is tested; after his steps the page opens on mobile data (he confirms).
- [x] **Task 10b: make CI green again and keep it green** (sonnet) <!-- task id=10b model=sonnet -->
  - What: the owner, 2026-12-09: "go-study CI failed", "why so many CI failed? that should be kept clean as much as possible". CI on main has failed since 62dcb55 (Task 10) at the step `ruff format --check .`: the tests pass, the new code was pushed unformatted. Run the formatter, push, and read the CI run of your push until it says success. Then make it hard to repeat: add one script (for example tools\check.ps1) that runs exactly the steps of .github/workflows (lint, format check, tests) in the same order, name it in CLAUDE.md as the check to run before every push, and say so in the README.
  - Done when: the CI run for your last push is green (quote its run number in the board file); tools\check.ps1 fails on an unformatted file and passes on main.
- [x] **Task 11: a stone sound when a move is played on the phone page** (sonnet) needs: Task 10b <!-- task id=11 needs=10b model=sonnet -->
  - What: the owner, 2026-12-09: "can you add sound when move played". On the phone review page, play a short stone-click sound each time a stone is placed on the board: his own tap, a move stepped forward through a game record, and a move the engine plays if the page ever does that. No sound when stepping back, when jumping many moves at once (play it once at most), or on page load. A capture may use a second, slightly different sound if that is cheap; otherwise the same one. Make the sound yourself (a short generated click in code with the Web Audio API, or a tiny audio file you create and commit); do not download a sound from the web. Phones only allow sound after a touch, so start the audio on the first tap. Add a sound on/off switch in the settings menu, on by default, remembered on the device. Keep the page working when sound is not available.
  - Done when: tests cover that a placed move triggers the sound call and a step back does not, and that the switch is remembered; the board file says how it was checked in a browser and that the server must be restarted for the owner to hear it.
- [x] **Task 12: the phone page shows every move the engine considered, like KaTrain on the PC** (sonnet) needs: Task 11 <!-- task id=12 needs=11 model=sonnet -->
  - What: the owner, 2026-12-09: "also the PC is showing many more moves than the mobile"; asked whether the phone should show them all like the PC or keep five, he said: "all". Today `review.py` keeps only the first 5 engine moves per position (`BEST_MOVES = 5`). Show every move the engine returns for the position, as KaTrain does, with the same win chance and score on each. Keep the board readable on a phone: colour by how much each move loses against the best (as now), and make weaker moves smaller or fainter rather than hiding them; KaTrain hides moves with very few visits, so look at what it does and follow it. Stored game reviews made with 5 moves must keep opening; say in the board file whether old reviews show 5 until they are run again. Check the size of the answer for a full game review does not grow so much that the phone page slows down; if it does, send all moves only for the position being looked at.
  - Done when: tests cover that a position with more than 5 engine moves returns and draws them all, and that an old stored review still loads; the board file says how it looks at 375 px wide and that the server must be restarted for the owner to see it.
- [x] **Task 13: the tests pass on a busy PC** (sonnet) <!-- task id=13 model=sonnet -->
  - What: since 2026-12-09 every push runs the CI steps on the PC first and is refused when one fails (the owner: "before pushing the CI test should be done locally"). The first such run here, with four workers loading the PC, took 18 minutes for 108 tests and three failed by timing out while waiting for a fake engine: the whole-game review test (name starts `test_whole_game_review_then_ca`), `test_handicap_review_sends_stones_and_first_player` and `test_review_survives_an_engine_crash`; `cached_under_the_engine_that_answered` and one test_server test also failed once under load the same night. Find why the suite is this slow (108 tests should take a minute or two) and why these wait on real time; make them wait on an event or a generous deadline instead of a short sleep, so the result does not depend on how busy the PC is, without hiding a real hang.
  - Done when: the suite passes three times in a row while a CPU-heavy job runs beside it (say how you loaded the PC), the wall time before and after is in the board file, and tools\check.ps1 passes.
- [x] **Task 14: the away-from-home route moves off port 8443** (sonnet) (slot 1 only) needs: Task 13 <!-- task id=14 slot=1 needs=13 model=sonnet -->
  - What: the owner, 2026-12-09: "also better to use another port for Go page". The Tailscale route from Task 10 uses https port 8443 on the tailnet address, and another project of his already listens on 8443 on every address, so over Tailscale that project is hidden behind the Go page. Pick a port nothing on this PC listens on and no `tailscale serve` or funnel entry uses (check both; propose 8453 if free), make it a setting in tools
emote.ps1 with that default, and, because he asked for the change, switch the live route yourself: `tools
emote.ps1 -Off` for 8443, then on for the new port; leave the port 443 entry of the other project untouched. Check from this PC that the new https address answers and that port 8443 over the tailnet address now reaches the other project again. The framework is getting one shared list of ports for all projects (its Task R65): write the chosen port where that task can pick it up (README and service.json), do not wait for it.
  - Done when: the board file names the new address form (no machine or tailnet name in git) and what the owner must do on the phone (open the new address once and install it again as an app; remove the old icon); tests cover the port setting; tools\check.ps1 passes.
- [ ] **Task 15: the phone page is reachable without Tailscale on the phone (Tailscale Funnel), behind the token** (sonnet) (slot 1 only) (waiting: owner turns the funnel on: run `toolsemote.ps1`, then the live check; code, tests, README pushed 2026-12-12) <!-- task id=15 slot=1 wait=owner model=sonnet -->
  - Why: the owner, 2026-12-11, keeps another VPN on his phone at all times, and Android allows one VPN app at a time, so the Tailscale route needs switching VPNs every time. He asked for "a solution that does not require me to switch on and off the VPNs"; offered Tailscale Funnel (a public https address, the access token as the only lock, plus a lock-out after wrong tokens and a log of failed attempts), he answered "let's do that then". This replaces D-decision "serve, never funnel" for this route: record the new decision with his words in `docs/decisions.md`.
  - What: (1) `tools\remote.ps1` gains a Funnel mode (default from now on) that publishes the review server with `tailscale funnel` on a port Funnel allows (443, 8443, 10000). Port 443 and 8443 are taken by another project on this PC's tailnet address (see Task 14): use 10000 unless you find it taken, and check no `tailscale serve`/funnel entry clashes. Turn off the old port 8453 serve route once the funnel address answers; leave every other Tailscale entry as it is. `-Status` prints the public address; `-Off` removes it. (2) Server: every request without the right token is refused as now; add a lock-out (for example 10 wrong tokens from one address in 10 minutes blocks that address for an hour; behind Funnel read the client address Tailscale passes in its forwarding header, only when the request came through the local funnel proxy); log each failed attempt (time, address, path; never the token tried) to `logs\server.log`; no page content, game list or engine answer is served before the token check, including static files other than the token prompt itself. Constant-time token comparison. (3) README "Away from home": the new steps (no Tailscale app needed on the phone), the risk in one sentence, how to turn it off.
  - Done when: tests cover the lock-out, the log line (no token in it) and that nothing but the token prompt is served without the token; from this PC, the public funnel address answers over https with the token and refuses without it (show both status codes; check from outside the tailnet if you can, e.g. with the Tailscale client's funnel status, and say how you checked); the board file gives the address form (no machine or tailnet name in git) and what the owner does on the phone (open the new address once in Chrome with his other VPN on, enter the token, install as an app, remove the old icon); `tools\check.ps1` passes; pushed.
