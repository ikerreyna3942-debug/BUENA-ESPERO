# Despliegue en Render

## Variables de entorno (Render → tu servicio → Environment)

| Variable | Valor | Obligatoria |
|---|---|---|
| `GEMINI_API_KEY` | Tu API key de Google AI Studio | Sí (análisis de fotos) |
| `GOOGLE_OAUTH_CREDENTIALS_JSON` | Salida de `python scripts/print_render_env.py` | Sí (sincronización con Google Sheets) |
| `GOOGLE_CREDENTIALS_JSON` | JSON de cuenta de servicio (respaldo) | No |
| `SPREADSHEET_ID` | Ya viene en `render.yaml` | No |

`render.yaml` ya declara estas variables con `sync: false`: Render te pedirá el valor, no se guarda en Git.

## Pasos
1. Sube los cambios a `main` (Render redeploya solo con `autoDeploy`).
2. En Render, agrega las variables de la tabla.
3. Espera el build (≈3 min). El health check es `/_stcore/health`.
4. Abre la app: la versión por defecto es **🤖 V8** (con acceso integrado a **Alta de Fotos**). Las versiones **V7**, **V6** y **V1** siguen disponibles en el selector superior como respaldo.
5. Prueba: escribe un SKU → debe llenar tipo y medidas → sube una foto → GENERAR.

## Plan gratuito y ahorro de ancho de banda
- El servicio se duerme tras ~15 min sin uso y tarda ~30–60 s en despertar. Es normal.
- **Optimización de tráfico (plan Hobby 5 GB/mes):** el botón **🖼️ Copiar foto** en V8 y V7 sirve la foto completa bajo demanda mediante `/media/...` de Streamlit (con caché LRU en el navegador) en lugar de re-enviar Base64 en cada clic, y la cola compartida de Alta de Fotos refresca cada 60 s.
- **Alternativa gratuita sin tope de 5 GB:** si prefieres no depender del límite de ancho de banda de Render Hobby, sigue la guía rápida en [`STREAMLIT_CLOUD_DEPLOY.md`](./STREAMLIT_CLOUD_DEPLOY.md).

## ⚠️ Seguridad pendiente
`oauth_client.json` y `GOOGLE_OAUTH_CREDENTIALS.json` están en el historial de un repo **público**, aunque `.gitignore` los lista (ya estaban versionados). Para cerrarlo:
1. Google Cloud Console → Credentials: rota el *client secret* y vuelve a autorizar para obtener un token nuevo.
2. Pon el JSON nuevo en `GOOGLE_OAUTH_CREDENTIALS_JSON` en Render.
3. Deja de versionarlos: `git rm --cached oauth_client.json GOOGLE_OAUTH_CREDENTIALS.json` y commit.
4. Opcional: hacer el repo privado.

## Pruebas locales
```bash
python tests/test_unified.py
python tests/test_v7.py
python -m unittest tests/test_v8.py -v
python -m unittest tests/test_gemini_contract.py -v
python -m unittest tests/test_observability.py -v
streamlit run main.py
```
