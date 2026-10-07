"""Creator service: profile, preferences, rate card, availability, representation rebuild.

Planned contents:
- create_profile / update_profile
- compute_completeness
- set_preferences / replace_rate_card / set_availability
- rebuild_representation

Layer rule: services coordinate repositories and own transactions; no raw SQL or FastAPI imports.
"""
