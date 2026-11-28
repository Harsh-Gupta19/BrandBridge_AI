# Bundles v1.1 (D201, D202)

OUTPUT01 = C1 alone (LoRA adapter + heads on the pinned base e5; the LoRA update is applied at load time in plain PyTorch, no peft); category via S2 (the parent of C1's subcategory, calibrated marginal confidence, τ 0.8301). commercial_intent and language = the v1 files unchanged under v1.1 manifests. The bundles live in `data/content_understanding/bundles_v1_1/` and on the private Drive (`bundles_v1_1/`); only this description is in git. Registered as candidates only in shadow mode (D203); nothing is activated.

Build: `python -m app.ml.training.content_understanding.bundles.assemble_v1_1` (no peft). Use: `Pipeline.load(<bundles_v1_1>/output01, …/commercial_intent, …/language, encoder_dir=<pinned e5>)` (transformers + PyTorch, no peft). The pinned e5 folder supplies the base weights (hash-checked) and the preprocess_v2 tokenizer.

## Bundles

| Bundle | Dimensions (component) | Files | MB | bundle_id | SHA256SUMS sha256 |
|---|---|---|---|---|---|
| output01 | category (C1), subcategory (C1), subject_tags (C1), editorial_format (C1), intent (C1) | 21 | 5.0 | `29276c590faecd9996899a62a97c0be81db62bfd7da67aa573fa35fbfd38ffa6` | `bcfd8ba65f98324bd82e064323a2a9b7b8c2511485b04948b476663a058de506` |
| commercial_intent | commercial_intent (A) | 19 | 26.6 | `02d4c414dd929dff47a6e8dd8c20592718fda302ef2eb0e881f5422bed5dbc27` | `ba6806d8ea3d86e5204ac7221645b0c502e3a8869447402abe635d5653cd2eb7` |
| language | language (A) | 18 | 13.3 | `c0132ea907d654ba4e41215905847b3bdb97efcc146e8d6438b72c1a93d57c7c` | `12ecbf8fbe2a0533dd213e0513175914a3a49bd61d7a30b35083646cb19632fa` |

output01 v1.1:

- replaces v1 output01 `ff2985daacb3e6409b560dc546d94abea44dc7104ef96feb6b11601bdaf957d2`; `c1` files identical to v1; LoRA applied at load time in plain PyTorch: W + (lora_alpha / r)·B·A on the target modules; peft not needed
- category rule `S2_subcategory_first`: temperature 0.8394 (the subcategory T), τ 0.8301
- record v1 `4125f8e90f1d04e20331efbf7082d47290aed69f87dd63e7a4b924e5149b1487` + addendum v1.1 `a5b60dfa9ef9b3fa67e555e9d17e4448dbd8bde4cf181c63ca3be46d1bee7dfb`
- components: `preprocess_v2` (6 files); `c1` (8 files); `calibration` (1 files); `d141_rules` (1 files); `selection_record` (2 files); `base_encoder` (1 files)

commercial_intent and language v1.1: byte-identical to v1 (same `bundle_id`); the v1.1 manifest records the v1 manifest and SHA256SUMS hashes (`unchanged_from_v1`).

## Checks (validation only, 16,310 posts; the test file is never read)

**Load-time LoRA (plain PyTorch) vs the peft-merged C1** (`check_v1_1 merged`): 48 adapted modules, scale 2.0.

| Head | Raw max abs diff | Argmax agreement |
|---|---|---|
| category | 0.0e+00 | 100% |
| subcategory | 0.0e+00 | 100% |
| subject_tags | 0.0e+00 | 100% |
| editorial_format | 0.0e+00 | 100% |
| intent | 0.0e+00 | 100% |
| commercial_intent | 0.0e+00 | 100% |

| Dimension (v1.1 decisions) | Labels | Abstain | Confidence max abs diff |
|---|---|---|---|
| category | 100% | 100% | 0.0e+00 |
| subcategory | 100% | 100% | 0.0e+00 |
| subject_tags | 100% | – | – |
| editorial_format | 100% | – | – |
| intent | 100% | 100% | 0.0e+00 |

**Reproduction (`check_v1_1 validation`)**: Python 3.12.16, peft loaded: False, peft importable: True; 20.4 ms per post batched; peak RSS 1786 MB.

| Dimension | Component | Posts | Labels | Abstain | Raw max abs diff |
|---|---|---|---|---|---|
| category | C1 | 16,310 | 100% | 100% | 3.3e-06 |
| subcategory | C1 | 16,082 | 100% | 100% | 3.3e-06 |
| subject_tags | C1 | 8,052 | 100% | – | 3.6e-06 |
| editorial_format | C1 | 9,578 | 100% | – | 4.5e-06 |
| intent | C1 | 14,493 | 100% | 100% | 3.2e-06 |
| commercial_intent | A | 16,215 | 100% | 100% | 1.7e-06 |
| language | A | 16,310 | 100% | 100% | 1.3e-07 |

Category reference: S2 on the stored C1 subcategory scores; 228 posts without stored scores use the unmerged v1 C1.

**Reproduction without peft (`--no-peft`)**: Python 3.12.16, peft loaded: False, peft importable: False; 24.4 ms per post batched; peak RSS 2444 MB.

| Dimension | Component | Posts | Labels | Abstain | Raw max abs diff |
|---|---|---|---|---|---|
| category | C1 | 16,310 | 100% | 100% | 3.3e-06 |
| subcategory | C1 | 16,082 | 100% | 100% | 3.3e-06 |
| subject_tags | C1 | 8,052 | 100% | – | 3.6e-06 |
| editorial_format | C1 | 9,578 | 100% | – | 4.5e-06 |
| intent | C1 | 14,493 | 100% | 100% | 3.2e-06 |
| commercial_intent | A | 16,215 | 100% | 100% | 1.7e-06 |
| language | A | 16,310 | 100% | 100% | 1.3e-07 |

Category reference: S2 on the stored C1 subcategory scores; 228 posts without stored scores use the unmerged v1 C1.

**Ghatkopar trace** (synthetic example caption, without peft): category `food_and_cooking` from component **C1** (S2 via subcategory `food_and_cooking__restaurants_and_eating_out`), calibrated confidence 0.918 ≥ τ 0.8301.
