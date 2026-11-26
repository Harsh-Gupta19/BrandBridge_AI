"""Modes for 02_train_c.ipynb (each resumable: finished trials are skipped, unfinished resume).

    ctx = setup(work="/content/cu", runs_root=DRIVE / "runs_p4")
    tune(ctx, "C1")        # 12 base trials, then 4 loss/weighting variants on the best (16 ≤ 20)
    tune(ctx, "C2")
    c3(ctx)                # ≤ 6, only if time allows
    seeds(ctx)             # best overall config, seeds 14 and 15
    learning_curve(ctx)    # 10 / 25 / 50 % of train (100 % = the best run)
    mtl_vs_stl(ctx)        # single-task category and format with the best config
    cost(ctx); export_best(ctx)

Tuning runs are logged as approach "C"; extras as "C-seed", "C-lc", "C-stl" (outside the budget).
"""

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments.runs import INDEX
from app.ml.training.content_understanding.model_c import grid
from app.ml.training.content_understanding.model_c.config import TrainConfig
from app.ml.training.content_understanding.model_c.train import Prepared, train_one

ENCODER_FOLDER = "encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"


@dataclass
class Context:
    prep: Prepared
    runs_root: Path
    encoder_dir: Path
    device: str
    inputs: dict[str, str]


def setup(work: str | Path, runs_root: str | Path, device: str = "cuda") -> Context:
    work, runs_root = Path(work), Path(runs_root)
    runs_root.mkdir(parents=True, exist_ok=True)
    dataset, features, encoder = work / "dataset_v1", work / "preprocess_v2", work / ENCODER_FOLDER
    data = D.load(dataset, features, None)
    ds_m = json.loads((dataset / "manifest.json").read_text())
    ft_m = json.loads((features / "manifest.json").read_text())
    inputs = {
        "dataset": ds_m["files"]["dataset_v1_trainval.parquet"]["sha256"],
        "preprocess": ft_m["freeze"]["file_sha256"]["features_trainval.parquet"],
        "encoder": json.loads((encoder / "encoder_reference.json").read_text())["encoder_revision"],
    }
    prep = Prepared(data, encoder, features, runs_root / "cache")
    return Context(prep, runs_root, encoder, device, inputs)


def _index(ctx: Context) -> pd.DataFrame:
    path = ctx.runs_root / INDEX
    return (
        pd.read_parquet(path)
        if path.exists()
        else pd.DataFrame(columns=["phase", "approach", "variant", "status"])
    )


def _config(ctx: Context, run_id: str) -> TrainConfig:
    return TrainConfig.from_dict(
        yaml.safe_load((ctx.runs_root / run_id / "config.yaml").read_text())["params"]
    )


def best(ctx: Context, variants=("C1", "C2", "C3"), approach: str = "C") -> tuple[TrainConfig, str]:
    idx = _index(ctx)
    done = idx[
        (idx.phase == "p4")
        & (idx.approach == approach)
        & (idx.status == "done")
        & idx.variant.isin(variants)
    ]
    if done.empty:
        raise SystemExit(f"no finished {approach} runs for {variants}")
    row = done.loc[done.primary_value.astype(float).idxmax()]
    return _config(ctx, row.run_id), row.run_id


def _train(ctx: Context, cfg: TrainConfig, approach: str = "C") -> dict[str, Any]:
    run_id, metrics = train_one(
        cfg, ctx.prep, ctx.runs_root, device=ctx.device, inputs=ctx.inputs, approach=approach
    )
    out = {
        "run_id": run_id,
        "variant": cfg.variant,
        "mean_primary": round(metrics["headline_mean_primary"], 4),
        **{
            h: round(m["subsets"]["pooled"][m["primary"]]["value"], 4)
            for h, m in metrics["dimensions"].items()
        },
    }
    print(json.dumps(out), flush=True)
    return out


def _budget_ok(ctx: Context, variant: str, planned: int) -> None:
    idx = _index(ctx)
    used = idx[(idx.phase == "p4") & (idx.approach == "C") & (idx.variant == variant)]
    if planned > grid.BUDGET[variant]:
        raise SystemExit(
            f"{variant}: {planned} planned trials exceed the budget {grid.BUDGET[variant]}"
        )
    if len(used.config_hash.unique() if len(used) else []) > grid.BUDGET[variant]:
        raise SystemExit(f"{variant}: budget already used")


def tune(ctx: Context, variant: str) -> pd.DataFrame:
    base = grid.base(variant)
    _budget_ok(ctx, variant, len(base) + 4)
    rows = [_train(ctx, cfg) for cfg in base]
    top = max(rows[: len(base)], key=lambda r: r["mean_primary"])
    rows += [_train(ctx, cfg) for cfg in grid.variants_of(_config(ctx, top["run_id"]))]
    return pd.DataFrame(rows).sort_values("mean_primary", ascending=False)


def c3(ctx: Context) -> pd.DataFrame:
    cfg, _ = best(ctx, ("C2",))
    trials = grid.c3_from(cfg)
    _budget_ok(ctx, "C3", len(trials))
    return pd.DataFrame([_train(ctx, t) for t in trials])


def seeds(ctx: Context) -> pd.DataFrame:
    cfg, run_id = best(ctx)
    rows = [{"run_id": run_id, "seed": cfg.seed, "note": "tuning run"}]
    rows += [_train(ctx, replace(cfg, seed=s), "C-seed") for s in (14, 15)]
    return pd.DataFrame(rows)


def learning_curve(ctx: Context) -> pd.DataFrame:
    cfg, run_id = best(ctx)
    rows = [_train(ctx, replace(cfg, train_fraction=f), "C-lc") for f in (0.1, 0.25, 0.5)]
    rows.append({"run_id": run_id, "train_fraction": 1.0, "note": "best tuning run"})
    return pd.DataFrame(rows)


def mtl_vs_stl(ctx: Context) -> pd.DataFrame:
    cfg, run_id = best(ctx)
    rows = [
        _train(ctx, replace(cfg, heads=(h,)), "C-stl") for h in ("category", "editorial_format")
    ]
    rows.append({"run_id": run_id, "note": "multi-task (best tuning run)"})
    return pd.DataFrame(rows)


def cost(ctx: Context, gpu_posts: int = 4096, cpu_posts: int = 512) -> dict[str, Any]:
    import torch

    from app.ml.training.content_understanding.model_c import cost as C
    from app.ml.training.content_understanding.model_c.model import MultiTaskModel, load_encoder

    cfg, run_id = best(ctx)
    model = MultiTaskModel(load_encoder(ctx.encoder_dir, cfg, verify=ctx.prep.verify), cfg)
    model.load_state_dict(
        torch.load(ctx.runs_root / run_id / "best.pt", map_location="cpu"), strict=False
    )
    val = np.flatnonzero(ctx.prep.data.validation)
    out = {"run_id": run_id, **C.size(model)}
    if torch.cuda.is_available():
        out["gpu"] = torch.cuda.get_device_name(0)
        out["gpu_posts_per_s"] = round(
            C.throughput(model, ctx.prep, cfg, val[:gpu_posts], "cuda"), 1
        )
    out["cpu_threads"] = torch.get_num_threads()
    out["cpu_posts_per_s"] = round(
        C.throughput(model, ctx.prep, replace(cfg, fp16=False), val[:cpu_posts], "cpu", 64), 1
    )
    (ctx.runs_root / run_id / "cost.json").write_text(json.dumps(out, indent=1) + "\n")
    return out


def export_best(ctx: Context) -> dict[str, Any]:
    from app.ml.training.content_understanding.model_c.export import export

    _, run_id = best(ctx)
    return export(
        ctx.runs_root / run_id,
        ctx.encoder_dir,
        ctx.runs_root / "bundles" / run_id,
        verify=ctx.prep.verify,
    )
