# Secrets

No real secret is ever committed to this repository. The charts only name the Secrets below; create them in the
DataBridge namespace **before** the first `helm install` (the backend's release Job and the Airflow migration Job
read them at once).

Two ways, both shown with placeholders only:

- `external-secrets.example.yaml`: External Secrets Operator (`external-secrets.io/v1`) `ExternalSecret`s that
  build every Secret from one vault entry per value. Recommended: the connection strings that repeat a password
  (the jobs engine's view of the database, the service token, the file store keys) are composed from the same
  vault value, so they cannot drift apart.
- `secrets.example.yaml`: plain `Secret` manifests with `CHANGE_ME` placeholders. Copy it outside the
  repository, fill it in, `kubectl apply -f` it, and delete the copy.

Generate random values with `python -c "import secrets; print(secrets.token_urlsafe(48))"`, and the Fernet key with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.

## Every Secret and key

| Secret | Key | What it is | Must equal |
| --- | --- | --- | --- |
| `databridge-be-secrets` | `DJANGO_SECRET_KEY` | Django secret key | |
| | `JWT_SIGNING_KEY` | signs console sessions (JWT) | |
| | `POSTGRES_PASSWORD` | DataBridge database, owner role (`be.config.POSTGRES_USER`) | |
| | `JOBS_DB_PASSWORD` | DataBridge database, role `jobs_rw` (record schemas only) | password in `AIRFLOW_CONN_DATABRIDGE_DB` |
| | `INTERNAL_SERVICE_TOKEN` | the jobs engine's token for `/internal/v1` | password in `AIRFLOW_CONN_DATABRIDGE_BACKEND` |
| | `FILE_STORE_SECRET_KEY` | file store user `databridge-be` (read-write on the bucket) | |
| | `AIRFLOW_PASSWORD` | Airflow user `databridge-be` (starts DAG runs) | `AIRFLOW_BACKEND_API_PASSWORD` |
| | `SEED_ADMIN_PASSWORD` | first Platform Admin (`be.config.SEED_ADMIN_EMAIL`); set only when the user is created | |
| | `SEED_OPERATOR_PASSWORD` | optional: first Operator (`be.config.SEED_OPERATOR_EMAIL`) | |
| | `SEED_READONLY_PASSWORD` | optional: a Read Only user | |
| `databridge-jobs-secrets` | `AIRFLOW_CONN_DATABRIDGE_BACKEND` | JSON connection to the backend's internal API | password = `INTERNAL_SERVICE_TOKEN` |
| | `AIRFLOW_CONN_DATABRIDGE_DB` | JSON connection to the DataBridge database as `jobs_rw` | password = `JOBS_DB_PASSWORD` |
| | `AIRFLOW_CONN_DATABRIDGE_FILESTORE` | JSON connection to the file store, user `databridge-jobs` (read only) | |
| | `AIRFLOW_CONN_NSIPA_REGISTRY` | JSON connection whose password is the **NSIPA Registry signature** | |
| | `AIRFLOW_BACKEND_API_PASSWORD` | Airflow user `databridge-be`, created by the migration Job | `AIRFLOW_PASSWORD` |
| | `AIRFLOW_ADMIN_PASSWORD` | Airflow UI admin (`airflow`), created by the migration Job | |
| | `AIRFLOW_CONN_DATABRIDGE_ALERT_WEBHOOK` | optional: JSON connection to an alert webhook, e.g. `{"conn_type": "http", "host": "https://alerts.example/hook", "password": "<bearer token or empty>"}`. Unset = no alert is sent (databridge-jobs `dags/common/alerts.py`) | |
| `databridge-airflow-metadata` | `connection` | `postgresql+psycopg://airflow:<password>@<host>:5432/airflow` (Airflow metadata database) | |
| `databridge-airflow-broker` | `connection` | `redis://:<password>@databridge-jobs-redis:6379/0` | password = `databridge-airflow-redis` |
| `databridge-airflow-redis` | `password` | Redis (Celery broker) password | |
| `databridge-airflow-fernet` | `fernet-key` | encrypts Airflow connections and variables at rest. Never change it after install without re-encrypting. | |
| `databridge-airflow-api-secret` | `api-secret-key` | Airflow 3 api-server secret key (the former webserver secret key) | |
| `databridge-airflow-jwt` | `jwt-secret` | signs Airflow's internal task tokens | |

Infrastructure Secrets, managed by the cluster: the TLS certificate (`route.tls.secretName`) and the image pull
Secret for ghcr.io (`global.imagePullSecrets`, `registry.secretName`).

**PII key:** DataBridge has no encryption key for personal data today. Duplicate keys are HMAC-ed with the batch ID
(comparable within one file only, never readable), masking on the review screens is display-only, and records are
protected by the database and file store's own access control and encryption at rest. If a field-encryption key is
added later, it goes in `databridge-be-secrets` and this table.

The file store users `databridge-be` (read-write on the bucket) and `databridge-jobs` (read only) must exist in the
file store with the policies from `databridge-be/docker/minio-init.sh`; the store's administrator creates them.
