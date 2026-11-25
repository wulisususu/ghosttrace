#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
# RL-04 D2 operator script for the lab host (single-VM layout, docs/runbooks/remote-lab.md).
# Run ONLY with the owner's D2 authorization, from /opt/ghosttrace, as the deploy user.
#
#   run_lab.sh preflight          read-only: idle check, resources, ports, existing state
#   run_lab.sh prepare SRC.tar    unpack LayerTrace 2c50073 into $R, generate 0600 secrets
#   run_lab.sh build              docker build LayerTrace's own Dockerfile.control-plane
#   run_lab.sh up                 start compose project layertrace-rl04 (no published ports)
#   run_lab.sh gt-env tokens|full back up .env (once), add the temporary rl04 operator token
#                                 (tokens) and the LAYERTRACE_* settings (full); recreate api+worker
#   run_lab.sh gt-env-restore     put the backed-up .env back (sha256 checked); recreate api+worker
#   run_lab.sh link               attach the GhostTrace api container to the rl04 network
#   run_lab.sh lt-stop | lt-start | lt-start-alt   acceptance hooks (control plane only)
#   run_lab.sh check-426          plaintext from outside the allow-list must get HTTP 426
#   run_lab.sh gt-sql             SQL from stdin against the GhostTrace database (read-only use)
#   run_lab.sh down               unlink, remove the compose project, its volume, image and $R
set -euo pipefail

GT=/opt/ghosttrace
R=/opt/layertrace-rl04
COMPOSE_LT=(docker compose -p layertrace-rl04 --env-file "$R/rl04.env" -f "$GT/scripts/layertrace_live/compose.rl04.yaml")
COMPOSE_GT=(docker compose --env-file "$GT/.env" -f "$GT/deploy/compose.yaml" -f /etc/ghosttrace/compose.override.yaml)
NET=layertrace-rl04_rl04
LT_IP=172.30.250.10
API=ghosttrace-api-1

secret() { [ -f "$R/$1" ] || (umask 077; openssl rand -hex 24 > "$R/$1"); }
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/operations.log"; }

wait_lt() {
  for _ in $(seq 1 90); do
    curl -fsS -o /dev/null "http://$LT_IP:8000/healthz" && return 0; sleep 2
  done
  echo "layertrace control plane not healthy" >&2; return 1
}

gt_recreate() {
  (cd "$GT" && "${COMPOSE_GT[@]}" up -d api worker)
  for _ in $(seq 1 60); do curl -fsS -o /dev/null http://127.0.0.1:8080/health/ready && break; sleep 2; done
  local listeners; listeners=$(ss -ltn | awk '{print $4}' | grep -c ':8080$' || true)
  log "api/worker recreated; 8080 listeners=$listeners"
  [ "$listeners" -ge 2 ] || { echo "expected 127.0.0.1:8080 AND <internal IP>:8080 (runbook §2)" >&2; return 1; }
}

case "${1:-}" in
  preflight)
    echo "--- idle (must be 0 / 0)"
    docker exec "$(docker ps -qf name=ghosttrace-postgres-1)" psql -qAt -U ghosttrace -d ghosttrace -c \
      "BEGIN TRANSACTION READ ONLY;
       SELECT 'live_experiments', count(*) FROM lab_experiments WHERE status NOT IN ('restored','failed','cancelled');
       SELECT 'unfinished_jobs', count(*) FROM jobs WHERE status IN ('queued','leased','running');
       COMMIT;"
    echo "--- resources"; free -m | head -2; df -h / | tail -1
    echo "--- state"; docker ps -a --filter label=com.docker.compose.project=layertrace-rl04 -q | wc -l
    docker network ls --format '{{.Name}} {{.Driver}}'; ls -ld "$R" 2>/dev/null || echo "$R absent"
    grep -E '^LAYERTRACE_' "$GT/.env" | cut -d= -f1; sha256sum "$GT/.env"
    ss -ltn | awk '{print $4}' | grep ':8080$'
    ;;
  prepare)
    install -d -m 700 "$R" "$R/src"
    tar -x -C "$R/src" -f "${2:?SRC.tar}"
    sha256sum "$2" | tee "$R/src.sha256"
    for f in lt-token lt-token-alt lt-pg.pw gt-rl04-token; do secret "$f"; done
    (umask 077; printf 'RL04_PG_PASSWORD=%s\nRL04_LT_TOKEN=%s\n' "$(cat "$R/lt-pg.pw")" "$(cat "$R/lt-token")" > "$R/rl04.env")
    log "prepared $R"
    ;;
  build)
    docker build -q -t layertrace-control-plane:rl04 -f "$R/src/deploy/Dockerfile.control-plane" "$R/src" | tee -a "$R/operations.log"
    ;;
  up)
    "${COMPOSE_LT[@]}" up -d --pull missing
    wait_lt; log "layertrace-rl04 up"
    ;;
  link)
    docker network inspect "$NET" -f '{{range .Containers}}{{.Name}} {{end}}' | grep -qw "$API" \
      || docker network connect "$NET" "$API"
    log "api linked to $NET"
    ;;
  gt-env)
    mode="${2:?tokens|full}"
    [ -f "$GT/.env.rl04-backup" ] || { cp -p "$GT/.env" "$GT/.env.rl04-backup"; sha256sum "$GT/.env" | awk '{print $1}' > "$R/env.sha256"; log ".env backed up sha256=$(cat "$R/env.sha256")"; }
    python3 - "$GT/.env.rl04-backup" "$GT/.env" "$mode" "$R" <<'EOF'
import os
import sys
from pathlib import Path

backup, target, mode, r = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
lines = backup.read_text().splitlines()
operator = (r / "gt-rl04-token").read_text().strip()
out, seen = [], set()
for line in lines:
    key = line.split("=", 1)[0] if "=" in line and not line.lstrip().startswith("#") else None
    if key == "GHOSTTRACE_TOKENS":
        line = f"{line},rl04-operator:viewer|operator:{operator}"
    if mode == "full" and key and key.startswith("LAYERTRACE_"):
        seen.add(key)
        continue  # replaced below
    out.append(line)
if mode == "full":
    out += ["LAYERTRACE_ENABLED=true", "LAYERTRACE_BASE_URL=http://layertrace-rl04:8000",
            f"LAYERTRACE_TOKEN={(r / 'lt-token').read_text().strip()}", "LAYERTRACE_PAGE_SIZE=10"]
tmp = target.with_suffix(".rl04-tmp")
tmp.write_text("\n".join(out) + "\n")
os.chmod(tmp, backup.stat().st_mode & 0o777)
os.replace(tmp, target)
print(f".env written for mode={mode}; replaced keys: {sorted(seen)}")
EOF
    log "gt-env $mode applied"
    gt_recreate
    if [ "$mode" = full ]; then "$0" link; fi
    ;;
  gt-env-restore)
    cp -p "$GT/.env.rl04-backup" "$GT/.env"
    now=$(sha256sum "$GT/.env" | awk '{print $1}')
    [ "$now" = "$(cat "$R/env.sha256")" ] || { echo ".env sha256 mismatch after restore" >&2; exit 1; }
    log ".env restored sha256=$now"
    gt_recreate
    rm -f "$GT/.env.rl04-backup"
    ;;
  lt-stop) "${COMPOSE_LT[@]}" stop control-plane; log "control plane stopped" ;;
  lt-start) "${COMPOSE_LT[@]}" up -d --no-deps --force-recreate control-plane; wait_lt; log "control plane started (configured token)" ;;
  lt-start-alt)
    RL04_LT_TOKEN="$(cat "$R/lt-token-alt")" "${COMPOSE_LT[@]}" up -d --no-deps --force-recreate control-plane
    wait_lt; log "control plane started (rotated token)"
    ;;
  check-426)
    # Allow plaintext only from the bridge gateway, request from another address in the /28, expect 426.
    RL04_PLAINTEXT_CIDRS=172.30.250.1/32 "${COMPOSE_LT[@]}" up -d --no-deps --force-recreate control-plane; wait_lt
    code=$(docker run --rm --network "$NET" --ip 172.30.250.14 --entrypoint python layertrace-control-plane:rl04 -c \
      'import urllib.request, urllib.error
try: print(urllib.request.urlopen("http://layertrace-rl04:8000/api/v1/status", timeout=5).status)
except urllib.error.HTTPError as e: print(e.code)')
    log "426 check: request from 172.30.250.14 with allow-list 172.30.250.1/32 -> HTTP $code"
    "${COMPOSE_LT[@]}" up -d --no-deps --force-recreate control-plane; wait_lt
    [ "$code" = 426 ]
    ;;
  gt-sql) docker exec -i "$(docker ps -qf name=ghosttrace-postgres-1)" psql -qAt -v ON_ERROR_STOP=1 -U ghosttrace -d ghosttrace ;;
  down)
    docker network disconnect "$NET" "$API" 2>/dev/null || true
    "${COMPOSE_LT[@]}" down -v --remove-orphans
    docker image rm layertrace-control-plane:rl04 >/dev/null 2>&1 || true
    log "layertrace-rl04 removed"
    cp "$R/operations.log" "/tmp/rl04-operations.log" 2>/dev/null || true
    rm -rf "$R"
    ;;
  *) sed -n '2,20p' "$0"; exit 2 ;;
esac
