# Phase 6 — ablations, slices, confusion, error analysis (validation)

Validation only; the test file is never read. Instagram is mostly synthetic, YouTube all public. Weighted by the 1/n prose weights.

## 1. Input ablations on B (one change at a time; Δ = ablation − default)

Best Phase 3 B head per dimension with its parameters unchanged; MLP heads averaged over 3 seeds; all vectors from one GPU run (`phase6_gpu`, D133). Paired creator bootstrap (1,000; \* = raw interval excludes 0). Multiple comparisons: see the adjusted table below (Holm, Benjamini–Hochberg); effects that do not survive adjustment are exploratory.

| Dimension (head, default) | len128 | len512 | chunk_pool | boilerplate_off | keep_chapter_titles | keep_legal_lines | tags_off | tags_raw | links_off | separator |
|---|---|---|---|---|---|---|---|---|---|---|
| category (mlp, 0.862) | -0.009 | -0.006 * | -0.008 * | -0.006 | -0.004 * | -0.001 | -0.021 * | -0.008 * | -0.005 * | -0.003 |
| subcategory (probe, 0.617) | -0.003 | -0.011 * | -0.000 | +0.008 * | +0.007 * | +0.007 * | -0.009 | +0.008 * | +0.007 * | +0.007 * |
| subject_tags (mlp, 0.658) | -0.002 | -0.010 * | -0.028 * | -0.003 | +0.001 | -0.005 * | -0.010 * | -0.002 | -0.004 * | -0.004 |
| editorial_format (mlp, 0.821) | -0.000 | +0.003 | -0.002 | -0.011 * | +0.006 * | +0.003 | +0.002 | +0.008 * | +0.000 | +0.004 * |
| intent (mlp, 0.755) | -0.004 | +0.008 * | +0.005 | -0.003 | +0.001 | -0.001 | -0.002 | +0.002 | +0.005 | +0.005 |
| commercial_intent (probe, 0.669) | -0.021 * | -0.004 | -0.003 | -0.005 | -0.000 | -0.011 * | -0.007 | -0.013 * | +0.002 | -0.023 * |
| language (mlp, 0.698) | n/a | n/a | n/a | -0.003 | n/a | n/a | n/a | n/a | n/a | n/a |

YouTube posts truncated at 256 tokens (the slice the long-input variants target):

| Dimension | len128 | len512 | chunk_pool | boilerplate_off | keep_chapter_titles | keep_legal_lines | tags_off | tags_raw | links_off | separator |
|---|---|---|---|---|---|---|---|---|---|---|
| category | -0.015 | -0.019 * | -0.022 | -0.016 | -0.009 * | -0.005 | -0.018 * | -0.008 | -0.011 * | -0.006 |
| subcategory | -0.019 | -0.028 * | -0.030 * | +0.005 | -0.002 | +0.006 | -0.027 * | +0.005 | -0.000 | +0.005 |
| subject_tags | -0.001 | -0.003 | -0.047 * | -0.003 | -0.001 | +0.002 | +0.000 | -0.003 | -0.004 | -0.005 |
| editorial_format | -0.013 | -0.002 | -0.025 | -0.016 * | +0.005 | +0.000 | -0.003 | +0.013 * | +0.002 | +0.003 |
| intent | -0.008 | +0.003 | +0.008 | -0.013 | +0.005 | +0.001 | +0.001 | +0.001 | +0.003 | +0.009 |
| commercial_intent | -0.051 * | -0.021 | -0.037 | -0.005 | -0.001 | -0.045 | -0.031 | -0.047 | -0.016 | -0.057 |
| language | n/a | n/a | n/a | -0.008 | n/a | n/a | n/a | n/a | n/a | n/a |

### Input ablations adjusted for multiple comparisons (pooled)

Raw bootstrap p (two-sided, 10,000 creator resamples, +1 correction; intervals use the protocol's 1,000), Holm-adjusted p (family-wise) and Benjamini–Hochberg q (false discovery rate) over this family of 61 comparisons. **confirmed** = Holm p < 0.05; **BH only** = q < 0.05 but not Holm; **exploratory** = neither (including effects whose raw CI excludes 0).

| Comparison | Δ [95% CI] | p | Holm p | BH q | Status |
|---|---|---|---|---|---|
| category / tags_off | -0.021 [-0.033, -0.012] | 0.0002 | 0.0122 | 0.0024 | confirmed |
| subject_tags / chunk_pool | -0.028 [-0.040, -0.016] | 0.0002 | 0.0122 | 0.0024 | confirmed |
| editorial_format / boilerplate_off | -0.011 [-0.018, -0.006] | 0.0002 | 0.0122 | 0.0024 | confirmed |
| editorial_format / keep_chapter_titles | +0.006 [+0.004, +0.009] | 0.0002 | 0.0122 | 0.0024 | confirmed |
| editorial_format / tags_raw | +0.008 [+0.005, +0.011] | 0.0002 | 0.0122 | 0.0024 | confirmed |
| subject_tags / len512 | -0.010 [-0.017, -0.004] | 0.0010 | 0.0560 | 0.0102 | BH only |
| category / links_off | -0.005 [-0.008, -0.002] | 0.0014 | 0.0770 | 0.0122 | BH only |
| category / keep_chapter_titles | -0.004 [-0.007, -0.002] | 0.0022 | 0.1188 | 0.0168 | BH only |
| subcategory / links_off | +0.007 [+0.002, +0.012] | 0.0036 | 0.1908 | 0.0244 | BH only |
| subject_tags / tags_off | -0.010 [-0.020, -0.003] | 0.0054 | 0.2808 | 0.0285 | BH only |
| commercial_intent / separator | -0.023 [-0.042, -0.004] | 0.0054 | 0.2808 | 0.0285 | BH only |
| category / tags_raw | -0.008 [-0.015, -0.002] | 0.0056 | 0.2808 | 0.0285 | BH only |
| subcategory / len512 | -0.011 [-0.019, -0.003] | 0.0078 | 0.3822 | 0.0366 | BH only |
| category / chunk_pool | -0.008 [-0.013, -0.001] | 0.0134 | 0.6431 | 0.0553 | exploratory |
| category / len512 | -0.006 [-0.011, -0.001] | 0.0150 | 0.7049 | 0.0553 | exploratory |
| subcategory / tags_raw | +0.008 [+0.002, +0.016] | 0.0150 | 0.7049 | 0.0553 | exploratory |
| subject_tags / keep_legal_lines | -0.005 [-0.010, -0.001] | 0.0154 | 0.7049 | 0.0553 | exploratory |
| subcategory / keep_chapter_titles | +0.007 [+0.002, +0.014] | 0.0174 | 0.7655 | 0.0588 | exploratory |
| commercial_intent / tags_raw | -0.013 [-0.025, -0.001] | 0.0188 | 0.8083 | 0.0588 | exploratory |
| commercial_intent / len128 | -0.021 [-0.039, -0.004] | 0.0202 | 0.8483 | 0.0588 | exploratory |
| subcategory / keep_legal_lines | +0.007 [+0.001, +0.012] | 0.0212 | 0.8691 | 0.0588 | exploratory |
| editorial_format / separator | +0.004 [+0.001, +0.008] | 0.0212 | 0.8691 | 0.0588 | exploratory |
| subcategory / boilerplate_off | +0.008 [+0.002, +0.017] | 0.0236 | 0.9203 | 0.0626 | exploratory |
| subject_tags / links_off | -0.004 [-0.008, -0.000] | 0.0256 | 0.9727 | 0.0651 | exploratory |
| subcategory / separator | +0.007 [+0.001, +0.014] | 0.0294 | 1.0000 | 0.0717 | exploratory |
| commercial_intent / keep_legal_lines | -0.011 [-0.021, -0.000] | 0.0356 | 1.0000 | 0.0827 | exploratory |
| intent / len512 | +0.008 [+0.000, +0.014] | 0.0366 | 1.0000 | 0.0827 | exploratory |
| category / len128 | -0.009 [-0.020, +0.001] | 0.0738 | 1.0000 | 0.1582 | exploratory |
| category / boilerplate_off | -0.006 [-0.013, +0.001] | 0.0776 | 1.0000 | 0.1582 | exploratory |
| category / separator | -0.003 [-0.008, +0.001] | 0.0778 | 1.0000 | 0.1582 | exploratory |
| subject_tags / separator | -0.004 [-0.009, +0.001] | 0.0904 | 1.0000 | 0.1735 | exploratory |
| subcategory / tags_off | -0.009 [-0.021, +0.001] | 0.0910 | 1.0000 | 0.1735 | exploratory |
| editorial_format / keep_legal_lines | +0.003 [-0.000, +0.006] | 0.0964 | 1.0000 | 0.1782 | exploratory |
| intent / chunk_pool | +0.005 [-0.001, +0.011] | 0.1198 | 1.0000 | 0.2116 | exploratory |
| intent / links_off | +0.005 [-0.001, +0.010] | 0.1214 | 1.0000 | 0.2116 | exploratory |
| intent / separator | +0.005 [-0.001, +0.011] | 0.1332 | 1.0000 | 0.2257 | exploratory |
| commercial_intent / tags_off | -0.007 [-0.017, +0.002] | 0.1444 | 1.0000 | 0.2380 | exploratory |
| subject_tags / boilerplate_off | -0.003 [-0.008, +0.002] | 0.1918 | 1.0000 | 0.3079 | exploratory |
| editorial_format / len512 | +0.003 [-0.002, +0.007] | 0.2374 | 1.0000 | 0.3713 | exploratory |
| intent / boilerplate_off | -0.003 [-0.008, +0.002] | 0.2810 | 1.0000 | 0.4285 | exploratory |
| intent / len128 | -0.004 [-0.012, +0.004] | 0.3182 | 1.0000 | 0.4734 | exploratory |
| commercial_intent / boilerplate_off | -0.005 [-0.018, +0.006] | 0.3732 | 1.0000 | 0.5331 | exploratory |
| intent / tags_raw | +0.002 [-0.003, +0.007] | 0.3758 | 1.0000 | 0.5331 | exploratory |
| editorial_format / tags_off | +0.002 [-0.003, +0.007] | 0.4012 | 1.0000 | 0.5562 | exploratory |
| language / boilerplate_off | -0.003 [-0.009, +0.004] | 0.4462 | 1.0000 | 0.6048 | exploratory |
| intent / keep_chapter_titles | +0.001 [-0.003, +0.005] | 0.4620 | 1.0000 | 0.6126 | exploratory |
| subject_tags / tags_raw | -0.002 [-0.007, +0.003] | 0.4892 | 1.0000 | 0.6349 | exploratory |
| category / keep_legal_lines | -0.001 [-0.006, +0.002] | 0.5113 | 1.0000 | 0.6498 | exploratory |
| commercial_intent / len512 | -0.004 [-0.014, +0.007] | 0.5235 | 1.0000 | 0.6500 | exploratory |
| subject_tags / len128 | -0.002 [-0.010, +0.005] | 0.5327 | 1.0000 | 0.6500 | exploratory |
| intent / keep_legal_lines | -0.001 [-0.004, +0.002] | 0.5643 | 1.0000 | 0.6750 | exploratory |
| subject_tags / keep_chapter_titles | +0.001 [-0.002, +0.003] | 0.6047 | 1.0000 | 0.7094 | exploratory |
| commercial_intent / links_off | +0.002 [-0.005, +0.008] | 0.6167 | 1.0000 | 0.7098 | exploratory |
| commercial_intent / chunk_pool | -0.003 [-0.018, +0.011] | 0.6595 | 1.0000 | 0.7450 | exploratory |
| editorial_format / chunk_pool | -0.002 [-0.016, +0.006] | 0.7373 | 1.0000 | 0.8114 | exploratory |
| intent / tags_off | -0.002 [-0.011, +0.007] | 0.7449 | 1.0000 | 0.8114 | exploratory |
| commercial_intent / keep_chapter_titles | -0.000 [-0.003, +0.002] | 0.8215 | 1.0000 | 0.8644 | exploratory |
| subcategory / len128 | -0.003 [-0.014, +0.009] | 0.8219 | 1.0000 | 0.8644 | exploratory |
| editorial_format / links_off | +0.000 [-0.002, +0.002] | 0.9545 | 1.0000 | 0.9869 | exploratory |
| subcategory / chunk_pool | -0.000 [-0.008, +0.009] | 0.9781 | 1.0000 | 0.9869 | exploratory |
| editorial_format / len128 | -0.000 [-0.009, +0.007] | 0.9869 | 1.0000 | 0.9869 | exploratory |


## 2. Training ablations

| Dimension | 1/n prose weights off (Δ) | Hashtag prior off on B+ (Δ) |
|---|---|---|
| category | -0.002 (IG +0.005 *, YT -0.005) | -0.022 * |
| subcategory | +0.008 * (IG +0.032 *, YT -0.002) | +0.020 * |
| subject_tags | -0.009 * (IG +0.007, YT -0.015 *) | +0.004 |
| editorial_format | +0.004 * (IG +0.017 *, YT -0.007 *) | -0.001 |
| intent | +0.006 * (IG +0.015 *, YT -0.001) | +0.005 |
| commercial_intent | +0.003 (IG +0.027 *, YT -0.011 *) | -0.006 |
| language | -0.002 (IG +0.004 *, YT -0.002) | +0.008 |

Class weights (sqrt inverse frequency − none), from the existing Phase 3 trials at the best C:

| System / dimension | Best uses | Δ pooled | Δ Instagram | Δ YouTube |
|---|---|---|---|---|
| A tfidf-lr / category | sqrt | +0.012 * | -0.003 | +0.017 * |
| A tfidf-lr / subcategory | sqrt | +0.003 | +0.010 | +0.005 |
| A tfidf-lr / intent | none | -0.004 | -0.008 | +0.009 |
| A tfidf-lr / commercial_intent | sqrt | +0.019 * | +0.018 | +0.021 * |
| A tfidf-lr / language | sqrt | +0.018 * | +0.007 | +0.016 |
| B probe / subcategory | sqrt | +0.051 * | +0.065 * | +0.058 * |
| B probe / commercial_intent | sqrt | +0.197 * | +0.248 * | +0.197 * |
| B+ probe / subcategory | sqrt | +0.002 | +0.024 * | -0.007 |
| B+ probe / commercial_intent | sqrt | +0.087 * | +0.086 * | +0.111 * |

### Training ablations adjusted for multiple comparisons (pooled)

Raw bootstrap p (two-sided, 10,000 creator resamples, +1 correction; intervals use the protocol's 1,000), Holm-adjusted p (family-wise) and Benjamini–Hochberg q (false discovery rate) over this family of 23 comparisons. **confirmed** = Holm p < 0.05; **BH only** = q < 0.05 but not Holm; **exploratory** = neither (including effects whose raw CI excludes 0).

| Comparison | Δ [95% CI] | p | Holm p | BH q | Status |
|---|---|---|---|---|---|
| class weights sqrt − none / B probe / subcategory | +0.051 [+0.037, +0.066] | 0.0002 | 0.0046 | 0.0015 | confirmed |
| class weights sqrt − none / B probe / commercial_intent | +0.197 [+0.141, +0.244] | 0.0002 | 0.0046 | 0.0015 | confirmed |
| class weights sqrt − none / B+ probe / commercial_intent | +0.087 [+0.047, +0.125] | 0.0002 | 0.0046 | 0.0015 | confirmed |
| class weights sqrt − none / A tfidf-lr / commercial_intent | +0.019 [+0.009, +0.031] | 0.0010 | 0.0200 | 0.0055 | confirmed |
| hashtag prior off (B+) / subcategory | +0.020 [+0.008, +0.033] | 0.0012 | 0.0228 | 0.0055 | confirmed |
| 1/n weights off / subject_tags | -0.009 [-0.018, -0.003] | 0.0032 | 0.0576 | 0.0123 | BH only |
| 1/n weights off / editorial_format | +0.004 [+0.001, +0.007] | 0.0080 | 0.1360 | 0.0263 | BH only |
| hashtag prior off (B+) / category | -0.022 [-0.038, -0.004] | 0.0120 | 0.1920 | 0.0345 | BH only |
| class weights sqrt − none / A tfidf-lr / category | +0.012 [+0.002, +0.025] | 0.0204 | 0.3060 | 0.0521 | exploratory |
| 1/n weights off / subcategory | +0.008 [+0.001, +0.015] | 0.0242 | 0.3388 | 0.0557 | exploratory |
| class weights sqrt − none / A tfidf-lr / language | +0.018 [+0.001, +0.038] | 0.0328 | 0.4264 | 0.0686 | exploratory |
| 1/n weights off / intent | +0.006 [+0.000, +0.011] | 0.0446 | 0.5351 | 0.0855 | exploratory |
| hashtag prior off (B+) / language | +0.008 [-0.001, +0.018] | 0.0628 | 0.6907 | 0.1111 | exploratory |
| hashtag prior off (B+) / intent | +0.005 [-0.004, +0.015] | 0.2616 | 1.0000 | 0.4297 | exploratory |
| 1/n weights off / language | -0.002 [-0.007, +0.002] | 0.3248 | 1.0000 | 0.4689 | exploratory |
| hashtag prior off (B+) / subject_tags | +0.004 [-0.005, +0.015] | 0.3298 | 1.0000 | 0.4689 | exploratory |
| 1/n weights off / commercial_intent | +0.003 [-0.003, +0.010] | 0.3466 | 1.0000 | 0.4689 | exploratory |
| hashtag prior off (B+) / commercial_intent | -0.006 [-0.018, +0.007] | 0.3732 | 1.0000 | 0.4768 | exploratory |
| class weights sqrt − none / A tfidf-lr / intent | -0.004 [-0.012, +0.005] | 0.4028 | 1.0000 | 0.4876 | exploratory |
| 1/n weights off / category | -0.002 [-0.006, +0.003] | 0.5133 | 1.0000 | 0.5894 | exploratory |
| class weights sqrt − none / A tfidf-lr / subcategory | +0.003 [-0.008, +0.014] | 0.5381 | 1.0000 | 0.5894 | exploratory |
| class weights sqrt − none / B+ probe / subcategory | +0.002 [-0.009, +0.016] | 0.5965 | 1.0000 | 0.6237 | exploratory |
| hashtag prior off (B+) / editorial_format | -0.001 [-0.007, +0.006] | 0.7909 | 1.0000 | 0.7909 | exploratory |


## 3. Slices (finalists; primary metric, pooled CI; — = below 20 posts / 5 creators)

### category

| Slice | A | B | B+ | C1 | C2 |
|---|---|---|---|---|---|
| platform: Instagram | 0.929 (n=5962) | 0.874 (n=5962) | 0.919 (n=5962) | 0.924 (n=5962) | 0.925 (n=5962) |
| platform: YouTube | 0.859 (n=10348) | 0.835 (n=10348) | 0.848 (n=10348) | 0.850 (n=10348) | 0.859 (n=10348) |
| provenance: PUBLIC_OBSERVABLE | 0.850 (n=10719) | 0.827 (n=10719) | 0.841 (n=10719) | 0.842 (n=10719) | 0.850 (n=10719) |
| provenance: SYNTHETIC | 0.981 (n=5591) | 0.894 (n=5591) | 0.975 (n=5591) | 0.985 (n=5591) | 0.994 (n=5591) |
| real Instagram: real Instagram | 0.475 (n=371) | 0.446 (n=371) | 0.453 (n=371) | 0.525 (n=371) | 0.466 (n=371) |
| prose: seen in train | 0.983 (n=2915) | 0.970 (n=2915) | 0.969 (n=2915) | 0.993 (n=2915) | 0.996 (n=2915) |
| prose: unseen | 0.877 (n=13349) | 0.853 (n=13349) | 0.871 (n=13349) | 0.869 (n=13349) | 0.878 (n=13349) |
| truncated at 256: truncated | 0.818 (n=4234) | 0.809 (n=4234) | 0.822 (n=4234) | 0.819 (n=4234) | 0.828 (n=4234) |
| truncated at 256: full | 0.900 (n=12076) | 0.872 (n=12076) | 0.891 (n=12076) | 0.892 (n=12076) | 0.900 (n=12076) |
| has_title: has title | — | — | — | — | — |
| language group: english | 0.858 (n=8843) | 0.823 (n=8843) | 0.853 (n=8843) | 0.844 (n=8843) | 0.850 (n=8843) |
| language group: hindi | 0.795 (n=1942) | 0.805 (n=1942) | 0.805 (n=1942) | 0.821 (n=1942) | 0.812 (n=1942) |
| language group: hinglish | 0.931 (n=4623) | 0.897 (n=4623) | 0.917 (n=4623) | 0.927 (n=4623) | 0.940 (n=4623) |
| language group: other_indian_languages_and_dialects | 0.743 (n=769) | 0.714 (n=769) | 0.722 (n=769) | 0.835 (n=769) | 0.833 (n=769) |
| language group: unclear | 0.864 (n=133) | 0.805 (n=133) | 0.804 (n=133) | 0.824 (n=133) | 0.787 (n=133) |
| caption length (tokens): <32 | 0.925 (n=4884) | 0.889 (n=4884) | 0.917 (n=4884) | 0.915 (n=4884) | 0.922 (n=4884) |
| caption length (tokens): 32-127 | 0.916 (n=5061) | 0.885 (n=5061) | 0.907 (n=5061) | 0.902 (n=5061) | 0.915 (n=5061) |
| caption length (tokens): 128-255 | 0.845 (n=2589) | 0.826 (n=2589) | 0.829 (n=2589) | 0.851 (n=2589) | 0.855 (n=2589) |
| caption length (tokens): >=256 | 0.800 (n=3776) | 0.803 (n=3776) | 0.809 (n=3776) | 0.809 (n=3776) | 0.816 (n=3776) |
| label source: ai | 0.906 (n=8148) | 0.885 (n=8148) | 0.900 (n=8148) | 0.906 (n=8148) | 0.914 (n=8148) |
| label source: imported | 0.863 (n=8162) | 0.836 (n=8162) | 0.851 (n=8162) | 0.851 (n=8162) | 0.857 (n=8162) |
| creator size (posts): 1-9 | 0.893 (n=53) | 0.700 (n=53) | 0.793 (n=53) | 0.773 (n=53) | 0.726 (n=53) |
| creator size (posts): 10-49 | 0.857 (n=2731) | 0.802 (n=2731) | 0.844 (n=2731) | 0.831 (n=2731) | 0.833 (n=2731) |
| creator size (posts): 50+ | 0.876 (n=13526) | 0.863 (n=13526) | 0.873 (n=13526) | 0.878 (n=13526) | 0.887 (n=13526) |

### subcategory

| Slice | A | B | B+ | C1 | C2 |
|---|---|---|---|---|---|
| platform: Instagram | 0.765 (n=5810) | 0.743 (n=5810) | 0.739 (n=5810) | 0.758 (n=5810) | 0.772 (n=5810) |
| platform: YouTube | 0.514 (n=10272) | 0.524 (n=10272) | 0.493 (n=10272) | 0.549 (n=10272) | 0.566 (n=10272) |
| provenance: PUBLIC_OBSERVABLE | 0.511 (n=10628) | 0.520 (n=10628) | 0.491 (n=10628) | 0.544 (n=10628) | 0.560 (n=10628) |
| provenance: SYNTHETIC | 0.876 (n=5454) | 0.830 (n=5454) | 0.841 (n=5454) | 0.863 (n=5454) | 0.878 (n=5454) |
| real Instagram: real Instagram | 0.284 (n=356) | 0.281 (n=356) | 0.269 (n=356) | 0.319 (n=356) | 0.344 (n=356) |
| prose: seen in train | 0.873 (n=2805) | 0.885 (n=2805) | 0.858 (n=2805) | 0.909 (n=2805) | 0.914 (n=2805) |
| prose: unseen | 0.594 (n=13231) | 0.591 (n=13231) | 0.571 (n=13231) | 0.615 (n=13231) | 0.636 (n=13231) |
| truncated at 256: truncated | 0.497 (n=4209) | 0.504 (n=4209) | 0.466 (n=4209) | 0.530 (n=4209) | 0.549 (n=4209) |
| truncated at 256: full | 0.659 (n=11873) | 0.651 (n=11873) | 0.639 (n=11873) | 0.674 (n=11873) | 0.691 (n=11873) |
| has_title: has title | — | — | — | — | — |
| language group: english | 0.593 (n=8719) | 0.596 (n=8719) | 0.565 (n=8719) | 0.628 (n=8719) | 0.641 (n=8719) |
| language group: hindi | 0.414 (n=1915) | 0.473 (n=1915) | 0.478 (n=1915) | 0.481 (n=1915) | 0.485 (n=1915) |
| language group: hinglish | 0.718 (n=4560) | 0.691 (n=4560) | 0.683 (n=4560) | 0.716 (n=4560) | 0.741 (n=4560) |
| language group: other_indian_languages_and_dialects | 0.485 (n=765) | 0.562 (n=765) | 0.523 (n=765) | 0.592 (n=765) | 0.607 (n=765) |
| language group: unclear | 0.584 (n=123) | 0.467 (n=123) | 0.463 (n=123) | 0.619 (n=123) | 0.574 (n=123) |
| caption length (tokens): <32 | 0.661 (n=4737) | 0.629 (n=4737) | 0.628 (n=4737) | 0.647 (n=4737) | 0.671 (n=4737) |
| caption length (tokens): 32-127 | 0.694 (n=5009) | 0.688 (n=5009) | 0.671 (n=5009) | 0.715 (n=5009) | 0.732 (n=5009) |
| caption length (tokens): 128-255 | 0.524 (n=2583) | 0.519 (n=2583) | 0.490 (n=2583) | 0.551 (n=2583) | 0.543 (n=2583) |
| caption length (tokens): >=256 | 0.481 (n=3753) | 0.490 (n=3753) | 0.451 (n=3753) | 0.517 (n=3753) | 0.538 (n=3753) |
| label source: ai | 0.690 (n=7920) | 0.693 (n=7920) | 0.665 (n=7920) | 0.719 (n=7920) | 0.728 (n=7920) |
| label source: imported | 0.515 (n=8162) | 0.517 (n=8162) | 0.494 (n=8162) | 0.540 (n=8162) | 0.561 (n=8162) |
| creator size (posts): 1-9 | 0.414 (n=53) | 0.566 (n=53) | 0.583 (n=53) | 0.646 (n=53) | 0.512 (n=53) |
| creator size (posts): 10-49 | 0.651 (n=2654) | 0.616 (n=2654) | 0.620 (n=2654) | 0.625 (n=2654) | 0.630 (n=2654) |
| creator size (posts): 50+ | 0.608 (n=13375) | 0.616 (n=13375) | 0.588 (n=13375) | 0.644 (n=13375) | 0.657 (n=13375) |

### subject_tags

| Slice | A | B | B+ | C1 | C2 |
|---|---|---|---|---|---|
| platform: Instagram | 0.764 (n=3127) | 0.721 (n=3127) | 0.748 (n=3127) | 0.672 (n=3127) | 0.781 (n=3127) |
| platform: YouTube | 0.546 (n=4925) | 0.529 (n=4925) | 0.488 (n=4925) | 0.485 (n=4925) | 0.567 (n=4925) |
| provenance: PUBLIC_OBSERVABLE | 0.545 (n=5010) | 0.534 (n=5010) | 0.503 (n=5010) | 0.490 (n=5010) | 0.573 (n=5010) |
| provenance: SYNTHETIC | 0.825 (n=3042) | 0.785 (n=3042) | 0.806 (n=3042) | 0.719 (n=3042) | 0.839 (n=3042) |
| real Instagram: real Instagram | 0.361 (n=85) | 0.391 (n=85) | 0.418 (n=85) | 0.394 (n=85) | 0.528 (n=85) |
| prose: seen in train | 0.842 (n=1583) | 0.811 (n=1583) | 0.835 (n=1583) | 0.756 (n=1583) | 0.876 (n=1583) |
| prose: unseen | 0.652 (n=6447) | 0.622 (n=6447) | 0.611 (n=6447) | 0.580 (n=6447) | 0.664 (n=6447) |
| truncated at 256: truncated | 0.508 (n=2163) | 0.511 (n=2163) | 0.470 (n=2163) | 0.488 (n=2163) | 0.558 (n=2163) |
| truncated at 256: full | 0.713 (n=5889) | 0.675 (n=5889) | 0.670 (n=5889) | 0.622 (n=5889) | 0.712 (n=5889) |
| has_title: has title | — | — | — | — | — |
| language group: english | 0.663 (n=4259) | 0.626 (n=4259) | 0.625 (n=4259) | 0.592 (n=4259) | 0.675 (n=4259) |
| language group: hindi | 0.521 (n=856) | 0.497 (n=856) | 0.484 (n=856) | 0.454 (n=856) | 0.541 (n=856) |
| language group: hinglish | 0.710 (n=2533) | 0.667 (n=2533) | 0.672 (n=2533) | 0.631 (n=2533) | 0.719 (n=2533) |
| language group: other_indian_languages_and_dialects | 0.580 (n=356) | 0.531 (n=356) | 0.509 (n=356) | 0.489 (n=356) | 0.561 (n=356) |
| language group: unclear | 0.720 (n=48) | 0.510 (n=48) | 0.469 (n=48) | 0.521 (n=48) | 0.562 (n=48) |
| caption length (tokens): <32 | 0.740 (n=2365) | 0.699 (n=2365) | 0.709 (n=2365) | 0.654 (n=2365) | 0.751 (n=2365) |
| caption length (tokens): 32-127 | 0.722 (n=2579) | 0.686 (n=2579) | 0.669 (n=2579) | 0.622 (n=2579) | 0.722 (n=2579) |
| caption length (tokens): 128-255 | 0.518 (n=1127) | 0.501 (n=1127) | 0.482 (n=1127) | 0.479 (n=1127) | 0.556 (n=1127) |
| caption length (tokens): >=256 | 0.511 (n=1981) | 0.511 (n=1981) | 0.470 (n=1981) | 0.484 (n=1981) | 0.557 (n=1981) |
| label source: ai | 0.703 (n=4152) | 0.692 (n=4152) | 0.685 (n=4152) | 0.650 (n=4152) | 0.735 (n=4152) |
| label source: imported | 0.570 (n=3900) | 0.550 (n=3900) | 0.524 (n=3900) | 0.495 (n=3900) | 0.587 (n=3900) |
| creator size (posts): 1-9 | — | — | — | — | — |
| creator size (posts): 10-49 | 0.703 (n=1153) | 0.648 (n=1153) | 0.662 (n=1153) | 0.628 (n=1153) | 0.712 (n=1153) |
| creator size (posts): 50+ | 0.675 (n=6880) | 0.650 (n=6880) | 0.635 (n=6880) | 0.604 (n=6880) | 0.684 (n=6880) |

### editorial_format

| Slice | A | B | B+ | C1 | C2 |
|---|---|---|---|---|---|
| platform: Instagram | 0.946 (n=5068) | 0.932 (n=5068) | 0.937 (n=5068) | 0.954 (n=5068) | 0.955 (n=5068) |
| platform: YouTube | 0.726 (n=4510) | 0.737 (n=4510) | 0.712 (n=4510) | 0.777 (n=4510) | 0.772 (n=4510) |
| provenance: PUBLIC_OBSERVABLE | 0.733 (n=4751) | 0.741 (n=4751) | 0.718 (n=4751) | 0.782 (n=4751) | 0.777 (n=4751) |
| provenance: SYNTHETIC | 0.951 (n=4827) | 0.939 (n=4827) | 0.943 (n=4827) | 0.959 (n=4827) | 0.960 (n=4827) |
| real Instagram: real Instagram | 0.861 (n=241) | 0.824 (n=241) | 0.836 (n=241) | 0.871 (n=241) | 0.874 (n=241) |
| prose: seen in train | 0.950 (n=2557) | 0.952 (n=2557) | 0.948 (n=2557) | 0.965 (n=2557) | 0.964 (n=2557) |
| prose: unseen | 0.808 (n=6986) | 0.805 (n=6986) | 0.792 (n=6986) | 0.839 (n=6986) | 0.837 (n=6986) |
| truncated at 256: truncated | 0.751 (n=2245) | 0.760 (n=2245) | 0.731 (n=2245) | 0.799 (n=2245) | 0.793 (n=2245) |
| truncated at 256: full | 0.861 (n=7333) | 0.854 (n=7333) | 0.848 (n=7333) | 0.881 (n=7333) | 0.880 (n=7333) |
| has_title: has title | — | — | — | — | — |
| language group: english | 0.828 (n=5168) | 0.831 (n=5168) | 0.817 (n=5168) | 0.871 (n=5168) | 0.868 (n=5168) |
| language group: hindi | 0.703 (n=918) | 0.722 (n=918) | 0.720 (n=918) | 0.742 (n=918) | 0.728 (n=918) |
| language group: hinglish | 0.884 (n=3145) | 0.865 (n=3145) | 0.859 (n=3145) | 0.888 (n=3145) | 0.885 (n=3145) |
| language group: other_indian_languages_and_dialects | 0.735 (n=334) | 0.764 (n=334) | 0.729 (n=334) | 0.786 (n=334) | 0.809 (n=334) |
| language group: unclear | — | — | — | — | — |
| caption length (tokens): <32 | 0.892 (n=2980) | 0.875 (n=2980) | 0.880 (n=2980) | 0.906 (n=2980) | 0.910 (n=2980) |
| caption length (tokens): 32-127 | 0.895 (n=3325) | 0.881 (n=3325) | 0.879 (n=3325) | 0.910 (n=3325) | 0.909 (n=3325) |
| caption length (tokens): 128-255 | 0.687 (n=1259) | 0.724 (n=1259) | 0.695 (n=1259) | 0.750 (n=1259) | 0.739 (n=1259) |
| caption length (tokens): >=256 | 0.758 (n=2014) | 0.763 (n=2014) | 0.733 (n=2014) | 0.803 (n=2014) | 0.797 (n=2014) |
| label source: ai | 0.884 (n=6515) | 0.876 (n=6515) | 0.870 (n=6515) | 0.899 (n=6515) | 0.895 (n=6515) |
| label source: imported | 0.738 (n=3063) | 0.748 (n=3063) | 0.726 (n=3063) | 0.792 (n=3063) | 0.792 (n=3063) |
| creator size (posts): 1-9 | — | — | — | — | — |
| creator size (posts): 10-49 | 0.889 (n=1846) | 0.872 (n=1846) | 0.860 (n=1846) | 0.897 (n=1846) | 0.900 (n=1846) |
| creator size (posts): 50+ | 0.820 (n=7718) | 0.821 (n=7718) | 0.810 (n=7718) | 0.853 (n=7718) | 0.849 (n=7718) |

### intent

| Slice | A | B | B+ | C1 | C2 |
|---|---|---|---|---|---|
| platform: Instagram | 0.877 (n=5269) | 0.872 (n=5269) | 0.864 (n=5269) | 0.893 (n=5269) | 0.898 (n=5269) |
| platform: YouTube | 0.666 (n=9224) | 0.684 (n=9224) | 0.647 (n=9224) | 0.729 (n=9224) | 0.711 (n=9224) |
| provenance: PUBLIC_OBSERVABLE | 0.663 (n=9518) | 0.685 (n=9518) | 0.645 (n=9518) | 0.734 (n=9518) | 0.718 (n=9518) |
| provenance: SYNTHETIC | 0.895 (n=4975) | 0.886 (n=4975) | 0.880 (n=4975) | 0.903 (n=4975) | 0.905 (n=4975) |
| real Instagram: real Instagram | 0.445 (n=294) | 0.582 (n=294) | 0.503 (n=294) | 0.677 (n=294) | 0.696 (n=294) |
| prose: seen in train | 0.898 (n=2682) | 0.895 (n=2682) | 0.893 (n=2682) | 0.909 (n=2682) | 0.908 (n=2682) |
| prose: unseen | 0.729 (n=11775) | 0.734 (n=11775) | 0.710 (n=11775) | 0.767 (n=11775) | 0.756 (n=11775) |
| truncated at 256: truncated | 0.598 (n=3894) | 0.590 (n=3894) | 0.558 (n=3894) | 0.626 (n=3894) | 0.620 (n=3894) |
| truncated at 256: full | 0.767 (n=10599) | 0.768 (n=10599) | 0.754 (n=10599) | 0.798 (n=10599) | 0.788 (n=10599) |
| has_title: has title | — | — | — | — | — |
| language group: english | 0.724 (n=7657) | 0.725 (n=7657) | 0.704 (n=7657) | 0.764 (n=7657) | 0.756 (n=7657) |
| language group: hindi | 0.636 (n=1816) | 0.659 (n=1816) | 0.617 (n=1816) | 0.700 (n=1816) | 0.672 (n=1816) |
| language group: hinglish | 0.834 (n=4246) | 0.829 (n=4246) | 0.815 (n=4246) | 0.845 (n=4246) | 0.842 (n=4246) |
| language group: other_indian_languages_and_dialects | 0.715 (n=722) | 0.689 (n=722) | 0.735 (n=722) | 0.728 (n=722) | 0.694 (n=722) |
| language group: unclear | 0.678 (n=52) | 0.706 (n=52) | 0.773 (n=52) | 0.919 (n=52) | 0.767 (n=52) |
| caption length (tokens): <32 | 0.756 (n=4191) | 0.752 (n=4191) | 0.751 (n=4191) | 0.785 (n=4191) | 0.773 (n=4191) |
| caption length (tokens): 32-127 | 0.797 (n=4460) | 0.784 (n=4460) | 0.780 (n=4460) | 0.818 (n=4460) | 0.809 (n=4460) |
| caption length (tokens): 128-255 | 0.594 (n=2342) | 0.664 (n=2342) | 0.582 (n=2342) | 0.688 (n=2342) | 0.687 (n=2342) |
| caption length (tokens): >=256 | 0.595 (n=3500) | 0.595 (n=3500) | 0.553 (n=3500) | 0.627 (n=3500) | 0.622 (n=3500) |
| label source: ai | 0.842 (n=6864) | 0.835 (n=6864) | 0.828 (n=6864) | 0.852 (n=6864) | 0.852 (n=6864) |
| label source: imported | 0.661 (n=7629) | 0.684 (n=7629) | 0.643 (n=7629) | 0.731 (n=7629) | 0.712 (n=7629) |
| creator size (posts): 1-9 | 0.593 (n=30) | 0.662 (n=30) | 0.478 (n=30) | 0.737 (n=30) | 0.744 (n=30) |
| creator size (posts): 10-49 | 0.785 (n=2402) | 0.777 (n=2402) | 0.756 (n=2402) | 0.797 (n=2402) | 0.780 (n=2402) |
| creator size (posts): 50+ | 0.751 (n=12061) | 0.753 (n=12061) | 0.738 (n=12061) | 0.781 (n=12061) | 0.773 (n=12061) |

### commercial_intent

| Slice | A | B | B+ | C1 | C2 |
|---|---|---|---|---|---|
| platform: Instagram | 0.886 (n=5950) | 0.703 (n=5950) | 0.746 (n=5950) | 0.913 (n=5950) | 0.900 (n=5950) |
| platform: YouTube | 0.697 (n=10265) | 0.466 (n=10265) | 0.636 (n=10265) | 0.623 (n=10265) | 0.629 (n=10265) |
| provenance: PUBLIC_OBSERVABLE | 0.714 (n=10627) | 0.523 (n=10627) | 0.670 (n=10627) | 0.645 (n=10627) | 0.657 (n=10627) |
| provenance: SYNTHETIC | 0.898 (n=5588) | 0.697 (n=5588) | 0.733 (n=5588) | 0.960 (n=5588) | 0.957 (n=5588) |
| real Instagram: real Instagram | 0.744 (n=362) | 0.584 (n=362) | 0.642 (n=362) | 0.805 (n=362) | 0.758 (n=362) |
| prose: seen in train | 0.988 (n=2915) | 0.879 (n=2915) | 0.944 (n=2915) | 0.988 (n=2915) | 0.988 (n=2915) |
| prose: unseen | 0.741 (n=13254) | 0.659 (n=13254) | 0.708 (n=13254) | 0.703 (n=13254) | 0.720 (n=13254) |
| truncated at 256: truncated | 0.699 (n=4205) | 0.476 (n=4205) | 0.669 (n=4205) | 0.564 (n=4205) | 0.613 (n=4205) |
| truncated at 256: full | 0.771 (n=12010) | 0.691 (n=12010) | 0.738 (n=12010) | 0.761 (n=12010) | 0.767 (n=12010) |
| has_title: has title | — | — | — | — | — |
| language group: english | 0.769 (n=8783) | 0.679 (n=8783) | 0.731 (n=8783) | 0.729 (n=8783) | 0.741 (n=8783) |
| language group: hindi | 0.563 (n=1926) | 0.352 (n=1926) | 0.509 (n=1926) | 0.467 (n=1926) | 0.526 (n=1926) |
| language group: hinglish | 0.704 (n=4613) | 0.667 (n=4613) | 0.700 (n=4613) | 0.753 (n=4613) | 0.743 (n=4613) |
| language group: other_indian_languages_and_dialects | 0.688 (n=760) | 0.506 (n=760) | 0.628 (n=760) | 0.607 (n=760) | 0.646 (n=760) |
| language group: unclear | 0.992 (n=133) | 0.989 (n=133) | 0.981 (n=133) | 0.989 (n=133) | 0.992 (n=133) |
| caption length (tokens): <32 | 0.860 (n=4861) | 0.721 (n=4861) | 0.787 (n=4861) | 0.802 (n=4861) | 0.832 (n=4861) |
| caption length (tokens): 32-127 | 0.762 (n=5028) | 0.693 (n=5028) | 0.738 (n=5028) | 0.751 (n=5028) | 0.763 (n=5028) |
| caption length (tokens): 128-255 | 0.726 (n=2572) | 0.548 (n=2572) | 0.684 (n=2572) | 0.724 (n=2572) | 0.714 (n=2572) |
| caption length (tokens): >=256 | 0.699 (n=3754) | 0.462 (n=3754) | 0.661 (n=3754) | 0.551 (n=3754) | 0.602 (n=3754) |
| label source: ai | 0.768 (n=8053) | 0.718 (n=8053) | 0.778 (n=8053) | 0.795 (n=8053) | 0.804 (n=8053) |
| label source: imported | 0.691 (n=8162) | 0.471 (n=8162) | 0.585 (n=8162) | 0.536 (n=8162) | 0.548 (n=8162) |
| creator size (posts): 1-9 | 0.737 (n=48) | 0.669 (n=48) | 0.829 (n=48) | 0.773 (n=48) | 0.797 (n=48) |
| creator size (posts): 10-49 | 0.735 (n=2706) | 0.539 (n=2706) | 0.618 (n=2706) | 0.681 (n=2706) | 0.681 (n=2706) |
| creator size (posts): 50+ | 0.748 (n=13461) | 0.680 (n=13461) | 0.717 (n=13461) | 0.717 (n=13461) | 0.734 (n=13461) |

### language

| Slice | A | B | B+ |
|---|---|---|---|
| platform: Instagram | 0.750 (n=5962) | 0.731 (n=5962) | 0.807 (n=5962) |
| platform: YouTube | 0.699 (n=10348) | 0.655 (n=10348) | 0.669 (n=10348) |
| provenance: PUBLIC_OBSERVABLE | 0.695 (n=10719) | 0.654 (n=10719) | 0.668 (n=10719) |
| provenance: SYNTHETIC | 0.996 (n=5591) | 0.950 (n=5591) | 0.939 (n=5591) |
| real Instagram: real Instagram | 0.586 (n=371) | 0.424 (n=371) | 0.530 (n=371) |
| prose: seen in train | 1.000 (n=2915) | 0.997 (n=2915) | 0.996 (n=2915) |
| prose: unseen | 0.731 (n=13349) | 0.689 (n=13349) | 0.699 (n=13349) |
| truncated at 256: truncated | 0.599 (n=4234) | 0.540 (n=4234) | 0.567 (n=4234) |
| truncated at 256: full | 0.769 (n=12076) | 0.732 (n=12076) | 0.738 (n=12076) |
| has_title: has title | — | — | — |
| language group: english | 0.982 (n=8843) | 0.976 (n=8843) | 0.974 (n=8843) |
| language group: hindi | 0.840 (n=1942) | 0.722 (n=1942) | 0.802 (n=1942) |
| language group: hinglish | 0.889 (n=4623) | 0.892 (n=4623) | 0.904 (n=4623) |
| language group: other_indian_languages_and_dialects | 0.878 (n=769) | 0.765 (n=769) | 0.736 (n=769) |
| language group: unclear | 0.569 (n=133) | 0.513 (n=133) | 0.478 (n=133) |
| caption length (tokens): <32 | 0.740 (n=4884) | 0.720 (n=4884) | 0.737 (n=4884) |
| caption length (tokens): 32-127 | 0.750 (n=5061) | 0.650 (n=5061) | 0.677 (n=5061) |
| caption length (tokens): 128-255 | 0.626 (n=2589) | 0.563 (n=2589) | 0.567 (n=2589) |
| caption length (tokens): >=256 | 0.594 (n=3776) | 0.540 (n=3776) | 0.565 (n=3776) |
| label source: ai | 0.712 (n=8148) | 0.680 (n=8148) | 0.688 (n=8148) |
| label source: imported | 0.711 (n=8162) | 0.662 (n=8162) | 0.680 (n=8162) |
| creator size (posts): 1-9 | 0.763 (n=53) | 0.608 (n=53) | 0.609 (n=53) |
| creator size (posts): 10-49 | 0.784 (n=2731) | 0.728 (n=2731) | 0.747 (n=2731) |
| creator size (posts): 50+ | 0.718 (n=13526) | 0.677 (n=13526) | 0.682 (n=13526) |

## 4. Confusion matrices

### category

- **A**: food_and_cooking → health_and_wellness 2%; tech_and_gadgets → education_and_finance 2%; food_and_cooking → lifestyle_and_daily_life 1%; film_and_tv → kids_and_parenting 11%; comedy → music_and_dance 5%; beauty_and_personal_care → health_and_wellness 2%
- **B**: tech_and_gadgets → education_and_finance 3%; education_and_finance → kids_and_parenting 11%; food_and_cooking → lifestyle_and_daily_life 2%; lifestyle_and_daily_life → tech_and_gadgets 4%; health_and_wellness → food_and_cooking 2%; film_and_tv → kids_and_parenting 12%
- **B+**: food_and_cooking → lifestyle_and_daily_life 2%; tech_and_gadgets → education_and_finance 3%; health_and_wellness → food_and_cooking 2%; tech_and_gadgets → food_and_cooking 2%; education_and_finance → kids_and_parenting 7%; food_and_cooking → health_and_wellness 1%
- **C1**: tech_and_gadgets → education_and_finance 4%; food_and_cooking → lifestyle_and_daily_life 2%; lifestyle_and_daily_life → travel 3%; film_and_tv → kids_and_parenting 10%; food_and_cooking → health_and_wellness 1%; tech_and_gadgets → other 1%
- **C2**: tech_and_gadgets → education_and_finance 3%; food_and_cooking → lifestyle_and_daily_life 2%; health_and_wellness → food_and_cooking 2%; tech_and_gadgets → kids_and_parenting 2%; tech_and_gadgets → other 1%; education_and_finance → kids_and_parenting 6%

![category A](phase6/confusion_category_A.svg) ![category B](phase6/confusion_category_B.svg) ![category B+](phase6/confusion_category_Bplus.svg) ![category C1](phase6/confusion_category_C1.svg) ![category C2](phase6/confusion_category_C2.svg)

### subcategory

- **A**: lifestyle_and_daily_life__daily_life_and_vlogs → lifestyle_and_daily_life__festivals_culture_and_religion 27%; travel__destinations_and_travel_vlogs → travel__itineraries_and_travel_advice 13%; travel__itineraries_and_travel_advice → travel__destinations_and_travel_vlogs 20%; music_and_dance__regional_and_folk_music → music_and_dance__songs_and_music_general 61%; food_and_cooking__recipes → food_and_cooking__cooking_techniques_and_kitchen 3%; music_and_dance__dance → music_and_dance__songs_and_music_general 10%
- **B**: travel__itineraries_and_travel_advice → travel__destinations_and_travel_vlogs 22%; music_and_dance__regional_and_folk_music → music_and_dance__songs_and_music_general 58%; travel__destinations_and_travel_vlogs → travel__itineraries_and_travel_advice 9%; tech_and_gadgets__smartphones_and_gadgets → tech_and_gadgets__tech_help_and_troubleshooting 7%; lifestyle_and_daily_life__daily_life_and_vlogs → lifestyle_and_daily_life__family_and_relationships 11%; tech_and_gadgets__smartphones_and_gadgets → tech_and_gadgets__home_appliances_and_products 6%
- **B+**: travel__itineraries_and_travel_advice → travel__destinations_and_travel_vlogs 22%; tech_and_gadgets__smartphones_and_gadgets → tech_and_gadgets__home_appliances_and_products 9%; travel__destinations_and_travel_vlogs → travel__itineraries_and_travel_advice 11%; lifestyle_and_daily_life__daily_life_and_vlogs → lifestyle_and_daily_life__festivals_culture_and_religion 14%; music_and_dance__songs_and_music_general → music_and_dance__regional_and_folk_music 7%; tech_and_gadgets__tech_help_and_troubleshooting → tech_and_gadgets__software_and_ai 12%
- **C1**: music_and_dance__songs_and_music_general → music_and_dance__regional_and_folk_music 16%; travel__itineraries_and_travel_advice → travel__destinations_and_travel_vlogs 19%; travel__destinations_and_travel_vlogs → travel__itineraries_and_travel_advice 10%; tech_and_gadgets__software_and_ai → tech_and_gadgets__tech_help_and_troubleshooting 14%; tech_and_gadgets__smartphones_and_gadgets → tech_and_gadgets__home_appliances_and_products 7%; music_and_dance__songs_and_music_general → music_and_dance__devotional_music 6%
- **C2**: music_and_dance__songs_and_music_general → music_and_dance__regional_and_folk_music 11%; music_and_dance__songs_and_music_general → music_and_dance__devotional_music 8%; travel__itineraries_and_travel_advice → travel__destinations_and_travel_vlogs 18%; travel__destinations_and_travel_vlogs → travel__itineraries_and_travel_advice 11%; tech_and_gadgets__tech_help_and_troubleshooting → tech_and_gadgets__software_and_ai 13%; lifestyle_and_daily_life__daily_life_and_vlogs → lifestyle_and_daily_life__family_and_relationships 11%

### subject_tags

- **A** — most missed: ethnic_wear, festivals, daily_life, choreography, shopping, family_and_relationships; most falsely predicted: bollywood, retro_and_classic_songs, romantic_songs, hair_growth_and_hair_fall, health_claims, diet
- **B** — most missed: curries_and_dal, ethnic_wear, festivals, daily_life, shopping, family_and_relationships; most falsely predicted: bollywood, health_claims, festivals, retro_and_classic_songs, curries_and_dal, romantic_songs
- **B+** — most missed: festivals, curries_and_dal, baking_and_desserts, ethnic_wear, daily_life, shopping; most falsely predicted: health_claims, bollywood, retro_and_classic_songs, community_and_social_causes, curries_and_dal, sightseeing
- **C1** — most missed: baking_and_desserts, festivals, choreography, breakfast, snacks, curries_and_dal; most falsely predicted: curries_and_dal, ethnic_wear, festivals, rice_and_biryani, health_claims, serums_and_creams
- **C2** — most missed: festivals, ethnic_wear, curries_and_dal, snacks, health_claims, shopping; most falsely predicted: health_claims, bollywood, romantic_songs, diet, ghost_and_haunted, mindset

### editorial_format

- **A** — most missed: vlog_and_personal_experience, review, tutorial_and_how_to, tips_and_hacks, explainer_and_q_and_a, performance; most falsely predicted: tutorial_and_how_to, vlog_and_personal_experience, review, performance, poetry_and_shayari, explainer_and_q_and_a
- **B** — most missed: vlog_and_personal_experience, tutorial_and_how_to, review, tips_and_hacks, explainer_and_q_and_a, performance; most falsely predicted: tutorial_and_how_to, vlog_and_personal_experience, review, tips_and_hacks, explainer_and_q_and_a, performance
- **B+** — most missed: vlog_and_personal_experience, tutorial_and_how_to, tips_and_hacks, review, explainer_and_q_and_a, comparison; most falsely predicted: tutorial_and_how_to, vlog_and_personal_experience, explainer_and_q_and_a, review, performance, poetry_and_shayari
- **C1** — most missed: tutorial_and_how_to, vlog_and_personal_experience, review, tips_and_hacks, explainer_and_q_and_a, performance; most falsely predicted: tutorial_and_how_to, vlog_and_personal_experience, explainer_and_q_and_a, performance, review, poetry_and_shayari
- **C2** — most missed: vlog_and_personal_experience, tutorial_and_how_to, tips_and_hacks, explainer_and_q_and_a, review, poetry_and_shayari; most falsely predicted: tutorial_and_how_to, vlog_and_personal_experience, explainer_and_q_and_a, review, performance, poetry_and_shayari

### intent

- **A**: inform → teach 15%; teach → inform 8%; share_experience → inform 15%; inform → share_experience 7%; entertain → inform 6%; inform → entertain 3%
- **B**: inform → teach 13%; teach → inform 9%; share_experience → inform 13%; inform → share_experience 6%; entertain → inform 6%; share_experience → teach 5%
- **B+**: inform → teach 16%; teach → inform 7%; share_experience → inform 14%; inform → share_experience 6%; inform → entertain 4%; share_experience → teach 7%
- **C1**: inform → teach 12%; inform → share_experience 8%; teach → inform 4%; share_experience → inform 7%; inform → inspire 4%; inform → entertain 2%
- **C2**: inform → teach 12%; teach → inform 5%; inform → share_experience 7%; share_experience → inform 8%; inform → inspire 4%; inform → entertain 2%

![intent A](phase6/confusion_intent_A.svg) ![intent B](phase6/confusion_intent_B.svg) ![intent B+](phase6/confusion_intent_Bplus.svg) ![intent C1](phase6/confusion_intent_C1.svg) ![intent C2](phase6/confusion_intent_C2.svg)

### commercial_intent

- **A**: affiliate_marketplace → organic 56%; organic → self_promotion 2%; self_promotion → organic 46%; organic → affiliate_marketplace 1%; affiliate_marketplace → self_promotion 3%; brand_sponsored → organic 2%
- **B**: organic → self_promotion 3%; affiliate_marketplace → organic 51%; self_promotion → organic 50%; organic → affiliate_marketplace 2%; organic → brand_sponsored 1%; brand_sponsored → organic 8%
- **B+**: organic → self_promotion 3%; organic → affiliate_marketplace 2%; affiliate_marketplace → organic 44%; self_promotion → organic 43%; affiliate_marketplace → self_promotion 5%; brand_sponsored → organic 2%
- **C1**: organic → affiliate_marketplace 4%; organic → self_promotion 3%; affiliate_marketplace → organic 40%; self_promotion → organic 32%; self_promotion → affiliate_marketplace 8%; organic → brand_sponsored 0%
- **C2**: organic → self_promotion 3%; organic → affiliate_marketplace 2%; affiliate_marketplace → organic 41%; self_promotion → organic 31%; organic → brand_sponsored 0%; self_promotion → affiliate_marketplace 4%

![commercial_intent A](phase6/confusion_commercial_intent_A.svg) ![commercial_intent B](phase6/confusion_commercial_intent_B.svg) ![commercial_intent B+](phase6/confusion_commercial_intent_Bplus.svg) ![commercial_intent C1](phase6/confusion_commercial_intent_C1.svg) ![commercial_intent C2](phase6/confusion_commercial_intent_C2.svg)

### language

- **A**: hinglish → hindi 10%; hinglish → english 9%; hindi → hinglish 17%; english → hinglish 2%; hindi → english 5%; other_indian_languages_and_dialects → english 13%
- **B**: hindi → hinglish 28%; hinglish → english 11%; hinglish → hindi 7%; english → hinglish 3%; hindi → english 11%; other_indian_languages_and_dialects → english 22%
- **B+**: hindi → hinglish 26%; hinglish → english 9%; hinglish → hindi 8%; english → hinglish 4%; other_indian_languages_and_dialects → english 17%; hindi → english 6%

![language A](phase6/confusion_language_A.svg) ![language B](phase6/confusion_language_B.svg) ![language B+](phase6/confusion_language_Bplus.svg)

Intent (A) — share of gold editorial formats among intent errors vs correct posts:

| Format | Errors | Correct |
|---|---|---|
| vlog_and_personal_experience | 0.243 | 0.209 |
| tips_and_hacks | 0.164 | 0.139 |
| tutorial_and_how_to | 0.162 | 0.238 |
| review | 0.141 | 0.142 |
| performance | 0.059 | 0.073 |
| explainer_and_q_and_a | 0.051 | 0.032 |
| behind_the_scenes | 0.032 | 0.000 |
| story_narration | 0.031 | 0.017 |
| transformation_before_after | 0.029 | 0.018 |
| poetry_and_shayari | 0.020 | 0.000 |

## 5. Error-coding sheet (D131)

250 validation errors, 50 per weak head, from each head's best candidate system (commercial_intent: A, intent: C1, language: A, subcategory: C2, subject_tags: C2); about half per platform; commercial includes ≥ 20 affiliate ↔ organic confusions and language ≥ 15 Hinglish ↔ English. One coder (the project owner) plus a 25-item self-recheck after a gap. The sheet holds public caption text, so it stays local and on the private Drive (`phase6/error_sheet/`); only the codebook and, after coding, the counts come into git.

| Code | Meaning |
|---|---|
| G1 | gold label wrong |
| G2 | gold ambiguous (two labels defensible) |
| T1 | taxonomy overlap (labels too close) |
| C1 | missing context (caption too short / visual-only) |
| C2 | information past the 256-token cut |
| P1 | boilerplate / template text dominates |
| P2 | misleading hashtags |
| L1 | code-mixed language |
| M1 | clear model error (clear caption, clear label) |
| R1 | rule misfire |
| O | other (explain in notes) |
