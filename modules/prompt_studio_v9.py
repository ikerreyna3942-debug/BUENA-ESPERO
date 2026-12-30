"""
Interfaz de Estudio IA V9 · Gemini Nano Banana 3 (`render_prompt_studio_v9`).

Clon de V8 (que extiende V7) con servicio `ai_prompt_service_v9`: prompts de AI Studio con
los ajustes de `gemini-nano-banana-3` (2K, opaque, thinking) y fallback de modelos.

Cumple estrictamente las 4 reglas de GEMINI.md sin modificar ningún archivo de V1–V7:
  1. Encabezado ultra limpio en 1 sola línea horizontal (modo + sub-opción + barra SKU/Mueble/Medidas),
     vistas previas propias de 76x76 px con zoom al pasar el cursor + botón 🖼️ Copiar foto
     (arquitectura limpia de 2 fotos en modo Tela: Mueble HD + <mueble>_V8_LIENZO_ESCALA.png,
     sin 3.ª foto macro competidora; 3 fotos únicamente con Madera + Tela), cero credenciales en UI,
     y únicamente los 3 botones de acción (🚀 <Modo elegido>, ↘️ 3/4 Derecha, 🗑️ Borrar).
  2. Botón 🗑️ Borrar que limpia fotos, SKU, medidas, notas y resultados SIN reiniciar jamás
     v9_keep_mode ni las sub-opciones activas (v9_keep_vista, v9_keep_matmode, v9_keep_room, v9_keep_folder).
  3. Cobertura 100% en EL CASCO COMPLETO + cojines, escala física 1:1 (~97% reducción macro),
     calibración CIELAB dinámica (+30% por defecto o ajuste pedido en Notas), y toma 3/4 Derecha
     en #FFFFFF, 0% sombras y 2054 x 2054 px exactos.
  4. Carga paralela (ThreadPoolExecutor + BFS multi-raíz en Drive) desde RENDER, SUBIR,
     Cotización y SM S Mueblería, más Telas y Maderas, responsiva <= 640px y puente directo a Alta de Fotos.
"""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import io
import os
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st
import streamlit.components.v1 as components

from modules.sku_banner import render_sku_autofill_bar
from modules.ui_helpers import (
    apply_integrated_prompt_fields,
    build_resilient_photo_img_html,
    fetch_alta_fotos_images,
    inject_drag_only_uploader_guard,
    load_drive_file_cached,
    make_thumbnail_bytes,
    prepare_exact_copy_image_bytes,
    register_streamlit_media_url,
    render_copy_button,
    resolve_copied_photo_filename,
)
from services.ai_prompt_service_v8 import (
    ALL_SINGLE_VIEWS,
    MATERIAL_SUBMODES,
    MODES,
    ROOM_PRESETS,
    _describe_v8_calibration_labels,
    parse_v8_user_fabric_directives,
    resolve_v8_furniture_type_hint,
)
from services.ai_prompt_service_v9 import ai_prompt_service_v9
from services.turntable_v9 import DEFAULT_FRAMES, generate_turntable
from services.sheets_service import SUBIR_DRIVE_ID, sheets_service

# Carpetas de fotos de muebles en V9 (RENDER + SUBIR + Cotización + SM S Mueblería)
FOLDER_MUEBLES_RENDER_DRIVE_ID = "1Xc-gaDUJHNSd_XSTob3b39CNYoC9UreX"
FOLDER_MUEBLES_SUBIR_DRIVE_ID = SUBIR_DRIVE_ID  # "11_rR-qhgM02Sfx9zw7uHU5AwXvTpKD4p"
FOLDER_MUEBLES_SM_MUEBLERIA_DRIVE_ID = "1P06GIuVHFPhQtE2kvPX-_JPA9A6N-qoF"

LOCAL_RENDER_MUEBLES_DIR = Path(r"I:\Mi unidad\DOC ANIPA\Fotos general\Informacion mia\RENDER")
LOCAL_SUBIR_MUEBLES_DIR = Path(r"G:\Mi unidad\DOC ANIPA\Fotos general\Fotos de del proyeto\SUBIR")
LOCAL_COTIZACION_MUEBLES_DIR = Path(r"G:\Mi unidad\DOC ANIPA\Fotos general\Informacion de fotos\Cotizacipón")
LOCAL_SM_MUEBLERIA_MUEBLES_DIR = Path(r"I:\Mi unidad\PROYECTOS FINALES\PLANTILLAS\PRESENTACION\FOTOS SM S MUEBLERIA")

# Carpetas de materiales (telas + maderas)
FOLDER_TELAS_DRIVE_ID = "1JKJPXcnPFPeoUOo_mBIUyl_KXM0Fn3Ul"
FOLDER_TELAS_ODOO_DRIVE_ID = "12gsKZVs6rFonOO8CIxokuE73bxhq8tS9"
FOLDER_MADERAS_DRIVE_ID = "1Jq2u1A6-xKi1YigUYSIzLauUww_RJ5Lx"

FURNITURE_FOLDER_CHOICES: Dict[str, str] = {
    "📁 Todas las carpetas": "ALL",
    "🛋️ RENDER": "RENDER",
    "📤 SUBIR": "SUBIR",
    "💰 Cotización": "COTIZACION",
    "🏪 SM S Mueblería": "SM_MUEBLERIA",
}

_FURNITURE_FOLDER_SPECS: Dict[str, Dict[str, Any]] = {
    "RENDER": {
        "source": "RENDER",
        "drive_id": FOLDER_MUEBLES_RENDER_DRIVE_ID,
        "drive_path": None,
        "local_rel_paths": [
            r"Mi unidad\DOC ANIPA\Fotos general\Informacion mia\RENDER",
        ],
    },
    "SUBIR": {
        "source": "SUBIR",
        "drive_id": FOLDER_MUEBLES_SUBIR_DRIVE_ID,
        "drive_path": [
            ("DOC ANIPA",),
            ("Fotos general", "Fotos generales"),
            ("Fotos de del proyeto", "Fotos del proyecto"),
            ("SUBIR", "SUBIR PROPT"),
        ],
        "local_rel_paths": [
            r"Mi unidad\DOC ANIPA\Fotos general\Fotos de del proyeto\SUBIR",
            r"Mi unidad\DOC ANIPA\Fotos general\Fotos de del proyeto\SUBIR PROPT",
        ],
    },
    "COTIZACION": {
        "source": "Cotización",
        "drive_id": "",
        "drive_path": [
            ("DOC ANIPA",),
            ("Fotos general", "Fotos generales"),
            ("Informacion de fotos", "Información de fotos"),
            ("Cotizacipón", "Cotización", "Cotizacion", "Cotizaciones"),
        ],
        "local_rel_paths": [
            r"Mi unidad\DOC ANIPA\Fotos general\Informacion de fotos\Cotizacipón",
            r"Mi unidad\DOC ANIPA\Fotos general\Informacion de fotos\Cotización",
            r"Mi unidad\DOC ANIPA\Fotos general\Información de fotos\Cotizacipón",
            r"Mi unidad\DOC ANIPA\Fotos general\Información de fotos\Cotización",
        ],
    },
    "SM_MUEBLERIA": {
        "source": "SM S Mueblería",
        "drive_id": FOLDER_MUEBLES_SM_MUEBLERIA_DRIVE_ID,
        "drive_path": [
            ("PROYECTOS FINALES",),
            ("PLANTILLAS",),
            ("PRESENTACION", "PRESENTACIÓN"),
            ("FOTOS SM S MUEBLERIA", "FOTOS SM´S MUEBLERIA", "FOTOS SMS MUEBLERIA"),
        ],
        "local_rel_paths": [
            r"Mi unidad\PROYECTOS FINALES\PLANTILLAS\PRESENTACION\FOTOS SM S MUEBLERIA",
            r"Mi unidad\PROYECTOS FINALES\PLANTILLAS\PRESENTACIÓN\FOTOS SM S MUEBLERIA",
        ],
    },
}

IMG_TYPES = ["png", "jpg", "jpeg", "webp", "bmp", "heic", "tiff", "jfif", "avif"]
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic", ".tiff", ".jfif", ".avif"}
MATERIAL_MODES = dict(MATERIAL_SUBMODES)

# Modos V9 = modos V7/V8 + Giro 360° (12 cuadros para el Zoetrope Museum, Nano Banana 3)
GIRO_MODE_ID = "giro_360"
V9_MODES: Dict[str, str] = {**MODES, GIRO_MODE_ID: "🔄 Giro 360°"}


def _scan_local_dir(target_dir: Path, recursive: bool = False, source_label: str = "") -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    if not target_dir.exists():
        return items
    seen = set()
    iterator = sorted(target_dir.rglob("*")) if recursive else sorted(target_dir.iterdir())
    for f in iterator:
        if f.is_file() and f.suffix.lower() in _IMAGE_EXTS and not f.name.startswith("."):
            clean_name = f.stem.replace("_", " ").strip() if not recursive else f.stem.strip()
            key = clean_name.upper()
            if key in seen:
                continue
            seen.add(key)
            item: Dict[str, str] = {
                "id": "",
                "name": clean_name,
                "filename": f.name,
                "local_path": str(f),
            }
            if source_label:
                item["source"] = source_label
            items.append(item)
    return items


def _candidate_local_dirs(folder_key: str) -> List[Path]:
    dirs: List[Path] = []
    if folder_key == "RENDER":
        dirs.append(LOCAL_RENDER_MUEBLES_DIR)
    elif folder_key == "SUBIR":
        dirs.append(LOCAL_SUBIR_MUEBLES_DIR)
    elif folder_key == "COTIZACION":
        dirs.append(LOCAL_COTIZACION_MUEBLES_DIR)
    elif folder_key == "SM_MUEBLERIA":
        dirs.append(LOCAL_SM_MUEBLERIA_MUEBLES_DIR)

    if os.name == "nt":
        spec = _FURNITURE_FOLDER_SPECS.get(folder_key, {})
        for drv in ("I:", "G:", "H:", "D:", "E:", "F:"):
            for rel in spec.get("local_rel_paths", []):
                cand = Path(f"{drv}\\{rel}")
                if cand not in dirs:
                    dirs.append(cand)
    return dirs


def _scan_local_furniture_folder(folder_key: str) -> List[Dict[str, str]]:
    spec = _FURNITURE_FOLDER_SPECS[folder_key]
    source_label = spec["source"]
    local_items: List[Dict[str, str]] = []
    seen_local = set()
    for cand_dir in _candidate_local_dirs(folder_key):
        for it in _scan_local_dir(cand_dir, recursive=True, source_label=source_label):
            k = it["name"].strip().upper()
            if k not in seen_local:
                seen_local.add(k)
                local_items.append(it)
    return local_items


def _resolve_furniture_drive_id(folder_key: str) -> str:
    spec = _FURNITURE_FOLDER_SPECS[folder_key]
    drive_id = spec.get("drive_id", "")
    if drive_id:
        return drive_id
    if spec.get("drive_path"):
        return sheets_service.find_drive_folder_by_path(
            spec["drive_path"],
            fallback_id=drive_id,
        )
    return ""


def _merge_telas_lists(*lists: List[Dict[str, str]]) -> List[Dict[str, str]]:
    merged: List[Dict[str, str]] = []
    seen_ids = set()
    by_name: Dict[str, Dict[str, str]] = {}
    for lst in lists:
        for item in lst or []:
            if not isinstance(item, dict):
                continue
            fid = str(item.get("id") or "").strip()
            raw_name = str(item.get("name") or "").strip()
            nm_key = raw_name.upper()
            if fid and fid in seen_ids:
                continue
            if nm_key and nm_key in by_name:
                existing = by_name[nm_key]
                if fid and not existing.get("id"):
                    existing["id"] = fid
                    seen_ids.add(fid)
                if item.get("local_path") and not existing.get("local_path"):
                    existing["local_path"] = item["local_path"]
                continue
            if not nm_key and not fid:
                continue
            item_copy = dict(item)
            if fid:
                seen_ids.add(fid)
            if nm_key:
                by_name[nm_key] = item_copy
            merged.append(item_copy)
    return merged


_LOCAL_TELAS_REL_PATHS: Tuple[str, ...] = (
    r"Unidades compartidas\CREATA muebles contenidos\Agencia BWE\Catálogo CREATA muebles\Material CREATA muebles\fotos odoo\FOTOS TELAS\TELAS",
    r"Shared drives\CREATA muebles contenidos\Agencia BWE\Catálogo CREATA muebles\Material CREATA muebles\fotos odoo\FOTOS TELAS\TELAS",
    r"Mi unidad\CREATA muebles contenidos\Agencia BWE\Catálogo CREATA muebles\Material CREATA muebles\fotos odoo\FOTOS TELAS\TELAS",
)

_LOCAL_MADERAS_REL_PATHS: Tuple[str, ...] = (
    r"Unidades compartidas\CREATA muebles contenidos\Agencia BWE\Catálogo CREATA muebles\Material CREATA muebles\fotos odoo\FOTOS TELAS\MADERAS",
    r"Shared drives\CREATA muebles contenidos\Agencia BWE\Catálogo CREATA muebles\Material CREATA muebles\fotos odoo\FOTOS TELAS\MADERAS",
    r"Mi unidad\CREATA muebles contenidos\Agencia BWE\Catálogo CREATA muebles\Material CREATA muebles\fotos odoo\FOTOS TELAS\MADERAS",
)


def _scan_local_rel_paths(
    rel_paths: Tuple[str, ...],
    *,
    source_label: str,
    exclude_subfolders: Tuple[str, ...] = (),
) -> List[Dict[str, str]]:
    """Escanea rutas relativas en Google Drive de escritorio (G:, I:, etc.) sin depender de Drive API."""
    if os.name != "nt":
        return []
    excl_upper = {s.upper() for s in exclude_subfolders}
    found: List[Dict[str, str]] = []
    seen = set()
    for drv in ("G:", "I:", "H:", "D:", "E:", "F:"):
        for rel in rel_paths:
            cand = Path(f"{drv}\\{rel}")
            if not cand.exists() or not cand.is_dir():
                continue
            try:
                for f in sorted(cand.rglob("*")):
                    if not f.is_file() or f.suffix.lower() not in _IMAGE_EXTS or f.name.startswith("."):
                        continue
                    if excl_upper and any(p.upper() in excl_upper for p in f.relative_to(cand).parts[:-1]):
                        continue
                    clean_name = f.stem.strip()
                    key = clean_name.upper()
                    if not key or key in seen:
                        continue
                    seen.add(key)
                    found.append({
                        "id": "",
                        "name": clean_name,
                        "filename": f.name,
                        "local_path": str(f),
                        "source": source_label,
                    })
            except Exception:
                continue
    return found


def _scan_local_telas_folders() -> List[Dict[str, str]]:
    return _scan_local_rel_paths(
        _LOCAL_TELAS_REL_PATHS,
        source_label="Telas",
        exclude_subfolders=("MADERAS",),
    )


def _scan_local_maderas_folders() -> List[Dict[str, str]]:
    return _scan_local_rel_paths(_LOCAL_MADERAS_REL_PATHS, source_label="Maderas")


@st.cache_data(ttl=1800, max_entries=2, show_spinner="📂 Cargando catálogo de fotos...")
def cargar_todo_catalogo_v9(
    refresh_tick: int = 0,
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], List[Dict[str, str]]]:
    """
    Carga muebles (RENDER, SUBIR, Cotización, SM S Mueblería), telas (carpeta oficial TELAS)
    y maderas (carpeta oficial MADERAS) en paralelo con ThreadPoolExecutor y un único pase BFS multi-raíz en Google Drive.
    """
    _ = refresh_tick
    f_keys = ["RENDER", "SUBIR", "COTIZACION", "SM_MUEBLERIA"]
    app_dir = Path(__file__).resolve().parent.parent

    def _fetch_drive_batches() -> Dict[str, List[Dict[str, str]]]:
        try:
            if sheets_service.ensure_connected():
                folder_map = {
                    "RENDER": _resolve_furniture_drive_id("RENDER"),
                    "SUBIR": _resolve_furniture_drive_id("SUBIR"),
                    "COTIZACION": _resolve_furniture_drive_id("COTIZACION"),
                    "SM_MUEBLERIA": _resolve_furniture_drive_id("SM_MUEBLERIA"),
                    "TELAS": FOLDER_TELAS_DRIVE_ID,
                    "MADERAS": FOLDER_MADERAS_DRIVE_ID,
                }
                return sheets_service.get_multiple_drive_folders_files(
                    folder_map,
                    recursive=True,
                    max_depth=4,
                    ttl=1800,
                    stale_ok=True,
                )
        except Exception:
            pass
        return {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        fut_drive = ex.submit(_fetch_drive_batches)
        fut_loc = {k: ex.submit(_scan_local_furniture_folder, k) for k in f_keys}
        fut_wood = ex.submit(_scan_local_dir, app_dir / "muestras_madera", False)
        fut_telas_loc = ex.submit(_scan_local_telas_folders)
        fut_wood_loc = ex.submit(_scan_local_maderas_folders)
        drive_batches = fut_drive.result()
        local_by_key = {k: fut.result() for k, fut in fut_loc.items()}
        local_maderas = fut_wood.result()
        local_telas = fut_telas_loc.result()
        local_drive_maderas = fut_wood_loc.result()

    all_muebles: List[Dict[str, str]] = []
    for k in f_keys:
        source_label = _FURNITURE_FOLDER_SPECS[k]["source"]
        loc_items = local_by_key.get(k, [])
        seen_local = {str(it.get("name") or "").strip().upper() for it in loc_items}
        all_muebles.extend(loc_items)
        for d in drive_batches.get(k, []):
            d_name = str(d.get("name") or "").strip() if isinstance(d, dict) else ""
            if not d_name or d_name.upper() in seen_local:
                continue
            item_copy = dict(d)
            item_copy["name"] = d_name
            item_copy["source"] = source_label
            all_muebles.append(item_copy)

    all_telas = _merge_telas_lists(
        drive_batches.get("TELAS", []),
        local_telas,
    )
    drive_maderas = drive_batches.get("MADERAS", [])
    all_maderas = _merge_telas_lists(
        drive_maderas,
        local_drive_maderas,
        [] if (drive_maderas or local_drive_maderas) else local_maderas,
    )
    return all_muebles, all_telas, all_maderas


def invalidate_v9_catalog_caches() -> None:
    for fn in (cargar_todo_catalogo_v9, _search_drive_live_cached_v9):
        try:
            fn.clear()
        except Exception:
            pass


def _read_files(files: Any) -> Tuple[List[bytes], List[str]]:
    if not files:
        return [], []
    lst = files if isinstance(files, list) else [files]
    data: List[bytes] = []
    names: List[str] = []
    for f in lst:
        data.append(f.getvalue() if hasattr(f, "getvalue") else f.read())
        names.append(getattr(f, "name", "foto.jpg"))
    return data, names


def _load_catalog_item_bytes(item: Dict[str, Any]) -> Optional[bytes]:
    if not item:
        return None
    if item.get("bytes"):
        return bytes(item["bytes"])
    if item.get("local_path") and os.path.exists(item["local_path"]):
        try:
            return Path(item["local_path"]).read_bytes()
        except Exception:
            return None
    if item.get("id"):
        return load_drive_file_cached(item["id"])
    return None


def filter_catalog_photos_by_name_v9(
    items: List[Dict[str, str]],
    query: str = "",
    active_names_upper: Optional[set] = None,
) -> List[Dict[str, str]]:
    active_set = active_names_upper or set()
    q_norm = sheets_service._norm_drive_name(query.replace("_", " ").replace("-", " "))
    tokens = [t for t in q_norm.split(" ") if t]

    if not tokens:
        return sorted(
            items,
            key=lambda x: (
                0 if str(x.get("name") or "").strip().upper() in active_set else 1,
                str(x.get("name") or "").upper(),
            ),
        )

    scored: List[Tuple[int, str, Dict[str, str]]] = []
    for it in items:
        name_raw = str(it.get("name") or "")
        fname_raw = str(it.get("filename") or "")
        src_raw = str(it.get("source") or "")
        sub_raw = str(it.get("subcarpeta") or "")
        name_norm = sheets_service._norm_drive_name(name_raw.replace("_", " ").replace("-", " "))
        haystack = sheets_service._norm_drive_name(
            f"{name_raw} {fname_raw} {src_raw} {sub_raw}".replace("_", " ").replace("-", " ")
        )
        if all(tok in haystack for tok in tokens):
            is_active = 0 if name_raw.strip().upper() in active_set else 1
            if name_norm == q_norm:
                rank = 0
            elif name_norm.startswith(tokens[0]):
                rank = 1
            elif q_norm in name_norm:
                rank = 2
            else:
                rank = 3
            scored.append((is_active * 10 + rank, name_raw.upper(), it))

    scored.sort(key=lambda x: (x[0], x[1]))
    return [x[2] for x in scored]


def _extract_exact_photo_stem(filename: str, fallback: str = "Mueble") -> str:
    raw = os.path.basename(str(filename or "").strip())
    if raw:
        stem = os.path.splitext(raw)[0].strip()
        if stem:
            return stem
    return (fallback or "Mueble").strip()


# ==============================================================================
# VISTAS PREVIAS PROPIAS DE V9 (76x76 PX CON ZOOM AL PASAR EL CURSOR + COPIAR FOTO)
# ==============================================================================
def build_ordered_photo_thumbs_v9(
    mode: str,
    material_mode: str,
    m_names: List[str],
    m_bytes: List[bytes],
    m_source: str,
    fabric_name: str,
    fabric_bytes: Optional[bytes],
    wood_name: str,
    wood_bytes: Optional[bytes],
    batch_views_files: List[Tuple[str, bytes]],
    tipo_mueble: str = "",
    medidas_texto: str = "",
    vista_id: str = "",
    custom_notes: str = "",
) -> List[Tuple[str, bytes, str]]:
    """
    Construye las tarjetas copiables 76x76 px en el MISMO orden exacto Image 1..N que
    build_v8_reference_pack (arquitectura limpia de 2 fotos en modo Tela: Mueble HD +
    <mueble>_V8_LIENZO_ESCALA.png; 3 fotos solo cuando se selecciona Madera + Tela).
    """
    has_any_furn = bool(m_bytes)
    has_any_batch = bool(batch_views_files)
    is_blueprint = mode == "plano" or (mode == "vista_suelta" and vista_id == "vista_plano_tecnico")
    inferred_primary_fn = (
        m_names[0]
        if m_names
        else (batch_views_files[0][0] if batch_views_files else "")
    )
    inferred_primary_name = _extract_exact_photo_stem(inferred_primary_fn, fallback="") if inferred_primary_fn else ""
    eff_tipo = resolve_v8_furniture_type_hint(
        tipo_mueble=tipo_mueble,
        furniture_name=inferred_primary_name,
        primary_filename=inferred_primary_fn,
    )

    if mode == "hd" and not has_any_furn and (fabric_bytes or wood_bytes):
        pack = ai_prompt_service_v9.build_v8_reference_pack(
            mode="hd",
            furniture_name=fabric_name or wood_name or "muestra.png",
            furniture_filenames=[fabric_name or wood_name or "muestra.png"],
            furniture_bytes_list=[fabric_bytes or wood_bytes or b""],
            fabric_bytes=fabric_bytes,
            wood_bytes=wood_bytes,
            is_hd_swatch=True,
        )
        return [(p["filename"], p["bytes"], p["label"]) for p in pack if p.get("bytes")]

    if mode in ("vistas_tela", "clonar_color"):
        if not has_any_batch and not fabric_bytes and not has_any_furn:
            return []
        if mode == "vistas_tela" and not has_any_batch and fabric_bytes:
            prev_vt = ai_prompt_service_v9.build_calibrated_swatch_preview_bytes(
                fabric_bytes,
                custom_notes=custom_notes,
            )
            if prev_vt:
                return [(resolve_copied_photo_filename(fabric_name, "tela.png"), prev_vt, "Tela · Sube vistas")]
            return []
        pack = ai_prompt_service_v9.build_v8_reference_pack(
            mode=mode,
            furniture_name=m_names[0] if m_names else "mueble.png",
            furniture_filenames=m_names,
            furniture_bytes_list=m_bytes,
            fabric_label=fabric_name,
            fabric_filename=fabric_name,
            fabric_bytes=fabric_bytes,
            batch_views=batch_views_files,
            batch_ref_filename=(fabric_name if mode == "vistas_tela" else (m_names[0] if m_names else "")),
            batch_ref_bytes=(fabric_bytes if mode == "vistas_tela" else (m_bytes[0] if m_bytes else None)),
            tipo_mueble=eff_tipo,
            medidas_texto=medidas_texto,
            custom_notes=custom_notes,
        )
        return [(p["filename"], p["bytes"], p["label"]) for p in pack if p.get("bytes")]

    if not has_any_furn and not fabric_bytes and not wood_bytes:
        return []

    # Si el usuario aún no elige mueble pero ya seleccionó tela/madera, mostrar vista previa UI (nunca entra al pack)
    if not has_any_furn:
        preview_only: List[Tuple[str, bytes, str]] = []
        slot = 1
        if fabric_bytes and (mode != "material" or material_mode in ("fabric_only", "dual")) and not is_blueprint:
            prev_sw = ai_prompt_service_v9.build_calibrated_swatch_preview_bytes(
                fabric_bytes,
                custom_notes=custom_notes,
            )
            if prev_sw:
                preview_only.append(
                    (resolve_copied_photo_filename(fabric_name, "tela.png"), prev_sw, "Tela · Elige mueble")
                )
                slot += 1
        if wood_bytes and (mode != "material" or material_mode in ("wood_only", "dual")) and not is_blueprint:
            preview_only.append((resolve_copied_photo_filename(wood_name, "madera.png"), wood_bytes, f"Image {slot} · Madera"))
        return preview_only

    pack_std = ai_prompt_service_v9.build_v8_reference_pack(
        mode=mode,
        vista_id=vista_id,
        material_mode=material_mode,
        furniture_name=m_names[0] if m_names else "mueble.png",
        furniture_filenames=m_names,
        furniture_bytes_list=m_bytes,
        furniture_source=m_source,
        fabric_label=fabric_name,
        fabric_filename=fabric_name,
        fabric_bytes=fabric_bytes,
        wood_label=wood_name,
        wood_filename=wood_name,
        wood_bytes=wood_bytes,
        tipo_mueble=eff_tipo,
        medidas_texto=medidas_texto,
        custom_notes=custom_notes,
    )
    return [(p["filename"], p["bytes"], p["label"]) for p in pack_std if p.get("bytes")]


def render_v9_photos_strip_76(
    thumbs: List[Tuple[str, bytes, str]],
    key_prefix: str = "v9",
) -> None:
    """
    Renderiza vistas previas claras de exactamente 76x76 px con zoom suave al pasar el cursor
    (GEMINI.md Regla 1) y botón 🖼️ Copiar foto debajo de cada miniatura sin tocar ui_helpers.py.
    """
    if not thumbs:
        return

    img_px = 76
    card_w = 104
    card_blocks: List[str] = []
    js_entries: List[str] = []

    for idx, (lbl, raw_b, badge) in enumerate(thumbs):
        if not raw_b:
            continue
        exact_bytes, exact_mime = prepare_exact_copy_image_bytes(raw_b)
        if not exact_bytes:
            continue
        t_bytes = make_thumbnail_bytes(exact_bytes, max_dim=160)
        if not t_bytes:
            continue
        b64_thumb = base64.b64encode(t_bytes).decode("ascii")
        b_hash = hashlib.sha1(raw_b[:4096] + raw_b[-4096:]).hexdigest()[:8]
        uid = hashlib.md5(f"{key_prefix}_{idx}_{lbl}_{len(raw_b)}_{b_hash}".encode("utf-8")).hexdigest()[:8]
        btn_id = f"v9cpimg_{uid}"
        msg_id = f"v9cpmsg_{uid}"

        safe_dl = resolve_copied_photo_filename(lbl, fallback=f"foto_{idx + 1}.png")
        safe_lbl = safe_dl.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        safe_title = safe_lbl.replace('"', "&quot;")
        safe_badge = (badge or "Cargada")[:34].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        js_dl = safe_dl.replace("\\", "\\\\").replace('"', '\\"')

        media_url = register_streamlit_media_url(
            exact_bytes,
            exact_mime,
            coordinates=f"{key_prefix}_v9copy_{idx}_{uid}",
            file_name=safe_dl,
        )
        if media_url:
            copy_src = media_url.replace("\\", "\\\\").replace('"', '\\"')
        else:
            b64_exact = base64.b64encode(exact_bytes).decode("ascii")
            copy_src = f"data:{exact_mime};base64,{b64_exact}"

        card_blocks.append(
            f'<div class="v9-thumb-card" title="{safe_badge}: {safe_title}">'
            f'<div class="v9-thumb-img-wrap">'
            f'<img class="v9-thumb-img" src="data:image/jpeg;base64,{b64_thumb}" alt="{safe_title}" />'
            f'</div>'
            f'<span class="v9-thumb-badge">✅ {safe_badge}</span>'
            f'<span class="v9-thumb-name" title="{safe_title}">{safe_lbl}</span>'
            f'<button type="button" id="{btn_id}" class="v9-cp-btn" title="Copiar imagen exacta ({safe_title})">🖼️ Copiar foto</button>'
            f'<span id="{msg_id}" class="v9-cp-msg"></span>'
            f'</div>'
        )
        js_entries.append(
            f'bindCopy("{btn_id}", "{msg_id}", "{copy_src}", "{js_dl}");'
        )

    if not card_blocks:
        return

    rows_est = max(1, (len(card_blocks) + 2) // 3)
    row_h = img_px + 86
    comp_height = min(420, row_h * rows_est + 28)
    needs_scroll = (row_h * rows_est + 28) > 420

    html_doc = f"""
    <!DOCTYPE html>
    <html>
    <head>
    <meta charset="utf-8" />
    <style>
        * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
        body {{ background: transparent; padding: 10px 4px 6px 4px; overflow-x: hidden; }}
        .v9-strip {{
            display: flex;
            flex-wrap: wrap;
            gap: 7px;
            align-items: stretch;
        }}
        .v9-thumb-card {{
            position: relative;
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: 3px;
            width: {card_w}px;
            max-width: calc(50% - 4px);
            background: #0F172A;
            border: 1px solid #0284C7;
            border-radius: 8px;
            padding: 5px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.36);
            transition: z-index 0.1s ease, border-color 0.15s ease;
        }}
        .v9-thumb-card:hover {{
            z-index: 60;
            border-color: #38BDF8;
        }}
        .v9-thumb-img-wrap {{
            width: 76px;
            height: 76px;
            border-radius: 6px;
            overflow: visible;
            background: #020617;
            border: 1px solid #1E293B;
            display: flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
        }}
        .v9-thumb-img {{
            width: 76px;
            height: 76px;
            border-radius: 6px;
            object-fit: cover;
            display: block;
            transition: transform 0.18s cubic-bezier(0.2, 0.8, 0.2, 1), box-shadow 0.18s ease;
            transform-origin: center center;
        }}
        .v9-thumb-img:hover {{
            transform: scale(1.72);
            z-index: 80;
            box-shadow: 0 8px 24px rgba(0, 0, 0, 0.78);
            border: 1px solid #38BDF8;
        }}
        .v9-thumb-badge {{
            width: 100%;
            font-size: 9px;
            color: #4ADE80;
            font-weight: 700;
            text-align: center;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}
        .v9-thumb-name {{
            width: 100%;
            font-size: 9.5px;
            color: #F8FAFC;
            font-weight: 600;
            text-align: center;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }}
        .v9-cp-btn {{
            width: 100%;
            background: linear-gradient(135deg, #0284C7, #0EA5E9);
            color: #FFFFFF;
            border: none;
            border-radius: 5px;
            padding: 4px 5px;
            font-size: 10px;
            font-weight: 700;
            cursor: pointer;
            white-space: nowrap;
            margin-top: 1px;
            box-shadow: 0 1px 4px rgba(2,132,199,0.35);
        }}
        .v9-cp-btn:hover {{ filter: brightness(1.1); }}
        .v9-cp-btn:active {{ transform: scale(0.97); }}
        .v9-cp-btn:disabled {{ opacity: 0.65; cursor: wait; }}
        .v9-cp-msg {{
            width: 100%;
            font-size: 8.8px;
            font-weight: 700;
            color: #4ADE80;
            min-height: 12px;
            line-height: 12px;
            text-align: center;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}
    </style>
    </head>
    <body>
        <div class="v9-strip">{"".join(card_blocks)}</div>
        <script>
        (function() {{
            function getSharedBlobCache() {{
                try {{
                    var host = (window.parent && window.parent !== window) ? window.parent : window;
                    if (!host.__buenaCopyBlobCache) host.__buenaCopyBlobCache = new Map();
                    return host.__buenaCopyBlobCache;
                }} catch (e) {{
                    return null;
                }}
            }}

            function cacheGetBlob(key) {{
                try {{
                    var c = getSharedBlobCache();
                    if (!c || !c.has(key)) return null;
                    var b = c.get(key);
                    c.delete(key);
                    c.set(key, b);
                    return b;
                }} catch (e) {{ return null; }}
            }}

            function cacheSetBlob(key, blob) {{
                try {{
                    var c = getSharedBlobCache();
                    if (!c || !blob) return;
                    if (c.has(key)) c.delete(key);
                    c.set(key, blob);
                    while (c.size > 12) {{
                        var firstKey = c.keys().next().value;
                        c.delete(firstKey);
                    }}
                }} catch (e) {{}}
            }}

            function resolveMediaUrl(src) {{
                if (!src || src.indexOf("data:") === 0 || /^https?:\\/\\//i.test(src)) return src;
                try {{
                    if (window.parent && window.parent.document && window.parent.document.baseURI) {{
                        return new URL(src, window.parent.document.baseURI).href;
                    }}
                }} catch (e1) {{}}
                try {{
                    if (window.parent && window.parent.location && window.parent.location.href) {{
                        return new URL(src, window.parent.location.href).href;
                    }}
                }} catch (e2) {{}}
                try {{
                    return new URL(src, window.location.href).href;
                }} catch (e3) {{
                    return src;
                }}
            }}

            function decodePngDataUriSync(dataUri) {{
                try {{
                    if (typeof dataUri !== "string" || dataUri.indexOf("data:image/png;base64,") !== 0) return null;
                    var b64 = dataUri.slice("data:image/png;base64,".length);
                    var bin = atob(b64);
                    var bytes = new Uint8Array(bin.length);
                    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
                    return new Blob([bytes], {{ type: "image/png" }});
                }} catch (e) {{
                    return null;
                }}
            }}

            function imageSrcToPngBlob(imgSrc) {{
                return new Promise(function(resolve, reject) {{
                    var img = new Image();
                    img.crossOrigin = "anonymous";
                    img.onload = function() {{
                        try {{
                            var c = document.createElement("canvas");
                            c.width = img.naturalWidth || img.width;
                            c.height = img.naturalHeight || img.height;
                            var ctx = c.getContext("2d");
                            ctx.drawImage(img, 0, 0);
                            c.toBlob(function(blob) {{
                                if (blob) resolve(blob);
                                else reject(new Error("toBlob failed"));
                            }}, "image/png");
                        }} catch (e) {{ reject(e); }}
                    }};
                    img.onerror = function() {{ reject(new Error("img load failed")); }};
                    img.src = imgSrc;
                }});
            }}

            function sourceToPngBlob(imgSource) {{
                var cached = cacheGetBlob(imgSource);
                if (cached) return Promise.resolve(cached);
                var directPng = decodePngDataUriSync(imgSource);
                if (directPng) {{
                    cacheSetBlob(imgSource, directPng);
                    return Promise.resolve(directPng);
                }}
                if (typeof imgSource === "string" && imgSource.indexOf("data:") === 0) {{
                    return imageSrcToPngBlob(imgSource).then(function(b) {{
                        cacheSetBlob(imgSource, b);
                        return b;
                    }});
                }}
                var absUrl = resolveMediaUrl(imgSource);
                return fetch(absUrl, {{ credentials: "same-origin" }}).then(function(resp) {{
                    if (!resp.ok) throw new Error("http_" + resp.status);
                    return resp.blob();
                }}).then(function(rawBlob) {{
                    if (rawBlob && rawBlob.type === "image/png") {{
                        cacheSetBlob(imgSource, rawBlob);
                        return rawBlob;
                    }}
                    var objUrl = URL.createObjectURL(rawBlob);
                    return imageSrcToPngBlob(objUrl).then(function(pngBlob) {{
                        try {{ URL.revokeObjectURL(objUrl); }} catch (er) {{}}
                        cacheSetBlob(imgSource, pngBlob);
                        return pngBlob;
                    }}, function(err) {{
                        try {{ URL.revokeObjectURL(objUrl); }} catch (er2) {{}}
                        throw err;
                    }});
                }});
            }}

            function blobToDataUri(blob) {{
                return new Promise(function(resolve, reject) {{
                    var reader = new FileReader();
                    reader.onloadend = function() {{
                        if (typeof reader.result === "string") resolve(reader.result);
                        else reject(new Error("filereader_failed"));
                    }};
                    reader.onerror = function() {{ reject(new Error("filereader_error")); }};
                    reader.readAsDataURL(blob);
                }});
            }}

            function writePngToWindowClipboard(targetWin, syncBlob, blobPromise) {{
                return new Promise(function(resolve, reject) {{
                    try {{
                        if (!targetWin || !targetWin.navigator || !targetWin.navigator.clipboard || typeof targetWin.navigator.clipboard.write !== "function" || typeof targetWin.ClipboardItem !== "function") {{
                            reject(new Error("clipboard_image_unavailable"));
                            return;
                        }}
                        if (targetWin !== window && typeof targetWin.focus === "function") {{
                            try {{ targetWin.focus(); }} catch (eFoc) {{}}
                        }}
                        if (syncBlob) {{
                            var syncItem = new targetWin.ClipboardItem({{ "image/png": syncBlob }});
                            targetWin.navigator.clipboard.write([syncItem]).then(function() {{ resolve(true); }}, reject);
                            return;
                        }}
                        try {{
                            var promiseItem = new targetWin.ClipboardItem({{ "image/png": blobPromise }});
                            targetWin.navigator.clipboard.write([promiseItem]).then(function() {{ resolve(true); }}, function() {{
                                blobPromise.then(function(resolvedBlob) {{
                                    var fbItem = new targetWin.ClipboardItem({{ "image/png": resolvedBlob }});
                                    return targetWin.navigator.clipboard.write([fbItem]);
                                }}).then(function() {{ resolve(true); }}, reject);
                            }});
                        }} catch (eItem) {{
                            blobPromise.then(function(resolvedBlob) {{
                                var fbItem2 = new targetWin.ClipboardItem({{ "image/png": resolvedBlob }});
                                return targetWin.navigator.clipboard.write([fbItem2]);
                            }}).then(function() {{ resolve(true); }}, reject);
                        }}
                    }} catch (err) {{
                        reject(err);
                    }}
                }});
            }}

            function triggerFallbackDownload(imgSource, blob, fileName) {{
                var a = document.createElement("a");
                var revokeUrl = null;
                if (blob) {{
                    revokeUrl = URL.createObjectURL(blob);
                    a.href = revokeUrl;
                }} else {{
                    a.href = resolveMediaUrl(imgSource);
                }}
                a.download = fileName || "foto.png";
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                if (revokeUrl) {{
                    setTimeout(function() {{ try {{ URL.revokeObjectURL(revokeUrl); }} catch (e) {{}} }}, 4000);
                }}
            }}

            function getDesktopBridge() {{
                var candidates = [window];
                try {{ if (window.parent && window.parent !== window) candidates.push(window.parent); }} catch (e1) {{}}
                try {{ if (window.top && window.top !== window && window.top !== window.parent) candidates.push(window.top); }} catch (e2) {{}}
                for (var i = 0; i < candidates.length; i++) {{
                    try {{
                        var w = candidates[i];
                        if (w && w.estudioIADesktop && typeof w.estudioIADesktop.copyImageDataUrl === "function") {{
                            return w.estudioIADesktop;
                        }}
                    }} catch (e3) {{}}
                }}
                return null;
            }}

            function bindCopy(btnId, msgId, imgSource, fileName) {{
                var btn = document.getElementById(btnId);
                var msg = document.getElementById(msgId);
                if (!btn) return;
                var readyPngBlob = cacheGetBlob(imgSource);

                btn.addEventListener("click", async function() {{
                    btn.disabled = true;
                    if (msg) msg.textContent = "Copiando...";
                    if (!readyPngBlob) readyPngBlob = cacheGetBlob(imgSource) || decodePngDataUriSync(imgSource);
                    var activePromise = readyPngBlob
                        ? Promise.resolve(readyPngBlob)
                        : sourceToPngBlob(imgSource).then(function(b) {{ readyPngBlob = b; return b; }});
                    var copiedImage = false;
                    try {{
                        try {{
                            var desktopBridge = getDesktopBridge();
                            if (desktopBridge) {{
                                var pngBlob0 = readyPngBlob || await activePromise;
                                var pngDataUrl = (typeof imgSource === "string" && imgSource.indexOf("data:image/png;base64,") === 0)
                                    ? imgSource
                                    : await blobToDataUri(pngBlob0);
                                var ipcRes = await desktopBridge.copyImageDataUrl(pngDataUrl);
                                if (ipcRes && ipcRes.ok) copiedImage = true;
                            }}
                        }} catch (eDesktop) {{}}
                        if (!copiedImage) {{
                            try {{
                                await writePngToWindowClipboard(window, readyPngBlob, activePromise);
                                copiedImage = true;
                            }} catch (eSelf) {{}}
                        }}
                        if (!copiedImage && window.parent && window.parent !== window) {{
                            try {{
                                await writePngToWindowClipboard(window.parent, readyPngBlob, activePromise);
                                copiedImage = true;
                            }} catch (eParent) {{}}
                        }}
                        if (copiedImage) {{
                            if (msg) msg.textContent = "✅ " + (fileName || "Copiada");
                        }} else {{
                            var dlBlob = readyPngBlob || await activePromise.catch(function() {{ return null; }});
                            triggerFallbackDownload(imgSource, dlBlob, fileName);
                            if (msg) msg.textContent = "💾 " + (fileName || "Descargada");
                        }}
                    }} catch (err) {{
                        triggerFallbackDownload(imgSource, readyPngBlob || null, fileName);
                        if (msg) msg.textContent = "💾 " + (fileName || "Descargada");
                    }} finally {{
                        btn.disabled = false;
                        setTimeout(function() {{ if (msg) msg.textContent = ""; }}, 2800);
                    }}
                }});
            }}

            {" ".join(js_entries)}
        }})();
        </script>
    </body>
    </html>
    """
    components.html(html_doc, height=comp_height, scrolling=needs_scroll)


def _get_search_preview_src_v9(
    item: Dict[str, str],
    max_dim: int = 180,
    allow_network: bool = True,
) -> str:
    if not item:
        return ""
    loc_path = item.get("local_path", "")
    if loc_path and os.path.exists(loc_path):
        try:
            raw_b = Path(loc_path).read_bytes()
            t_bytes = make_thumbnail_bytes(raw_b, max_dim=max_dim)
            if t_bytes:
                return f"data:image/jpeg;base64,{base64.b64encode(t_bytes).decode('ascii')}"
        except Exception:
            pass

    f_id = item.get("id", "")
    t_link = (item.get("thumbnailLink") or "").strip()
    if f_id:
        mem_bytes = (
            sheets_service._drive_file_bytes_cache.get(f"thumb:{f_id}")
            or sheets_service._drive_file_bytes_cache.get(f_id)
        )
        if mem_bytes:
            t_bytes = make_thumbnail_bytes(mem_bytes, max_dim=max_dim)
            if t_bytes:
                return f"data:image/jpeg;base64,{base64.b64encode(t_bytes).decode('ascii')}"
        if allow_network:
            net_bytes = sheets_service.get_drive_thumbnail_bytes(f_id, t_link, allow_full_fallback=True)
            if net_bytes:
                t_bytes = make_thumbnail_bytes(net_bytes, max_dim=max_dim)
                if t_bytes:
                    return f"data:image/jpeg;base64,{base64.b64encode(t_bytes).decode('ascii')}"
    return ""


@st.cache_data(ttl=600, max_entries=32, show_spinner=False)
def _search_drive_live_cached_v9(query_str: str) -> List[Dict[str, str]]:
    hits: List[Dict[str, str]] = []
    seen = set()
    try:
        connected = sheets_service.ensure_connected()
    except Exception:
        connected = False
    if not connected:
        return hits

    for fk in ("RENDER", "SUBIR", "SM_MUEBLERIA", "COTIZACION"):
        try:
            fid = _resolve_furniture_drive_id(fk)
            if not fid:
                continue
            src_lbl = _FURNITURE_FOLDER_SPECS[fk]["source"]
            for lh in sheets_service.search_drive_images_live(
                query_text=query_str,
                limit=8,
                folder_id=fid,
            ):
                if lh.get("id") and lh["id"] not in seen:
                    seen.add(lh["id"])
                    row = dict(lh)
                    row["source"] = src_lbl
                    hits.append(row)
        except Exception:
            continue
    return hits


def _pick_catalog_photo_v9(ck: int, kind: str, item: Dict[str, str]) -> None:
    st.session_state[f"v9_picked_{kind}_{ck}"] = dict(item)
    st.session_state[f"v9_apply_pick_{kind}_{ck}"] = True
    cur_sig = st.session_state.get(f"v9_cur_up_sig_{kind}_{ck}")
    if cur_sig:
        st.session_state[f"v9_ign_up_{kind}_{ck}"] = cur_sig


def _on_main_sb_change_v9(ck: int, kind: str, sb_key: str, first_opt: str) -> None:
    """Al elegir un elemento del menú principal, deja de priorizar una foto subida anteriormente."""
    if st.session_state.get(sb_key) != first_opt:
        cur_sig = st.session_state.get(f"v9_cur_up_sig_{kind}_{ck}")
        if cur_sig:
            st.session_state[f"v9_ign_up_{kind}_{ck}"] = cur_sig


def _resolve_mueble_selector_v9(
    ck: int,
    folder_key: str = "ALL",
    all_muebles_cat: Optional[List[Dict[str, str]]] = None,
) -> Tuple[List[bytes], List[str], str]:
    if all_muebles_cat is not None:
        if folder_key == "ALL":
            catalog_items = list(all_muebles_cat)
        else:
            target_src = _FURNITURE_FOLDER_SPECS.get(folder_key, {}).get("source", "")
            catalog_items = [x for x in all_muebles_cat if x.get("source") == target_src]
    else:
        tick = int(st.session_state.get("v9_render_tick", 0))
        catalog_items, _, _ = cargar_todo_catalogo_v9(tick)
        if folder_key != "ALL":
            target_src = _FURNITURE_FOLDER_SPECS.get(folder_key, {}).get("source", "")
            catalog_items = [x for x in catalog_items if x.get("source") == target_src]

    picked_item = st.session_state.get(f"v9_picked_mueble_{ck}")
    picked_name_str = str(picked_item.get("name") or "").strip() if isinstance(picked_item, dict) else ""
    if picked_name_str:
        p_name_up = picked_name_str.upper()
        p_src = str(picked_item.get("source") or "")
        exists = any(
            str(x.get("name") or "").strip().upper() == p_name_up and str(x.get("source") or "") == p_src
            for x in catalog_items
        )
        if not exists:
            catalog_items = [picked_item] + catalog_items

    show_source = folder_key == "ALL"
    folder_short = _FURNITURE_FOLDER_SPECS.get(folder_key, {}).get("source", "Mueble")
    first_opt = f"🛋️ {folder_short if not show_source else 'Mueble'} ({len(catalog_items)})"

    display_map: Dict[str, Dict[str, str]] = {}
    options: List[str] = [first_opt]
    picked_target_lbl: Optional[str] = None
    for item in catalog_items:
        it_name = str(item.get("name") or "").strip() or str(item.get("filename") or "").strip() or "Mueble"
        src = str(item.get("source") or "")
        base_lbl = f"{it_name} · [{src}]" if (show_source and src) else it_name
        lbl = base_lbl
        suffix = 2
        while lbl in display_map:
            lbl = f"{base_lbl} ({suffix})"
            suffix += 1
        display_map[lbl] = item
        options.append(lbl)
        if (
            picked_name_str
            and picked_target_lbl is None
            and str(item.get("name") or "").strip().upper() == picked_name_str.upper()
            and (not picked_item.get("source") or str(item.get("source") or "") == str(picked_item.get("source") or ""))
        ):
            picked_target_lbl = lbl

    sb_key = f"v9_sb_mueble_{ck}"
    if st.session_state.get(f"v9_apply_pick_mueble_{ck}"):
        st.session_state[f"v9_apply_pick_mueble_{ck}"] = False
        if picked_target_lbl:
            st.session_state[sb_key] = picked_target_lbl
    if st.session_state.get(sb_key) not in options:
        st.session_state[sb_key] = first_opt

    c_sel, c_up = st.columns([2.15, 0.95], gap="small", vertical_alignment="center")
    with c_sel:
        sel_name = st.selectbox(
            "Mueble",
            options,
            key=sb_key,
            on_change=_on_main_sb_change_v9,
            args=(ck, "mueble", sb_key, first_opt),
            label_visibility="collapsed",
        )
    with c_up:
        up_mueble = st.file_uploader(
            "Subir mueble",
            type=IMG_TYPES,
            accept_multiple_files=True,
            key=f"v9_mueble_{ck}",
            label_visibility="collapsed",
        )

    if up_mueble:
        ub, un = _read_files(up_mueble)
        up_sig = "|".join(f"{n}:{len(b)}" for n, b in zip(un, ub))
        st.session_state[f"v9_cur_up_sig_mueble_{ck}"] = up_sig
        if up_sig != st.session_state.get(f"v9_ign_up_mueble_{ck}"):
            return ub, un, "Upload"
    else:
        st.session_state[f"v9_cur_up_sig_mueble_{ck}"] = ""

    if sel_name and sel_name in display_map:
        match = display_map[sel_name]
        raw_b = _load_catalog_item_bytes(match)
        if raw_b:
            fname = match.get("filename") or f"{match.get('name') or sel_name}.jpg"
            src = match.get("source") or ("Local" if match.get("local_path") else "Drive")
            return [raw_b], [fname], src
        st.warning(f"⚠️ No se pudo descargar «{match.get('name') or sel_name}» desde Drive.")
    return [], [], ""


def _resolve_material_selector_v9(
    kind: str,
    ck: int,
    catalog_items: List[Dict[str, str]],
) -> Tuple[Optional[bytes], str, str]:
    is_wood = kind == "wood"
    lbl = "🪵 Madera" if is_wood else "🧵 Tela"
    items_list = list(catalog_items)
    picked_item = st.session_state.get(f"v9_picked_{kind}_{ck}")
    picked_name_str = str(picked_item.get("name") or "").strip() if isinstance(picked_item, dict) else ""
    picked_id_str = str(picked_item.get("id") or "").strip() if isinstance(picked_item, dict) else ""
    if picked_name_str:
        p_up = picked_name_str.upper()
        exists = any(
            (picked_id_str and str(x.get("id") or "").strip() == picked_id_str)
            or (not picked_id_str and str(x.get("name") or "").strip().upper() == p_up)
            for x in items_list
        )
        if not exists:
            items_list = [picked_item] + items_list

    first_opt = f"{lbl} ({len(items_list)})"
    display_map: Dict[str, Dict[str, str]] = {}
    options: List[str] = [first_opt]
    picked_target_lbl: Optional[str] = None
    for item in items_list:
        base_lbl = str(item.get("name") or "").strip() or str(item.get("filename") or "").strip() or lbl
        sub = str(item.get("subcarpeta") or "").strip()
        opt_lbl = base_lbl
        if opt_lbl in display_map and sub:
            opt_lbl = f"{base_lbl} · {sub}"
        suffix = 2
        while opt_lbl in display_map:
            opt_lbl = f"{base_lbl} ({suffix})"
            suffix += 1
        display_map[opt_lbl] = item
        options.append(opt_lbl)
        if picked_name_str and picked_target_lbl is None:
            if (picked_id_str and str(item.get("id") or "").strip() == picked_id_str) or (
                str(item.get("name") or "").strip().upper() == picked_name_str.upper()
            ):
                picked_target_lbl = opt_lbl

    sb_key = f"v9_sb_{kind}_{ck}"
    if st.session_state.get(f"v9_apply_pick_{kind}_{ck}"):
        st.session_state[f"v9_apply_pick_{kind}_{ck}"] = False
        if picked_target_lbl:
            st.session_state[sb_key] = picked_target_lbl
    if st.session_state.get(sb_key) not in options:
        st.session_state[sb_key] = first_opt

    c_sel, c_up = st.columns([2.15, 0.95], gap="small", vertical_alignment="center")
    with c_sel:
        sel_name = st.selectbox(
            lbl,
            options,
            key=sb_key,
            on_change=_on_main_sb_change_v9,
            args=(ck, kind, sb_key, first_opt),
            label_visibility="collapsed",
        )
    with c_up:
        up_file = st.file_uploader(
            lbl,
            type=IMG_TYPES,
            key=f"v9_up_{kind}_{ck}",
            label_visibility="collapsed",
        )

    if up_file:
        ub = up_file.getvalue()
        uname = getattr(up_file, "name", lbl)
        up_sig = f"{uname}:{len(ub)}"
        st.session_state[f"v9_cur_up_sig_{kind}_{ck}"] = up_sig
        if up_sig != st.session_state.get(f"v9_ign_up_{kind}_{ck}"):
            return ub, uname, "Upload"
    else:
        st.session_state[f"v9_cur_up_sig_{kind}_{ck}"] = ""

    if sel_name and sel_name in display_map:
        match = display_map[sel_name]
        loaded = _load_catalog_item_bytes(match)
        if loaded:
            src = "Local" if match.get("local_path") else "Drive"
            return loaded, match.get("filename") or match.get("name") or sel_name, src
        st.warning(f"⚠️ No se pudo descargar «{match.get('name') or sel_name}» desde Drive.")
    return None, "", ""


_V9_POP_CAT_OPTIONS: Tuple[str, ...] = (
    "📁 Todas",
    "🛋️ RENDER",
    "📤 SUBIR",
    "💰 Cotización",
    "🏪 SM S Mueblería",
    "🚀 Alta de Fotos",
    "🧵 Telas",
    "🪵 Maderas",
    "🔄 Actualizar Drive",
)
_V9_POP_FURNITURE_CATS = frozenset({
    "📁 Todas",
    "🛋️ RENDER",
    "📤 SUBIR",
    "💰 Cotización",
    "🏪 SM S Mueblería",
})
_V9_POP_CAT_TO_SOURCE: Dict[str, str] = {
    "🛋️ RENDER": "RENDER",
    "📤 SUBIR": "SUBIR",
    "💰 Cotización": "Cotización",
    "🏪 SM S Mueblería": "SM S Mueblería",
}
_V9_POP_PICK_PLACEHOLDER = "➕ Seleccionar resultado para cargar..."


def _on_pop_cat_change_v9(ck: int) -> None:
    """Callback on_change para categoría del buscador flotante: actualiza Drive antes de instanciar widgets."""
    cat_key = f"v9_pop_cat_{ck}"
    if st.session_state.get(cat_key) == "🔄 Actualizar Drive":
        st.session_state[cat_key] = "📁 Todas"
        sheets_service._invalidate_drive_catalog_caches()
        sheets_service._resolved_folder_ids.clear()
        invalidate_v9_catalog_caches()
        st.session_state["v9_render_tick"] = int(st.session_state.get("v9_render_tick", 0)) + 1


def _on_pop_pick_change_v9(
    ck: int,
    pick_key: str,
    placeholder: str = _V9_POP_PICK_PLACEHOLDER,
) -> None:
    """Callback on_change para selección del buscador flotante: carga la foto y reinicia el selector antes del rerun."""
    chosen = st.session_state.get(pick_key)
    pick_map = st.session_state.get(f"v9_pop_pick_map_{ck}") or {}
    if chosen and chosen != placeholder and chosen in pick_map:
        chosen_it = pick_map[chosen]
        _pick_catalog_photo_v9(ck, chosen_it.get("kind", "mueble"), chosen_it)
        st.session_state[pick_key] = placeholder


def _render_floating_photo_menu_v9(
    ck: int,
    loaded_entries: List[Dict[str, Any]],
    all_muebles: List[Dict[str, str]],
    all_telas: List[Dict[str, str]],
    all_maderas: List[Dict[str, str]],
    tick: int,
) -> None:
    """Buscador flotante rápido (popover) con recarga de catálogo por selector sin botones extra en el formulario."""
    _ = tick
    n_loaded = len(loaded_entries)
    total_cat = len(all_muebles) + len(all_telas) + len(all_maderas)
    pop_label = f"🔍 Fotos · ✅ {n_loaded}" if n_loaded > 0 else f"🔍 Buscar ({total_cat})"

    with st.popover(pop_label, use_container_width=True):
        active_names_upper = set()
        for entry in loaded_entries:
            e_name = str(entry.get("name") or "Foto").strip()
            active_names_upper.add(os.path.splitext(e_name)[0].strip().upper())
            active_names_upper.add(e_name.upper())

        c_q, c_cat = st.columns([1.65, 1.35], gap="small", vertical_alignment="center")
        with c_q:
            q_text = st.text_input(
                "Buscar foto",
                placeholder="🔎 Nombre de mueble, tela o madera...",
                key=f"v9_pop_q_{ck}",
                label_visibility="collapsed",
            )
        with c_cat:
            cat_key = f"v9_pop_cat_{ck}"
            cat_opts = list(_V9_POP_CAT_OPTIONS)
            if st.session_state.get(cat_key) == "🔄 Actualizar Drive":
                _on_pop_cat_change_v9(ck)
                st.rerun()
            elif st.session_state.get(cat_key) not in cat_opts:
                st.session_state[cat_key] = "📁 Todas"
            cat_filter = st.selectbox(
                "Categoría",
                cat_opts,
                key=cat_key,
                on_change=_on_pop_cat_change_v9,
                args=(ck,),
                label_visibility="collapsed",
            )

        q_clean = q_text.strip()
        pool: List[Dict[str, str]] = []
        idle_cap = 20 if not q_clean else 0

        if cat_filter in _V9_POP_FURNITURE_CATS:
            for m in all_muebles:
                src = m.get("source") or "RENDER"
                if cat_filter == "🛋️ RENDER" and src != "RENDER":
                    continue
                if cat_filter == "📤 SUBIR" and src != "SUBIR":
                    continue
                if cat_filter == "💰 Cotización" and src != "Cotización":
                    continue
                if cat_filter == "🏪 SM S Mueblería" and src != "SM S Mueblería":
                    continue
                is_act = bool(active_names_upper and (str(m.get("name") or "").strip().upper() in active_names_upper))
                if idle_cap and len(pool) >= idle_cap and not is_act:
                    continue
                row_m = dict(m)
                row_m["kind"] = "mueble"
                row_m["source"] = src
                row_m["badge"] = f"🛋️ {src}"
                pool.append(row_m)

        if cat_filter in ("📁 Todas", "🧵 Telas"):
            for t in all_telas:
                is_act = bool(active_names_upper and (str(t.get("name") or "").strip().upper() in active_names_upper))
                if idle_cap and len(pool) >= idle_cap and not is_act:
                    continue
                row_t = dict(t)
                row_t["kind"] = "fabric"
                row_t["source"] = "Telas"
                row_t["badge"] = "🧵 Tela"
                pool.append(row_t)

        if cat_filter in ("📁 Todas", "🪵 Maderas"):
            for w in all_maderas:
                is_act = bool(active_names_upper and (str(w.get("name") or "").strip().upper() in active_names_upper))
                if idle_cap and len(pool) >= idle_cap and not is_act:
                    continue
                row_w = dict(w)
                row_w["kind"] = "wood"
                row_w["source"] = "Maderas"
                row_w["badge"] = "🪵 Madera"
                pool.append(row_w)

        if cat_filter == "🚀 Alta de Fotos":
            for af in fetch_alta_fotos_images():
                pool.append(dict(af))

        matches = filter_catalog_photos_by_name_v9(pool, q_clean, active_names_upper)
        if q_clean and len(q_clean) >= 3 and not matches and cat_filter in _V9_POP_FURNITURE_CATS:
            expected_src = _V9_POP_CAT_TO_SOURCE.get(cat_filter)
            for lh in _search_drive_live_cached_v9(q_clean):
                src_lh = lh.get("source") or "Drive"
                if expected_src and src_lh != expected_src:
                    continue
                raw_lh_nm = str(lh.get("name") or "").strip()
                clean_nm = os.path.splitext(raw_lh_nm)[0].strip() or raw_lh_nm or "Foto"
                matches.append({
                    "id": lh["id"],
                    "name": clean_nm,
                    "filename": raw_lh_nm or f"{clean_nm}.jpg",
                    "source": src_lh,
                    "kind": "mueble",
                    "badge": f"☁️ {src_lh}",
                    "thumbnailLink": lh.get("thumbnailLink", ""),
                })

        if matches:
            top_to_warm = [
                m for m in matches[:6]
                if m.get("id")
                and f"thumb:{m['id']}" not in sheets_service._drive_file_bytes_cache
                and m["id"] not in sheets_service._drive_file_bytes_cache
            ]
            if top_to_warm:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(top_to_warm))) as ex:
                    for _ in ex.map(
                        lambda m: sheets_service.get_drive_thumbnail_bytes(
                            m["id"], m.get("thumbnailLink", ""), allow_full_fallback=True
                        ),
                        top_to_warm,
                    ):
                        pass

        pick_opts = [_V9_POP_PICK_PLACEHOLDER]
        pick_map: Dict[str, Dict[str, str]] = {}
        for it in matches[:25]:
            lbl_p = f"{it.get('badge', '📁')} · {str(it.get('name') or 'Foto').strip() or 'Foto'}"
            sfx = 2
            cur_lbl = lbl_p
            while cur_lbl in pick_map:
                cur_lbl = f"{lbl_p} ({sfx})"
                sfx += 1
            pick_map[cur_lbl] = it
            pick_opts.append(cur_lbl)

        pick_key = f"v9_pop_pick_{ck}"
        st.session_state[f"v9_pop_pick_map_{ck}"] = pick_map
        prev_pick = st.session_state.get(pick_key)
        if prev_pick and prev_pick != _V9_POP_PICK_PLACEHOLDER and prev_pick in pick_map:
            _on_pop_pick_change_v9(ck, pick_key, _V9_POP_PICK_PLACEHOLDER)
            st.rerun()
        if st.session_state.get(pick_key) not in pick_opts:
            st.session_state[pick_key] = pick_opts[0]
        st.selectbox(
            "Resultado",
            pick_opts,
            key=pick_key,
            on_change=_on_pop_pick_change_v9,
            args=(ck, pick_key, _V9_POP_PICK_PLACEHOLDER),
            label_visibility="collapsed",
        )

        if matches:
            top_it = matches[0]
            prev_src = _get_search_preview_src_v9(top_it, max_dim=160, allow_network=True)
            img_tag = build_resilient_photo_img_html(
                data_uri=prev_src,
                drive_id=str(top_it.get("id") or ""),
                alt=str(top_it.get("name") or "Foto"),
                size_px=76,
                extra_class="v9-search-thumb",
                border_color="#38BDF8",
                radius_px=6,
            )
            if img_tag:
                safe_nm = str(top_it.get("name") or "Foto").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                st.markdown(
                    f'<div style="display:flex;align-items:center;gap:8px;padding:4px;background:#0F172A;'
                    f'border:1px solid #1E293B;border-radius:8px;">'
                    f'{img_tag}'
                    f'<div style="font-size:11px;color:#F8FAFC;font-weight:600;overflow:hidden;text-overflow:ellipsis;">'
                    f'{safe_nm}</div></div>',
                    unsafe_allow_html=True,
                )


def _clear_v9_form_state(ck: int) -> None:
    """
    Regla 2 de GEMINI.md (callback-safe, sin st.rerun()):
      - Borra ÚNICAMENTE fotos cargadas, SKU de V9, medidas, notas y resultados generados.
      - JAMÁS reinicia ni modifica v9_keep_mode ni las sub-opciones activas
        (v9_keep_vista, v9_keep_matmode, v9_keep_room, v9_keep_folder).
    """
    clear_prefixes = (
        "v9_result",
        "v9_last_main_prompt",
        "v9_turntable",
        "v9_last_photo_stem",
        "v9_last_sku",
        "v9_gen_id_",
        "v9_notas_",
        "v9_sb_",
        "v9_up_",
        "v9_mueble_",
        "v9_refs_",
        "v9_batch_",
        "v9_clone_",
        "v9_ext2054_",
        "v9_ext2054_cache_",
        "v9_picked_",
        "v9_preview_item_",
        "v9_apply_pick_",
        "v9_ign_up_",
        "v9_cur_up_sig_",
        "v9_pop_",
    )
    exact_keys = {
        "sku_input_v9",
        "field_tipo_v9",
        "field_medidas_v9",
        "field_sku_col_aa_v9",
        "sku_loaded_data_v9",
        "sku_last_searched_v9",
        "v7_last_photo_stem",
    }
    for k in list(st.session_state.keys()):
        if k in exact_keys or k.startswith(clear_prefixes):
            st.session_state.pop(k, None)
    st.session_state["_v9_reset_sku_widgets"] = True
    st.session_state.clear_key_v9 = ck + 1


def _clear_v9_form(ck: int) -> None:
    """Compatibilidad directa: limpia el estado V9 y fuerza rerun."""
    _clear_v9_form_state(ck)
    st.rerun()


def _sanitize_zip_component_v9(text: str, fallback: str) -> str:
    raw = str(text or "").strip().replace("\\", "/")
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw).strip(" ._")
    return cleaned or fallback


def _prepare_v9_zip_ref_entry(pack_entry: Dict[str, Any]) -> Tuple[str, bytes]:
    """
    Prepara un insumo del paquete V9 para el ZIP preservando PNG sin pérdida en artefactos V9
    (lienzo de escala y calibración CIELAB) y garantizando que ningún archivo .png contenga bytes JPEG.
    """
    fname = str(pack_entry.get("filename") or "ref.png")
    raw = pack_entry.get("bytes") or b""
    role = str(pack_entry.get("role") or "")
    if not raw:
        return fname, b""
    if role in ("fabric_swatch", "fabric_scale_sheet", "v9_scale_canvas", "v9_calibrated_swatch"):
        return fname, raw

    prep_bytes, mime = prepare_exact_copy_image_bytes(raw)
    is_prep_jpeg = prep_bytes.startswith(b"\xff\xd8\xff") or mime == "image/jpeg"
    is_prep_png = prep_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    is_raw_png = raw.startswith(b"\x89PNG\r\n\x1a\n")
    stem, ext = os.path.splitext(fname)
    ext_low = ext.lower()

    if is_prep_jpeg and ext_low not in (".jpg", ".jpeg"):
        if ext_low == ".png" and is_raw_png and len(raw) <= 15_000_000:
            return fname, raw
        return f"{stem or 'ref'}.jpg", prep_bytes
    if is_prep_png and ext_low != ".png":
        return f"{stem or 'ref'}.png", prep_bytes
    return fname, prep_bytes


def _build_zip_v9(res: Dict[str, Any], include_images: bool = True) -> bytes:
    """Empaqueta prompts e insumos/ (2 fotos limpias en modo Tela: mueble + <mueble>_V8_LIENZO_ESCALA.png)."""
    buf = io.BytesIO()
    mueble_slug = _sanitize_zip_component_v9(res.get("mueble_name", "mueble"), "mueble")
    seen_prompts: set = set()
    seen_gen: set = set()

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, it in enumerate(res.get("items", []), start=1):
            guide = it.get("attachment_guide") or []
            guide_txt = "\n".join(f"  - {g}" for g in guide) if guide else "  - Image 1: Foto del mueble"
            out_fname_raw = it.get("output_filename") or (f"{mueble_slug}.png" if i == 1 else f"{mueble_slug}_{i}.png")
            out_base_raw, out_ext_raw = os.path.splitext(str(out_fname_raw))
            out_stem = _sanitize_zip_component_v9(out_base_raw, f"{mueble_slug}_{i}")
            out_ext = _sanitize_zip_component_v9(out_ext_raw.lstrip("."), "png")
            out_fname = f"{out_stem}.{out_ext}"
            body = (
                f"=== NOMBRE EXACTO DE SALIDA ===\n  {out_fname}\n\n"
                f"=== ORDEN EXACTO DE IMÁGENES V9 ===\n{guide_txt}\n\n"
                f"--- GOOGLE AI STUDIO / GEMINI ---\n{it.get('google_ai_studio', '')}\n\n"
                f"--- CHATGPT ---\n{it.get('chatgpt_dalle3', '')}\n\n"
                f"--- MIDJOURNEY ---\n{it.get('midjourney_v6', '')}\n"
            )
            prompt_name = f"{out_stem}.txt"
            sfx_p = 2
            while prompt_name in seen_prompts:
                prompt_name = f"{out_stem}_{sfx_p}.txt"
                sfx_p += 1
            seen_prompts.add(prompt_name)
            z.writestr(f"prompts/{prompt_name}", body)

            gen_photo = it.get("generated_photo")
            if isinstance(gen_photo, dict) and gen_photo.get("png"):
                gen_name = out_fname
                sfx_g = 2
                while gen_name in seen_gen:
                    gen_name = f"{out_stem}_{sfx_g}.{out_ext}"
                    sfx_g += 1
                seen_gen.add(gen_name)
                z.writestr(f"fotos_generadas_2054/{gen_name}", gen_photo["png"])

        if res.get("master_ais"):
            master_base = f"00_{mueble_slug}_maestro"
            master_name = f"{master_base}.txt"
            sfx_m = 2
            while master_name in seen_prompts:
                master_name = f"{master_base}_{sfx_m}.txt"
                sfx_m += 1
            seen_prompts.add(master_name)
            z.writestr(
                f"prompts/{master_name}",
                res["master_ais"] + "\n\n====================\n\n" + res.get("master_dal", ""),
            )

        if include_images:
            seen_in = set()
            for idx, (fname, raw) in enumerate(res.get("ref_images", []), start=1):
                if not raw:
                    continue
                raw_base = os.path.basename(str(fname or f"ref_{idx}.png").replace("\\", "/"))
                stem_i, ext_i = os.path.splitext(raw_base)
                safe_stem_i = _sanitize_zip_component_v9(stem_i, f"ref_{idx}")
                safe_ext_i = _sanitize_zip_component_v9(ext_i.lstrip("."), "png")
                safe_name = f"{safe_stem_i}.{safe_ext_i}"
                sfx_i = 2
                while safe_name in seen_in:
                    safe_name = f"{safe_stem_i}_{sfx_i}.{safe_ext_i}"
                    sfx_i += 1
                seen_in.add(safe_name)
                z.writestr(f"insumos/{safe_name}", raw)
    return buf.getvalue()


def _render_item_v9(
    item: Dict[str, Any],
    idx: int,
    ck: int,
    gen_id: int,
    copy_photos: Optional[List[Tuple[str, bytes]]] = None,
) -> None:
    guide = item.get("attachment_guide") or []
    if guide:
        st.caption("📎 " + " · ".join(guide))
    out_fname = str(item.get("output_filename") or "").strip()
    if out_fname:
        fn_col, cp_col = st.columns([2.2, 1.0], gap="small", vertical_alignment="center")
        with fn_col:
            st.caption(f"🏷️ **`{out_fname}`**")
        with cp_col:
            render_copy_button(
                os.path.splitext(out_fname)[0],
                label="📋 Copiar nombre",
                key=f"v9_cp_name_{idx}_{ck}_{gen_id}",
            )

    t_ais, t_dal, t_mj = st.tabs(["AI Studio", "ChatGPT", "Midjourney"])
    with t_ais:
        txt = item.get("google_ai_studio", "")
        render_copy_button(
            txt,
            label="📋 Copiar",
            key=f"v9_cp_ais_{idx}_{ck}_{gen_id}",
            extra_link_url="https://accounts.google.com/AccountChooser?continue=https://aistudio.google.com/",
            extra_link_label="⚡ AI Studio",
            photos=copy_photos,
        )
        st.text_area("Prompt", txt, height=165, key=f"v9_ais_{idx}_{ck}_{gen_id}", label_visibility="collapsed")
    with t_dal:
        txt = item.get("chatgpt_dalle3", "")
        render_copy_button(
            txt,
            label="📋 Copiar",
            key=f"v9_cp_dal_{idx}_{ck}_{gen_id}",
            extra_link_url="https://chatgpt.com/",
            extra_link_label="🤖 ChatGPT",
            photos=copy_photos,
        )
        st.text_area("Prompt", txt, height=165, key=f"v9_dal_{idx}_{ck}_{gen_id}", label_visibility="collapsed")
    with t_mj:
        txt = item.get("midjourney_v6", "")
        render_copy_button(txt, label="📋 Copiar", key=f"v9_cp_mj_{idx}_{ck}_{gen_id}", photos=copy_photos)
        st.text_area("Prompt", txt, height=115, key=f"v9_mj_{idx}_{ck}_{gen_id}", label_visibility="collapsed")


def _render_turntable_v9(tt: Dict[str, Any], ck: int) -> None:
    """Muestra el giro 360° (GIF animado) + descargas (tira para Zoetrope, GIF, ZIP)."""
    slug = _sanitize_zip_component_v9(tt.get("name", "mueble"), "mueble")
    st.markdown(f"**{tt.get('name', 'Mueble')}** · giro 360° · {len(tt.get('frames', []))} cuadros")
    st.image(tt["gif"], use_container_width=True)
    d1, d2, d3 = st.columns(3, gap="small")
    with d1:
        st.download_button(
            "🎞️ Tira Zoetrope", data=tt["strip_png"], file_name=f"{slug}_giro_tira.png",
            mime="image/png", use_container_width=True, key=f"v9_tt_strip_{ck}",
        )
    with d2:
        st.download_button(
            "🖼️ GIF", data=tt["gif"], file_name=f"{slug}_giro.gif",
            mime="image/gif", use_container_width=True, key=f"v9_tt_gif_{ck}",
        )
    with d3:
        st.download_button(
            "📦 ZIP", data=tt["zip"], file_name=f"{slug}_giro.zip",
            mime="application/zip", use_container_width=True, key=f"v9_tt_zip_{ck}",
        )


def render_prompt_studio_v9() -> None:
    if "clear_key_v9" not in st.session_state:
        st.session_state.clear_key_v9 = 0
    ck = int(st.session_state.clear_key_v9)
    pending_photo = st.session_state.pop("_pending_prompt_photo", None)
    if isinstance(pending_photo, dict) and (pending_photo.get("id") or pending_photo.get("bytes")):
        p_kind = pending_photo.get("kind") if pending_photo.get("kind") in ("mueble", "fabric", "wood") else "mueble"
        _pick_catalog_photo_v9(ck, p_kind, pending_photo)
    if st.session_state.pop("_v9_reset_sku_widgets", False):
        st.session_state["sku_input_v9"] = ""
        st.session_state["field_tipo_v9"] = ""
        st.session_state["field_medidas_v9"] = ""
        st.session_state["field_sku_col_aa_v9"] = ""

    st.markdown(
        """
<style>
.stButton > button,
.stDownloadButton > button,
div[data-testid="stPopover"] button {
    font-size: 11px !important;
    font-weight: 600 !important;
    min-height: 30px !important;
    height: auto !important;
    padding: 4px 6px !important;
    border-radius: 6px !important;
    white-space: normal !important;
    word-break: normal !important;
    line-height: 1.2 !important;
}
div[data-baseweb="select"] > div,
div[data-baseweb="input"] > div {
    min-height: 28px !important;
    height: 28px !important;
    font-size: 11px !important;
    padding-top: 0px !important;
    padding-bottom: 0px !important;
}
section[data-testid="stFileUploaderDropzone"] {
    padding: 2px 3px !important;
    min-height: 30px !important;
    overflow: hidden !important;
}
div[data-testid="stPopoverBody"] section[data-testid="stFileUploaderDropzone"] {
    padding: 6px 8px !important;
    min-height: 44px !important;
}
section[data-testid="stFileUploaderDropzone"] svg,
section[data-testid="stFileUploaderDropzone"] small,
section[data-testid="stFileUploaderDropzone"] span[data-testid="stMarkdownContainer"],
div[data-testid="stFileUploaderDropzoneInstructions"] {
    display: none !important;
}
.v9-search-thumb {
    width: 76px;
    height: 76px;
    transition: transform 0.18s ease;
}
.v9-search-thumb:hover {
    transform: scale(1.55);
    z-index: 40;
}
@media (pointer: coarse), (hover: none) and (max-width: 1024px) {
    input,
    textarea,
    select,
    div[data-baseweb="input"] input,
    div[data-baseweb="textarea"] textarea,
    div[data-baseweb="select"] input {
        font-size: 16px !important;
    }
    div[data-baseweb="select"] > div,
    div[data-baseweb="input"] > div {
        min-height: 36px !important;
        height: auto !important;
    }
}
@media (max-width: 640px) {
    .stButton > button,
    .stDownloadButton > button,
    div[data-testid="stPopover"] button {
        font-size: 10.5px !important;
        min-height: 32px !important;
        padding: 4px 5px !important;
    }
    div[data-testid="stVerticalBlockBorderWrapper"] > div {
        padding: 5px 6px !important;
    }
}
</style>
""",
        unsafe_allow_html=True,
    )
    inject_drag_only_uploader_guard()

    # =====================================================================
    # ENCABEZADO DE 1 SOLA LÍNEA (REGLA 1): MODO + SUB-OPCIÓN + SKU / MUEBLE / MEDIDAS
    # =====================================================================
    with st.container(border=True):
        mode_labels = list(V9_MODES.values())
        if st.session_state.get("v9_keep_mode") not in mode_labels:
            st.session_state["v9_keep_mode"] = mode_labels[0]

        cur_mode_preview = next(
            (k for k, v in V9_MODES.items() if v == st.session_state["v9_keep_mode"]),
            "catalogo",
        )
        needs_sub = cur_mode_preview in ("vista_suelta", "material", "entorno", "extraer")
        from services.app_photo_preset import APP_PHOTO_BUTTON_LABEL, APP_PHOTO_HELP_ES

        if needs_sub:
            h_mode, h_sub, h_app, h_sku = st.columns([0.92, 0.96, 0.44, 2.68], vertical_alignment="center")
        else:
            h_mode, h_app, h_sku = st.columns([1.05, 0.48, 3.47], vertical_alignment="center")
            h_sub = None

        with h_mode:
            mode_label = st.selectbox(
                "Modo",
                mode_labels,
                key="v9_keep_mode",
                label_visibility="collapsed",
            )
            mode = next(k for k, v in V9_MODES.items() if v == mode_label)

        vista_id = "vista_3_4_derecha"
        material_mode = "fabric_only"
        lugar_casa = "Automático"
        extraer_rotate_34 = False

        if h_sub is not None:
            with h_sub:
                if mode == "vista_suelta":
                    view_opts = {k: v["label"] for k, v in ALL_SINGLE_VIEWS.items()}
                    view_labels = list(view_opts.values())
                    if st.session_state.get("v9_keep_vista") not in view_labels:
                        st.session_state["v9_keep_vista"] = view_opts["vista_3_4_derecha"]
                    vsel = st.selectbox("Vista", view_labels, key="v9_keep_vista", label_visibility="collapsed")
                    vista_id = next(k for k, v in view_opts.items() if v == vsel)
                elif mode == "material":
                    mat_labels = list(MATERIAL_MODES.keys())
                    if st.session_state.get("v9_keep_matmode") not in mat_labels:
                        st.session_state["v9_keep_matmode"] = mat_labels[0]
                    msel = st.selectbox("Material", mat_labels, key="v9_keep_matmode", label_visibility="collapsed")
                    material_mode = MATERIAL_MODES[msel]
                elif mode == "entorno":
                    if st.session_state.get("v9_keep_room") not in ROOM_PRESETS:
                        st.session_state["v9_keep_room"] = ROOM_PRESETS[0]
                    lugar_casa = st.selectbox("Espacio", ROOM_PRESETS, key="v9_keep_room", label_visibility="collapsed")
                elif mode == "extraer":
                    if "v9_keep_extraer_34" not in st.session_state:
                        st.session_state["v9_keep_extraer_34"] = False
                    extraer_rotate_34 = st.checkbox(
                        "↘️ Girar a 3/4 derecha",
                        key="v9_keep_extraer_34",
                    )

        with h_app:
            if "v9_keep_app_photo" not in st.session_state:
                st.session_state["v9_keep_app_photo"] = False
            app_photo_enabled = st.checkbox(
                APP_PHOTO_BUTTON_LABEL,
                key="v9_keep_app_photo",
                help=APP_PHOTO_HELP_ES,
            )

        with h_sku:
            sku = render_sku_autofill_bar("v9", inline_header=True)
            sku_code = (sku.get("sku") or "").strip().upper()
            tipo = sku["tipo_mueble"]
            medidas_final = sku["medidas"]
            _v9_sku_loaded = sku.get("data_loaded")
            if isinstance(_v9_sku_loaded, dict):
                if not medidas_final:
                    medidas_final = (_v9_sku_loaded.get("medidas") or "").strip()
                if not tipo:
                    tipo = (_v9_sku_loaded.get("tipo_mueble") or _v9_sku_loaded.get("nombre") or "").strip()

    # =====================================================================
    # ÁREA PRINCIPAL: INSUMOS (RENDER · SUBIR · COTIZACIÓN · SM) | PROMPTS V9
    # =====================================================================
    m_bytes: List[bytes] = []
    m_names: List[str] = []
    m_source: str = ""
    batch_views_files: List[Tuple[str, bytes]] = []
    wood_bytes: Optional[bytes] = None
    wood_name: str = ""
    wood_source: str = ""
    fabric_bytes: Optional[bytes] = None
    fabric_name: str = ""
    fabric_source: str = ""

    tick = int(st.session_state.get("v9_render_tick", 0))
    all_muebles_cat, all_telas_cat, all_maderas_cat = cargar_todo_catalogo_v9(tick)

    col_work, col_out = st.columns([1.2, 1.3], gap="small")

    with col_work:
        with st.container(border=True):
            folder_labels = list(FURNITURE_FOLDER_CHOICES.keys())
            if st.session_state.get("v9_keep_folder") not in folder_labels:
                st.session_state["v9_keep_folder"] = folder_labels[0]

            c_dir, c_pop = st.columns([1.85, 1.95], gap="small", vertical_alignment="center")
            with c_dir:
                folder_label = st.selectbox(
                    "Carpeta de fotos",
                    folder_labels,
                    key="v9_keep_folder",
                    label_visibility="collapsed",
                )
                folder_key = FURNITURE_FOLDER_CHOICES[folder_label]

            if mode == "vistas_tela":
                up_views = st.file_uploader(
                    "Vistas",
                    type=IMG_TYPES,
                    accept_multiple_files=True,
                    key=f"v9_batch_views_{ck}",
                    label_visibility="collapsed",
                )
                vb, vn = _read_files(up_views)
                batch_views_files = list(zip(vn, vb))
                if not batch_views_files:
                    picked_m = st.session_state.get(f"v9_picked_mueble_{ck}")
                    if isinstance(picked_m, dict):
                        pm_b = _load_catalog_item_bytes(picked_m)
                        if pm_b:
                            pm_fn = picked_m.get("filename") or f"{picked_m.get('name') or 'vista_1'}.jpg"
                            batch_views_files = [(pm_fn, pm_b)]
                fabric_bytes, fabric_name, fabric_source = _resolve_material_selector_v9("fabric", ck, all_telas_cat)
            elif mode == "clonar_color":
                u1, u2 = st.columns(2, gap="small")
                with u1:
                    up_ref_color = st.file_uploader(
                        "Base",
                        type=IMG_TYPES,
                        accept_multiple_files=False,
                        key=f"v9_clone_ref_{ck}",
                    )
                    m_bytes, m_names = _read_files(up_ref_color)
                    m_source = "Upload" if m_bytes else ""
                    if not m_bytes:
                        picked_m = st.session_state.get(f"v9_picked_mueble_{ck}")
                        if isinstance(picked_m, dict):
                            pm_b = _load_catalog_item_bytes(picked_m)
                            if pm_b:
                                pm_fn = picked_m.get("filename") or f"{picked_m.get('name') or 'color_base'}.jpg"
                                m_bytes, m_names = [pm_b], [pm_fn]
                                m_source = picked_m.get("source") or "Drive"
                with u2:
                    up_views = st.file_uploader(
                        "Objetivo",
                        type=IMG_TYPES,
                        accept_multiple_files=True,
                        key=f"v9_clone_targets_{ck}",
                    )
                    vb, vn = _read_files(up_views)
                    batch_views_files = list(zip(vn, vb))
            else:
                m_bytes, m_names, m_source = _resolve_mueble_selector_v9(ck, folder_key, all_muebles_cat)
                _needs_fabric = (
                    mode in ("catalogo", "vista_suelta", "entorno", "hd", GIRO_MODE_ID)
                    or (mode == "material" and material_mode in ("fabric_only", "dual"))
                )
                _needs_wood = (
                    mode in ("catalogo", "vista_suelta", "entorno", "hd", GIRO_MODE_ID)
                    or (mode == "material" and material_mode in ("wood_only", "dual"))
                )
                if _needs_fabric:
                    fabric_bytes, fabric_name, fabric_source = _resolve_material_selector_v9("fabric", ck, all_telas_cat)
                if _needs_wood:
                    wood_bytes, wood_name, wood_source = _resolve_material_selector_v9("wood", ck, all_maderas_cat)

            ref_bytes: List[bytes] = []
            ref_names: List[str] = []
            c_ref_lbl, c_ref_up = st.columns([1.25, 1.85], gap="small", vertical_alignment="center")
            with c_ref_lbl:
                st.caption("🖼️ Referencias (ejemplos)")
            with c_ref_up:
                up_refs = st.file_uploader(
                    "Referencias (solo ejemplos)",
                    type=IMG_TYPES,
                    accept_multiple_files=True,
                    key=f"v9_refs_{ck}",
                    label_visibility="collapsed",
                )
            if up_refs:
                ref_bytes, ref_names = _read_files(up_refs)

            loaded_entries: List[Dict[str, Any]] = []
            for nm, _raw in zip(m_names, m_bytes):
                loaded_entries.append({"kind": "mueble", "name": nm, "badge": f"🛋️ {m_source or 'Mueble'}"})
            if fabric_bytes:
                loaded_entries.append({"kind": "fabric", "name": fabric_name or "Tela", "badge": f"🧵 {fabric_source or 'Tela'}"})
            if wood_bytes:
                loaded_entries.append({"kind": "wood", "name": wood_name or "Madera", "badge": f"🪵 {wood_source or 'Madera'}"})
            for vn, _vb in batch_views_files:
                loaded_entries.append({"kind": "mueble", "name": vn, "badge": "🖼️ Vista"})
            for rn, _rb in zip(ref_names, ref_bytes):
                loaded_entries.append({"kind": "ref", "name": rn, "badge": "🖼️ Ejemplo"})

            with c_pop:
                _render_floating_photo_menu_v9(ck, loaded_entries, all_muebles_cat, all_telas_cat, all_maderas_cat, tick)

            notas = st.text_input(
                "Notas",
                key=f"v9_notas_{ck}",
                placeholder="📝 Notas opcionales",
                label_visibility="collapsed",
            )
            notas_clean = notas.strip()
            v9_dir = parse_v8_user_fabric_directives(notas_clean)
            v9_cal_lbls = _describe_v8_calibration_labels(v9_dir)
            if v9_dir.has_any_override:
                cal_parts = []
                if v9_dir.lightness_overridden:
                    cal_parts.append(v9_cal_lbls["cal_tag_short"])
                if v9_dir.scale_overridden:
                    cal_parts.append(v9_cal_lbls["scale_short"])
                spinner_cal_txt = ", ".join(cal_parts)
            else:
                spinner_cal_txt = "+30% V9"

            # ESTRICTAMENTE LOS 3 ÚNICOS BOTONES DIRECTOS (GEMINI.md Regla 1):
            # 1) 🚀 <Modo elegido> | 2) ↘️ 3/4 Derecha | 3) 🗑️ Borrar
            b_go, b_34, b_clr = st.columns([1.15, 1.25, 0.95], gap="small")
            with b_go:
                go = st.button(
                    f"🚀 {mode_label}",
                    type="primary",
                    use_container_width=True,
                    key=f"v9_btn_go_{ck}",
                )
            with b_34:
                btn_34_der = st.button(
                    "↘️ 3/4 Derecha",
                    use_container_width=True,
                    key=f"v9_btn_34_{ck}",
                )
            with b_clr:
                st.button(
                    "🗑️ Borrar",
                    use_container_width=True,
                    key="v9_btn_clear",
                    on_click=_clear_v9_form_state,
                    args=(ck,),
                )

            status_slot = st.empty()

            # Tira propia V9 de 76x76 px con zoom hover y orden Image 1..N idéntico al prompt
            primary_fn_strip = (
                m_names[0]
                if m_names
                else (batch_views_files[0][0] if batch_views_files else "")
            )
            primary_name = (
                _extract_exact_photo_stem(primary_fn_strip, fallback=sku_code or "")
                if primary_fn_strip
                else (sku_code or "")
            )
            thumbs = build_ordered_photo_thumbs_v9(
                mode=mode,
                material_mode=material_mode,
                m_names=m_names,
                m_bytes=m_bytes,
                m_source=m_source,
                fabric_name=fabric_name,
                fabric_bytes=fabric_bytes,
                wood_name=wood_name,
                wood_bytes=wood_bytes,
                batch_views_files=batch_views_files,
                tipo_mueble=resolve_v8_furniture_type_hint(
                    tipo_mueble=tipo,
                    furniture_name=primary_name,
                    primary_filename=primary_fn_strip,
                ),
                medidas_texto=medidas_final,
                vista_id=vista_id,
                custom_notes=notas_clean,
            )
            render_v9_photos_strip_76(thumbs, key_prefix=f"v9_{ck}")

        # ------------------------------------------------------------------ BOTÓN 2: 3/4 DERECHA · CONTEMPLANDO PROMPT PRINCIPAL · 2054x2054
        if btn_34_der:
            if mode == "clonar_color" and batch_views_files:
                target_furn_bytes = [batch_views_files[0][1]]
                target_furn_names = [batch_views_files[0][0]]
            else:
                target_furn_bytes = m_bytes or ([batch_views_files[0][1]] if batch_views_files else [])
                target_furn_names = m_names or ([batch_views_files[0][0]] if batch_views_files else [])
            if not target_furn_bytes:
                status_slot.error("⚠️ Elige o sube la foto del mueble.")
            else:
                from services.swatch_fidelity import validate_material_slot

                _slot_err_34 = (
                    validate_material_slot(wood_bytes, wood_name, "wood", target_furn_names, target_furn_bytes)
                    or validate_material_slot(fabric_bytes, fabric_name, "fabric", target_furn_names, target_furn_bytes)
                )
                if _slot_err_34:
                    status_slot.error(_slot_err_34)
            if target_furn_bytes and not _slot_err_34:
                status_slot.info("⏳ Analizando y generando 3/4 Derecha (Nano Banana 3)...")
                try:
                    copied_furn_files = [
                        resolve_copied_photo_filename(fn, f"mueble_{i + 1}.png")
                        for i, fn in enumerate(target_furn_names)
                    ]
                    copied_wood_file = resolve_copied_photo_filename(wood_name, "madera.png") if wood_bytes else ""
                    copied_fabric_file = resolve_copied_photo_filename(fabric_name, "tela.png") if fabric_bytes else ""
                    first_photo_name = copied_furn_files[0] if copied_furn_files else ""
                    name = _extract_exact_photo_stem(first_photo_name, fallback=sku_code or "Mueble")
                    notas_ia = "\n".join(
                        p for p in [
                            f"Tipo de mueble: {tipo}" if tipo else "",
                            f"Medidas exactas: {medidas_final}" if medidas_final else "",
                            notas_clean,
                        ] if p
                    )
                    f_ana, w_ana, t_ana = ai_prompt_service_v9.analyze_all_parallel(
                        furniture_bytes=target_furn_bytes,
                        wood_bytes=wood_bytes,
                        wood_name=copied_wood_file or wood_name,
                        fabric_bytes=fabric_bytes,
                        fabric_name=copied_fabric_file or fabric_name,
                        notas_ia=notas_ia,
                        custom_notes=notas_clean,
                        tipo_mueble=tipo,
                        medidas_texto=medidas_final,
                    )
                    resolved_tipo_34 = resolve_v8_furniture_type_hint(
                        tipo_mueble=tipo,
                        ai_furniture_item=str(f_ana.get("furniture_item") or ""),
                        furniture_name=name,
                        primary_filename=first_photo_name,
                    )
                    pack_34 = ai_prompt_service_v9.build_v8_reference_pack(
                        mode="vista_34_der_2054",
                        material_mode=material_mode,
                        furniture_name=name,
                        furniture_filenames=copied_furn_files,
                        furniture_bytes_list=target_furn_bytes,
                        furniture_source=m_source,
                        fabric_label=fabric_name,
                        fabric_filename=copied_fabric_file,
                        fabric_bytes=fabric_bytes,
                        wood_label=wood_name,
                        wood_filename=copied_wood_file,
                        wood_bytes=wood_bytes,
                        tipo_mueble=resolved_tipo_34,
                        medidas_texto=medidas_final,
                        custom_notes=notas_clean,
                        fabric_analysis=t_ana,
                    )
                    prev_main = st.session_state.get("v9_last_main_prompt") or {}
                    prev_main_txt = (
                        str(prev_main.get("prompt") or "")
                        if (
                            isinstance(prev_main, dict)
                            and prev_main.get("furniture_name") == name
                            and prev_main.get("mode") == mode
                        )
                        else ""
                    )
                    res = ai_prompt_service_v9.build_34_derecha_2054_prompts(
                        furniture_name=name,
                        furniture_analysis=f_ana,
                        wood_analysis=w_ana,
                        fabric_analysis=t_ana,
                        notas_usuario=notas_clean,
                        tipo_mueble=tipo or resolved_tipo_34,
                        medidas_texto=medidas_final,
                        wood_label=wood_name,
                        fabric_label=fabric_name,
                        furniture_filenames=copied_furn_files,
                        wood_filename=copied_wood_file,
                        fabric_filename=copied_fabric_file,
                        furniture_bytes_list=target_furn_bytes,
                        fabric_bytes=fabric_bytes,
                        precomputed_pack=pack_34,
                        active_mode=mode,
                        material_mode=material_mode,
                        lugar_casa=lugar_casa,
                        main_prompt_context=prev_main_txt,
                        app_photo_mode=bool(app_photo_enabled),
                    )
                    ref_imgs = [
                        _prepare_v9_zip_ref_entry(p)
                        for p in pack_34
                        if p.get("bytes")
                    ]
                    for rn, rb in zip(ref_names, ref_bytes):
                        if rb:
                            ref_imgs.append((f"Ejemplo_{resolve_copied_photo_filename(rn, 'ref.png')}", rb))

                    gen_key = f"v9_gen_id_{ck}"
                    gen_id = int(st.session_state.get(gen_key, 0)) + 1
                    st.session_state[gen_key] = gen_id
                    res["gen_id"] = gen_id
                    res["mueble_name"] = name
                    res["ref_images"] = ref_imgs
                    st.session_state["v9_last_photo_stem"] = name
                    st.session_state["v7_last_photo_stem"] = name
                    if sku_code:
                        st.session_state["v9_last_sku"] = sku_code
                    st.session_state.pop("v9_turntable", None)
                    st.session_state["v9_result"] = res
                    status_slot.empty()
                    st.toast(f"✅ Prompt V9 3/4 Derecha listo: {name}")
                except Exception as e:  # noqa: BLE001
                    status_slot.error(f"❌ {e}")

        # ------------------------------------------------------------------ BOTÓN 1: GENERAR MODO ELEGIDO
        if go and mode == GIRO_MODE_ID:
            giro_src = m_bytes or ([batch_views_files[0][1]] if batch_views_files else [])
            giro_names = m_names or ([batch_views_files[0][0]] if batch_views_files else [])
            if not giro_src:
                status_slot.error("⚠️ Elige o sube la foto del mueble.")
            else:
                from services.swatch_fidelity import validate_material_slot

                _slot_err_giro = (
                    validate_material_slot(wood_bytes, wood_name, "wood", giro_names, giro_src)
                    or validate_material_slot(fabric_bytes, fabric_name, "fabric", giro_names, giro_src)
                )
                if _slot_err_giro:
                    status_slot.error(_slot_err_giro)
            if giro_src and not _slot_err_giro:
                copied_giro_files = [
                    resolve_copied_photo_filename(fn, f"mueble_{i + 1}.png")
                    for i, fn in enumerate(giro_names)
                ]
                copied_wood_g = resolve_copied_photo_filename(wood_name, "madera.png") if wood_bytes else ""
                copied_fab_g = resolve_copied_photo_filename(fabric_name, "tela.png") if fabric_bytes else ""
                giro_name = _extract_exact_photo_stem(
                    copied_giro_files[0] if copied_giro_files else "",
                    fallback=sku_code or "Mueble",
                )
                from services.app_photo_preset import APP_PHOTO_DIRECTIVE_EN

                giro_notes = "\n".join(
                    p for p in [
                        f"Medidas exactas: {medidas_final}" if medidas_final else "",
                        notas_clean,
                        APP_PHOTO_DIRECTIVE_EN if app_photo_enabled else "",
                    ] if p
                )
                giro_res: Optional[Dict[str, Any]] = None
                giro_err: Optional[str] = None
                if ai_prompt_service_v9.get_api_key():
                    bar = status_slot.progress(0.0, text=f"🔄 Generando giro 360° ({DEFAULT_FRAMES} cuadros) con Nano Banana 3...")

                    def _giro_progress(done_n: int, total_n: int) -> None:
                        bar.progress(done_n / total_n, text=f"🔄 Cuadro {done_n}/{total_n}...")

                    try:
                        giro_res, giro_err = generate_turntable(
                            ai_prompt_service_v9,
                            giro_src[0],
                            giro_name,
                            fabric_bytes=fabric_bytes,
                            wood_bytes=wood_bytes,
                            furniture_type=tipo or "",
                            notes=giro_notes,
                            frames=DEFAULT_FRAMES,
                            progress=_giro_progress,
                        )
                    except Exception as exc:  # noqa: BLE001
                        giro_res, giro_err = None, str(exc)
                else:
                    giro_err = "Sin GEMINI_API_KEY activa para render en vivo"

                if giro_res:
                    st.session_state["v9_turntable"] = giro_res
                    st.session_state.pop("v9_result", None)
                    status_slot.empty()
                    st.toast(f"✅ Giro 360° listo: {giro_name}")
                else:
                    # Respaldo automático: entregar el paquete de prompts Giro 360° listo para copiar en AI Studio/Gemini
                    res_g = ai_prompt_service_v9.build_turntable_prompt_pack(
                        furniture_name=giro_name,
                        furniture_filenames=copied_giro_files,
                        furniture_bytes_list=giro_src,
                        fabric_label=fabric_name,
                        fabric_filename=copied_fab_g,
                        fabric_bytes=fabric_bytes,
                        wood_label=wood_name,
                        wood_filename=copied_wood_g,
                        wood_bytes=wood_bytes,
                        tipo_mueble=tipo or "",
                        medidas_texto=medidas_final,
                        notas_usuario=notas_clean,
                        frames=DEFAULT_FRAMES,
                        app_photo_mode=bool(app_photo_enabled),
                    )
                    ref_imgs_g = [
                        (copied_giro_files[0] if copied_giro_files else "mueble.png", giro_src[0]),
                    ]
                    if fabric_bytes:
                        ref_imgs_g.append((copied_fab_g or "tela.png", fabric_bytes))
                    if wood_bytes:
                        ref_imgs_g.append((copied_wood_g or "madera.png", wood_bytes))
                    for rn, rb in zip(ref_names, ref_bytes):
                        if rb:
                            ref_imgs_g.append((f"Ejemplo_{resolve_copied_photo_filename(rn, 'ref.png')}", rb))
                    gen_key = f"v9_gen_id_{ck}"
                    gen_id = int(st.session_state.get(gen_key, 0)) + 1
                    st.session_state[gen_key] = gen_id
                    res_g["gen_id"] = gen_id
                    res_g["mueble_name"] = giro_name
                    res_g["ref_images"] = ref_imgs_g
                    st.session_state["v9_last_photo_stem"] = giro_name
                    st.session_state["v7_last_photo_stem"] = giro_name
                    st.session_state.pop("v9_turntable", None)
                    st.session_state["v9_result"] = res_g
                    status_slot.warning(f"⚠️ Render en vivo no disponible ({giro_err}); prompt Giro 360° generado listo para copiar.")
        elif go:
            err = None
            eff_m_bytes = m_bytes
            eff_m_names = m_names
            eff_wood_bytes = wood_bytes
            eff_wood_name = wood_name
            eff_fabric_bytes = fabric_bytes
            eff_fabric_name = fabric_name
            hd_swatch_hint = ""

            if mode == "hd" and not eff_m_bytes and (fabric_bytes or wood_bytes):
                if fabric_bytes:
                    eff_m_bytes = [fabric_bytes]
                    eff_m_names = [fabric_name or "tela.png"]
                    eff_fabric_bytes = None
                    eff_fabric_name = ""
                    eff_wood_bytes = None
                    eff_wood_name = ""
                    hd_swatch_hint = "muestra de tela / swatch textil plano"
                elif wood_bytes:
                    eff_m_bytes = [wood_bytes]
                    eff_m_names = [wood_name or "madera.png"]
                    eff_wood_bytes = None
                    eff_wood_name = ""
                    eff_fabric_bytes = None
                    eff_fabric_name = ""
                    hd_swatch_hint = "muestra de madera / wood sample plano"

            if mode == "vistas_tela":
                if not batch_views_files:
                    err = "⚠️ Sube las vistas."
                elif not fabric_bytes:
                    err = "⚠️ Selecciona la tela."
            elif mode == "clonar_color":
                if not m_bytes or not batch_views_files:
                    err = "⚠️ Sube color base y vistas."
            else:
                if not eff_m_bytes:
                    err = "⚠️ Elige o sube la foto a mejorar." if mode == "hd" else "⚠️ Elige o sube la foto del mueble."
                elif mode == "material" and material_mode in ("wood_only", "dual") and not wood_bytes:
                    err = "⚠️ Selecciona madera."
                elif mode == "material" and material_mode in ("fabric_only", "dual") and not fabric_bytes:
                    err = "⚠️ Selecciona tela."

            if not err:
                from services.swatch_fidelity import validate_material_slot

                err = (
                    validate_material_slot(wood_bytes, wood_name, "wood", m_names, m_bytes)
                    or validate_material_slot(fabric_bytes, fabric_name, "fabric", m_names, m_bytes)
                )

            if err:
                status_slot.error(err)
            else:
                status_slot.info(f"⏳ Generando {mode_label} (Nano Banana 3)...")
                try:
                    copied_furn_files = [
                        resolve_copied_photo_filename(fn, f"mueble_{i + 1}.png")
                        for i, fn in enumerate(eff_m_names)
                    ]
                    copied_wood_file = resolve_copied_photo_filename(eff_wood_name, "madera.png") if eff_wood_bytes else ""
                    copied_fabric_file = resolve_copied_photo_filename(eff_fabric_name, "tela.png") if eff_fabric_bytes else ""
                    copied_batch_views = [
                        (resolve_copied_photo_filename(vn, f"vista_{i + 1}.png"), vb)
                        for i, (vn, vb) in enumerate(batch_views_files)
                    ]
                    first_photo_name = (
                        copied_furn_files[0]
                        if copied_furn_files
                        else (copied_batch_views[0][0] if copied_batch_views else "")
                    )
                    name = _extract_exact_photo_stem(first_photo_name, fallback=sku_code or "Mueble")
                    eff_tipo = tipo or hd_swatch_hint
                    notas_ia = "\n".join(
                        p for p in [
                            f"Tipo de mueble: {eff_tipo}" if eff_tipo else "",
                            f"Medidas exactas: {medidas_final}" if medidas_final else "",
                            notas_clean,
                        ] if p
                    )
                    skip_f = mode in ("vistas_tela", "clonar_color")
                    f_ana, w_ana, t_ana = ai_prompt_service_v9.analyze_all_parallel(
                        furniture_bytes=eff_m_bytes,
                        wood_bytes=eff_wood_bytes,
                        wood_name=copied_wood_file or eff_wood_name,
                        fabric_bytes=(fabric_bytes if mode == "vistas_tela" else eff_fabric_bytes),
                        fabric_name=(copied_fabric_file or fabric_name) if mode == "vistas_tela" else (copied_fabric_file or eff_fabric_name),
                        notas_ia=notas_ia,
                        skip_furniture=skip_f,
                        custom_notes=notas_clean,
                        tipo_mueble=eff_tipo,
                        medidas_texto=medidas_final,
                    )
                    if hd_swatch_hint:
                        f_ana["is_material_swatch"] = True

                    batch_ref = fabric_bytes if mode == "vistas_tela" else (eff_m_bytes[0] if mode == "clonar_color" else None)
                    batch_ref_fname = (
                        resolve_copied_photo_filename(fabric_name, "tela.png")
                        if mode == "vistas_tela"
                        else (copied_furn_files[0] if (mode == "clonar_color" and copied_furn_files) else "")
                    )
                    resolved_tipo_mode = resolve_v8_furniture_type_hint(
                        tipo_mueble=eff_tipo,
                        ai_furniture_item="" if hd_swatch_hint else str(f_ana.get("furniture_item") or ""),
                        furniture_name=name,
                        primary_filename=first_photo_name,
                    )

                    pack_mode = ai_prompt_service_v9.build_v8_reference_pack(
                        mode=mode,
                        vista_id=vista_id,
                        material_mode=material_mode,
                        furniture_name=name,
                        furniture_filenames=copied_furn_files,
                        furniture_bytes_list=eff_m_bytes,
                        furniture_source=m_source,
                        fabric_label=(fabric_name if mode == "vistas_tela" else eff_fabric_name),
                        fabric_filename=(batch_ref_fname if mode == "vistas_tela" else copied_fabric_file),
                        fabric_bytes=(fabric_bytes if mode == "vistas_tela" else eff_fabric_bytes),
                        wood_label=eff_wood_name,
                        wood_filename=copied_wood_file,
                        wood_bytes=eff_wood_bytes,
                        batch_views=copied_batch_views,
                        batch_ref_filename=batch_ref_fname,
                        batch_ref_bytes=batch_ref,
                        tipo_mueble=resolved_tipo_mode,
                        medidas_texto=medidas_final,
                        is_hd_swatch=bool(hd_swatch_hint),
                        custom_notes=notas_clean,
                        fabric_analysis=t_ana,
                    )

                    res = ai_prompt_service_v9.build_prompts(
                        mode=mode,
                        furniture_name=name,
                        furniture_analysis=f_ana,
                        wood_analysis=w_ana,
                        fabric_analysis=t_ana,
                        notas_usuario=notas_clean,
                        tipo_mueble=(eff_tipo if mode == "hd" else (eff_tipo or resolved_tipo_mode)),
                        medidas_texto=medidas_final,
                        lugar_casa=lugar_casa,
                        vista_id=vista_id,
                        material_mode=material_mode,
                        wood_label=eff_wood_name,
                        fabric_label=(fabric_name if mode == "vistas_tela" else eff_fabric_name),
                        white_bg_enabled=(not bool(hd_swatch_hint)),
                        classic_numbering=False,
                        batch_ref_bytes=batch_ref,
                        batch_views=copied_batch_views,
                        furniture_filenames=copied_furn_files,
                        wood_filename=copied_wood_file,
                        fabric_filename=(batch_ref_fname if mode == "vistas_tela" else copied_fabric_file),
                        batch_ref_filename=batch_ref_fname,
                        furniture_bytes_list=eff_m_bytes,
                        fabric_bytes=(fabric_bytes if mode == "vistas_tela" else eff_fabric_bytes),
                        precomputed_pack=pack_mode,
                        rotate_to_34_right=bool(extraer_rotate_34),
                        app_photo_mode=bool(app_photo_enabled),
                    )
                    ref_imgs = [
                        _prepare_v9_zip_ref_entry(p)
                        for p in pack_mode
                        if p.get("bytes")
                    ]
                    for rn, rb in zip(ref_names, ref_bytes):
                        if rb:
                            ref_imgs.append((f"Ejemplo_{resolve_copied_photo_filename(rn, 'ref.png')}", rb))

                    gen_key = f"v9_gen_id_{ck}"
                    gen_id = int(st.session_state.get(gen_key, 0)) + 1
                    st.session_state[gen_key] = gen_id
                    res["gen_id"] = gen_id
                    res["mueble_name"] = name
                    res["ref_images"] = ref_imgs
                    st.session_state["v9_last_photo_stem"] = name
                    st.session_state["v7_last_photo_stem"] = name
                    if sku_code:
                        st.session_state["v9_last_sku"] = sku_code
                    first_main_p = (res.get("items") or [{}])[0].get("google_ai_studio") or res.get("master_ais") or ""
                    st.session_state["v9_last_main_prompt"] = {
                        "mode": mode,
                        "furniture_name": name,
                        "prompt": first_main_p,
                    }
                    st.session_state.pop("v9_turntable", None)
                    st.session_state["v9_result"] = res
                    status_slot.empty()
                    st.toast(f"✅ Prompts V9 listos ({mode_label}): {name}")
                except Exception as e:  # noqa: BLE001
                    status_slot.error(f"❌ {e}")

    # =====================================================================
    # COLUMNA DERECHA: SALIDA DE PROMPTS + 📐 2054px + 📦 ZIP + 🚀 SUBIR
    # =====================================================================
    with col_out:
        with st.container(border=True):
            tt = st.session_state.get("v9_turntable")
            if tt and mode == GIRO_MODE_ID:
                _render_turntable_v9(tt, ck)
                return
            res = st.session_state.get("v9_result")
            if not res:
                return

            gen_id = int(res.get("gen_id", 0))
            mueble_slug = res.get("mueble_name", "mueble")
            safe_dl_slug = _sanitize_zip_component_v9(mueble_slug, "mueble")

            items = res.get("items", [])
            for _it in items:
                apply_integrated_prompt_fields(
                    _it,
                    ("google_ai_studio", "chatgpt_dalle3", "midjourney_v6"),
                    user_comment=notas_clean,
                    reference_names=ref_names,
                    allow_ai=False,
                )
            apply_integrated_prompt_fields(
                res,
                ("master_ais", "master_dal"),
                user_comment=notas_clean,
                reference_names=ref_names,
                allow_ai=False,
            )

            h_name, h_2054, h_zip, h_alta = st.columns([1.35, 0.85, 0.72, 0.78], gap="small", vertical_alignment="center")
            with h_name:
                st.markdown(f"**{mueble_slug}**")
            with h_2054:
                with st.popover("📐 2054px", use_container_width=True):
                    ext_up = st.file_uploader(
                        "2054",
                        type=IMG_TYPES,
                        key=f"v9_ext2054_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )
                    if ext_up:
                        raw_ext = ext_up.getvalue()
                        ext_sig = (
                            getattr(ext_up, "name", "imagen"),
                            len(raw_ext),
                            hashlib.sha1(raw_ext).hexdigest(),
                        )
                        ext_cache_key = f"v9_ext2054_cache_{ck}"
                        cached_ext = st.session_state.get(ext_cache_key)
                        fmt_img = None
                        if isinstance(cached_ext, dict) and cached_ext.get("sig") == ext_sig:
                            fmt_img = cached_ext.get("data")
                        else:
                            try:
                                fmt_img = ai_prompt_service_v9.format_image_2054_white(raw_ext, target_px=2054)
                                st.session_state[ext_cache_key] = {"sig": ext_sig, "data": fmt_img}
                            except Exception as exc:  # noqa: BLE001
                                st.error(f"❌ No se pudo convertir la imagen a 2054×2054: {exc}")
                        if fmt_img:
                            st.download_button(
                                f"💾 {safe_dl_slug}.png",
                                data=fmt_img["png"],
                                file_name=f"{safe_dl_slug}.png",
                                mime="image/png",
                                use_container_width=True,
                                key=f"v9_ext_png_{ck}_{gen_id}",
                            )
                            st.download_button(
                                f"💾 {safe_dl_slug}.jpg",
                                data=fmt_img["jpg"],
                                file_name=f"{safe_dl_slug}.jpg",
                                mime="image/jpeg",
                                use_container_width=True,
                                key=f"v9_ext_jpg_{ck}_{gen_id}",
                            )
            with h_zip:
                _zip_sig = (notas_clean, tuple(ref_names))
                if "_zip_bytes_cache" not in res or res.get("_zip_cache_sig") != _zip_sig:
                    res["_zip_bytes_cache"] = _build_zip_v9(res, include_images=True)
                    res["_zip_cache_sig"] = _zip_sig
                st.download_button(
                    "📦 ZIP",
                    data=res["_zip_bytes_cache"],
                    file_name=f"{safe_dl_slug}.zip",
                    mime="application/zip",
                    use_container_width=True,
                    key=f"v9_dl_{ck}_{gen_id}",
                )
            with h_alta:
                if st.button(
                    "🚀 Subir",
                    use_container_width=True,
                    key=f"v9_goto_alta_{ck}_{gen_id}",
                    help="Ir directo a Alta de Fotos con este mismo nombre",
                ):
                    st.session_state["v9_last_photo_stem"] = mueble_slug
                    st.session_state["v7_last_photo_stem"] = mueble_slug
                    st.session_state["_pending_active_app"] = "🚀 Alta de Fotos"
                    st.rerun()

            raw_ref_imgs = res.get("ref_images") or []
            if raw_ref_imgs:
                copy_photos_v9: List[Tuple[str, bytes]] = [
                    (str(_nm), _raw) for _nm, _raw in raw_ref_imgs if _raw
                ]
            else:
                copy_photos_v9 = []
                for _nm, _raw in zip(m_names, m_bytes):
                    copy_photos_v9.append((_nm, _raw))
                if fabric_bytes:
                    copy_photos_v9.append((fabric_name or "Tela.jpg", fabric_bytes))
                if wood_bytes:
                    copy_photos_v9.append((wood_name or "Madera.jpg", wood_bytes))
                for _vn, _vb in batch_views_files:
                    copy_photos_v9.append((_vn, _vb))
                for _rn, _rb in zip(ref_names, ref_bytes):
                    copy_photos_v9.append((f"Ejemplo_{_rn}", _rb))

            if len(items) > 1:
                tabs = st.tabs([f"{i['icon']} {i['short_name']}" for i in items])
                for idx, (tab, item) in enumerate(zip(tabs, items)):
                    with tab:
                        _render_item_v9(item, idx, ck, gen_id, copy_photos=copy_photos_v9)
            elif items:
                _render_item_v9(items[0], 0, ck, gen_id, copy_photos=copy_photos_v9)
