#!/usr/bin/env bash
# Levanta gateway + agente en ESTA máquina (Mac/Ludwig) con el modo galería.
# Uso: gallery/run_local.sh            (lee gallery/.env.galeria)
# Ctrl+C detiene los dos. No imprime ninguna llave.
set -euo pipefail
cd "$(dirname "$0")/.."
ENV_FILE="gallery/.env.galeria"
[ -f "$ENV_FILE" ] || { echo "Falta $ENV_FILE (copia gallery/env.galeria.example y llénalo)"; exit 1; }
set -a; . "$ENV_FILE"; set +a
for v in LIVEKIT_URL LIVEKIT_API_KEY LIVEKIT_API_SECRET GOOGLE_API_KEY GATEWAY_TOKENS GATEWAY_SERVICE_TOKEN GALLERY_DIR; do
  [ -n "${!v:-}" ] || { echo "Falta $v en $ENV_FILE"; exit 1; }
done
[ -f "$GALLERY_DIR/gallery_inventory.json" ] || { echo "No hay $GALLERY_DIR/gallery_inventory.json: corre gallery/tools/build_inventory.py"; exit 1; }
export GALLERY_DIR="$(cd "$GALLERY_DIR" && pwd)"
export PORT="${PORT:-8788}" GATEWAY_URL="http://127.0.0.1:${PORT:-8788}"

[ -d gateway/node_modules ] || (cd gateway && npm ci --no-audit --no-fund)
if [ ! -d agent/.venv ]; then
  python3 -m venv agent/.venv
  agent/.venv/bin/pip install -q -r agent/requirements.txt
  (cd agent && .venv/bin/python main.py download-files) || true
fi

mkdir -p gateway/data
(cd gateway && STORE_PATH=./data/gateway-store.json npx tsx src/server.ts) &
GW=$!
trap 'kill $GW 2>/dev/null || true' EXIT
sleep 4
echo ">> gateway en :$PORT  |  agente en modo galería ($GALLERY_DIR)"
(cd agent && .venv/bin/python main.py start)
