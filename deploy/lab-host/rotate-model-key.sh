#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Provenance: original
# Rotate the model API key on the lab host without the key passing through chat, argv, shell
# history or logs. Run as root on the host:  sudo bash deploy/lab-host/rotate-model-key.sh
# It updates MODEL_API_KEY (control plane) and SUPPORT_MODEL_API_KEY (lab stack), keeps the file
# modes, recreates only the containers that read the key and prints a check without the key.
set -euo pipefail
umask 077

CP_ENV=${CP_ENV:-/opt/ghosttrace/.env}
LAB_ENV=${LAB_ENV:-/opt/ghosttrace/deploy/lab-host/.env}
KEY_FILE=${KEY_FILE:-/etc/ghosttrace/model.key}
RUNNER_UID=$(id -u ghosttrace-runner)

read -r -s -p "New model API key (input hidden): " KEY; echo
[[ -n "$KEY" && "$KEY" != *$'\n'* && "$KEY" != *"="* ]] || { echo "refusing an empty or malformed key" >&2; exit 1; }

replace() {  # replace() FILE NAME — rewrite NAME=… in place, key read from the environment
  local file=$1 name=$2 tmp
  tmp=$(mktemp "${file}.XXXX")
  NAME="$name" awk 'BEGIN{n=ENVIRON["NAME"]; v=ENVIRON["KEY"]; done=0}
       index($0, n"=")==1 {print n"="v; done=1; next} {print}
       END{if(!done) print n"="v}' "$file" > "$tmp"
  chmod --reference="$file" "$tmp"; chown --reference="$file" "$tmp"
  mv "$tmp" "$file"
}
export KEY
replace "$CP_ENV" MODEL_API_KEY
replace "$LAB_ENV" SUPPORT_MODEL_API_KEY
printf '%s' "$KEY" > "$KEY_FILE"; chmod 600 "$KEY_FILE"
unset KEY

cd /opt/ghosttrace
docker compose --env-file .env -f deploy/compose.yaml -f /etc/ghosttrace/compose.override.yaml up -d --no-deps api worker >/dev/null
sudo -u ghosttrace-runner -H env XDG_RUNTIME_DIR=/run/user/$RUNNER_UID DOCKER_HOST=unix:///run/user/$RUNNER_UID/docker.sock \
  docker compose -p ghosttrace-lab --env-file deploy/lab-host/.env -f deploy/lab-host/compose.lab.yaml \
  up -d --no-deps support-agent >/dev/null

sleep 8
docker exec ghosttrace-worker-1 python -c "
import asyncio
from ghosttrace.domain.ports import LLMMessage
from ghosttrace.rca.llm import llm_provider
r = asyncio.run(llm_provider().complete([LLMMessage('user', 'Reply with OK.')], purpose='rca', max_tokens=200))
print('control plane model call:', 'ok' if r.text else 'empty', r.model)"
echo "files: $(stat -c '%a %U:%G %n' "$CP_ENV" "$LAB_ENV" "$KEY_FILE" | tr '\n' ';')"
echo "Revoke the old key in the DeepSeek console now."
