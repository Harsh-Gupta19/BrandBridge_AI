"""In-memory hand-off of Output01 vectors to Output02 within one worker process.

The product never stores caption vectors. Output01 remembers each completed vector by
(content_item_id, input hash); Output02 takes it in the same job. A bounded LRU keeps memory flat.
"""

from __future__ import annotations

import threading
from collections import OrderedDict

_LIMIT = 4096
_lock = threading.Lock()
_vectors: OrderedDict = OrderedDict()


def remember(content_item_id, input_hash: str, vector) -> None:
    if vector is None or input_hash is None:
        return
    with _lock:
        key = (str(content_item_id), input_hash)
        _vectors[key] = [float(v) for v in vector]
        _vectors.move_to_end(key)
        while len(_vectors) > _LIMIT:
            _vectors.popitem(last=False)


def take(content_item_id, input_hash: str):
    with _lock:
        return _vectors.pop((str(content_item_id), input_hash), None)


def clear() -> None:
    with _lock:
        _vectors.clear()
