# Category classification working agreement

Status: documentation only; no extraction, training, evaluation or production integration
is implemented by this agreement. Established 12 November 2026.

## Authority and loading in future sessions

Follow the root [AGENTS.md](../../AGENTS.md) and applicable nested instructions first.
This document is the authoritative engineering, protection and reproducibility agreement
for caption category classification. The [methodology](category_classification.md) owns
the experiment/data protocol; the [experiment guide](../../experiments/category_classification/README.md)
owns configuration and output navigation. Link to these rather than duplicating rules.

Ordinary Markdown is not automatically loaded by Codex. Future task prompts should say:

> Before implementing category classification, read the applicable AGENTS.md files,
> docs/ml/category_classification_working_agreement.md and
> docs/ml/category_classification.md, and follow the experiment guide they link to.

The ML-specific [AGENTS.md](../../backend/app/ml/AGENTS.md) points here for work under
that directory; explicitly include the sentence above for tasks elsewhere, including
scripts, notebooks and experiment configurations.

## Engineering standards

- Write maintainable Python with clear names, appropriate type hints, cohesive functions
  and useful docstrings. Comments explain reasoning and non-obvious assumptions.
- Use explicit configuration and actionable errors. Validate inputs and report exclusions;
  never silently drop records or silently change data sources.
- Reuse existing helpers after inspecting their behavior. Avoid unnecessary dependencies,
  unrelated refactors and infrastructure additions. Preserve existing application contracts.
- Keep research outside production API routes. Notebooks support exploration; scripts
  must reproduce reported experiments. Do not treat scaffolded modules as working code.
- No commits, pushes, deployments, shared database changes or substantial infrastructure
  additions unless explicitly requested. Record the actual revision and dirty-tree state.
- Never expose credentials or secrets in code, prompts, logs, manifests or documentation.

## Data protection

Use only the separate frozen ML source described in the methodology. Never migrate,
modify, rebuild, reset, retag or publish it. Keep gold/human-reviewed data separate.
ML configuration must never silently fall back to the application's `DATABASE_URL` or
Supabase. Explicitly configured database access must use the read-only ML account;
verified frozen Parquet exports are an existing alternative.

Do not invent labels for unlabelled captions or assume labels are human-reviewed.
Preserve `test_only` creators for final evaluation. Do not train or tune on test campaigns
or `eval/pair_labels.json`. No final Test evaluation until explicitly requested.

## Reproducibility and storage

Each run has a unique ID and an immutable output directory: fail on collision rather
than overwrite. Record configuration, seed, dataset/split versions and hashes, source
snapshot identity, code revision and dirty status, dependency versions, hardware and
execution commands. Record warnings, convergence status and failures as well as successes.
Save selected preprocessing, model parameters and the exact label mapping.

Use configurable persistent storage; do not rely on temporary directories. Keep datasets,
caption-bearing predictions, models and large generated outputs out of Git, including
notebook outputs that disclose captions. Track code, configurations, documentation and
small reviewed aggregate summaries. The experiment guide defines output formats.

## Verification for future implementation

Meaningfully test creator/linked-account split isolation, protected-data exclusion,
Train-only feature fitting, metrics, pipeline save/load and prediction consistency.
Ordinary unit tests use small fixtures without database access, external APIs or large
model downloads. Run applicable backend tests and Ruff for changed code; do not run
unrelated frontend checks for offline ML-only work.

For documentation-only changes, check links, file references and consistency. Do not
run extraction, training, evaluation or unrelated application tests.

## Existing conventions and resolved differences

[experiments/README.md](../../experiments/README.md) and its template describe campaign
ranking (including ranking metrics), not this caption task. Preserve them; use the
classification-specific protocol and configuration fields linked above.

That guide says “Commit first.” This agreement does not authorize a commit: capture the
revision and dirty status, and wait for explicit user instructions before committing.
Its all-creator candidate-pool examples apply to ranking, not permission to train a
caption classifier on protected creators. Higher-level repository rules remain in force.
