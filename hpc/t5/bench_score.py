"""Micro-benchmark: the rules and score stages on 10 pinned campaigns, per variant, 3 repeats.

    cd backend
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/bench_score.py [--repeats 3] [--only v3]

Setup (not timed): read-only connection, frozen as_of date, the 10 pinned campaigns with the
smallest sha256(id); each campaign's facts and inputs are loaded once (with the run caches).
Timed per campaign, summed over the 10 campaigns:
  rules  eligibility for every creator (evaluate_all, or the array path with T5_RULES_VEC)
  score  every pair through PairEngine.score, plus what generate-all must build fully under
         T5_EVIDENCE_LAZY: the stored picks (top 200 ELIGIBLE) and the creator-top entries
Variants are cumulative: v0 no flag; v1 T5_BRIEF_ONCE (M1a); v2 + T5_KEYWORD_ONCE (M1c-0);
v3 + T5_EVIDENCE_LAZY (M1c-1); v4 + T5_RULES_VEC (M1c-2, when present). T5_FACTS_ONCE and
T5_INPUTS_ONCE change loading, not these two stages. --rules-detail times each rule function
alone over every pair (v0 code). Writes reports/data/bench_score.json and
figures/bench_score.png. Smoke-grade unless run under the idle profile.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "checks"), str(HERE)]
import instrument  # noqa: E402,F401  (repo root and backend/ on the path)
from common import app_db, frozen_date, load_pin, subset  # noqa: E402

DATA = HERE / "reports" / "data"
FIG = HERE / "figures"
VARIANTS = [
    ("v0", "per pair (no flag)", {}),
    ("v1", "+ brief once (M1a)", {"t5_brief_once": True}),
    ("v2", "+ keyword table (M1c-0)", {"t5_brief_once": True, "t5_keyword_once": True}),
    ("v3", "+ lazy evidence (M1c-1)", {"t5_brief_once": True, "t5_keyword_once": True,
                                       "t5_evidence_lazy": True}),
    ("v4", "+ arrays (M1c-2)", {"t5_brief_once": True, "t5_keyword_once": True,
                                "t5_evidence_lazy": True, "t5_rules_vec": True}),
]
FLAGS = ("t5_brief_once", "t5_keyword_once", "t5_evidence_lazy", "t5_rules_vec")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--campaigns", type=int, default=10)
    p.add_argument("--only", action="append", help="variant keys to run (default all present)")
    p.add_argument("--rules-detail", action="store_true")
    p.add_argument("--label", default="bench_score")
    p.add_argument("--figure-only", action="store_true",
                   help="only draw figures/<label>.png from reports/data/<label>.json")
    a = p.parse_args()
    if a.figure_only:
        figure(json.loads((DATA / f"{a.label}.json").read_text(encoding="utf-8")), a.label)
        return 0
    pin = load_pin()
    with app_db(read_only=True), frozen_date(pin["as_of_date"]):
        from app.core.config import settings
        from app.database.session import SessionLocal
        from app.services import eligibility_v4 as rules
        from app.services import match_storage as storage
        from app.services.discovery import creator_top_key
        from app.services.pair_engine import wanted_intents
        from app.services.pair_scoring import PairScoringService, rank_key

        has_vec = hasattr(settings, "t5_rules_vec") and _vec_available()
        variants = [v for v in VARIANTS if (v[0] != "v4" or has_vec)
                    and (not a.only or v[0] in a.only)]
        db = SessionLocal()
        for f in FLAGS:
            if hasattr(settings, f):
                setattr(settings, f, False)
        service = PairScoringService(db)
        service.use_run_facts_cache()
        service.use_run_inputs_cache()
        t0 = time.perf_counter()
        from datetime import date
        from uuid import UUID

        today = date.fromisoformat(pin["as_of_date"])
        loaded = [service.campaign_inputs(UUID(cid), today=today)
                  for cid in subset(pin, a.campaigns)]
        setup_s = time.perf_counter() - t0
        config, sha = service.config.eligibility, service.config.files["eligibility"].sha256
        table, table_s = None, None
        if has_vec:
            from app.services import creator_table

            t0 = time.perf_counter()
            table = creator_table.build(service._eligibility.run_cache,
                                        service._run_inputs.vectors)
            table_s = time.perf_counter() - t0
        engine = service._engine
        results: dict[str, dict] = {}
        for key, label, flags in variants:
            for f in FLAGS:
                if hasattr(settings, f):
                    setattr(settings, f, bool(flags.get(f)))
            reps = []
            for _ in range(a.repeats):
                rules_s = score_s = full_n = 0.0
                tops = storage.CreatorTops(key=creator_top_key)
                for ld in loaded:
                    campaign = ld.campaign
                    campaign.__dict__.pop("_t5_keyword_hits", None)  # per campaign, as in a run
                    creators = [pi.pair.creator for pi in ld.inputs.values()]
                    t0 = time.perf_counter()
                    if flags.get("t5_rules_vec"):
                        from app.services import creator_table

                        run = creator_table.evaluate_all(table, creators, campaign, config, sha)
                    else:
                        run = rules.evaluate_all(creators, campaign, config, sha)
                    t1 = time.perf_counter()
                    wanted = (wanted_intents(campaign.objective, campaign.brief,
                                             service.config.scoring.intent)
                              if flags.get("t5_brief_once") else None)
                    lazy = bool(flags.get("t5_evidence_lazy"))
                    out = [engine.score(pi, service.config, ld.pool, run_id="bench",
                                        eligibility=run.pairs[cid], wanted=wanted, light=lazy)
                           for cid, pi in ld.inputs.items()]
                    ranked = sorted((r for r in out if r.scored), key=rank_key)

                    def full(r, ld=ld, run=run, wanted=wanted):
                        return engine.score(ld.inputs[r.creator_id], service.config, ld.pool,
                                            run_id="bench", eligibility=run.pairs[r.creator_id],
                                            wanted=wanted)

                    if lazy:
                        picks = storage.campaign_selection(ranked)
                        made = [full(r) for _, r in picks]
                        for r in ranked:
                            item = ("new", r, [])
                            if tops.would_enter(r.creator_id, item):
                                made.append(full(r))
                                tops.add(r.creator_id, ("new", made[-1], []))
                        full_n += len(made)
                    t2 = time.perf_counter()
                    rules_s += t1 - t0
                    score_s += t2 - t1
                reps.append({"rules_s": rules_s, "score_s": score_s, "total_s": rules_s + score_s,
                             "full_results": full_n})
            results[key] = {
                "label": label, "flags": flags, "repeats": reps,
                **{f"{m}_p50": statistics.median(r[m] for r in reps)
                   for m in ("rules_s", "score_s", "total_s")},
                "cv_total": (statistics.stdev(r["total_s"] for r in reps)
                             / statistics.mean(r["total_s"] for r in reps)) if len(reps) > 1
                else None}
            print(key, label, {k: round(v, 3) for k, v in results[key].items()
                               if k.endswith("_p50")}, flush=True)
        for f in FLAGS:  # the rule detail times the per-pair code (v0)
            if hasattr(settings, f):
                setattr(settings, f, False)
        detail = rule_detail(loaded, config, rules) if a.rules_detail else None
        pairs = sum(len(ld.inputs) for ld in loaded)
        base = results.get("v0") or next(iter(results.values()))
        for r in results.values():
            r["speedup_total_vs_v0"] = base["total_s_p50"] / r["total_s_p50"]
            r["speedup_rules_vs_v0"] = base["rules_s_p50"] / r["rules_s_p50"]
            r["speedup_score_vs_v0"] = base["score_s_p50"] / r["score_s_p50"]
        out = {"campaigns": len(loaded), "pairs": pairs, "repeats": a.repeats,
               "setup_s": setup_s, "creator_table_build_s": table_s,
               "creator_table_mb": _table_mb(table) if table is not None else None,
               "variants": results, "rules_detail": detail,
               "hardware": "Intel i5-6300U, 2 physical cores / 4 logical threads, Windows 10"}
        (DATA / f"{a.label}.json").write_text(json.dumps(out, indent=1, default=str) + "\n",
                                              encoding="utf-8")
        try:
            figure(out, a.label)
        except ImportError:  # matplotlib lives in hpc/t5/.venv: make the figure from the JSON
            print("figure: run hpc/t5/.venv/Scripts/python hpc/t5/bench_score.py --figure-only")
        db.close()
    return 0


def rule_detail(loaded, config, rules) -> dict:
    """Each rule function alone over every pair of the campaigns (v0 code), seconds."""
    out = {}
    for code, fn in rules.RULES:
        cfg = config.rules[code]
        t0 = time.perf_counter()
        for ld in loaded:
            ld.campaign.__dict__.pop("_t5_keyword_hits", None)
            for pi in ld.inputs.values():
                fn(pi.pair, cfg)
        out[code] = time.perf_counter() - t0
    return out


def _vec_available() -> bool:
    try:
        from app.services import creator_table  # noqa: F401
    except ImportError:
        return False
    return True


def _table_mb(table) -> float:
    import pickle

    return round(len(pickle.dumps(table)) / 2**20, 3)


def figure(out: dict, label: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    keys = list(out["variants"])
    rules_v = [out["variants"][k]["rules_s_p50"] for k in keys]
    score_v = [out["variants"][k]["score_s_p50"] for k in keys]
    fig, ax = plt.subplots(figsize=(9.5, 0.6 * len(keys) + 1.8), dpi=150)
    y = range(len(keys))
    ax.barh(y, rules_v, color="#f47230", height=0.55, label="rules", edgecolor="white")
    ax.barh(y, score_v, left=rules_v, color="#7b61ff", height=0.55, label="score",
            edgecolor="white")
    for i, k in enumerate(keys):
        v = out["variants"][k]
        ax.text(rules_v[i] + score_v[i] + 0.2, i,
                f"{v['total_s_p50']:.1f} s  ({v['speedup_total_vs_v0']:.2f}×)", va="center",
                fontsize=7, color="#191919")
    ax.set_yticks(list(y), [f"{k}: {out['variants'][k]['label']}" for k in keys], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel(f"seconds, rules + score over {out['campaigns']} campaigns "
                  f"({out['pairs']:,} pairs), p50 of {out['repeats']} (s)", color="#191919")
    ax.set_title("Rules + score micro-benchmark", color="#191919", fontsize=10, loc="left")
    ax.legend(frameon=False, fontsize=7, loc="lower right")
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.text(0.01, 0.01, out["hardware"], fontsize=6.5, color="#666666")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIG / f"{label}.png")
    plt.close(fig)


if __name__ == "__main__":
    raise SystemExit(main())
