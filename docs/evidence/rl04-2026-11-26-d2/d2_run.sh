#!/usr/bin/env bash
# RL-04 D2 on the lab host, owner-authorised 2026-11-26, per .kiro/specs/layertrace-live-acceptance/d2-plan.md (336aff8).
set -u
GT=/opt/ghosttrace
RL="$GT/scripts/layertrace_live/run_lab.sh"
R=/opt/layertrace-rl04
PY=$GT/.venv/bin/python
ACC="$GT/scripts/layertrace_live/acceptance.py"
TS=$(date -u +%Y%m%dT%H%M%SZ)
EV=/var/lib/ghosttrace-evidence/rl04-d2-$TS; mkdir -p "$EV"; chmod 700 "$EV"
BASE_ENV_SHA=b64509116477c79ff5e904d8a7e29dabb5de9cd7aaeff0f73e4d0fe69930de29
ENV_TOUCHED=0
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$EV/d2.log"; }
rollback() {
  log "ROLLBACK (d2-plan: gt-env-restore, then down)"
  [ "$ENV_TOUCHED" = 1 ] && { bash "$RL" gt-env-restore >> "$EV/d2.log" 2>&1 && log "env restored" || log "gt-env-restore FAILED - stop, do not edit .env by hand"; }
  bash "$RL" down >> "$EV/d2.log" 2>&1 && log "layertrace-rl04 removed"
  log "after rollback: .env sha256 $(sha256sum $GT/.env | cut -c1-64)"
}
fail() { log "FAIL $*"; echo FAIL > "$EV/RESULT"; rollback; exit 1; }

log "== 0 preflight"
bash "$RL" preflight > "$EV/preflight.txt" 2>&1 || fail "preflight script"
cat "$EV/preflight.txt" | tee -a "$EV/d2.log"
grep -q '^live_experiments|0$' "$EV/preflight.txt" && grep -q '^unfinished_jobs|0$' "$EV/preflight.txt" || fail "lab host not idle"
[ "$(grep -c ':8080$' "$EV/preflight.txt")" -ge 2 ] || fail "8080 listeners"
[ "$(sha256sum $GT/.env | cut -c1-64)" = "$BASE_ENV_SHA" ] || fail ".env sha256 differs from the plan's baseline"
AVAIL=$(free -m | awk '/^Mem:/{print $7}'); log "available memory ${AVAIL} MiB"; [ "$AVAIL" -ge 1200 ] || fail "memory"
FREE=$(df -BG / | awk 'NR==2{gsub("G","",$4); print $4}'); log "free disk ${FREE} GiB"; [ "$FREE" -ge 5 ] || fail "disk"
log ".env baseline sha256 $BASE_ENV_SHA (mode $(stat -c %a $GT/.env))"

log "== 1 prepare"
sha256sum /tmp/lt-2c50073.tar | tee -a "$EV/d2.log"
bash "$RL" prepare /tmp/lt-2c50073.tar >> "$EV/d2.log" 2>&1 || fail "prepare"
log "== 2 build"
t0=$(date +%s); bash "$RL" build >> "$EV/d2.log" 2>&1 || fail "build"; log "build seconds $(( $(date +%s) - t0 ))"
log "== 3 up"
bash "$RL" up >> "$EV/d2.log" 2>&1 || fail "layertrace up"
curl -s http://172.30.250.10:8000/healthz | tee "$EV/lt-healthz.json"; echo | tee -a "$EV/d2.log"
log "== 4 gt-env tokens"
ENV_TOUCHED=1
bash "$RL" gt-env tokens >> "$EV/d2.log" 2>&1 || fail "gt-env tokens"
log "== 5 step0"
$PY "$ACC" step0 --evidence "$EV/d2-lab" --gt-url http://127.0.0.1:8080 --gt-token-file $R/gt-rl04-token >> "$EV/d2.log" 2>&1 || fail "step0"
log "== 6 gt-env full"
bash "$RL" gt-env full >> "$EV/d2.log" 2>&1 || fail "gt-env full"
log "== 7 acceptance steps 1-8"
$PY "$ACC" run --evidence "$EV/d2-lab" --gt-url http://127.0.0.1:8080 --gt-token-file $R/gt-rl04-token \
  --lt-url http://172.30.250.10:8000 --lt-token-file $R/lt-token --lt-alt-token-file $R/lt-token-alt \
  --sql-cmd "bash $RL gt-sql" --lt-stop "bash $RL lt-stop" --lt-start "bash $RL lt-start" \
  --lt-start-alt "bash $RL lt-start-alt" --page-size 10 >> "$EV/d2.log" 2>&1
ACC_RC=$?; log "acceptance rc=$ACC_RC"
log "== 8 check-426"
bash "$RL" check-426 >> "$EV/d2.log" 2>&1; C426=$?; log "check-426 rc=$C426"
grep '426 check' $R/operations.log | tail -1 | tee -a "$EV/d2.log"

log "== 9 cleanup"
SEC=$(mktemp -d /dev/shm/rl04.XXXX); chmod 700 "$SEC"
cp $R/lt-token $R/lt-token-alt $R/gt-rl04-token $R/lt-pg.pw "$SEC/"
cp $R/operations.log "$EV/operations.log"
bash "$RL" gt-env-restore >> "$EV/d2.log" 2>&1 && log "gt-env-restore ok" || { log "gt-env-restore FAILED"; }
ENV_SHA=$(sha256sum $GT/.env | cut -c1-64)
bash "$RL" down >> "$EV/d2.log" 2>&1 && log "down ok" || log "down FAILED"
LEFT_C=$(docker ps -a --filter label=com.docker.compose.project=layertrace-rl04 -q | wc -l)
LEFT_N=$(docker network ls --format '{{.Name}}' | grep -c rl04)
LEFT_I=$(docker image ls layertrace-control-plane -q | wc -l)
LEFT_D=$([ -e $R ] && echo present || echo removed)
H=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/health/ready)
L=$(ss -ltn | awk '{print $4}' | grep ':8080$' | sort | tr '\n' ' ')
RUN=$(systemctl is-active ghosttrace-runner)
LIVE=$(docker exec ghosttrace-api-1 python -c 'from ghosttrace.config import get_settings; print(get_settings().layertrace_enabled)')
CHAIN=$(docker exec ghosttrace-api-1 python -c '
import asyncio
from ghosttrace.audit import chain
from ghosttrace.db.session import get_sessionmaker
async def m():
    async with get_sessionmaker()() as s:
        r = await chain.verify(s); print(r["ok"], r["total"])
asyncio.run(m())')
cat > "$EV/d2-lab/cleanup.md" <<EOF
# 步骤 9：清理记录（D2，实验主机）

- \`.env\` sha256：$ENV_SHA（基准 $BASE_ENV_SHA）：$([ "$ENV_SHA" = "$BASE_ENV_SHA" ] && echo 一致 || echo 不一致)
- GhostTrace \`layertrace_enabled\`：$LIVE；\`/health/ready\`：$H；8080 监听：$L
- runner：$RUN
- 残留：layertrace-rl04 容器 $LEFT_C 个，rl04 网络 $LEFT_N 个，layertrace-control-plane 镜像 $LEFT_I 个，\`/opt/layertrace-rl04\` $LEFT_D
- 审计链：$CHAIN
- 结束：$(date -u +%FT%TZ)
EOF
cat "$EV/d2-lab/cleanup.md" | tee -a "$EV/d2.log"
$PY "$ACC" finalize --evidence "$EV/d2-lab" --secret-file "$SEC/lt-token" --secret-file "$SEC/lt-token-alt" \
  --secret-file "$SEC/gt-rl04-token" --secret-file "$SEC/lt-pg.pw" >> "$EV/d2.log" 2>&1; FIN=$?
for f in "$EV"/*.log "$EV"/*.txt "$EV"/*.json; do for s in "$SEC"/*; do grep -qF -f "$s" "$f" 2>/dev/null && log "TOKEN FOUND in $f"; done; done
rm -rf "$SEC"
log "finalize rc=$FIN"
OK=1
[ "$ACC_RC" = 0 ] || OK=0; [ "$C426" = 0 ] || OK=0; [ "$FIN" = 0 ] || OK=0
[ "$ENV_SHA" = "$BASE_ENV_SHA" ] || OK=0; [ "$LEFT_C$LEFT_N$LEFT_I" = 000 ] || OK=0; [ "$H" = 200 ] || OK=0
[ "$(echo $L | wc -w)" -ge 2 ] || OK=0; [ "$LIVE" = False ] || OK=0
[ "$OK" = 1 ] && echo PASS > "$EV/RESULT" || echo FAIL > "$EV/RESULT"
log "D2 RESULT $(cat "$EV/RESULT"); evidence $EV"
tar -C "$EV" -cf /tmp/gt-d2-evidence.tar .
