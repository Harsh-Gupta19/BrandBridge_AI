| run | wall (s) | PDFs/s | chunks/s | extract (s) | chunk (s) | embed (s) | write (s) | status + commits (s) | encode calls | texts/call | commits | process CPU (s) | peak RSS (MB) | same_chunks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline path (reference run) | 318.2 | 0.628 | 2.91 | 19.1 | 16.3 | 243.0 | 8.7 | 26.7 | 200 | 4.63 | 201 | 539 | 1,127 | reference |
| baseline path (old vs old) | 321.9 | 0.621 | 2.88 | 19.9 | 16.7 | 253.4 | 7.6 | 19.4 | 200 | 4.63 | 201 | 571 | 1,126 | PASS (rows PASS; vectors 4911/4911 bit-identical, min cos 1.0000000, max |d| 0.0e+00) |
| baseline path (right before the combined run) | 229.3 | 0.872 | 4.04 | 15.5 | 12.7 | 181.0 | 5.6 | 11.2 | 200 | 4.63 | 201 | 600 | 1,128 | PASS (rows PASS; vectors 4911/4911 bit-identical, min cos 1.0000000, max |d| 0.0e+00) |
| B1 linear chunker | 228.2 | 0.876 | 4.06 | 16.1 | 5.5 | 181.2 | 5.8 | 16.4 | 200 | 4.63 | 201 | 575 | 1,126 | PASS (rows PASS; vectors 4911/4911 bit-identical, min cos 1.0000000, max |d| 0.0e+00) |
| B2 batch 16 | 147.1 | 1.360 | 6.30 | 10.3 | 9.1 | 113.2 | 4.1 | 7.7 | 60 | 15.43 | 201 | 343 | 1,196 | PASS (rows PASS; vectors 4077/4911 bit-identical, min cos 0.9999999, max |d| 7.5e-08) |
| B2 batch 32 | 153.5 | 1.303 | 6.03 | 10.3 | 9.1 | 119.6 | 4.2 | 7.8 | 32 | 28.94 | 201 | 361 | 1,286 | PASS (rows PASS; vectors 4065/4911 bit-identical, min cos 0.9999999, max |d| 7.5e-08) |
| B2 batch 64 | 167.0 | 1.197 | 5.54 | 10.1 | 9.1 | 132.8 | 4.4 | 8.1 | 16 | 57.88 | 201 | 397 | 1,492 | PASS (rows PASS; vectors 4058/4911 bit-identical, min cos 0.9999999, max |d| 7.5e-08) |
| B4 bulk write: commit | 212.3 | 0.942 | 4.36 | 10.0 | 9.0 | 180.2 | 4.7 | 5.7 | 200 | 4.63 | 5 | 526 | 1,119 | PASS (rows PASS; vectors 4911/4911 bit-identical, min cos 1.0000000, max |d| 0.0e+00) |
| B4 bulk write: copy | 210.7 | 0.949 | 4.39 | 10.0 | 9.2 | 181.3 | 2.5 | 5.2 | 200 | 4.63 | 5 | 522 | 1,130 | PASS (rows PASS; vectors 4911/4911 bit-identical, min cos 1.0000000, max |d| 0.0e+00) |
| all passing flags | 136.8 | 1.462 | 6.77 | 10.3 | 3.7 | 113.2 | 2.5 | 4.6 | 60 | 15.43 | 5 | 338 | 1,194 | PASS (rows PASS; vectors 4077/4911 bit-identical, min cos 0.9999999, max |d| 7.5e-08) |

| run | batch size | embed (s) | texts/s (embed) | encode calls | batch fill (%) | padding waste (%) |
|---|---:|---:|---:|---:|---:|---:|
| p13_smoke_b2_b16 | 16 | 113.2 | 8.18 | 60 | 96.5 | 4.2 |
| p13_smoke_b2_b32 | 32 | 119.6 | 7.75 | 32 | 90.4 | 7.0 |
| p13_smoke_b2_b64 | 64 | 132.8 | 6.97 | 16 | 90.4 | 14.9 |
| p13_smoke_all | 16 | 113.2 | 8.18 | 60 | 96.5 | 4.2 |

| pages | exact (s) | linear (s) | speed-up | exact tokenizer calls | linear tokenizer calls | chunks | identical |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1x | 9.16 | 3.42 | 2.68 | 23343 | 23379 | 926 | True |
| 2x | 18.43 | 5.47 | 3.37 | 46343 | 28516 | 1677 | True |
| 4x | 37.09 | 10.05 | 3.69 | 92343 | 38340 | 3179 | True |

Estimate bound: 258819 windows, max |estimate - exact| = 0 tokens, over the margin (8): 0; histogram {'0': 258819}
