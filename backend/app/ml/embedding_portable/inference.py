"""Resumable inference with no SQLAlchemy or database credentials."""

import json
from datetime import UTC, datetime
from pathlib import Path

from app.ml.embedding_models.registry import load_model
from app.ml.embedding_portable.bundle import (
    FORMAT,
    load_bundle,
    seal,
    validate_result,
    validate_settings,
    write_json,
)
from app.ml.embedding_worker.chunking import make_chunks


def read_records(path):
    records = {}
    if Path(path).exists():
        with Path(path).open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if row["source_key"] in records:
                    raise ValueError("Duplicate checkpoint source")
                records[row["source_key"]] = row
    return records


def infer(
    bundle_path,
    output,
    *,
    model,
    revision,
    device="cpu",
    dimensions=None,
    chunk_tokens=480,
    batch_size=2,
    offline=False,
):
    if batch_size <= 0:
        raise ValueError("Batch size must be positive")
    bundle = load_bundle(bundle_path)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    # Crash-safe checkpoint: one atomic JSON file per completed source.
    checkpoints = output / "checkpoints"
    checkpoints.mkdir(exist_ok=True)
    encoder = load_model(
        model,
        revision=revision,
        device=device,
        dimensions=dimensions,
        chunk_tokens=chunk_tokens,
        offline=offline,
    )
    settings = encoder.settings()
    validate_settings(settings)
    manifest = dict(
        format=FORMAT,
        bundle_hash=bundle["bundle_hash"],
        configuration=settings,
        configuration_hash=seal(settings),
    )
    manifest_path = output / "manifest.json"
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_text())
        for key in manifest:
            if previous.get(key) != manifest[key]:
                raise ValueError(
                    "Checkpoint configuration or source bundle changed; use a new output folder"
                )
    # Mark incomplete before processing/resuming; importer refuses incomplete runs.
    manifest.update(
        status="RUNNING",
        device=encoder.device,
        batch_size=batch_size,
        started_at=datetime.now(UTC).isoformat(),
    )
    write_json(manifest_path, manifest)
    records = []
    for index, source in enumerate(bundle["sources"], 1):
        path = checkpoints / (seal(source["key"]) + ".json")
        if path.exists():
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["source_key"] != source["key"]:
                raise ValueError("Checkpoint key mismatch")
            validate_result(source, record, settings)
            state = "resumed"
        else:
            chunks = make_chunks(
                source["text"], encoder.tokenizer, encoder.spec.document_prefix, encoder.budget
            )
            vectors = []
            for offset in range(0, len(chunks), batch_size):
                vectors.extend(
                    encoder.encode_exact(
                        [c["embedded_text"] for c in chunks[offset : offset + batch_size]],
                        batch_size=batch_size,
                    ).tolist()
                )
            record = dict(
                source_key=source["key"],
                source_hash=source["digest"],
                chunks=chunks,
                vectors=vectors,
            )
            validate_result(source, record, settings)
            write_json(path, record)
            state = "written"
        records.append(record)
        print(f"{model} {index}/{len(bundle['sources'])} {state}", flush=True)
    temporary = output / "results.jsonl.tmp"
    with temporary.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    temporary.replace(output / "results.jsonl")
    manifest.update(
        status="COMPLETED",
        sources=len(records),
        chunks=sum(len(r["chunks"]) for r in records),
        results_hash=seal(records),
        finished_at=datetime.now(UTC).isoformat(),
    )
    write_json(manifest_path, manifest)
    print(f"Results: {output}", flush=True)
    return manifest
