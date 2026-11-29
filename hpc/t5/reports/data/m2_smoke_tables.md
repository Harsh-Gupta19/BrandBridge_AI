### smoke_m2_prefetch (serial reference 71.794 s)

| p | wall p50 (s) | min–max (s) | S(p) vs p=1 | S vs serial after_m1c | efficiency S/p | Karp-Flatt e | imbalance max/mean | tops items sent | full results (phase 2) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 103.45 | 103.45–103.45 | 1.00× | 0.69× | 1.00 | – | – | – | – |
| 2 | 69.57 | 69.57–69.57 | 1.49× | 1.03× | 0.74 | 0.345 | 1.024 | 11382 | 3782 |
| 3 | 58.42 | 58.42–58.42 | 1.77× | 1.23× | 0.59 | 0.347 | 1.017 | 14155 | 3782 |
| 4 | 61.39 | 61.39–61.39 | 1.69× | 1.17× | 0.42 | 0.458 | 1.020 | 17077 | 3782 | 

| p | main CPU (s) | workers CPU (s) | Docker VM CPU (s) | machine core-s | core-s per campaign | Python core-s per campaign | VM share (%) | peak RSS main (MB) | peak RSS per worker (MB) | peak RSS total (MB) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 87.53 | 0.00 | 5.56 | 251.07 | 5.458 | 1.903 | 2.2 | 536 | – | 536 |
| 2 | 22.28 | 85.97 | 3.61 | 201.33 | 4.377 | 2.353 | 1.8 | 587 | 496 | 1417 |
| 3 | 24.23 | 111.44 | 4.61 | 178.20 | 3.874 | 2.949 | 2.6 | 599 | 397 | 1556 |
| 4 | 24.55 | 131.09 | 3.53 | 204.15 | 4.438 | 3.383 | 1.7 | 579 | 330 | 1722 | 

| p | broadcast build (s) | broadcast (MB) | worker spawn (s) | worker import (s) | wait for broadcast (s) | unpickle (s) | services (s) | harness hook (s) | worker ready after (s) | main prefetch (s) | main write (s) | main waiting (s) | final tops, phase 2 (s) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | – | – | – | – | – | – | – | – | – | – | – | – | – |
| 2 | 5.18 | 12.2 | 1.36 | 2.43 | 1.97 | 0.91 | 0.09 | 0.39 | 7.14 | 2.73 | 6.49 | 41.59 | 5.15 |
| 3 | 6.18 | 12.2 | 1.64 | 3.06 | 2.37 | 1.15 | 0.12 | 0.49 | 8.88 | 4.03 | 6.24 | 29.68 | 4.66 |
| 4 | 6.55 | 12.2 | 1.73 | 3.28 | 2.05 | 0.92 | 0.08 | 0.53 | 8.55 | 19.01 | 7.34 | 17.05 | 3.81 | 

Amdahl serial fraction 0.3963; USL alpha 0.1620 beta 0.07100 sse 0.00604 peak p 3.4355227988485906

### smoke_m2_engine (serial reference 71.794 s)

| p | wall p50 (s) | min–max (s) | S(p) vs p=1 | S vs serial after_m1c | efficiency S/p | Karp-Flatt e | imbalance max/mean | tops items sent | full results (phase 2) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 103.45 | 103.45–103.45 | 1.00× | 0.69× | 1.00 | – | – | – | – |
| 2 | 70.07 | 70.07–70.07 | 1.48× | 1.02× | 0.74 | 0.355 | 1.006 | 11374 | 3782 |
| 4 | 69.47 | 69.47–69.47 | 1.49× | 1.03× | 0.37 | 0.562 | 1.031 | 17055 | 3782 | 

| p | main CPU (s) | workers CPU (s) | Docker VM CPU (s) | machine core-s | core-s per campaign | Python core-s per campaign | VM share (%) | peak RSS main (MB) | peak RSS per worker (MB) | peak RSS total (MB) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 87.53 | 0.00 | 5.56 | 251.07 | 5.458 | 1.903 | 2.2 | 536 | – | 536 |
| 2 | 21.73 | 88.09 | 4.30 | 195.97 | 4.260 | 2.388 | 2.2 | 614 | 501 | 1435 |
| 4 | 25.28 | 136.53 | 4.44 | 243.39 | 5.291 | 3.518 | 1.8 | 602 | 349 | 1786 | 

| p | broadcast build (s) | broadcast (MB) | worker spawn (s) | worker import (s) | wait for broadcast (s) | unpickle (s) | services (s) | harness hook (s) | worker ready after (s) | main prefetch (s) | main write (s) | main waiting (s) | final tops, phase 2 (s) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | – | – | – | – | – | – | – | – | – | – | – | – | – |
| 2 | 5.64 | 12.2 | 1.52 | 2.76 | 1.86 | 0.68 | 0.32 | 0.29 | 7.44 | 0.00 | 6.46 | 46.03 | 4.16 |
| 4 | 7.13 | 12.2 | 1.99 | 3.92 | 1.70 | 0.86 | 0.43 | 0.51 | 9.45 | 0.00 | 7.24 | 34.65 | 9.14 | 

Amdahl serial fraction 0.4983; USL alpha 0.1460 beta 0.10400 sse 0.00000 peak p 2.865578207192828

