# ML-specific instructions

Follow the repository [AGENTS.md](../../../AGENTS.md). For category classification,
read the [working agreement](../../../docs/ml/category_classification_working_agreement.md)
and [methodology](../../../docs/ml/category_classification.md) before implementing.

- Frozen ML data is separate from Supabase: read only; never migrate, modify, rebuild,
  reset, retag or publish it, and never silently fall back to application configuration.
- Exclude protected creators/data from training and tuning; final Test needs an explicit
  request. Keep creator groups isolated and fit learned transforms on Train only.
- Record reproducible dataset/split hashes, seed, config, code revision/dirty status and
  immutable run outputs. Keep data and models outside Git; never expose secrets.
- Keep experimental logic outside API routes. Do not commit, push, deploy or add
  substantial infrastructure unless explicitly requested.

Ordinary Markdown is not automatically loaded. For tasks outside this directory,
explicitly reference the agreement and methodology in the task prompt.

## Preserved completed classification methods

Method 01 and Method 02 are complete and archived; see
`experiments/category_classification/archives/README.md`. Preserve their original
runs, prepared dataset/splits, model files, embedding cache and archive payloads.
Method 02 archive: `method_02_v1_20261112T181414Z_72947b67`; its frozen E5 cache key is
`cbb47bfa6c9ced281a4261123158470d0c6a0c5c83b0f81337cfd783a490ef56`.
Do not overwrite, clean up or regenerate completed artifacts while implementing
Method 03. Give new methods separate configurations, outputs and encoder-specific
cache identities; fine-tuned vectors cannot reuse the frozen E5 cache identity.
Method 03 implementation and final Test evaluation require their own user instructions.

## Method 03 execution boundary

Method 03's XLM-R workflow is now implemented; read
`docs/ml/category_classification_method_03_feasibility.md` and its linked guide.
The authorised task stopped at fixtures, verified input/token audits and disposable
Train-only feasibility. The 8GB Mac failed at AdamW on MPS despite microbatch 1,
512 tokens and gradient checkpointing. No real full baseline/search or selected
Method 03 model exists. Do not automatically launch full training or tuning from
this implementation task. Future explicit execution requires resource revalidation;
CLI full-execution flags do not resolve the observed memory/disk limitations.
The local YAML explicitly permits warnings for unsupported deterministic MPS kernels;
record that policy and never claim bitwise reproducibility or silently change dtype,
length, trainable layers, device or allocator safeguards.
