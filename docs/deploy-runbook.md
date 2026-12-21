# CCT DataBridge deploy runbook (Kubernetes)

How to install, check, upgrade, roll back and back up CCT DataBridge on a Kubernetes cluster, first the dpiforall
cluster. Commands run from this repository's root. `NS` is the DataBridge namespace (suggested: `databridge`).

**Nothing in this runbook unpauses a DAG that sends to the NSIPA Registry, or resends a delivery that is
Confirmation pending, without the owner's say-so.** Approval before any load, maker-checker, write-once landing
rows and the append-only audit log are built into DataBridge and have no switch here.

## What gets installed

| Release | Chart | What runs |
| --- | --- | --- |
| `databridge-be` | `charts/databridge-be` | the API (gunicorn, 2 pods), and a release Job before every install and upgrade: migrations, the jobs role's grants, the seed (first Platform Admin, source, mapping, the NSIPA Registry destination, default settings) |
| `databridge-jobs` | `apache-airflow/airflow` 1.22.0 with `jobs/values.yaml` | Airflow 3.4.1 (CeleryExecutor): api-server, scheduler, DAG processor, triggerer, 2 Celery workers, Redis. Image `databridge-jobs` with the DAGs baked in. The migration Job also runs `bootstrap.sh`: the pool `nsipa_registry` and the two Airflow users. |
| `databridge-fe` | `charts/databridge-fe` | the console (nginx, 2 pods). The API origin is set when the container starts (`fe.apiOrigin`, served at `/config.js`). |
| `databridge-ingress` | `charts/databridge-ingress` | the routes: `/` to the console, `/api` to the API, as an Istio Gateway and VirtualService or a Kubernetes Ingress (`route.mode`). `/internal` and Airflow are not exposed. |

The release names are fixed: the charts find each other by them (`databridge-be`, `databridge-jobs-api-server`).

Images come from CI: every push to `main` of a repository pushes `ghcr.io/shivamg9/<repo>:<short SHA>` (and
`:latest`, never deployed). Deploy the SHA. Each image runs as a non-root user, has a health check, and holds no
secret.

## Before the first install

1. **Namespace:** `kubectl create namespace $NS` (with Istio, label it for sidecar injection if the cluster uses it).
   On dpiforall the namespace is `cct-databridge`, which exists already: it enforces Pod Security `restricted` and
   has a `default-deny-ingress` NetworkPolicy. Every pod here meets `restricted` (Redis included, see
   `jobs/values.yaml`), and each release brings the NetworkPolicies its pods need: the ingress gateway's namespace
   to the console and the API, the console and the Airflow pods to the API, the Airflow components and the API to
   the Airflow api-server, and the chart's own Airflow policies (Redis, log servers). Check with
   `kubectl -n $NS apply --dry-run=server` on the rendered manifests: no PodSecurity warning.
2. **Databases** (PostgreSQL 16), created by the database administrator:
   - the DataBridge database (`be.config.POSTGRES_DB`, default `databridge`) owned by `be.config.POSTGRES_USER`;
   - the role `jobs_rw`: either give the owner role `CREATEROLE` (the release Job then creates it with
     `JOBS_DB_PASSWORD`), or create it beforehand with that password (the Job then only grants it the record
     schemas, never `control`);
   - the Airflow metadata database (`airflow`) and its own role.
3. **File store** (S3 API; MinIO no longer publishes images, so use the cluster's maintained store): the bucket
   (`be.config.FILE_STORE_BUCKET`), the user `databridge-be` (read-write on it) and `databridge-jobs` (read only),
   with the policies in `databridge-be/docker/minio-init.sh`.
4. **TLS certificate** for the host name (`route.tls.secretName`), and an **image pull Secret** for ghcr.io if the
   images are private (`global.imagePullSecrets`, `registry.secretName`).
5. **Environment file:** fill in every `TODO(dpiforall)` in `environments/dpiforall/values.yaml`: host name, TLS,
   image registry and pull Secret, the three image SHAs, database host and name, file store endpoint and bucket,
   resources, the NSIPA Registry endpoint, the first Platform Admin's and Operator's e-mails. Then:

       scripts/check-ready.sh environments/dpiforall/values.yaml     # must say "ready"
       scripts/lint.sh                                                # helm lint and template, all clean

   The DataBridge charts refuse to install while any `TODO-` placeholder is left in the file.

6. **Secrets:** create every Secret in `secrets/README.md` in `$NS`: with External Secrets
   (`secrets/external-secrets.example.yaml`) or plain Secrets (`secrets/secrets.example.yaml`, filled in outside
   this repository). The NSIPA Registry signature is the password of `AIRFLOW_CONN_NSIPA_REGISTRY`. Check that all
   exist before installing:

       kubectl -n $NS get secret databridge-be-secrets databridge-jobs-secrets databridge-airflow-metadata \
         databridge-airflow-broker databridge-airflow-redis databridge-airflow-fernet databridge-airflow-api-secret \
         databridge-airflow-jwt

## Install order

    E=environments/dpiforall/values.yaml
    helm repo add apache-airflow https://airflow.apache.org && helm repo update

    # 1. Secrets (above). On dpiforall: python3 scripts/make-secrets.py --out <folder outside the repo>, then
    #    apply <out>/openg2p.secrets.yaml in openg2p and <out>/cct-databridge.secrets.yaml in $NS.
    # 1a. Databases and roles on the shared PostgreSQL (openg2p namespace, like the openg2p charts' postgres-init):
    helm -n openg2p upgrade --install databridge-db-init charts/databridge-db-init -f $E --wait --timeout 5m
    kubectl -n openg2p logs job/databridge-db-init
    # 1b. File store: DataBridge's own MinIO, then its bucket and users (post-install Job)
    helm -n $NS upgrade --install databridge-minio charts/databridge-minio -f $E --wait --timeout 10m
    kubectl -n $NS logs job/databridge-minio-init
    # 2. Backend: the release Job runs migrations and the seed first; the pods start when it succeeds
    helm -n $NS upgrade --install databridge-be charts/databridge-be -f $E --wait --timeout 10m
    kubectl -n $NS logs job/databridge-be-release
    # 3. Jobs engine: Airflow migrations, then the pool and users (bootstrap.sh). No --wait here: the migration
    #    Job is a post-install hook, and --wait would hold it back until the pods (which wait for it) are ready.
    #    Helm still waits for the hook itself; then wait for each component:
    helm -n $NS upgrade --install databridge-jobs apache-airflow/airflow --version 1.22.0 \
      -f jobs/values.yaml -f $E --timeout 20m
    for r in deploy/databridge-jobs-api-server deploy/databridge-jobs-scheduler deploy/databridge-jobs-dag-processor \
             statefulset/databridge-jobs-triggerer statefulset/databridge-jobs-worker; do
      kubectl -n $NS rollout status $r --timeout=15m; done
    # 4. Console
    helm -n $NS upgrade --install databridge-fe charts/databridge-fe -f $E --wait --timeout 5m
    # 5. Routes
    helm -n $NS upgrade --install databridge-ingress charts/databridge-ingress -f $E

If the release Job fails, the install stops before any API pod starts: read its log, fix, run the same command again
(every step is idempotent).

### Replacing the earlier DataBridge on dpiforall

`cct-databridge` still runs the earlier DataBridge (a Node.js prototype, applied with kubectl, not Helm):
Deployments `databridge-backend` and `databridge-frontend`, Services `backend` and `databridge-frontend`, the
VirtualService `databridge` (same host, gateway `dev/internal`), the ConfigMap `databridge-nsr-config`, the Secret
`databridge-secrets`, the PVC `databridge-data` (its records file) and the NetworkPolicies
`backend-from-frontend` and `frontend-from-ingress-controller`. None of their names collide with these releases,
so steps 1 to 4 can run beside it. Two things cannot:

- **The route.** Both VirtualServices claim `databridge.openg2p.dpiforall.com` on `dev/internal`; Istio then picks
  one, not reliably. At cutover, delete the old one, then install step 5 at once:

      kubectl -n $NS delete virtualservice databridge
      helm -n $NS upgrade --install databridge-ingress charts/databridge-ingress -f $E

  Rolling back the cutover: `helm -n $NS uninstall databridge-ingress` and re-apply the old VirtualService (save it
  first: `kubectl -n $NS get virtualservice databridge -o yaml > <outside the repo>/old-vs.yaml`).
- **Its data.** The prototype's records are in the PVC `databridge-data`, not in PostgreSQL; nothing here migrates
  them. Keep the PVC (its storage class retains the volume) until the owner says the records are no longer needed.

Once the new system has passed the first-day checks, scale the old Deployments to 0, and remove the old objects
only with the owner's OK. Leave `default-deny-ingress` in place.

## First-day checks

    S="kubectl -n $NS exec deploy/databridge-jobs-scheduler -c scheduler --"

1. **Pods:** `kubectl -n $NS get pods`: all Running and Ready; the release Job and the Airflow migration Job Completed.
2. **Health through the routes:** `curl -fsS https://<host>/api/v1/health/` gives `{"status":"ok"}`;
   `https://<host>/` shows the console sign-in; `https://<host>/config.js` shows the run-time settings;
   `https://<host>/internal/v1/` gives 404.
3. **Airflow:** `$S airflow pools get nsipa_registry` shows 2 slots. `$S airflow dags list` shows `cct_load`,
   `cct_retry`, `cct_send_retry` and `cct_trigger_reconciler` **paused** (they start paused in a new installation),
   `cct_ingest` and `cct_retention` unpaused, and no import error (`$S airflow dags list-import-errors`).
4. **Console:** sign in as the first Platform Admin. Destinations: "NSIPA Registry" has the expected endpoint;
   Settings: the defaults. The Audit Log shows the seed.
5. **Preflight** from a worker (DNS, TCP, TLS, one `GET /`; sends no record):

       kubectl -n $NS exec -i databridge-jobs-worker-0 -c worker -- python - https://<nsipa host> \
         < ../databridge-jobs/tools/nsipa_preflight.py

6. **Smoke test.** The deployed system starts with an **empty database**: nothing it holds knows what earlier
   environments sent. Make a **new** pair of fresh 1- and 10-household files with a new seed, checked against every
   file sent to the registry so far, so no household reaches the registry twice:

       cd ../databridge-jobs
       python -m tests.tools.make_nsipa_test_files --seed <new seed> --out <folder outside the repo> --check \
         tests/data/upload_dataset_1000_records.xlsx tests/data/nsipa/nsipa_test_1_household.xlsx \
         tests/data/nsipa/nsipa_test_10_households.xlsx <every other file sent since>

   Dry-run both (`tools/nsipa_dry_run_file.py`), then follow `databridge-jobs/docs/nsipa-test-run.md` section 4:
   with the owner's OK, unpause `cct_load` only (`$S airflow dags unpause cct_load`), upload as the Operator, approve
   as the Platform Admin (the confirmation names the file and its counts), check the delivery, the excerpt and the
   reconcile report; stop at the first refusal. `cct_retry`, `cct_send_retry` and `cct_trigger_reconciler` stay
   paused until the owner says otherwise. Record the seed and the files in the run's results.

## Operations

**Stop switch** (no new message leaves; one already being sent finishes and its outcome is recorded):

    $S airflow pools set nsipa_registry 0 "Parallel sends to the NSIPA Registry"
    $S airflow dags pause cct_load

**Management commands** (in an API pod; each writes the audit log; the `--by` user must be a Platform Admin):

    B="kubectl -n $NS exec deploy/databridge-be -c api --"
    # Withdraw an APPROVED batch that was never loaded (no deliveries):
    $B python manage.py stop_batch <batch id> --by <admin e-mail> --reason "<why>"
    # Close Confirmation pending deliveries known never to have reached the NSIPA Registry (never retried after):
    $B python manage.py close_delivery_not_sent <delivery id> [<delivery id> ...] --by <admin e-mail> --note "<what was checked>"

Use `close_delivery_not_sent` only when the registry team has confirmed the message did not arrive; if it did,
use "Mark as received" in the console. A Confirmation pending delivery is never sent again without the owner.

**Airflow UI** (not exposed): `kubectl -n $NS port-forward svc/databridge-jobs-api-server 8080:8080`, then
http://localhost:8080 as `airflow` (`AIRFLOW_ADMIN_PASSWORD`).

## Upgrade

1. CI has pushed the new images; note each repository's short SHA.
2. Read the changes: a backend migration must be **backward-compatible** (the old pods keep serving while the
   release Job migrates, and a rollback does not undo it): add columns and tables, never drop or rename one in the
   same release that stops using it (expand, then contract in a later release).
3. Quiet time: no batch Loading (Transfers page), or use the stop switch and wait for running sends to finish.
4. Set the new SHAs in the environment file, `scripts/check-ready.sh`, then the same commands as the install, in
   the same order: backend (its Job migrates first), jobs, console, routes. Airflow's own migrations run in its Job.
5. The first-day checks 1 to 4. Undo the stop switch if used (pool back to `NSIPA_REGISTRY_POOL_SLOTS`, unpause
   `cct_load` only if it was unpaused before).

A changed Secret takes effect on the pods' next restart: `kubectl -n $NS rollout restart deploy/databridge-be`
(and the Airflow Deployments and StatefulSets for `databridge-jobs-secrets`).

## Roll back

    helm -n $NS history databridge-be
    helm -n $NS rollback databridge-be <revision> --wait      # likewise databridge-fe, databridge-jobs, databridge-ingress

- The backend's release Job does **not** run on a rollback (it is a pre-install and pre-upgrade hook; Helm runs only
  pre-rollback hooks then). The previous pods simply start on the current schema, and the destination row keeps the
  values the last seed wrote until the next upgrade.
- `helm rollback` **does not reverse database migrations.** That is why migrations must stay backward-compatible:
  the previous image must run on the newer schema. Never roll back across a migration that dropped or renamed
  something; restore the database instead (Backups).
- Airflow: rolling back the chart or the image within the same Airflow version is safe. Across Airflow versions,
  the metadata database must be downgraded first (`airflow db downgrade`), or restored from its backup.
- Roll back the console and routes freely; they hold no state.

## Backups

| What | How | Why |
| --- | --- | --- |
| DataBridge database | daily `pg_dump -Fc` (all schemas: control, landing, staging, rejects, loaded), kept per the retention policy; test a restore monthly | batches, approvals, deliveries, acknowledgements and the append-only audit log |
| File store bucket | bucket versioning or replication; DataBridge's retention purges files of ended batches | the uploaded files (landing rows are write-once copies of them) |
| Secrets | in the secret store (vault) behind External Secrets | **the Airflow Fernet key**: without it, stored Airflow connections cannot be read |
| Airflow metadata database | daily `pg_dump -Fc` | run history and task state; checkpoints are in the DataBridge database, so losing it loses history, not work |

Restore order: Secrets, DataBridge database, file store, Airflow database, then the releases as in the install. After
a restore, deliveries that were being sent may be Confirmation pending: check them with the registry team before
anything else; never resend one without the owner.

## Local test (kind)

`local/run-kind.sh` installs the same charts on a local kind cluster with a local PostgreSQL, MinIO and the NSIPA
Registry stub, then runs the stub end-to-end test (`local/e2e.py`): upload, maker-checker, approve, RECONCILED. The
NSIPA destination points at the stub only, and a firewall rule on the kind node (with a NetworkPolicy stating the
same) stops every pod from reaching anything outside the cluster; the script checks this before anything is
installed. See the script's header.

## Known gaps

- **Users:** there is no user management screen yet. The first Platform Admin and Operator come from the seed
  (`SEED_*_EMAIL` and `SEED_*_PASSWORD`); passwords are set only when a user is created.
- **PII key:** none exists today (secrets/README.md).
- **Logs and metrics:** task logs stay on the workers' volumes (no remote logging); StatsD is off.
- **Airflow chart 1.22.0** is built for Airflow 3.2.2; it runs our 3.4.1 image (`airflowVersion: 3.4.1`), checked on
  kind. Move to a chart release made for 3.4 when there is one.
