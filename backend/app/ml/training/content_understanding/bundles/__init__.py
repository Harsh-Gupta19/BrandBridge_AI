"""Model bundles of the selected systems (record v1) and one local loader (D187-D190).

- `components`: A's fitted parts saved as plain arrays (vocabularies, idf, coefficients, scalers),
  applied with NumPy, so a bundle does not depend on the scikit-learn version that fitted it.
- `export_a`: refits A from the record's configs on Colab (as Phase 9 did) and saves the parts.
- `assemble`: builds the three bundles (output01 composite, commercial_intent, language), each
  with a manifest and SHA256SUMS.
- `predict`: caption -> preprocess_v2 -> components -> rules -> calibration -> abstain -> D141
  rules -> 7 final labels, with every intermediate output for tracing.

Research code: nothing here is registered as a model version or wired to the worker.
"""
