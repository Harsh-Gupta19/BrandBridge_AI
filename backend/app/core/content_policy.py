"""One place for the content-intelligence rules shared by summaries, clusters and matching.

Change a value here and every consumer follows; the summary records POLICY_VERSION so a changed
rule makes old summaries stale.
"""

POLICY_VERSION = "content-policy-v1"

# The single encoder for Output01 and search (byte-identical weights checked 21 Nov 2026,
# model.safetensors SHA-256 1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477).
ENCODER_NAME = "intfloat/multilingual-e5-small"
ENCODER_REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"

# A content area (summary evidence and cluster) needs at least this share of the creator's
# completed Output01 posts and at least this many posts; at most MAX_AREAS are kept.
MIN_SHARE = 0.10
MIN_POSTS = 3
MAX_AREAS = 4
# Below this many completed Output01 posts there is too little evidence for matching.
MIN_COMPLETED_POSTS = 10
# Categories that never form a content area.
EXCLUDED_CATEGORIES = frozenset({"unclear"})

# Which model rows matching may read: "active" in the product; experiments pass model ids.
PRODUCT_MODEL_STATUS = "active"
