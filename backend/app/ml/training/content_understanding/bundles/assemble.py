"""Assemble the three bundles of the selected systems (D188), locally, from hashed sources.

    python -m app.ml.training.content_understanding.bundles.assemble \
        --a-components "<Drive>/bundles_v1/a_components" --c1 "<Drive>/runs_p4/bundles/<C1 run>" \
        --out ../data/content_understanding/bundles_v1 [--drive "<Drive>/bundles_v1"]

- output01 (composite, one model_version at integration): A category + C1 6965d8b6
  (subcategory, subject_tags, editorial_format, intent).
- commercial_intent: A + the disclosure rule (C1_disclosure).
- language: A char n-gram + the other-Indic script rule (L_other_indic).

Each bundle: manifest.json (every component, its role and per-file SHA-256), SHA256SUMS over
every file, preprocess_v2 (config + train-learned assets), calibration.json (T, τ) and / or
d141_rules.json (fitted on all validation), the kept rule file, the pinned base encoder reference
(weights are not copied: the loader verifies the local pinned folder) and the selection record.
Every source is checked against its own hash first. Bundles stay local / on the private Drive.
"""

import argparse
import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ml.training.content_understanding import CONFIG_DIR
from app.ml.training.content_understanding.bundles.predict import BUNDLE_KIND, sha256
from app.ml.training.content_understanding.experiments.labels import spec

LOCAL = Path(__file__).resolve().parents[6] / "data/content_understanding"
FEATURES = LOCAL / "features/preprocess_v2"
RECORD = CONFIG_DIR / "phase9_selection_record_v1.json"
PREPROCESS_CONFIG = ("preprocess_v2.json", "link_domains_v1.yaml", "hashtag_stoplist_v1.json")
PREPROCESS_ASSETS = ("unigram_counts_v1.json.gz", "language_hashtags_v1.json",
                     "hashtag_prior_table_v1.json")  # fmt: skip
C1_DIMS = ("subcategory", "subject_tags", "editorial_format", "intent")
BUNDLES: dict[str, dict[str, Any]] = {
    "output01": {"dimensions": ("category", *C1_DIMS), "a": ("category",), "c1": True, "rules": (),
                 "note": "Composite for OUTPUT01: register as ONE model_version at integration."},
    "commercial_intent": {"dimensions": ("commercial_intent",), "a": ("commercial_intent",),
                          "c1": False, "rules": ("commercial",), "note": "A + disclosure rule."},
    "language": {"dimensions": ("language",), "a": ("language",), "c1": False,
                 "rules": ("language",), "note": "A char n-gram + other-Indic script rule."},
}  # fmt: skip


class SourceError(RuntimeError):
    pass


def read_sums(folder: Path) -> dict[str, str]:
    out = {}
    for line in (Path(folder) / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(None, 1)
        out[name] = digest
    return out


def check_sources(a_dir: Path, c1_dir: Path) -> dict[str, Any]:
    """Every source file against its own hash list (A export, C1 bundle, features manifest)."""
    for folder in (a_dir, c1_dir):
        for name, digest in read_sums(folder).items():
            if sha256(folder / name) != digest:
                raise SourceError(f"{folder.name}/{name} differs from its SHA256SUMS")
    report = json.loads((a_dir / "export_report.json").read_text())
    if not report.get("ok"):
        raise SourceError("the A export did not pass its reproduction check")
    feat_sums = read_sums(FEATURES)
    for name in PREPROCESS_ASSETS:
        if sha256(FEATURES / "artifacts" / name) != feat_sums[f"artifacts/{name}"]:
            raise SourceError(f"preprocess asset {name} differs from the features SHA256SUMS")
    return report


def decisions(rec: dict, dims) -> tuple[dict, dict]:
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

    cal, d141 = {}, {}
    for dim in dims:
        sel = rec["selection"][TR.SELECTION]["final"][dim]["system"]
        c = next(x for x in rec["systems"][dim] if x["name"] == sel)
        base = {"system": sel, "component": "C1" if sel == "C1" else "A", "labels": list(spec(dim).labels),
                "run_id": c["run_id"]}  # fmt: skip
        if spec(dim).multi:
            d141[dim] = {**base, "decision_rule": {"rule": c["decision_rule"]["rule"],
                                                   "fitted": c["decision_rule"]["fitted_on_all_validation"]}}  # fmt: skip
        else:
            which = {"commercial_intent": "commercial", "language": "language"}.get(dim)
            cal[dim] = {**base, "temperature": c["calibration"]["temperature"]["final"],
                        "tau": c["calibration"]["tau"]["final"],
                        "rules_kept": rec["rules"][which]["kept"] if which else []}  # fmt: skip
    return cal, d141


def _component(root: Path, name: str, role: str, paths: list[Path]) -> dict:
    files = {}
    for p in paths:
        for f in sorted(
            [p]
            if p.is_file()
            else [q for q in p.rglob("*") if q.is_file() and not q.name.startswith(".")]
        ):
            files[str(f.relative_to(root))] = sha256(f)
    return {"name": name, "role": role, "files": files}


def build(
    name: str, a_dir: Path, c1_dir: Path, out: Path, encoder_ref: Path, export_report: dict
) -> dict:
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR
    from app.ml.training.content_understanding.taxonomy import TAXONOMY_SHA256

    spec_b = BUNDLES[name]
    root = out / name
    if root.exists():
        raise FileExistsError(root)
    root.mkdir(parents=True)
    comps = []
    pre = root / "preprocess_v2"
    pre.mkdir()
    for f in PREPROCESS_CONFIG:
        shutil.copy2(CONFIG_DIR / f, pre / f)
    for f in PREPROCESS_ASSETS:
        shutil.copy2(FEATURES / "artifacts" / f, pre / f)
    comps.append(_component(root, "preprocess_v2", "caption cleanup, typed links, hashtag classes, "
                            "256-token input; train-learned assets (segmenter counts, language tags, hashtag prior)", [pre]))  # fmt: skip
    for dim in spec_b["a"]:
        dst = root / "a" / dim
        shutil.copytree(a_dir / f"a_{dim}", dst, ignore=shutil.ignore_patterns(".*"))
        comps.append(_component(root, f"a_{dim}", f"A model for {dim} (arrays: TF-IDF vocab/idf, scaler, "
                                "logistic regression)", [dst]))  # fmt: skip
    if spec_b["c1"]:
        dst = root / "c1"
        shutil.copytree(c1_dir, dst, ignore=shutil.ignore_patterns(".*"))
        comps.append(
            _component(
                root,
                "c1",
                "C1 6965d8b6: LoRA adapter + heads + label maps (+ its SHA256SUMS)",
                [dst],
            )
        )
    if spec_b["rules"]:
        (root / "rules").mkdir()
        for which in spec_b["rules"]:
            shutil.copy2(
                CONFIG_DIR / f"{which}_rules_v1.yaml", root / "rules" / f"{which}_rules_v1.yaml"
            )
        comps.append(_component(root, "rules", "kept M4 rule file (record v1)", [root / "rules"]))
    rec = json.loads(RECORD.read_text())
    cal, d141 = decisions(rec, spec_b["dimensions"])
    if cal:
        (root / "calibration.json").write_text(json.dumps({"dimensions": cal}, indent=1) + "\n")
        comps.append(_component(root, "calibration", "temperature T and abstain threshold τ (record v1)",
                                [root / "calibration.json"]))  # fmt: skip
    if d141:
        (root / "d141_rules.json").write_text(json.dumps({"dimensions": d141}, indent=1) + "\n")
        comps.append(_component(root, "d141_rules", "multi-label decision rules fitted on all validation (D141)",
                                [root / "d141_rules.json"]))  # fmt: skip
    (root / "selection_record").mkdir()
    shutil.copy2(RECORD, root / "selection_record" / RECORD.name)
    comps.append(
        _component(
            root, "selection_record", "phase9 selection record v1", [root / "selection_record"]
        )
    )
    shutil.copy2(encoder_ref, root / "base_encoder_reference.json")
    comps.append(_component(root, "base_encoder", "pinned multilingual-e5-small reference (weights not copied)",
                            [root / "base_encoder_reference.json"]))  # fmt: skip
    ref = json.loads(encoder_ref.read_text())
    content_id = hashlib.sha256(json.dumps(comps, sort_keys=True).encode()).hexdigest()
    manifest = {
        "kind": BUNDLE_KIND, "name": name, "bundle_id": content_id, "note": spec_b["note"],
        "dimensions": list(spec_b["dimensions"]),
        "component_of": {d: ("C1" if d in C1_DIMS else "A") for d in spec_b["dimensions"]},
        "record_sha256": TR.RECORD_SHA256, "taxonomy_sha256": TAXONOMY_SHA256,
        "base_encoder": {"model_id": ref.get("model_id"), "revision": ref.get("encoder_revision"),
                         "tokenizer_sha256": ref["files"]["tokenizer.json"]["sha256"],
                         "weights_sha256": ref["files"]["model.safetensors"]["sha256"]},
        "a_export": {"platform": {k: export_report["platform"].get(k) for k in ("python", "sklearn", "cpu_model")},
                     "checks": {k: v for k, v in export_report["parts"].items() if k[2:] in spec_b["a"]}},
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "registered": False,
        "components": comps,
    }  # fmt: skip
    (root / "manifest.json").write_text(json.dumps(manifest, indent=1, default=float) + "\n")
    files = sorted(
        p
        for p in root.rglob("*")
        if p.is_file() and p != root / "SHA256SUMS" and not p.name.startswith(".")
    )
    (root / "SHA256SUMS").write_text(
        "".join(f"{sha256(p)}  {p.relative_to(root)}\n" for p in files)
    )
    return {"name": name, "bundle_id": content_id, "files": len(files),
            "mb": round(sum(p.stat().st_size for p in files) / 1e6, 1),
            "sha256sums": sha256(root / "SHA256SUMS")}  # fmt: skip


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--a-components", type=Path)
    p.add_argument("--c1", type=Path)
    p.add_argument("--encoder", type=Path, help="pinned e5 folder (for its reference)")
    p.add_argument("--out", type=Path, default=LOCAL / "bundles_v1")
    p.add_argument("--drive", type=Path, help="also copy the bundles here (private Drive)")
    p.add_argument(
        "--document", type=Path, help="only write the bundles description (markdown) here"
    )
    a = p.parse_args(argv)
    if a.document:
        document(a.out, a.document)
        return
    if not (a.a_components and a.c1 and a.encoder):
        p.error("--a-components, --c1 and --encoder are required to build bundles")
    report = check_sources(a.a_components, a.c1)
    res = [
        build(n, a.a_components, a.c1, a.out, a.encoder / "encoder_reference.json", report)
        for n in BUNDLES
    ]
    if a.drive:
        for r in res:
            dst = a.drive / r["name"]
            if dst.exists():
                raise FileExistsError(dst)
            shutil.copytree(a.out / r["name"], dst)
            for name, digest in read_sums(dst).items():
                if sha256(dst / name) != digest:
                    raise SourceError(f"Drive copy differs: {r['name']}/{name}")
    print(json.dumps(res, indent=1))


SCHEMA = """| Field | Meaning |
|---|---|
| `kind` | `content_understanding_bundle_v1` |
| `name` | `output01`, `commercial_intent` or `language` |
| `bundle_id` | SHA-256 of the component list (every file's SHA-256): the content id |
| `dimensions`, `component_of` | dimensions served and the system per dimension (A or C1) |
| `record_sha256`, `taxonomy_sha256` | selection record v1 and the pinned taxonomy |
| `base_encoder` | pinned multilingual-e5-small: model id, revision, tokenizer and weights SHA-256 (weights not bundled) |
| `a_export` | refit platform and the export's reproduction checks |
| `registered` | always `false` here: registration waits for integration |
| `components[]` | `name`, `role`, `files` {path: SHA-256} for preprocess_v2, a_*, c1, rules, calibration, d141_rules, selection_record, base_encoder |
"""


def document(root: Path, out: Path) -> str:
    """docs/ml/content-understanding/bundles_v1.md: schema, ids, hashes, checks (no data)."""
    lines = ["# Bundles v1 (D187-D190)", "",
             "Selected systems of record v1, packaged for local inference (CPU, no server). The bundles "
             "live in `data/content_understanding/bundles_v1/` and on the private Drive "
             "(`bundles_v1/`); only this description is in git. Not registered as model versions.", "",
             "## Manifest schema", "", SCHEMA, "## Bundles", "",
             "| Bundle | Dimensions | Files | MB | bundle_id | SHA256SUMS sha256 |", "|---|---|---|---|---|---|"]  # fmt: skip
    for name in BUNDLES:
        m = json.loads((root / name / "manifest.json").read_text())
        files = [p for p in (root / name).rglob("*") if p.is_file() and not p.name.startswith(".")]
        mb = sum(p.stat().st_size for p in files) / 1e6
        dims = ", ".join(f"{d} ({m['component_of'][d]})" for d in m["dimensions"])
        lines.append(f"| {name} | {dims} | {len(files)} | {mb:.1f} | `{m['bundle_id']}` | "
                     f"`{sha256(root / name / 'SHA256SUMS')}` |")  # fmt: skip
    lines += ["", "Components per bundle:", ""]
    for name in BUNDLES:
        m = json.loads((root / name / "manifest.json").read_text())
        lines.append(
            f"- **{name}**: "
            + "; ".join(f"`{c['name']}` ({len(c['files'])} files)" for c in m["components"])
        )
    for mode in ("validation", "latency"):
        f = root / f"check_{mode}.json"
        if f.exists():
            lines += ["", f"## Check: {mode}", "", "```json", f.read_text().strip(), "```"]
    text = "\n".join(lines) + "\n"
    out.write_text(text)
    return text


if __name__ == "__main__":
    main()
