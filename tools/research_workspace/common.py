"""Canonical artifacts and secret-safe serialization shared by research adapters."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID


def now() -> str:
    """Return an explicit UTC timestamp for research provenance."""
    return datetime.now(timezone.utc).isoformat()


def plain(value: Any) -> Any:
    """Convert driver values without reading arbitrary object attributes."""
    if isinstance(value, dict):
        return {str(k): plain(v) for k,v in value.items()}
    if isinstance(value, (list,tuple)):
        return [plain(v) for v in value]
    if isinstance(value,(UUID,date,datetime)):
        return str(value)
    if isinstance(value,Decimal):
        return float(value)
    if hasattr(value,'tolist'):
        return value.tolist()
    return value


def digest(value: Any) -> str:
    """Hash exact canonical JSON; reject nonfinite numbers."""
    return hashlib.sha256(json.dumps(plain(value),sort_keys=True,ensure_ascii=False,
                                     separators=(',',':'),allow_nan=False).encode()).hexdigest()


def text_hash(text: str) -> str:
    """Hash the exact original caption, without normalization."""
    return hashlib.sha256(text.encode()).hexdigest()


def write_json(path: str | Path, value: Any) -> None:
    """Write an artifact atomically, without secrets from runtime configuration."""
    target=Path(path);target.parent.mkdir(parents=True,exist_ok=True)
    temporary=target.with_suffix(target.suffix+'.tmp')
    temporary.write_text(json.dumps(plain(value),indent=2,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    temporary.replace(target)
