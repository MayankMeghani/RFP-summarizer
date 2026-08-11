#!/usr/bin/env bash
set -euo pipefail

# ── Config ────────────────────────────────────────────────────────────────────
CONTAINER_NAME="verifypro-mongo"
MONGO_VERSION="8.0"
MONGO_PORT="27017"
DATA_DIR="${1:-/var/lib/mongodb}"   # pass as first arg, defaults to /var/lib/mongodb

if [ ! -d "$DATA_DIR" ]; then
  err "Data directory not found: $DATA_DIR"
fi

# ── Helpers ───────────────────────────────────────────────────────────────────
info()  { echo "[INFO]  $*"; }
ok()    { echo "[OK]    $*"; }
err()   { echo "[ERROR] $*" >&2; exit 1; }

# ── Docker install check ───────────────────────────────────────────────────────
if ! command -v docker &>/dev/null; then
  info "Docker not found — installing..."
  curl -fsSL https://get.docker.com | sh
  sudo usermod -aG docker "$USER"
  ok "Docker installed. You may need to re-login for group changes to take effect."
else
  ok "Docker already installed: $(docker --version)"
fi

# ── Stop local mongod so it releases the file lock ───────────────────────────
if systemctl is-active --quiet mongod 2>/dev/null; then
  info "Stopping local mongod service..."
  sudo systemctl stop mongod
  sudo systemctl disable mongod
  ok "mongod stopped and disabled."
else
  info "Local mongod is not running — skipping."
fi

# ── Stop & remove existing container if any ───────────────────────────────────
if docker ps -a --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
  info "Removing existing container: $CONTAINER_NAME"
  docker stop "$CONTAINER_NAME" &>/dev/null || true
  docker rm   "$CONTAINER_NAME" &>/dev/null || true
fi

# ── Pull image ────────────────────────────────────────────────────────────────
info "Pulling mongo:${MONGO_VERSION}..."
docker pull "mongo:${MONGO_VERSION}"

# ── Run container pointing at existing data directory ────────────────────────
info "Starting MongoDB container (data: ${DATA_DIR})..."
docker run -d \
  --name "$CONTAINER_NAME" \
  --restart unless-stopped \
  -p "${MONGO_PORT}:27017" \
  -v "${DATA_DIR}:/data/db" \
  "mongo:${MONGO_VERSION}"

# ── Wait for MongoDB to be ready ──────────────────────────────────────────────
info "Waiting for MongoDB to be ready..."
for i in $(seq 1 15); do
  if docker exec "$CONTAINER_NAME" mongosh --quiet --eval "db.adminCommand('ping')" &>/dev/null; then
    ok "MongoDB is up."
    break
  fi
  if [ "$i" -eq 15 ]; then
    err "MongoDB did not become ready in time. Check: docker logs $CONTAINER_NAME"
  fi
  sleep 2
done

# ── Verify data is accessible ─────────────────────────────────────────────────
info "Checking verifypro_production collections..."
docker exec "$CONTAINER_NAME" mongosh verifypro_production --quiet \
  --eval 'db.getCollectionNames().forEach(c => print(" •", c, "-", db[c].countDocuments(), "docs"))'

# ── Remove stale code field from product_types ────────────────────────────────
info "Removing stale 'code' field from product_types..."
docker exec "$CONTAINER_NAME" mongosh verifypro_production --quiet \
  --eval 'const r = db.product_types.updateMany({code:{$exists:true}}, {$unset:{code:""}}); print("Modified:", r.modifiedCount, "documents")'

# ── Summary ───────────────────────────────────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  MongoDB container : $CONTAINER_NAME"
echo "  Image             : mongo:${MONGO_VERSION}"
echo "  Port              : ${MONGO_PORT} → 27017"
echo "  Data directory    : ${DATA_DIR} (existing data, no restore needed)"
echo "  MONGO_URL         : mongodb://localhost:${MONGO_PORT}"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
echo "  Useful commands:"
echo "    docker stop $CONTAINER_NAME"
echo "    docker start $CONTAINER_NAME"
echo "    docker logs $CONTAINER_NAME"
echo "    docker exec -it $CONTAINER_NAME mongosh"
echo ""
