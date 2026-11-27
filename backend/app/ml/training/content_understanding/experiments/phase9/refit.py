"""Phase 9 one-platform refit (D124, D166) — run on Colab CPU High-RAM via 05_phase9_refit.ipynb.

Every finalist in config/phase9_finalists_v1.json is refitted (A, B, B+, the Phase 5 char n-gram
language model) or re-scored (C1 from its exported bundle, fp32 on CPU) on ONE runtime, with the
platform, thread counts, solver settings and package versions recorded in runs_p9/platform.json.
Runs go to <Drive>/runs_p9 as phase "p9"; a finished run is skipped (resume-safe).
Validation only — the test file is never staged or read here. runs_p4 is only read (the bundle).

Throughput (budget D169: >= 11 posts/s, 6 threads; D166's 25 posts/s kept as a sensitivity
check): the whole pipeline per family on 512 validation posts — preprocess_v2 from the raw caption, then A: TF-IDF transform + linear layers;
B: frozen e5 encode + heads; C1: tokenise + encoder + heads. Every family also needs the shared
language char n-gram model, timed separately and included in the per-family total.
"""

import gzip
import hashlib
import json
import os
import platform
import shutil
import time
from pathlib import Path
from typing import Any

import numpy as np
import scipy.sparse as sp

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments import phase3
from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, spec
from app.ml.training.content_understanding.experiments.runs import Run

SEED = 13
THROUGHPUT_POSTS = 512
THROUGHPUT_THREADS = 6
SOLVER = {
    "logistic_regression": "scikit-learn LogisticRegression as in Phase 3 (ap.linear)",
    "max_iter": {"A": "Phase 3 default", "probe": 1000, "char_lr": "Phase 5 default"},
    "mlp_seeds": [13, 14, 15],
    "seed": SEED,
    "blas_threads_per_fit": 1,
}
PACKAGES = ("scikit-learn", "scipy", "numpy", "pandas", "torch", "transformers", "peft",
            "sentence-transformers", "safetensors", "joblib", "threadpoolctl")  # fmt: skip
THREAD_ENV = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")


def set_threads(n: int) -> None:
    for v in THREAD_ENV:
        os.environ[v] = str(n)
    try:
        import torch

        torch.set_num_threads(n)
    except ImportError:
        pass


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor()


def _commit() -> str | None:
    for parent in Path(__file__).resolve().parents:
        if (parent / ".commit").exists():
            return (parent / ".commit").read_text().strip()
    return None


def platform_record() -> dict[str, Any]:
    from importlib.metadata import PackageNotFoundError, version

    from app.ml.training.content_understanding import colab

    pkgs: dict[str, str | None] = {}
    for name in PACKAGES:
        try:
            pkgs[name] = version(name)
        except PackageNotFoundError:
            pkgs[name] = None
    try:
        ram = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1)
    except (ValueError, OSError, AttributeError):
        ram = None
    return {
        **colab.environment(),
        "cpu_model": _cpu_model(),
        "cpu_count": os.cpu_count(),
        "ram_gb": ram,
        "thread_env": {v: os.environ.get(v) for v in THREAD_ENV},
        "solver": SOLVER,
        "packages": pkgs,
        "repo_commit": _commit(),
    }


def _record(runs: Path, approach: str, variant: str, dim: str, cfg: dict, data, fit) -> str:
    """One refitted system as a p9 run (Phase 3 thresholds and metrics); finished runs are kept."""
    run = Run.resume_or_start(runs, phase="p9", approach=approach, variant=variant, dimension=dim,
                              seed=SEED, config={**cfg, "refit": "one-platform (D124)"},
                              inputs=phase3.input_hashes())  # fmt: skip
    if run.is_done():
        return run.run_id
    t0 = time.time()
    try:
        _, primary = phase3._finish(run, approach, spec(dim), data, fit(), t0)
    except Exception as exc:
        run.fail(exc)
        raise
    print(json.dumps({"refit": approach, "variant": variant, "dim": dim, "run_id": run.run_id,
                      "primary": round(primary, 4), "seconds": round(time.time() - t0, 1)}), flush=True)  # fmt: skip
    return run.run_id


def refit_A(data, fin: dict, runs: Path, n_jobs: int, cache: dict) -> dict[str, str]:
    set_threads(1)
    out = {}
    for dim in DIMENSIONS:
        f, s = fin["dimensions"][dim]["A"], spec(dim)

        def fit(dim=dim, f=f, s=s):
            kind = ap.text_kind(dim)
            if kind not in cache:
                cache[kind] = ap.TfidfFeatures(data, kind)
            X = cache[kind].with_structured(data, dim)
            return ap.linear(s, data, X, f["params"], SEED, n_jobs=n_jobs if s.multi else 1)

        out[dim] = _record(runs, "A", f["variant"], dim, f["params"], data, fit)
    return out


def refit_B(data, fin: dict, runs: Path) -> dict[str, dict[str, str]]:
    from app.ml.training.content_understanding.experiments.phase6.run import fit_head

    set_threads(1)
    out: dict[str, dict[str, str]] = {}
    for dim in DIMENSIONS:
        for fam in ("B", "B+"):
            f = fin["dimensions"][dim][fam]

            def fit(dim=dim, f=f, fam=fam):
                X = ap.dense_inputs(data, dim, plus=fam == "B+")
                return {"scores": fit_head(data, dim, f["variant"], f["params"], X)}

            seeds = SOLVER["mlp_seeds"] if f["variant"] == "mlp" else [SEED]
            cfg = {**f["params"], "seeds": seeds}
            out.setdefault(dim, {})[fam] = _record(runs, fam, f["variant"], dim, cfg, data, fit)
    return out


def refit_language(data, fin: dict, runs: Path) -> str:
    from app.ml.training.content_understanding.experiments.phase5 import language as LANG

    f = fin["language_model"]

    def fit():
        ratio, lexicon = LANG.lexicon_ratio(data)
        if hashlib.sha256(LANG.lexicon_bytes(lexicon)).hexdigest() != fin["romanised_hindi_sha256"]:
            raise RuntimeError(
                "the rebuilt romanised-Hindi word list differs from the committed hash"
            )
        X = LANG.char_features(data, LANG.extras(data, ratio))
        fit_params = {k: f["params"][k] for k in ("C", "class_weight")}  # the rest is record only
        return ap.linear(spec("language"), data, X, fit_params, SEED)

    set_threads(1)
    return _record(runs, "L", "char_lr", "language", f["params"], data, fit)


def score_c1(
    data, fin: dict, runs: Path, encoder: Path, features: Path, bundle: Path, cache_dir: Path
) -> str:
    """C1 from its exported bundle on CPU, fp32 (predict() never autocasts on CPU)."""
    from app.ml.training.content_understanding.model_c.export import load_bundle
    from app.ml.training.content_understanding.model_c.train import Prepared, head_metric, predict

    set_threads(os.cpu_count() or 1)
    model, cfg = load_bundle(bundle, encoder)
    run = Run.resume_or_start(runs, phase="p9", approach="C", variant="C1-bundle-cpu", dimension="multitask",
                              seed=SEED, config={**cfg.to_dict(), "scored_from": fin["c1"]["bundle"],
                                                 "device": "cpu", "precision": "fp32"},
                              inputs=phase3.input_hashes())  # fmt: skip
    if run.is_done():
        return run.run_id
    try:
        t0 = time.time()
        prep = Prepared(data, encoder, features, cache_dir)
        val_idx = np.flatnonzero(data.validation)
        scores = predict(model, prep, val_idx, cfg, "cpu", batch_size=64)
        per_head = head_metric(prep, val_idx, scores, crossfit=True, n_boot=1000)
        run.finish_multi(per_head, {"seconds": round(time.time() - t0, 1), "device": "cpu",
                                    "precision": "fp32", "threads": os.cpu_count()})  # fmt: skip
    except Exception as exc:
        run.fail(exc)
        raise
    print(json.dumps({"scored": "C1 bundle (CPU fp32)", "run_id": run.run_id}), flush=True)
    return run.run_id


def _timed(fn) -> float:
    t = time.perf_counter()
    fn()
    return time.perf_counter() - t


def throughput(data, encoder: Path, features: Path, bundle: Path, cache: dict) -> dict[str, Any]:
    """Posts per second for each family's whole pipeline at THROUGHPUT_THREADS threads."""
    import torch
    from sklearn.feature_extraction.text import TfidfVectorizer
    from transformers import AutoTokenizer

    from app.ml.training.content_understanding import embed
    from app.ml.training.content_understanding.model_c.export import load_bundle
    from app.ml.training.content_understanding.preprocess import load_assets, preprocess_post
    from app.ml.training.content_understanding.preprocess.tokenizer import PinnedTokenizer

    f = data.frame
    for kind in ("model_input", "language_input"):  # fitted outside the timed part
        cache[kind] = cache.get(kind) or ap.TfidfFeatures(data, kind)
    tr = data.split("train")
    lang_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(1, 4), min_df=3, sublinear_tf=True,
                               max_features=300_000, dtype=np.float32)  # fmt: skip
    lang_vec.fit(f.language_input.fillna("").to_numpy()[tr])
    W_lang = np.zeros((len(lang_vec.vocabulary_), len(spec("language").labels)), dtype=np.float32)

    set_threads(THROUGHPUT_THREADS)
    rows = f[data.validation].sort_values("post_id").head(THROUGHPUT_POSTS)
    posts = [
        {"caption": r.caption, "stored_hashtags": list(r.stored_hashtags)}
        for r in rows.itertuples(index=False)
    ]
    art = Path(features) / "artifacts"
    with gzip.open(art / "unigram_counts_v1.json.gz", "rt") as fh:
        counts = json.load(fh)
    lang_tags = [t["tag"] for t in json.loads((art / "language_hashtags_v1.json").read_text())]
    assets = load_assets(PinnedTokenizer(encoder), counts, language_tags=lang_tags)
    feats: list[dict] = []

    def prep():
        feats[:] = [preprocess_post(p, assets) for p in posts]

    n = len(posts)
    t_pre = _timed(prep)
    t_lang = _timed(lambda: lang_vec.transform([x["language_input"] for x in feats]) @ W_lang)

    def run_A():
        for kind, col in (("model_input", "model_input_256"), ("language_input", "language_input")):
            tf = cache[kind]
            texts = [x[col] for x in feats]
            X = sp.hstack([tf.word.transform(texts), tf.char.transform(texts)], format="csr")
            for dim in DIMENSIONS:
                if ap.text_kind(dim) == kind:
                    X @ np.zeros((X.shape[1], len(spec(dim).labels)), dtype=np.float32)

    t_A = _timed(run_A)

    st, _ = embed.load_model(encoder, "cpu")  # (model, pinned revision)
    t_B = _timed(lambda: embed.encode(st, [x["model_input_256"] for x in feats], 64))

    c1, _ = load_bundle(bundle, encoder)
    hf = AutoTokenizer.from_pretrained(str(encoder), local_files_only=True)

    def run_C1():
        """Tokenise once, then length-sorted batches of 64 padded per batch, as predict() does
        (and as sentence-transformers does for B); D168."""
        ids = hf([x["model_input_256"] for x in feats], truncation=True, max_length=256)[
            "input_ids"
        ]
        order = sorted(range(n), key=lambda i: len(ids[i]))
        with torch.no_grad():
            for i in range(0, n, 64):
                batch = hf.pad(
                    {"input_ids": [ids[j] for j in order[i : i + 64]]}, return_tensors="pt"
                )
                c1(batch["input_ids"], batch["attention_mask"])

    t_C = _timed(run_C1)
    out: dict[str, Any] = {"posts": n, "threads": THROUGHPUT_THREADS, "budgets_posts_per_s": {"original_D166": 25, "revised_D169": 11},
                           "c1_batching": "length-sorted (D168)",
                           "cpu_model": _cpu_model(), "cpu_count": os.cpu_count(),
                           "seconds": {"preprocess": t_pre, "language_char_lr": t_lang, "A_features_heads": t_A,
                                       "B_encode": t_B, "C1_forward": t_C}}  # fmt: skip
    for fam, t in (("A", t_A), ("B", t_B), ("B+", t_B), ("C1", t_C)):
        out[f"{fam}_posts_per_s"] = round(n / (t_pre + t_lang + t), 1)
    out["note"] = ("B+ timed as B (its structured features are a few numbers per post); heads timed as one "
                   "matrix product per dimension; preprocessing and the language model shared by all families.")  # fmt: skip
    return out


STEPS = ("A", "B", "language", "C1", "throughput")


def run(drive_root: Path, work: Path, n_jobs: int = 8, steps=STEPS) -> dict:
    from app.ml.training.content_understanding import colab
    from app.ml.training.content_understanding.experiments.phase9.finalists import CONFIG

    drive_root, work = Path(drive_root), Path(work)
    fin = json.loads(CONFIG.read_text())
    staged = colab.stage_inputs(drive_root, work)
    vec_src, vec_dst = drive_root / "vectors" / "frozen_e5_v1", work / "frozen_e5_v1"
    sums = colab.read_sums(vec_src / "SHA256SUMS")
    for name in sums:
        if not (vec_dst / name).exists():
            (vec_dst / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(vec_src / name, vec_dst / name)
    colab.verify(vec_dst, sums)
    runs = drive_root / "runs_p9"
    runs.mkdir(parents=True, exist_ok=True)
    phase3.configure(
        dataset=staged["dataset_v1"], features=staged["preprocess_v2"], vectors=vec_dst, runs=runs
    )
    # the first session's record stays; a later session (e.g. a rerun after a disconnect) gets its own
    rec = platform_record()
    name = (
        "platform.json"
        if not (runs / "platform.json").exists()
        else f"platform_{time.strftime('%Y%m%dT%H%M%S')}.json"
    )
    (runs / name).write_text(json.dumps({**rec, "steps": list(steps)}, indent=1) + "\n")
    data = D.load(staged["dataset_v1"], staged["preprocess_v2"], vec_dst)
    bundle = drive_root / fin["c1"]["bundle"]
    summary_file = runs / "refit_summary.json"
    res = json.loads(summary_file.read_text()) if summary_file.exists() else {}
    cache: dict = {}
    for step in steps:
        if step == "A":
            res["A"] = refit_A(data, fin, runs, n_jobs, cache)
        elif step == "B":
            res["B"] = refit_B(data, fin, runs)
        elif step == "language":
            res["language"] = refit_language(data, fin, runs)
        elif step == "C1":
            res["C1"] = score_c1(
                data,
                fin,
                runs,
                staged["encoder"],
                staged["preprocess_v2"],
                bundle,
                work / "c_cache",
            )
        elif step == "throughput":
            if "throughput" in res and "c1_batching" not in res["throughput"]:
                res["throughput_first_c1_unsorted"] = res[
                    "throughput"
                ]  # kept for the record (D168)
            res["throughput"] = throughput(
                data, staged["encoder"], staged["preprocess_v2"], bundle, cache
            )
        else:
            raise ValueError(step)
        res["finalists_sha256"] = hashlib.sha256(CONFIG.read_bytes()).hexdigest()
        summary_file.write_text(json.dumps(res, indent=1, default=float) + "\n")
    if set(STEPS) <= set(res):
        (runs / "refit.done").write_text(json.dumps(sorted(res)) + "\n")
    return res
