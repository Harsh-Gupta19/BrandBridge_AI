""""Follow one caption" (D192): one synthetic caption through the REAL selected pipeline.

    python -m app.ml.training.content_understanding.experiments.phase10.example_trace \
        --encoder <pinned e5 folder> [--bundles ../data/content_understanding/bundles_v1]

Runs the caption offline with the bundles' loader (D189): preprocess_v2 → A and C1 → kept rules →
calibration → abstain → D141 rules → final labels, and writes every intermediate output per map
node to data/content_understanding/phase10/example_trace.json, which snapshot v10 copies as
`example_trace`. The note "links without https:// or www. are not typed by preprocess_v2" lives
in the viewer's strings (a link-shaped text would fail the snapshot's privacy check). The caption is fictional (written by the project owner for this example); in
the stored text its link is shown as [link: host/path] and its handle as @user, so the snapshot
stays free of links and handles.
"""

import argparse
import json
import re
from pathlib import Path

from app.ml.training.content_understanding.experiments.phase10 import phase_b as PB

OUT = PB.CACHE / "example_trace.json"
PLATFORM = "YOUTUBE"
CAPTION = (
    "Mumbai street food tour in Ghatkopar khau galli 🍢🍢🍢 Aaj hum try kar rahe hain 7 famous "
    "stalls — pav bhaji, Chinese bhel, cheese dosa aur ek secret kulfi spot! Honest review, stalls "
    "ne kuch pay nahi kiya. This video is sponsored by @fizzybrewco, a digestive drink brand — "
    "thank you for supporting the channel!\n"
    "0:00 Intro\n1:20 Pav bhaji\n4:05 Chinese bhel\n7:30 Kulfi\n"
    "My camera gear: https://amzn.to/3xYzAbC (affiliate links)\n"
    "Subscribe karo aur bell icon dabao for weekly food walks!\n"
    "#mumbaistreetfood #streetfood #foodvlog #ad #viral #ghatkopar"
)
NOTES = [
    "A fictional YouTube caption (about 100 words), run through the real selected pipeline "
    "(bundles v1, record v1) when the snapshot was built; nothing runs in the viewer.",
    "In this snapshot the link is shown as [link: host/path] and the handle as @user.",
]
PATH = ["caption", "preprocess_v2", "A", "C1", "category", "subcategory", "subject_tags",
        "editorial_format", "intent", "commercial_intent", "language", "rules", "calibration",
        "creator_profile", "matching"]  # fmt: skip
A_DIMS = ("category", "commercial_intent", "language")
C1_DIMS = ("subcategory", "subject_tags", "editorial_format", "intent")
LINK = re.compile(r"(?i)(?:https?://|www\.)([^\s<>\"']+)")


def shown(text: str) -> str:
    """Committed form: link → [link: host/path], handle / email → @user."""
    return PB.mask(LINK.sub(lambda m: f"[link: {m.group(1)}]", text or ""))


def _round(x, n: int = 4):
    return round(float(x), n)


def build_trace(
    out: dict, caption: str = CAPTION, platform: str = PLATFORM, notes: list[str] | None = None
) -> dict:
    """Group the loader's output (`Pipeline.predict`) by map node (also used by "Try a caption")."""
    prep, models, decide, final = out["prepare"], out["models"], out["decide"], out["final"]
    steps: dict[str, dict] = {}
    steps["caption"] = {"platform": platform.lower(), "text": shown(caption),
                        "lines": caption.count("\n") + 1, "words": len(caption.split())}  # fmt: skip
    steps["preprocess_v2"] = {
        "removed_lines": [{"rule": r["rule"], "text": shown(r["text"])} for r in prep["removed_lines"]],
        "links": prep["links"], "affiliate_flag": prep["affiliate_flag"],
        "hashtags": prep["hashtags"], "handles_masked": prep["handles_masked"],
        "body": shown(prep["body"]), "tags_section": prep["tags_section"],
        "links_section": prep["links_section"], "tokens": prep["budget"]["tokens_used"],
        "max_tokens": prep["budget"]["max_tokens"], "body_tokens": prep["budget"]["body_tokens"],
        "truncated": prep["budget"]["truncated"],
        "cut": ({**prep["cut"], "dropped": shown(prep["cut"]["dropped"])} if prep["cut"] else None),
        "model_input": shown(prep["model_input"]), "language_input": shown(prep["language_input"]),
        "hashtag_prior_tags_used": prep["hashtag_prior_tags_used"], "gate_unclear": prep["gate_unclear"],
    }  # fmt: skip

    def top3(dim):
        return [[lab, _round(p)] for lab, p in models[dim]["top3_raw"]]

    steps["A"] = {"dimensions": {d: {"top3_raw": top3(d)} for d in A_DIMS}}
    steps["C1"] = {"dimensions": {d: ({"top3_raw": top3(d)} if d in ("subcategory", "intent") else
                                      {"vs_threshold": [{**x, "score": _round(x["score"]), "threshold": _round(x["threshold"])}
                                                        for x in models[d]["vs_threshold"]]})
                                  for d in C1_DIMS}}  # fmt: skip
    for dim in (*A_DIMS, *C1_DIMS):
        f = final[dim]
        step = {"component": f["component"], "final": {k: (_round(v) if isinstance(v, float) else v)
                                                       for k, v in f.items() if k != "scores"}}  # fmt: skip
        if "scores" in f:
            step["final"]["scores"] = {k: _round(v) for k, v in f["scores"].items()}
            step["vs_threshold"] = steps["C1"]["dimensions"][dim]["vs_threshold"]
        else:
            step["top3_raw"] = top3(dim)
            step["decide"] = {
                k: (_round(v) if isinstance(v, float) else v) for k, v in decide[dim].items()
            }
        steps[dim] = step
    rules = {}
    for dim in ("commercial_intent", "language"):
        d = decide[dim]
        model_label = models[dim]["top3_raw"][0][0]
        rules[dim] = {"rule_fired": d["rule_fired"], "rule_label": d["rule_label"],
                      "model_label": model_label,
                      "overrides_model": bool(d["rule_fired"]) and d["rule_label"] != model_label,
                      "decided_by": final[dim]["decided_by"]}  # fmt: skip
    steps["rules"] = {"dimensions": rules,
                      "kept": {"commercial_intent": "C1_disclosure (disclosure rule)",
                               "language": "L_other_indic (other-Indic script rule)"}}  # fmt: skip
    steps["calibration"] = {
        "single": {d: {k: (_round(v) if isinstance(v, float) else v) for k, v in decide[d].items()
                       if k in ("temperature", "raw_confidence", "after_rules_confidence",
                                "calibrated_confidence", "tau", "abstain")}
                   for d in ("category", "subcategory", "intent", "commercial_intent", "language")},
        "multi": {d: decide[d] for d in ("subject_tags", "editorial_format")},
    }  # fmt: skip
    cat, sub = final["category"]["label"], final["subcategory"]["label"]
    steps["creator_profile"] = {
        "method": "M1 (hard counts)",
        "sentence": (f"This post adds one vote to its creator's profile: {cat} and {sub} in the "
                     "category and subcategory counts, plus its tags, formats, intent, commercial "
                     "intent and language; a profile is the share of votes over the creator's posts "
                     "(M1 counts every post's top label, abstained or not)."),
    }  # fmt: skip
    steps["matching"] = {"note": "Not evaluated in this experiment."}
    ordered = [{"node": n, **steps[n]} for n in PATH]
    return {"platform": platform.lower(), "notes": NOTES if notes is None else notes, "path": PATH, "steps": ordered,
            "final": {d: steps[d]["final"] for d in (*A_DIMS, *C1_DIMS)},
            "bundles": out["bundles"]}  # fmt: skip


def main(argv=None) -> None:
    from app.ml.training.content_understanding.bundles.check import load

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--encoder", type=Path, required=True)
    p.add_argument("--bundles", type=Path, default=PB.LOCAL / "bundles_v1")
    a = p.parse_args(argv)
    pipe = load(a.encoder, a.bundles)
    trace = build_trace(pipe.predict(CAPTION, platform=PLATFORM))
    PB.CACHE.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(trace, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(trace["final"], indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
