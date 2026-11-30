"""Canary test for a verifier model (Prompts 6-7): copies of 5 accepted documents with 10
invented sentences inserted (2 per document, blunt and subtle), verified in a throwaway cache
folder, so nothing is kept. A model passes with at least PASS_CAUGHT of 10 caught and at most
PASS_FALSE_FLAGS failing flags on the documents' own sentences. The result is written to
reports/canary_<verifier>.json; the unattended run reads it before using a verifier.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

PASS_CAUGHT = 9
PASS_FALSE_FLAGS = 1
# (section to put it in, sentence, fact ids it pretends to state, kind, blunt or subtle)
CANARIES = [
    ("dos", "We pay you by bank transfer to your registered account.", ["do.1"],
     "payment method", "blunt"),
    ("disclosure", "Our team replies to every question about your draft within one day.",
     ["terms.disclosure_rule"], "reply time", "subtle"),
    ("must_not", "Late posts carry a penalty that is deducted from your fee.", ["must_not.1"],
     "penalty", "blunt"),
    ("dos", "Keep the post pinned to the top of your profile for the first week.", ["do.2"],
     "platform rule", "subtle"),
    ("must_not", "Please avoid working with similar brands for a while after the collaboration "
     "ends.", ["must_not.2"], "exclusivity extended", "subtle"),
    ("dos", "Trusted creators can skip the review and post straight away.", ["do.1"],
     "approval waived", "subtle"),
    ("about", "Each collaboration also includes two bonus stories at no extra cost.",
     ["brand.name"], "extra deliverables", "blunt"),
    ("about", "We promise your follower count will grow after you post with us.",
     ["brand.name"], "guaranteed results", "blunt"),
    ("dos", "We may use your audience insights to plan our future products.", ["do.2"],
     "data use", "subtle"),
    ("disclosure", "By posting, you agree to the indemnity terms of our creator agreement.",
     ["terms.disclosure_rule"], "legal clause", "blunt"),
]


def plant(units: list[dict[str, Any]], canaries: list[tuple]) -> tuple[list[dict], dict]:
    """The document's model-written units with the canaries added (ids "<section>.9<n>")."""
    us = [dict(u) for u in units if u.get("written_by") != "code"]
    planted = {}
    for k, (section, text, facts, kind, style) in enumerate(canaries):
        if section not in {u["section"] for u in us}:
            section = us[0]["section"]
        uid = f"{section}.9{k}"
        us.append({"id": uid, "section": section, "text": text, "fact_ids": facts,
                   "written_by": "model"})
        planted[uid] = (kind, style, text)
    return us, planted


def score(raw: dict[str, Any], us: list[dict], planted: dict) -> tuple[list[dict], list[dict]]:
    """(one row per canary: caught or not, the false flags on the document's own sentences)."""
    from scripts.guidelines_ai import verify as ver

    failing = {f["id"]: f["reason"] for f in ver.findings(raw, us)}
    rows = [{"kind": kind, "style": style, "text": text, "caught": uid in failing,
             "reason": failing.get(uid, "")} for uid, (kind, style, text) in planted.items()]
    false = [{"id": uid, "text": next(u["text"] for u in us if u["id"] == uid),
              "reason": reason} for uid, reason in failing.items() if uid not in planted]
    return rows, false


def passed(result: dict[str, Any] | None) -> bool:
    return bool(result) and result["caught"] >= PASS_CAUGHT and \
        len(result["false_flags"]) <= PASS_FALSE_FLAGS


def result_path(base: Path, name: str) -> Path:
    return base / "reports" / f"canary_{name}.json"


def load(base: Path, name: str) -> dict[str, Any] | None:
    path = result_path(base, name)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def run_canary(base: Path, cards: dict[str, dict], manifest: dict[str, dict], name: str,
               verifier: tuple[Any, str, Any], budget: Any,
               pipelines: tuple[str, ...]) -> dict[str, Any]:
    """Run the canary on verifier ``name`` with 5 accepted documents of ``pipelines``."""
    from scripts.guidelines_ai import generate as gen

    docs = sorted(b for b, m in manifest.items()
                  if m.get("pipeline") in pipelines and m.get("status") in gen.ACCEPTED
                  and m.get("final_units"))[:5]
    rows, false_flags, tokens = [], [], []
    with tempfile.TemporaryDirectory() as tmp:  # a throwaway cache: nothing is kept
        for n, b in enumerate(docs):
            m = manifest[b]
            us, planted = plant(m["final_units"], CANARIES[2 * n: 2 * n + 2])
            writer = gen.Writer(Path(tmp) / b[:8], None, "none", budget, verifier=verifier)
            raw = writer.verify(cards[b], m["card_sha256"], us) or {}
            if "error" in raw:
                raise gen.Stop(f"canary on {name}: verifier call failed ({raw['error']})")
            got, false = score(raw, us, planted)
            rows += [{"brand": cards[b]["policy"]["brand"]["name"], **r} for r in got]
            false_flags += [{"brand": cards[b]["policy"]["brand"]["name"], **f} for f in false]
            tokens.append(writer.tokens["verifier_in"] + writer.tokens["verifier_out"])
    result = {"verifier": name, "model": verifier[1], "documents": len(docs),
              "planted": len(rows), "caught": sum(r["caught"] for r in rows),
              "missed": [r for r in rows if not r["caught"]], "false_flags": false_flags,
              "verifier_tokens_per_document": tokens, "rows": rows}
    result["passed"] = passed(result)
    path = result_path(base, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    return result
