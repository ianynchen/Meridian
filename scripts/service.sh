#!/usr/bin/env bash
set -euo pipefail

# Start, stop and restart the local Meridian API and web app in the background.
#
#   service.sh start   [api|web] [--mode dev|prod]   no part = both: the API first
#   service.sh stop    [api|web]                     no part = both: the web app first
#   service.sh restart [api|web] [--mode dev|prod]
#   service.sh status
#   service.sh logs    [api|web]
#
# `--mode` is for the web app: dev (`next dev`, hot reload; the default) or prod
# (`next build`, then `next start`). A restart without `--mode` keeps the last mode.
# Each start syncs the dependencies first. PID files and logs are in .run/.
#
# Optional: MERIDIAN_CONFIG (passed to `meridian serve --config`), MERIDIAN_API_PORT
# (8000), MERIDIAN_WEB_PORT (3000).

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN="$ROOT/.run"
API_PORT="${MERIDIAN_API_PORT:-8000}"
WEB_PORT="${MERIDIAN_WEB_PORT:-3000}"
case "${MERIDIAN_CONFIG:-/}" in
  /*) ;;
  *) MERIDIAN_CONFIG="$PWD/$MERIDIAN_CONFIG" ;; # the script runs from $ROOT
esac
READY_SECONDS=120
STOP_SECONDS=15

usage() {
  sed -n '6,10p' "$0" | sed 's/^# //' >&2
  exit 64
}

die() {
  echo "$*" >&2
  exit 1
}

url_of() { if [ "$1" = api ]; then echo "http://127.0.0.1:$API_PORT"; else echo "http://localhost:$WEB_PORT"; fi; }
port_of() { if [ "$1" = api ]; then echo "$API_PORT"; else echo "$WEB_PORT"; fi; }

# The PID of a running part, or nothing. The PID file holds the PID and the process start
# time; a file whose process stopped, or whose PID now belongs to another process (the
# start time differs, e.g. after a reboot), is removed.
pid_of() {
  local file="$RUN/$1.pid" pid started
  [ -f "$file" ] || return 0
  pid="$(head -n 1 "$file")"
  started="$(sed -n 2p "$file")"
  if [ -n "$started" ] && [ "$(ps -o lstart= -p "$pid" 2> /dev/null)" = "$started" ]; then
    echo "$pid"
  else
    rm -f "$file"
  fi
}

saved_mode() { cat "$RUN/web.mode" 2> /dev/null || echo dev; }

# Run "$@" in its own process group (PGID = PID), detached, output appended to the log.
launch() {
  local part="$1"
  shift
  set -m
  nohup "$@" >> "$RUN/$part.log" 2>&1 < /dev/null &
  { echo $!; ps -o lstart= -p $! || true; } > "$RUN/$part.pid" # wait_ready reports an early exit
  set +m
}

wait_ready() {
  local part="$1" pid="$2" url check waited=0
  url="$(url_of "$part")"
  check="$url"
  [ "$part" = api ] && check="$url/health"
  until curl -s -o /dev/null --max-time 2 "$check"; do
    if ! kill -0 "$pid" 2> /dev/null; then
      tail -n 30 "$RUN/$part.log" >&2
      rm -f "$RUN/$part.pid"
      die "$part stopped during start; the log is $RUN/$part.log"
    fi
    waited=$((waited + 1))
    if [ "$waited" -ge "$READY_SECONDS" ]; then
      tail -n 30 "$RUN/$part.log" >&2
      die "$part did not answer at $check in $READY_SECONDS s (PID $pid still runs; stop it with: $0 stop $part)"
    fi
    sleep 1
  done
}

start_part() {
  local part="$1" mode="$2" pid holder
  pid="$(pid_of "$part")"
  if [ -n "$pid" ]; then
    echo "$part already running (PID $pid) $(url_of "$part")"
    return 0
  fi
  holder="$(lsof -nP -iTCP:"$(port_of "$part")" -sTCP:LISTEN -t 2> /dev/null | head -n 1 || true)"
  [ -z "$holder" ] || die "port $(port_of "$part") is in use by PID $holder, which this script did not start; stop it first"
  mkdir -p "$RUN"
  echo "=== $(date '+%Y-%m-%d %H:%M:%S') start $part ===" >> "$RUN/$part.log"
  cd "$ROOT"
  if [ "$part" = api ]; then
    uv sync --all-packages >> "$RUN/api.log" 2>&1 || die "uv sync failed; see $RUN/api.log"
    local args=(serve --port "$API_PORT")
    [ -z "${MERIDIAN_CONFIG:-}" ] || args+=(--config "$MERIDIAN_CONFIG")
    launch api "$ROOT/.venv/bin/meridian" "${args[@]}"
  else
    export NEXT_PUBLIC_MERIDIAN_API_URL="${NEXT_PUBLIC_MERIDIAN_API_URL:-http://127.0.0.1:$API_PORT}"
    pnpm install --frozen-lockfile >> "$RUN/web.log" 2>&1 || die "pnpm install failed; see $RUN/web.log"
    local next="$ROOT/apps/meridian-web/node_modules/.bin/next"
    cd "$ROOT/apps/meridian-web"
    if [ "$mode" = prod ]; then
      echo "building the web app ..."
      "$next" build >> "$RUN/web.log" 2>&1 || die "next build failed; see $RUN/web.log"
      launch web "$next" start --port "$WEB_PORT"
    else
      launch web "$next" dev --port "$WEB_PORT"
    fi
    echo "$mode" > "$RUN/web.mode"
    cd "$ROOT"
  fi
  pid="$(head -n 1 "$RUN/$part.pid")"
  wait_ready "$part" "$pid"
  if [ "$part" = api ]; then
    echo "api started (PID $pid) $(url_of api)"
  else
    echo "web started (PID $pid, mode $mode) $(url_of web)"
  fi
}

stop_part() {
  local part="$1" pid waited=0
  pid="$(pid_of "$part")"
  if [ -z "$pid" ]; then
    echo "$part is not running"
    return 0
  fi
  [ "$part" = api ] && echo "stopping api: an agent run that is still working is marked failed"
  kill -TERM -- "-$pid" 2> /dev/null || true
  while kill -0 -- "-$pid" 2> /dev/null; do
    waited=$((waited + 1))
    if [ "$waited" -ge "$STOP_SECONDS" ]; then
      echo "$part did not stop in $STOP_SECONDS s; killing it"
      kill -KILL -- "-$pid" 2> /dev/null || true
      break
    fi
    sleep 1
  done
  rm -f "$RUN/$part.pid"
  echo "$part stopped"
}

status_part() {
  local part="$1" pid extra=""
  pid="$(pid_of "$part")"
  if [ -z "$pid" ]; then
    echo "$part  stopped"
    return 0
  fi
  [ "$part" = web ] && extra=", mode $(saved_mode)"
  echo "$part  running (PID $pid$extra) $(url_of "$part")"
}

ACTION="${1:-}"
[ -n "$ACTION" ] || usage
shift
PARTS="api web"
MODE=""
while [ $# -gt 0 ]; do
  case "$1" in
    api | web)
      [ "$PARTS" = "api web" ] || usage
      PARTS="$1"
      ;;
    --mode)
      [ $# -ge 2 ] || usage
      MODE="$2"
      shift
      ;;
    --mode=*) MODE="${1#--mode=}" ;;
    *) usage ;;
  esac
  shift
done
case "$MODE" in
  "" | dev | prod) ;;
  *) die "--mode must be dev or prod" ;;
esac
[ -z "$MODE" ] || [ "$PARTS" != api ] || die "--mode applies to web only"
case "$ACTION" in
  start | restart) ;;
  *) [ -z "$MODE" ] || die "--mode applies to start and restart only" ;;
esac
WEB_MODE="${MODE:-dev}"
[ -n "$MODE" ] || [ "$ACTION" != restart ] || WEB_MODE="$(saved_mode)"
REVERSED="web api"
[ "$PARTS" = "api web" ] || REVERSED="$PARTS"

case "$ACTION" in
  start) for p in $PARTS; do start_part "$p" "$WEB_MODE"; done ;;
  stop) for p in $REVERSED; do stop_part "$p"; done ;;
  restart)
    for p in $REVERSED; do stop_part "$p"; done
    for p in $PARTS; do start_part "$p" "$WEB_MODE"; done
    ;;
  status) for p in api web; do status_part "$p"; done ;;
  logs)
    for p in $PARTS; do
      echo "== $p ($RUN/$p.log) =="
      tail -n 50 "$RUN/$p.log" 2> /dev/null || echo "(no log yet)"
    done
    ;;
  *) usage ;;
esac
