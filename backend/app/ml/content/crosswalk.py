"""Crosswalk between Output01 category ids (taxonomy v1.1, the source of truth) and the app's
older category ids (frontend catalog: food, fitness, ...).

One Output01 category may map to several app ids (health_and_fitness -> health, fitness) or to
none (music_and_dance has no app id yet). Unmapped categories still match through clusters; they
only miss the structured category feature until the app catalog is aligned to the taxonomy.
Fill ``output01_crosswalk.json`` from docs/taxonomy_audit/crosswalk.csv (Mohit's audit).
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

CROSSWALK_PATH = Path(__file__).with_name("output01_crosswalk.json")


@dataclass(frozen=True)
class Crosswalk:
    taxonomy_version: str | None
    output01_to_app: dict[str, tuple[str, ...]]

    def app_categories(self, category_id: str | None) -> tuple[str, ...]:
        return self.output01_to_app.get(category_id, ()) if category_id else ()

    def output01_categories(self, app_ids: Iterable[str]) -> list[str]:
        wanted = {a.strip().lower() for a in app_ids if a}
        return sorted(c for c, apps in self.output01_to_app.items() if wanted & set(apps))


@lru_cache(maxsize=4)
def load_crosswalk(path: Path = CROSSWALK_PATH) -> Crosswalk:
    data = json.loads(path.read_text(encoding="utf-8"))
    mapping: dict[str, tuple[str, ...]] = {}
    for code, apps in (data.get("output01_to_app") or {}).items():
        if isinstance(apps, str):
            apps = [apps]
        mapping[str(code)] = tuple(sorted({str(a).lower() for a in apps or [] if a}))
    return Crosswalk(data.get("taxonomy_version"), mapping)
