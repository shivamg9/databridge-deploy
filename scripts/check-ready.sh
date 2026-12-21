#!/usr/bin/env bash
# Before an install or upgrade: is an environment file complete? Renders every release with it and lists any
# placeholder left (TODO-...), any image tag that is empty or `latest`, and the TODO(dpiforall) notes still in the file.
#   scripts/check-ready.sh environments/dpiforall/values.yaml
# Exit 0 only when nothing is left. Secrets are checked separately (docs/deploy-runbook.md, "Secrets").
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && (pwd -W 2>/dev/null || pwd))"
ENV="${1:?usage: check-ready.sh environments/<env>/values.yaml}"
AIRFLOW_CHART_VERSION="${AIRFLOW_CHART_VERSION:-1.22.0}"
left=0

rendered="$(
  helm template databridge-be "$ROOT/charts/databridge-be" -f "$ENV" --set global.allowPlaceholders=true
  helm template databridge-fe "$ROOT/charts/databridge-fe" -f "$ENV" --set global.allowPlaceholders=true
  helm template databridge-ingress "$ROOT/charts/databridge-ingress" -f "$ENV" --set global.allowPlaceholders=true
  helm template databridge-jobs apache-airflow/airflow --version "$AIRFLOW_CHART_VERSION" -f "$ROOT/jobs/values.yaml" -f "$ENV" 2>/dev/null
)"

if grep -n "TODO" <<<"$rendered" | sort -u -t: -k2 | head -50 | grep .; then
  echo "^ placeholders still in the rendered manifests"; left=1
fi
if grep -nE "image: [^ ]+:(latest)?$" <<<"$rendered" | grep .; then
  echo "^ image without a pinned tag (set the short git SHA)"; left=1
fi
if grep -n "TODO(dpiforall)" "$ENV" | grep .; then
  echo "^ TODO notes still in $ENV (remove each once its value is checked)"; left=1
fi
[ "$left" = 0 ] && echo "ready: no placeholder, every image pinned"
exit $left
