"""Portable JSON values and identities shared by study executors.

Records contain explicit scientific inputs. Runtime connections, callables and
mutable object representations are intentionally not serializable identities.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace


def json_value(value):
    """Return finite JSON-compatible values, preserving explicit object contracts."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(k): json_value(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_value(v) for v in value]
    if isinstance(value, (Path, date, datetime)):
        return str(value)
    if hasattr(value, "to_dict"):
        return json_value(value.to_dict())
    if hasattr(value, "model_dump"):
        return json_value(value.model_dump(mode="json"))
    if is_dataclass(value):
        return json_value(asdict(value))
    if isinstance(value, SimpleNamespace):
        return json_value(vars(value))
    if hasattr(value, "tolist"):
        return json_value(value.tolist())
    raise TypeError(f"{type(value).__name__} needs an explicit to_dict() contract")


def canonical(value):
    return json.dumps(json_value(value), sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()
