"""Select matching trunk+head checkpoints from a frozen run; validation only, no fitting."""

import argparse
import hashlib
import html
import json
import os
import uuid
from pathlib import Path

import numpy as np
import torch

from .annotation_policy import POLICY
from .comparison import (
    probabilities_from_run,
    save_validation_predictions,
    tag_scope_metrics,
)
from .embedding_cache import atomic_json, publish, validate_vectors
from .head_data import load_split
from .head_hierarchy import constrain, predictions
from .head_metrics import multi_metrics, single_metrics, tune_thresholds
from .head_mlp import MultiTaskMLP, mlp_logits
from .head_predict import decode
from .reader import digest, verify_package
from .schema import HEADS
from .val_bootstrap import bootstrap, interval
from .val_io import committed_run, csv_file, seal, verified
from .val_metrics import compute_metrics
from .workflow import subset

PROTOCOL = {
    "version": "public_post_threshold_per_head_v1",
    "population": "public_observable_reference",
    "category_first": True,
    "child_parent": "predictions of the selected category checkpoint; never true/oracle parent",
    "checkpoint_threshold": "fit for each candidate epoch on public-observable validation",
    "head_metric": {
        "category": "fixed14_macro_f1",
        "subcategory": "fixed74_macro_f1",
        "subject_tags": "micro_f1",
        "editorial_format": "fixed16_macro_f1",
        "intent": "fixed7_macro_f1",
    },
    "epoch_tie": "earliest saved epoch",
    "threshold_fit": "per candidate epoch, public-observable only; grid0.05..0.95 highest tie; fallback0.5 below20; format cap2",
    "rare_tag_suppression": False,
    "representation": "each head uses its matching selected checkpoint trunk; unique checkpoints reused across heads",
    "reference": "proxy labels; absence within detailed-finalized is negative for multi-label",
    "selection_optimism": "multiple epochs selected on reused validation; intervals conditional on selected models/thresholds, not selection-adjusted",
    "test_accessed": False,
}


def score_head(h, p, data):
    mask = data["eligible"][h]
    n = int(mask.sum())
    if not n:
        return None
    pred = predictions(p, {}, data["labels"])[h]
    m = (
        multi_metrics(data["y"][h][mask], pred[mask], data["mask"][h][mask])
        if h in ("subject_tags", "editorial_format")
        else single_metrics(data["y"][h][mask], pred[mask], len(data["labels"][h]))
    )
    return m["micro_f1" if h == "subject_tags" else "fixed_macro_f1"]


def choose_epochs(raw_by_epoch, data, available, mode="PUBLIC"):
    """Select public post-threshold metrics, category first; never Test."""
    if mode not in ("PUBLIC", "A", "C", "AC"):
        raise ValueError("unknown aligned selection mode")
    if not all(available.values()):
        raise ValueError("primary head unavailable")
    best, curves = {}, []
    public = np.array(
        [r["record_provenance"] == "PUBLIC_OBSERVABLE" for r in data["rows"]]
    )
    view = subset(data, public)
    if not public.any():
        raise ValueError("public-observable validation is empty")

    def visit(epoch, raw, heads):
        probs = constrain(raw, data["labels"], data["parents"], available, logits=True)
        thresholds, details = tune_thresholds(
            probs, data, available, "public_observable_reference"
        )
        pred = predictions(probs, thresholds, data["labels"])
        for h in heads:
            eligible = view["eligible"][h]
            if not eligible.any():
                raise ValueError("public head unavailable: " + h)
            yh = view["y"][h][eligible]
            ph = pred[h][public][eligible]
            metric = (
                multi_metrics(yh, ph, view["mask"][h][eligible])
                if h in ("subject_tags", "editorial_format")
                else single_metrics(yh, ph, len(data["labels"][h]))
            )
            score = metric["micro_f1" if h == "subject_tags" else "fixed_macro_f1"]
            curves.append(
                {
                    "epoch_zero_based": epoch,
                    "epoch_display": epoch + 1,
                    "head": h,
                    "post_threshold_score": score,
                    "category_epoch_zero_based": best.get("category", {}).get("epoch")
                    if h in ("subcategory", "subject_tags")
                    else None,
                }
            )
            if h not in best or score > best[h]["score"]:
                best[h] = {
                    "epoch": epoch,
                    "score": score,
                    "thresholds": thresholds.get(h),
                    "threshold_details": details,
                }

    for epoch, raw in sorted(raw_by_epoch.items()):
        visit(epoch, raw, ("category", "editorial_format", "intent"))
    cat = raw_by_epoch[best["category"]["epoch"]]["category"]
    for epoch, raw in sorted(raw_by_epoch.items()):
        visit(epoch, {**raw, "category": cat}, ("subcategory", "subject_tags"))
    assembled = {h: raw_by_epoch[best[h]["epoch"]][h] for h in HEADS}
    p = constrain(assembled, data["labels"], data["parents"], available, logits=True)
    return best, p, curves


def hybrid_assembly(raw, selected_epoch, data, available):
    if int(selected_epoch) != 9 or 5 not in raw or 9 not in raw:
        raise ValueError("hybrid requires source epoch10 and saved epoch6")
    best = {h: {"epoch": 5 if h == "intent" else 9, "score": None} for h in HEADS}
    assembled = {h: raw[v["epoch"]][h] for h, v in best.items()}
    return best, constrain(
        assembled, data["labels"], data["parents"], available, logits=True
    )


def epoch_sources(run, data):
    run = Path(run).resolve()
    final, files = committed_run(run)
    binding = json.loads(files["run_binding.json"].read_text())
    if binding.get("annotation_policy") != POLICY or binding["kind"] != "mlp":
        raise ValueError("completed v1.1 MLP required")
    if (
        binding["labels"] != data["labels"]
        or binding["references"]["validation"]["input_order_sha256"]
        != data["reference"]["input_order_sha256"]
    ):
        raise ValueError("source run/data order mismatch")
    if binding["references"]["taxonomy_sha256"] != data["taxonomy_sha256"]:
        raise ValueError("taxonomy source mismatch")
    history = json.loads(files["history.json"].read_text())
    expected = {int(r["epoch"]) for r in history}
    sources = {}
    for manifest in sorted((run / "generations").glob("*/manifest.json")):
        m = json.loads(manifest.read_text())
        if m["status"].get("stage") != "mlp_epochs":
            continue
        if m["binding"] != final["binding"]:
            raise ValueError("epoch generation binding mismatch")
        entries = [
            (name, info)
            for name, info in m["files"].items()
            if name.endswith("/mlp_checkpoint.pt")
        ]
        if len(entries) != 1:
            raise ValueError("epoch checkpoint missing or ambiguous")
        name, info = entries[0]
        p = (run / name).resolve()
        epoch = int(m["status"]["epoch"])
        if not p.is_relative_to(run) or digest(p) != info["sha256"]:
            raise ValueError("epoch checkpoint checksum failure")
        if epoch in sources or epoch not in expected:
            raise ValueError("duplicate/unexpected epoch")
        sources[epoch] = {
            "path": p,
            "sha256": info["sha256"],
            "manifest_sha256": digest(manifest),
        }
    if set(sources) != expected:
        raise ValueError("missing retained epochs; refuse partial selection")
    return sources, files, binding


def write_torch(path, value):
    temp = path.with_name(path.name + ".partial_" + uuid.uuid4().hex)
    path.parent.mkdir(parents=True, exist_ok=True)
    with temp.open("wb") as f:
        torch.save(value, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def cached_logits(epoch, source, data, identity, local, remote):
    remote.mkdir(parents=True, exist_ok=True)
    local.mkdir(parents=True, exist_ok=True)
    name = "epoch_" + str(epoch).zfill(3) + ".npz"
    marker = remote / (name + ".complete.json")
    file = remote / name
    if marker.is_file():
        m = json.loads(marker.read_text())
        if (
            m["identity"] != identity
            or m["checkpoint_sha256"] != source["sha256"]
            or digest(file) != m["sha256"]
        ):
            raise ValueError("epoch logit cache mismatch")
    else:
        state = torch.load(source["path"], map_location="cpu", weights_only=False)
        if int(state["epoch"]) != epoch:
            raise ValueError("checkpoint epoch mismatch")
        model = MultiTaskMLP({h: len(v) for h, v in data["labels"].items()}).eval()
        model.load_state_dict(state["model"])  # current epoch, never best_state
        raw = mlp_logits(model, data["x"], "cpu")
        temp = local / (name + ".partial")
        dest = local / name
        with temp.open("wb") as f:
            np.savez_compressed(f, **raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, dest)
        info = publish(dest, file)
        atomic_json(
            local / marker.name,
            {
                "identity": identity,
                "checkpoint_sha256": source["sha256"],
                "sha256": info["sha256"],
                "epoch": epoch,
            },
        )
        publish(local / marker.name, marker)
    with np.load(file, allow_pickle=False) as saved:
        if set(saved.files) != set(HEADS):
            raise ValueError("logit cache head mismatch")
        raw = {h: saved[h] for h in HEADS}
    for h, a in raw.items():
        if (
            a.dtype != np.float32
            or a.shape != (len(data["rows"]), len(data["labels"][h]))
            or not np.isfinite(a).all()
        ):
            raise ValueError("invalid saved logits")
    return raw


class PerHeadBundle:
    """Encoder-free inference: each head uses its own epoch's complete model."""

    def __init__(self, root):
        root = Path(root).resolve()
        verified(root)
        self.config = json.loads((root / "bundle.json").read_text())
        if self.config["type"] != "matching_trunk_per_head_mlp_v1":
            raise ValueError("wrong bundle type")
        self.models = {}
        c = self.config
        for epoch, info in c["models"].items():
            path = (root / info["file"]).resolve()
            if not path.is_relative_to(root):
                raise ValueError("unsafe model path")
            state = torch.load(path, map_location="cpu", weights_only=False)
            if state["epoch"] != int(epoch):
                raise ValueError("selected model epoch mismatch")
            model = MultiTaskMLP({h: len(v) for h, v in c["labels"].items()}).eval()
            model.load_state_dict(state["state_dict"])
            self.models[int(epoch)] = model

    def predict_embeddings(self, x):
        validate_vectors(np.asarray(x), len(x))
        c = self.config
        outputs = {
            epoch: mlp_logits(model, x, "cpu") for epoch, model in self.models.items()
        }
        raw = {h: outputs[c["heads"][h]["epoch_zero_based"]][h] for h in HEADS}
        p = constrain(
            raw,
            c["labels"],
            {h: np.asarray(v) for h, v in c["parents"].items()},
            c["available"],
            logits=True,
        )
        return {
            "probabilities": p,
            "predictions": predictions(p, c["thresholds"], c["labels"]),
            "labels": decode(p, c["thresholds"], c["labels"]),
        }


def report(root, data, p, contract):
    root.mkdir(parents=True, exist_ok=False)
    allmetrics = compute_metrics(data, p, contract)
    public = compute_metrics(
        data, p, contract, population="public_observable_reference"
    )
    synthetic = np.array([r["record_provenance"] == "SYNTHETIC" for r in data["rows"]])
    atomic_json(root / "metrics_all_validation.json", allmetrics)
    atomic_json(root / "metrics_public_observable.json", public)
    atomic_json(
        root / "metrics_synthetic.json",
        compute_metrics(data, p, contract, row_filter=synthetic),
    )
    mask = np.array(
        [r["record_provenance"] == "PUBLIC_OBSERVABLE" for r in data["rows"]]
    )
    view = subset(data, mask)
    pp = {h: v[mask] for h, v in p.items()}
    ci, rep = bootstrap(view, pp, contract, resamples=1000, seed=42)
    atomic_json(root / "bootstrap_public.json", ci)
    np.savez_compressed(root / "bootstrap_public_replicates.npz", **rep)
    atomic_json(
        root / "tag_scopes_public.json",
        tag_scope_metrics(pp, view, contract["thresholds"]),
    )
    for h in HEADS:
        if public["heads"][h]["per_label"]:
            csv_file(
                root / (h + "_public_labels.csv"),
                public["heads"][h]["per_label"],
                list(public["heads"][h]["per_label"][0]),
            )
    save_validation_predictions(root, p, data, contract["thresholds"])
    seal(
        root,
        {
            "metrics_policy": "v1.1 known-label masks; public primary; see parent binding for selection protocol",
            "test_accessed": False,
        },
    )
    return {"all_validation": allmetrics, "public": public}, ci, rep


def select(package, validation_cache, run, local_root, output_root, *, mode="PUBLIC"):
    if mode not in ("HYBRID", "PUBLIC", "A", "C", "AC"):
        raise ValueError("unknown aligned mode")
    package = Path(package).resolve()
    run = Path(run).resolve()
    output_root = Path(output_root).resolve()
    local_root = Path(local_root).resolve()
    for out in (output_root, local_root):
        if any(
            out.is_relative_to(Path(s).resolve())
            or Path(s).resolve().is_relative_to(out)
            for s in (package, validation_cache, run)
        ):
            raise ValueError("outputs overlap sources")
    verify_package(package)
    tax = json.loads((package / "taxonomy.json").read_text())
    data = load_split(package, validation_cache, "validation", tax)
    data["taxonomy_sha256"] = digest(package / "taxonomy.json")
    sources, files, source_binding = epoch_sources(run, data)
    if (
        source_binding["references"]["validation"]["label_parquet_sha256"]
        != data["reference"]["label_parquet_sha256"]
    ):
        raise ValueError("validation label identity mismatch")
    effective_protocol = {
        **PROTOCOL,
        "mode": mode,
        "rare_tag_suppression": mode in ("C", "AC"),
        "hybrid_override": "epoch10 except intent6; thresholds unchanged; validation-informed decision"
        if mode == "HYBRID"
        else None,
    }
    if mode == "HYBRID":
        effective_protocol.update(
            population="validation-informed fixed hybrid decision",
            checkpoint_threshold=None,
            threshold_fit="unchanged historical epoch10 thresholds; no fitting or selection search",
        )
    selection = json.loads(files["selection.json"].read_text())
    available = {h: v["available"] for h, v in selection["status"].items()}
    identity = {
        "protocol": effective_protocol,
        "mode": mode,
        "package_manifest_sha256": digest(package / "manifest.json"),
        "cache_completion_sha256": digest(Path(validation_cache) / "complete.json"),
        "source_run_pointer_sha256": digest(run / "latest.json"),
        "epoch_checkpoint_sha256": {str(e): s["sha256"] for e, s in sources.items()},
        "code": {f.name: digest(f) for f in Path(__file__).parent.glob("*.py")},
        "runtime": {"torch": torch.__version__, "numpy": np.__version__},
    }
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:24]
    out = output_root / ("per_head_" + key)
    if (out / "manifest.json").is_file():
        verified(out)
        return json.loads((out / "result.json").read_text())
    out.mkdir(parents=True, exist_ok=True)
    if (out / "binding.json").is_file() and json.loads(
        (out / "binding.json").read_text()
    ) != identity:
        raise ValueError("per-head resume mismatch")
    atomic_json(out / "binding.json", identity)
    atomic_json(out / "protocol.json", effective_protocol)
    raw = {}
    for e, s in sorted(sources.items()):
        raw[e] = cached_logits(
            e, s, data, identity, local_root / "epoch_logits", out / "epoch_logits"
        )
        print(
            json.dumps(
                {
                    "epoch_recovered": e + 1,
                    "epochs_total": len(sources),
                    "training": False,
                }
            ),
            flush=True,
        )
    baseline_p, baseline_contract, _, _, _ = probabilities_from_run(
        run, data, "cpu", require_v11=True
    )
    if mode == "HYBRID":
        best, p = hybrid_assembly(raw, selection["selected_epoch"], data, available)
        thresholds = dict(baseline_contract["thresholds"])
        threshold_details = {
            "preserved": "epoch10 thresholds unchanged; intent is single-label"
        }
        curves = []
    else:
        best, p, curves = choose_epochs(raw, data, available, mode)
        thresholds = {
            h: best[h]["thresholds"] for h in ("subject_tags", "editorial_format")
        }
        threshold_details = {h: best[h]["threshold_details"] for h in HEADS}
        if mode in ("C", "AC"):
            from .ablation import suppression_metadata

            sm = suppression_metadata(
                data,
                {
                    "selection_population": "public_observable_reference",
                    "suppress_rare_tags": True,
                },
            )
            thresholds["_suppressed_subject_tag_ids"] = [
                r["tag_id"] for r in sm if r["suppressed"]
            ]
            threshold_details["suppression"] = sm
    completed_bundles = [
        p for p in out.glob("bundle*") if (p / "manifest.json").is_file()
    ]
    bundle = min(completed_bundles) if completed_bundles else out / "bundle"
    if not (bundle / "manifest.json").is_file():
        # Preserve interrupted packaging attempts; publish a fresh attempt, never overwrite a sealed bundle.
        if bundle.exists():
            bundle = out / ("bundle_attempt_" + uuid.uuid4().hex[:8])
        bundle.mkdir()
        models = {}
        for e in sorted({v["epoch"] for v in best.values()}):
            state = torch.load(
                sources[e]["path"], map_location="cpu", weights_only=False
            )
            dest = bundle / "models" / ("epoch_" + str(e).zfill(3) + ".pt")
            write_torch(dest, {"epoch": e, "state_dict": state["model"]})
            models[str(e)] = {
                "file": str(dest.relative_to(bundle)),
                "sha256": digest(dest),
                "source_checkpoint_sha256": sources[e]["sha256"],
            }
        heads = {
            h: {
                "epoch_zero_based": v["epoch"],
                "epoch_display": v["epoch"] + 1,
                "selection_score": v["score"],
                "matching_trunk_epoch": v["epoch"],
                "model_file": models[str(v["epoch"])]["file"],
                "category_parent_epoch": best["category"]["epoch"]
                if h in ("subject_tags", "subcategory")
                else None,
            }
            for h, v in best.items()
        }
        config = {
            "type": "matching_trunk_per_head_mlp_v1",
            "annotation_policy": POLICY,
            "taxonomy_version": "v1.0",
            "protocol": effective_protocol,
            "heads": heads,
            "models": models,
            "labels": data["labels"],
            "parents": {h: v.tolist() for h, v in data["parents"].items()},
            "available": available,
            "thresholds": thresholds,
            "threshold_details": threshold_details,
            "encoder_reference": json.loads(
                (Path(validation_cache) / "job.json").read_text()
            )["encoder"],
            "embedding_contract": {
                "dimension": 384,
                "dtype": "float32",
                "max_length": 128,
                "encoder_frozen": True,
            },
            "source_identity": identity,
        }
        atomic_json(bundle / "bundle.json", config)
        for name in ("taxonomy.json", "preprocessing.json"):  # no source mutation
            if (package / name).is_file():
                (bundle / name).write_bytes((package / name).read_bytes())
        seal(bundle, {"type": config["type"], "validation_only": True, "heads": heads})
    else:
        verified(bundle)
    loaded = PerHeadBundle(bundle)
    roundtrip = loaded.predict_embeddings(data["x"])["probabilities"]
    if any(not np.allclose(roundtrip[h], p[h], rtol=1e-7, atol=1e-8) for h in HEADS):
        raise ValueError("bundle save/load prediction mismatch")
    baseline_p, baseline_contract, _, _, _ = probabilities_from_run(
        run, data, "cpu", require_v11=True
    )
    reports = {}
    intervals = {}
    replicates = {}
    for role, probs, contract in [
        ("v11_single_checkpoint", baseline_p, baseline_contract),
        ("per_head_checkpoint", p, {"available": available, "thresholds": thresholds}),
    ]:
        # Partial reports are retained. No completed report is overwritten.
        path = out / (role + "_report_" + uuid.uuid4().hex[:8])
        reports[role], intervals[role], replicates[role] = report(
            path, data, probs, contract
        )
    if (
        intervals["v11_single_checkpoint"]["design"]
        != intervals["per_head_checkpoint"]["design"]
    ):
        raise ValueError("paired group draws mismatch")
    paired = {}
    for h in (*HEADS, "selection_score"):
        ci = interval(
            replicates["per_head_checkpoint"][h]
            - replicates["v11_single_checkpoint"][h],
            intervals["v11_single_checkpoint"]["coverage"].get(h),
        )
        ci["caveats"] = sorted(
            set(
                ci["caveats"]
                + intervals["v11_single_checkpoint"]["intervals"][h]["caveats"]
                + intervals["per_head_checkpoint"]["intervals"][h]["caveats"]
                + [
                    "conditional on validation-selected epochs/thresholds; not selection-adjusted"
                ]
            )
        )
        paired[h] = ci
    atomic_json(out / "paired_public_intervals.json", paired)
    atomic_json(out / "comparison.json", reports)
    csv_file(
        out / "epoch_head_scores.csv",
        curves,
        [
            "epoch_zero_based",
            "epoch_display",
            "head",
            "post_threshold_score",
            "category_epoch_zero_based",
        ],
    )
    result = {
        "output": str(out),
        "bundle": str(bundle),
        "selected_heads": loaded.config["heads"],
        "unique_checkpoints": len(loaded.models),
        "source_run": str(run),
        "selection_population": "historical validation decision"
        if mode == "HYBRID"
        else "public_observable_reference",
        "mode": mode,
        "reporting_primary": "public_observable_reference",
        "scores": {
            role: {scope: r["selection_score"] for scope, r in v.items()}
            for role, v in reports.items()
        },
        "training": False,
        "test_accessed": False,
        "historical_selections_preserved": True,
    }
    rows = []
    for h in HEADS:
        row = {"head": h, "selected_epoch": best[h]["epoch"] + 1}
        for role, scopes in reports.items():
            for scope, metrics in scopes.items():
                row[role + "_" + scope] = metrics["heads"][h]["metrics"]["primary"]
        rows.append(row)
    csv_file(out / "head_comparison.csv", rows, list(rows[0]))
    headers = list(rows[0])
    table = (
        "<tr>" + "".join("<th>" + html.escape(k) + "</th>" for k in headers) + "</tr>"
    )
    for row in rows:
        table += (
            "<tr>"
            + "".join("<td>" + html.escape(str(row[k])) + "</td>" for k in headers)
            + "</tr>"
        )
    (out / "report.html").write_text(
        "<!doctype html><meta charset=utf-8><title>Per-head validation comparison</title><style>body{font:16px system-ui;margin:2rem}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:.6rem}</style><h1>Per-head checkpoint comparison</h1><p>Public-observable scores are primary. Aligned selection and threshold fitting use public-observable validation. HYBRID preserves historical thresholds. No retraining or Test evaluation.</p><table>"
        + table
        + "</table><p>Proxy references; repeated validation selection is optimistic. Bootstrap intervals are conditional on selected epochs and thresholds. Historical selections are preserved.</p>"
    )
    atomic_json(out / "result.json", result)
    (out / "SUMMARY.txt").write_text(
        "Per-head selection from saved v1.1 checkpoints; no fitting/Test.\n"
        + json.dumps(result, indent=2)
        + "\nValidation has been reused for epoch/threshold selection; this is not confirmation accuracy.\n"
    )
    seal(out, {"identity": identity, "training": False, "test_accessed": False})
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "validation-cache", "run", "local-root", "output-root"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument(
        "--mode", choices=("HYBRID", "PUBLIC", "A", "C", "AC"), default="PUBLIC"
    )
    a = p.parse_args()
    print(
        json.dumps(
            select(
                a.package,
                a.validation_cache,
                a.run,
                a.local_root,
                a.output_root,
                mode=a.mode,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
