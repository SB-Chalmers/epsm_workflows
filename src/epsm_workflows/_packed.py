"""The packed layout of a prepared plan: a few archives instead of files per case.

A packed plan directory holds::

    manifest.json
    cases.zip                 one member per case, NNNNNN.json
    assets.zip                one member per input file, <sha256>/<name>
    claims.lock               held briefly while a worker claims its cases
    records/<a>-<b>-<id>.jsonl   one file per worker run, one line per record
    artifacts/<a>-<b>-<id>.tar   what that worker run kept, when it kept anything

so the number of files grows with the number of worker runs (Slurm array
tasks), not with the number of cases. A shared file system that limits the
number of files, such as Cephyr at C3SE, needs this.

A record file starts with a claim line that names the cases its worker took.
The worker holds a lock on its own record file for as long as it lives, which
is how other workers tell a running claim from one left by a stopped job.
This module only reads and writes those files. :mod:`epsm_workflows.execution`
decides what a record means and which attempt is a case's result.
"""
from __future__ import annotations

import atexit
import fcntl
import hashlib
import json
import os
import re
import shutil
import tarfile
import tempfile
import threading
from pathlib import Path, PurePosixPath
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from .io import exclusive_lock
from .records import canonical, digest

CASES = "cases.zip"
ASSETS = "assets.zip"
RECORDS = "records"
ARTIFACTS = "artifacts"
CLAIMS = "claims.lock"
LARGEST_KEPT_FAILURE_FILE = 2 * 1024**2
"""Files above this size are left out of a failed attempt's archive, in bytes."""

_RECORD_NAME = re.compile(r"(\d{6})-(\d{6})-([0-9a-f]{32})")
_scratch = {}
_scratch_lock = threading.Lock()


def is_packed(root):
    """Whether ``root`` is a plan in the packed layout."""
    return (Path(root) / CASES).is_file()


def _write_zip(path, members):
    """Write ``(name, bytes)`` members to a new zip, replacing ``path`` at the end."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(f".{path.name}.{os.getpid()}.pending")
    try:
        with ZipFile(pending, "w", ZIP_DEFLATED) as archive:
            for name, content in members:
                archive.writestr(name, content)
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def write_inputs(root, cases, sources):
    """Write ``cases.zip`` and ``assets.zip`` for prepared case records.

    Parameters
    ----------
    root : pathlib.Path
        Plan directory.
    cases : list of dict
        Prepared case records, in plan order.
    sources : dict
        Source file of each asset, keyed by the asset's ``path`` in the plan
        (``assets/<sha256>/<name>``).

    Raises
    ------
    ValueError
        A source file no longer has the checksum its case recorded.
    """
    root = Path(root)

    def assets():
        for name, source in sorted(sources.items()):
            content = Path(source).read_bytes()
            if hashlib.sha256(content).hexdigest() != PurePosixPath(name).parts[1]:
                raise ValueError(f"Prepared asset changed: {Path(source).name}")
            yield PurePosixPath(name).relative_to("assets").as_posix(), content

    _write_zip(root / ASSETS, assets())
    _write_zip(
        root / CASES,
        ((f"{index:06d}.json", canonical(case) + "\n") for index, case in enumerate(cases)),
    )


def pack_inputs(root, destination):
    """Write the packed inputs of the plan in ``root`` into ``destination``.

    ``root`` may be in either layout; nothing in it changes. This is what a
    plan with one file per case is turned into before it is sent to a cluster.
    """
    root, destination = Path(root), Path(destination)
    if is_packed(root):
        for name in (CASES, ASSETS):
            shutil.copyfile(root / name, destination / name)
        return
    _write_zip(
        destination / CASES,
        ((path.name, path.read_bytes()) for path in sorted((root / "cases").glob("*.json"))),
    )
    assets = root / "assets"
    _write_zip(
        destination / ASSETS,
        (
            (path.relative_to(assets).as_posix(), path.read_bytes())
            for path in sorted(assets.rglob("*"))
            if path.is_file()
        ),
    )


def open_cases(root):
    """Open ``cases.zip``; read case ``index`` from it with :func:`read_case`."""
    return ZipFile(Path(root) / CASES)


def read_case(archive, index):
    """Return the case record stored for ``index``."""
    return json.loads(archive.read(f"{index:06d}.json"))


def _asset_member(asset):
    path = PurePosixPath(asset["path"])
    if len(path.parts) != 3 or path.parts[0] != "assets" or ".." in path.parts:
        raise ValueError("Asset path must stay inside the prepared assets directory")
    return path.relative_to("assets").as_posix()


def verify_asset(root, asset):
    """Check an asset's checksum inside ``assets.zip`` without unpacking it."""
    checksum = hashlib.sha256()
    with ZipFile(Path(root) / ASSETS) as archive, archive.open(_asset_member(asset)) as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    if checksum.hexdigest() != asset["sha256"]:
        raise ValueError(f"Prepared asset changed: {PurePosixPath(asset['path']).name}")


def scratch(root):
    """This process's scratch directory for the plan, under ``TMPDIR``.

    On a Slurm node ``TMPDIR`` is the node's own disk. The directory is removed
    when the process ends.
    """
    key = str(Path(root).resolve())
    with _scratch_lock:
        if key not in _scratch:
            _scratch[key] = Path(tempfile.mkdtemp(prefix="epsm-plan-")).resolve()
            atexit.register(shutil.rmtree, _scratch[key], ignore_errors=True)
        return _scratch[key]


def asset_file(root, asset):
    """Unpack one asset to scratch, check its checksum and return its path."""
    member = _asset_member(asset)
    target = scratch(root) / "assets" / member
    with _scratch_lock:
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            pending = target.with_name(f".{target.name}.pending")
            with ZipFile(Path(root) / ASSETS) as archive, archive.open(member) as source:
                with pending.open("wb") as stream:
                    shutil.copyfileobj(source, stream)
            os.replace(pending, target)
    if hashlib.sha256(target.read_bytes()).hexdigest() != asset["sha256"]:
        target.unlink()
        raise ValueError(f"Prepared asset changed: {target.name}")
    return target


def _record_files(root, indices=None):
    directory = Path(root) / RECORDS
    if not directory.is_dir() or (indices is not None and not indices):
        return
    low, high = (min(indices), max(indices)) if indices else (None, None)
    for path in sorted(directory.iterdir()):
        match = _RECORD_NAME.fullmatch(path.stem) if path.suffix == ".jsonl" else None
        if match is None:
            raise ValueError(f"Unexpected record file: {path.name}")
        if indices is None or (int(match[1]) <= high and int(match[2]) >= low):
            yield path


def read_lines(path):
    """Return the complete records of one record file, in the order written.

    A last line without its line end is a record that was still being written
    (or copied); it is left out. Any other line that does not carry its own
    checksum raises.
    """
    values = []
    for line in Path(path).read_bytes().split(b"\n")[:-1]:
        try:
            value = json.loads(line)
            checksum = value.pop("record_sha256", None)
        except (ValueError, AttributeError) as error:
            raise ValueError("Stored result content has changed or is incomplete") from error
        if checksum != digest(value):
            raise ValueError("Stored result content has changed or is incomplete")
        values.append(value)
    return values


def _running(path):
    """Whether the worker that writes ``path`` still holds its lock."""
    with Path(path).open("rb") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(stream, fcntl.LOCK_UN)
        return False


def scan(root, indices=None, *, own=None):
    """Read the records that can concern ``indices`` (all cases when None).

    Returns
    -------
    records : list of dict
        Attempt records in the order written, across files in name order.
    claimed : set of int
        Cases that a running worker other than ``own`` has taken and has not
        finished.
    """
    records, claimed = [], set()
    for path in _record_files(root, indices):
        lines = read_lines(path)
        if not lines:
            continue
        header, attempts = lines[0], lines[1:]
        if not isinstance(header.get("claim"), list):
            raise ValueError(f"Record file has no claim line: {path.name}")
        records.extend(attempts)
        if (own is None or path != own.path) and _running(path):
            finished = {row.get("index") for row in attempts if row.get("status") != "running"}
            claimed.update(set(header["claim"]) - finished)
    return records, claimed


class Writer:
    """One worker run's record file, and its archive of kept files."""

    def __init__(self, root, plan_id, indices):
        root = Path(root)
        self.root, self.id, self.indices = root, uuid4().hex, tuple(indices)
        stem = f"{min(self.indices):06d}-{max(self.indices):06d}-{self.id}"
        self.path = root / RECORDS / f"{stem}.jsonl"
        self.archive = root / ARTIFACTS / f"{stem}.tar"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._stream = self.path.open("xb")
        fcntl.flock(self._stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.append({"claim": sorted(self.indices), "plan_id": plan_id, "writer": self.id})

    def append(self, value):
        """Add one record as a line and flush it to disk."""
        line = canonical({**value, "record_sha256": digest(value)}) + "\n"
        with self._lock:
            self._stream.write(line.encode())
            self._stream.flush()
            os.fsync(self._stream.fileno())

    def keep(self, source, name):
        """Add the file or folder ``source`` to this run's archive as ``name``."""
        with self._lock:
            self.archive.parent.mkdir(parents=True, exist_ok=True)
            with tarfile.open(self.archive, "a") as archive:
                archive.add(source, arcname=name)

    def close(self):
        """Release the claim; cases this run did not finish become free again."""
        with self._lock:
            if not self._stream.closed:
                fcntl.flock(self._stream, fcntl.LOCK_UN)
                self._stream.close()


def claim(root, plan_id, choose):
    """Take the cases ``choose`` returns, or none; other workers then skip them.

    ``choose`` is called while the plan's claim lock is held, so no other worker
    can take a case between its reading of the records and this claim.

    Returns
    -------
    Writer or None
        The open record file for the claimed cases; None when ``choose``
        returned no case.
    """
    root = Path(root)
    with exclusive_lock(root / CLAIMS, wait=True):
        indices = list(choose())
        return Writer(root, plan_id, indices) if indices else None


def archive_failure(directory, destination):
    """Pack a failed attempt's folder as one ``.tar.gz``; leave very large files out.

    Returns the names of the files left out.
    """
    directory, skipped = Path(directory), []
    with tarfile.open(destination, "w:gz") as archive:
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            name = path.relative_to(directory).as_posix()
            if path.stat().st_size > LARGEST_KEPT_FAILURE_FILE:
                skipped.append(name)
            else:
                archive.add(path, arcname=name)
    return skipped


def unpack_artifacts(root, destination=None):
    """Unpack every worker archive under ``root/artifacts`` into ``destination``.

    Members keep their place in the plan (``artifacts/<case>/<attempt>/...``),
    so the paths recorded in results point at the unpacked files. A file that
    already exists is kept as it is. An archive that is still being written is
    read up to its last complete member.

    Returns
    -------
    int
        The number of files written.
    """
    root = Path(root)
    destination = Path(root if destination is None else destination).resolve()
    written = 0
    for path in sorted((root / ARTIFACTS).glob("*.tar")):
        with tarfile.open(path) as archive:
            try:
                for member in archive:
                    name = PurePosixPath(member.name)
                    if (
                        name.is_absolute()
                        or ".." in name.parts
                        or name.parts[:1] != (ARTIFACTS,)
                        or not (member.isfile() or member.isdir())
                    ):
                        raise ValueError(f"Unexpected archive member: {member.name}")
                    target = destination.joinpath(*name.parts)
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                    elif not target.exists():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        pending = target.with_name(f".{target.name}.pending")
                        with archive.extractfile(member) as source, pending.open("wb") as stream:
                            shutil.copyfileobj(source, stream)
                        os.replace(pending, target)
                        written += 1
            except tarfile.ReadError:
                # The archive's writer is still running; its next members come later.
                pass
    return written
