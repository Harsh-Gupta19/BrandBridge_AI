"""Final results report of the content-understanding experiment (D178).

    python -m app.ml.training.content_understanding.experiments.phase10.report

Reads ONLY the newest Monastery snapshot (v8) (the viewer's source too, so both show the same numbers)
and writes docs/ml/content-understanding/final_report.md with Mermaid flowcharts and SVG charts
in docs/ml/content-understanding/final_report/. Tables come from the snapshot; the narrative
sections are written here by hand.
"""

import json
from typing import Any

from app.ml.training.content_understanding.experiments.labels import DIMENSIONS
from app.ml.training.content_understanding.experiments.phase10 import svg
from app.ml.training.content_understanding.experiments.phase10.snapshot import (
    C_HEADS,
    DOCS,
)
from app.ml.training.content_understanding.experiments.phase10.snapshot import OUT as SNAPSHOT

FIG = DOCS / "final_report"
SIG = "†"
SHORT_CODES = {
    "G1": "gold wrong",
    "G2": "gold ambiguous",
    "T1": "taxonomy overlap",
    "C1": "missing context",
    "M1": "model error",
    "O": "other",
}
SINGLE = ["category", "subcategory", "intent", "commercial_intent", "language"]


def f3(x) -> str:
    return "—" if x is None else f"{x:.3f}"


def ci(c) -> str:
    return "" if not c else f"[{c[0]:.3f}, {c[1]:.3f}]"


def sci(c) -> str:
    return "" if not c else f"[{c[0]:+.3f}, {c[1]:+.3f}]"


def diff(p: dict) -> str:
    return f"{p['diff']:+.3f}{SIG if p['significant'] else ''} {sci(p['ci95'])}"


def table(header: list[str], rows: list[list[Any]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out


def fig(name: str, content: str, alt: str) -> str:
    FIG.mkdir(parents=True, exist_ok=True)
    (FIG / name).write_text(content)
    return f"![{alt}](final_report/{name})"


# ---------- diagrams ----------

PIPELINE = """```mermaid
flowchart LR
    cap["Caption + stored hashtags"] --> pre["preprocess_v2<br/>clean body, typed links,<br/>hashtag split + prior"]
    pre --> A["A: TF-IDF + logistic regression<br/>category, commercial, language"]
    pre --> C1["C1: e5-small + LoRA, multi-task<br/>subcategory, tags, format, intent"]
    A --> rules["M4 rules<br/>disclosure rule (commercial)<br/>other-Indic script rule (language)"]
    C1 --> dec["Decision rules<br/>tags / formats: shrunk thresholds"]
    rules --> cal["Temperature scaling<br/>+ abstain threshold τ"]
    C1 --> cal
    cal --> out["Per-post labels<br/>with confidence or abstain"]
    dec --> out
    out --> prof["Creator profile<br/>(M1 hard counts)"]
    prof --> match["Matching inputs<br/>niche, content areas, language,<br/>sponsored share"]
```"""

PHASES = """```mermaid
flowchart TD
    P0["0 Scope + protocol lock"] --> P1["1 Data freeze: dataset_v1"]
    P1 --> P2["2 Preprocessing: preprocess_v2"]
    P2 --> P3["3 Baselines: B0, Z, A, B, B+"]
    P3 --> P4["4 Fine-tuned model C: C1, C2"]
    P4 --> P5["5 Rules, calibration, abstain"]
    P5 --> P6["6 Ablations + error analysis"]
    P6 --> P7["7 Creator profiles"]
    P7 --> P8["8 Extensibility: new labels, discovery"]
    P8 --> P9["9 Selection record + ONE test run"]
    P9 --> P10["10 Final report + Monastery<br/>then team review"]
```"""

SELECTION = """```mermaid
flowchart TD
    s0["Per dimension: finalists A, B / B+, C1<br/>(validation only, one refit platform)"] --> s1["Rank by pooled primary metric"]
    s1 --> s2{"Hard limits<br/>ECE ≤ 0.05<br/>no platform drop > 3 F1 vs runner-up<br/>throughput ≥ 5 posts/s"}
    s2 -- fails --> s1
    s2 -- passes --> s3{"Paired creator bootstrap:<br/>CI of the difference includes 0?"}
    s3 -- yes --> s4["Tie: the simpler family wins (A < B < C)"]
    s3 -- no --> s5["Best system wins"]
    s4 --> s6{"At most 2 families overall"}
    s5 --> s6
    s6 --> s7["Smallest total primary loss<br/>= selection record v1 (D172)"]
```"""

# ---------- narrative (hand-written) ----------

SUMMARY = """This experiment built and evaluated a content-understanding layer for BrandBridge: from a
post's caption it predicts seven dimensions (category, subcategory, subject tags, editorial
format, intent, commercial intent, language), which feed each creator's profile and, through it,
creator-brand matching. Every choice was made on validation under a protocol locked before any
model ran; the sealed test set was read once, after the selection record was approved (D172).

**Result.** The selected pipeline — **A** (TF-IDF + logistic regression, with a disclosure rule
for commercial intent and an other-Indic script rule for language) for category, commercial intent and language, and **C1** (a LoRA-tuned multilingual
e5-small, one multi-task model) for subcategory, subject tags, editorial format and intent — is
**significantly better than production today on {better} of 7 dimensions on the test set**, even
though production's models may have seen some test posts in training. Category is the exception.

**Open question passed on.** On test, C1 beat A for category and commercial intent; on
validation the two were level for category and A was ahead for commercial intent. The
diagnostics point to the test label batch (category) and the label-source mix (commercial
intent) rather than to the models alone; the A vs C1 choice for these two dimensions is passed
to the follow-up experiment and will be settled on a fresh labelled test set (D175)."""

RQS = """**RQ1 — Which approach best understands captions?** *Expected: C > B > A, largest gains on
subcategory, tags and format.* Partly. C1 won subcategory ({rq1_sub}), subject tags ({rq1_tags}),
editorial format ({rq1_fmt}) and intent ({rq1_int}) on validation, as expected; but A matched it on
category ({rq1_cat}) and beat it on commercial intent ({rq1_com}), A's character model won
language, and frozen-e5 B was never selected. On test the chosen mix beats production today on
{better} of 7 dimensions.

**RQ2 — How should a caption be prepared?** *Expected: cleaning, a reserved hashtag budget and
typed links help, mostly on long YouTube captions.* The reserved Tags section matters most:
removing it costs category −0.021 on B and −0.019 on C2's best (significant on 4 of 6 C heads).
The Links section raised the YouTube affiliate signal kept in the 256-token input from 78% to
98%. Longer inputs did not help: 512 tokens cost −0.006 to −0.011 on three B heads (+0.008 on
intent) and −0.009 on subcategory on C2's best, with no gain elsewhere. Boilerplate cleaning was a
wash (small significant gains and losses by head, in both directions).

**RQ3 — Where do simple rules help a learned model?** *Expected: rules + model beat the model
alone on commercial intent and language.* Not for the chosen systems. On commercial intent the
hybrid (M4) was {rq3_a} for A and helped only the weaker B probe ({rq3_b}); on language the
other-Indic script rule changed nothing ({rq3_lang}). The two rules are kept as transparent,
auditable overrides (`decided_by = RULE`), not for accuracy — a deliberate trade-off for
commercial intent (D180).

**RQ4 — Do post predictions give a correct creator profile?** *Expected: confidence-weighted
aggregation recovers the main niche for most creators from ~20 posts.* Yes, but production's
plain hard counts (M1) did it — the alternatives M2–M4 never beat M1 significantly (D152). Top-1 niche matches the
label-based profile for {rq4_pub} of public-majority validation creators (C, the headline per
D156; {rq4_val} over all validation creators) and {rq4_test} of test creators; with
20 posts per creator top-1 agreement with the full profile is {rq4_20r} (random posts) /
{rq4_20m} (most recent).

**RQ5 — Can a new label be added without rebuilding?** *Expected: ~20 examples get close to a
full retrain; a definition alone is a usable start.* Partly. With 20 examples on C's vectors a
prototype reaches AP {rq5_20} against a full retrain's {rq5_full} (subcategory); 100 examples reach
about 90% for a subcategory and a tag but a format lags. A definition alone (zero-shot AP
{rq5_zs}) is not a usable start, and the new label's F1 needs the balanced head update (D167):
≈ 0 → {rq5_bal} at k = 100."""

PROBLEM = """Taxonomy v1.1-draft: 14 categories + `unclear` (handled by a rule gate, not a trained class),
74 subcategories (hierarchical under category), 90 subject tags and 16 editorial formats
(multi-label), 7 intent labels (6 trained + `unclear`), 4 commercial-intent classes and
5 language groups. A label counts in the headline only when it is *measurable* (≥ 20 posts
from ≥ 5 creators in validation and in test); others are trained and reported as low support.
Primary metric: macro-F1 over measurable labels, except editorial format (micro-F1)."""

PROTOCOL = """- **Locked first.** Protocol v1 was locked (SHA-256 recorded) before any model ran; every later
  change is a dated deviation (section *Deviations*).
- **Split by creator.** Train / validation / test are creator-disjoint (`creator_profiles.ml_split`),
  so a model never sees a test creator's other posts. Repeated prose is weighted 1/n within a split.
- **Validation only for every choice.** Tuning budgets were fixed per approach (≤ 20 trials);
  calibration and abstain thresholds are cross-fitted by creator on validation.
- **Uncertainty.** 95% intervals come from a creator bootstrap (resampling creators, not posts);
  a difference counts only when the paired interval excludes 0 (marked {sig}).
- **Selection (protocol §6).** Rank by pooled primary, then hard limits (ECE ≤ 0.05, no platform
  regression > 3 F1 vs the runner-up, throughput ≥ 5 posts/s on one 6-thread CPU worker), ties go
  to the simpler family, at most two families overall.
- **One test run.** The sealed test file was read once by a script locked to the selection
  record's hash, with start / done markers (D172); no re-selection after the test (§8)."""

METHODS = """- **Preprocessing (`preprocess_v2`, frozen).** Caption cleanup, boilerplate line rules, typed
  links, hashtags split into content / generic / disclosure,
  a hashtag prior learned on train, the model input truncated to 256 tokens.
- **B0 / Z (references).** B0 = class prior or majority; Z = zero-shot similarity between the
  post's e5 vector and label names / definitions / cue words.
- **A.** TF-IDF (word + character n-grams) + logistic regression, with structured features.
  Language uses a character n-gram model with a romanised-Hindi word ratio (Phase 5).
- **B / B+.** Linear probe, kNN or MLP heads on frozen multilingual-e5-small vectors; B+ adds the
  structured features.
- **C.** Fine-tuned e5-small, one multi-task model with six heads. C1 = LoRA adapters (base
  frozen); C2 = the top 4 encoder layers unfrozen (full fine-tuning, C3, was not run). C1 was
  chosen by the pre-registered tie rule (D143, D158).
- **Rules (M4 hybrid).** Kept only if validation precision ≥ 0.90: the **disclosure rule**
  (commercial intent; code id `C1_disclosure`, unrelated to model C1) and the **other-Indic
  script rule** (language; `L_other_indic`) override the model where they fire.
- **Calibration and abstain.** Temperature scaling, then an abstain threshold τ set for 90%
  coverage on validation; multi-label heads use per-label decision rules (D141).
- **Creator profile.** M1 = production's hard counts over a creator's predicted posts (chosen in
  Phase 7 over three alternatives, M2–M4)."""

FINDINGS = """1. **Simple models are strong here.** On validation A matched the fine-tuned model on category
   and beat it on commercial intent (C1 has no language head; A's character model won language);
   C1 won where labels are many or multi-label (subcategory, tags, format) and on intent.
2. **Rules add transparency more than accuracy.** Two rules passed the 0.90 precision bar (the
   disclosure rule and the other-Indic script rule); on validation they did not raise the chosen
   systems' scores (RQ3). For commercial intent the disclosure rule even costs −0.006
   [−0.013, −0.001] against A alone; it was kept on purpose, fixed in the Phase 9 design before
   the test (D166, D180), so every sponsored decision it makes is traceable to an explicit
   disclosure — an auditable reason for brands. Keeping it in production is for the team to
   decide at integration. An affiliate rule (precision 0.345) failed the bar and became a taxonomy
   question (D125).
3. **Calibration is cheap and works.** Every chosen system meets ECE ≤ 0.05 after temperature
   scaling; on test, abstaining on 8–14% of posts cuts the error on the rest by a quarter
   (subcategory) to a half (category).
4. **Creator profiles are stable.** Top-1 category matches the label-based profile for 92% of
   test creators; the sponsored-heavy flag is the weakest output (few positives).
5. **New labels can be added cheaply.** On C's vectors, a head update with 100 examples reaches
   about 90% of a full retrain's AP for a new subcategory and tag (0.846 / 0.940, 0.783 / 0.891);
   a new editorial format lags (0.624 / 0.892) (Phase 8).
6. **Label quality limits the headline.** About half of sampled validation errors on the weak
   heads were coded as label problems (D145–D147), and the test drop for category sits in one
   label batch (26 Nov).
7. **Team finding — truncated Devanagari hashtags.** The platform adapters store Devanagari
   hashtags cut at the first vowel sign (97.6% of stored Devanagari tags in train are such
   fragments). `preprocess_v2` drops the fragments and reads the full tags from the caption;
   production today uses the fragments."""

LIMITATIONS = """- **Label noise (D147).** One coder, who saw a model's suggestion; about half of the sampled
  validation errors on the weak heads were coded as label problems. AI-finalised labels are not
  human-verified.
- **Synthetic Instagram.** Most Instagram posts are synthetic; platform and provenance are
  confounded, and the real-Instagram test slice is small (258 posts, 17 creators).
- **The test set is spent.** It informed no choice, but its results are now known; the open A vs
  C1 question needs a fresh labelled test set (D175).
- **Test labels are uneven.** The 2,500 posts labelled on 26 Nov behave differently from earlier
  labels, and the category `unclear` label exists only there.
- **Platform effects.** Logistic-regression fits differ slightly across CPU platforms (D119); all
  finalists were refit on one platform (D124).
- **Tags and formats: precision is a lower bound** (D74): a label missing from a labelled post
  counts as a negative.
- **A post-hoc choice.** Excluding kNN from the B+ − B structured-features verdict was decided
  after the results were seen (D104, D110).
- **Learning curve: one seed per point**, and early stopping with patience 2 on a creator
  holdout can end a run before its best epoch.
- **Python version.** The refit and the test ran on Python 3.13 (Colab); production runs 3.12 —
  a parity check is an integration step (D172).
{recheck}
- **Deviations.** Listed below; none was decided after seeing test data."""

FOLLOWUPS = """- **Relabelling and a blind gold set** (D155): two annotators, model output hidden, adjudicated;
  priority commercial intent, then language, then subcategory.
- **A vs C1 for category and commercial intent** on the 15,896 not-yet-annotated test posts (D175).
- **An abstain-based `unclear` gate** replacing the rule gate (D176).
- **Multi-task vs single-task model C** (D154).
- **Staged subject-tag rediscovery check** when the database is up (D159).

### Inputs for taxonomy v1.2

- **8 discovery clusters** that meet the lifecycle threshold (≥ 15 posts from ≥ 5 creators; 8 of
  30), mostly editorial-format and subject-tag candidates ([phase8_report.md](phase8_report.md)).
- **Affiliate definition** (D125): when is a post `affiliate_marketplace` rather than `organic`
  with boilerplate affiliate links.
- **Language:** English mixed with regional languages (code-mixing beyond Hinglish).
- **Two subject tags that repeat a subcategory** (858 posts): `family_and_relationships` and
  `religion_and_devotion` ([taxonomy_v1_2_notes.md](taxonomy_v1_2_notes.md)).

### Recommendations

- Raise content-policy v2 `sufficient_support` from 10 to about 20 posts per creator (top-1
  agreement with 20 posts: 0.985 random / 0.966 most recent; RQ4).
- Recommendation: until commercial labels are re-annotated, use the sponsored share as a soft
  signal in matching (authenticity), not as a hard filter. (The sponsored-heavy flag is the
  weakest profile output: κ 0.41–0.66 on validation, 0.50 on test.)

### Integration items (after the team review)

- A composite Output01 bundle serving A + C1.
- Map commercial intent to production's band / `sponsored_candidate` fields.
- Intent: 6 trained labels + abstain (instead of a trained `unclear`).
- Keep the language script / ISO fields alongside the new language groups.
- Bump the result schema version.
- A full re-score (new `input_hash`).
- Re-check the matching thresholds that read these outputs (R4 language share, authenticity
  0.35 sponsored share)."""

# ---------- sections ----------


def phase4_table_note() -> list[str]:
    return [
        "The A and best-trial columns score tags / formats with per-label thresholds; the C1 final "
        "column uses its D141 decision rule (shrunk) — hence tags 0.609 (best C1 trial) vs 0.740 "
        "(final).",
        "",
    ]


def recheck_line(s: dict) -> str:
    r = s["phase6"].get("recheck_agreement")
    if not r:
        return "- **Intra-rater agreement** (25-item self-recheck of the error coding): pending."
    p, g = r["primary_code"], r["g1_vs_not_g1"]

    def pct(x: float) -> str:
        return f"{x:.0%}"

    return (
        f"- **Intra-rater agreement** ({r['items']}-item self-recheck of the error coding, same coder "
        f"after a gap; D184): primary code {pct(p['agreement'])} [{pct(p['agreement_ci95'][0])}, "
        f"{pct(p['agreement_ci95'][1])}], Cohen's κ {p['kappa']:.2f} [{p['kappa_ci95'][0]:.2f}, "
        f"{p['kappa_ci95'][1]:.2f}]; G1 vs not-G1 {pct(g['agreement'])} [{pct(g['agreement_ci95'][0])}, "
        f"{pct(g['agreement_ci95'][1])}], κ {g['kappa']:.2f} [{g['kappa_ci95'][0]:.2f}, "
        f"{g['kappa_ci95'][1]:.2f}] (G1 on {g['g1_first']} items the first time, "
        f"{g['g1_recheck']} on the recheck). "
        "Moderate consistency on the exact code, better on gold-wrong vs not; it measures "
        "consistency, not the anchoring bias (D147)."
    )


def summary_table(s: dict) -> list[str]:
    rows = []
    for dim in DIMENSIONS:
        ch = next(r for r in s["leaderboards"]["test"][dim]["systems"] if r.get("chosen"))
        p = s["phase9"]["test"]["chosen_minus_production"][dim]["pooled"]
        rows.append([dim, ch["system"], f3(ch["pooled"]["value"]), diff(p)])
    return table(["Dimension", "Chosen system", "Test score", "Δ vs production today*"], rows)


def rq_values(s: dict, better: int) -> dict:
    fv = s["leaderboards"]["final_validation"]

    def cmp(dim: str, a: str, b: str) -> str:
        v = {r["system"]: r["pooled"]["value"] for r in fv[dim]["systems"]}
        return f"{b} {v[b]:.3f} vs {a} {v[a]:.3f}"

    st = s["phase7"]["C"]["stability"]["M1"]
    f5 = s["phase8"]["fewshot"]["C"]["subcategory"]
    bal = s["phase8"]["balanced_head_update"]["C"]["head_update_balanced"]["100"]
    return {
        "rq1_sub": cmp("subcategory", "A", "C1"),
        "rq1_tags": cmp("subject_tags", "A", "C1"),
        "rq1_fmt": cmp("editorial_format", "A", "C1"),
        "rq1_int": cmp("intent", "A", "C1"),
        "rq1_cat": cmp("category", "C1", "A"),
        "rq1_com": cmp("commercial_intent", "C1", "A"),
        "better": better,
        "rq3_a": "−0.006 [−0.013, −0.001] vs model only",
        "rq3_b": "+0.013 [+0.006, +0.023]",
        "rq3_lang": "+0.000 macro-F1",
        "rq4_val": f"{s['phase7']['C']['methods']['M1']['top1']['value']:.1%}",
        "rq4_pub": f"{s['phase7']['C']['methods_public_majority']['M1']['top1']['value']:.1%}",
        "rq4_test": f"{s['phase9']['test']['creator_profiles']['top1']['value']:.1%}",
        "rq4_20r": f"{st['random:20']['top1']:.3f}",
        "rq4_20m": f"{st['most_recent:20']['top1']:.3f}",
        "rq5_20": f"{f5['methods']['prototype']['20']['ap']['mean']:.2f}",
        "rq5_full": f"{f5['full_retrain_upper_bound']['ap']:.2f}",
        "rq5_zs": f"{f5['methods']['zero_shot']['0']['ap']['mean']:.2f}",
        "rq5_bal": f"{bal['f1']['mean']:.2f} (F1)",
    }


def phase2_section(s: dict) -> list[str]:
    p2 = s["phase2"]
    tr = [[r["platform"], r["split"], f"{r['posts']:,}", r["body_tokens_median_p90"],
           r["truncated_128"], r["truncated_256"], r["truncated_512"]] for r in p2["truncation"]]  # fmt: skip
    sig = [[r["platform"], r["label"], f"{r['posts']:,}", r["signal_in_features"], r["in_input_128"],
            r["in_input_256"], r["in_input_512"]] for r in p2["signal_in_model_input"]]  # fmt: skip
    g = p2["gate_unclear"]
    h = p2["hand_check"]
    return [
        f"Hand check: {h['ok']} / {h['posts']} posts OK ({h['youtube']} YouTube, "
        f"{h['instagram']} Instagram; nothing over- or under-removed). Typed-link coverage "
        f"{p2['typed_link_coverage']:.1%} (target 90%, accepted as a deviation). The `unclear` "
        f"rule gate fires on {g['posts']} of {g['of']:,} train + validation posts "
        f"({g['posts'] / g['of']:.2%}).",
        "",
        "Share of posts truncated at 128 / 256 / 512 tokens:",
        "",
        *table(
            ["Platform", "Split", "Posts", "Body tokens (median / p90)", "128", "256", "512"], tr
        ),
        "",
        "Commercial signal (disclosure, affiliate, coupon, shop link) kept in the model input: the "
        "Links section raised the YouTube affiliate signal at 256 tokens from "
        f"{p2['youtube_affiliate_signal_at_256_before_links_section']} (the "
        f"{p2['before_links_section_source']}) to the value below.",
        "",
        *table(
            ["Platform", "Label", "Posts", "Signal in features", "In input 128", "256", "512"], sig
        ),
    ]


def masks_section(s: dict) -> list[str]:
    mr = s["data"]["dataset_v1"]["mask_reasons"]
    rows = []
    for dim in DIMENSIONS:
        reasons = mr.get(dim, {})
        total = sum(reasons.values())
        text = ", ".join(f"{k} {v:,}" for k, v in reasons.items()) or "—"
        rows.append([dim, f"{total:,}", text])
    return [
        "Phase 1 field states: a masked field is left out of training and scoring for that "
        "dimension only. Tags and formats are trained positives-only (posts with at least one "
        "label; D69), so their `never_reviewed` masks are expected.",
        "",
        *table(["Dimension", "Posts not used for this dimension (all splits)", "Reasons"], rows),
    ]


def cost_section(s: dict) -> list[str]:
    c = s["cost"]
    m = c["c1"]
    tp = c["pipeline_cpu_6_threads"]
    rows = [
        [fam, tp["used"][f"{k}_posts_per_s"], tp["length_sorted_supplementary_D168"][f"{k}_posts_per_s"]]
        for fam, k in (("A", "A"), ("B / B+", "B"), ("C1", "C1"))
    ]  # fmt: skip
    return [
        f"C1 (`6965d8b6`): {m['parameters_total_m']} M parameters, {m['parameters_trained_m']} M "
        f"trained (LoRA), adapter {m['adapter_mb_fp16']} MB (fp16); {m['gpu_l4_posts_per_s']:,} "
        f"posts/s on an L4 GPU, {m['cpu_6_threads_forward_posts_per_s']} posts/s for the forward "
        f"pass alone on CPU ({m['source']}).",
        "",
        f"Whole pipeline on one 6-thread CPU worker ({tp['cpu_model']}, {tp['posts_timed']} posts; "
        "preprocessing and the language model included), posts/s:",
        "",
        *table(
            ["Family", "Used for selection", "Length-sorted batches (supplementary, D168)"], rows
        ),
        "",
        "C1's 13.2 posts/s (unsorted batches) is a conservative lower bound (D171); the budget is "
        "≥ 5 posts/s, a full re-score of 155,607 posts in ≈ 8.6 h.",
    ]


def data_section(s: dict) -> list[str]:
    d = s["data"]
    ds = d["dataset_v1"]
    rows = []
    for sp in ("train", "validation", "test"):
        x = ds["splits"][sp]
        bp = x["by_platform_provenance"]
        rows.append([sp, f"{x['creators']:,}", f"{bp.get('youtube public', 0):,}",
                     f"{bp.get('instagram public', 0):,}", f"{bp.get('instagram synthetic', 0):,}",
                     f"{x['label_source'].get('ai', 0):,}", f"{x['label_source'].get('imported', 0):,}",
                     f"**{x['posts']:,}**"])  # fmt: skip
    db = d["database"]
    tb = ds["test_label_batch_26nov"]
    pr = ds["prose"]
    return [
        f"Database: {db['posts']:,} posts; {db['profile_creators']:,} creator profiles split by "
        f"creator (train {db['profile_creators_by_split']['train']:,}, validation "
        f"{db['profile_creators_by_split']['validation']:,}, test "
        f"{db['profile_creators_by_split']['test']:,})."
        + (
            " Totals by platform and provenance are pending until the database is up "
            "(integration step)."
            if db.get("by_platform_provenance") is None
            else ""
        ),
        "",
        f"`dataset_v1` (frozen 2026-11-26): {ds['posts']:,} annotated posts from "
        f"{ds['creators']:,} creators.",
        "",
        *table(
            [
                "Split",
                "Creators",
                "YouTube",
                "Instagram public",
                "Instagram synthetic",
                "AI-finalised labels",
                "Imported labels",
                "Posts",
            ],
            rows,
        ),  # fmt: skip
        "",
        f"Test label batch of 26 Nov: {tb['posts']:,} posts (YouTube "
        f"{tb['by_platform'].get('youtube', 0):,}, Instagram {tb['by_platform'].get('instagram', 0):,}), "
        "all AI-finalised. Prose groups: "
        f"{pr['groups']:,} ({pr['repeated_groups']:,} repeated); {pr['validation_seen_in_train']:,} "
        f"validation and {pr['test_seen_in_train']:,} test posts share prose with train (weighted, "
        "flagged, never moved).",
    ]


def leaderboard_section(s: dict) -> list[str]:
    out = []
    for dim in DIMENSIONS:
        lb = s["leaderboards"]["final_validation"][dim]
        rows = []
        for r in lb["systems"]:
            rows.append({"label": r["system"], "value": r["pooled"]["value"],
                         "ci95": r["pooled"].get("ci95"),
                         "color": svg.COLORS["reference"] if r["family"] == "reference" else None})  # fmt: skip
        vals = [r["value"] for r in rows]
        lo = max(0.0, min(v for v in vals if v > 0.05) - 0.1)
        out.append(fig(f"leaderboard_{dim}.svg",
                       svg.dot_ci(rows, f"{dim}: validation {lb['metric']}", lb["metric"], lo=round(lo, 1), hi=1.0),
                       f"{dim} leaderboard"))  # fmt: skip
    return out


def leaderboard_tables(s: dict) -> list[str]:
    rows = []
    for dim in DIMENSIONS:
        lb = s["leaderboards"]["final_validation"][dim]
        for r in lb["systems"]:
            if r["family"] == "reference":
                continue
            rows.append([dim, r["system"], f"{f3(r['pooled']['value'])} {ci(r['pooled']['ci95'])}",
                         f3(r["instagram"]["value"]), f3(r["youtube"]["value"]), f3(r.get("ece"))])  # fmt: skip
    return table(["Dimension", "System", "Validation pooled [95% CI]", "Instagram", "YouTube",
                  "ECE after"], rows)  # fmt: skip


def phase3_table(s: dict) -> list[str]:
    rows = []
    for dim in DIMENSIONS:
        best: dict[str, dict] = {}
        for r in s["leaderboards"]["phase3_validation"][dim]["systems"]:
            fam = r["system"].split()[0]
            if fam == "REF":
                fam = "production today"
            if fam not in best or r["pooled"]["value"] > best[fam]["pooled"]["value"]:
                best[fam] = r
        rows.append([dim] + [f"{f3(best[f]['pooled']['value'])}" if f in best else "—"
                             for f in ("production today", "A", "B", "B+", "Z", "B0")])  # fmt: skip
    return table(["Dimension", "Production today*", "A", "best B", "best B+", "best Z", "best B0"],
                 rows)  # fmt: skip


def phase4_section(s: dict) -> list[str]:
    p4 = s["phase4"]
    rows = []
    for d in C_HEADS:
        c1, c2 = p4["C1"]["dimensions"][d], p4["C2"]["dimensions"][d]
        fin = next(
            r for r in s["leaderboards"]["final_validation"][d]["systems"] if r["system"] == "C1"
        )
        rows.append([d, f"{f3(c1['a']['value'])}", f"{f3(c1['c']['value'])}", f"{f3(c2['c']['value'])}",
                     f"{f3(fin['pooled']['value'])} {ci(fin['pooled']['ci95'])}"])  # fmt: skip
    return [
        f"C1: {p4['C1']['trials']} trials, single best `{p4['C1']['best_overall']['config']}` "
        f"(mean primary {f3(p4['C1']['best_overall']['mean_primary'])}); C2: {p4['C2']['trials']} "
        f"trials, best `{p4['C2']['best_overall']['config']}` "
        f"({f3(p4['C2']['best_overall']['mean_primary'])}). Final C1 (up to 15 epochs, seed 13, "
        "`6965d8b6`): C2 − C1 = +0.0011 [−0.0044, +0.0072], a tie, so C1 (D158).",
        "",
        *table(["Head", "A (Phase 3)", "C1: best trial per head (upper bound, D129)",
                "C2: best trial per head (upper bound, D129)", "C1 final, refit [95% CI]"], rows),
        "",
        *phase4_table_note(),
    ]  # fmt: skip


def learning_curve_section(s: dict) -> list[str]:
    lc = s.get("learning_curve")
    if not lc:
        return ["*Pending: copy the C learning-curve runs locally and rebuild snapshot v7.*"]
    pts = lc["points"]
    xs = [p["train_fraction"] for p in pts]
    series = {d: [(p["train_fraction"], p["heads"][d]["value"]) for p in pts] for d in C_HEADS}
    series["mean of 6 heads"] = [(p["train_fraction"], p["mean_primary"]) for p in pts]
    ymin = max(0.0, min(v for ps in series.values() for _, v in ps) - 0.05)
    chart = fig("learning_curve.svg",
                svg.lines(series, "C1 learning curve (validation)", "share of train", "primary",
                          xticks=xs, xlabels=[f"{x:.0%}" for x in xs], ymin=round(ymin, 1),
                          dashed={"mean of 6 heads"}), "learning curve")  # fmt: skip
    rows = [[f"{p['train_fraction']:.0%}"] + [f3(p["heads"][d]["value"]) for d in C_HEADS] + [f3(p["mean_primary"])]
            for p in pts]  # fmt: skip
    return [
        chart,
        "",
        *table(["Train share", *C_HEADS, "Mean"], rows),
        "",
        "One seed (13) per point, same C1 configuration; values as logged by each training run "
        "(validation, tags / formats at the run's own thresholds), so the 100% point differs "
        "slightly from the refit leaderboard.",
    ]


def phase5_section(s: dict) -> list[str]:
    p5 = s["phase5"]
    sel = s["phase9"]["selection"]["revised_D171"]
    rows = []
    for dim in SINGLE:
        name = sel[dim]["system"]
        c = p5["chosen_calibration"][dim].get(name)
        if not c:
            continue
        rows.append([dim, name, f3(c["temperature"]), f3(c["ece_before"]), f3(c["ece_after"]),
                     f3(c["tau"]), f3(c["at_tau"]["coverage"]), f3(c["at_tau"]["risk_all"]),
                     f3(c["at_tau"]["risk_covered"])])  # fmt: skip
    cats = [r[0] for r in rows]
    chart = fig("calibration_chosen.svg",
                svg.grouped_bars(cats, {"ECE before": [float(r[3]) for r in rows],
                                        "ECE after": [float(r[4]) for r in rows]},
                                 "Chosen systems: ECE before / after temperature (validation)", "ECE",
                                 ymax=0.15), "calibration")  # fmt: skip
    r = p5["rules"]
    links = " · ".join(f"[{d} reliability](phase5/reliability_{d}.svg), [risk–coverage](phase5/risk_coverage_{d}.svg)"
                       for d in SINGLE)  # fmt: skip
    return [
        "Rules kept (M4 hybrid): the disclosure rule for commercial intent "
        f"(`{', '.join(r['commercial']['kept'])}`) and the other-Indic script rule for language "
        f"(`{', '.join(r['language']['kept'])}`).",
        "",
        *table(
            [
                "Dimension",
                "Chosen",
                "T",
                "ECE before",
                "ECE after",
                "τ",
                "Coverage at τ",
                "Error, all",
                "Error, kept",
            ],
            rows,
        ),  # fmt: skip
        "",
        chart,
        "",
        "Reliability and risk–coverage curves for A / B / B+ (Phase 5): " + links,
    ]


def phase6_section(s: dict) -> list[str]:
    p6 = s["phase6"]
    sig_rows = []
    for dim, abl in p6["input_ablations_B"].items():
        for name, x in abl.items():
            if x["significant"]:
                sig_rows.append([dim, name, f"{x['diff']:+.3f} {sci(x['ci95'])}"])
    codes = p6["error_codes"]["codes"]
    heads = ["commercial_intent", "intent", "language", "subcategory", "subject_tags"]
    keep = [c for c in codes if codes[c]["total"] > 0]
    chart = fig("error_codes.svg",
                svg.stacked_bars([h.replace("_", " ") for h in heads],
                                 {f"{c} {SHORT_CODES.get(c, c)}": [codes[c][h] for h in heads] for c in keep},
                                 "Coded validation errors (50 per head; a row can carry several codes)",
                                 "rows"), "error codes")  # fmt: skip
    noise = [[h, v["system"], v["g1_rows"], f3(v["observed_post_accuracy"]), f3(v["adjusted_post_accuracy"])]
             for h, v in p6["noise"].items()]  # fmt: skip
    return [
        "Input ablations on B whose 95% interval excludes 0 (Δ = ablation − default; unadjusted — "
        "Holm / Benjamini–Hochberg adjustments in [phase6_report.md](phase6_report.md), D139):",
        "",
        *table(["Dimension", "Ablation", "Δ [95% CI]"], sig_rows),
        "",
        chart,
        "",
        *table(["Head", "System", "G1 rows (of 50)", "Observed accuracy", "Accuracy if G1 rows were right"], noise),
        "",
        "The adjusted accuracy treats every G1 row as a model success; the coder saw the model's "
        "prediction, so it is an optimistic upper bound (D146, D147).",
        "",
        "The top three input ablations confirmed **on C2's best** configuration (D140; not rerun "
        "on the final C1), Δ vs the base run [95% CI], † = interval excludes 0:",
        "",
        *table(["Head", "Tags off", "Boilerplate off", "512 tokens"],
               [[h] + [x[k]["text"]
                       for k in ("tags_off", "boilerplate_off", "len512")]
                for h, x in p6["c_ablations"]["heads"].items()]),
    ]  # fmt: skip


def phase7_section(s: dict) -> list[str]:
    rows = []
    for scope, key in (
        ("public-majority (headline, D156)", "methods_public_majority"),
        ("all creators", "methods"),
    ):
        for sys_, v in s["phase7"].items():
            m = v[key]["M1"]
            rows.append([f"{sys_} — {scope}", m["creators"], f"{f3(m['top1']['value'])} {ci(m['top1']['ci95'])}",
                     f3(m["top2"]["value"]), f3(m["jaccard"]["value"]), f3(m["share_mae"]["value"]),
                     f3(m["category_fit"]["kappa"]), f3(m["sponsored_heavy"]["kappa"])])  # fmt: skip
    st = s["phase7"]["C"]["stability"]["M1"]
    ns = sorted({int(k.split(":")[1]) for k in st})
    series = {f"{mode.replace('_', ' ')} posts": [(n, st[f"{mode}:{n}"]["top1"]) for n in ns]
              for mode in ("random", "most_recent")}  # fmt: skip
    chart = fig("creator_stability.svg",
                svg.lines(series, "Creator profile stability (C, M1): top-1 vs all posts",
                          "posts used per creator", "top-1 agreement", xticks=ns, ymin=0.8),
                "creator stability")  # fmt: skip
    return [
        "Headline: creators whose posts are mostly public (D156); synthetic- and AI-finalised-"
        "majority creators sit at a ceiling (top-1 = 1.0), so the all-creator rows are secondary.",
        "",
        *table(["System", "Creators", "Top-1 [95% CI]", "Top-2", "Jaccard", "Share MAE",
                    "Category-fit κ", "Sponsored-heavy κ"], rows), "", chart]  # fmt: skip


def phase8_section(s: dict) -> list[str]:
    out = []
    fs = s["phase8"]["fewshot"]
    rows = []
    for d in fs["C"]:
        ks = [5, 10, 20, 50, 100]
        series = {}
        for sys_ in ("B", "C"):
            for meth in ("head_update", "prototype"):
                mm = fs[sys_][d]["methods"].get(meth)
                if mm:
                    series[f"{sys_} {meth.replace('_', ' ')}"] = [
                        (k, mm[str(k)]["ap"]["mean"]) for k in ks
                    ]
        up = fs["C"][d]["full_retrain_upper_bound"]["ap"]
        series["C full retrain"] = [(ks[0], up), (ks[-1], up)]
        out.append(fig(f"fewshot_{d}.svg",
                       svg.lines(series, f"Adding '{fs['C'][d]['label']}' back ({d})", "examples k",
                                 "AP of the new label", xticks=ks, dashed={"C full retrain"}),
                       f"few-shot {d}"))  # fmt: skip
        for sys_ in ("B", "C"):
            mm = fs[sys_][d]["methods"]
            rows.append([d, sys_, f3(mm["zero_shot"]["0"]["ap"]["mean"]),
                         f3(mm["prototype"]["20"]["ap"]["mean"]), f3(mm["head_update"]["20"]["ap"]["mean"]),
                         f3(mm["head_update"]["100"]["ap"]["mean"]),
                         f3(fs[sys_][d]["full_retrain_upper_bound"]["ap"])])  # fmt: skip
    bal = s["phase8"]["balanced_head_update"]
    plain = {sys_: fs[sys_]["subcategory"]["methods"]["head_update"] for sys_ in ("B", "C")}
    brows = []
    for sys_ in ("B", "C"):
        b = bal[sys_]["head_update_balanced"]
        brows.append([sys_] + [f"{plain[sys_][k]['f1']['mean']:.2f} → {b[k]['f1']['mean']:.2f}"
                               for k in ("5", "20", "100")]
                     + [f"{b['100']['old_macro']['mean']:.3f}"])  # fmt: skip
    return [*table(["Dimension", "System", "Zero-shot AP", "Prototype k=20", "Head update k=20",
                    "Head update k=100", "Full retrain"], rows), "", *out, "",
            "**Balanced head update (D167, subcategory `restaurants_and_eating_out`).** A plain head "
            "update ranks the new label well (AP) but almost never predicts it; rescaling the k new "
            "rows to the average class weight fixes F1 without hurting the old labels "
            "(F1 of the new label, plain → balanced):", "",
            *table(["System", "k = 5", "k = 20", "k = 100", "Old-label macro-F1 at k = 100"], brows)]  # fmt: skip


def selection_section(s: dict) -> list[str]:
    p9 = s["phase9"]
    rows = []
    for dim in DIMENSIONS:
        a, b = p9["selection"]["revised_D171"][dim], p9["selection"]["original_D166"][dim]
        rows.append(
            [
                dim,
                f"{a['system']} ({a['family']})",
                f3(a["primary"]),
                f"{b['system']} ({b['family']})",
            ]
        )
    t = p9["throughput_posts_per_s"]
    return [
        f"Selection record v1, SHA-256 `{p9['record_sha256']}` (approved D172). Throughput on one "
        f"6-thread CPU worker (posts/s): A {t['A']}, B {t['B']}, C {t['C']} (C: conservative "
        "lower bound, D171).",
        "",
        "Commercial intent is A **+ the disclosure rule** (M4), although M4 is −0.006 [−0.013, "
        "−0.001] against A alone on validation: a deliberate trade-off fixed in the Phase 9 design "
        "before the test, so sponsored decisions are traceable to an explicit disclosure "
        "(auditability for brands); keeping the rule is an integration decision for the team (D180).",
        "",
        *table(
            [
                "Dimension",
                "Chosen at ≥ 5 posts/s (D171)",
                "Validation primary",
                "At ≥ 25 posts/s (D166, sensitivity)",
            ],
            rows,
        ),  # fmt: skip
    ]


def test_section(s: dict) -> tuple[list[str], int]:
    p9 = s["phase9"]
    t = p9["test"]
    rows, better = [], 0
    vt = {"validation": [], "test": []}
    prod_rows = []
    for dim in DIMENSIONS:
        lb = s["leaderboards"]["test"][dim]
        ch = next(r for r in lb["systems"] if r.get("chosen"))
        prod = next(r for r in lb["systems"] if r["system"] == "production today")
        val = next(
            r
            for r in s["leaderboards"]["final_validation"][dim]["systems"]
            if r["system"] == ch["system"]
        )
        p = t["chosen_minus_production"][dim]["pooled"]
        better += p["significant"] and p["diff"] > 0
        rows.append([dim, ch["system"], f3(val["pooled"]["value"]),
                     f"**{f3(ch['pooled']['value'])}** {ci(ch['pooled']['ci95'])}",
                     f3(ch["instagram"]["value"]), f3(ch["youtube"]["value"]),
                     f"{f3(ch['real_instagram']['value'])}", f3(prod["pooled"]["value"]), diff(p)])  # fmt: skip
        vt["validation"].append(val["pooled"]["value"])
        vt["test"].append(ch["pooled"]["value"])
        prod_rows.append({"label": dim, "value": p["diff"], "ci95": p["ci95"],
                          "color": svg.COLORS["test"] if p["significant"] else "#999"})  # fmt: skip
    c1 = fig("validation_vs_test.svg",
             svg.grouped_bars(list(DIMENSIONS), vt, "Chosen systems: validation vs test", "primary"),
             "validation vs test")  # fmt: skip
    c2 = fig("chosen_vs_production.svg",
             svg.dot_ci(prod_rows, "Chosen − production today on test (paired, 95% CI)", "difference",
                        lo=-0.1, hi=0.3, zero=True, ticks=4), "chosen vs production")  # fmt: skip
    seeds = [[d, f3(x["c1_seeds"]["per_seed"]["13"]), f3(x["c1_seeds"]["per_seed"]["14"]),
              f3(x["c1_seeds"]["per_seed"]["15"]), f"{f3(x['c1_seeds']['mean'])} ± {f3(x['c1_seeds']['sd'])}"]
             for d, x in t["dimensions"].items() if x.get("c1_seeds")]  # fmt: skip
    ab = [
        [d, f3(a["coverage"]), f3(a["error_all"]), f3(a["error_covered"])]
        for d, a in t["abstain"].items()
    ]
    g = t["gate_unclear"]
    un = p9.get("category_unclear_abstain") or {}
    cp = t["creator_profiles"]
    out = [
        *table(
            [
                "Dimension",
                "Chosen",
                "Validation",
                "Test [95% CI]",
                "Instagram",
                "YouTube",
                "Real Instagram",
                "Production today*",
                "Chosen − production [95% CI]",
            ],
            rows,
        ),  # fmt: skip
        "",
        "\\*Production today: possible overlap with its training data; a reference only.",
        "",
        c1,
        "",
        c2,
        "",
        "**C1 seeds** (seed 13 deployed; D160):",
        "",
        *table(["Dimension", "Seed 13", "Seed 14", "Seed 15", "Mean ± SD"], seeds),
        "",
        "**Abstain** (τ from validation, target coverage 0.90):",
        "",
        *table(["Dimension", "Coverage", "Error, all", "Error, kept"], ab),
        "",
        f"Category `unclear` ({un.get('posts', '—')} test posts, not a class): A abstains on "
        f"**{un.get('abstain', '—')}** ({un.get('abstain_rate', 0):.1%}); the rule gate caught "
        f"{g['true_positives']} (precision {g['precision']:.2f}, recall {g['recall']:.3f}).",
        "",
        f"**Creator level** ({cp['creators']} test creators): top-1 "
        f"{f3(cp['top1']['value'])} {ci(cp['top1']['ci95'])}, top-2 {f3(cp['top2']['value'])}, "
        f"category-share MAE {f3(cp['share_mae']['value'])}, category-fit κ "
        f"{f3(cp['category_fit']['kappa'])}, sponsored-heavy κ {f3(cp['sponsored_heavy']['kappa'])}.",
    ]
    return out, better


def batch_section(s: dict) -> list[str]:
    out = []
    names = {
        "sl_platform": "platform",
        "sl_label_source": "label source",
        "sl_label_batch": "label batch",
    }
    for dim in ("category", "commercial_intent"):
        dg = s["phase9"]["diagnostics"][dim]
        rows = []
        for split in ("validation", "test"):
            x = dg[split]
            items = [("all", x["all"])] + [
                (f"{names[c]}: {k}", v) for c in names for k, v in x.get(c, {}).items()
            ]
            for lab, v in items:
                if "A" not in v:
                    continue
                rows.append([split, lab, f"{v['posts']:,}", f3(v["A"]), f3(v["C1"]),
                             f"{v['C1_minus_A']:+.3f}{SIG if v['significant'] else ''} {sci(v['C1_minus_A_ci95'])}"])  # fmt: skip
        out += [f"**{dim}** (A vs C1; diagnostics only, D174)", "",
                *table(["Split", "Slice", "Posts", "A", "C1", "C1 − A [95% CI]"], rows), ""]  # fmt: skip
    return out


def decisions_section(s: dict) -> list[str]:
    by_phase: dict[str, int] = {}
    for d in s["decisions"]:
        by_phase[d["phase"]] = by_phase.get(d["phase"], 0) + 1

    def order(p: str) -> float:
        head = p.split()[0].split("–")[0]
        return float(head) + (0.5 if "addendum" in p else 0) if head.isdigit() else 99.0

    rows = [[p, n] for p, n in sorted(by_phase.items(), key=lambda x: order(x[0]))]
    details = ["<details><summary>All decisions (first sentence)</summary>", ""]
    details += table(["Id", "Phase", "Decision"],
                     [[d["id"], d["phase"], d["decision"].split(". ")[0][:220].replace("|", "/")]
                      for d in s["decisions"]])  # fmt: skip
    details += ["", "</details>"]
    return [*table(["Phase", "Decisions"], rows), "", *details]


def deviations_section(s: dict) -> list[str]:
    return table(["Date", "Change", "Reason"],
                 [[d["date"], d["change"].replace("|", "/"), d["reason"].replace("|", "/")]
                  for d in s["deviations"]])  # fmt: skip


def build(s: dict) -> str:
    test_lines, better = test_section(s)
    h = s["history"]
    L = [
        "# Content understanding: final results",
        "",
        "Research report of the content-understanding experiment (IIT Bombay capstone, BrandBridge "
        "AI). Aggregates only; examples are synthetic. Source of every number: "
        f"[{SNAPSHOT.name}]({SNAPSHOT.name}). "
        f"{SIG} = 95% creator-bootstrap interval excludes 0.",
        "",
        "## 1. Summary",
        "",
        SUMMARY.format(better=better),
        "",
        *summary_table(s),
        "",
        "\\*Production today: possible overlap with its training data; a reference only.",
        "",
        "## 2. Answers to the research questions",
        "",
        RQS.format(**rq_values(s, better)),
        "",
        "## 3. Pipeline",
        "",
        PIPELINE,
        "",
        "## 4. Problem and taxonomy",
        "",
        PROBLEM,
        "",
        "## 5. Data",
        "",
        *data_section(s),
        "",
        *masks_section(s),
        "",
        "## 6. Protocol",
        "",
        PROTOCOL.format(sig=SIG),
        "",
        PHASES,
        "",
        "## 7. Methods",
        "",
        METHODS,
        "",
        "## 8. Results by phase (validation)",
        "",
        "### Phase 2: preprocessing (`preprocess_v2`)",
        "",
        *phase2_section(s),
        "",
        "### Phase 3: baselines",
        "",
        *phase3_table(s),
        "",
        "\\*Production today on validation: possible overlap with its training data. Tags and "
        'formats in this table use per-label thresholds; the Phase 9 and "final" columns use each '
        "system's D141 decision rule (hence A tags 0.681 here vs 0.719 in Phase 9).",
        "",
        "### Phase 4: fine-tuned model C and the learning curve",
        "",
        *phase4_section(s),
        "",
        *learning_curve_section(s),
        "",
        "### Phase 5: rules, calibration, abstain",
        "",
        *phase5_section(s),
        "",
        "### Phase 6: ablations and error analysis",
        "",
        *phase6_section(s),
        "",
        "### Phase 7: creator profiles (validation)",
        "",
        *phase7_section(s),
        "",
        "### Phase 8: extensibility",
        "",
        *phase8_section(s),
        "",
        "### Phase 9: final validation leaderboard and selection",
        "",
        SELECTION,
        "",
        *leaderboard_tables(s),
        "",
        *leaderboard_section(s),
        "",
        *selection_section(s),
        "",
        "## 9. Cost and efficiency",
        "",
        *cost_section(s),
        "",
        "## 10. Test results (one-time run)",
        "",
        *test_lines,
        "",
        "### By label batch and label source",
        "",
        *batch_section(s),
        "## 11. Findings",
        "",
        FINDINGS,
        "",
        "## 12. Limitations",
        "",
        LIMITATIONS.format(recheck=recheck_line(s)),
        "",
        "### Deviations from the protocol (§9)",
        "",
        *deviations_section(s),
        "",
        "## 13. Decisions summary",
        "",
        "Full text: [DECISIONS.md](DECISIONS.md).",
        "",
        *decisions_section(s),
        "",
        "## 14. Follow-up experiments",
        "",
        FOLLOWUPS,
        "",
        "## 15. Reproducibility",
        "",
        f"- Selection record SHA-256 `{s['meta']['record_sha256']}`; dataset, preprocessing and "
        "vector hashes in the record's `inputs`.",
        "- Code: `backend/app/ml/training/content_understanding/` (experiments per phase); "
        "notebooks are thin runners committed without outputs; data, models and runs stay local "
        "or on the private Drive.",
        f"- Monastery snapshots in the repo: v{', v'.join(str(v) for v in h['versions'])}. "
        f"{h['note']}",
        "",
    ]
    return "\n".join(L)


def main() -> None:
    s = json.loads(SNAPSHOT.read_text())
    (DOCS / "final_report.md").write_text(build(s))
    print(
        json.dumps(
            {"report": str(DOCS / "final_report.md"), "figures": len(list(FIG.glob("*.svg")))}
        )
    )


if __name__ == "__main__":
    main()
