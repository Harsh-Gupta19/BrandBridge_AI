# Content understanding: handoff

For an engineer (and their Claude Code) continuing work on `feature/content-understanding`.
Read this file first, then [DECISIONS.md](DECISIONS.md) (the master record). The rules in §6 are
binding.

## 1. What this is

The **content-understanding experiment** reads one post's caption (plus its hashtags and links)
and predicts **seven dimensions**: category, subcategory, subject tags, editorial format, intent,
commercial intent and language. The labels feed each creator's profile, and through it
creator–brand matching.

**The selected pipeline** (selection record v1, SHA-256 `4125f8e9…1487`, D172):

| Component | Dimensions | What it is |
|---|---|---|
| **A** | category; commercial intent (+ the disclosure rule); language (character n-gram model + the other-Indic script rule) | TF-IDF word and character n-grams + logistic regression, with structured features |
| **C1** | subcategory, subject tags, editorial format, intent | multilingual-e5-small fine-tuned with LoRA, one multi-task model (seed 13, run `6965d8b6`) |

Then temperature scaling and an abstain threshold τ (single-label dimensions), and shrunk
per-label thresholds for tags and formats (D141). On the sealed test set the pipeline is
significantly better than production today on 6 of 7 dimensions (category is the exception).

**Status**

| Done | Next |
|---|---|
| Phases 0–9 (protocol, data freeze, preprocessing, baselines, model C, rules/calibration, ablations, profiles, extensibility, selection + the one-time test) | Team review of the results |
| Phase 10: [final_report.md](final_report.md) and [detailed_report.md](detailed_report.md) | Integration into the app (checklist: [integration_notes.md](integration_notes.md)) |
| Monastery viewer, Phases A and B ([monastery_phase_b_scope.md](monastery_phase_b_scope.md)) | The matching experiment (planning stage, §8) |
| Bundles v1 + one local loader ([bundles_v1.md](bundles_v1.md)) | Follow-up experiments (§8) |
| "Try a caption" (local server + Monastery view) | |

## 2. Branch state

- Branch: **`feature/content-understanding`** (pushed). No PR is opened until the team review
  (D161).
- `main` is merged in at **`8117d06`** (main at `9ec2b6d`), with `git merge --no-ff`. **Never
  rebase**: experiment records pin commit SHAs.
- Backup before that merge: tag **`pre-main-merge-2026-11-28`** and branch
  **`backup/pre-main-merge-2026-11-28`** (both at `7323274`). Keep them until the owner says otherwise.

Key commits (newest first):

| Commit | What |
|---|---|
| `df1df5e` | Integration notes: inherited test failures, integration checklist |
| `8117d06` | Merge `origin/main`; our view migration renumbered to `0022_caption_prose_groups` |
| `7323274` | Try a caption: local server + dev-only Monastery view (D197) |
| `b439506` | Snapshot v11: synthetic examples predicted by the selected systems (D196) |
| `430b757` | Monastery Phase B step 3: Sample data, walkthrough, detail views (D195) |
| `9785571` | Monastery Phase B step 2: Map and Taxonomy views, snapshot v10 (D192–D194) |
| `e1356f4` | Bundles v1: A export, three hashed bundles, loader, reproduction check (D187–D191) |
| `fdb752e` | Monastery Phase B step 1: snapshot v9 (D185–D186) |
| `ca4d887` | Monastery viewer, Phase A (D182–D183) |
| `1b051e0` | Phase 10: final report, snapshot v7, decision log |
| `747064b` | Phase 9: the one-time test run, locked to record v1 |
| `e0994a8` | Phase 9 selection record v1 (D172) |

## 3. Where things live

**Code** (`backend/app/ml/training/content_understanding/`):

| Path | What |
|---|---|
| `preprocess/` | `preprocess_v2` (frozen): cleanup, typed links, hashtag classes, the 256-token input |
| `experiments/` | phases 3–10: baselines, decision rules, calibration, ablations, profiles, selection, test run |
| `experiments/phase10/` | snapshot builder (`snapshot.py`), report, Phase B data (`phase_b.py`), `example_trace.py`, `explain.py`, `synthetic_predictions.py`, private pack builder |
| `bundles/` | `components.py` (A as plain arrays), `export_a.py` (Colab), `assemble.py`, **`predict.py` (the loader)**, `check.py` (reproduction + latency), `server.py` (Try a caption) |
| `model_c/` | model C training, export and bundle loading |
| `config/` | pinned taxonomy, preprocess config, rule files, selection record v1 |

**Docs** (`docs/ml/content-understanding/`):

| File | What |
|---|---|
| [PROTOCOL.md](PROTOCOL.md), [PLAN.md](PLAN.md) | the locked protocol and the plan |
| **[DECISIONS.md](DECISIONS.md)** | **the master record**: every decision D01–D199, deviations, viva questions |
| [final_report.md](final_report.md) | results (numbers of record) |
| [detailed_report.md](detailed_report.md) | plain-language explanation of every step |
| [bundles_v1.md](bundles_v1.md) | bundle manifest schema, ids, hashes, check results |
| [integration_notes.md](integration_notes.md) | integration checklist and inherited test failures |
| [monastery_phase_b_scope.md](monastery_phase_b_scope.md) | Monastery Phase B scope |
| `monastery_snapshot_v*.json` | the viewer's data (aggregates and synthetic examples only) |

**Notebooks**: `notebooks/model_experiments/content_understanding/` (00–07), thin Colab runners
committed without outputs; the logic lives in the package.

**Monastery** (the read-only results viewer): `frontend/src/features/monastery/`, its config
`frontend/vite.monastery.config.ts`, `frontend/monastery.html`, `frontend/scripts/monastery-try.mjs`,
tests `frontend/tests/monastery*.test.tsx`.

## 4. What is NOT in git

| Item | Where it goes locally | How to get it |
|---|---|---|
| **Bundles v1** (`output01`, `commercial_intent`, `language`; about 110 MB) | `data/content_understanding/bundles_v1/<name>/` | shared personally by the owner |
| The pinned e5 encoder folder (`encoder_fd1525a9…`) | anywhere; point `OUTPUT01_ENCODER_DIR` at it | part of the Output01 model release ([../../content_intelligence/RUNBOOK.md](../../content_intelligence/RUNBOOK.md)) or from the owner |
| dataset_v1 (Parquet), preprocess_v2 features, run folders, the test-run outputs | `data/content_understanding/dataset_v1/`, `features/preprocess_v2/`, `runs_p9_copy/` (the stored Phase 9 predictions the checks compare with), … | **ask the owner** if a task needs them |
| The private real-caption examples pack | `data/content_understanding/monastery_private/` | **ask the owner**; local only, never committed or built |

`data/content_understanding/` is git-ignored as a whole. Never add data, models, checkpoints,
`.env` or credentials to git.

**Verify the bundles** after copying them:

```bash
cd data/content_understanding/bundles_v1
for b in output01 commercial_intent language; do
  (cd "$b" && shasum -a 256 -c SHA256SUMS --quiet && echo "$b: files OK")
done
shasum -a 256 */SHA256SUMS   # compare with the "SHA256SUMS sha256" column in bundles_v1.md
```

The loader checks everything again on load (every file, the manifests, the selection record,
the preprocess config and the encoder revision) and refuses to run on any mismatch
(`BundleError`).

## 5. How to run

**Environment**

- Python **3.12** (the CI version): `cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt -r requirements-ml.txt "peft==0.14.0"`
  (torch and transformers come with sentence-transformers in `requirements-ml.txt`; `peft` is
  needed by the C1 loader and pinned to the version the bundle was scored with).
- Node **22** (`node -v`); then `cd frontend && npm ci`.
- Once per clone: `backend/.venv/bin/pip install nbstripout && backend/.venv/bin/nbstripout --install`
  (strips notebook outputs on commit).
- `export OUTPUT01_ENCODER_DIR=<path to the pinned encoder folder>` for anything that loads the
  bundles.

**Bundle loader** (CPU, no server):

```bash
cd backend
.venv/bin/python - <<'EOF'
import os
from pathlib import Path
from app.ml.training.content_understanding.bundles.check import load
pipe = load(Path(os.environ["OUTPUT01_ENCODER_DIR"]))          # hash-checked
print(pipe.predict("Easy paneer tikka at home, no oven! #recipe", platform="INSTAGRAM")["final"])
EOF
```

Full reproduction check on all validation posts (needs `dataset_v1/`, `features/preprocess_v2/` and
`runs_p9_copy/` from the owner; about 7 minutes, about 2 GB RAM):
`.venv/bin/python -m app.ml.training.content_understanding.bundles.check validation --encoder "$OUTPUT01_ENCODER_DIR"`.
Latency and RAM: `… bundles.check latency --encoder "$OUTPUT01_ENCODER_DIR"`.

**Monastery** (from `frontend/`):

| Command | What |
|---|---|
| `npm run monastery` | the viewer, http://localhost:5174/monastery.html (dev mode: shows the private pack if present) |
| `npm run monastery:try` | the viewer + the local "Try a caption" server (127.0.0.1:8790) |
| `npm run monastery:build` | the static build (`dist/monastery`): no private pack, no Try view |

**Snapshot builds** (from `backend/`, in this order; each writes a local cache the next reads):

```bash
.venv/bin/python -m app.ml.training.content_understanding.experiments.phase10.phase_b          # taxonomy F1, walkthrough
.venv/bin/python -m app.ml.training.content_understanding.experiments.phase10.example_trace --encoder "$OUTPUT01_ENCODER_DIR"
.venv/bin/python -m app.ml.training.content_understanding.experiments.phase10.synthetic_predictions --encoder "$OUTPUT01_ENCODER_DIR"
.venv/bin/python -m app.ml.training.content_understanding.experiments.phase10.snapshot         # writes the next snapshot version
```

They read local data (not in git), so they normally run on the owner's machine. The snapshot
builder refuses to write if its privacy check finds a link, handle, email, id or caption.

**Colab notebooks**: `00_setup` … `07_export_a`. Each installs `backend/requirements-colab.txt`,
mounts the owner's private Drive and calls the package. Code reaches Colab as a repository archive
in the Drive `code/` folder (`repo_<commit>.tar.gz`); set `REPO_COMMIT` in the notebook.

## 6. Rules (binding)

**The protocol**
- The test split is **spent**: it was read once, on 28 Nov, by the locked test run (D172). Never
  read it again, for any reason.
- **No re-selection** after the test: selection record v1 stands.
- Every change to the protocol is a **dated deviation**, logged in DECISIONS.md.

**Privacy**
- Real captions never go into git or into any build. Snapshots hold aggregates and synthetic
  examples only (D105); handles and emails are masked as `@user`.
- The real-caption examples pack is local and **dev-only** (served only by `npm run monastery`).
  Real training captions may be shown there; test posts never; predictions only from validation
  (D186).
- No creator or brand names, handles, emails or ids in committed files; pseudonymised ids only.

**Isolation (D179)**: Monastery is a separate viewer. It touches no app screens or shared files;
it lives in its feature folder, its config and tests, plus its three `package.json` scripts.

**Data**: no writes to application tables or Supabase. Annotation changes only as **new versions**
in the local `annotation` schema, never in place. Production stays untouched (worker, API,
Output01/02/03 runtimes, `experiments/output_0*`, no `model_versions` rows) until integration.

**Git and decisions**
- **Merge, never rebase.** Don't commit or push without the owner's approval.
- Log every decision in DECISIONS.md with the **next free D-number** (D200 at the time of writing).
- Before every commit: `ruff check` and the full `pytest` (backend); lint, tests and both builds
  (frontend) when it changed.

**This machine and others**
- Ask before deleting anything outside the repo, and before stopping any process you did not
  start in your session (stop your own by its PID, never by port).
- Docker stays **off** unless the owner asks. Heavy jobs (refits, embedding, training) run on
  **Colab**: the owner's Mac has 8 GB RAM and little free disk (stop local work below 3 GB, D76).

## 7. Decisions agreed but not yet in code

- **One composite `model_version_id` for OUTPUT01** (A category + C1): the `output01` bundle is
  built for that (D188); registration waits for integration.
- **Merge LoRA into the base weights if production lacks `peft`**, then re-check the
  reproduction.
- **Activate the content models together with matching.** Matching v3.1's content signals
  (content fit from clusters, Output01 intent, cluster engagement) are built but switch on only
  when all content models are active; thresholds are re-checked at that point.

## 8. Open items

- **Integration checklist**: [integration_notes.md](integration_notes.md#integration-checklist)
  (composite bundle, LoRA merge, commercial band mapping, schema version, Python 3.12 parity,
  full re-score, migration 0022 for local DBs, matching thresholds, coordinated activation).
- **The matching experiment** (planning stage, nothing built): offline and read-only, no schema
  changes; an ablation of A + C1 content signals inside matching v3.1; timing per pipeline stage.
- **Follow-up experiments** ([final_report.md](final_report.md) §14): a blind, double-annotated
  gold set and relabelling (D155); A vs C1 for category and commercial intent on fresh labels
  (D175); an abstain-based `unclear` gate (D176); multi-task vs single-task C (D154); the staged
  subject-tag rediscovery check (D159).
- **Known inherited test failures**: four tests fail on pure `main` as well
  ([integration_notes.md](integration_notes.md#known-issues-inherited-from-main)):
  `test_worker_job::test_a_failed_download_fails_the_run_and_never_starts_the_worker`,
  `test_knowledge_answer::test_interactive_model_uses_the_rag_timeout_and_no_retries` and two in
  `test_rag_warm_up`. Not caused by this branch.

## 9. First 30 minutes

1. **Backend tests**

   ```bash
   cd backend && .venv/bin/ruff check . && .venv/bin/python -m pytest -q
   ```

   Expect everything to pass except the four inherited failures (§8). Postgres integration tests
   skip without a database.

2. **Frontend and Monastery**

   ```bash
   cd frontend && npm ci && npm run lint && npm test && npm run build && npm run monastery:build
   npm run monastery         # open http://localhost:5174/monastery.html, then Ctrl+C
   ```

3. **With the bundles** (after §4's hash check)

   - Ghatkopar trace (needs only the bundles, the encoder and the committed snapshot v10):

     ```bash
     cd backend
     .venv/bin/python -m app.ml.training.content_understanding.bundles.server --port 8791 &
     SERVER=$!; sleep 15
     .venv/bin/python - <<'EOF'
     import json, httpx
     from app.ml.training.content_understanding.experiments.phase10 import example_trace as ET
     stored = json.load(open("../docs/ml/content-understanding/monastery_snapshot_v10.json"))["example_trace"]
     got = httpx.post("http://127.0.0.1:8791/predict", json={"caption": ET.CAPTION, "platform": "youtube"}, timeout=60).json()
     print("identical (all but notes):", all(stored[k] == got[k] for k in stored if k != "notes"))
     EOF
     kill $SERVER
     ```

     Expect `identical (all but notes): True`.
   - 1,000-post reproduction sample (needs `dataset_v1/`, `features/preprocess_v2/` and
     `runs_p9_copy/` from the owner; about 40 seconds):

     ```bash
     cd backend
     .venv/bin/python - <<'EOF'
     import os
     import numpy as np
     from pathlib import Path
     from app.ml.training.content_understanding.bundles import check as CK
     from app.ml.training.content_understanding.dataset_io import load_dataset
     from app.ml.training.content_understanding.experiments.labels import spec
     from app.ml.training.content_understanding.experiments.phase3 import DATASET
     pipe = CK.load(Path(os.environ["OUTPUT01_ENCODER_DIR"]))
     ds = load_dataset(DATASET, ("validation",)).sample(1000, random_state=20261128)
     ds = ds.sort_values("post_id").reset_index(drop=True)
     feats = pipe.preprocess(ds[["post_id", "caption", "platform", "stored_hashtags"]])
     raw = pipe.raw_scores(feats)
     for dim in CK.DIMENSIONS:
         s = spec(dim); m = s.mask(ds); idx = np.flatnonzero(m)
         sub = feats.iloc[idx].reset_index(drop=True)
         a = pipe.decide_one(dim, sub, raw[dim][idx])
         b = pipe.decide_one(dim, sub, CK.stored_scores(dim, ds.post_id[m]))
         same = (a["pred"] == b["pred"]).all(1).mean() if s.multi else np.mean(a["index"] == b["index"])
         print(dim, int(m.sum()), "labels", same, "abstain", "-" if s.multi else np.mean(a["abstain"] == b["abstain"]))
     EOF
     ```

     Expect 1.0 for labels and abstain on all seven dimensions.

4. **Try a caption**: `cd frontend && npm run monastery:try`, open the "Try a caption" tab, click
   an example, press Run. If the tab says "Server not running", the bundles or the encoder path are
   missing.

If any step fails in a way not listed here, stop and ask the owner before changing code.
