# Content understanding config

Versioned, reviewed inputs for caption cleaning. A file name carries its version, so a change
means a new file (`_v2`), not an edit in place. Each run records the SHA-256 of the files it used.

| File | Purpose |
|---|---|
| `link_domains_v1.yaml` | Link domains and the group each one maps to (to be added) |
| `hashtag_stoplist_v1.json` | Hashtags removed before encoding (to be added) |
