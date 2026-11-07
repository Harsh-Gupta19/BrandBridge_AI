"""Load the freeze v1 training data.

Run with the VS Code Run button, or:  python backend/app/modeldev/data_load.py
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]  # .../backend, so "app" can be imported
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ml import bbdata  # noqa: E402

train_c = bbdata.campaigns("train")
val_c = bbdata.campaigns("validation")
train_r = bbdata.campaign_requirements("train")

label_creators = bbdata.creators("pool")  # use for training labels
candidates = bbdata.creators()  # all creators can be ranked

bbdata.check_no_leak(train_c["id"], val_c["id"], what="campaign ids")

if __name__ == "__main__":
    print("data:", bbdata.data_dir())
    print("fingerprint:", bbdata.data_fingerprint())
    print(f"train campaigns {len(train_c)}, validation campaigns {len(val_c)}, "
          f"train requirements {len(train_r)}")
    print(f"candidates {len(candidates)}, label creators (pool) {len(label_creators)}")
