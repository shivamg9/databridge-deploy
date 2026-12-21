# databridge-deploy

Kubernetes deployment of CCT DataBridge: Helm charts for the backend, the console and the routes, values for the
official Apache Airflow chart (the jobs engine), one values file per environment, and the secrets each release needs
(names only: no real secret is ever committed).

The application code and images live in the three repositories: `databridge-be`, `databridge-jobs` and
`databridge-fe`. CI in each pushes `ghcr.io/shivamg9/<repo>:<short SHA>` on every push to `main`.

```
charts/databridge-be/        API (gunicorn) + pre-install/pre-upgrade release Job (migrations, grants, seed), HPA off
charts/databridge-fe/        console (nginx); API origin and console settings set at run time (/config.js)
charts/databridge-ingress/   / -> console, /api -> API: Istio Gateway + VirtualService or Kubernetes Ingress
jobs/values.yaml             apache-airflow/airflow 1.22.0: our image, CeleryExecutor, 2 workers, pool, users
environments/dpiforall/      every infrastructure value for the dpiforall cluster (TODOs to fill in)
secrets/                     every Secret and key: ExternalSecret and plain Secret examples, placeholders only
local/                       kind test: local PostgreSQL, MinIO, NSIPA Registry stub, e2e test
scripts/lint.sh              helm lint + template for every chart and values combination
scripts/check-ready.sh       lists what an environment file still lacks
docs/deploy-runbook.md       install order, first-day checks, upgrade, rollback, backups, operations
```

Start with [docs/deploy-runbook.md](docs/deploy-runbook.md).

```
scripts/lint.sh                                             # all clean
scripts/check-ready.sh environments/dpiforall/values.yaml   # "ready" before a real install
local/run-kind.sh build && local/run-kind.sh up             # local test cluster (kind)
local/run-kind.sh e2e <fresh 10-household file>             # stub end-to-end test
```

Ground rules, as in the application repositories: no secrets in git; approval before any load, maker-checker,
write-once landing rows and the append-only audit log are not configurable; the DAGs that send start paused in a
new installation; a Confirmation pending delivery is never resent without the owner.
