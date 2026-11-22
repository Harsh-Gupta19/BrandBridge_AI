"""Optional local fastText/langid baseline; no downloads or silent engine changes."""

from __future__ import annotations

from importlib.metadata import version
from pathlib import Path

from .config import CLASSES, ISO
from .rules import route


def load_detector(config):
    choice = config["baseline"]["engine"]
    model_path = config["baseline"].get("fasttext_model")
    if choice not in ("auto", "fasttext", "langid", "none"):
        raise ValueError("Unknown baseline engine")
    if model_path and choice in ("auto", "fasttext"):
        if not Path(model_path).is_file():
            raise ValueError("Configured fastText model is missing; no fallback")
        import fasttext

        from experiments.output_01.portable.brandbridge_output01.reader import digest

        model = fasttext.load_model(str(model_path))

        def detect(text):
            return model.predict(text.replace("\n", " ") or " ")[0][0].removeprefix(
                "__label__"
            )

        return detect, {
            "engine": "fasttext",
            "version": version("fasttext"),
            "model_sha256": digest(model_path),
            "model": str(model_path),
        }
    if choice == "fasttext":
        raise ValueError("Explicit local lid.176 model path required")
    if choice in ("auto", "langid"):
        try:
            import langid
        except ImportError:
            if choice == "langid":
                raise
            return None, {
                "available": False,
                "reason": "No explicit local fastText model or installed langid; no downloads performed",
            }
        return lambda text: langid.classify(text or " ")[0], {
            "available": True,
            "engine": "langid",
            "version": version("langid"),
            "fallback_reason": "No configured local fastText lid.176 model",
        }
    return None, {"available": False, "reason": "baseline explicitly disabled"}


def mapping(code, script):
    if code == "en":
        return 0
    if code == "hi" and script in ("Latin", "Devanagari"):
        return 1 if script == "Latin" else 2
    if code in ISO and ISO[code] == 3:
        return 3
    if code != "hi" and script == "Latin":
        return 0  # Requested compatibility fallback; not genuine Hinglish detection.
    return None


def predict(rows, detector):
    standalone, pipeline = [], []
    for row in rows:
        code = detector(row["lang_text"])
        target = mapping(code, row["script"])
        single = dict(
            row,
            detector_code=code,
            language_group=CLASSES[target] if target is not None else None,
        )
        standalone.append(single)
        rule, rule_name, allowed = route(row)
        # Discrete detector outputs cannot fabricate probabilities for renormalisation.
        # A disallowed prediction abstains rather than guessing another language.
        routed = rule if rule is not None else target if target in allowed else None
        pipeline.append(
            dict(
                single,
                language_group=CLASSES[routed] if routed is not None else None,
                baseline_rule=rule_name,
            )
        )
    return standalone, pipeline
