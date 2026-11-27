"""Modes for 02_train_c.ipynb (each resumable: finished trials are skipped, unfinished resume).

    ctx = setup(work="/content/cu", runs_root=DRIVE / "runs_p4")
    tune(ctx, "C1")        # 12 base + 4 variants, then the best config with 10 epochs (17, D127)
    tune(ctx, "C2")        # 6 base (weak-neg 0.1, 10 epochs), + uncertainty weighting (7, D128)
    c3(ctx)                # ≤ 6, only if time allows
    seeds(ctx)             # final config (D143 choice + D144 structured verdict), seeds 14, 15
    # multi- vs single-task is not run here: moved to the follow-up experiment (D154)
    learning_curve(ctx)    # 10 / 25 / 50 % of train (100 % = the best run)
    c2_edge(ctx)           # 2 C2 trials beyond the grid edge, before the structured trial (D136)
    structured(ctx)        # after C1 and C2: ONE trial, structured features before 2 heads (D109)
    c1_long(ctx)           # C1's best with up to 15 epochs (D142)
    c_hidden(ctx); c_extract(ctx)   # Phase 8: final config without the 3 held-out labels (D157)
    c_ablations(ctx, DRIVE / "phase6" / "c_inputs")  # top 3 Phase 6 ablations on C2's best (D140)
    cost(ctx); export_best(ctx)

Tuning runs are logged as approach "C"; extras as "C-seed", "C-lc" (outside the budget);
input ablations as "C-abl" (inside the C2 budget, never selected, D140).
"""

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments.labels import PRIMARY, spec
from app.ml.training.content_understanding.experiments.runs import INDEX
from app.ml.training.content_understanding.model_c import grid
from app.ml.training.content_understanding.model_c.config import TrainConfig
from app.ml.training.content_understanding.model_c.train import Prepared, train_one

ENCODER_FOLDER = "encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"
STRUCTURED_HEADS = ("category", "commercial_intent")  # where B+ helped the trained heads (D104)
STRUCTURED_CHECK = "structured_check.json"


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


def _uses_structured(params: str) -> bool:
    return bool(json.loads(params).get("structured_heads"))


def _kept(ctx: Context, run_id: str) -> bool:
    """A structured-features trial is eligible only if its check passed (D109, D111)."""
    path = ctx.runs_root / run_id / STRUCTURED_CHECK
    return path.exists() and bool(json.loads(path.read_text())["keep"])


def best(
    ctx: Context, variants=("C1", "C2", "C3"), approach: str = "C", *, text_only: bool = False
) -> tuple[TrainConfig, str]:
    """Best finished run by validation mean primary. Structured-features trials count only when
    kept, and never when `text_only`. Input ablations ("C-abl") are another approach: never here."""
    idx = _index(ctx)
    done = idx[
        (idx.phase == "p4")
        & (idx.approach == approach)
        & (idx.status == "done")
        & idx.variant.isin(variants)
    ]
    if len(done):
        structured_rows = done.params.map(_uses_structured)
        eligible = ~structured_rows | (done.run_id.map(lambda r: _kept(ctx, r)) & (not text_only))
        done = done[eligible]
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
    _budget_ok(ctx, variant, len(base) + grid.N_VARIANTS[variant] + grid.N_EXTENDED.get(variant, 0))
    rows = [_train(ctx, cfg) for cfg in base]
    top = max(rows[: len(base)], key=lambda r: r["mean_primary"])
    rows += [_train(ctx, cfg) for cfg in grid.variants_for(variant, _config(ctx, top["run_id"]))]
    if grid.N_EXTENDED.get(variant):  # C1: its best single configuration, up to 10 epochs (D127)
        best_cfg = _config(ctx, max(rows, key=lambda r: r["mean_primary"])["run_id"])
        rows.append(_train(ctx, grid.extended(best_cfg)))
    return pd.DataFrame(rows).sort_values("mean_primary", ascending=False)


def edge_followup(edge_rows: list[dict], base_rows: list[dict]) -> dict | None:
    """D137: the best edge trial if it beats the best C2 base trial (equal weighting) on the
    validation mean primary (the metric `tune` uses to choose a base for its variants)."""
    if not edge_rows or not base_rows:
        return None
    best_edge = max(edge_rows, key=lambda r: r["mean_primary"])
    best_base = max(base_rows, key=lambda r: r["mean_primary"])
    return best_edge if best_edge["mean_primary"] > best_base["mean_primary"] else None


def c2_edge(ctx: Context) -> pd.DataFrame:
    """D136: two C2 trials beyond the grid edge (encoder 8e-5 / head 1e-3; encoder 4e-5 /
    head 2e-3). D137: if one beats the best C2 base trial, ONE more trial = that edge config +
    uncertainty weighting (C2 <= 13); otherwise none. Finished trials are skipped."""
    trials = grid.c2_edge()
    idx = _index(ctx)
    used = idx[(idx.phase == "p4") & (idx.approach == "C") & (idx.variant == "C2")]
    done_hashes = set(used.params.map(_cfg_hash)) if len(used) else set()
    new = [c for c in trials if c.hash() not in done_hashes]
    _budget_ok(ctx, "C2", used.config_hash.nunique() + len(new) + 1)
    edge_rows = [_train(ctx, cfg) for cfg in trials]
    base_rows = [_train(ctx, cfg) for cfg in grid.base("C2")]  # finished: read back, not retrained
    win = edge_followup(edge_rows, base_rows)
    rows = list(edge_rows)
    if win is not None:
        rows.append(_train(ctx, replace(_config(ctx, win["run_id"]), head_weighting="uncertainty")))
    decision = {
        "best_base_mean_primary": max(r["mean_primary"] for r in base_rows),
        "best_edge_mean_primary": max(r["mean_primary"] for r in edge_rows),
        "uncertainty_followup": win["run_id"] if win else None,
    }
    print(json.dumps({"c2_edge_decision": decision}), flush=True)
    return pd.DataFrame(rows)


def _cfg_hash(params: str) -> str:
    return TrainConfig.from_dict(json.loads(params)).hash()


C_ABLATIONS = ("tags_off", "boilerplate_off", "len512")


def c_ablations(ctx: Context, inputs_dir: Path) -> dict[str, Any]:
    """D140: the top 3 Phase 6 input ablations confirmed on C2's best text-only configuration
    (same seed; only the input changes; len512 also sets max_length 512). Each is compared with
    the base run on every head (paired creator bootstrap). Logged as approach "C-abl": counted
    in the C2 budget, never selected. Inputs are checked against inputs_dir/SHA256SUMS."""
    from app.ml.training.content_understanding import colab

    inputs_dir = Path(inputs_dir)
    sums = colab.read_sums(inputs_dir / "SHA256SUMS")
    colab.verify(inputs_dir, sums, [f"{v}.parquet" for v in C_ABLATIONS])
    base_cfg, base_id = best(ctx, ("C2",), text_only=True)
    idx = _index(ctx)
    used = idx[(idx.phase == "p4") & idx.approach.isin(["C", "C-abl"]) & (idx.variant == "C2")]
    planned = [
        replace(base_cfg, input_variant=v, max_length=512 if v == "len512" else base_cfg.max_length)
        for v in C_ABLATIONS
    ]
    done = set(used.params.map(_cfg_hash)) if len(used) else set()
    new = sum(c.hash() not in done for c in planned)
    if used.config_hash.nunique() + new > grid.BUDGET["C2"]:
        raise SystemExit("C2: budget exceeded by the ablations")
    out: dict[str, Any] = {
        "base": {"run_id": base_id, "config": base_cfg.to_dict()},
        "ablations": {},
    }
    try:
        for v, cfg in zip(C_ABLATIONS, planned, strict=True):
            ctx.prep.use_input(v, inputs_dir / f"{v}.parquet")
            row = _train(ctx, cfg, "C-abl")
            out["ablations"][v] = {**row, **ablation_check(ctx, row["run_id"], base_id)}
    finally:
        ctx.prep.use_input("default")
    print(json.dumps({v: {h: round(d["pooled"]["diff"], 4) for h, d in a["heads"].items()}
                      for v, a in out["ablations"].items()}), flush=True)  # fmt: skip
    return out


def ablation_check(ctx: Context, run_id: str, base_id: str) -> dict[str, Any]:
    """Paired difference (ablation − base) on every head; written to the ablation's folder."""
    frame = ctx.prep.data.frame.set_index("post_id", drop=False)
    heads = {}
    for h in _config(ctx, run_id).heads:
        s = spec(h)
        labels = list(s.labels)
        ids, sa, ta = _head_outputs(ctx.runs_root / run_id, h, labels)
        _, sb, tb = _head_outputs(ctx.runs_root / base_id, h, labels, ids)
        heads[h] = M.paired_difference(s, frame.loc[ids], sa, sb, ta, tb)["subsets"]
    out = {"run_id": run_id, "base": base_id, "rule": "D140", "heads": heads}
    (ctx.runs_root / run_id / "ablation_check.json").write_text(
        json.dumps(out, indent=1, default=float) + "\n"
    )
    return out


def c3(ctx: Context) -> pd.DataFrame:
    cfg, _ = best(ctx, ("C2",))
    trials = grid.c3_from(cfg)
    _budget_ok(ctx, "C3", len(trials))
    return pd.DataFrame([_train(ctx, t) for t in trials])


def c1_long(ctx: Context) -> pd.DataFrame:
    """D142: C1's best single configuration with up to 15 epochs (patience 2), C1 <= 18 of 20."""
    cfg, _ = best(ctx, ("C1",), text_only=True)
    trial = grid.c1_long(cfg)
    idx = _index(ctx)
    used = idx[(idx.phase == "p4") & (idx.approach == "C") & (idx.variant == "C1")]
    done = set(used.params.map(_cfg_hash)) if len(used) else set()
    _budget_ok(ctx, "C1", used.config_hash.nunique() + (trial.hash() not in done))
    return pd.DataFrame([_train(ctx, trial)])


def mean_primary_boot(ctx: Context, run_id: str, n_boot: int = 1000, seed: int = 20261126):
    """Validation mean primary over heads and its creator-bootstrap draws (shared resamples, so
    two runs on the same posts give a paired difference)."""
    frame = ctx.prep.data.frame.set_index("post_id", drop=False)
    creators = np.unique(ctx.prep.data.frame[ctx.prep.data.validation].creator_pid)
    mult = M._resample(len(creators), n_boot, seed)
    code = pd.Series(np.arange(len(creators)), index=creators)
    point, draws = [], []
    for h in _config(ctx, run_id).heads:
        s = spec(h)
        ids, sc, thr = _head_outputs(ctx.runs_root / run_id, h, list(s.labels))
        f = frame.loc[ids]
        pred = M.predict(s, sc, thr)
        c = M.creator_counts(
            s, s.gold(f), pred, f.sample_weight.to_numpy(float),
            code[f.creator_pid].to_numpy(), len(creators),
        )  # fmt: skip
        meas = np.array(s.measurable)
        metric = PRIMARY[h]
        point.append(float(M.f1_scores(c.sum(0), meas)[metric]))
        draws.append(
            M.f1_scores(
                (mult @ c.reshape(len(creators), -1)).reshape(n_boot, len(s.labels), 3), meas
            )[metric]
        )
    return float(np.mean(point)), np.mean(draws, axis=0)


def choose_variant(ctx: Context) -> dict[str, Any]:
    """D143: single best text-only C1 vs C2 configuration by validation mean primary, paired
    creator bootstrap; if the interval of C2 − C1 includes 0, choose C1 (LoRA: fewer trained
    weights, base frozen, smaller bundle) — ties go to the simpler variant."""
    (c1_cfg, c1_id), (c2_cfg, c2_id) = (best(ctx, (v,), text_only=True) for v in ("C1", "C2"))
    m1, b1 = mean_primary_boot(ctx, c1_id)
    m2, b2 = mean_primary_boot(ctx, c2_id)
    d = b2 - b1
    lo, hi = float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))
    chosen = "C2" if lo > 0 else "C1"
    out = {
        "rule": "D143", "C1": {"run_id": c1_id, "mean_primary": m1}, "C2": {"run_id": c2_id, "mean_primary": m2},
        "c2_minus_c1": {"diff": m2 - m1, "ci95": [lo, hi]}, "chosen": chosen,
    }  # fmt: skip
    (ctx.runs_root / "c_choice.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({"c_choice": out}), flush=True)
    return out


def final_config(ctx: Context) -> tuple[TrainConfig, str]:
    """D143 / D144: the chosen variant's best text-only configuration, with the structured
    features before category / commercial intent if the structured trial was kept (its verdict
    applies to whichever variant is chosen). Returns the config and its seed-13 run (trained
    here when it does not exist yet, e.g. C1 + structured features)."""
    chosen = choose_variant(ctx)["chosen"]
    cfg, run_id = best(ctx, (chosen,), text_only=True)
    idx = _index(ctx)
    kept = [
        r
        for r in idx[(idx.phase == "p4") & (idx.approach == "C") & (idx.status == "done")].run_id
        if _uses_structured(idx.set_index("run_id").params[r]) and _kept(ctx, r)
    ]
    if kept:
        cfg = replace(cfg, structured_heads=STRUCTURED_HEADS)
        run_id = _train(ctx, cfg)["run_id"]
    print(
        json.dumps(
            {"final_config": {"variant": chosen, "structured": bool(kept), "run_id": run_id}}
        ),
        flush=True,
    )
    return cfg, run_id


def seeds(ctx: Context) -> pd.DataFrame:
    cfg, run_id = final_config(ctx)
    rows = [{"run_id": run_id, "seed": cfg.seed, "note": "seed 13 (final configuration)"}]
    rows += [_train(ctx, replace(cfg, seed=s), "C-seed") for s in (14, 15)]
    return pd.DataFrame(rows)


def learning_curve(ctx: Context) -> pd.DataFrame:
    cfg, run_id = final_config(ctx)
    rows = [_train(ctx, replace(cfg, train_fraction=f), "C-lc") for f in (0.1, 0.25, 0.5)]
    rows.append({"run_id": run_id, "train_fraction": 1.0, "note": "final configuration"})
    return pd.DataFrame(rows)


def c_hidden(ctx: Context) -> dict[str, Any]:
    """D157: the final configuration trained with the three held-out labels hidden from the
    targets (approach "C-p8", outside the tuning budget, like seeds)."""
    cfg, run_id = final_config(ctx)
    from app.ml.training.content_understanding.experiments.phase8 import hidden as HD

    trial = replace(cfg, hidden_labels=tuple(HD.HIDDEN.values()))
    try:
        ctx.prep.hide_labels(True)
        row = _train(ctx, trial, "C-p8")
    finally:
        ctx.prep.hide_labels(False)
    return {**row, "full_run": run_id}


def c_extract(ctx: Context, run_id: str | None = None, batch_size: int = 256) -> dict[str, Any]:
    """Pooled (mean) encoder vectors of a C run for every train + validation post, plus the three
    held-out labels' definition texts ("passage: " name + definition), for the CPU few-shot
    methods (D157). Default: the latest finished C-p8 run. Written into the run's folder."""
    import torch

    from app.ml.training.content_understanding import embed
    from app.ml.training.content_understanding.experiments.phase8 import hidden as HD
    from app.ml.training.content_understanding.model_c import dataset as ds
    from app.ml.training.content_understanding.model_c.model import MultiTaskModel, load_encoder

    if run_id is None:
        idx = _index(ctx)
        g = idx[(idx.approach == "C-p8") & (idx.status == "done")]
        run_id = g.sort_values("finished_at").run_id.iloc[-1]
    cfg = _config(ctx, run_id)
    model = MultiTaskModel(load_encoder(ctx.encoder_dir, cfg, verify=ctx.prep.verify), cfg).to(
        ctx.device
    )
    model.load_state_dict(
        torch.load(ctx.runs_root / run_id / "best.pt", map_location=ctx.device), strict=False
    )
    model.eval()

    @torch.no_grad()
    def pooled(token_lists):
        ids, mask = ds.pad(token_lists, ctx.prep.tokenizer.pad_token_id)
        ids, mask = torch.from_numpy(ids).to(ctx.device), torch.from_numpy(mask).to(ctx.device)
        with torch.autocast(device_type="cuda" if str(ctx.device).startswith("cuda") else "cpu",
                            dtype=torch.float16, enabled=str(ctx.device).startswith("cuda")):  # fmt: skip
            out = model.encoder(input_ids=ids, attention_mask=mask).last_hidden_state
        m = mask.unsqueeze(-1).to(out.dtype)
        return ((out * m).sum(1) / m.sum(1).clamp(min=1e-9)).float().cpu().numpy()

    n = len(ctx.prep.data.frame)
    order = np.argsort(ctx.prep.lengths, kind="stable")
    vecs = np.zeros((n, model.encoder.config.hidden_size), dtype=np.float32)
    for start in range(0, n, batch_size):
        b = order[start : start + batch_size]
        vecs[b] = pooled([ctx.prep.tokens[i].astype(np.int64) for i in b])
    texts = embed.label_texts("name_definition")
    defs = {}
    for dim, lab in HD.HIDDEN.items():
        text = dict(texts[dim])[lab]
        tok = ctx.prep.tokenizer(text, truncation=True, max_length=256)["input_ids"]
        defs[dim] = pooled([np.asarray(tok, dtype=np.int64)])[0].tolist()
    folder = ctx.runs_root / run_id
    np.save(folder / "c_vectors.npy", vecs.astype(np.float16))
    pd.DataFrame({"post_id": ctx.prep.data.frame.post_id}).to_parquet(
        folder / "c_vectors_index.parquet", index=False
    )
    (folder / "c_definition_vectors.json").write_text(json.dumps(defs) + "\n")
    return {"run_id": run_id, "posts": n, "dim": int(vecs.shape[1])}


def cost(ctx: Context, gpu_posts: int = 4096, cpu_posts: int = 512) -> dict[str, Any]:
    import torch

    from app.ml.training.content_understanding.model_c import cost as C
    from app.ml.training.content_understanding.model_c.model import MultiTaskModel, load_encoder

    cfg, run_id = final_config(ctx)
    model = MultiTaskModel(
        load_encoder(ctx.encoder_dir, cfg, verify=ctx.prep.verify),
        cfg,
        ctx.prep.structured().shape[1] if cfg.wants_structured else 0,
    )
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

    cfg, run_id = final_config(ctx)
    return export(
        ctx.runs_root / run_id,
        ctx.encoder_dir,
        ctx.runs_root / "bundles" / run_id,
        verify=ctx.prep.verify,
        structured_stats=ctx.prep.structured_stats() if cfg.wants_structured else None,
    )


def _head_outputs(folder: Path, head: str, labels: list[str], post_ids=None):
    """A run's stored validation scores (and per-post thresholds for tags / formats) of one head,
    optionally reordered to `post_ids`."""
    pred = pd.read_parquet(folder / f"predictions_val_{head}.parquet")
    thr_path = folder / f"thresholds_{head}.json"
    thr = np.asarray(json.loads(thr_path.read_text()), dtype=float) if thr_path.exists() else None
    order = np.arange(len(pred))
    if post_ids is not None:
        order = pd.Series(np.arange(len(pred)), index=pred.post_id).loc[post_ids].to_numpy()
    scores = pred[labels].to_numpy(np.float64)[order]
    if thr is not None and thr.ndim == 2:
        thr = thr[order]
    return pred.post_id.to_numpy()[order], scores, thr


def keep_verdict(heads: dict[str, dict[str, Any]], structured_heads=STRUCTURED_HEADS) -> bool:
    """Phase 3 verdict shape (D111): keep if at least one structured head gains significantly
    (pooled 95% interval excludes 0) and no head of the model loses significantly."""

    def sig(d, sign):
        p = d["subsets"]["pooled"]
        return p["significant"] and sign * p["diff"] > 0

    gains = any(sig(heads[h], +1) for h in structured_heads)
    losses = any(sig(d, -1) for d in heads.values())
    return gains and not losses


def structured_check(ctx: Context, run_id: str, parent_id: str) -> dict[str, Any]:
    """Paired validation difference (trial − text-only parent) on every head: same posts, same
    thresholds as each run was scored with, creator bootstrap. Written to the trial's folder."""
    frame = ctx.prep.data.frame.set_index("post_id", drop=False)
    heads = {}
    for h in _config(ctx, run_id).heads:
        s = spec(h)
        labels = list(s.labels)
        ids, sa, ta = _head_outputs(ctx.runs_root / run_id, h, labels)
        _, sb, tb = _head_outputs(ctx.runs_root / parent_id, h, labels, ids)
        heads[h] = M.paired_difference(s, frame.loc[ids], sa, sb, ta, tb)
    out = {
        "run_id": run_id,
        "parent": parent_id,
        "rule": "D111",
        "structured_heads": list(STRUCTURED_HEADS),
        "keep": keep_verdict(heads),
        "heads": heads,
    }
    (ctx.runs_root / run_id / STRUCTURED_CHECK).write_text(
        json.dumps(out, indent=1, default=float) + "\n"
    )
    return out


def structured(ctx: Context) -> dict[str, Any]:
    """ONE trial after C1 and C2 are tuned: the best text-only configuration with A's structured
    features before the category and commercial-intent heads only (the encoder and the other
    heads stay text-only); inside that variant's budget (D109)."""
    cfg, parent_id = best(ctx, ("C1", "C2"), text_only=True)
    trial = replace(cfg, structured_heads=STRUCTURED_HEADS)
    idx = _index(ctx)
    used = idx[(idx.phase == "p4") & (idx.approach == "C") & (idx.variant == cfg.variant)]
    already = used.params.map(_uses_structured).any() if len(used) else False
    _budget_ok(ctx, cfg.variant, used.config_hash.nunique() + (0 if already else 1))
    out = _train(ctx, trial)
    return {**out, **structured_check(ctx, out["run_id"], parent_id)}
