"""Settings of the campaign brief annotation, guide v2.1 (hashed into each run folder's config record)."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.ml.training.matching_experiment.config import APPROVED_LANGUAGE_MAP

# dimension -> (taxonomy kind, minimum, maximum) when not "not_stated"
DIMENSIONS: dict[str, tuple[str, int, int]] = {
    "subcategories": ("subcategory", 1, 3),
    "subject_tags": ("subject_tag", 1, 5),
    "editorial_formats": ("editorial_format", 1, 3),
    "intent": ("intent", 1, 2),
    "commercial_intent": ("commercial_intent", 1, 2),
    "language_groups": ("language", 1, 4),
}


@dataclass(frozen=True)
class PilotConfig:
    """How the pilot sample is drawn: stratified by brief style, declared category and objective."""

    size: int = 20
    seed: str = "campaign-annotation-pilot-v1"
    # Brief styles and the minimum number of pilot campaigns of each; the rest is drawn for cover.
    style_minimums: tuple[tuple[str, int], ...] = (("hinglish", 4), ("minimal", 4), ("bullets", 4), ("formal", 4))
    minimal_words: int = 40  # a brief under this many words is "minimal"
    bullet_lines: int = 3  # at least this many bullet or numbered lines is "bullets"
    hinglish_words: int = 3  # at least this many distinct Hindi function words (Latin) is "hinglish"


@dataclass(frozen=True)
class GoldConfig:
    """The Matching v2 gold brief sample (plan spec section 9): seed, size per split and brief styles."""

    seed: str = "20261201"
    size_by_split: tuple[tuple[str, int], ...] = (("train", 20), ("validation", 15), ("test", 15))
    styles: tuple[str, ...] = ("formal", "bullets_casual", "hinglish", "minimal")
    splits_sha256: str = "6a159db8ec6a5e874665e6468297567c2faf42d1510023ff723c065999d444e8"  # splits_v1.json (v1)
    # Test gold campaigns are drawn from the test campaigns with v1 human pair labels (keys only), so RQ5 can be
    # scored on them; train and validation campaigns all have v1 labels.
    test_label_sources: tuple[str, ...] = ("pairs-v1-human", "pairs-v2-human-adj")
    # The gold brief sheet (Rule H, N03): a new version needs a new sheet id.
    sheet_id: str = "gold_briefs_v1"
    sheet_seed: str = "gold-briefs-sheet-v1"
    sheets_dir: str = ".local/evidence/matching_v2/gold/sheets"
    # RQ1 (P1-B) compares the gold marks with the campaign fields fixed in N01.
    annotation_run: str = "annotation_v2_1_20261201T071417Z_d02155fc"


@dataclass(frozen=True)
class AnnotationConfig:
    """The whole task's settings."""

    guide_file: str = "docs/ml/matching-v2/CAMPAIGN_ANNOTATION_GUIDE_v2_1.md"
    schema_file: str = "docs/ml/matching-v2/campaign_annotation_v2.schema.json"
    evidence_dir: str = ".local/evidence/matching_v2/campaign_annotation"
    quote_max: int = 100
    inferred_max: int = 120
    notes_max: int = 300
    conflict_max: int = 200
    term_max: int = 60
    deal_type_max_confidence: float = 0.5
    # M36 approved ISO-code -> language-group map; its hinglish part is not used (guide v2, section 4).
    language_map: tuple[tuple[str, tuple[str, ...]], ...] = APPROVED_LANGUAGE_MAP
    # Batch 0 = the pilot campaigns; the rest in batches of about this size, in seeded order.
    batch_size: int = 51
    batch_seed: str = "campaign-annotation-batches-v2"
    annotator: str = "Claude Opus 5.5 (claude-opus-5-5) via Claude Code"
    pilot: PilotConfig = field(default_factory=PilotConfig)
    gold: GoldConfig = field(default_factory=GoldConfig)
