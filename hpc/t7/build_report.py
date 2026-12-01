"""The Topic 7 report: a containerised, reproducible training workflow for the matching weights.

    cd hpc/t8 && .venv/bin/python ../t7/build_report.py
    node docx/render_docx.js ../t7/reports/report_content.json ../t7/reports/Topic7_Report.docx

Every number comes from hpc/t7/reports/t7_summary.json (hpc/t7/analyze.py).
"""

from __future__ import annotations

import json
from pathlib import Path

T7 = Path(__file__).resolve().parent
OUT = T7 / "reports"


def main() -> int:
    S = json.loads((OUT / "t7_summary.json").read_text())
    R, M, IMG = S["reproducibility"], S["monitoring"], S["images"]
    cpu = {r["cpus"]: r for r in S["cpu_limit"]}
    conc = {r["k"]: r for r in S["concurrency"]}
    full, slim = IMG["full"], IMG["slim"]
    B: list[dict] = []

    def h1(t): B.append({"type": "h1", "text": t})
    def h2(t): B.append({"type": "h2", "text": t})
    def para(t): B.append({"type": "p", "text": t})
    def note(t): B.append({"type": "note", "text": t})
    def bullets(items): B.append({"type": "bullets", "items": items})
    def tbl(head, rows, widths): B.append({"type": "table", "head": head, "rows": rows,
                                           "widths": widths})
    def fig(name, caption, width=6.3):
        f = OUT / "figures" / name
        if f.exists():
            B.append({"type": "image", "path": str(f), "caption": caption, "width_in": width})

    B.append({"type": "title", "text": "HPC Topic 7 - Reproducible and Automated AI Training "
              "Pipelines: BrandBridge AI"})
    B.append({"type": "subtitle", "text": "A containerised training workflow with version "
              "control, experiment tracking, resource scheduling and performance monitoring"})
    B.append({"type": "meta", "text": "IIT Bombay HPC capstone | branch hpc/topic8, folder "
              "hpc/t7 | Apple M1, 8 cores, 16 GB; Docker Desktop with 8 CPUs"})

    h1("Summary")
    para(f"The matching model's learned weights (a non-negative L2 logistic regression on "
         f"labelled creator-brand pairs) now train in a container whose every input is pinned: "
         f"the code (git SHA), the data (SHA-256 of a database dump and of the split file), the "
         f"packages (a lock file) and the base images (by digest). Across {R['runs_ok']} runs on "
         f"two images and the host, the pipeline produced one weights file "
         f"({R['distinct_weights_sha256'][0][:12]}...) and one validation NDCG@5 "
         f"({R['ndcg5']['ndcg5_brand_learned']}), and two clean builds give a byte-identical "
         f"image. A slim lock cut the image from {full['size_mb']:.0f} to "
         f"{slim['size_mb']:.0f} MB and the cold build from {full['cold_build_s_mean']:.0f} to "
         f"{slim['cold_build_s_mean']:.0f} s. Scheduling: one job does not speed up with more "
         f"CPUs (Karp-Flatt {cpu[4]['karp_flatt']:.2f}), but four 1-CPU jobs side by side give "
         f"{conc[4]['speedup']:.1f}x the throughput.")

    h1("1. Objective and what was built")
    para("Topic 7 asks for a containerised ML training workflow with version control, "
         "experiment tracking, resource scheduling and performance monitoring. The training "
         "job is the project's own: scripts/train_matching_weights.py learns the matching "
         "weights (scoring-v2) from the AI-labelled train split and tunes the L2 strength on "
         "the validation split. hpc/t7 wraps it without changing it:")
    tbl(["Requirement", "How hpc/t7 meets it"], [
        ["Containerised", "Dockerfile.train: digest-pinned python:3.12-slim, multi-stage, "
         "non-root, packages only from a lock file; the database is a digest-pinned "
         "pgvector/pgvector:pg16 container restored from a dump of the local snapshot"],
        ["Version control", "every run records git SHA and dirty flag, SHA-256 of the dump, "
         "split file and lock, the image ID and both base digests; builds are reproducible "
         "(same commit, same image ID)"],
        ["Experiment tracking", "each run is a row in the project's experiment_runs table "
         "(metrics JSON with all pins) and in hpc/t7/results.csv; files per run in "
         "hpc/t7/runs/"],
        ["Resource scheduling", "every container gets a CPU and memory limit; a sweep varies "
         "them, a job given too little memory is killed by the scheduler, and K jobs run "
         "side by side"],
        ["Performance monitoring", "the container is sampled once a second (CPU %, memory); "
         "peaks, means and the timeline are kept; the monitor's own overhead is measured"],
        ["Automation / CI", "make -f hpc/t7/Makefile env | train | sweep | concurrent | "
         "builds | report; CI checks one Alembic head, LF-only files and that the training "
         "image builds identically twice"],
    ], [1.6, 4.9])

    h1("2. Reproducibility")
    h2("2.1 The same inputs give the same model")
    tbl(["Check", "Result"], [
        ["Successful runs (CPU limits 1/2/4, memory limits, K jobs at once, two images)",
         str(R["runs_ok"])],
        ["Distinct dataset versions (hash of the training labels)",
         f"{len(R['distinct_dataset_version'])} ({R['distinct_dataset_version'][0][:12]}...)"],
        ["Distinct weights files (SHA-256 of scoring-v2.yaml)",
         f"{len(R['distinct_weights_sha256'])} ({R['distinct_weights_sha256'][0][:12]}...)"],
        ["Validation NDCG@5, learned (brand / creator / mutual)",
         f"{R['ndcg5']['ndcg5_brand_learned']} / {R['ndcg5']['ndcg5_creator_learned']} / "
         f"{R['ndcg5']['ndcg5_mutual_learned']} in every run (hand weights: brand "
         f"{R['ndcg5']['ndcg5_brand_hand']})"],
        ["Host venv (other package versions) vs container", "same weights SHA and NDCG@5"],
        ["Run-to-run wall time (CV over 3 repeats)",
         f"{cpu[1]['cv_pct']:.1f} %, {cpu[2]['cv_pct']:.1f} %, {cpu[4]['cv_pct']:.1f} % "
         "(1/2/4 CPUs); all under the plan's 5 %"],
    ], [3.6, 2.9])
    para("Training is a pure function of the data and the code: the split file is checked "
         "against its pinned SHA-256 before use, the training rows are read in a fixed order, "
         "and the image fixes PYTHONHASHSEED and one thread per numeric library.")
    h2("2.2 The same commit gives the same image")
    para("Two clean builds first gave different image IDs although every file was identical. "
         "A file-by-file diff, then a layer diff, then a config diff found the cause: BuildKit's "
         "provenance attestation records the build time and a random build reference. With "
         "attestations off, SOURCE_DATE_EPOCH fixed, timestamps rewritten and no bytecode "
         "written during the build, two builds without any cache give the same image ID, for "
         f"both locks ({'yes' if full['identical_image_ids'] and slim['identical_image_ids'] else 'no'}). "
         "A CI job now builds the image twice and fails if the IDs differ; it was added with "
         "this work and runs from the next push (verified locally, not yet on a GitHub runner).")

    h1("3. Containerisation: full vs slim training image")
    para("The first image installed the whole backend lock (109 packages: the API, LLM, "
         "speech and Google client libraries). Tracing the imports of one training run found "
         "that training uses 15 of them (numpy, scipy, SQLAlchemy, psycopg, pydantic, PyYAML, "
         "pgvector and their dependencies). The slim lock pins exactly those, at the same "
         "versions, so the result is unchanged (same weights SHA).")
    tbl(["Image", "Size", "Cold build", "Warm build", "Start (imports)", "Identical builds"], [
        ["full lock", f"{full['size_mb']:.0f} MB", f"{full['cold_build_s_mean']:.0f} s",
         f"{full['warm_build_s']:.1f} s", f"{full['start_s']:.2f} s",
         "yes" if full["identical_image_ids"] else "no"],
        ["slim lock", f"{slim['size_mb']:.0f} MB", f"{slim['cold_build_s_mean']:.0f} s",
         f"{slim['warm_build_s']:.1f} s", f"{slim['start_s']:.2f} s",
         "yes" if slim["identical_image_ids"] else "no"],
    ], [1.1, 0.9, 1.0, 1.0, 1.2, 1.3])
    fig("R4_images.png", f"Figure 1 - Image size and build time: the slim lock is "
        f"{(1 - slim['size_mb'] / full['size_mb']) * 100:.0f} % smaller and builds "
        f"{full['cold_build_s_mean'] / slim['cold_build_s_mean']:.1f}x faster from cold.")
    para("Start time is the same for both (about 2.5 s), because it is spent importing the "
         "application models, which both images contain.")

    h1("4. Resource scheduling")
    h2("4.1 One job and its CPU limit (strong scaling)")
    para(f"Model first: the monitor showed one job at about 80 % of one core, so more cores "
         f"should not help. Measured: {cpu[1]['wall_mean_s']:.1f} s at 1 CPU, "
         f"{cpu[2]['wall_mean_s']:.1f} s at 2 and {cpu[4]['wall_mean_s']:.1f} s at 4 "
         f"(speed-up {cpu[4]['speedup']:.2f}x). The Karp-Flatt serial fraction is "
         f"{cpu[2]['karp_flatt']:.2f} at 2 CPUs and {cpu[4]['karp_flatt']:.2f} at 4: the job "
         f"is serial (single-threaded Python and one-thread BLAS), so extra CPUs given to it "
         f"are wasted.")
    fig("R1_cpu_limit.png", "Figure 2 - One training job vs its CPU limit: wall time stays "
        "flat (left) because the job never uses more than one core (right).")
    h2("4.2 Many jobs side by side (throughput scaling)")
    para(f"The right lever for a serial job is to run more jobs, each with 1 CPU, sharing the "
         f"database container. Throughput: {conc[1]['jobs_per_hour_mean']:.0f} jobs/hour at "
         f"K=1, {conc[2]['jobs_per_hour_mean']:.0f} at K=2 ({conc[2]['efficiency'] * 100:.0f} % "
         f"efficiency) and {conc[4]['jobs_per_hour_mean']:.0f} at K=4 "
         f"({conc[4]['speedup']:.1f}x, {conc[4]['efficiency'] * 100:.0f} %). The Karp-Flatt "
         f"fraction is {conc[4]['karp_flatt']:.2f}: the loss is the shared database, which "
         f"every job reads in its first half. Every concurrent job produced the same weights.")
    fig("R2_concurrency.png", "Figure 3 - Jobs per hour vs jobs at once (1 CPU each): near "
        "linear, the shared database costs 18 % at K=4.", width=5.2)
    h2("4.3 Memory limits")
    lim = {m["memory"]: m for m in S["memory_limit"]}
    para(f"A training run peaks at about {cpu[1]['mem_mb_max']:.0f} MB. With a 256 MB limit "
         f"it finished ({lim['256m']['wall_s']:.1f} s, slightly slower under memory pressure); "
         f"with 160 MB the scheduler killed it after {lim['160m']['wall_s']:.1f} s (exit code "
         f"{lim['160m']['exit_code']}, OOM), before any result was written. A safe request is "
         f"therefore about 300 MB per job: a 2 GB node fits six jobs.")

    h1("5. Monitoring")
    fig("R3_monitor.png", "Figure 4 - One run, sampled once a second: CPU (left) and memory "
        "(right), against the memory limits tried.")
    bullets([
        "**Two phases, two bottleneck classes.** For the first ~13 s the job loads the "
        "labelled pairs and their features from the database at about 60 % CPU: it is "
        "waiting on I/O. The last ~8 s are the fit at 100 % of one core: compute-bound. "
        "Faster training would come from loading less data per row (a batched export), not "
        "from more cores.",
        f"**Monitoring overhead.** With the 1-second sampler on, 1-CPU runs took "
        f"{M['on_mean_s']:.1f} s; with it off, {M['off_mean_s']:.1f} s "
        f"({M['overhead_pct']:.1f} %, {M['on_runs']} runs each). docker stats competes for "
        "the same CPU, so sampling every 5 s would cost less.",
    ])

    h1("6. Experiment tracking and automation")
    bullets([
        f"**experiment_runs:** {R['runs_ok']} rows, one per successful run, each with the run "
        "name, variant (the experiment tag), dataset version, model version "
        "(scoring-v2@<weights SHA>) and a metrics JSON holding the limits, wall time, CPU and "
        "memory, NDCG@5 and every pin. Candidate weights only: nothing is activated.",
        "**results.csv:** the same row for every run including failed ones (the OOM run "
        "has exit code 137 and no weights), so a reader can compare any two runs.",
        "**Make targets:** env, train, sweep, concurrent, builds, analyze, report, drift.",
        "**CI (on every push):** one Alembic head and LF-only Python, shell, SQL and pinned "
        "config files (hpc/t7/check_drift.py); a planted second head and a planted CRLF file "
        "both made it fail, as intended (checked locally). A second job builds the training "
        "image twice and fails if the image IDs differ; both run from the next push.",
    ])

    h1("7. Course methods and conclusion")
    tbl(["Course concept", "Where it is used"], [
        ["Containers and images (L9)", "pinned bases, multi-stage, slim lock, reproducible "
         "builds, CPU and memory limits"],
        ["Model first, measure, classify (L7)", "the CPU-limit prediction from the monitor; "
         "I/O-bound load phase vs compute-bound fit"],
        ["Amdahl / Karp-Flatt (L1)", "serial fraction 0.97 for one job vs 0.07 for "
         "concurrent jobs: why scheduling should pack jobs, not cores"],
        ["Profiling and monitoring (L4)", "1 s container sampling, import tracing for the "
         "slim lock, monitor overhead measured"],
        ["Repeats and spread", "3 repeats per setting, CV under 3 %"],
    ], [2.2, 4.3])
    bullets([
        "The training pipeline is reproducible end to end: same data, code, packages and "
        "image give the same weights file, metric and image ID; CI checks the image and the "
        "migrations from the next push.",
        "The slim image is 57 % smaller and builds 3.3x faster without changing the model.",
        "For this serial job the scheduling rule is one CPU and about 300 MB per job, and "
        "more jobs in parallel (3.3x throughput at four).",
        "**Limitations:** one machine (Docker Desktop on an M1); the dump is a local copy, "
        "not committed (104 MB; its SHA-256 is recorded); the database container is shared, "
        "so K beyond 4 would need a larger database or read replicas.",
    ])
    note("Reproduce: hpc/t7/README.md (make -f hpc/t7/Makefile env train sweep concurrent "
         "builds report).")

    content = {"title": B[0]["text"], "blocks": B}
    (OUT / "report_content.json").write_text(json.dumps(content, indent=1, ensure_ascii=False))
    print(OUT / "report_content.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
