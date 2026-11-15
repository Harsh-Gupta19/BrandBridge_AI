"""Immutable chunks with durable completion records and strict readback."""

from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path

from app.ml.inference.category_files import file_hash


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_verified(path: Path, value: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = value.encode("utf-8") if isinstance(value, str) else value
    pending = path.with_name(path.name + ".pending_" + uuid.uuid4().hex)
    with pending.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    if pending.read_bytes() != raw:
        raise OSError("Output readback differs; incomplete write retained: " + str(pending))
    os.replace(pending, path)
    if path.read_bytes() != raw:
        raise OSError("Output final readback differs: " + str(path))


def json_verified(path: Path, value) -> None:
    write_verified(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def chunks(root: Path, candidate: str) -> list[dict]:
    folder = root / "chunks" / candidate
    if not folder.exists():
        return []
    markers = list(sorted(folder.glob("*.complete.json")))
    committed_files = set()
    result = []
    seen = set()
    for marker in markers:
        record = read_json(marker)
        data = folder / record["file"]
        if data.parent != folder or not data.is_file() or file_hash(data) != record["sha256"]:
            raise ValueError("Missing/corrupt committed chunk: " + str(marker))
        committed_files.add(data.name)
        rows = read_json(data)
        if len(rows) != record["count"] or [r["row_id"] for r in rows] != record["row_ids"]:
            raise ValueError("Chunk completion metadata differs: " + str(marker))
        for row in rows:
            if row["candidate_id"] != candidate or row["row_id"] in seen:
                raise ValueError("Duplicate row or candidate mismatch in committed chunks")
            if row["execution_status"] != "success":
                raise ValueError("Only successful predictions may be committed in chunks")
            seen.add(row["row_id"])
            result.append(row)
    # A finalized chunk without its marker is incomplete, never silently consumed.
    orphans = {
        p.name for p in folder.glob("*.json") if not p.name.endswith(".complete.json")
    } - committed_files
    if orphans:
        raise ValueError(
            "Uncommitted chunk files; inspect/recover before resume: " + str(sorted(orphans))
        )
    return result


def commit_chunk(local: Path, drive: Path, candidate: str, rows: list[dict]) -> float:
    import time

    start = time.perf_counter()
    name = uuid.uuid4().hex + ".json"
    relative = Path("chunks") / candidate / name
    json_verified(local / relative, rows)
    # Write data then durable marker; no successful-row credit until both validate.
    write_verified(drive / relative, (local / relative).read_bytes())
    marker = {
        "file": name,
        "sha256": file_hash(local / relative),
        "count": len(rows),
        "row_ids": [r["row_id"] for r in rows],
    }
    json_verified(drive / relative.with_suffix(".complete.json"), marker)
    json_verified(local / relative.with_suffix(".complete.json"), marker)
    if read_json(drive / relative.with_suffix(".complete.json")) != marker:
        raise OSError("Chunk completion readback failed")
    return time.perf_counter() - start


def publish(local: Path, drive: Path, name: str, value) -> None:
    json_verified(local / name, value)
    write_verified(drive / name, (local / name).read_bytes())


def recover_chunk(run: Path, candidate: str, chunk_name: str) -> Path:
    """Explicitly quarantine one orphan/corrupt chunk; never an automatic repair."""
    if Path(chunk_name).name != chunk_name or not chunk_name.endswith(".json"):
        raise ValueError("Choose an explicit chunk basename")
    source = run / "chunks" / candidate / chunk_name
    destination = run / "quarantine" / uuid.uuid4().hex
    destination.mkdir(parents=True, exist_ok=False)
    for path in [source, source.with_suffix(".complete.json")]:
        if path.exists():
            shutil.move(path, destination / path.name)
    return destination
