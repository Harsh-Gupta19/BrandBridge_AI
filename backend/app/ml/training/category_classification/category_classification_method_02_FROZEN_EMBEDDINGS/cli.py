"""Method 02 actions dispatched through the existing category-classifier CLI."""

from __future__ import annotations

import json
import sys
import time
import uuid
from datetime import UTC, datetime

from app.ml.training.category_classification.config import local_path, private_directory, write_json
from app.ml.training.category_classification.data_contract import verified_captions

from .cache import cache_identity, encode_cache, prepare_mapping, smoke, token_summary
from .config import METHOD, load_config
from .encoder import E5Encoder, download_model
from .inference import load_bundle, predict_captions
from .runner import candidate_settings, run


def dispatch(args) -> int:
    config = load_config(args.config)
    if args.action == "download":
        print(
            "Downloading only the pinned E5 snapshot; no caption data is sent to Hugging Face.",
            flush=True,
        )
        started = time.perf_counter()
        snapshot = download_model(config.encoder.model_copy(update={"local_files_only": False}))
        print(
            json.dumps(
                {
                    "snapshot": snapshot,
                    "download_or_cache_resolution_seconds": time.perf_counter() - started,
                    "boundary": "snapshot resolution and missing-file downloads; cached files are reused; excludes encoder loading",
                },
                indent=2,
            )
        )
        return 0
    if args.action == "predict":
        if args.bundle is None:
            raise ValueError("Method 02 predict requires --bundle inference_bundle_manifest.json")
        captions = list(args.caption)
        if args.caption_file:
            values = json.loads(args.caption_file.read_text())
            if not isinstance(values, list):
                raise ValueError("Caption file must be a JSON array of strings")
            captions.extend(values)
        if not captions:
            raise ValueError("Provide --caption or a JSON --caption-file")
        classifier, encoder, _ = load_bundle(args.bundle)
        print(
            json.dumps(
                predict_captions(classifier, encoder, captions), ensure_ascii=False, indent=2
            )
        )
        return 0
    data, metadata, audit = verified_captions(
        local_path(config.dataset_dir), config.expected_dataset_hash, config.expected_split_hash
    )
    context = {
        "dataset_hash": metadata["dataset_hash"],
        "split_hash": metadata["split_hash"],
        "cleaning_version": "nfc_whitespace_urls_mentions_v1",
        "shared_cleaning_configuration": metadata["preparation_config"]["cleaning"],
        "lowercase_distinction": "shared cleaner does not lowercase; Method01 lowercase option belongs to TF-IDF, not E5",
        "taxonomy_id": "category_taxonomy_v1_23",
    }
    if args.action == "inspect":
        print(
            json.dumps(
                {
                    "method": METHOD,
                    "hash_scope": "raw Parquet file bytes (SHA256)",
                    "context": context,
                    "counts": audit["splits"],
                    "provenance": data.groupby(["split", "data_provenance"])
                    .size()
                    .to_dict()
                    .__str__(),
                    "planned_candidates": candidate_settings(config, True),
                    "maximum_classifier_fits": config.max_candidates,
                    "encoder_revision": config.encoder.revision,
                    "model_files_available_only_after_explicit_download": True,
                },
                indent=2,
            )
        )
        return 0
    if args.action in {"report", "compare"}:
        if args.run_dir is None:
            raise ValueError("report/compare requires --run-dir")
        manifest = json.loads((args.run_dir / "manifest.json").read_text())
        if manifest["method_id"] != METHOD or manifest["status"] != "complete":
            raise ValueError("Expected a completed Method 02 run")
        print(args.run_dir / ("comparison.html" if args.action == "compare" else "report.html"))
        return 0
    if args.action not in {"token-audit", "smoke", "audit", "encode", "resume", "baseline", "tune"}:
        raise ValueError("Method 02 never prepares new data or splits; use the existing snapshot")
    started = time.perf_counter()
    encoder = E5Encoder(config.encoder)
    encoder.loading_seconds = time.perf_counter() - started
    print(
        f"Pinned E5 loaded: device={encoder.device}, dtype=float32, batch={config.encoder.batch_size}; no runtime fallback",
        flush=True,
    )
    if args.action in {"baseline", "tune"}:
        if args.cache is None:
            raise ValueError("Classifier runs require explicit --cache path; encode first")
        run(
            config,
            args.cache,
            encoder,
            tune=args.action == "tune",
            command=[sys.executable, *sys.argv],
        )
        return 0
    print(
        "Auditing actual tokenizer lengths for eligible pool Train/Development captions...",
        flush=True,
    )
    mapping, inputs = prepare_mapping(data, encoder)
    if args.action in {"token-audit", "smoke", "audit"}:
        directory = local_path(config.output_root) / (
            datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S")
            + "_"
            + METHOD
            + "_token_audit_"
            + uuid.uuid4().hex[:8]
        )
        private_directory(directory)
        write_json(directory / "config.json", config.model_dump())
        mapping.to_parquet(directory / "row_mapping.parquet", index=False)
        summary = token_summary(mapping)
        write_json(
            directory / "token_audit.json",
            {
                "by_split_and_provenance": summary,
                "tokens_include_prefix_and_specials": True,
                "encoder": encoder.identity,
                "encoder_loading_seconds": encoder.loading_seconds,
                "dataset_context": context,
            },
        )
        try:
            benchmark = smoke(encoder, data, mapping, inputs, config.smoke_size)
            write_json(directory / "smoke.json", benchmark)
            write_json(
                directory / "manifest.json",
                {
                    "status": "complete",
                    "encoder": encoder.identity,
                    "cache_identity": cache_identity(mapping, encoder, context),
                },
            )
        except Exception as error:
            write_json(
                directory / "manifest.json",
                {
                    "status": "failed",
                    "encoder": encoder.identity,
                    "error": f"{type(error).__name__}: {error}",
                },
            )
            raise
        print(
            json.dumps(
                {"audit_dir": str(directory), "token_summary": summary, "smoke": benchmark},
                indent=2,
            )
        )
    else:
        destination = encode_cache(local_path(config.cache_root), mapping, inputs, encoder, context)
        print("Validated embedding cache:", destination, flush=True)
    return 0
