#!/usr/bin/env python3
"""BrandBridge AI - brand batch generator: new brands (live API YouTube channels or public observed Instagram pages)
-> brand users, generated brand fields, campaigns, requirements, product PDFs and noised raw briefs, ready to load.

One command per source, on Windows or macOS. It drives the proven steps of brandbridge_brands_pipeline (the code behind
brand batches 1-3 and Instagram brand batch 2), so every generated field follows the documented logic (Data Strategy v3):

  live API / public observed     brand name, description, logo, channel or page, counts, posts (kept as captured)
  generated brand fields         contact person, payment terms (15/30/45/60), head-office city, products + INR prices,
                                 Instagram presence for YouTube-only brands (from channel context; nothing copied),
                                 login user (first@example.com, bcrypt hash only, BRAND role; dual role for creator-run businesses)
  generated campaigns (v2)       2 per brand on average (floor 1, cap 5), class quotas per category, 5% premium macro,
                                 eligible pool >= 20, product link, brief + raw brief in 5 styles, requirements, product PDFs,
                                 writing noise on 70% of eligible raw briefs (frozen test campaigns never touched)
  after loading (--post-fix)     25_post_fixes B, D, C3, C1, C2, E, F: categories, product links, taxonomy / vertical /
                                 formats, start dates spread, target ages widened (each dry run first, backed up)

Sources
  youtube    YouTube brand collector zip(s) (brandbridge_youtube_india_brand_collector.py output).
             Stage 1 (no --review): ingest + a review workbook  out_yt_brands_<batch>/BrandBridge_YouTube_Brand_Review_<batch>.xlsx.
                 Fill the label column per channel: BRAND, MEDIA_BRAND, CREATOR_WITH_BUSINESS (kept) or CREATOR,
                 PUBLIC_FIGURE, UNCLEAR (dropped); set country to another code for non-Indian brands.
             Stage 2 (--review <that xlsx>): verification merge, build, validate, dual-role commercial data, campaigns.
  instagram  Instagram brand capture zip (all_profiles*.csv / all_media*.csv) + a handles list + a curation module
             (bbbrands/curation_<batch>.py with BRANDS_<batch>: category, products and facts per brand, written by hand like
             bbbrands/curation_b2.py).

Usage
  python synthetic_brand_generator.py youtube   --zip ~/Downloads/YoutubeLiveDataBrands_v6.zip --batch b4 --env <REPO>/.env
  python synthetic_brand_generator.py youtube   --zip ~/Downloads/YoutubeLiveDataBrands_v6.zip --batch b4 --env <REPO>/.env \\
         --review out_yt_brands_b4/BrandBridge_YouTube_Brand_Review_b4.xlsx [--instagram 25] [--load [--apply] [--post-fix]]
  python synthetic_brand_generator.py instagram --zip ~/Downloads/Brands_v3.zip --handles handles_b3.txt \\
         --curation bbbrands.curation_b3:BRANDS_B3 --batch ig3 --env <REPO>/.env [--load [--apply] [--post-fix]]

Nothing is written to the database without --load (dry runs) and --apply (real writes, each after its dry run).
The DB URL and keys are read by the pipeline from --env and never printed. Nothing is committed to git.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEEP_LABELS = ("BRAND", "MEDIA_BRAND", "CREATOR_WITH_BUSINESS")
ALL_LABELS = KEEP_LABELS + ("CREATOR", "PUBLIC_FIGURE", "UNCLEAR")


def downloads() -> Path:
    home = Path.home()
    for p in (home / "Downloads", home / "OneDrive" / "Downloads"):
        if p.exists():
            return p
    return home / "Downloads"


def find_dir(arg: str | None, name: str, marker: str) -> Path:
    cands = [Path(arg).expanduser()] if arg else [HERE / name, HERE.parent / name, downloads() / name]
    for c in cands:
        if (c / marker).exists():
            return c.resolve()
    raise SystemExit(f"{name} not found (looked in {', '.join(map(str, cands))})")


class Runner:
    def __init__(self, cwd: Path, log_path: Path, print_only: bool):
        self.cwd, self.log_path, self.print_only, self.log = cwd, log_path, print_only, []

    def run(self, step: str, script: str, *args, cwd: Path | None = None) -> None:
        cmd = [sys.executable, script, *[str(x) for x in args]]
        where = cwd or self.cwd
        shown = " ".join(f'"{c}"' if " " in c else c for c in cmd[1:])
        print(f"\n=== {step}\n    (in {where.name}) python {shown}", flush=True)
        if self.print_only:
            return
        t0 = time.time()
        rc = subprocess.run(cmd, cwd=where, env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")).returncode
        self.log.append(dict(step=step, cmd=shown, cwd=str(where), rc=rc, seconds=round(time.time() - t0, 1)))
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.write_text(json.dumps(self.log, indent=1), encoding="utf-8")
        if rc != 0:
            raise SystemExit(f"step failed: {step} (exit {rc}). Fix the cause and re-run the same command; finished steps are cached.")


def existing(paths) -> list[str]:
    return [p for p in paths if os.path.exists(p)]


def write_review_workbook(ingests: list[str], path: Path) -> int:
    """One row per ingested channel for the human brand review (sheet 'New channels', read by 00_merge_brand_verification.py)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    rows, seen = [], set()
    for ing in ingests:
        p = Path(ing) / "brandbridge_youtube_brands.json"
        if not p.exists():
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        for ch in (d.get("channels") or d.get("brands") or (d if isinstance(d, list) else [])):
            cid = ch.get("channel_id")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            c = ch.get("channel") or {}
            stats = c.get("statistics") or {}
            cls = ch.get("classification") or {}
            vids = "; ".join((v.get("title") or "")[:70] for v in (ch.get("videos") or [])[:5])
            rows.append([cid, c.get("title") or ch.get("handle"), "", str(cls.get("entity_type") or cls.get("label") or ch.get("entity_type") or ""),
                         "", "", c.get("country") or "", (ch.get("brand_metrics") or {}).get("subscriber_count") or stats.get("subscriber_count") or stats.get("subscriberCount"),
                         ch.get("brandbridge_category"), (c.get("description") or "")[:300], vids])
    wb = Workbook()
    ws = wb.active
    ws.title = "New channels"
    head = ["channel_id", "title", "label", "suggested_role", "confidence", "evidence", "country", "subscribers", "category",
            "description", "recent_video_titles"]
    ws.append(head)
    for r in rows:
        ws.append(r)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in range(2, len(rows) + 2):
        ws.cell(r, 3).fill = PatternFill("solid", fgColor="FFF2CC")
    dv = DataValidation(type="list", formula1='"' + ",".join(ALL_LABELS) + '"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"C2:C{max(2, len(rows) + 1)}")
    for col, w in zip("ABCDEFGHIJK", (26, 34, 22, 20, 11, 40, 9, 12, 12, 60, 60), strict=False):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "C2"
    guide = wb.create_sheet("How to label")
    for line in ["Fill column C (label) for every channel, judging from title, description and recent video titles:",
                 "BRAND - a company or product brand (kept)", "MEDIA_BRAND - a media / publishing brand that sells to advertisers (kept)",
                 "CREATOR_WITH_BUSINESS - a creator who also runs a business (kept, loaded as one user with CREATOR + BRAND roles)",
                 "CREATOR, PUBLIC_FIGURE, UNCLEAR - not loaded as brands",
                 "country: IN for Indian brands; another country code drops the row; blank = unknown.",
                 "confidence (0-1) and evidence (one line, e.g. the business name) are optional but help later reviews.",
                 "Then run the same command again with --review <this file>."]:
        guide.append([line])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return len(rows)


def campaigns(R: Runner, a, b: str, env: str, users_file: str, yt: Path, today: str) -> tuple[str, str]:
    metrics = existing([str(yt / "out_metrics" / "creator_metrics.json")]) + sorted(glob.glob(str(yt / "out_b*_commercial" / "creator_metrics.json")))
    removed = existing([str(yt / "out_cleanup" / "removed_creators.json")])
    cm = ["--creator-metrics", *metrics] if metrics else []
    ex = ["--exclude-creators", removed[0]] if removed else []
    OC, OT = f"out_campaigns_{b}", f"out_text_{b}"
    R.run("07 campaigns (v2 rules)", "07_build_campaigns.py", "--v2", "--brand-users", users_file, "--per-brand-avg", str(a.campaigns_per_brand),
          "--seed", f"brandbridge-campaigns-v2-{b}", "--protect", "human/pairs_set_v1.json", "--as-of", today, *cm, *ex, "--out", OC)
    R.run("10 product PDFs", "10_build_product_pdfs.py", "--sheets", f"{OC}/product_sheets.json", "--campaigns", f"{OC}/brandbridge_campaigns.json",
          "--out-dir", "product_docs", "--offline")
    R.run("08 validate campaigns", "08_validate_campaigns.py", "--out", OC, "--brand-users", users_file, "--check-pdfs", *cm, *ex)
    R.run("12b raw-brief writing noise (70%)", "12b_noise_briefs.py", "--campaigns", OC, "--out", OT, "--share", str(a.noise_share))
    R.run("08 validate noisy briefs", "08_validate_campaigns.py", "--out", OC, "--file", f"../{OT}/brandbridge_campaigns.noisy.json",
          "--brand-users", users_file, "--check-pdfs", *cm, *ex)
    return OC, OT


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", choices=["youtube", "instagram"])
    ap.add_argument("--zip", nargs="+", required=True, help="capture zip(s)")
    ap.add_argument("--batch", required=True, help="batch name, e.g. b4 or ig3")
    ap.add_argument("--env", required=True, help="<REPO>/.env with the database URL")
    ap.add_argument("--pipeline", default=None, help="brandbridge_brands_pipeline folder")
    ap.add_argument("--creator-pipeline", default=None, help="brandbridge_youtube_pipeline folder")
    # youtube
    ap.add_argument("--review", default=None, help="youtube: the labelled review workbook (or a verification JSON)")
    ap.add_argument("--include-rejected", action="store_true", help="youtube: also read the collector-rejected channels")
    ap.add_argument("--instagram", type=int, default=25, help="youtube: brands that get a generated Instagram presence")
    # instagram
    ap.add_argument("--handles", default=None, help="instagram: text file, one handle per line (the new brands)")
    ap.add_argument("--skip-report", default=None, help="instagram: optional JSON {handle: reason} for left-out handles")
    ap.add_argument("--curation", default=None, help="instagram: module:dict with the curated brand facts, e.g. bbbrands.curation_b3:BRANDS_B3")
    # campaigns + loading
    ap.add_argument("--campaigns-per-brand", type=float, default=2.0)
    ap.add_argument("--noise-share", type=float, default=0.7, help="share of eligible raw briefs that get writing noise")
    ap.add_argument("--as-of", default=str(date.today()), help="'today' for the campaign timeline")
    ap.add_argument("--no-campaigns", action="store_true")
    ap.add_argument("--load", action="store_true", help="run the database loaders as dry runs")
    ap.add_argument("--apply", action="store_true", help="with --load: run each loader for real after its dry run")
    ap.add_argument("--post-fix", action="store_true", help="with --load --apply: 25_post_fixes B D C3 C1 C2 E F")
    ap.add_argument("--print-only", action="store_true")
    a = ap.parse_args()
    if a.apply and not a.load:
        raise SystemExit("--apply needs --load")

    br = find_dir(a.pipeline, "brandbridge_brands_pipeline", "07_build_campaigns.py")
    yt = find_dir(a.creator_pipeline, "brandbridge_youtube_pipeline", "01_ingest_youtube.py")
    env = str(Path(a.env).expanduser().resolve())
    b = a.batch.strip().lower().replace(" ", "_")
    zips = [str(Path(z).expanduser().resolve()) for z in a.zip]
    os.chdir(br)
    refs = sorted(glob.glob("reference/*.json"))
    creator_users = existing([str(yt / "reference" / "brandbridge_creator_users.json")]) + sorted(glob.glob(str(yt / "out*" / "brandbridge_youtube_creator_users.json")))
    creator_handles = sorted(glob.glob(str(yt / "out*" / "brandbridge_youtube_instagram_handles.json")))
    brand_users = sorted(glob.glob("out_*/brandbridge_*brand_users.json"))
    brand_handles = sorted(glob.glob("out_*/brandbridge_*brand_handles.json"))

    if a.source == "youtube":
        OUT = f"out_yt_brands_{b}"
        R = Runner(br, br / OUT / "_generator_log.json", a.print_only)
        brand_users = [u for u in brand_users if not u.startswith(OUT + os.sep) and not u.startswith(OUT + "/")]
        R.run("19 existing identities (database read only)", "19_export_existing_identities.py", "--env", env, "--out", str(br / OUT), cwd=yt)
        ingests = []
        for i, z in enumerate(zips, 1):
            ing = f"{OUT}/ingest_{i}"
            ingests.append(ing)
            rej = ["--include-rejected"] if a.include_rejected else []
            R.run(f"01 ingest brand capture {i}", "01_ingest_youtube_brands.py", z, "--out", ing, *rej)
            R.run(f"01b channel thumbnails {i}", "01b_extract_thumbnails.py", z, "--out", ing, *rej)
        if not a.review:
            if a.print_only:
                print("\n(stage 1 ends with the review workbook)")
                return 0
            xl = br / OUT / f"BrandBridge_YouTube_Brand_Review_{b}.xlsx"
            n = write_review_workbook(ingests, xl)
            print(f"\nStage 1 done: {n} channels to review in {xl}\nLabel them, then re-run this command with --review \"{xl}\"")
            return 0
        rv = Path(a.review).expanduser().resolve()
        src = ["--json", f"{rv}:{b}"] if rv.suffix.lower() == ".json" else ["--xlsx", f"{rv}:{b}"]
        R.run("00 verification merge (keeps BRAND / MEDIA_BRAND / CREATOR_WITH_BUSINESS, India)", "00_merge_brand_verification.py", *src,
              "--known-brand-handles", *brand_handles, "--known-creator-handles", *creator_handles,
              "--known-db", f"{OUT}/_existing_identities.json", "--out", OUT)
        R.run("01c merge verified channels", "01c_merge_brand_ingests.py", "--ingests", *ingests, "--verification", f"{OUT}/brand_verification.json",
              "--out", OUT)
        all_users = creator_users + brand_users + [f"{OUT}/_existing_identities.json"]
        R.run("04 build brands (users, profiles, products, generated Instagram)", "04_build_youtube_brands.py",
              "--youtube", f"{OUT}/brandbridge_youtube_brands.json", "--reference", *refs, "--existing-users", *all_users,
              *(["--existing-brand-users", "out_brands/brandbridge_brand_users.json"] if os.path.exists("out_brands/brandbridge_brand_users.json") else []),
              "--existing-handles", *creator_handles, *brand_handles, "--creator-channels", *creator_handles,
              "--thumbnails", f"{OUT}/channel_thumbnails.json", "--verification", f"{OUT}/brand_verification.json",
              "--instagram", str(a.instagram), "--seed", f"brandbridge-ytbrands-ig-{b}", "--out", OUT)
        R.run("02 validate brands", "02_validate_brands.py", "--out", OUT, "--reference", *refs, "--brands-file", "brandbridge_youtube_brand_instagram.json",
              "--users-file", "brandbridge_youtube_brand_users.json", "--handles-file", "brandbridge_youtube_brand_handles.json",
              "--existing-users", *all_users)
        dual = Path(OUT) / "commercial_dual" / "creator_metrics.json"
        has_dual = a.print_only or (dual.exists() and json.loads(dual.read_text(encoding="utf-8")).get("creators"))
        if has_dual:
            R.run("11 commercial data for creator-run businesses", "11_generate_commercial_data.py", "--metrics", str(br / dual),
                  "--out", str(br / OUT / "commercial_dual"), "--subscriber-fallback", cwd=yt)
        users_file = f"{OUT}/brandbridge_youtube_brand_users.json"
    else:
        if not (a.handles and a.curation):
            raise SystemExit("instagram needs --handles and --curation (see bbbrands/curation_b2.py for the shape)")
        OUT = f"out_ig_brands_{b}"
        R = Runner(br, br / OUT / "_generator_log.json", a.print_only)
        brand_users = [u for u in brand_users if not u.replace("\\", "/").startswith(OUT + "/")]
        R.run("01a merge Instagram capture", "01a_convert_brand_capture.py", "--zip", zips[0], "--handles", str(Path(a.handles).expanduser().resolve()),
              *(["--skip-report", str(Path(a.skip_report).expanduser().resolve())] if a.skip_report else []), "--out", f"{OUT}/capture")
        ig_refs = sorted(glob.glob("reference/instagram_brand_reference_*.json")) or refs
        R.run("01 build brands (users, profiles, products, generated posts and insights)", "01_build_brands.py", "--data", f"{OUT}/capture",
              "--curation", a.curation, "--reference", *ig_refs, "--existing-users", *brand_users, *creator_users, "--out", OUT)
        R.run("02 validate brands", "02_validate_brands.py", "--out", OUT, "--reference", *ig_refs, "--existing-users", *brand_users, *creator_users)
        users_file = f"{OUT}/brandbridge_brand_users.json"
        has_dual = False

    OC = OT = None
    if not a.no_campaigns:
        OC, OT = campaigns(R, a, b, env, users_file, yt, a.as_of)
    print(f"\nBuilt {OUT}/" + (f", {OC}/, {OT}/ and product_docs/" if OC else ""))
    if not a.load:
        print("Load next with the same command plus --load (dry runs), then --load --apply.")
        return 0

    for real in ([False, True] if a.apply else [False]):
        tag, dry = ("REAL", []) if real else ("dry run", ["--dry-run"])
        if a.source == "youtube":
            R.run(f"05 load brands ({tag})", "05_seed_youtube_brands.py", "--out", OUT, "--env", env, *dry)
            if has_dual:
                R.run(f"12 load creator-run business commercial data ({tag})", "12_seed_commercial_data.py", "--data", str(br / OUT / "commercial_dual"),
                      "--env", env, *dry, cwd=yt)
        else:
            R.run(f"03 load brands ({tag})", "03_seed_brands.py", "--out", OUT, "--env", env, *dry)
        if OC:
            R.run(f"09 load campaigns ({tag})", "09_seed_campaigns.py", "--data", OC, "--env", env, *dry, *(["--align-brand-dates"] if real else []))
            R.run(f"09 noisy raw briefs ({tag})", "09_seed_campaigns.py", "--data", OT, "--file", "brandbridge_campaigns.noisy.json",
                  "--update-raw-brief-only", "--env", env, *dry)
    if not a.apply:
        print("\nDry runs done. Check the reports, then re-run with --load --apply.")
        return 0
    if a.post_fix:
        for step in ("B", "D", "C3", "C1", "C2", "E", "F"):
            R.run(f"25 post-fix {step} (dry run)", "25_post_fixes.py", step, "--env", env, "--dry-run")
            R.run(f"25 post-fix {step} (REAL, backed up)", "25_post_fixes.py", step, "--env", env)
    print("\nDone. Re-run brandbridge_youtube_pipeline/profile_training_data.py (read-only) to refresh the dataset profile.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
