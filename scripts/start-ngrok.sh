#!/bin/bash
# Start the reserved ngrok HTTPS tunnel to the local MCP listener on port 8000.
# Run from the repo root in a second terminal after ./scripts/start-fastmcp.sh:
#   ./scripts/start-ngrok.sh
# Foreground process. Does not start the listener, read .env, or print tokens.
cd "$(dirname "$0")/.."
exec ngrok http --url=stubble-snowshoe-aloft.ngrok-free.dev 8000
