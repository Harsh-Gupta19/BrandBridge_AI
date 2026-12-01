"""Portable encoder thread-scaling benchmark (BrandBridge AI, Topic 5).

Measures how fast the search encoder (intfloat/multilingual-e5-small at revision fd1525a9) turns
synthetic documents into vectors on this machine's CPU, with 1, 2, ... threads, encoding one
document per call (per_doc) or 16 length-sorted pieces per call (batch16). No database, no real
data: the texts are random common words with the same token-length distribution as the project's
1,924 search documents (search_lengths.json holds only a length histogram).

    python encode_threads.py --quick          # 300 texts, about 1-1.5 h on a 2-core laptop
    python encode_threads.py                  # 1,924 texts, several hours; see RUN_ON_OTHER_LAPTOP.md

Options: --repeats N (default 3), --threads 1,2,4 (default: 1..physical, logical, cpu_count-1),
--modes per_doc,batch16, --model-path DIR (a local snapshot of the pinned revision instead of
downloading), --child-python EXE (run the encoding subprocesses with another interpreter; the
parent then needs only numpy, psutil and matplotlib), --out DIR (default bench_out).

Each (mode, threads) runs in a fresh subprocess with OMP_NUM_THREADS / MKL_NUM_THREADS set and
torch.set_num_threads(n): 1 warm-up call, then --repeats timed passes over all texts. Recorded:
wall (s), texts/s, mean system CPU % during the timed passes, core-seconds (= wall x mean system
CPU % x logical threads: the whole machine's busy time, background included), process CPU (s),
peak RSS (MB, the subprocess tree, sampled every 0.25 s), padding waste (%), and the max abs diff / min cosine of the
vectors vs the threads=1 per_doc run on the same machine (thread count changes the float summation
order, so bits may differ; cosine must stay >= 0.9999).

Outputs (bench_out/, the hostname is hashed, no usernames or paths are written):
<host>_results.csv (the Topic 5 results.csv columns), <host>_summary.json,
<host>_texts_per_s.png, <host>_speedup.png.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import platform
import random
import socket
import statistics
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

MODEL_ID = "intfloat/multilingual-e5-small"
REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
VERSIONS = {"torch": "2.6.0", "sentence_transformers": "3.4.1"}
WINDOW = 400          # the app's piece size (tokens)
BATCH = 16            # batch16 pieces per call (the app's T5_SEARCH_BATCH_SIZE)
PER_DOC_BATCH = 32    # the app's per-document encode call batch size
SEED = 20261201
QUICK_N = 300
COSINE_MIN = 0.9999
C1_HEADER = ["item", "setting", "repeat", "wall_s", "cpu_s", "max_rss_mb", "p50_s", "p95_s",
             "git_sha", "manifest_sha", "lock_hash", "image_digest", "cpu_model", "cores",
             "limits", "flags", "run_id", "ts_utc"]
HERE = Path(__file__).resolve().parent
WORDS = ("time year people way day man thing woman life child world school state family student "
         "group country problem hand part place case week company system program question work "
         "government number night point home water room mother area money story fact month lot "
         "right study book eye job word business issue side kind head house service friend father "
         "power hour game line end member law car city community name president team minute idea "
         "kid body information back parent face others level office door health person art war "
         "history party result change morning reason research girl guy moment air teacher force "
         "education foot boy age policy music market sense nation plan college interest death "
         "experience effect use class control care field development role effort rate heart drug "
         "show leader light voice wife police mind price report decision son view relationship "
         "town road arm difference value building action model season society tax director "
         "position player record paper space ground form event official matter center couple site "
         "project activity star table need court oil situation cost industry figure street image "
         "phone data picture practice piece land product doctor wall patient worker news test movie "
         "north love support technology step baby computer type attention film tree source organ "
         "campaign brand creator video channel audience travel food fitness style beauty review "
         "launch summer winter colour design quality offer partner content post weekly daily").split()


# ---------------------------------------------------------------- shared helpers
def host_hash() -> str:
    return hashlib.sha256(socket.gethostname().encode()).hexdigest()[:10]


def sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_quiet(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception:
        return ""


def cpu_model() -> str:
    system = platform.system()
    if system == "Windows":
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                 r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        except Exception:
            return platform.processor() or "unknown"
    if system == "Darwin":
        return run_quiet(["sysctl", "-n", "machdep.cpu.brand_string"]) or platform.processor()
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or "unknown"


def power_info(psutil) -> dict:
    out: dict = {}
    try:
        battery = psutil.sensors_battery()
        out["plugged_in"] = None if battery is None else bool(battery.power_plugged)
        out["battery"] = battery is not None
    except Exception:
        out["plugged_in"] = None
    system = platform.system()
    if system == "Windows":
        line = run_quiet(["powercfg", "/getactivescheme"])
        out["power_plan"] = line.split("(", 1)[1].rstrip(")").strip() if "(" in line else line
    elif system == "Darwin":
        low = [x for x in run_quiet(["pmset", "-g"]).splitlines() if "lowpowermode" in x]
        out["power_plan"] = ("low power mode on" if low and low[0].split()[-1] == "1"
                             else "low power mode off" if low else "unknown")
    else:
        out["power_plan"] = run_quiet(["cat", "/sys/firmware/acpi/platform_profile"]) or "unknown"
    return out


def thread_list(physical: int, logical: int) -> list[int]:
    return sorted({*range(1, physical + 1), logical, max(1, (os.cpu_count() or logical) - 1)})


# ---------------------------------------------------------------- child: prepare texts
def make_lengths(n: int) -> list[int]:
    """Document token lengths with the histogram's distribution: each bin's count, uniform
    within the bin (fixed seed); --quick takes an evenly spaced 300 of the sorted list."""
    hist = json.loads((HERE / "search_lengths.json").read_text(encoding="utf-8"))
    rng = random.Random(SEED)
    lengths = []
    for b in hist["bins"]:
        lengths += [rng.randint(max(1, b["from"]), b["to"]) for _ in range(b["documents"])]
    lengths.sort()
    if n < len(lengths):
        lengths = [lengths[int(i * len(lengths) / n)] for i in range(n)]
    rng.shuffle(lengths)
    return lengths


def child_prepare(a) -> int:
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(a.model_path or MODEL_ID,
                                        revision=None if a.model_path else REVISION)
    rng = random.Random(SEED + 1)
    docs = []
    for length in make_lengths(a.n):
        words = " ".join(rng.choice(WORDS) for _ in range(length + 8))
        ids = tok.encode(words, add_special_tokens=False, verbose=False)[:length]
        text = tok.decode(ids)
        ids = tok.encode(text, add_special_tokens=False, verbose=False)
        pieces = [f"passage: {tok.decode(ids[i:i + WINDOW])}" for i in range(0, len(ids), WINDOW)] \
            or ["passage: "]
        docs.append(pieces)
    flat = [p for d in docs for p in d]
    lens = [len(x) for x in tok(flat, add_special_tokens=True, truncation=True,
                                max_length=512)["input_ids"]]
    Path(a.texts).write_text(json.dumps({"docs": docs, "piece_tokens": lens}), encoding="utf-8")
    print(json.dumps({"documents": len(docs), "pieces": len(flat), "real_tokens": sum(lens)}))
    return 0


# ---------------------------------------------------------------- child: one (mode, threads) run
def padding(lengths: list[int], groups: list[list[int]]) -> tuple[int, int]:
    real = padded = 0
    for g in groups:
        if g:
            real += sum(lengths[k] for k in g)
            padded += max(lengths[k] for k in g) * len(g)
    return real, padded


def child_run(a) -> int:
    import numpy as np
    import sentence_transformers
    import torch
    import transformers

    got = {"torch": torch.__version__.split("+")[0],
           "sentence_transformers": sentence_transformers.__version__}
    info = {**got, "transformers": transformers.__version__, "numpy": np.__version__,
            "python": platform.python_version(), "model": MODEL_ID, "revision": REVISION}
    if got != VERSIONS:
        print(json.dumps({"error": "version mismatch", "need": VERSIONS, "got": got}))
        return 3
    torch.set_num_threads(a.threads)
    from sentence_transformers import SentenceTransformer

    if a.model_path:
        ref = Path(a.model_path) / "encoder_reference.json"
        if ref.exists() and json.loads(ref.read_text())["encoder_revision"] != REVISION:
            print(json.dumps({"error": "the local snapshot is not revision " + REVISION}))
            return 3
        model = SentenceTransformer(a.model_path, device="cpu", local_files_only=True)
    else:
        model = SentenceTransformer(MODEL_ID, revision=REVISION, device="cpu")
    model.max_seq_length = 512
    data = json.loads(Path(a.texts).read_text(encoding="utf-8"))
    docs, lengths = data["docs"], data["piece_tokens"]
    flat = [p for d in docs for p in d]

    def mean_rows(vecs):
        out = np.empty((len(docs), vecs.shape[1]), dtype=np.float32)
        start = 0
        for i, d in enumerate(docs):
            m = vecs[start:start + len(d)].mean(axis=0)
            out[i] = m / np.linalg.norm(m)
            start += len(d)
        return out

    def per_doc():
        vecs = [model.encode(d, batch_size=PER_DOC_BATCH, normalize_embeddings=True,
                             convert_to_numpy=True, show_progress_bar=False) for d in docs]
        return mean_rows(np.concatenate(vecs))

    order = sorted(range(len(flat)), key=lambda k: (-lengths[k], k))

    def batch16():
        out = np.empty((len(flat), 384), dtype=np.float32)
        for s in range(0, len(order), BATCH):
            idx = order[s:s + BATCH]
            out[idx] = model.encode([flat[k] for k in idx], batch_size=len(idx),
                                    normalize_embeddings=True, convert_to_numpy=True,
                                    show_progress_bar=False)
        return mean_rows(out)

    fn = per_doc if a.mode == "per_doc" else batch16
    if a.mode == "per_doc":
        groups, k = [], 0
        for d in docs:
            ids = list(range(k, k + len(d)))
            groups += [ids[j:j + PER_DOC_BATCH] for j in range(0, len(ids), PER_DOC_BATCH)]
            k += len(d)
    else:
        groups = [order[s:s + BATCH] for s in range(0, len(order), BATCH)]
    real, padded = padding(lengths, groups)
    model.encode(flat[:BATCH], batch_size=BATCH, show_progress_bar=False)  # warm-up
    reps = []
    for _ in range(a.repeats):
        c0, t0, e0 = time.process_time(), time.perf_counter(), time.time()
        vecs = fn()
        reps.append({"wall_s": time.perf_counter() - t0, "cpu_s": time.process_time() - c0,
                     "start": e0, "end": time.time()})
    np.save(a.vectors, vecs)
    print(json.dumps({"info": info, "repeats": reps, "documents": len(docs), "pieces": len(flat),
                      "real_tokens": real, "padded_tokens": padded,
                      "torch_threads": torch.get_num_threads()}))
    return 0


# ---------------------------------------------------------------- parent
class Sampler(threading.Thread):
    """System CPU % every 0.25 s, and the child's RSS (peak)."""

    def __init__(self, psutil, pid: int | None = None):
        super().__init__(daemon=True)
        self.psutil, self.pid, self.samples, self.peak_rss = psutil, pid, [], 0
        self.stop = threading.Event()

    def run(self):
        proc = None
        if self.pid:
            try:
                proc = self.psutil.Process(self.pid)
            except Exception:
                proc = None
        self.psutil.cpu_percent(None)
        while not self.stop.wait(0.25):
            self.samples.append((time.time(), self.psutil.cpu_percent(None)))
            if proc is not None:  # the whole tree: a Windows venv python.exe is a launcher
                total = 0
                try:
                    for q in [proc, *proc.children(recursive=True)]:
                        try:
                            total += q.memory_info().rss
                        except Exception:
                            pass
                except Exception:
                    pass
                self.peak_rss = max(self.peak_rss, total)

    def mean_between(self, start: float, end: float) -> float:
        vals = [c for t, c in self.samples if start <= t <= end + 0.25]
        return statistics.fmean(vals) if vals else float("nan")


def background_cpu(psutil, seconds: float = 10.0) -> dict:
    procs = {}
    for p in psutil.process_iter(["name"]):
        try:
            p.cpu_percent(None)
            procs[p.pid] = p
        except Exception:
            pass
    total = psutil.cpu_percent(interval=seconds)
    top = []
    for p in procs.values():
        try:
            top.append((p.cpu_percent(None) / (psutil.cpu_count() or 1), p.info["name"] or "?"))
        except Exception:
            pass
    top.sort(reverse=True)
    return {"mean_pct": round(total, 1), "seconds": seconds,
            "top": [{"name": n, "pct": round(c, 1)} for c, n in top[:5] if n != "System Idle Process"]}


def child_cmd(a, *extra: str) -> list[str]:
    cmd = [a.child_python or sys.executable, str(Path(__file__).resolve()), *extra]
    if a.model_path:
        cmd += ["--model-path", a.model_path]
    return cmd


def parent(a) -> int:
    import numpy as np
    import psutil

    out = Path(a.out)
    tmp = out / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    hh = host_hash()
    physical = psutil.cpu_count(logical=False) or 1
    logical = psutil.cpu_count(logical=True) or physical
    threads = [int(x) for x in a.threads.split(",")] if a.threads else thread_list(physical, logical)
    modes = a.modes.split(",")
    n = a.size or (QUICK_N if a.quick else 1924)
    hw = {"cpu_model": cpu_model(), "physical_cores": physical, "logical_threads": logical,
          "hyper_threading_or_smt": logical > physical,
          "ram_gib": round(psutil.virtual_memory().total / 2**30, 1),
          "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
          **power_info(psutil), "host": hh}
    print(f"encoder thread benchmark | host {hh} | {hw['cpu_model']} | {physical} physical / "
          f"{logical} logical | {hw['ram_gib']} GiB | {hw['os']}")
    print(f"power: plan {hw.get('power_plan')}, plugged in {hw.get('plugged_in')}")
    print("measuring background CPU for 10 s (close other programs) ...")
    bg = background_cpu(psutil)
    print(f"background CPU {bg['mean_pct']} %; top: " +
          ", ".join(f"{t['name']} {t['pct']} %" for t in bg["top"]))
    warnings = []
    if bg["mean_pct"] > 5:
        warnings.append(f"background CPU {bg['mean_pct']} % > 5 %: timings may be slowed")
        print("WARNING " + warnings[-1])
    if hw.get("plugged_in") is False:
        warnings.append("on battery: plug in for comparable timings")
        print("WARNING " + warnings[-1])

    texts = tmp / f"texts_{n}.json"
    print(f"preparing {n} synthetic texts (seed {SEED}) ...")
    r = subprocess.run(child_cmd(a, "--prepare", "--n", str(n), "--texts", str(texts)),
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-2000:], r.stderr[-2000:])
        return 2
    prep = json.loads(r.stdout.strip().splitlines()[-1])
    print(f"  {prep['documents']} texts, {prep['pieces']} pieces, {prep['real_tokens']:,} tokens")

    configs = [("per_doc", 1)] + [(m, t) for m in modes for t in threads if (m, t) != ("per_doc", 1)]
    print(f"matrix: modes {modes} x threads {threads} = {len(configs)} runs x "
          f"({a.repeats} repeats + 1 warm-up), each in a fresh subprocess")
    results, ref, t_all = [], None, time.perf_counter()
    for i, (mode, t) in enumerate(configs, 1):
        vec_path = tmp / f"vec_{mode}_t{t}.npy"
        env = {**os.environ, "OMP_NUM_THREADS": str(t), "MKL_NUM_THREADS": str(t),
               "OPENBLAS_NUM_THREADS": str(t), "VECLIB_MAXIMUM_THREADS": str(t),
               "TOKENIZERS_PARALLELISM": "false", "PYTHONIOENCODING": "utf-8"}
        cmd = child_cmd(a, "--child", "--mode", mode, "--threads", str(t), "--repeats",
                        str(a.repeats), "--texts", str(texts), "--vectors", str(vec_path))
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env=env)
        sampler = Sampler(psutil, proc.pid)
        sampler.start()
        stdout, stderr = proc.communicate()
        sampler.stop.set()
        sampler.join()
        lines = stdout.strip().splitlines()
        try:
            res = json.loads(lines[-1])
        except Exception:
            print(f"run {mode} t{t} failed (exit {proc.returncode}):\n{stderr[-3000:]}")
            return 2
        if "error" in res:
            print("STOPPED:", json.dumps(res))
            return 3
        vecs = np.load(vec_path)
        if ref is None:
            ref = vecs
        diff = float(np.max(np.abs(vecs - ref)))
        cos = float(np.min(np.sum(vecs * ref, axis=1)))
        walls = [x["wall_s"] for x in res["repeats"]]
        cpus = [sampler.mean_between(x["start"], x["end"]) for x in res["repeats"]]
        p50 = statistics.median(walls)
        row = {"mode": mode, "threads": t, "walls_s": walls, "p50_s": p50,
               "texts_per_s": res["documents"] / p50,
               "cpu_mean_pct": statistics.fmean(cpus),
               "core_s": [w * c / 100 * logical for w, c in zip(walls, cpus, strict=True)],
               "process_cpu_s": [x["cpu_s"] for x in res["repeats"]],
               "peak_rss_mb": round(sampler.peak_rss / 2**20, 1),
               "padding_waste_pct": 100 * (1 - res["real_tokens"] / res["padded_tokens"]),
               "max_abs_diff": diff, "min_cosine": cos, "torch_threads": res["torch_threads"],
               "documents": res["documents"], "pieces": res["pieces"]}
        results.append(row)
        info = res["info"]
        done = time.perf_counter() - t_all
        print(f"[{i}/{len(configs)}] {mode:8s} t{t}: p50 {p50:7.1f} s, {row['texts_per_s']:6.2f} texts/s, "
              f"CPU {row['cpu_mean_pct']:5.1f} %, RSS {row['peak_rss_mb']:.0f} MB, padding "
              f"{row['padding_waste_pct']:.1f} %, cos {cos:.7f} | elapsed {done / 60:.0f} min, "
              f"~{done / i * (len(configs) - i) / 60:.0f} min left (rough)")
        if cos < COSINE_MIN:
            warnings.append(f"{mode} t{t}: min cosine {cos:.6f} < {COSINE_MIN}")
            print("WARNING " + warnings[-1])
    print(f"versions: torch {info['torch']}, sentence-transformers {info['sentence_transformers']}, "
          f"transformers {info['transformers']}, numpy {info['numpy']}, python {info['python']}; "
          f"model {MODEL_ID} @ {REVISION[:8]}")
    write_outputs(a, out, hh, hw, bg, info, prep, results, warnings, logical, physical, n,
                  time.perf_counter() - t_all)
    return 0


def write_outputs(a, out, hh, hw, bg, info, prep, results, warnings, logical, physical, n, total_s):
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"encode-threads-{hh}-{ts}"
    lengths_sha = sha_file(HERE / "search_lengths.json")[:16]
    script_sha = sha_file(Path(__file__).resolve())[:12]
    lock = hashlib.sha256(json.dumps({k: info[k] for k in ("torch", "sentence_transformers",
                                                             "transformers", "numpy")},
                                     sort_keys=True).encode()).hexdigest()[:16]
    limits = (f"host {physical}c/{logical}t {hw['ram_gib']}GiB; {hw['os']}; power {hw.get('power_plan')}, "
              f"plugged_in {hw.get('plugged_in')}; background CPU {bg['mean_pct']}%")
    base = {(r["mode"]): r for r in results if r["threads"] == 1}
    with open(out / f"{hh}_results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(C1_HEADER)
        for r in results:
            ref = base.get(r["mode"])
            speedup = ref["p50_s"] / r["p50_s"] if ref else float("nan")
            for k, wall in enumerate(r["walls_s"], 1):
                flags = (f"{'quick' if a.quick else 'full'} {n} texts; mode {r['mode']}; threads {r['threads']}; "
                         f"texts_per_s {r['documents'] / wall:.3f}; speedup_vs_t1 {speedup:.3f}; "
                         f"cpu_mean_pct {r['cpu_mean_pct']:.1f}; core_s {r['core_s'][k - 1]:.1f} "
                         f"(wall x mean system CPU % x {logical} logical threads); "
                         f"padding_waste_pct {r['padding_waste_pct']:.2f}; max_abs_diff {r['max_abs_diff']:.3g}; "
                         f"min_cosine {r['min_cosine']:.8f} (vs per_doc t1, same machine); "
                         f"model {MODEL_ID}@{REVISION[:8]}; torch {info['torch']}; st {info['sentence_transformers']}")
                w.writerow(["encode_threads", f"{r['mode']}_t{r['threads']}", k, f"{wall:.6f}",
                            f"{r['process_cpu_s'][k - 1]:.3f}", r["peak_rss_mb"], f"{r['p50_s']:.6f}",
                            "", f"bench:{script_sha}", f"lengths:{lengths_sha}", f"versions:{lock}", "",
                            hw["cpu_model"], physical, limits, flags, run_id, ts])
    summary = {"run_id": run_id, "host": hh, "hardware": hw, "background_cpu": bg,
               "versions": info, "texts": prep, "quick": a.quick, "repeats": a.repeats,
               "core_seconds_rule": f"wall x mean system CPU % x {logical} logical threads",
               "reference": "per_doc with 1 thread on this machine", "results": results,
               "warnings": warnings, "total_minutes": round(total_s / 60, 1),
               "bench_sha": script_sha, "lengths_sha": lengths_sha}
    (out / f"{hh}_summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    plots(out, hh, hw, results, physical, logical, a.quick, n)
    print(f"wrote {out}/{hh}_results.csv, {hh}_summary.json, {hh}_texts_per_s.png, {hh}_speedup.png "
          f"({total_s / 60:.0f} min in all)")


def plots(out, hh, hw, results, physical, logical, quick, n):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colors = {"per_doc": "#2a6fdb", "batch16": "#e8710a"}
    ink, muted = "#222222", "#6b6b6b"
    foot = (f"{hw['cpu_model']}, {physical} physical / {logical} logical, {hw['ram_gib']} GiB, {hw['os']}; "
            f"{'quick, ' if quick else ''}{n} texts, p50 of repeats; host {hh}")

    def style(ax, title, ylabel):
        ax.set_title(title, loc="left", fontsize=10, color=ink)
        ax.set_xlabel("torch threads", fontsize=8.5, color=ink)
        ax.set_ylabel(ylabel, fontsize=8.5, color=ink)
        ax.grid(axis="y", color="#e6e6e6", linewidth=0.8)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        ax.tick_params(labelsize=8, colors=ink)
        ax.axvline(physical, color=muted, linestyle=":", linewidth=1)
        ax.text(physical, ax.get_ylim()[1], f" physical cores = {physical}", fontsize=7.5,
                color=muted, va="top")
        ax.legend(frameon=False, fontsize=8, loc="lower right")

    by = {}
    for r in results:
        by.setdefault(r["mode"], []).append(r)
    for kind in ("texts_per_s", "speedup"):
        fig, ax = plt.subplots(figsize=(7, 3.8), dpi=150)
        top = 1.0
        for mode, rows in by.items():
            rows = sorted(rows, key=lambda r: r["threads"])
            xs = [r["threads"] for r in rows]
            t1 = next((r["p50_s"] for r in rows if r["threads"] == 1), None)
            ys = ([r["texts_per_s"] for r in rows] if kind == "texts_per_s"
                  else [t1 / r["p50_s"] if t1 else float("nan") for r in rows])
            top = max(top, *[y for y in ys if not math.isnan(y)])
            ax.plot(xs, ys, marker="o", markersize=5, linewidth=2, color=colors.get(mode),
                    label=mode)
            ax.annotate(f"{ys[-1]:.2f}{'' if kind == 'texts_per_s' else '×'}", (xs[-1], ys[-1]),
                        textcoords="offset points", xytext=(6, 0), fontsize=7.5, color=ink,
                        va="center")
        if kind == "speedup":
            xs = sorted({r["threads"] for r in results})
            ax.plot(xs, xs, color=muted, linestyle="--", linewidth=1, label="ideal (= threads)")
            ax.set_ylim(0, max(xs) + 0.5)
        else:
            ax.set_ylim(0, top * 1.2)
        ax.set_xticks(sorted({r["threads"] for r in results}))
        style(ax, "Encoder throughput vs threads" if kind == "texts_per_s"
              else "Speed-up vs 1 thread (same mode)",
              "texts per second" if kind == "texts_per_s" else "speed-up (×)")
        fig.text(0.01, 0.01, foot, fontsize=6.5, color=muted)
        fig.tight_layout(rect=(0, 0.05, 1, 1))
        fig.savefig(out / f"{hh}_{kind}.png")
        plt.close(fig)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--quick", action="store_true", help=f"{QUICK_N} texts instead of 1,924")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--threads", default="", help="comma list (default 1..physical, logical, cpu_count-1)")
    p.add_argument("--modes", default="per_doc,batch16")
    p.add_argument("--model-path", default="", help="local snapshot of the pinned revision")
    p.add_argument("--child-python", default="", help="interpreter for the encoding subprocesses")
    p.add_argument("--out", default="bench_out")
    # internal (subprocesses)
    p.add_argument("--prepare", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--n", type=int, default=0, help=argparse.SUPPRESS)
    p.add_argument("--texts", default="", help=argparse.SUPPRESS)
    p.add_argument("--vectors", default="", help=argparse.SUPPRESS)
    p.add_argument("--mode", default="per_doc", help=argparse.SUPPRESS)
    p.add_argument("--size", type=int, default=0, help=argparse.SUPPRESS)  # functional test only
    a = p.parse_args()
    if a.prepare:
        return child_prepare(a)
    if a.child:
        a.threads = int(a.threads)
        return child_run(a)
    return parent(a)


if __name__ == "__main__":
    raise SystemExit(main())
