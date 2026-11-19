"""Read-only per-epoch intent recovery from saved checkpoint generations; no training."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch

from .embedding_cache import atomic_json
from .head_data import load_split
from .head_metrics import single_metrics
from .head_mlp import MultiTaskMLP, mlp_logits
from .reader import digest, verify_package
from .val_io import committed_run, csv_file, seal, verified


def summarize_intent(probabilities, data):
    if data["split"] != "validation":
        raise ValueError("intent diagnostic is validation-only")
    ids = data["labels"]["intent"]
    out = {}
    pred = np.argmax(probabilities, axis=1)
    for scope in ("all_eligible_reference", "public_observable_reference"):
        keep = data["eligible"]["intent"].copy()
        if scope == "public_observable_reference":
            keep &= np.array(
                [r["record_provenance"] == "PUBLIC_OBSERVABLE" for r in data["rows"]]
            )
        n = int(keep.sum())
        if not n:
            out[scope] = {
                "n_eval": 0,
                "macro_f1": None,
                "accuracy": None,
                "unclear_predictions": None,
                "reason": "no_eligible_intent_rows",
            }
            continue
        metrics = single_metrics(data["y"]["intent"][keep], pred[keep], len(ids))
        out[scope] = {
            "n_eval": n,
            "macro_f1": metrics["fixed_macro_f1"],
            "accuracy": metrics["accuracy"],
            "unclear_predictions": int(np.sum(pred[keep] == ids.index("unclear"))),
            "unclear_reference": int(
                np.sum(data["y"]["intent"][keep] == ids.index("unclear"))
            ),
            "predicted_counts": dict(
                zip(
                    ids,
                    np.bincount(pred[keep], minlength=len(ids)).tolist(),
                    strict=True,
                )
            ),
        }
    return out


def recover(package, validation_cache, old_run, new_run, output):
    package = Path(package).resolve()
    output = Path(output).resolve()
    sources = [
        package,
        Path(validation_cache).resolve(),
        Path(old_run).resolve(),
        Path(new_run).resolve(),
    ]
    if any(output.is_relative_to(s) or s.is_relative_to(output) for s in sources):
        raise ValueError("diagnostic output overlaps source")
    verify_package(package)
    tax = json.loads((package / "taxonomy.json").read_text())
    data = load_split(package, validation_cache, "validation", tax)
    binding = {
        "package": digest(package / "manifest.json"),
        "cache": digest(Path(validation_cache) / "complete.json"),
        "old": digest(Path(old_run) / "latest.json"),
        "new": digest(Path(new_run) / "latest.json"),
        "code": {f.name: digest(f) for f in Path(__file__).parent.glob("*.py")},
        "runtime": {"torch": torch.__version__, "numpy": np.__version__},
    }
    if (output / "manifest.json").is_file():
        verified(output)
        if json.loads((output / "progress_binding.json").read_text()) != binding:
            raise ValueError("diagnostic resume binding mismatch")
        return json.loads((output / "summary.json").read_text())
    output.mkdir(parents=True, exist_ok=True)
    if (output / "progress_binding.json").is_file() and json.loads(
        (output / "progress_binding.json").read_text()
    ) != binding:
        raise ValueError(
            "partial diagnostic source/code mismatch; use a new output directory"
        )
    atomic_json(output / "progress_binding.json", binding)
    (output / "epoch_cache").mkdir(exist_ok=True)
    rows = []
    coverage = {}
    for role, run in [("historical", Path(old_run)), ("v11", Path(new_run))]:
        final, arts = committed_run(run)
        selection = json.loads(arts["selection.json"].read_text())
        history = json.loads(arts["history.json"].read_text())
        binding = json.loads(arts["run_binding.json"].read_text())
        if (
            binding["labels"] != data["labels"]
            or binding["references"]["validation"]["input_order_sha256"]
            != data["reference"]["input_order_sha256"]
        ):
            raise ValueError("checkpoint/data identity mismatch")
        if binding["references"]["taxonomy_sha256"] != digest(
            package / "taxonomy.json"
        ):
            raise ValueError("taxonomy identity mismatch")
        expected = {int(h["epoch"]) for h in history}
        found = {}
        selected = int(selection["selected_epoch"])
        for manifest in sorted((run / "generations").glob("*/manifest.json")):
            meta = json.loads(manifest.read_text())
            if meta["status"].get("stage") != "mlp_epochs":
                continue
            if meta["binding"] != final["binding"]:
                raise ValueError("generation binding mismatch")
            entries = [
                (name, info)
                for name, info in meta["files"].items()
                if name.endswith("/mlp_checkpoint.pt")
            ]
            if len(entries) != 1:
                raise ValueError("missing/ambiguous epoch checkpoint")
            name, info = entries[0]
            path = (run / name).resolve()
            if not path.is_relative_to(run.resolve()) or digest(path) != info["sha256"]:
                raise ValueError("epoch checkpoint integrity failure")
            epoch = int(meta["status"]["epoch"])
            entry = output / "epoch_cache" / (role + "_" + str(epoch) + ".json")
            if entry.is_file():
                cached = json.loads(entry.read_text())
                if (
                    cached["checkpoint_sha256"] != info["sha256"]
                    or cached["binding"] != binding
                ):
                    raise ValueError("cached epoch identity mismatch")
                rows.extend(cached["rows"])
                found[epoch] = cached["report"]
                continue
            state = torch.load(path, map_location="cpu", weights_only=False)
            if int(state["epoch"]) != epoch:
                raise ValueError("checkpoint/manifest epoch mismatch")
            if epoch in found:
                raise ValueError("duplicate epoch generation")
            if epoch not in expected:
                raise ValueError("unexpected saved epoch")
            model = MultiTaskMLP({h: len(v) for h, v in data["labels"].items()}).eval()
            # IMPORTANT: current-epoch model, not best_state retained inside checkpoint.
            model.load_state_dict(state["model"])
            raw = mlp_logits(model, data["x"], "cpu")["intent"]
            exp = np.exp(raw - raw.max(axis=1, keepdims=True))
            prob = exp / exp.sum(axis=1, keepdims=True)
            report = summarize_intent(prob, data)
            h = next(x for x in history if int(x["epoch"]) == epoch)
            first_row = len(rows)
            for scope, values in report.items():
                rows.append(
                    {
                        "model": role,
                        "epoch_zero_based": epoch,
                        "epoch_display": epoch + 1,
                        "selected_checkpoint": epoch == selected,
                        "population": scope,
                        "n_eval": values["n_eval"],
                        "intent_macro_f1": values["macro_f1"],
                        "intent_accuracy": values["accuracy"],
                        "unclear_predictions": values["unclear_predictions"],
                        "unclear_reference": values.get("unclear_reference"),
                        "intent_train_loss": h["head_mean_losses"]["intent"],
                        "native_checkpoint_combined_score": h["checkpoint_score"],
                        "checkpoint_sha256": info["sha256"],
                        "input_order_sha256": data["reference"]["input_order_sha256"],
                        "prediction_sha256": hashlib.sha256(
                            prediction_bytes(prob)
                        ).hexdigest(),
                    }
                )
            atomic_json(
                entry,
                {
                    "binding": binding,
                    "checkpoint_sha256": info["sha256"],
                    "rows": rows[first_row:],
                    "report": report,
                },
            )
            found[epoch] = report
            print(
                json.dumps(
                    {
                        "model": role,
                        "epoch": epoch + 1,
                        "intent": report,
                        "training": False,
                    }
                ),
                flush=True,
            )
        missing = sorted(expected - set(found))
        coverage[role] = {
            "selected_epoch_zero_based": selected,
            "selected_epoch_display": selected + 1,
            "expected_epochs": len(expected),
            "recovered_epochs": len(found),
            "missing_epochs": missing,
            "status": "complete" if not missing else "partial",
            "best_observed_intent_epoch_zero_based": max(
                found, key=lambda e: found[e]["all_eligible_reference"]["macro_f1"]
            )
            if found
            else None,
            "selected_intent_metrics": found.get(selected),
            "best_intent_metrics": found[
                max(found, key=lambda e: found[e]["all_eligible_reference"]["macro_f1"])
            ]
            if found
            else None,
            "best_public_intent_epoch_zero_based": max(
                found,
                key=lambda e: (
                    found[e]["public_observable_reference"]["macro_f1"]
                    if found[e]["public_observable_reference"]["macro_f1"] is not None
                    else -1
                ),
            )
            if found
            else None,
            "diagnostic_only_no_reselection": True,
        }
    if rows:
        csv_file(output / "epoch_intent_diagnostics.csv", rows, list(rows[0]))
    result = {
        "coverage": coverage,
        "runs": {
            "historical": digest(Path(old_run) / "latest.json"),
            "v11": digest(Path(new_run) / "latest.json"),
        },
        "package_manifest_sha256": digest(package / "manifest.json"),
        "validation_cache_completion_sha256": digest(
            Path(validation_cache) / "complete.json"
        ),
        "training": False,
        "encoder_loaded": False,
        "device": "cpu",
        "test_accessed": False,
        "eligibility": "common frozen v1.1 validation masks, not historical differing intent population",
        "native_combined_scores_comparable_between_runs": False,
        "checkpoint_selection_unchanged": True,
    }
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    seal(output, result)
    return result


def prediction_bytes(p):
    return np.asarray(p, dtype="<f4").tobytes()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "validation-cache", "old-run", "new-run", "output"):
        p.add_argument("--" + name, type=Path, required=True)
    a = p.parse_args()
    print(
        json.dumps(
            recover(a.package, a.validation_cache, a.old_run, a.new_run, a.output),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
