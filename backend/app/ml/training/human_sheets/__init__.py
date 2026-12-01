"""Human annotation sheets (Rule H, Matching v2 N03): a self-contained HTML page per sheet, opened from disk, that
autosaves marks in the browser and exports them as JSON, and an importer that verifies and stores an export.

A sheet is built from a private spec (items with a private `ref` and what the rater sees). Items get opaque keys in a
seeded order; the key -> ref map stays in a private file next to the page, never inside it. A built sheet is never
edited: a new version gets a new sheet id.
"""
