"""Monastery "Try a caption" on the production runtime v1.1 (scripts/monastery_caption).

- The server's rules (always): 127.0.0.1 only, the length limit, validation errors and failures that never echo
  the caption, /health.
- The trace on the real v1.1 bundles (when present: CONTENT_SHADOW_BUNDLES_DIR / CONTENT_SHADOW_ENCODER_DIR, or
  the default local folders): the same final labels as `BundleRuntime.predict_batch`, and the recorded v1.1
  decisions of the private validation reference pack.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scripts.monastery_caption import server
from scripts.monastery_caption.trace_v11 import FINAL_ORDER, PATH, shown

SECRET = "my private caption text 12345"


def _fake_trace(caption: str, platform: str, hashtags: list[str] | None) -> dict:
    if caption == "boom":
        raise RuntimeError(f"failed on {caption}")
    return {"platform": platform, "notes": ["n"], "path": ["caption"], "steps": [{"node": "caption"}],
            "final": {"category": {"label": "x"}}, "bundles": {"output01": "id"}}


@pytest.fixture()
def client():
    return TestClient(server.create_app(_fake_trace, {"output01": "id"}), raise_server_exceptions=False)


def test_server_binds_to_localhost_only():
    assert server.HOST == "127.0.0.1"
    assert "--host" not in Path(server.__file__).read_text()  # no option to change it


def test_health_and_predict(client):
    h = client.get("/health").json()
    assert h == {"ok": True, "runtime": "content bundles v1.1", "bundles": {"output01": "id"}, "max_caption": 5000}
    r = client.post("/predict", json={"caption": "hello", "platform": "instagram", "hashtags": ["a"]})
    assert r.status_code == 200 and r.json()["platform"] == "instagram"


@pytest.mark.parametrize("body", [
    {"caption": "", "platform": "instagram"},
    {"caption": SECRET + "x" * 5000, "platform": "instagram"},
    {"caption": SECRET, "platform": "tiktok"},
])
def test_invalid_requests_never_echo_the_caption(client, body):
    r = client.post("/predict", json=body)
    assert r.status_code == 422
    assert SECRET not in r.text and r.json()["detail"] == "invalid request"


def test_failures_return_a_fixed_message(client, capsys):
    r = client.post("/predict", json={"caption": "boom", "platform": "youtube"})
    assert r.status_code == 500 and r.json() == {"detail": "prediction failed"}
    assert "boom" not in capsys.readouterr().err


def test_shown_masks_links_and_handles():
    assert shown("see https://amzn.to/abc and @some.handle") == "see [link: amzn.to/abc] and @user"


# ---- the real v1.1 bundles (skipped where they are not on disk) ----------------------------------------------------

def _bundles() -> Path:
    return Path(os.environ.get("CONTENT_SHADOW_BUNDLES_DIR") or server.DEFAULT_BUNDLES)


def _encoder() -> Path | None:
    return server.default_encoder()


HAVE_BUNDLES = (_bundles() / "output01").is_dir() and _encoder() is not None and _encoder().is_dir()
needs_bundles = pytest.mark.skipif(not HAVE_BUNDLES, reason="the private v1.1 bundles / encoder are not on disk")
REFERENCE = _bundles() / "reference" / "reference_v1_1_validation.parquet"
CAPTIONS = [
    ("Mumbai street food tour 🍢 sponsored by @fizzybrewco!\nMy gear: https://amzn.to/3xYzAbC (affiliate)\n"
     "#mumbaistreetfood #streetfood #ad", "youtube", None),
    ("Monsoon skincare routine for oily skin thanks @glowlab_in!\n.\n.\n#ad #skincareroutine #oilyskin",
     "instagram", ["ad", "skincareroutine", "oilyskin"]),
    ("Aaj ghar pe banaya #pavbhaji bilkul Mumbai street style 😋", "instagram", ["pavbhaji"]),
    ("🔥🔥🔥", "instagram", None),
    ("ঘরোয়া রান্না আজকের রেসিপি", "youtube", None),
]


@pytest.fixture(scope="module")
def runtime():
    from app.ml.inference.content_bundles.runtime import BundleRuntime

    return BundleRuntime.load(_bundles(), _encoder())


def _same(trace_final: dict, prod_final: dict) -> list[str]:
    bad = []
    for dim, f in trace_final.items():
        g = prod_final[dim]
        if "labels" in f:
            if f["labels"] != g["labels"]:
                bad.append(dim)
        elif (f["label"], f["abstain"], f["decided_by"]) != (g["label"], g["abstain"], g["decided_by"]) or \
                abs(f["confidence"] - g["confidence"]) > 1e-4:
            bad.append(dim)
    return bad


@needs_bundles
def test_trace_matches_predict_batch(runtime):
    from scripts.monastery_caption.trace_v11 import trace

    for caption, platform, tags in CAPTIONS:
        t = trace(runtime, caption, platform, tags)
        assert [s["node"] for s in t["steps"]] == PATH == t["path"]
        assert tuple(t["final"]) == FINAL_ORDER
        assert t["bundles"] == runtime.bundle_ids
        prod = runtime.predict_batch([{"caption": caption, "stored_hashtags": tags}])[0].final
        assert _same(t["final"], prod) == [], caption[:20]
        steps = {s["node"]: s for s in t["steps"]}
        assert set(steps["A"]["dimensions"]) == {"commercial_intent", "language"}
        assert steps["category"]["component"] == "C1"  # v1.1: category via S2 from C1


def _list(value) -> list | None:
    """The reference stores lists (or their text form in older packs)."""
    if value is None or value == "None":
        return None
    return list(value) if not isinstance(value, str) else ast.literal_eval(value)


@needs_bundles
@pytest.mark.skipif(not REFERENCE.is_file(), reason="the private validation reference pack is not on disk")
def test_trace_reproduces_the_recorded_v11_decisions(runtime):
    import pyarrow.parquet as pq

    from scripts.monastery_caption.trace_v11 import trace

    rows = pq.read_table(REFERENCE).slice(0, 150).to_pylist()
    for row in rows:
        tags = _list(row["stored_hashtags"])
        f = trace(runtime, row["caption"], row["platform"].lower(), tags)["final"]
        for dim in ("category", "subcategory", "intent", "commercial_intent", "language"):
            assert f[dim]["label"] == row[f"{dim}_label"], dim
            assert str(f[dim]["abstain"]) == str(row[f"{dim}_abstain"]), dim
            assert f[dim]["decided_by"] == row[f"{dim}_decided_by"], dim
            assert abs(f[dim]["confidence"] - float(row[f"{dim}_confidence"])) <= 1e-4, dim
        for dim in ("subject_tags", "editorial_format"):
            # the same labels; production lists them by score, the reference alphabetically
            assert sorted(f[dim]["labels"]) == sorted(_list(row[f"{dim}_labels"]) or []), dim
