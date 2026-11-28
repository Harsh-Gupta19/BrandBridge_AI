"""Capture every scored pair of a run in memory, from the harness (no app change).

    with capture() as cap:      # also on when T5_DUMP_PAIRS=1 is set for run_generate_all
        ... scripts.discovery generate-all (dry run) ...
    cap.campaign_sets  -> [ScoredSet, ...]   every pair score_campaign scored, incl. excluded
    cap.creator_sets   -> [CreatorSet, ...]  every score_creator call (Opportunities refresh)

It wraps PairScoringService.score_campaign / score_creator for the block and restores them after.
Default off: nothing is wrapped unless the block is entered.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from common import frozen_date


@dataclass
class Capture:
    campaign_sets: list[Any] = field(default_factory=list)
    creator_sets: list[Any] = field(default_factory=list)


@contextlib.contextmanager
def capture() -> Iterator[Capture]:
    from app.services import pair_scoring

    cls = pair_scoring.PairScoringService
    orig_campaign, orig_creator = cls.score_campaign, cls.score_creator
    cap = Capture()

    def score_campaign(self, *a, **kw):
        scored = orig_campaign(self, *a, **kw)
        if kw.get("relax_rule") is None and kw.get("creator_ids") is None:
            cap.campaign_sets.append(scored)
        return scored

    def score_creator(self, *a, **kw):
        scored = orig_creator(self, *a, **kw)
        cap.creator_sets.append(scored)
        return scored

    cls.score_campaign, cls.score_creator = score_campaign, score_creator
    try:
        yield cap
    finally:
        cls.score_campaign, cls.score_creator = orig_campaign, orig_creator


def run_generate_all(campaign_ids: Sequence[str], as_of: str, *, apply: bool = False,
                     quiet: bool = True, keep: bool = True) -> tuple[dict[str, Any], Capture]:
    """scripts.discovery generate-all --campaign ... under the frozen date. ``apply`` adds
    --apply --yes-local (the script itself accepts that only for 127.0.0.1/localhost).
    ``keep=False`` runs without capturing (the full 46: ~63k pairs would stay in memory)."""
    import app.repositories.campaign_repo  # noqa: F401  (loaded before the clock is frozen)
    import app.services.discovery  # noqa: F401

    from scripts import discovery as cli

    argv = ["generate-all", "--verbose"]
    for c in campaign_ids:
        argv += ["--campaign", c]
    if apply:
        argv += ["--apply", "--yes-local"]
    out = [] if quiet else None
    deps = cli.Deps(out=(out.append if quiet else print))
    with frozen_date(as_of), (capture() if keep else contextlib.nullcontext(Capture())) as cap:
        report = cli.main(argv, deps)
    if report.get("refused"):
        raise SystemExit(f"generate-all refused: {report['refused']}")
    return report, cap


def safe_report(report: dict[str, Any]) -> dict[str, Any]:
    """The generate-all report without anything but counts and campaign IDs."""
    keep = ("target", "applied", "dry_run", "live_campaigns", "campaigns", "not_live",
            "skipped", "totals", "seconds")
    out = {k: report.get(k) for k in keep}
    out["per_campaign_seconds"] = {c["campaign"]: c["seconds"]
                                   for c in report.get("per_campaign", [])}
    return out


if __name__ == "__main__":  # quick manual probe: python capture.py AS_OF ID [ID ...]
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    rep, cap = run_generate_all(sys.argv[2:], sys.argv[1])
    print(json.dumps(safe_report(rep), indent=2))
    print("captured campaign sets:", len(cap.campaign_sets))
