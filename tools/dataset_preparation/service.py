"""Transactional source identity checks, immutable split versions and safe exports."""

import copy
from pathlib import Path
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from tools.caption_classifier import core
from tools.caption_classifier.datasets import lock, person, title

from . import logic


class Preparation:
    def __init__(self, engine):
        self.engine = engine

    def _sources(self, s, dataset_id, reference_id):
        from tools.caption_classifier.models import (
            Dataset,
            DatasetItem,
            ReferenceLabel,
            ReferenceSet,
        )

        d = s.get(Dataset, UUID(dataset_id))
        r = s.get(ReferenceSet, UUID(reference_id))
        if d is None or r is None or r.dataset_id != d.id:
            raise ValueError("Choose a reference belonging to this dataset")
        items = list(
            s.scalars(
                sa.select(DatasetItem)
                .where(DatasetItem.dataset_id == d.id)
                .order_by(DatasetItem.post_id)
            )
        )
        posts = []
        for i in items:
            p = copy.deepcopy(i.snapshot)
            if (
                p.get("post_id") != i.post_id
                or p.get("caption") != i.caption
                or core.caption_hash(i.caption) != i.caption_hash
            ):
                raise ValueError("Stored dataset snapshot identity mismatch")
            p["caption_sha256"] = i.caption_hash
            posts.append(p)
        labels = [
            dict(
                post_id=x.post_id,
                caption_sha256=x.caption_hash,
                dimension=x.dimension,
                labels=sorted(x.labels),
                provenance=x.provenance,
            )
            for x in s.scalars(
                sa.select(ReferenceLabel)
                .where(ReferenceLabel.reference_id == r.id)
                .order_by(ReferenceLabel.post_id, ReferenceLabel.dimension)
            )
        ]
        data = {
            "dataset": dict(
                dataset_id=str(d.id),
                dataset_hash=d.content_hash,
                name=d.name,
                source_kind=d.source_kind,
                source_info=d.source_info,
                label_schema=d.label_schema,
                posts=posts,
            ),
            "reference": dict(
                id=str(r.id),
                version=r.version,
                name=r.name,
                reference_hash=r.reference_hash,
                options=r.options,
                coverage=r.coverage,
                source_reviews=r.source_reviews,
            ),
            "labels": labels,
        }
        logic.validate_sources(data)
        # Reconstruct the original reference fingerprint using its creation ordering.
        original_labels = [
            dict(
                post_id=x.post_id,
                caption_sha256=x.caption_hash,
                dimension=x.dimension,
                labels=x.labels,
                provenance=x.provenance,
            )
            for x in s.scalars(sa.select(ReferenceLabel).where(ReferenceLabel.reference_id == r.id))
        ]
        by_key = {(x["post_id"], x["dimension"]): x for x in original_labels}
        ordered = [
            by_key[(p["post_id"], dim)]
            for dim in core.DESCRIPTIONS
            for i in sorted(items, key=lambda i: i.ordinal)
            for p in [i.snapshot]
            if (p["post_id"], dim) in by_key
        ]
        actual = core.digest(
            {"labels": ordered, "options": r.options, "dataset_hash": d.content_hash}
        )
        if actual != r.reference_hash:
            raise ValueError("Frozen reference hash mismatch")
        return copy.deepcopy(data)

    def sources(self, dataset_id, reference_id):
        with Session(self.engine) as s, s.begin():
            lock(s, "dataset-preparation:" + dataset_id)
            return self._sources(s, dataset_id, reference_id)

    def preview(self, dataset_id, reference_id, ratios=(0.7, 0.15, 0.15), seed=42):
        return logic.preview(self.sources(dataset_id, reference_id), ratios, seed)

    def save(self, dataset_id, reference_id, proposed, name, operator):
        from .models import Membership, Split

        name, operator = title(name), person(operator)
        with Session(self.engine) as s, s.begin():
            # One writer per dataset serializes versions and idempotency checks.
            lock(s, "dataset-preparation:" + dataset_id)
            from tools.caption_classifier.models import (
                Dataset,
                DatasetItem,
                ReferenceLabel,
                ReferenceSet,
            )

            # Lock the frozen source rows until commit, including protection against
            # direct edits. Later legitimate annotation edits do not change references.
            for model, condition in (
                (Dataset, Dataset.id == UUID(dataset_id)),
                (DatasetItem, DatasetItem.dataset_id == UUID(dataset_id)),
                (ReferenceSet, ReferenceSet.id == UUID(reference_id)),
                (ReferenceLabel, ReferenceLabel.reference_id == UUID(reference_id)),
            ):
                list(s.scalars(sa.select(model).where(condition).with_for_update()))
            data = self._sources(s, dataset_id, reference_id)
            if logic.fingerprint(data) != proposed["fingerprint"]:
                raise ValueError("Stale preview: dataset/reference changed. Preview again.")
            settings = proposed["settings"]
            if settings["algorithm"] != logic.ALGORITHM:
                raise ValueError("Unsupported algorithm version")
            actual = logic.preview(data, settings["ratios"], settings["seed"])
            if not actual["feasible"]:
                raise ValueError("; ".join(actual["warnings"]))
            if actual != proposed:
                raise ValueError("Preview was modified; regenerate it")
            request = core.digest(
                {
                    "dataset_id": dataset_id,
                    "reference_id": reference_id,
                    "fingerprint": actual["fingerprint"],
                    "settings": settings,
                    "name": name,
                }
            )
            old = s.scalar(sa.select(Split).where(Split.request_hash == request))
            if old:
                return {"id": str(old.id), "version": old.version, "reused": True}
            version = (
                s.scalar(
                    sa.select(sa.func.max(Split.version)).where(
                        Split.dataset_id == UUID(dataset_id)
                    )
                )
                or 0
            ) + 1
            report = {k: v for k, v in actual.items() if k not in ("membership", "group_ids")}
            report["membership_hash"] = core.digest(
                {"membership": actual["membership"], "group_ids": actual["group_ids"]}
            )
            split = Split(
                dataset_id=UUID(dataset_id),
                reference_id=UUID(reference_id),
                version=version,
                name=name,
                request_hash=request,
                source_fingerprint=actual["fingerprint"],
                settings=settings,
                report=report,
                created_by=operator,
            )
            s.add(split)
            s.flush()
            s.add_all(
                [
                    Membership(
                        split_id=split.id,
                        post_id=pid,
                        partition=part,
                        group_id=actual["group_ids"][pid],
                    )
                    for pid, part in sorted(actual["membership"].items())
                ]
            )
            s.flush()
            return {"id": str(split.id), "version": version, "reused": False}

    def list(self, dataset_id):
        from .models import Split

        with Session(self.engine) as s:
            return [
                dict(
                    id=str(x.id),
                    version=x.version,
                    name=x.name,
                    reference_id=str(x.reference_id),
                    settings=x.settings,
                    operator=x.created_by,
                    created_at=str(x.created_at),
                )
                for x in s.scalars(
                    sa.select(Split)
                    .where(Split.dataset_id == UUID(dataset_id))
                    .order_by(Split.version.desc())
                )
            ]

    def load(self, split_id):
        from .models import Membership, Split

        with Session(self.engine) as s, s.begin():
            x = s.get(Split, UUID(split_id))
            if x is None:
                raise ValueError("Split not found")
            data = self._sources(s, str(x.dataset_id), str(x.reference_id))
            if logic.fingerprint(data) != x.source_fingerprint:
                raise ValueError("Saved split source fingerprint mismatch")
            rows = list(s.scalars(sa.select(Membership).where(Membership.split_id == x.id)))
            membership = {m.post_id: m.partition for m in rows}
            group_ids = {m.post_id: m.group_id for m in rows}
            logic.validate_membership(data, membership, group_ids)
            if (
                core.digest({"membership": membership, "group_ids": group_ids})
                != x.report["membership_hash"]
            ):
                raise ValueError("Saved membership hash mismatch")
            result = copy.deepcopy(x.report)
            result.update(
                membership=membership,
                group_ids=group_ids,
                split_id=str(x.id),
                version=x.version,
                name=x.name,
                created_by=x.created_by,
                created_at=str(x.created_at),
            )
            return data, result

    def export(self, split_id, directory):
        data, split = self.load(split_id)
        return export_files(data, split, directory)


def export_files(data, split, directory):
    from .report import write_report

    logic.validate_membership(data, split["membership"], split["group_ids"])
    root = Path(directory)
    # Refuse mixing an export with another version's files or stale results.
    root.mkdir(parents=True, exist_ok=False)
    for folder in ("model_inputs", "references", "training"):
        (root / folder).mkdir()
    metadata = {
        "dataset_id": data["dataset"]["dataset_id"],
        "dataset_hash": data["dataset"]["dataset_hash"],
        "reference_id": data["reference"]["id"],
        "reference_hash": data["reference"]["reference_hash"],
        "split_id": split["split_id"],
        "split_version": split["version"],
        "source_fingerprint": split["fingerprint"],
    }
    refs = {(r["post_id"], r["dimension"]): r for r in data["labels"]}
    training = []
    for partition in logic.PARTITIONS:
        posts = [
            p for p in data["dataset"]["posts"] if split["membership"][p["post_id"]] == partition
        ]
        # Explicit whitelist: never copy snapshots, notes, labels or biographies.
        inputs = [{k: p[k] for k in ("post_id", "caption", "caption_sha256")} for p in posts]
        # Reference identity belongs to manifests/answer keys, not inference input.
        input_meta = {
            k: v for k, v in metadata.items() if k not in ("reference_id", "reference_hash")
        }
        core.write_json(
            root / "model_inputs" / f"{partition}.json",
            dict(input_meta, partition=partition, posts=inputs),
        )
        answers = []
        for p in posts:
            labels = {
                d: refs[(p["post_id"], d)]["labels"] if (p["post_id"], d) in refs else None
                for d in core.DESCRIPTIONS
            }
            masks = {d: (p["post_id"], d) in refs for d in core.DESCRIPTIONS}
            answer = {
                "post_id": p["post_id"],
                "caption_sha256": p["caption_sha256"],
                "labels": labels,
                "dimension_available": masks,
                "provenance": {
                    d: refs[(p["post_id"], d)]["provenance"] if masks[d] else []
                    for d in core.DESCRIPTIONS
                },
            }
            answers.append(answer)
            if partition == "train":
                training.append(dict(answer, caption=p["caption"]))
        core.write_json(
            root / "references" / f"{partition}.json",
            dict(metadata, partition=partition, posts=answers),
        )
    core.write_json(
        root / "training/train_supervised.json", dict(metadata, partition="train", posts=training)
    )
    manifest = dict(
        metadata,
        settings=split["settings"],
        created_by=split["created_by"],
        created_at=split["created_at"],
        memberships=[
            dict(post_id=p, partition=v, group_id=split["group_ids"][p])
            for p, v in sorted(split["membership"].items())
        ],
        dataset_provenance={k: v for k, v in data["dataset"].items() if k != "posts"},
        reference_metadata=data["reference"],
    )
    core.write_json(root / "manifest.json", manifest)
    write_report(root, data, split)
    (root / "README.txt").write_text(
        "Give ONLY model_inputs/<partition>.json to the classifier.\n"
        "references/ contains answer keys; never upload these for inference.\n"
        "training/train_supervised.json is for future training only; "
        "false dimension_available means ignore that dimension, not negative labels.\n"
        "Development is for model/threshold selection. Test is reserved for final evaluation.\n"
        "manifest.json preserves source/reference provenance. report.html is self-contained.\n",
        encoding="utf-8",
    )
    return str(root)
