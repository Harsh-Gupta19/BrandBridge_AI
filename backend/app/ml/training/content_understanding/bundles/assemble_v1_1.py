"""Assemble bundles v1.1 (D201, D202) from the verified v1 bundles, locally.

    python -m app.ml.training.content_understanding.bundles.assemble_v1_1 \
        [--v1 ../data/content_understanding/bundles_v1] \
        [--out ../data/content_understanding/bundles_v1_1] [--drive "<Drive>/bundles_v1_1"]
    python -m app.ml.training.content_understanding.bundles.assemble_v1_1 \
        --document ../docs/ml/content-understanding/bundles_v1_1.md

- output01: C1 alone: the v1 C1 files unchanged (LoRA adapter + heads + label maps), on the pinned
  base e5 referenced by hash (weights not bundled). The loader applies the LoRA update at load
  time in plain PyTorch, so neither building nor loading needs peft (D202). Category = S2 (the
  parent of C1's subcategory) with the calibrated marginal as confidence: temperature = the
  subcategory T, τ_category from the approved v1.1 addendum. A leaves output01. New manifest and
  bundle_id.
- commercial_intent, language: the v1 files unchanged (byte-identical), under a v1.1 manifest that
  names the v1 bundle it repeats (same bundle_id: the content is the same).

Neither building nor using the bundles needs peft. Every v1 file is checked first.
"""

import argparse
import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ml.training.content_understanding import CONFIG_DIR
from app.ml.training.content_understanding.bundles.assemble import LOCAL, RECORD, read_sums
from app.ml.training.content_understanding.bundles.predict import (
    ADDENDUM,
    BUNDLE_KIND,
    BUNDLE_KIND_V1_1,
    S2_RULE,
    addendum_sha256,
    sha256,
    verify_bundle,
)

NAMES = ("output01", "commercial_intent", "language")
C1_DIMS = ("subcategory", "subject_tags", "editorial_format", "intent")


def _files(root: Path, paths: list[Path]) -> dict[str, str]:
    out = {}
    for p in paths:
        for f in sorted([p] if p.is_file() else
                        [q for q in p.rglob("*") if q.is_file() and not q.name.startswith(".")]):
            out[str(f.relative_to(root))] = sha256(f)
    return out


def _sums(folder: Path, skip: tuple[str, ...] = ()) -> None:
    files = sorted(p for p in folder.rglob("*") if p.is_file() and p != folder / "SHA256SUMS"
                   and not p.name.startswith(".") and str(p.relative_to(folder)) not in skip)
    (folder / "SHA256SUMS").write_text(
        "".join(f"{sha256(p)}  {p.relative_to(folder)}\n" for p in files))


def build_output01(v1: Path, out: Path) -> dict[str, Any]:
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR
    from app.ml.training.content_understanding.taxonomy import TAXONOMY_SHA256

    src, root = v1 / "output01", out / "output01"
    m1 = verify_bundle(src)
    root.mkdir(parents=True)
    comps = []
    shutil.copytree(src / "preprocess_v2", root / "preprocess_v2")
    comps.append({"name": "preprocess_v2", "role": "as v1 (the hashtag prior table is unused "
                  "without A)", "files": _files(root, [root / "preprocess_v2"])})
    shutil.copytree(src / "c1", root / "c1", ignore=shutil.ignore_patterns(".*"))
    c1_files = _files(root, [root / "c1"])
    v1_c1 = next(c for c in m1["components"] if c["name"] == "c1")["files"]
    if c1_files != v1_c1:
        raise RuntimeError("output01/c1 differs from v1")
    comps.append({"name": "c1", "role": "C1 6965d8b6: LoRA adapter + heads + label maps (+ its "
                  "SHA256SUMS), unchanged from v1; the LoRA update is applied at load time in "
                  "plain PyTorch (no peft)", "files": c1_files})
    add = json.loads((CONFIG_DIR / ADDENDUM).read_text())
    if not add["status"].startswith("APPROVED"):
        raise RuntimeError("the v1.1 addendum is not approved")
    cal1 = json.loads((src / "calibration.json").read_text())["dimensions"]
    tau_cat = add["follow_up_D200"]["S2_category"]["tau_90pct_coverage"]["final"]
    cal = {
        "category": {"system": "S2", "component": "C1", "rule": S2_RULE,
                     "derived_from": "subcategory", "labels": cal1["category"]["labels"],
                     "temperature": cal1["subcategory"]["temperature"], "tau": tau_cat,
                     "run_id": cal1["subcategory"]["run_id"], "rules_kept": [],
                     "decisions": "D199, D200, D201"},
        "subcategory": cal1["subcategory"], "intent": cal1["intent"],
    }
    (root / "calibration.json").write_text(json.dumps({"dimensions": cal}, indent=1) + "\n")
    comps.append({"name": "calibration", "role": "T and τ: subcategory and intent as v1; category "
                  "S2 (subcategory T, τ_category from the v1.1 addendum)",
                  "files": _files(root, [root / "calibration.json"])})
    shutil.copy2(src / "d141_rules.json", root / "d141_rules.json")
    comps.append({"name": "d141_rules", "role": "as v1", "files": _files(root, [root / "d141_rules.json"])})
    (root / "selection_record").mkdir()
    shutil.copy2(RECORD, root / "selection_record" / RECORD.name)
    shutil.copy2(CONFIG_DIR / ADDENDUM, root / "selection_record" / ADDENDUM)
    comps.append({"name": "selection_record", "role": "record v1 + the approved v1.1 addendum",
                  "files": _files(root, [root / "selection_record"])})
    shutil.copy2(src / "base_encoder_reference.json", root / "base_encoder_reference.json")
    comps.append({"name": "base_encoder", "role": "pinned multilingual-e5-small reference (weights "
                  "not copied: the loader verifies the local pinned folder and adds the LoRA update)",
                  "files": _files(root, [root / "base_encoder_reference.json"])})
    content_id = hashlib.sha256(json.dumps(comps, sort_keys=True).encode()).hexdigest()
    manifest = {
        "kind": BUNDLE_KIND_V1_1, "version": "v1.1", "name": "output01", "bundle_id": content_id,
        "note": "OUTPUT01 = C1 alone (D201); register as ONE model_version. Category via S2.",
        "dimensions": ["category", *C1_DIMS],
        "component_of": {d: "C1" for d in ["category", *C1_DIMS]},
        "category_rule": {"rule": S2_RULE, "derived_from": "subcategory",
                          "confidence": "calibrated subcategory mass over the parent's children",
                          "temperature": cal["category"]["temperature"], "tau": tau_cat},
        "record_sha256": TR.RECORD_SHA256, "addendum_sha256": addendum_sha256(),
        "taxonomy_sha256": TAXONOMY_SHA256, "base_encoder": m1["base_encoder"],
        "c1_loading": {"lora": "applied at load time in plain PyTorch: W + (lora_alpha / r)·B·A on "
                       "the target modules", "needs": {"transformers": True, "peft": False}},
        "replaces": {"bundle": "v1 output01", "bundle_id": m1["bundle_id"]},
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"), "registered": False,
        "components": comps,
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    _sums(root)
    return manifest


def build_unchanged(name: str, v1: Path, out: Path) -> dict[str, Any]:
    src, root = v1 / name, out / name
    m1 = verify_bundle(src)
    shutil.copytree(src, root, ignore=shutil.ignore_patterns(".*", "manifest.json", "SHA256SUMS"))
    for comp in m1["components"]:  # byte-identical to v1
        for f, digest in comp["files"].items():
            if sha256(root / f) != digest:
                raise RuntimeError(f"{name}/{f} differs from v1")
    manifest = {**{k: v for k, v in m1.items() if k not in ("kind", "created_at")},
                "kind": BUNDLE_KIND_V1_1, "version": "v1.1",
                "note": m1["note"] + " Unchanged from v1 (same files).",
                "unchanged_from_v1": {"bundle_id": m1["bundle_id"],
                                      "manifest_sha256": sha256(src / "manifest.json"),
                                      "sha256sums_sha256": sha256(src / "SHA256SUMS")},
                "addendum_sha256": addendum_sha256(),
                "created_at": datetime.now(UTC).isoformat(timespec="seconds")}
    if m1["kind"] != BUNDLE_KIND:
        raise RuntimeError(f"{name}: v1 bundle expected")
    (root / "manifest.json").write_text(json.dumps(manifest, indent=1, default=float) + "\n")
    _sums(root)
    return manifest


def summary(root: Path) -> dict[str, Any]:
    files = [p for p in root.rglob("*") if p.is_file() and not p.name.startswith(".")]
    m = json.loads((root / "manifest.json").read_text())
    return {"name": m["name"], "bundle_id": m["bundle_id"], "files": len(files),
            "mb": round(sum(p.stat().st_size for p in files) / 1e6, 1),
            "sha256sums": sha256(root / "SHA256SUMS")}


def copy_verified(src: Path, dst: Path) -> None:
    if dst.exists():
        raise FileExistsError(dst)
    shutil.copytree(src, dst)
    for name, digest in read_sums(dst).items():
        if sha256(dst / name) != digest:
            raise RuntimeError(f"copy differs: {dst.name}/{name}")


def document(root: Path, out: Path) -> str:
    """docs/ml/content-understanding/bundles_v1_1.md: ids, hashes, components, checks (no data)."""
    def j(name):
        f = root / name
        return json.loads(f.read_text()) if f.exists() else None

    lines = ["# Bundles v1.1 (D201, D202)", "",
             "OUTPUT01 = C1 alone (LoRA adapter + heads on the pinned base e5; the LoRA update is applied "
             "at load time in plain PyTorch, no peft); category via S2 "
             "(the parent of C1's subcategory, calibrated marginal confidence, τ 0.8301). "
             "commercial_intent and language = the v1 files unchanged under v1.1 manifests. The bundles "
             "live in `data/content_understanding/bundles_v1_1/` and on the private Drive "
             "(`bundles_v1_1/`); only this description is in git. Registered as candidates only in "
             "shadow mode (D203); nothing is activated.", "",
             "Build: `python -m app.ml.training.content_understanding.bundles.assemble_v1_1` "
             "(no peft). Use: `Pipeline.load(<bundles_v1_1>/output01, …/commercial_intent, "
             "…/language, encoder_dir=<pinned e5>)` (transformers + PyTorch, no peft). The pinned e5 "
             "folder supplies the base weights (hash-checked) and the preprocess_v2 tokenizer.", "",
             "## Bundles", "",
             "| Bundle | Dimensions (component) | Files | MB | bundle_id | SHA256SUMS sha256 |",
             "|---|---|---|---|---|---|"]
    for n in NAMES:
        s, m = summary(root / n), json.loads((root / n / "manifest.json").read_text())
        dims = ", ".join(f"{d} ({m['component_of'][d]})" for d in m["dimensions"])
        lines.append(f"| {n} | {dims} | {s['files']} | {s['mb']} | `{s['bundle_id']}` | `{s['sha256sums']}` |")
    m = json.loads((root / "output01" / "manifest.json").read_text())
    lines += ["", "output01 v1.1:", "",
              f"- replaces v1 output01 `{m['replaces']['bundle_id']}`; `c1` files identical to v1; "
              f"LoRA {m['c1_loading']['lora']}; peft not needed",
              f"- category rule `{m['category_rule']['rule']}`: temperature {m['category_rule']['temperature']:.4f} "
              f"(the subcategory T), τ {m['category_rule']['tau']:.4f}",
              f"- record v1 `{m['record_sha256']}` + addendum v1.1 `{m['addendum_sha256']}`",
              "- components: " + "; ".join(f"`{c['name']}` ({len(c['files'])} files)" for c in m["components"]),
              "", "commercial_intent and language v1.1: byte-identical to v1 (same `bundle_id`); the v1.1 "
              "manifest records the v1 manifest and SHA256SUMS hashes (`unchanged_from_v1`).", "",
              "## Checks (validation only, 16,310 posts; the test file is never read)", ""]
    mg = j("check_merged.json")
    if mg:
        lines += ["**Load-time LoRA (plain PyTorch) vs the peft-merged C1** (`check_v1_1 merged`): "
                  f"{mg.get('lora', {}).get('modules', '?')} adapted modules, scale {mg.get('lora', {}).get('scale', '?')}.", "",
                  "| Head | Raw max abs diff | Argmax agreement |", "|---|---|---|"]
        lines += [f"| {h} | {v['raw_max_abs_diff']:.1e} | {v['raw_argmax_agreement']:.0%} |" for h, v in mg["heads"].items()]
        lines += ["", "| Dimension (v1.1 decisions) | Labels | Abstain | Confidence max abs diff |", "|---|---|---|---|"]
        for d, v in mg["decisions"].items():
            lines.append(f"| {d} | {v.get('label_match', v.get('label_sets_match')):.0%} | "
                         f"{v['abstain_match']:.0%} | {v['confidence_max_abs_diff']:.1e} |" if "abstain_match" in v
                         else f"| {d} | {v['label_sets_match']:.0%} | – | – |")
        lines.append("")
    for name, title in (("check_validation.json", "Reproduction (`check_v1_1 validation`)"),
                        ("check_validation_nopeft.json", "Reproduction without peft (`--no-peft`)")):
        r = j(name)
        if not r:
            continue
        env = r["environment"]
        lines += [f"**{title}**: Python {env['python']}, peft loaded: {env['peft_loaded']}, "
                  f"peft importable: {env.get('peft_importable', 'n/a')}; {r['seconds']['per_post_ms_batched']} ms "
                  f"per post batched; peak RSS {r['peak_rss_mb']:.0f} MB.", "",
                  "| Dimension | Component | Posts | Labels | Abstain | Raw max abs diff |", "|---|---|---|---|---|---|"]
        for d, v in r["dimensions"].items():
            lab = v.get("final_label_match", v.get("final_label_sets_match"))
            ab = f"{v['abstain_match']:.0%}" if "abstain_match" in v else "–"
            lines.append(f"| {d} | {v['component']} | {v['posts']:,} | {lab:.0%} | {ab} | {v['raw_max_abs_diff']:.1e} |")
        cat = r["dimensions"]["category"]
        if "reference_posts_from_unmerged_c1" in cat:
            lines += ["", f"Category reference: S2 on the stored C1 subcategory scores; "
                      f"{cat['reference_posts_from_unmerged_c1']} posts without stored scores use the unmerged v1 C1."]
        lines.append("")
    tr = j("check_trace_nopeft.json")
    if tr:
        f = tr["final"]["category"]
        lines += ["**Ghatkopar trace** (synthetic example caption, without peft): category "
                  f"`{f['label']}` from component **{f['component']}** (S2 via subcategory "
                  f"`{tr['category_decide']['subcategory']}`), calibrated confidence "
                  f"{tr['category_decide']['calibrated_confidence']:.3f} ≥ τ {tr['category_decide']['tau']:.4f}.", ""]
    text = "\n".join(lines)
    out.write_text(text)
    return text


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--v1", type=Path, default=LOCAL / "bundles_v1")
    p.add_argument("--out", type=Path, default=LOCAL / "bundles_v1_1")
    p.add_argument("--drive", type=Path, help="also copy the bundles here (private Drive)")
    p.add_argument("--document", type=Path, help="only write the bundles description here")
    a = p.parse_args(argv)
    if a.document:
        document(a.out, a.document)
        return
    if a.out.exists() and any(a.out.iterdir()):
        raise FileExistsError(a.out)
    a.out.mkdir(parents=True, exist_ok=True)
    build_output01(a.v1, a.out)
    for name in ("commercial_intent", "language"):
        build_unchanged(name, a.v1, a.out)
    res = [summary(a.out / n) for n in NAMES]
    for n in NAMES:
        verify_bundle(a.out / n)
    if a.drive:
        for n in NAMES:
            copy_verified(a.out / n, a.drive / n)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
