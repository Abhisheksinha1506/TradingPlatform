#!/usr/bin/env bash
# deploy.sh – apply optimised code + schema migration to the trading platform server
# Usage: ./deploy.sh <server_ip> <ssh_key_path>
# Example: ./deploy.sh 64.227.178.86 ./dutkrusht-dev-do

set -euo pipefail

SERVER="${1:-64.227.178.86}"
KEY="${2:-./dutkrusht-dev-do}"
USER="root"
REMOTE_APP="/opt/trading_platform"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Deploying to ${USER}@${SERVER}"

SSH="ssh -i ${KEY} -o StrictHostKeyChecking=no"
SCP="scp -i ${KEY} -o StrictHostKeyChecking=no"

# ---------------------------------------------------------------------------
# 1. Copy optimised files to server
# ---------------------------------------------------------------------------
echo "==> Syncing application files..."
$SSH "${USER}@${SERVER}" "mkdir -p ${REMOTE_APP}"
rsync -az --delete \
    -e "ssh -i ${KEY} -o StrictHostKeyChecking=no" \
    "${SCRIPT_DIR}/" \
    "${USER}@${SERVER}:${REMOTE_APP}/"

# ---------------------------------------------------------------------------
# 2. Apply schema migration
# ---------------------------------------------------------------------------
echo "==> Applying database migration..."
$SSH "${USER}@${SERVER}" bash << 'ENDSSH'
  set -e
  # Detect running postgres container
  PG_CONTAINER=$(docker ps --format '{{.Names}}' | grep -i postgres | head -1)
  if [ -z "$PG_CONTAINER" ]; then
    echo "ERROR: No running postgres container found"
    exit 1
  fi
  echo "Using postgres container: $PG_CONTAINER"
  docker cp /opt/trading_platform/v2_schema_migration.sql \
      "$PG_CONTAINER":/tmp/v2_migration.sql
  docker exec "$PG_CONTAINER" psql -U traderadmin -d tradingdb \
      -f /tmp/v2_migration.sql \
      2>&1 | tail -30
  echo "Migration complete."
ENDSSH

# ---------------------------------------------------------------------------
# 3. Restart the application
# ---------------------------------------------------------------------------
echo "==> Restarting application..."
$SSH "${USER}@${SERVER}" bash << 'ENDSSH'
  set -e
  cd /opt/trading_platform
  # Try docker-compose first, fall back to direct process restart
  if [ -f docker-compose.yml ]; then
    docker-compose down --timeout 30
    docker-compose up -d --build
  else
    echo "No docker-compose.yml found; please restart the app manually."
  fi
ENDSSH

# ---------------------------------------------------------------------------
# 4. Health check
# ---------------------------------------------------------------------------
echo "==> Waiting for app to start..."
sleep 8
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" \
    "http://${SERVER}:8000/system/health" || echo "000")

if [ "$HTTP_CODE" == "200" ]; then
  echo "==> Health check PASSED (HTTP 200)"
else
  echo "==> Health check returned HTTP ${HTTP_CODE} – check container logs"
  $SSH "${USER}@${SERVER}" "docker-compose -f /opt/trading_platform/docker-compose.yml logs --tail=50" || true
  exit 1
fi

echo "==> Deploy complete."
