#!/usr/bin/env bash
# Build the campaign's Python environment as ONE archive:
#   bash env_build.sh WHEEL_FOLDER OUTPUT.tar.gz
# A venv is about 10,000 small files, which would count against the file quota
# of shared storage. This builds it on local disk and keeps only the archive;
# vera.sh unpacks it to $TMPDIR on every node (EPSM_ENV_ARCHIVE).
# Load the Python module first; nodes need the same module path.
set -euo pipefail
wheels=$(readlink -f "${1:?Folder with the EPSM release wheels}")
output=$(readlink -m "${2:?Path of the archive to write, such as python-env.tar.gz}")
python=${PYTHON:-python3}
work=$(mktemp -d "${TMPDIR:-/tmp}/epsm-env.XXXXXX")
trap 'rm -rf "$work"' EXIT

"$python" -m venv "$work/env"
packages=("$wheels"/epsm_core-*.whl "$wheels"/epsm_data-*.whl "$wheels"/epsm_workflows-*.whl)
# epsm_rc is optional: without it the RC columns stay NULL.
for wheel in "$wheels"/epsm_rc-*.whl; do
    [[ -e "$wheel" ]] && packages+=("$wheel")
done
# EPSM packages that the wheels depend on (smhi2epw) come from the same folder.
"$work/env/bin/python" -m pip install --quiet --find-links "$wheels" "${packages[@]}" "duckdb>=1.5,<2"
"$work/env/bin/python" -m pip freeze > "$work/env/versions.txt"

# The venv finds its packages from where its python is started, so it runs from
# any folder it is unpacked to. Its console scripts do not; use "python -m".
mkdir -p "$(dirname "$output")"
tar -czf "$output.pending" -C "$work/env" .
mv "$output.pending" "$output"
sha256sum "$output" > "$output.sha256"
echo "Wrote $output with $(find "$work/env" | wc -l) files inside:"
grep -i -E '^(epsm|duckdb|numpy)' "$work/env/versions.txt"
