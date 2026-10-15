"""Adapt PostgreSQL JSONB's unordered objects to the existing classifier's ordered vocabulary contract."""
from __future__ import annotations

import copy
from typing import Any

from tools.caption_classifier import core


def descriptions(value: dict[str,dict[str,str]]) -> dict[str,dict[str,str]]:
    """Restore registered label order without changing frozen label meanings or description text."""
    result={}
    for dimension,labels in value.items():
        if dimension not in core.DESCRIPTIONS or set(labels)!=set(core.DESCRIPTIONS[dimension]):
            raise ValueError('Frozen label vocabulary is incompatible with the installed classifier')
        result[dimension]={label:labels[label] for label in core.DESCRIPTIONS[dimension]}
    return result


def bundle(value: dict[str,Any]) -> dict[str,Any]:
    """Copy and order label objects after storage; canonical hashes already ignore object order."""
    result=copy.deepcopy(value)
    result['descriptions']=descriptions(result['descriptions'])
    core.check_bundle(result)
    return result
