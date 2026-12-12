#!/usr/bin/env bash
# Pruebas del modo galería. Necesita Python con numpy, pillow, pytest y (para los tests visuales) opencv-python-headless.
#   python3 -m venv .venv-galeria && .venv-galeria/bin/pip install numpy pillow pytest opencv-python-headless
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-python3}"
"$PY" -m pytest gallery/tests -q
