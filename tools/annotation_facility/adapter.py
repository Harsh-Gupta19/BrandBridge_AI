"""Connect the existing annotation editor to fixed PostgreSQL tasks."""

import json
from datetime import datetime
from pathlib import Path

from .labels import DIMENSIONS


class EditorStore:
    def __init__(self, service, task_id, reviewer):
        """Bind the shared editor visibly to the existing core annotation facility."""
        self.workspace_label = "CORE · existing application connection · writes core annotation tables"
        self.service, self.task_id, self.reviewer = service, task_id, reviewer
        self.preferences, self.loaded_versions = {}, {}
        exported = service.task_export(task_id)
        self.schema, self.guide = exported["label_schema"], exported["label_guide"]
        self.db = self

    def close(self):
        pass

    def setting(self, key, default=""):
        return self.reviewer if key == "reviewer" else self.preferences.get(key, default)

    def set_setting(self, key, value):
        self.preferences[key] = value

    def review(self, pid):
        result = self.service.review(self.task_id, pid, self.reviewer)
        self.loaded_versions[pid] = result["revision"]
        return result

    def suggestion(self, pid):
        return self.service.suggestion(self.task_id, pid)

    def was_exposed(self, pid):
        return self.service.was_exposed(self.task_id, pid, self.reviewer)

    def mark_exposed(self, pid):
        self.service.mark_exposed(self.task_id, pid, self.reviewer)

    def posts(self):
        rows = self.service.task_export(self.task_id)["posts"]
        for post in rows:
            review = self.service.review(self.task_id, post["post_id"], self.reviewer)
            suggestion = self.suggestion(post["post_id"])
            post.update(
                status=review["status"],
                annotation_origin=review["annotation_origin"],
                suggestion_assessability=suggestion["assessability"] if suggestion else "",
                differs_from_ai=bool(
                    suggestion
                    and review["status"] != "Not reviewed"
                    and (
                        review["assessability"] != suggestion["assessability"]
                        or any(
                            set(review["labels"][d]) != set(suggestion["labels"][d])
                            for d in DIMENSIONS
                        )
                        or review.get("brand_mentions", []) != suggestion.get("brand_mentions", [])
                    )
                ),
            )
            if post["status"] == "Not reviewed" and suggestion:
                post["status"] = "Awaiting confirmation"
        return rows

    def save(self, pid, payload):
        value = self.service.save(
            self.task_id, pid, self.reviewer, payload, self.loaded_versions.get(pid, 0)
        )
        self.loaded_versions[pid] = value["revision"]

    def export(self, base):
        directory = Path(base) / ("Annotation_Task_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
        directory.mkdir(parents=True)
        export = self.service.export_reviews(self.task_id)
        (directory / "annotations.json").write_text(
            json.dumps(export, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        independent = dict(
            export,
            reviews=[
                r
                for r in export["reviews"]
                if r["status"] == "Saved" and r["annotation_origin"] == "human independent"
            ],
        )
        (directory / "confirmed_independent.json").write_text(
            json.dumps(independent, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return directory
