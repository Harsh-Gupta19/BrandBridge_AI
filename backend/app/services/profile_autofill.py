"""Write the posts' categories and topics into the creator's own profile fields
(app/ml/content/profile_autofill.py has the rules).

Called (no commit; the caller commits) when:
* the content worker refreshes a creator's model summary (ContentSignalsService.refresh_creator);
* the creator adds or removes a category on the graph (CreatorContentAnalysisService.save_edits);
* connecting an account re-reads the posts (CreatorService._after_import): the fallback from the
  older caption analysis while no model summary exists.

Profiles in an ml_split group (the imported evaluation creators) are left as imported: their
stated categories and topics are part of the train / validation / test data. Only the test
accounts in CONTENT_AUTOFILL_SPLIT_EMAILS are filled like real creators.
"""

from __future__ import annotations

import re
from functools import cache

from sqlalchemy import select
from sqlalchemy.orm import object_session
from sqlalchemy.orm.attributes import flag_modified

from app.core import taxonomy
from app.core.config import get_settings
from app.core.taxonomy.normalise import normalise_category
from app.ml.content.profile_autofill import AUTOFILL_KEY, autofill, topic_key
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.user import User

_HASHTAG = re.compile(r"#(\w+)", re.UNICODE)


def _category_id(word: str) -> str | None:
    """An older analysis word (food, fitness) -> its category id; None when ambiguous/unknown."""
    if word in taxonomy.ids("category"):
        return word
    ref = normalise_category(word)
    return None if ref is None or ref.needs_confirmation else ref.id


@cache
def _topic_names() -> dict[str, str]:
    return {t["id"]: t["name"] for t in taxonomy.load()["terms"] if t["kind"] == "subject_tag"}


def _fillable(profile: CreatorProfile) -> bool:
    if profile.ml_split is None:
        return True
    allowed = {e.strip().lower()
               for e in get_settings().content_autofill_split_emails.split(",") if e.strip()}
    db = object_session(profile)
    owner = db.get(User, profile.user_id) if db is not None and allowed else None
    return owner is not None and (owner.email or "").lower() in allowed


def _post_hashtags(profile: CreatorProfile) -> set[str]:
    """The hashtags of the creator's posts (stored list and caption), as topic keys."""
    db = object_session(profile)
    if db is None:
        return set()
    tags: set[str] = set()
    for caption, metrics in db.execute(
            select(CreatorContentItem.caption, CreatorContentItem.metrics_json)
            .where(CreatorContentItem.creator_id == profile.id)):
        tags.update(topic_key(str(t)) for t in (metrics or {}).get("hashtags") or [])
        tags.update(topic_key(t) for t in _HASHTAG.findall(caption or ""))
    return tags


def apply_autofill(profile: CreatorProfile) -> bool:
    """Update profile.categories / content_topics from the posts; True when anything changed."""
    if not _fillable(profile):
        return False
    analysis = dict(profile.content_analysis or {})
    categories, topics, record = autofill(profile.categories or [], profile.content_topics or [],
                                          analysis, _topic_names(), _category_id,
                                          post_hashtags=_post_hashtags(profile))
    changed = (categories != list(profile.categories or [])
               or topics != list(profile.content_topics or []))
    if record != (analysis.get(AUTOFILL_KEY) or {}):
        analysis[AUTOFILL_KEY] = record
        profile.content_analysis = analysis
        flag_modified(profile, "content_analysis")
    if changed:
        profile.categories = categories
        profile.content_topics = topics
    return changed
