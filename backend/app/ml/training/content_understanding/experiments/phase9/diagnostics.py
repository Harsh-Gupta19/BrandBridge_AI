"""Phase 9 post-test diagnostics (D174) — diagnostics only, record v1 stands, no re-selection.

    python -m app.ml.training.content_understanding.experiments.phase9.diagnostics \
        --runs-test <local copy of Drive runs_test> --batch-inputs .local/test_annotation_v11

    Colab (CPU High-RAM), the `unclear` step: diagnostics.colab_unclear(DRIVE_ROOT, WORK, TEST_DIR)

1. Category and commercial intent, A vs C1 (seed 13) on validation and on test, per slice:
   platform, platform x provenance, label source and test label batch (the 2,500 posts saved
   on 26 Nov = the T001-T005 input files, vs earlier AI labels vs imported labels). Same
   decisions as the test run: M4 rules for commercial, temperature (argmax unchanged).
2. Abstain of the chosen category system (A) on the 162 category-`unclear` test posts: A is
   refit exactly as in the test run on train + test, with only those posts added to the scored
   rows (train is unchanged: it has no `unclear`); the other test posts must reproduce the
   stored test scores.

Reads runs_test, never writes it. Output: runs_test_diagnostics/ (local: diagnostics_test.json;
Colab: diagnostics_unclear.json). Aggregates only in git; the batch post id list stays local and
on the private Drive (count and hash in the results).
"""

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.experiments.phase3 import DATASET, ROOT
from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL
from app.ml.training.content_understanding.experiments.phase5 import rules as R
from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

OUT = ROOT / "data/content_understanding/runs_test_diagnostics"
RUNS_P9 = ROOT / "data/content_understanding/runs_p9_copy"
DIMS = ("category", "commercial_intent")
N_BOOT = 2000
BATCH_FILES = [f"T00{i}_inputs.json" for i in range(1, 6)]
GATE = "unclear"
BATCH_ID_FILE = "label_batch_26nov_post_ids.txt"


def batch_ids(folder: Path) -> set[str]:
    """Post ids of the test posts saved on 26 Nov (the five T001-T005 batches, 500 each)."""
    if folder.is_file():  # the id list written by main() for Colab
        return {x for x in folder.read_text().split() if x}
    ids: set[str] = set()
    for f in BATCH_FILES:
        ids |= {r["post_id"] for r in json.loads((folder / f).read_text())}
    return ids


def add_slices(frame: pd.DataFrame, batch: set[str] | None) -> pd.DataFrame:
    """Slice columns: platform, platform x provenance, label source, (test) label batch."""
    f = frame.copy()
    prov = np.where(f.data_provenance == "SYNTHETIC", "synthetic", "public")
    f["sl_platform"] = f.platform.str.lower()
    f["sl_platform_provenance"] = f.sl_platform + " " + prov
    f["sl_label_source"] = f.label_source
    if batch is not None:
        new = f.post_id.isin(batch).to_numpy()
        f["sl_label_batch"] = np.where(
            new, "ai_26nov", np.where(f.label_source == "ai", "ai_earlier", "imported")
        )
    return f


SLICE_COLUMNS = ("sl_platform", "sl_platform_provenance", "sl_label_source", "sl_label_batch")


def compare(s, frame: pd.DataFrame, a: np.ndarray, c: np.ndarray, n_boot: int = N_BOOT) -> dict:
    """A, C1 and paired C1 - A (creator bootstrap) on the given posts."""
    va = M.evaluate(s, frame, a, None, n_boot=n_boot)["subsets"]["pooled"]
    vc = M.evaluate(s, frame, c, None, n_boot=n_boot)["subsets"]["pooled"]
    key = M.PRIMARY[s.name]
    d = M.paired_difference(s, frame, c, a, n_boot=n_boot)["subsets"]["pooled"]
    return {
        "posts": len(frame),
        "creators": int(frame.creator_pid.nunique()),
        "A": va[key]["value"],
        "A_ci95": va[key]["ci95"],
        "C1": vc[key]["value"],
        "C1_ci95": vc[key]["ci95"],
        "C1_minus_A": d["diff"],
        "C1_minus_A_ci95": d["ci95"],
        "significant": d["significant"],
    }


def by_slice(s, frame: pd.DataFrame, a, c, n_boot: int = N_BOOT, min_posts: int = 30) -> dict:
    out: dict[str, Any] = {"all": compare(s, frame, a, c, n_boot)}
    for col in SLICE_COLUMNS:
        if col not in frame:
            continue
        out[col] = {}
        for v in sorted(frame[col].unique()):
            m = (frame[col] == v).to_numpy()
            if m.sum() < min_posts or frame[m].creator_pid.nunique() < 2:
                out[col][v] = {"posts": int(m.sum()), "skipped": "too few posts or creators"}
                continue
            out[col][v] = compare(s, frame[m].reset_index(drop=True), a[m], c[m], n_boot)
    return out


def drops(val: dict, test: dict) -> dict:
    """Validation -> test change of A and C1 per slice (point values; different posts)."""
    out: dict[str, Any] = {}
    for col, v in test.items():
        if col == "all":
            out["all"] = {k: test["all"][k] - val["all"][k] for k in ("A", "C1")}
            continue
        if col not in val:
            continue
        out[col] = {
            k: {m: r[m] - val[col][k][m] for m in ("A", "C1")}
            for k, r in v.items()
            if "A" in r and k in val[col] and "A" in val[col][k]
        }
    return out


def unclear_abstain(conf: np.ndarray, tau: float, reference_conf: dict[str, np.ndarray]) -> dict:
    """How many `unclear` posts the chosen system abstains on (confidence < tau), vs others."""
    out = {
        "posts": len(conf),
        "abstain": int((conf < tau).sum()),
        "abstain_rate": float((conf < tau).mean()) if len(conf) else float("nan"),
        "tau": tau,
        "confidence_median": float(np.median(conf)) if len(conf) else float("nan"),
    }
    out["comparison_abstain_rate"] = {
        k: {"posts": len(v), "abstain_rate": float((v < tau).mean())}
        for k, v in reference_conf.items()
    }
    return out


# ---------- data ----------


def _scores(run_dir: Path, file: str, frame: pd.DataFrame, dim: str) -> np.ndarray:
    return TR._aligned(pd.read_parquet(run_dir / file), frame, dim)


def _decided(dim: str, frame: pd.DataFrame, rec: dict, sc: np.ndarray, name: str) -> np.ndarray:
    """The test run's decisions: M4 rules for commercial, then the system's temperature."""
    s = spec(dim)
    if dim == "commercial_intent":
        rs, names = TR._rule_names(frame, "commercial", rec["rules"]["commercial"]["kept"])
        sc, _ = R.override(sc, names, rs, list(s.labels))
    c = next(x for x in rec["systems"][dim] if x["name"] == name)
    return CAL.apply_temperature(sc, c["calibration"]["temperature"]["final"])


def _p9_run(prefix: str) -> Path:
    hits = sorted(RUNS_P9.glob(prefix + "*"))
    if len(hits) != 1:
        raise SystemExit(f"expected one refit run for {prefix}, found {len(hits)}")
    return hits[0]


def validation_frame() -> pd.DataFrame:
    from app.ml.training.content_understanding.experiments import data as D
    from app.ml.training.content_understanding.experiments.phase5.run import FEATURES

    data = D.load(DATASET, FEATURES, None)
    feats = pd.read_parquet(FEATURES / "features_trainval.parquet")
    f = data.frame[data.frame.split == "validation"]
    extra = ["post_id"] + [c for c in feats.columns if c not in f.columns]
    return f.merge(feats[extra], on="post_id", how="left", validate="one_to_one")


def test_frame(runs_test: Path) -> pd.DataFrame:
    from app.ml.training.content_understanding.dataset_io import load_dataset

    t = load_dataset(DATASET, ("test",), allow_test=True)
    feats = pd.read_parquet(runs_test / "features_test.parquet")
    extra = ["post_id"] + [c for c in feats.columns if c not in t.columns]
    t = t.merge(feats[extra], on="post_id", how="left", validate="one_to_one")
    return t.sort_values("post_id").reset_index(drop=True)


def slices_section(runs_test: Path, batch: set[str], rec: dict) -> dict:
    val = add_slices(validation_frame(), None)
    test = add_slices(test_frame(runs_test), batch)
    out: dict[str, Any] = {}
    for dim in DIMS:
        s = spec(dim)
        res: dict[str, Any] = {}
        for split, frame in (("validation", val), ("test", test)):
            f = frame[s.mask(frame)].reset_index(drop=True)
            if split == "validation":
                a = _scores(
                    _p9_run(f"20261127_p9_A_tfidf-lr_{dim}_s13"), "predictions_val.parquet", f, dim
                )
                c = _scores(_p9_run("20261127_p9_C_C1-bundle-cpu"), f"predictions_val_{dim}.parquet", f, dim)  # fmt: skip
            else:
                a = _scores(runs_test / "scores", f"A__{dim}.parquet", f, dim)
                c = _scores(runs_test / "scores", f"C1_s13__{dim}.parquet", f, dim)
            a, c = _decided(dim, f, rec, a, "A"), _decided(dim, f, rec, c, "C1")
            res[split] = by_slice(s, f, a, c)
        res["validation_to_test"] = drops(res["validation"], res["test"])
        out[dim] = res
    return out


def unclear_section(
    runs_test: Path, drive_root: Path, rec: dict, batch: set[str], staged: dict, test_dir: Path,
    work: Path,
) -> dict:  # fmt: skip
    """Refit A (category) as in the test run, scoring the 162 `unclear` test posts too.
    `work` holds copies of the test run's cached test features / vectors (runs_test is only
    read); `staged` and `test_dir` are the test run's own staging (TR.build_data)."""
    from app.ml.training.content_understanding.experiments import approaches as ap

    fin = json.loads(TR.FINALISTS.read_text())
    work.mkdir(parents=True, exist_ok=True)
    for name in ("features_test.parquet", "vectors_test_model_input.npy",
                 "vectors_test_language_input.npy"):  # fmt: skip
        dst = work / name
        if not dst.exists():
            dst.write_bytes((runs_test / name).read_bytes())
    data, _, _ = TR.build_data(drive_root, staged, test_dir, work)
    f = data.frame
    s = spec("category")
    is_test = (f.true_split == "test").to_numpy()
    unclear = is_test & (f.category == GATE).to_numpy() & (f.category_state == "labeled").to_numpy()
    if (unclear & ~is_test).any() or ((f.category == GATE) & ~is_test).any():
        raise SystemExit("`unclear` outside test: train would change")
    f.loc[unclear, "category"] = s.labels[0]  # placeholder label: only opens the scored rows
    rows = ap.rows(data, s, True)
    kind = ap.text_kind("category")
    X = ap.TfidfFeatures(data, kind).with_structured(data, "category")
    raw = ap.linear(s, data, X, fin["dimensions"]["category"]["A"]["params"], TR.SEED)["scores"]
    ids = f.post_id[rows.val].to_numpy()
    scored = pd.DataFrame(raw, columns=list(s.labels)).assign(post_id=ids).set_index("post_id")
    stored = pd.read_parquet(runs_test / "scores" / "A__category.parquet").set_index("post_id")
    diff = float(np.abs(scored.loc[stored.index, list(s.labels)].to_numpy()
                        - stored[list(s.labels)].to_numpy()).max())  # fmt: skip
    if diff > 1e-6:
        raise SystemExit(f"refit A does not reproduce the stored test scores (max diff {diff})")
    c = next(x for x in rec["systems"]["category"] if x["name"] == "A")
    T, tau = c["calibration"]["temperature"]["final"], c["calibration"]["tau"]["final"]

    def conf(post_ids) -> np.ndarray:
        sc = scored.loc[list(post_ids), list(s.labels)].to_numpy(np.float64)
        return CAL.apply_temperature(sc, T).max(1)

    un_ids = f.post_id[unclear]
    labelled = stored.index
    new_labelled = [p for p in labelled if p in batch]
    res = unclear_abstain(
        conf(un_ids),
        tau,
        {
            "all_labelled_test_posts": conf(labelled),
            "labelled_26nov_batch_posts": conf(new_labelled),
        },
    )
    plat = f.loc[unclear, "platform"].str.lower().to_numpy()
    cu = conf(un_ids)
    res["per_platform"] = {
        p: {"posts": int((plat == p).sum()), "abstain": int(((plat == p) & (cu < tau)).sum())}
        for p in ("instagram", "youtube")
    }
    res["reproduction_max_abs_diff"] = diff
    res["in_26nov_batch"] = int(pd.Series(un_ids).isin(batch).sum())
    return res


def colab_unclear(drive_root, work, test_dir) -> dict:
    """Colab (CPU High-RAM): the `unclear` abstain step only, staged as the test run was.
    Reads <Drive>/runs_test (never writes it) and the batch id list uploaded to
    <Drive>/runs_test_diagnostics/inputs/; writes diagnostics_unclear.json there."""
    import shutil

    from app.ml.training.content_understanding import colab
    from app.ml.training.content_understanding.experiments import phase3

    drive_root, work, test_dir = Path(drive_root), Path(work), Path(test_dir)
    rec = TR.locked_record()
    runs_test = drive_root / "runs_test"
    done = json.loads((runs_test / "TEST_RUN_DONE.json").read_text())
    if done["record_sha256"] != TR.RECORD_SHA256:
        raise SystemExit("the test run used another record")
    out = drive_root / "runs_test_diagnostics"
    batch = batch_ids(out / "inputs" / BATCH_ID_FILE)
    staged = colab.stage_inputs(drive_root, work)
    vec_src, vec_dst = drive_root / "vectors" / "frozen_e5_v1", work / "frozen_e5_v1"
    sums = colab.read_sums(vec_src / "SHA256SUMS")
    for name in sums:
        if not (vec_dst / name).exists():
            (vec_dst / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(vec_src / name, vec_dst / name)
    colab.verify(vec_dst, sums)
    staged["vectors"] = vec_dst
    phase3.configure(
        dataset=staged["dataset_v1"], features=staged["preprocess_v2"], vectors=vec_dst
    )
    if phase3.input_hashes() != rec["inputs"]:
        raise SystemExit("staged inputs differ from the record")
    res = unclear_section(runs_test, drive_root, rec, batch, staged, test_dir, work / "diag")
    result = {"record_sha256": TR.RECORD_SHA256, "label_batch_26nov": batch_record(batch),
              "category_unclear_abstain": res}  # fmt: skip
    (out / "diagnostics_unclear.json").write_text(
        json.dumps(result, indent=1, default=float) + "\n"
    )
    return result


def batch_record(batch: set[str]) -> dict:
    return {
        "posts": len(batch),
        "ids_sha256": hashlib.sha256("\n".join(sorted(batch)).encode()).hexdigest(),
    }


def main(argv=None) -> None:
    """Local: the slice diagnostics; writes the batch id list for the Colab `unclear` step."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs-test", type=Path, required=True)
    p.add_argument("--batch-inputs", type=Path, required=True)
    a = p.parse_args(argv)
    rec = TR.locked_record()
    done = json.loads((a.runs_test / "TEST_RUN_DONE.json").read_text())
    if done["record_sha256"] != TR.RECORD_SHA256:
        raise SystemExit("the test run used another record")
    batch = batch_ids(a.batch_inputs)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "inputs").mkdir(exist_ok=True)
    (OUT / "inputs" / BATCH_ID_FILE).write_text("\n".join(sorted(batch)) + "\n")
    out: dict[str, Any] = {
        "record_sha256": TR.RECORD_SHA256,
        "n_boot": N_BOOT,
        "label_batch_26nov": batch_record(batch) | {"source": "T001-T005 input files (local)"},
        "slices": slices_section(a.runs_test, batch, rec),
    }
    (OUT / "diagnostics_test.json").write_text(json.dumps(out, indent=1, default=float) + "\n")
    print(json.dumps({"written": str(OUT / "diagnostics_test.json")}), flush=True)


if __name__ == "__main__":
    main()
