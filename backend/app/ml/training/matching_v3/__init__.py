"""Matching v3 (plan spec `docs/ml/matching-v3/MATCHING_V3_PLAN_SPEC.md`): content-first matching, experiment code.

Production never imports this package. It reads v1 / v2 files and the local database (read-only) and writes to private
run folders under `.local/evidence/matching_v3`.
"""
