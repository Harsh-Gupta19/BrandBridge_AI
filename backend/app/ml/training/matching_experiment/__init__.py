"""Matching experiment (docs/ml/matching-experiment/): dataset, judge and evaluation code.

Experiment code only: it may import production code (app.services, app.core.matching); production
never imports it. Production-bound changes live in new files or separate [prod] commits that are
off by default. Outputs with per-pair rows stay in .local/evidence/matching_experiment/ (git-ignored);
committed files hold aggregates only.
"""
