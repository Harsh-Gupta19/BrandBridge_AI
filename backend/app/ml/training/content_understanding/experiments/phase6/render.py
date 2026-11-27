"""Phase 6 input variants for the B ablations (train + validation; the test split is never read).

    OUTPUT01_ENCODER_DIR=<pinned encoder folder> python -m \
        app.ml.training.content_understanding.experiments.phase6.render [--variants ...]

Writes data/content_understanding/phase6/inputs/<variant>.parquet (post_id, chunk, text and, for
preprocess re-runs, language_text) and inputs/SHA256SUMS. Variants (one change each, D130):

  default            model_input_256 as stored (re-embedded on CPU: the baseline of every ablation)
  len128 / len512    model_input_128 / model_input_512 as stored
  chunk_pool         the body in consecutive 256-token windows (<= 4), each rendered with the same
                     Tags / Links sections; vectors are mean-pooled per post (window 1 == default)
  tags_off           no Tags section          tags_raw   trailing tags unsegmented (as typed)
  links_off          no Links section         separator  Output01's "</s>" template, no labels
  boilerplate_off    preprocess re-run with no line removed (extra ablation file)
  keep_chapter_titles / keep_legal_lines   preprocess re-run with the frozen registry ablations

Guards: (1) rendering the stored columns with the frozen build code must reproduce
model_input_256 for every post; (2) the preprocess re-run without an ablation must reproduce
model_input_256 and language_input for every post (byte-identical default, D130).
"""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

import pandas as pd

from app.ml.training.content_understanding.dataset_io import load_dataset
from app.ml.training.content_understanding.experiments.phase3 import DATASET, FEATURES, ROOT
from app.ml.training.content_understanding.preprocess import load_assets, preprocess_post
from app.ml.training.content_understanding.preprocess.build_input import build
from app.ml.training.content_understanding.preprocess.tokenizer import PinnedTokenizer

OUT = ROOT / "data/content_understanding/phase6/inputs"
EXTRA = Path(__file__).resolve().parents[2] / "config" / "preprocess_v2_phase6_ablations.json"
MAX_CHUNKS = 4
COLUMN_VARIANTS = ("default", "len128", "len512", "chunk_pool", "tags_off", "tags_raw",
                   "links_off", "separator")  # fmt: skip
PREPROCESS_VARIANTS = ("boilerplate_off", "keep_chapter_titles", "keep_legal_lines")
VARIANTS = COLUMN_VARIANTS + PREPROCESS_VARIANTS
MAX_SEQ = {"len512": 512}  # encoder max_seq_length per variant (256 otherwise)
FEATURE_COLUMNS = ["post_id", "body_clean", "tags_section", "links_section", "trailing_tags",
                   "hashtags_content", "hashtags_disclosure", "model_input_128",
                   "model_input_256", "model_input_512", "language_input"]  # fmt: skip


class RenderError(RuntimeError):
    pass


def raw_tags(row) -> list[str]:
    """The default Tags section's tags as typed: disclosure first, then content, unsegmented."""
    disc, cont = set(row.hashtags_disclosure), set(row.hashtags_content)
    out = [t.lower() for t in row.trailing_tags if t in disc]
    for t in row.trailing_tags:
        if t in cont and t not in out:
            out.append(t)
    return out


def body_windows(body: str, tok: PinnedTokenizer, budget: int, max_chunks: int = MAX_CHUNKS):
    """Consecutive windows of at most `budget` tokens (cut at token offsets)."""
    enc = tok._tok.encode(body, add_special_tokens=False)
    n = len(enc.ids)
    if n <= budget or budget <= 0:
        return [body]
    out = []
    for k in range(0, min(n, budget * max_chunks), budget):
        start, end = enc.offsets[k][0], enc.offsets[min(k + budget, n) - 1][1]
        out.append(body[start:end].strip())
    return [w for w in out if w]


def chunk_texts(row, tok: PinnedTokenizer, cfg) -> list[str]:
    tags, links = list(row.tags_section), list(row.links_section)
    first = build(row.body_clean, tags, links, tok, 256, cfg)
    if not first["truncated"]:
        return [first["text"]]
    frame = tok.count(build("", tags, links, tok, 256, cfg)["text"])
    budget = max(1, 256 - cfg["special_tokens"] - frame - 1)
    windows = body_windows(row.body_clean, tok, budget)
    texts = [first["text"]]  # window 1 rendered exactly as the default input
    texts += [build(w, tags, links, tok, 256, cfg)["text"] for w in windows[1:]]
    return texts


def column_variant(name: str, feats: pd.DataFrame, tok: PinnedTokenizer, cfg) -> pd.DataFrame:
    rows = []
    for r in feats.itertuples(index=False):
        tags, links = list(r.tags_section), list(r.links_section)
        if name == "default":
            texts = [r.model_input_256]
        elif name == "len128":
            texts = [r.model_input_128]
        elif name == "len512":
            texts = [r.model_input_512]
        elif name == "chunk_pool":
            texts = chunk_texts(r, tok, cfg)
        elif name == "tags_off":
            texts = [build(r.body_clean, [], links, tok, 256, cfg)["text"]]
        elif name == "tags_raw":
            texts = [build(r.body_clean, raw_tags(r), links, tok, 256, cfg)["text"]]
        elif name == "links_off":
            texts = [build(r.body_clean, tags, [], tok, 256, cfg)["text"]]
        elif name == "separator":
            texts = [build(r.body_clean, tags, links, tok, 256, cfg, "output01_sep")["text"]]
        else:
            raise ValueError(name)
        rows += [{"post_id": r.post_id, "chunk": i, "text": t} for i, t in enumerate(texts)]
    return pd.DataFrame(rows)


def check_columns(feats: pd.DataFrame, tok: PinnedTokenizer, cfg) -> int:
    """Guard 1: the frozen build code on the stored columns gives model_input_256 back."""
    bad = [
        r.post_id
        for r in feats.itertuples(index=False)
        if build(r.body_clean, list(r.tags_section), list(r.links_section), tok, 256, cfg)["text"]
        != r.model_input_256
    ]
    if bad:
        raise RenderError(f"column render differs from model_input_256 for {len(bad)} posts")
    return len(feats)


def preprocess_assets(tok: PinnedTokenizer, ablation: str | None):
    art = FEATURES / "artifacts"
    with gzip.open(art / "unigram_counts_v1.json.gz", "rt") as f:
        counts = json.load(f)
    lang = [t["tag"] for t in json.loads((art / "language_hashtags_v1.json").read_text())]
    extra = json.loads(EXTRA.read_text())["ablations"]
    return load_assets(tok, counts, language_tags=lang, ablation=ablation, extra_ablations=extra)


def preprocess_variant(name: str | None, data: pd.DataFrame, tok: PinnedTokenizer) -> pd.DataFrame:
    assets = preprocess_assets(tok, name)
    rows = []
    for r in data.itertuples(index=False):
        out = preprocess_post(
            {"caption": r.caption, "stored_hashtags": list(r.stored_hashtags)}, assets
        )
        rows.append(
            {"post_id": r.post_id, "chunk": 0, "text": out["model_input_256"],
             "language_text": out["language_input"]}
        )  # fmt: skip
    return pd.DataFrame(rows)


def check_default_preprocess(data: pd.DataFrame, feats: pd.DataFrame, tok) -> int:
    """Guard 2: the preprocess re-run without an ablation is byte-identical to the stored one."""
    again = preprocess_variant(None, data, tok).set_index("post_id")
    ref = feats.set_index("post_id").loc[again.index]
    bad = (again.text != ref.model_input_256) | (again.language_text != ref.language_input)
    if bad.any():
        raise RenderError(f"default preprocess differs for {int(bad.sum())} posts")
    return len(again)


C_OUT = ROOT / "data/content_understanding/phase6/c_inputs"
C_VARIANTS = ("tags_off", "boilerplate_off", "len512")


def c_frames(feats: pd.DataFrame, data: pd.DataFrame, tok: PinnedTokenizer, cfg) -> dict:
    """Model C render frames (D140): post_id, body_clean, tags_section, links_section and the
    variant's input text in `model_input_256` (the column model C reads), so hashtag dropout
    re-renders from the variant's own body and tags."""
    base = feats[["post_id", "body_clean", "tags_section", "links_section"]].copy()
    tags_off = base.assign(
        tags_section=[[] for _ in range(len(base))],
        model_input_256=[
            build(r.body_clean, [], list(r.links_section), tok, 256, cfg)["text"]
            for r in feats.itertuples(index=False)
        ],
    )
    len512 = base.assign(model_input_256=feats.model_input_512.to_numpy())
    assets = preprocess_assets(tok, "boilerplate_off")
    rows = []
    for r in data.itertuples(index=False):
        out = preprocess_post(
            {"caption": r.caption, "stored_hashtags": list(r.stored_hashtags)}, assets
        )
        rows.append({"post_id": r.post_id, "body_clean": out["body_clean"],
                     "tags_section": list(out["tags_section"]), "links_section": list(out["links_section"]),
                     "model_input_256": out["model_input_256"]})  # fmt: skip
    return {"tags_off": tags_off, "boilerplate_off": pd.DataFrame(rows), "len512": len512}


def write_c_inputs(tok: PinnedTokenizer) -> dict:
    feats = pd.read_parquet(FEATURES / "features_trainval.parquet", columns=FEATURE_COLUMNS)
    feats = feats.sort_values("post_id").reset_index(drop=True)
    data = load_dataset(DATASET).sort_values("post_id").reset_index(drop=True)
    cfg = preprocess_assets(tok, None).cfg
    C_OUT.mkdir(parents=True, exist_ok=True)
    report = {}
    for name, frame in c_frames(feats, data, tok, cfg).items():
        frame.sort_values("post_id").to_parquet(C_OUT / f"{name}.parquet", index=False)
        report[name] = int(len(frame))
    # the boilerplate_off text must equal the embedding input of Phase 6 (same frozen code)
    emb = pd.read_parquet(OUT / "boilerplate_off.parquet").set_index("post_id").text
    bo = pd.read_parquet(C_OUT / "boilerplate_off.parquet").set_index("post_id").model_input_256
    if not (emb.loc[bo.index] == bo).all():
        raise RenderError("boilerplate_off C input differs from the Phase 6 input")
    sums = [f"{sha256(f)}  {f.name}" for f in sorted(C_OUT.glob("*.parquet"))]
    (C_OUT / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    return report


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--variants", nargs="*", default=list(VARIANTS))
    p.add_argument("--skip-preprocess-guard", action="store_true")
    p.add_argument("--c-inputs", action="store_true", help="write the model C input frames (D140)")
    a = p.parse_args(argv)
    if a.c_inputs:
        print(json.dumps(write_c_inputs(PinnedTokenizer.from_env())))
        return
    OUT.mkdir(parents=True, exist_ok=True)
    tok = PinnedTokenizer.from_env()
    feats = pd.read_parquet(FEATURES / "features_trainval.parquet", columns=FEATURE_COLUMNS)
    feats = feats.sort_values("post_id").reset_index(drop=True)
    cfg = preprocess_assets(tok, None).cfg
    path_report = OUT / "render_report.json"
    report = json.loads(path_report.read_text()) if path_report.exists() else {}
    report["guard_columns_posts"] = check_columns(feats, tok, cfg)
    data = None
    if any(v in PREPROCESS_VARIANTS for v in a.variants):
        data = load_dataset(DATASET)  # train + validation only
        data = data.sort_values("post_id").reset_index(drop=True)
        if not a.skip_preprocess_guard:
            report["guard_default_preprocess_posts"] = check_default_preprocess(data, feats, tok)
    for name in a.variants:
        frame = (
            preprocess_variant(name, data, tok)
            if name in PREPROCESS_VARIANTS
            else column_variant(name, feats, tok, cfg)
        )
        path = OUT / f"{name}.parquet"
        frame.to_parquet(path, index=False)
        report[name] = {
            "rows": int(len(frame)),
            "posts": int(frame.post_id.nunique()),
            "changed_vs_default": int(
                (
                    frame[frame.chunk == 0].set_index("post_id").text
                    != feats.set_index("post_id").model_input_256
                ).sum()
            ),  # fmt: skip
            "max_seq_length": MAX_SEQ.get(name, 256),
        }
        print(json.dumps({name: report[name]}), flush=True)
    sums = [f"{sha256(f)}  {f.name}" for f in sorted(OUT.glob("*.parquet"))]
    (OUT / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    path_report.write_text(json.dumps(report, indent=1) + "\n")  # merged across runs
    print(json.dumps({k: v for k, v in report.items() if k.startswith("guard")}))


if __name__ == "__main__":
    main()
