"""Production reference: Output01/02/03 unchanged on validation ("production today (possible overlap)").

    python -m app.ml.training.content_understanding.experiments.prod_reference \
        --output01-bundle ... --output01-encoder ... --output02-bundle ... --output02-python ... \
        --output03-bundle ... --output03-python ... [--device cpu]

A path wrapper only: the bundles, runtimes and their pins are used as they are (they verify their
own hashes). As in the worker, Output02 receives Output01's query vector of the same caption.
Production's final decisions are mapped onto our label order (ids are already v1.1-draft):
a gated / failed / unavailable output is "no prediction" (a miss). These models may have been
trained on posts now in validation, so their scores may be optimistic; never a selection candidate.
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np

from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, spec
from app.ml.training.content_understanding.experiments.phase3 import (
    DATASET,
    FEATURES,
    RUNS,
    input_hashes,
)
from app.ml.training.content_understanding.experiments.runs import Run

LABEL = "production today (possible overlap)"
BATCH = 64
EPS = 1e-9


def configure(args) -> None:
    """The path wrapper: point the runtimes' environment variables at the given bundles."""
    env = {
        "OUTPUT01_BUNDLE_DIR": args.output01_bundle,
        "OUTPUT01_ENCODER_DIR": args.output01_encoder,
        "OUTPUT02_BUNDLE_DIR": args.output02_bundle,
        "OUTPUT02_PYTHON": args.output02_python,
        "OUTPUT03_BUNDLE_DIR": args.output03_bundle,
        "OUTPUT03_PYTHON": args.output03_python,
    }
    for k, v in env.items():
        if not Path(v).exists():
            raise SystemExit(f"{k} does not exist: {v}")
        os.environ[k] = str(Path(v).resolve())


def predict_all(val, device: str) -> dict[str, list]:
    from app.core.output01_inputs import prepare_input
    from app.ml.inference.output01 import Output01Adapter
    from app.ml.inference.output02_03 import AuxiliaryRuntime
    from app.services.content_worker import CaptureEncoder

    adapter = Output01Adapter.load_ac(
        Path(os.environ["OUTPUT01_BUNDLE_DIR"]),
        Path(os.environ["OUTPUT01_ENCODER_DIR"]),
        device=device,
        batch_size=BATCH,
    )
    runtime = adapter._runtime
    runtime.encoder = CaptureEncoder(runtime.encoder, limit=10 * BATCH)
    out01, out02, out03 = [], [], []
    aux02, aux03 = AuxiliaryRuntime.from_env("02"), AuxiliaryRuntime.from_env("03")
    try:
        for start in range(0, len(val), BATCH):
            chunk = val.iloc[start : start + BATCH]
            base = [
                {
                    "content_item_id": r.post_id,
                    "caption": r.caption,
                    "stored_hashtags": list(r.stored_hashtags),
                }
                for r in chunk.itertuples(index=False)
            ]
            rows01 = runtime.predict_batch(
                [dict(b, platform=p.lower()) for b, p in zip(base, chunk.platform, strict=True)]
            )
            recs02 = []
            for i, (b, row) in enumerate(zip(base, rows01, strict=True)):
                rec = dict(b, input_index=i)
                if row.status == "completed":
                    h = prepare_input(b["caption"], {"hashtags": b["stored_hashtags"]})[
                        "model_text_hash"
                    ]
                    vec = runtime.encoder.vectors.get(h)
                    if vec is not None:
                        rec.update(embedding=[float(x) for x in vec], embedding_model_text_hash=h)
                recs02.append(rec)
            out01 += rows01
            out02 += aux02.predict_batch(recs02)
            out03 += aux03.predict_batch([dict(b, input_index=i) for i, b in enumerate(base)])
    finally:
        aux02.close()
        aux03.close()
    return {"01": out01, "02": out02, "03": out03}


def score_matrix(dim: str, preds: dict[str, list]) -> np.ndarray:
    s = spec(dim)
    idx = s.index
    rows01, rows02, rows03 = preds["01"], preds["02"], preds["03"]
    n = len(rows01)
    out = np.zeros((n, len(s.labels)))
    for i in range(n):
        r = rows01[i]
        if dim == "category":
            for lab in r.category_top3:
                if lab.id in idx:
                    out[i, idx[lab.id]] = max(lab.score, EPS)
        elif dim == "subcategory" and r.subcategory is not None and r.subcategory.id in idx:
            out[i, idx[r.subcategory.id]] = max(r.subcategory.score, EPS)
        elif dim in ("subject_tags", "editorial_format"):
            for lab in r.subject_tags if dim == "subject_tags" else r.editorial_format:
                if lab.id in idx:
                    out[i, idx[lab.id]] = max(lab.score, EPS)
        elif dim == "intent" and r.intent is not None and r.intent.id in idx:
            out[i, idx[r.intent.id]] = max(r.intent.score, EPS)
        elif dim == "commercial_intent":
            c = rows02[i]
            for k, v in (c.probabilities or {}).items():
                if k in idx:
                    out[i, idx[k]] = v
            if c.commercial_intent in idx:  # the final decision (rules first) wins the argmax
                out[i, idx[c.commercial_intent]] += 1.0
        elif dim == "language":
            g = rows03[i]
            if g.language_group in idx:
                out[i, idx[g.language_group]] = max(g.score or 0.0, EPS)
    return out


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    for k in (
        "output01-bundle",
        "output01-encoder",
        "output02-bundle",
        "output02-python",
        "output03-bundle",
        "output03-python",
    ):
        p.add_argument(f"--{k}", required=True)
    p.add_argument("--device", default="cpu")
    a = p.parse_args(argv)
    configure(a)
    data = D.load(DATASET, FEATURES, None)
    val_all = data.frame[data.validation].reset_index(drop=True)
    preds = predict_all(val_all, a.device)
    inputs = input_hashes()
    summary = {}
    for dim in DIMENSIONS:
        s = spec(dim)
        sel = s.mask(val_all)
        run = Run.start(
            RUNS,
            phase="p3",
            approach="REF",
            variant="production_today",
            dimension=dim,
            seed=13,
            config={
                "label": LABEL,
                "models": "Output01 AC + Output02 lr_full + Output03 C1 (bundles unchanged)",
            },
            inputs=inputs,
        )
        try:
            scores = score_matrix(dim, preds)[sel]
            frame = val_all[sel]
            metrics = M.evaluate(s, frame, scores, EPS if s.multi else None)
            metrics["label"] = LABEL
            run.finish(
                metrics,
                frame.post_id,
                scores,
                s.labels,
                thresholds={"production_decision": "listed labels"},
            )
            summary[dim] = round(metrics["subsets"]["pooled"][metrics["primary"]]["value"], 4)
        except Exception as exc:
            run.fail(exc)
            raise
    status = {k: sum(getattr(r, "status", "") == "completed" for r in v) for k, v in preds.items()}
    print(
        json.dumps({"label": LABEL, "completed_rows": status, "primary_pooled": summary}, indent=1)
    )


if __name__ == "__main__":
    main()
