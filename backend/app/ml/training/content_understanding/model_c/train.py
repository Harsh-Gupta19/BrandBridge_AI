"""Train one model-C configuration with checkpoint / resume, early stopping on the creator holdout.

    run_id, summary = train_one(cfg, data, encoder_dir, runs_root, cache_dir, device="cuda")

- Train rows: train minus the 10% creator holdout (D68); `train_fraction` subsamples posts
  deterministically (learning curve). Holdout: early stopping on the mean primary metric across
  heads (tags / format thresholds tuned on the holdout itself, for stopping only).
- Every epoch writes last.pt (trainable weights, optimizer, scheduler, scaler, RNG states,
  history) atomically; best.pt holds the best epoch's trainable weights. A run whose folder has
  last.pt and is not done resumes from the next epoch.
- Validation: best epoch, thresholds by 2-fold creator cross-fitting, Phase 3 metrics (1,000
  creator resamples), predictions per head.
"""

import hashlib
import json
import os
import random
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch

from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments import thresholds as T
from app.ml.training.content_understanding.experiments.data import Data, structured
from app.ml.training.content_understanding.experiments.labels import PRIMARY, spec
from app.ml.training.content_understanding.experiments.runs import Run
from app.ml.training.content_understanding.model_c import dataset as ds
from app.ml.training.content_understanding.model_c.config import TrainConfig
from app.ml.training.content_understanding.model_c.model import (
    MultiTaskModel,
    head_scores,
    load_encoder,
    total_loss,
)


def _sha_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _subsample(post_ids, fraction: float, seed: int) -> np.ndarray:
    if fraction >= 1:
        return np.ones(len(post_ids), bool)
    return np.array(
        [
            int(hashlib.sha256(f"lc:{seed}:{p}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
            < fraction
            for p in post_ids
        ]
    )


class Prepared:
    """Everything a trial needs that does not depend on the config's hyper-parameters."""

    def __init__(
        self,
        data: Data,
        encoder_dir: Path,
        features_dir: Path,
        cache_dir: Path,
        max_length: int = 256,
        *,
        verify: bool = True,
    ):
        from transformers import AutoTokenizer

        self.data, self.encoder_dir, self.verify = data, Path(encoder_dir), verify
        self.tokenizer = AutoTokenizer.from_pretrained(str(encoder_dir), local_files_only=True)
        self.targets = ds.targets(data)
        self.render = ds.render_frame(features_dir, data.frame.post_id)
        self.tokenizer_sha = _sha_file(Path(encoder_dir) / "tokenizer.json")
        key = (
            _sha_file(Path(features_dir) / "features_trainval.parquet")[:16]
            + ":"
            + self.tokenizer_sha[:16]
        )
        cache = Path(cache_dir) / "token_cache_model_input_256.npz"
        self.tokens = ds.TokenCache.load(cache, key)
        if self.tokens is None:
            self.tokens = ds.TokenCache.build(
                self.tokenizer, self.render.model_input_256.tolist(), max_length
            )
            cache.parent.mkdir(parents=True, exist_ok=True)
            self.tokens.save(cache, key)
        self.lengths = self.tokens.lengths()
        self.renderer = None
        self.structured_cache: dict[str, np.ndarray] = {}
        self.cache_dir = Path(cache_dir)
        self.hidden_labels: tuple[str, ...] = ()
        self.active_input = "default"
        self._default = (self.render, self.tokens, self.lengths)

    def hide_labels(self, hidden: bool) -> None:
        """Phase 8 (D157): training targets without the three held-out labels, or back to all."""
        from app.ml.training.content_understanding.experiments.phase8 import hidden as HD

        if hidden:
            self.targets = ds.targets(HD.with_frame(self.data, HD.hide(self.data.frame)))
            self.hidden_labels = tuple(HD.HIDDEN.values())
        else:
            self.targets = ds.targets(self.data)
            self.hidden_labels = ()

    def use_input(self, variant: str, frame_path: Path | None = None) -> None:
        """Switch every post's input (train AND validation) to a Phase 6 variant (D140): the
        variant's render frame (body, tags, links, text) and its own token cache; hashtag dropout
        re-renders from the variant's body / tags. "default" restores the original inputs."""
        if variant == "default":
            self.render, self.tokens, self.lengths = self._default
            self.active_input = "default"
            return
        frame = pd.read_parquet(frame_path).set_index("post_id").loc[self.data.frame.post_id]
        frame = frame.reset_index()
        max_length = 512 if variant == "len512" else 256
        key = _sha_file(Path(frame_path))[:16] + ":" + self.tokenizer_sha[:16]
        cache = self.cache_dir / f"token_cache_{variant}.npz"
        tokens = ds.TokenCache.load(cache, key)
        if tokens is None:
            tokens = ds.TokenCache.build(self.tokenizer, frame.model_input_256.tolist(), max_length)
            cache.parent.mkdir(parents=True, exist_ok=True)
            tokens.save(cache, key)
        self.render, self.tokens, self.lengths = frame, tokens, tokens.lengths()
        self.active_input = variant

    def structured(self) -> np.ndarray:
        """A's structured features (as B+), standardised with train mean / SD."""
        if "s" not in self.structured_cache:
            S = structured(self.data, "category")
            mu, sd = self.structured_stats()
            self.structured_cache["s"] = ((S - mu) / sd).astype(np.float32)
        return self.structured_cache["s"]

    def structured_stats(self) -> tuple[np.ndarray, np.ndarray]:
        S = structured(self.data, "category")
        tr = self.data.split("train")
        return S[tr].mean(0), S[tr].std(0) + 1e-6

    def input_ids(self, idx: np.ndarray, cfg: TrainConfig, epoch: int | None) -> list[np.ndarray]:
        """Cached tokens; in training, re-rendered with dropped tags where hashtag dropout fires."""
        out = []
        for i in idx:
            tags = list(self.render.tags_section.iat[i])
            if epoch is not None and cfg.hashtag_dropout > 0 and tags:
                kept = ds.dropped_tags(
                    tags, cfg.seed, epoch, self.render.post_id.iat[i], cfg.hashtag_dropout
                )
                if len(kept) < len(tags):
                    if self.renderer is None:
                        self.renderer = ds.Renderer(self.encoder_dir)
                    text = self.renderer.text(
                        self.render.body_clean.iat[i],
                        kept,
                        list(self.render.links_section.iat[i]),
                        cfg.max_length,
                    )
                    out.append(
                        np.asarray(
                            self.tokenizer(text, truncation=True, max_length=cfg.max_length)[
                                "input_ids"
                            ],
                            dtype=np.int64,
                        )
                    )
                    continue
            out.append(self.tokens[i].astype(np.int64))
        return out


def _batch(prep: Prepared, idx, cfg, epoch, device) -> dict[str, torch.Tensor]:
    ids, mask = ds.pad(prep.input_ids(idx, cfg, epoch), prep.tokenizer.pad_token_id)
    t = prep.targets
    b = {
        "input_ids": torch.from_numpy(ids).to(device),
        "attention_mask": torch.from_numpy(mask).to(device),
        "weights": torch.from_numpy(t.weights[idx]).to(device),
        "category_gold": torch.from_numpy(t.category_gold[idx]).to(device),
    }
    for h, y in t.single.items():
        b[h] = torch.from_numpy(y[idx]).to(device)
    for h, Y in t.multi.items():
        b[h] = torch.from_numpy(Y[idx]).to(device)
        b[f"{h}_mask"] = torch.from_numpy(t.multi_mask[h][idx]).to(device)
    if cfg.wants_structured:
        b["structured"] = torch.from_numpy(prep.structured()[idx]).to(device)
    return b


@torch.no_grad()
def predict(
    model, prep: Prepared, idx: np.ndarray, cfg: TrainConfig, device, batch_size: int = 256
) -> dict[str, np.ndarray]:
    model.eval()
    order = idx[np.argsort(prep.lengths[idx], kind="stable")]
    parts: dict[str, list] = {h: [] for h in cfg.heads}
    for start in range(0, len(order), batch_size):
        b = _batch(prep, order[start : start + batch_size], cfg, None, device)
        with torch.autocast(
            device_type="cuda" if str(device).startswith("cuda") else "cpu",
            dtype=torch.float16,
            enabled=cfg.fp16 and str(device).startswith("cuda"),
        ):
            logits = model(b["input_ids"], b["attention_mask"], b.get("structured"))
        for h, v in head_scores(logits).items():
            parts[h].append(v)
    back = np.empty(len(order), dtype=np.int64)
    back[np.argsort(prep.lengths[idx], kind="stable")] = np.arange(len(order))
    return {h: np.concatenate(v)[back] for h, v in parts.items()}


def head_metric(
    prep: Prepared, idx: np.ndarray, scores: dict[str, np.ndarray], *, crossfit: bool, n_boot: int
) -> dict[str, Any]:
    """Phase 3 metrics per head on rows `idx` (masked per head)."""
    out = {}
    for h, sc in scores.items():
        s = spec(h)
        sel = s.mask(prep.data.frame.iloc[idx])
        frame = prep.data.frame.iloc[idx][sel]
        hs = sc[sel]
        thr = None
        if s.multi:
            gold, w, cr = (
                s.gold(frame),
                frame.sample_weight.to_numpy(float),
                frame.creator_pid.to_numpy(),
            )
            thr = T.cross_fit(gold, hs, w, cr)[0] if crossfit else T.fit(gold, hs, w)
        out[h] = M.evaluate(s, frame, hs, thr, n_boot=n_boot)
        out[h]["_scores"], out[h]["_post_ids"], out[h]["_thr"] = hs, frame.post_id.to_numpy(), thr
    return out


def _rng_state():
    return {
        "python": random.getstate(),
        "numpy": np.random.get_state(),
        "torch": torch.get_rng_state(),
        "cuda": torch.cuda.get_rng_state_all() if torch.cuda.is_available() else None,
    }


def _set_rng(state):
    """Restore the RNG states. A checkpoint loaded with map_location="cuda" moves the saved
    ByteTensors to the GPU, but torch only accepts CPU ByteTensors here."""
    random.setstate(state["python"])
    np.random.set_state(state["numpy"])
    torch.set_rng_state(state["torch"].cpu())
    if state.get("cuda") is not None and torch.cuda.is_available():
        torch.cuda.set_rng_state_all([s.cpu() for s in state["cuda"]])


def _atomic_save(obj, path: Path) -> None:
    tmp = path.with_suffix(".tmp")
    torch.save(obj, tmp)
    os.replace(tmp, path)


def trainable_state(model) -> dict[str, torch.Tensor]:
    return {n: p.detach().cpu().clone() for n, p in model.named_parameters() if p.requires_grad}


def train_one(
    cfg: TrainConfig,
    prep: Prepared,
    runs_root: Path,
    *,
    device: str = "cuda",
    inputs: dict | None = None,
    approach: str = "C",
    dimension: str = "multitask",
    n_boot: int = 1000,
) -> tuple[str, dict[str, Any]]:
    if tuple(cfg.hidden_labels) != tuple(getattr(prep, "hidden_labels", ())):
        raise ValueError(
            f"config hides {cfg.hidden_labels!r} but the prepared targets hide {prep.hidden_labels!r}"
        )
    if cfg.input_variant != getattr(prep, "active_input", "default"):
        raise ValueError(
            f"config input {cfg.input_variant!r} but prepared input {prep.active_input!r}"
        )
    torch.manual_seed(cfg.seed)
    np.random.seed(cfg.seed)
    random.seed(cfg.seed)
    run = Run.resume_or_start(
        runs_root,
        phase="p4",
        approach=approach,
        variant=cfg.variant,
        dimension=dimension,
        seed=cfg.seed,
        config=cfg.to_dict(),
        inputs=inputs or {},
    )
    if run.is_done():
        return run.run_id, json.loads((run.folder / "metrics.json").read_text())
    try:
        data, t = prep.data, prep.targets
        train_idx = np.flatnonzero(
            data.train & _subsample(data.frame.post_id, cfg.train_fraction, cfg.seed)
        )
        hold_idx, val_idx = np.flatnonzero(data.holdout), np.flatnonzero(data.validation)
        model = MultiTaskModel(
            load_encoder(prep.encoder_dir, cfg, verify=prep.verify),
            cfg,
            prep.structured().shape[1] if cfg.wants_structured else 0,
        ).to(device)
        enc_p, head_p = model.trainable()
        lr_enc = cfg.lr_lora if cfg.variant == "C1" else cfg.lr_encoder
        opt = torch.optim.AdamW(
            [{"params": enc_p, "lr": lr_enc}, {"params": head_p, "lr": cfg.lr_heads}],
            weight_decay=cfg.weight_decay,
        )
        steps_per_epoch = len(ds.batches(train_idx, prep.lengths, cfg.batch_size, cfg.seed, 0))
        total, warm = (
            steps_per_epoch * cfg.max_epochs,
            max(1, int(cfg.warmup_share * steps_per_epoch * cfg.max_epochs)),
        )
        sched = torch.optim.lr_scheduler.LambdaLR(
            opt, lambda s: min((s + 1) / warm, max(0.0, (total - s) / max(1, total - warm)))
        )
        use_amp = cfg.fp16 and device.startswith("cuda")
        scaler = torch.amp.GradScaler("cuda", enabled=use_amp)
        class_w = {
            h: torch.from_numpy(
                ds.class_weights(
                    t.single[h][train_idx],
                    t.weights[train_idx],
                    len(spec(h).labels),
                    cfg.class_weight,
                )
            ).to(device)
            for h in t.single
            if h in cfg.heads
        }
        state = {"epoch": -1, "best": -1.0, "best_epoch": -1, "bad": 0, "history": []}
        last = run.folder / "last.pt"
        if last.exists():
            ck = torch.load(last, map_location=device, weights_only=False)
            model.load_state_dict(ck["trainable"], strict=False)
            opt.load_state_dict(ck["optimizer"])
            sched.load_state_dict(ck["scheduler"])
            scaler.load_state_dict(ck["scaler"])
            _set_rng(ck["rng"])
            state = ck["state"]
            run.note_resume(state["epoch"] + 1)
        for epoch in range(state["epoch"] + 1, cfg.max_epochs):
            if state["bad"] >= cfg.patience:
                break
            model.train()
            t0, sums, n = time.time(), {h: 0.0 for h in cfg.heads}, 0
            for idx in ds.batches(train_idx, prep.lengths, cfg.batch_size, cfg.seed, epoch):
                b = _batch(prep, idx, cfg, epoch, device)
                opt.zero_grad(set_to_none=True)
                with torch.autocast(
                    device_type="cuda" if use_amp else "cpu", dtype=torch.float16, enabled=use_amp
                ):
                    logits = model(b["input_ids"], b["attention_mask"], b.get("structured"))
                loss, parts = total_loss(model, logits, b, class_w, cfg)
                scaler.scale(loss).backward()
                scaler.unscale_(opt)
                torch.nn.utils.clip_grad_norm_(
                    [p for g in opt.param_groups for p in g["params"]], cfg.grad_clip
                )
                scaler.step(opt)
                scaler.update()
                sched.step()
                for h, v in parts.items():
                    sums[h] += v
                n += 1
            hold = head_metric(
                prep,
                hold_idx,
                predict(model, prep, hold_idx, cfg, device),
                crossfit=False,
                n_boot=1,
            )
            per_head = {h: hold[h]["subsets"]["pooled"][PRIMARY[h]]["value"] for h in cfg.heads}
            mean = float(np.mean(list(per_head.values())))
            state["history"].append(
                {
                    "epoch": epoch,
                    "train_loss": {h: sums[h] / max(n, 1) for h in cfg.heads},
                    "holdout_primary": per_head,
                    "holdout_mean": mean,
                    "seconds": round(time.time() - t0, 1),
                    "lr": [g["lr"] for g in opt.param_groups],
                }
            )
            if mean > state["best"] + 1e-4:
                state.update(best=mean, best_epoch=epoch, bad=0)
                _atomic_save(trainable_state(model), run.folder / "best.pt")
            else:
                state["bad"] += 1
            state["epoch"] = epoch
            _atomic_save(
                {
                    "trainable": trainable_state(model),
                    "optimizer": opt.state_dict(),
                    "scheduler": sched.state_dict(),
                    "scaler": scaler.state_dict(),
                    "rng": _rng_state(),
                    "state": state,
                },
                last,
            )
            (run.folder / "curves.json").write_text(json.dumps(state["history"], indent=1) + "\n")
        model.load_state_dict(torch.load(run.folder / "best.pt", map_location=device), strict=False)
        val = head_metric(
            prep, val_idx, predict(model, prep, val_idx, cfg, device), crossfit=True, n_boot=n_boot
        )
        summary = {
            "best_epoch": state["best_epoch"],
            "holdout_mean": state["best"],
            "epochs_run": state["epoch"] + 1,
            "trainable_params": int(sum(p.numel() for p in model.parameters() if p.requires_grad)),
            "train_posts": int(len(train_idx)),
        }
        run.finish_multi(val, summary)
        if last.exists():
            last.unlink()  # best.pt stays; optimizer state is no longer needed
        return run.run_id, json.loads((run.folder / "metrics.json").read_text())
    except Exception as exc:
        run.fail(exc)
        raise
