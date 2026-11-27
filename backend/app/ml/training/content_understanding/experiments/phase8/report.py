"""Phase 8 report (docs/ml/content-understanding/phase8_report.md) and Monastery snapshot v5 from
data/content_understanding/phase8/{fewshot_B.json, fewshot_C.json, discovery.json}. Counts,
rates and keywords only — no captions, no post or creator ids."""

import json
from datetime import UTC, datetime

from app.ml.training.content_understanding.experiments.phase3 import ROOT

OUT = ROOT / "data/content_understanding/phase8"
DOCS = ROOT / "docs/ml/content-understanding"
METHODS = ("zero_shot", "prototype", "head_update")


def _r(name: str):
    p = OUT / name
    return json.loads(p.read_text()) if p.exists() else None


def fewshot_section(res: dict) -> list[str]:
    L = [f"## Adding a label back — {res['system']}", ""]
    for dim, d in res["dims"].items():
        full, hid = d["full_retrain_upper_bound"], d["hidden"]
        ks = sorted({int(k) for m in d["methods"].values() for k in m})
        L += [
            f"### {d['label']} ({dim}; {d.get('head', 'C head')}, {d['validation_positives']} validation posts)",
            "",
            f"Without the label: old-label macro-F1 {hid['old_macro']:.4f}. Full retrain (upper "
            f"bound): **AP {full['ap']:.3f}**, F1 {full['f1']:.3f}, old-label macro-F1 {full['old_macro']:.4f}.",
            "",
            "Average precision of the new label (primary; mean ± SD over 5 repeats):",
            "",
            "| Method | " + " | ".join(f"k = {k}" for k in ks) + " |",
            "|---|" + "---|" * len(ks),
        ]
        for m in METHODS:
            cells = []
            for k in ks:
                v = d["methods"].get(m, {}).get(str(k)) or d["methods"].get(m, {}).get(k)
                cells.append(f"{v['ap']['mean']:.3f} ± {v['ap']['sd']:.3f}" if v else "—")
            L.append(f"| {m.replace('_', ' ')} | " + " | ".join(cells) + " |")
        L += ["", "F1 (secondary; subcategory = the method's own decision, tags / format = 2-fold "
              "creator cross-fitted thresholds on validation — optimistic for few-shot) · "
              "interference (old-label macro-F1) · seconds per fit:", "",
              "| Method | " + " | ".join(f"k = {k}" for k in ks) + " |", "|---|" + "---|" * len(ks)]  # fmt: skip
        for m in METHODS:
            cells = []
            for k in ks:
                v = d["methods"].get(m, {}).get(str(k)) or d["methods"].get(m, {}).get(k)
                cells.append(
                    f"F1 {v['f1']['mean']:.3f} · old {v['old_macro']['mean']:.4f} · {v['seconds']['mean']:.1f}s"
                    if v
                    else "—"
                )
            L.append(f"| {m.replace('_', ' ')} | " + " | ".join(cells) + " |")
        L.append("")
    return L


def discovery_section(dis: dict) -> list[str]:
    L = ["## Discovery", "", "### Simulated: do the hidden labels form a cluster? (hidden-label B models)", "",
         "| Hidden label | Pool posts | Label posts in validation | Pool coverage | Clusters | Noise share | Best cluster purity | Recall | Size |",
         "|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for v in dis["simulated"].values():
        b = v["best_cluster"]
        L.append(f"| {v['label']} | {v['pool_posts']} | {v['label_posts_in_validation']} | {v['pool_coverage']:.2f} | "
                 f"{v['clusters']} | {v['noise_share']:.2f} | {b['purity']:.2f} | {b['recall']:.2f} | {b['size']} |")  # fmt: skip
    real = dis["real"]
    L += ["", f"### Real: candidate topics (full B subcategory model; pool {real['pool_posts']} posts, "
          f"noise share {real['noise_share']:.2f})", "",
          "Counts and keywords only (words used by ≥ 5 creators); example texts are on the private Drive.", "",
          "| Cluster | Posts | Creators | Top predicted subcategory | YouTube share | Keywords |", "|---|---|---|---|---|---|"]  # fmt: skip
    keep = [c for c in real["clusters"] if c["posts"] >= 15 and c["creators"] >= 5]
    L.insert(
        len(L) - 2,
        f"Only clusters meeting the lifecycle threshold (≥ 15 posts from ≥ 5 creators, "
        f"`label_lifecycle.md`) are listed: {len(keep)} of {len(real['clusters'])}; the others come "
        "from 1–4 creators (style, not topic) and are counted only.",
    )
    L.insert(len(L) - 2, "")
    for c in keep:
        L.append(
            f"| {c['cluster']} | {c['posts']} | {c['creators']} | {c['top_predicted_subcategory']} | "
            f"{c['platform_share_youtube']:.2f} | {', '.join(c['keywords'])} |"
        )
    rd = dis.get("rediscovery")
    L += ["", "### Staged subject-tag candidates rediscovered", ""]
    if rd:
        L.append(
            f"{rd['rediscovered']} of {rd['candidates']} candidates rediscovered (all of a "
            f"candidate's words among one cluster's keywords): {', '.join(rd['matches']) or 'none'}."
        )
    else:
        L.append(
            "**Pending — rerun when the database is up (Phase 10, D159).** The list of the 26 "
            "staged subject tags was not found in the repository, `.local/` or the post-freeze "
            "dump; `discovery.py --candidates <list.json>` reruns the check."
        )
    return L + [""]


def balanced_section(bal: dict, plain: dict) -> list[str]:
    """Addendum (D166): balanced vs plain subcategory head update, B and C."""
    L = ["## Addendum (Phase 9, D166) — balanced head update for the new subcategory", "",
         "The plain head update ranked the new subcategory well (AP) but almost never predicted it "
         "(F1 near 0). Balanced: sqrt-inverse-frequency class weights as before, then the k new rows "
         "are rescaled so the new class's total training weight equals the average class's. Same "
         "examples, k and 5 repeats. Not a selection input.", "",
         "| System | Method | " + " | ".join(f"k = {k}" for k in (5, 10, 20, 50, 100)) + " |",
         "|---|---|" + "---|" * 5]  # fmt: skip
    for sys_name, res in bal["systems"].items():
        old = (plain.get(sys_name) or {}).get("dims", {}).get("subcategory", {}).get("methods", {})
        for label, m in (
            ("plain", old.get("head_update", {})),
            ("balanced", res["methods"]["head_update_balanced"]),
        ):
            for metric in ("ap", "f1"):
                cells = [f"{m[str(k)][metric]['mean']:.3f} ± {m[str(k)][metric]['sd']:.3f}" if str(k) in m else "—"
                         for k in (5, 10, 20, 50, 100)]  # fmt: skip
                L.append(f"| {sys_name} | {label} {metric.upper()} | " + " | ".join(cells) + " |")
        bm = res["methods"]["head_update_balanced"]
        L.append(f"| {sys_name} | balanced old-label macro-F1 | "
                 + " | ".join(f"{bm[str(k)]['old_macro']['mean']:.4f}" for k in (5, 10, 20, 50, 100)) + " |")  # fmt: skip
    return L + [""]


def main() -> None:
    b, c, dis = _r("fewshot_B.json"), _r("fewshot_C.json"), _r("discovery.json")
    L = ["# Phase 8 — extensibility (validation)", "",
         "Held-out labels: `food_and_cooking__restaurants_and_eating_out` (subcategory), "
         "`street_food` (tag), `comparison` (format). Hidden from training (subcategory → its "
         "parent's `_other`; tag / format removed), validation keeps its gold. Added back with k "
         "examples from k distinct creators (5 repeats): zero-shot (definition, k = 0), prototype "
         "(subcategory: nearest class mean among the predicted category's children), head update on "
         "stored vectors, full retrain (upper bound = the existing model). Primary: average precision "
         "of the new label (threshold-free); F1 secondary. Label lifecycle and versioning: "
         "[label_lifecycle.md](label_lifecycle.md).", ""]  # fmt: skip
    if b:
        L += fewshot_section(b)
    L += (
        fewshot_section(c)
        if c
        else [
            "## Adding a label back — C",
            "",
            "Pending: the C-p8 GPU run and the vector extraction.",
            "",
        ]
    )
    if dis:
        L += discovery_section(dis)
    bal = _r("balanced_head_update.json")
    if bal:
        L += balanced_section(bal, {"B": b, "C": c})
    (DOCS / "phase8_report.md").write_text("\n".join(L))
    snap = {"name": "monastery_snapshot_v5", "phase": 8, "generated_at": datetime.now(UTC).isoformat(),
            "split": "validation (the test file is never read)",
            "notes": ["Counts, rates and keywords only; no captions or ids."],
            "fewshot_ap": {sys["system"]: {d: {m: {k: v["ap"]["mean"] for k, v in ks.items()}
                                               for m, ks in x["methods"].items()} | {"full": x["full_retrain_upper_bound"]["ap"]}
                                           for d, x in sys["dims"].items()} for sys in (b, c) if sys},
            "discovery_simulated": dis["simulated"] if dis else None,
            "discovery_real_clusters": len(dis["real"]["clusters"]) if dis else None}  # fmt: skip
    (DOCS / "monastery_snapshot_v5.json").write_text(
        json.dumps(snap, indent=1, default=float) + "\n"
    )
    print(json.dumps({"report": str(DOCS / "phase8_report.md")}))


if __name__ == "__main__":
    main()
