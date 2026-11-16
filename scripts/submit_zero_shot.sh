#!/usr/bin/env bash
#
# Submit one ScienceWorld zero-shot experiment.
#
# Usage:
#   bash scripts/submit_zero_shot.sh <react|stateact> <zero-shot|simple|bootstrap>
#
# Overrides (environment):
#   MODEL, ATTEMPTS, TRAIN_ENVS, DISCOVERY_VARIATIONS, VARIATIONS, MAX_STEPS,
#   SEED, RESULTS_FOLDER, CONDA_ENV, MAX_MODEL_LEN, TRIAL_NAME
#
# Example:
#   bash scripts/submit_zero_shot.sh stateact bootstrap
#   ATTEMPTS=30 TRAIN_ENVS=6 bash scripts/submit_zero_shot.sh react simple

set -euo pipefail

AGENT="${1:-}"
VARIANT="${2:-}"
if [ -z "${AGENT}" ] || [ -z "${VARIANT}" ]; then
    echo "usage: $0 <react|stateact> <zero-shot|simple|bootstrap>" >&2
    exit 2
fi
shift 2

case "${AGENT}" in
    react|stateact) ;;
    *) echo "error: unknown agent '${AGENT}'" >&2; exit 2 ;;
esac
case "${VARIANT}" in
    zero-shot|simple|bootstrap) ;;
    *) echo "error: unknown variant '${VARIANT}'" >&2; exit 2 ;;
esac

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${REPO_ROOT}/logs/pbs"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${LOG_DIR}/zero_shot_${AGENT}_${VARIANT}_${TIMESTAMP}.log"

mkdir -p "${LOG_DIR}"
cd "${REPO_ROOT}"

VARS="AGENT=${AGENT},VARIANT=${VARIANT},REPO_ROOT=${REPO_ROOT}"
for name in MODEL ATTEMPTS TRAIN_ENVS DISCOVERY_VARIATIONS VARIATIONS \
            MAX_STEPS SEED RESULTS_FOLDER CONDA_ENV MAX_MODEL_LEN TRIAL_NAME; do
    value="${!name:-}"
    if [ -n "${value}" ]; then
        VARS="${VARS},${name}=${value}"
    fi
done

CMD=(qsub -N "stateact_zhot_${AGENT}_${VARIANT}_${TIMESTAMP}"
     -o "${LOG_FILE}"
     -v "${VARS}"
     "$@"
     "${REPO_ROOT}/scripts/pbs/zero_shot_a100.pbs")

printf 'Submitting:'
printf ' %q' "${CMD[@]}"
printf '\n'
"${CMD[@]}"
