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

Downloads come only from KataGo's GitHub releases, katagotraining.org and the `katrain` package
on PyPI, over HTTPS; engine files get size and checksum checks. A new version must pass KataGo's
benchmark and a short analysis of a fixed position before `engine\current` (a small JSON file
naming the build and network) switches; the previous version is kept, older ones are deleted, and
a failure changes nothing. Everything is logged to `logs\update.log`; the measured numbers are in
`engine\choice.json` and `docs/study-results/engine-benchmark.md`.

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

## Checks before a push

`tools\check.ps1` runs what CI runs, in the same order: `ruff check .`, `ruff format --check .`, then the tests.
It prints `check PASSED` or stops at the first failing step. Run it before every push.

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

### Start it at sign-in

```powershell
tools\autostart.ps1           # register "go-study-serve": starts the server at every sign-in, no window
tools\autostart.ps1 -Run      # start it now through Task Scheduler
tools\autostart.ps1 -Remove   # turn it off
```

The same server is also a workspace service (`service.json`: `svc.ps1 status|start|stop -Project go-study -Service server`, task `go-study-serve`, the same sign-in task that `tools\autostart.ps1` registers). Do not run `svc.ps1 install` as well: the one task is enough, and a second would start two servers on port 8030.

It runs as the current user (not as a service), so the server starts when the owner signs in. The
engine takes about a minute to load; the page answers as soon as the server is up.

### The phone page

It opens straight on one analysis board, like KaTrain's analysis screen:

- Tap the board to play; Black and White take turns. Pass is beside the step buttons. Stepping
  back and playing elsewhere starts a variation; the old line stays.
- The Engine switch: on, the PC engine's best moves are drawn on the board (win chance on top,
  the side to play's score lead under it; blue is its first choice, then green, amber, red by points lost) with a
  quick look first and a closer one (`try_visits` in `local.json`) a moment later. Off, the
  page asks the PC nothing.
- Save .sgf asks for a file name (one is filled in; `.sgf` is added) and saves the board, with
  every variation, into `games/` on the PC, then says the file's name there. KaTrain opens it.
  Over plain HTTP the phone cannot download it (Android Chrome: "File can't be downloaded
  securely"), so a "Download to this device" button shows only where the browser allows it.
- The menu (top right): a stone sound switch (on by default), a new board (19, 13 or 9, komi).
- The board is kept on the phone between visits.

### Open it on the home Wi-Fi

1. Windows Firewall must let the phone reach port 8030. The first time the server runs, Windows may
   ask: choose **Private networks** only. Otherwise add the rule yourself, once, in an
   administrator PowerShell (this project never changes firewall settings):
   `New-NetFirewallRule -DisplayName "go-study review server" -Direction Inbound -Protocol TCP -LocalPort 8030 -Profile Private -Action Allow`
2. On the PC, find its home-network address: `ipconfig`, the IPv4 line of the Wi-Fi or Ethernet
   adapter (it looks like `192.168.x.x`).
3. On the phone, on the same Wi-Fi, open `http://<that address>:8030/`.
4. The page asks for the token once. It is the `token` value in `local.json` in the repository
   folder on the PC (never commit or share that file). The phone keeps it.

### Away from home (Tailscale Funnel)

`toolsemote.ps1` puts the page on a public https address through `tailscale funnel`, so the phone
needs no Tailscale app and no VPN switching, and Save .sgf can also download to the phone and the
page can be installed as an app. The risk in one sentence: anyone on the internet who finds the
address sees the token prompt, and the access token is the only lock (ten wrong tokens from one
address in ten minutes block it for an hour, and each failed attempt is logged in
`logs\server.log` with its time, address and path, never the token tried). It uses only port 10000
(the `-Port` setting); other Tailscale settings stay as they are.

1. The review server must run on the PC (`tools\serve.ps1 -Status`; start it with `tools\serve.ps1`).
2. Tailscale installed and signed in on the PC (tailscale.com/download), Funnel allowed for it in the
   Tailscale admin page. In a PowerShell window in the repository folder run `toolsemote.ps1`. It
   prints `phone page over the public funnel: on. On the phone (no Tailscale needed), open https://<PC name>.<tailnet>.ts.net:10000/`
   and switches the older tailnet-only route (port 8453) off.
3. On the phone, in Chrome, open that address, enter the token (the `token` value in `local.json`),
   and install the page as an app.

`toolsemote.ps1 -Status` prints the address; **`toolsemote.ps1 -Off` turns it off** (Tailscale
keeps it on across restarts until then). The PC must be on and awake with the server running: a
sleeping PC does not answer, and nothing here wakes it.

The server answers only requests addressed to this PC: its own name, a home-network, loopback or
Tailscale address or name. Another name (for example a router's DNS name) can be added to
`local.json` as `"allowed_hosts": ["<name>"]`.