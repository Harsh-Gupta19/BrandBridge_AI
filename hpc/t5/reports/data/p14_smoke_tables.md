| run | step | step wall p50 (s) | spawn + exit (s) | imports (s) | real work (s) |
|---|---:|---:|---:|---:|---:|
| baseline_e_creator_r1 | B4 | 30.41 | 1.98 | 14.75 | 13.69 |
| baseline_e_creator_r1 | B6 | 20.97 | 2.22 | 14.77 | 3.98 |
| baseline_e_creator_r1 | B7 | 19.45 | 2.19 | 14.76 | 2.51 |
| p14_smoke_b_base1 | B4 | 35.52 | 2.19 | 17.27 | 16.06 |
| p14_smoke_b_base1 | B6 | 24.22 | 3.15 | 16.75 | 4.31 |
| p14_smoke_b_base1 | B7 | 21.09 | 2.26 | 16.06 | 2.76 |
| p14_smoke_b_base2 | B4 | 36.16 | 2.96 | 16.87 | 16.34 |
| p14_smoke_b_base2 | B6 | 23.85 | 2.76 | 16.80 | 4.29 |
| p14_smoke_b_base2 | B7 | 23.40 | 2.73 | 17.62 | 3.05 |
| p14_smoke_b_warm | B4 | 3.62 | 0.00 | 0.00 | 3.62 |
| p14_smoke_b_warm | B6 | 0.00 | 0.00 | 0.00 | 0.00 |
| p14_smoke_b_warm | B7 | 0.00 | 0.00 | 0.00 | 0.00 |
| p14_ref_b | B4 | 41.36 | 3.45 | 21.29 | 16.62 |
| p14_ref_b | B6 | 26.16 | 3.36 | 17.97 | 4.83 |
| p14_ref_b | B7 | 24.34 | 2.34 | 19.02 | 2.98 |
| p14_smoke_b_warm5 | B4 | 4.37 | 0.00 | 0.00 | 4.37 |
| p14_smoke_b_warm5 | B6 | 0.00 | 0.00 | 0.00 | 0.00 |
| p14_smoke_b_warm5 | B7 | 0.00 | 0.00 | 0.00 | 0.00 |

| run | events | fully matchable p50 (s) | + 150 s tick wait (s) | + 300 s tick wait (s) | warm start, once (s) | warm peak RSS incl. children (MB) |
|---|---:|---:|---:|---:|---:|---:|
| baseline_e_creator_r1 | 5 | 74.77 | 224.77 | 374.77 | – | – |
| p14_smoke_b_base1 | 3 | 85.53 | 235.53 | 385.53 | – | – |
| p14_smoke_b_base2 | 3 | 93.63 | 243.63 | 393.63 | – | – |
| p14_smoke_b_warm | 3 | 8.39 | 158.39 | 308.39 | 18.81 | 1,478 |
| p14_ref_b | 5 | 98.34 | 248.34 | 398.34 | – | – |
| p14_smoke_b_warm5 | 5 | 11.70 | 161.70 | 311.70 | 29.42 | 1,475 |

| run | step | step wall p50 (s) | spawn + exit (s) | imports (s) | real work (s) |
|---|---:|---:|---:|---:|---:|
| baseline_e_brand_r1 | C3b | 21.51 | 2.43 | 14.68 | 4.40 |
| baseline_e_brand_r1 | C4 | 22.09 | 2.20 | 14.75 | 5.14 |
| p14_smoke_c_base | C3b | 25.37 | 3.58 | 16.72 | 5.08 |
| p14_smoke_c_base | C4 | 25.05 | 2.62 | 16.34 | 6.08 |
| p14_smoke_c_warm | C3b | 0.17 | 0.00 | 0.00 | 0.17 |
| p14_smoke_c_warm | C4 | 2.95 | 0.00 | 0.00 | 2.95 |

| run | events | fully matchable p50 (s) | + 150 s tick wait (s) | + 300 s tick wait (s) | warm start, once (s) | warm peak RSS incl. children (MB) |
|---|---:|---:|---:|---:|---:|---:|
| baseline_e_brand_r1 | 5 | 44.16 | 194.16 | 344.16 | – | – |
| p14_smoke_c_base | 3 | 50.57 | 200.57 | 350.57 | – | – |
| p14_smoke_c_warm | 3 | 3.70 | 153.70 | 303.70 | 16.34 | 1,404 |

**worker CLI** (`p14_import_worker_cli_before.txt`): total 1.21 s

| module | cumulative (s) |
|---|---:|
| scripts.content_intelligence | 1.19 |
| sqlalchemy | 0.57 |
| app.models | 0.37 |
| sqlalchemy.orm | 0.14 |
| argparse | 0.03 |
| dataclasses | 0.03 |
| pathlib | 0.02 |
| site | 0.01 |
| json | 0.01 |
| encodings | 0.01 |

**worker tick path** (`p14_import_worker_tick_before.txt`): total 1.93 s

| module | cumulative (s) |
|---|---:|
| scripts.content_intelligence | 1.28 |
| sqlalchemy | 0.61 |
| app.services.search | 0.38 |
| app.models | 0.37 |
| app.services.content_worker | 0.23 |
| app.ai.embeddings.search_encoder | 0.23 |
| app.repositories.content_intelligence_repo | 0.22 |
| sqlalchemy.orm | 0.15 |
| app.core.config | 0.14 |
| argparse | 0.04 |

**API app (app.main)** (`p14_import_app_main.txt`): total 6.63 s

| module | cumulative (s) |
|---|---:|
| app.main | 6.60 |
| app.api.v1.router | 5.52 |
| fastapi | 1.05 |
| threading | 0.02 |
| site | 0.01 |
| encodings | 0.01 |
| _distutils_hack | 0.00 |
| fastapi.middleware.cors | 0.00 |
| contextlib | 0.00 |
| collections.abc | 0.00 |

**torch + sentence_transformers** (`p14_import_torch_st.txt`): total 14.88 s

| module | cumulative (s) |
|---|---:|
| sentence_transformers | 9.64 |
| sentence_transformers.cross_encoder.CrossEncoder | 8.45 |
| torch | 5.22 |
| torch._meta_registrations | 1.32 |
| sentence_transformers.backend | 1.06 |
| torch.functional | 0.81 |
| torch.quantization | 0.51 |
| torch._C | 0.43 |
| torch.cuda | 0.24 |
| torch.distributions | 0.14 |
