"""Every Secret a real environment needs, with random values, written OUTSIDE this repository.

    python3 scripts/make-secrets.py --out ~/databridge-secrets/dpiforall

Writes, in --out (created with mode 700; files 600):
    values.json                      the generated values (kept: a re-run reuses them, so passwords never drift)
    <db-namespace>.secrets.yaml      databridge-db-init: the three database passwords, for charts/databridge-db-init
    <namespace>.secrets.yaml         databridge-be-secrets, databridge-jobs-secrets, databridge-minio and the
                                     databridge-airflow-* Secrets
Nothing is applied to a cluster and no value is printed. Apply with
    kubectl -n <db-namespace> apply -f <out>/<db-namespace>.secrets.yaml
    kubectl -n <namespace> apply -f <out>/<namespace>.secrets.yaml

The NSIPA Registry signature is not generated: set NSIPA_SIGNATURE in the environment when running this, or the
connection gets CHANGE_ME_NSIPA_SIGNATURE (no send can succeed until it is replaced). Host and name defaults are the
dpiforall ones (environments/dpiforall/values.yaml); keep the two in step.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GENERATED = ["APP_DB_PASSWORD", "JOBS_DB_PASSWORD", "AIRFLOW_DB_PASSWORD", "DJANGO_SECRET_KEY", "JWT_SIGNING_KEY",
             "INTERNAL_SERVICE_TOKEN", "AIRFLOW_API_PASSWORD", "AIRFLOW_ADMIN_PASSWORD", "SEED_ADMIN_PASSWORD",
             "SEED_OPERATOR_PASSWORD", "REDIS_PASSWORD", "AIRFLOW_API_SECRET_KEY", "AIRFLOW_JWT_SECRET",
             "MINIO_ROOT_PASSWORD", "FILE_STORE_SECRET_KEY", "FILE_STORE_JOBS_SECRET_KEY"]


def secret(name: str, data: dict) -> str:
    lines = [f"apiVersion: v1\nkind: Secret\nmetadata:\n  name: {name}\ntype: Opaque\nstringData:"]
    lines += [f"  {k}: {json.dumps(v)}" for k, v in data.items()]
    return "\n".join(lines)


def write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, 0o600)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True, help="folder outside this repository")
    p.add_argument("--namespace", default="cct-databridge")
    p.add_argument("--db-namespace", default="openg2p", help="namespace of the PostgreSQL (databridge-db-init)")
    p.add_argument("--pg-host", default="commons-postgresql.openg2p.svc.cluster.local")
    p.add_argument("--pg-port", type=int, default=5432)
    p.add_argument("--app-db", default="databridge")
    p.add_argument("--jobs-role", default="databridge_jobs")
    p.add_argument("--airflow-db", default="databridge_airflow")
    p.add_argument("--airflow-user", default="databridge_airflow")
    p.add_argument("--minio-endpoint", default="http://databridge-minio:9000")
    p.add_argument("--bucket", default="databridge-uploads")
    p.add_argument("--be-release", default="databridge-be")
    p.add_argument("--jobs-release", default="databridge-jobs")
    a = p.parse_args()

    out = Path(a.out).expanduser().resolve()
    if out == REPO or REPO in out.parents:
        print("refused: --out must be outside the repository (secrets are never committed)", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)

    state = out / "values.json"
    v = json.loads(state.read_text(encoding="utf-8")) if state.exists() else {}
    for n in GENERATED:
        v.setdefault(n, secrets.token_urlsafe(32))     # URL-safe: no quoting needed in connection URLs
    v.setdefault("FERNET_KEY", base64.urlsafe_b64encode(os.urandom(32)).decode())
    write_private(state, json.dumps(v, indent=1))

    nsipa = os.environ.get("NSIPA_SIGNATURE", "").strip() or "CHANGE_ME_NSIPA_SIGNATURE"
    conn = lambda d: json.dumps(d, separators=(", ", ": "))  # noqa: E731

    db_init = secret("databridge-db-init", {
        "app-password": v["APP_DB_PASSWORD"], "jobs-password": v["JOBS_DB_PASSWORD"],
        "airflow-password": v["AIRFLOW_DB_PASSWORD"]})

    app = [
        secret("databridge-be-secrets", {
            "DJANGO_SECRET_KEY": v["DJANGO_SECRET_KEY"], "JWT_SIGNING_KEY": v["JWT_SIGNING_KEY"],
            "POSTGRES_PASSWORD": v["APP_DB_PASSWORD"], "JOBS_DB_PASSWORD": v["JOBS_DB_PASSWORD"],
            "INTERNAL_SERVICE_TOKEN": v["INTERNAL_SERVICE_TOKEN"], "FILE_STORE_SECRET_KEY": v["FILE_STORE_SECRET_KEY"],
            "AIRFLOW_PASSWORD": v["AIRFLOW_API_PASSWORD"], "SEED_ADMIN_PASSWORD": v["SEED_ADMIN_PASSWORD"],
            "SEED_OPERATOR_PASSWORD": v["SEED_OPERATOR_PASSWORD"]}),
        secret("databridge-jobs-secrets", {
            "AIRFLOW_CONN_DATABRIDGE_BACKEND": conn({
                "conn_type": "http", "host": a.be_release, "port": 8000, "password": v["INTERNAL_SERVICE_TOKEN"],
                "extra": {"scheme": "http", "base_path": "/internal/v1"}}),
            "AIRFLOW_CONN_DATABRIDGE_DB": conn({
                "conn_type": "postgres", "host": a.pg_host, "port": a.pg_port, "schema": a.app_db,
                "login": a.jobs_role, "password": v["JOBS_DB_PASSWORD"],
                "extra": {"pool_size": 2, "max_overflow": 2, "connect_timeout": 10}}),
            "AIRFLOW_CONN_DATABRIDGE_FILESTORE": conn({
                "conn_type": "aws", "login": "databridge-jobs", "password": v["FILE_STORE_JOBS_SECRET_KEY"],
                "extra": {"endpoint_url": a.minio_endpoint, "bucket": a.bucket, "region_name": "us-east-1",
                          "connect_timeout": 5, "read_timeout": 60, "retries": 3}}),
            "AIRFLOW_CONN_NSIPA_REGISTRY": conn({"conn_type": "http", "password": nsipa}),
            "AIRFLOW_BACKEND_API_PASSWORD": v["AIRFLOW_API_PASSWORD"],
            "AIRFLOW_ADMIN_PASSWORD": v["AIRFLOW_ADMIN_PASSWORD"]}),
        secret("databridge-minio", {
            "root-user": "databridge-admin", "root-password": v["MINIO_ROOT_PASSWORD"],
            "be-secret-key": v["FILE_STORE_SECRET_KEY"], "jobs-secret-key": v["FILE_STORE_JOBS_SECRET_KEY"]}),
        secret("databridge-airflow-metadata", {
            "connection": f"postgresql+psycopg://{a.airflow_user}:{v['AIRFLOW_DB_PASSWORD']}@{a.pg_host}:{a.pg_port}/{a.airflow_db}"}),
        secret("databridge-airflow-redis", {"password": v["REDIS_PASSWORD"]}),
        secret("databridge-airflow-broker", {
            "connection": f"redis://:{v['REDIS_PASSWORD']}@{a.jobs_release}-redis:6379/0"}),
        secret("databridge-airflow-fernet", {"fernet-key": v["FERNET_KEY"]}),
        secret("databridge-airflow-api-secret", {"api-secret-key": v["AIRFLOW_API_SECRET_KEY"]}),
        secret("databridge-airflow-jwt", {"jwt-secret": v["AIRFLOW_JWT_SECRET"]}),
    ]

    write_private(out / f"{a.db_namespace}.secrets.yaml", db_init + "\n")
    write_private(out / f"{a.namespace}.secrets.yaml", "\n---\n".join(app) + "\n")
    print(f"wrote {out}/{a.db_namespace}.secrets.yaml (databridge-db-init)")
    print(f"wrote {out}/{a.namespace}.secrets.yaml ({len(app)} Secrets)")
    print(f"kept the values in {out}/values.json (mode 600): back this folder up in the team's secret store")
    if nsipa.startswith("CHANGE_ME"):
        print("note: NSIPA_SIGNATURE was not set: AIRFLOW_CONN_NSIPA_REGISTRY holds a placeholder")
    return 0


if __name__ == "__main__":
    sys.exit(main())
