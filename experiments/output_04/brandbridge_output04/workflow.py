"""Category-scoped pilot orchestration; all generated artifacts stay in its run."""

from __future__ import annotations

import gzip
import json
import os
import platform
import resource
import subprocess
import time
from collections import Counter, defaultdict
from importlib.metadata import version
from pathlib import Path

import numpy as np

from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.val_io import (
    event,
    fingerprint,
)

from .artifacts import (
    atomic_json,
    csv_rows,
    post_tables,
    review_page,
    save_bundle,
)
from .assignment import TopicAssigner, assign
from .cluster import deduplicate, discover, stability
from .config import METHOD, REVISION, ROOT
from .phrases import PhraseCache, ctfidf, encoder, mmr, post_keyphrases
from .source import snapshot
from .text import phrase_vocabulary, phrases, tokens, topic_candidates


def stage_inputs(root, config, resume):
    signature = fingerprint(config)
    if resume:
        manifest = json.loads((root / "snapshot_manifest.json").read_text())
        if manifest["config_hash"] != signature:
            raise ValueError("Resume config changed")
        for name, expected in manifest["files"].items():
            if digest(root / name) != expected:
                raise ValueError("Snapshot checksum mismatch")
        with gzip.open(root / "source_rows.jsonl.gz", "rt") as f:
            rows = [json.loads(line) for line in f]
        vectors = np.load(root / "post_vectors.npy", allow_pickle=False)
        from app.ml.inference.output01_ac_assets import verify_assets

        metadata = verify_assets(
            os.environ["OUTPUT01_BUNDLE_DIR"], os.environ["OUTPUT01_ENCODER_DIR"]
        )
        audit = json.loads((root / "source_audit.json").read_text())
        return rows, vectors, metadata, audit
    if (root / "snapshot_manifest.json").exists():
        raise ValueError("Snapshot exists; choose explicit --resume or a new run")
    for name in [
        "OUTPUT01_DEV_DATABASE_URL",
        "OUTPUT01_BUNDLE_DIR",
        "OUTPUT01_ENCODER_DIR",
    ]:
        if not os.environ.get(name):
            raise ValueError("Set " + name + " explicitly; no source or asset fallback")
    rows, vectors, metadata, audit = snapshot(
        config,
        os.environ["OUTPUT01_DEV_DATABASE_URL"],
        os.environ["OUTPUT01_BUNDLE_DIR"],
        os.environ["OUTPUT01_ENCODER_DIR"],
    )
    with gzip.open(root / "source_rows.jsonl.gz", "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    np.save(root / "post_vectors.npy", vectors, allow_pickle=False)
    atomic_json(root / "source_audit.json", audit)
    atomic_json(
        root / "snapshot_manifest.json",
        {
            "config_hash": signature,
            "files": {
                n: digest(root / n)
                for n in [
                    "source_rows.jsonl.gz",
                    "post_vectors.npy",
                    "source_audit.json",
                ]
            },
            "model_version": metadata["model_version"],
        },
    )
    return rows, vectors, metadata, audit


def creator_profiles(rows, assignments, run_id):
    by_creator = defaultdict(list)
    for row, assignment in zip(rows, assignments, strict=True):
        if row["status"] == "completed":
            by_creator[row["creator_id"]].append(assignment["topic_id"])
    result = []
    for creator, values in sorted(by_creator.items()):
        counter = Counter(v for v in values if v is not None)
        result.append(
            {
                "creator_profile_id": creator,
                "scope": "pilot_categories_" + run_id,
                "completed_posts": len(values),
                "no_topic_count": values.count(None),
                "no_topic_share": values.count(None) / len(values),
                "top_topics": [
                    {"topic_id": topic, "count": count, "share": count / len(values)}
                    for topic, count in sorted(
                        counter.items(), key=lambda x: (-x[1], x[0])
                    )[:10]
                ],
            }
        )
    return result


def run(config, root, resume=False):
    root = Path(root).resolve()
    if not root.is_relative_to(ROOT / ".local/output_04/runs"):
        raise ValueError("All outputs must be inside .local/output_04/runs/<run_id>")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if (root / "completion.json").exists():
        raise ValueError("Completed runs are immutable; do not overwrite")
    started = time.monotonic()
    run_id = root.name
    print(
        json.dumps({"stage": "source_read_only", "categories": config["categories"]}),
        flush=True,
    )
    atomic_json(root / "resolved_config.json", config)
    rows, vectors, metadata, audit = stage_inputs(root, config, resume)
    config = dict(
        config,
        stopwords=sorted(
            set(config["stopwords"]) | set(metadata["preprocessing"]["reach_list"])
        ),
    )
    atomic_json(root / "effective_config.json", config)
    stopwords = set(config["stopwords"])
    category_names = {
        x["id"]: x["requested"]
        for x in metadata["taxonomy"]["label_indexes"]["category"]
    }
    if set(config["categories"]) - set(category_names):
        raise ValueError("Unknown category IDs")
    print(
        json.dumps(
            {
                "stage": "tokenization",
                "source_posts": len(rows),
                "stored_vectors_loaded": len(vectors),
                "post_reencoding": 0,
            }
        ),
        flush=True,
    )
    token_rows = {
        r["post_id"]: tokens(r, stopwords) for r in rows if r["status"] == "completed"
    }
    vocabulary = phrase_vocabulary(token_rows.values(), config["min_df"])
    vocabulary_hash = fingerprint(vocabulary)
    atomic_json(root / "phrase_vocabulary_counts.json", vocabulary)
    print(
        json.dumps(
            {
                "stage": "global_vocabulary",
                "phrases": len(vocabulary),
                "global_completed_posts": len(token_rows),
            }
        ),
        flush=True,
    )
    scope = [
        r
        for r in rows
        if r["category"] in config["categories"] or r["status"] in ["gated", "failed"]
    ]
    catalog = []
    centroids = []
    all_grid = []
    all_dissolved = []
    per_category = {}
    fits = {}
    for category in config["categories"]:
        category_rows = [
            r for r in scope if r["category"] == category and r["status"] == "completed"
        ]
        fit_rows, x, groups, max_difference = deduplicate(
            category_rows, vectors, config["fit_provenance"]
        )
        usable = sum(r["vector_index"] is not None for r in category_rows)
        local_config = dict(
            config, grid_override=config["grid_overrides"].get(category)
        )
        print(
            json.dumps(
                {
                    "stage": "clustering",
                    "category": category,
                    "posts": len(category_rows),
                    "truncated_posts": sum(
                        r.get("truncated") is True for r in category_rows
                    ),
                    "unique_fit_posts": len(fit_rows),
                }
            ),
            flush=True,
        )
        kept, dissolved, grid, selected = discover(
            fit_rows, x, groups, usable, local_config
        )
        if selected:
            kept = stability(kept, fit_rows, x, selected, local_config)
        # Stable deterministic IDs: descending unique size, tie by member-hash identity.
        kept.sort(key=lambda t: (-t["size"], fingerprint(t["member_hashes"])))
        prefix = "".join(word[0] for word in category.split("_"))
        for i, topic in enumerate(kept, 1):
            topic.update(
                topic_id=prefix + "_" + str(i).zfill(3),
                category_id=category,
                category=category_names[category],
            )
            centroids.append(topic.pop("centroid"))
            catalog.append(topic)
        for entry in grid:
            all_grid.append(dict(category=category, **entry))
        for t in dissolved:
            all_dissolved.append(
                {
                    k: v
                    for k, v in dict(t, category=category).items()
                    if k not in ["centroid", "member_indices", "member_hashes"]
                }
            )
        per_category[category] = {
            "posts": len(category_rows),
            "unique_fit_posts": len(fit_rows),
            "duplicates_removed": sum(len(v) - 1 for v in groups.values()),
            "max_duplicate_vector_difference": max_difference,
            "provenance": dict(Counter(r["provenance"] for r in category_rows)),
            "fit_provenance": dict(Counter(r["provenance"] for r in fit_rows)),
            "kept_topics": len(kept),
            "dissolved": len(dissolved),
            "median_creators": float(np.median([t["n_creators"] for t in kept]))
            if kept
            else None,
            "grid_selected": selected,
            "grid_no_admissible_config": selected is None,
        }
        fits[category] = (fit_rows, x, groups)
        print(
            json.dumps(
                {
                    "stage": "clustering_complete",
                    "category": category,
                    "kept_topics": len(kept),
                    "dissolved": len(dissolved),
                }
            ),
            flush=True,
        )
    centers = (
        np.stack(centroids).astype(np.float32)
        if centroids
        else np.empty((0, 384), np.float32)
    )
    csv_rows(root / "grid_selection.csv", all_grid)
    atomic_json(root / "dissolved_topics.json", all_dissolved)
    # Fitting duplicates always inherit an identical assignment from a canonical
    # current vector, including duplicates not selected for public-only fitting.
    assignment_by_hash = {}
    assignments = []
    for row in scope:
        if row["status"] != "completed" or row["vector_index"] is None:
            assignments.append(
                {
                    "topic_id": None,
                    "similarity": None,
                    "second_topic_id": None,
                    "second_similarity": None,
                    "reason_if_none": row["reason"] or row["status"],
                }
            )
            continue
        key = (row["category"], row["model_text_hash"])
        if key not in assignment_by_hash:
            assignment_by_hash[key] = assign(
                vectors[row["vector_index"]][None, :],
                [row["category"]],
                catalog,
                centers,
            )[0]
        assignments.append(dict(assignment_by_hash[key]))
    topic_rows = defaultdict(list)
    for row, assignment in zip(scope, assignments, strict=True):
        if assignment["topic_id"]:
            topic_rows[assignment["topic_id"]].append(row)
    topic_candidates_by_id = {}
    needed = set()
    representatives = {}
    ctf_by_category = {}
    for category, (fit_rows, x, groups) in fits.items():
        topics = [t for t in catalog if t["category_id"] == category]
        words = [token_rows[r["post_id"]] for r in fit_rows]
        ctf_by_category[category] = ctfidf(topics, words)
        for topic, ctf in zip(topics, ctf_by_category[category], strict=True):
            candidates = topic_candidates(
                [words[i] for i in topic["member_indices"]],
                vocabulary,
                config["candidate_cap"],
            )
            topic_candidates_by_id[topic["topic_id"]] = candidates
            needed.update(candidates)
            topic["keyphrases_ctfidf"] = ctf
    for row in scope:
        if row["status"] == "completed" and row["vector_index"] is not None:
            needed.update(
                p for p in phrases(token_rows[row["post_id"]]) if p in vocabulary
            )
    print(
        json.dumps(
            {
                "stage": "phrase_encoding",
                "needed_phrases": len(needed),
                "global_vocabulary": len(vocabulary),
            }
        ),
        flush=True,
    )
    phrase_encoder = (
        encoder(
            os.environ["OUTPUT01_ENCODER_DIR"],
            {"bundle_root": os.environ["OUTPUT01_BUNDLE_DIR"]},
            config["encoder_threads"],
        )
        if needed
        else None
    )
    cache = PhraseCache(root / "phrase_cache", config, phrase_encoder)
    cache.ensure(needed)
    print(
        json.dumps(
            {
                "stage": "phrase_encoding_complete",
                "encoded": cache.encoded,
                "cache_total": len(cache.values),
                "encoding_seconds": cache.seconds,
            }
        ),
        flush=True,
    )
    per_post = []
    post_phrase_by_id = {}
    phrase_rank_cache = {}
    for row in scope:
        key = (row["category"], row["model_text_hash"])
        if (
            row["status"] == "completed"
            and row["vector_index"] is not None
            and key in phrase_rank_cache
        ):
            values, reason = phrase_rank_cache[key]
        else:
            values, reason = post_keyphrases(
                row,
                token_rows.get(row["post_id"], []),
                vocabulary,
                cache,
                vectors[row["vector_index"]]
                if row["vector_index"] is not None
                else None,
                config,
            )
            if row["status"] == "completed" and row["vector_index"] is not None:
                phrase_rank_cache[key] = (values, reason)
        post_phrase_by_id[row["post_id"]] = values
        per_post.append(
            {
                "content_item_id": row["post_id"],
                "keyphrases": values,
                "reason_if_empty": reason,
                "encoder_revision": REVISION,
                "vocabulary_hash": vocabulary_hash,
            }
        )
    {
        t["id"]
        for t in metadata["taxonomy"]["terms"]
        if t["kind"] == "subject_tag" and t["parent_id"] is None
    }
    for i, topic in enumerate(catalog):
        identity = topic["topic_id"]
        category = topic["category_id"]
        candidates = topic_candidates_by_id[identity]
        kb = mmr(
            candidates,
            cache.vectors(candidates),
            centers[i],
            top_n=10,
            diversity=config["mmr_diversity"],
        )
        topic["keyphrases_keybert"] = kb
        topic["auto_label_ctfidf"] = " · ".join(
            p["phrase"] for p in topic["keyphrases_ctfidf"][:3]
        )
        topic["auto_label_keybert"] = " · ".join(p["phrase"] for p in kb[:3])
        topic["auto_label"] = topic["auto_label_keybert"] or topic["auto_label_ctfidf"]
        topic["keyphrases"] = kb
        topic["editable_label"] = ""
        a = {p["phrase"] for p in topic["keyphrases_ctfidf"]}
        b = {p["phrase"] for p in kb}
        topic["label_jaccard"] = len(a & b) / len(a | b) if a | b else None
        assigned = topic_rows[identity]
        tag_counts = Counter(
            tag for row in assigned for tag in set(row["subject_tags"])
        )
        closest = sorted(tag_counts, key=lambda t: (-tag_counts[t], t))
        topic.update(
            assigned_posts=len(assigned),
            assigned_unique_texts=len({r["model_text_hash"] for r in assigned}),
            assigned_synthetic_share=sum(
                r["provenance"] == "synthetic" for r in assigned
            )
            / len(assigned)
            if assigned
            else None,
            predicted_subcategory_distribution=dict(
                Counter(r["subcategory"] or "unknown" for r in assigned)
            ),
            predicted_tag_distribution=dict(tag_counts),
            source_tag_distribution=None,
            source_tag_availability="unavailable_in_dev_db",
            closest_tag=closest[0] if closest else None,
            closest_tag_share=tag_counts[closest[0]] / len(assigned)
            if assigned and closest
            else 0,
        )
        topic["novelty_scope"] = (
            "Relative to available predicted tags; suppressed taxonomy tags and unavailable source labels are not observed."
        )
        topic["novel"] = topic["closest_tag_share"] < 0.30
        # Non-synthetic is conservative: expose mixed-source novel/stable topics
        # separately; only entirely public-observable fits receive candidate=true.
        topic["novel_stable"] = (
            topic["novel"]
            and topic["stability"] is not None
            and topic["stability"] >= 0.5
        )
        topic["v11_tag_candidate"] = bool(
            topic["novel_stable"]
            and topic["synthetic_share"] == 0
            and topic["unknown_provenance_share"] == 0
            and topic["assigned_synthetic_share"] == 0
            and all(r["provenance"] == "public_observable" for r in assigned)
            and assigned
        )
        if not assigned:
            topic["flags"].append("no_posts_passed_assignment_threshold")
        if topic["unknown_provenance_share"]:
            topic["flags"].append("unknown_provenance")
        if (
            topic["assigned_synthetic_share"] is not None
            and topic["assigned_synthetic_share"] > 0.8
        ):
            topic["flags"].append("flag_synthetic_after_assignment")
        fit_rows, x, groups = fits[category]
        scored = sorted(
            topic["member_indices"],
            key=lambda k: (-float(x[k] @ centers[i]), fit_rows[k]["post_id"]),
        )
        used = set()
        reps = []
        for k in scored:
            row = fit_rows[k]
            if row["creator_id"] in used:
                continue
            used.add(row["creator_id"])
            assignment = assignment_by_hash[(category, row["model_text_hash"])]
            reps.append(
                {
                    "post_id": row["post_id"],
                    "creator_id": row["creator_id"],
                    "caption": row["caption"],
                    "language": row["language"],
                    "provenance": row["provenance"],
                    "similarity": float(x[k] @ centers[i]),
                    "assigned_topic": assignment["topic_id"],
                    "keyphrases": post_phrase_by_id[row["post_id"]],
                }
            )
            if len(reps) == 5:
                break
        representatives[identity] = reps
        # Internal fit indices/hash membership are retained in a separate audit,
        # not needed in the portable assignment catalogue.
    atomic_json(
        root / "fit_memberships.json",
        {t["topic_id"]: t["member_hashes"] for t in catalog},
    )
    for topic in catalog:
        topic.pop("member_indices")
        topic.pop("member_hashes")
    atomic_json(root / "topic_catalog.json", catalog)
    csv_rows(root / "topic_catalog.csv", catalog)
    post_topics = [
        dict(
            content_item_id=r["post_id"],
            creator_profile_id=r["creator_id"],
            category=r["category"],
            **a,
            model_version=run_id,
            output01_model_version=metadata["model_version"],
            provenance=r["provenance"],
            language=r["language"],
            input_hash=r["input_hash"],
            model_text_hash=r["model_text_hash"],
        )
        for r, a in zip(scope, assignments, strict=True)
    ]
    profiles = creator_profiles(scope, assignments, run_id)
    post_tables(root, post_topics, per_post, profiles, vocabulary, cache)
    save_bundle(
        root / "bundle",
        catalog,
        centers,
        config,
        {
            "run_id": run_id,
            "encoder_revision": REVISION,
            "output01_model_version": metadata["model_version"],
            "source_fingerprint": audit["input_fingerprint"],
        },
    )
    assigner = TopicAssigner(root / "bundle")
    parity = [
        r for r in scope if r["status"] == "completed" and r["vector_index"] is not None
    ][:200]
    before = (
        assign(
            np.stack([vectors[r["vector_index"]] for r in parity]),
            [r["category"] for r in parity],
            catalog,
            centers,
        )
        if parity
        else []
    )
    after = (
        assigner.predict(
            np.stack([vectors[r["vector_index"]] for r in parity]),
            [r["category"] for r in parity],
        )
        if parity
        else []
    )
    if before != after:
        raise ValueError("Portable topic assignment reload parity failed")
    atomic_json(root / "reload_parity.json", {"posts": len(parity), "passed": True})
    review_page(root / "review", catalog, representatives)
    category_metrics = []
    for category in config["categories"]:
        indices = [
            i
            for i, r in enumerate(scope)
            if r["category"] == category and r["status"] == "completed"
        ]
        assigned = sum(assignments[i]["topic_id"] is not None for i in indices)
        phrases_present = sum(bool(per_post[i]["keyphrases"]) for i in indices)
        topics = [t for t in catalog if t["category_id"] == category]
        frequency = Counter(
            p["phrase"] for i in indices for p in per_post[i]["keyphrases"]
        )
        category_metrics.append(
            dict(
                category=category,
                **per_category[category],
                coverage=assigned / len(indices) if indices else None,
                assigned_posts=assigned,
                novel_topics=sum(t["novel"] for t in topics),
                unstable_topics=sum("unstable" in t["flags"] for t in topics),
                strict_public_v11_candidates=sum(
                    t["v11_tag_candidate"] for t in topics
                ),
                novel_stable_topics=sum(t["novel_stable"] for t in topics),
                keyphrase_coverage=phrases_present / len(indices) if indices else None,
                keyphrase_posts=phrases_present,
                most_frequent_keyphrases=frequency.most_common(10),
            )
        )
    similarities = [p["score"] for row in per_post for p in row["keyphrases"]]
    # Source categories are not fitted; exact-ID/name agreement only, with unmapped
    # values kept unavailable rather than inventing a 23->14 vocabulary conversion.
    aliases = {k.casefold(): k for k in category_names}
    aliases.update({v.casefold(): k for k, v in category_names.items()})
    agreement = Counter()
    for row in scope:
        if row["status"] != "completed":
            continue
        raw = (
            [row["source_category"]] if isinstance(row["source_category"], str) else []
        )
        if isinstance(row["source_categories"], list):
            raw.extend(x for x in row["source_categories"] if isinstance(x, str))
        mapped = {
            aliases[x.strip().casefold()]
            for x in raw
            if x.strip().casefold() in aliases
        }
        agreement["mapped_posts" if mapped else "unavailable_or_unmapped_posts"] += 1
        if mapped:
            agreement["agree" if row["category"] in mapped else "disagree"] += 1
    metrics = {
        "method": METHOD,
        "run_id": run_id,
        "scope": "pilot only; global vocabulary counts over all allowed completed posts; only pilot-used phrases encoded",
        "categories": category_metrics,
        "global_vocabulary_size": len(vocabulary),
        "phrases_encoded_this_execution": cache.encoded,
        "phrase_cache_total": len(cache.values),
        "phrase_encoding_seconds": cache.seconds,
        "phrase_similarity_distribution": dict(
            zip(
                ["p0", "p10", "p50", "p90", "p100"],
                np.quantile(similarities, [0, 0.1, 0.5, 0.9, 1]).tolist(),
                strict=True,
            )
        )
        if similarities
        else None,
        "encoded_phrase_truncated": sum(n > 128 for n in cache.lengths),
        "source_category_agreement": dict(agreement),
        "source_tag_availability": "unavailable; no source subject-tag fields in this local DB",
        "runtime_seconds": time.monotonic() - started,
        "peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if platform.system() == "Darwin" else 1024),
        "platform": platform.platform(),
        "topics": len(catalog),
        "dissolved": len(all_dissolved),
        "global_excluded_statuses": {
            k: v for k, v in audit["statuses"].items() if k != "completed"
        },
        "test_accessed": False,
        "external_unseen_accessed": False,
        "database_writes": False,
        "post_reencoding": 0,
        "supervised_training": False,
        "llm_calls": 0,
        "caveats": [
            "Quality/creator/synthetic metrics use deduplicated fit representatives; assignment sizes and synthetic shares are reported separately.",
            "Best matched Jaccard across non-reference seeds is the requested stability score; stability_min is also saved.",
            "v11_tag_candidate conservatively requires fully public-observable fit membership; mixed-source novel/stable topics are reported separately.",
            "Source labels unavailable in this DB are not fetched from frozen or training sources.",
            "Creator profile shares refer only to the pilot categories; no whole-profile aggregation is claimed.",
        ],
    }
    atomic_json(root / "metrics.json", metrics)
    environment = {
        "packages": {
            name: version(name)
            for name in [
                "numpy",
                "scipy",
                "scikit-learn",
                "umap-learn",
                "numba",
                "pynndescent",
                "torch",
                "transformers",
                "pyarrow",
            ]
        },
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=ROOT, text=True
            )
        ),
        "encoder_assets": metadata["encoder_manifest"],
    }
    atomic_json(root / "environment.json", environment)
    event(
        root,
        "output04_pilot_complete",
        {
            "run_id": run_id,
            "categories": config["categories"],
            "topics": len(catalog),
            "test_accessed": False,
        },
    )
    csv_rows(
        root / "leaderboard.csv",
        [
            dict(
                method=METHOD,
                run_id=run_id,
                **{
                    k: v
                    for k, v in m.items()
                    if k
                    not in [
                        "grid_selected",
                        "most_frequent_keyphrases",
                        "provenance",
                        "fit_provenance",
                    ]
                },
            )
            for m in category_metrics
        ],
    )
    atomic_json(
        root / "completion.json",
        {
            "status": "pilot_complete_stop_for_user_review",
            "run_id": run_id,
            "categories": config["categories"],
            "review": str(root / "review/review.html"),
            "catalog": str(root / "topic_catalog.csv"),
            "no_other_category_fitted": True,
        },
    )
    # Seal portable and report files, excluding transient runtime/JIT/cache payloads.
    atomic_json(
        root / "output_checksums.json",
        {
            str(p.relative_to(root)): digest(p)
            for p in root.rglob("*")
            if p.is_file()
            and not any(
                part in ["runtime", "numba_cache", "phrase_cache"]
                for part in p.relative_to(root).parts
            )
            and p.name != "output_checksums.json"
        },
    )
    print(
        json.dumps(
            {
                "stage": "pilot_complete",
                "run": str(root),
                "topics": len(catalog),
                "review": str(root / "review/review.html"),
            }
        ),
        flush=True,
    )
    return metrics
