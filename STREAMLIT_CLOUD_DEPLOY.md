# Despliegue gratuito en Streamlit Community Cloud (sin límite de 5 GB de Render)

Usa esta guía para levantar tu app gratis en ~2 minutos en **Streamlit Community Cloud** sin el límite mensual de 5 GB de ancho de banda del plan Hobby de Render.

## 1. Crear la app en Streamlit Community Cloud
1. Entra a [https://share.streamlit.io/](https://share.streamlit.io/) e inicia sesión con tu cuenta de **GitHub** (`ikerreyna3942-debug`).
2. Pulsa **Create app** → **Deploy a public app from GitHub** (o selecciona el repo directamente).
3. Configura estos campos exactos:
   - **Repository:** `ikerreyna3942-debug/BUENA-ESPERO`
   - **Branch:** `main`
   - **Main file path:** `main.py`
   - **App URL (opcional):** por ejemplo `buena-espero-prompts`
4. Abre **Advanced settings...** → selecciona **Python version: 3.12**.

## 2. Configurar Secrets (en Advanced settings → Secrets)
Pega el siguiente bloque en el cuadro de **Secrets** (formato TOML) con tus credenciales reales:

```toml
GEMINI_API_KEY = "TU_API_KEY_DE_GOOGLE_AI_STUDIO"
GOOGLE_OAUTH_CREDENTIALS_JSON = '{"token":"...","refresh_token":"...","client_id":"...","client_secret":"..."}'
FOTOS_MCP_BASE_URL = "https://web-production-16e99775.up.railway.app"
FOTOS_MCP_API_KEY = "TU_API_KEY_DE_FOTOS_ANIPA_MCP"
SHEETS_DB_ENABLED = "0"
SPREADSHEET_ID = ""
```

> Si tienes `GOOGLE_OAUTH_CREDENTIALS.json` en tu PC, puedes generar el bloque exacto corriendo:
> ```bash
> python scripts/print_render_env.py --streamlit
> ```
> `main.py` puentea automáticamente `st.secrets` hacia `os.environ` (acepta tanto cadena JSON como tabla TOML).

## 3. Desplegar y verificar
1. Pulsa **Deploy!** y espera ~2 minutos mientras instala `requirements.txt`.
2. Cuando abra la app (`🍌 V9 · NB3` por defecto):
   - Escribe un **SKU** → consulta catálogo y fotos desde Cloud MCP (`fotos-anipa-mcp`) sin conectarse a `Base de Datos Generales`.
   - Selecciona una foto de mueble + una tela → las miniaturas cargan al instante y el botón **🖼️ Copiar foto** descarga la imagen completa bajo demanda (`/media/...`) sin saturar el ancho de banda.
   - Pulsa **🚀 Catálogo** o **↘️ 3/4 Derecha** para generar los prompts.

## Notas de mantenimiento
- Cada `git push` a `main` actualiza la app automáticamente (igual que Render).
- Si necesitas editar las llaves después, entra a **Manage app → Settings → Secrets** y guarda.
