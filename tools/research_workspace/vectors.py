"""Reusable complete-vector verification, independent of encoder loading."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import numpy as np

from .common import text_hash


def configuration_hash(settings: dict[str,Any]) -> str:
    """Match the existing embedding worker's configuration fingerprint exactly."""
    return hashlib.sha256(json.dumps(settings,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def verify(job: dict[str,Any],config: dict[str,Any],chunks: list[dict[str,Any]],text: str) -> list[str]:
    """Return explicit reasons for non-reusable vectors, including partial chunks."""
    errors=[];settings=config.get('settings',{})
    if job.get('status')!='READY':errors.append('job_not_ready')
    if job.get('source_hash')!=text_hash(text):errors.append('stale_source_text')
    if config.get('fingerprint')!=configuration_hash(settings):errors.append('configuration_fingerprint')
    if not re.fullmatch('[0-9a-f]{40}',str(config.get('revision',''))):errors.append('unresolved_revision')
    if settings.get('revision')!=config.get('revision'):errors.append('revision_mismatch')
    if config.get('model_id',settings.get('model_id'))!=settings.get('model_id'):errors.append('model_identity')
    width=config.get('dimensions')
    if settings.get('dimensions')!=width:errors.append('configuration_dimensions')
    required=('processing_version','chunk_tokens','document_prefix','normalized','model_id','chunk_overlap')
    if any(key not in settings for key in required):errors.append('unverifiable_processing')
    if not chunks or len(chunks)!=job.get('chunk_count'):errors.append('incomplete_chunks')
    ordered=sorted(chunks,key=lambda row:row.get('chunk_index',-1))
    if [row.get('chunk_index') for row in ordered]!=list(range(len(ordered))):errors.append('chunk_indices')
    cursor=0
    for chunk in ordered:
        start,end=chunk.get('start_offset',-1),chunk.get('end_offset',-1)
        if not isinstance(start,int) or not isinstance(end,int) or not 0<=start<end<=len(text):
            errors.append('chunk_offsets');continue
        if start<cursor or text[cursor:start].strip():errors.append('chunk_coverage')
        cursor=end
        if text[start:end]!=chunk.get('chunk_text'):errors.append('chunk_text')
        if chunk.get('embedded_text')!=settings.get('document_prefix','')+text[start:end]:errors.append('exact_model_input')
        if not isinstance(chunk.get('token_count'),int) or not 0<chunk['token_count']<=settings.get('chunk_tokens',0):errors.append('token_budget')
        if chunk.get('dimensions',width)!=width:errors.append('chunk_dimensions')
        if chunk.get('configuration_id',job.get('configuration_id'))!=job.get('configuration_id'):errors.append('chunk_configuration')
        try:
            vector=np.asarray(chunk['embedding'],dtype=float)
            if vector.shape!=(width,) or not np.isfinite(vector).all():errors.append('invalid_vector')
            elif settings.get('normalized') and not np.isclose(np.linalg.norm(vector),1,atol=1e-4):errors.append('normalization')
        except (TypeError,ValueError,KeyError):errors.append('invalid_vector')
    if text[cursor:].strip():errors.append('chunk_coverage')
    return sorted(set(errors))
