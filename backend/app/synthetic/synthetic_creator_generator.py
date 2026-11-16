#!/usr/bin/env python3
"""BrandBridge AI - creator batch generator: from collected YouTube creators (live API data) to loadable BrandBridge rows.

One command for what run_batch5.sh did by hand, on Windows or macOS. It drives the proven steps of
brandbridge_youtube_pipeline (the same code that built batches 1-5), so every generated field follows the documented logic
(Data Strategy v3, "Generated fields"):

  live API (kept as collected)   channel, statistics, videos, categories, languages, country      -> 01_ingest_youtube.py
  matched                        the creator's own Instagram handle (self-links / web results)     -> 02_match_instagram.py
  generated Instagram presence   for a share of creators: followers = subscribers x category ratio,
                                 30 posts, captions/bio/hashtags from category + language banks,
                                 rhythm from uploads, reels share from Shorts share                  -> 03_generate_instagram.py
  generated login user           first@example.com, bcrypt hash only, CREATOR role, headline/bio fill -> 04_build_users_and_handles.py
  generated commercial fields    rate card (reach x engagement x category x region, clipped to scale
                                 band), 1-3 bundles, availability windows (70/20/10), preferences      -> 10_build_creator_metrics.py,
                                                                                                        11_generate_commercial_data.py
  after loading (optional)       gender label from the creator's own words (>= 0.8, quoted cue)      -> 22_fill_gender.py
                                 tier-dependent Instagram engagement + follower-based ER column       -> 25_post_fixes.py G, J

Nothing is written to the database unless you pass --load (dry runs only) and --apply (real writes, each after its dry run).

Usage
  python synthetic_creator_generator.py --input ~/Downloads/youtube_collect --batch b6 --env <REPO>/.env
  python synthetic_creator_generator.py --input ~/Downloads/youtube_collect --batch b6 --env <REPO>/.env --load            # + dry-run loads
  python synthetic_creator_generator.py --input ~/Downloads/youtube_collect --batch b6 --env <REPO>/.env --load --apply \\
         --gender decisions:<decisions.json> --post-fix                                                                 # real load

  --input      folder with the collector's UC*.json files (youtube_data_v3_collector.py output; api_collected/ is found
               automatically), or several folders / zips of YouTube captures
  --batch      short batch name: outputs go to <pipeline>/out_<batch>/ and out_<batch>_commercial/
  --instagram-share  share of the new creators that get a generated Instagram presence (default 0.43, as batch 5: 74 of 174)
  --pipeline   brandbridge_youtube_pipeline folder (default: next to this file's parent, else ~/Downloads)
  --gender     skip (default) | llm (22_fill_gender.py with LLM_API_KEY from --env) | decisions:<file> (labels decided in chat)

Safety: the DB URL, passwords and keys are read by the pipeline from --env and never printed. Gold / human rows and
app accounts are never written. Nothing is committed to git. Steps are re-runnable (each caches its work).
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def downloads() -> Path:
    home = Path.home()
    for p in (home / "Downloads", home / "OneDrive" / "Downloads"):
        if p.exists():
            return p
    return home / "Downloads"


def find_pipeline(arg: str | None, name: str) -> Path:
    cands = (
        [Path(arg).expanduser()] if arg else [HERE / name, HERE.parent / name, downloads() / name]
    )
    for c in cands:
        if (c / "01_ingest_youtube.py").exists() or (c / "07_build_campaigns.py").exists():
            return c.resolve()
    raise SystemExit(f"{name} not found (looked in {', '.join(map(str, cands))}); pass --pipeline")


class Runner:
    def __init__(self, cwd: Path, log_path: Path, print_only: bool):
        self.cwd, self.log_path, self.print_only, self.log = cwd, log_path, print_only, []

    def run(self, step: str, script: str, *args: str, cwd: Path | None = None) -> None:
        cmd = [sys.executable, script, *[str(x) for x in args]]
        where = cwd or self.cwd
        shown = " ".join(f'"{c}"' if " " in c else c for c in cmd[1:])
        print(f"\n=== {step}\n    (in {where.name}) python {shown}", flush=True)
        if self.print_only:
            return
        t0 = time.time()
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        rc = subprocess.run(cmd, cwd=where, env=env).returncode
        self.log.append(
            dict(step=step, cmd=shown, cwd=str(where), rc=rc, seconds=round(time.time() - t0, 1))
        )
        self.save()
        if rc != 0:
            raise SystemExit(
                f"step failed: {step} (exit {rc}). Fix the cause and re-run the same command; finished steps are cached."
            )

    def save(self) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.write_text(json.dumps(self.log, indent=1), encoding="utf-8")


def existing(paths) -> list[str]:
    return [p for p in paths if os.path.exists(p)]


def collector_files(inputs: list[Path]) -> tuple[list[Path], list[Path]]:
    """(input locations to ingest, UC*.json files carrying collector metadata)."""
    locs, files = [], []
    for p in inputs:
        if p.is_dir():
            sub = p / "api_collected"
            root = sub if sub.is_dir() and any(sub.glob("UC*.json")) else p
            locs.append(root)
            files += sorted(root.rglob("UC*.json"))
        elif p.exists():
            locs.append(p)
        else:
            raise SystemExit(f"input not found: {p}")
    return locs, files


def build_plan_overrides(files: list[Path], out: Path) -> bool:
    """Category, reach band and main language as the collector verified them (never re-derived). False if any file lacks them."""
    plans = {}
    for f in files:
        try:
            md = json.loads(f.read_text(encoding="utf-8")).get("metadata") or {}
        except (OSError, json.JSONDecodeError):
            return False
        c, b, lang = (
            md.get("brandbridge_category"),
            md.get("subscriber_tier"),
            md.get("main_language"),
        )
        if not (c and b and lang):
            return False
        plans[f.stem] = dict(
            category=c,
            reach_band=b,
            main_language=lang,
            source=f"collector {md.get('collector_version', '?')}",
        )
    if not plans:
        return False
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            dict(
                rule="category, reach band and main language as verified by the collector; never re-derived",
                count=len(plans),
                channels=dict(sorted(plans.items())),
            ),
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    return True


def count_creators(out_dir: Path) -> int:
    p = out_dir / "brandbridge_youtube_creators.json"
    if not p.exists():
        return 0
    d = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(d, dict):
        for k in ("creators", "channels", "records"):
            if isinstance(d.get(k), list):
                return len(d[k])
        return len(d)
    return len(d)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--input", nargs="+", required=True, help="collector output folder(s) or capture zips"
    )
    ap.add_argument(
        "--batch",
        required=True,
        help="batch name, e.g. b6 (outputs out_b6/ and out_b6_commercial/)",
    )
    ap.add_argument(
        "--env",
        required=True,
        help="<REPO>/.env with the database URL (and LLM_API_KEY for --gender llm)",
    )
    ap.add_argument("--pipeline", default=None, help="brandbridge_youtube_pipeline folder")
    ap.add_argument(
        "--brands-pipeline",
        default=None,
        help="brandbridge_brands_pipeline folder (post-fix steps, brand users)",
    )
    ap.add_argument(
        "--instagram-share",
        type=float,
        default=0.43,
        help="share of new creators that get a generated Instagram presence",
    )
    ap.add_argument(
        "--skip-categories",
        nargs="*",
        default=["kids"],
        help="categories that never get a generated Instagram (default kids)",
    )
    ap.add_argument(
        "--noise-share",
        type=float,
        default=0.3,
        help="share of generated bios/captions/headlines with writing noise",
    )
    ap.add_argument(
        "--label",
        default=None,
        help="source label stored with the batch (default youtube_batch_<batch>)",
    )
    ap.add_argument("--load", action="store_true", help="also run the database loaders as dry runs")
    ap.add_argument(
        "--apply",
        action="store_true",
        help="with --load: run each loader for real after its dry run",
    )
    ap.add_argument("--gender", default="skip", help="skip | llm | decisions:<file>")
    ap.add_argument(
        "--post-fix",
        action="store_true",
        help="with --load: 25_post_fixes G and J on the generated Instagram accounts",
    )
    ap.add_argument(
        "--print-only", action="store_true", help="print every command without running it"
    )
    a = ap.parse_args()
    if a.apply and not a.load:
        raise SystemExit("--apply needs --load")

    yt = find_pipeline(a.pipeline, "brandbridge_youtube_pipeline")
    if a.brands_pipeline:
        br = find_pipeline(a.brands_pipeline, "brandbridge_brands_pipeline")
    else:
        br = (yt.parent / "brandbridge_brands_pipeline").resolve()
        br = br if (br / "07_build_campaigns.py").exists() else None
    env = str(Path(a.env).expanduser().resolve())
    b = a.batch.strip().lower().replace(" ", "_")
    OUT, COM = f"out_{b}", f"out_{b}_commercial"
    label = a.label or f"youtube_batch_{b}"
    R = Runner(yt, yt / OUT / "_generator_log.json", a.print_only)
    inputs = [Path(x).expanduser().resolve() for x in a.input]
    locs, files = collector_files(inputs)
    print(
        f"pipeline {yt}\nbatch {b} -> {OUT}/, {COM}/ | inputs {len(locs)} | collector files {len(files)}"
    )

    os.chdir(yt)
    prior_outs = sorted(
        d
        for d in glob.glob("out") + glob.glob("out_b*")
        if os.path.isdir(d) and not d.endswith("_commercial") and d != OUT
    )
    handles = existing(
        ["reference/brandbridge_instagram_handles.json"]
        + [f"{d}/brandbridge_youtube_instagram_handles.json" for d in prior_outs]
    )
    brand_users = (
        sorted(glob.glob(str(br / "out_*" / "brandbridge_*brand_users.json"))) if br else []
    )
    users = (
        existing(
            ["reference/brandbridge_creator_users.json"]
            + [f"{d}/brandbridge_youtube_creator_users.json" for d in prior_outs]
        )
        + brand_users
    )
    skip = (
        handles[1:]
        + existing(["out_metrics/creator_metrics.json"])
        + [f"{OUT}/_existing_identities.json"]
    )
    template = "reference/instagram_template_v2.json"

    # 1. who is already in BrandBridge (database read only)
    R.run(
        "19 existing identities (database read only)",
        "19_export_existing_identities.py",
        "--env",
        env,
        "--out",
        OUT,
    )
    users += [f"{OUT}/_existing_identities.json"]
    # 2. category / band / language as the collector verified them
    ov = Path(OUT) / "plan_overrides.json"
    use_plan = build_plan_overrides(files, ov) if files else False
    print(
        f"plan overrides: {'yes, ' + str(len(files)) + ' channels' if use_plan else 'no (category and language derived by the pipeline)'}"
    )
    # 3. ingest live API data
    ingest = [
        *map(str, locs),
        "--out",
        OUT,
        "--source-label",
        label,
        "--discovery-language-codes",
        "--keep-channel-country",
        "--skip-existing",
        *skip,
    ]
    if use_plan:
        ingest += ["--plan-overrides", str(ov)]
    R.run("01 ingest live YouTube data", "01_ingest_youtube.py", *ingest)
    # 4. Instagram handle matching
    web = existing([f"reference/web_search_results_{b}.json"])
    R.run(
        "02 match Instagram handles",
        "02_match_instagram.py",
        "--out",
        OUT,
        *(["--web-results", *web] if web else []),
        *(
            ["--overrides", "manual_instagram_overrides.csv"]
            if os.path.exists("manual_instagram_overrides.csv")
            else []
        ),
        "--existing-handles",
        *handles,
    )
    # 5. generated Instagram presence for a share of creators
    n = count_creators(Path(OUT)) if not a.print_only else 0
    limit = max(0, round(n * a.instagram_share)) if n else 0
    print(f"creators ingested {n}; generated Instagram for {limit}")
    if limit:
        R.run(
            "03 generate Instagram presence",
            "03_generate_instagram.py",
            "--out",
            OUT,
            "--template",
            template,
            "--limit",
            str(limit),
            "--stratify-plan" if use_plan else "--stratify",
            *(["--skip-categories", *a.skip_categories] if use_plan and a.skip_categories else []),
            "--noise-share",
            str(a.noise_share),
            "--seed",
            f"brandbridge-yt2ig-selection-{b}",
            "--existing-handles",
            *handles,
        )
    # 6. users, handles; validation
    R.run(
        "04 build users and handles",
        "04_build_users_and_handles.py",
        "--out",
        OUT,
        "--existing-users",
        *users,
        "--noise-share",
        str(a.noise_share),
    )
    R.run("05 validate", "05_validate.py", "--out", OUT, "--template", template)
    # 7. commercial fields
    R.run(
        "10 creator metrics",
        "10_build_creator_metrics.py",
        "--out",
        OUT,
        "--batch-only",
        "--source-label",
        label,
        "--metrics",
        f"{COM}/creator_metrics.json",
    )
    R.run(
        "11 rates, bundles, availability, preferences",
        "11_generate_commercial_data.py",
        "--metrics",
        f"{COM}/creator_metrics.json",
        "--out",
        COM,
        "--subscriber-fallback",
    )
    R.run(
        "13 commercial review workbook",
        "13_export_commercial_review.py",
        "--data",
        COM,
        "--xlsx",
        f"{COM}/BrandBridge_Commercial_Data_Review_{b}.xlsx",
    )
    R.run(
        "14 creator index workbook",
        "14_export_batch_index.py",
        "--out",
        OUT,
        "--commercial",
        COM,
        "--xlsx",
        f"{OUT}/BrandBridge_Creator_Index_{b}.xlsx",
        "--label",
        f"Batch {b}",
    )
    print(
        f"\nBuilt. Review {OUT}/BrandBridge_Creator_Index_{b}.xlsx and {COM}/BrandBridge_Commercial_Data_Review_{b}.xlsx."
    )
    if not a.load:
        print("Load next with the same command plus --load (dry runs), then --load --apply.")
        return 0

    # 8. database loads: dry run first, real only with --apply
    for real in [False, True] if a.apply else [False]:
        tag = "REAL" if real else "dry run"
        R.run(
            f"06 load creators ({tag})",
            "06_seed_db.py",
            "--out",
            OUT,
            "--env",
            env,
            *([] if real else ["--dry-run"]),
        )
        R.run(
            f"12 load commercial data ({tag})",
            "12_seed_commercial_data.py",
            "--data",
            COM,
            "--env",
            env,
            *([] if real else ["--dry-run"]),
        )
    if not a.apply:
        print("\nDry runs done. Check the reports, then re-run with --load --apply.")
        return 0
    # 9. gender (after the rows exist)
    if a.gender.startswith("decisions:"):
        dec = str(Path(a.gender.split(":", 1)[1]).expanduser().resolve())
        R.run(
            "22 gender from decisions (dry run)",
            "22_fill_gender.py",
            "--env",
            env,
            "--from-decisions",
            dec,
            "--dry-run",
        )
        R.run(
            "22 gender from decisions (REAL)",
            "22_fill_gender.py",
            "--env",
            env,
            "--from-decisions",
            dec,
            "--apply",
        )
    elif a.gender == "llm":
        R.run("22 gender with the LLM (dry run)", "22_fill_gender.py", "--env", env, "--dry-run")
        R.run("22 gender with the LLM (REAL)", "22_fill_gender.py", "--env", env, "--apply")
    else:
        print("gender: skipped (new creators stay unlabelled; run 22_fill_gender.py later)")
    # 10. post-fix logic on generated Instagram accounts (tier engagement, follower-based ER)
    if a.post_fix:
        if not br:
            raise SystemExit(
                "--post-fix needs brandbridge_brands_pipeline (pass --brands-pipeline)"
            )
        for step in ("G", "J"):
            R.run(
                f"25 post-fix {step} (dry run)",
                "25_post_fixes.py",
                step,
                "--env",
                env,
                "--dry-run",
                cwd=br,
            )
            R.run(
                f"25 post-fix {step} (REAL, backed up)",
                "25_post_fixes.py",
                step,
                "--env",
                env,
                cwd=br,
            )
    print(
        "\nDone. Re-run brandbridge_youtube_pipeline/profile_training_data.py (read-only) to refresh the dataset profile."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
