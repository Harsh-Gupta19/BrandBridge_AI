"""Matching v2 (plan spec `docs/ml/matching-v2/MATCHING_V2_PLAN_SPEC.md`): experiment code, files only.

Production never imports this package. It reads the v1 matching experiment's files (NEW bundle predictions, base-e5
post vectors, v1 category clusters) and writes to private run folders under `.local/evidence/matching_v2`.
"""
