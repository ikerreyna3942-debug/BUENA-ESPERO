"""Imprime el valor de GOOGLE_OAUTH_CREDENTIALS_JSON en una sola línea,
listo para pegar en Render > Environment o en Streamlit Community Cloud > Secrets.
Léelo tú, no lo compartas ni lo subas a Git.

Uso:
  python scripts/print_render_env.py              # Salida 1 línea para Render
  python scripts/print_render_env.py --streamlit  # Bloque TOML listo para Streamlit Cloud
"""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
src = root / "GOOGLE_OAUTH_CREDENTIALS.json"
if not src.exists():
    sys.exit("No existe GOOGLE_OAUTH_CREDENTIALS.json en la raíz del proyecto.")

compact_json = json.dumps(json.loads(src.read_text(encoding="utf-8")), separators=(",", ":"))
if "--streamlit" in sys.argv[1:]:
    print('GEMINI_API_KEY = "TU_API_KEY_DE_GOOGLE_AI_STUDIO"')
    print(f"GOOGLE_OAUTH_CREDENTIALS_JSON = '{compact_json}'")
    print('FOTOS_MCP_BASE_URL = "https://web-production-16e99775.up.railway.app"')
    print('FOTOS_MCP_API_KEY = "TU_API_KEY_DE_FOTOS_ANIPA_MCP"')
    print('SHEETS_DB_ENABLED = "0"')
    print('SPREADSHEET_ID = ""')
else:
    print(compact_json)
