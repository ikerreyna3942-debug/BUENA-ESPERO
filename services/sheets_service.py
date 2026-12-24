import csv
import math
import os
import re
import json
import mimetypes
import sys
import time
import tempfile
import threading
import unicodedata
import urllib.parse
import urllib.request
from collections import OrderedDict
from collections.abc import Mapping
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
import io
try:
    import httplib2
    from google_auth_httplib2 import AuthorizedHttp
except Exception:
    httplib2 = None
    AuthorizedHttp = None

try:
    from google.oauth2 import service_account
    from google.oauth2.credentials import Credentials as UserCredentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload
except Exception as e:
    service_account = None
    UserCredentials = None
    build = None
    MediaIoBaseDownload = None
    MediaIoBaseUpload = None
    print(f"[SheetsService] Librerías de Google API no disponibles en este entorno: {e}")

LEGACY_BASE_DATOS_GENERALES_ID = "1ZCLZppO5AH06Wp2gVuxMoaeX3oJwVHgTjRZ7hlqb6eg"
BLOCKED_LEGACY_SPREADSHEET_IDS = frozenset({LEGACY_BASE_DATOS_GENERALES_ID})
DEFAULT_FOTOS_MCP_BASE_URL = "https://fotos-anipa.kevin-reyna.workers.dev"


def _is_blocked_legacy_spreadsheet_id(raw_id: Any) -> bool:
    clean = str(raw_id or "").strip()
    if not clean:
        return False
    return any(blocked in clean for blocked in BLOCKED_LEGACY_SPREADSHEET_IDS if blocked)


def _sanitize_runtime_spreadsheet_id(raw_id: Any) -> str:
    """Ignora y bloquea el ID legado de Base de Datos Generales para garantizar cero conexión en vivo."""
    clean = str(raw_id or "").strip()
    if not clean or _is_blocked_legacy_spreadsheet_id(clean):
        return ""
    return clean


SHEETS_DB_ENABLED = os.environ.get("SHEETS_DB_ENABLED", "0").strip().lower() in ("1", "true", "yes", "on")
DEFAULT_SPREADSHEET_ID = _sanitize_runtime_spreadsheet_id(os.environ.get("SPREADSHEET_ID", "")) if SHEETS_DB_ENABLED else ""
FOTOS_MCP_BASE_URL = (
    os.environ.get("FOTOS_MCP_URL", "").strip()
    or os.environ.get("FOTOS_MCP_BASE_URL", "").strip()
    or os.environ.get("MCP_BASE_URL", "").strip()
    or DEFAULT_FOTOS_MCP_BASE_URL
).rstrip("/")
REMOTE_SKU_DIMENSIONS_URL = os.environ.get(
    "REMOTE_SKU_DIMENSIONS_URL",
    "https://buena-espero.onrender.com/app/static/sku_dimensions.json",
).strip()
REMOTE_SKU_DIMENSIONS_CDN_URL = os.environ.get(
    "REMOTE_SKU_DIMENSIONS_CDN_URL",
    "https://raw.githubusercontent.com/ikerreyna3942-debug/BUENA-ESPERO/sku-catalog-data/sku_dimensions.json",
).strip()
READONLY_DATOS_GENERAL_GVIZ_URL = os.environ.get(
    "READONLY_DATOS_GENERAL_GVIZ_URL",
    f"https://docs.google.com/spreadsheets/d/{LEGACY_BASE_DATOS_GENERALES_ID}/gviz/tq?tqx=out:csv&gid=876651849",
).strip()
SAFE_SKU_EXPORT_FIELDS = ("sku", "nombre", "tipo_mueble", "medidas", "frente", "fondo", "alto", "diametro")
BUZON_DRIVE_ID = "1rwRk-bZtb8m4Hso9pCJE1A0_QiS-rqUQ"
FOTOS_FINAL_DRIVE_ID = "1lfq8VBF1q-Kg9m6_qd2GU5zxwEywYw_B"
INFO_MIA_DRIVE_ID = "1MJ90Y9Jsjd5jezwLnSUekuR15rcWFYxi"
SUBIR_DRIVE_ID = "11_rR-qhgM02Sfx9zw7uHU5AwXvTpKD4p"
PROMPTS_MUEBLES_DRIVE_ID = "1Xc-gaDUJHNSd_XSTob3b39CNYoC9UreX"
RENDER_DRIVE_ID = PROMPTS_MUEBLES_DRIVE_ID

FOTOS_ODOO_MUEBLES_ID = "10UIhDWLKL0ySmzdcMemA5K5831YozuBa"
FOTOS_ODOO_ACCESORIOS_ID = "1z-Ne0hBzXIi1dTfJOxtz1kUUPYQQNpTR"
FOTOS_ODOO_TELAS_ID = "12gsKZVs6rFonOO8CIxokuE73bxhq8tS9"
FOTOS_ODOO_OTROS_ID = "13inkyy1ZfGn7yD0ceSr6RSMquaA3OBO1"
FOTOS_BASE_DRIVE_ID = "1jFGFpOocxQs-Wbq9pMgegB_ard-dUZDr"
TELAS_DRIVE_ID = "1JKJPXcnPFPeoUOo_mBIUyl_KXM0Fn3Ul"
MADERAS_DRIVE_ID = "1Jq2u1A6-xKi1YigUYSIzLauUww_RJ5Lx"

DATOS_GENERAL_ALLOWED_COLS = frozenset({
    "A", "C", "D", "E", "F", "G", "H", "I",
    "J", "K", "L", "M", "N", "P",
    "X", "Y", "Z",
    "AA", "AC", "AD", "AF", "AG", "AI", "AJ", "AL",
    "AM",
})
DATOS_GENERAL_LOCKED_COLS = frozenset({
    "B", "O", "Q", "R", "S", "T", "U", "V", "W",
    "AB", "AE", "AH", "AK",
    "AN", "AO", "AP", "AQ", "AR", "AS", "AT", "AU", "AV", "AW", "AX", "AY", "AZ",
})
FOTOS_NORM_LOCKED_COLS = frozenset({"C", "G", "K", "O"})

_SPEC_EXTRACTOR_KEYS = (
    "sku",
    "modelo",
    "tipo_mueble",
    "categoria",
    "nombre_nuevo",
    "frente",
    "fondo",
    "alto",
    "diametro",
    "piso_asiento",
    "peso_kg",
    "emp_frente",
    "emp_fondo",
    "emp_alto",
    "emp_peso_kg",
    "bultos",
    "materiales_notas",
)

_SPEC_EXTRACTOR_SUPPORTED_MIMES = frozenset({
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/bmp",
    "image/gif",
    "image/heic",
    "image/heif",
    "image/tiff",
})

_SUBCARPETA_RULES = (
    (
        re.compile(
            r"COMEDOR|MESA DE COMEDOR|MESA COMEDOR|SILLA DE COMEDOR|BANCA DE COMEDOR|"
            r"BUFETERA|TRINCHADOR|CREDENZA|VITRINA|COMEDORES",
            re.IGNORECASE,
        ),
        "FOTOS MUEBLES/FOTOS COMEDORES",
    ),
    (
        re.compile(r"SOFA CAMA|SOFÁ CAMA|FUTON|FUTTON", re.IGNORECASE),
        "FOTOS MUEBLES/FOTOS SOFÁ CAMA Y FUTTONES",
    ),
    (
        re.compile(
            r"ESPEJO|ACCESORIO|ACESSORIO|CANDELABRO|CHAROLA|CUADRO|DECORATIVO|"
            r"ESCULTURA|JARRON|JARRÓN|LAMPARA|LÁMPARA|MACETA|PERCHERO|TAPETE|"
            r"COJIN|COJÍN|RELOJ",
            re.IGNORECASE,
        ),
        "FOTOS ACCESORIOS Y ESPEJOS/ACCESORIOS",
    ),
    (
        re.compile(
            r"SALA|SOFA|SOFÁ|LOVE SEAT|LOVESEAT|CHAISE|ESQUINERO|MODULAR|"
            r"SECCIONAL|SALAS|TABURETE|POUF|PUFF|OTOMANA",
            re.IGNORECASE,
        ),
        "FOTOS MUEBLES/FOTOS SALAS",
    ),
    (
        re.compile(
            r"RECAMARA|RECÁMARA|CAMA|BURO|BURÓ|CABECERA|COMODA|CÓMODA|"
            r"CHIFFONIER|TOCADOR|COLCHON|COLCHÓN|BASE DE CAMA|RECAMARAS|RECÁMARAS",
            re.IGNORECASE,
        ),
        "FOTOS MUEBLES/FOTOS RECAMARAS",
    ),
    (
        re.compile(r"CENTRO", re.IGNORECASE),
        "FOTOS MUEBLES/FOTOS MESA DE CENTRO",
    ),
    (
        re.compile(r"LATERAL", re.IGNORECASE),
        "FOTOS MUEBLES/FOTOS MESA LATERALES",
    ),
    (
        re.compile(r"SILLON|SILLÓN|OCASIONAL|RECLINABLE|MECEDORA|BERGERE", re.IGNORECASE),
        "FOTOS MUEBLES/FOTOS SILLONES",
    ),
    (
        re.compile(
            r"AUXILIAR|CONSOLA|ESCRITORIO|OFICINA|ARCHIVERO|LIBRERO|ESTANTE|REPISA|"
            r"MUEBLE DE TV|CENTRO DE ENTRETENIMIENTO|BAR|CANTINA|CARRITO|BANCO|"
            r"BANQUETA|RECIBIDOR",
            re.IGNORECASE,
        ),
        "FOTOS MUEBLES/FOTOS DE AUXILIARES",
    ),
)

_NEGATIVE_NUMBER_RE = re.compile(r"^-\d+(?:\.\d+)?$")
_HTTPS_URL_RE = re.compile(r"^https://[^\s/][^\s]*$", re.IGNORECASE)
_IMAGE_EXT_RE = re.compile(r"\.(?:jpg|jpeg|jpe|jfif|png|webp|bmp|gif|heic|heif|tif|tiff|avif)$", re.IGNORECASE)


def sanitize_sheet_cell(val: Any) -> Any:
    """Neutraliza posibles payloads de inyección de fórmulas antes de escribir en Google Sheets."""
    if val is None:
        return ""
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val):
            return ""
        return val
    raw = str(val)
    trimmed = raw.strip()
    if not raw:
        return ""
    if raw.startswith(("\t", "\r")):
        return "'" + raw
    if not trimmed:
        return ""
    if trimmed[0] in ("=", "+", "@"):
        return "'" + trimmed
    if trimmed[0] == "-":
        if _NEGATIVE_NUMBER_RE.fullmatch(trimmed):
            try:
                num = float(trimmed)
                if math.isfinite(num):
                    return trimmed
            except Exception:
                pass
        return "'" + trimmed
    return trimmed


def validate_https_url(url: Any) -> Tuple[bool, str, str]:
    """Valida que un enlace de foto sea vacío o una URL https:// segura sin fórmulas ni espacios."""
    if url is None:
        return True, "", ""
    raw = str(url)
    if raw.startswith(("\t", "\r", "\n")) or any(ch in raw for ch in ("\t", "\r", "\n")):
        return False, "", "Enlace inválido: contiene caracteres de control."
    trimmed = raw.strip()
    if not trimmed:
        return True, "", ""
    if trimmed[0] in ("=", "+", "@", "-"):
        return False, "", "Enlace bloqueado por protección contra inyección de fórmulas."
    if any(ch.isspace() for ch in trimmed):
        return False, "", "Enlace inválido: no puede contener espacios."
    if not _HTTPS_URL_RE.match(trimmed):
        return False, "", "Enlace inválido: debe comenzar con https://."
    return True, trimmed, ""


validate_safe_sheet_text = sanitize_sheet_cell
validate_safe_https_url = validate_https_url


def determinar_subcarpeta_destino_mueble(
    categoria: str,
    tipo_mueble: str = "",
    nombre_prod: str = "",
) -> str:
    """Determina la subcarpeta destino bajo `fotos odoo` en orden de prioridad (ortografía ACCESORIOS corregida)."""
    texto = f"{categoria or ''} {tipo_mueble or ''} {nombre_prod or ''}".upper()
    for pattern, dest_path in _SUBCARPETA_RULES:
        if pattern.search(texto):
            return dest_path
    return "OTROS"


def _calc_m3_cm(frente: Any, fondo: Any, alto: Any) -> str:
    try:
        a = float(str(frente or "").strip().replace(",", "."))
        b = float(str(fondo or "").strip().replace(",", "."))
        c = float(str(alto or "").strip().replace(",", "."))
    except Exception:
        return ""
    if not (math.isfinite(a) and math.isfinite(b) and math.isfinite(c)):
        return ""
    if a <= 0 or b <= 0 or c <= 0:
        return ""
    return f"{(a * b * c) / 1_000_000.0:.4f}"


def _norm_upper_collapsed(val: Any) -> str:
    txt = re.sub(r"\s+", " ", str(val or "").strip()).upper()
    return str(sanitize_sheet_cell(txt)) if txt else ""


def _norm_photo_stem(val: Any) -> str:
    raw = str(val or "").strip()
    if not raw:
        return ""
    no_ext = _IMAGE_EXT_RE.sub("", raw).strip()
    collapsed = re.sub(r"\s+", " ", no_ext).upper()
    return str(sanitize_sheet_cell(collapsed)) if collapsed else ""


def _candidate_credential_paths(filename: str) -> List[Path]:
    paths: List[Path] = []
    custom_dir = os.environ.get("ESTUDIO_IA_DATA_DIR", "").strip()
    if custom_dir:
        paths.append(Path(custom_dir) / filename)
    appdata = os.environ.get("APPDATA", "").strip()
    if os.name == "nt" or appdata:
        if appdata:
            paths.append(Path(appdata) / "estudio-ia-prompts-odoo" / filename)
            paths.append(Path(appdata) / "EstudioIA-Prompts-Odoo" / filename)
    if sys.platform == "darwin":
        paths.append(Path.home() / "Library" / "Application Support" / "estudio-ia-prompts-odoo" / filename)
        paths.append(Path.home() / "Library" / "Application Support" / "EstudioIA-Prompts-Odoo" / filename)
    if not (os.name == "nt" and appdata):
        paths.append(Path.home() / ".config" / "estudio-ia-prompts-odoo" / filename)
    paths.append(Path(__file__).resolve().parent.parent / filename)
    # Respaldo silencioso de solo lectura desde Google Drive de escritorio local en Windows (sin guardar llaves en el repo)
    if os.name == "nt" and filename == "credentials.json":
        rel_creds = (
            r"PROYECTOS FINALES\COTIZACIONES\CREDENCIALES Y CONEXIONES\cuenta_servicio_1_proyecto-1.json",
            r"PROYECTOS FINALES\PAGINA WEB\CONEXIONES\APP COTIZACIÓN\cuenta_servicio_1_proyecto-1.json",
            r"PROYECTOS FINALES\PAGINA WEB\CONEXIONES\APP PROMOCIÓN\cuenta_servicio_1_proyecto-1.json",
            r"PROYECTOS FINALES\LPPT\CONEXIONES\APP COTIZACIÓN\cuenta_servicio_1_proyecto-1.json",
            r"PROYECTOS FINALES\LPPT\CONEXIONES\APP PROMOCIÓN\cuenta_servicio_1_proyecto-1.json",
            r"PROYECTOS FINALES\S MUEBLERIA\CONFIGURACIÓN\CREDENCIALES Y CONEXIONES\cuenta_servicio_1_proyecto-1.json",
            r"PROYECTOS FINALES\CREDENCIALES\01_GOOGLE_CLOUD_Y_WORKSPACE\01_CONEXION_BASE\cuenta_servicio_1_proyecto-1.json",
            r"PROYECTOS FINALES\CREDENCIALES\01_GOOGLE_CLOUD_Y_WORKSPACE\01_CONEXION_BASE\antigravity-integracion-76d1ddc3a8e7.json",
            r"PROYECTOS FINALES\CREDENCIALES\01_GOOGLE_CLOUD_Y_WORKSPACE\01_CONEXION_BASE\antigravity-integracion-3f9680fa0977.json",
            r"PROYECTOS FINALES\CREDENCIALES\pagina-web-antigrabity-93310dbd393c.json",
            r"PROYECTOS FINALES\PRESENTACION_DISENO\credenciales\service_account.json",
        )
        base_roots: List[Path] = []
        for drv in ("G:", "I:", "H:", "D:", "E:", "F:"):
            for root_dir in ("Mi unidad", "My Drive"):
                base_roots.append(Path(f"{drv}\\{root_dir}"))
        home_dir = Path.home()
        for local_drive in ("Mi unidad", "My Drive", "Google Drive"):
            base_roots.append(home_dir / local_drive)

        for br in base_roots:
            for rel_cred in rel_creds:
                paths.append(br / rel_cred)
    return paths


def _read_secret_from_streamlit_silent(key: str) -> str:
    try:
        import streamlit as st

        sec = getattr(st, "secrets", None)
        if sec is None or key not in sec:
            return ""
        raw_val = sec[key]
        if isinstance(raw_val, Mapping):
            return json.dumps(dict(raw_val), separators=(",", ":"))
        return str(raw_val or "").strip()
    except Exception:
        return ""


def _resolve_spec_mime(mime_type: str, filename: str) -> str:
    clean = str(mime_type or "").strip().lower().split(";")[0].strip()
    if clean in ("image/jpg",):
        clean = "image/jpeg"
    if clean and clean != "application/octet-stream":
        return clean
    ext = os.path.splitext(str(filename or "").strip())[1].lower()
    if ext in _EXT_MIME_MAP:
        return _EXT_MIME_MAP[ext]
    guessed, _ = mimetypes.guess_type(str(filename or ""))
    return (guessed or "").lower()


def _extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    txt = str(raw_text or "").strip()
    if not txt:
        return None
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    for match in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.IGNORECASE | re.DOTALL):
        candidate = match.group(1).strip()
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    decoder = json.JSONDecoder()
    search_pos = 0
    while True:
        idx = txt.find("{", search_pos)
        if idx == -1:
            break
        try:
            obj, _ = decoder.raw_decode(txt, idx)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
        search_pos = idx + 1
    return None


def _coerce_extracted_scalar(val: Any) -> str:
    """Coerce scalar LLM field to sanitized string while rejecting non-scalar structures."""
    if val is None or isinstance(val, (bool, dict, list, tuple, set)):
        return ""
    if isinstance(val, (int, float)):
        if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
            return ""
        return str(val)
    return str(sanitize_sheet_cell(str(val)))


def extract_document_specs_ia(
    file_bytes: bytes,
    mime_type: str = "",
    filename: str = "",
    extra_notes: str = "",
) -> Dict[str, Any]:
    """Extrae especificaciones técnicas de una ficha técnica PDF o imagen usando Gemini (gemini_runtime)."""
    empty_err = lambda msg: {
        "ok": False,
        "data": {},
        "raw_fields": {},
        "materiales_notas": "",
        "confidence": 0.0,
        "model": "",
        "error": msg,
    }
    if not file_bytes or not isinstance(file_bytes, (bytes, bytearray)):
        return empty_err("No se recibieron bytes del archivo de ficha técnica.")

    resolved_mime = _resolve_spec_mime(mime_type, filename)
    if resolved_mime not in _SPEC_EXTRACTOR_SUPPORTED_MIMES:
        return empty_err(
            f"Tipo de archivo no soportado para extracción IA: '{resolved_mime or 'desconocido'}'. "
            "Usa PDF, PNG, JPG, WEBP, BMP, GIF o HEIC."
        )

    api_key = ""
    try:
        from services.ai_prompt_service_v8 import ai_prompt_service_v8

        api_key = str(ai_prompt_service_v8.get_api_key() or "").strip()
    except Exception:
        api_key = ""
    if not api_key:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GOOGLE_API_KEY", "").strip()
    if not api_key:
        return empty_err("GEMINI_API_KEY no configurada en el entorno (.env o variables de entorno).")

    prompt = (
        "Extrae los datos técnicos de este mueble/ficha de proveedor para alta en Odoo. "
        'Devuelve SOLO JSON con estas llaves (vacío "" si no aparece): '
        "sku, modelo, tipo_mueble, categoria, nombre_nuevo, frente, fondo, alto, diametro, "
        "piso_asiento, peso_kg, emp_frente, emp_fondo, emp_alto, emp_peso_kg, bultos, materiales_notas."
    )
    notes_clean = str(extra_notes or "").strip()
    if notes_clean:
        prompt += f"\nNotas extra: {notes_clean}"

    try:
        from services import gemini_runtime

        client = gemini_runtime.build_genai_client(api_key=api_key, timeout_ms=25_000)
        if client is None:
            return empty_err("Cliente Gemini no disponible (verifica google-genai y GEMINI_API_KEY).")

        try:
            from google.genai import types as genai_types

            part = genai_types.Part.from_bytes(data=bytes(file_bytes), mime_type=resolved_mime)
            cfg = genai_types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json",
            )
            contents: Any = [part, prompt]
        except Exception:
            part = {"mime_type": resolved_mime, "data": bytes(file_bytes)}
            cfg = {"temperature": 0.1, "response_mime_type": "application/json"}
            contents = [part, prompt]

        response = gemini_runtime.call_gemini_fast(
            client,
            contents,
            config=cfg,
            api_key=api_key,
            max_wall_seconds=35.0,
            timeout_ms=25_000,
        )
        raw_text = str(getattr(response, "text", "") or "").strip()
        parsed = _extract_json_object(raw_text)
        if parsed is None:
            return empty_err("La respuesta de Gemini no devolvió un JSON válido de ficha técnica.")

        raw_fields: Dict[str, str] = {}
        for k in _SPEC_EXTRACTOR_KEYS:
            raw_fields[k] = _coerce_extracted_scalar(parsed.get(k, ""))

        se_m3 = _calc_m3_cm(raw_fields["frente"], raw_fields["fondo"], raw_fields["alto"])
        ce_m3 = _calc_m3_cm(raw_fields["emp_frente"], raw_fields["emp_fondo"], raw_fields["emp_alto"])

        populated_fields = sum(1 for k in _SPEC_EXTRACTOR_KEYS if raw_fields.get(k))
        confidence = round(min(1.0, populated_fields / max(1, len(_SPEC_EXTRACTOR_KEYS))), 2)

        meta = gemini_runtime.get_last_vision_meta() or {}
        used_model = str(meta.get("model") or getattr(response, "model", "") or "gemini-2.5-flash")

        normalized_data: Dict[str, Any] = {
            "sku": raw_fields["sku"],
            "modelo": raw_fields["modelo"],
            "tipo_mueble": raw_fields["tipo_mueble"],
            "categoria": raw_fields["categoria"],
            "nombre_nuevo": raw_fields["nombre_nuevo"],
            "bultos": raw_fields["bultos"],
            "sin_empaque": {
                "frente": raw_fields["frente"],
                "fondo": raw_fields["fondo"],
                "alto": raw_fields["alto"],
                "diametro": raw_fields["diametro"],
                "piso_asiento": raw_fields["piso_asiento"],
                "peso_kg": raw_fields["peso_kg"],
                "metro_3": se_m3,
            },
            "con_empaque": {
                "frente": raw_fields["emp_frente"],
                "fondo": raw_fields["emp_fondo"],
                "alto": raw_fields["emp_alto"],
                "peso_kg": raw_fields["emp_peso_kg"],
                "metro_cubico": ce_m3,
            },
        }
        return {
            "ok": True,
            "data": normalized_data,
            "raw_fields": raw_fields,
            "materiales_notas": raw_fields["materiales_notas"],
            "confidence": confidence,
            "model": used_model,
            "error": "",
        }
    except Exception as exc:
        from services.observability import safe_error_text

        return empty_err(f"Error extrayendo ficha técnica con IA: {safe_error_text(exc, 240)}")

MAX_DRIVE_DOWNLOAD_BYTES = 30 * 1024 * 1024  # 30 MB tope seguro para evitar OOM en Render 512 MB

STAGING_IMAGE_EXTS = (
    ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic", ".heif",
    ".tiff", ".tif", ".gif", ".jfif", ".avif",
)
STAGING_DOC_EXTS = (
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt", ".ppt", ".pptx", ".zip",
)
STAGING_DOC_MIMES = {
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "text/csv",
    "text/plain",
    "application/zip",
    "application/x-zip-compressed",
    "application/vnd.google-apps.document",
    "application/vnd.google-apps.spreadsheet",
    "application/vnd.google-apps.presentation",
}
_EXT_MIME_MAP = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jpe": "image/jpeg",
    ".jfif": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".zip": "application/zip",
}


class _BoundedBytesLRU:
    """Caché LRU thread-safe con límites estrictos en MB separados para fotos completas y miniaturas."""

    def __init__(
        self,
        max_full_entries: int = 10,
        max_full_bytes: int = 20 * 1024 * 1024,
        max_thumb_entries: int = 80,
        max_thumb_bytes: int = 4 * 1024 * 1024,
    ) -> None:
        self._lock = threading.Lock()
        self._full: "OrderedDict[str, bytes]" = OrderedDict()
        self._full_bytes = 0
        self._max_full_entries = max_full_entries
        self._max_full_bytes = max_full_bytes
        self._thumbs: "OrderedDict[str, bytes]" = OrderedDict()
        self._thumb_bytes = 0
        self._max_thumb_entries = max_thumb_entries
        self._max_thumb_bytes = max_thumb_bytes

    @staticmethod
    def _is_thumb(key: str) -> bool:
        return isinstance(key, str) and key.startswith("thumb:")

    def get(self, key: str, default: Optional[bytes] = None) -> Optional[bytes]:
        with self._lock:
            store = self._thumbs if self._is_thumb(key) else self._full
            val = store.get(key)
            if val is not None:
                store.move_to_end(key)
                return val
            return default

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        with self._lock:
            store = self._thumbs if self._is_thumb(key) else self._full
            return key in store

    def __getitem__(self, key: str) -> bytes:
        val = self.get(key)
        if val is None:
            raise KeyError(key)
        return val

    def __setitem__(self, key: str, value: bytes) -> None:
        if not isinstance(key, str) or not isinstance(value, (bytes, bytearray)):
            return
        data = bytes(value)
        size = len(data)
        with self._lock:
            if self._is_thumb(key):
                if size > self._max_thumb_bytes:
                    return
                if key in self._thumbs:
                    self._thumb_bytes -= len(self._thumbs.pop(key))
                while self._thumbs and (
                    len(self._thumbs) >= self._max_thumb_entries
                    or (self._thumb_bytes + size) > self._max_thumb_bytes
                ):
                    _, ev = self._thumbs.popitem(last=False)
                    self._thumb_bytes -= len(ev)
                self._thumbs[key] = data
                self._thumb_bytes += size
            else:
                if size > self._max_full_bytes:
                    return
                if key in self._full:
                    self._full_bytes -= len(self._full.pop(key))
                while self._full and (
                    len(self._full) >= self._max_full_entries
                    or (self._full_bytes + size) > self._max_full_bytes
                ):
                    _, ev = self._full.popitem(last=False)
                    self._full_bytes -= len(ev)
                self._full[key] = data
                self._full_bytes += size

    def pop(self, key: str, default: Any = None) -> Any:
        with self._lock:
            if self._is_thumb(key):
                val = self._thumbs.pop(key, None)
                if val is not None:
                    self._thumb_bytes -= len(val)
                    return val
                return default
            val = self._full.pop(key, None)
            if val is not None:
                self._full_bytes -= len(val)
                return val
            return default

    def clear(self) -> None:
        with self._lock:
            self._full.clear()
            self._full_bytes = 0
            self._thumbs.clear()
            self._thumb_bytes = 0

    def total_bytes(self) -> int:
        with self._lock:
            return self._full_bytes + self._thumb_bytes

    def __len__(self) -> int:
        with self._lock:
            return len(self._full) + len(self._thumbs)


class SheetsService:
    BUZON_DRIVE_ID = BUZON_DRIVE_ID
    FOTOS_FINAL_DRIVE_ID = FOTOS_FINAL_DRIVE_ID
    INFO_MIA_DRIVE_ID = INFO_MIA_DRIVE_ID
    SUBIR_DRIVE_ID = SUBIR_DRIVE_ID
    PROMPTS_MUEBLES_DRIVE_ID = PROMPTS_MUEBLES_DRIVE_ID
    RENDER_DRIVE_ID = RENDER_DRIVE_ID
    FOTOS_ODOO_MUEBLES_ID = FOTOS_ODOO_MUEBLES_ID
    FOTOS_ODOO_ACCESORIOS_ID = FOTOS_ODOO_ACCESORIOS_ID
    FOTOS_ODOO_TELAS_ID = FOTOS_ODOO_TELAS_ID
    FOTOS_ODOO_OTROS_ID = FOTOS_ODOO_OTROS_ID
    FOTOS_BASE_DRIVE_ID = FOTOS_BASE_DRIVE_ID
    TELAS_DRIVE_ID = TELAS_DRIVE_ID
    MADERAS_DRIVE_ID = MADERAS_DRIVE_ID

    def __init__(self):
        self.scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive"
        ]
        self.service = None
        self.drive_service = None
        self._active_creds = None
        self._service_from_google_sdk = False
        self._last_permission_status: Dict[str, tuple] = {}
        self.client_email = ""
        self.spreadsheet_id = _sanitize_runtime_spreadsheet_id(DEFAULT_SPREADSHEET_ID)
        self.mcp_base_url = DEFAULT_FOTOS_MCP_BASE_URL
        self.buzon_drive_id = BUZON_DRIVE_ID
        self.fotos_final_drive_id = FOTOS_FINAL_DRIVE_ID
        self.info_mia_drive_id = INFO_MIA_DRIVE_ID
        self.subir_drive_id = SUBIR_DRIVE_ID
        self.render_drive_id = RENDER_DRIVE_ID
        self.connection_status = "Desconectado"
        self._fn_catalog: Optional[Dict[str, str]] = None
        self._drive_catalog: Optional[Dict[str, str]] = None  # FIX: inicializado para evitar AttributeError
        self._fn_catalogs_by_type: Optional[Dict[str, Dict[str, str]]] = None
        self._drive_link_cache: Dict[str, str] = {}
        self._drive_folder_tree_cache: Dict[str, tuple] = {}
        self._drive_subfolder_ids_cache: Dict[str, tuple] = {}
        self._resolved_folder_ids: Dict[str, str] = {}
        self._drive_file_bytes_cache: _BoundedBytesLRU = _BoundedBytesLRU()
        self._drive_api_lock = threading.Lock()
        self._bg_refresh_lock = threading.Lock()
        self._bg_refresh_inflight: set = set()
        self._bg_sku_refresh_inflight: bool = False
        self._catalog_disk_cache_path = Path(tempfile.gettempdir()) / "buena_espero_drive_catalog_cache_v3.json"
        self._drive_img_disk_cache_dir = Path(tempfile.gettempdir()) / "buena_espero_drive_img_cache_v1"
        self._sku_disk_cache_path = Path(tempfile.gettempdir()) / "buena_espero_sku_catalog_cache_v1.json"
        self._load_disk_catalog_cache()
        self._sheet_name_datos_general: Optional[str] = None
        self._sheet_name_fotos_norm: Optional[str] = None
        self._sku_catalog_cache: Optional[Dict[str, Dict[str, Any]]] = None
        self._sku_catalog_last_sync: float = 0.0
        self._sku_sync_attempted_at: float = 0.0
        self._sku_cache_ttl: float = 300.0
        self._sku_dims_ro_cache: Optional[Dict[str, Dict[str, Any]]] = None
        self._sku_dims_ro_last_sync: float = 0.0
        self._sku_dims_ro_attempted_at: float = 0.0
        self._sku_dims_ro_disk_path = Path(tempfile.gettempdir()) / "buena_espero_sku_dims_ro_v1.json"
        self._pending_products_cache: Optional[List[Dict[str, Any]]] = None
        self._pending_products_last_sync: float = 0.0
        self._pending_cache_ttl: float = 30.0
        self._init_lock = threading.Lock()
        self._initialized = False
        self._last_init_attempt = 0.0

    def _build_client(self, service_name: str, version: str, creds):
        """Construye un cliente de Google API con timeout de red y respaldo seguro en ejecutables congelados (PyInstaller)."""
        http_kwargs: Dict[str, Any] = {"timeout": 20}
        try:
            import certifi  # type: ignore

            ca_path = certifi.where()
            if ca_path and os.path.exists(ca_path):
                http_kwargs["ca_certs"] = ca_path
        except Exception:
            pass

        if AuthorizedHttp is not None and httplib2 is not None:
            auth_http = AuthorizedHttp(creds, http=httplib2.Http(**http_kwargs))
            try:
                return build(service_name, version, http=auth_http, cache_discovery=False)
            except Exception:
                return build(service_name, version, http=auth_http, cache_discovery=False, static_discovery=False)
        try:
            return build(service_name, version, credentials=creds, cache_discovery=False)
        except Exception:
            return build(service_name, version, credentials=creds, cache_discovery=False, static_discovery=False)

    def _is_sheets_db_enabled(self) -> bool:
        return os.environ.get("SHEETS_DB_ENABLED", "0").strip().lower() in ("1", "true", "yes", "on")

    def _has_injected_mock_sheets_service(self) -> bool:
        """Detecta si self.service fue inyectado explícitamente como mock en pruebas unitarias."""
        return self.service is not None and not getattr(self, "_service_from_google_sdk", False)

    def _can_use_sheets_service(self) -> bool:
        """Autoriza llamadas a Sheets solo para mocks de pruebas o IDs no bloqueados cuando SHEETS_DB_ENABLED=1."""
        if self.service is None:
            return False
        if _is_blocked_legacy_spreadsheet_id(self.spreadsheet_id):
            return False
        if self._has_injected_mock_sheets_service():
            return True
        return bool(self._is_sheets_db_enabled() and _sanitize_runtime_spreadsheet_id(self.spreadsheet_id))

    def _get_mcp_base_url(self) -> str:
        raw = (
            os.environ.get("FOTOS_MCP_URL", "").strip()
            or os.environ.get("FOTOS_MCP_BASE_URL", "").strip()
            or os.environ.get("MCP_BASE_URL", "").strip()
            or _read_secret_from_streamlit_silent("FOTOS_MCP_URL")
            or _read_secret_from_streamlit_silent("FOTOS_MCP_BASE_URL")
            or _read_secret_from_streamlit_silent("MCP_BASE_URL")
            or DEFAULT_FOTOS_MCP_BASE_URL
        )
        return str(raw or DEFAULT_FOTOS_MCP_BASE_URL).strip().rstrip("/")

    def _get_mcp_api_key(self) -> str:
        return (
            os.environ.get("FOTOS_MCP_API_KEY", "").strip()
            or os.environ.get("MCP_API_KEY", "").strip()
            or _read_secret_from_streamlit_silent("FOTOS_MCP_API_KEY")
            or _read_secret_from_streamlit_silent("MCP_API_KEY")
        )

    def _is_mcp_configured(self) -> bool:
        return bool(self._get_mcp_api_key() and self._get_mcp_base_url())

    @staticmethod
    def _build_ssl_context_for_url(url: str):
        if not str(url or "").lower().startswith("https://"):
            return None
        try:
            import ssl
            try:
                import certifi  # type: ignore

                ca_path = certifi.where()
                if ca_path and os.path.exists(ca_path):
                    return ssl.create_default_context(cafile=ca_path)
            except Exception:
                pass
            return ssl.create_default_context()
        except Exception:
            return None

    @classmethod
    def _urlopen_mcp(cls, req: urllib.request.Request, timeout_s: float = 12.0):
        ssl_ctx = cls._build_ssl_context_for_url(getattr(req, "full_url", ""))
        if ssl_ctx is not None:
            try:
                return urllib.request.urlopen(req, timeout=timeout_s, context=ssl_ctx)
            except TypeError as exc:
                if "context" not in str(exc):
                    raise
        return urllib.request.urlopen(req, timeout=timeout_s)

    def _has_active_connections(self) -> bool:
        clean_sheet_id = _sanitize_runtime_spreadsheet_id(self.spreadsheet_id)
        if not self._is_sheets_db_enabled() or not clean_sheet_id:
            return self.drive_service is not None
        return self.service is not None and self.drive_service is not None

    def ensure_connected(self) -> bool:
        """Conecta de forma perezosa con Google Drive (y Sheets solo cuando SHEETS_DB_ENABLED=1 con ID permitido)."""
        if self._initialized and self._has_active_connections():
            return True
        now = time.time()
        if self._initialized and (now - self._last_init_attempt) < 8.0:
            return self._has_active_connections()
        with self._init_lock:
            if self._initialized and self._has_active_connections():
                return True
            if not self._initialized or (time.time() - self._last_init_attempt) >= 8.0:
                self._last_init_attempt = time.time()
                self._init_service()
                self._initialized = True
        return self._has_active_connections()

    @property
    def connection_ok(self) -> bool:
        """Retorna True si Drive (y Sheets cuando está habilitado) están conectados correctamente."""
        return self.ensure_connected()

    def _init_service(self):
        from services.observability import classify_error, log_event, observe_call, safe_error_text

        self.mcp_base_url = self._get_mcp_base_url()
        injected_mock = self._has_injected_mock_sheets_service()
        sheets_enabled = self._is_sheets_db_enabled()
        if sheets_enabled:
            env_sheet_id = _sanitize_runtime_spreadsheet_id(
                os.environ.get("SPREADSHEET_ID", "") or _read_secret_from_streamlit_silent("SPREADSHEET_ID")
            )
            self.spreadsheet_id = env_sheet_id or _sanitize_runtime_spreadsheet_id(self.spreadsheet_id)
            if not self.spreadsheet_id and not injected_mock:
                self.service = None
                self._service_from_google_sdk = False
        else:
            self.spreadsheet_id = ""
            if not injected_mock:
                self.service = None
                self._service_from_google_sdk = False

        if injected_mock:
            return

        use_sheets = bool(sheets_enabled and self.spreadsheet_id)

        if build is None:
            self.connection_status = "Librerías Google API no disponibles"
            log_event(
                "sheets.init.sdk_unavailable",
                service="sheets_service",
                operation="_init_service",
                level="warning",
                status="degraded",
            )
            return

        # 1. Priorizar OAuth (env -> st.secrets -> archivo local en data dir / OS app-data / raíz)
        oauth_json = os.environ.get("GOOGLE_OAUTH_CREDENTIALS_JSON", "").strip()
        if not oauth_json:
            oauth_json = _read_secret_from_streamlit_silent("GOOGLE_OAUTH_CREDENTIALS_JSON")
        if not oauth_json:
            for local_oauth in _candidate_credential_paths("GOOGLE_OAUTH_CREDENTIALS.json"):
                if local_oauth.is_file():
                    try:
                        oauth_json = local_oauth.read_text(encoding="utf-8").strip()
                        if oauth_json:
                            break
                    except Exception:
                        pass

        if oauth_json and UserCredentials is not None:
            try:
                with observe_call("sheets_service", "init_oauth", meta={"auth_mode": "oauth"}):
                    from google.auth.transport.requests import Request as GoogleAuthRequest
                    user_info = json.loads(oauth_json)
                    user_creds = UserCredentials.from_authorized_user_info(
                        user_info, scopes=self.scopes
                    )
                    if not user_creds.valid:
                        user_creds.refresh(GoogleAuthRequest())
                    self._active_creds = user_creds
                    self.drive_service = self._build_client("drive", "v3", user_creds)
                    self.service = self._build_client("sheets", "v4", user_creds) if use_sheets else None
                    self._service_from_google_sdk = bool(self.service is not None)
                    self.connection_status = (
                        "Conectado OAuth"
                        if use_sheets
                        else "Drive conectado OAuth (Cloud MCP activo / Sheets desconectado)"
                    )
                return
            except Exception as e:
                log_event(
                    "sheets.init.oauth_fallback_to_sa",
                    service="sheets_service",
                    operation="_init_service",
                    level="warning",
                    status="fallback",
                    error_class=classify_error(e),
                    meta={"auth_mode": "oauth", "error": safe_error_text(e, 220)},
                )

        # 2. Cargar Service Account de respaldo si OAuth no existe o falla
        raw_sa_sources: List[str] = []
        env_creds = os.environ.get("GOOGLE_CREDENTIALS_JSON", "").strip()
        if env_creds:
            raw_sa_sources.append(env_creds)
        sec_creds = _read_secret_from_streamlit_silent("GOOGLE_CREDENTIALS_JSON")
        if sec_creds:
            raw_sa_sources.append(sec_creds)
        for local_sa in _candidate_credential_paths("credentials.json"):
            if local_sa.is_file():
                try:
                    txt = local_sa.read_text(encoding="utf-8").strip()
                    if txt:
                        raw_sa_sources.append(txt)
                except Exception:
                    pass

        sa_candidates: List[Dict[str, Any]] = []
        seen_sa_emails = set()
        for raw_sa in raw_sa_sources:
            try:
                cred_dict = json.loads(raw_sa) if isinstance(raw_sa, str) else dict(raw_sa)
                if not isinstance(cred_dict, dict) or not cred_dict.get("private_key"):
                    continue
                if isinstance(cred_dict["private_key"], str):
                    cred_dict["private_key"] = cred_dict["private_key"].replace("\\n", "\n")
                email_key = str(cred_dict.get("client_email") or "").strip().lower()
                if email_key and email_key in seen_sa_emails:
                    continue
                if email_key:
                    seen_sa_emails.add(email_key)
                sa_candidates.append(cred_dict)
            except Exception:
                continue

        if sa_candidates and service_account is not None:
            fallback_conn = None
            best_drive_conn = None
            best_sheets_conn = None
            last_sa_exc: Optional[Exception] = None
            need_probe = len(sa_candidates) > 1
            for cred_dict in sa_candidates:
                try:
                    with observe_call("sheets_service", "init_service_account", meta={"auth_mode": "service_account"}):
                        email = str(cred_dict.get("client_email") or "")
                        sa_creds = service_account.Credentials.from_service_account_info(
                            cred_dict, scopes=self.scopes
                        )
                        drive_client = self._build_client("drive", "v3", sa_creds)
                        sheets_client = self._build_client("sheets", "v4", sa_creds) if use_sheets else None
                    conn_tuple = (email, sa_creds, sheets_client, drive_client)
                    if fallback_conn is None:
                        fallback_conn = conn_tuple
                    if not need_probe:
                        self.client_email = email
                        self._active_creds = sa_creds
                        self.service = sheets_client
                        self._service_from_google_sdk = bool(self.service is not None)
                        self.drive_service = drive_client
                        self.connection_status = (
                            f"Conectado SA ({self.client_email})"
                            if use_sheets
                            else f"Drive conectado SA ({self.client_email}) · Cloud MCP / Sheets desconectado"
                        )
                        return

                    # Verificar acceso real a Drive (TELAS) y, si Sheets está habilitado, a Google Sheets
                    drive_ok = False
                    sheets_ok = False
                    try:
                        probe_res = drive_client.files().list(
                            q=f"'{TELAS_DRIVE_ID}' in parents and trashed = false",
                            pageSize=1,
                            fields="files(id)",
                            supportsAllDrives=True,
                            includeItemsFromAllDrives=True,
                        ).execute()
                        drive_ok = bool((probe_res or {}).get("files"))
                    except Exception:
                        drive_ok = False

                    if use_sheets and sheets_client is not None:
                        try:
                            sh_probe = sheets_client.spreadsheets().get(
                                spreadsheetId=self.spreadsheet_id,
                                fields="spreadsheetId",
                            ).execute()
                            sheets_ok = bool((sh_probe or {}).get("spreadsheetId"))
                        except Exception:
                            sheets_ok = False

                    if drive_ok and best_drive_conn is None:
                        best_drive_conn = conn_tuple
                    if sheets_ok and best_sheets_conn is None:
                        best_sheets_conn = conn_tuple

                    if drive_ok and (sheets_ok or not use_sheets):
                        self.client_email = email
                        self._active_creds = sa_creds
                        self.service = sheets_client
                        self._service_from_google_sdk = bool(self.service is not None)
                        self.drive_service = drive_client
                        self.connection_status = (
                            f"Conectado SA ({self.client_email})"
                            if use_sheets
                            else f"Drive conectado SA ({self.client_email}) · Cloud MCP / Sheets desconectado"
                        )
                        return
                except Exception as e:
                    last_sa_exc = e
                    continue

            if best_sheets_conn is not None or best_drive_conn is not None or fallback_conn is not None:
                chosen_sheets = best_sheets_conn or best_drive_conn or fallback_conn
                chosen_drive = best_drive_conn or best_sheets_conn or fallback_conn
                email, sa_creds, sheets_client, _ = chosen_sheets
                _, _, _, drive_client = chosen_drive
                self.client_email = email
                self._active_creds = sa_creds
                self.service = sheets_client if use_sheets else None
                self._service_from_google_sdk = bool(self.service is not None)
                self.drive_service = drive_client
                self.connection_status = (
                    f"Conectado SA ({self.client_email})"
                    if use_sheets
                    else f"Drive conectado SA ({self.client_email}) · Cloud MCP / Sheets desconectado"
                )
                return

            if last_sa_exc is not None:
                self.sa_error = safe_error_text(last_sa_exc, 500)
                log_event(
                    "sheets.init.sa_failed",
                    service="sheets_service",
                    operation="_init_service",
                    level="error",
                    status="error",
                    error_class=classify_error(last_sa_exc),
                    meta={"auth_mode": "service_account", "error": safe_error_text(last_sa_exc, 220)},
                )

        if not self.service and not self.drive_service:
            self.connection_status = "Sin credenciales configuradas (.env / GOOGLE_OAUTH_CREDENTIALS_JSON)"

    def _load_disk_catalog_cache(self) -> None:
        try:
            if self._catalog_disk_cache_path.exists():
                data = json.loads(self._catalog_disk_cache_path.read_text(encoding="utf-8"))
                ts = float(data.get("ts", time.time()))
                for k, v in (data.get("folders") or {}).items():
                    if isinstance(v, list) and len(v) > 0:
                        self._drive_folder_tree_cache[k] = (ts, v)
                for rk, rv in (data.get("resolved_ids") or {}).items():
                    if isinstance(rv, str) and rv:
                        self._resolved_folder_ids[rk] = rv
        except Exception:
            pass

    def _save_disk_catalog_cache(self) -> None:
        try:
            folders_payload = {
                k: v[1]
                for k, v in self._drive_folder_tree_cache.items()
                if isinstance(v, tuple) and len(v) == 2 and isinstance(v[1], list) and len(v[1]) > 0
            }
            payload = {
                "ts": time.time(),
                "folders": folders_payload,
                "resolved_ids": dict(self._resolved_folder_ids),
            }
            self._catalog_disk_cache_path.write_text(
                json.dumps(payload, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    @staticmethod
    def guess_mime_type(filename: str, default: str = "application/octet-stream") -> str:
        """Detecta el MIME type correcto para imágenes y documentos (incluyendo .jfif, .heic o sin extensión)."""
        raw_name = str(filename or "").strip()
        ext = os.path.splitext(raw_name)[1].lower()
        if ext and ext in _EXT_MIME_MAP:
            return _EXT_MIME_MAP[ext]
        if raw_name and ext:
            guessed, _ = mimetypes.guess_type(raw_name)
            if guessed:
                return guessed
        return default

    def _invalidate_drive_catalog_caches(self) -> None:
        """Invalida al instante el caché en RAM y disco de carpetas/enlaces para sincronizar todos los dispositivos."""
        self._drive_link_cache.clear()
        self._drive_folder_tree_cache.clear()
        self._drive_subfolder_ids_cache.clear()
        try:
            if self._catalog_disk_cache_path.exists():
                self._catalog_disk_cache_path.unlink()
        except Exception:
            pass

    def clear_memory_cache(self):
        """Limpia los catálogos en memoria y nombres de pestañas para forzar sincronización fresca."""
        self._fn_catalog = None
        self._drive_catalog = None
        self._fn_catalogs_by_type = None
        self._invalidate_drive_catalog_caches()
        self._resolved_folder_ids.clear()
        self._sheet_name_datos_general = None
        self._sheet_name_fotos_norm = None
        self._sku_catalog_cache = None

    def get_datos_general_tab_name(self) -> str:
        """Determina dinámicamente el nombre real de la pestaña (ej. 'DATOS GENERAL' o 'DATOS GENERALES')."""
        if self._sheet_name_datos_general:
            return self._sheet_name_datos_general
        self.ensure_connected()
        if not self._can_use_sheets_service():
            return "DATOS GENERAL"
        try:
            meta = self.service.spreadsheets().get(spreadsheetId=self.spreadsheet_id, fields="sheets(properties(title))").execute()
            titles = [s.get('properties', {}).get('title', '').strip() for s in meta.get('sheets', [])]
            for candidate in ["DATOS GENERAL", "DATOS GENERALES"]:
                for t in titles:
                    if t.upper() == candidate.upper():
                        self._sheet_name_datos_general = t
                        return t
            for t in titles:
                if t.upper().startswith("DATOS GENERAL"):
                    self._sheet_name_datos_general = t
                    return t
        except Exception as e:
            print(f"[SheetsService] Aviso al consultar pestañas de la hoja: {e}")
        self._sheet_name_datos_general = "DATOS GENERAL"
        return self._sheet_name_datos_general

    def get_fotos_normalizadas_tab_name(self) -> str:
        """Determina dinámicamente el nombre real de la pestaña de fotos normalizadas."""
        if self._sheet_name_fotos_norm:
            return self._sheet_name_fotos_norm
        self.ensure_connected()
        if not self._can_use_sheets_service():
            return "FOTOS NORMALIZADAS"
        try:
            meta = self.service.spreadsheets().get(spreadsheetId=self.spreadsheet_id, fields="sheets(properties(title))").execute()
            titles = [s.get('properties', {}).get('title', '').strip() for s in meta.get('sheets', [])]
            for candidate in ["FOTOS NORMALIZADAS", "FOTO NORMALIZADAS", "FOTOS NORMALIZADA"]:
                for t in titles:
                    if t.upper() == candidate.upper():
                        self._sheet_name_fotos_norm = t
                        return t
            for t in titles:
                if t.upper().startswith("FOTOS NORMALIZAD"):
                    self._sheet_name_fotos_norm = t
                    return t
        except Exception as e:
            print(f"[SheetsService] Aviso al consultar pestañas de la hoja: {e}")
        self._sheet_name_fotos_norm = "FOTOS NORMALIZADAS"
        return self._sheet_name_fotos_norm

    def get_fotos_normalizadas_catalogs(self) -> Dict[str, Dict[str, str]]:
        """Retorna catálogos separados por tipo (MUEBLE, TELA, MADERA, SWATCH)."""
        if hasattr(self, "_fn_catalogs_by_type") and self._fn_catalogs_by_type is not None:
            return self._fn_catalogs_by_type

        cats = {
            "MUEBLE": {},
            "TELA": {},
            "MADERA": {},
            "SWATCH": {}
        }
        if self._is_mcp_configured() and not self._has_injected_mock_sheets_service():
            if self._sku_catalog_cache is None:
                self._load_sku_catalog_cache()
            for sku_key, entry in (self._sku_catalog_cache or {}).items():
                if not isinstance(entry, dict):
                    continue
                lnk = str(entry.get("url_drive") or entry.get("url_foto") or entry.get("foto_mueble_link") or "").strip()
                if sku_key and lnk:
                    cats["MUEBLE"][sku_key.upper()] = lnk
            self._fn_catalogs_by_type = cats
            return cats

        self.ensure_connected()
        if not self._can_use_sheets_service():
            self._fn_catalogs_by_type = cats
            return cats

        try:
            tab_fn = self.get_fotos_normalizadas_tab_name()
            res = self.service.spreadsheets().values().get(
                spreadsheetId=self.spreadsheet_id,
                range=f"'{tab_fn}'!A4:P"
            ).execute()
            rows = res.get("values", [])
            for r in rows:
                # Mueble (Col B=idx 1, Col D=idx 3)
                if len(r) > 1 and r[1].strip() and len(r) > 3 and r[3].strip():
                    nom = r[1].strip().upper()
                    clean = os.path.splitext(nom)[0].strip()
                    cats["MUEBLE"][nom] = r[3].strip()
                    cats["MUEBLE"][clean] = r[3].strip()

                # Tela (Col F=idx 5, Col H=idx 7)
                if len(r) > 5 and r[5].strip() and len(r) > 7 and r[7].strip():
                    nom = r[5].strip().upper()
                    clean = os.path.splitext(nom)[0].strip()
                    cats["TELA"][nom] = r[7].strip()
                    cats["TELA"][clean] = r[7].strip()

                # Madera (Col J=idx 9, Col L=idx 11)
                if len(r) > 9 and r[9].strip() and len(r) > 11 and r[11].strip():
                    nom = r[9].strip().upper()
                    clean = os.path.splitext(nom)[0].strip()
                    cats["MADERA"][nom] = r[11].strip()
                    cats["MADERA"][clean] = r[11].strip()

                # Swatch (Col N=idx 13, Col P=idx 15)
                if len(r) > 13 and r[13].strip() and len(r) > 15 and r[15].strip():
                    nom = r[13].strip().upper()
                    clean = os.path.splitext(nom)[0].strip()
                    cats["SWATCH"][nom] = r[15].strip()
                    cats["SWATCH"][clean] = r[15].strip()
        except Exception as e:
            print(f"[SheetsService] Error cargando catálogos de FOTOS NORMALIZADAS: {e}")

        self._fn_catalogs_by_type = cats
        return cats

    def get_fotos_normalizadas_catalog(self) -> Dict[str, str]:
        """Compatibilidad: retorna diccionario general de FOTOS NORMALIZADAS priorizando MUEBLES."""
        cats = self.get_fotos_normalizadas_catalogs()
        merged = {}
        for t in ["SWATCH", "MADERA", "TELA", "MUEBLE"]:
            merged.update(cats.get(t, {}))
        self._fn_catalog = merged
        return merged

    def buscar_link_drive_inteligente(self, nombre_foto: str, tipo: str = "MUEBLE") -> str:
        """Busca el enlace de Google Drive para un nombre de foto usando Cloud MCP / catálogo exacto y Drive API sin mezclar tipos."""
        if not nombre_foto or not str(nombre_foto).strip() or str(nombre_foto).strip().upper() in ["N/A", "NONE", ""]:
            return ""

        nom = str(nombre_foto).strip()
        n_up = nom.upper()
        n_clean = os.path.splitext(n_up)[0].strip()

        # 1. Búsqueda exacta en catálogo específico según tipo
        cats = self.get_fotos_normalizadas_catalogs()
        tipo_key = "MUEBLE"
        t_upper = tipo.upper()
        if "TELA" in t_upper:
            tipo_key = "TELA"
        elif "MADERA" in t_upper:
            tipo_key = "MADERA"
        elif "SWATCH" in t_upper or "MUESTRA" in t_upper:
            tipo_key = "SWATCH"

        target_cat = cats.get(tipo_key, {})
        if n_up in target_cat:
            return target_cat[n_up]
        if n_clean in target_cat:
            return target_cat[n_clean]

        cache_key = f"{tipo_key}:{n_clean}"
        if cache_key in self._drive_link_cache:
            return self._drive_link_cache[cache_key]

        if tipo_key == "MUEBLE" and self._is_mcp_configured() and not self._has_injected_mock_sheets_service():
            mcp_info = self.get_sku_info(n_clean, force_refresh=False)
            if isinstance(mcp_info, dict):
                mcp_link = str(mcp_info.get("url_drive") or mcp_info.get("url_foto") or mcp_info.get("foto_mueble_link") or "").strip()
                if mcp_link:
                    target_cat[n_clean] = mcp_link
                    target_cat[n_up] = mcp_link
                    self._drive_link_cache[cache_key] = mcp_link
                    return mcp_link

        # 2. Búsqueda directa en Google Drive API por nombre exacto o stem de archivo
        self.ensure_connected()
        if not self.drive_service:
            return ""

        exact_names = [nom, n_clean] + [f"{n_clean}.{ext}" for ext in ("jpg", "png", "webp")]
        escaped_names = [name.replace("\\", "\\\\").replace("'", "\\'") for name in exact_names]
        exact_clauses = [f"name = '{name}'" for name in escaped_names]
        escaped_name = n_clean.replace("\\", "\\\\").replace("'", "\\'")
        query = (
            "(" + " or ".join(exact_clauses) + f" or name contains '{escaped_name}')"
            " and trashed = false"
        )
        try:
            response = self.drive_service.files().list(
                q=query,
                fields="files(id, name, mimeType)",
                pageSize=100,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True
            ).execute()
            files = [
                item for item in response.get("files", [])
                if item.get("mimeType") != "application/vnd.google-apps.folder"
            ]
            best_match = next(
                (
                    item for item in files
                    if os.path.splitext(item.get("name", "").strip())[0].upper() == n_clean
                ),
                files[0] if files else None
            )
            if best_match:
                link = f"https://drive.google.com/file/d/{best_match['id']}/view"
                target_cat[n_clean] = link
                target_cat[n_up] = link
                self._drive_link_cache[cache_key] = link
                return link
        except Exception as error:
            print(f"[SheetsService] Error buscando '{nom}' en Drive: {error}")
            return ""

        self._drive_link_cache[cache_key] = ""
        return ""

    def _stream_drive_media_http(self, drive_id: str, max_bytes: int = MAX_DRIVE_DOWNLOAD_BYTES) -> Optional[bytes]:
        """Descarga en streaming por HTTP con Bearer token (thread-safe, sin bloquear _drive_api_lock ni duplicar buffers)."""
        token = self._get_auth_bearer_token()
        if not token:
            return None
        url = f"https://www.googleapis.com/drive/v3/files/{drive_id}?alt=media&supportsAllDrives=true"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": "Mozilla/5.0",
            },
        )
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            clen_hdr = resp.headers.get("Content-Length")
            if clen_hdr and clen_hdr.isdigit() and int(clen_hdr) > max_bytes:
                raise RuntimeError(
                    f"La foto supera el límite seguro de memoria ({int(clen_hdr) / (1024 * 1024):.1f} MB > {max_bytes // (1024 * 1024)} MB)."
                )
            chunks: List[bytes] = []
            total = 0
            while True:
                chunk = resp.read(262_144)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise RuntimeError(
                        f"La foto supera el límite seguro de memoria ({max_bytes // (1024 * 1024)} MB)."
                    )
                chunks.append(chunk)
            data = b"".join(chunks)
            if data and not data[:15].lstrip().startswith(b"<"):
                return data
        return None

    def _drive_img_disk_path(self, drive_id: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(drive_id or "").strip())[:96] or "empty"
        return self._drive_img_disk_cache_dir / f"{safe}.bin"

    def _read_drive_img_disk_cache(self, drive_id: str) -> Optional[bytes]:
        try:
            p = self._drive_img_disk_path(drive_id)
            if p.is_file():
                sz = p.stat().st_size
                if 32 <= sz <= MAX_DRIVE_DOWNLOAD_BYTES:
                    raw = p.read_bytes()
                    if raw:
                        try:
                            os.utime(p, None)
                        except Exception:
                            pass
                        return raw
        except Exception:
            pass
        return None

    def _write_drive_img_disk_cache(self, drive_id: str, data: bytes) -> None:
        if not drive_id or not data or len(data) > MAX_DRIVE_DOWNLOAD_BYTES:
            return
        try:
            cache_dir = self._drive_img_disk_cache_dir
            cache_dir.mkdir(parents=True, exist_ok=True)
            dest = self._drive_img_disk_path(drive_id)
            tmp = dest.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(dest)
            # Evicción LRU ligera si la carpeta excede 220 MB
            max_disk_bytes = 220 * 1024 * 1024
            entries = []
            total_sz = 0
            for f in cache_dir.iterdir():
                if f.is_file() and f.suffix == ".bin":
                    try:
                        st_info = f.stat()
                        total_sz += st_info.st_size
                        entries.append((st_info.st_mtime, st_info.st_size, f))
                    except Exception:
                        continue
            if total_sz > max_disk_bytes:
                entries.sort(key=lambda x: x[0])
                for _, fsz, fp in entries:
                    if total_sz <= int(max_disk_bytes * 0.8):
                        break
                    try:
                        fp.unlink(missing_ok=True)
                        total_sz -= fsz
                    except Exception:
                        pass
        except Exception:
            pass

    def get_drive_file_bytes(self, drive_id: str, raise_on_error: bool = False) -> Optional[bytes]:
        """Descarga el contenido binario de una imagen directamente desde Google Drive API autenticada (caché LRU RAM + disco)."""
        from services.observability import classify_error, log_event, observe_call, safe_error_text

        if not drive_id:
            if raise_on_error:
                raise RuntimeError("Google Drive no está conectado o falta el ID del archivo.")
            return None
        cached_bytes = self._drive_file_bytes_cache.get(drive_id)
        if cached_bytes:
            return cached_bytes
        disk_bytes = self._read_drive_img_disk_cache(drive_id)
        if disk_bytes:
            self._drive_file_bytes_cache[drive_id] = disk_bytes
            return disk_bytes
        self.ensure_connected()
        if not self.drive_service:
            if raise_on_error:
                raise RuntimeError("Google Drive no está conectado o falta el ID del archivo.")
            return None
        try:
            with observe_call("sheets_service", "get_drive_file_bytes") as obs:
                data: Optional[bytes] = None
                try:
                    data = self._stream_drive_media_http(drive_id)
                except RuntimeError:
                    raise
                except Exception:
                    data = None

                if not data:
                    with self._drive_api_lock:
                        request = self.drive_service.files().get_media(fileId=drive_id, supportsAllDrives=True)
                        raw = request.execute()
                        if isinstance(raw, (bytes, bytearray)) and raw:
                            if len(raw) > MAX_DRIVE_DOWNLOAD_BYTES:
                                raise RuntimeError(
                                    f"La foto supera el límite seguro de memoria ({MAX_DRIVE_DOWNLOAD_BYTES // (1024 * 1024)} MB)."
                                )
                            data = bytes(raw)
                        elif MediaIoBaseDownload is not None:
                            fh = io.BytesIO()
                            downloader = MediaIoBaseDownload(fh, request, chunksize=512 * 1024)
                            done = False
                            while not done:
                                _, done = downloader.next_chunk()
                                if fh.tell() > MAX_DRIVE_DOWNLOAD_BYTES:
                                    raise RuntimeError(
                                        f"La foto supera el límite seguro de memoria ({MAX_DRIVE_DOWNLOAD_BYTES // (1024 * 1024)} MB)."
                                    )
                            data = fh.getvalue()
                if data:
                    self._drive_file_bytes_cache[drive_id] = data
                    self._write_drive_img_disk_cache(drive_id, data)
                    obs["meta"]["bytes"] = len(data)
                else:
                    obs["status"] = "degraded"
                return data
        except Exception as e:
            log_event(
                "sheets.drive_download.failed",
                service="sheets_service",
                operation="get_drive_file_bytes",
                level="warning",
                status="error",
                error_class=classify_error(e),
                meta={"error": safe_error_text(e, 220)},
            )
            if raise_on_error:
                raise RuntimeError(f"Falló la descarga autenticada de Drive: {e}") from e
            return None

    def _get_auth_bearer_token(self) -> str:
        """Devuelve un Bearer token vigente para descargar miniaturas incluso de archivos privados."""
        creds = self._active_creds
        if creds is None:
            return ""
        try:
            if not getattr(creds, "valid", False) or not getattr(creds, "token", ""):
                from google.auth.transport.requests import Request as GoogleAuthRequest
                with self._drive_api_lock:
                    if not getattr(creds, "valid", False) or not getattr(creds, "token", ""):
                        creds.refresh(GoogleAuthRequest())
            return str(getattr(creds, "token", "") or "").strip()
        except Exception:
            return str(getattr(creds, "token", "") or "").strip()

    def ensure_public_read_permission(self, file_id: str) -> tuple[bool, str]:
        """Garantiza permiso 'Cualquiera con el enlace (lector)' en Drive (con supportsAllDrives=True y lock)."""
        from services.observability import classify_error, log_event, observe_call, safe_error_text

        clean_id = str(file_id or "").strip()
        if not clean_id:
            return False, "ID de archivo vacío"
        self.ensure_connected()
        if not self.drive_service:
            return False, "Google Drive no conectado"

        create_err = ""
        try:
            with observe_call("sheets_service", "ensure_public_read_permission"):
                with self._drive_api_lock:
                    self.drive_service.permissions().create(
                        fileId=clean_id,
                        body={"role": "reader", "type": "anyone"},
                        supportsAllDrives=True,
                    ).execute()
            status = (True, "Cualquiera con el enlace (lector)")
            self._last_permission_status[clean_id] = status
            return status
        except Exception as exc:
            create_err = str(exc)
            log_event(
                "sheets.permission.create_failed",
                service="sheets_service",
                operation="ensure_public_read_permission",
                level="warning",
                status="fallback",
                error_class=classify_error(exc),
                meta={"error": safe_error_text(exc, 220)},
            )

        # Verificar si ya tenía permiso público heredado o previo
        try:
            with self._drive_api_lock:
                plist = self.drive_service.permissions().list(
                    fileId=clean_id,
                    fields="permissions(id,type,role)",
                    supportsAllDrives=True,
                ).execute()
            for p in plist.get("permissions", []) or []:
                if p.get("type") == "anyone":
                    status = (True, "Cualquiera con el enlace (lector)")
                    self._last_permission_status[clean_id] = status
                    return status
        except Exception as exc_list:
            log_event(
                "sheets.permission.list_failed",
                service="sheets_service",
                operation="ensure_public_read_permission",
                level="warning",
                status="error",
                error_class=classify_error(exc_list),
                meta={"error": safe_error_text(exc_list, 220)},
            )

        status = (False, f"No se pudo hacer público ({safe_error_text(create_err, 120)})")
        self._last_permission_status[clean_id] = status
        return status

    def inspect_drive_item_permissions(self, file_id: str) -> Dict[str, Any]:
        """Revisa si una carpeta o archivo en Drive es público ('Cualquiera con el enlace') o privado."""
        clean_id = str(file_id or "").strip()
        if not clean_id:
            return {"ok": False, "is_public": False, "summary": "ID vacío", "permissions": [], "error": "ID vacío"}
        self.ensure_connected()
        if not self.drive_service:
            return {"ok": False, "is_public": False, "summary": "Sin conexión", "permissions": [], "error": "Drive no conectado"}
        try:
            with self._drive_api_lock:
                meta = self.drive_service.files().get(
                    fileId=clean_id,
                    fields="id,name,mimeType,permissions(id,type,role,domain)",
                    supportsAllDrives=True,
                ).execute()
            perms = meta.get("permissions") or []
            if not perms:
                with self._drive_api_lock:
                    plist = self.drive_service.permissions().list(
                        fileId=clean_id,
                        fields="permissions(id,type,role,domain)",
                        supportsAllDrives=True,
                    ).execute()
                perms = plist.get("permissions") or []
            is_public = any(p.get("type") == "anyone" for p in perms)
            has_domain = any(p.get("type") == "domain" for p in perms)
            if is_public:
                summary = "🌐 Público (cualquiera con el enlace)"
            elif has_domain:
                summary = "🏢 Solo dominio (privado para externos)"
            else:
                summary = "🔒 Privado (restringido)"
            return {
                "ok": True,
                "id": clean_id,
                "name": meta.get("name", ""),
                "is_public": is_public,
                "summary": summary,
                "permissions": perms,
                "error": "",
            }
        except Exception as exc:
            return {
                "ok": False,
                "id": clean_id,
                "name": "",
                "is_public": False,
                "summary": "⚠️ No se pudo revisar",
                "permissions": [],
                "error": str(exc),
            }

    def repair_folder_public_permissions(self, folder_id: str, max_files: int = 250) -> Dict[str, Any]:
        """Hace pública ('Cualquiera con el enlace') una carpeta y las fotos dentro de ella."""
        clean_id = str(folder_id or "").strip()
        if not clean_id:
            return {"ok": False, "folder_public": False, "updated": 0, "failed": 0, "error": "ID de carpeta vacío"}
        folder_ok, folder_msg = self.ensure_public_read_permission(clean_id)
        files = self.get_drive_folder_files(clean_id, recursive=True, max_depth=3, ttl=0)
        updated = 0
        failed = 0
        errors: List[str] = []
        for item in files[:max_files]:
            fid = str(item.get("id") or "").strip()
            if not fid:
                continue
            ok_f, msg_f = self.ensure_public_read_permission(fid)
            if ok_f:
                updated += 1
            else:
                failed += 1
                if len(errors) < 5:
                    errors.append(f"{item.get('name', fid)}: {msg_f}")
        return {
            "ok": folder_ok or updated > 0,
            "folder_public": folder_ok,
            "folder_msg": folder_msg,
            "total_files": len(files),
            "updated": updated,
            "failed": failed,
            "errors": errors,
        }

    @staticmethod
    def extract_drive_file_id_from_url(url_or_id: str) -> str:
        """Extrae el fileId de cualquier enlace de Google Drive / lh3 o devuelve el ID si ya viene limpio."""
        raw = str(url_or_id or "").strip()
        if not raw:
            return ""
        for pat in (
            r"/file/d/([a-zA-Z0-9_-]{15,})",
            r"/d/([a-zA-Z0-9_-]{15,})",
            r"[?&]id=([a-zA-Z0-9_-]{15,})",
        ):
            m = re.search(pat, raw)
            if m:
                return m.group(1)
        if re.fullmatch(r"[a-zA-Z0-9_-]{18,}", raw):
            return raw
        return ""

    def _download_thumbnail_url(self, url: str, use_auth: bool = True) -> Optional[bytes]:
        if not url:
            return None
        hi_url = re.sub(r"=s\d+", "=s320", url)
        base_headers = {"User-Agent": "Mozilla/5.0"}
        attempts = []
        token = self._get_auth_bearer_token() if use_auth else ""
        if token:
            attempts.append({**base_headers, "Authorization": f"Bearer {token}"})
        attempts.append(base_headers)
        for headers in attempts:
            try:
                req = urllib.request.Request(hi_url, headers=headers)
                with urllib.request.urlopen(req, timeout=4.0) as resp:
                    t_data = resp.read(2_000_000)
                if t_data and len(t_data) > 100 and not t_data[:20].lstrip().startswith(b"<"):
                    return t_data
            except Exception:
                continue
        return None

    def get_drive_thumbnail_bytes(
        self,
        drive_id: str,
        thumbnail_link: str = "",
        allow_full_fallback: bool = True,
    ) -> Optional[bytes]:
        """Obtiene una miniatura ligera (~15 KB) confiable desde Drive con cascada de respaldo para que las fotos siempre se vean."""
        clean_id = self.extract_drive_file_id_from_url(drive_id) or str(drive_id or "").strip()
        if not clean_id:
            return None
        thumb_key = f"thumb:{clean_id}"
        cached = self._drive_file_bytes_cache.get(thumb_key) or self._drive_file_bytes_cache.get(clean_id)
        if cached:
            return cached

        try:
            self.ensure_connected()
        except Exception:
            pass

        t_url = (thumbnail_link or "").strip()
        if t_url:
            t_data = self._download_thumbnail_url(t_url)
            if t_data:
                self._drive_file_bytes_cache[thumb_key] = t_data
                return t_data

        # Si el thumbnailLink venía vacío o vencido (del caché en disco), pedir uno fresco a Drive API
        file_size = 0
        if self.drive_service:
            try:
                with self._drive_api_lock:
                    meta = self.drive_service.files().get(
                        fileId=clean_id,
                        fields="thumbnailLink,size",
                        supportsAllDrives=True,
                    ).execute()
                try:
                    file_size = int(meta.get("size") or 0)
                except Exception:
                    file_size = 0
                fresh_url = (meta.get("thumbnailLink") or "").strip()
                if fresh_url and fresh_url != t_url:
                    t_data = self._download_thumbnail_url(fresh_url)
                    if t_data:
                        self._drive_file_bytes_cache[thumb_key] = t_data
                        return t_data
            except Exception:
                pass

        # Respaldo CDN de Google Drive (funciona incluso cuando thumbnailLink no está disponible o venció)
        cdn_candidates = (
            f"https://lh3.googleusercontent.com/d/{clean_id}=s320",
            f"https://drive.google.com/thumbnail?id={clean_id}&sz=w400",
        )
        for cdn_url in cdn_candidates:
            t_data = self._download_thumbnail_url(cdn_url)
            if t_data:
                self._drive_file_bytes_cache[thumb_key] = t_data
                return t_data

        # Respaldo definitivo: descargar el archivo por Drive API y generar miniatura JPEG cacheada (hasta 15 MB)
        if allow_full_fallback and (file_size == 0 or file_size <= 15_000_000):
            full_b = self.get_drive_file_bytes(clean_id)
            if full_b:
                try:
                    from modules.ui_helpers import make_thumbnail_bytes
                    mini = make_thumbnail_bytes(full_b, max_dim=320)
                    if mini:
                        self._drive_file_bytes_cache[thumb_key] = mini
                        return mini
                except Exception:
                    self._drive_file_bytes_cache[thumb_key] = full_b
                    return full_b
        return None

    def _get_scoped_subfolder_ids(self, folder_id: str, max_depth: int = 2, max_folders: int = 60) -> List[str]:
        """Obtiene la carpeta raíz y sus subcarpetas directas para acotar búsquedas en Drive sin escanear toda la cuenta."""
        clean_root = str(folder_id or "").strip().replace("'", "")
        if not clean_root:
            return []
        cached = self._drive_subfolder_ids_cache.get(clean_root)
        if cached and (time.time() - cached[0]) < 600.0 and cached[1]:
            return list(cached[1])

        scoped = [clean_root]
        seen = {clean_root}
        frontier = [clean_root]
        if self.drive_service:
            for _ in range(max_depth):
                if not frontier or len(scoped) >= max_folders:
                    break
                next_frontier: List[str] = []
                for start in range(0, len(frontier), 25):
                    batch = frontier[start:start + 25]
                    parent_clause = " or ".join(f"'{pid}' in parents" for pid in batch)
                    fq = f"({parent_clause}) and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
                    try:
                        with self._drive_api_lock:
                            fres = self.drive_service.files().list(
                                q=fq,
                                pageSize=100,
                                fields="files(id)",
                                supportsAllDrives=True,
                                includeItemsFromAllDrives=True,
                            ).execute()
                        for item in fres.get("files", []) or []:
                            cid = str(item.get("id") or "").strip().replace("'", "")
                            if cid and cid not in seen:
                                seen.add(cid)
                                scoped.append(cid)
                                next_frontier.append(cid)
                                if len(scoped) >= max_folders:
                                    break
                    except Exception:
                        break
                frontier = next_frontier
        self._drive_subfolder_ids_cache[clean_root] = (time.time(), list(scoped))
        return scoped

    def search_drive_images_live(
        self,
        query_text: str,
        limit: int = 30,
        folder_id: str = "",
    ) -> List[Dict[str, str]]:
        """Busca imágenes frescas acotadas estrictamente dentro de folder_id y sus subcarpetas."""
        if not folder_id or not query_text or not str(query_text).strip() or limit <= 0:
            return []
        self.ensure_connected()
        if not self.drive_service:
            return []

        q_str = str(query_text).strip()
        words = [w for w in re.split(r'[\s_\-\.]+', q_str) if len(w) >= 2 and not w.isdigit()]
        if not words:
            return []

        escaped_words = [
            w.replace("\\", "\\\\").replace("'", "\\'")
            for w in words[:4]
        ]
        clauses = " and ".join(f"name contains '{word}'" for word in escaped_words)
        scoped_parent_ids = self._get_scoped_subfolder_ids(folder_id)
        if not scoped_parent_ids:
            return []

        try:
            results = []
            seen_ids = set()

            for start in range(0, len(scoped_parent_ids), 25):
                if len(results) >= limit:
                    break
                batch_ids = scoped_parent_ids[start:start + 25]
                parent_clause = " or ".join(f"'{pid}' in parents" for pid in batch_ids)
                query = (
                    f"({parent_clause}) and ({clauses}) and trashed = false "
                    "and (mimeType contains 'image/' or mimeType = 'application/vnd.google-apps.shortcut')"
                )
                with self._drive_api_lock:
                    response = self.drive_service.files().list(
                        q=query,
                        pageSize=max(1, limit - len(results)),
                        fields="files(id,name,mimeType,webViewLink,thumbnailLink)",
                        supportsAllDrives=True,
                        includeItemsFromAllDrives=True,
                    ).execute()

                for file in response.get("files", []) or []:
                    file_id = file.get("id")
                    if not file_id or file_id in seen_ids:
                        continue
                    seen_ids.add(file_id)
                    results.append({
                        "id": file_id,
                        "name": file.get("name", ""),
                        "link": file.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view",
                        "thumbnailLink": file.get("thumbnailLink", ""),
                    })
                    if len(results) >= limit:
                        break

            return results
        except Exception as e:
            print(f"[SheetsService] Error buscando imágenes en Drive: {e}")
            raise RuntimeError(
                f"Falló la búsqueda de fotos en FOTOS BASE: {e}"
            ) from e

    def copy_and_rename_drive_file(self, file_id: str, new_name: str, root_id: str, relative_path: str) -> str:
        self.ensure_connected()
        if not self.drive_service:
            raise RuntimeError("Google Drive no está conectado.")

        parts = [p for p in relative_path.replace('\\', '/').split('/') if p]
        current_parent = root_id
        for part in parts:
            current_parent = self.get_or_create_drive_folder(current_parent, part)
            if not current_parent:
                raise RuntimeError(f"No se pudo encontrar o crear la carpeta '{part}' en Drive.")

        try:
            escaped_name = new_name.replace("\\", "\\\\").replace("'", "\\'")
            query = f"'{current_parent}' in parents and name='{escaped_name}' and trashed=false"
            page_token = None
            existing_files = []
            while True:
                response = self.drive_service.files().list(
                    q=query,
                    fields='nextPageToken,files(id,name,mimeType,webViewLink,md5Checksum)',
                    pageToken=page_token,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True
                ).execute()
                existing_files.extend(response.get('files', []))
                page_token = response.get('nextPageToken')
                if page_token:
                    continue
                break

            existing_file = next((
                item for item in existing_files
                if item.get('mimeType') not in (
                    'application/vnd.google-apps.shortcut',
                    'application/vnd.google-apps.folder',
                )
            ), None)

            if existing_file:
                self._invalidate_drive_catalog_caches()
                self.ensure_public_read_permission(existing_file['id'])
                return existing_file.get('webViewLink') or (
                    f"https://drive.google.com/file/d/{existing_file['id']}/view?usp=sharing"
                )
            copied = self.drive_service.files().copy(
                fileId=file_id,
                body={'name': new_name, 'parents': [current_parent]},
                supportsAllDrives=True,
                fields='id,webViewLink'
            ).execute()
            if not copied.get('id'):
                raise RuntimeError("Drive no devolvió el ID del archivo copiado.")
            self._invalidate_drive_catalog_caches()
            self.ensure_public_read_permission(copied['id'])
            return copied.get('webViewLink') or (
                f"https://drive.google.com/file/d/{copied['id']}/view?usp=sharing"
            )
        except Exception as e:
            error_details = str(e)
            error_content = getattr(e, "content", b"")
            if isinstance(error_content, bytes):
                error_details += error_content.decode("utf-8", errors="replace")
            else:
                error_details += str(error_content)
            if "storageQuotaExceeded" in error_details:
                raise RuntimeError(
                    "La cuenta de servicio de Google no tiene cuota para crear "
                    "copias en FOTOS FINAL. Darle más permisos no lo resuelve: "
                    "se necesita autorizar una cuenta de Google con OAuth o "
                    "guardar el destino en una Unidad compartida."
                ) from e
            raise RuntimeError(f"No se pudo copiar '{new_name}' a Google Drive: {e}") from e

    def get_or_create_drive_folder(self, parent_id: str, folder_name: str):
        if not parent_id or not folder_name:
            return None
        self.ensure_connected()
        if not self.drive_service:
            return None
        escaped_folder = str(folder_name).replace("\\", "\\\\").replace("'", "\\'")
        query = (
            f"'{parent_id}' in parents and name='{escaped_folder}' "
            "and mimeType='application/vnd.google-apps.folder' and trashed=false"
        )
        try:
            with self._drive_api_lock:
                res = self.drive_service.files().list(
                    q=query,
                    fields='files(id)',
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                ).execute()
            files = res.get('files', [])
            if files:
                return files[0]['id']
            metadata = {
                'name': str(folder_name),
                'mimeType': 'application/vnd.google-apps.folder',
                'parents': [parent_id]
            }
            with self._drive_api_lock:
                folder = self.drive_service.files().create(
                    body=metadata,
                    fields='id',
                    supportsAllDrives=True,
                ).execute()
            folder_id = folder.get('id')
            if folder_id:
                self._invalidate_drive_catalog_caches()
                self.ensure_public_read_permission(folder_id)
            return folder_id
        except Exception as e:
            print(f'Error getting/creating folder {folder_name}: {e}')
            return None

    def upload_image_bytes_to_path(self, file_bytes: bytes, filename: str, root_id: str, relative_path: str):
        self.ensure_connected()
        if not self.drive_service: return None
        parts = [p for p in relative_path.replace('\\', '/').split('/') if p]
        current_parent = root_id
        for part in parts:
            current_parent = self.get_or_create_drive_folder(current_parent, part)
            if not current_parent: return None
        return self.upload_image_bytes_to_drive(file_bytes, filename, current_parent)

    def upload_file_bytes_to_drive(
        self,
        data: bytes,
        filename: str,
        folder_id: str,
        mime_type: Optional[str] = None,
    ) -> Optional[str]:
        """Sube cualquier archivo (imagen o documento) a una carpeta de Google Drive e invalida cachés al instante."""
        from services.observability import classify_error, log_event, observe_call, safe_error_text

        if not data or not folder_id:
            return None
        self.ensure_connected()
        if not self.drive_service:
            return None
        try:
            with observe_call("sheets_service", "upload_file_bytes_to_drive", meta={"bytes": len(data)}) as obs:
                clean_name = str(filename or "archivo").strip() or "archivo"
                mime = (mime_type or "").strip() or self.guess_mime_type(clean_name, default="application/octet-stream")
                obs["meta"]["mime_type"] = mime
                media_cls = MediaIoBaseUpload
                if media_cls is None:
                    try:
                        from googleapiclient.http import MediaIoBaseUpload as _mcls
                        media_cls = _mcls
                    except Exception:
                        media_cls = None
                media = media_cls(io.BytesIO(data), mimetype=mime, resumable=True) if media_cls is not None else io.BytesIO(data)
                file_metadata = {
                    "name": clean_name,
                    "parents": [folder_id],
                }
                with self._drive_api_lock:
                    uploaded = self.drive_service.files().create(
                        body=file_metadata,
                        media_body=media,
                        fields="id, name, webViewLink",
                        supportsAllDrives=True,
                    ).execute()
                file_id = uploaded.get("id")
                if file_id:
                    self._invalidate_drive_catalog_caches()
                    self.ensure_public_read_permission(file_id)
                    link = f"https://drive.google.com/file/d/{file_id}/view?usp=sharing"
                    stem = os.path.splitext(clean_name)[0].strip().upper()
                    if self._drive_catalog is not None:
                        self._drive_catalog[clean_name.upper()] = link
                        self._drive_catalog[stem] = link
                    if self._fn_catalog is not None:
                        self._fn_catalog[clean_name.upper()] = link
                        self._fn_catalog[stem] = link
                    return link
                return uploaded.get("webViewLink")
        except Exception as e:
            log_event(
                "sheets.drive_upload.failed",
                service="sheets_service",
                operation="upload_file_bytes_to_drive",
                level="error",
                status="error",
                error_class=classify_error(e),
                meta={"error": safe_error_text(e, 220)},
            )
            return None

    def upload_image_bytes_to_drive(self, file_bytes: bytes, filename: str, folder_id: str) -> Optional[str]:
        """Sube una imagen binaria directamente a una carpeta de Google Drive y retorna su URL oficial."""
        if not file_bytes:
            return None
        mime = self.guess_mime_type(filename, default="image/png")
        return self.upload_file_bytes_to_drive(file_bytes, filename, folder_id, mime_type=mime)

    def get_recent_drive_images(self, limit: int = 250) -> List[Dict[str, str]]:
        """Obtiene de inmediato las fotos más recientemente subidas o modificadas en Google Drive (sin llamadas recursivas lentas, ~1 seg)."""
        self.ensure_connected()
        if not self.drive_service:
            return []
        try:
            res = self.drive_service.files().list(
                q="mimeType contains 'image/' and trashed = false",
                orderBy="modifiedTime desc",
                pageSize=limit,
                fields="files(id, name, webViewLink)",
                supportsAllDrives=True,
                includeItemsFromAllDrives=True
            ).execute()
            results = []
            for f in res.get("files", []):
                clean_name = os.path.splitext(f["name"])[0].strip()
                results.append({
                    "id": f["id"],
                    "name": clean_name,
                    "filename": f["name"],
                    "link": f.get("webViewLink") or f"https://drive.google.com/file/d/{f['id']}/view",
                    "subcarpeta": "Drive Nube"
                })
            return results
        except Exception as e:
            print(f"[SheetsService] Error obteniendo fotos recientes de Drive: {e}")
            return []

    @staticmethod
    def _norm_drive_name(name: str) -> str:
        raw = unicodedata.normalize("NFKD", str(name or "").strip())
        stripped = "".join(ch for ch in raw if not unicodedata.combining(ch))
        return re.sub(r"\s+", " ", stripped).strip().lower()

    def find_drive_folder_by_path(
        self,
        path_levels: List[tuple],
        fallback_id: str = "",
    ) -> str:
        """Resuelve dinámicamente el folderId de Drive (primero ID directo/caché, luego búsqueda directa de hoja en 1 consulta, luego ruta)."""
        if fallback_id:
            return fallback_id
        if not path_levels:
            return fallback_id
        cache_key = "|".join(",".join(lvl) for lvl in path_levels)
        if cache_key in self._resolved_folder_ids and self._resolved_folder_ids[cache_key]:
            return self._resolved_folder_ids[cache_key]

        self.ensure_connected()
        if not self.drive_service:
            return fallback_id

        folder_mime = "application/vnd.google-apps.folder"
        try:
            # 1) Búsqueda ultra-rápida de 1 sola consulta por el nombre de la carpeta final (hoja)
            leaf_aliases = [a for a in path_levels[-1] if a]
            norm_leaf_aliases = [self._norm_drive_name(a) for a in leaf_aliases]
            if leaf_aliases:
                leaf_clauses = " or ".join(
                    f"name = '{str(a).replace(chr(92), chr(92)*2).replace(chr(39), chr(92)+chr(39))}'"
                    for a in leaf_aliases[:4]
                )
                with self._drive_api_lock:
                    leaf_res = self.drive_service.files().list(
                        q=f"mimeType='{folder_mime}' and ({leaf_clauses}) and trashed=false",
                        fields="files(id,name,parents)",
                        pageSize=30,
                        supportsAllDrives=True,
                        includeItemsFromAllDrives=True,
                    ).execute()
                leaf_files = [
                    f for f in leaf_res.get("files", [])
                    if self._norm_drive_name(f.get("name", "")) in norm_leaf_aliases
                ]
                if len(leaf_files) == 1:
                    resolved = leaf_files[0]["id"]
                    self._resolved_folder_ids[cache_key] = resolved
                    self._save_disk_catalog_cache()
                    return resolved

            # 2) Recorrido por niveles si hay ambigüedad o variación de acentos
            root_aliases = [self._norm_drive_name(a) for a in path_levels[0] if a]
            first_term = str(path_levels[0][0]).replace("\\", "\\\\").replace("'", "\\'")
            with self._drive_api_lock:
                res = self.drive_service.files().list(
                    q=f"mimeType='{folder_mime}' and name contains '{first_term}' and trashed=false",
                    fields="files(id,name)",
                    pageSize=50,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                ).execute()
            current_ids = [
                f["id"]
                for f in res.get("files", [])
                if self._norm_drive_name(f.get("name", "")) in root_aliases
            ]
            if not current_ids:
                current_ids = [f["id"] for f in res.get("files", []) if f.get("id")]

            for level_aliases in path_levels[1:]:
                if not current_ids:
                    break
                norm_aliases = [self._norm_drive_name(a) for a in level_aliases if a]
                parent_clause = " or ".join(f"'{pid}' in parents" for pid in current_ids[:15])
                with self._drive_api_lock:
                    child_res = self.drive_service.files().list(
                        q=f"({parent_clause}) and mimeType='{folder_mime}' and trashed=false",
                        fields="files(id,name)",
                        pageSize=200,
                        supportsAllDrives=True,
                        includeItemsFromAllDrives=True,
                    ).execute()
                children = child_res.get("files", [])
                exact_ids = [
                    f["id"]
                    for f in children
                    if self._norm_drive_name(f.get("name", "")) in norm_aliases
                ]
                if not exact_ids:
                    exact_ids = [
                        f["id"]
                        for f in children
                        if any(
                            alias and (
                                alias in self._norm_drive_name(f.get("name", ""))
                                or self._norm_drive_name(f.get("name", "")) in alias
                            )
                            for alias in norm_aliases
                        )
                    ]
                current_ids = exact_ids

            resolved = current_ids[0] if current_ids else ""
            if resolved:
                self._resolved_folder_ids[cache_key] = resolved
                self._save_disk_catalog_cache()
                return resolved
        except Exception as e:
            print(f"[SheetsService] Error resolviendo ruta de carpeta Drive ({cache_key}): {e}")

        if fallback_id:
            self._resolved_folder_ids[cache_key] = fallback_id
            return fallback_id
        return ""

    def _schedule_bg_drive_refresh(
        self,
        stale_roots: Dict[str, str],
        recursive: bool,
        max_depth: int,
    ) -> None:
        """Refresca en segundo plano carpetas vencidas sin bloquear la interfaz en conexiones lentas."""
        if not stale_roots:
            return
        to_fetch: Dict[str, str] = {}
        with self._bg_refresh_lock:
            for k, fid in stale_roots.items():
                sig = f"{fid}:{int(recursive)}:{max_depth}"
                if sig not in self._bg_refresh_inflight:
                    self._bg_refresh_inflight.add(sig)
                    to_fetch[k] = fid
        if not to_fetch:
            return

        def _worker() -> None:
            try:
                self.get_multiple_drive_folders_files(
                    to_fetch,
                    recursive=recursive,
                    max_depth=max_depth,
                    ttl=0,
                    stale_ok=False,
                )
            except Exception:
                pass
            finally:
                with self._bg_refresh_lock:
                    for fid in to_fetch.values():
                        self._bg_refresh_inflight.discard(f"{fid}:{int(recursive)}:{max_depth}")

        t = threading.Thread(target=_worker, name="bg-drive-catalog-refresh", daemon=True)
        t.start()

    def get_multiple_drive_folders_files(
        self,
        folder_map: Dict[str, str],
        recursive: bool = True,
        max_depth: int = 4,
        ttl: int = 1800,
        stale_ok: bool = True,
    ) -> Dict[str, List[Dict[str, str]]]:
        """Escanea múltiples carpetas raíz de Google Drive simultáneamente en un solo BFS por lotes (con soporte a accesos directos y stale-while-revalidate)."""
        from services.observability import classify_error, log_event, observe_call, safe_error_text

        now = time.time()
        max_stale_age = 86400.0  # 24h máximo para servir al instante y refrescar en segundo plano
        results: Dict[str, List[Dict[str, str]]] = {}
        pending_roots: Dict[str, str] = {}
        stale_roots: Dict[str, str] = {}
        cache_hits = 0

        for key, fid in folder_map.items():
            if not fid:
                results[key] = []
                continue
            cache_key = f"{fid}:{int(recursive)}:{max_depth}"
            cached = self._drive_folder_tree_cache.get(cache_key)
            if not cached and max_depth < 4:
                for alt_depth in (4, 3, 2):
                    if alt_depth >= max_depth:
                        alt_cached = self._drive_folder_tree_cache.get(f"{fid}:{int(recursive)}:{alt_depth}")
                        if alt_cached and (ttl > 0) and ((now - alt_cached[0]) < (max_stale_age if stale_ok else ttl)):
                            cached = alt_cached
                            break
            if cached and ttl > 0 and (now - cached[0]) < ttl:
                results[key] = list(cached[1])
                cache_hits += 1
            elif cached and stale_ok and ttl > 0 and len(cached[1]) > 0 and (now - cached[0]) < max_stale_age:
                results[key] = list(cached[1])
                stale_roots[key] = fid
                cache_hits += 1
            else:
                pending_roots[key] = fid
                results[key] = []

        if stale_roots:
            self._schedule_bg_drive_refresh(stale_roots, recursive=recursive, max_depth=max_depth)

        if not pending_roots:
            log_event(
                "sheets.drive_bfs.cache_hit",
                service="sheets_service",
                operation="get_multiple_drive_folders_files",
                level="info",
                status="ok",
                meta={"roots": len(folder_map), "cache_hits": cache_hits, "bg_refresh": len(stale_roots)},
            )
            return results

        self.ensure_connected()
        if not self.drive_service:
            return results

        with observe_call(
            "sheets_service",
            "get_multiple_drive_folders_files",
            meta={"pending_roots": len(pending_roots), "cache_hits": cache_hits},
        ) as obs:
            image_exts = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic", ".tiff", ".gif", ".jfif", ".avif")
            folder_mime = "application/vnd.google-apps.folder"
            shortcut_mime = "application/vnd.google-apps.shortcut"
            collected: Dict[str, List[Dict[str, str]]] = {k: [] for k in pending_roots}
            had_error = False
            api_calls = 0

            # Mapa parent_folder_id -> Lista de (root_key, subcarpeta_label)
            current_level: Dict[str, List[tuple]] = {}
            visited_folders = set()
            subfolders_by_root: Dict[str, List[str]] = {r_fid: [r_fid] for r_fid in pending_roots.values()}
            for r_key, r_fid in pending_roots.items():
                current_level.setdefault(r_fid, []).append((r_key, ""))
                visited_folders.add(r_fid)

            depth = 0
            while current_level and depth <= max_depth:
                parent_ids = list(current_level.keys())
                next_level: Dict[str, List[tuple]] = {}
                # En depth == 0 consultar cada carpeta raíz por separado: en Drive API v3,
                # mezclar una carpeta sin permiso con carpetas compartidas en un mismo OR
                # puede devolver files=[] (HTTP 200) para TODO el lote.
                chunk_size = 1 if depth == 0 else 25

                def _fetch_batch_files(ids_group: List[str]) -> Tuple[List[Dict[str, Any]], bool]:
                    nonlocal api_calls, had_error
                    p_clause = " or ".join(f"'{pid}' in parents" for pid in ids_group)
                    q_str = f"({p_clause}) and trashed = false"
                    p_token = None
                    batch_files: List[Dict[str, Any]] = []
                    batch_failed = False
                    try:
                        while True:
                            api_calls += 1
                            with self._drive_api_lock:
                                res = self.drive_service.files().list(
                                    q=q_str,
                                    fields="nextPageToken,files(id,name,mimeType,parents,thumbnailLink,shortcutDetails)",
                                    pageSize=1000,
                                    pageToken=p_token,
                                    supportsAllDrives=True,
                                    includeItemsFromAllDrives=True,
                                ).execute()
                            batch_files.extend(res.get("files", []) or [])
                            p_token = res.get("nextPageToken")
                            if not p_token:
                                break
                    except Exception as e:
                        batch_failed = True
                        had_error = True
                        obs["status"] = "degraded"
                        obs["error_class"] = classify_error(e)
                        log_event(
                            "sheets.drive_bfs.batch_failed",
                            service="sheets_service",
                            operation="get_multiple_drive_folders_files",
                            level="warning",
                            status="degraded",
                            error_class=classify_error(e),
                            meta={"depth": depth, "batch_size": len(ids_group), "error": safe_error_text(e, 220)},
                        )
                    return batch_files, batch_failed

                for start in range(0, len(parent_ids), chunk_size):
                    batch_ids = parent_ids[start:start + chunk_size]
                    fetched_files, failed = _fetch_batch_files(batch_ids)
                    if (failed or not fetched_files) and len(batch_ids) > 1:
                        fetched_files = []
                        for single_pid in batch_ids:
                            sub_files, _ = _fetch_batch_files([single_pid])
                            fetched_files.extend(sub_files)

                    for f in fetched_files:
                        f_id = f.get("id", "")
                        name = f.get("name", "")
                        mime_type = f.get("mimeType", "")
                        if not f_id or not name or name.startswith("."):
                            continue
                        parents = f.get("parents") or []
                        matched_owners: List[tuple] = []
                        for p in parents:
                            if p in current_level:
                                matched_owners.extend(current_level[p])
                        if not matched_owners:
                            continue
                        eff_id = f_id
                        eff_mime = mime_type
                        if mime_type == shortcut_mime:
                            sc = f.get("shortcutDetails") or {}
                            target_id = sc.get("targetId", "")
                            target_mime = sc.get("targetMimeType", "")
                            if target_id:
                                eff_id = target_id
                            if target_mime:
                                eff_mime = target_mime

                        if eff_mime == folder_mime:
                            for r_key, _ in matched_owners:
                                r_fid_owner = pending_roots.get(r_key)
                                if r_fid_owner and eff_id not in subfolders_by_root.setdefault(r_fid_owner, [r_fid_owner]):
                                    subfolders_by_root[r_fid_owner].append(eff_id)
                            if recursive and depth < max_depth and eff_id not in visited_folders:
                                visited_folders.add(eff_id)
                                for r_key, _ in matched_owners:
                                    next_level.setdefault(eff_id, []).append((r_key, name))
                        elif eff_mime.startswith("image/") or name.lower().endswith(image_exts):
                            clean_name = os.path.splitext(name)[0].strip()
                            t_link = f.get("thumbnailLink", "")
                            for r_key, sub_label in matched_owners:
                                collected[r_key].append({
                                    "id": eff_id,
                                    "name": clean_name,
                                    "filename": name,
                                    "link": f"https://drive.google.com/file/d/{eff_id}/view",
                                    "subcarpeta": sub_label,
                                    "mimeType": eff_mime,
                                    "thumbnailLink": t_link,
                                })
                if not recursive:
                    break
                current_level = next_level
                depth += 1

            ts = time.time()
            saved_any = False
            total_files = 0
            for r_key, r_fid in pending_roots.items():
                seen_ids = set()
                unique_files = []
                for f in collected.get(r_key, []):
                    if f["id"] not in seen_ids:
                        seen_ids.add(f["id"])
                        unique_files.append(f)
                unique_files.sort(key=lambda x: x["name"].upper())
                if unique_files:
                    cache_key = f"{r_fid}:{int(recursive)}:{max_depth}"
                    self._drive_folder_tree_cache[cache_key] = (ts, unique_files)
                    self._drive_subfolder_ids_cache[r_fid] = (ts, list(subfolders_by_root.get(r_fid, [r_fid])))
                    saved_any = True
                results[r_key] = list(unique_files)
                total_files += len(unique_files)

            obs["meta"]["api_calls"] = api_calls
            obs["meta"]["files_found"] = total_files
            if saved_any:
                self._save_disk_catalog_cache()
            return results

    def get_drive_folder_files(
        self,
        folder_id: str,
        recursive: bool = True,
        max_depth: int = 4,
        ttl: int = 1800,
    ) -> List[Dict[str, str]]:
        """Obtiene de forma ultra-rápida las imágenes de una carpeta de Google Drive (BFS por lotes + caché RAM/disco)."""
        if not folder_id:
            return []
        res = self.get_multiple_drive_folders_files(
            {"single": folder_id},
            recursive=recursive,
            max_depth=max_depth,
            ttl=ttl,
        )
        return res.get("single", [])

    # =========================================================================
    # OPERACIONES DE BUZÓN / COLA COMPARTIDA (STAGING) Y GESTIÓN DE ARCHIVOS DRIVE
    # =========================================================================

    def is_drive_folder_active(self, folder_id: str) -> bool:
        """Verifica si una carpeta de Google Drive existe y NO está en la papelera."""
        clean_id = str(folder_id or "").strip()
        if not clean_id:
            return False
        self.ensure_connected()
        if not self.drive_service:
            return False
        try:
            with self._drive_api_lock:
                meta = self.drive_service.files().get(
                    fileId=clean_id,
                    fields="id,name,trashed",
                    supportsAllDrives=True,
                ).execute()
            if not isinstance(meta, dict) or not meta.get("id"):
                return False
            return not bool(meta.get("trashed", False))
        except Exception:
            return False

    def resolve_active_staging_folder_id(self) -> str:
        """Devuelve la carpeta activa de cola compartida (BUZON_DRIVE_ID si está activa; si está en papelera usa RENDER_DRIVE_ID)."""
        if self.is_drive_folder_active(self.buzon_drive_id):
            return self.buzon_drive_id
        return RENDER_DRIVE_ID

    def list_shared_staging_files(
        self,
        folder_id: Optional[str] = None,
        max_files: int = 120,
    ) -> List[Dict[str, Any]]:
        """Lista fotos y documentos pendientes en la carpeta compartida de Drive ordenados del más reciente al más antiguo."""
        target_folder = str(folder_id or "").strip() or self.resolve_active_staging_folder_id()
        if not target_folder or max_files <= 0:
            return []
        self.ensure_connected()
        if not self.drive_service:
            return []

        try:
            clean_folder = target_folder.replace("'", "")
            query = f"'{clean_folder}' in parents and trashed = false"
            page_token = None
            items: List[Dict[str, Any]] = []
            seen_ids = set()

            while len(items) < max_files:
                with self._drive_api_lock:
                    response = self.drive_service.files().list(
                        q=query,
                        orderBy="modifiedTime desc",
                        fields="nextPageToken, files(id, name, mimeType, size, modifiedTime, webViewLink, thumbnailLink)",
                        pageSize=min(1000, max(20, int(max_files))),
                        pageToken=page_token,
                        supportsAllDrives=True,
                        includeItemsFromAllDrives=True,
                    ).execute()

                for f in response.get("files", []) or []:
                    fid = str(f.get("id") or "").strip()
                    name = str(f.get("name") or "").strip()
                    mime = str(f.get("mimeType") or "").strip()
                    if not fid or fid in seen_ids or not name or name.startswith("."):
                        continue
                    if mime == "application/vnd.google-apps.folder":
                        continue

                    low_name = name.lower()
                    if mime.startswith("image/") or low_name.endswith(STAGING_IMAGE_EXTS):
                        kind = "image"
                    elif low_name.endswith(STAGING_DOC_EXTS) or mime in STAGING_DOC_MIMES:
                        kind = "document"
                    else:
                        continue

                    seen_ids.add(fid)
                    raw_size = f.get("size")
                    size_int = int(raw_size) if str(raw_size or "").isdigit() else 0
                    web_link = f.get("webViewLink") or f"https://drive.google.com/file/d/{fid}/view"
                    items.append({
                        "id": fid,
                        "name": name,
                        "mimeType": mime or self.guess_mime_type(name),
                        "kind": kind,
                        "size": size_int,
                        "modifiedTime": f.get("modifiedTime", "") or "",
                        "webViewLink": web_link,
                        "thumbnailLink": f.get("thumbnailLink", "") or "",
                    })
                    if len(items) >= max_files:
                        break

                page_token = response.get("nextPageToken")
                if not page_token:
                    break

            items.sort(key=lambda x: x.get("modifiedTime", ""), reverse=True)
            return items[:max_files]
        except Exception as e:
            print(f"[SheetsService] Error listando cola compartida ({target_folder}): {e}")
            return []

    def trash_drive_file(self, file_id: str) -> bool:
        """Envía de forma segura un archivo a la papelera de Google Drive e invalida cachés al instante."""
        clean_id = str(file_id or "").strip()
        if not clean_id:
            return False
        self.ensure_connected()
        if not self.drive_service:
            return False
        try:
            with self._drive_api_lock:
                self.drive_service.files().update(
                    fileId=clean_id,
                    body={"trashed": True},
                    supportsAllDrives=True,
                ).execute()
            self._drive_file_bytes_cache.pop(clean_id, None)
            self._drive_file_bytes_cache.pop(f"thumb:{clean_id}", None)
            self._invalidate_drive_catalog_caches()
            return True
        except Exception as e:
            print(f"[SheetsService] Error enviando archivo a papelera ({clean_id}): {e}")
            return False

    def list_buzon_images(self) -> List[Dict[str, Any]]:
        """
        Lista todas las fotos/imágenes presentes en la carpeta Buzón (BUZON_DRIVE_ID).
        Retorna una lista de diccionarios con metadatos: id, name, filename, mimeType,
        webViewLink, link, thumbnailLink, description, createdTime, modifiedTime, size.
        """
        self.ensure_connected()
        if not self.drive_service:
            print("[SheetsService] Drive service no disponible para listar buzón.")
            return []

        try:
            staging_folder_id = self.resolve_active_staging_folder_id()
            query = f"'{staging_folder_id}' in parents and trashed = false"
            page_token = None
            image_extensions = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp', '.tiff', '.heic', '.jfif', '.avif')
            files_found: List[Dict[str, Any]] = []

            while True:
                response = self.drive_service.files().list(
                    q=query,
                    fields="nextPageToken, files(id, name, mimeType, webViewLink, thumbnailLink, description, createdTime, modifiedTime, size)",
                    pageSize=1000,
                    pageToken=page_token,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True
                ).execute()

                for f in response.get("files", []):
                    mime = f.get("mimeType", "")
                    if mime == "application/vnd.google-apps.folder":
                        continue
                    name = f.get("name", "")
                    if mime.startswith("image/") or name.lower().endswith(image_extensions):
                        file_id = f.get("id", "")
                        clean_name = os.path.splitext(name)[0].strip()
                        web_link = f.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view"
                        files_found.append({
                            "id": file_id,
                            "name": clean_name,
                            "filename": name,
                            "mimeType": mime,
                            "webViewLink": web_link,
                            "link": web_link,
                            "thumbnailLink": f.get("thumbnailLink"),
                            "description": f.get("description", "") or "",
                            "createdTime": f.get("createdTime", "") or "",
                            "modifiedTime": f.get("modifiedTime", "") or "",
                            "size": f.get("size")
                        })

                page_token = response.get("nextPageToken")
                if not page_token:
                    break

            files_found.sort(key=lambda x: x.get("createdTime", ""), reverse=True)
            return files_found
        except Exception as e:
            print(f"[SheetsService] Error listando imágenes del buzón: {e}")
            return []

    def upload_image_to_buzon(
        self,
        file_bytes: bytes,
        filename: str,
        metadata: Optional[Dict] = None
    ) -> Optional[str]:
        """
        Sube una imagen binaria directamente a la carpeta Buzón (BUZON_DRIVE_ID).
        Si se provee metadata (dict), se codifica en JSON y se almacena en el campo description de Drive.
        Retorna el webViewLink del archivo subido o None si ocurre un error.
        """
        if not file_bytes:
            return None
        self.ensure_connected()
        if not self.drive_service:
            return None

        try:
            mime = self.guess_mime_type(filename, default="image/png")
            media_cls = MediaIoBaseUpload
            if media_cls is None:
                try:
                    from googleapiclient.http import MediaIoBaseUpload as _mcls
                    media_cls = _mcls
                except Exception:
                    media_cls = None
            media = media_cls(io.BytesIO(file_bytes), mimetype=mime, resumable=True) if media_cls is not None else io.BytesIO(file_bytes)

            staging_folder_id = self.resolve_active_staging_folder_id()
            file_metadata: Dict[str, Any] = {
                "name": filename,
                "parents": [staging_folder_id]
            }

            if metadata is not None:
                if isinstance(metadata, dict):
                    file_metadata["description"] = json.dumps(metadata, ensure_ascii=False)
                else:
                    file_metadata["description"] = str(metadata)

            with self._drive_api_lock:
                uploaded = self.drive_service.files().create(
                    body=file_metadata,
                    media_body=media,
                    fields="id, name, webViewLink, description",
                    supportsAllDrives=True
                ).execute()

            file_id = uploaded.get("id")
            if not file_id:
                return None

            self._invalidate_drive_catalog_caches()
            self.ensure_public_read_permission(file_id)

            web_link = uploaded.get("webViewLink") or f"https://drive.google.com/file/d/{file_id}/view?usp=sharing"
            return web_link
        except Exception as e:
            print(f"[SheetsService] Error subiendo imagen al buzón ({filename}): {e}")
            return None

    def copy_file_to_buzon(
        self,
        source_drive_id: str,
        filename: str,
        metadata: Optional[Dict] = None
    ) -> Optional[str]:
        """
        Copia un archivo existente de Drive directamente a la carpeta Buzón (BUZON_DRIVE_ID).
        Si se provee metadata (dict), se codifica en JSON y se almacena en el campo description.
        Retorna el webViewLink del archivo copiado o None si ocurre un error.
        """
        if not source_drive_id:
            return None
        self.ensure_connected()
        if not self.drive_service:
            return None

        try:
            staging_folder_id = self.resolve_active_staging_folder_id()
            body: Dict[str, Any] = {
                "name": filename,
                "parents": [staging_folder_id]
            }

            if metadata is not None:
                if isinstance(metadata, dict):
                    body["description"] = json.dumps(metadata, ensure_ascii=False)
                else:
                    body["description"] = str(metadata)

            with self._drive_api_lock:
                copied = self.drive_service.files().copy(
                    fileId=source_drive_id,
                    body=body,
                    supportsAllDrives=True,
                    fields="id, name, webViewLink, description"
                ).execute()

            copied_id = copied.get("id")
            if not copied_id:
                return None

            self._invalidate_drive_catalog_caches()
            self.ensure_public_read_permission(copied_id)

            web_link = copied.get("webViewLink") or f"https://drive.google.com/file/d/{copied_id}/view?usp=sharing"
            return web_link
        except Exception as e:
            print(f"[SheetsService] Error copiando archivo {source_drive_id} al buzón ({filename}): {e}")
            return None

    def move_drive_file(
        self,
        file_id: str,
        source_folder_id: str,
        root_dest_id: str,
        relative_path: str
    ) -> Dict[str, Any]:
        """
        Mueve o transfiere un archivo desde source_folder_id hacia root_dest_id/relative_path.
        1. Crea o resuelve la subcarpeta de destino mediante get_or_create_drive_folder.
        2. Intenta mover el archivo vía files().update(addParents=..., removeParents=...).
        3. Si update falla (ej. permisos entre cuentas o cuota), realiza fallback a copy + delete en origen.
        Retorna un dict con {'id': ..., 'link': ..., 'method': 'move'|'copy_delete', 'folder_id': ...}.
        """
        self.ensure_connected()
        if not self.drive_service:
            raise RuntimeError("Google Drive no está conectado.")
        if not file_id:
            raise ValueError("file_id no puede ser nulo o vacío.")

        # 1. Resolver o crear la ruta de carpetas de destino
        parts = [p for p in relative_path.replace('\\', '/').split('/') if p]
        current_dest = root_dest_id
        for part in parts:
            current_dest = self.get_or_create_drive_folder(current_dest, part)
            if not current_dest:
                raise RuntimeError(f"No se pudo resolver o crear la subcarpeta '{part}' en destino.")

        # 2. Intentar mover mediante update(addParents, removeParents)
        try:
            update_kwargs: Dict[str, Any] = {
                "fileId": file_id,
                "addParents": current_dest,
                "supportsAllDrives": True,
                "fields": "id, name, webViewLink, parents"
            }
            if source_folder_id:
                update_kwargs["removeParents"] = source_folder_id

            updated = self.drive_service.files().update(**update_kwargs).execute()
            res_id = updated.get("id") or file_id
            self.ensure_public_read_permission(res_id)
            link = updated.get("webViewLink") or f"https://drive.google.com/file/d/{res_id}/view?usp=sharing"
            self._invalidate_drive_catalog_caches()
            return {
                "id": res_id,
                "link": link,
                "method": "move",
                "folder_id": current_dest
            }
        except Exception as move_err:
            print(f"[SheetsService] files().update(addParents) falló ({move_err}). Iniciando fallback copy+delete...")

        # 3. Fallback: Copiar archivo al destino y eliminar el original en origen
        try:
            file_meta = self.drive_service.files().get(
                fileId=file_id,
                fields="id, name, description, mimeType",
                supportsAllDrives=True
            ).execute()
            file_name = file_meta.get("name", "archivo")
            file_desc = file_meta.get("description")

            copy_body: Dict[str, Any] = {
                "name": file_name,
                "parents": [current_dest]
            }
            if file_desc:
                copy_body["description"] = file_desc

            copied = self.drive_service.files().copy(
                fileId=file_id,
                body=copy_body,
                supportsAllDrives=True,
                fields="id, name, webViewLink"
            ).execute()

            new_id = copied.get("id")
            if not new_id:
                raise RuntimeError("Drive no devolvió el ID del archivo copiado en fallback.")

            self.ensure_public_read_permission(new_id)
            new_link = copied.get("webViewLink") or f"https://drive.google.com/file/d/{new_id}/view?usp=sharing"

            # Eliminar archivo original
            try:
                self.delete_drive_file(file_id)
            except Exception as del_err:
                print(f"[SheetsService] Advertencia eliminando archivo original {file_id}: {del_err}")

            self._invalidate_drive_catalog_caches()
            return {
                "id": new_id,
                "link": new_link,
                "method": "copy_delete",
                "folder_id": current_dest
            }
        except Exception as copy_err:
            print(f"[SheetsService] Error en fallback copy+delete de archivo {file_id}: {copy_err}")
            raise RuntimeError(f"Fallo al transferir archivo {file_id} a '{relative_path}': {copy_err}") from copy_err

    def move_buzon_file_to_final(
        self,
        buzon_file_id: str,
        filename: str,
        subcarpeta_destino: str
    ) -> str:
        """
        Helper de conveniencia: transfiere un archivo desde el Buzón hacia FOTOS FINAL.
        Retorna el enlace web de Google Drive del archivo en su destino definitivo.
        """
        staging_folder_id = self.resolve_active_staging_folder_id()
        result = self.move_drive_file(
            file_id=buzon_file_id,
            source_folder_id=staging_folder_id,
            root_dest_id=FOTOS_FINAL_DRIVE_ID,
            relative_path=subcarpeta_destino
        )
        return result.get("link", "")

    def delete_drive_file(self, file_id: str) -> bool:
        """
        Elimina de forma segura un archivo de Google Drive.
        Intenta borrado permanente vía files().delete(), y si no cuenta con permisos,
        hace fallback enviando el archivo a la papelera (trashed=True).
        Retorna True si la eliminación o descarte tuvo éxito, False en caso contrario.
        """
        if not file_id:
            return False
        self.ensure_connected()
        if not self.drive_service:
            return False

        try:
            with self._drive_api_lock:
                self.drive_service.files().delete(
                    fileId=file_id,
                    supportsAllDrives=True
                ).execute()
            self._drive_file_bytes_cache.pop(file_id, None)
            self._drive_file_bytes_cache.pop(f"thumb:{file_id}", None)
            self._invalidate_drive_catalog_caches()
            return True
        except Exception as e:
            try:
                with self._drive_api_lock:
                    self.drive_service.files().update(
                        fileId=file_id,
                        body={"trashed": True},
                        supportsAllDrives=True
                    ).execute()
                self._drive_file_bytes_cache.pop(file_id, None)
                self._drive_file_bytes_cache.pop(f"thumb:{file_id}", None)
                self._invalidate_drive_catalog_caches()
                return True
            except Exception as e2:
                print(f"[SheetsService] Error eliminando archivo en Drive ({file_id}): {e} | {e2}")
                return False




    @staticmethod
    def _match_sku_in_dict(cache: Optional[Dict[str, Dict[str, Any]]], sku_clean: str) -> Optional[Dict[str, Any]]:
        """Busca un SKU en un diccionario: 1) exacto, 2) normalizado sin guiones/espacios, 3) prefijo (>=4 chars)."""
        if not cache or not sku_clean:
            return None
        if sku_clean in cache:
            return cache[sku_clean]
        sku_norm = re.sub(r"[\s\-_]+", "", sku_clean)
        for k, v in cache.items():
            if re.sub(r"[\s\-_]+", "", k) == sku_norm:
                return v
        if len(sku_clean) >= 4:
            prefix_matches = [k for k in cache.keys() if k.startswith(sku_clean)]
            if prefix_matches:
                prefix_matches.sort(key=len)
                return cache[prefix_matches[0]]
        return None

    def _match_sku_in_cache(self, sku_clean: str) -> Optional[Dict[str, Any]]:
        """Busca un SKU en caché: 1) exacto, 2) normalizado sin guiones/espacios, 3) prefijo (>=4 chars)."""
        return self._match_sku_in_dict(self._sku_catalog_cache, sku_clean)

    def _try_hydrate_sku_cache_from_disk(self) -> bool:
        """Carga al instante el caché de SKUs desde disco (TEMP escribible o respaldo del proyecto) sin bloquear por red."""
        candidates = [
            getattr(self, "_sku_disk_cache_path", Path(tempfile.gettempdir()) / "buena_espero_sku_catalog_cache_v1.json"),
            Path(__file__).resolve().parent.parent / "sku_catalog_cache.json",
        ]
        now = time.time()
        for p in candidates:
            try:
                if p.is_file() and (now - p.stat().st_mtime) < 86400.0:
                    loaded = json.loads(p.read_text(encoding="utf-8"))
                    if loaded and isinstance(loaded, dict):
                        self._sku_catalog_cache = loaded
                        self._sku_catalog_last_sync = p.stat().st_mtime
                        return True
            except Exception:
                continue
        return False

    def _schedule_bg_sku_refresh(self) -> None:
        with self._bg_refresh_lock:
            if self._bg_sku_refresh_inflight:
                return
            self._bg_sku_refresh_inflight = True

        def _worker() -> None:
            try:
                self._load_sku_catalog_cache()
            except Exception:
                pass
            finally:
                with self._bg_refresh_lock:
                    self._bg_sku_refresh_inflight = False

        threading.Thread(target=_worker, name="bg-sku-catalog-refresh", daemon=True).start()

    def _build_mcp_catalog_entry(
        self,
        *,
        sku: str,
        url_foto: str = "",
        url_drive: str = "",
        drive_id: str = "",
        nombre: str = "",
        tipo_mueble: str = "",
        medidas: str = "",
        frente: str = "",
        fondo: str = "",
        alto: str = "",
        diametro: str = "",
        piso_asiento: str = "",
    ) -> Dict[str, Any]:
        row_sku = str(sku or "").strip()
        clean_foto = str(url_foto or "").strip()
        clean_drive = str(url_drive or "").strip()
        resolved_drive_id = (
            str(drive_id or "").strip()
            or self.extract_drive_id(clean_drive)
            or self.extract_drive_id(clean_foto)
        )
        if not clean_drive and resolved_drive_id:
            clean_drive = f"https://drive.google.com/file/d/{resolved_drive_id}/view"

        _na_vals = {"N/A", "NONE", "0", "N/D", "-", "NA"}
        fr_clean = "" if str(frente or "").strip().upper() in _na_vals else str(frente or "").strip()
        fo_clean = "" if str(fondo or "").strip().upper() in _na_vals else str(fondo or "").strip()
        al_clean = "" if str(alto or "").strip().upper() in _na_vals else str(alto or "").strip()
        di_clean = "" if str(diametro or "").strip().upper() in _na_vals else str(diametro or "").strip()
        pi_clean = "" if str(piso_asiento or "").strip().upper() in _na_vals else str(piso_asiento or "").strip()

        med_clean = str(medidas or "").strip()
        if not med_clean:
            parts: List[str] = []
            if di_clean:
                parts.append(f"D. {di_clean} cm")
            else:
                if fr_clean:
                    parts.append(f"{fr_clean} cm frente")
                if fo_clean:
                    parts.append(f"{fo_clean} cm fondo")
            if al_clean:
                parts.append(f"{al_clean} cm alto")
            if pi_clean:
                parts.append(f"{pi_clean} cm piso al asiento")
            med_clean = " x ".join(parts) if parts else ""

        best_link = clean_drive or clean_foto
        return {
            "sku": row_sku,
            "nombre": str(nombre or "").strip(),
            "tipo_mueble": str(tipo_mueble or "").strip(),
            "medidas": med_clean,
            "frente": fr_clean,
            "fondo": fo_clean,
            "alto": al_clean,
            "diametro": di_clean,
            "url_foto": clean_foto,
            "url_drive": clean_drive,
            "drive_id": resolved_drive_id,
            "foto_mueble_nom": row_sku if best_link else "",
            "foto_mueble_link": best_link,
            "foto_tela_nom": "",
            "foto_madera_nom": "",
            "foto_swatch_nom": "",
        }

    def _enrich_mcp_catalog_with_local_dimensions(self, catalog: Dict[str, Dict[str, Any]]) -> None:
        """Completa campos vacíos de medidas desde static/sku_dimensions.json local si existe (cero red ni Sheets)."""
        if not catalog:
            return
        static_path = Path(__file__).resolve().parent.parent / "static" / "sku_dimensions.json"
        if not static_path.is_file():
            return
        try:
            dims = json.loads(static_path.read_text(encoding="utf-8"))
            if not isinstance(dims, dict):
                return
            for sku_k, entry in catalog.items():
                ref = dims.get(sku_k)
                if not isinstance(ref, dict):
                    continue
                for fld in ("nombre", "tipo_mueble", "medidas", "frente", "fondo", "alto", "diametro"):
                    if not entry.get(fld) and ref.get(fld):
                        entry[fld] = str(ref[fld]).strip()
        except Exception:
            pass

    def _fetch_sku_catalog_from_mcp(self, width: int = 900) -> Optional[Dict[str, Dict[str, Any]]]:
        """Descarga SKU,URL_FOTO,URL_DRIVE desde fotos-anipa-mcp (/api/v1/catalog/sheet-feed.csv?w=900) con X-API-Key."""
        from services.observability import classify_error, log_event, observe_call, safe_error_text

        api_key = self._get_mcp_api_key()
        base_url = self._get_mcp_base_url()
        if not api_key or not base_url:
            return None

        w_val = int(width) if isinstance(width, int) and width > 0 else 900
        url = f"{base_url}/api/v1/catalog/sheet-feed.csv?w={w_val}"
        req = urllib.request.Request(
            url,
            headers={
                "X-API-Key": api_key,
                "Accept": "text/csv, text/plain;q=0.9, */*;q=0.8",
                "User-Agent": "EstudioIA-MCPClient/1.0",
            },
            method="GET",
        )
        try:
            with observe_call("sheets_service", "fetch_sku_catalog_from_mcp") as obs:
                with self._urlopen_mcp(req, timeout_s=15.0) as resp:
                    status = getattr(resp, "status", 200)
                    if status != 200:
                        obs["status"] = "error"
                        return None
                    raw_text = resp.read().decode("utf-8", errors="replace")

                cleaned = raw_text.lstrip("\ufeff")
                reader = csv.DictReader(io.StringIO(cleaned))
                catalog: Dict[str, Dict[str, Any]] = {}
                for row in reader:
                    if not isinstance(row, dict):
                        continue
                    norm_row = {
                        str(k or "").strip().upper(): str(v or "").strip()
                        for k, v in row.items()
                        if k is not None
                    }
                    row_sku = norm_row.get("SKU", "")
                    if not row_sku:
                        continue
                    sku_upper = row_sku.upper()
                    entry = self._build_mcp_catalog_entry(
                        sku=row_sku,
                        url_foto=norm_row.get("URL_FOTO", ""),
                        url_drive=norm_row.get("URL_DRIVE", ""),
                        drive_id=norm_row.get("DRIVE_ID", "") or norm_row.get("FILE_ID", ""),
                        nombre=norm_row.get("NOMBRE", "") or norm_row.get("NAME", ""),
                        tipo_mueble=(
                            norm_row.get("TIPO_MUEBLE", "")
                            or norm_row.get("TIPO", "")
                            or norm_row.get("CATEGORIA", "")
                        ),
                        medidas=norm_row.get("MEDIDAS", ""),
                        frente=norm_row.get("FRENTE", ""),
                        fondo=norm_row.get("FONDO", ""),
                        alto=norm_row.get("ALTO", ""),
                        diametro=norm_row.get("DIAMETRO", ""),
                        piso_asiento=norm_row.get("PISO_ASIENTO", ""),
                    )
                    catalog[sku_upper] = entry
                    best_link = entry.get("foto_mueble_link", "")
                    if best_link:
                        self._drive_link_cache[f"MUEBLE:{sku_upper}"] = best_link

                self._enrich_mcp_catalog_with_local_dimensions(catalog)
                self._sku_catalog_cache = catalog
                self._sku_catalog_last_sync = time.time()
                obs["meta"]["source"] = "fotos_anipa_mcp_csv"
                obs["meta"]["sku_count"] = len(catalog)
                return catalog
        except Exception as exc:
            log_event(
                "sheets.sku_catalog.mcp_feed_failed",
                service="sheets_service",
                operation="_fetch_sku_catalog_from_mcp",
                level="warning",
                status="error",
                error_class=classify_error(exc),
                meta={"error": safe_error_text(exc, 220)},
            )
            return None

    def _fetch_single_sku_from_mcp(self, sku: str) -> Optional[Dict[str, Any]]:
        """Consulta un SKU puntual en fotos-anipa-mcp (GET /api/v1/catalog/sku/{sku}) con X-API-Key."""
        from services.observability import classify_error, log_event, safe_error_text

        sku_clean = str(sku or "").strip().upper()
        api_key = self._get_mcp_api_key()
        base_url = self._get_mcp_base_url()
        if not sku_clean or not api_key or not base_url:
            return None

        encoded_sku = urllib.parse.quote(sku_clean, safe="")
        url = f"{base_url}/api/v1/catalog/sku/{encoded_sku}"
        req = urllib.request.Request(
            url,
            headers={
                "X-API-Key": api_key,
                "Accept": "application/json",
                "User-Agent": "EstudioIA-MCPClient/1.0",
            },
            method="GET",
        )
        try:
            with self._urlopen_mcp(req, timeout_s=10.0) as resp:
                if getattr(resp, "status", 200) != 200:
                    return None
                raw_json = resp.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw_json)
            if not isinstance(parsed, dict):
                return None
            if parsed.get("ok") is False or parsed.get("found") is False:
                return None

            item = parsed
            for wrap_key in ("data", "item", "result", "product"):
                sub = parsed.get(wrap_key)
                if isinstance(sub, dict):
                    item = sub
                    break

            photo_obj: Dict[str, Any] = {}
            for p_key in ("primary", "photo", "primary_photo"):
                if isinstance(item.get(p_key), dict):
                    photo_obj = item[p_key]
                    break
            if not photo_obj:
                for list_key in ("photos", "files", "items"):
                    lst = item.get(list_key)
                    if isinstance(lst, list) and lst and isinstance(lst[0], dict):
                        photo_obj = lst[0]
                        break

            def _pick(*keys: str) -> str:
                for k in keys:
                    v = item.get(k)
                    if v is None and photo_obj:
                        v = photo_obj.get(k)
                    if v is not None and str(v).strip():
                        return str(v).strip()
                return ""

            resolved_sku = _pick("sku", "SKU") or sku_clean
            url_foto = _pick("url_foto", "URL_FOTO", "photo_url", "image_url", "thumbnail_url", "media_url")
            url_drive = _pick("url_drive", "URL_DRIVE", "drive_url", "webViewLink", "web_view_link", "link")
            drive_id = _pick("drive_id", "file_id", "id")
            if not (url_foto or url_drive or drive_id or _pick("medidas", "nombre", "name", "tipo_mueble")):
                return None

            entry = self._build_mcp_catalog_entry(
                sku=resolved_sku,
                url_foto=url_foto,
                url_drive=url_drive,
                drive_id=drive_id,
                nombre=_pick("nombre", "name", "title"),
                tipo_mueble=_pick("tipo_mueble", "tipo", "categoria", "category"),
                medidas=_pick("medidas", "dimensions"),
                frente=_pick("frente"),
                fondo=_pick("fondo"),
                alto=_pick("alto"),
                diametro=_pick("diametro"),
                piso_asiento=_pick("piso_asiento"),
            )
            single_map = {resolved_sku.upper(): entry}
            self._enrich_mcp_catalog_with_local_dimensions(single_map)
            if self._sku_catalog_cache is None:
                self._sku_catalog_cache = {}
            self._sku_catalog_cache[resolved_sku.upper()] = entry
            best_link = entry.get("foto_mueble_link", "")
            if best_link:
                self._drive_link_cache[f"MUEBLE:{resolved_sku.upper()}"] = best_link
            return entry
        except Exception as exc:
            log_event(
                "sheets.sku_catalog.mcp_single_failed",
                service="sheets_service",
                operation="_fetch_single_sku_from_mcp",
                level="warning",
                status="fallback",
                error_class=classify_error(exc),
                meta={"error": safe_error_text(exc, 220)},
            )
            return None

    def notify_mcp_catalog_refresh(self) -> Dict[str, Any]:
        """Notifica a fotos-anipa-mcp (POST /api/v1/catalog/refresh) tras subir fotos a Google Drive."""
        from services.observability import classify_error, log_event, observe_call, safe_error_text

        api_key = self._get_mcp_api_key()
        base_url = self._get_mcp_base_url()
        if not api_key or not base_url:
            return {"ok": False, "skipped": True, "reason": "mcp_not_configured"}

        url = f"{base_url}/api/v1/catalog/refresh"
        req = urllib.request.Request(
            url,
            data=b"{}",
            headers={
                "X-API-Key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "EstudioIA-MCPClient/1.0",
            },
            method="POST",
        )
        try:
            with observe_call("sheets_service", "notify_mcp_catalog_refresh"):
                with self._urlopen_mcp(req, timeout_s=12.0) as resp:
                    status = int(getattr(resp, "status", 200) or 200)
                    raw_body = resp.read().decode("utf-8", errors="replace").strip()
                payload: Dict[str, Any] = {}
                if raw_body:
                    try:
                        parsed = json.loads(raw_body)
                        if isinstance(parsed, dict):
                            payload = parsed
                    except Exception:
                        payload = {"raw": raw_body[:200]}
                self._sku_catalog_cache = None
                self._sku_catalog_last_sync = 0.0
                self._fn_catalog = None
                self._fn_catalogs_by_type = None
                return {"ok": 200 <= status < 300, "status": status, "data": payload}
        except Exception as exc:
            log_event(
                "sheets.mcp.refresh_failed",
                service="sheets_service",
                operation="notify_mcp_catalog_refresh",
                level="warning",
                status="error",
                error_class=classify_error(exc),
                meta={"error": safe_error_text(exc, 220)},
            )
            return {"ok": False, "error": safe_error_text(exc, 220)}

    def get_sku_info(self, sku: str, force_refresh: bool = False) -> Optional[Dict[str, Any]]:
        """
        Obtiene información y enlaces de foto de un SKU directamente desde Cloud MCP (fotos-anipa-mcp)
        cuando FOTOS_MCP_API_KEY / MCP_API_KEY está configurada (sin tocar Base de Datos Generales).
        """
        if not sku or not str(sku).strip():
            return None
        sku_clean = str(sku).strip().upper()
        use_mcp = self._is_mcp_configured() and not self._has_injected_mock_sheets_service()

        now = time.time()
        if not use_mcp and not force_refresh and self._sku_catalog_cache is None:
            self._try_hydrate_sku_cache_from_disk()

        last_sync = getattr(self, "_sku_catalog_last_sync", 0.0)
        last_attempt = getattr(self, "_sku_sync_attempted_at", 0.0)
        ttl = getattr(self, "_sku_cache_ttl", 300.0)
        cooldown_base = max(last_sync, last_attempt)
        is_stale = (now - cooldown_base) > ttl

        if force_refresh or self._sku_catalog_cache is None:
            self._load_sku_catalog_cache()
        elif is_stale:
            self._schedule_bg_sku_refresh()

        found = self._match_sku_in_cache(sku_clean)
        if found:
            return found

        if use_mcp:
            single = self._fetch_single_sku_from_mcp(sku_clean)
            if single:
                return single
            return None

        now = time.time()
        last_attempt = getattr(self, "_sku_sync_attempted_at", 0.0)
        last_sync = getattr(self, "_sku_catalog_last_sync", 0.0)
        if (not force_refresh) and (now - max(last_sync, last_attempt) > 30.0):
            self._load_sku_catalog_cache()
            return self._match_sku_in_cache(sku_clean)

        return None

    def _fetch_sku_dimensions_from_gviz_readonly(self) -> Optional[Dict[str, Dict[str, Any]]]:
        """Lee ÚNICAMENTE medidas/nombre/tipo de DATOS GENERAL en modo solo lectura vía GViz CSV (sin credenciales ni precios/costos)."""
        if os.environ.get("DISABLE_READONLY_GVIZ_DIMS") == "1":
            return None
        url = os.environ.get("READONLY_DATOS_GENERAL_GVIZ_URL", READONLY_DATOS_GENERAL_GVIZ_URL).strip()
        if not url or not url.lower().startswith("https://"):
            return None
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "EstudioIA-Desktop/1.4",
                "Accept": "text/csv, text/plain;q=0.9, */*;q=0.8",
            },
            method="GET",
        )
        try:
            with self._urlopen_mcp(req, timeout_s=15.0) as resp:
                if getattr(resp, "status", 200) != 200:
                    return None
                raw_text = resp.read().decode("utf-8", errors="replace")
            if not raw_text or raw_text.lstrip().startswith("<"):
                return None

            _na_vals = {"N/A", "NONE", "0", "N/D", "-", "NA"}
            rows = list(csv.reader(io.StringIO(raw_text.lstrip("\ufeff"))))
            if not rows:
                return None

            def _norm_hdr(v: str) -> str:
                s = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode("ascii")
                return re.sub(r"\s+", " ", s).strip().upper()

            header_row_idx = -1
            col_sku, col_nom, col_nom_new = 0, 1, -1
            col_fr, col_fo, col_al, col_di, col_pi = 2, 3, 4, 5, 6
            col_cat, col_tipo = 16, 25

            for r_i, hdr in enumerate(rows[:5]):
                normed = [_norm_hdr(c) for c in hdr]
                if any(h in ("SKU", "CLAVE", "CLAVE / SKU") for h in normed):
                    header_row_idx = r_i
                    for c_i, h in enumerate(normed):
                        if c_i > 30:
                            break
                        if h in ("SKU", "CLAVE", "CLAVE / SKU"):
                            col_sku = c_i
                        elif "NOMBRE NUEVO" in h:
                            col_nom_new = c_i
                        elif "NOMBRE VIEJO" in h or h == "NOMBRE":
                            col_nom = c_i
                        elif "SIN EMPAQUE" in h and "FRENTE" in h:
                            col_fr = c_i
                        elif h == "FRENTE" and col_fr == 2 and c_i < 8:
                            col_fr = c_i
                        elif h == "FONDO" and c_i < 8:
                            col_fo = c_i
                        elif h == "ALTO" and c_i < 8:
                            col_al = c_i
                        elif "DIAMETRO" in h and c_i < 9:
                            col_di = c_i
                        elif "PISO" in h and "ASIENTO" in h and c_i < 10:
                            col_pi = c_i
                        elif h == "CATEGORIA":
                            col_cat = c_i
                        elif "TIPO DE MUEBLE" in h or h == "TIPO":
                            col_tipo = c_i
                    break

            start_idx = (header_row_idx + 1) if header_row_idx >= 0 else 1
            parsed: Dict[str, Dict[str, Any]] = {}
            for r in rows[start_idx:]:
                if not r:
                    continue
                row_sku = str(r[col_sku]).strip() if len(r) > col_sku and r[col_sku] else ""
                if not row_sku or row_sku.upper() in ("SKU", "CLAVE", "CLAVE / SKU"):
                    continue
                sku_upper = row_sku.upper()
                nom_old = str(r[col_nom]).strip() if len(r) > col_nom and r[col_nom] else ""
                nom_new = str(r[col_nom_new]).strip() if col_nom_new >= 0 and len(r) > col_nom_new and r[col_nom_new] else ""
                nombre = nom_old or nom_new
                frente = str(r[col_fr]).strip() if len(r) > col_fr and r[col_fr] else ""
                fondo = str(r[col_fo]).strip() if len(r) > col_fo and r[col_fo] else ""
                alto = str(r[col_al]).strip() if len(r) > col_al and r[col_al] else ""
                diam = str(r[col_di]).strip() if len(r) > col_di and r[col_di] else ""
                piso = str(r[col_pi]).strip() if len(r) > col_pi and r[col_pi] else ""
                cat = str(r[col_cat]).strip() if len(r) > col_cat and r[col_cat] else ""
                tipo = str(r[col_tipo]).strip() if len(r) > col_tipo and r[col_tipo] else ""

                frente_clean = "" if frente.upper() in _na_vals else frente
                fondo_clean = "" if fondo.upper() in _na_vals else fondo
                alto_clean = "" if alto.upper() in _na_vals else alto
                diam_clean = "" if diam.upper() in _na_vals else diam
                piso_clean = "" if piso.upper() in _na_vals else piso

                medidas_parts = []
                if diam_clean:
                    medidas_parts.append(f"D. {diam_clean} cm")
                else:
                    if frente_clean:
                        medidas_parts.append(f"{frente_clean} cm frente")
                    if fondo_clean:
                        medidas_parts.append(f"{fondo_clean} cm fondo")
                if alto_clean:
                    medidas_parts.append(f"{alto_clean} cm alto")
                if piso_clean:
                    medidas_parts.append(f"{piso_clean} cm piso al asiento")
                medidas_str = " x ".join(medidas_parts) if medidas_parts else ""

                parsed[sku_upper] = {
                    "sku": row_sku,
                    "nombre": nombre,
                    "tipo_mueble": tipo or cat,
                    "medidas": medidas_str,
                    "frente": frente_clean,
                    "fondo": fondo_clean,
                    "alto": alto_clean,
                    "diametro": diam_clean,
                }
            return parsed if parsed else None
        except Exception:
            return None

    def _load_readonly_sku_dimensions_index(self, force_refresh: bool = False) -> Optional[Dict[str, Dict[str, Any]]]:
        """Carga índice de solo lectura de medidas (disco -> GViz CSV DATOS GENERAL -> CDN 24/7)."""
        now = time.time()
        if (
            not force_refresh
            and self._sku_dims_ro_cache
            and (now - getattr(self, "_sku_dims_ro_last_sync", 0.0)) < 1800.0
        ):
            return self._sku_dims_ro_cache

        disk_p = getattr(
            self,
            "_sku_dims_ro_disk_path",
            Path(tempfile.gettempdir()) / "buena_espero_sku_dims_ro_v1.json",
        )
        static_p = Path(__file__).resolve().parent.parent / "static" / "sku_dimensions.json"

        if not force_refresh and self._sku_dims_ro_cache is None:
            for cand_p, max_age in ((disk_p, 21600.0), (static_p, 86400.0 * 7)):
                try:
                    if cand_p.is_file() and (now - cand_p.stat().st_mtime) < max_age:
                        loaded = json.loads(cand_p.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict) and loaded:
                            self._sku_dims_ro_cache = loaded
                            self._sku_dims_ro_last_sync = cand_p.stat().st_mtime
                            return loaded
                except Exception:
                    continue

        if not force_refresh and (now - getattr(self, "_sku_dims_ro_attempted_at", 0.0)) < 20.0:
            return self._sku_dims_ro_cache

        self._sku_dims_ro_attempted_at = now
        live = self._fetch_sku_dimensions_from_gviz_readonly()
        if not live:
            live = self._fetch_sku_catalog_from_remote_bridge()
        if live and isinstance(live, dict):
            self._sku_dims_ro_cache = live
            self._sku_dims_ro_last_sync = time.time()
            try:
                disk_p.write_text(json.dumps(live, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
            return live
        return self._sku_dims_ro_cache

    def get_furniture_by_sku(self, sku: str, force_refresh: bool = False) -> Optional[Dict[str, Any]]:
        """Obtiene info + foto (Cloud MCP) y enriquece medidas/tipo en solo lectura (DATOS GENERAL GViz -> CDN 24/7)."""
        if not sku or not str(sku).strip():
            return None
        sku_clean = str(sku).strip().upper()
        info = self.get_sku_info(sku_clean, force_refresh=force_refresh)

        if self._has_injected_mock_sheets_service():
            return info

        needs_dims = info is None or not str(info.get("medidas") or "").strip() or not str(info.get("tipo_mueble") or "").strip()
        if not needs_dims:
            return info

        dims_idx = self._load_readonly_sku_dimensions_index(force_refresh=bool(force_refresh and info is None))
        dim_hit = self._match_sku_in_dict(dims_idx, sku_clean)
        if not dim_hit:
            return info

        if info is None:
            merged = dict(dim_hit)
            if self._sku_catalog_cache is None:
                self._sku_catalog_cache = {}
            self._sku_catalog_cache.setdefault(sku_clean, merged)
            return merged

        merged = dict(info)
        for fld in SAFE_SKU_EXPORT_FIELDS:
            if not str(merged.get(fld) or "").strip() and str(dim_hit.get(fld) or "").strip():
                merged[fld] = str(dim_hit.get(fld)).strip()
        return merged

    def export_safe_sku_dimensions_static(
        self,
        live_cache: Optional[Dict[str, Dict[str, Any]]] = None,
        target_path: Optional[Path] = None,
    ) -> bool:
        """
        Exporta un índice JSON de solo lectura únicamente con SKU, nombre, tipo y medidas
        (CERO precios, CERO costos, CERO enlaces privados, CERO credenciales) en `static/sku_dimensions.json`
        para que Streamlit lo sirva oficialmente a equipos de escritorio sin credenciales locales.
        """
        if live_cache is None:
            if not self._sku_catalog_cache:
                self._load_sku_catalog_cache()
            live_cache = self._sku_catalog_cache
        if not live_cache or not isinstance(live_cache, dict):
            return False

        safe_payload: Dict[str, Dict[str, str]] = {}
        for k, v in live_cache.items():
            if not isinstance(v, dict):
                continue
            sku_key = str(k or v.get("sku") or "").strip().upper()
            if not sku_key:
                continue
            entry = {field: str(v.get(field) or "").strip() for field in SAFE_SKU_EXPORT_FIELDS}
            if not entry["sku"]:
                entry["sku"] = sku_key
            safe_payload[sku_key] = entry

        if not safe_payload:
            return False

        out_path = target_path or (Path(__file__).resolve().parent.parent / "static" / "sku_dimensions.json")
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = out_path.with_suffix(".json.tmp")
            tmp_path.write_text(json.dumps(safe_payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            os.replace(str(tmp_path), str(out_path))
            return True
        except Exception:
            return False

    def _fetch_sku_catalog_from_remote_bridge(self) -> Optional[Dict[str, Dict[str, Any]]]:
        """Descarga el catálogo de medidas de solo lectura (Render en vivo -> CDN 24/7 respaldo) cuando esta PC no tiene credenciales locales."""
        if os.environ.get("RENDER") or os.environ.get("DISABLE_REMOTE_SKU_BRIDGE") == "1":
            return None
        primary_url = os.environ.get("REMOTE_SKU_DIMENSIONS_URL", REMOTE_SKU_DIMENSIONS_URL).strip()
        cdn_url = os.environ.get("REMOTE_SKU_DIMENSIONS_CDN_URL", REMOTE_SKU_DIMENSIONS_CDN_URL).strip()
        candidates: List[Tuple[str, int]] = []
        if primary_url and primary_url.lower().startswith("https://"):
            candidates.append((primary_url, 8))
        if cdn_url and cdn_url.lower().startswith("https://") and cdn_url != primary_url:
            candidates.append((cdn_url, 20))
        if not candidates:
            return None

        ssl_ctx = None
        try:
            import ssl
            try:
                import certifi  # type: ignore

                ca_path = certifi.where()
                if ca_path and os.path.exists(ca_path):
                    ssl_ctx = ssl.create_default_context(cafile=ca_path)
            except Exception:
                ssl_ctx = ssl.create_default_context()
        except Exception:
            ssl_ctx = None

        for url, timeout_s in candidates:
            try:
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "EstudioIA-Desktop/1.4", "Accept": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=timeout_s, context=ssl_ctx) as resp:
                    if getattr(resp, "status", 200) != 200:
                        continue
                    raw = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw)
                if not isinstance(data, dict) or not data:
                    continue
                clean: Dict[str, Dict[str, Any]] = {}
                for k, v in data.items():
                    if not isinstance(v, dict):
                        continue
                    if not any(v.get(f) for f in ("sku", "medidas", "nombre", "tipo_mueble")):
                        continue
                    sku_k = str(k or v.get("sku") or "").strip().upper()
                    if not sku_k:
                        continue
                    clean[sku_k] = {field: str(v.get(field) or "").strip() for field in SAFE_SKU_EXPORT_FIELDS}
                    if not clean[sku_k]["sku"]:
                        clean[sku_k]["sku"] = sku_k
                if clean:
                    return clean
            except Exception:
                continue
        return None

    def _load_sku_catalog_cache(self):
        """Carga en memoria el catálogo de SKUs alimentado desde Cloud MCP (fotos-anipa-mcp) sin tocar Base de Datos Generales."""
        from services.observability import classify_error, log_event, observe_call, safe_error_text

        self._sku_sync_attempted_at = time.time()
        temp_disk_cache = getattr(
            self,
            "_sku_disk_cache_path",
            Path(tempfile.gettempdir()) / "buena_espero_sku_catalog_cache_v1.json",
        )

        # 1. PRIORIDAD CLOUD MCP (fotos-anipa-mcp) CUANDO ESTÁ CONFIGURADO Y NO HAY MOCK INYECTADO
        if self._is_mcp_configured() and not self._has_injected_mock_sheets_service():
            mcp_cache = self._fetch_sku_catalog_from_mcp()
            if mcp_cache is not None:
                try:
                    temp_disk_cache.write_text(json.dumps(mcp_cache, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass
                return
            if self._sku_catalog_cache is None:
                self._sku_catalog_cache = {}
            return

        self.ensure_connected()
        if not self._can_use_sheets_service():
            dims_ro = self._load_readonly_sku_dimensions_index(force_refresh=False)
            if dims_ro:
                self._sku_catalog_cache = dict(dims_ro)
                self._sku_catalog_last_sync = time.time()
            else:
                self._sku_catalog_cache = {}
                self._sku_catalog_last_sync = time.time()
            return

        disk_cache = Path(__file__).resolve().parent.parent / "sku_catalog_cache.json"

        # 2. SOLO PARA MOCKS DE PRUEBAS UNITARIAS O HOJAS NO BLOQUEADAS EXPLÍCITAMENTE HABILITADAS
        if self._can_use_sheets_service():
            try:
                with observe_call("sheets_service", "load_sku_catalog_live") as obs:
                    tab_dg = self.get_datos_general_tab_name()
                    res = self.service.spreadsheets().values().get(
                        spreadsheetId=self.spreadsheet_id,
                        range=f"'{tab_dg}'!A4:AJ",
                        valueRenderOption="FORMATTED_VALUE"
                    ).execute()
                    rows = res.get("values", [])
                    live_cache = {}
                    for r in rows:
                        row_sku = str(r[0]).strip() if len(r) > 0 and r[0] else ""
                        if not row_sku:
                            continue
                        row_sku_upper = row_sku.upper()
                        nombre = str(r[1]).strip() if len(r) > 1 and r[1] else ""
                        frente = str(r[2]).strip() if len(r) > 2 and r[2] else ""
                        fondo = str(r[3]).strip() if len(r) > 3 and r[3] else ""
                        alto = str(r[4]).strip() if len(r) > 4 and r[4] else ""
                        diam = str(r[5]).strip() if len(r) > 5 and r[5] else ""
                        piso = str(r[6]).strip() if len(r) > 6 and r[6] else ""
                        cat = str(r[15]).strip() if len(r) > 15 and r[15] else ""
                        tipo = str(r[24]).strip() if len(r) > 24 and r[24] else ""

                        tipo_final = tipo if tipo else cat

                        _na_vals = {"N/A", "NONE", "0", "N/D", "-", "NA"}
                        frente_clean = "" if frente.upper() in _na_vals else frente
                        fondo_clean = "" if fondo.upper() in _na_vals else fondo
                        alto_clean = "" if alto.upper() in _na_vals else alto
                        diam_clean = "" if diam.upper() in _na_vals else diam
                        piso_clean = "" if piso.upper() in _na_vals else piso

                        medidas_parts = []
                        if diam_clean:
                            medidas_parts.append(f"D. {diam_clean} cm")
                        else:
                            if frente_clean: medidas_parts.append(f"{frente_clean} cm frente")
                            if fondo_clean: medidas_parts.append(f"{fondo_clean} cm fondo")
                        if alto_clean: medidas_parts.append(f"{alto_clean} cm alto")
                        if piso_clean:
                            medidas_parts.append(f"{piso_clean} cm piso al asiento")
                        medidas_str = " x ".join(medidas_parts) if medidas_parts else ""

                        foto_mueble = str(r[26]).strip() if len(r) > 26 and r[26] else ""
                        foto_tela = str(r[29]).strip() if len(r) > 29 and r[29] else ""
                        foto_madera = str(r[32]).strip() if len(r) > 32 and r[32] else ""
                        foto_swatch = str(r[35]).strip() if len(r) > 35 and r[35] else ""

                        live_cache[row_sku_upper] = {
                            "sku": row_sku,
                            "nombre": nombre,
                            "tipo_mueble": tipo_final,
                            "medidas": medidas_str,
                            "frente": frente_clean,
                            "fondo": fondo_clean,
                            "alto": alto_clean,
                            "diametro": diam_clean,
                            "foto_mueble_nom": foto_mueble,
                            "foto_tela_nom": foto_tela,
                            "foto_madera_nom": foto_madera,
                            "foto_swatch_nom": foto_swatch
                        }

                    self._sku_catalog_cache = live_cache
                    self._sku_catalog_last_sync = time.time()
                    obs["meta"]["source"] = "sheets_live"
                    obs["meta"]["sku_count"] = len(live_cache)
                    serialized = json.dumps(live_cache, ensure_ascii=False)
                    for target_p in (temp_disk_cache, disk_cache):
                        try:
                            target_p.write_text(serialized, encoding="utf-8")
                        except Exception:
                            pass
                    self.export_safe_sku_dimensions_static(live_cache)
                return
            except Exception as e:
                log_event(
                    "sheets.sku_catalog.live_sync_failed",
                    service="sheets_service",
                    operation="_load_sku_catalog_cache",
                    level="warning",
                    status="fallback",
                    error_class=classify_error(e),
                    meta={"error": safe_error_text(e, 220)},
                )

        if self._sku_catalog_cache is None:
            self._sku_catalog_cache = {}

    def get_pending_products(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        """Obtiene la lista de productos pendientes (solo activo cuando hay servicio autorizado o mock de pruebas)."""
        now = time.time()
        if (
            not force_refresh
            and self._pending_products_cache is not None
            and (now - self._pending_products_last_sync) < self._pending_cache_ttl
        ):
            return [dict(item) for item in self._pending_products_cache]

        self.ensure_connected()
        if not self._can_use_sheets_service():
            # Cargar desde caché pre-guardado si existe localmente
            cache_paths = [
                Path(__file__).resolve().parent.parent / "datos_general_cache.json",
                Path("app_alta_odoo/datos_general_cache.json"),
                Path("datos_general_cache.json")
            ]
            for cp in cache_paths:
                if cp.exists():
                    try:
                        with open(cp, "r", encoding="utf-8") as f:
                            cached = json.load(f)
                        self._pending_products_cache = cached
                        self._pending_products_last_sync = time.time()
                        return [dict(item) for item in cached]
                    except Exception as e:
                        print(f"[SheetsService] Error leyendo cache: {e}")
            return []

        tab_dg = self.get_datos_general_tab_name()
        try:
            res = self.service.spreadsheets().values().get(
                spreadsheetId=self.spreadsheet_id,
                range=f"'{tab_dg}'!A4:AZ",
                valueRenderOption="FORMATTED_VALUE"
            ).execute()
        except Exception as e:
            print(f"[SheetsService] Error accediendo a {self.spreadsheet_id} con pestaña '{tab_dg}': {e}")
            # Si no tiene permisos o falla conexión, cargar desde cache
            cache_paths = [
                Path(__file__).resolve().parent.parent / "datos_general_cache.json",
                Path("app_alta_odoo/datos_general_cache.json"),
                Path("datos_general_cache.json")
            ]
            for cp in cache_paths:
                if cp.exists():
                    try:
                        with open(cp, "r", encoding="utf-8") as f:
                            return json.load(f)
                    except Exception:
                        pass
            return []

        rows = res.get("values", [])
        products = []

        for idx, row in enumerate(rows):
            fila_num = idx + 4
            sku = row[0] if len(row) > 0 else ""
            nombre_viejo = row[1] if len(row) > 1 else ""

            if not sku and not nombre_viejo:
                continue

            foto_mueble_nom = row[26] if len(row) > 26 else ""
            foto_mueble_link = row[28] if len(row) > 28 else ""
            foto_tela_nom = row[29] if len(row) > 29 else ""
            foto_tela_link = row[31] if len(row) > 31 else ""
            foto_madera_nom = row[32] if len(row) > 32 else ""
            foto_madera_link = row[34] if len(row) > 34 else ""
            foto_swatch_nom = row[35] if len(row) > 35 else ""
            foto_swatch_link = row[37] if len(row) > 37 else ""

            tiene_fotos = bool(foto_mueble_link or foto_tela_link or foto_madera_link or foto_swatch_link or foto_mueble_nom)

            prod_data = {
                "fila": fila_num,
                "sku": sku,
                "nombre_viejo": nombre_viejo,
                "tiene_fotos": tiene_fotos,
                "sin_empaque": {
                    "frente": row[2] if len(row) > 2 else "",
                    "fondo": row[3] if len(row) > 3 else "",
                    "alto": row[4] if len(row) > 4 else "",
                    "diametro": row[5] if len(row) > 5 else "",
                    "piso_asiento": row[6] if len(row) > 6 else "",
                    "peso_kg": row[7] if len(row) > 7 else "",
                    "metro_3": row[8] if len(row) > 8 else ""
                },
                "con_empaque": {
                    "frente": row[9] if len(row) > 9 else "",
                    "fondo": row[10] if len(row) > 10 else "",
                    "alto": row[11] if len(row) > 11 else "",
                    "peso_kg": row[12] if len(row) > 12 else "",
                    "metro_cubico": row[13] if len(row) > 13 else ""
                },
                "proveedor": row[14] if len(row) > 14 else "",
                "categoria": row[15] if len(row) > 15 else "",
                "rama": row[16] if len(row) > 16 else "",
                "precio": row[17] if len(row) > 17 else "",
                "costo": row[18] if len(row) > 18 else "",
                "color_tela": row[21] if len(row) > 21 else "",
                "tamano": row[22] if len(row) > 22 else "",
                "modelo": row[23] if len(row) > 23 else "",
                "tipo_mueble": row[24] if len(row) > 24 else "",
                "nombre_nuevo": row[25] if len(row) > 25 else "",
                "fotos": {
                    "mueble_nombre": foto_mueble_nom,
                    "mueble_link": foto_mueble_link,
                    "tela_nombre": foto_tela_nom,
                    "tela_link": foto_tela_link,
                    "madera_nombre": foto_madera_nom,
                    "madera_link": foto_madera_link,
                    "swatch_nombre": foto_swatch_nom,
                    "swatch_link": foto_swatch_link
                },
                "bultos": row[38] if len(row) > 38 else "",
                "concatenado_sheet": row[40] if len(row) > 40 else "",
                "medidas_sheet": row[51] if len(row) > 51 else ""
            }
            products.append(prod_data)

        if products:
            try:
                cache_file = Path(__file__).resolve().parent.parent / "datos_general_cache.json"
                with open(cache_file, "w", encoding="utf-8") as cf:
                    json.dump(products, cf, ensure_ascii=False, indent=2)
            except Exception:
                pass

        self._pending_products_cache = products
        self._pending_products_last_sync = time.time()
        return [dict(item) for item in products]

    def _build_datos_general_updates(
        self,
        tab_dg: str,
        fila: int,
        data: Dict[str, Any],
        *,
        is_new: bool = False,
        explicit_sku: str = "",
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Optional[Dict[str, Any]]]:
        """Construye actualizaciones validadas y sanitizadas SOLO para columnas manuales permitidas en DATOS GENERAL."""
        updates: List[Dict[str, Any]] = []

        def _add_cell(col: str, val: Any) -> None:
            if col not in DATOS_GENERAL_ALLOWED_COLS or col in DATOS_GENERAL_LOCKED_COLS:
                raise ValueError(f"Columna protegida/no permitida en DATOS GENERAL: {col}")
            updates.append({"range": f"'{tab_dg}'!{col}{fila}", "values": [[val]]})

        data = data or {}
        fotos_in = dict(data.get("fotos") or {})
        se_in = dict(data.get("sin_empaque") or {})
        ce_in = dict(data.get("con_empaque") or {})
        normalized_out: Dict[str, Any] = {
            "fotos": {},
            "sin_empaque": {},
            "con_empaque": {},
        }

        # 1. Medidas Sin Empaque (Cols C a I)
        if se_in or is_new:
            if "frente" in se_in:
                v = sanitize_sheet_cell(se_in["frente"])
                normalized_out["sin_empaque"]["frente"] = v
                _add_cell("C", v)
            if "fondo" in se_in:
                v = sanitize_sheet_cell(se_in["fondo"])
                normalized_out["sin_empaque"]["fondo"] = v
                _add_cell("D", v)
            if "alto" in se_in:
                v = sanitize_sheet_cell(se_in["alto"])
                normalized_out["sin_empaque"]["alto"] = v
                _add_cell("E", v)
            if "diametro" in se_in or is_new:
                raw_diam = str(se_in.get("diametro") or "").strip()
                v = sanitize_sheet_cell(raw_diam or "n/A")
                normalized_out["sin_empaque"]["diametro"] = v
                _add_cell("F", v)
            if "piso_asiento" in se_in:
                v = sanitize_sheet_cell(se_in["piso_asiento"])
                normalized_out["sin_empaque"]["piso_asiento"] = v
                _add_cell("G", v)
            if "peso_kg" in se_in:
                v = sanitize_sheet_cell(se_in["peso_kg"])
                normalized_out["sin_empaque"]["peso_kg"] = v
                _add_cell("H", v)
            if "metro_3" in se_in:
                v = sanitize_sheet_cell(se_in["metro_3"])
                normalized_out["sin_empaque"]["metro_3"] = v
                _add_cell("I", v)

        # 2. Medidas Con Empaque (Cols J a N)
        if ce_in:
            if "frente" in ce_in:
                v = sanitize_sheet_cell(ce_in["frente"])
                normalized_out["con_empaque"]["frente"] = v
                _add_cell("J", v)
            if "fondo" in ce_in:
                v = sanitize_sheet_cell(ce_in["fondo"])
                normalized_out["con_empaque"]["fondo"] = v
                _add_cell("K", v)
            if "alto" in ce_in:
                v = sanitize_sheet_cell(ce_in["alto"])
                normalized_out["con_empaque"]["alto"] = v
                _add_cell("L", v)
            if "peso_kg" in ce_in:
                v = sanitize_sheet_cell(ce_in["peso_kg"])
                normalized_out["con_empaque"]["peso_kg"] = v
                _add_cell("M", v)
            if "metro_cubico" in ce_in:
                v = sanitize_sheet_cell(ce_in["metro_cubico"])
                normalized_out["con_empaque"]["metro_cubico"] = v
                _add_cell("N", v)

        # 3. Categoría (Col P)
        if "categoria" in data:
            v = sanitize_sheet_cell(data["categoria"])
            normalized_out["categoria"] = v
            _add_cell("P", v)

        # 4. Modelo (Col X), Tipo de Mueble (Col Y), Nombre Nuevo (Col Z)
        if "modelo" in data:
            v = _norm_upper_collapsed(data["modelo"])
            normalized_out["modelo"] = v
            _add_cell("X", v)
        if "tipo_mueble" in data:
            v = sanitize_sheet_cell(data["tipo_mueble"])
            normalized_out["tipo_mueble"] = v
            _add_cell("Y", v)
        if "nombre_nuevo" in data:
            v = _norm_upper_collapsed(data["nombre_nuevo"])
            normalized_out["nombre_nuevo"] = v
            _add_cell("Z", v)

        # 5-8. 4 Slots de Fotos con soporte explícito de desvinculación (clear_<slot>) y validación https://
        slot_defs = (
            ("mueble", "MUEBLE", "AA", "AC"),
            ("tela", "TELA", "AD", "AF"),
            ("madera", "MADERA", "AG", "AI"),
            ("swatch", "SWATCH", "AJ", "AL"),
        )
        for slot_key, slot_tipo, name_col, link_col in slot_defs:
            clear_flag = bool(data.get(f"clear_{slot_key}") or fotos_in.get(f"clear_{slot_key}"))
            name_field = f"{slot_key}_nombre"
            link_field = f"{slot_key}_link"
            if clear_flag:
                normalized_out["fotos"][name_field] = ""
                normalized_out["fotos"][link_field] = ""
                _add_cell(name_col, "")
                _add_cell(link_col, "")
                continue

            raw_nom = str(fotos_in.get(name_field) or "").strip()
            raw_lnk_val = fotos_in.get(link_field)
            raw_lnk_unstripped = "" if raw_lnk_val is None else str(raw_lnk_val)
            has_raw_lnk = bool(raw_lnk_unstripped.strip()) or any(ch in raw_lnk_unstripped for ch in ("\t", "\r", "\n"))
            if name_field in fotos_in and raw_nom:
                nom_clean = _norm_photo_stem(raw_nom)
                lnk_val = raw_lnk_unstripped
                if not has_raw_lnk:
                    found_lnk = self.buscar_link_drive_inteligente(nom_clean, tipo=slot_tipo)
                    lnk_val = "" if found_lnk is None else str(found_lnk)
                url_ok, clean_url, url_err = validate_https_url(lnk_val)
                if not url_ok:
                    return [], normalized_out, {
                        "ok": False,
                        "error": f"Enlace de {slot_key} inválido: {url_err}",
                        "invalid_link": True,
                    }
                normalized_out["fotos"][name_field] = nom_clean
                _add_cell(name_col, nom_clean)
                if clean_url:
                    normalized_out["fotos"][link_field] = clean_url
                    _add_cell(link_col, clean_url)
            elif link_field in fotos_in and has_raw_lnk:
                url_ok, clean_url, url_err = validate_https_url(raw_lnk_unstripped)
                if not url_ok:
                    return [], normalized_out, {
                        "ok": False,
                        "error": f"Enlace de {slot_key} inválido: {url_err}",
                        "invalid_link": True,
                    }
                normalized_out["fotos"][link_field] = clean_url
                _add_cell(link_col, clean_url)

        # 9. Bultos (Col AM) y SKU (Col A)
        if "bultos" in data or is_new:
            raw_bultos = str(data.get("bultos") or "").strip()
            if is_new and not raw_bultos:
                raw_bultos = "1 BULTO"
            v = _norm_upper_collapsed(raw_bultos)
            normalized_out["bultos"] = v
            _add_cell("AM", v)

        sku_raw = explicit_sku if explicit_sku else str(data.get("sku") or "").strip()
        if sku_raw:
            sku_clean = str(sanitize_sheet_cell(sku_raw))
            normalized_out["sku"] = sku_clean
            _add_cell("A", sku_clean)

        return updates, normalized_out, None

    def update_product_row_safe(self, fila: int, data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Actualiza de forma 100% segura y directa las celdas de entrada manual en DATOS GENERAL,
        sanitizando contra inyección de fórmulas, validando enlaces https://, permitiendo desvincular
        fotos (clear_<slot>) y respetando estrictamente la Fila 3 y columnas con fórmulas.
        """
        if isinstance(fila, bool) or not isinstance(fila, int) or fila < 4:
            return {
                "ok": False,
                "error": f"Fila inválida ({fila!r}): DATOS GENERAL solo permite escribir en filas >= 4 (Fila 3 protegida).",
            }
        self.ensure_connected()
        if not self._can_use_sheets_service():
            return {"ok": False, "error": "Google Sheets no está conectado."}

        tab_dg = self.get_datos_general_tab_name()
        try:
            updates, norm_data, build_err = self._build_datos_general_updates(
                tab_dg, fila, data, is_new=False
            )
            if build_err is not None:
                return build_err

            if updates:
                from services.observability import observe_call

                body = {
                    "valueInputOption": "USER_ENTERED",
                    "data": updates,
                }
                with observe_call("sheets_service", "update_product_row_safe", meta={"cells": len(updates)}):
                    self.service.spreadsheets().values().batchUpdate(
                        spreadsheetId=self.spreadsheet_id,
                        body=body,
                    ).execute()
        except Exception as exc:
            from services.observability import safe_error_text

            return {"ok": False, "error": f"Error guardando fila {fila} en DATOS GENERAL: {safe_error_text(exc, 240)}"}

        self._pending_products_cache = None
        self._sku_catalog_cache = None

        # Actualizar caché local datos_general_cache.json si existe
        try:
            cache_path = Path(__file__).resolve().parent.parent / "datos_general_cache.json"
            if cache_path.exists():
                with open(cache_path, "r", encoding="utf-8") as f:
                    prods = json.load(f)
                for p in prods:
                    if p.get("fila") == fila:
                        if norm_data.get("sku"):
                            p["sku"] = norm_data["sku"]
                        for key_f in ("categoria", "modelo", "tipo_mueble", "nombre_nuevo", "bultos"):
                            if key_f in norm_data:
                                p[key_f] = norm_data[key_f]
                        if "sin_empaque" in data:
                            merged_se = dict(p.get("sin_empaque") or {})
                            merged_se.update(norm_data.get("sin_empaque") or {})
                            p["sin_empaque"] = merged_se
                            fr = str(merged_se.get("frente", "") or "")
                            fo = str(merged_se.get("fondo", "") or "")
                            al = str(merged_se.get("alto", "") or "")
                            di = str(merged_se.get("diametro", "") or "").strip()
                            if di and not re.match(r"^(?:n/a|n/d|0(?:[.,]0+)?)$", di, re.IGNORECASE):
                                p["medidas_sheet"] = f"{di} CM DIAM"
                            elif fr and fo and al:
                                p["medidas_sheet"] = f"{fr}X{fo}X{al} CM"
                        if "con_empaque" in data:
                            merged_ce = dict(p.get("con_empaque") or {})
                            merged_ce.update(norm_data.get("con_empaque") or {})
                            p["con_empaque"] = merged_ce
                        has_photo_change = (
                            "fotos" in data
                            or any(data.get(f"clear_{s}") for s in ("mueble", "tela", "madera", "swatch"))
                        )
                        if has_photo_change:
                            merged_f = dict(p.get("fotos") or {})
                            merged_f.update(norm_data.get("fotos") or {})
                            p["fotos"] = merged_f
                            p["tiene_fotos"] = bool(
                                merged_f.get("mueble_link")
                                or merged_f.get("tela_link")
                                or merged_f.get("madera_link")
                                or merged_f.get("swatch_link")
                                or merged_f.get("mueble_nombre")
                            )
                        break
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(prods, f, ensure_ascii=False, indent=2)
        except Exception as e:
            from services.observability import classify_error, log_event, safe_error_text

            log_event(
                "sheets.local_cache_update.failed",
                service="sheets_service",
                operation="update_product_row_safe",
                level="warning",
                status="degraded",
                error_class=classify_error(e),
                meta={"error": safe_error_text(e, 220)},
            )

        return {"ok": True, "fila": fila, "updated_cells": len(updates)}

    def append_new_product_row_safe(self, sku: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Registra un producto/SKU nuevo en la primera fila libre >= 4 de DATOS GENERAL,
        validando unicidad del SKU (sin distinción de mayúsculas), sanitizando contra inyección
        de fórmulas, validando enlaces https:// y escribiendo SOLO columnas manuales permitidas.
        """
        raw_sku = str(sku or "").strip()
        if not raw_sku:
            return {"ok": False, "error": "El SKU es obligatorio para crear un producto nuevo."}
        clean_sku = str(sanitize_sheet_cell(raw_sku)).strip()
        if not clean_sku:
            return {"ok": False, "error": "El SKU proporcionado no es válido."}

        self.ensure_connected()
        if not self._can_use_sheets_service():
            return {"ok": False, "error": "Google Sheets no está conectado."}

        tab_dg = self.get_datos_general_tab_name()
        try:
            res = self.service.spreadsheets().values().get(
                spreadsheetId=self.spreadsheet_id,
                range=f"'{tab_dg}'!A4:B",
                valueRenderOption="FORMATTED_VALUE",
            ).execute()
            rows = res.get("values", []) or []
        except Exception as exc:
            from services.observability import safe_error_text

            return {"ok": False, "error": f"No se pudo leer DATOS GENERAL para validar SKU: {safe_error_text(exc, 220)}"}

        first_empty_row: Optional[int] = None
        target_sku_cmp = raw_sku.upper()
        clean_sku_cmp = clean_sku.lstrip("'").upper()
        for idx, row in enumerate(rows):
            row_num = idx + 4
            col_a = str(row[0] if len(row) > 0 else "").strip()
            col_b = str(row[1] if len(row) > 1 else "").strip()
            if col_a and col_a.lstrip("'").upper() in (target_sku_cmp, clean_sku_cmp):
                return {
                    "ok": False,
                    "error": f"El SKU '{raw_sku}' ya existe en la fila {row_num}.",
                    "duplicate_sku": True,
                    "existing_fila": row_num,
                }
            if not col_a and not col_b and first_empty_row is None:
                first_empty_row = row_num

        target_row = first_empty_row if first_empty_row is not None else max(4, 4 + len(rows))
        if target_row < 4:
            target_row = 4

        try:
            updates, norm_data, build_err = self._build_datos_general_updates(
                tab_dg, target_row, data or {}, is_new=True, explicit_sku=clean_sku
            )
            if build_err is not None:
                return build_err

            from services.observability import observe_call

            with observe_call("sheets_service", "append_new_product_row_safe", meta={"cells": len(updates)}):
                self.service.spreadsheets().values().batchUpdate(
                    spreadsheetId=self.spreadsheet_id,
                    body={"valueInputOption": "USER_ENTERED", "data": updates},
                ).execute()
        except Exception as exc:
            from services.observability import safe_error_text

            return {"ok": False, "error": f"Error creando producto '{raw_sku}' en fila {target_row}: {safe_error_text(exc, 240)}"}

        self._sku_catalog_cache = None
        self._pending_products_cache = None

        # Actualizar caché local datos_general_cache.json si existe
        try:
            cache_path = Path(__file__).resolve().parent.parent / "datos_general_cache.json"
            if cache_path.exists():
                with open(cache_path, "r", encoding="utf-8") as f:
                    prods = json.load(f)
                fotos_norm = norm_data.get("fotos") or {}
                se_norm = norm_data.get("sin_empaque") or {}
                ce_norm = norm_data.get("con_empaque") or {}
                prods.append({
                    "fila": target_row,
                    "sku": clean_sku,
                    "nombre_viejo": "",
                    "tiene_fotos": bool(
                        fotos_norm.get("mueble_link")
                        or fotos_norm.get("tela_link")
                        or fotos_norm.get("madera_link")
                        or fotos_norm.get("swatch_link")
                        or fotos_norm.get("mueble_nombre")
                    ),
                    "sin_empaque": {
                        "frente": se_norm.get("frente", ""),
                        "fondo": se_norm.get("fondo", ""),
                        "alto": se_norm.get("alto", ""),
                        "diametro": se_norm.get("diametro", "n/A"),
                        "piso_asiento": se_norm.get("piso_asiento", ""),
                        "peso_kg": se_norm.get("peso_kg", ""),
                        "metro_3": se_norm.get("metro_3", ""),
                    },
                    "con_empaque": {
                        "frente": ce_norm.get("frente", ""),
                        "fondo": ce_norm.get("fondo", ""),
                        "alto": ce_norm.get("alto", ""),
                        "peso_kg": ce_norm.get("peso_kg", ""),
                        "metro_cubico": ce_norm.get("metro_cubico", ""),
                    },
                    "proveedor": "",
                    "categoria": norm_data.get("categoria", ""),
                    "rama": "",
                    "precio": "",
                    "costo": "",
                    "color_tela": "",
                    "tamano": "",
                    "modelo": norm_data.get("modelo", ""),
                    "tipo_mueble": norm_data.get("tipo_mueble", ""),
                    "nombre_nuevo": norm_data.get("nombre_nuevo", ""),
                    "fotos": {
                        "mueble_nombre": fotos_norm.get("mueble_nombre", ""),
                        "mueble_link": fotos_norm.get("mueble_link", ""),
                        "tela_nombre": fotos_norm.get("tela_nombre", ""),
                        "tela_link": fotos_norm.get("tela_link", ""),
                        "madera_nombre": fotos_norm.get("madera_nombre", ""),
                        "madera_link": fotos_norm.get("madera_link", ""),
                        "swatch_nombre": fotos_norm.get("swatch_nombre", ""),
                        "swatch_link": fotos_norm.get("swatch_link", ""),
                    },
                    "bultos": norm_data.get("bultos", "1 BULTO"),
                    "concatenado_sheet": "",
                    "medidas_sheet": "",
                })
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(prods, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

        return {
            "ok": True,
            "fila": target_row,
            "sku": clean_sku,
            "updated_cells": len(updates),
        }

    def copy_or_upload_photo_to_final(
        self,
        *,
        slot: str,
        nombre: str,
        file_id: str = "",
        file_bytes: Optional[bytes] = None,
        filename: str = "",
        categoria: str = "",
        tipo_mueble: str = "",
        modelo: str = "",
        resize_px: int = 2054,
        already_in_final: bool = False,
    ) -> Dict[str, Any]:
        """
        Copia desde Drive o sube bytes locales a la subcarpeta definitiva bajo `fotos odoo`,
        aplicando formato cuadrado `#FFFFFF` (`2054×2054` por defecto, opcional `1254` o `0` original).
        NUNCA oculta errores de Drive: devuelve siempre `{"ok": bool, "nombre", "file_id", "link", "dest_path", "error"}`.
        """
        slot_key = str(slot or "mueble").strip().lower()
        if slot_key == "mueble":
            dest_path = determinar_subcarpeta_destino_mueble(categoria, tipo_mueble, modelo)
        elif slot_key == "tela":
            dest_path = "FOTOS TELAS/TELAS"
        elif slot_key == "madera":
            dest_path = "FOTOS TELAS/MADERAS"
        elif slot_key == "swatch":
            dest_path = "FOTOS TELAS/TELA - MADERA"
        else:
            dest_path = "OTROS"

        norm_name = _norm_photo_stem(nombre or filename)
        if not norm_name:
            return {
                "ok": False,
                "nombre": "",
                "file_id": "",
                "link": "",
                "dest_path": dest_path,
                "is_public": False,
                "error": "Nombre oficial de la foto vacío.",
            }

        try:
            target_px = 2054 if resize_px is None else int(resize_px)
        except Exception:
            target_px = 2054

        clean_file_id = str(file_id or "").strip()

        if already_in_final and clean_file_id and file_bytes is None:
            is_pub = False
            try:
                is_pub, _ = self.ensure_public_read_permission(clean_file_id)
            except Exception:
                is_pub = False
            return {
                "ok": True,
                "nombre": norm_name,
                "file_id": clean_file_id,
                "link": f"https://drive.google.com/file/d/{clean_file_id}/view?usp=sharing",
                "dest_path": dest_path,
                "is_public": bool(is_pub),
                "error": "",
            }

        self.ensure_connected()
        if not self.drive_service:
            return {
                "ok": False,
                "nombre": norm_name,
                "file_id": "",
                "link": "",
                "dest_path": dest_path,
                "is_public": False,
                "error": "Google Drive no está conectado.",
            }

        def _ensure_dest_folder_id() -> str:
            parts = [p for p in dest_path.replace("\\", "/").split("/") if p]
            cur_parent = self.fotos_final_drive_id
            for part in parts:
                next_parent = self.get_or_create_drive_folder(cur_parent, part)
                if not next_parent:
                    raise RuntimeError(f"No se pudo resolver o crear la carpeta destino '{part}' en '{dest_path}'.")
                cur_parent = next_parent
            return cur_parent

        def _upload_bytes_strict(payload_bytes: bytes, out_filename: str, mime: str, folder_id: str) -> Dict[str, Any]:
            media_cls = MediaIoBaseUpload
            if media_cls is None:
                try:
                    from googleapiclient.http import MediaIoBaseUpload as _mcls
                    media_cls = _mcls
                except Exception:
                    media_cls = None
            media = (
                media_cls(io.BytesIO(payload_bytes), mimetype=mime, resumable=True)
                if media_cls is not None
                else io.BytesIO(payload_bytes)
            )
            file_metadata = {"name": out_filename, "parents": [folder_id]}
            with self._drive_api_lock:
                uploaded = self.drive_service.files().create(
                    body=file_metadata,
                    media_body=media,
                    fields="id, name, webViewLink",
                    supportsAllDrives=True,
                ).execute()
            new_id = str((uploaded or {}).get("id") or "").strip()
            if not new_id:
                raise RuntimeError("Google Drive no devolvió el ID del archivo subido.")
            self._invalidate_drive_catalog_caches()
            is_pub, _ = self.ensure_public_read_permission(new_id)
            link = f"https://drive.google.com/file/d/{new_id}/view?usp=sharing"
            return {
                "ok": True,
                "nombre": norm_name,
                "file_id": new_id,
                "link": link,
                "dest_path": dest_path,
                "is_public": bool(is_pub),
                "error": "",
            }

        try:
            # Ruta 1: Subida local O descarga+resize desde Drive
            if file_bytes is not None or (clean_file_id and target_px > 0):
                raw_payload = bytes(file_bytes) if file_bytes is not None else self.get_drive_file_bytes(
                    clean_file_id, raise_on_error=True
                )
                if not raw_payload:
                    raise RuntimeError("Los bytes de la imagen están vacíos.")

                if target_px > 0:
                    from services.ai_prompt_service_v9 import AIPromptServiceV9

                    fmt = AIPromptServiceV9.format_image_2054_white(raw_payload, target_px=target_px)
                    out_bytes = fmt["png"]
                    out_filename = f"{norm_name}.png"
                    out_mime = "image/png"
                else:
                    ext = os.path.splitext(str(filename or "").strip())[1].lower() or ".jpg"
                    out_bytes = raw_payload
                    out_filename = f"{norm_name}{ext}"
                    out_mime = self.guess_mime_type(out_filename, default="image/jpeg")

                dest_folder_id = _ensure_dest_folder_id()
                return _upload_bytes_strict(out_bytes, out_filename, out_mime, dest_folder_id)

            # Ruta 2: Copia directa en Drive sin redimensionar (resize_px == 0)
            if clean_file_id:
                ext = os.path.splitext(str(filename or "").strip())[1].lower() or ".jpg"
                out_filename = f"{norm_name}{ext}"
                link = self.copy_and_rename_drive_file(
                    clean_file_id, out_filename, self.fotos_final_drive_id, dest_path
                )
                new_id = self.extract_drive_id(link)
                is_pub, _ = self._last_permission_status.get(new_id, (True, ""))
                return {
                    "ok": True,
                    "nombre": norm_name,
                    "file_id": new_id,
                    "link": link,
                    "dest_path": dest_path,
                    "is_public": bool(is_pub),
                    "error": "",
                }

            return {
                "ok": False,
                "nombre": norm_name,
                "file_id": "",
                "link": "",
                "dest_path": dest_path,
                "is_public": False,
                "error": "No se proporcionó archivo local ni file_id de Google Drive.",
            }
        except Exception as exc:
            from services.observability import safe_error_text

            return {
                "ok": False,
                "nombre": norm_name,
                "file_id": "",
                "link": "",
                "dest_path": dest_path,
                "is_public": False,
                "error": f"Error copiando/subiendo '{norm_name}' a '{dest_path}': {safe_error_text(exc, 260)}",
            }

    def extract_document_specs_ia(
        self,
        file_bytes: bytes,
        mime_type: str = "",
        filename: str = "",
        extra_notes: str = "",
    ) -> Dict[str, Any]:
        """Método de servicio delegado para extracción de ficha técnica con Gemini."""
        return extract_document_specs_ia(
            file_bytes=file_bytes,
            mime_type=mime_type,
            filename=filename,
            extra_notes=extra_notes,
        )

    def register_many_in_fotos_normalizadas(self, photos: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Registra fotos (en pruebas/mocks) o sincroniza Cloud MCP sin escribir en Base de Datos Generales."""
        from services.observability import classify_error, log_event, observe_call, safe_error_text

        self.ensure_connected()
        if not self._can_use_sheets_service():
            if self._is_mcp_configured():
                valid_count = 0
                for photo in photos or []:
                    raw_name = str(photo.get("nombre", "")).strip()
                    raw_link = str(photo.get("link") or "").strip()
                    if not raw_name:
                        continue
                    url_ok, clean_link, url_err = validate_https_url(raw_link)
                    if not url_ok:
                        return {
                            "ok": False,
                            "error": f"Enlace inválido para '{raw_name}': {url_err}",
                            "invalid_link": True,
                        }
                    if clean_link:
                        clean_stem = os.path.splitext(raw_name.upper())[0].strip()
                        self._drive_link_cache[f"MUEBLE:{clean_stem}"] = clean_link
                    valid_count += 1
                self.notify_mcp_catalog_refresh()
                return {"ok": True, "registered": valid_count, "updated": 0, "source": "mcp_refresh"}
            return {"ok": False, "error": "Google Sheets no está conectado."}

        type_map = {
            "MUEBLE": "MUEBLE",
            "PRODUCTO": "MUEBLE",
            "PRODUCTOS": "MUEBLE",
            "TELA": "TELA",
            "TELAS": "TELA",
            "MADERA": "MADERA",
            "MADERAS": "MADERA",
            "SWATCH": "SWATCH",
            "MUESTRA": "SWATCH",
            "MUESTRAS": "SWATCH",
        }
        columns = {
            "MUEBLE": ("B", "D", 1, 3),
            "TELA": ("F", "H", 5, 7),
            "MADERA": ("J", "L", 9, 11),
            "SWATCH": ("N", "P", 13, 15),
        }
        prepared = []
        for photo in photos or []:
            raw_name = str(photo.get("nombre", "")).strip()
            if not raw_name:
                continue
            safe_name = str(sanitize_sheet_cell(raw_name))
            photo_type = type_map.get(str(photo.get("tipo", "")).upper(), "MUEBLE")
            raw_link_val = photo.get("link")
            raw_link = "" if raw_link_val is None else str(raw_link_val)
            has_raw_link = bool(raw_link.strip()) or any(ch in raw_link for ch in ("\t", "\r", "\n"))
            if not has_raw_link:
                found_link = self.buscar_link_drive_inteligente(raw_name, tipo=photo_type)
                raw_link = "" if found_link is None else str(found_link)
            url_ok, clean_link, url_err = validate_https_url(raw_link)
            if not url_ok:
                return {
                    "ok": False,
                    "error": f"Enlace inválido para '{raw_name}': {url_err}",
                    "invalid_link": True,
                }
            prepared.append((photo_type, safe_name, raw_name.upper(), clean_link))

        if not prepared:
            return {"ok": True, "registered": 0, "updated": 0}

        try:
            with observe_call("sheets_service", "register_many_in_fotos_normalizadas", meta={"photos": len(prepared)}) as obs:
                tab_fn = self.get_fotos_normalizadas_tab_name()
                response = self.service.spreadsheets().values().get(
                    spreadsheetId=self.spreadsheet_id,
                    range=f"'{tab_fn}'!A4:P"
                ).execute()
                rows = response.get("values", [])
                existing_rows = {photo_type: {} for photo_type in columns}
                last_rows = {photo_type: 3 for photo_type in columns}

                for offset, row in enumerate(rows):
                    sheet_row = offset + 4
                    for photo_type, (_, _, name_index, link_index) in columns.items():
                        name = row[name_index].strip() if len(row) > name_index and row[name_index] else ""
                        link = row[link_index].strip() if len(row) > link_index and row[link_index] else ""
                        if name:
                            last_rows[photo_type] = sheet_row
                            existing_rows[photo_type].setdefault(name.lstrip("'").upper(), (sheet_row, link))

                updates = []
                registered_count = 0
                updated_count = 0
                for photo_type, safe_name, name_key, link in prepared:
                    name_col, link_col, _, _ = columns[photo_type]
                    if name_col in FOTOS_NORM_LOCKED_COLS or link_col in FOTOS_NORM_LOCKED_COLS:
                        raise ValueError(f"Intento bloqueado de escribir en columna fórmula de FOTOS NORMALIZADAS ({name_col}/{link_col})")
                    existing = existing_rows[photo_type].get(name_key.lstrip("'"))
                    if existing:
                        row_number, current_link = existing
                        if link and link.strip() != (current_link or "").strip():
                            updates.append({
                                "range": f"'{tab_fn}'!{link_col}{row_number}",
                                "values": [[link]],
                            })
                            existing_rows[photo_type][name_key.lstrip("'")] = (row_number, link)
                            updated_count += 1
                        continue

                    row_number = max(4, last_rows[photo_type] + 1)
                    last_rows[photo_type] = row_number
                    existing_rows[photo_type][name_key.lstrip("'")] = (row_number, link)
                    updates.append({
                        "range": f"'{tab_fn}'!{name_col}{row_number}",
                        "values": [[safe_name]],
                    })
                    if link:
                        updates.append({
                            "range": f"'{tab_fn}'!{link_col}{row_number}",
                            "values": [[link]],
                        })
                    registered_count += 1

                obs["meta"]["updates"] = len(updates)
                if updates:
                    self.service.spreadsheets().values().batchUpdate(
                        spreadsheetId=self.spreadsheet_id,
                        body={"valueInputOption": "USER_ENTERED", "data": updates},
                    ).execute()

                for photo_type, safe_name, name_key, link in prepared:
                    if not link:
                        continue
                    clean_name = os.path.splitext(name_key)[0].strip()
                    if self._fn_catalogs_by_type is not None:
                        catalog = self._fn_catalogs_by_type.get(photo_type)
                        if catalog is not None:
                            catalog[name_key] = link
                            catalog[clean_name] = link
                    if self._fn_catalog is not None:
                        self._fn_catalog[name_key] = link
                        self._fn_catalog[clean_name] = link
                    self._drive_link_cache[f"{photo_type}:{clean_name}"] = link
                return {"ok": True, "registered": registered_count, "updated": updated_count}
        except Exception as error:
            log_event(
                "sheets.fotos_normalizadas.register_failed",
                service="sheets_service",
                operation="register_many_in_fotos_normalizadas",
                level="error",
                status="error",
                error_class=classify_error(error),
                meta={"error": safe_error_text(error, 220)},
            )
            return {"ok": False, "error": safe_error_text(error, 220)}

    def register_in_fotos_normalizadas(self, foto_tipo: str, nombre_foto: str, link_foto: str = "") -> bool:
        """Registra una foto usando el flujo por lotes para conservar compatibilidad."""
        if not nombre_foto or not str(nombre_foto).strip():
            return False
        res = self.register_many_in_fotos_normalizadas([{
            "tipo": foto_tipo,
            "nombre": nombre_foto,
            "link": link_foto,
        }])
        return bool(isinstance(res, dict) and res.get("ok"))

    def test_connection(self) -> Dict[str, Any]:
        """Verifica el estado de conexión real con Google Sheets."""
        self.ensure_connected()
        if not self._can_use_sheets_service():
            return {
                "ok": False,
                "message": "Servicio Google Sheets desconectado (catálogo alimentado por Cloud MCP).",
                "client_email": self.client_email,
                "spreadsheet_id": self.spreadsheet_id
            }
        try:
            res = self.service.spreadsheets().get(spreadsheetId=self.spreadsheet_id).execute()
            title = res.get("properties", {}).get("title", "Desconocido")
            sheets = [s.get("properties", {}).get("title") for s in res.get("sheets", [])]
            return {
                "ok": True,
                "message": f"Conexión exitosa a Google Sheets: '{title}'",
                "title": title,
                "sheets": sheets,
                "client_email": self.client_email,
                "spreadsheet_id": self.spreadsheet_id
            }
        except Exception as e:
            return {
                "ok": False,
                "message": f"Error de acceso: {e}. Recuerda compartir la hoja con '{self.client_email}' como Editor.",
                "client_email": self.client_email,
                "spreadsheet_id": self.spreadsheet_id
            }

    @staticmethod
    def extract_drive_id(url_or_id: str) -> str:
        """Extrae el fileId o folderId limpio desde un enlace de Google Drive o devuelve el ID directo."""
        if not url_or_id:
            return ""
        val = str(url_or_id).strip()
        mf = re.search(r"/folders/([a-zA-Z0-9_-]{15,})", val)
        if mf:
            return mf.group(1)
        m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", val)
        if m:
            return m.group(1)
        m2 = re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", val)
        if m2:
            return m2.group(1)
        if re.fullmatch(r"[a-zA-Z0-9_-]{18,}", val):
            return val
        return ""

    def fetch_sku_assets_from_drive(self, sku_data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """
        Descarga automáticamente desde Google Drive (o muestras_madera local) los insumos
        registrados para un SKU en DATOS GENERAL: mueble, tela y madera.
        """
        out: Dict[str, Dict[str, Any]] = {}
        if not sku_data or not isinstance(sku_data, dict):
            return out

        app_dir = Path(__file__).resolve().parent.parent
        maderas_dir = app_dir / "muestras_madera"

        mapping = [
            ("mueble", sku_data.get("foto_mueble_nom", ""), "MUEBLE"),
            ("tela", sku_data.get("foto_tela_nom", ""), "TELA"),
            ("madera", sku_data.get("foto_madera_nom", ""), "MADERA"),
        ]
        for key, raw_name, cat_type in mapping:
            nom = str(raw_name or "").strip()
            if not nom or nom.upper() in ("N/A", "NONE", "-", "0"):
                continue

            # Para madera, revisar primero catálogo local muestras_madera/ (0ms)
            if key == "madera" and maderas_dir.exists():
                stem_target = os.path.splitext(nom)[0].strip().upper()
                local_hit = next(
                    (
                        f for f in maderas_dir.iterdir()
                        if f.is_file() and f.stem.replace("_", " ").strip().upper() == stem_target
                    ),
                    None,
                )
                if local_hit:
                    try:
                        out[key] = {
                            "name": local_hit.stem,
                            "filename": local_hit.name,
                            "bytes": local_hit.read_bytes(),
                            "source": "local",
                        }
                        continue
                    except Exception:
                        pass

            link = self.buscar_link_drive_inteligente(nom, tipo=cat_type)
            fid = self.extract_drive_id(link)
            if fid:
                raw_bytes = self.get_drive_file_bytes(fid)
                if raw_bytes:
                    ext = os.path.splitext(nom)[1] or ".jpg"
                    fname = nom if os.path.splitext(nom)[1] else f"{nom}{ext}"
                    out[key] = {
                        "name": os.path.splitext(nom)[0].strip(),
                        "filename": fname,
                        "bytes": raw_bytes,
                        "drive_id": fid,
                        "link": link,
                        "source": "drive",
                    }
        return out

    def publish_photo_and_get_urls(
        self,
        file_bytes: bytes,
        filename: str,
        dest: str = "buzon",
        subfolder: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, str]:
        """
        Sube una fotografía generada (ej. 2054×2054 PNG/JPG) a Google Drive (Buzón o Fotos Final),
        habilita lectura por enlace ('anyone' -> 'reader') y retorna todas las URLs listas para
        Odoo, Google Sheets y Canva.
        """
        if not file_bytes:
            raise ValueError("No hay bytes de imagen para subir.")
        self.ensure_connected()
        if not self.drive_service:
            raise RuntimeError("Google Drive no está conectado.")

        dest_norm = (dest or "render").strip().lower()
        if dest_norm == "render":
            target_parent = self.render_drive_id
        elif dest_norm == "subir":
            target_parent = self.subir_drive_id
        elif dest_norm == "final":
            target_parent = self.fotos_final_drive_id
        elif dest_norm == "info_mia":
            target_parent = self.info_mia_drive_id
        else:
            target_parent = self.resolve_active_staging_folder_id()

        if subfolder and subfolder.strip() and dest_norm in ("final", "render"):
            for part in [p for p in subfolder.replace("\\", "/").split("/") if p]:
                folder_id = self.get_or_create_drive_folder(target_parent, part)
                if folder_id:
                    target_parent = folder_id

        mime = self.guess_mime_type(filename, default="image/png")
        media_cls = MediaIoBaseUpload
        if media_cls is None:
            try:
                from googleapiclient.http import MediaIoBaseUpload as _mcls
                media_cls = _mcls
            except Exception:
                media_cls = None
        media = media_cls(io.BytesIO(file_bytes), mimetype=mime, resumable=True) if media_cls is not None else io.BytesIO(file_bytes)
        body: Dict[str, Any] = {
            "name": filename,
            "parents": [target_parent],
        }
        if metadata:
            body["description"] = json.dumps(metadata, ensure_ascii=False)

        with self._drive_api_lock:
            uploaded = self.drive_service.files().create(
                body=body,
                media_body=media,
                fields="id, name, webViewLink",
                supportsAllDrives=True,
            ).execute()

        file_id = uploaded.get("id", "")
        if not file_id:
            raise RuntimeError("Google Drive no devolvió un ID de archivo.")

        self._invalidate_drive_catalog_caches()
        is_public, perm_msg = self.ensure_public_read_permission(file_id)

        return {
            "file_id": file_id,
            "filename": filename,
            "is_public": is_public,
            "permission_status": perm_msg,
            "folder_url": f"https://drive.google.com/drive/folders/{target_parent}",
            "drive_view_url": f"https://drive.google.com/file/d/{file_id}/view?usp=sharing",
            "direct_cdn_url": f"https://lh3.googleusercontent.com/d/{file_id}=s2048",
            "download_url": f"https://drive.google.com/uc?export=download&id={file_id}",
        }

sheets_service = SheetsService()
