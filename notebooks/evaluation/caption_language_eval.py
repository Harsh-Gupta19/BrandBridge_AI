"""Read-only check of caption language detection against the platform's audio tags.

Runs inside the ML container (fastText available), read-only:
  docker compose --profile ml run --rm ml python notebooks/evaluation/caption_language_eval.py
Reads creator_content_items only; the platform's audio tag is the reference.
"""

import os
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy import create_engine, text

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.language_id import detect, load_fasttext, script_language  # noqa: E402

engine = create_engine(os.environ["DATABASE_URL"])
model = load_fasttext(Path(os.environ.get("HF_HOME", "/tmp")))
print("fastText:", "loaded" if model else "NOT available (script rules only)")

SQL = """
select caption, metrics_json->>'default_audio_language' audio
from creator_content_items
where data_provenance = 'PUBLIC_OBSERVABLE' and coalesce(caption, '') <> ''
  and metrics_json->>'default_audio_language' in ('hi','en','en-IN','mr','bn','ta','te','kn','ml','pa','gu')
"""
with engine.connect() as c:
    rows = c.execute(text(SQL)).fetchall()
random.seed(7)
rows = random.sample(rows, min(20000, len(rows)))

# 1. Devanagari captions: does fastText split hi / mr in line with the audio tag?
dev = defaultdict(Counter)
# 2. Latin captions: Hinglish rate by audio language (should be high for hi, low for en).
latin = defaultdict(Counter)
for caption, audio in rows:
    audio = audio.split("-")[0]
    found = detect(caption, model)
    if script_language(caption) == "hi":
        dev[audio][found.language] += 1
    elif script_language(caption) is None:
        latin[audio][found.language] += 1

print("\n== Devanagari captions: detected language by audio tag (rows = audio tag)")
for audio in ("hi", "mr"):
    tot = sum(dev[audio].values()) or 1
    print(
        f"  audio={audio:2s} n={tot:5d} ",
        {k: f"{v / tot:.0%}" for k, v in dev[audio].most_common(4)},
    )

print("\n== Latin-script captions: detected language by audio tag")
for audio in ("hi", "en", "ta", "te", "bn", "mr"):
    tot = sum(latin[audio].values()) or 1
    print(
        f"  audio={audio:2s} n={tot:5d} ",
        {k: f"{v / tot:.0%}" for k, v in latin[audio].most_common(5)},
    )

print("\n== a few Hinglish verdicts for eyeballing")
shown = 0
for caption, audio in rows:
    if shown >= 8:
        break
    if script_language(caption) is None and detect(caption, model).language == "hi-Latn":
        print(f"  [{audio}] {caption[:110]!r}")
        shown += 1
