# Engine benchmark on this PC

Written by `tools\update.ps1` (first install or `-Reselect`). NVIDIA RTX 4060 Ti, 16 GB; the graphics card may have been shared with a queue job while measuring.

Measured 2026-12-08T10:00:07+00:00: KataGo `benchmark`, 5 positions at 400 visits, threads 8,16,24; best thread count shown. Strength is the network's rating at katagotraining.org (lower confidence bound, Elo).

| Build | Network | Size MB | Elo | Visits/s | Threads | Check |
|---|---|---|---|---|---|---|
| v1.18.1-directml | kata1-tf3-b11c768-s12382M-d6533M | 262 | 14619 | 53 | 8 | win 0.34, best O17 |
| v1.18.1-opencl | kata1-tf3-b11c768-s12382M-d6533M | 262 | 14619 | 211 | 16 | win 0.34, best O17 |
| v1.18.1-directml | kata1-tf3-b10c512-s3203M-d5937M | 94 | 14156 | 84 | 16 | win 0.37, best O17 |
| v1.18.1-opencl | kata1-tf3-b10c512-s3203M-d5937M | 94 | 14156 | 441 | 24 | win 0.37, best O17 |
| v1.18.1-directml | kata1-zhizi-b28c512nbt-muonfd2 | 271 | 14147 | 114 | 24 | win 0.37, best O17 |
| v1.18.1-opencl | kata1-zhizi-b28c512nbt-muonfd2 | 271 | 14147 | 531 | 16 | win 0.37, best O17 |

**Chosen:** v1.18.1-opencl with kata1-tf3-b10c512-s3203M-d5937M. Rule: fastest build by benchmark; strongest network reaching 400 visits/s on it, else the fastest pair.
Disk used by `engine/` after the choice: 110 MB.
