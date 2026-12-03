# Monastery — handoff

Monastery is BrandBridge's standalone, read-only research viewer: the datasets, the content-understanding
experiment, Matching v1 / v2 / v3, the Final choice, and two dev-only tools (Try a caption, Try a campaign).
Design rules: `docs/monastery/MONASTERY_DESIGN.md` (read first).

Branch: `feature/monastery`, made from `origin/main` (`e651b7d0`) with only Monastery's files, plus the
Try-a-caption server on the production runtime v1.1. The research history (snapshot generators, pack
generators, the experiments) stays on `feature/content-understanding`.

## 1. What is in the branch

| Group | Paths |
|---|---|
| Viewer | `frontend/src/features/monastery/` (94 files), `frontend/monastery.html`, `frontend/vite.monastery.config.ts` |
| Scripts | three `monastery*` scripts in `frontend/package.json`; `frontend/scripts/monastery-try.mjs` |
| Tests | `frontend/tests/monastery*.test.ts(x)` (10 files); `backend/tests/unit/test_monastery_caption.py` |
| Try-a-caption server | `backend/scripts/monastery_caption/` (`server.py`, `trace_v11.py`) |
| Snapshots (aggregates only, 5.2 MB) | `docs/ml/content-understanding/monastery_snapshot_v{1,3–12}.json`, `docs/ml/matching-experiment/monastery_matching_snapshot_v1.json`, `docs/ml/matching-v2/monastery_matching_snapshot_v2.json`, `docs/ml/matching-v3/monastery_matching_snapshot_v3.json` |
| Parity fixture | `backend/tests/fixtures/hy_parity_fixture_v1.json` (numbers only; identical to the copy on `feature/matching-hy`) |
| Docs | `docs/monastery/MONASTERY_DESIGN.md`, this file, `docs/ml/content-understanding/monastery_phase_b_scope.md` |

Monastery borrows only the app's shared UI pieces (`src/components/ui/*`, `PageLoader`, `ErrorScreen`,
`ThemeToggle`, `ThemeProvider`, `i18n/translate`, `mergeClassProp`, `common.module.scss`, `styles.css`,
`public/favicon.svg`), all unchanged from main. No new npm package. No database, no Supabase, no network.

## 2. What works

| Part | Needs | Without it |
|---|---|---|
| Home, datasets, Content understanding (map v1.1, taxonomy, walkthrough, all results views, decisions), Matching v1 / v2 / v3 (five steps each), Final choice | nothing beyond the branch | — |
| Static copy (`npm run monastery:build` → `frontend/dist/monastery/`) | nothing | dev-only views show their note |
| **Try a caption** (dev) | the v1.1 bundles + the pinned e5 + a Python with the worker packages (§3) | "start the local server" |
| **Try a campaign** (dev) | the private Try-a-campaign pack (§3) | a "dev only" note |
| Sample data with real captions (dev) | the private examples pack (§3) | the committed synthetic examples |

Try a caption runs the **production content runtime v1.1** (`app.ml.inference.content_bundles.BundleRuntime`,
the code the shadow job runs): C1 for subcategory / tags / format / intent, category = the parent of C1's
subcategory (S2), A for commercial intent and language. `scripts/monastery_caption/trace_v11.py` shows every
step (preprocessing, raw top-3, rules, temperature, τ and abstain, the 7 labels) from the runtime's own public
pieces; its final labels equal `predict_batch` (tested) and it reproduces the recorded v1.1 validation
decisions (tested on 150 captions of the private reference pack). The server listens on 127.0.0.1 only and
never logs, saves or echoes a caption.

"Follow one caption" (on the map) is a fixed example stored in content snapshot v12; it was made with v1
(category from A). Try a caption shows v1.1.

## 3. Private files to give a teammate (never commit, never share further)

All are git-ignored at these paths. Copy them from the owner's laptop (or the private Drive) into the same
paths of the teammate's checkout of `feature/monastery`:

| File / folder | Size | Path in the checkout | For |
|---|---|---|---|
| `bundles_v1_1/output01/` | 4.8 MB | `data/content_understanding/bundles_v1_1/output01/` | Try a caption |
| `bundles_v1_1/commercial_intent/` | 25 MB | `data/content_understanding/bundles_v1_1/commercial_intent/` | Try a caption |
| `bundles_v1_1/language/` | 13 MB | `data/content_understanding/bundles_v1_1/language/` | Try a caption |
| pinned e5 `encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98/` | 465 MB | `.local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98/` | Try a caption |
| `try_pack_v1.json` | 8.6 MB | `.local/evidence/matching_v3/monastery/try_pack_v1.json` | Try a campaign (real names and captions) |
| `examples_pack_v1.json` | 0.6 MB | `data/content_understanding/monastery_private/examples_pack_v1.json` | Sample data, real captions |
| optional: `bundles_v1_1/reference/` | 10 MB | `data/content_understanding/bundles_v1_1/reference/` | the backend reproduction test only (private validation captions) |

The bundles and the encoder can live elsewhere: set `CONTENT_SHADOW_BUNDLES_DIR` and
`CONTENT_SHADOW_ENCODER_DIR` (the shadow job's own settings) instead. Check the bundles before use: in each
bundle folder `shasum -a 256 -c SHA256SUMS --quiet`, and the three `SHA256SUMS` files must hash to the values
in `docs/ml/content-understanding/SHADOW_RUNBOOK.md` (main). The server refuses to start on any mismatch.

Software: Node (the frontend's version), and Python 3.12 with `backend/requirements-worker.txt`
(`cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-worker.txt`).

## 4. Running

```bash
cd frontend
npm ci                          # first time
npm run monastery               # viewer → http://localhost:5174/monastery.html
npm run monastery:try           # viewer + the Try-a-caption server (127.0.0.1:8790)
npm run monastery:build         # static copy → frontend/dist/monastery/
```

Settings for `monastery:try`: `MONASTERY_PYTHON` (default `backend/.venv/bin/python`), `MONASTERY_TRY_PORT`
(default 8790, when that port is taken; the viewer's proxy follows it), `CONTENT_SHADOW_BUNDLES_DIR`,
`CONTENT_SHADOW_ENCODER_DIR`. The server alone: `cd backend && python -m scripts.monastery_caption.server`.
If port 5174 is taken, Vite picks the next one (it prints the address).

## 5. Checks

```bash
cd frontend && npx tsc -b && npm run lint && npx vitest run tests/monastery && npm run monastery:build
cd backend && python -m pytest tests/unit/test_monastery_caption.py && ruff check scripts/monastery_caption
```

Without the private files the dev-only tests skip (Try a campaign pack: 2; the real-model caption tests: 2).

## 6. Where the data comes from (research branch)

Monastery never computes results; it reads snapshots made by the experiments on `feature/content-understanding`:

| Data | Generator there |
|---|---|
| content `monastery_snapshot_v*.json` | the content-understanding snapshot step (`docs/ml/content-understanding/HANDOFF.md`) |
| matching v1 / v2 snapshots | `backend/app/ml/training/matching_experiment/snapshot.py`, `matching_v2/snapshot.py` |
| matching v3 snapshot | `python scripts/matching_v3.py p8-snapshot` (decisions R10, R11) |
| Try-a-campaign pack | `python scripts/monastery_try_pack.py` (full build reads the local bb-local-db read-only for names and captions; `--headers-only` adds campaign headers without it) |
| real-caption examples pack | the Phase B private examples pack builder (D186) |

To bring a later change across: `git checkout feature/content-understanding -- <paths>` on this branch (or merge
this branch the other way). Never rebase. A new content snapshot is picked up automatically (glob); a new
matching snapshot needs its path in `frontend/src/features/monastery/data/matchingSnapshots.ts`.
