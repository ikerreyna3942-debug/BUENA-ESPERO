import base64
import concurrent.futures
import io
import os
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from modules.sku_banner import render_sku_autofill_bar
from modules.ui_helpers import (
    apply_integrated_prompt_fields,
    fetch_alta_fotos_images,
    load_drive_file_cached,
    make_thumbnail_bytes,
    prepare_exact_copy_image_bytes,
    inject_drag_only_uploader_guard,
    integrate_user_comment_into_prompt,
    render_copy_button,
    render_loaded_photos_strip,
    resolve_copied_photo_filename,
)
from services.ai_prompt_service_v7 import (
    ALL_SINGLE_VIEWS,
    MODES,
    ROOM_PRESETS,
    ai_prompt_service_v7,
)
from services.sheets_service import sheets_service

# Carpetas de fotos de muebles (3 seleccionables: RENDER + Cotización + FOTOS SM S MUEBLERIA)
FOLDER_MUEBLES_RENDER_DRIVE_ID = "1Xc-gaDUJHNSd_XSTob3b39CNYoC9UreX"
FOLDER_MUEBLES_SM_MUEBLERIA_DRIVE_ID = "1P06GIuVHFPhQtE2kvPX-_JPA9A6N-qoF"

LOCAL_RENDER_MUEBLES_DIR = Path(r"I:\Mi unidad\DOC ANIPA\Fotos general\Informacion mia\RENDER")
LOCAL_COTIZACION_MUEBLES_DIR = Path(r"I:\Mi unidad\DOC ANIPA\Fotos general\Informacion de fotos\Cotizacipón")
LOCAL_SM_MUEBLERIA_MUEBLES_DIR = Path(r"I:\Mi unidad\PROYECTOS FINALES\PLANTILLAS\PRESENTACION\FOTOS SM S MUEBLERIA")

# Carpetas de materiales (telas + maderas)
FOLDER_TELAS_DRIVE_ID = "1JKJPXcnPFPeoUOo_mBIUyl_KXM0Fn3Ul"
FOLDER_TELAS_ODOO_DRIVE_ID = "12gsKZVs6rFonOO8CIxokuE73bxhq8tS9"
FOLDER_MADERAS_DRIVE_ID = "1Jq2u1A6-xKi1YigUYSIzLauUww_RJ5Lx"

FURNITURE_FOLDER_CHOICES: Dict[str, str] = {
    "📁 Todas las carpetas": "ALL",
    "🛋️ RENDER": "RENDER",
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

MATERIAL_MODES = {
    "Solo tela": "fabric_only",
    "Solo madera": "wood_only",
    "Tela + madera": "dual",
}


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
    """Combina fotos de TELAS y FOTOS TELAS (Odoo) sin duplicados por ID ni nombre."""
    merged: List[Dict[str, str]] = []
    seen_ids = set()
    seen_names = set()
    for lst in lists:
        for item in lst or []:
            fid = str(item.get("id") or "").strip()
            nm_key = str(item.get("name") or "").strip().upper()
            if fid and fid in seen_ids:
                continue
            if not fid and nm_key in seen_names:
                continue
            if fid:
                seen_ids.add(fid)
            if nm_key:
                seen_names.add(nm_key)
            merged.append(item)
    return merged


@st.cache_data(ttl=1800, max_entries=4, show_spinner=False)
def cargar_muebles_v7(folder_key: str = "ALL", refresh_tick: int = 0) -> List[Dict[str, str]]:
    """Carga muebles de las carpetas configuradas (RENDER, Cotización, SM S Mueblería)."""
    _ = refresh_tick
    keys = ["RENDER", "COTIZACION", "SM_MUEBLERIA"] if folder_key == "ALL" else [folder_key]
    valid_keys = [k for k in keys if k in _FURNITURE_FOLDER_SPECS]
    if not valid_keys:
        return []

    local_by_key = {k: _scan_local_furniture_folder(k) for k in valid_keys}
    drive_batches: Dict[str, List[Dict[str, str]]] = {}
    try:
        if sheets_service.ensure_connected():
            folder_map = {k: _resolve_furniture_drive_id(k) for k in valid_keys}
            drive_batches = sheets_service.get_multiple_drive_folders_files(
                folder_map,
                recursive=True,
                max_depth=4,
                ttl=1800,
                stale_ok=True,
            )
    except Exception:
        drive_batches = {}

    merged: List[Dict[str, str]] = []
    for k in valid_keys:
        source_label = _FURNITURE_FOLDER_SPECS[k]["source"]
        loc_items = local_by_key.get(k, [])
        seen_local = {it["name"].strip().upper() for it in loc_items}
        merged.extend(loc_items)
        for d in drive_batches.get(k, []):
            if d["name"].strip().upper() not in seen_local:
                item_copy = dict(d)
                item_copy["source"] = source_label
                merged.append(item_copy)
    return merged


@st.cache_data(ttl=1800, max_entries=2, show_spinner=False)
def cargar_maderas_v7(include_drive: bool = True, refresh_tick: int = 0) -> List[Dict[str, str]]:
    _ = refresh_tick
    app_dir = Path(__file__).resolve().parent.parent
    local_maderas = _scan_local_dir(app_dir / "muestras_madera", recursive=False)
    seen = {m["name"].upper() for m in local_maderas}
    drive_maderas: List[Dict[str, str]] = []
    if include_drive:
        try:
            if sheets_service.ensure_connected():
                drive_maderas = sheets_service.get_drive_folder_files(FOLDER_MADERAS_DRIVE_ID, recursive=True)
        except Exception:
            drive_maderas = []
    return local_maderas + [m for m in drive_maderas if m["name"].strip().upper() not in seen]


@st.cache_data(ttl=1800, max_entries=2, show_spinner=False)
def cargar_telas_v7(refresh_tick: int = 0) -> List[Dict[str, str]]:
    _ = refresh_tick
    try:
        if sheets_service.ensure_connected():
            batches = sheets_service.get_multiple_drive_folders_files(
                {
                    "TELAS": FOLDER_TELAS_DRIVE_ID,
                },
                recursive=True,
                max_depth=4,
                ttl=1800,
            )
            return _merge_telas_lists(batches.get("TELAS", []), [])
    except Exception:
        pass
    return []


@st.cache_data(ttl=120, max_entries=2, show_spinner="📂 Cargando catálogo de fotos...")
def cargar_todo_catalogo_v7(
    refresh_tick: int = 0,
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], List[Dict[str, str]]]:
    """Carga muebles (RENDER, Cotización, SM S Mueblería), telas (200) y maderas (36) en un solo BFS multi-raíz."""
    _ = refresh_tick
    f_keys = ["RENDER", "COTIZACION", "SM_MUEBLERIA"]

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        fut_loc = {k: ex.submit(_scan_local_furniture_folder, k) for k in f_keys}
        local_by_key = {k: fut.result() for k, fut in fut_loc.items()}

    drive_batches: Dict[str, List[Dict[str, str]]] = {}
    try:
        if sheets_service.ensure_connected():
            folder_map = {
                "RENDER": _resolve_furniture_drive_id("RENDER"),
                "COTIZACION": _resolve_furniture_drive_id("COTIZACION"),
                "SM_MUEBLERIA": _resolve_furniture_drive_id("SM_MUEBLERIA"),
                "TELAS": FOLDER_TELAS_DRIVE_ID,
                "MADERAS": FOLDER_MADERAS_DRIVE_ID,
            }
            drive_batches = sheets_service.get_multiple_drive_folders_files(
                folder_map,
                recursive=True,
                max_depth=4,
                ttl=120,
            )
    except Exception:
        drive_batches = {}

    all_muebles: List[Dict[str, str]] = []
    for k in f_keys:
        source_label = _FURNITURE_FOLDER_SPECS[k]["source"]
        loc_items = local_by_key.get(k, [])
        seen_local = {it["name"].strip().upper() for it in loc_items}
        all_muebles.extend(loc_items)
        for d in drive_batches.get(k, []):
            if d["name"].strip().upper() not in seen_local:
                item_copy = dict(d)
                item_copy["source"] = source_label
                all_muebles.append(item_copy)

    all_telas = _merge_telas_lists(drive_batches.get("TELAS", []), [])
    all_maderas = list(drive_batches.get("MADERAS", []))
    return all_muebles, all_telas, all_maderas


def invalidate_v7_catalog_caches() -> None:
    """Limpia los cachés del catálogo V7 para que fotos recién subidas desde cualquier dispositivo aparezcan al instante."""
    for fn in (cargar_todo_catalogo_v7, cargar_muebles_v7, cargar_telas_v7, cargar_maderas_v7):
        try:
            fn.clear()
        except Exception:
            pass
    try:
        _search_drive_live_cached.clear()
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


def filter_catalog_photos_by_name(
    items: List[Dict[str, str]],
    query: str = "",
    active_names_upper: Optional[set] = None,
) -> List[Dict[str, str]]:
    """Filtra fotos cargadas en catálogo por nombre/archivo/carpeta (sin acentos ni mayúsculas)."""
    active_set = active_names_upper or set()
    q_norm = sheets_service._norm_drive_name(query.replace("_", " ").replace("-", " "))
    tokens = [t for t in q_norm.split(" ") if t]

    if not tokens:
        return sorted(
            items,
            key=lambda x: (
                0 if x.get("name", "").strip().upper() in active_set else 1,
                x.get("name", "").upper(),
            ),
        )

    scored: List[Tuple[int, str, Dict[str, str]]] = []
    for it in items:
        name_raw = it.get("name", "")
        fname_raw = it.get("filename", "")
        src_raw = it.get("source", "")
        sub_raw = it.get("subcarpeta", "")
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


def _pick_catalog_photo_cb(ck: int, kind: str, item: Dict[str, str]) -> None:
    """Callback del menú flotante para cargar una foto buscada por nombre."""
    st.session_state[f"v7_picked_{kind}_{ck}"] = dict(item)
    st.session_state[f"v7_apply_pick_{kind}_{ck}"] = True
    cur_sig = st.session_state.get(f"v7_cur_up_sig_{kind}_{ck}")
    if cur_sig:
        st.session_state[f"v7_ign_up_{kind}_{ck}"] = cur_sig


def _resolve_mueble_selector(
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
        tick = int(st.session_state.get("v7_render_tick", 0))
        catalog_items = list(cargar_muebles_v7(folder_key, tick))

    picked_item = st.session_state.get(f"v7_picked_mueble_{ck}")
    if isinstance(picked_item, dict) and picked_item.get("name"):
        p_name_up = picked_item["name"].strip().upper()
        p_src = picked_item.get("source", "")
        exists = any(
            x.get("name", "").strip().upper() == p_name_up and x.get("source", "") == p_src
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
        src = item.get("source", "")
        base_lbl = f"{item['name']} · [{src}]" if (show_source and src) else item["name"]
        lbl = base_lbl
        suffix = 2
        while lbl in display_map:
            lbl = f"{base_lbl} ({suffix})"
            suffix += 1
        display_map[lbl] = item
        options.append(lbl)
        if (
            isinstance(picked_item, dict)
            and picked_target_lbl is None
            and item.get("name", "").strip().upper() == picked_item.get("name", "").strip().upper()
            and (not picked_item.get("source") or item.get("source", "") == picked_item.get("source", ""))
        ):
            picked_target_lbl = lbl

    # Siempre ajustar st.session_state[sb_key] ANTES de crear el widget (evita StreamlitAPIException)
    sb_key = f"v7_sb_mueble_{ck}"
    if st.session_state.get(f"v7_apply_pick_mueble_{ck}") and picked_target_lbl:
        st.session_state[sb_key] = picked_target_lbl
        st.session_state[f"v7_apply_pick_mueble_{ck}"] = False
    elif st.session_state.get(sb_key) not in options:
        st.session_state[sb_key] = first_opt

    c_sel, c_up = st.columns([2.15, 0.95], gap="small", vertical_alignment="center")
    with c_sel:
        sel_name = st.selectbox(
            "Mueble",
            options,
            key=sb_key,
            label_visibility="collapsed",
        )
    with c_up:
        up_mueble = st.file_uploader(
            "Subir mueble",
            type=IMG_TYPES,
            accept_multiple_files=True,
            key=f"v7_mueble_{ck}",
            label_visibility="collapsed",
        )

    if up_mueble:
        ub, un = _read_files(up_mueble)
        up_sig = "|".join(f"{n}:{len(b)}" for n, b in zip(un, ub))
        st.session_state[f"v7_cur_up_sig_mueble_{ck}"] = up_sig
        if up_sig != st.session_state.get(f"v7_ign_up_mueble_{ck}"):
            return ub, un, "Upload"
    else:
        st.session_state[f"v7_cur_up_sig_mueble_{ck}"] = ""

    if sel_name and sel_name in display_map:
        match = display_map[sel_name]
        raw_b = _load_catalog_item_bytes(match)
        if raw_b:
            fname = match.get("filename") or f"{match.get('name') or sel_name}.jpg"
            src = match.get("source") or ("Local" if match.get("local_path") else "Drive")
            return [raw_b], [fname], src
        st.warning(f"⚠️ No se pudo descargar «{match.get('name') or sel_name}» desde Drive. Reintenta con 🔄 o súbela con Upload.")
    return [], [], ""


def _resolve_material_selector(
    kind: str,
    ck: int,
    catalog_items: List[Dict[str, str]],
) -> Tuple[Optional[bytes], str, str]:
    is_wood = kind == "wood"
    lbl = "🪵 Madera" if is_wood else "🧵 Tela"
    items_list = list(catalog_items)
    picked_item = st.session_state.get(f"v7_picked_{kind}_{ck}")
    if isinstance(picked_item, dict) and picked_item.get("name"):
        p_up = picked_item["name"].strip().upper()
        p_id = str(picked_item.get("id") or "").strip()
        exists = any(
            (p_id and str(x.get("id") or "").strip() == p_id)
            or (not p_id and x.get("name", "").strip().upper() == p_up)
            for x in items_list
        )
        if not exists:
            items_list = [picked_item] + items_list

    first_opt = f"{lbl} ({len(items_list)})"
    display_map: Dict[str, Dict[str, str]] = {}
    options: List[str] = [first_opt]
    picked_target_lbl: Optional[str] = None
    for item in items_list:
        base_lbl = item["name"].strip() or item.get("filename") or lbl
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
        if isinstance(picked_item, dict) and picked_target_lbl is None:
            p_id = str(picked_item.get("id") or "").strip()
            if (p_id and str(item.get("id") or "").strip() == p_id) or (
                item.get("name", "").strip().upper() == picked_item.get("name", "").strip().upper()
            ):
                picked_target_lbl = opt_lbl

    sb_key = f"v7_sb_{kind}_{ck}"
    if st.session_state.get(f"v7_apply_pick_{kind}_{ck}") and picked_target_lbl:
        st.session_state[sb_key] = picked_target_lbl
        st.session_state[f"v7_apply_pick_{kind}_{ck}"] = False
    elif st.session_state.get(sb_key) not in options:
        st.session_state[sb_key] = first_opt

    c_sel, c_up = st.columns([2.15, 0.95], gap="small", vertical_alignment="center")
    with c_sel:
        sel_name = st.selectbox(
            lbl,
            options,
            key=sb_key,
            label_visibility="collapsed",
        )
    with c_up:
        up_file = st.file_uploader(
            lbl,
            type=IMG_TYPES,
            key=f"v7_up_{kind}_{ck}",
            label_visibility="collapsed",
        )

    if up_file:
        ub = up_file.getvalue()
        uname = getattr(up_file, "name", lbl)
        up_sig = f"{uname}:{len(ub)}"
        st.session_state[f"v7_cur_up_sig_{kind}_{ck}"] = up_sig
        if up_sig != st.session_state.get(f"v7_ign_up_{kind}_{ck}"):
            return ub, uname, "Upload"
    else:
        st.session_state[f"v7_cur_up_sig_{kind}_{ck}"] = ""

    if sel_name and sel_name in display_map:
        match = display_map[sel_name]
        loaded = _load_catalog_item_bytes(match)
        if loaded:
            src = "Local" if match.get("local_path") else "Drive"
            return loaded, match.get("filename") or match.get("name") or sel_name, src
        st.warning(f"⚠️ No se pudo descargar «{match.get('name') or sel_name}» desde Drive. Reintenta con 🔄 o súbela con Upload.")
    return None, "", ""


def _extract_exact_photo_stem(filename: str, fallback: str = "Mueble") -> str:
    """Devuelve el nombre exacto de la foto cargada sin extensión (preservando mayúsculas/espacios originales)."""
    raw = os.path.basename(str(filename or "").strip())
    if raw:
        stem = os.path.splitext(raw)[0].strip()
        if stem:
            return stem
    return (fallback or "Mueble").strip()


def build_ordered_photo_thumbs_v7(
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
) -> List[Tuple[str, bytes, str]]:
    """Ordena y etiqueta las tarjetas copiables exactamente en el mismo orden Image 1, Image 2, Image 3... que el prompt activo."""
    thumbs: List[Tuple[str, bytes, str]] = []
    furn_src = f"Mueble · {m_source}" if m_source else "Mueble"

    if mode == "material":
        slot = 1
        if fabric_bytes and material_mode in ("fabric_only", "dual"):
            thumbs.append((resolve_copied_photo_filename(fabric_name, "tela.png"), fabric_bytes, f"Image {slot} · Tela"))
            slot += 1
        if wood_bytes and material_mode in ("wood_only", "dual"):
            thumbs.append((resolve_copied_photo_filename(wood_name, "madera.png"), wood_bytes, f"Image {slot} · Madera"))
            slot += 1
        for i_m, (nm, raw) in enumerate(zip(m_names, m_bytes), start=1):
            role_lbl = furn_src if i_m == 1 else f"Mueble #{i_m}"
            thumbs.append((resolve_copied_photo_filename(nm, f"mueble_{i_m}.png"), raw, f"Image {slot} · {role_lbl}"))
            slot += 1
        return thumbs

    if mode == "vistas_tela":
        if fabric_bytes:
            thumbs.append((resolve_copied_photo_filename(fabric_name, "tela.png"), fabric_bytes, "Image 1 · Tela"))
        for i_v, (vn, vb) in enumerate(batch_views_files, start=1):
            thumbs.append((resolve_copied_photo_filename(vn, f"vista_{i_v}.png"), vb, f"Image 2 · Vista {i_v}"))
        return thumbs

    if mode == "clonar_color":
        for i_m, (nm, raw) in enumerate(zip(m_names, m_bytes), start=1):
            thumbs.append((resolve_copied_photo_filename(nm, f"base_{i_m}.png"), raw, "Image 1 · Color base"))
        for i_v, (vn, vb) in enumerate(batch_views_files, start=1):
            thumbs.append((resolve_copied_photo_filename(vn, f"vista_{i_v}.png"), vb, f"Image 2 · Vista {i_v}"))
        return thumbs

    if mode == "hd" and not m_bytes:
        if fabric_bytes:
            thumbs.append((resolve_copied_photo_filename(fabric_name, "tela.png"), fabric_bytes, "Image 1 · Tela"))
            return thumbs
        if wood_bytes:
            thumbs.append((resolve_copied_photo_filename(wood_name, "madera.png"), wood_bytes, "Image 1 · Madera"))
            return thumbs

    # Modos estándar: catalogo, vista_suelta, entorno, plano, extraer, hd, y botón 3/4 Derecha
    # Orden exacto del prompt: Image 1..N Mueble -> Madera -> Tela
    slot = 1
    for i_m, (nm, raw) in enumerate(zip(m_names, m_bytes), start=1):
        role_lbl = furn_src if i_m == 1 else f"Mueble #{i_m}"
        thumbs.append((resolve_copied_photo_filename(nm, f"mueble_{i_m}.png"), raw, f"Image {slot} · {role_lbl}"))
        slot += 1
    if wood_bytes:
        thumbs.append((resolve_copied_photo_filename(wood_name, "madera.png"), wood_bytes, f"Image {slot} · Madera"))
        slot += 1
    if fabric_bytes:
        thumbs.append((resolve_copied_photo_filename(fabric_name, "tela.png"), fabric_bytes, f"Image {slot} · Tela"))
        slot += 1
    for i_v, (vn, vb) in enumerate(batch_views_files, start=1):
        thumbs.append((resolve_copied_photo_filename(vn, f"vista_{i_v}.png"), vb, f"Image {slot} · Vista {i_v}"))
        slot += 1
    return thumbs


def _render_mini_thumbs(thumbs: List[Tuple[str, bytes, str]], key_prefix: str = "v7") -> None:
    """Muestra las fotos seleccionadas con el diseño limpio V8 (76×76 px con zoom hover + botón Copiar foto)."""
    if not thumbs:
        return
    from modules.prompt_studio_v8 import render_v8_photos_strip_76

    render_v8_photos_strip_76(thumbs, key_prefix=key_prefix)


def _load_drive_thumb_cached(file_id: str, thumbnail_link: str = "") -> Optional[bytes]:
    """Descarga miniatura ligera autenticada (nunca descarga archivos crudos pesados en búsquedas)."""
    if not file_id:
        return None
    return sheets_service.get_drive_thumbnail_bytes(file_id, thumbnail_link, allow_full_fallback=False)


def _get_search_preview_src(
    item: Dict[str, str],
    max_dim: int = 360,
    allow_network: bool = True,
) -> str:
    """Devuelve un data-URI base64 autenticado para visualizar una foto del catálogo (nunca expone thumbnailLink privado/expirado al navegador)."""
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
            net_bytes = _load_drive_thumb_cached(f_id, t_link)
            if net_bytes:
                t_bytes = make_thumbnail_bytes(net_bytes, max_dim=max_dim)
                if t_bytes:
                    return f"data:image/jpeg;base64,{base64.b64encode(t_bytes).decode('ascii')}"
    return ""


def _preview_catalog_photo_cb(ck: int, item: Dict[str, str]) -> None:
    """Callback del botón 👁️ para visualizar en grande una foto en el buscador."""
    st.session_state[f"v7_preview_item_{ck}"] = dict(item)


@st.cache_data(ttl=600, max_entries=32, show_spinner=False)
def _search_drive_live_cached(query_str: str) -> List[Dict[str, str]]:
    hits: List[Dict[str, str]] = []
    seen = set()
    try:
        if sheets_service.ensure_connected():
            for fk in ("RENDER", "SM_MUEBLERIA", "COTIZACION"):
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
        pass
    return hits


def _render_floating_photo_menu(
    ck: int,
    loaded_entries: List[Dict[str, Any]],
    all_muebles: List[Dict[str, str]],
    all_telas: List[Dict[str, str]],
    all_maderas: List[Dict[str, str]],
) -> None:
    """Menú flotante (popover) con buscador de fotos por nombre, visualizador ampliado (+50%) y estado de fotos cargadas."""
    n_loaded = len(loaded_entries)
    total_cat = len(all_muebles) + len(all_telas) + len(all_maderas)
    if n_loaded > 0:
        pop_label = f"🔍 Fotos · ✅ {n_loaded} cargada{'s' if n_loaded != 1 else ''}"
    else:
        pop_label = f"🔍 Buscar foto ({total_cat})"

    with st.popover(pop_label, use_container_width=True):
        # 1. FOTOS CARGADAS ACTUALMENTE EN EL ESTUDIO
        loaded_html_parts: List[str] = []
        slots_status = {"mueble": False, "fabric": False, "wood": False}
        active_names_upper = set()

        for entry in loaded_entries:
            slots_status[entry.get("kind", "mueble")] = True
            e_name = str(entry.get("name") or "Foto").strip()
            active_names_upper.add(os.path.splitext(e_name)[0].strip().upper())
            active_names_upper.add(e_name.upper())
            e_badge = str(entry.get("badge") or "Foto").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            safe_en = e_name[:26].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            loaded_html_parts.append(
                f'<span style="display:inline-flex;align-items:center;gap:4px;background:#064E3B;border:1px solid #10B981;'
                f'color:#D1FAE5;border-radius:999px;padding:2px 7px;font-size:10px;font-weight:600;">'
                f'✅ {e_badge}: {safe_en}</span>'
            )

        missing_chips: List[str] = []
        if not slots_status["mueble"]:
            missing_chips.append("🛋️ Mueble")
        if not slots_status["fabric"]:
            missing_chips.append("🧵 Tela")
        if not slots_status["wood"]:
            missing_chips.append("🪵 Madera")

        n_ren = sum(1 for m in all_muebles if (m.get("source") or "RENDER") == "RENDER")
        n_cot = sum(1 for m in all_muebles if m.get("source") == "Cotización")
        n_sm = sum(1 for m in all_muebles if m.get("source") == "SM S Mueblería")

        status_block = (
            '<div style="display:flex;flex-direction:column;gap:4px;margin-bottom:4px;">'
            + (
                '<div style="display:flex;flex-wrap:wrap;gap:4px;">' + "".join(loaded_html_parts) + "</div>"
                if loaded_html_parts
                else '<div style="font-size:10.5px;color:#FBBF24;font-weight:600;">⚠️ Sin fotos cargadas aún</div>'
            )
            + (
                f'<div style="font-size:10px;color:#94A3B8;">Pendiente: {" · ".join(missing_chips)}</div>'
                if missing_chips
                else ""
            )
            + f'<div style="font-size:9.5px;color:#94A3B8;background:#0F172A;border:1px solid #1E293B;border-radius:5px;padding:3px 6px;">'
            f'📂 <b>RENDER</b> ({n_ren}) · <b>Cotización</b> ({n_cot}) · <b>SM S Mueblería</b> ({n_sm}) · '
            f'<b>Telas</b> ({len(all_telas)}) · <b>Maderas</b> ({len(all_maderas)})</div>'
            f'</div>'
        )
        st.markdown(status_block, unsafe_allow_html=True)

        # 2. BUSCADOR DE FOTOS POR NOMBRE
        c_q, c_cat = st.columns([1.75, 1.25], gap="small", vertical_alignment="center")
        with c_q:
            q_text = st.text_input(
                "Buscar foto por nombre",
                placeholder="🔎 Buscar foto por nombre...",
                key=f"v7_pop_q_{ck}",
                label_visibility="collapsed",
            )
        with c_cat:
            cat_filter = st.selectbox(
                "Categoría",
                [
                    "📁 Todas",
                    "🛋️ Muebles",
                    "🛋️ RENDER",
                    "💰 Cotización",
                    "🏪 SM S Mueblería",
                    "🚀 Alta de Fotos",
                    "🧵 Telas",
                    "🪵 Maderas",
                ],
                key=f"v7_pop_cat_{ck}",
                label_visibility="collapsed",
            )

        q_clean = q_text.strip()
        explicit_prev = st.session_state.get(f"v7_preview_item_{ck}")
        has_explicit_prev = isinstance(explicit_prev, dict) and bool(explicit_prev.get("name"))

        # Evitar copiar/ordenar miles de entradas en cada rerun cuando el usuario no ha buscado nada
        pool: List[Dict[str, str]] = []
        total_in_cat = 0
        idle_cap = 18 if not q_clean else 0
        if cat_filter in ("📁 Todas", "🛋️ Muebles", "🛋️ RENDER", "💰 Cotización", "🏪 SM S Mueblería"):
            for m in all_muebles:
                src = m.get("source") or "RENDER"
                if cat_filter == "🛋️ RENDER" and src != "RENDER":
                    continue
                if cat_filter == "💰 Cotización" and src != "Cotización":
                    continue
                if cat_filter == "🏪 SM S Mueblería" and src != "SM S Mueblería":
                    continue
                total_in_cat += 1
                is_act = bool(active_names_upper and (m.get("name", "").strip().upper() in active_names_upper))
                if idle_cap and len(pool) >= idle_cap and not is_act:
                    continue
                item_m = dict(m)
                item_m["kind"] = "mueble"
                item_m["source"] = src
                item_m["badge"] = f"🛋️ {src}"
                pool.append(item_m)
        if cat_filter == "🚀 Alta de Fotos":
            for af in fetch_alta_fotos_images():
                total_in_cat += 1
                pool.append(dict(af))
        if cat_filter in ("📁 Todas", "🧵 Telas"):
            for t in all_telas:
                total_in_cat += 1
                is_act = bool(active_names_upper and (t.get("name", "").strip().upper() in active_names_upper))
                if idle_cap and len(pool) >= idle_cap and not is_act:
                    continue
                item_t = dict(t)
                item_t["kind"] = "fabric"
                item_t["source"] = "Telas"
                item_t["badge"] = "🧵 Tela"
                pool.append(item_t)
        if cat_filter in ("📁 Todas", "🪵 Maderas"):
            for w in all_maderas:
                total_in_cat += 1
                is_act = bool(active_names_upper and (w.get("name", "").strip().upper() in active_names_upper))
                if idle_cap and len(pool) >= idle_cap and not is_act:
                    continue
                item_w = dict(w)
                item_w["kind"] = "wood"
                item_w["source"] = "Maderas"
                item_w["badge"] = "🪵 Madera"
                pool.append(item_w)

        matches = filter_catalog_photos_by_name(pool, q_clean, active_names_upper)

        if q_clean and len(q_clean) >= 3 and not matches:
            for lh in _search_drive_live_cached(q_clean):
                clean_nm = os.path.splitext(lh.get("name", ""))[0].strip() or lh.get("name", "Foto")
                src_lh = lh.get("source") or "Drive"
                matches.append({
                    "id": lh["id"],
                    "name": clean_nm,
                    "filename": lh.get("name", f"{clean_nm}.jpg"),
                    "source": src_lh,
                    "kind": "mueble",
                    "badge": f"☁️ {src_lh}",
                    "thumbnailLink": lh.get("thumbnailLink", ""),
                })

        # 3. VISUALIZADOR DE FOTO (+50% MÁS GRANDE: 198×198 px)
        # Solo descarga miniatura por red cuando el usuario busca por nombre o pulsa 👁️ (nunca al seleccionar 1 foto con el popover cerrado)
        preview_target: Optional[Dict[str, str]] = None
        allow_prev_network = bool(q_clean or has_explicit_prev)
        if q_clean and matches:
            if has_explicit_prev and any(
                x.get("name") == explicit_prev.get("name") and x.get("source") == explicit_prev.get("source")
                for x in matches
            ):
                preview_target = explicit_prev
            else:
                preview_target = matches[0]
        elif has_explicit_prev:
            preview_target = explicit_prev
        elif matches:
            preview_target = matches[0]

        if preview_target:
            prev_src = _get_search_preview_src(preview_target, max_dim=320, allow_network=allow_prev_network)
            p_name = preview_target.get("name", "Foto")
            p_badge = preview_target.get("badge", "📁 Foto")
            p_kind = preview_target.get("kind", "mueble")
            p_fname = preview_target.get("filename") or f"{p_name}.jpg"
            p_is_loaded = (
                p_name.strip().upper() in active_names_upper
                or p_fname.strip().upper() in active_names_upper
            )
            safe_pname = p_name[:34].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            safe_pbadge = p_badge.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            safe_pfname = p_fname[:38].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            img_box = (
                f'<img class="selected-photo-thumb" src="{prev_src}" '
                f'style="width:198px;height:198px;object-fit:cover;border-radius:9px;border:1px solid #38BDF8;'
                f'background:#020617;flex-shrink:0;transition:transform 0.18s ease;" />'
                if prev_src
                else (
                    '<div style="width:198px;height:198px;border-radius:9px;border:1px dashed #334155;'
                    'background:#0F172A;display:flex;align-items:center;justify-content:center;'
                    'font-size:11px;color:#64748B;flex-shrink:0;">🖼️ Pulsa 👁️ o busca por nombre</div>'
                )
            )
            st.markdown(
                f'<div style="display:flex;flex-direction:column;align-items:center;gap:6px;background:#0F172A;border:1px solid #0284C7;'
                f'border-radius:10px;padding:8px;margin:2px 0;text-align:center;">'
                f'{img_box}'
                f'<div style="width:100%;display:flex;flex-direction:column;gap:2px;overflow:hidden;line-height:1.25;">'
                f'<span style="font-size:10.5px;color:#38BDF8;font-weight:700;">👁️ Vista previa · {safe_pbadge}</span>'
                f'<span style="font-size:12.5px;color:#F8FAFC;font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">{safe_pname}</span>'
                f'<span style="font-size:10px;color:#94A3B8;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">{safe_pfname}</span>'
                f'</div></div>',
                unsafe_allow_html=True,
            )
            st.button(
                "✅ Ya está cargada" if p_is_loaded else "➕ Seleccionar esta foto",
                key=f"v7_pick_prev_{p_kind}_{ck}",
                type="primary",
                use_container_width=True,
                on_click=_pick_catalog_photo_cb,
                args=(ck, p_kind, preview_target),
            )

        # Pre-cargar miniaturas ligeras (<= 6, 3 hilos, sin descarga de archivo completo) SOLO cuando el usuario busca activamente
        if q_clean and matches:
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
                            m["id"], m.get("thumbnailLink", ""), allow_full_fallback=False
                        ),
                        top_to_warm,
                    ):
                        pass

        shown_count = len(matches) if q_clean else total_in_cat
        st.caption(
            f"🔎 {shown_count} resultado{'s' if shown_count != 1 else ''}"
            + (f" para «{q_clean}»" if q_clean else " disponibles (escribe para filtrar o pulsa 👁️ / ➕)")
        )

        max_rows = 20 if q_clean else 12
        with st.container(height=270, border=True):
            if not matches:
                st.caption("No se encontraron fotos con ese nombre.")
            else:
                for idx_m, it in enumerate(matches[:max_rows]):
                    it_name = it.get("name", "Foto")
                    it_badge = it.get("badge", "📁 Foto")
                    it_kind = it.get("kind", "mueble")
                    is_loaded = (
                        it_name.strip().upper() in active_names_upper
                        or (it.get("filename", "").strip().upper() in active_names_upper)
                    )
                    row_thumb_src = _get_search_preview_src(it, max_dim=140, allow_network=False)
                    thumb_html = (
                        f'<img class="selected-photo-thumb" src="{row_thumb_src}" '
                        f'style="width:66px;height:66px;object-fit:cover;border-radius:6px;border:1px solid #334155;'
                        f'flex-shrink:0;transition:transform 0.18s ease;" />'
                        if row_thumb_src
                        else ""
                    )
                    safe_it_name = it_name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    safe_it_badge = it_badge.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    r_info, r_eye, r_btn = st.columns([2.3, 0.45, 0.95], gap="small", vertical_alignment="center")
                    with r_info:
                        status_icon = "✅ " if is_loaded else ""
                        st.markdown(
                            f'<div style="display:flex;align-items:center;gap:8px;padding:2px 0;overflow:hidden;">'
                            f'{thumb_html}'
                            f'<div style="font-size:11px;line-height:1.3;overflow:hidden;text-overflow:ellipsis;">'
                            f'<div style="color:#38BDF8;font-weight:700;font-size:10px;">{safe_it_badge}</div>'
                            f'<div style="color:{"#4ADE80" if is_loaded else "#F8FAFC"};font-weight:{"700" if is_loaded else "600"};'
                            f'overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">{status_icon}{safe_it_name}</div>'
                            f'</div></div>',
                            unsafe_allow_html=True,
                        )
                    with r_eye:
                        st.button(
                            "👁️",
                            key=f"v7_eye_{it_kind}_{idx_m}_{ck}",
                            help=f"Visualizar {it_name}",
                            use_container_width=True,
                            on_click=_preview_catalog_photo_cb,
                            args=(ck, it),
                        )
                    with r_btn:
                        st.button(
                            "✅ Lista" if is_loaded else "➕ Cargar",
                            key=f"v7_pick_{it_kind}_{idx_m}_{ck}",
                            use_container_width=True,
                            on_click=_pick_catalog_photo_cb,
                            args=(ck, it_kind, it),
                        )

        with st.expander("🔓 Permisos de carpetas (Cualquiera con el enlace)", expanded=False):
            p_chk, p_fix = st.columns(2, gap="small")
            with p_chk:
                if st.button("🔍 Revisar permisos", use_container_width=True, key=f"v7_perm_chk_{ck}"):
                    report = []
                    for fk in ("RENDER", "COTIZACION", "SM_MUEBLERIA"):
                        fid = _resolve_furniture_drive_id(fk)
                        lbl_f = _FURNITURE_FOLDER_SPECS[fk]["source"]
                        if not fid:
                            report.append(f"- **{lbl_f}**: ⚠️ Carpeta no encontrada en Drive")
                        else:
                            info = sheets_service.inspect_drive_item_permissions(fid)
                            report.append(f"- **{lbl_f}**: {info.get('summary', '⚠️')}")
                    st.session_state[f"v7_perm_report_{ck}"] = "\n".join(report)
            with p_fix:
                if st.button("🌐 Hacer públicas", use_container_width=True, type="primary", key=f"v7_perm_fix_{ck}"):
                    lines = []
                    for fk in ("RENDER", "COTIZACION", "SM_MUEBLERIA"):
                        fid = _resolve_furniture_drive_id(fk)
                        lbl_f = _FURNITURE_FOLDER_SPECS[fk]["source"]
                        if not fid:
                            lines.append(f"- **{lbl_f}**: ⚠️ No encontrada")
                            continue
                        r_fix = sheets_service.repair_folder_public_permissions(fid)
                        lines.append(
                            f"- **{lbl_f}**: {'🌐 Pública' if r_fix.get('folder_public') else '⚠️ ' + str(r_fix.get('folder_msg', ''))} "
                            f"({r_fix.get('updated', 0)} fotos actualizadas"
                            + (f", {r_fix.get('failed', 0)} con error)" if r_fix.get("failed") else ")")
                        )
                    st.session_state[f"v7_perm_report_{ck}"] = "\n".join(lines)
            if st.session_state.get(f"v7_perm_report_{ck}"):
                st.markdown(st.session_state[f"v7_perm_report_{ck}"])


def _clear_v7_form(ck: int) -> None:
    """Limpia fotos, SKU, notas y salida SIN cambiar el modo ni sub-opción activa."""
    clear_prefixes = (
        "v7_result",
        "v7_last_main_prompt",
        "v7_last_photo_stem",
        "v7_last_sku",
        "v7_notas_",
        "v7_sb_",
        "v7_up_",
        "v7_mueble_",
        "v7_batch_",
        "v7_clone_",
        "v7_ext2054_",
        "v7_picked_",
        "v7_preview_item_",
        "v7_apply_pick_",
        "v7_ign_up_",
        "v7_cur_up_sig_",
        "v7_pop_",
        "sku_",
        "field_",
    )
    for k in [k for k in list(st.session_state.keys()) if k.startswith(clear_prefixes)]:
        del st.session_state[k]
    st.session_state.clear_key_v7 = ck + 1
    st.rerun()


def _build_zip(res: Dict[str, Any], include_images: bool = False) -> bytes:
    buf = io.BytesIO()
    mueble_slug = res.get("mueble_name", "mueble")

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, it in enumerate(res.get("items", []), start=1):
            guide = it.get("attachment_guide") or []
            guide_txt = "\n".join(f"  - {g}" for g in guide) if guide else "  - Image 1: Foto del mueble"
            out_fname = it.get("output_filename") or (f"{mueble_slug}.png" if i == 1 else f"{mueble_slug}_{i}.png")
            out_stem = os.path.splitext(out_fname)[0]
            body = (
                f"=== NOMBRE EXACTO DE SALIDA ===\n  {out_fname}\n\n"
                f"=== ORDEN DE IMÁGENES ===\n{guide_txt}\n\n"
                f"--- GOOGLE AI STUDIO / GEMINI ---\n{it.get('google_ai_studio', '')}\n\n"
                f"--- CHATGPT ---\n{it.get('chatgpt_dalle3', '')}\n\n"
                f"--- MIDJOURNEY ---\n{it.get('midjourney_v6', '')}\n"
            )
            z.writestr(f"prompts/{out_stem}.txt", body)

            gen_photo = it.get("generated_photo")
            if isinstance(gen_photo, dict) and gen_photo.get("png"):
                z.writestr(f"fotos_generadas_2054/{out_fname}", gen_photo["png"])

        if res.get("master_ais"):
            z.writestr(
                f"prompts/00_{mueble_slug}_maestro.txt",
                res["master_ais"] + "\n\n====================\n\n" + res.get("master_dal", ""),
            )

        if include_images:
            seen_in = set()
            for idx, (fname, raw) in enumerate(res.get("ref_images", []), start=1):
                safe_name = os.path.basename(fname or f"ref_{idx}.jpg")
                if safe_name in seen_in:
                    base_s, ext_s = os.path.splitext(safe_name)
                    safe_name = f"{base_s}_{idx}{ext_s}"
                seen_in.add(safe_name)
                z.writestr(f"insumos/{safe_name}", raw)
    return buf.getvalue()


def _render_item(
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
            st.caption(f"🏷️ Foto final: **`{out_fname}`**")
        with cp_col:
            render_copy_button(
                os.path.splitext(out_fname)[0],
                label="📋 Copiar nombre",
                key=f"v7_cp_name_{idx}_{ck}_{gen_id}",
            )

    t_ais, t_dal, t_mj = st.tabs(["AI Studio", "ChatGPT", "Midjourney"])
    with t_ais:
        txt = item.get("google_ai_studio", "")
        render_copy_button(
            txt,
            label="📋 Copiar",
            key=f"v7_cp_ais_{idx}_{ck}_{gen_id}",
            extra_link_url="https://accounts.google.com/AccountChooser?continue=https://aistudio.google.com/",
            extra_link_label="⚡ AI Studio",
            photos=copy_photos,
        )
        st.text_area("Prompt", txt, height=165, key=f"v7_ais_{idx}_{ck}_{gen_id}", label_visibility="collapsed")
    with t_dal:
        txt = item.get("chatgpt_dalle3", "")
        render_copy_button(
            txt,
            label="📋 Copiar",
            key=f"v7_cp_dal_{idx}_{ck}_{gen_id}",
            extra_link_url="https://chatgpt.com/",
            extra_link_label="🤖 ChatGPT",
            photos=copy_photos,
        )
        st.text_area("Prompt", txt, height=165, key=f"v7_dal_{idx}_{ck}_{gen_id}", label_visibility="collapsed")
    with t_mj:
        txt = item.get("midjourney_v6", "")
        render_copy_button(txt, label="📋 Copiar", key=f"v7_cp_mj_{idx}_{ck}_{gen_id}", photos=copy_photos)
        st.text_area("Prompt", txt, height=115, key=f"v7_mj_{idx}_{ck}_{gen_id}", label_visibility="collapsed")


def render_prompt_studio_v7() -> None:
    if "clear_key_v7" not in st.session_state:
        st.session_state.clear_key_v7 = 0
    ck = st.session_state.clear_key_v7
    pending_photo = st.session_state.pop("_pending_prompt_photo", None)
    if isinstance(pending_photo, dict) and (pending_photo.get("id") or pending_photo.get("bytes")):
        p_kind = pending_photo.get("kind") if pending_photo.get("kind") in ("mueble", "fabric", "wood") else "mueble"
        _pick_catalog_photo_cb(ck, p_kind, pending_photo)
    inject_drag_only_uploader_guard()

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
.stButton > button p,
.stDownloadButton > button p,
div[data-testid="stPopover"] button p {
    white-space: normal !important;
    overflow: visible !important;
    text-overflow: unset !important;
    line-height: 1.2 !important;
    margin: 0 !important;
}
div[data-baseweb="select"] > div,
div[data-baseweb="input"] > div {
    min-height: 28px !important;
    height: 28px !important;
    font-size: 11px !important;
    padding-top: 0px !important;
    padding-bottom: 0px !important;
}
div[data-baseweb="select"] > div {
    padding-left: 5px !important;
    padding-right: 3px !important;
}
div[data-baseweb="select"] > div > div:first-child {
    padding-left: 2px !important;
    padding-right: 0px !important;
}
div[data-baseweb="select"] > div > div:last-child {
    padding-left: 0px !important;
    padding-right: 0px !important;
    width: 16px !important;
    min-width: 16px !important;
}
div[data-baseweb="select"] svg {
    width: 14px !important;
    height: 14px !important;
}
div[data-baseweb="select"] span,
input,
textarea {
    font-size: 11px !important;
}
section[data-testid="stFileUploaderDropzone"] {
    padding: 2px 3px !important;
    min-height: 30px !important;
    overflow: hidden !important;
    box-sizing: border-box !important;
}
section[data-testid="stFileUploaderDropzone"] svg,
section[data-testid="stFileUploaderDropzone"] small,
section[data-testid="stFileUploaderDropzone"] span[data-testid="stMarkdownContainer"],
div[data-testid="stFileUploaderDropzoneInstructions"] {
    display: none !important;
}
section[data-testid="stFileUploaderDropzone"] > span {
    width: 100% !important;
    min-width: 0 !important;
    display: flex !important;
}
section[data-testid="stFileUploaderDropzone"] button {
    font-size: 10.5px !important;
    min-height: 25px !important;
    height: auto !important;
    padding: 2px 4px !important;
    width: 100% !important;
    min-width: 0 !important;
    max-width: 100% !important;
    white-space: nowrap !important;
    overflow: hidden !important;
    box-sizing: border-box !important;
}
section[data-testid="stFileUploaderDropzone"] button span[data-testid="stIconMaterial"] {
    font-size: 13px !important;
    line-height: 1 !important;
}
div[data-testid="stHorizontalBlock"] {
    gap: 0.4rem !important;
}
div[data-testid="stVerticalBlock"] > div {
    gap: 0.25rem !important;
}
div[data-testid="stVerticalBlockBorderWrapper"] > div {
    padding: 6px 8px !important;
}
button[data-baseweb="tab"] {
    padding: 2px 8px !important;
    font-size: 11px !important;
    min-height: 26px !important;
}
div[data-testid="stPopover"] > div > button {
    border: 1px solid #0284C7 !important;
    background: linear-gradient(135deg, rgba(2,132,199,0.18), rgba(15,23,42,0.92)) !important;
    color: #7DD3FC !important;
}
div[data-testid="stPopover"] > div > button:hover {
    border-color: #38BDF8 !important;
    color: #FFFFFF !important;
}
div[data-baseweb="popover"] > div {
    min-width: min(330px, 92vw) !important;
    max-width: min(480px, 95vw) !important;
    background-color: #1E293B !important;
    border: 1px solid #0284C7 !important;
    border-radius: 10px !important;
    box-shadow: 0 14px 34px rgba(0, 0, 0, 0.7) !important;
}
.selected-photo-thumb:hover {
    transform: scale(1.18);
    z-index: 20;
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.65);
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

    # =====================================================================
    # ENCABEZADO DE 1 SOLA LÍNEA: MODO + SUB-OPCIÓN + SKU / MUEBLE / MEDIDAS
    # =====================================================================
    with st.container(border=True):
        mode_labels = list(MODES.values())
        if st.session_state.get("v7_keep_mode") not in mode_labels:
            st.session_state["v7_keep_mode"] = mode_labels[0]

        cur_mode_preview = next(
            (k for k, v in MODES.items() if v == st.session_state["v7_keep_mode"]),
            "catalogo",
        )
        needs_sub = cur_mode_preview in ("vista_suelta", "material", "entorno")

        if needs_sub:
            h_mode, h_sub, h_sku = st.columns([0.95, 0.95, 3.1], vertical_alignment="center")
        else:
            h_mode, h_sku = st.columns([1.1, 3.9], vertical_alignment="center")
            h_sub = None

        with h_mode:
            mode_label = st.selectbox(
                "Modo",
                mode_labels,
                key="v7_keep_mode",
                label_visibility="collapsed",
            )
            mode = next(k for k, v in MODES.items() if v == mode_label)

        vista_id = "vista_3_4_derecha"
        material_mode = "fabric_only"
        lugar_casa = "Automático"

        if h_sub is not None:
            with h_sub:
                if mode == "vista_suelta":
                    view_opts = {k: v["label"] for k, v in ALL_SINGLE_VIEWS.items()}
                    view_labels = list(view_opts.values())
                    if st.session_state.get("v7_keep_vista") not in view_labels:
                        st.session_state["v7_keep_vista"] = view_opts["vista_3_4_derecha"]
                    vsel = st.selectbox("Vista", view_labels, key="v7_keep_vista", label_visibility="collapsed")
                    vista_id = next(k for k, v in view_opts.items() if v == vsel)
                elif mode == "material":
                    mat_labels = list(MATERIAL_MODES.keys())
                    if st.session_state.get("v7_keep_matmode") not in mat_labels:
                        st.session_state["v7_keep_matmode"] = mat_labels[0]
                    msel = st.selectbox("Material", mat_labels, key="v7_keep_matmode", label_visibility="collapsed")
                    material_mode = MATERIAL_MODES[msel]
                elif mode == "entorno":
                    if st.session_state.get("v7_keep_room") not in ROOM_PRESETS:
                        st.session_state["v7_keep_room"] = ROOM_PRESETS[0]
                    lugar_casa = st.selectbox("Espacio", ROOM_PRESETS, key="v7_keep_room", label_visibility="collapsed")

        with h_sku:
            sku = render_sku_autofill_bar("v7", inline_header=True)
            sku_code = (sku.get("sku") or "").strip().upper()
            tipo = sku["tipo_mueble"]
            medidas_final = sku["medidas"]

    # =====================================================================
    # ÁREA PRINCIPAL: INSUMOS (RENDER · COTIZACIÓN · SM S MUEBLERÍA) | PROMPTS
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

    tick = int(st.session_state.get("v7_render_tick", 0))
    all_muebles_cat, all_telas_cat, all_maderas_cat = cargar_todo_catalogo_v7(tick)
    if not all_telas_cat and not st.session_state.get(f"v7_retried_telas_{tick}"):
        st.session_state[f"v7_retried_telas_{tick}"] = True
        cargar_todo_catalogo_v7.clear()
        all_muebles_cat, all_telas_cat, all_maderas_cat = cargar_todo_catalogo_v7(tick)

    col_work, col_out = st.columns([1.2, 1.3], gap="small")

    with col_work:
        with st.container(border=True):
            folder_labels = list(FURNITURE_FOLDER_CHOICES.keys())
            if st.session_state.get("v7_keep_folder") not in folder_labels:
                st.session_state["v7_keep_folder"] = folder_labels[0]

            c_dir, c_pop = st.columns([1.85, 1.95], gap="small", vertical_alignment="center")
            with c_dir:
                folder_label = st.selectbox(
                    "Carpeta de fotos",
                    folder_labels,
                    key="v7_keep_folder",
                    label_visibility="collapsed",
                )
                folder_key = FURNITURE_FOLDER_CHOICES[folder_label]

            if mode == "vistas_tela":
                st.caption("🖼️ Vistas")
                up_views = st.file_uploader(
                    "Vistas",
                    type=IMG_TYPES,
                    accept_multiple_files=True,
                    key=f"v7_batch_views_{ck}",
                    label_visibility="collapsed",
                )
                vb, vn = _read_files(up_views)
                batch_views_files = list(zip(vn, vb))
                fabric_bytes, fabric_name, fabric_source = _resolve_material_selector("fabric", ck, all_telas_cat)
            elif mode == "clonar_color":
                u1, u2 = st.columns(2, gap="small")
                with u1:
                    st.caption("🎨 Color base")
                    up_ref_color = st.file_uploader(
                        "Base",
                        type=IMG_TYPES,
                        accept_multiple_files=False,
                        key=f"v7_clone_ref_{ck}",
                        label_visibility="collapsed",
                    )
                    m_bytes, m_names = _read_files(up_ref_color)
                    m_source = "Upload" if m_bytes else ""
                with u2:
                    st.caption("🖼️ Vistas")
                    up_views = st.file_uploader(
                        "Objetivo",
                        type=IMG_TYPES,
                        accept_multiple_files=True,
                        key=f"v7_clone_targets_{ck}",
                        label_visibility="collapsed",
                    )
                    vb, vn = _read_files(up_views)
                    batch_views_files = list(zip(vn, vb))
            else:
                m_bytes, m_names, m_source = _resolve_mueble_selector(ck, folder_key, all_muebles_cat)
                _needs_fabric_v7 = (
                    mode in ("catalogo", "vista_suelta")
                    or (mode == "material" and material_mode in ("fabric_only", "dual"))
                )
                _needs_wood_v7 = (
                    mode in ("catalogo", "vista_suelta")
                    or (mode == "material" and material_mode in ("wood_only", "dual"))
                )
                if _needs_fabric_v7:
                    fabric_bytes, fabric_name, fabric_source = _resolve_material_selector("fabric", ck, all_telas_cat)
                if _needs_wood_v7:
                    wood_bytes, wood_name, wood_source = _resolve_material_selector("wood", ck, all_maderas_cat)

            loaded_entries: List[Dict[str, Any]] = []
            for nm, raw in zip(m_names, m_bytes):
                loaded_entries.append({
                    "kind": "mueble",
                    "name": nm,
                    "badge": f"🛋️ {m_source or 'Mueble'}",
                })
            if fabric_bytes:
                loaded_entries.append({
                    "kind": "fabric",
                    "name": fabric_name or "Tela",
                    "badge": f"🧵 {fabric_source or 'Tela'}",
                })
            if wood_bytes:
                loaded_entries.append({
                    "kind": "wood",
                    "name": wood_name or "Madera",
                    "badge": f"🪵 {wood_source or 'Madera'}",
                })
            for vn, _vb in batch_views_files:
                loaded_entries.append({
                    "kind": "mueble",
                    "name": vn,
                    "badge": "🖼️ Vista",
                })

            # Menú flotante con buscador por nombre y visualizador de fotos (+50% más grande)
            with c_pop:
                _render_floating_photo_menu(ck, loaded_entries, all_muebles_cat, all_telas_cat, all_maderas_cat)

            ref_bytes_v7: List[bytes] = []
            ref_names_v7: List[str] = []
            c_ref7_lbl, c_ref7_up = st.columns([1.25, 1.85], gap="small", vertical_alignment="center")
            with c_ref7_lbl:
                st.caption("🖼️ Referencias (ejemplos)")
            with c_ref7_up:
                up_refs_v7 = st.file_uploader(
                    "Referencias (solo ejemplos)",
                    type=IMG_TYPES,
                    accept_multiple_files=True,
                    key=f"v7_refs_{ck}",
                    label_visibility="collapsed",
                )
            if up_refs_v7:
                ref_bytes_v7, ref_names_v7 = _read_files(up_refs_v7)

            notas = st.text_input(
                "Notas",
                key=f"v7_notas_{ck}",
                placeholder="📝 Notas opcionales",
                label_visibility="collapsed",
            )

            # 3 BOTONES CON SENTIDO CLARO:
            # 1) Generar el modo elegido arriba | 2) 3/4 Izquierda contemplando prompt principal (2054) | 3) Borrar (sin mover el modo)
            b_go, b_34, b_clr = st.columns([1.15, 1.25, 0.95], gap="small")
            with b_go:
                go = st.button(
                    f"🚀 {mode_label}",
                    type="primary",
                    use_container_width=True,
                    key=f"v7_btn_go_{ck}",
                )
            with b_34:
                btn_34_izq = st.button(
                    "↙️ 3/4 Izquierda",
                    use_container_width=True,
                    key=f"v7_btn_34_{ck}",
                )
            with b_clr:
                if st.button(
                    "🗑️ Borrar",
                    use_container_width=True,
                    key="v7_btn_clear",
                ):
                    _clear_v7_form(ck)

            status_slot = st.empty()

            # Fotos seleccionadas (+50% más grandes: 120×120 px) en el MISMO orden Image 1, Image 2, Image 3 que el prompt
            thumbs = build_ordered_photo_thumbs_v7(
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
            )

            _render_mini_thumbs(thumbs, key_prefix=f"v7_{ck}")

        # ------------------------------------------------------------------ BOTÓN 2: 3/4 IZQUIERDA · CONTEMPLANDO PROMPT PRINCIPAL · 2054×2054
        if btn_34_izq:
            target_furn_bytes = m_bytes or ([batch_views_files[0][1]] if batch_views_files else [])
            target_furn_names = m_names or ([batch_views_files[0][0]] if batch_views_files else [])
            if not target_furn_bytes:
                status_slot.error("⚠️ Elige o sube la foto del mueble.")
            else:
                status_slot.info("⏳ Analizando foto y generando 3/4 Izquierda...")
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
                            notas.strip(),
                        ] if p
                    )
                    f_ana, w_ana, t_ana = ai_prompt_service_v7.analyze_all_parallel(
                        furniture_bytes=target_furn_bytes,
                        wood_bytes=wood_bytes,
                        wood_name=copied_wood_file or wood_name,
                        fabric_bytes=fabric_bytes,
                        fabric_name=copied_fabric_file or fabric_name,
                        notas_ia=notas_ia,
                    )
                    prev_main = st.session_state.get("v7_last_main_prompt") or {}
                    prev_main_txt = str(prev_main.get("prompt") or "") if isinstance(prev_main, dict) else ""
                    res = ai_prompt_service_v7.build_34_izquierda_2054_prompts(
                        furniture_name=name,
                        furniture_analysis=f_ana,
                        wood_analysis=w_ana,
                        fabric_analysis=t_ana,
                        notas_usuario=notas.strip(),
                        tipo_mueble=tipo,
                        medidas_texto=medidas_final,
                        wood_label=wood_name,
                        fabric_label=fabric_name,
                        furniture_filenames=copied_furn_files,
                        wood_filename=copied_wood_file,
                        fabric_filename=copied_fabric_file,
                        active_mode=mode,
                        material_mode=material_mode,
                        lugar_casa=lugar_casa,
                        main_prompt_context=prev_main_txt,
                    )

                    ref_imgs = [
                        (fn, prepare_exact_copy_image_bytes(raw)[0])
                        for fn, raw in zip(copied_furn_files, target_furn_bytes)
                    ]
                    if wood_bytes:
                        ref_imgs.append((copied_wood_file, prepare_exact_copy_image_bytes(wood_bytes)[0]))
                    if fabric_bytes:
                        ref_imgs.append((copied_fabric_file, prepare_exact_copy_image_bytes(fabric_bytes)[0]))

                    gen_key = f"v7_gen_id_{ck}"
                    gen_id = int(st.session_state.get(gen_key, 0)) + 1
                    st.session_state[gen_key] = gen_id
                    res["gen_id"] = gen_id
                    res["mueble_name"] = name
                    res["ref_images"] = ref_imgs
                    st.session_state["v7_last_photo_stem"] = name
                    if sku_code:
                        st.session_state["v7_last_sku"] = sku_code
                    st.session_state["v7_result"] = res
                    status_slot.empty()
                    st.toast(f"✅ Prompt 3/4 Izquierda listo: {name}")
                except Exception as e:  # noqa: BLE001
                    status_slot.error(f"❌ {e}")

        # ------------------------------------------------------------------ BOTÓN 1: GENERAR MODO SELECCIONADO
        if go:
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

            if err:
                status_slot.error(err)
            else:
                status_slot.info(f"⏳ Analizando foto y generando {mode_label}...")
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
                            notas.strip(),
                        ] if p
                    )
                    skip_f = mode in ("vistas_tela", "clonar_color")
                    f_ana, w_ana, t_ana = ai_prompt_service_v7.analyze_all_parallel(
                        furniture_bytes=eff_m_bytes,
                        wood_bytes=eff_wood_bytes,
                        wood_name=copied_wood_file or eff_wood_name,
                        fabric_bytes=eff_fabric_bytes,
                        fabric_name=copied_fabric_file or eff_fabric_name,
                        notas_ia=notas_ia,
                        skip_furniture=skip_f,
                    )
                    if hd_swatch_hint:
                        f_ana["is_material_swatch"] = True
                    batch_ref = fabric_bytes if mode == "vistas_tela" else (eff_m_bytes[0] if mode == "clonar_color" else None)
                    batch_ref_fname = (
                        copied_fabric_file
                        if mode == "vistas_tela"
                        else (copied_furn_files[0] if (mode == "clonar_color" and copied_furn_files) else "")
                    )

                    res = ai_prompt_service_v7.build_prompts(
                        mode=mode,
                        furniture_name=name,
                        furniture_analysis=f_ana,
                        wood_analysis=w_ana,
                        fabric_analysis=t_ana,
                        notas_usuario=notas.strip(),
                        tipo_mueble=eff_tipo,
                        medidas_texto=medidas_final,
                        lugar_casa=lugar_casa,
                        vista_id=vista_id,
                        material_mode=material_mode,
                        wood_label=eff_wood_name,
                        fabric_label=eff_fabric_name,
                        white_bg_enabled=(not bool(hd_swatch_hint)),
                        classic_numbering=False,
                        batch_ref_bytes=batch_ref,
                        batch_views=copied_batch_views,
                        furniture_filenames=copied_furn_files,
                        wood_filename=copied_wood_file,
                        fabric_filename=copied_fabric_file,
                        batch_ref_filename=batch_ref_fname,
                    )

                    ref_imgs = [
                        (fn, prepare_exact_copy_image_bytes(raw)[0])
                        for fn, raw in zip(copied_furn_files, eff_m_bytes)
                    ]
                    if eff_wood_bytes:
                        ref_imgs.append((copied_wood_file, prepare_exact_copy_image_bytes(eff_wood_bytes)[0]))
                    if eff_fabric_bytes:
                        ref_imgs.append((copied_fabric_file, prepare_exact_copy_image_bytes(eff_fabric_bytes)[0]))
                    for vn, vb in copied_batch_views:
                        ref_imgs.append((vn, prepare_exact_copy_image_bytes(vb)[0]))

                    gen_key = f"v7_gen_id_{ck}"
                    gen_id = int(st.session_state.get(gen_key, 0)) + 1
                    st.session_state[gen_key] = gen_id
                    res["gen_id"] = gen_id
                    res["mueble_name"] = name
                    res["ref_images"] = ref_imgs
                    st.session_state["v7_last_photo_stem"] = name
                    if sku_code:
                        st.session_state["v7_last_sku"] = sku_code
                    first_main_p = (res.get("items") or [{}])[0].get("google_ai_studio") or res.get("master_ais") or ""
                    st.session_state["v7_last_main_prompt"] = {
                        "mode": mode,
                        "furniture_name": name,
                        "prompt": first_main_p,
                    }
                    st.session_state["v7_result"] = res
                    status_slot.empty()
                    st.toast(f"✅ Prompts listos ({mode_label}): {name}")
                except Exception as e:  # noqa: BLE001
                    status_slot.error(f"❌ {e}")

    # =====================================================================
    # COLUMNA DERECHA: SALIDA DE PROMPTS + ESCALADOR 2054×2054 + ZIP + ALTA
    # =====================================================================
    with col_out:
        with st.container(border=True):
            res = st.session_state.get("v7_result")
            if not res:
                st.caption(
                    f"👈 Elige carpeta (**RENDER**, **Cotización** o **SM S Mueblería**) o abre **🔍 Buscar foto**, "
                    f"copia la imagen original con **🖼️ Copiar foto** y pulsa **🚀 {mode_label}** o **↙️ 3/4 Izquierda**."
                )
                return

            gen_id = int(res.get("gen_id", 0))
            mueble_slug = res.get("mueble_name", "mueble")

            h_name, h_2054, h_zip, h_alta = st.columns([1.35, 0.85, 0.72, 0.78], gap="small", vertical_alignment="center")
            with h_name:
                st.markdown(f"**{mueble_slug}**")
            with h_2054:
                with st.popover("📐 2054px", use_container_width=True):
                    ext_up = st.file_uploader(
                        "2054",
                        type=IMG_TYPES,
                        key=f"v7_ext2054_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )
                    if ext_up:
                        try:
                            fmt_img = ai_prompt_service_v7.format_image_2054_white(ext_up.getvalue(), target_px=2054)
                            st.download_button(
                                f"💾 {mueble_slug}.png",
                                data=fmt_img["png"],
                                file_name=f"{mueble_slug}.png",
                                mime="image/png",
                                use_container_width=True,
                                key=f"v7_ext_png_{ck}_{gen_id}",
                            )
                            st.download_button(
                                f"💾 {mueble_slug}.jpg",
                                data=fmt_img["jpg"],
                                file_name=f"{mueble_slug}.jpg",
                                mime="image/jpeg",
                                use_container_width=True,
                                key=f"v7_ext_jpg_{ck}_{gen_id}",
                            )
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"❌ No se pudo convertir la imagen a 2054×2054: {exc}")
            with h_zip:
                if "_zip_bytes_cache" not in res:
                    res["_zip_bytes_cache"] = _build_zip(res, include_images=True)
                st.download_button(
                    "📦 ZIP",
                    data=res["_zip_bytes_cache"],
                    file_name=f"{mueble_slug}.zip",
                    mime="application/zip",
                    use_container_width=True,
                    key=f"v7_dl_{ck}_{gen_id}",
                )
            with h_alta:
                if st.button(
                    "🚀 Subir",
                    use_container_width=True,
                    key=f"v7_goto_alta_{ck}_{gen_id}",
                    help="Ir directo a Alta de Fotos con este mismo nombre",
                ):
                    st.session_state["v7_last_photo_stem"] = mueble_slug
                    st.session_state["_pending_active_app"] = "🚀 Alta de Fotos"
                    st.rerun()

            copy_photos_v7: List[Tuple[str, bytes]] = []
            for _nm, _raw in zip(m_names, m_bytes):
                copy_photos_v7.append((_nm, _raw))
            if fabric_bytes:
                copy_photos_v7.append((fabric_name or "Tela.jpg", fabric_bytes))
            if wood_bytes:
                copy_photos_v7.append((wood_name or "Madera.jpg", wood_bytes))
            for _vn, _vb in batch_views_files:
                copy_photos_v7.append((_vn, _vb))
            for _rn, _rb in zip(ref_names_v7, ref_bytes_v7):
                copy_photos_v7.append((f"Ejemplo_{_rn}", _rb))

            items = res.get("items", [])
            for _it in items:
                apply_integrated_prompt_fields(
                    _it,
                    ("google_ai_studio", "chatgpt_dalle3", "midjourney_v6"),
                    user_comment=notas.strip(),
                    reference_names=ref_names_v7,
                )

            if len(items) > 1:
                tabs = st.tabs([f"{i['icon']} {i['short_name']}" for i in items])
                for idx, (tab, item) in enumerate(zip(tabs, items)):
                    with tab:
                        _render_item(item, idx, ck, gen_id, copy_photos=copy_photos_v7)
            elif items:
                _render_item(items[0], 0, ck, gen_id, copy_photos=copy_photos_v7)
