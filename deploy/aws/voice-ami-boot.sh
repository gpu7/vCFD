#!/bin/bash
# Start MCP on an instance launched from ami-0e0b252141e2c2dbf.
# Safe as EC2 user-data, and safe to run over SSH on an instance that already exists.
# Does not replace user-data.sh or update.sh.
#
# Leaves the env file and the Caddyfile alone. Rebuilds vcfd-mcp:local from
# origin/master so cases/templates (including cylinder_aeroacoustic) are in the
# image, then starts compose. A later reboot uses vcfd-compose.service, which
# only runs compose up. A new instance from the original AMI still needs this
# script once, because that unit is not on the AMI.
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root (sudo)." >&2
  exit 1
fi

exec > >(tee -a /var/log/vcfd-voice-boot.log) 2>&1
echo "==> voice AMI boot $(date -Is)"

if [[ ! -d /opt/vcfd/.git ]]; then
  echo "Missing /opt/vcfd git checkout." >&2
  exit 1
fi
if [[ ! -x /usr/bin/docker ]]; then
  echo "docker is not installed at /usr/bin/docker." >&2
  exit 1
fi

cd /opt/vcfd
caddy_tmp="$(mktemp)"
if [[ -f deploy/aws/caddy/Caddyfile ]]; then
  cp deploy/aws/caddy/Caddyfile "$caddy_tmp"
fi

git -c safe.directory=/opt/vcfd fetch --depth 1 origin master
git -c safe.directory=/opt/vcfd reset --hard origin/master

if [[ -s "$caddy_tmp" ]]; then
  cp "$caddy_tmp" deploy/aws/caddy/Caddyfile
fi
rm -f "$caddy_tmp"

sha="$(git -c safe.directory=/opt/vcfd rev-parse --short HEAD)"
echo "==> git ${sha} $(date -Is)"

compose=(/usr/bin/docker compose -f /opt/vcfd/deploy/aws/docker-compose.prod.yml)
"${compose[@]}" build
"${compose[@]}" up -d

cat > /etc/systemd/system/vcfd-compose.service <<'EOF'
[Unit]
Description=Start the vCFD compose stack
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/docker compose -f /opt/vcfd/deploy/aws/docker-compose.prod.yml up -d
TimeoutStartSec=180

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable vcfd-compose.service

cid="$("${compose[@]}" ps -q vcfd-mcp)"
if [[ -z "$cid" ]]; then
  echo "vcfd-mcp container is missing." >&2
  "${compose[@]}" ps
  exit 1
fi
running="$(/usr/bin/docker inspect -f '{{.State.Running}}' "$cid")"
if [[ "$running" != "true" ]]; then
  echo "vcfd-mcp is not running." >&2
  "${compose[@]}" ps
  exit 1
fi

echo "==> ready git=${sha} $(date -Is)"
