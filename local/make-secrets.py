"""Random secrets for the local kind test, in the layout of secrets/secrets.example.yaml.

    python local/make-secrets.py        writes local/.generated/secrets.yaml and local/.generated/e2e.json

Both files are git-ignored and stay on this machine. Values are random and made once: a re-run keeps the existing
ones (the local database already holds the passwords). The NSIPA signature is a random value that only the local
stub knows; it is never a real signature. Nothing is printed.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / ".generated"
STATE = OUT / "values.json"
NAMES = ["POSTGRES_PASSWORD", "APP_DB_PASSWORD", "AIRFLOW_DB_PASSWORD", "MINIO_ROOT_PASSWORD", "FILE_STORE_SECRET_KEY",
         "FILE_STORE_JOBS_SECRET_KEY", "NSIPA_SIGNATURE", "DJANGO_SECRET_KEY", "JWT_SIGNING_KEY", "JOBS_DB_PASSWORD",
         "INTERNAL_SERVICE_TOKEN", "AIRFLOW_API_PASSWORD", "AIRFLOW_ADMIN_PASSWORD", "SEED_ADMIN_PASSWORD",
         "SEED_OPERATOR_PASSWORD", "REDIS_PASSWORD", "AIRFLOW_API_SECRET_KEY", "AIRFLOW_JWT_SECRET"]


def secret(name: str, data: dict) -> str:
    lines = [f"apiVersion: v1\nkind: Secret\nmetadata:\n  name: {name}\ntype: Opaque\nstringData:"]
    lines += [f"  {k}: {json.dumps(v)}" for k, v in data.items()]
    return "\n".join(lines)


def main() -> int:
    OUT.mkdir(exist_ok=True)
    v = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    for n in NAMES:
        v.setdefault(n, secrets.token_urlsafe(32))
    v.setdefault("FERNET_KEY", base64.urlsafe_b64encode(os.urandom(32)).decode())
    STATE.write_text(json.dumps(v, indent=1), encoding="utf-8")

    conn = lambda d: json.dumps(d, separators=(", ", ": "))  # noqa: E731
    docs = [
        secret("local-infra", {
            "POSTGRES_PASSWORD": v["POSTGRES_PASSWORD"], "APP_DB_PASSWORD": v["APP_DB_PASSWORD"],
            "AIRFLOW_DB_PASSWORD": v["AIRFLOW_DB_PASSWORD"], "MINIO_ROOT_USER": "databridge",
            "MINIO_ROOT_PASSWORD": v["MINIO_ROOT_PASSWORD"], "FILE_STORE_SECRET_KEY": v["FILE_STORE_SECRET_KEY"],
            "FILE_STORE_JOBS_SECRET_KEY": v["FILE_STORE_JOBS_SECRET_KEY"], "NSIPA_STUB_SIGNATURE": v["NSIPA_SIGNATURE"]}),
        secret("databridge-be-secrets", {
            "DJANGO_SECRET_KEY": v["DJANGO_SECRET_KEY"], "JWT_SIGNING_KEY": v["JWT_SIGNING_KEY"],
            "POSTGRES_PASSWORD": v["APP_DB_PASSWORD"], "JOBS_DB_PASSWORD": v["JOBS_DB_PASSWORD"],
            "INTERNAL_SERVICE_TOKEN": v["INTERNAL_SERVICE_TOKEN"], "FILE_STORE_SECRET_KEY": v["FILE_STORE_SECRET_KEY"],
            "AIRFLOW_PASSWORD": v["AIRFLOW_API_PASSWORD"], "SEED_ADMIN_PASSWORD": v["SEED_ADMIN_PASSWORD"],
            "SEED_OPERATOR_PASSWORD": v["SEED_OPERATOR_PASSWORD"]}),
        secret("databridge-jobs-secrets", {
            "AIRFLOW_CONN_DATABRIDGE_BACKEND": conn({"conn_type": "http", "host": "databridge-be", "port": 8000,
                                                     "password": v["INTERNAL_SERVICE_TOKEN"],
                                                     "extra": {"scheme": "http", "base_path": "/internal/v1"}}),
            "AIRFLOW_CONN_DATABRIDGE_DB": conn({"conn_type": "postgres", "host": "postgres", "port": 5432,
                                                "schema": "databridge", "login": "jobs_rw",
                                                "password": v["JOBS_DB_PASSWORD"],
                                                "extra": {"pool_size": 2, "max_overflow": 2, "connect_timeout": 10}}),
            "AIRFLOW_CONN_DATABRIDGE_FILESTORE": conn({"conn_type": "aws", "login": "databridge-jobs",
                                                       "password": v["FILE_STORE_JOBS_SECRET_KEY"],
                                                       "extra": {"endpoint_url": "http://minio:9000",
                                                                 "bucket": "databridge-uploads",
                                                                 "region_name": "us-east-1", "connect_timeout": 5,
                                                                 "read_timeout": 60, "retries": 3}}),
            "AIRFLOW_CONN_NSIPA_REGISTRY": conn({"conn_type": "http", "password": v["NSIPA_SIGNATURE"]}),
            "AIRFLOW_BACKEND_API_PASSWORD": v["AIRFLOW_API_PASSWORD"],
            "AIRFLOW_ADMIN_PASSWORD": v["AIRFLOW_ADMIN_PASSWORD"]}),
        secret("databridge-airflow-metadata", {
            "connection": f"postgresql+psycopg://airflow:{v['AIRFLOW_DB_PASSWORD']}@postgres:5432/airflow"}),
        secret("databridge-airflow-redis", {"password": v["REDIS_PASSWORD"]}),
        secret("databridge-airflow-broker", {"connection": f"redis://:{v['REDIS_PASSWORD']}@databridge-jobs-redis:6379/0"}),
        secret("databridge-airflow-fernet", {"fernet-key": v["FERNET_KEY"]}),
        secret("databridge-airflow-api-secret", {"api-secret-key": v["AIRFLOW_API_SECRET_KEY"]}),
        secret("databridge-airflow-jwt", {"jwt-secret": v["AIRFLOW_JWT_SECRET"]}),
    ]
    (OUT / "secrets.yaml").write_text("\n---\n".join(docs) + "\n", encoding="utf-8")
    (OUT / "e2e.json").write_text(json.dumps({
        "operator": {"email": "operator@databridge.local", "password": v["SEED_OPERATOR_PASSWORD"]},
        "admin": {"email": "admin@databridge.local", "password": v["SEED_ADMIN_PASSWORD"]},
    }), encoding="utf-8")
    print(f"wrote {OUT / 'secrets.yaml'} and {OUT / 'e2e.json'} (git-ignored)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
