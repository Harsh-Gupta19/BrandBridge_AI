"""Model C: the pinned e5-small fine-tuned multi-task (Phase 4).

C1 = LoRA on attention q, k, v, o (base frozen); C2 = top 4 layers unfrozen; C3 = full fine-tune.
Heads: category 14, subcategory 74 (child-restricted training, p(cat)·p(sub|cat) inference),
subject tags (sigmoid), editorial format (sigmoid, top 2), intent 6, commercial intent 4.
No language head. The pinned encoder folder used for matching/search is only ever read.
"""

HEADS = (
    "category",
    "subcategory",
    "subject_tags",
    "editorial_format",
    "intent",
    "commercial_intent",
)
