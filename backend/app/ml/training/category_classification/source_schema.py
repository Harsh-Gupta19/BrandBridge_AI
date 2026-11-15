"""Shared caption-only read schema; no database driver or application configuration."""

FIELDS = {
    "public.creator_content_items": {
        "id",
        "creator_id",
        "caption",
        "metrics_json",
        "data_provenance",
    },
    "splits.creator_role": {"creator_id", "role"},
    "public.creator_profiles": {"id", "user_id"},
}
