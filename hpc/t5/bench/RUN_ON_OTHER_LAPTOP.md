# Encoder thread benchmark: running it on your laptop

Thank you for running this! It measures how fast our search model turns text into vectors on
your CPU with 1, 2, 3 … threads. It needs no database, no project data and no account.
- **The texts** are random common words, shaped to match the lengths of our search documents.
  `search_lengths.json` holds only a length histogram.
- **The model** is `intfloat/multilingual-e5-small` at a fixed revision. It is downloaded once
  from Hugging Face (about 470 MB).

**It works on:**
- **Windows 10/11**, Intel or AMD;
- **macOS on Apple Silicon** (M1–M4).

Intel Macs can't install torch 2.6.0, so the script stops at its version check there.

## 1. Setup (one time, about 10 minutes)

You need **Python 3.12** (python.org installer, or `brew install python@3.12` on Mac) and an
internet connection for the first run. Put the three files from the zip in one folder and open a
terminal there.

**Windows (PowerShell):**

```powershell
py -3.12 -m venv bench-venv
bench-venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install torch==2.6.0 --index-url https://download.pytorch.org/whl/cpu
pip install sentence-transformers==3.4.1 transformers==4.48.3 numpy==2.2.6 psutil matplotlib
```

**macOS (Terminal):**

```bash
python3.12 -m venv bench-venv
source bench-venv/bin/activate
python -m pip install --upgrade pip
pip install torch==2.6.0
pip install sentence-transformers==3.4.1 transformers==4.48.3 numpy==2.2.6 psutil matplotlib
```

On Windows the CPU index URL matters: without it, pip may fetch a much larger CUDA build. On
macOS the normal PyPI wheel is already the CPU build.

**Check:**

```
python -c "import torch, sentence_transformers; print(torch.__version__, sentence_transformers.__version__)"
```

It must print `2.6.0` (or `2.6.0+cpu`) and `3.4.1`. The benchmark refuses other versions, because
other versions would not be comparable.

## 2. Before each run: idle checklist

- **Power:** plugged in.
  - Windows: Settings → Power → Power mode **Best performance**.
  - Mac: System Settings → Battery → Low Power Mode **off**.
- **Programs:** close everything else (browser, IDE, Teams, Slack, games). Pause OneDrive or
  Dropbox sync and Windows Update.
- **Sleep:** stop the laptop sleeping during the run.
  - Windows: Settings → Power → Screen and sleep → **Never** while plugged in.
  - Mac: start the command with `caffeinate -i` (shown below).
- **Background CPU:** the script measures it for 10 s at the start and warns above 5 %. If it
  warns, close more programs and start again.
- **During the run:** don't use the laptop. Lid open is safest.

## 3. Commands

Run the quick version first. It checks that everything works and gives a first result. Then run
the full version, ideally overnight.

**Windows:**

```powershell
python encode_threads.py --quick --out bench_out_quick
python encode_threads.py --out bench_out
```

**macOS:**

```bash
caffeinate -i python encode_threads.py --quick --out bench_out_quick
caffeinate -i python encode_threads.py --out bench_out
```

**What happens:**
- **Checks:** the script prints your CPU, cores, RAM, OS, power settings and background CPU.
- **Texts:** it prepares the synthetic texts. The first run also downloads the model.
- **Runs:** it runs every combination of
  - **mode**: `per_doc`, one document per model call, or `batch16`, 16 length-sorted pieces per
    call;
  - **threads**: 1 up to your physical cores, plus your logical thread count and that count
    minus 1.

  Each combination runs in a fresh process with 1 warm-up and 3 timed repeats. A line is printed
  per combination, with a rough "minutes left".

**Expected duration:**

| Laptop | `--quick` (300 texts) | full (1,924 texts) |
|---|---|---|
| ours: Intel i5-6300U, 2 cores / 4 threads | about 1.5 h | about 9–10 h |
| a recent 6–8-core laptop or Apple M-series | about 20–40 min | about 2–4 h |

The duration grows with the number of thread settings, so more cores means more runs, but each
run is faster. If the full run is too long, `--repeats 1` cuts it to about a third. Please say
so when you send the files.

**If something fails:** send the last 30 lines of the terminal output.

## 4. Files to send back

Send these 8 files: 4 from the quick run and 4 from the full run.

```
bench_out_quick/<code>_results.csv     bench_out/<code>_results.csv
bench_out_quick/<code>_summary.json    bench_out/<code>_summary.json
bench_out_quick/<code>_texts_per_s.png bench_out/<code>_texts_per_s.png
bench_out_quick/<code>_speedup.png     bench_out/<code>_speedup.png
```

`<code>` is a 10-character hash of your computer's name.

**Don't send the `tmp` folders.** They hold the synthetic texts and vectors and are large.

**What the files contain:**
- the hash of the computer name, never the name itself;
- the CPU model, core counts, RAM, OS version and power settings;
- the names of the top 5 background processes at the start, for example `chrome.exe`, so we can
  judge background load;
- timings, CPU %, memory, and how close the vectors are.

They contain no usernames, folder paths or files of yours.
