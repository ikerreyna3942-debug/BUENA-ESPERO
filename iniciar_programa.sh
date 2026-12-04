#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON_BIN="${ESTUDIO_IA_PYTHON:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "[ERROR] Python 3 no encontrado en PATH." >&2
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "Creando entorno virtual local (.venv)..."
  "$PYTHON_BIN" -m venv .venv
fi

VENV_PY="$SCRIPT_DIR/.venv/bin/python"
"$VENV_PY" -m pip install --quiet -r requirements.txt

if command -v npm >/dev/null 2>&1 && [ -f "desktop/package.json" ]; then
  (
    cd desktop
    if [ ! -d "node_modules" ]; then
      npm install
    fi
    ESTUDIO_IA_PYTHON="$VENV_PY" npm start
  )
  exit $?
fi

exec "$VENV_PY" run_desktop_backend.py --host 127.0.0.1 --port 8501
