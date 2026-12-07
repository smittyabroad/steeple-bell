#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REMOTE_HOST="${1:-bell-server}"
REMOTE_USER="${2:-$USER}"
REMOTE_DIR="/opt/ecarillon"

echo ">>> Building frontend..."
(cd "$ROOT_DIR/frontend" && npm run build)

echo ">>> Preparing $REMOTE_DIR on $REMOTE_HOST..."
ssh "$REMOTE_HOST" "sudo mkdir -p $REMOTE_DIR/backend $REMOTE_DIR/frontend $REMOTE_DIR/deploy $REMOTE_DIR/data && sudo chown -R $REMOTE_USER:$REMOTE_USER $REMOTE_DIR"

echo ">>> Syncing backend, built frontend, and deploy files to $REMOTE_HOST:$REMOTE_DIR..."
rsync -avz --delete \
  --exclude '.venv' \
  --exclude 'data' \
  --exclude '__pycache__' \
  --exclude '.pytest_cache' \
  "$ROOT_DIR/backend/" "$REMOTE_HOST:$REMOTE_DIR/backend/"

rsync -avz --delete \
  "$ROOT_DIR/frontend/dist/" "$REMOTE_HOST:$REMOTE_DIR/frontend/dist/"

rsync -avz \
  "$ROOT_DIR/deploy/" "$REMOTE_HOST:$REMOTE_DIR/deploy/"

echo ">>> Updating Python virtualenv on $REMOTE_HOST..."
ssh "$REMOTE_HOST" "bash -s" <<'EOF'
set -euo pipefail
cd /opt/ecarillon/backend
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install --upgrade pip
.venv/bin/pip install .
sudo chcon -R -t bin_t /opt/ecarillon/backend/.venv/bin
EOF

echo ">>> Restarting ecarillon.service on $REMOTE_HOST (if installed)..."
ssh "$REMOTE_HOST" "if systemctl list-unit-files | grep -q '^ecarillon.service'; then sudo cp $REMOTE_DIR/deploy/ecarillon.service /etc/systemd/system/ecarillon.service && sudo systemctl daemon-reload && sudo systemctl restart ecarillon.service && sudo systemctl status --no-pager ecarillon.service; else echo 'ecarillon.service not yet installed — run provision-server.sh first.'; fi"
