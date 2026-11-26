#!/usr/bin/env bash
# B / R12, owner-authorised 2026-11-26: one real GET /health to support-agent; existing recovery rule and gate decide.
set -u
TS=$(date -u +%Y%m%dT%H%M%SZ)
OUT=/var/lib/ghosttrace-evidence/r12-$TS; mkdir -p "$OUT"; chmod 700 "$OUT"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$OUT/r12.log"; }
PG=$(docker ps -qf name=ghosttrace-postgres-1)
ro() { docker exec "$PG" psql -qAt -v ON_ERROR_STOP=1 -U ghosttrace -d ghosttrace -c "BEGIN TRANSACTION READ ONLY; $1; COMMIT;"; }
U=$(id -u ghosttrace-runner)
LAB=(sudo -u ghosttrace-runner env XDG_RUNTIME_DIR=/run/user/$U DOCKER_HOST=unix:///run/user/$U/docker.sock docker)

log "precheck"
ro "SELECT count(*) FROM lab_experiments WHERE status NOT IN ('restored','failed','cancelled')" | tee "$OUT/live-experiments.txt"
[ "$(cat "$OUT/live-experiments.txt")" = 0 ] || { log "STOP: live experiment"; exit 1; }
"${LAB[@]}" ps --filter name=ghosttrace-lab-support-agent-1 --format '{{.Names}} {{.Status}}' | tee -a "$OUT/r12.log"
log "support-agent model settings present (names only): $("${LAB[@]}" exec ghosttrace-lab-support-agent-1 env | grep -o '^SUPPORT_MODEL_[A-Z_]*' | sort | tr '\n' ' ')"
ro "SELECT state || '|' || coalesce(ends_at::text,'') || '|' || annotations::text FROM alerts WHERE id='9c5687b7-1359-4c4d-8a71-988c3fa10d2e'" | tee "$OUT/alert-before.txt"
ro "SELECT state || '|' || workflow_status || '|' || row_version FROM incidents WHERE id='e26ca776-5468-4d2a-a317-bf0ebe47896b'" | tee "$OUT/incident-before.txt"
SEQ0=$(ro "SELECT max(seq) FROM audit_events"); echo "$SEQ0" > "$OUT/audit-seq-before.txt"

T0=$(date -u +%FT%T.%NZ); echo "$T0" > "$OUT/request-at.txt"
log "GET http://support-agent:8103/health from a one-off container (lab-internal, uid 10001, cap-drop ALL, read-only, no credentials)"
"${LAB[@]}" run --rm --network ghosttrace-lab_lab-internal --user 10001:10001 --cap-drop ALL --read-only \
  ghosttrace-lab/order-api:current python -c "
import json, urllib.request, urllib.error
try:
    r = urllib.request.urlopen('http://support-agent:8103/health', timeout=10); print(r.status, r.read()[:300].decode())
except urllib.error.HTTPError as e:
    print(e.code, e.read()[:300].decode())
" 2>&1 | tee "$OUT/response.txt"
log "response: $(cat "$OUT/response.txt")"

log "waiting for the span, the alert rule and the recovery gate (read-only polling, up to 6 min)"
for i in $(seq 1 36); do
  A=$(ro "SELECT state FROM alerts WHERE id='9c5687b7-1359-4c4d-8a71-988c3fa10d2e'")
  I=$(ro "SELECT state || '/' || workflow_status FROM incidents WHERE id='e26ca776-5468-4d2a-a317-bf0ebe47896b'")
  echo "$(date -u +%T) alert=$A incident=$I" >> "$OUT/poll.txt"
  [ "$I" = "resolved/resolved" ] && break
  sleep 10
done
log "final: alert=$A incident=$I"
ro "SELECT id || '|' || type || '|' || occurred_at || '|' || coalesce(payload->>'http_status','') || '|' || coalesce(payload->>'span_kind','') || '|' || coalesce(trace_id,'')
    FROM events WHERE service='support-agent' AND payload->>'url_path'='/health' AND occurred_at > '$T0'::timestamptz - interval '5 seconds' ORDER BY occurred_at" | tee "$OUT/health-spans.txt"
ro "SELECT state || '|' || coalesce(ends_at::text,'') || '|' || annotations::text FROM alerts WHERE id='9c5687b7-1359-4c4d-8a71-988c3fa10d2e'" | tee "$OUT/alert-after.txt"
ro "SELECT state || '|' || workflow_status || '|' || row_version || '|' || coalesce(resolved_at::text,'') FROM incidents WHERE id='e26ca776-5468-4d2a-a317-bf0ebe47896b'" | tee "$OUT/incident-after.txt"
ro "SELECT from_status || '|' || to_status || '|' || actor_id || '|' || created_at || '|' || reason || '|' || basis::text FROM incident_transitions WHERE incident_id='e26ca776-5468-4d2a-a317-bf0ebe47896b' ORDER BY created_at" | tee "$OUT/transitions.txt"
ro "SELECT seq || '|' || actor_id || '|' || action || '|' || entity_id || '|' || coalesce(decision,'') FROM audit_events WHERE seq > $SEQ0 ORDER BY seq" | tee "$OUT/audit-new.txt"
ro "SELECT count(*) FROM alerts WHERE rule_id='R12' AND starts_at > '$T0'::timestamptz" | tee "$OUT/new-r12-alerts.txt"
docker exec ghosttrace-api-1 python -c '
import asyncio
from ghosttrace.audit import chain
from ghosttrace.db.session import get_sessionmaker
async def m():
    async with get_sessionmaker()() as s:
        r = await chain.verify(s); print(r["ok"], r["total"], r.get("tampered_at"))
asyncio.run(m())' | tee "$OUT/chain.txt"
log "done; evidence $OUT"
tar -C "$OUT" -cf /tmp/gt-r12-evidence.tar .
