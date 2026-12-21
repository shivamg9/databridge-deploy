#!/usr/bin/env bash
# Local test of the DataBridge charts on kind: a cluster, local PostgreSQL / MinIO / NSIPA Registry stub, the four
# releases in the documented order, then the stub e2e test. Safe to run again (helm upgrade --install).
#
#   local/run-kind.sh build            build the four images from the sibling repos (tag `kind`)
#   local/run-kind.sh up               cluster, infra, secrets, releases (no e2e)
#   local/run-kind.sh e2e FILE.xlsx    the stub e2e test with one file
#   local/run-kind.sh down             delete the cluster
#
# The NSIPA Registry destination points at the stub only, and a NetworkPolicy stops every pod in the namespace from
# reaching anything outside the cluster; `up` checks that policy is enforced before any release is installed.
set -euo pipefail

# Windows (Git Bash): native tools (kind, kubectl, helm, python) need C:/... paths, which `pwd -W` gives.
HERE="$(cd "$(dirname "$0")" && (pwd -W 2>/dev/null || pwd))"
ROOT="$(cd "$HERE/.." && (pwd -W 2>/dev/null || pwd))"
SIBLINGS="$(cd "$ROOT/.." && (pwd -W 2>/dev/null || pwd))"
NS="${NS:-databridge}"
CLUSTER="${CLUSTER:-databridge}"
AIRFLOW_CHART_VERSION="${AIRFLOW_CHART_VERSION:-1.22.0}"
INGRESS_NGINX_MANIFEST="${INGRESS_NGINX_MANIFEST:-https://kind.sigs.k8s.io/examples/ingress/deploy-ingress-nginx.yaml}"
KIND="${KIND:-kind}"
POD_SUBNET="${POD_SUBNET:-10.244.0.0/16}"   # as in kind-config.yaml
ENV_VALUES="$ROOT/environments/dpiforall/values.yaml"
KIND_VALUES="$HERE/values-kind.yaml"
k() { kubectl --context "kind-$CLUSTER" "$@"; }
h() { helm --kube-context "kind-$CLUSTER" "$@"; }
step() { printf '\n== %s\n' "$*"; }

build() {
  docker build -t databridge-be:kind "$SIBLINGS/databridge-be"
  docker build -t databridge-fe:kind "$SIBLINGS/databridge-fe"
  docker build -t databridge-jobs:kind "$SIBLINGS/databridge-jobs"
  docker build --target nsipa-stub -t nsipa-stub:kind "$SIBLINGS/databridge-jobs"
  docker image inspect databridge-minio:local >/dev/null  # built by databridge-be's compose (docker/minio)
}

up() {
  step "cluster"
  "$KIND" get clusters | grep -qx "$CLUSTER" || "$KIND" create cluster --config "$HERE/kind-config.yaml"
  for img in databridge-be:kind databridge-fe:kind databridge-jobs:kind nsipa-stub:kind databridge-minio:local; do  # postgres:16 is pulled by the node (multi-platform images do not load)
    "$KIND" load docker-image "$img" --name "$CLUSTER"
  done

  step "ingress controller"
  k apply -f "$INGRESS_NGINX_MANIFEST"
  k -n ingress-nginx wait --for=condition=Available deploy/ingress-nginx-controller --timeout=300s

  step "namespace, secrets, local infrastructure"
  k create namespace "$NS" --dry-run=client -o yaml | k apply -f -
  python "$HERE/make-secrets.py"
  k -n "$NS" apply -f "$HERE/.generated/secrets.yaml" >/dev/null && echo "secrets applied (values not shown)"
  k -n "$NS" create configmap minio-init --from-file=minio-init.sh="$SIBLINGS/databridge-be/docker/minio-init.sh" \
    --dry-run=client -o yaml | k -n "$NS" apply -f -
  k -n "$NS" apply -f "$HERE/egress-policy.yaml"
  k -n "$NS" apply -f "$HERE/infra.yaml"
  k -n "$NS" rollout status statefulset/postgres --timeout=300s
  k -n "$NS" rollout status deploy/minio --timeout=300s
  k -n "$NS" rollout status deploy/nsipa-stub --timeout=300s
  k -n "$NS" wait --for=condition=complete job/minio-init --timeout=300s

  step "egress guard (nothing may leave the cluster)"
  # kindnet does not enforce NetworkPolicy: drop, on the node, every NEW connection from the pod network to an address
  # outside it (replies to inbound connections, such as the ingress's, are not NEW and pass). Includes DNS to the
  # outside: external names do not resolve. Idempotent.
  docker exec "$CLUSTER-control-plane" sh -c "iptables -C FORWARD -s $POD_SUBNET ! -d $POD_SUBNET -m conntrack --ctstate NEW -j DROP 2>/dev/null \
    || iptables -I FORWARD 1 -s $POD_SUBNET ! -d $POD_SUBNET -m conntrack --ctstate NEW -j DROP"
  k -n "$NS" delete pod egress-check --ignore-not-found >/dev/null
  if k -n "$NS" run egress-check --rm -i --restart=Never --image=databridge-minio:local --image-pull-policy=Never \
       --command -- sh -c 'wget -q -T 8 -O /dev/null https://example.com && echo REACHED || echo blocked' | grep -q REACHED; then
    echo "FAIL: a pod reached the internet; the NetworkPolicy is not enforced. Stopping."; exit 1
  fi
  echo "outside the cluster: blocked"
  k -n "$NS" run egress-check --rm -i --restart=Never --image=databridge-minio:local --image-pull-policy=Never \
    --command -- sh -c 'wget -q -T 8 -O - http://nsipa-stub:8090/_stub/health' | grep -q '"ok"' && echo "inside (the stub): reachable"

  step "1. databridge-be (release Job: migrations, grants, seed)"
  h -n "$NS" upgrade --install databridge-be "$ROOT/charts/databridge-be" -f "$ENV_VALUES" -f "$KIND_VALUES" \
    --wait --timeout 10m

  step "2. databridge-jobs (apache-airflow/airflow $AIRFLOW_CHART_VERSION)"
  helm repo add apache-airflow https://airflow.apache.org >/dev/null 2>&1 || true
  # No --wait: Airflow's migration Job is a post-install hook, which --wait would hold back until the pods are ready
  # while the pods wait for the migrations. Helm still waits for the hook (migrations, bootstrap.sh) to finish.
  h -n "$NS" upgrade --install databridge-jobs apache-airflow/airflow --version "$AIRFLOW_CHART_VERSION" \
    -f "$ROOT/jobs/values.yaml" -f "$ENV_VALUES" -f "$KIND_VALUES" --timeout 20m
  for r in deploy/databridge-jobs-api-server deploy/databridge-jobs-scheduler deploy/databridge-jobs-dag-processor \
           statefulset/databridge-jobs-triggerer statefulset/databridge-jobs-worker; do
    k -n "$NS" rollout status "$r" --timeout=15m
  done

  step "3. databridge-fe"
  h -n "$NS" upgrade --install databridge-fe "$ROOT/charts/databridge-fe" -f "$ENV_VALUES" -f "$KIND_VALUES" \
    --wait --timeout 5m

  step "4. databridge-ingress"
  h -n "$NS" upgrade --install databridge-ingress "$ROOT/charts/databridge-ingress" -f "$ENV_VALUES" -f "$KIND_VALUES"

  step "first-day checks"
  k -n "$NS" get pods
  k -n "$NS" exec deploy/databridge-jobs-scheduler -c scheduler -- airflow pools get nsipa_registry -o plain
  k -n "$NS" exec deploy/databridge-jobs-scheduler -c scheduler -- airflow dags list -o plain | grep -E '^cct_'
}

e2e() {
  local file="$1"
  step "unpause cct_load (local test only; the other send DAGs stay paused)"
  k -n "$NS" exec deploy/databridge-jobs-scheduler -c scheduler -- airflow dags unpause cct_load >/dev/null
  step "e2e: $(basename "$file")"
  k -n "$NS" port-forward svc/nsipa-stub 18090:8090 >/dev/null 2>&1 &
  local pf=$!
  trap 'kill $pf 2>/dev/null || true' RETURN
  sleep 3
  python "$HERE/e2e.py" "$file" --base http://localhost:8088 --stub http://localhost:18090
}

case "${1:-}" in
  build) build ;;
  up) up ;;
  e2e) e2e "${2:?usage: run-kind.sh e2e FILE.xlsx}" ;;
  down) "$KIND" delete cluster --name "$CLUSTER" ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
