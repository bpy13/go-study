# Whole-game review speed

Measured 2026-12-08 (Task 4) on this PC: KataGo v1.18.1 OpenCL, network
kata1-tf3-b10c512-s3203M-d5937M, through `gostudy.review` (one analysis query over every position,
KataGo's `analyzeTurns`). The game: a 250-move self-play game made by the same engine (251
positions), no personal record. Each row is a freshly started engine: one engine process keeps
its neural-net cache, so a second run in the same process is several times faster and does not
count.

## Analysis threads (64 and 128 visits per position, card alone)

| numAnalysisThreads x search threads each | 64 visits | 128 visits |
|---|---|---|
| 2 x 16 (the build's own config) | 28.8 s | – |
| 4 x 8 | 31.5 s | 51.2 s |
| 8 x 4 | 28.5 s | 48.4 s |
| 16 x 2 | 24.1 s | 43.6 s |
| 32 x 1 | – | 42.3 s |

The server uses 16 x 2 (`engine.SERVER_OVERRIDES`): as fast as 32 x 1 and lighter on threads.

## Visits per position against time (16 x 2, card alone)

| visits | whole game (250 moves) |
|---|---|
| 32 | 13.5 s |
| 64 | 24.1 s |
| 128 | 43.6 s |
| 160 | 55.5 s |
| 200 | 67.1 s |

Default: **160 visits** (`DEFAULT_VISITS` in `gostudy.server`, `visits` in `local.json`), about a
minute alone. Through the API, end to end, the same game took 51.8 s at 160 visits; asking again
answered from the cache in 0.05 s. A tried move (`/api/analyze`, 400 visits, two positions) takes
2 to 5 s.

## Beside a gpu queue job: not measured

A load job (a KataGo benchmark loop in the gpu lane, job 1199) was queued for this but the queue
held it: the dispatcher starts no ordinary job while hk-games work runs outside the queue. It was
cancelled. The column waits for a real gpu job running beside the server (`docs/open-items.md`).
Expect it slower in proportion to the card time the other job takes; nothing stops or pauses it.
