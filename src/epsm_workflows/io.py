"""Reading and writing Workflows' JSON files and run locks.

Every Workflows module that opens a JSON record, writes one or holds a run lock
goes through these functions. The modules that call them keep the decisions:
which file, what goes in it, and what a missing or different file means.
Encoding JSON values and identities (``json_value``, ``canonical``, ``digest``)
stays in :mod:`epsm_workflows.records`; it touches no files.
"""
from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path

from .records import canonical


def read_json(path):
    """Return the JSON value stored in ``path``, read as UTF-8."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value, *, indent=2, default=None):
    """Write ``value`` as indented JSON for people to read; no NaN or infinity."""
    Path(path).write_text(
        json.dumps(value, indent=indent, default=default, allow_nan=False), encoding="utf-8"
    )


def atomic_json(path, value):
    """Replace a complete canonical JSON record atomically after flushing it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(f".{path.name}.{os.getpid()}.pending")
    try:
        with pending.open("w", encoding="utf-8") as stream:
            stream.write(canonical(value) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


@contextmanager
def exclusive_lock(path, *, wait=False):
    """Prevent concurrent writers locally or on a filesystem supporting flock.

    A lock that is already held raises ``RuntimeError``; with ``wait=True`` the
    call waits for it instead, which suits locks held only for a moment.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError(f"Already running: {path}") from error
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)
