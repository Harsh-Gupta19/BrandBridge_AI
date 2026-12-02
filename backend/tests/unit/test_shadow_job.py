"""The scheduled shadow job: scripts/shadow_job.sh, run under bash with a stand-in python (no
database, no model, no network), and the model-free `pending` command it asks first."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
JOB = BACKEND / "scripts" / "shadow_job.sh"
BASH = shutil.which("bash")

# Stands in for python. "content_shadow pending" prints $FAKE_PENDING (or fails with FAKE_FAIL=1);
# "fetch_models" lays out the release under $MODEL_CACHE_DIR (or fails with FAKE_FETCH=fail);
# "content_shadow catch-up" prints a JSON summary and exits $FAKE_CATCHUP_EXIT (default 0), with
# $FAKE_CATCHUP_REFUSED=1 it prints the "another catch-up is running" refusal. It also records the
# paths and the enabled flag it was given. Every call goes to $FAKE_CALLS.
FAKE_PYTHON = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_CALLS"
echo "${DB_APPLICATION_NAME:-}" > "$FAKE_CALLS.app"
if [[ -n "${FAKE_CONN_FAILS:-}" && " $* " == *"content_shadow "* ]]; then
  n=$(cat "$FAKE_CALLS.n" 2>/dev/null || echo 0)
  if (( n < FAKE_CONN_FAILS )); then
    echo $((n + 1)) > "$FAKE_CALLS.n"
    echo "${FAKE_CONN_MSG:-OperationalError: EMAXCONNSESSION max clients reached in session mode}" >&2
    exit 1
  fi
fi
if [[ " $* " == *"content_shadow pending "* ]]; then
  [[ "${FAKE_FAIL:-0}" == 1 ]] && exit 3
  echo "${FAKE_PENDING:-0}"; exit 0
fi
if [[ " $* " == *"scripts.fetch_models "* ]]; then
  if [[ "${FAKE_FETCH:-ok}" == fail ]]; then
    echo '{"stage":"download","status":"error","reason":"Checksum mismatch: bundles/x"}'; exit 1
  fi
  r="$MODEL_CACHE_DIR/$SHADOW_RELEASE"
  mkdir -p "$r/bundles" "$r/encoder"
  [[ "${FAKE_NO_ENCODER:-0}" == 1 ]] && rmdir "$r/encoder"
  echo '{"stage":"download","status":"ok","cache":"miss","bytes":123,"seconds":0.1}'; exit 0
fi
if [[ "${FAKE_CATCHUP_REFUSED:-0}" == 1 ]]; then
  echo '{"command": "catch-up", "refused": "another catch-up is running"}'; exit 1
fi
printf '{"argv":"%s","bundles":"%s","encoder":"%s","enabled":"%s"}\\n' "$*" \\
  "$CONTENT_SHADOW_BUNDLES_DIR" "$CONTENT_SHADOW_ENCODER_DIR" "$CONTENT_SHADOW_ENABLED"
exit "${FAKE_CATCHUP_EXIT:-0}"
"""

pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")


def run_job(tmp_path: Path, **env: str) -> tuple[subprocess.CompletedProcess, list[dict], list[str]]:
    fake = tmp_path / "python.sh"
    fake.write_text(FAKE_PYTHON, newline="\n")
    fake.chmod(0o755)
    calls = tmp_path / "calls.txt"
    calls.touch()
    base = {"PATH": str(Path(BASH).parent) + ":/usr/bin:/bin", "WORKER_PYTHON": fake.as_posix(),
            "MODEL_CACHE_DIR": (tmp_path / "cache").as_posix(),
            "SHADOW_RELEASE": "content_bundles_test", "FAKE_CALLS": calls.as_posix()}
    done = subprocess.run([BASH, JOB.as_posix()], env={**base, **env}, capture_output=True,
                          text=True, timeout=60)
    lines = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
    return done, lines, calls.read_text().splitlines()


def test_nothing_to_score_exits_zero_without_downloading(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="0")
    assert done.returncode == 0
    assert [line["stage"] for line in lines] == ["pending", "job"]
    assert lines[0]["pending"] == 0 and lines[1]["outcome"] == "nothing_to_score"
    assert all(isinstance(line["seconds"], float) for line in lines)
    assert calls == ["-m scripts.content_shadow pending"]  # no download, no model
    assert not (tmp_path / "cache").exists()


def test_new_posts_download_the_release_then_run_one_catch_up_pass(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="1")
    assert done.returncode == 0, done.stderr
    assert [line.get("stage") for line in lines] == ["pending", "download", "env", "catch_up",
                                                     None, "job"]
    assert calls == ["-m scripts.content_shadow pending", "-m scripts.fetch_models content_bundles_test",
                     "-m scripts.content_shadow catch-up --skip-revisions"]
    summary = lines[4]
    release = (tmp_path / "cache" / "content_bundles_test").as_posix()
    assert summary["bundles"] == f"{release}/bundles" and summary["encoder"] == f"{release}/encoder"
    assert summary["enabled"] == "true"  # the job exists to score; no other switch is needed
    assert lines[-1]["outcome"] == "scored"


def test_the_revisions_pass_does_not_ask_first(tmp_path):
    """It looks at posts that already have a row, so "nothing unscored" proves nothing."""
    done, lines, calls = run_job(tmp_path, SHADOW_PASS="revisions", FAKE_PENDING="0")
    assert done.returncode == 0, done.stderr
    assert "-m scripts.content_shadow pending" not in calls
    assert calls[-1] == "-m scripts.content_shadow catch-up"  # no --skip-revisions
    assert lines[-1]["outcome"] == "scored"


def test_another_catch_up_holding_the_lock_is_not_a_failure(tmp_path):
    done, lines, _ = run_job(tmp_path, FAKE_PENDING="1", FAKE_CATCHUP_REFUSED="1")
    assert done.returncode == 0
    assert lines[-1]["outcome"] == "busy"


def test_a_failing_catch_up_fails_the_run(tmp_path):
    done, lines, _ = run_job(tmp_path, FAKE_PENDING="1", FAKE_CATCHUP_EXIT="2")
    assert done.returncode == 1
    assert lines[-1]["outcome"] == "catch_up_failed" and lines[-1]["exit_code"] == 2


def test_a_release_that_does_not_verify_fails_the_run_before_scoring(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="1", FAKE_FETCH="fail")
    assert done.returncode == 1
    assert lines[-1]["outcome"] == "models_unavailable"
    assert not any("catch-up" in call for call in calls)


def test_a_release_without_the_encoder_fails_in_the_env_stage(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="1", FAKE_NO_ENCODER="1")
    assert done.returncode == 1
    assert lines[-1]["stage"] == "env" and lines[-1]["reason"] == "CONTENT_SHADOW_ENCODER_DIR_missing"
    assert not any("catch-up" in call for call in calls)


def test_an_unknown_pass_is_refused_before_anything_runs(tmp_path):
    done, lines, calls = run_job(tmp_path, SHADOW_PASS="everything", FAKE_PENDING="1")
    assert done.returncode == 1 and lines[-1]["reason"] == "SHADOW_PASS_must_be_new_or_revisions"
    assert calls == []


def test_missing_release_name_and_a_failing_pending_check_are_reported(tmp_path):
    done, lines, _ = run_job(tmp_path, FAKE_PENDING="1", SHADOW_RELEASE="")
    assert done.returncode == 1 and lines[-1]["reason"] == "SHADOW_RELEASE_not_set"
    done, lines, _ = run_job(tmp_path, FAKE_FAIL="1")
    assert done.returncode == 1 and lines[-1]["reason"] == "pending_check_failed"


# ---- connection errors: retried up to 3 times, logic errors never ----------------------------

def pending_calls(calls: list[str]) -> int:
    return sum("content_shadow pending" in call for call in calls)


def test_a_full_pooler_is_retried_and_the_run_then_succeeds(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="0", FAKE_CONN_FAILS="2",
                                 DB_RETRY_WAIT_SECONDS="0")
    assert done.returncode == 0
    assert pending_calls(calls) == 3
    assert lines[-1]["outcome"] == "nothing_to_score"
    assert done.stderr.count('"stage":"db_retry"') == 2


def test_retries_stop_after_three(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="1", FAKE_CONN_FAILS="99",
                                 DB_RETRY_WAIT_SECONDS="0")
    assert done.returncode == 1
    assert pending_calls(calls) == 4  # the first try and three retries
    assert lines[-1]["reason"] == "pending_check_failed"


def test_a_logic_error_is_not_retried(tmp_path):
    done, _lines, calls = run_job(tmp_path, FAKE_PENDING="1", FAKE_CONN_FAILS="99",
                                  FAKE_CONN_MSG="ValueError: bad value", DB_RETRY_WAIT_SECONDS="0")
    assert done.returncode == 1
    assert pending_calls(calls) == 1


def test_catch_up_is_retried_too(tmp_path):
    done, lines, calls = run_job(tmp_path, FAKE_PENDING="1", FAKE_CONN_FAILS="1",
                                 DB_RETRY_WAIT_SECONDS="0")
    assert done.returncode == 0
    # pending fails once and is retried (2 calls); catch-up then succeeds on its first call
    assert pending_calls(calls) == 2
    assert lines[-1]["outcome"] == "scored"


def test_the_application_name_defaults_to_bb_shadow(tmp_path):
    run_job(tmp_path, FAKE_PENDING="0")
    assert (tmp_path / "calls.txt.app").read_text().strip() == "bb-shadow"
    run_job(tmp_path, FAKE_PENDING="0", DB_APPLICATION_NAME="bb-custom")
    assert (tmp_path / "calls.txt.app").read_text().strip() == "bb-custom"
