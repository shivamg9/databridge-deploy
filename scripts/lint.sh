#!/usr/bin/env bash
# helm lint and helm template for every chart and values combination this repository uses. Exit 0 when all pass.
#   scripts/lint.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && (pwd -W 2>/dev/null || pwd))"
AIRFLOW_CHART_VERSION="${AIRFLOW_CHART_VERSION:-1.22.0}"
ENV="$ROOT/environments/dpiforall/values.yaml"
# The dpiforall file still has TODO- placeholders, which the charts refuse unless told this is only a render.
PH="--set global.allowPlaceholders=true"
KIND="$ROOT/local/values-kind.yaml"
fail=0
run() {  # description, command...
  local what="$1"; shift
  if out="$("$@" 2>&1)"; then echo "ok    $what"; else echo "FAIL  $what"; echo "$out" | grep -v "WARNING: Repo\|WARNING: open" | tail -20; fail=1; fi
}

for c in databridge-be databridge-fe databridge-ingress; do
  run "lint $c (chart defaults)" helm lint --strict "$ROOT/charts/$c"
  run "lint $c (dpiforall)" helm lint --strict "$ROOT/charts/$c" -f "$ENV" $PH
  run "lint $c (dpiforall + kind)" helm lint --strict "$ROOT/charts/$c" -f "$ENV" -f "$KIND"
  run "template $c (dpiforall)" helm template "$c" "$ROOT/charts/$c" -f "$ENV" $PH
  run "template $c (dpiforall + kind)" helm template "$c" "$ROOT/charts/$c" -f "$ENV" -f "$KIND"
  run "an install refuses the placeholders ($c)" sh -c "! helm template $c '$ROOT/charts/$c' -f '$ENV' >/dev/null 2>&1"
done
for c in databridge-db-init databridge-minio; do
  run "lint $c (chart defaults)" helm lint --strict "$ROOT/charts/$c"
  run "lint $c (dpiforall)" helm lint --strict "$ROOT/charts/$c" -f "$ENV"
  run "template $c (dpiforall)" helm template "$c" "$ROOT/charts/$c" -f "$ENV"
done
run "template databridge-ingress (mode ingress, TLS)" helm template databridge-ingress "$ROOT/charts/databridge-ingress" \
  -f "$ENV" $PH --set route.mode=ingress
run "template databridge-ingress (istio, existing gateway)" helm template databridge-ingress "$ROOT/charts/databridge-ingress" \
  -f "$ENV" $PH --set route.istio.existingGateway=istio-system/public

helm repo add apache-airflow https://airflow.apache.org >/dev/null 2>&1 || true
run "template databridge-jobs (airflow $AIRFLOW_CHART_VERSION, dpiforall)" helm template databridge-jobs apache-airflow/airflow \
  --version "$AIRFLOW_CHART_VERSION" -f "$ROOT/jobs/values.yaml" -f "$ENV"
run "template databridge-jobs (airflow $AIRFLOW_CHART_VERSION, dpiforall + kind)" helm template databridge-jobs \
  apache-airflow/airflow --version "$AIRFLOW_CHART_VERSION" -f "$ROOT/jobs/values.yaml" -f "$ENV" -f "$KIND"

exit $fail
