#!/usr/bin/env bash
# Publish the local MCP listener (127.0.0.1:8000) with ngrok.
# Does not start the listener, read .env, or print VCFD_AUTH_TOKEN.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${VCFD_PORT:-8000}"
PID_FILE="${VCFD_TUNNEL_PID:-$ROOT/.vcfd/tunnel.pid}"
LOG_FILE="${VCFD_TUNNEL_LOG:-$ROOT/.vcfd/tunnel.log}"

usage() {
  echo "Usage: ./scripts/tunnel.sh start|stop|status" >&2
  exit 2
}

require_token() {
  if [[ -z "${VCFD_AUTH_TOKEN:-}" ]]; then
    echo "Refusing to open a tunnel without VCFD_AUTH_TOKEN." >&2
    echo "Export the same token used by ./scripts/dev_http_local.sh. The token is not printed." >&2
    exit 1
  fi
}

require_ngrok() {
  if ! command -v ngrok >/dev/null 2>&1; then
    echo "ngrok is not on PATH." >&2
    exit 1
  fi
}

pid_alive() {
  local pid="$1"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

read_pid() {
  if [[ -f "$PID_FILE" ]]; then
    cat "$PID_FILE"
  fi
}

public_url() {
  python3 - <<'PY'
import json
import urllib.request

try:
    with urllib.request.urlopen("http://127.0.0.1:4040/api/tunnels", timeout=1) as resp:
        data = json.load(resp)
except Exception:
    raise SystemExit(1)
for tunnel in data.get("tunnels", []):
    url = tunnel.get("public_url") or ""
    if url.startswith("https://"):
        print(url)
        raise SystemExit(0)
raise SystemExit(1)
PY
}

print_ready() {
  local url="$1"
  echo "Public URL: $url"
  echo "Voice Agent Builder Server URL: ${url%/}/mcp"
  echo "If this host is not the one saved on the xAI connector, update the connector."
  echo "Authorization is Bearer plus the VCFD_AUTH_TOKEN already on the server. This script does not print the token."
  if [[ -z "${NGROK_URL:-}" ]]; then
    echo "NGROK_URL is unset. A free-tier URL can change when ngrok restarts. Set NGROK_URL to a reserved domain when you have one."
  fi
  echo "delete_case and stop_job are exposed on this URL. Stop the tunnel when you are not testing: ./scripts/tunnel.sh stop"
}

start_tunnel() {
  require_token
  require_ngrok
  case "$PORT" in
    ''|*[!0-9]*)
      echo "VCFD_PORT must be a number." >&2
      exit 1
      ;;
  esac
  if [[ -n "${NGROK_URL:-}" ]]; then
    case "$NGROK_URL" in
      https://*) ;;
      *)
        echo "NGROK_URL must be an https URL." >&2
        exit 1
        ;;
    esac
  fi

  local existing
  existing="$(read_pid || true)"
  if pid_alive "$existing"; then
    echo "Tunnel is already running (pid $existing)."
    if url="$(public_url)"; then
      print_ready "$url"
    fi
    exit 0
  fi
  rm -f "$PID_FILE"

  mkdir -p "$(dirname "$PID_FILE")" "$(dirname "$LOG_FILE")"
  local -a args=(http "$PORT" --log "$LOG_FILE" --log-format logfmt)
  if [[ -n "${NGROK_URL:-}" ]]; then
    args+=(--url "$NGROK_URL")
  fi
  nohup ngrok "${args[@]}" >/dev/null 2>&1 &
  local pid=$!
  echo "$pid" >"$PID_FILE"

  local url=""
  local _
  for _ in $(seq 1 30); do
    if ! pid_alive "$pid"; then
      echo "ngrok exited before the tunnel was ready. See $LOG_FILE" >&2
      tail -n 20 "$LOG_FILE" >&2 || true
      rm -f "$PID_FILE"
      exit 1
    fi
    if url="$(public_url)"; then
      print_ready "$url"
      exit 0
    fi
    sleep 0.5
  done
  echo "ngrok is running (pid $pid) but the public URL is not ready. See $LOG_FILE" >&2
  exit 1
}

stop_tunnel() {
  local pid
  pid="$(read_pid || true)"
  if [[ -z "$pid" ]]; then
    echo "Tunnel is stopped."
    exit 0
  fi
  if pid_alive "$pid"; then
    kill "$pid" 2>/dev/null || true
    local _
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      pid_alive "$pid" || break
      sleep 0.2
    done
    if pid_alive "$pid"; then
      kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$PID_FILE"
  echo "Tunnel stopped."
}

status_tunnel() {
  local pid
  pid="$(read_pid || true)"
  if ! pid_alive "$pid"; then
    echo "Tunnel is stopped."
    exit 0
  fi
  local url=""
  if url="$(public_url)"; then
    echo "Tunnel is running (pid $pid)."
    print_ready "$url"
    exit 0
  fi
  echo "Tunnel process $pid is running. The public URL is not ready."
}

cmd="${1:-}"
case "$cmd" in
  start) start_tunnel ;;
  stop) stop_tunnel ;;
  status) status_tunnel ;;
  *) usage ;;
esac
