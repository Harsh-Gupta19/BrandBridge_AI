"""HPC Topic 2 P8: the Kaggle notebook's helpers, tested on the laptop (the mock LLM stands in for
the vLLM server), and the generated notebook itself."""

from __future__ import annotations

import ast
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

NOTEBOOKS = Path(__file__).resolve().parents[1] / "notebooks"
sys.path.insert(0, str(NOTEBOOKS))
import build_vllm_t4  # noqa: E402
import kaggle_helpers as kh  # noqa: E402

T2 = NOTEBOOKS.parent
PYTHON = sys.executable


def test_vllm_cmd_flags():
    base = kh.vllm_cmd("Qwen/Qwen2.5-3B-Instruct")
    assert base[:3] == ["python", "-m", "vllm.entrypoints.openai.api_server"]
    assert kh.vllm_cmd("m", python="/tmp/vllm-env/bin/python")[0] == "/tmp/vllm-env/bin/python"
    assert base[base.index("--dtype") + 1] == "half"  # T4: no bfloat16
    assert base[base.index("--host") + 1] == "127.0.0.1"
    assert "--enable-prefix-caching" not in base
    assert "--enable-prefix-caching" in kh.vllm_cmd("m", prefix_caching=True)
    awq = kh.vllm_cmd("m", quantization="awq")
    assert awq[awq.index("--quantization") + 1] == "awq"
    tp2 = kh.vllm_cmd("m", tensor_parallel=2)
    assert tp2[tp2.index("--tensor-parallel-size") + 1] == "2"
    assert "--disable-custom-all-reduce" in tp2  # no NVLink between Kaggle's T4s
    assert "--guided-decoding-backend" not in base
    guided = kh.vllm_cmd("m", guided_backend="guidance")
    assert guided[guided.index("--guided-decoding-backend") + 1] == "guidance"


def test_kv_cache_facts_from_the_log():
    log = ("INFO worker.py:2 Memory profiling takes 3.1 seconds\n"
           "INFO executor_base.py:113 # cuda blocks: 7281, # CPU blocks: 9362\n"
           "INFO executor_base.py:118 Maximum concurrency for 4096 tokens per request: 28.44x\n")
    assert kh.kv_cache_facts(log) == {"gpu_blocks": 7281, "max_concurrency_estimate": 28.44}
    assert kh.kv_cache_facts("INFO # GPU blocks: 512, # CPU blocks: 9")["gpu_blocks"] == 512
    assert kh.kv_cache_facts("nothing here") == {"gpu_blocks": None,
                                                 "max_concurrency_estimate": None}


METRICS = """# HELP vllm:time_to_first_token_seconds Histogram of time to first token in seconds.
vllm:time_to_first_token_seconds_bucket{le="0.1",model_name="local"} 3.0
vllm:time_to_first_token_seconds_sum{model_name="local"} 6.0
vllm:time_to_first_token_seconds_count{model_name="local"} 12.0
vllm:num_preemptions_total{model_name="local"} 4.0
vllm:gpu_cache_usage_perc{model_name="local"} 0.42
"""


def test_parse_metrics_and_histogram_mean():
    lines = [x for x in METRICS.splitlines() if x.startswith("vllm:")]
    metrics = kh.parse_metrics(lines)
    assert kh.histogram_mean(metrics, "vllm:time_to_first_token_seconds") == 0.5
    assert kh.metric_value(metrics, "vllm:num_preemptions_total") == 4.0
    assert kh.histogram_mean(metrics, "vllm:missing") is None


def test_metrics_scraper_writes_tagged_jsonl(tmp_path):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(METRICS.encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        scraper = kh.MetricsScraper(f"http://127.0.0.1:{server.server_port}/metrics",
                                    tmp_path / "m.jsonl")
        scraper.phase = "A2"
        assert scraper.scrape_once() == 5  # the vllm: lines, not the # HELP line
        record = json.loads((tmp_path / "m.jsonl").read_text())
        assert record["phase"] == "A2" and len(record["lines"]) == 5
    finally:
        server.shutdown()


@pytest.mark.parametrize("text, parses, valid", [
    ('{"status": "ANSWERED", "answer": "x", "language": "en"}', True, True),
    ('```json\n{"status": "ANSWERED", "answer": "x", "language": "en"}\n```', True, True),
    ('{"status": "ANSWERED"}', True, False),
    ("Sure! Here is the answer: ...", False, False),
    ("[1, 2]", True, False),
])
def test_json_check(text, parses, valid):
    schema = {"required": ["status", "answer", "language"]}
    assert kh.json_check(text, schema) == {"parses": parses, "valid": valid}


def test_free_json_body_moves_the_schema_into_the_prompt():
    row = json.loads((T2 / "prompts" / "rag_prompts.jsonl").read_text().splitlines()[0])
    free = kh.free_json_body(row)
    assert "response_format" not in free and "item" not in free
    assert "Reply with only a JSON object" in free["messages"][0]["content"]
    assert row["messages"][0]["content"] not in ("", free["messages"][0]["content"])  # copy


def test_server_lifecycle_with_the_mock_as_a_stand_in(tmp_path):
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cmd = [PYTHON, str(T2 / "mock_llm" / "server.py"), "--port", str(port)]
    log = tmp_path / "server.log"
    with kh.Server(cmd, log, f"http://127.0.0.1:{port}/health",
                   env={"MOCK_LLM_TTFT_MS": "0", "MOCK_LLM_TOKEN_MS": "0"}) as server:
        assert server.ready_s is not None and server.process.poll() is None
        row = json.loads((T2 / "prompts" / "rag_prompts.jsonl").read_text().splitlines()[0])
        body = {k: v for k, v in row.items() if k != "item"} | {"model": "local"}
        reply = kh.chat(f"http://127.0.0.1:{port}/v1", body)
        schema = row["response_format"]["json_schema"]["schema"]
        assert reply["ok"] and kh.json_check(reply["text"], schema)["valid"]
    assert server.process.poll() is not None  # stopped


def test_a_server_that_dies_raises_with_its_log(tmp_path):
    server = kh.Server([PYTHON, "-c", "print('boom: no GPU'); raise SystemExit(1)"],
                       tmp_path / "bad.log", "http://127.0.0.1:9/health")
    with pytest.raises(RuntimeError, match="boom: no GPU"):
        server.start(timeout=20)


def test_notebook_is_built_from_the_current_files():
    """The notebook embeds bench.py, the helpers and the prompts: rebuild it after changing them
    (``python hpc/t2/notebooks/build_vllm_t4.py``)."""
    notebook = json.loads((NOTEBOOKS / "vllm_t4.ipynb").read_text())
    sources = ["".join(c["source"]) for c in notebook["cells"] if c["cell_type"] == "code"]
    embedded = {s.split("\n", 1)[0].split()[1]: s.split("\n", 1)[1] for s in sources
                if s.startswith("%%writefile")}
    assert embedded["bench.py"].strip() == (T2 / "bench.py").read_text().strip()
    assert embedded["kaggle_helpers.py"].strip() == (NOTEBOOKS / "kaggle_helpers.py"
                                                     ).read_text().strip()
    for source in sources:
        body = source.split("\n", 1)[1] if source.startswith("%%writefile") else source
        ast.parse("\n".join(x for x in body.splitlines() if not x.lstrip().startswith("!")))
    install = next(s for s in sources if "uv venv" in s)
    assert "--python 3.12" in install and '"vllm=={VLLM_VERSION}"' in install
    assert '"{TRANSFORMERS_PIN}"' in install  # 29 Nov run: transformers 5.x broke vLLM 0.9.2
    assert "vllm.entrypoints.openai.api_server" in install and "check=True" in install
    assert any("python=VLLM_PY" in s for s in sources)  # the server uses the 3.12 environment
    assert notebook["metadata"]["kaggle"]["accelerator"] == "nvidiaTeslaT4"


def test_builder_is_deterministic(tmp_path, monkeypatch):
    monkeypatch.setattr(build_vllm_t4, "OUT", tmp_path / "nb.ipynb")
    first = build_vllm_t4.build().read_text()
    second = build_vllm_t4.build().read_text()
    assert first == second == (NOTEBOOKS / "vllm_t4.ipynb").read_text()


def test_prompt_cell_runs_and_writes_the_files(tmp_path, monkeypatch):
    """Executes the notebook's prompt cell for real. A JSON literal pasted as Python would parse
    (``false`` is a valid *name*) but crash on Kaggle with NameError; this test catches that."""
    notebook = json.loads((NOTEBOOKS / "vllm_t4.ipynb").read_text())
    cell = next("".join(c["source"]) for c in notebook["cells"]
                if "PROMPT_FILES = json.loads" in "".join(c["source"]))
    monkeypatch.chdir(tmp_path)
    exec(cell, {"json": json, "Path": Path})  # noqa: S102 - our own generated cell
    for name in ("rag_prompts.jsonl", "chain_prompts.jsonl"):
        written = (tmp_path / "prompts" / name).read_text()
        assert written == (T2 / "prompts" / name).read_text()


# ---- the notebook as Kaggle runs it ---------------------------------------------------------


def _code_cells() -> list[str]:
    notebook = json.loads((NOTEBOOKS / "vllm_t4.ipynb").read_text())
    return ["".join(c["source"]) for c in notebook["cells"] if c["cell_type"] == "code"]


def _module_level_names(source: str) -> tuple[set[str], set[str]]:
    """(functions/classes defined, names bound by import) at the cell's top level, including
    inside if / for / try blocks (still the notebook's global scope), not inside functions."""
    tree = ast.parse("\n".join(x for x in source.splitlines() if not x.lstrip().startswith("!")))
    defined: set[str] = set()
    imported: set[str] = set()

    def walk(statements):
        for node in statements:
            if isinstance(node, ast.FunctionDef | ast.ClassDef):
                defined.add(node.name)
                continue
            if isinstance(node, ast.Import | ast.ImportFrom):
                imported.update((a.asname or a.name).split(".")[0] for a in node.names)
            for field in ("body", "orelse", "finalbody", "handlers"):
                child = getattr(node, field, None)
                if isinstance(child, list):
                    walk(child)

    walk(tree.body)
    return defined, imported


def test_no_cell_import_replaces_a_function_of_another_cell():
    """Kaggle run of 29 Nov: the A1 cell's ``import bench`` replaced the notebook's ``bench()``
    helper, so every experiment failed with "'module' object is not callable"."""
    defined: set[str] = set()
    imported: set[str] = set()
    for source in _code_cells():
        if source.startswith("%%writefile"):
            continue  # a separate module
        d, i = _module_level_names(source)
        defined |= d
        imported |= i
    assert not defined & imported


def test_experiment_cells_run_end_to_end_on_the_mock(tmp_path, monkeypatch):
    """Runs the notebook's settings, prompt, runner, A2, A7, A4, A5, A3 and summary cells in
    order, as Kaggle does, with the mock LLM standing in for vLLM (a fake ``VLLM_PY`` starts it)
    and a fake ``nvidia-smi``. Not run: install / GPU check / versions (need a GPU) and A1
    (downloads a model); the static test above covers A1's names."""
    cells = _code_cells()

    def cell(marker: str) -> str:
        return next(s for s in cells if marker in s and not s.startswith("%%writefile"))

    import shutil
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_smi = bin_dir / "nvidia-smi"
    fake_smi.write_text("#!/bin/sh\nexec sleep 600\n")
    fake_vllm = bin_dir / "fake-vllm-python"
    fake_vllm.write_text(
        "#!/bin/sh\n"
        'while [ $# -gt 0 ]; do [ "$1" = "--port" ] && PORT=$2; shift; done\n'
        f'exec "{PYTHON}" "{T2 / "mock_llm" / "server.py"}" --port "$PORT"\n')
    for f in (fake_smi, fake_vllm):
        f.chmod(0o755)
    work = tmp_path / "work"
    work.mkdir()
    shutil.copy(T2 / "bench.py", work / "bench.py")
    shutil.copy(NOTEBOOKS / "kaggle_helpers.py", work / "kaggle_helpers.py")
    monkeypatch.chdir(work)
    monkeypatch.syspath_prepend(str(work))
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("MOCK_LLM_TTFT_MS", "0")
    monkeypatch.setenv("MOCK_LLM_TOKEN_MS", "0")
    monkeypatch.delitem(sys.modules, "bench", raising=False)

    g: dict = {"display": print}
    exec(cell("RUN_DATE ="), g)  # noqa: S102 - our own generated cells
    g.update(CONCURRENCY="1,4", N_PER_LEVEL=4, PORT=port,
             BASE_URL=f"http://127.0.0.1:{port}/v1", VLLM_PY=str(fake_vllm))
    g["RUN"].update({k: True for k in g["RUN"]}, A1_hf_baseline=False, TP2_two_gpus=False)
    for marker in ("PROMPT_FILES = json.loads", "def run_bench", "def a2_runs",
                   "def guided_vs_free", "def a4_runs", 'RUN["A5_kv_memory"]', 'RUN["A3_models"]',
                   "make_archive"):
        exec(cell(marker), g)  # noqa: S102

    run_dir = g["RUN_DIR"]
    records = [json.loads(x) for x in (run_dir / "experiments.jsonl").read_text().splitlines()]
    assert [r["name"] for r in records] == ["A2_3b_fp16", "A7_3b_fp16_guided", "A4_3b_fp16_prefix",
                                            "A5_3b_mem60", "A5_3b_mem75", "A3_1p5b_fp16",
                                            "A3_7b_awq"]
    assert all(r["ok"] for r in records), [r.get("error") for r in records]
    # run of 30 Nov: the default backend sent maxLength / format schemas to outlines (~90 s each)
    for r in records:
        assert r["cmd"][r["cmd"].index("--guided-decoding-backend") + 1] == "guidance"
    assert ("--enable-prefix-caching" in records[2]["cmd"]) and not any(
        "--enable-prefix-caching" in r["cmd"] for r in records[:2])
    import csv

    rows = list(csv.DictReader((run_dir / "results.csv").open()))
    assert {r["item"] for r in rows} == {"A2", "A4", "A5", "A3"}
    assert {r["setting"] for r in rows if r["item"] == "A2"} == {"3b-fp16", "3b-fp16-chain-guidance"}
    assert all(r["errors"] == "0" for r in rows)
    assert json.loads((run_dir / "a7_summary.json").read_text())["guided"]["n"] > 0
    assert Path(f"{run_dir}.zip").is_file()


def test_default_switches_rerun_only_what_failed_on_30_nov(tmp_path, monkeypatch):
    """Run 3 measured A1, A2 (RAG), A5 and A3; the default run repeats only the chain sweep and
    A7, and keeps A4 off (prefix caching crashes vLLM 0.9.2 on the T4)."""
    monkeypatch.chdir(tmp_path)  # the cell makes its run folder in the working directory
    g: dict = {}
    exec(next(s for s in _code_cells() if "RUN_DATE =" in s), g)  # noqa: S102
    assert {k for k, on in g["RUN"].items() if on} == {"A2_chain", "A7_guided_json"}
    assert g["GUIDED_BACKEND"] == "guidance" and 0 < g["STOP_ERROR_RATE"] < 1
