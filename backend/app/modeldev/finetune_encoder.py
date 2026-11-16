"""Fine-tune the production encoder on the train split (step 9).

Pairs: for every train campaign with a stored camp-r1 text, the creators the weak-v1 rubric
grades highest (``min_grade`` or more, at most ``max_per_campaign`` per campaign, the strongest
first) give positive (query, passage) pairs: the campaign text as the query, the creator's
profile passage and each caption chunk as passages, with the model's own prefixes. The loss is
MultipleNegativesRankingLoss: the other pairs in a batch are the negatives, so no negative
sampling is needed. Validation and test labels never enter training; the result is scored on
validation in memory with the same harness as the encoder comparison, and the test number
is only taken if the model is ever chosen for production.

The fine-tuned weights are saved under ``backend/models/encoder/<name>`` and are **not**
plugged into the API: adopting them is a decision (new ``representation_version``, full
rebuild of every vector), recorded in the report.
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ai.embeddings.encoder import prefix_for
from app.database.work_session import WorkSessionLocal
from app.ml.evaluation.harness import Evaluation
from app.modeldev.encoder_eval import evaluate_model, split_source
from app.modeldev.harness import Dataset, RunResult, load_dataset, record

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[3]
MODELS = ROOT / "backend" / "models" / "encoder"
BASE_MODEL = "intfloat/multilingual-e5-small"


@dataclass(frozen=True)
class Pair:
    query: str
    passage: str
    campaign_id: Any
    creator_id: Any
    grade: int


def build_pairs(
    data: Dataset,
    *,
    model_name: str = BASE_MODEL,
    min_grade: int = 2,
    max_per_campaign: int = 8,
    max_chunks: int = 2,
    seed: int = 7,
) -> list[Pair]:
    """Positive pairs from a split's weak grades. Deterministic for a seed."""
    rng = random.Random(seed)
    q_prefix, p_prefix = prefix_for(model_name, "query"), prefix_for(model_name, "passage")
    creators = {c.facts.creator_id: c for c in data.creators}
    grades = data.grades
    pairs: list[Pair] = []
    for campaign in data.campaigns:
        if not campaign.source_text:
            continue
        cid = campaign.need.campaign_id
        ranked = sorted(
            ((g, creator_id) for creator_id, g in grades.get(cid, {}).items() if g >= min_grade),
            key=lambda item: (-item[0], str(item[1])),
        )
        # all of the top grade, then a seeded sample of the rest up to the cap
        top = [item for item in ranked if item[0] == ranked[0][0]] if ranked else []
        rest = [item for item in ranked if item not in top]
        rng.shuffle(rest)
        chosen = (top + rest)[:max_per_campaign]
        for grade, creator_id in chosen:
            creator = creators.get(creator_id)
            if creator is None or not creator.source_text:
                continue
            profile, chunks = split_source(creator.source_text)
            passages = ([profile] if profile else []) + chunks[:max_chunks]
            for passage in passages:
                pairs.append(
                    Pair(
                        query=q_prefix + campaign.source_text,
                        passage=p_prefix + passage,
                        campaign_id=cid,
                        creator_id=creator_id,
                        grade=grade,
                    )
                )
    rng.shuffle(pairs)
    return pairs


def train(
    pairs: list[Pair],
    *,
    base_model: str = BASE_MODEL,
    epochs: int = 1,
    batch_size: int = 16,
    learning_rate: float = 2e-5,
    out_dir: Path,
) -> tuple[Any, float]:
    """Fine-tune with in-batch negatives; returns (model, seconds)."""
    from sentence_transformers import InputExample, SentenceTransformer, losses
    from torch.utils.data import DataLoader

    model = SentenceTransformer(base_model, device="cpu")
    examples = [InputExample(texts=[p.query, p.passage]) for p in pairs]
    loader = DataLoader(examples, shuffle=True, batch_size=batch_size)
    loss = losses.MultipleNegativesRankingLoss(model)
    started = time.perf_counter()
    model.fit(
        train_objectives=[(loader, loss)],
        epochs=epochs,
        warmup_steps=max(1, len(loader) // 10),
        optimizer_params={"lr": learning_rate},
        show_progress_bar=False,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    model.save(str(out_dir))
    return model, time.perf_counter() - started


def run(
    *,
    name: str = "e5-small-ft-v1",
    base_model: str = BASE_MODEL,
    epochs: int = 1,
    batch_size: int = 16,
    min_grade: int = 2,
    max_per_campaign: int = 8,
    eval_split: str = "validation",
    k: int = 5,
    top_n: int = 75,
) -> dict[str, Any]:
    from sentence_transformers import SentenceTransformer

    out_dir = MODELS / name
    with WorkSessionLocal() as db:
        train_data = load_dataset(db, "train")
        pairs = build_pairs(
            train_data,
            model_name=base_model,
            min_grade=min_grade,
            max_per_campaign=max_per_campaign,
        )
        logger.info("fine-tune: %d pairs from %d campaigns", len(pairs), len({p.campaign_id for p in pairs}))  # fmt: skip
        model, seconds = train(
            pairs, base_model=base_model, epochs=epochs, batch_size=batch_size, out_dir=out_dir
        )
        eval_data = load_dataset(db, eval_split)
        results: dict[str, Any] = {
            "pairs": len(pairs),
            "train_seconds": round(seconds),
            "saved": str(out_dir),
        }
        for label, m in (
            ("base", SentenceTransformer(base_model, device="cpu")),
            ("fine-tuned", model),
        ):
            evaluation, dims = evaluate_model(m, base_model, eval_data, k=k, top_n=top_n)
            variant = f"semantic/{name if label == 'fine-tuned' else base_model.rsplit('/', 1)[-1]}"[:48]  # fmt: skip
            result = RunResult(
                variant=variant,
                split=eval_data.split,
                evaluation=evaluation,
                notes=(
                    f"fine-tune step 9: {label}; pairs={len(pairs)} epochs={epochs} "
                    f"min_grade={min_grade} dims={dims}; trained {datetime.now(UTC):%Y-%m-%d}"
                ),
            )
            record(db, result, model_version=f"{name if label == 'fine-tuned' else 'e5-small'}/cmp"[:32])  # fmt: skip
            results[label] = evaluation.summary
            logger.info("%s on %s: %s", label, eval_split, evaluation.table_row(label))
    return results


def table(results: dict[str, Any], k: int = 5, top_n: int = 75) -> str:
    rows = [Evaluation.table_header(k, top_n)]
    for label in ("base", "fine-tuned"):
        s = results.get(label) or {}
        rows.append(
            f"| {label} | {int(s.get('queries', 0))} | {s.get(f'p@{k}', 0):.3f} | {s.get(f'r@{k}', 0):.3f} | "
            f"{s.get(f'ndcg@{k}', 0):.3f} | {s.get(f'hit@{k}', 0):.3f} | {s.get(f'map@{top_n}', 0):.3f} | "
            f"{s.get(f'r@{top_n}', 0):.3f} |"
        )
    return "\n".join(rows)
