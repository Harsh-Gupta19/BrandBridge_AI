"""Checks of bundles v1.1 (D201, D202): validation only, the test file is never read.

    python -m app.ml.training.content_understanding.bundles.check_v1_1 merged --encoder <pinned e5>
    python -m app.ml.training.content_understanding.bundles.check_v1_1 validation --encoder <pinned e5>
    python -m app.ml.training.content_understanding.bundles.check_v1_1 validation --no-peft --encoder …
    python -m app.ml.training.content_understanding.bundles.check_v1_1 trace --no-peft --encoder …

merged: the v1.1 C1 (LoRA update added at load time in plain PyTorch, D202) against the same
adapter merged by peft (`merge_and_unload`, in memory only; needs peft) on every validation post:
raw-score max |Δ| per head and agreement of every decided label (the v1.1 decisions on both).
--write-reference also saves the unmerged peft C1 subcategory scores (post id + scores only), the
S2 reference for posts without stored C1 subcategory scores.
validation: the full reproduction check (check.validation) on the v1.1 bundles; category against
S2 applied to the stored C1 subcategory scores.
trace: the Ghatkopar example caption (synthetic) through the v1.1 loader.
--no-peft: peft behaves as not installed for the whole process (sys.modules entry None: imports
fail, find_spec returns None); the report records that it was never loaded or importable.
Writes aggregates to data/content_understanding/bundles_v1_1/check_<mode>[_nopeft].json (local).
"""

import argparse
import json
import platform
import sys
import time
from pathlib import Path

import numpy as np

from app.ml.training.content_understanding.bundles.assemble import LOCAL

V1 = LOCAL / "bundles_v1"
V11 = LOCAL / "bundles_v1_1"
NAMES = ("output01", "commercial_intent", "language")
C1_REFERENCE = V11 / "c1_unmerged_validation_subcategory.parquet"


def block_peft() -> None:
    """Make peft behave as not installed: `import peft` fails and importlib's find_spec returns
    None (what transformers checks), exactly as when the package is absent."""
    if any(m == "peft" or m.startswith("peft.") for m in sys.modules):
        raise RuntimeError("peft was already imported")
    sys.modules["peft"] = None


def peft_loaded() -> bool:
    return any((m == "peft" or m.startswith("peft.")) and mod is not None
               for m, mod in sys.modules.items())


def load(encoder: Path, root: Path):
    from app.ml.training.content_understanding.bundles.predict import Pipeline

    return Pipeline.load(*(root / n for n in NAMES), encoder_dir=encoder)


def merged(encoder: Path, write_reference: bool = False) -> dict:
    import pandas as pd

    from app.ml.training.content_understanding.bundles.predict import C1Part
    from app.ml.training.content_understanding.dataset_io import load_dataset
    from app.ml.training.content_understanding.experiments.labels import spec
    from app.ml.training.content_understanding.experiments.phase3 import DATASET

    pipe = load(encoder, V11)  # load-time LoRA (plain PyTorch) + the v1.1 decisions
    if pipe.c1.lora.get("applied_by") != "plain PyTorch at load time":
        raise RuntimeError("expected the v1.1 C1 to be loaded without peft")
    ref = C1Part(V1 / "output01" / "c1", encoder, lora="peft")
    if write_reference:
        unmerged_sub = None  # filled below from the unmerged model, before the merge
    ref_unmerged = ref.model.encoder
    ds = load_dataset(DATASET, ("validation",)).sort_values("post_id").reset_index(drop=True)
    if set(ds.split) != {"validation"}:
        raise RuntimeError("validation only")
    feats = pipe.preprocess(ds[["post_id", "caption", "platform", "stored_hashtags"]])
    texts = feats.model_input_256.tolist()
    if write_reference:
        unmerged_sub = ref.proba(texts)["subcategory"]
    ref.model.encoder = ref_unmerged.merge_and_unload()  # peft's own merge, in memory only
    t = time.time()
    a = pipe.c1.proba(texts)
    t_loadtime = time.time() - t
    t = time.time()
    b = ref.proba(texts)
    t_merged = time.time() - t
    report = {"posts": len(ds), "lora": pipe.c1.lora,
              "seconds": {"load_time_lora": round(t_loadtime, 1), "peft_merged": round(t_merged, 1)},
              "heads": {}}
    for h in a:
        report["heads"][h] = {"raw_max_abs_diff": float(np.abs(a[h] - b[h]).max()),
                              "raw_argmax_agreement": float(np.mean(a[h].argmax(1) == b[h].argmax(1)))}
    raw_a, raw_b = a, b  # category decides from the subcategory (S2), so C1's heads suffice
    dec = {}
    for dim in ("category", "subcategory", "subject_tags", "editorial_format", "intent"):
        src = pipe.decision_input(dim)
        da = pipe.decide_one(dim, feats, raw_a[src])
        db = pipe.decide_one(dim, feats, raw_b[src])
        if spec(dim).multi:
            dec[dim] = {"label_sets_match": float((da["pred"] == db["pred"]).all(1).mean())}
        else:
            dec[dim] = {"label_match": float(np.mean(da["index"] == db["index"])),
                        "abstain_match": float(np.mean(da["abstain"] == db["abstain"])),
                        "confidence_max_abs_diff": float(np.abs(da["confidence"] - db["confidence"]).max())}
    report["decisions"] = dec
    if write_reference:
        labels = list(spec("subcategory").labels)
        pd.DataFrame(unmerged_sub, columns=labels).assign(post_id=ds.post_id.values).to_parquet(C1_REFERENCE)
        report["unmerged_reference_file"] = C1_REFERENCE.name
    return report


def trace(encoder: Path) -> dict:
    from app.ml.training.content_understanding.experiments.phase10 import example_trace as ET

    pipe = load(encoder, V11)
    out = pipe.predict(ET.CAPTION, platform=ET.PLATFORM)
    return {"caption": "phase10.example_trace.CAPTION (synthetic Ghatkopar caption)",
            "final": out["final"], "category_decide": out["decide"]["category"],
            "category_top3_raw": out["models"]["category"]["top3_raw"],
            "subcategory_top3_raw": out["models"]["subcategory"]["top3_raw"],
            "bundles": out["bundles"]}


def _importable(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["merged", "validation", "trace"])
    p.add_argument("--encoder", type=Path, required=True)
    p.add_argument("--no-peft", action="store_true")
    p.add_argument("--write-reference", action="store_true")
    a = p.parse_args(argv)
    if a.no_peft:
        if a.mode == "merged":
            p.error("merged needs peft (it loads the v1 adapter)")
        block_peft()
    if a.mode == "merged":
        res = merged(a.encoder, a.write_reference)
    elif a.mode == "validation":
        from app.ml.training.content_understanding.bundles import check

        res = check.validation(a.encoder, V11, c1_reference=C1_REFERENCE)
    else:
        res = trace(a.encoder)
    res["environment"] = {"python": platform.python_version(), "peft_blocked": a.no_peft,
                          "peft_loaded": peft_loaded(),
                          "peft_importable": _importable("peft")}
    name = f"check_{a.mode}{'_nopeft' if a.no_peft else ''}.json"
    (V11 / name).write_text(json.dumps(res, indent=1, default=float) + "\n")
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
