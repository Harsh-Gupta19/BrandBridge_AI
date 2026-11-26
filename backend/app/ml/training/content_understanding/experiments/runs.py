"""Run folders and runs_index.parquet.

    run = Run.start(root, phase="p3", approach="A", variant="tfidf-lr", dimension="category",
                    seed=13, config={...}, inputs={...})      # writes config.yaml first
    ...train...
    run.finish(metrics, predictions, thresholds=..., model=...)   # or run.fail(exc)

Run id: {YYYYMMDD}_{phase}_{approach}_{variant}_{dimension}_s{seed}_{config_hash8}.
Folder: config.yaml, env.json (python, packages, platform, git sha + dirty), metrics.json,
predictions_val.parquet, thresholds.json, model.json (pointer), status. Every run, failed ones
included, is a row in runs_index.parquet (written atomically).
"""

import hashlib
import json
import os
import platform
import subprocess
import traceback
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[6]
INDEX = "runs_index.parquet"


def config_hash(config: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode()).hexdigest()[:8]


def git_state() -> dict[str, Any]:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=REPO, capture_output=True, text=True
        ).stdout.strip()

    return {"git_sha": git("rev-parse", "HEAD"), "git_dirty": bool(git("status", "--porcelain"))}


def environment() -> dict[str, Any]:
    env: dict[str, Any] = {"python": platform.python_version(), "platform": platform.platform()}
    for pkg in ("numpy", "pandas", "sklearn", "scipy", "torch", "transformers", "peft"):
        try:
            env[pkg] = __import__(pkg).__version__
        except ImportError:
            env[pkg] = None
    try:
        import torch

        if torch.cuda.is_available():
            env["gpu"] = torch.cuda.get_device_name(0)
            env["cuda"] = torch.version.cuda
    except ImportError:
        pass
    return env


def _write_index(root: Path, row: dict[str, Any]) -> None:
    path = root / INDEX
    frame = pd.read_parquet(path) if path.exists() else pd.DataFrame()
    frame = pd.concat(
        [
            frame[frame.get("run_id", pd.Series(dtype=str)) != row["run_id"]]
            if len(frame)
            else frame,
            pd.DataFrame([row]),
        ],
        ignore_index=True,
    )
    tmp = path.with_suffix(".tmp")
    frame.to_parquet(tmp, index=False)
    os.replace(tmp, path)


@dataclass
class Run:
    root: Path
    run_id: str
    folder: Path
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def start(
        cls,
        root: Path,
        *,
        phase: str,
        approach: str,
        variant: str,
        dimension: str,
        seed: int,
        config: dict[str, Any],
        inputs: dict[str, str],
    ) -> "Run":
        root = Path(root)
        full = {
            "phase": phase,
            "approach": approach,
            "variant": variant,
            "dimension": dimension,
            "seed": seed,
            "params": config,
            "inputs": inputs,
        }
        h = config_hash(full)
        run_id = f"{datetime.now(UTC):%Y%m%d}_{phase}_{approach}_{variant}_{dimension}_s{seed}_{h}"
        folder = root / run_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "config.yaml").write_text(yaml.safe_dump(full, sort_keys=False))
        env = {**environment(), **git_state(), "started_at": datetime.now(UTC).isoformat()}
        (folder / "env.json").write_text(json.dumps(env, indent=1) + "\n")
        (folder / "status").write_text("running\n")
        meta = {
            "run_id": run_id,
            "phase": phase,
            "approach": approach,
            "variant": variant,
            "dimension": dimension,
            "seed": seed,
            "config_hash": h,
            "git_sha": env["git_sha"],
            "git_dirty": env["git_dirty"],
            "dataset_sha256": inputs.get("dataset", ""),
            "preprocess_sha256": inputs.get("preprocess", ""),
            "started_at": env["started_at"],
            "params": json.dumps(config, sort_keys=True, default=str),
        }
        run = cls(root, run_id, folder, meta)
        _write_index(root, {**meta, "status": "running"})
        return run

    @classmethod
    def resume_or_start(cls, root: Path, **kw) -> "Run":
        """Reuse the unfinished (or finished) run of the same config, else start a new one."""
        root = Path(root)
        full = {
            "phase": kw["phase"],
            "approach": kw["approach"],
            "variant": kw["variant"],
            "dimension": kw["dimension"],
            "seed": kw["seed"],
            "params": kw["config"],
            "inputs": kw["inputs"],
        }
        h = config_hash(full)
        index = root / INDEX
        if index.exists():
            frame = pd.read_parquet(index)
            same = frame[(frame.config_hash == h) & (frame.phase == kw["phase"])]
            if len(same) and same.iloc[-1].status in ("running", "done"):
                row = same.iloc[-1]
                keys = (
                    "run_id",
                    "phase",
                    "approach",
                    "variant",
                    "dimension",
                    "seed",
                    "config_hash",
                    "git_sha",
                    "git_dirty",
                    "dataset_sha256",
                    "preprocess_sha256",
                    "started_at",
                    "params",
                )
                return cls(root, row.run_id, root / row.run_id, {k: row[k] for k in keys})
        return cls.start(root, **kw)

    def is_done(self) -> bool:
        status = self.folder / "status"
        return status.exists() and status.read_text().strip() == "done"

    def note_resume(self, epoch: int) -> None:
        env = json.loads((self.folder / "env.json").read_text())
        env.setdefault("resumes", []).append(
            {"at": datetime.now(UTC).isoformat(), "from_epoch": epoch, **environment()}
        )
        (self.folder / "env.json").write_text(json.dumps(env, indent=1) + "\n")

    def finish_multi(self, per_head: dict[str, dict[str, Any]], summary: dict[str, Any]) -> None:
        """Multi-task run: metrics per head (Phase 3 format) + predictions per head."""
        from app.ml.training.content_understanding.experiments.labels import spec

        metrics: dict[str, Any] = {"dimensions": {}, "summary": summary}
        for h, m in per_head.items():
            scores, post_ids, thr = m.pop("_scores"), m.pop("_post_ids"), m.pop("_thr")
            metrics["dimensions"][h] = m
            pred = pd.DataFrame(np.asarray(scores, dtype=np.float32), columns=list(spec(h).labels))
            pred.insert(0, "post_id", list(post_ids))
            pred.to_parquet(
                self.folder / f"predictions_val_{h}.parquet", index=False, compression="zstd"
            )
            if thr is not None:
                (self.folder / f"thresholds_{h}.json").write_text(
                    json.dumps(np.asarray(thr).tolist()) + "\n"
                )
        prim = {
            h: m["subsets"]["pooled"][m["primary"]]["value"]
            for h, m in metrics["dimensions"].items()
        }
        metrics["headline_mean_primary"] = float(np.mean(list(prim.values())))
        (self.folder / "metrics.json").write_text(
            json.dumps(metrics, indent=1, default=float) + "\n"
        )
        (self.folder / "status").write_text("done\n")
        _write_index(
            self.root,
            {
                **self.meta,
                "status": "done",
                "finished_at": datetime.now(UTC).isoformat(),
                "primary": "mean_primary",
                "primary_value": metrics["headline_mean_primary"],
                **{f"p_{h}": v for h, v in prim.items()},
            },
        )

    def finish(
        self,
        metrics: dict[str, Any],
        post_ids,
        scores: np.ndarray,
        labels,
        *,
        thresholds: dict | None = None,
        model: dict | None = None,
    ) -> None:
        (self.folder / "metrics.json").write_text(
            json.dumps(metrics, indent=1, default=float) + "\n"
        )
        pred = pd.DataFrame(np.asarray(scores, dtype=np.float32), columns=list(labels))
        pred.insert(0, "post_id", list(post_ids))
        pred.to_parquet(self.folder / "predictions_val.parquet", index=False, compression="zstd")
        (self.folder / "thresholds.json").write_text(json.dumps(thresholds or {}, indent=1) + "\n")
        (self.folder / "model.json").write_text(
            json.dumps(model or {"saved": False}, indent=1) + "\n"
        )
        (self.folder / "status").write_text("done\n")
        pooled = metrics["subsets"]["pooled"]
        head = {k: pooled[k]["value"] for k in ("macro_f1", "micro_f1", "macro_f1_all_labels")}
        _write_index(
            self.root,
            {
                **self.meta,
                "status": "done",
                "finished_at": datetime.now(UTC).isoformat(),
                "primary": metrics["primary"],
                "primary_value": pooled[metrics["primary"]]["value"],
                "platform_mean": metrics["subsets"]
                .get("platform_mean", {})
                .get(metrics["primary"], {})
                .get("value"),
                **head,
            },
        )

    def fail(self, exc: BaseException) -> None:
        (self.folder / "error.txt").write_text("".join(traceback.format_exception(exc)))
        (self.folder / "status").write_text("failed\n")
        _write_index(
            self.root,
            {
                **self.meta,
                "status": "failed",
                "finished_at": datetime.now(UTC).isoformat(),
                "error": f"{type(exc).__name__}: {exc}"[:300],
            },
        )


def export_to_git(root: Path, results_dir: Path, run_ids: list[str] | None = None) -> int:
    """Copy config.yaml + metrics.json of finished runs into the committed results folder (D72)."""
    index = pd.read_parquet(Path(root) / INDEX)
    done = index[index.status == "done"]
    if run_ids is not None:
        done = done[done.run_id.isin(run_ids)]
    for run_id in done.run_id:
        dst = Path(results_dir) / run_id
        dst.mkdir(parents=True, exist_ok=True)
        for name in ("config.yaml", "metrics.json"):
            (dst / name).write_bytes((Path(root) / run_id / name).read_bytes())
    return len(done)


def merge_runs(src_root: Path, dst_root: Path) -> dict[str, int]:
    """Bring runs from another runs folder (e.g. Colab's runs_p3_A on Drive) into `dst_root`:
    copy run folders that are missing and append their index rows (one row per run_id; a finished
    row wins over a running or failed one)."""
    import shutil

    src_root, dst_root = Path(src_root), Path(dst_root)
    src = pd.read_parquet(src_root / INDEX)
    copied = 0
    for run_id in src.run_id:
        if not (dst_root / run_id).exists() and (src_root / run_id).exists():
            shutil.copytree(src_root / run_id, dst_root / run_id)
            copied += 1
    dst_path = dst_root / INDEX
    dst = pd.read_parquet(dst_path) if dst_path.exists() else pd.DataFrame()
    both = pd.concat([dst, src], ignore_index=True)
    both["_rank"] = both.status.map({"done": 2, "running": 1, "failed": 0}).fillna(0)
    merged = both.sort_values("_rank").drop_duplicates("run_id", keep="last").drop(columns="_rank")
    tmp = dst_path.with_suffix(".tmp")
    merged.to_parquet(tmp, index=False)
    os.replace(tmp, dst_path)
    return {"copied_folders": copied, "index_rows": len(merged), "from_source": len(src)}
