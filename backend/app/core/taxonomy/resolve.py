"""Read-time resolution of a campaign's category and a brand's vertical. No data is changed.

Only an ambiguous stored word (``entertainment``) needs this; every other value is already one
reading. In order:

    a) the campaign's preferred categories (``source = "preferred"``);
    b) else the brief reader on the campaign's brief, title and product: the option its words
       point at most (``source = "brief"``);
    c) else the crosswalk default, film_and_tv (``source = "default"``).

A brand takes the majority of its campaigns' resolved categories, else the default.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from app.core.taxonomy import brief_words, normalise
from app.core.taxonomy.normalise import TaxonomyRef


def campaign_category(category: object, preferred: Iterable[object] | None = (),
                      texts: Iterable[str | None] = ()) -> TaxonomyRef | None:
    """The campaign's category as one taxonomy reading, with where it came from."""
    hints = list(preferred or ())
    ref = normalise.normalise_category(category, hints)
    if ref is None or not ref.needs_confirmation:
        return ref
    text = "\n".join(t for t in texts if t)
    counts = Counter(
        m.category_id for m in brief_words.read_categories(text, limit=len(ref.options) + 8)
        if m.category_id in ref.options
    ) if text else Counter()
    if counts:
        best = max(counts.values())
        winner = next(o for o in ref.options if counts[o] == best)
        return TaxonomyRef(winner, None, ref.legacy_value, source="brief")
    return TaxonomyRef(ref.category_id, None, ref.legacy_value, source="default")


def brand_vertical(vertical: object, campaigns: Iterable[TaxonomyRef | None]) -> TaxonomyRef | None:
    """The brand's vertical; an ambiguous one follows the majority of its campaigns."""
    return normalise.resolve_vertical(vertical, campaigns)
