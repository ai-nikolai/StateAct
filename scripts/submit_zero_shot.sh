#!/usr/bin/env bash
#
# Submit one zero-shot experiment.
#
# Usage:
#   bash scripts/submit_zero_shot.sh <benchmark> <react|stateact> <variant>
#
#   benchmark: alfworld | webshop | textcraft | scienceworld
#   variant:   zero-shot | simple | bootstrap
#
# Overrides (environment): MODEL, ATTEMPTS, TRAIN_ENVS,
#   DISCOVERY_VARIATIONS, VARIATIONS, EVAL_ENVS, MAX_STEPS, SEED,
#   RESULTS_FOLDER, CONDA_ENV, MAX_MODEL_LEN, TRIAL_NAME, WEBSHOP_SIMG,
#   TRAIN_SPLIT, EVAL_SPLIT
#
# Examples:
#   bash scripts/submit_zero_shot.sh alfworld stateact bootstrap
#   ATTEMPTS=30 bash scripts/submit_zero_shot.sh webshop react simple

set -euo pipefail

BENCHMARK="${1:-}"
AGENT="${2:-}"
VARIANT="${3:-}"
if [ -z "${BENCHMARK}" ] || [ -z "${AGENT}" ] || [ -z "${VARIANT}" ]; then
    echo "usage: $0 <benchmark> <react|stateact> <zero-shot|simple|bootstrap|reflexion|adapt|rag>" >&2
    exit 2
fi
shift 3

case "${BENCHMARK}" in
    alfworld|webshop|textcraft|scienceworld) ;;
    *) echo "error: unknown benchmark '${BENCHMARK}'" >&2; exit 2 ;;
esac
case "${AGENT}" in
    react|stateact) ;;
    *) echo "error: unknown agent '${AGENT}'" >&2; exit 2 ;;
esac
case "${VARIANT}" in
    zero-shot|simple|bootstrap|reflexion|adapt|rag|deep-analysis|deep_analysis) ;;
    *) echo "error: unknown variant '${VARIANT}'" >&2; exit 2 ;;
esac

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${REPO_ROOT}/logs/pbs"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${LOG_DIR}/zero_shot_${BENCHMARK}_${AGENT}_${VARIANT}_${TIMESTAMP}.log"

mkdir -p "${LOG_DIR}"
cd "${REPO_ROOT}"

VARS="BENCHMARK=${BENCHMARK},AGENT=${AGENT},VARIANT=${VARIANT},REPO_ROOT=${REPO_ROOT}"
for name in MODEL ATTEMPTS TRAIN_ENVS DISCOVERY_VARIATIONS VARIATIONS \
            EVAL_ENVS MAX_STEPS SEED RESULTS_FOLDER CONDA_ENV MAX_MODEL_LEN \
            TRIAL_NAME WEBSHOP_SIMG TRAIN_SPLIT EVAL_SPLIT STATE_TRACKING \
            ADAPT_DEPTH; do
    value="${!name:-}"
    if [ -n "${value}" ]; then
        VARS="${VARS},${name}=${value}"
    fi
done

CMD=(qsub -N "stateact_zhot_${BENCHMARK}_${AGENT}_${VARIANT}_${TIMESTAMP}"
     -o "${LOG_FILE}"
     -v "${VARS}"
     "$@"
     "${REPO_ROOT}/scripts/pbs/zero_shot_a100.pbs")

printf 'Submitting:'
printf ' %q' "${CMD[@]}"
printf '\n'
"${CMD[@]}"
