"""Phase 9 one-time test report and Monastery snapshot v6 (aggregates only).

    python -m app.ml.training.content_understanding.experiments.phase9.report

Reads the local copies of the three result files (Colab test run, production reference,
post-test diagnostics), checks they belong to the approved record and to the finished run, and
writes docs/ml/content-understanding/phase9_test_report.md and monastery_snapshot_v6.json.
No captions, ids, handles or per-post rows.
"""

import hashlib
import json
from datetime import UTC, datetime

from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, PRIMARY
from app.ml.training.content_understanding.experiments.phase3 import ROOT
from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

LOCAL = ROOT / "data/content_understanding"
DOCS = ROOT / "docs/ml/content-understanding"
TEST_COMMIT = "747064b"
REFERENCE_FIX_COMMIT = "07932ae"
SIGNIFICANT = "†"


def load() -> tuple[dict, dict, dict, dict]:
    rt = LOCAL / "runs_test"
    done = json.loads((rt / "TEST_RUN_DONE.json").read_text())
    m_bytes = (rt / "metrics_test.json").read_bytes()
    if done["record_sha256"] != TR.RECORD_SHA256:
        raise SystemExit("the test run used another record")
    if hashlib.sha256(m_bytes).hexdigest() != done["metrics_sha256"]:
        raise SystemExit("metrics_test.json differs from the finished run")
    ref = json.loads((LOCAL / "runs_test_reference/metrics_reference_test.json").read_text())
    diag = json.loads((LOCAL / "runs_test_diagnostics/diagnostics_test.json").read_text())
    unclear = LOCAL / "runs_test_diagnostics/diagnostics_unclear.json"  # copied from Drive
    if unclear.exists():
        u = json.loads(unclear.read_text())
        if u["record_sha256"] != TR.RECORD_SHA256:
            raise SystemExit("diagnostics_unclear.json belongs to another record")
        if u["label_batch_26nov"]["ids_sha256"] != diag["label_batch_26nov"]["ids_sha256"]:
            raise SystemExit("the Colab step used another 26 Nov batch id list")
        diag["category_unclear_abstain"] = u["category_unclear_abstain"]
    for x in (ref, diag):
        if x["record_sha256"] != TR.RECORD_SHA256:
            raise SystemExit("a result file belongs to another record")
    started = json.loads((rt / "TEST_RUN_STARTED.json").read_text())
    markers = {"started": started, "done": done}
    return json.loads(m_bytes), ref, diag, markers


def f3(x: float) -> str:
    return f"{x:.3f}"


def ci(c: list[float]) -> str:
    return f"[{c[0]:.3f}, {c[1]:.3f}]"


def sci(c: list[float]) -> str:
    return f"[{c[0]:+.3f}, {c[1]:+.3f}]"


def d3(p: dict) -> str:
    mark = SIGNIFICANT if p["significant"] else ""
    return f"{p['diff']:+.3f}{mark} {sci(p['ci95'])}"


def validation_primary(rec: dict, dim: str, name: str) -> float:
    return next(x["primary"] for x in rec["systems"][dim] if x["name"] == name)


def headline(m: dict, ref: dict) -> tuple[list[str], int]:
    L = [
        "| Dimension | Metric | Chosen | Validation | Test [95% CI] | Production today* | "
        "Chosen − production [95% CI] |",
        "|---|---|---|---|---|---|---|",
    ]
    rec = TR.locked_record()
    better = 0
    for dim in DIMENSIONS:
        d = m["dimensions"][dim]
        ch = d["chosen"]
        s = d["systems"][ch]["pooled"]
        r = ref["dimensions"][dim]
        p = r["paired_chosen_minus_production"]["pooled"]
        better += p["significant"] and p["diff"] > 0
        L.append(
            f"| {dim} | {PRIMARY[dim]} | {ch} | {f3(validation_primary(rec, dim, ch))} | "
            f"**{f3(s['value'])}** {ci(s['ci95'])} | {f3(r['pooled']['value'])} | {d3(p)} |"
        )
    return L, better


def platform_table(m: dict, ref: dict) -> list[str]:
    L = [
        "| Dimension | Chosen: Instagram | YouTube | Platform mean | Real Instagram (posts / "
        "creators) | Production: Instagram | YouTube | Real Instagram |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for dim in DIMENSIONS:
        d = m["dimensions"][dim]
        s = d["systems"][d["chosen"]]
        r = ref["dimensions"][dim]
        ri = s["real_instagram"]
        L.append(
            f"| {dim} | {f3(s['instagram']['value'])} | {f3(s['youtube']['value'])} | "
            f"{f3(s['platform_mean']['value'])} | {f3(ri['value'])} {ci(ri['ci95'])} "
            f"({ri['posts']} / {ri['creators']}) | {f3(r['instagram']['value'])} | "
            f"{f3(r['youtube']['value'])} | {f3(r['real_instagram']['value'])} |"
        )
    return L


def systems_table(m: dict) -> list[str]:
    L = []
    for dim in DIMENSIONS:
        d = m["dimensions"][dim]
        L += [
            f"**{dim}** (chosen: {d['chosen']}, {d['posts']:,} posts)",
            "",
            "| System | Test pooled [95% CI] | Instagram | YouTube | Chosen − system [95% CI] |",
            "|---|---|---|---|---|",
        ]
        for name, s in d["systems"].items():
            p = d["paired_chosen_minus"].get(name)
            diff = d3(p["pooled"]) if p else ("—" if name == d["chosen"] else "reference")
            L.append(
                f"| {name} | {f3(s['pooled']['value'])} {ci(s['pooled']['ci95'])} | "
                f"{f3(s['instagram']['value'])} | {f3(s['youtube']['value'])} | {diff} |"
            )
        L.append("")
    return L


def seeds_table(m: dict) -> list[str]:
    L = [
        "| Dimension | Seed 13 (deployed) | Seed 14 | Seed 15 | Mean ± SD |",
        "|---|---|---|---|---|",
    ]
    for dim in DIMENSIONS:
        c = m["dimensions"][dim].get("c1_seeds")
        if not c:
            continue
        ps = c["per_seed"]
        L.append(
            f"| {dim} | {f3(ps['13'])} | {f3(ps['14'])} | {f3(ps['15'])} | "
            f"{f3(c['mean'])} ± {f3(c['sd'])} |"
        )
    return L


def abstain_table(m: dict) -> list[str]:
    L = [
        "| Dimension | τ (validation) | Coverage (target 0.90) | Error, all posts | "
        "Error, kept posts |",
        "|---|---|---|---|---|",
    ]
    for dim, a in m["abstain"].items():
        L.append(
            f"| {dim} | {a['tau']:.3f} | {a['coverage']:.3f} | {a['error_all']:.3f} | "
            f"{a['error_covered']:.3f} |"
        )
    return L


def slice_table(x: dict) -> list[str]:
    L = [
        "| Split | Slice | Posts | Creators | A | C1 | C1 − A [95% CI] |",
        "|---|---|---|---|---|---|---|",
    ]
    names = {
        "sl_platform": "platform",
        "sl_platform_provenance": "platform × provenance",
        "sl_label_source": "label source",
        "sl_label_batch": "test label batch",
    }
    for split in ("validation", "test"):
        rows = [("all", "all", x[split]["all"])]
        for col, nice in names.items():
            for k, v in x[split].get(col, {}).items():
                rows.append((nice, k, v))
        for nice, k, v in rows:
            if "A" not in v:
                L.append(f"| {split} | {nice}: {k} | {v['posts']} | — | — | — | too few |")
                continue
            mark = SIGNIFICANT if v["significant"] else ""
            L.append(
                f"| {split} | {nice}: {k} | {v['posts']:,} | {v['creators']} | {f3(v['A'])} | "
                f"{f3(v['C1'])} | {v['C1_minus_A']:+.3f}{mark} {sci(v['C1_minus_A_ci95'])} |"
            )
    return L


def profiles_table(p: dict) -> list[str]:
    s = p["summary"]
    L = ["| Measure | Value [95% CI] |", "|---|---|"]
    for k, nice in (
        ("top1", "Top-1 category matches the label-based profile"),
        ("top2", "Top-1 within the label-based top-2"),
        ("jaccard", "Top-3 category Jaccard"),
        ("share_mae", "Category-share MAE"),
        ("share_js", "Category-share Jensen–Shannon"),
        ("lang_mae", "Language-share MAE"),
        ("sponsored_mae", "Sponsored-share MAE"),
    ):
        L.append(f"| {nice} | {f3(s[k]['value'])} {ci(s[k]['ci95'])} |")
    for k, nice in (
        ("category_fit", "Category-fit decision"),
        ("r4_language", "Language-fit decision (R4)"),
        ("sponsored_heavy", "Sponsored-heavy flag"),
    ):
        L.append(
            f"| {nice} | agreement {f3(s[k]['agreement'])}, κ {f3(s[k]['kappa'])} "
            f"({s[k]['decisions']:,} decisions) |"
        )
    return L


def build(m: dict, ref: dict, diag: dict, markers: dict) -> tuple[str, dict]:
    head, better = headline(m, ref)
    g = m["gate_unclear"]
    un = diag.get("category_unclear_abstain")
    cat = diag["slices"]["category"]
    com = diag["slices"]["commercial_intent"]
    bt = cat["test"]["sl_label_batch"]
    iu = m["abstain"]["intent"]["intent_unclear"]
    prof = m["creator_profiles"]
    L = [
        "# Phase 9: one-time test results",
        "",
        "Research only (see [PLAN.md](PLAN.md)). Aggregates only: no captions, ids or handles. "
        f"Selection record v1 (SHA-256 `{TR.RECORD_SHA256}`, D172) stands: **no re-selection "
        "after the test** (protocol §8). Every number below is a test result measured once.",
        "",
        "## Run",
        "",
        f"- Colab test run at `{TEST_COMMIT}`: started {markers['started'].get('at', '')}, "
        f"finished {markers['done']['finished_at']}; one run, no resume, no rerun. "
        f"Metrics file SHA-256 `{markers['done']['metrics_sha256']}`.",
        f"- Checks before scoring: preprocess identical on {m['checks']['preprocess']['posts']} "
        f"validation posts; hashtag prior max diff {m['checks']['prior']['max_abs_diff']}; "
        f"test embeddings vs stored vectors min cosine {m['checks']['embedding']['min_cosine']:.5f}.",
        f"- Test: {m['coverage']['test_posts']:,} posts, {m['coverage']['test_creators']} "
        f"creators, {m['coverage']['real_instagram_posts']} real (public) Instagram posts. "
        f"Paired creator bootstrap, {m['n_boot']:,} resamples; {SIGNIFICANT} = 95% CI excludes 0.",
        f"- Production today (Output01/02/03 unchanged) scored locally after the Colab run, "
        f"locked to the same record (completed rows: Output01 {ref['completed_rows']['01']:,}, "
        f"Output02 {ref['completed_rows']['02']:,}, Output03 {ref['completed_rows']['03']:,}). "
        f"Its first attempt stopped on a script bug before writing anything; fixed in "
        f"`{REFERENCE_FIX_COMMIT}` (D173) and rerun.",
        "",
        "## Headline",
        "",
        f"The chosen systems are **significantly better than production today on {better} of 7 "
        "dimensions**, even though production's models may have seen some test posts in "
        "training (possible overlap, which can only flatter production). The exception is "
        "category, where the chosen system (A) is significantly behind production.",
        "",
        *head,
        "",
        "\\*Production today: possible overlap with its training data; a reference, never a "
        "candidate.",
        "",
        "**Label-noise note (D147).** Single coder who saw a model's suggestion; about half of the "
        "sampled validation errors on the weak heads were coded as label problems. Test labels "
        "carry the same noise, so small differences should be read with care.",
        "",
        f"**Real-Instagram caveat.** Only {m['coverage']['real_instagram_posts']} real Instagram "
        "test posts from 17 creators; their intervals are wide and category is 0.43–0.46 for every "
        "system, production included. Most Instagram test posts are synthetic.",
        "",
        "## Per platform and real Instagram",
        "",
        *platform_table(m, ref),
        "",
        "## Every system on test",
        "",
        "B0 and Z are references fixed before the test (`phase9_test_references_v1.json`).",
        "",
        *systems_table(m),
        "## C1 seeds",
        "",
        "Seed 13 is the deployed bundle; seeds 14 and 15 use their own validation-fitted "
        "tag / format rules.",
        "",
        *seeds_table(m),
        "",
        "## Abstain",
        "",
        *abstain_table(m),
        "",
        f"Intent `unclear` ({iu['posts']} test posts, not a class): the chosen system abstains on "
        f"{iu['abstain_rate']:.1%} of them, and wrongly abstains on "
        f"{iu['false_abstain_rate_on_other_intent_posts']:.1%} of posts with another intent.",
        "",
    ]
    if un:
        cmp_ = un["comparison_abstain_rate"]
        L += [
            f"Category `unclear` ({un['posts']} test posts, not a class): the chosen system (A, "
            f"τ = {un['tau']:.3f}) abstains on **{un['abstain']} of {un['posts']} "
            f"({un['abstain_rate']:.1%})** (Instagram {un['per_platform']['instagram']['abstain']}"
            f" / {un['per_platform']['instagram']['posts']}, YouTube "
            f"{un['per_platform']['youtube']['abstain']} / {un['per_platform']['youtube']['posts']}"
            f"), against (unweighted post counts) {cmp_['all_labelled_test_posts']['abstain_rate']:.1%} of all labelled "
            f"test posts and {cmp_['labelled_26nov_batch_posts']['abstain_rate']:.1%} of the "
            f"labelled posts from the same 26 Nov batch. Scored by refitting A exactly as in the "
            f"test run (stored test scores reproduced, max diff "
            f"{un['reproduction_max_abs_diff']:.1e}).",
            "",
        ]
    L += [
        "## Category `unclear` gate",
        "",
        f"The rule gate (no letters after cleanup) fired on {g['fired']} of {g['test_posts']:,} "
        f"test posts: precision {g['precision']:.3f}, recall {g['recall']:.3f} "
        f"({g['true_positives']} of {g['gold_unclear']}; {g['per_platform']['youtube']['gold_unclear']}"
        f" of the {g['gold_unclear']} are YouTube). The label exists only in the 26 Nov test batch "
        "(train 0, validation 0), so the gate could not be tuned; as a rule it catches almost "
        "nothing.",
        "",
        "## Creator level (test creators)",
        "",
        f"{prof['test_creators']} test creators, method {prof['method']}: profiles from the chosen "
        "systems' predictions vs the same profiles from the labels.",
        "",
        *profiles_table(prof),
        "",
        "## Diagnostics: category and commercial intent, A vs C1 (no selection change, D174)",
        "",
        "Same decisions as the test run (M4 rules for commercial; temperature). Test label "
        f"batch: `ai_26nov` = the {diag['label_batch_26nov']['posts']:,} test posts saved on "
        "26 Nov (batches T001–T005), `ai_earlier` = earlier AI labels, `imported` = imported "
        "labels. Validation has no 26 Nov batch.",
        "",
        "**Category**",
        "",
        *slice_table(cat),
        "",
        f"The category drop sits in the 26 Nov batch: A scores {f3(bt['ai_26nov']['A'])} there "
        f"against {f3(bt['ai_earlier']['A'])} (earlier AI labels) and "
        f"{f3(bt['imported']['A'])} (imported), close to validation by label source "
        f"({f3(cat['validation']['sl_label_source']['ai']['A'])} AI, "
        f"{f3(cat['validation']['sl_label_source']['imported']['A'])} imported). C1 is "
        f"significantly ahead only in that batch ({bt['ai_26nov']['C1_minus_A']:+.3f}); on the "
        "earlier labels the two are tied, as on validation.",
        "",
        "**Commercial intent**",
        "",
        *slice_table(com),
        "",
        "The pooled reversal (A ahead on validation, C1 ahead on test) follows the label mix: "
        "C1 is weaker on imported labels and stronger on AI labels in both splits, and imported "
        f"labels are about half of validation but {com['test']['sl_label_source']['imported']['posts'] / com['test']['all']['posts']:.0%} "
        "of test. Within each platform the test difference is not significant.",
        "",
        "## Passed to the follow-up experiment (D175)",
        "",
        "- **A vs C1 for category and commercial intent is not settled on this test set.** It is "
        "passed to the follow-up experiment and will be settled on a fresh labelled test set "
        "(the 15,896 not-yet-annotated test posts), not on this one.",
        "- **The category `unclear` gate becomes abstain-based** in the follow-up (D176).",
        "",
        "## Notes",
        "",
        "- Python 3.12 parity check of the chosen systems (the refit ran on 3.13) is an "
        "integration step (D172, PLAN Phase 10).",
        "- Production today is a reference: possible overlap with its training data.",
        "",
    ]
    snap = {
        "name": "monastery_snapshot_v6",
        "phase": 9,
        "generated_at": datetime.now(UTC).isoformat(),
        "split": "test (one-time run, record v1)",
        "record_sha256": TR.RECORD_SHA256,
        "notes": [
            "Counts, rates and aggregates only; no captions or ids.",
            "Label-noise note (D147); production today = possible overlap.",
        ],
        "headline": {
            dim: {
                "chosen": m["dimensions"][dim]["chosen"],
                "metric": PRIMARY[dim],
                "test": m["dimensions"][dim]["systems"][m["dimensions"][dim]["chosen"]]["pooled"],
                "production": ref["dimensions"][dim]["pooled"],
                "chosen_minus_production": ref["dimensions"][dim]["paired_chosen_minus_production"][
                    "pooled"
                ],
            }
            for dim in DIMENSIONS
        },
        "better_than_production": better,
        "c1_seeds": {d: m["dimensions"][d].get("c1_seeds") for d in DIMENSIONS},
        "abstain": m["abstain"],
        "category_unclear_abstain": un,
        "gate_unclear": {k: g[k] for k in ("gold_unclear", "fired", "precision", "recall")},
        "creator_profiles": prof["summary"],
        "diagnostics": {
            dim: {split: diag["slices"][dim][split]["all"] for split in ("validation", "test")}
            | {"test_label_batch": diag["slices"][dim]["test"]["sl_label_batch"]}
            for dim in diag["slices"]
        },
    }
    return "\n".join(L), snap


def main() -> None:
    m, ref, diag, markers = load()
    text, snap = build(m, ref, diag, markers)
    (DOCS / "phase9_test_report.md").write_text(text)
    (DOCS / "monastery_snapshot_v6.json").write_text(
        json.dumps(snap, indent=1, default=float) + "\n"
    )
    print(json.dumps({"report": str(DOCS / "phase9_test_report.md")}))


if __name__ == "__main__":
    main()
