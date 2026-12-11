# Decisions

What was decided, why, when, and whose call it was (the owner / Claude's default / builder check).
Change these only with a reason, and note the change here (mark reversed decisions as reversed
rather than deleting them). Nothing the owner didn't say is recorded as his decision.

## Scope
- **D1 A personal study tool: review my own games, see the mistakes and the better move.**
  2026-12-08. (the owner, on "What is the project for?": "1. a")
- **D2 KaTrain is the desktop program, set up for him, with updates applied when available.**
  2026-12-08. No desktop review page of our own. (the owner: "b, katrain setup, enabling updates when
  available")
- **D3 A phone page with this PC as the engine is part of the project.** 2026-12-08. (the owner:
  "then still proceed to build the repo that includes the PC engine phone screen/app feature")
  - What the page does (Claude's default; the owner may change it): list the game records, step
    through a game, show for each move the win chance and score lead, the engine's best moves
    with their win chance and score, a graph over the game, a list of the biggest mistakes, and
    let him try a different move and see its verdict. Playing a full game against KataGo is
    later.
  - A web page added to the phone's home screen, not a store app (Claude's default).

## Platform and hosting
- **D4 Runs on this one Windows PC (NVIDIA RTX 4060 Ti, 16 GB).** 2026-12-08. No cloud, no paid
  service. The phone reaches the page on home Wi-Fi; away from home through a private network
  tool (Tailscale) that the owner installs and signs in to himself. (Claude's default from the
  discussion; the owner asked "does it cost anything?" and went ahead.)
- **D5 The phone page listens on the home network on port 8030 and needs an access token.**
  2026-12-08. The token is generated on first start into `local.json` (git-ignored) and entered
  once on the phone. (Claude's default)
- **D6 KataGo updates itself: detect and apply automatically.** 2026-12-08. (the owner: "auto detect
  update and update automatically")
  - Sources, and only these (told to the owner before the go-ahead): KataGo releases from
    `github.com/lightvector/KataGo`, KaTrain releases from `github.com/sanderland/katrain` (PyPI
    package `katrain`), networks from `katagotraining.org`.
  - Weekly check by Windows Task Scheduler (Sunday 04:00, Claude's default). A new engine or
    network is downloaded beside the current one, KataGo's own benchmark and a short analysis of
    a fixed position must pass, then `engine/current` switches; the previous one is kept for
    falling back, older ones are deleted. A failure changes nothing and writes a log line and an
    orchestrator event.
  - Which graphics-card build (OpenCL, CUDA or TensorRT) and which network size: the faster one
    by benchmark on this PC that needs no system-wide install beyond the NVIDIA driver; say what
    was measured (Claude's default).

## Data and secrets
- **D7 The only data is his game records (SGF files), moved from his Mac by him.** 2026-12-08.
  (the owner: "game recrods only") They go in `games/` (any sub-folders), which is git-ignored and
  is the folder KaTrain opens by default and the phone page lists. Nothing writes to them.
- No secrets in `.env`; the one generated token lives in `local.json`.

## Behaviour and rules
- Analysis strength on the phone page (visits per move) is a setting in `local.json` with a
  default measured in Task 4: 160 visits, about a minute for a 250-move game (Claude's default).

## UI
- English interface (Claude's guess; not asked).

## Repository
- **D8 A GitHub repository, public.** 2026-12-08. (the owner, after asking whether a repo was needed:
  "then still proceed to build the repo ..."; "make it public also"; "and hide the personal part
  like my private link etc.") The rules that keep personal things out are in `CLAUDE.md`.
- Name `go-study` (Claude's default, offered to the owner with the questions).
- 2026-12-08 (the owner), Task 3 checkpoint: "katrain works". Game records: "I'll copy later".
- 2026-12-08 (the owner): "there should never be any personal info from public repo". His first name comes out of every file and the scan fails on it from now on (Task 3b).
- 2026-12-08 (the owner): the history is rewritten so no old commit holds his first name. Asked "Rewrite go-study's history to remove your first name from the 4 old commits?": "Yes, rewrite". Task 3c.
- 2026-12-08 (the owner), on the phone page: "for go-study, I can access the webpage, but it doesn't look like anything that I'd like to use"; then "for phone katago I only want the analysis page basically, a switch to turn on/off solver, and can save the file as .sgf". Task 8.
- **D9 The phone page is published on a public Tailscale Funnel address, behind the token.** 2026-12-11.
  (the owner: "a solution that does not require me to switch on and off the VPNs"; offered Funnel with the token as the only lock, a lock-out after wrong tokens and a log of failed attempts: "let's do that then") This replaces "serve, never funnel" for the phone page (Task 15). Port 10000 (Funnel allows 443, 8443, 10000; the first two belong to another project). Every file but the token prompt needs the token; ten wrong tokens from one address in ten minutes block it for an hour; failed attempts go to `logs/server.log` without the token.
