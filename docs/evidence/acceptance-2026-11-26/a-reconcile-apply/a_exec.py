#!/usr/bin/env python3
"""A: execute the owner-authorised reconciliation plan, then cancel dec2d775 / f50ae267 through the manual API.
Tokens are read from /opt/ghosttrace/.env inside this process; they are never printed or written."""
import json
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

DIGEST = "sha256:b3a17d4c4b1de47954440344d73bab6d0be6153b3f8106ad29e4587695127902"
API = "http://127.0.0.1:8080/api/v1"
OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
MANUAL = {
    "dec2d775": ("4d2184bd", "3 of its 9 alerts", "b5facc1f, edd25396 (get_order closed by track_shipping) and ccb85be0 (caller alert closed by the order-mcp server span)"),
    "f50ae267": ("97fbdfed", "2 of its 8 alerts", "bbd2fa32 and 2aba1854 (caller alerts closed by the order-mcp server span)"),
}
log_lines = []


def log(msg):
    line = f"{datetime.now(UTC).isoformat()} {msg}"
    print(line, flush=True)
    log_lines.append(line)
    (OUT / "a-exec.log").write_text("\n".join(log_lines) + "\n")


env = {}
for line in Path("/opt/ghosttrace/.env").read_text().splitlines():
    if "=" in line and not line.lstrip().startswith("#"):
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
grants = {g.split(":", 2)[0]: g.split(":", 2) for g in env["GHOSTTRACE_TOKENS"].split(",") if g.strip()}
assert "admin" in grants[("admin")][1].split("|") and "operator" in grants["operator"][1].split("|")
TOK = {"admin": grants["admin"][2], "operator": grants["operator"][2]}


def call(who, method, path, body=None, key=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + TOK[who])
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Idempotency-Key", key)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            status, text = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read().decode()
    for t in TOK.values():
        assert t not in text
    return status, json.loads(text) if text else None


def save(name, obj):
    (OUT / name).write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str) + "\n")


def audit_seq():
    pg = subprocess.run(["docker", "ps", "-qf", "name=ghosttrace-postgres-1"], capture_output=True, text=True).stdout.strip()
    return int(subprocess.run(["docker", "exec", pg, "psql", "-qAt", "-U", "ghosttrace", "-d", "ghosttrace", "-c",
                               "SELECT max(seq) FROM audit_events"], capture_output=True, text=True).stdout.strip())


seq0 = audit_seq()
log(f"audit seq before: {seq0}")
st, plan = call("operator", "GET", "/reconciliation/incidents")
save("plan-before.json", plan)
log(f"plan before: HTTP {st} digest {plan['plan_digest']} counts {plan['counts']}")
if st != 200 or plan["plan_digest"] != DIGEST:
    log("STOP: the plan changed since the owner reviewed it; nothing written")
    sys.exit(1)
st, applied = call("admin", "POST", "/reconciliation/incidents:apply", {"plan_digest": DIGEST},
                   key=f"a-reconcile-20261126-{secrets.token_hex(4)}")
save("apply-response.json", applied)
log(f"apply: HTTP {st}; incidents {len((applied or {}).get('incidents', []))}, patches {len((applied or {}).get('patches', []))}")
if st != 200:
    log("STOP: apply refused")
    sys.exit(1)
st, after = call("operator", "GET", "/reconciliation/incidents")
save("plan-after-apply.json", after)
log(f"plan after apply: digest {after['plan_digest']} counts {after['counts']} remaining {[i['incident_id'][:8] + ':' + i['klass'] for i in after['incidents']]}")

for prefix, (exp, share, which) in MANUAL.items():
    inc = next(i for i in after["incidents"] if i["incident_id"].startswith(prefix))
    st, cur = call("operator", "GET", f"/incidents/{inc['incident_id']}")
    log(f"{prefix}: before workflow={cur['workflow_status']} state={cur['state']} row_version={cur['row_version']}")
    reason = (f"owner decision 2026-11-26 (reconciliation, option b): the recorded recovery evidence does not qualify: {share} "
              f"were closed on 2026-11-23 09:59:43 by event 1c8ae048, a success of another tool or another service "
              f"({which}), before the ADR-0017 fix; the GT-F002 experiment {exp} was restored with verified, attested "
              f"evidence; the repair is no longer needed. Not resolved: no qualifying recovery. "
              f"Audit: docs/evidence/acceptance-2026-11-26/a-reconcile-audit/")
    st, res = call("operator", "POST", f"/incidents/{inc['incident_id']}/transitions",
                   {"to_status": "cancelled", "reason": reason, "expected_version": cur["row_version"]})
    save(f"cancel-{prefix}.json", {"status": st, "request_reason": reason, "response": res})
    log(f"{prefix}: cancel HTTP {st} -> workflow={(res or {}).get('workflow_status')} row_version={(res or {}).get('row_version')}")
    if st != 200:
        log(f"{prefix}: manual cancel refused ({res}); left as is")

st, final = call("operator", "GET", "/reconciliation/incidents")
save("plan-final.json", final)
log(f"plan final: counts {final['counts']} incidents {len(final['incidents'])} patches {len(final['patches'])}")
st, integ = call("operator", "GET", "/audit/integrity")
save("audit-integrity.json", integ)
log(f"audit integrity: HTTP {st} {integ}")
log(f"audit seq after: {audit_seq()} (before {seq0})")
