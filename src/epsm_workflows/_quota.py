"""Free space and free file count where a run writes, from C3SE's quota tool.

Both ways of running on Vera (the campaign commands and ``VeraExecutor``) ask
here before they submit a job.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path


def _gib(value, unit):
    factors = {"KiB": 1024, "MiB": 1024**2, "GiB": 1024**3, "TiB": 1024**4}
    if unit not in factors:
        raise ValueError(f"Unsupported C3SE quota unit: {unit}")
    return int(float(value) * factors[unit])


def parse_c3se_quota(output, root):
    sections = re.split(r"(?=^(?:Home|Path):)", output, flags=re.MULTILINE)
    matches = []
    for section in sections:
        path_match = re.search(r"^(?:Home|Path):\s*(\S+)", section, re.MULTILINE)
        space = re.search(r"Space used:\s*([0-9.]+)([KMGT]iB)\s+Quota:\s*([0-9.]+)([KMGT]iB)", section)
        files = re.search(r"Files used:\s*(\d+)\s+Quota:\s*(\d+)", section)
        if not (path_match and space and files):
            continue
        quota_path = Path(path_match.group(1)).resolve()
        try:
            Path(root).resolve().relative_to(quota_path)
        except ValueError:
            continue
        used_files, quota_files = map(int, files.groups())
        matches.append(
            {
                "quota_path": str(quota_path),
                "free_bytes": _gib(space.group(3), space.group(4)) - _gib(space.group(1), space.group(2)),
                "free_files": quota_files - used_files,
                "source": "C3SE_quota",
            }
        )
    if not matches:
        raise ValueError(f"C3SE_quota did not report an allocation containing {root}")
    return max(matches, key=lambda item: len(item["quota_path"]))


def quota_capacity(root):
    command = shutil.which("C3SE_quota")
    if command:
        result = subprocess.run(
            [command], capture_output=True, text=True, check=False, timeout=20, env={**os.environ, "TERM": "xterm"}
        )
        if result.returncode:
            raise ValueError(f"C3SE_quota failed: {result.stderr.strip()}")
        return parse_c3se_quota(result.stdout, root)
    stat = os.statvfs(root)
    return {
        "quota_path": str(root),
        "free_bytes": stat.f_bavail * stat.f_frsize,
        "free_files": stat.f_favail,
        "source": "statvfs",
    }
