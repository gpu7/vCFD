#!/usr/bin/env bash
# Install / uninstall a launchd agent that runs watch_paraview_s3.sh on the Mac.
#
#   ./scripts/install_paraview_s3_watch.sh install
#   ./scripts/install_paraview_s3_watch.sh install --bucket vcfd-projects
#   ./scripts/install_paraview_s3_watch.sh uninstall
#   ./scripts/install_paraview_s3_watch.sh status
#
# Bucket resolution for install:
#   --bucket, then VCFD_S3_BUCKET, then deploy/aws/out/latest.env, then vcfd-projects

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.gpu7.vcfd.paraview-s3-watch"
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"
WATCH="$ROOT/scripts/watch_paraview_s3.sh"
LOG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/vcfd"
mkdir -p "$LOG_DIR" "$(dirname "$PLIST")"

cmd="${1:-status}"
shift $(( $# > 0 ? 1 : 0 )) || true
BUCKET_CLI=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --bucket)
      BUCKET_CLI="${2:-}"
      if [[ -z "$BUCKET_CLI" ]]; then
        echo "--bucket requires a bucket name" >&2
        exit 1
      fi
      shift 2
      ;;
    -h|--help)
      sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Unknown: $1" >&2
      echo "Usage: $0 install|uninstall|status [--bucket NAME]" >&2
      exit 1
      ;;
  esac
done

case "$cmd" in
  install)
    if [[ ! -x "$WATCH" ]]; then
      chmod +x "$WATCH"
    fi
    # Resolve aws + paths for launchd (minimal PATH)
    AWS_BIN=$(command -v aws || true)
    if [[ -z "$AWS_BIN" ]]; then
      echo "aws CLI not found on PATH. Install AWS CLI and re-run." >&2
      exit 1
    fi
    # --bucket, then VCFD_S3_BUCKET, then latest.env, then vcfd-projects
    BUCKET_LINE="${BUCKET_CLI:-${VCFD_S3_BUCKET:-}}"
    if [[ -z "$BUCKET_LINE" && -f "$ROOT/deploy/aws/out/latest.env" ]]; then
      B=$(grep '^VCFD_S3_BUCKET=' "$ROOT/deploy/aws/out/latest.env" | cut -d= -f2- || true)
      [[ -n "$B" ]] && BUCKET_LINE="$B"
    fi
    if [[ -z "$BUCKET_LINE" ]]; then
      BUCKET_LINE="vcfd-projects"
    fi
    if command -v uv >/dev/null 2>&1; then
      uv run --directory "$ROOT" python -m vcfd.client_s3 refuse-public-download \
        --bucket "$BUCKET_LINE" --dest "$ROOT/results" || exit 1
    elif [[ -x "$ROOT/.venv/bin/python" ]]; then
      "$ROOT/.venv/bin/python" -m vcfd.client_s3 refuse-public-download \
        --bucket "$BUCKET_LINE" --dest "$ROOT/results" || exit 1
    else
      PYTHONPATH="${ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}" python3 -m vcfd.client_s3 \
        refuse-public-download --bucket "$BUCKET_LINE" --dest "$ROOT/results" || exit 1
    fi

    cat >"$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>${WATCH}</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${ROOT}</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    <key>HOME</key>
    <string>${HOME}</string>
    <key>AWS_DEFAULT_REGION</key>
    <string>us-east-1</string>
    <key>VCFD_S3_BUCKET</key>
    <string>${BUCKET_LINE}</string>
    <key>VCFD_S3_PREFIX</key>
    <string>paraview</string>
    <key>POLL_SEC</key>
    <string>30</string>
    <key>OPEN_PARAVIEW</key>
    <string>1</string>
    <key>DEST_DIR</key>
    <string>${ROOT}/results</string>
    <key>LOG_FILE</key>
    <string>${LOG_DIR}/s3-watch.log</string>
    <key>STATE_FILE</key>
    <string>${LOG_DIR}/s3-watch-state</string>
  </dict>
  <key>StandardOutPath</key>
  <string>${LOG_DIR}/s3-watch.stdout.log</string>
  <key>StandardErrorPath</key>
  <string>${LOG_DIR}/s3-watch.stderr.log</string>
</dict>
</plist>
EOF
    launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    launchctl enable "gui/$(id -u)/${LABEL}" 2>/dev/null || true
    launchctl kickstart -k "gui/$(id -u)/${LABEL}" 2>/dev/null || true
    echo "Installed and started: $PLIST"
    echo "Bucket: ${BUCKET_LINE:-unset}"
    echo "Logs:   $LOG_DIR/s3-watch.log"
    echo "Stop:   $0 uninstall"
    ;;
  uninstall)
    launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Removed launchd agent $LABEL"
    ;;
  status)
    echo "Plist: $PLIST"
    if [[ -f "$PLIST" ]]; then
      echo "Installed: yes"
    else
      echo "Installed: no"
    fi
    launchctl print "gui/$(id -u)/${LABEL}" 2>/dev/null | head -25 || echo "Not loaded"
    if [[ -f "$LOG_DIR/s3-watch.log" ]]; then
      echo "--- last log lines ---"
      tail -10 "$LOG_DIR/s3-watch.log"
    fi
    ;;
  *)
    echo "Usage: $0 install|uninstall|status [--bucket NAME]" >&2
    exit 1
    ;;
esac
