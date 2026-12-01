"""HPC Topic 8 load test: BrandBridge API on a local copy, one workload for every route group.

Shapes (T8_SHAPE): ``mixed`` steps 1 -> 2 -> 4 -> 8 -> 16 -> 32 -> 64 users after a warm-up;
``ramp`` is the same steps for the tasks selected with --tags (one route group);
``soak`` holds a fixed number of users; ``smoke`` is 2 users for 30 s (a check, not a result).
Timing comes from config.yaml, or T8_WARMUP_S / T8_STEP_S / T8_STEPS to shorten a run.

Every request is named by its route template, so results group per route, and carries the
X-Active-Role header the frontend sends. Tokens are minted with the test bed's JWT secret
(T8_JWT_SECRET, the same JWT_SECRET the API under test runs with), so no password is used.
Heavy write routes (generate, refresh) are tagged ``heavy``; the mixed load keeps them at 1 %.
"""

from __future__ import annotations

import json
import os
import random
import time
import uuid
from pathlib import Path
from typing import ClassVar

import jwt
import yaml
from locust import HttpUser, LoadTestShape, between, events, tag, task

HERE = Path(__file__).resolve().parent
CONFIG = yaml.safe_load((HERE / "config.yaml").read_text())
LOAD = CONFIG["load"]
FIXTURES = json.loads((HERE.parents[1] / LOAD["fixtures"]).read_text())
SECRET = os.environ.get("T8_JWT_SECRET", CONFIG["api"]["env"]["JWT_SECRET"])
SEED = int(os.environ.get("T8_SEED", LOAD["seed"]))
API = "/api/v1"

# MATCHING_V2_ENABLED of the API under test (run.py passes it). Off: the matching routes
# don't exist (404), so their tasks are left out instead of measuring 404s.
V2 = os.environ.get("T8_MATCHING_V2", "true").lower() == "true"


def v2task(weight: int):
    """@task(weight) when matching v2 is on; otherwise not a task at all."""
    return task(weight) if V2 else (lambda fn: fn)


_rng = random.Random(SEED)
_SEARCH_WEIGHTS = [1 / (i + 1) for i in range(len(FIXTURES["searches"]))]  # Zipf-like repeats


def _token(user_id: str, roles: list[str]) -> str:
    now = int(time.time())
    payload = {
        "sub": user_id, "typ": "access", "iat": now, "exp": now + 6 * 3600,
        "jti": uuid.uuid4().hex, "email": f"{user_id[:8]}@load.test", "roles": sorted(roles),
    }
    return jwt.encode(payload, SECRET, algorithm="HS256")


class _BrandBridgeUser(HttpUser):
    abstract = True
    wait_time = between(*LOAD["think_time_s"])
    role = ""
    pool: ClassVar[list[dict]] = []
    _next = 0

    def on_start(self) -> None:
        cls = type(self)
        me = cls.pool[cls._next % len(cls.pool)]
        cls._next += 1
        self.me = me
        self.rng = random.Random(f"{SEED}-{me['user_id']}")
        self.client.headers.update(
            {"Authorization": f"Bearer {_token(me['user_id'], me['roles'])}",
             "X-Active-Role": self.role}
        )

    def get(self, path: str, name: str, **kwargs):
        return self.client.get(API + path, name=name, **kwargs)

    def post(self, path: str, name: str, **kwargs):
        return self.client.post(API + path, name=name, **kwargs)

    def search_query(self) -> str:
        return self.rng.choices(FIXTURES["searches"], weights=_SEARCH_WEIGHTS)[0]


class CreatorUser(_BrandBridgeUser):
    role = "CREATOR"
    pool = FIXTURES["creators"]

    @tag("auth")
    @task(5)
    def auth_me(self):
        self.get("/auth/me", "GET /auth/me")

    @tag("search")
    @task(12)
    def search(self):
        self.get("/search", "GET /search", params={"q": self.search_query(), "kind": "campaign"})

    @tag("opportunities")
    @task(12)
    def opportunities(self):
        self.get("/creators/me/opportunities", "GET /creators/me/opportunities")

    @tag("profile")
    @task(4)
    def my_profile(self):
        self.get("/creators/me", "GET /creators/me")

    @tag("profile")
    @task(3)
    def content_insights(self):
        self.get("/creators/me/content-insights", "GET /creators/me/content-insights")
        self.get(
            "/creators/me/content-insights/posts",
            "GET /creators/me/content-insights/posts",
            params={"limit": 20},
        )

    @tag("polling")
    @task(5)
    def analysis_status(self):
        self.get(
            f"/creators/{self.me['creator_id']}/content-analysis",
            "GET /creators/{id}/content-analysis",
        )

    @tag("wall")
    @task(5)
    def wall(self):
        self.get("/wall", "GET /wall", params={"limit": 20})
        self.get("/wall/sidebar", "GET /wall/sidebar")

    @tag("deals")
    @task(5)
    def deals(self):
        self.get("/proposals", "GET /proposals")
        self.get("/collaborations", "GET /collaborations")

    @tag("knowledge")
    @task(3)
    def knowledge(self):
        campaigns = self.get("/knowledge/campaigns", "GET /knowledge/campaigns")
        ids = []
        if campaigns.ok:
            body = campaigns.json()
            items = body.get("items", body) if isinstance(body, dict) else body
            # Only askable campaigns: asking about one under review is a 404 by design.
            ids = [c["campaign_id"] for c in items
                   if isinstance(c, dict) and c.get("askable") and c.get("campaign_id")]
        if ids:
            self.post(
                "/knowledge/ask", "POST /knowledge/ask",
                json={"question": self.rng.choice(FIXTURES["questions"]),
                      "campaign_id": self.rng.choice(ids)},
            )

    @tag("heavy", "refresh")
    @task(1)
    def refresh_opportunities(self):
        self.post("/creators/me/opportunities/refresh", "POST /creators/me/opportunities/refresh")


class BrandUser(_BrandBridgeUser):
    role = "BRAND"
    pool = FIXTURES["brands"]

    def campaign(self) -> str:
        return self.rng.choice(self.me["campaigns"])

    def pair(self) -> tuple[str, str] | None:
        campaign = self.campaign()
        creators = self.me["matched"].get(campaign) or []
        return (campaign, self.rng.choice(creators)) if creators else None

    @tag("auth")
    @task(5)
    def auth_me(self):
        self.get("/auth/me", "GET /auth/me")

    @tag("search")
    @task(12)
    def search(self):
        self.get("/search", "GET /search", params={"q": self.search_query(), "kind": "creator"})

    @tag("discover")
    @v2task(8)
    def recommendations(self):
        self.get(
            f"/campaigns/{self.campaign()}/recommendations",
            "GET /campaigns/{id}/recommendations", params={"limit": 20},
        )

    @tag("discover")
    @v2task(4)
    def match_detail(self):
        if pair := self.pair():
            self.get(f"/matches/{pair[0]}/{pair[1]}", "GET /matches/{cid}/{crid}")

    @tag("discover")
    @v2task(3)
    def campaign_creator(self):
        if pair := self.pair():
            self.get(
                f"/campaigns/{pair[0]}/creators/{pair[1]}",
                "GET /campaigns/{id}/creators/{crid}",
            )

    @tag("discover")
    @v2task(2)
    def shortlist_check(self):
        campaign = self.campaign()
        creators = self.me["matched"].get(campaign) or []
        if creators:
            self.post(
                f"/campaigns/{campaign}/shortlist/check",
                "POST /campaigns/{id}/shortlist/check", json={"creator_ids": creators[:5]},
            )

    @tag("exclusions")
    @v2task(3)
    def exclusions(self):
        self.get(f"/campaigns/{self.campaign()}/exclusions", "GET /campaigns/{id}/exclusions")

    @tag("deals")
    @v2task(3)
    def invitation_preview(self):
        if pair := self.pair():
            self.get(
                f"/campaigns/{pair[0]}/invitations/new",
                "GET /campaigns/{id}/invitations/new", params={"creator_id": pair[1]},
            )

    @tag("deals")
    @task(3)
    def deals(self):
        self.get("/proposals", "GET /proposals")
        self.get("/collaborations", "GET /collaborations")

    @tag("ai")
    @v2task(3)
    def explain(self):
        if pair := self.pair():
            self.post(f"/matches/{pair[0]}/{pair[1]}/explain", "POST /matches/{cid}/{crid}/explain")

    @tag("ai")
    @v2task(2)
    def proposal_draft(self):
        if pair := self.pair():
            self.post(
                "/ai/proposals/draft", "POST /ai/proposals/draft",
                json={"campaign_id": pair[0], "creator_id": pair[1]},
            )

    @tag("knowledge")
    @task(3)
    def knowledge(self):
        if not self.me.get("has_documents"):
            return  # a brand without documents only gets 404s here
        self.post(
            "/knowledge/ask", "POST /knowledge/ask",
            json={"question": self.rng.choice(FIXTURES["questions"])},
        )

    @tag("wall")
    @task(4)
    def wall(self):
        self.get("/wall", "GET /wall", params={"limit": 20})

    @tag("profile")
    @task(4)
    def dashboard(self):
        self.get("/brands/me/dashboard", "GET /brands/me/dashboard")
        self.get("/campaigns", "GET /campaigns")

    @tag("profile")
    @task(2)
    def results(self):
        self.get(f"/campaigns/{self.campaign()}/results", "GET /campaigns/{id}/results")

    @tag("heavy", "generate")
    @v2task(1)
    def generate(self):
        self.post(
            f"/campaigns/{self.campaign()}/recommendations/generate",
            "POST /campaigns/{id}/recommendations/generate",
        )


class StepShape(LoadTestShape):
    """Warm-up at the first step, then each step for step_s seconds (plan Step 6)."""

    def __init__(self) -> None:
        super().__init__()
        shape = os.environ.get("T8_SHAPE", "mixed")
        if shape == "smoke":
            self.plan = [(30, 2)]
        elif shape == "soak":
            soak = LOAD["soak"]
            self.plan = [(int(os.environ.get("T8_SOAK_S", soak["seconds"])), soak["users"])]
        else:
            steps = [int(s) for s in os.environ.get("T8_STEPS", ",".join(map(str, LOAD["steps"]))).split(",")]
            warmup = int(os.environ.get("T8_WARMUP_S", LOAD["warmup_s"]))
            step_s = int(os.environ.get("T8_STEP_S", LOAD["step_s"]))
            self.plan = [(warmup, steps[0])] + [(step_s, users) for users in steps]
        self._ends = []
        total = 0
        for seconds, users in self.plan:
            total += seconds
            self._ends.append((total, users))

    def tick(self):
        elapsed = self.get_run_time()
        for end, users in self._ends:
            if elapsed < end:
                return users, max(users, 1)
        return None


@events.init.add_listener
def _record_plan(environment, **_kwargs):
    """Write the step plan next to the stats so analysis can label each window."""
    prefix = os.environ.get("T8_RUN_DIR")
    if prefix and environment.shape_class is not None:
        Path(prefix).mkdir(parents=True, exist_ok=True)
        (Path(prefix) / "steps.json").write_text(
            json.dumps({"shape": os.environ.get("T8_SHAPE", "mixed"),
                        "plan": environment.shape_class.plan})
        )
