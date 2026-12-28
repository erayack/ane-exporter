#!/bin/bash
# Use a separate tmux server so resetting the default server does not stop sampling.
set -euo pipefail
cd "$(dirname "$0")"
session=ane-exporter-9811
lab_session=ane-lab-8377
mux() { tmux -L ane-monitoring -f /dev/null "$@"; }
lab_ready() {
  curl --max-time 2 -fsS http://127.0.0.1:8377/metrics 2>/dev/null | grep '^ane_lab_running ' >/dev/null
}
if [[ $# -gt 2 || ( $# -eq 2 && ( "$1" != up || "$2" != --with-lab ) ) ]]; then
  echo 'Usage: ./stack.sh up [--with-lab] | down' >&2; exit 2
fi
case "${1:-up}" in
  up)
    make all dashboards
    mkdir -p .build/targets
    if [[ ! -s .build/admin-password ]]; then
      (umask 077; openssl rand -hex 24 >.build/admin-password)
    fi
    if [[ "${2:-}" == --with-lab ]] && ! lab_ready; then
      if ! mux has-session -t "=$lab_session" 2>/dev/null; then
        [[ -x ../ane-lab/run.sh ]] || { echo 'Missing ../ane-lab/run.sh'; exit 1; }
        mux new-session -d -s "$lab_session" -c "$PWD/../ane-lab" 'exec ./run.sh >>.build/server.log 2>&1'
      fi
      for _ in {1..30}; do lab_ready && break; sleep 1; done
      lab_ready || { echo 'Check ../ane-lab/.build/server.log'; exit 1; }
    fi
    if ! mux has-session -t "=$session" 2>/dev/null; then
      mux new-session -d -s "$session" -c "$PWD" 'exec .build/ane-exporter 2>.build/exporter.log'
    fi
    sleep 1.2
    mux has-session -t "=$session" || { echo "Check .build/exporter.log"; exit 1; }
    curl --max-time 3 -fsS http://127.0.0.1:9811/metrics | grep -q '^ane_exporter_sample_success 1$' || {
      echo "No IOReport data; check .build/exporter.log"; exit 1;
    }
    if lab_ready; then
      echo '[{"targets":["host.docker.internal:8377"]}]' >.build/targets/lab.tmp
    else
      echo '[]' >.build/targets/lab.tmp
    fi
    mv .build/targets/{lab.tmp,lab.json}
    docker compose up -d
    for _ in {1..30}; do
      if curl -sf --max-time 2 http://127.0.0.1:3000/api/health >/dev/null; then
        echo 'Grafana: http://127.0.0.1:3000/d/ane-overview/silicon-overview'
        echo 'Prometheus targets: http://127.0.0.1:9090/targets'
        exit 0
      fi
      sleep 1
    done
    echo 'Grafana did not become ready; run docker compose logs grafana'
    exit 1
    ;;
  down)
    docker compose down
    for name in "$session" "$lab_session"; do
      if mux has-session -t "=$name" 2>/dev/null; then
        mux send-keys -t "$name:" C-c
      fi
    done
    ;;
  *) echo 'Usage: ./stack.sh up [--with-lab] | down' >&2; exit 2;;
esac
