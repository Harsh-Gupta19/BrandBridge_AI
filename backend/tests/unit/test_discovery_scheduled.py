"""The nightly run (scripts/discovery.py generate-all --apply --yes-scheduled): it replaces the
typed confirmation only with MATCHING_SCHEDULED_RUN=true, prints one JSON summary line, goes on
past a failing campaign (exit code 1 at the end), and removes the rows of long-ended campaigns
only when MATCHING_KEEP_ENDED_DAYS asks for it."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from app.core.config import get_settings
from app.models.campaign import Campaign
from app.models.match_run import MatchCampaignSummary
from app.models.match_score import MatchScore
from app.services.discovery import DiscoveryService
from scripts import discovery as cli
from tests.unit.test_discovery_batch import THROWAWAY, count, deps, two_campaigns
from tests.unit.test_discovery_batch import db as db  # noqa: F401  (fixture)

ARGS = ["generate-all", "--apply", "--yes-scheduled"]


def run(db, monkeypatch, *, env=True, argv=ARGS, **kw):
    if env:
        monkeypatch.setenv(cli.SCHEDULED_ENV, "true")
    else:
        monkeypatch.delenv(cli.SCHEDULED_ENV, raising=False)
    lines: list[str] = []
    result = cli.main(argv, deps(db, tty=False, out=lines.append, **kw))
    return result, lines


def test_it_refuses_without_the_scheduled_setting_and_writes_nothing(db, monkeypatch):
    two_campaigns(db)
    result, lines = run(db, monkeypatch, env=False)
    assert "MATCHING_SCHEDULED_RUN" in result["refused"] and cli.exit_code(result) == 1
    assert count(db, MatchScore) == 0
    assert json.loads(lines[0])["refused"]  # the summary line says so too


def test_it_refuses_the_wrong_combinations(db, monkeypatch):
    two_campaigns(db)
    result, _ = run(db, monkeypatch, argv=[*ARGS, "--yes-local"])
    assert result["refused"] and count(db, MatchScore) == 0
    result, _ = run(db, monkeypatch, argv=["generate-all", "--yes-scheduled"])
    assert "--apply" in result["refused"]
    result, _ = run(db, monkeypatch, target=("127.0.0.1", 55440, "/brandbridge"))
    assert "LOCAL COPY" in result["refused"] and count(db, MatchScore) == 0


def test_with_the_setting_it_writes_without_a_prompt_and_prints_one_summary_line(db, monkeypatch):
    two_campaigns(db)
    result, lines = run(db, monkeypatch)
    assert result["applied"] and cli.exit_code(result) == 0 and count(db, MatchScore) > 0
    assert len(lines) == 1
    out = json.loads(lines[0])
    assert out["run_id"] == result["run_id"] and out["campaigns"] == 2 and out["failed"] == []
    assert out["rows_written"] == count(db, MatchScore) and out["rows_removed"] == 0
    assert out["seconds"] is not None


def test_a_failing_campaign_is_reported_and_the_others_still_run(db, monkeypatch):
    campaign, other, _ = two_campaigns(db)
    real = DiscoveryService.generate_both

    def flaky(self, campaign_id, **kwargs):
        if campaign_id == campaign.id:
            raise RuntimeError("boom")
        return real(self, campaign_id, **kwargs)
    monkeypatch.setattr(DiscoveryService, "generate_both", flaky)
    result, lines = run(db, monkeypatch)
    assert [f["campaign"] for f in result["failed"]] == [str(campaign.id)]
    assert result["failed"][0]["error"] == "RuntimeError"
    assert result["campaigns"] == 1 and cli.exit_code(result) == 1
    assert count(db, MatchScore, MatchScore.campaign_id == other.id) > 0
    assert count(db, MatchScore, MatchScore.campaign_id == campaign.id) == 0
    assert json.loads(lines[0])["failed"][0]["campaign"] == str(campaign.id)


def test_ended_campaigns_keep_their_rows_unless_keep_ended_days_is_set(db, monkeypatch):
    campaign, other, _ = two_campaigns(db)
    run(db, monkeypatch)
    before = count(db, MatchScore, MatchScore.campaign_id == campaign.id)
    assert before > 0
    db.get(Campaign, campaign.id).ends_on = datetime.now(UTC).date() - timedelta(days=60)
    db.commit()
    settings = get_settings()
    monkeypatch.setattr(settings, "matching_keep_ended_days", 0)
    result, _ = run(db, monkeypatch)
    assert result["ended_purged"] == {"scores": 0, "summaries": 0}
    assert count(db, MatchScore, MatchScore.campaign_id == campaign.id) > 0  # kept for ever
    monkeypatch.setattr(settings, "matching_keep_ended_days", 90)
    run(db, monkeypatch)
    assert count(db, MatchScore, MatchScore.campaign_id == campaign.id) > 0  # ended < 90 days ago
    monkeypatch.setattr(settings, "matching_keep_ended_days", 30)
    result, lines = run(db, monkeypatch)
    assert result["ended_purged"]["scores"] > 0 and result["ended_purged"]["summaries"] == 1
    assert count(db, MatchScore, MatchScore.campaign_id == campaign.id) == 0
    assert count(db, MatchCampaignSummary, MatchCampaignSummary.campaign_id == campaign.id) == 0
    assert count(db, MatchScore, MatchScore.campaign_id == other.id) > 0  # live one untouched
    assert json.loads(lines[0])["rows_removed"] >= result["ended_purged"]["scores"]


def test_the_dry_run_counts_the_purge_but_removes_nothing(db, monkeypatch):
    campaign, _, _ = two_campaigns(db)
    run(db, monkeypatch)
    db.get(Campaign, campaign.id).ends_on = datetime.now(UTC).date() - timedelta(days=60)
    db.commit()
    monkeypatch.setattr(get_settings(), "matching_keep_ended_days", 30)
    report = cli.main(["generate-all"], deps(db, target=THROWAWAY))
    assert report["ended_purged"]["scores"] > 0
    assert count(db, MatchScore, MatchScore.campaign_id == campaign.id) > 0
