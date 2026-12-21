"""End-to-end test of a DataBridge installation against the NSIPA Registry stub: upload, maker-checker, approve,
RECONCILED. Standard library only.

    python local/e2e.py FILE.xlsx [--base http://localhost:8088] [--stub http://localhost:18090]
                        [--users local/.generated/e2e.json] [--timeout 900]

Through the ingress: health, the console page and /config.js, the API at /api, /internal not routed. As the Operator:
upload the file and wait for Pending approval; the Operator may not approve. As the Platform Admin: the destination
must be the stub, then approve and wait for RECONCILED; every message ACCEPTED, the reconcile report balanced, and
the stub received each household exactly once. Passwords are read from --users and never printed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent


def http(method, url, token=None, body=None, raw=None, ctype=None, timeout=60):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", ctype or "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def js(b):
    return json.loads(b) if b and b[:1] in (b"{", b"[") else b


class Check:
    def __init__(self):
        self.failed = 0

    def __call__(self, ok: bool, what: str, detail: str = "") -> bool:
        print(f"  {'PASS' if ok else 'FAIL'}  {what}{(': ' + detail) if detail else ''}")
        self.failed += not ok
        return ok


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("file", type=Path)
    p.add_argument("--base", default="http://localhost:8088")
    p.add_argument("--stub", default="http://localhost:18090")
    p.add_argument("--users", type=Path, default=HERE / ".generated" / "e2e.json")
    p.add_argument("--timeout", type=float, default=900)
    a = p.parse_args()
    api = f"{a.base}/api/v1"
    users = json.loads(a.users.read_text(encoding="utf-8"))
    check = Check()
    started = time.time()

    print("Routing")
    check(http("GET", f"{api}/health/")[0] == 200, "GET /api/v1/health/ reaches the backend")
    s, b = http("GET", f"{a.base}/")
    check(s == 200 and b"<div id=\"app\"" in b, "GET / serves the console")
    s, b = http("GET", f"{a.base}/config.js")
    check(s == 200 and b"__DATABRIDGE_CONFIG__" in b, "GET /config.js serves the run-time settings", b.decode()[:120])
    check(http("POST", f"{a.base}/internal/v1/batches/", body={})[0] == 404, "/internal is not routed (404)")

    tokens = {}
    for who, u in users.items():
        s, b = http("POST", f"{api}/auth/login/", body={"email": u["email"], "password": u["password"]})
        check(s == 200, f"login as {who}")
        tokens[who] = js(b).get("access") if s == 200 else None
    if not all(tokens.values()):
        return 1

    print("Destination")
    s, b = http("GET", f"{api}/destinations/", tokens["admin"])
    rows = js(b).get("results", []) if s == 200 else []
    nsipa = [d for d in rows if d.get("connector_type") == "nsipa_registry"]
    endpoint = nsipa[0].get("endpoint") or "" if nsipa else ""
    if not check(endpoint.startswith("http://nsipa-stub:"), "NSIPA Registry destination is the local stub", endpoint):
        print("STOP: the destination is not the stub; nothing is approved.")
        return 1

    s, b = http("GET", f"{a.stub}/_stub/stats", timeout=10)
    before = js(b).get("households", 0) if s == 200 else None
    check(s == 200, "stub control API reachable", str(js(b))[:120])

    print("Upload as Operator")
    boundary = uuid.uuid4().hex
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"source\"\r\n\r\nnassco-nsr\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{a.file.name}\"\r\n"
            "Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n\r\n").encode()
    body = head + a.file.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    s, b = http("POST", f"{api}/uploads/", tokens["operator"], raw=body,
                ctype=f"multipart/form-data; boundary={boundary}", timeout=600)
    if not check(s == 201, "upload accepted", str(js(b))[:200]):
        return 1
    batch_id = js(b)["batch"]["id"]
    print(f"  batch {batch_id}")

    def wait(statuses, who="operator"):
        last = None
        while time.time() - started < a.timeout:
            s, b = http("GET", f"{api}/batches/{batch_id}/", tokens[who])
            st = js(b).get("status") if s == 200 else None
            if st != last:
                print(f"  {time.time() - started:6.1f}s  {st}")
                last = st
            if st in statuses:
                return js(b)
            time.sleep(2)
        return None

    batch = wait({"PENDING_APPROVAL", "REJECTED", "STOPPED"})
    if not check(bool(batch) and batch["status"] == "PENDING_APPROVAL", "batch reaches Pending approval"):
        return 1
    tf = (batch.get("stage_counts") or {}).get("transform", {})
    print(f"  {tf.get('valid_households')} households ready, {tf.get('valid_members')} people, {tf.get('held_households')} held")

    print("Maker-checker")
    s, _ = http("POST", f"{api}/approvals/{batch_id}/", tokens["operator"], body={"decision": "APPROVE"})
    check(s in (403, 409), "the Operator who uploaded cannot approve", f"HTTP {s}")

    print("Approve as Platform Admin")
    s, b = http("POST", f"{api}/approvals/{batch_id}/", tokens["admin"], body={"decision": "APPROVE"})
    if not check(s == 200, "approved", str(js(b))[:160]):
        return 1
    approved = time.time()
    batch = wait({"RECONCILED", "PARTIALLY_LOADED", "STOPPED"}, "admin")
    check(bool(batch) and batch["status"] == "RECONCILED", "batch RECONCILED",
          f"{time.time() - approved:.1f}s after approval" if batch else "timed out")
    rec = ((batch or {}).get("stage_counts") or {}).get("reconcile", {})
    print(f"  reconcile: {json.dumps(rec)}")
    check(rec.get("balanced") is True and rec.get("refused") == 0 and rec.get("pending") == 0
          and rec.get("loaded") == rec.get("received"), "reconcile report balanced: all loaded, 0 refused, 0 pending")

    s, b = http("GET", f"{api}/deliveries/?batch={batch_id}&page_size=100", tokens["admin"])
    dels = js(b).get("results", []) if s == 200 else []
    check(bool(dels) and all(d["status"] == "ACCEPTED" for d in dels), "every message ACCEPTED",
          ", ".join(f"{d['seq']}:{d['status']}" for d in dels))

    s, b = http("GET", f"{a.stub}/_stub/stats", timeout=10)
    after = js(b).get("households", 0) if s == 200 else None
    hh = tf.get("valid_households")
    if before is not None and after is not None:
        check(after - before == hh, "the stub received each household once", f"{after - before} of {hh}")
    s, b = http("GET", f"{a.stub}/_stub/duplicates", timeout=10)
    check(s == 200 and js(b) == [], "no duplicate at the stub")

    print(f"\n{'E2E PASSED' if not check.failed else f'E2E FAILED ({check.failed} check(s))'} in {time.time() - started:.0f}s")
    return 1 if check.failed else 0


if __name__ == "__main__":
    sys.exit(main())
