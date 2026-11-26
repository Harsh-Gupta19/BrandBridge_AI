# Content understanding config

Versioned, reviewed inputs for caption cleaning. A file name carries its version, so a change
means a new file (`_v2`), not an edit in place. Each run records the SHA-256 of the files it used.

| File | Purpose |
|---|---|
| `brandbridge_taxonomy_v1_1_draft_defs_d1.json` | Taxonomy v1.1-draft with definitions d1, pinned by SHA-256 in `taxonomy.py`; ids, kinds, parents and order identical to production |
| `link_domains_v1.yaml` | Link domains and the group each one maps to (to be added) |
| `hashtag_stoplist_v1.json` | Hashtags removed before encoding (to be added) |
