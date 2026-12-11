#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ -d .github/workflows ]] && find .github/workflows -type f -print -quit | grep -q .; then
  echo "hosted CI is prohibited: remove .github/workflows files" >&2
  exit 1
fi

python3 -m compileall -q truenas_exporter.py src tests scripts
python3 -m ruff check src scripts tests
python3 -m mypy src/truenas_exporter
python3 -m pytest -q -p no:cacheprovider \
  --cov=src/truenas_exporter \
  --cov-branch \
  --cov-report=term \
  --cov-fail-under=85
python3 scripts/generate_metric_contract.py --check
python3 scripts/check_prometheus_lint_baseline.py --promtool
python3 scripts/generate_truenas_dashboard.py --check
python3 grafana-dashboard/build_mission_control.py --check
python3 scripts/validate_dashboard.py
# The pinned TrueNAS API documentation corpora and the reviews generated from
# them are local-only (excluded from the public tree). Check them when they
# have been restored; otherwise say loudly that the step was skipped.
run_with_api_docs() {
  local missing=()
  while [[ "$1" != "--" ]]; do
    [[ -d "docs/$1" ]] || missing+=("docs/$1")
    shift
  done
  shift
  if (( ${#missing[@]} )); then
    echo "skipped (local API docs absent: ${missing[*]}): $*" >&2
    return 0
  fi
  "$@"
}

run_with_api_docs truenas-api -- python3 scripts/generate_api_docs_manifest.py --check
run_with_api_docs truenas-api-v26 -- python3 scripts/generate_api_docs_manifest.py --target 26.0.0 --check
run_with_api_docs api/truenas-27 -- python3 scripts/generate_api_docs_manifest.py --target 27 --check
run_with_api_docs api/truenas-27-official -- python3 scripts/generate_api_docs_manifest.py --target 27-official --check
run_with_api_docs truenas-api -- python3 scripts/generate_api_exporter_parity.py --check
run_with_api_docs truenas-api truenas-api-v26 -- python3 scripts/generate_api_exporter_parity.py --target 26.0.0 --check
run_with_api_docs truenas-api truenas-api-v26 -- python3 scripts/generate_api_exporter_parity.py --compat-diff --check
run_with_api_docs truenas-api truenas-api-v26 api/truenas-27 api/truenas-27-official -- python3 scripts/generate_truenas27_review.py --check
python3 scripts/public_release_audit.py
docker compose --env-file .env.example config --no-env-resolution --quiet
docker compose --file deploy/prometheus/docker-compose.prometheus.yml --env-file .env.example config --no-env-resolution --quiet
docker build --tag truenas-scale-api-prometheus-exporter:validate .
docker run --rm truenas-scale-api-prometheus-exporter:validate --version

if [[ "${RUN_PYTHON_MATRIX:-0}" == "1" ]]; then
  ./scripts/test_python_matrix.sh
fi
if [[ "${RUN_SECURITY_AUDIT:-0}" == "1" ]]; then
  python3 -m pip_audit \
    --cache-dir /tmp/truenas-exporter-pip-audit \
    --no-deps \
    --disable-pip \
    -r requirements.txt
fi

echo "validation_ok"
