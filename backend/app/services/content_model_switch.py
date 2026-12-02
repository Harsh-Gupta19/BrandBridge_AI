"""Switch the content models (Output01 / Output02 / Output03) between the current set ("v1") and
content models v1.1, in one transaction, in either direction.

Every reader (matching, the content screens, insights, signals) asks the registry which model of a
task is active, so the switch is a change of `status` / `is_active` and nothing else:

    to v1.1   the active row of each task becomes a candidate, the v1.1 candidate becomes active
    to v1     the same the other way round

The row that is switched away from is *demoted to candidate, never retired*: a worker only runs
candidate or active models, so the standby set stays warm and the way back stays open.

`readiness()` lists what stands in the way and changes nothing; `apply()` refuses unless it is ready.
Nothing here approves a model by itself: the approver and the validation report come from the caller.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from app.models import ContentItemEmbedding, ContentItemPrediction, ModelVersion, User
from app.repositories.content_intelligence_repo import CONTENT_TASKS
from app.repositories.content_shadow_repo import ContentShadowRepository

V11_LIKE = "%-bundle-v1.1@%"
TARGETS = ("v1.1", "v1")
OUTPUT01, COMMERCIAL = "OUTPUT01", "COMMERCIAL_INTENT"
MIN_VECTOR_COVERAGE = 0.99
# The nightly matching job starts at 03:00 IST (21:30 UTC) and must not see the models change
# underneath it; a switch is refused from 21:00 to 23:00 UTC.
MATCHING_WINDOW_UTC = (time(21, 0), time(23, 0))

# Gaps in the code, not in the data. Remove an entry in the change that closes it.
KNOWN_GAPS = (
    ("on_demand_worker",
     "The content worker (bb-content-job) answers creators' analysis requests with the old runtime "
     "only, so after a switch to v1.1 those requests would still be scored by the old models. "
     "It needs a v1.1 runtime chosen by one setting."),
)


class SwitchError(ValueError):
    """The switch cannot be made (or planned)."""


@dataclass
class Check:
    name: str
    ok: bool
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {"check": self.name, "ok": self.ok, "detail": self.detail}


@dataclass
class Plan:
    target: str
    moves: list[dict[str, Any]] = field(default_factory=list)  # one per task: demote / promote
    problems: list[str] = field(default_factory=list)


def _is_v11(row: ModelVersion) -> bool:
    return "-bundle-v1.1@" in row.model_version


def in_matching_window(now: datetime) -> bool:
    start, end = MATCHING_WINDOW_UTC
    return start <= now.astimezone(UTC).time() < end


class ContentModelSwitch:
    def __init__(self, db: Session, *, excluded_profile_ids=(), excluded_splits=("test",),
                 max_missing: int = 0, now: datetime | None = None) -> None:
        self.db = db
        self.repo = ContentShadowRepository(db, excluded_profile_ids=excluded_profile_ids,
                                            excluded_splits=excluded_splits)
        self.max_missing = max_missing
        self.now = now or datetime.now(UTC)

    # ---- what is registered ---------------------------------------------------------------------

    def _rows(self) -> dict[str, list[ModelVersion]]:
        rows = self.db.scalars(select(ModelVersion).where(ModelVersion.task.in_(CONTENT_TASKS.values()))
                               .order_by(ModelVersion.created_at))
        by_task: dict[str, list[ModelVersion]] = {task: [] for task in CONTENT_TASKS.values()}
        for row in rows:
            by_task[row.task].append(row)
        return by_task

    def active_set(self) -> str:
        """'v1', 'v1.1', 'mixed' (some of each) or 'none'."""
        sets = set()
        for rows in self._rows().values():
            active = [r for r in rows if r.status == "active"]
            sets.add("none" if not active else ("v1.1" if _is_v11(active[0]) else "v1"))
        return sets.pop() if len(sets) == 1 else "mixed"

    # ---- the plan -------------------------------------------------------------------------------

    def plan(self, target: str) -> Plan:
        if target not in TARGETS:
            raise SwitchError(f"--to must be one of {', '.join(TARGETS)}")
        plan = Plan(target)
        for output_type, task in CONTENT_TASKS.items():
            rows = self._rows()[task]
            wanted_v11 = target == "v1.1"
            v11 = [r for r in rows if _is_v11(r)]
            base = [r for r in rows if not _is_v11(r)]
            active = [r for r in rows if r.status == "active"]
            if wanted_v11:
                promote = [r for r in v11 if r.status in ("candidate", "active")]
                if len(promote) != 1:
                    plan.problems.append(f"{task}: expected one registered v1.1 row, found {len(promote)}")
                    continue
                demote = [r for r in active if r.id != promote[0].id]
            else:
                # the set to return to: the base row that was active before (latest activation first)
                back = sorted((r for r in base if r.status in ("candidate", "active")
                               and r.activated_at is not None),
                              key=lambda r: r.activated_at, reverse=True)
                if not back:
                    plan.problems.append(f"{task}: no earlier active model to return to")
                    continue
                promote = back[:1]
                demote = [r for r in active if r.id != promote[0].id]
            if len(demote) > 1:
                plan.problems.append(f"{task}: more than one active model ({len(demote)})")
                continue
            if not demote and promote[0].status != "active":
                plan.problems.append(f"{task}: no active model to switch away from")
                continue
            plan.moves.append({
                "output_type": output_type, "task": task,
                "demote": demote[0].model_version if demote else None,
                "promote": promote[0].model_version,
                "already_active": promote[0].status == "active",
                "_demote_id": demote[0].id if demote else None, "_promote_id": promote[0].id})
        return plan

    # ---- readiness ------------------------------------------------------------------------------

    def readiness(self, target: str = "v1.1") -> dict[str, Any]:
        plan = self.plan(target)
        checks: list[Check] = [Check("registered", not plan.problems,
                                     "; ".join(plan.problems) or "one row per task on each side")]
        current = self.active_set()
        checks.append(Check("current_set", current != "mixed",
                            f"active now: {current}" + (" (already the target)" if current == target else "")))
        checks.append(Check("matching_window_clear", not in_matching_window(self.now),
                            "now " + self.now.astimezone(UTC).strftime("%H:%M UTC")
                            + "; the nightly matching job runs 21:00-23:00 UTC"))
        if target == "v1.1" and not plan.problems:
            checks += self._v11_checks(plan)
        checks += [Check(name, False, text) for name, text in KNOWN_GAPS] if target == "v1.1" else []
        ready = all(c.ok for c in checks) and current != target
        return {"target": target, "active_set": current, "ready": ready,
                "moves": [{k: v for k, v in m.items() if not k.startswith("_")} for m in plan.moves],
                "checks": [c.as_dict() for c in checks]}

    def _v11_checks(self, plan: Plan) -> list[Check]:
        by_type = {m["output_type"]: self.db.get(ModelVersion, m["_promote_id"]) for m in plan.moves}
        out01, commercial = by_type[OUTPUT01], by_type[COMMERCIAL]
        eligible = self.repo.counts({OUTPUT01: out01.id})["eligible_posts"]
        missing = self.repo.failed_or_missing(out01.id)
        checks = [Check("v1.1_coverage", missing <= self.max_missing,
                        f"{eligible - missing:,} of {eligible:,} eligible posts have a usable v1.1 row "
                        f"({missing:,} missing or failed; allowed {self.max_missing})")]
        reports = [r.task for r in by_type.values() if not r.validation_report_uri]
        checks.append(Check("validation_reports", not reports,
                            "all three v1.1 rows name a validation report" if not reports
                            else "no validation report on: " + ", ".join(reports)))
        status = (commercial.metrics or {}).get("validation_status", "")
        checks.append(Check("commercial_intent_reviewed", status != "not_human_reviewed",
                            f"validation_status = {status or '(none)'}; the database refuses to activate "
                            "Output02 while it is 'not_human_reviewed'"))
        completed = int(self.db.scalar(
            select(func.count()).where(ContentItemPrediction.model_version_id == out01.id,
                                       ContentItemPrediction.output_type == OUTPUT01,
                                       ContentItemPrediction.status == "COMPLETED",
                                       ContentItemPrediction.is_current == true())) or 0)
        vectors = int(self.db.scalar(
            select(func.count()).where(ContentItemEmbedding.model_version_id == out01.id,
                                       ContentItemEmbedding.is_current == true())) or 0)
        ratio = vectors / completed if completed else 0.0
        checks.append(Check("post_vectors", completed > 0 and ratio >= MIN_VECTOR_COVERAGE,
                            f"{vectors:,} v1.1 post vectors for {completed:,} completed posts "
                            f"({ratio:.0%}; the clusters need them, the shadow job stores none)"))
        return checks

    # ---- the change -----------------------------------------------------------------------------

    def apply(self, target: str, *, approved_by: UUID, validation_report: str | None = None
              ) -> dict[str, Any]:
        """Switch every task in one transaction. Commits nothing: the caller commits."""
        report = self.readiness(target)
        if not report["ready"]:
            failing = [c["check"] for c in report["checks"] if not c["ok"]]
            raise SwitchError("Not ready: " + ", ".join(failing or [f"already on {target}"]))
        if self.db.get(User, approved_by) is None:
            raise SwitchError("The approver is not a user.")
        plan = self.plan(target)
        now = datetime.now(UTC)
        demoted = []
        for move in plan.moves:  # first everything away from active (one active row per task)
            if move["_demote_id"]:
                row = self.db.get(ModelVersion, move["_demote_id"])
                row.status, row.is_active = "candidate", False
                demoted.append(row.model_version)
        self.db.flush()
        promoted = []
        for move in plan.moves:
            row = self.db.get(ModelVersion, move["_promote_id"])
            row.status, row.is_active = "active", True
            row.approved_by, row.approved_at, row.activated_at, row.retired_at = approved_by, now, now, None
            if validation_report:
                row.validation_report_uri = validation_report
            history = list((row.metrics or {}).get("switch_history", []))
            history.append({"at": now.isoformat(), "by": str(approved_by), "to": target,
                            "away_from": move["demote"]})
            row.metrics = {**(row.metrics or {}), "switch_history": history}
            promoted.append(row.model_version)
        self.db.flush()
        return {"target": target, "demoted": demoted, "promoted": promoted, "at": now.isoformat()}
