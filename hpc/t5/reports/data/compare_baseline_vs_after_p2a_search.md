| Measure | Baseline | p2_rebuild_r1 | p2_rebuild_r2 |
|---|---:|---:|---:|
| rebuild (search.rebuild span, s) | 1,227.69 | 1,004.44 | 1,030.36 |
| encode (s) | 1,173.14 | 996.02 | 1,021.36 |
| write = save + commit (s) | 51.72 | 6.17 | 6.64 |
| other (s) | 2.83 | 2.25 | 2.37 |
| commits | 1,924 | 11 | 11 |
| texts/s | 1.640 | 1.932 | 1.884 |
| SQL ms (span) | 27,017 | 5,754 | 6,260 |
| step wall (s) | 1,290 | 1,033 | 1,059 |
| step mean system CPU (%) | 75.2 | 76.1 | 76.4 |
| core-seconds (step wall x CPU % x 4) | 3,880 | 3,144 | 3,236 |
| process CPU (s) | – | 2,954 | 3,024 |
| peak RSS (MB) | – | 1,181 | 1,181 |
