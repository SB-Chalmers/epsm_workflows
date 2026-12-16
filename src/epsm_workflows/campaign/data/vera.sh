#!/usr/bin/env bash
# Run a packed EPSM campaign on Vera: sbatch vera.sh /path/to/package.zip [stage]
# The package stays zipped on shared storage. Only its small control files are
# unpacked next to it; weather is read from the zip on each node.
# Stages chain through Slurm dependencies: preflight -> pilot -> production -> finalize.
#SBATCH --job-name=epsm-campaign
#SBATCH --cpus-per-task=8
#SBATCH --time=04:00:00
#SBATCH --mail-type=END,FAIL

set -euo pipefail
: "${SLURM_JOB_ID:?Launch this script with sbatch on Vera}"
: "${TMPDIR:?Vera must supply node-local scratch}"
: "${EPSM_ACCOUNT:?Slurm account for the simulation arrays}"
source=$(readlink -f "${1:?Pass the package zip, or its run folder}")
stage=${2:-preflight}

# A zip is unpacked without its weather folder: the run folder then holds the
# same few files whatever the number of weather files.
if [[ -f "$source" ]]; then
    export EPSM_PACKAGE_ARCHIVE="$source"
    root="${source%.zip}"
    if [[ ! -f "$root/plan.json" ]]; then
        unzip -q -o "$source" -x '*/weather/*' -d "$(dirname "$source")"
    fi
else
    root="$source"
    if [[ -z "${EPSM_PACKAGE_ARCHIVE:-}" && -f "$root.zip" ]]; then
        export EPSM_PACKAGE_ARCHIVE="$root.zip"
    fi
fi
script=$(readlink -f "${3:-$root/vera.sh}")

# The Python environment and EnergyPlus are each one archive on shared storage,
# unpacked to this node's own disk. EPSM_PYTHON and EPSM_ENERGYPLUS still work
# for an environment that is already unpacked somewhere.
unpack_once() {
    local archive=$1 target=$2
    if [[ ! -f "$target/.unpacked" ]]; then
        mkdir -p "$target"
        tar -xzf "$archive" -C "$target"
        touch "$target/.unpacked"
    fi
}
if [[ -n "${EPSM_ENV_ARCHIVE:-}" ]]; then
    unpack_once "$EPSM_ENV_ARCHIVE" "$TMPDIR/epsm-env"
    EPSM_PYTHON="$TMPDIR/epsm-env/bin/python"
fi
if [[ -n "${EPSM_ENERGYPLUS_ARCHIVE:-}" ]]; then
    unpack_once "$EPSM_ENERGYPLUS_ARCHIVE" "$TMPDIR/epsm-energyplus"
    EPSM_ENERGYPLUS=$(find "$TMPDIR/epsm-energyplus" -maxdepth 2 -name energyplus ! -type d | head -n 1)
fi
: "${EPSM_PYTHON:?Set EPSM_ENV_ARCHIVE to the environment archive (or EPSM_PYTHON to a python)}"
: "${EPSM_ENERGYPLUS:?Set EPSM_ENERGYPLUS_ARCHIVE to the EnergyPlus 24.2 archive (or EPSM_ENERGYPLUS to its executable)}"

export EPSM_STORAGE_BASE="${EPSM_STORAGE_BASE:-$(dirname "$(dirname "$root")")}"
export PYTHONDONTWRITEBYTECODE=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export TERM=xterm
cd "$TMPDIR"

cli() { "$EPSM_PYTHON" -m epsm_workflows.campaign "$@"; }

# One array element: started by the array job through this script, so the
# archives above are unpacked on the element's own node first.
if [[ "$stage" == task ]]; then
    exec "$EPSM_PYTHON" -m epsm_workflows.campaign worker "$root" --phase "${4:?phase}" \
        --index "$SLURM_ARRAY_TASK_ID" --energyplus "$EPSM_ENERGYPLUS"
fi

mkdir -p "$root/logs" "$root/locks"
exec 9>"$root/locks/stage-$stage.lock"
flock -n 9

schedule_stage() {
    local next=$1 walltime=$2 dependency=$3
    local job
    job=$(sbatch --parsable --account="$EPSM_ACCOUNT" --dependency="$dependency" \
        --kill-on-invalid-dep=yes --job-name="epsm-$next" --time="$walltime" \
        --output="$root/logs/stage-$next-%j.log" --export=ALL \
        "$script" "$root" "$next" "$script")
    echo "$next stage $job scheduled after $dependency"
}
advance() {
    local phase=$1 next=$2 walltime=$3
    cli submit "$root" --phase "$phase" --energyplus "$EPSM_ENERGYPLUS" \
        --account "$EPSM_ACCOUNT" --python "$EPSM_PYTHON" --launcher "$script" > "$TMPDIR/submission.json"
    local job
    job=$("$EPSM_PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1]))["job_id"])' \
        "$root/submissions/$phase.json")
    schedule_stage "$next" "$walltime" "afterok:$job"
}

case "$stage" in
    preflight)
        # The environment must hold the package versions that packed the study.
        if [[ -n "${EPSM_ALLOW_VERSION_MISMATCH:-}" ]]; then
            cli versions "$root" --allow-mismatch
        else
            cli versions "$root"
        fi
        cli preflight "$root" --energyplus "$EPSM_ENERGYPLUS" --workers "$SLURM_CPUS_PER_TASK"
        advance pilot production 02:00:00
        ;;
    production)
        test ! -e "$root/PAUSE"
        # Merging 60k cases of hourly arrays onto Cephyr took over two hours.
        advance production finalize 12:00:00
        ;;
    finalize)
        test ! -e "$root/PAUSE"
        cli finalize "$root"
        ;;
    *) echo "Unknown campaign stage: $stage" >&2; exit 2 ;;
esac
