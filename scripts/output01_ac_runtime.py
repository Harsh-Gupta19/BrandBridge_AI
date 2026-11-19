"""Phase1 asset audit and explicit non-Test dry run; no DB or model download."""

from __future__ import annotations

import argparse
import csv
import json
import os
import resource
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.ml.inference.output01_ac_assets import (
    Output01InitializationError,
    digest,
    selection_lock,
    verify_assets,
)


def asset_audit(bundle, encoder, output):
    lock = selection_lock()
    bundle_source = (
        "/content/drive/MyDrive/BrandBridge_Output01_FrozenE5_v1/aligned_selection/"
        + lock["release"]
        + "/"
        + lock["workflow"]
        + "/selections/AC/"
        + lock["bundle_id"]
        + "/bundle"
    )
    encoder_source = (
        "/content/drive/MyDrive/BrandBridge_Output01_FrozenE5_v1/inference/encoder_assets/encoder_"
        + lock["encoder_revision"]
    )
    rows = []
    for kind, root, src in [
        ("bundle", bundle, bundle_source),
        ("encoder", encoder, encoder_source),
    ]:
        for name, info in lock["transfer_files"][kind].items():
            destination = root / name
            status = (
                "PENDING"
                if not destination.is_file()
                else (
                    "PASS"
                    if digest(destination) == info["sha256"]
                    and destination.stat().st_size == info["bytes"]
                    else "FAIL"
                )
            )
            rows.append(
                {
                    "kind": kind,
                    "source_path": src + "/" + name,
                    "destination": str(destination),
                    "expected_sha256": info["sha256"],
                    "bytes": info["bytes"],
                    "status": status,
                }
            )
    contract = {"status": "PENDING", "reason": "Complete local assets not yet staged."}
    if all(r["status"] == "PASS" for r in rows):
        try:
            v = verify_assets(bundle, encoder)
            contract = {
                "status": "PASS",
                "model_version": v["model_version"],
                "checkpoints": 4,
                "suppressed_tags": 47,
                "available_tags": 43,
            }
        except Output01InitializationError as exc:
            contract = {"status": "FAIL", "error_code": exc.code, "reason": str(exc)}
    result = {
        "files": rows,
        "contract_verification": contract,
        "real_dry_run": "PENDING",
        "embedding_parity": "UNAVAILABLE: no genuine reference for this sample supplied",
        "prediction_parity": "UNAVAILABLE: historical50 outputs are not A+C references",
        "test_accessed": False,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "asset_verification.json").write_text(json.dumps(result, indent=2) + "\n")
    with (output / "asset_transfer_list.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return result


def safe_sample(root):
    # Verify the existing selection package before reading its caption file.
    from experiments.output_01.portable.brandbridge_output01.val_io import verified

    verified(root)
    a = json.loads((root / "selection_audit.json").read_text())
    required = {
        "selected": 50,
        "membership_rows_excluded": 95877,
        "post_id_overlap_with_95877": 0,
        "snapshot_model_input_overlap": 0,
        "original_protected_and_internal_test_creators_excluded": True,
        "exploratory_not_independent_accuracy_evaluation": True,
    }
    if any(a.get(k) != v for k, v in required.items()):
        raise ValueError("sample provenance cannot establish allowed non-Test scope")
    records = [
        json.loads(line)
        for line in (root / "captions_25_instagram_25_youtube.jsonl")
        .read_text()
        .splitlines()
    ]
    if len(records) != 50:
        raise ValueError("sample count mismatch")
    with (root / "captions_review.csv").open(newline="") as f:
        review = list(csv.DictReader(f))
    mapped = {r["post_id"]: r for r in review}
    if len(mapped) != 50 or {r["post_id"] for r in records} != set(mapped):
        raise ValueError("sample identity join mismatch")
    for record in records:
        caption = record["caption"]
        exported = mapped[record["post_id"]]["caption"]
        expected = (
            "'" + caption
            if caption.lstrip().startswith(("=", "+", "-", "@"))
            else caption
        )
        if exported != expected:
            raise ValueError("sample caption join mismatch")
    return [
        {
            "content_item_id": r["post_id"],
            "caption": r["caption"],
            "platform": mapped[r["post_id"]]["platform"],
            "stored_hashtags": r.get("stored_hashtags"),
        }
        for r in records
    ], a


def dry_run(bundle, encoder, sample, output):
    records, a = safe_sample(sample)
    from backend.app.ml.inference.output01 import Output01Adapter
    from backend.app.services.output01_inference import Output01InferenceService

    service = Output01InferenceService(
        Output01Adapter.load_ac(bundle, encoder, device="cpu")
    )
    first = service.predict_batch(records)
    # Separate reload check, not a substitute for reference parity.
    second = Output01InferenceService(
        Output01Adapter.load_ac(bundle, encoder, device="cpu")
    ).predict_batch(records)

    def stable(row):
        return row.model_dump(exclude={"timing_ms"})

    determinism = all(
        stable(x) == stable(y) for x, y in zip(first, second, strict=True)
    )
    edge = [
        {"content_item_id": f"edge_{i}", "platform": "instagram", "caption": caption}
        for i, caption in enumerate(
            [
                "नमस्ते आज योग सीखें",
                "Aaj workout karte hain",
                "😀😀",
                " #yoga",
                "https://example.com",
                "",
                "योग " * 300,
            ]
        )
    ]
    edge.append(
        {"content_item_id": "invalid_caption", "platform": "youtube", "caption": 5}
    )
    edge_rows = service.predict_batch(edge)
    if (
        edge_rows[2].status != "gated"
        or edge_rows[4].status != "gated"
        or edge_rows[5].status != "gated"
        or edge_rows[-1].status != "failed"
        or edge_rows[-2].truncated is not True
    ):
        raise RuntimeError("dry-run edge invariant failed")
    timings = []
    for size in (1, 32, 256):
        batch = [records[i % len(records)] for i in range(size)]
        started = time.perf_counter()
        result = service.predict_batch(batch)
        elapsed = (time.perf_counter() - started) * 1000
        timings.append(
            {
                "batch_size": size,
                "encoder_chunk_size": 64,
                "total_ms": elapsed,
                "ms_per_row": elapsed / size,
                "repeated_sample_rows": size > len(records),
                "unique_captions": min(size, len(records)),
                "status_counts": dict(Counter(x.status for x in result)),
            }
        )
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_bytes = peak if sys.platform == "darwin" else peak * 1024
    output.mkdir(parents=True, exist_ok=False)
    (output / "predictions.jsonl").write_text(
        "".join(json.dumps(r.model_dump(), ensure_ascii=False) + "\n" for r in first)
    )
    report = {
        "status_counts": dict(Counter(r.status for r in first)),
        "sample_provenance": a,
        "save_reload_determinism": {"passed": determinism, "is_Colab_parity": False},
        "reference_parity": {
            "embedding": "UNAVAILABLE: no genuine A+C/v13 reference supplied",
            "prediction": "UNAVAILABLE: historical outputs not A+C references",
            "token_ids": "UNAVAILABLE: no independent Colab token reference supplied",
            "preprocessing": "Exact frozen function reused; separate reference comparison unavailable",
        },
        "edge_statuses": [r.model_dump(exclude={"timing_ms"}) for r in edge_rows],
        "CPU_timings": timings,
        "peak_process_RSS_bytes": peak_bytes,
        "peak_scope": "whole process high-water mark includes two runtimes during reload check; not isolated per-batch peak",
        "timing_scope": "wall clock, no loading time, single measurement; not a production latency guarantee",
        "test_accessed": False,
        "external_unseen_accessed": False,
    }
    (output / "dry_run_summary.json").write_text(json.dumps(report, indent=2) + "\n")
    if not determinism:
        raise RuntimeError("reload determinism failed; report saved")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("verify-assets", "dry-run"))
    p.add_argument(
        "--bundle",
        type=Path,
        default=Path(os.environ["OUTPUT01_BUNDLE_DIR"])
        if os.environ.get("OUTPUT01_BUNDLE_DIR")
        else None,
    )
    p.add_argument(
        "--encoder",
        type=Path,
        default=Path(os.environ["OUTPUT01_ENCODER_DIR"])
        if os.environ.get("OUTPUT01_ENCODER_DIR")
        else None,
    )
    p.add_argument("--output", type=Path, required=True)
    p.add_argument(
        "--sample",
        type=Path,
        default=ROOT
        / ".local/output_01/exploratory_samples/sample_20261119T051152162117Z",
    )
    a = p.parse_args()
    if a.bundle is None or a.encoder is None:
        p.error(
            "Set explicit --bundle/--encoder or OUTPUT01_BUNDLE_DIR/OUTPUT01_ENCODER_DIR; no fallback."
        )
    for dest in (a.bundle, a.encoder, a.sample):
        if a.output.resolve().is_relative_to(
            dest.resolve()
        ) or dest.resolve().is_relative_to(a.output.resolve()):
            p.error("output must be separate from sources")
    result = (
        asset_audit(a.bundle, a.encoder, a.output)
        if a.command == "verify-assets"
        else dry_run(a.bundle, a.encoder, a.sample, a.output)
    )
    print(
        json.dumps(
            result
            if a.command == "verify-assets"
            else {"output": str(a.output), "status_counts": result["status_counts"]},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
