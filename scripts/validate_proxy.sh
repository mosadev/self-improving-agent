#!/usr/bin/env bash
# Syntax-check actual nginx production config against a throwaway CI certificate.
# This is not live certificate management or an external penetration test.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
certdir="$tmp/letsencrypt/live/agents.example.com"
mkdir -p "$certdir"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 \
  -subj "/CN=agents.example.com" \
  -keyout "$certdir/privkey.pem" -out "$certdir/fullchain.pem" >/dev/null 2>&1
docker pull nginx:alpine >/dev/null
docker run --rm --network none \
  --mount "type=bind,src=$PWD/deploy/nginx-agent-factory.conf,dst=/etc/nginx/conf.d/agent-factory.conf,readonly" \
  --mount "type=bind,src=$tmp/letsencrypt,dst=/etc/letsencrypt,readonly" \
  nginx:alpine nginx -t
echo "Nginx TLS reverse-proxy configuration syntax passed."
