#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
# RL-04 D1 rehearsal environment (no Docker, never touches the lab host).
#
# Starts, on 127.0.0.1 only:
#   * LayerTrace (copy of the read-only mirror, own venv, own PostgreSQL 16 container
#     from LayerTrace's pinned image, control plane + worker, MODE=replay, a Prometheus
#     stub that reports no alerts);
#   * GhostTrace from this checkout (GHOSTTRACE_ENV=production, own pgserver cluster on a
#     unix socket inside $S, API + worker).
# Tokens and the database password are random, live only in 0600 files under $S and are
# never passed on a command line.
#
#   run_local.sh up            build + start everything (GhostTrace with LayerTrace off)
#   run_local.sh gt on|off     restart GhostTrace with LAYERTRACE_ENABLED=true|false
#   run_local.sh lt-stop       stop the LayerTrace control plane (worker keeps running)
#   run_local.sh lt-start      start the control plane with the configured token
#   run_local.sh lt-start-alt  restart the control plane accepting only a different token
#   run_local.sh gt-sql        run SQL from stdin against the GhostTrace database (psql -qAt)
#   run_local.sh down          stop everything and remove $S
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
S="${RL04_STATE:-$ROOT/var/rl04}"
LT_MIRROR="${LAYERTRACE_SRC:-/opt/projects/ghosttrace/LayerTrace}"
LT_PORT=58000 GT_PORT=58091 PROM_PORT=59090
PY="$ROOT/.venv/bin/python"

pgbin() { "$PY" -c 'import pathlib, pgserver; print(pathlib.Path(pgserver.__file__).parent / "pginstall" / "bin")'; }
secret() { [ -f "$S/$1" ] || (umask 077; openssl rand -hex 24 > "$S/$1"); }
alive() { [ -f "$S/$1.pid" ] && kill -0 "$(cat "$S/$1.pid")" 2>/dev/null; }
stop() {
  if alive "$1"; then
    kill "$(cat "$S/$1.pid")"
    for _ in $(seq 1 30); do alive "$1" || break; sleep 0.5; done
  fi
  rm -f "$S/$1.pid"
}
wait_http() { for _ in $(seq 1 60); do curl -fsS -o /dev/null "$1" && return 0; sleep 1; done; echo "timeout: $1" >&2; return 1; }

# PostgreSQL 16 via pgserver (handles running as root like the test suite); unix socket only, no TCP listener.
pg_up() {  # name db
  "$PY" - "$S/pg-$1" "$2" <<'EOF'
import sys

import pgserver

server = pgserver.get_server(sys.argv[1], cleanup_mode=None)  # keeps running after this helper exits
if "1 row" not in server.psql(f"SELECT 1 FROM pg_database WHERE datname='{sys.argv[2]}';"):
    server.psql(f"CREATE DATABASE {sys.argv[2]};")
EOF
}
# LayerTrace needs btree_gist (not in pgserver's build): use the image pinned by LayerTrace's own
# deploy/compose.yaml, published on 127.0.0.1 only, password from a 0600 env file.
LT_PG_IMAGE="postgres:16.4-alpine3.20@sha256:5660c2cbfea50c7a9127d17dc4e48543eedd3d7a41a595a2dfa572471e37e64c"
LT_PG_PORT=55434
lt_pg_up() {
  secret lt-pg.pw
  if ! docker inspect rl04-lt-pg >/dev/null 2>&1; then
    (umask 077; printf 'POSTGRES_USER=layertrace\nPOSTGRES_DB=layertrace\nPOSTGRES_PASSWORD=%s\n' "$(cat "$S/lt-pg.pw")" > "$S/lt-pg.env")
    docker run -d --name rl04-lt-pg --label ghosttrace.rl04=d1 --env-file "$S/lt-pg.env" \
      -p "127.0.0.1:$LT_PG_PORT:5432" "$LT_PG_IMAGE" >/dev/null
  else
    docker start rl04-lt-pg >/dev/null
  fi
  for _ in $(seq 1 60); do docker exec rl04-lt-pg pg_isready -q -U layertrace -d layertrace && sleep 1 && return 0; sleep 1; done
  echo "layertrace postgres not ready" >&2; return 1
}
pg_down() {
  [ -d "$S/pg-$1" ] || return 0
  "$PY" -c 'import sys, pgserver; pgserver.get_server(sys.argv[1], cleanup_mode="stop").cleanup()' "$S/pg-$1" || true
}

lt_env() {
  set -a
  MODE=replay
  INSTANCE_NAME=layertrace-rl04-d1
  DATABASE_URL="postgresql+asyncpg://layertrace:$(cat "$S/lt-pg.pw")@127.0.0.1:$LT_PG_PORT/layertrace"
  PROMETHEUS_URL="http://127.0.0.1:$PROM_PORT"
  WEB_HOST=127.0.0.1
  WEB_PORT=$LT_PORT
  API_TOKENS="$(cat "$S/${1:-lt-token}")"
  set +a
}

lt_serve() {  # token file
  stop lt-serve
  # `&` must apply to the server command alone so the pid file names the server, not a wrapper subshell.
  (cd "$S/lt-src"; lt_env "$1"; nohup "$S/lt-venv/bin/layertrace" serve --host 127.0.0.1 --port "$LT_PORT" \
     </dev/null >>"$S/lt-serve.log" 2>&1 & echo $! > "$S/lt-serve.pid")
  wait_http "http://127.0.0.1:$LT_PORT/healthz"
}

gt_env() {
  set -a
  GHOSTTRACE_ENV=production
  DATABASE_URL="postgresql+asyncpg://postgres@/ghosttrace?host=$S/pg-gt"
  GHOSTTRACE_TOKENS="rl04-operator:viewer|operator:$(cat "$S/gt-token")"
  GHOSTTRACE_SESSION_SECRET="$(cat "$S/gt-session")$(cat "$S/gt-session")"
  MODEL_PROVIDER=none
  LAB_ENABLED=false
  GHOSTTRACE_ARTIFACT_ROOT="$S/gt-artifacts"
  GHOSTTRACE_WORKTREE_ROOT="$S/gt-worktrees"
  LAYERTRACE_ENABLED="${1:-false}"
  if [ "${1:-false}" = true ]; then
    LAYERTRACE_BASE_URL="http://127.0.0.1:$LT_PORT"
    LAYERTRACE_TOKEN="$(cat "$S/lt-token")"
    LAYERTRACE_PAGE_SIZE="${RL04_PAGE_SIZE:-10}"  # small pages so pagination runs against the real API
  fi
  set +a
}

gt_restart() {  # true|false
  stop gt-api; stop gt-worker
  (cd "$ROOT"; gt_env "$1"; nohup "$ROOT/.venv/bin/uvicorn" --factory ghosttrace.api.app:create_app \
     --host 127.0.0.1 --port "$GT_PORT" --log-level warning </dev/null >>"$S/gt-api.log" 2>&1 & echo $! > "$S/gt-api.pid")
  (cd "$ROOT"; gt_env "$1"; nohup "$ROOT/.venv/bin/ghosttrace-worker" </dev/null >>"$S/gt-worker.log" 2>&1 & echo $! > "$S/gt-worker.pid")
  wait_http "http://127.0.0.1:$GT_PORT/health/ready"
  echo "ghosttrace up (LAYERTRACE_ENABLED=$1)"
}

up() {
  mkdir -p "$S" && chmod 711 "$S"  # traversable for pgserver's unprivileged postgres user; secrets are 0600
  for f in lt-token lt-token-alt gt-token gt-session; do secret "$f"; done
  {
    echo "layertrace_mirror=$LT_MIRROR"
    echo "layertrace_head=$(git -C "$LT_MIRROR" rev-parse HEAD)"
    echo "layertrace_mirror_dirty_files=$(git -C "$LT_MIRROR" status --porcelain | wc -l)"
    echo "ghosttrace_head=$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
    echo "ghosttrace_uncommitted_files=$(git -C "$ROOT" status --porcelain 2>/dev/null | wc -l)"
    echo "python=$(python3.12 --version 2>&1)"
    echo "started_at=$(date -u +%FT%TZ)"
  } > "$S/versions.txt"
  if [ ! -d "$S/lt-src" ]; then
    mkdir -p "$S/lt-src"
    tar -C "$LT_MIRROR" --exclude=.git --exclude=.venv --exclude=node_modules -cf - . | tar -C "$S/lt-src" -xf -
  fi
  [ -x "$S/lt-venv/bin/layertrace" ] || { uv venv -q -p 3.12 "$S/lt-venv"; uv pip install -q -p "$S/lt-venv/bin/python" -e "$S/lt-src"; }
  echo "layertrace_venv=$("$S/lt-venv/bin/python" -c 'import importlib.metadata as m; print(m.version("fastapi"), m.version("pydantic"))')" >> "$S/versions.txt"
  lt_pg_up
  pg_up gt ghosttrace
  if ! alive prom; then
    cat > "$S/prometheus_stub.py" <<EOF
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(b'{"status":"success","data":{"alerts":[],"result":[],"resultType":"vector"}}')
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", $PROM_PORT), H).serve_forever()
EOF
    nohup python3 "$S/prometheus_stub.py" </dev/null >>"$S/prom.log" 2>&1 & echo $! > "$S/prom.pid"
  fi
  (cd "$S/lt-src" && lt_env && "$S/lt-venv/bin/layertrace" migrate >>"$S/lt-migrate.log" 2>&1)
  lt_serve lt-token
  if ! alive lt-worker; then
    (cd "$S/lt-src"; lt_env; nohup "$S/lt-venv/bin/python" -m apps.control_plane.worker </dev/null >>"$S/lt-worker.log" 2>&1 & echo $! > "$S/lt-worker.pid")
  fi
  (cd "$ROOT" && gt_env false && "$ROOT/.venv/bin/ghosttrace" migrate >>"$S/gt-migrate.log" 2>&1)
  gt_restart false
  echo "layertrace: http://127.0.0.1:$LT_PORT  ghosttrace: http://127.0.0.1:$GT_PORT  state: $S"
}

down() {
  for p in gt-api gt-worker lt-serve lt-worker prom; do stop "$p"; done
  pg_down gt
  docker rm -f rl04-lt-pg >/dev/null 2>&1 || true
  rm -rf "$S"
  echo "removed $S"
}

case "${1:-}" in
  up) up ;;
  gt) case "${2:-}" in on) gt_restart true ;; off) gt_restart false ;; *) echo "gt on|off" >&2; exit 2 ;; esac ;;
  lt-stop) stop lt-serve; echo "layertrace control plane stopped" ;;
  lt-start) lt_serve lt-token; echo "layertrace control plane started (configured token)" ;;
  lt-start-alt) lt_serve lt-token-alt; echo "layertrace control plane started (rotated token)" ;;
  gt-sql) "$(pgbin)/psql" -qAt -v ON_ERROR_STOP=1 -h "$S/pg-gt" -U postgres -d ghosttrace ;;
  down) down ;;
  *) sed -n '2,20p' "$0"; exit 2 ;;
esac
