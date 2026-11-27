"""The brand train / validation / test split (brand_profiles.ml_split, 0018), restored from the
data freeze's splits_v1.json.

`plan` is read-only. `assign` writes it once; it is refused while any brand has a split or while
a campaign's brand disagrees with the file. Only `reset`, an explicit confirmed operator step,
clears it. Mirrors the creator split service of 0016.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.ml import brand_split as bs
from app.repositories.brand_split_repo import BrandSplitRepository


class BrandSplitAlreadyAssignedError(RuntimeError):
    pass


class BrandSplitMismatchError(RuntimeError):
    pass


class BrandSplitService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = BrandSplitRepository(db)

    def plan(
        self, splits_file: str | Path, expected_sha256: str | None = bs.FREEZE_SPLITS_SHA256
    ) -> tuple[bs.FreezeSplits, bs.SplitPlan]:
        freeze = bs.load(splits_file, expected_sha256)
        return freeze, bs.plan(freeze, self.repo.brand_ids(), self.repo.campaign_brands())

    def _creators(self, freeze: bs.FreezeSplits) -> bs.CreatorSplitPlan:
        return bs.creator_split(freeze, self.repo.creator_splits(), self.repo.creator_reach())

    def analyze(
        self, splits_file: str | Path, expected_sha256: str | None = bs.FREEZE_SPLITS_SHA256
    ) -> dict[str, Any]:
        freeze, p = self.plan(splits_file, expected_sha256)
        return {
            **bs.report(freeze, p),
            "creators": bs.creator_report(freeze, self._creators(freeze)),
            "already_assigned": len(self.repo.assigned()),
        }

    def assign(
        self,
        splits_file: str | Path,
        expected_sha256: str | None = bs.FREEZE_SPLITS_SHA256,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Brands once (frozen); creators revised to the v2 70 / 15 / 15 rule. One transaction."""
        existing = self.repo.assigned()
        if existing:
            raise BrandSplitAlreadyAssignedError(
                f"{len(existing)} brands already have a split; it is frozen"
            )
        freeze, p = self.plan(splits_file, expected_sha256)
        if not p.ok:
            raise BrandSplitMismatchError(
                f"{len(p.campaign_mismatches)} campaigns are not in their brand's freeze split"
            )
        c = self._creators(freeze)
        at = now or datetime.now(UTC)
        try:
            written = self.repo.write(p.assignment, at)
            if written != len(p.assignment):
                raise RuntimeError(f"wrote {written} of {len(p.assignment)} rows")
            creators_written = self.repo.write_creator_splits(c.changes, at)
            if creators_written != len(c.changes):
                raise RuntimeError(f"wrote {creators_written} of {len(c.changes)} creator rows")
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {
            **bs.report(freeze, p),
            "creators": bs.creator_report(freeze, c),
            "written": written,
            "creators_written": creators_written,
            "creator_manifest": {
                "rule": bs.CREATOR_SEED,
                "applied_at": at.isoformat(),
                "changes": [
                    {"creator_id": cid, "before": b, "after": a}
                    for cid, (b, a) in sorted(c.changes.items())
                ],
            },
        }

    def restore_creators(self, manifest: dict[str, Any], *, dry_run: bool = True) -> dict[str, Any]:
        """Undo a creator revision: back to `before` where the row still holds `after`."""
        rows = manifest.get("changes") or []
        current = self.repo.creator_splits()
        changed = [r["creator_id"] for r in rows if current.get(r["creator_id"]) != r["after"]]
        report = {"rows": len(rows), "changed_since": len(changed), "restored": 0}
        if changed or dry_run:
            return report
        try:
            report["restored"] = self.repo.write_creator_splits(
                {r["creator_id"]: (r["after"], r["before"]) for r in rows}, datetime.now(UTC)
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return report

    def show(self) -> dict[str, Any]:
        assigned = self.repo.assigned()
        counts = {s: sum(1 for v in assigned.values() if v == s) for s in bs.SPLITS}
        return {
            "split_name": bs.SPLIT_NAME,
            "counts": counts,
            "matches_freeze_counts": counts == bs.FREEZE_BRAND_COUNTS,
            "brands_without_split": len(self.repo.brand_ids()) - len(assigned),
            "creators_by_split": self.repo.creator_split_counts(),
            "pair_labels_by_source_and_split": self.repo.labels_by_split(),
        }

    def test_only_creators(
        self, splits_file: str | Path, expected_sha256: str | None = bs.FREEZE_SPLITS_SHA256
    ) -> list[str]:
        return sorted(bs.load(splits_file, expected_sha256).test_only_creators)

    def export(self, split: str) -> list[str]:
        if split not in bs.SPLITS:
            raise ValueError(f"split must be one of {bs.SPLITS}")
        return sorted(bid for bid, s in self.repo.assigned().items() if s == split)

    def reset(self) -> int:
        try:
            cleared = self.repo.clear()
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return cleared
