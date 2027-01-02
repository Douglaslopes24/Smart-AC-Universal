#!/usr/bin/env bash
# Derruba serviços à força (como uma falha ou queda de energia) e confere se voltam sozinhos.
# Uso: COMPOSE="docker compose" SMARTGUARD_URL=https://localhost tests/recovery.sh
# Não apaga dados. Rode apenas em uma instalação de testes: ela fica fora do ar por alguns segundos.
set -uo pipefail
COMPOSE=${COMPOSE:-docker compose}
URL=${SMARTGUARD_URL:-https://localhost}
LIMIT=${LIMIT:-60}
failures=0

ready() { [ "$(curl -sk -o /dev/null -m 3 -w '%{http_code}' "$URL/api/health/ready")" = 200 ]; }

all_healthy() {
  ready || return 1
  # Todo contêiner de serviço precisa estar rodando e, quando tem verificação, saudável.
  $COMPOSE ps -a --format '{{.Service}} {{.State}} {{.Health}}' |
    awk '$1 != "init" && ($2 != "running" || ($3 != "" && $3 != "healthy")) { bad = 1 } END { exit bad }'
}

crash() { # mata o processo principal pelo lado de fora, sem avisar o Docker
  for service in "$@"; do
    pid=$(docker inspect -f '{{.State.Pid}}' "$($COMPOSE ps -q "$service")")
    [ "$pid" -gt 1 ] && kill -9 "$pid"
  done
}

check() {
  local name=$1 start=$SECONDS
  shift
  "$@"
  sleep 1
  until all_healthy; do
    if ((SECONDS - start > LIMIT)); then
      echo "FALHOU  $name: não voltou em $LIMIT s"
      $COMPOSE ps -a --format '{{.Service}} {{.State}} {{.Health}}'
      failures=$((failures + 1))
      return
    fi
    sleep 1
  done
  echo "ok      $name: voltou em $((SECONDS - start)) s"
}

all_healthy || { echo "A instalação precisa estar saudável antes do teste."; exit 2; }
for scenario in ${SCENARIOS:-api monitor cameras discovery recorder vision engine integrations notifier redis postgres go2rtc mqtt web energia}; do
  case $scenario in
    energia) check "queda de energia (tudo ao mesmo tempo)" crash $($COMPOSE ps --services | grep -v '^init$') ;;
    *) check "$scenario" crash "$scenario" ;;
  esac
done
exit $((failures > 0))
