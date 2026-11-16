"""Which categories does a text (a new creator's bio or post) belong to? READ-ONLY dev helper.

    python scripts/probe_categories.py --text "Aaj banayenge ghar ka masala dosa, bina tawa ke!"
    python scripts/probe_categories.py --creator <uuid>        # an existing creator, scored without itself
    python scripts/probe_categories.py --evaluate              # leave-one-out over every creator
    python scripts/probe_categories.py --evaluate --k 25 --top 3

No trained model: the text is embedded like a creator (passage prefix, same cleaning) and
compared with the category centroids and the k nearest creators of the current vectors
(app/ml/inference/category_similarity.py). ``--evaluate`` reads vectors only, so it runs
anywhere; ``--text`` needs the encoder, so run it in the ML container:
    docker compose --profile ml run --rm ml python scripts/probe_categories.py --text "..."
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from uuid import UUID

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import text  # noqa: E402

from app.database.session import SessionLocal  # noqa: E402
from app.ml.inference.category_similarity import CategoryIndex, parse_vector  # noqa: E402
from app.services.representation import clean_text  # noqa: E402

ROWS_SQL = """
select r.creator_id, p.display_name, p.categories, r.overall_embedding::text
from creator_representations r join creator_profiles p on p.id = r.creator_id
where r.is_current
order by p.display_name
"""


def load_index(db) -> CategoryIndex:
    rows = db.execute(text(ROWS_SQL)).fetchall()
    return CategoryIndex.from_rows(
        (creator_id, name, categories or [], parse_vector(vector))
        for creator_id, name, categories, vector in rows
    )


def show(index: CategoryIndex, pred, *, top: int = 5) -> None:
    print("\ncategory by centroid (cosine)      category by kNN vote (share)")
    for (c1, s1), (c2, s2) in zip(pred.centroid[:top], pred.knn[:top], strict=False):
        print(f"  {c1:<14} {s1:6.3f}              {c2:<14} {s2:6.2f}")
    print("\nnearest creators:")
    for row, sim in pred.neighbours[:8]:
        print(f"  {sim:6.3f}  {index.names[row][:34]:<34} {index.labels[row]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--text", default=None, help="a bio or post to categorise")
    parser.add_argument("--creator", type=UUID, default=None, help="an existing creator")
    parser.add_argument("--evaluate", action="store_true", help="leave-one-out over all creators")
    parser.add_argument("--k", type=int, default=15, help="neighbours for the kNN vote")
    parser.add_argument("--top", type=int, default=3, help="recall@top in --evaluate")
    args = parser.parse_args()
    if not (args.text or args.creator or args.evaluate):
        parser.error("give --text, --creator or --evaluate")

    with SessionLocal() as db:
        index = load_index(db)
    print(f"index: {index.size} creators, {len(index.categories)} categories")

    if args.evaluate:
        report = index.leave_one_out(k=args.k, top=args.top)
        base = report["baseline_majority"]
        print(f"\nleave-one-out over {report['creators']} labelled creators (k={args.k})")
        print(f"{'method':<22}{'P@1':>8}{'Recall@' + str(args.top):>12}")
        print(f"{'always ' + base['category']:<22}{base['p_at_1']:8.3f}{'-':>12}")
        for m in ("centroid", "knn"):
            print(f"{m:<22}{report[m]['p_at_1']:8.3f}{report[m][f'recall_at_{args.top}']:12.3f}")
        print(
            f"\n{'category':<12}{'creators':>9}{'centroid hit@' + str(args.top):>16}{'knn hit@' + str(args.top):>12}"
        )
        for c, row in report["per_category"].items():
            print(
                f"{c:<12}{row['creators']:>9}{row[f'centroid_hit_at_{args.top}']:>16.2f}"
                f"{row[f'knn_hit_at_{args.top}']:>12.2f}"
            )

    if args.creator:
        try:
            row = index.ids.index(args.creator)
        except ValueError:
            print("creator has no current vector")
            return 1
        print(f"\n{index.names[row]!r} declares {index.labels[row]}; scored without itself:")
        show(index, index.predict_row(row, k=args.k))

    if args.text:
        from app.ai.embeddings.encoder import EncoderUnavailableError, get_encoder

        try:
            encoder = get_encoder()
        except EncoderUnavailableError as exc:
            print(f"ERROR {exc}")
            return 1
        cleaned = clean_text(args.text)
        print(f"\ntext as embedded: {cleaned[:200]!r}")
        [vector] = encoder.encode([cleaned], kind="passage")
        show(index, index.predict(vector, k=args.k))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
