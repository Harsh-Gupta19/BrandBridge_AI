"""The scheduled worker job: scripts/worker_job.sh (run under bash with a stand-in python, no
database and no model) and scripts/check_source_pins (the image's build-time source check)."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts import check_source_pins

BACKEND = Path(__file__).resolve().parents[2]
JOB = BACKEND / "scripts" / "worker_job.sh"
BASH = shutil.which("bash")

# Stands in for python: "queue-count" prints $FAKE_PENDING (or fails with FAKE_FAIL=1);
# "fetch_models" lays out the release under $MODEL_CACHE_DIR and prints its JSON line (or fails
# like a hash mismatch with FAKE_FETCH=fail); anything else (the worker) prints its argv and the
# OUTPUT0x_* paths it was given as one JSON line. Every call is recorded in $FAKE_CALLS.
FAKE_PYTHON = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_CALLS"
echo "${DB_APPLICATION_NAME:-}" > "$FAKE_CALLS.app"
if [[ -n "${FAKE_CONN_FAILS:-}" && " $* " == *" queue-count "* ]]; then
  n=$(cat "$FAKE_CALLS.n" 2>/dev/null || echo 0)
  if (( n < FAKE_CONN_FAILS )); then
    echo $((n + 1)) > "$FAKE_CALLS.n"
    echo "${FAKE_CONN_MSG:-OperationalError: EMAXCONNSESSION max clients reached in session mode}" >&2
    exit 1
  fi
fi
if [[ " $* " == *" queue-count "* ]]; then
  [[ "${FAKE_FAIL:-0}" == 1 ]] && exit 3
  echo "${FAKE_PENDING:-0}"; exit 0
fi
if [[ " $* " == *" scripts.fetch_models "* ]]; then
  if [[ "${FAKE_FETCH:-ok}" == fail ]]; then
    echo '{"stage":"download","status":"error","reason":"Checksum mismatch: output02/x"}'; exit 1
  fi
  r="$MODEL_CACHE_DIR/${@: -1}"   # the release it was asked for (the last argument)
  mkdir -p "$r/output01/bundle" "$r/output01/encoder_abc" "$r/output02/bundle" "$r/output03/bundle"
  mkdir -p "$r/bundles" "$r/encoder"   # the v1.1 release layout
  echo '{"stage":"download","status":"ok","cache":"miss","bytes":123,"seconds":0.1}'; exit 0
fi
printf '{"argv":"%s","o1":"%s","o2py":"%s","set":"%s","bundles":"%s","encoder":"%s"}\n' "$*" \
  "$OUTPUT01_ENCODER_DIR" "$OUTPUT02_PYTHON" "${CONTENT_MODEL_SET:-}" \
  "${CONTENT_SHADOW_BUNDLES_DIR:-}" "${CONTENT_SHADOW_ENCODER_DIR:-}"
"""


def run_job(tmp_path: Path, **env: str) -> tuple[subprocess.CompletedProcess, list[dict], list[str]]:
    fake = tmp_path / "python.sh"
    fake.write_text(FAKE_PYTHON, newline="\n")
    fake.chmod(0o755)
    interpreter = tmp_path / "py02"
    interpreter.write_text("#!/bin/sh\n", newline="\n")
    interpreter.chmod(0o755)
    calls = tmp_path / "calls.txt"
    calls.touch()
    base = {"PATH": str(Path(BASH).parent) + ":/usr/bin:/bin", "WORKER_PYTHON": fake.as_posix(),
            "MODEL_CACHE_DIR": (tmp_path / "cache").as_posix(),
            "MODEL_RELEASE": "brandbridge_models_test",
            "OUTPUT02_PYTHON": interpreter.as_posix(), "OUTPUT03_PYTHON": interpreter.as_posix(),
            "FAKE_CALLS": calls.as_posix()}
    done = subprocess.run([BASH, JOB.as_posix()], env={**base, **env}, capture_output=True,
                          text=True, timeout=60)
    lines = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
    return done, lines, calls.read_text().splitlines()


pytestmark_bash = pytest.mark.skipif(BASH is None, reason="needs bash")


@pytestmark_bash
def test_empty_queue_exits_zero_without_downloading(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="0", WATCH_ARGS="--split test")
    assert done.returncode == 0
    assert [line["stage"] for line in lines] == ["queue_count", "job"]
    assert lines[0]["pending"] == 0 and lines[1]["outcome"] == "empty_queue"
    assert all(isinstance(line["seconds"], float) for line in lines)
    assert calls == ["-m scripts.content_intelligence queue-count --split test"]  # no fetch
    assert not (tmp_path / "cache").exists()


@pytestmark_bash
def test_pending_requests_download_then_exec_the_watch_once(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="2",
                                 WATCH_ARGS="--split test --max-creators 5")
    assert done.returncode == 0, done.stderr
    assert [line.get("stage") for line in lines] == ["queue_count", "download", "env", "worker",
                                                     None]
    assert lines[1]["bytes"] == 123 and lines[3]["status"] == "start"
    assert calls[1] == "-m scripts.fetch_models brandbridge_models_test"
    worker = lines[-1]
    assert worker["argv"] == ("-m scripts.content_intelligence worker --watch --once "
                              "--split test --max-creators 5")
    root = (tmp_path / "cache" / "brandbridge_models_test").as_posix()
    assert worker["o1"] == f"{root}/output01/encoder_abc"
    assert worker["o2py"].endswith("py02")


@pytestmark_bash
def test_a_failed_download_fails_the_run_and_never_starts_the_worker(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="1", FAKE_FETCH="fail")
    assert done.returncode == 1
    assert [(line["stage"], line["status"]) for line in lines] == [
        ("queue_count", "ok"), ("download", "error"), ("job", "error")]
    assert lines[-1]["outcome"] == "models_unavailable"
    assert not any("worker" in call for call in calls)


@pytestmark_bash
def test_a_failing_count_fails_the_job_run(tmp_path):
    done, lines, _ = run_job(tmp_path, FAKE_FAIL="1")
    assert done.returncode == 1
    assert lines == [{**lines[0], "stage": "queue_count", "status": "error",
                      "reason": "queue_count_failed"}]


def test_job_script_has_lf_endings():
    assert b"\r\n" not in JOB.read_bytes()


# ---- check_source_pins --------------------------------------------------------------------------

def test_source_pins_find_nested_pins_and_report_mismatches(tmp_path):
    good, crlf = b"x = 1\n", b"x = 1\r\n"
    for name, data in (("ok.py", good), ("crlf.py", crlf)):
        path = tmp_path / "experiments" / "output_09" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    pin = hashlib.sha256(good).hexdigest()
    selections = tmp_path / "sel"
    selections.mkdir()
    (selections / "output01_ac_selection.json").write_text(json.dumps(
        {"source_code_sha256": {"experiments/output_09/ok.py": pin}}))
    (selections / "output02_03_selection.json").write_text(json.dumps(
        {"02": {"source_hashes": {"experiments/output_09/crlf.py": pin,
                                  "experiments/output_09/gone.py": pin}}}))
    total, bad = check_source_pins.check(tmp_path, selections)
    assert total == 3
    assert bad == ["experiments/output_09/crlf.py", "experiments/output_09/gone.py"]


def test_source_pins_cover_both_selection_files():
    pinned = {}
    for name in check_source_pins.FILES:
        pinned.update(check_source_pins.pins(json.loads(
            (check_source_pins.SELECTIONS / name).read_text(encoding="utf-8"))))
    assert len(pinned) == 36  # distinct paths; Output02 and Output03 share one file
    assert {key.split("/")[1] for key in pinned} == {"output_01", "output_02", "output_03"}


# ---- CONTENT_MODEL_SET: the same job, v1.1 models -------------------------------------------------

@pytestmark_bash
def test_the_v1_1_set_downloads_the_v1_1_release_and_points_the_worker_at_it(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="1", CONTENT_MODEL_SET="v1.1",
                                 SHADOW_RELEASE="content_bundles_test", WATCH_ARGS="--split test")
    assert done.returncode == 0, done.stderr
    assert "-m scripts.fetch_models content_bundles_test" in calls
    assert "-m scripts.fetch_models brandbridge_models_test" not in calls  # not the old release
    release = (tmp_path / "cache" / "content_bundles_test").as_posix()
    worker = lines[-1]
    assert worker["set"] == "v1.1" and worker["bundles"] == f"{release}/bundles"
    assert worker["encoder"] == f"{release}/encoder" and worker["o1"] == f"{release}/encoder"
    assert "worker --watch --once --split test" in worker["argv"]


@pytestmark_bash
def test_the_default_set_is_unchanged(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="1", WATCH_ARGS="--split test")
    assert done.returncode == 0, done.stderr
    assert "-m scripts.fetch_models brandbridge_models_test" in calls
    assert lines[-1]["set"] == "v1" and lines[-1]["bundles"] == ""


@pytestmark_bash
def test_the_v1_1_set_needs_its_release_and_an_unknown_set_is_refused(tmp_path):
    done, lines, _ = run_job(tmp_path, FAKE_PENDING="1", CONTENT_MODEL_SET="v1.1", WATCH_ARGS="--split test")
    assert done.returncode == 1 and lines[-1]["reason"] == "SHADOW_RELEASE_not_set"
    (tmp_path / "second").mkdir()  # its own calls file
    done, lines, calls = run_job(tmp_path / "second", FAKE_PENDING="1", CONTENT_MODEL_SET="v2",
                                 WATCH_ARGS="--split test")
    assert done.returncode == 1 and lines[-1]["reason"] == "CONTENT_MODEL_SET_must_be_v1_or_v1.1"
    assert calls == []


# ---- connection errors: the queue count is retried up to 3 times, logic errors never -----------


def count_calls(calls: list[str]) -> int:
    return sum("queue-count" in call for call in calls)


@pytestmark_bash
def test_a_full_pooler_is_retried_on_the_queue_count(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="0", FAKE_CONN_FAILS="2",
                                 DB_RETRY_WAIT_SECONDS="0")
    assert done.returncode == 0
    assert count_calls(calls) == 3
    assert lines[-1]["outcome"] == "empty_queue"
    assert done.stderr.count('"stage":"db_retry"') == 2


@pytestmark_bash
def test_the_queue_count_retries_stop_after_three(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="5", FAKE_CONN_FAILS="99",
                                 DB_RETRY_WAIT_SECONDS="0")
    assert done.returncode == 1
    assert count_calls(calls) == 4  # the first try and three retries
    assert lines[-1]["reason"] == "queue_count_failed"


@pytestmark_bash
def test_a_logic_error_on_the_queue_count_is_not_retried(tmp_path):
    done, _lines, calls = run_job(tmp_path, FAKE_PENDING="5", FAKE_CONN_FAILS="99",
                                  FAKE_CONN_MSG="ValueError: bad value", DB_RETRY_WAIT_SECONDS="0")
    assert done.returncode == 1
    assert count_calls(calls) == 1


@pytestmark_bash
def test_the_worker_itself_is_not_retried(tmp_path):
    done, _lines, calls = run_job(tmp_path, FAKE_PENDING="2", FAKE_CONN_FAILS="1",
                                  DB_RETRY_WAIT_SECONDS="0")
    assert done.returncode == 0
    assert count_calls(calls) == 2 and sum("worker --watch" in c for c in calls) == 1


@pytestmark_bash
def test_the_application_name_defaults_to_bb_worker(tmp_path):
    run_job(tmp_path, FAKE_PENDING="0")
    assert (tmp_path / "calls.txt.app").read_text().strip() == "bb-worker"
    run_job(tmp_path, FAKE_PENDING="0", DB_APPLICATION_NAME="bb-custom")
    assert (tmp_path / "calls.txt.app").read_text().strip() == "bb-custom"


# ---- connection_session builds a job engine ----------------------------------------------------


def test_connection_session_uses_the_job_engine_with_the_worker_name(monkeypatch):
    from contextlib import contextmanager

    from app.database import job_engine
    from scripts import content_intelligence

    seen = []

    @contextmanager
    def fake(application_name, isolation_level=None):
        seen.append((application_name, isolation_level))
        yield "session"

    monkeypatch.setattr(job_engine, "job_connection_session", fake)
    monkeypatch.delenv("DB_APPLICATION_NAME", raising=False)
    with content_intelligence.connection_session() as session:
        assert session == "session"
    monkeypatch.setenv("DB_APPLICATION_NAME", "bb-custom")
    with content_intelligence.connection_session("AUTOCOMMIT"):
        pass
    assert seen == [("bb-worker", None), ("bb-custom", "AUTOCOMMIT")]
