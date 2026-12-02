# Content models v1.1 in shadow mode: runbook

For Manjusha and Harshit, who run the first full shadow run (D205). Shadow mode means the new
content models score posts **next to** the current ones, under their own **candidate** model
versions. Nothing is activated: the current models keep serving creator summaries, the profile
screens, clusters and matching. No user sees any change.

| What | New (candidate) | Current (stays active) |
|---|---|---|
| OUTPUT01 (category, subcategory, subject tags, editorial format, intent) | C1 alone (LoRA e5-small); category = the parent of C1's subcategory | Output01 AC runtime |
| COMMERCIAL_INTENT | A (TF-IDF + logistic regression) + disclosure rule | Output02 |
| LANGUAGE | A (character n-grams) + other-Indic script rule | Output03 |

The new rows use **result schema v2** (appendix). The job writes only `content_item_predictions`
rows of the three candidate versions; it never touches the old runtime, post embeddings,
summaries, clusters or matching. peft is not needed: the C1 LoRA update is added to the base e5
weights in plain PyTorch when the bundle loads.

## 1. Place the bundles and the base e5

You get, from Mohit's private Drive (shared with you personally; not in git):

- `bundles_v1_1/output01`, `bundles_v1_1/commercial_intent`, `bundles_v1_1/language`
- `bundles_v1_1/reference/reference_v1_1_validation.parquet` and its `.json` (the reproduction
  reference: validation captions + the expected decisions; **private data, never commit or
  share it further**)

Put them on the worker machine, for example:

```
/srv/brandbridge/content_bundles/bundles_v1_1/{output01,commercial_intent,language,reference}
```

The base e5 is the pinned `intfloat/multilingual-e5-small` snapshot (revision
`fd1525a9fd15316a2d503bf26ab031a61d056e98`), the same folder the Output01 worker already uses
(it holds `encoder_reference.json`, `model.safetensors`, `tokenizer.json`, `config.json`).

Set (in the worker's environment, never in git):

```
CONTENT_SHADOW_BUNDLES_DIR=/srv/brandbridge/content_bundles/bundles_v1_1
CONTENT_SHADOW_ENCODER_DIR=/path/to/the/pinned/e5/folder
CONTENT_SHADOW_ENABLED=false        # stays false until step 5
CONTENT_SHADOW_BATCH_SIZE=64        # optional
CONTENT_SHADOW_EXCLUDED_EMAILS=     # optional: comma-separated users the job leaves alone
CONTENT_SHADOW_EXCLUDED_SPLITS=test # optional: ml_split groups the job leaves alone
```

**Check the hashes** before anything else (each must print only `OK` lines):

```
cd "$CONTENT_SHADOW_BUNDLES_DIR"
for b in output01 commercial_intent language; do (cd $b && shasum -a 256 -c SHA256SUMS --quiet && echo "$b OK"); done
shasum -a 256 output01/SHA256SUMS commercial_intent/SHA256SUMS language/SHA256SUMS
```

The last command must print exactly:

| Bundle | SHA256SUMS sha256 | bundle_id |
|---|---|---|
| output01 | `bcfd8ba65f98324bd82e064323a2a9b7b8c2511485b04948b476663a058de506` | `29276c590fae…` |
| commercial_intent | `ba6806d8ea3d86e5204ac7221645b0c502e3a8869447402abe635d5653cd2eb7` | `02d4c414dd92…` |
| language | `12ecbf8fbe2a0533dd213e0513175914a3a49bd61d7a30b35083646cb19632fa` | `c0132ea907d6…` |

Then let the runtime check everything itself (every file, the manifests, the preprocess config,
the base e5 id / revision / weights hash, the taxonomy):

```
cd backend
python -m scripts.content_shadow verify
```

It prints the three bundle ids and `"applied_by": "plain PyTorch at load time"`. Any mismatch is
refused with a plain message and nothing loads.

## 2. Reproduction check (must be 100 % before registering)

On the worker machine (Python 3.12, `pip install -r requirements-worker.txt`; peft is not in it
and must not be installed):

```
python -m scripts.content_shadow check \
  --reference "$CONTENT_SHADOW_BUNDLES_DIR/reference/reference_v1_1_validation.parquet" \
  --out /srv/brandbridge/content_bundles/reproduction_v1_1.json
```

It runs the 16,310 validation captions through the production runtime and compares every
decision with the reference (7 dimensions: labels, abstain, decided_by, confidence within 1e-4,
the gate). Measured in the worker environment: 14 minutes on a laptop CPU (about 19 posts/s);
longer on a small CPU. Success:
`"passed": true`. If it prints `"passed": false`, stop and send the report file to Mohit; do not
register.

## 3. Register the three candidates

```
python -m scripts.content_shadow register --report /srv/brandbridge/content_bundles/reproduction_v1_1.json
```

This is a dry run: it shows the target database (host and name, never the password), the three
model versions (`output01-bundle-v1.1@29276c590fae`, `commercial_intent-bundle-v1.1@02d4c414dd92`,
`language-bundle-v1.1@c0132ea907d6`) and whether the report passed. Then, from an interactive
terminal:

```
python -m scripts.content_shadow register --report /srv/brandbridge/content_bundles/reproduction_v1_1.json --apply
```

and type `register shadow models`. The rows are `candidate`, `is_active = false`. Nothing in this
PR can activate them.

## 4. Backfill (score the existing posts)

```
CONTENT_SHADOW_ENABLED=true python -m scripts.content_shadow catch-up
```

- **What it scores:** every Instagram / YouTube post with no current OUTPUT01 row of the
  candidate version, in id order, in batches; each post gets three rows (OUTPUT01,
  COMMERCIAL_INTENT pointing at that OUTPUT01 row, LANGUAGE).
- **Expected time:** about 155,600 posts. Measured in the worker environment: about 19 posts/s
  on a laptop CPU (≈ 2.3 h); the protocol's planning figure for one 6-thread worker CPU is
  ≥ 5 posts/s (≤ 8.6 h). Database writes add some time.
- **Watch progress:** one log line per batch (posts, rows written, gated, failed, posts/s; never
  a caption). In another terminal: `python -m scripts.content_shadow status` (eligible posts,
  rows per output and status, OUTPUT01 still missing or failed).
- **Stop safely:** Ctrl-C or SIGTERM. It finishes the current batch, commits and stops.
- **Resume:** run the same command again. Already scored posts are skipped (the job is
  idempotent; a repeat writes nothing new).
- **One at a time:** a second catch-up refuses to start while one runs. It runs fine next to the
  normal content worker.
- **Failures:** a post that fails gets a FAILED OUTPUT01 row (error type only) and the run goes
  on. Retry them later with `catch-up --retry-failed`. If even the FAILED row cannot be written
  (the database timed out again), the post is left without a row and the next run scores it.
- **Slow database (statement timeout, dropped connection):** with `--watch`, the pass stops,
  logs `the run stopped on a database error; retrying in 600 s` and tries again at the next
  interval; posts already scored stay saved and the lock stays held. Without `--watch` the run
  ends with the error; run it again once the database answers normally. If the timeouts keep
  coming, stop the job and check the database's Disk IO budget before resuming (a long backfill
  can use it up and slow the live site).
- **Edited captions:** every run also rescores posts whose caption changed since their candidate
  row (a new current row; the old one stays as history), like the current worker. This pass reads
  every scored post's caption, so for a quick first backfill you may add `--skip-revisions`.
- **Excluded users:** posts of the users in `CONTENT_SHADOW_EXCLUDED_EMAILS` (their creator and
  brand profiles) are never scored, revised or counted; `status` shows `excluded_profiles`.
  Use it for accounts kept on the current models for manual checks. Profiles whose `ml_split` is
  in `CONTENT_SHADOW_EXCLUDED_SPLITS` (e.g. `test`) are left alone the same way.
- Use `--limit 500` for a first short run if you want to see the numbers before the full run.

## 5. Turn on the schedule (new posts)

New posts arrive with every sync. Keep the job running with:

```
CONTENT_SHADOW_ENABLED=true python -m scripts.content_shadow catch-up --watch --interval 600
```

(or run `catch-up` from a scheduler every 10 minutes; the lock prevents overlaps). Set
`CONTENT_SHADOW_ENABLED=true` in the worker's environment for this. Turning it back to `false`
stops all shadow scoring; nothing else depends on it.

**Recommended cadence:** run `catch-up --skip-revisions` every 10 minutes (new posts), and the full revision pass (`catch-up` without `--skip-revisions`) once a day, because it reads every scored post's caption.

### 5a. Run it in Azure (no laptop)

Two scheduled Container Apps jobs run the same worker image (`brandbridge-worker`), both through
`scripts/shadow_job.sh`; the image carries no model. Shadow mode is unchanged: candidate rows only.

| Job | Schedule | `SHADOW_PASS` | What it does |
|---|---|---|---|
| `bb-shadow-job` | every 10 min | `new` | asks the database (`content_shadow pending`, no model) whether a post is unscored; if not it ends in seconds, otherwise it downloads the release and runs one `catch-up --skip-revisions` pass |
| `bb-shadow-revisions` | nightly, e.g. 23:00 UTC (04:30 IST) | `revisions` | one `catch-up` pass including edited captions (reads every scored post); not during the 03:00 IST matching run (21:30 UTC, about 50 min) |

A pass that meets the lock (the other job, or a laptop run) logs `busy` and succeeds. Both exclude
the same accounts and splits as the laptop run (`CONTENT_SHADOW_EXCLUDED_EMAILS`,
`CONTENT_SHADOW_EXCLUDED_SPLITS`).

1. **Build the release** (local, nothing uploaded; 63 files, about 530 MB: the three bundles and the
   pinned base e5):
   `python -m scripts.ops.build_shadow_release --bundles <bundles_v1_1> --encoder <encoder_dir> --out <dir> --release content_bundles_v1_1_<date>`
2. **Upload it** to the `models` container of `bbstoarage` (needs *Storage Blob Data Contributor*):
   `az storage blob upload-batch --account-name bbstoarage --destination models --destination-path <release> --source <dir>/<release> --auth-mode login`
3. **Build and push the worker image** from a commit that has `scripts/shadow_job.sh`
   (`docs/content_intelligence/RUNBOOK.md`, "Azure: scheduled job"). The existing `bb-content-job`
   keeps its own tag until you update it.
4. **Create the jobs** with `infra/deployment/shadow_catchup_job.ps1` (`-DryRun` first; it asks for the
   database URL, masked, and gives each job's identity a registry pull role and *Storage Blob Data
   Reader* on the storage account). `-RunNow -SkipCreate` starts one run.
5. **Check:** `az containerapp job execution list -n bb-shadow-job -g rg-brandbridgeai-dev -o table`;
   a run with nothing to score logs `{"outcome":"nothing_to_score"}`; with posts it logs one JSON
   summary and `{"outcome":"scored"}`. `python -m scripts.content_shadow status` from any machine still
   reports `output01_missing_or_failed`.
6. **Then stop the laptop job** (`catch-up --watch`): two runners are safe (the lock) but pointless.

To pause: `shadow_catchup_job.ps1 -Disable` (and `-JobName bb-shadow-revisions -Disable`). The v1.1
models are not activated by any of this.

## 6. What success looks like

- `status`: `output01_missing_or_failed` is 0 (or only posts that arrived in the last minutes);
  `commercial_intent_completed` and `language_completed` equal the OUTPUT01 rows (completed +
  gated); `failed` is 0 or a handful.
- The current models are still the active ones; creator screens, summaries and matching look
  exactly as before.
- Report to the team: total posts, duration, posts/s, failures (error types), and the counts from
  `status`. The old-vs-new comparison is the next step (separate work).

## 6a. Switching between the current models and v1.1

Both sets stay registered and scored; the switch only changes which one is **active** (every
reader asks the registry). The set switched away from becomes a *candidate*, never retired, so it
keeps running and the way back stays open.

    cd backend
    python -m scripts.ops.switch_content_models report                     # what stands in the way
    python -m scripts.ops.switch_content_models report --to v1             # the way back
    python -m scripts.ops.switch_content_models switch --to v1.1 \
        --approved-by <email> --validation-report <uri>                    # dry run
    # ... and with --apply: a ready report, a terminal, the backup phrase, the switch phrase

`report` checks: both sets registered; v1.1 has a usable row for every eligible post; the three
validation reports; Output02 reviewed by a person (the database refuses it otherwise); v1.1 uses
the pinned project encoder (clusters reuse stored post vectors by encoder revision and role, and
encode any post that has none, so v1.1 stores no vectors); not inside the nightly matching window (21:00-23:00 UTC); and the
known code gaps (`KNOWN_GAPS` in `app/services/content_model_switch.py`). It says READY when every check
is ok; there are no code gaps left (the on-demand worker runs v1.1, section 6b). Take a database backup before
`--apply`. Compare the two sets first (`scripts/ops/compare_all_creators.py`, read only).

### 6b. The on-demand worker on v1.1 (one setting)

`bb-content-job` (the worker that answers creators' "run" requests) runs the current models by
default. Set `CONTENT_MODEL_SET=v1.1` and it runs v1.1 instead; unset it (or `v1`) and it is back on
the current models. Same job, same schedule, same queue; nothing else changes.

| Setting | v1 (default) | v1.1 |
|---|---|---|
| `CONTENT_MODEL_SET` | unset or `v1` | `v1.1` |
| release downloaded | `MODEL_RELEASE` | `SHADOW_RELEASE` (e.g. `content_bundles_v1_1_2026-12-02`) |
| size | 1 vCPU / 2 Gi | **2 vCPU / 4 Gi** (the v1.1 models need about 1.1 GB) |

What a request does on v1.1 (`app/services/content_worker_v11.py`): scores the creator's posts that
have no v1.1 row yet (and posts whose caption changed), writes the creator's summary from the v1.1
rows, then the cluster rebuild runs as before (the pinned encoder comes from the same release).
No exclusions apply to a creator who asked. The 10-minute shadow job keeps scoring everyone else.
Set it with `infra/deployment/content_job_model_set.ps1` (dry run by default; it changes only the image,
the two settings and the size, never the secrets, schedule or `WATCH_ARGS`):

    pwsh ./infra/deployment/content_job_model_set.ps1 -Set v1.1 -ImageTag <worker tag> \
        -Release content_bundles_v1_1_2026-12-02            # dry run: plan, checks, request body
    ... add -Apply [-RunNow]                                 # typed phrase "CHANGE bb-content-job"
    pwsh ./infra/deployment/content_job_model_set.ps1 -Set v1 -Apply     # the way back

Who is answered is `WATCH_ARGS` (today `--split test --max-creators 50`: test creators only; real creators'
requests wait). To answer everyone, add `-WatchArgs "--max-creators 50"` to the same command (the dry run
warns; put `--split test` back the same way). Answering real creators before the registry is switched shows
them a v1.1 summary that matching does not use yet, so do it together with the switch (6a).

Try it with `WATCH_ARGS="--split test"` first. Which models the *product* shows is still the
registry's active set (section 6a); this setting only chooses which models answer requests.

### 6c. Let every creator see v1.1 before the switch (a flag)

`CONTENT_SHADOW_PREVIEW_EMAILS` shows the v1.1 summary on named creators' screens; `CONTENT_SHADOW_PREVIEW_ALL=true`
does it for **every** creator, with the same safeguards: it is computed in memory from the stored v1.1 rows,
nothing is saved, matching and every other reader keep using the active models (`usable_for_matching` is false
for a preview), and a creator with no v1.1 rows yet sees the usual answer. It is an App Service setting, so no
deploy beyond the API version that has it: set it to `true` to turn it on, `false` or remove it to turn it off.
This is different from the registry switch (6a), which changes what matching uses for everyone.

## 7. Who to ask

- Content models, bundles, the reproduction check: **Mohit**.
- Database, matching, worker machine: **Harshit**.
- Running the job, schedule: **Manjusha** / **Harshit**.

## Appendix: result schema v2 (`result.schema = content_bundle_result_v2`)

| Output | Columns | `result` keys |
|---|---|---|
| OUTPUT01 | label = category (C1 via S2), label_score = calibrated confidence, sublabel = subcategory; GATED rows: label `unclear`, decided_by RULE, rule_name `gate_unclear` | `category_top3`, `category_abstain`, `category_rule`, `subcategory_score`, `subcategory_abstain`, `subject_tags` [{id, score}], `editorial_formats` [{id, score}] (≤ 2), `intent` {id, score}, `intent_abstain`, `components`, `truncated`, `original_token_count`, `review_flags` |
| COMMERCIAL_INTENT | label, label_score, decided_by MODEL / RULE, rule_name; dependency = the OUTPUT01 row of the same post | `confidence_band`, `sponsored_candidate`, `needs_review`, `probabilities` (4 ids, calibrated), `abstain`, `component` |
| LANGUAGE | label = language group, label_score, sublabel = script (Latin, Devanagari, Other Indic, Mixed, None), decided_by, rule_name | `iso_codes`, `iso_mapping`, `label_source`, `script_shares`, `dominant_other_script`, `review_reason`, `abstain`, `component` |

- An abstained label (calibrated confidence below its τ) is stored with its `*_abstain: true`;
  the label is kept.
- `confidence_band`: high = a rule decided or confidence ≥ τ (0.8161); medium = 0.60 ≤ confidence
  < τ; low otherwise. `sponsored_candidate`: SPONSORED = brand_sponsored or affiliate_marketplace
  at band high; ORGANIC = organic; UNKNOWN otherwise (as Output02).
- Script label, script shares and ISO codes come from Output03's own functions (frozen
  `method_01` constants), applied to the post's caption.
