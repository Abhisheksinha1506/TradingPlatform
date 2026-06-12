#!/usr/bin/env bash
# deploy.sh – apply optimised code + schema migration to the trading platform server
# Usage: ./deploy.sh <server_ip> <ssh_key_path>
# Example: ./deploy.sh 64.227.178.86 ./dutkrusht-dev-do
# 
# Environment variables (can be set in .env):
#   DEPLOY_SERVER_IP - Server IP address (default: from argument or 64.227.178.86)
#   DEPLOY_SSH_KEY_PATH - SSH key path (default: from argument or ./dutkrusht-dev-do)
#   DEPLOY_USER - SSH user (default: root)
#   DEPLOY_REMOTE_APP - Remote app directory (default: /opt/trading_platform)

set -euo pipefail

# Load .env file if it exists
if [ -f .env ]; then
    export $(grep -v '^#' .env | xargs)
fi

SERVER="${1:-${DEPLOY_SERVER_IP}}"
KEY="${2:-${DEPLOY_SSH_KEY_PATH}}"
USER="${DEPLOY_USER:-root}"
REMOTE_APP="${DEPLOY_REMOTE_APP:-/opt/trading_platform}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Validate required variables
if [ -z "$SERVER" ]; then
    echo "ERROR: DEPLOY_SERVER_IP must be set in .env or passed as first argument"
    exit 1
fi

if [ -z "$KEY" ]; then
    echo "ERROR: DEPLOY_SSH_KEY_PATH must be set in .env or passed as second argument"
    exit 1
fi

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
