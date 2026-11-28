# BrandBridge Content Understanding — Detailed Report

Nov 28, 2026 · @mohit gupta

## How to read this report

This report explains every part of the content-understanding experiment, and why each step exists. Each section follows the same order:

1. **What it is**, in plain words.
2. **How it works**, often with a small diagram or example.
3. **How we tested it.**
4. **What we found**, with the numbers.
5. **The catch**: limits, surprises and what we did about them.

The short results summary lives in *BrandBridge Content Understanding — Final Results*. Every number here comes from the same source: `monastery_snapshot_v8.json` on branch `feature/content-understanding`.

**Four terms appear in almost every section:**

- **F1 score.** A score between 0 and 1 that balances two questions. When the model says "food", how often is it right (precision)? Of all the real food posts, how many did it find (recall)? F1 is high only when both are high.
- **Macro-F1.** The F1 of each label, averaged with equal weight. A rare label counts as much as a common one, so a model cannot score well by getting only the big labels right. This is the main score for most dimensions; editorial format uses micro-F1, which pools all decisions together.
- **Validation and test.** Validation is the set of posts used to make every choice. Test is a separate, sealed set, opened exactly once at the end to measure the final choice honestly.
- **95% interval and †.** Every score comes with a range from re-running the evaluation on creators drawn at random, many times. When a difference between two models is marked †, its range does not include zero, so the difference is unlikely to be luck.

## 1. The big picture

BrandBridge matches creators with brands, so it must know what each creator posts about. It learns that from post captions: the text a creator writes, plus hashtags and links. The experiment built and tested the step that reads one caption and returns seven labels.

**Why seven labels and not one?** A brand asks several questions about a creator at once:

- What is their niche? (category, subcategory, subject tags)
- What kind of posts do they make? (editorial format)
- Why do they post? (intent)
- How much of it is paid promotion? (commercial intent)
- Which language do they write in? (language)

**What happens to a caption.** Read the diagram from top to bottom:

&#91;embedded content: the selected pipeline · selection record v1 (D172)\]

1. The caption is cleaned and rebuilt into a standard input (Section 4).
2. Two models read it. Model **A** counts words and decides category, commercial intent and language. Model **C1** understands meaning and decides subcategory, tags, format and intent (Sections 6–7).
3. Two simple rules can override A where they fire, and every score is made honest about its confidence. A post the model is unsure about is marked "needs review" instead of guessed (Section 8).
4. The labels of all a creator's posts are counted into a creator profile (Section 10), which feeds matching.

**The result in one line.** On the sealed test set, this pipeline is significantly better than production today on 6 of 7 dimensions (Section 12).

## 2. Taxonomy and the seven dimensions

A taxonomy is the fixed list of labels a model may choose from, each with a written definition. This experiment used taxonomy v1.1-draft: 211 terms, each with a definition and cue words. The definitions for all 74 subcategories and 90 subject tags were written and approved on 26 Nov, before any model ran.

| Dimension | Labels | One or many per post? | What it answers |
| --- | --- | --- | --- |
| Category | 14 + `unclear` | One | The main domain, for example `food_and_cooking` |
| Subcategory | 74 | One, inside its category | The narrower topic, for example `restaurants_and_eating_out` |
| Subject tags | 90 | Zero or more | Specific subjects, for example `street_food` |
| Editorial format | 16 | Zero or more | The shape of the post, for example `comparison` |
| Intent | 6 + `unclear` | One | The purpose behind the post |
| Commercial intent | 4 | One | `organic`, `brand_sponsored`, `affiliate_marketplace` or `self_promotion` |
| Language | 5 | One | `english`, `hindi`, `hinglish`, `other_indian` or `unclear` |

**Single-label vs multi-label.** A post has one category but can carry several subject tags. The two kinds are modelled differently:

- A **single-label** dimension asks "which one?" The model spreads 100% of its confidence across the labels and picks the highest.
- A **multi-label** dimension asks "which of these, if any?" The model scores each label on its own, from 0 to 1, and a threshold decides which are switched on (Section 9 explains how those thresholds were set).

**`unclear` is not trained as a class.** For category and intent, `unclear` means the caption gives no basis for a judgement. The model is never taught it as a label. Unclear posts are caught by a rule or by abstaining instead (Section 8). Language `unclear` is different: it is a real, trained class.

**Which labels count in the headline score.** A label counts only if it is *measurable*: at least 20 posts from at least 5 creators, in both validation and test. With fewer, a single creator could swing its score. Labels below that bar are still trained and reported, marked as low support. To be *trainable*, a label needs at least 50 training posts from at least 10 creators.

## 3. The data and keeping the test honest

The experiment used `dataset_v1`, frozen on 26 Nov: 98,377 labelled posts from 1,601 creators. Freezing means the labels could not change while models were being compared, so every model saw exactly the same data.

| Split | Creators | Posts | YouTube | Instagram (public) | Instagram (synthetic) |
| --- | --- | --- | --- | --- | --- |
| Train | 1,127 | 75,007 | 47,517 | 2,156 | 25,334 |
| Validation | 240 | 16,310 | 10,348 | 371 | 5,591 |
| Test | 234 | 7,060 | 4,657 | 258 | 2,145 |

**Why split by creator, not by post.** A creator writes in a recognisable style, with the same hashtags, sign-offs and links. If one creator's posts were spread across train and test, a model could recognise the creator rather than understand the post, and the test would look better than reality. So every creator's posts sit in exactly one split, and the test measures how the model does on creators it has never seen.

**Repeated text.** Some captions repeat almost word for word, such as a creator's standard description. Posts sharing the same prose were grouped and weighted 1/n, so a caption repeated 20 times counts like one caption. 2,915 validation and 1,108 test posts share prose with train; they were flagged, not moved.

**Masks: "we don't know" is not "no".** Sometimes a field was never reviewed, or the reviewer could not decide. Those fields were *masked*: left out of training and scoring for that dimension only, never treated as a wrong answer. For example, 9,611 intent fields were masked because the annotators had recorded "promote", which is a commercial question rather than an intent.

**Positives-only tags and formats.** Most posts were never reviewed for tags or formats, so a missing tag usually means "not checked", not "absent". The tag and format models therefore learn only from posts with at least one confirmed label, and give absent labels a reduced, weak-negative weight. One consequence: precision for tags and formats is a lower bound, because a correct tag the annotator simply didn't add still counts as a mistake.

**The sealed test.** The test file was stored separately and readable only by the final-run script, which was locked to the hash of the approved selection record. It was opened once, on 28 Nov, after every choice was final.

**The catch.** Most Instagram posts are synthetic, so "Instagram" and "synthetic" are confounded. The real-Instagram test slice is small: 258 posts from 17 creators. Results are therefore reported for Instagram, YouTube and combined, and for public vs synthetic where it matters.

## 4. Preparing a caption: preprocess\_v2

A raw caption is messy: YouTube descriptions carry subscribe requests, chapter timestamps, legal text and link lists, and Instagram captions carry dozens of hashtags. `preprocess_v2` turns every caption into one standard, model-ready input. It was frozen before any model was compared, so every model reads exactly the same text.

**The steps, in order:**

1. **Clean the text.** Normalise characters and whitespace, and collapse runs of repeated emoji.
2. **Remove boilerplate lines.** "Subscribe and hit the bell", contact lines, chapter lists ("0:00 Intro") and legal disclaimers say nothing about the topic but use up space. Lines with a disclosure or a coupon code are always kept, because they matter for commercial intent.
3. **Mask people.** @handles and emails become `@user`, so the model can't memorise names. The number of mentions is kept as a feature.
4. **Type the links.** A raw URL means little to a model, so each link becomes a phrase: `amzn.to/…` → "marketplace link", a shortener → "shortened link". Creator-owned domains stay private and fall back to URL patterns or "other".
5. **Sort the hashtags** into three kinds, checked in this order: *disclosure* (`#ad`, `#sponsored`, never dropped), *generic* (`#viral`, `#reelsviral`, which say nothing about the topic), and *content* (`#streetfood`). Content tags are split into words and collected into a Tags section.
6. **Build the input**: `query: {cleaned body} | Tags: {content tags} | Links: {link types}`. Empty sections are left out.
7. **Cut at 256 tokens.** A token is a word piece. The Tags and Links sections are fitted first, so a long body is cut rather than the signals.

**A worked example** (synthetic caption):

| Step | Text |
| --- | --- |
| Raw | Loved this serum!! ✨✨✨ Use code GLOW10 @brandname #ad #skincare #viral amzn.to/xyz |
| Model input | query: Loved this serum!! ✨ Use code GLOW10 @user \| Tags: skincare \| Links: marketplace link |
| Kept as features | disclosure = yes (`#ad`), coupon = yes, generic tags = 1, mentions = 1 |

**How we checked it.**

- **A hand check.** 150 cleaned training captions (100 YouTube, 50 Instagram) were read line by line against the raw text. All 150 were correct: nothing important removed, nothing useless left in. The targets were at most 2% over-removed and 10% under-removed.
- **Signal kept.** We measured how often a commercial signal survives into the 256-token input. Before the Links section, only 78% of YouTube affiliate posts kept their affiliate signal; with it, 97.9% do.
- **Length.** At 256 tokens, 35–40% of YouTube captions are cut, against under 3% of Instagram captions. Section 9 tests whether a longer input helps. It didn't.

**A finding along the way.** Hindi hashtags in Devanagari script were stored by the platform adapters cut short at the first vowel sign: 97.6% of stored Devanagari tags in train are fragments, often a single letter. `preprocess_v2` drops those fragments and reads the full hashtags from the caption instead. Production today still uses the fragments, so this was flagged to the team.

**The catch.** Typed-link coverage reached 87.2%, below the 90% target, because creator-owned domains are deliberately kept out of the shared list. This was accepted and logged as a deviation.

## 5. Embeddings and e5: turning text into numbers

A model cannot read words; it reads numbers. An **embedding** turns a whole caption into a list of numbers, here 384 of them, so that captions with similar meaning get similar lists.

**How it works.** Picture each caption as a point in a space with 384 directions. The encoder is trained on huge amounts of text to place sentences that mean the same thing close together:

- "best budget phone" and "sasta accha phone" (Hinglish for "cheap good phone") land close together.
- "easy paneer recipe" lands far from both.

The distance between two points measures how similar two captions are in meaning, even when they share no words.

**Which encoder.** We used **multilingual-e5-small**: 118 million learned weights, trained on many languages, which matters for Hindi and Hinglish captions. Each input starts with ` query:  `, the prefix e5 expects. The encoder produces one vector per word piece; we average them (mean pooling) into one vector per caption.

**Two ways to use it:**

| Way | What changes | Used in | Cost |
| --- | --- | --- | --- |
| **Frozen** | Nothing. Vectors are computed once, saved, and a small classifier is trained on top. | Approach B, B+ and the zero-shot Z | Cheap: train the classifier in seconds |
| **Fine-tuned** | The encoder itself is adjusted on our labelled captions, so its sense of "similar" bends toward our labels. | Approach C | Needs a GPU for hours |

**A safety rule.** BrandBridge already uses a frozen e5 encoder for matching and search. Fine-tuning never touches that encoder: approach C trains its own copy (and, in C1, only small add-on weights), so matching and search vectors are unchanged.

**How we checked it.** Vectors computed on Colab and on the Mac agreed to a cosine similarity of at least 0.9995, so the same caption gets the same vector wherever it runs.

## 6. Baselines: B0, Z, A, B and B+

A baseline is a simpler model that sets the bar. If a complex model can't beat a simple one, the complexity isn't worth it. We built five, from trivial to strong, and gave every one the same data, the same input and the same tuning budget: at most 20 settings tried per approach.

**B0: guess the most common label.** It always answers the most frequent label (or, for tags, nothing). It needs no learning and shows the floor: any real model must beat it easily.

**Z: zero-shot.** No training on our labels at all. Each label's name, definition and cue words are turned into an e5 vector, and so is the caption; the caption gets the label whose vector is closest. It answers: how far can definitions alone go? Adding cue words to the definitions helped (tags 0.334 vs 0.272 with names only).

**A: count words, then weigh them.** The classic text classifier, and in the end one of our two winners:

1. **TF-IDF** scores every word, word pair and 2–5-letter piece in the caption. A word scores high if it is frequent in *this* caption but rare across all captions, so "paneer" outweighs "the". The letter pieces catch spelling variants: "accha" and "acha" share pieces.
2. **Logistic regression** learns one weight per piece per label ("paneer" pushes toward food, "#ad" toward sponsored) and adds them up into a probability for each label.
3. A few **structured features** sit beside the text: link-type counts, disclosure and coupon flags, hashtag counts, script shares, length.

**B: frozen e5 + a small classifier.** The caption's e5 vector goes into one of three small heads: a linear layer, k-nearest neighbours (find the most similar labelled captions and let them vote), or a small neural network with one hidden layer. It tests whether meaning-based vectors beat word counts without any fine-tuning.

**B+: B plus A's structured features**, to test whether explicit signals add something the vector misses.

**What they scored** (validation; production today shown for reference):

&#91;embedded content: Phase 3 baselines · validation, 16,310 posts\]

**What we learned.**

- **A was the system to beat on 6 of 7 dimensions.** Captions often say their topic and their sponsorship in plain words, which is exactly what word counts capture.
- **Structured features helped where explicit signals matter:** category (+0.017 to +0.019) and commercial intent (+0.046 for the linear head), both significant. They hurt subcategory, tags and intent, where they added noise.
- **Definitions alone are far from enough.** Z reached half of A's score or less on most dimensions; category was its best, at 0.665 against 0.887.

**The catch.** kNN was left out of the B+ vs B verdict *after* we saw that extra columns distort its distance measure. That was a decision made after seeing results, so it is flagged as a limitation; counting kNN would have changed the category verdict from "helps" to "mixed".

## 7. The fine-tuned model C

Model C goes one step beyond B: instead of keeping e5 frozen, it adjusts the encoder on our labelled captions, so its sense of "similar" bends toward what our labels care about.

&#91;embedded content: model C architecture · deployed run 6965d8b6, seed 13\]

**Multi-task: one model, six heads.** Every caption passes through the encoder once, producing one shared vector. Six small heads read that vector, one per dimension. All six are trained together, so learning formats also shapes the vector the subcategory head reads. This is cheaper than six separate models (one to train, store and run), and related tasks can help each other. Language has no head here; it is handled by A.

**Two ways to fine-tune:**

- **C1: LoRA.** The 118 M base weights stay frozen. Small trainable matrices, called adapters, are added beside the attention layers, and only they (with the heads) learn: 0.67 M weights, about 0.6% of the model, saved as a 1.34 MB file. Think of it as clipping lenses onto a camera instead of rebuilding the camera.
- **C2: top 4 layers.** The top 4 layers of the encoder are unfrozen and trained directly. More capacity to adapt, more to store.

**How it was trained.**

- **Loss.** Single-label heads learn with cross-entropy, weighted so rare labels aren't ignored. Multi-label heads score each label separately, with absent tags given a weak weight (Section 3).
- **Hashtag dropout.** During training, content hashtags were hidden 30% of the time, so the model also learns from the body text and doesn't lean only on tags.
- **Early stopping.** After each pass over the data (an epoch), the model was scored on a 10% holdout of *training* creators; training stopped when the score failed to improve for 2 epochs ("patience 2"). Validation was never used to stop training.
- **Tuning.** C1 got 16 trials and C2 9, inside the 20-trial cap; the best C1 setting was then run longer twice, also within the cap. The first C1 trials all peaked at their last epoch, so the epoch limit was raised from 5 to 10 and then 15 for one extended run. That was decided from the holdout curves, not validation, and logged as a deviation.

**What we found.**

| Head | A | C1 (final) | C1 − A |
| --- | --- | --- | --- |
| category | 0.887 | 0.882 | tie |
| subcategory | 0.627 | 0.658 | +0.031† |
| subject tags | 0.719 | 0.740 | +0.021† |
| editorial format | 0.838 | 0.863 | +0.025† |
| intent | 0.757 | 0.791 | +0.034† |
| commercial intent | 0.743 | 0.717 | A ahead (not significant) |

Validation, after the Phase 9 refit; tags and formats use each system's decision rule (Section 9).

- **C1 vs C2 tied**: C2 − C1 = +0.0011 \[−0.0044, +0.0072\]. By the pre-agreed rule, a tie goes to the simpler option, so C1 was chosen.
- **Seeds.** The final C1 setting was trained with three random starting points (seeds 13, 14, 15). Scores varied by an SD of 0.0037, so the result is not luck of one run. Seed 13, the one chosen during tuning, is the deployed model.
- **Structured features in C** (one extra trial) helped commercial intent on each platform separately, but not on the pooled score that the pre-agreed rule used, so they were not kept.

**The catch.** Early stopping with patience 2 reacts to noise: seed 14 stopped at epoch 7 while seeds 13 and 15 ran to 10. It is noted as a limitation, not changed after the fact.

## 8. Rules, calibration and abstain

Three additions sit after the models. A rule can override a model where it is nearly certain; calibration makes the model's confidence mean what it says; abstain lets the model say "not sure" instead of guessing.

### Rules

**What.** A rule is a hand-written check, like "if the caption has a sponsorship disclosure such as `#ad`, the post is brand-sponsored". Rules are transparent: you can point to the exact words that triggered them.

**How they combine with a model.** We compared four ways (M1–M4):

1. **M1, model only.**
2. **M2, rules first:** a rule decides where it fires; a model trained on the rest decides the others.
3. **M3, rules as inputs:** the rule's yes/no is given to the model as an extra feature.
4. **M4, hybrid:** the model decides everywhere, but a rule overrides it where the rule fires.

**The keep test.** A rule was kept only if it was right at least 90% of the time it fired, on validation. Rules were written on train and measured once on validation.

| Rule | Precision | Kept? |
| --- | --- | --- |
| Sponsorship disclosure → brand\_sponsored | 0.981 | Yes |
| Other Indic script (Tamil, Bengali…) → other\_indian | 0.975 | Yes |
| Devanagari script → hindi | 0.845 | No |
| No letters → unclear | 0.800 | No |
| Mixed scripts → hinglish | 0.633 | No |
| Affiliate wording → affiliate | 0.345 | No |
| Self-selling wording → self\_promotion | 0.153 | No |

**What we found.** Rules helped only the weaker frozen model B (M3 +0.036, M4 +0.013, both significant). For A, which already sees the disclosure words, the hybrid was slightly *worse* (−0.006 \[−0.013, −0.001\]), and the script rule changed language by nothing. We kept both rules anyway, as a deliberate trade: every sponsored decision can be traced to an explicit disclosure, which brands can audit (D180).

**A finding.** The affiliate rule failed because about 24% of train posts with affiliate wording or links are labelled affiliate. Many organic YouTube videos carry standard "some links are affiliate links" text. When a post counts as affiliate is now an open question for taxonomy v1.2.

### Calibration

**What.** When a model says "80% sure", it should be right about 80% of the time. Often it isn't: models tend to be over- or under-confident.

**How.** *Temperature scaling* divides the model's raw scores by one number T before turning them into probabilities. T > 1 softens over-confidence, T < 1 sharpens under-confidence. T is learned on validation, cross-fitted by creator so no creator's posts both set T and are scored with it.

**How we measured it.** *Expected calibration error* (ECE) groups predictions into 15 confidence bands and checks the average gap between confidence and accuracy. The target was ECE ≤ 0.05.

**What we found.** Every chosen model met it: subcategory went from 0.060 to 0.021, commercial intent from 0.031 to 0.004, and the rest ended at or below 0.015.

### Abstain

**What.** Below a confidence threshold τ, the system answers "needs review" instead of a label.

**How.** τ was set on validation so that about 90% of posts get an answer.

| Dimension | Coverage at τ | Error, all posts | Error, answered posts |
| --- | --- | --- | --- |
| category | 0.900 | 0.070 | 0.031 |
| subcategory | 0.900 | 0.214 | 0.165 |
| intent | 0.897 | 0.147 | 0.108 |
| commercial intent | 0.898 | 0.060 | 0.029 |
| language | 0.895 | 0.125 | 0.084 |

Skipping about 10% of posts roughly halves the error on category and commercial intent.

**The catch.** Abstain also offers a better way to catch `unclear` posts. On test, the "no letters" rule caught 1 of 162 category-`unclear` posts, while A abstained on 108 of them (67%). An abstain-based `unclear` gate is a follow-up (D176).

## 9. Ablations and error analysis: what mattered

Once the models worked, we asked *why*. Two tools answer that: ablations (switch one thing off and see what breaks) and error analysis (read the mistakes and sort them by cause).

### Ablations

**What.** An ablation changes exactly one thing in the default setup, retrains, and compares. If removing the Tags section lowers the score, the Tags section was doing work.

**How.** All ablations ran first on B (cheap, because its vectors are pre-computed), with the difference measured by a paired creator bootstrap. The three most important were then confirmed on C2's best setup (a fine-tuned model might use long text that frozen vectors can't).

**Multiple testing.** We ran about 61 comparisons. At a 95% level, about 3 would look significant by luck alone. So we also report adjusted p-values (Holm and Benjamini–Hochberg), and treat any effect outside the three pre-registered ones as exploratory.

**What we found on C** (Δ vs the default):

| Change | category | subcategory | subject tags | commercial intent | Verdict |
| --- | --- | --- | --- | --- | --- |
| Remove the Tags section | −0.019† | −0.019† | −0.009† | −0.018† (YouTube −0.073†) | Tags section matters |
| Keep boilerplate lines | +0.001 | −0.009† | +0.008† | +0.005 | Mixed: keep cleaning |
| 512 tokens instead of 256 | −0.002 | −0.009† | +0.005 | +0.000 | Longer input doesn't help |

On B, the Tags section mattered the same way (category −0.021†), and the old `</s>` separator hurt commercial intent (−0.023†). No single input change moved any score by more than 0.03.

### Decision rules for tags and formats

**The problem.** A multi-label head gives each tag a score from 0 to 1, and a threshold decides whether the tag is switched on. We first tuned a separate threshold for every tag. In error coding we saw correct tags scoring 0.93–0.99 still cut, because their thresholds sat even higher.

**Why.** A tag with a few hundred validation posts gives a noisy estimate of its best threshold. Tuning each one separately overfits: thresholds ranged from 0.019 to 0.999 and changed a lot between two halves of the creators.

**The fix.** We compared four rules on validation, cross-fitted by creator:

- one threshold per tag (the original);
- **shrunk thresholds**: each tag's threshold is pulled toward one shared threshold, more strongly when the tag has little data (the same idea as empirical-Bayes shrinkage);
- calibrate each tag, then one shared threshold;
- **top-k**: switch on the k highest-scoring tags, if above a minimum score.

Per-tag thresholds were the worst rule for every system. Shrinkage raised C2's tags from 0.720 to 0.764; top-k (k = 2) raised A's from 0.681 to 0.719. The winning rule per system was applied in the final refit (D141).

### Error analysis

**What.** We drew 250 validation errors, 50 from each weak head, and the user coded each with a fixed codebook: G1 the gold label is wrong; G2 ambiguous; M1 a clear model error; T1 two labels overlap in the taxonomy; and others for truncation, boilerplate and thresholds.

**What we found.**

| Cause | Rows (of 250) |
| --- | --- |
| G1: the gold label is wrong | 107 |
| G2: genuinely ambiguous | 46 |
| M1: a clear model error | 47 |
| Both wrong | 16 |
| T1: taxonomy overlap (all subcategory) | 14 |
| Below threshold (tags) | 8 |
| Other | 12 |

About half the "errors" were not model mistakes. G1 was highest on commercial intent (37 of 50). Truncation and boilerplate caused none of the sampled errors.

**What it means.** Measured scores understate quality. If every G1 row were counted as right, commercial-intent accuracy on those posts would rise from 0.945 to at most 0.989, and tags from 0.517 to at most 0.777. These are upper bounds: one coder, who saw the model's prediction.

**Is the coding consistent?** The coder re-coded 25 rows later, without seeing the first codes. Agreement on the exact code was 68% (κ 0.55, moderate); on "is the gold label wrong?" it was 84% (κ 0.68, substantial). Three of eight disagreements were subcategory T1 recoded as G2, so those two codes blur.

**The catch.** A self-recheck measures consistency, not anchoring: the coder saw the model's answer, which can push toward "the label is wrong". The planned fix is a blind, double-annotated gold set.

## 10. Creator profiles: from posts to a creator

Matching doesn't read single posts; it reads a creator's profile. The profile summarises all their posts: their main niche, the share of each content area, their language mix, and how much of their content is sponsored.

**How a profile is built.** We compared four ways to turn post labels into creator shares:

1. **M1, hard counts:** each post's top label is one vote. This is production's current rule.
2. **M2, confidence-weighted:** each post adds its probabilities, so an unsure post counts for less.
3. **M3:** M2, plus near-duplicate posts sharing one vote, plus newer posts counting more (recency).
4. **M4:** M3 without the posts the model abstained on.

**How we tested it.** For each validation creator, we built the profile twice: once from the model's predictions, once from the true labels. Then we asked how often they agree. The main measure is **top-1 niche agreement**: do both profiles name the same main category? We also measured content-area overlap (Jaccard), the error in category shares, and agreement on the yes/no decisions matching makes, such as "is this creator sponsored-heavy?" (sponsored share above 0.35).

### A worked example: one creator, 25 posts

This example is **synthetic and illustrative**: the captions, the predictions and the "true" labels were made up to show the method, and are not model output. Category names are simplified for reading.

**Step 1: label every post.** "Creator X" is a home cook who also posts some travel and lifestyle. Each of the 25 posts gets its 7 labels from the pipeline; three are shown here.

| # | Caption (synthetic) | Predicted category | True category | Language | Commercial (predicted) |
| --- | --- | --- | --- | --- | --- |
| 1 | Mumbai-style pav bhaji at home, ekdum easy #pavbhaji | Food | Food | hinglish | organic |
| 2 | 5-minute masala oats for busy mornings | Food | Food | english | organic |
| 3 | Ye chutney recipe meri nani ki hai | Food | Food | hinglish | organic |
| 4 | Trying the new air fryer from @user, honest review #ad | Food | Food | english | brand\_sponsored (RULE) |
| 5 | Sunday biryani prep, step by step | Food | Food | english | organic |
| 6 | Weekend in Lonavala, rain + vada pav = perfect | Travel | Travel | hinglish | organic |
| 7 | Paneer tikka without oven, try karo! | Food | Food | hinglish | organic |
| 8 | My kitchen essentials, links below (affiliate) | Food | Food | english | affiliate\_marketplace |
| 9 | Gharelu kadhi chawal, comfort food | Food | Food | hinglish | organic |
| 10 | Packing for Goa: what's in my bag | Travel | Travel | english | organic |
| 11 | Easy eggless chocolate cake | Food | Food | english | organic |
| 12 | Old Delhi street food walk, parathe wali gali | **Food** | **Travel** | hinglish | organic |
| 13 | मसाला चाय बनाने का सही तरीका | Food | Food | hindi | organic |
| 14 | Morning routine + my skincare picks | Lifestyle | Lifestyle | english | organic |
| 15 | Rajma chawal, bas aur kya chahiye | Food | Food | hinglish | organic |
| 16 | 3 curries, one masala, with a spice brand #sponsored | Food | Food | english | brand\_sponsored (RULE) |
| 17 | Mango season special: aamras puri | Food | Food | hinglish | organic |
| 18 | Hill station cafe hopping in Mussoorie | Travel | Travel | english | organic |
| 19 | Diwali sweets: kaju katli at home | Food | Food | english | organic |
| 20 | Use my code FOOD10 on the grocery app | Food | Food | english | brand\_sponsored |
| 21 | Meal prep for the week in 1 hour | Food | Food | english | organic |
| 22 | Home tour: my new kitchen corner | Lifestyle | Lifestyle | english | organic |
| 23 | Protein-packed dal for gym days | **Fitness** | **Food** | hinglish | organic |
| 24 | गाजर का हलवा, सर्दियों की मिठाई | Food | Food | hindi | organic |
| 25 | Tasting a new cold drink, wah kya taste hai | Food | Food | hinglish | **organic** (truly brand\_sponsored, undisclosed) |

The model got 2 categories wrong (posts 12 and 23) and missed one undisclosed sponsorship (post 25).

**Step 2: count the votes (M1).** Each post's top label is one vote, divided by the 25 posts:

| Profile entry | From predictions | From true labels |
| --- | --- | --- |
| Food | 19 / 25 = 0.76 | 19 / 25 = 0.76 |
| Travel | 3 / 25 = 0.12 | 4 / 25 = 0.16 |
| Lifestyle | 2 / 25 = 0.08 | 2 / 25 = 0.08 |
| Fitness | 1 / 25 = 0.04 | 0 |
| Language | hinglish 0.40, english 0.52, hindi 0.08 | the same |
| Sponsored share | 4 / 25 = 0.16 | 5 / 25 = 0.20 |

**What the profile (the creator vector) means.** It is not an embedding. It is a list of shares: for each of the 14 categories, the fraction of the creator's posts in it, plus the same for subcategories, tags, formats, intent and language, and the sponsored share. Matching reads it as "76% food, a travel side-line, writes mostly in English and Hinglish, about 1 in 6 posts sponsored".

**Step 3: judge the profile against the truth.** The reference is the same profile built from the true labels.

| Check | This creator | What it asks |
| --- | --- | --- |
| Top-1 niche | Food = Food: agree | Does matching see the same main niche? |
| Content areas (Jaccard) | {Food, Travel} vs {Food, Travel} = 1.0 | Do the side-niches match? Here a content area is any category with at least 10% of posts, for illustration |
| Share error (MAE) | (0 + 0.04 + 0 + 0.04) / 14 categories ≈ 0.006 | How far off are the shares on average? |
| Sponsored-heavy (share > 0.35) | 0.16 vs 0.20: both "no", agree | Would matching make the same yes/no decision? |

Two wrong posts and one missed sponsorship left every decision unchanged: errors in single posts average out across 25 posts. That is the pattern measured on real creators: top-1 agreement on 92.3% of test creators, share error 0.018. It also shows the weak spot: a sponsorship hidden in plain words (post 25) pulls the sponsored share down, and near the 0.35 line that could flip the decision.

**Step 4: how many posts are enough?** The same comparison was repeated with only 5, 10, 20 or 50 of each creator's posts, sampled at random, against the full profile (the table below).

**What we found.**

- **Plain counting was enough.** M2, M3 and M4 never beat M1 significantly, and recency made things slightly worse. Post-level mistakes largely average out across a creator's posts.
- **Top niche agreement** for creators whose posts are mostly public: A 0.967, C 0.980. Synthetic-majority creators reached a perfect 1.0, so they were set aside as too easy. On the sealed test, 92.3% of creators got the right main niche.
- **The weak spot is "sponsored-heavy".** Agreement (κ) was only 0.41–0.66 on validation and 0.50 on test. Few creators are sponsored-heavy, and commercial labels are the noisiest.

**How many posts are enough?** We took creators with at least 50 posts, sampled n of their posts at random, built a profile, and compared it with the profile from all their posts.

| Posts used | 5 | 10 | 20 | 50 |
| --- | --- | --- | --- | --- |
| Top-1 agreement with the full profile | 0.957 | 0.974 | 0.985 | 0.993 |

With 20 random posts, the main niche matches the full profile 98.5% of the time (96.6% with the 20 most recent). That is why we recommend raising the minimum from 10 to about 20 posts before a profile is trusted.

**The catch.** The reference profile is built from the same noisy labels, so it is not ground truth either. Until commercial labels are re-annotated, the sponsored share should be a soft signal in matching, not a hard filter.

## 11. Extensibility: adding new labels

A taxonomy grows: new trends, new formats. The question was whether a new label can be added *without rebuilding the model*. It can, with about 100 examples, because the expensive part of the model already understands captions and only a thin top layer needs retraining.

### How it works

The model has two parts:

```
caption → [ encoder: e5, 118 M weights ] → 384 numbers → [ head: a small layer ] → label scores
          expensive, needs a GPU                          cheap, trains in seconds or minutes
```

The encoder places captions with similar meaning close together. The head holds roughly one row of 384 weights per label and scores each label. To add "restaurants and eating out":

1. Keep the encoder exactly as it is.
2. Collect about 100 labelled posts for the new label.
3. Retrain **only the head**, on the stored vectors of all old posts plus the 100 new ones.

No caption passes through the big encoder again, because every post's 384 numbers are already saved. So it needs no GPU and no rebuild.

**Why 100 examples are enough.** The encoder already groups restaurant captions together, though it was never told "restaurants" is a label. The head only has to learn which direction in that space means "restaurant", and a direction can be learned from a modest number of examples.

### How we tested it

1. We **hid** three real labels: `restaurants_and_eating_out` (subcategory), `street_food` (subject tag) and `comparison` (format). The models were trained as if these labels didn't exist.
2. We added each back four ways, cheapest first:
   - **Definition only:** compare posts with the label's written description (k = 0 examples).
   - **Prototype:** average the vectors of k example posts; match new posts to that average.
   - **Head update:** the method above.
   - **Full retrain:** the upper bound.
3. We used k = 5, 10, 20, 50 and 100 examples, each from a different creator, repeated 5 times.
4. We scored with **average precision (AP)**: are the true posts ranked above the others? AP doesn't depend on a threshold, which suits a brand-new label.

### What we found (C's vectors)

&#91;embedded content: Phase 8 extensibility · held-out labels restaurants\_and\_eating\_out, street\_food, comparison · validation\]

- **100 examples reach about 90%** of a full retrain for a subcategory or tag.
- **Formats lag** (0.62 vs 0.89). A format like "comparison" is about the structure of a post, not its topic, and the encoder's sense of meaning captures topic better.
- **A definition alone isn't enough** (AP 0.15–0.27).
- **Old labels are unaffected (measured on B):** their macro-F1 changed by at most 0.004.
- C's fine-tuned vectors learned new labels faster than B's frozen ones.

### The catch, and the fix

After a plain head update, the new label was ranked well but almost never predicted: F1 about 0. Its 100 examples sit among about 75,000 old posts, so the head stays shy of choosing it. **AP measures ranking; F1 measures decisions**, which is why both were reported.

The fix: give the new label's examples more weight, using the same class-weighting rule already used in training, fixed in advance rather than tuned (D167).

| k examples | 5 | 20 | 100 |
| --- | --- | --- | --- |
| New-label F1, plain → balanced (C) | 0.02 → 0.11 | 0.01 → 0.20 | 0.13 → 0.53 |

Old-label macro-F1 held at 0.650.

### Discovering candidate labels

Extensibility also needs a way to *find* new labels. We clustered the posts the model was unsure about (low confidence, abstained, or in an "other" class) using HDBSCAN, and described each cluster with its most typical words.

- **Simulated test:** the hidden `street_food` formed a pure cluster (purity 1.00, half of its posts found). `comparison` didn't cluster at all, because a format is structure, not topic.
- **Real discovery:** 8 of 30 clusters were big enough (at least 15 posts from at least 5 creators), for example trekking and adventure travel, flight experiences, bloopers and behind-the-scenes, and relatable comedy. They are candidates for taxonomy v1.2. The other 22 came from 1–4 creators, which signals a creator's style rather than a topic.

**In practice:** a new label starts provisional with a prototype from about 20 examples, moves to a balanced head update at about 100, and is folded into the next full retrain. Format-like labels are better found from definitions and cue words than by clustering.

**Limits.** This was tested on real labels we hid, not on a genuinely new label in production, and the F1 fix was shown on one subcategory.

## 12. Choosing the final models and the one-time test

The choice was made on validation alone, by a rule written before any model ran. Only then was the sealed test opened, once.

### The selection rule

For each dimension, among the finalists A, B, B+ and C1:

&#91;embedded content: selection rule, protocol §6 · throughput limit per D171\]

Read it from the top. A system that fails a hard limit is dropped and the next in rank is checked. A lead counts only if the 95% interval of the difference excludes zero; otherwise the simpler family wins. The two-family limit keeps production to at most two kinds of model.

The result was record v1: A for category, commercial intent and language; C1 for subcategory, tags, format and intent. Its SHA-256 (`4125f8e9…1487`) was recorded and approved before the test.

### The throughput story

A model is only useful if production can afford to run it. We first set a budget of 25 posts per second, but that number was ad hoc, not drawn from a requirement. The measured speeds were A 115.2, B 22.4 and C1 13.2 posts/s, so 25 would have picked A everywhere.

The real requirement: posts are scored by a background worker after sync, not live. At 5 posts/s, re-scoring all 155,607 posts takes about 8.6 hours overnight, and a new creator with 500 posts takes about 100 seconds. So the budget was reset to 5 posts/s, before the selection record and before the test, and logged as a deviation. We also reported both outcomes (a sensitivity analysis): at 25 posts/s, A everywhere would lose 0.021–0.034 on four dimensions.

### The one-time test

The test script could read the sealed file only with the approved record's hash, and left start and done markers. Results on 7,060 posts from 234 unseen creators:

&#91;embedded content: phase9\_test\_report · 7,060 test posts, 234 creators · snapshot v8\]

\*Production may have trained on some test posts, which would flatter it.

**Better than production today on 6 of 7 dimensions**, even with production's possible head start. Every test score is below validation, which is normal: validation was used to choose, so it carries a little optimism.

### Two surprises, and why we didn't switch

On test, C1 beat A on category (+0.024†) and on commercial intent (+0.046†). On validation they had tied, and A had led. Switching now would use the test to make a choice, turning it into a second validation set; its numbers would no longer be honest. So record v1 stands, and we looked for the cause instead:

- **Category:** the drop sits almost entirely in one batch of 2,500 posts labelled on 26 Nov. There, A scored 0.739 against about 0.86 on the earlier labels, which is close to validation. All 162 category-`unclear` posts are in that batch too. It points to a labelling shift in that batch, not a general model weakness.
- **Commercial intent:** C1 is weaker than A on imported labels and stronger on AI-finalised ones, on both splits. Validation was about 50% imported labels, test only 31%. Change the mix and the pooled winner flips, without either model changing.

The A vs C1 question for these two dimensions will be settled on a fresh labelled test set: the 15,896 test posts not yet annotated (D175).

## 13. More data or better labels?

The next investment should go into **cleaner labels first**, and targeted new labels for subject tags second. Three independent pieces of evidence point the same way.

### Evidence 1: the learning curve

**What.** We retrained the final C1 setting on 10%, 25%, 50% and 100% of the training set and scored each on validation. If the score is still climbing steeply at 100%, more labels of the same kind would pay off; if it is flattening, they won't pay much.

&#91;embedded content: Phase 4 learning curve · C1 final setting, seed 13 · validation\]

**What it shows.** Gains shrink as the data doubles: +0.050 from 10% to 25%, +0.028 from 25% to 50%, and only +0.014 from 50% to 100% (about 33,000 more posts). That is the usual pattern of diminishing returns. Subject tags are the exception: still rising by +0.062 from 50% to 100%, so more tag labels would help.

### Evidence 2: the error coding

In 250 sampled validation errors, 107 were coded as the gold label being wrong, and another 46 as ambiguous (Section 9). When a large share of "errors" are label mistakes, the score has a ceiling set by the labels, not by the model, and more labels of the same quality raise that ceiling only slowly. On commercial intent, 37 of 50 sampled errors were wrong gold labels.

### Evidence 3: the test batch

The category drop on test sat almost entirely in one newly labelled batch (Section 12), so how consistently the labels are made matters as much as how many there are.

### The conclusion and the plan

1. **Build a blind, double-annotated gold set** of about 1,000 posts: two annotators, model output hidden, disagreements adjudicated, agreement (κ) reported per dimension. Priority: commercial intent, then language, then subcategory.
2. **Clarify the guidelines** where the error coding found confusion: when a post is affiliate, language code-mixing beyond Hinglish, and overlapping subcategories.
3. **Targeted new labels** for subject tags, where the curve is still rising.

**The catch.** The curve has one seed per point, and the 10% run used all 15 epochs, so the smallest model may be slightly under-trained, making the early slope look steeper than it is.

## 14. Research questions: answers and how we reached them

The five research questions and their expected answers were written down before any model ran. That matters: an answer written afterwards can always be bent to fit the results.

### RQ1: Which approach understands captions best?

**Expected:** fine-tuned C > frozen B > word-count A, with the largest gains on subcategory, tags and format.

**Answer: partly.** C1 won subcategory, tags, format and intent. A tied with C1 on category, beat it on commercial intent, and A's letter-piece model won language. Frozen B never won a dimension.

**How we reached it.** Every approach got the same data, input and tuning budget (Section 6). Each pair was compared by a paired creator bootstrap on validation (Section 7), and the choice was confirmed once on test (Section 12).

### RQ2: How should a caption be prepared?

**Expected:** cleaning, a reserved hashtag section and typed links help, mostly on long YouTube captions.

**Answer: mostly yes, with one surprise.** The Tags section matters most (removing it costs about 0.02 on category). Typed links kept the YouTube affiliate signal in the input (78% → 98%). Cleaning was mixed. The surprise: a longer input (512 tokens) did not help, for B or for C.

**How we reached it.** A hand check of 150 captions, signal-kept measurements, and ablations that change one thing at a time, confirmed on C for the top three (Sections 4 and 9).

### RQ3: Where do simple rules help a learned model?

**Expected:** rules + model beat the model alone on commercial intent and language.

**Answer: not for the chosen models.** For A, the hybrid was −0.006 on commercial intent and ±0 on language. Rules helped only the weaker B. We kept two rules for transparency, not accuracy.

**How we reached it.** Seven candidate rules, a ≥ 90% precision bar, and four ways of combining rules with models (M1–M4), compared on validation (Section 8).

### RQ4: Do post predictions give a correct creator profile?

**Expected:** confidence-weighted counts recover the main niche for most creators from about 20 posts.

**Answer: yes, but simple counting was enough.** Top niche agreed for 98.0% of mostly-public validation creators and 92.3% of test creators. With 20 random posts, agreement with the full profile was 0.985.

**How we reached it.** Profiles from predictions compared with profiles from true labels, four aggregation methods, and a stability curve over 5–50 posts (Section 10).

### RQ5: Can a new label be added without rebuilding?

**Expected:** about 20 examples get close to a full retrain, and a definition alone is a usable start.

**Answer: partly.** About 100 examples reach about 90% of a retrain for subcategories and tags, but not formats. A definition alone is not usable. The new label also needs re-weighting, or it is never predicted.

**How we reached it.** Three real labels were hidden, then added back four ways with 0–100 examples, 5 repeats each (Section 11).

## 15. Limitations and what comes next

The main limit is the labels: they are noisy, and the scores are measured against them. Each limit below is paired with what it affects.

| Limitation | What it affects |
| --- | --- |
| About half the sampled errors were wrong gold labels; AI-finalised labels are not human-verified | Absolute scores understate quality; the model ranking is less affected |
| Most Instagram posts are synthetic; the real-Instagram test slice is 258 posts from 17 creators | Instagram results mostly describe synthetic posts |
| The test set is spent: its results are known | The A vs C1 question needs a fresh labelled test set |
| The 26 Nov test batch behaves differently from earlier labels | The category test score is pulled down by one batch |
| Tags and formats were trained positives-only | Their precision is a lower bound |
| kNN was excluded from one verdict after seeing results | One post-hoc choice, flagged |
| Learning curve: one seed per point; early stopping with patience 2 | Curve shape is approximate |
| The refit and test ran on Python 3.13; production runs 3.12 | A parity check is needed at integration |
| Error coding by one coder who saw the model's answer | Label-noise estimates are upper bounds |

**Deviations from the protocol.** Every change to the locked protocol was dated and logged, and none was decided after seeing test data:

- the throughput budget (25 → 5 posts/s);
- longer training for model C (up to 10–15 epochs);
- the multi-task vs single-task check moved to the follow-up;
- typed-link coverage of 87.2%;
- a T4 GPU instead of an L4;
- one extra structured-features trial.

**What comes next:**

1. **Team review** of these results.
2. **Integration:** one composite bundle (A + C1) under one model id; commercial intent mapped to production's band fields; a full re-score; matching thresholds re-checked. No database schema change is needed.
3. **Follow-up experiment:** relabelling and the blind gold set; A vs C1 on the 15,896 not-yet-annotated test posts; an abstain-based `unclear` gate; the multi-task vs single-task check.
4. **Taxonomy v1.2:** the 8 discovered clusters, a clearer affiliate definition, English mixed with regional languages, and two tags that duplicate subcategories.

## 16. Glossary

| Term | Meaning |
| --- | --- |
| Abstain | Answering "needs review" instead of a label when confidence is below τ |
| Ablation | Switching off one part to see how much it contributed |
| Adapter (LoRA) | Small trainable matrices added to a frozen model; only they learn |
| Average precision (AP) | How well the true posts are ranked above the others, without any threshold |
| Baseline | A simpler model that sets the bar to beat |
| Bootstrap (by creator) | Re-sampling creators many times to see how much a score could vary |
| Calibration | Making "80% sure" mean right about 80% of the time |
| Cross-fitting | Setting a value on one half of the creators and applying it to the other half, so no post sets and uses the same value |
| ECE | Expected calibration error: the average gap between confidence and accuracy |
| Embedding | A list of numbers (here 384) that captures a caption's meaning |
| Epoch | One full pass of training over the data |
| F1, macro-F1 | The balance of precision and recall; macro averages it across labels with equal weight |
| Fine-tuning | Adjusting a pre-trained model on our own labelled data |
| Head | The small output layer that turns the shared vector into scores for one dimension |
| Holdout | Training creators set aside to decide when to stop training |
| Logistic regression | A model that adds up weighted evidence and turns it into a probability |
| Mask | A field left out of training and scoring because its label is unknown |
| Multi-task | One shared model with several heads, trained together |
| Positives-only | Learning only from posts with a confirmed label, giving missing labels a weak weight |
| Precision / recall | Precision: of what the model said, how much was right. Recall: of what was there, how much it found |
| Seed | The random starting point of training; different seeds show run-to-run variation |
| Sealed test | Data kept unread until the final, one-time evaluation |
| Snapshot | A versioned file of results (aggregates only) that the Monastery viewer reads |
| Temperature scaling | Dividing raw scores by one number to fix over- or under-confidence |
| TF-IDF | A word score: high if frequent in this caption but rare across all captions |
| Token | A word piece; the model input is cut at 256 tokens |
| τ (tau) | The confidence threshold below which the system abstains |
