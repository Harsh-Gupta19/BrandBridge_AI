"""Search source text, actor lookups and vector storage SQL. No commits or encoding."""

from dataclasses import dataclass
from uuid import UUID, uuid4

import numpy as np
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.orm import Session

from app.core.taxonomy import normalise, resolve
from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.enums import BrandProductStatus, CampaignStatus
from app.models.search_representation import BrandRepresentation, CampaignRepresentation
from app.schemas.search import SearchDocument, SearchKind


def _text(*parts: object) -> str:
    """Readable field values, not raw JSON or empty placeholders."""
    lines = []
    for part in parts:
        if isinstance(part, (list, tuple)):
            part = ", ".join(str(item) for item in part if item)
        if part:
            lines.append(" ".join(str(part).split()))
    return "\n".join(dict.fromkeys(lines))


def _category_names(values: object) -> list[str]:
    """Stored category values as taxonomy display names ("Beauty & personal care / Skincare"),
    never raw ids or legacy words. A value with no taxonomy reading is kept as written."""
    if isinstance(values, str):
        values = [values]
    names: list[str] = []
    for value in values or []:
        ref = normalise.normalise_category(value, list(values))
        name = normalise.display_name(ref.id) if ref is not None else str(value or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def _name(ref: normalise.TaxonomyRef | None, stored: object) -> str | None:
    return normalise.display_name(ref.id) if ref is not None else (stored or None)


class SearchRepository:
    def __init__(self, db: Session):
        self.db = db

    def actor_user_id(self, kind: SearchKind, entity_id: UUID) -> UUID | None:
        model = BrandProfile if kind == SearchKind.BRAND else CreatorProfile
        if kind == SearchKind.CAMPAIGN:
            return self.db.scalar(
                select(BrandProfile.user_id)
                .join(Campaign, Campaign.brand_profile_id == BrandProfile.id)
                .where(Campaign.id == entity_id)
            )
        return self.db.scalar(select(model.user_id).where(model.id == entity_id))

    def documents(
        self, *, kinds: set[SearchKind] | None = None,
        entity_ids: set[tuple[SearchKind, UUID]] | None = None,
    ) -> list[SearchDocument]:
        def scope(kind, column):
            if kinds is not None and kind not in kinds:
                return False
            if entity_ids is None:
                return True
            return column.in_([entity_id for item_kind, entity_id in entity_ids
                               if item_kind == kind])

        docs = []
        # Brand private contact/billing fields are never selected or embedded.
        brands = self.db.execute(
            select(
                BrandProfile.id, BrandProfile.brand_name, BrandProfile.description,
                BrandProfile.industry, BrandProfile.vertical,
            ).where(BrandProfile.is_discoverable.is_(True),
                    scope(SearchKind.BRAND, BrandProfile.id))
        ).all()
        brand_ids = [row.id for row in brands]
        products = self.db.execute(
            select(BrandProduct).where(
                BrandProduct.brand_id.in_(brand_ids),
                BrandProduct.status == BrandProductStatus.ACTIVE,
            ).order_by(BrandProduct.id)
        ).scalars().all()
        product_text: dict[UUID, list[str]] = {}
        for product in products:
            product_text.setdefault(product.brand_id, []).append(
                _text(product.name, product.description, product.category)
            )
        verticals = self._vertical_names(brands)
        for row in brands:
            docs.append(SearchDocument(
                kind=SearchKind.BRAND, id=row.id, title=row.brand_name,
                # Keep the brand name in the display/keyword title, not the embedding input.
                text=_text(row.description, row.industry, verticals.get(row.id),
                           *product_text.get(row.id, [])),
            ))

        campaigns = self.db.execute(
            select(Campaign, CampaignRequirement, BrandProfile.brand_name, BrandProduct)
            .join(BrandProfile, Campaign.brand_profile_id == BrandProfile.id)
            .outerjoin(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
            .outerjoin(BrandProduct, BrandProduct.id == Campaign.product_id)
            .where(
                Campaign.status == CampaignStatus.PUBLISHED,
                Campaign.is_discoverable.is_(True),
                BrandProfile.is_discoverable.is_(True),
                CampaignRequirement.confirmed_at.is_not(None),
                scope(SearchKind.CAMPAIGN, Campaign.id),
            ).order_by(Campaign.id)
        ).all()
        for campaign, requirements, brand_name, product in campaigns:
            docs.append(SearchDocument(
                kind=SearchKind.CAMPAIGN, id=campaign.id, title=campaign.title,
                brand_id=campaign.brand_profile_id,
                text=_text(
                    campaign.title, campaign.brief or campaign.raw_brief, campaign.objective,
                    _name(resolve.campaign_category(
                        requirements.category, requirements.preferred_categories,
                        [campaign.title, campaign.brief or campaign.raw_brief,
                         product.name if product else None,
                         product.category if product else None],
                    ), requirements.category),
                    _category_names(requirements.preferred_categories), brand_name,
                    product.name if product else None,
                    product.description if product else None,
                    product.category if product else None,
                ),
            ))

        profiles = self.db.execute(
            select(CreatorProfile).where(CreatorProfile.is_discoverable.is_(True),
                                         scope(SearchKind.CREATOR, CreatorProfile.id))
            .order_by(CreatorProfile.id)
        ).scalars().all()
        ids = [profile.id for profile in profiles]
        # A bounded sample per creator, not a LIMIT over the whole content table.
        ranked = select(
            CreatorContentItem.creator_id, CreatorContentItem.caption,
            func.row_number().over(
                partition_by=CreatorContentItem.creator_id,
                order_by=(CreatorContentItem.published_at.desc().nulls_last(),
                          CreatorContentItem.id),
            ).label("position"),
        ).where(
            CreatorContentItem.creator_id.in_(ids),
            CreatorContentItem.caption.is_not(None),
            CreatorContentItem.caption != "",
        ).subquery()
        captions: dict[UUID, list[str]] = {}
        for creator_id, caption in self.db.execute(
            # Preserve the exact 400-character input while avoiding full-caption network payloads.
            select(ranked.c.creator_id, func.substr(ranked.c.caption, 1, 400))
            .where(ranked.c.position <= 10)
            .order_by(ranked.c.creator_id, ranked.c.position)
        ):
            captions.setdefault(creator_id, []).append(caption[:400])
        for profile in profiles:
            docs.append(SearchDocument(
                kind=SearchKind.CREATOR, id=profile.id, title=profile.display_name,
                text=_text(
                    profile.display_name, profile.headline, profile.bio,
                    _category_names(profile.categories), profile.content_topics,
                    *captions.get(profile.id, []),
                ),
            ))
        return sorted(docs, key=lambda doc: (doc.kind.value, str(doc.id)))


    def _vertical_names(self, brands) -> dict[UUID, str | None]:
        """Each brand's vertical as a taxonomy display name. An ambiguous stored word
        ("entertainment") follows the majority of the brand's campaigns (taxonomy/resolve.py)."""
        refs = {row.id: normalise.normalise_category(row.vertical) for row in brands}
        ambiguous = [brand_id for brand_id, ref in refs.items()
                     if ref is not None and ref.needs_confirmation]
        campaigns: dict[UUID, list] = {}
        if ambiguous:
            for brand_id, title, brief, raw_brief, category, preferred in self.db.execute(
                select(Campaign.brand_profile_id, Campaign.title, Campaign.brief,
                       Campaign.raw_brief, CampaignRequirement.category,
                       CampaignRequirement.preferred_categories)
                .join(CampaignRequirement, CampaignRequirement.campaign_id == Campaign.id)
                .where(Campaign.brand_profile_id.in_(ambiguous))
                .order_by(Campaign.id)
            ):
                campaigns.setdefault(brand_id, []).append(
                    resolve.campaign_category(category, preferred, [title, brief or raw_brief])
                )
        return {
            row.id: _name(
                resolve.brand_vertical(row.vertical, campaigns.get(row.id, []))
                if row.id in ambiguous else refs[row.id],
                row.vertical,
            )
            for row in brands
        }


# ---- Stored representation versions and vectors -------------------------------

TABLES = {
    SearchKind.CREATOR: (CreatorRepresentation, "creator_id", "overall_embedding", CreatorProfile),
    SearchKind.BRAND: (BrandRepresentation, "brand_id", "embedding", BrandProfile),
    SearchKind.CAMPAIGN: (CampaignRepresentation, "campaign_id", "embedding", Campaign),
}


@dataclass(frozen=True)
class StoredRepresentation:
    version: str
    vector: np.ndarray


class SearchRepresentationRepository:
    def __init__(self, db: Session):
        self.db = db

    def current(self, docs: list[SearchDocument], role: str = "passage") -> dict:
        result = {}
        for kind, (model, field, vector, _) in TABLES.items():
            ids = [doc.id for doc in docs if doc.kind == kind]
            if not ids:
                continue
            rows = self.db.scalars(select(model).where(
                getattr(model, field).in_(ids), model.is_current.is_(True),
                model.embedding_role == role,
            ))
            for row in rows:
                result[(kind, getattr(row, field))] = StoredRepresentation(
                    row.representation_version, np.asarray(getattr(row, vector), dtype=np.float32)
                )
        return result

    def save(
        self, doc: SearchDocument, *, vector: np.ndarray, version: str, source_hash: str,
        encoder_name: str, encoder_revision: str, recipe: str, role: str = "passage",
    ) -> bool:
        model, field, vector_field, parent = TABLES[doc.kind]
        # Serialize rebuilds for this entity before swapping the partial unique current row.
        self.db.execute(select(parent.id).where(parent.id == doc.id).with_for_update())
        old = self.db.scalar(select(model).where(
            getattr(model, field) == doc.id, model.is_current.is_(True),
            model.embedding_role == role,
        ))
        if old and old.representation_version == version:
            return False
        if old:
            old.is_current = False
            self.db.flush()
        self.db.add(model(**{
            field: doc.id, vector_field: vector.tolist(),
            "source_text": doc.text, "source_hash": source_hash,
            "encoder_name": encoder_name, "encoder_revision": encoder_revision,
            "recipe_version": recipe, "embedding_role": role,
            "representation_version": version, "is_current": True,
        }))
        self.db.flush()
        return True

    def save_many(
        self, rows: list[tuple[SearchDocument, np.ndarray, str]], *, encoder_name: str,
        encoder_revision: str, recipe: str, role: str = "passage", mode: str = "insert",
    ) -> int:
        """``save`` for many documents at once (T5_SEARCH_BULKWRITE), with the same end state.
        Per kind: lock the parents (in id order), read their current rows once, retire the
        changed ones with one UPDATE, then add the new rows with one multi-row INSERT
        (``mode="insert"``) or COPY into a temporary staging table and one INSERT ... SELECT
        (``mode="copy"``). Returns how many documents changed. No commit."""
        changed = 0
        by_kind: dict = {}
        for doc, vector, version in rows:
            by_kind.setdefault(doc.kind, []).append((doc, vector, version))
        for kind, items in by_kind.items():
            model, field, vector_field, parent = TABLES[kind]
            key = getattr(model, field)
            ids = sorted({doc.id for doc, _, _ in items})
            if len(ids) != len(items):
                raise ValueError("save_many: a document appears twice in one group.")
            self.db.execute(
                select(parent.id).where(parent.id.in_(ids)).order_by(parent.id).with_for_update())
            old = {r[1]: (r[0], r[2]) for r in self.db.execute(
                select(model.id, key, model.representation_version).where(
                    key.in_(ids), model.is_current.is_(True), model.embedding_role == role))}
            new = [(doc, vector, version) for doc, vector, version in items
                   if not (doc.id in old and old[doc.id][1] == version)]
            if not new:
                continue
            retire = [old[doc.id][0] for doc, _, _ in new if doc.id in old]
            if retire:
                self.db.execute(update(model).where(model.id.in_(retire)).values(
                    is_current=False).execution_options(synchronize_session=False))
            records = [{
                "id": uuid4(), field: doc.id, vector_field: vector.tolist(),
                "source_text": doc.text, "source_hash": source_hash_of(doc.text),
                "encoder_name": encoder_name, "encoder_revision": encoder_revision,
                "recipe_version": recipe, "embedding_role": role,
                "representation_version": version, "is_current": True,
            } for doc, vector, version in new]
            if mode == "copy":
                self._copy_insert(model, records)
            else:
                self.db.execute(insert(model), records)
            changed += len(new)
        return changed

    def _copy_insert(self, model, records: list[dict]) -> None:
        """COPY the records into a temporary staging table (dropped at commit), then one
        INSERT ... SELECT into ``model``'s table; other columns take the table's defaults."""
        table = model.__table__.name
        stage = f"t5_stage_{table}"
        cols = list(records[0])
        self.db.execute(text(
            f"CREATE TEMP TABLE IF NOT EXISTS {stage} "
            f"(LIKE {table} INCLUDING DEFAULTS) ON COMMIT DROP"))
        raw = self.db.connection().connection.driver_connection
        with raw.cursor() as cur, cur.copy(
                f"COPY {stage} ({', '.join(cols)}) FROM STDIN") as copy:
            for record in records:
                copy.write_row([
                    "[" + ",".join(repr(float(x)) for x in v) + "]" if isinstance(v, list) else v
                    for v in (record[c] for c in cols)])
        names = ", ".join(cols)
        self.db.execute(text(f"INSERT INTO {table} ({names}) SELECT {names} FROM {stage}"))
        self.db.execute(text(f"TRUNCATE {stage}"))


def source_hash_of(text_: str) -> str:
    """sha256 of the source text (app.services.search.source_hash, without the import cycle)."""
    import hashlib

    return hashlib.sha256(text_.encode()).hexdigest()
