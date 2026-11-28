""" "How it works" per map node (D193), from docs/ml/content-understanding/detailed_report.md §4-11.

Plain wording from the detailed report; every number must also appear in final_report.md or
DECISIONS.md (checked by `numbers_missing`, and by a test; a percentage may appear there as a
decimal, e.g. 30% as 0.3). Snapshot v10 stores it as `explain` on each node.
"""

import re
from pathlib import Path

NUMBER = re.compile(r"(?<![\w.])[+−-]?\d[\d,]*(?:\.\d+)?%?")


def numbers(text: str) -> list[str]:
    """Numbers that must match the report: decimals, percentages and integers of 10 or more."""
    out = []
    for m in NUMBER.findall(text):
        n = m.lstrip("+−-").rstrip(",")
        if "." in n or n.endswith("%") or int(n.replace(",", "").rstrip("%") or 0) >= 10:
            out.append(n)
    return out


def forms(n: str) -> list[str]:
    """A number as written, and a percentage also as a decimal (30% -> 0.3, 0.30)."""
    if not n.endswith("%"):
        return [n]
    v = float(n[:-1].replace(",", "")) / 100
    return [n, f"{v:g}", f"{v:.2f}"]


def numbers_missing(explain: dict, report_text: str) -> dict[str, list[str]]:
    report = report_text.replace("−", "-")
    out = {}
    for node, e in explain.items():
        text = " ".join([*e["summary"], *e["steps"], *e["more"]])
        bad = [n for n in numbers(text) if not any(f in report for f in forms(n))]
        if bad:
            out[node] = bad
    return out


EXPLAIN: dict[str, dict[str, list[str]]] = {
    "caption": {
        "summary": [
            "The only input is the post's caption: the text a creator writes, plus its hashtags and links.",
            "A raw caption is messy: YouTube descriptions carry subscribe requests, chapter timestamps, legal text and link lists, and Instagram captions carry dozens of hashtags.",
            "No images, audio or engagement numbers are used.",
        ],
        "steps": ["Caption text", "Stored hashtags", "Links in the text"],
        "more": [
            "preprocess_v2 turns every caption into one standard, model-ready input. It was frozen before any model was compared, so every model reads exactly the same text.",
        ],
    },
    "preprocess_v2": {
        "summary": [
            "Turns every caption into one standard, model-ready input, frozen before any model was compared.",
            "Removes boilerplate lines (subscribe requests, contact lines, chapter lists, legal text) but always keeps disclosure and coupon lines, because they matter for commercial intent.",
            "Mentions of other accounts and emails become @user; each link becomes a phrase such as \"marketplace link\"; hashtags are sorted into disclosure, generic and content.",
            "Builds query: {cleaned body} | Tags: {content tags} | Links: {link types} and cuts it at 256 tokens, fitting the Tags and Links sections first.",
        ],
        "steps": ["Clean the text", "Remove boilerplate", "Mask people", "Type the links", "Sort the hashtags", "Build input, cut at 256"],
        "more": [
            "Hand check: 150 cleaned training captions (100 YouTube, 50 Instagram) were read line by line against the raw text. All 150 were correct: nothing important removed, nothing useless left in.",
            "Signal kept: before the Links section, 78% of YouTube affiliate posts kept their affiliate signal in the 256-token input; with it, 97.9% do.",
            "Length: at 256 tokens, 35.4% of YouTube train captions are cut (39.5% in validation), against 0.9% of Instagram train captions. A longer input did not help (section 9 of the report).",
            "The catch: typed-link coverage reached 87.2%, below the 90% target, because creator-owned domains are deliberately kept out of the shared list. This was accepted and logged as a deviation.",
        ],
    },
    "B0": {
        "summary": [
            "Always answers the most frequent label (or, for tags, nothing).",
            "It needs no learning and shows the floor: any real model must beat it easily.",
            "Best B0 category macro-F1 on validation: 0.069.",
        ],
        "steps": ["Count labels in train", "Always answer the most common"],
        "more": [
            "A baseline is a simpler model that sets the bar. If a complex model can't beat a simple one, the complexity isn't worth it. Every baseline got the same data, the same input and the same tuning budget.",
        ],
    },
    "Z": {
        "summary": [
            "Zero-shot: no training on our labels at all.",
            "Each label's name, definition and cue words are turned into an e5 vector, and so is the caption; the caption gets the label whose vector is closest.",
            "It answers how far definitions alone can go: not far. Category was its best, at 0.665 against A's 0.887.",
        ],
        "steps": ["Label text → e5 vector", "Caption → e5 vector", "Closest label wins"],
        "more": [
            "Definitions alone are far from enough: Z reached half of A's score or less on most dimensions. Adding cue words to the definitions helped.",
        ],
    },
    "A": {
        "summary": [
            "The classic text classifier, and one of the two winners. TF-IDF scores every word, word pair and 2–5-letter piece; a word scores high if it is frequent in this caption but rare across all captions.",
            "Logistic regression learns one weight per piece per label (\"paneer\" pushes toward food, \"#ad\" toward sponsored) and adds them up into a probability for each label.",
            "A few structured features sit beside the text: link-type counts, disclosure and coupon flags, hashtag counts, script shares, length.",
            "Selected for category, commercial intent (with the disclosure rule) and language (a character n-gram model with the script rule). On test: category 0.815, commercial intent 0.696, language 0.735.",
        ],
        "steps": ["Word + letter pieces (TF-IDF)", "+ structured features", "Logistic regression", "Label probabilities"],
        "more": [
            "A was the system to beat on 6 of 7 dimensions: captions often say their topic and their sponsorship in plain words, which is exactly what word counts capture.",
            "The letter pieces catch spelling variants: \"accha\" and \"acha\" share pieces.",
        ],
    },
    "B": {
        "summary": [
            "The caption's frozen e5 vector (384 numbers) goes into a small head: a linear layer, k-nearest neighbours, or a small neural network with one hidden layer.",
            "It tests whether meaning-based vectors beat word counts without any fine-tuning.",
            "B was never selected.",
        ],
        "steps": ["Caption → e5 vector (frozen)", "Small head", "Label scores"],
        "more": [
            "An embedding turns a whole caption into a list of numbers so that captions with similar meaning get similar lists: \"best budget phone\" and \"sasta accha phone\" land close together, \"easy paneer recipe\" lands far from both.",
            "Frozen means nothing in the encoder changes: vectors are computed once, saved, and a small classifier is trained on top. BrandBridge's matching and search encoder is never touched.",
        ],
    },
    "B+": {
        "summary": [
            "B plus A's structured features, to test whether explicit signals add something the vector misses.",
            "Structured features helped where explicit signals matter (category, commercial intent) and hurt subcategory, tags and intent, where they added noise.",
            "B+ was never selected.",
        ],
        "steps": ["e5 vector", "+ structured features", "Small head"],
        "more": [
            "The catch: kNN was left out of the B+ vs B verdict after we saw that extra columns distort its distance measure. That decision was made after seeing results, so it is flagged as a limitation.",
        ],
    },
    "C1": {
        "summary": [
            "Fine-tunes e5 on our labelled captions with LoRA: the base weights stay frozen and small adapters, added beside the attention layers, learn with the heads.",
            "One model, six heads: every caption passes through the encoder once, and six small heads read the shared vector. Language has no head here; A handles it.",
            "Selected for subcategory, subject tags, editorial format and intent. Validation: 0.658, 0.740, 0.863 and 0.791 (A: 0.627, 0.719, 0.838 and 0.757).",
        ],
        "steps": ["Caption tokens", "e5 + LoRA adapters", "Shared vector", "Six heads"],
        "more": [
            "Think of LoRA as clipping lenses onto a camera instead of rebuilding the camera.",
            "Hashtag dropout: during training, content hashtags were hidden 30% of the time (D89), so the model also learns from the body text and doesn't lean only on tags.",
            "Early stopping used a 10% holdout of training creators (patience 2); validation was never used to stop training.",
            "C1 vs C2 tied, and by the pre-agreed rule a tie goes to the simpler option, so C1 was chosen (D158). Seed 13 is the deployed model.",
        ],
    },
    "C2": {
        "summary": [
            "The top 4 layers of the encoder are unfrozen and trained directly: more capacity to adapt, more to store.",
            "C2 − C1 = +0.0011 [−0.0044, +0.0072] on validation: a tie.",
            "By the pre-agreed rule a tie goes to the simpler option, so C2 was not selected.",
        ],
        "steps": ["Caption tokens", "e5, top 4 layers trained", "Six heads"],
        "more": [
            "Tuning: C1 got 16 trials and C2 9, inside the 20-trial cap.",
        ],
    },
    "category": {
        "summary": [
            "The main domain of a post: 14 categories plus unclear, one per post.",
            "Decided by A: validation 0.887, with C1 tied at 0.882. On test 0.815, the one dimension below production today (−0.026†).",
            "After temperature scaling, τ keeps about 90% of posts: the error on answered posts is 0.031 against 0.070 on all posts.",
            "unclear is not trained as a class: a rule gate fires when no letters are left after cleanup.",
        ],
        "steps": ["A scores 14 categories", "Temperature T", "τ: answer or abstain", "Label or needs review"],
        "more": [
            "On test, the no-letters rule caught 1 of 162 category-unclear posts, while A abstained on 108 of them. An abstain-based unclear gate is a follow-up (D176).",
        ],
    },
    "subcategory": {
        "summary": [
            "The narrower topic inside a category: 74 subcategories, one per post.",
            "Decided by C1 as p(category) × p(subcategory | category). Validation 0.658 against A's 0.627.",
            "On test 0.636, +0.040† vs production today.",
            "After calibration (ECE 0.060 → 0.021), τ keeps 0.900 of posts with error 0.165 on answered posts (0.214 on all).",
        ],
        "steps": ["C1 category head", "C1 subcategory head", "Joint probability", "τ: answer or abstain"],
        "more": [
            "Adding a new subcategory: about 100 examples reach about 90% of a full retrain, because only the thin head is retrained on stored vectors (section 11 of the report).",
            "Two subcategories can overlap in the taxonomy; those error-coding rows (T1) were all subcategory.",
        ],
    },
    "subject_tags": {
        "summary": [
            "Specific subjects, zero or more per post: 90 tags.",
            "Decided by C1: each tag gets a score from 0 to 1, and a threshold switches it on.",
            "Shrunk thresholds (D141) pull each tag's threshold toward one shared threshold, more strongly when the tag has little data.",
            "Validation 0.740 (A 0.719); test 0.677, +0.247† vs production today.",
        ],
        "steps": ["C1 tags head: 90 scores", "Shrunk thresholds", "Tags switched on"],
        "more": [
            "A separate threshold per tag overfits: a tag with a few hundred validation posts gives a noisy estimate of its best threshold, and correct tags scoring above 0.9 were still cut. Per-tag thresholds were the worst rule for every system.",
            "A new tag can be added with about 100 examples; the hidden street_food formed a pure cluster when we looked for candidate labels.",
        ],
    },
    "editorial_format": {
        "summary": [
            "The shape of the post: 16 formats, zero or more per post, at most 2 kept.",
            "Decided by C1 with shrunk thresholds (D141); scored with micro-F1.",
            "Validation 0.863 (A 0.838); test 0.812, +0.183† vs production today.",
        ],
        "steps": ["C1 format head: 16 scores", "Shrunk thresholds", "At most 2 formats"],
        "more": [
            "A format like comparison is about the structure of a post, not its topic, and the encoder's sense of meaning captures topic better: a new format lags behind a new subcategory or tag, and comparison did not cluster at all.",
        ],
    },
    "intent": {
        "summary": [
            "The purpose behind the post: 6 intents plus unclear, one per post.",
            "Decided by C1: validation 0.791 against A's 0.757; test 0.746, +0.043† vs production today.",
            "τ keeps 0.897 of posts; the error on answered posts is 0.108 against 0.147 on all posts.",
        ],
        "steps": ["C1 intent head", "Temperature T", "τ: answer or abstain"],
        "more": [
            "9,611 intent fields were masked, mostly because the annotators had recorded \"promote\", which is a commercial question rather than an intent.",
        ],
    },
    "commercial_intent": {
        "summary": [
            "Is the post paid promotion? organic, brand_sponsored, affiliate_marketplace or self_promotion.",
            "Decided by A plus the disclosure rule: where a sponsorship disclosure such as #ad appears, the rule decides brand_sponsored.",
            "Validation 0.743 (C1 0.717); test 0.696, +0.073† vs production today.",
            "After calibration (ECE 0.031 → 0.004), τ keeps 0.898 of posts with error 0.029 on answered posts (0.060 on all).",
        ],
        "steps": ["A scores 4 classes", "Disclosure rule overrides", "Temperature + τ"],
        "more": [
            "For A, which already sees the disclosure words, the hybrid was slightly worse (−0.006 [−0.013, −0.001]). The rule is kept as a deliberate trade: every sponsored decision can be traced to an explicit disclosure, which brands can audit (D180).",
            "Commercial labels are the noisiest: in error coding, the gold label was most often wrong on commercial intent.",
        ],
    },
    "language": {
        "summary": [
            "Which language the caption is written in: english, hindi, hinglish, other Indian languages or unclear.",
            "Decided by A's character n-gram model with a romanised-Hindi word ratio, plus the other-Indic script rule.",
            "Test 0.735, +0.032† vs production today.",
            "τ keeps 0.895 of posts; the error on answered posts is 0.084 against 0.125 on all posts.",
        ],
        "steps": ["Letter pieces", "Romanised-Hindi ratio + scripts", "Logistic regression", "Script rule"],
        "more": [
            "The script rule changed language by nothing (+0.000 macro-F1); it is kept as a transparent override.",
        ],
    },
    "rules": {
        "summary": [
            "A rule is a hand-written check, like: if the caption has a sponsorship disclosure such as #ad, the post is brand-sponsored. Rules are transparent: you can point to the exact words that triggered them.",
            "M4 hybrid: the model decides everywhere, but a kept rule overrides it where it fires.",
            "A rule was kept only if it was right at least 90% of the time it fired on validation; two passed: the disclosure rule and the other-Indic script rule.",
            "Rules helped only the weaker frozen model B; for A they are kept for auditability (D180).",
        ],
        "steps": ["Does a kept rule fire?", "Yes: the rule decides", "No: the model decides"],
        "more": [
            "We compared four ways to combine rules with a model: model only, rules first, rules as inputs, and the hybrid. Rules were written on train and measured once on validation.",
            "The affiliate rule failed: many organic YouTube videos carry standard \"some links are affiliate links\" text. When a post counts as affiliate is an open question for taxonomy v1.2.",
        ],
    },
    "calibration": {
        "summary": [
            "When a model says it is fairly sure, it should be right about as often as it claims; often it isn't.",
            "Temperature scaling divides the raw scores by one number T before turning them into probabilities; T is learned on validation, cross-fitted by creator.",
            "Below a threshold τ the system answers \"needs review\" instead of a label; τ was set so that about 90% of posts get an answer.",
            "Tags and formats use per-label decision rules instead (D141).",
        ],
        "steps": ["Raw scores", "÷ T", "Probabilities", "≥ τ: answer · < τ: abstain"],
        "more": [
            "Expected calibration error (ECE) checks the average gap between confidence and accuracy; the target was ECE ≤ 0.05. Every chosen model met it: subcategory went from 0.060 to 0.021, commercial intent from 0.031 to 0.004, and the rest ended at or below 0.015.",
            "Skipping about 10% of posts roughly halves the error on category (0.070 → 0.031) and commercial intent (0.060 → 0.029).",
        ],
    },
    "creator_profile": {
        "summary": [
            "Matching reads a creator's profile, not single posts: the main niche, the share of each content area, the language mix and how much is sponsored.",
            "M1, hard counts: each post's top label is one vote. Plain counting was enough: M2–M4 never beat it significantly.",
            "Top-1 niche matches the label-based profile for 98.0% of public-majority validation creators and 92.3% of test creators.",
            "With 20 random posts, top-1 agreement with the full profile is 0.985 (0.966 with the 20 most recent).",
        ],
        "steps": ["Label every post", "Count the votes (M1)", "Shares per label", "Creator profile"],
        "more": [
            "The profile is not an embedding: it is a list of shares, for each category the fraction of the creator's posts in it, plus the same for the other dimensions and the sponsored share.",
            "Errors in single posts largely average out across a creator's posts. The weak spot is \"sponsored-heavy\": few creators are, and commercial labels are the noisiest.",
            "We recommend raising the minimum from 10 to about 20 posts before a profile is trusted.",
        ],
    },
    "matching": {
        "summary": [
            "The creator profile feeds creator-brand matching: niche, content areas, language and sponsored share.",
            "Matching itself was not evaluated in this experiment.",
            "Until commercial labels are re-annotated, the sponsored share should be a soft signal in matching, not a hard filter.",
        ],
        "steps": ["Creator profile", "Matching inputs"],
        "more": [],
    },
}  # fmt: skip


def check(*sources: Path) -> dict[str, list[str]]:
    """Numbers in EXPLAIN that appear in none of `sources` (final_report.md, DECISIONS.md)."""
    return numbers_missing(EXPLAIN, "\n".join(p.read_text() for p in sources))
