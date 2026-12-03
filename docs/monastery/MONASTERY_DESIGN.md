# Monastery — design brief (v2, 3 Dec 2026)

Owner: Mohit. Every Claude Code session working on Monastery reads this file first. It extends the earlier decisions (D29, D161, D178, D179, D182, D185, D186, D195, M06 and `monastery_phase_b_scope.md`); where they differ, this file wins.

## 1. Purpose

Monastery is a standalone, read-only, local viewer that tells the story of BrandBridge's research: the datasets, the content-understanding experiment and the three matching experiments, ending with the final choice and a way to try it. It is for Mohit, the team, supervisors and the viva.

## 2. Principles (keep)

- **Standalone and isolated (D179):** own entry point (`frontend/monastery.html`, `vite.monastery.config.ts`), no changes to the app's router, navigation, shared components or dependencies; only `monastery*` scripts in `package.json`.
- **Aggregates only in git:** committed data are snapshot JSON files with aggregates and synthetic examples. Anything per-creator, per-pair, with names, captions or briefs comes from a **git-ignored local pack**, served only by the dev server (D186/D195), and the views that need it are **dev-only**.
- **Strings in `strings.ts`** (D182). Light and dark theme.
- **Only the necessary charts; ablations show only significant effects** (phase B scope note).
- **Plain language first:** every page opens with one or two sentences a non-specialist understands, then the detail.
- **Portable to main:** Monastery depends only on its own files (`monastery.html`, `vite.monastery.config.ts`, `src/features/monastery/**`), its `package.json` scripts and committed snapshot JSONs. It never imports experiment code (`backend/app/ml/training/**`, `experiments/**`). Generators for snapshots and private packs live on the research branch; Monastery only reads their output files. Dev-only views degrade gracefully when their local server or private pack is missing.

## 3. Information architecture: drill down, one level at a time

Never show everything on one page. Each click reveals one more level.

```
Home
├── Datasets (cards)                → dataset page: what it is, size, splits, synthetic vs real, privacy
└── Experiments (cards, in order)
    ├── Content understanding       → the existing map + node details (kept), corrected for v1.1
    ├── Matching v1                 → experiment page
    ├── Matching v2                 → experiment page
    ├── Matching v3                 → experiment page
    └── Final choice                → decision page → Try a campaign (dev only)
```

**Home page:** a short intro line, then two rows of cards — Datasets, and Experiments in story order. Each experiment card shows: the question in one line, the verdict in one line (e.g. "v2: no replicated gain"; "v3: CF2 replicated on test"), and a status chip.

**Experiment page (matching v1/v2/v3), sections reached one at a time** (tabs or steps, with next/previous):
1. **Question** — what we asked and why (the lesson from the previous experiment that led here).
2. **Design** — data, labels and judges, arms, gates, the selection rule; a diagram of the phases.
3. **Results** — validation, then test; gain-with-CI charts per arm × judge (× condition where relevant); a validation → test shrinkage chart for the replicated arm.
4. **Examples** — worked examples (synthetic or aggregate text in git; real ones only from the dev-only pack).
5. **Lessons** — what failed and why, what carried forward to the next experiment, production findings.

A thin "story line" across the top of every experiment page shows v1 → v2 → v3 → Final choice, with the current one highlighted.

## 4. The content-understanding experiment

Keep the current map, node details, presentation mode and "Follow one caption". Correct it for the deployed bundle:
- **v1.1 (current):** OUTPUT01 = C1 alone; **category = parent of C1's subcategory (rule S2, τ 0.8301)**; bundle `output01-bundle-v1.1@29276c590fae`; commercial intent `commercial_intent-bundle-v1.1@02d4c414dd92`.
- The old record v1 (category from model A) stays visible as history, labelled "superseded by v1.1".
- Wording: say "the v1.1 bundle (C1 with S2)" rather than "A+C1".

## 5. Final choice and Try a campaign

**Final choice page:** HY + no-posts fix, AWARENESS campaigns first. Show: the formula (0.65 × B0 brand side with content off + 0.35 × CA; B0 creator side), the evidence (CF2 replicated on test; HY-NP beats B0 on all three questions on validation, passing all pre-registered rules; parity with production code), what is not yet proven (SALES, human labels — Matching v3.1), and the production status (PR, flags off, ops checklist).

**Try a campaign (dev only, option B):**
- **20 v3 validation campaigns** (including the 10 shown in the B0 vs CF2 viewer), covering both objectives and at least 6 categories; validation labels only.
- For a chosen campaign: B0, CF2 and HY-NP top 10 side by side; per creator the CA breakdown, Sb, Sc, gate, and both judges' ratings where labelled; marks for creators in more than one list and for creators with no posts.
- **Edit requirements:** subcategories, formats wanted, intents, tags (and commercial intent). CA and the HY-NP ranking recompute live in the browser. best_post stays as computed for the original brief (say so on the page).
- CA in TypeScript must reproduce `hy_parity_fixture_v1.json` exactly (a unit test).
- All per-campaign and per-pair data come from a git-ignored local pack; nothing per-pair is committed.

## 6. Data

- Content: `docs/ml/content-understanding/monastery_snapshot_v*.json` (existing loader).
- Matching: `docs/ml/matching-experiment/monastery_matching_snapshot_v1.json`, `docs/ml/matching-v2/…_v2.json`, `docs/ml/matching-v3/…_v3.json` — aggregates only. Narrative text (question, design summary, lessons, worked-example text) may live in the snapshots or in Monastery's own data files.
- Private packs: git-ignored folder, dev-server only.

## 7. Done means

- Builds cleanly (`npm run monastery:build`), Monastery tests pass, no type errors.
- Every page checked in light and dark mode at laptop width.
- A privacy grep over committed files finds no ids, names, captions or briefs.
