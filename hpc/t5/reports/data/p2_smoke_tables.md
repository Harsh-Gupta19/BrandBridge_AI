## P2a batch-size sweep

| variant | texts/s | × per document | pieces/s | encode calls | batch fill (%) | padding waste (%) | encode (s) | process CPU (s) | min cosine vs e5 | bit-identical |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| per document (baseline path) | 1.148 | 1.00 | – | 300 | – | – | 261.4 | 406.3 | 0.9999999 | 300 / 300 |
| batch 16 | 1.847 | 1.61 | 3.983 | 43 | 94.0 | 4.3 | 162.4 | 451.0 | 0.9999999 | 4 / 300 |
| batch 32 | 1.806 | 1.57 | 3.896 | 23 | 87.9 | 7.7 | 166.1 | 469.2 | 0.9999999 | 7 / 300 |
| batch 64 | 1.734 | 1.51 | 3.740 | 12 | 84.2 | 11.5 | 173.0 | 493.4 | 0.9999999 | 18 / 300 |
| batch 128 | 1.636 | 1.43 | 3.527 | 7 | 72.2 | 15.7 | 183.4 | 523.4 | 0.9999999 | 30 / 300 |
| batch 256 | 1.586 | 1.38 | 3.420 | 5 | 50.5 | 22.2 | 189.2 | 548.5 | 0.9999999 | 2 / 300 |

## P2c threads

| threads | texts/s | encode (s) | process CPU (s) | CPU-s per encode-s | peak RSS (MB) |
|---|---:|---:|---:|---:|---:|
| 2 | 1.903 | 157.6 | 311.6 | 1.98 | 1,097 |
| 4 | 2.104 | 142.6 | 499.2 | 3.50 | 1,098 |

## P2b write path (replay)

| mode | wall (s) | save (s) | commit (s) | commits | written | same_vectors |
|---|---:|---:|---:|---:|---:|---:|
| perdoc | 49.24 | 32.64 | 13.22 | 1924 | 1924 | PASS |
| insert | 8.80 | 5.69 | 0.07 | 11 | 1924 | PASS |
| copy | 9.14 | 6.11 | 0.08 | 11 | 1924 | PASS |

## Full rebuild per document type

| run | type | documents | encode (s) | save (s) | commit (s) | commits | texts/s | s per document |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline (idle) | brand | 326 | 52.6 | 5.9 | 1.7 | 326 | 6.200 | 0.1846 |
| baseline (idle) | campaign | 216 | 126.0 | 4.1 | 1.4 | 216 | 1.714 | 0.6088 |
| baseline (idle) | creator | 1382 | 994.5 | 29.1 | 9.5 | 1382 | 1.390 | 0.7476 |
| P2b bulk write, kept (smoke) | brand | 326 | 57.3 | 1.0 | 0.0 | 2 | 5.692 | 0.1788 |
| P2b bulk write, kept (smoke) | campaign | 216 | 136.6 | 0.6 | 0.0 | 2 | 1.581 | 0.6354 |
| P2b bulk write, kept (smoke) | creator | 1382 | 1,061.2 | 4.4 | 0.1 | 7 | 1.302 | 0.7711 |
| P2a+b+c batched, reverted (smoke) | brand | 326 | 56.5 | 1.0 | 0.0 | 2 | 5.766 | 0.1765 |
| P2a+b+c batched, reverted (smoke) | campaign | 216 | 94.5 | 0.9 | 0.0 | 2 | 2.286 | 0.4416 |
| P2a+b+c batched, reverted (smoke) | creator | 1382 | 790.8 | 4.9 | 0.1 | 7 | 1.748 | 0.5758 |

## Full rebuild totals

| run | wall (s) | encode (s) | texts/s | docs/s | encode calls | commits | save + commit (s) | threads | process CPU (s) | peak RSS (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline (idle) | 1,229.0 | 1,173.1 | 1.640 | 1.566 | 1924 | 1924 | 51.7 | 3 | – | – |
| P2b bulk write, kept (smoke) | 1,264.1 | 1,255.1 | 1.533 | 1.522 | 1924 | 11 | 6.1 | 3 | 3,549.4 | 1,068 |
| P2a+b+c batched, reverted (smoke) | 951.5 | 941.8 | 2.043 | 2.022 | 268 | 11 | 6.9 | 4 | 3,243.6 | 1,191 |

## P2d incremental rebuild (existing skip)

| case | written | unchanged | rebuild work (s) | encode (s) | commits | imports (s) | model load (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| perdoc_nochange | 0 | 1924 | 2.78 | 0.00 | 0 | 17.6 | 2.23 |
| perdoc_onecreator | 1 | 1923 | 3.61 | 0.90 | 1 | 17.9 | 2.19 |
| bulk_nochange | 0 | 1924 | 2.63 | 0.00 | 0 | 17.3 | 2.34 |
| bulk_onecreator | 1 | 1923 | 3.59 | 0.93 | 1 | 17.4 | 2.24 |
