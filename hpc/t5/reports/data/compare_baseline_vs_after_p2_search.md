| Measure | Baseline | p2_rebuild_r1 | p2_rebuild_r2 |
|---|---:|---:|---:|
| rebuild (search.rebuild span, s) | 1,227.69 | 1,212.98 | 1,230.13 |
| encode (s) | 1,173.14 | 1,202.99 | 1,221.74 |
| write = save + commit (s) | 51.72 | 7.63 | 6.04 |
| other (s) | 2.83 | 2.36 | 2.35 |
| commits | 1,924 | 11 | 11 |
| texts/s | 1.640 | 1.599 | 1.575 |
| SQL ms (span) | 27,017 | 5,693 | 5,604 |
| step wall (s) | 1,290 | 1,280 | 1,284 |
| step mean system CPU (%) | 75.2 | 77.4 | 75.3 |
| core-seconds (step wall x CPU % x 4) | 3,880 | 3,963 | 3,867 |
| process CPU (s) | – | 3,549 | 3,652 |
| peak RSS (MB) | – | 1,068 | 1,086 |
