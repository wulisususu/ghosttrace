#!/usr/bin/env bash
# Final smokes (2026-11-26): GT-F004 (no approval involved), then GT-F001 ai-prepare, which stops at
# awaiting_approval and waits for the OWNER's approve + apply in the console, then runs `finish` itself.
set -u
cd /opt/ghosttrace
EV=/var/lib/ghosttrace-evidence
PG=$(docker ps -qf name=ghosttrace-postgres-1)
seq() { docker exec "$PG" psql -qAt -U ghosttrace -d ghosttrace -c "SELECT max(seq) FROM audit_events"; }
echo "start $(date -u +%FT%TZ) head $(git rev-parse --short HEAD) audit $(seq)" > $EV/final-smokes.txt
python3 /tmp/gt_f004_final.py final-1 > $EV/gt-f004-final-1.log 2>&1
RC=$?
echo "gt-f004 rc=$RC $(date -u +%FT%TZ) audit $(seq)" >> $EV/final-smokes.txt
if [ $RC -ne 0 ]; then echo "stop: GT-F004 did not pass" >> $EV/final-smokes.txt; exit 1; fi
python3 scripts/lab/driver.py ai-prepare --run final-1 > $EV/ai-final-1.log 2>&1
echo "ai rc=$? $(date -u +%FT%TZ) audit $(seq)" >> $EV/final-smokes.txt
