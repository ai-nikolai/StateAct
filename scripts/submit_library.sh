#!/usr/bin/env bash
#
# Submit a library-based ReAct/StateAct job.
#
# Usage:
#   bash scripts/submit_library.sh <alfworld|webshop|textcraft|scienceworld>
#   SMOKE=1 bash scripts/submit_library.sh scienceworld
#   MODEL=Qwen/Qwen2.5-32B-Instruct bash scripts/submit_library.sh textcraft
#
# Any qsub option after the benchmark is forwarded:
#   bash scripts/submit_library.sh alfworld -l walltime=04:00:00
#
# Override job variables through the environment: MODEL, AGENTS, NUM_ENVS,
# MAX_STEPS, KEEP_N_CONTEXT, SEED, SPLIT, SMOKE, RESULTS_FOLDER, CONDA_ENV,
# WEBSHOP_SIMG, SCIENCEWORLD_VARIATIONS, MAX_MODEL_LEN.

set -euo pipefail

BENCHMARK="${1:-}"
if [ -z "${BENCHMARK}" ]; then
    echo "usage: $0 <alfworld|webshop|textcraft|scienceworld> [qsub options...]" >&2
    exit 2
fi
shift

case "${BENCHMARK}" in
    alfworld|webshop|textcraft|scienceworld) ;;
    *) echo "error: unknown benchmark '${BENCHMARK}'" >&2; exit 2 ;;
esac

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${REPO_ROOT}/logs/pbs"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${LOG_DIR}/library_${BENCHMARK}_${TIMESTAMP}.log"
PBS_FILE="${REPO_ROOT}/scripts/pbs/library_a100.pbs"

mkdir -p "${LOG_DIR}"
cd "${REPO_ROOT}"

VARS="BENCHMARK=${BENCHMARK},REPO_ROOT=${REPO_ROOT}"
for name in MODEL AGENTS NUM_ENVS MAX_STEPS KEEP_N_CONTEXT SEED SPLIT \
            SMOKE RESULTS_FOLDER CONDA_ENV WEBSHOP_SIMG \
            SCIENCEWORLD_VARIATIONS MAX_MODEL_LEN DUMP_HISTORY \
            STATE_TRACKING TRIAL_PREFIX ADAPT ADAPT_DEPTH RETRIEVAL_MEMORY \
            REFLEXION_TRIALS; do
    value="${!name:-}"
    if [ -n "${value}" ]; then
        VARS="${VARS},${name}=${value}"
    fi
done

CMD=(qsub -N "stateact_${BENCHMARK}_lib_${TIMESTAMP}"
     -o "${LOG_FILE}"
     -v "${VARS}"
     "$@"
     "${PBS_FILE}")

printf 'Submitting:'
printf ' %q' "${CMD[@]}"
printf '\n'
"${CMD[@]}"
