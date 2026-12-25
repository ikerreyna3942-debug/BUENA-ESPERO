import base64
import math
import os
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from modules.ui_helpers import build_resilient_photo_img_html, make_thumbnail_bytes
from services.sheets_service import (
    FOTOS_BASE_DRIVE_ID,
    FOTOS_FINAL_DRIVE_ID,
    FOTOS_ODOO_TELAS_ID,
    MADERAS_DRIVE_ID,
    RENDER_DRIVE_ID,
    TELAS_DRIVE_ID,
    determinar_subcarpeta_destino_mueble,
    sheets_service,
)

MODE_EDIT = "✏️ Editar Producto"
MODE_CREATE = "➕ Nuevo Producto / SKU"
ODOO_MODES = [MODE_EDIT, MODE_CREATE]

ODOO_FILTERS = ["Pendientes", "Todos", "Con Fotos", "Sin Medidas"]

RESIZE_OPTIONS = [2054, 1254, 0]
RESIZE_LABELS = {
    2054: "📐 2054×2054 #FFFFFF (Estándar)",
    1254: "📐 1254×1254 #FFFFFF",
    0: "🖼️ Original (sin redimensionar)",
}

SPEC_UPLOAD_TYPES = ["pdf", "png", "jpg", "jpeg", "webp"]
PHOTO_UPLOAD_TYPES = ["png", "jpg", "jpeg", "webp", "bmp", "heic", "tiff", "jfif"]

_SLOT_SPECS = (
    ("mueble", "MUEBLE", "🪑 1. Mueble (AA / AC)"),
    ("tela", "TELA", "🧵 2. Tela (AD / AF)"),
    ("madera", "MADERA", "🪵 3. Madera (AG / AI)"),
    ("swatch", "SWATCH", "🎨 4. Swatch (AJ / AL)"),
)

_EMPTY_DIAM_RE = re.compile(r"^(?:n/a|n/d|0(?:[.,]0+)?)$", re.IGNORECASE)


def _fold_search_text(text: Any) -> str:
    """Normaliza texto para búsqueda sin sensibilidad a acentos ni mayúsculas."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def calc_m3(frente: Any, fondo: Any, alto: Any) -> str:
    """Calcula volumen en m³ a partir de medidas en cm con 4 decimales exactos."""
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


def format_medidas_concat(
    frente: Any,
    fondo: Any,
    alto: Any,
    diametro: Any,
    fallback: str = "",
) -> str:
    """Formatea la cadena de medidas concatenadas solo para visualización en vivo."""
    diam = str(diametro or "").strip()
    if diam and not _EMPTY_DIAM_RE.match(diam):
        return f"{diam} CM DIAM"
    dims = [str(v or "").strip() for v in (frente, fondo, alto)]
    non_empty = [d for d in dims if d]
    if non_empty:
        return "X".join(non_empty) + " CM"
    return str(fallback or "").strip()


def _product_has_photos(product: Dict[str, Any]) -> bool:
    if "tiene_fotos" in product and isinstance(product["tiene_fotos"], bool):
        return product["tiene_fotos"]
    fotos = product.get("fotos") or {}
    return bool(
        str(fotos.get("mueble_link") or "").strip()
        or str(fotos.get("tela_link") or "").strip()
        or str(fotos.get("madera_link") or "").strip()
        or str(fotos.get("swatch_link") or "").strip()
        or str(fotos.get("mueble_nombre") or "").strip()
    )


def _product_missing_measures(product: Dict[str, Any]) -> bool:
    se = product.get("sin_empaque") or {}
    frente = str(se.get("frente") or "").strip()
    diam = str(se.get("diametro") or "").strip()
    has_diam = bool(diam and not _EMPTY_DIAM_RE.match(diam))
    return not frente and not has_diam


def compute_catalog_kpis(products: List[Dict[str, Any]]) -> Dict[str, int]:
    """Calcula KPIs del catálogo DATOS GENERAL."""
    items = products or []
    total = len(items)
    con_fotos = sum(1 for p in items if _product_has_photos(p))
    sin_fotos = total - con_fotos
    sin_medidas = sum(1 for p in items if _product_missing_measures(p))
    return {
        "total": total,
        "pendientes": sin_fotos,
        "completos": con_fotos,
        "con_fotos": con_fotos,
        "sin_fotos": sin_fotos,
        "sin_medidas": sin_medidas,
    }


def filter_catalog_products(
    products: List[Dict[str, Any]],
    filter_mode: str = "Pendientes",
    query: str = "",
) -> List[Dict[str, Any]]:
    """Filtra productos por modo KPI y búsqueda multi-término sobre SKU, nombres, modelo, proveedor y fila."""
    mode_norm = str(filter_mode or "Pendientes").strip().lower()
    if mode_norm in ("pendientes", "sin fotos", "pending", "sin_fotos"):
        base = [p for p in (products or []) if not _product_has_photos(p)]
    elif mode_norm in ("con fotos", "completos", "done", "con_fotos"):
        base = [p for p in (products or []) if _product_has_photos(p)]
    elif mode_norm in ("sin medidas", "nomeas", "sin_medidas"):
        base = [p for p in (products or []) if _product_missing_measures(p)]
    else:
        base = list(products or [])

    terms = [t for t in _fold_search_text(query).strip().split() if t]
    if not terms:
        return base

    matched: List[Dict[str, Any]] = []
    for p in base:
        haystack = _fold_search_text(" ".join([
            str(p.get("sku") or ""),
            str(p.get("nombre_viejo") or ""),
            str(p.get("nombre_nuevo") or ""),
            str(p.get("modelo") or ""),
            str(p.get("proveedor") or ""),
            str(p.get("fila") or ""),
        ]))
        if all(term in haystack for term in terms):
            matched.append(p)
    return matched


def _empty_draft() -> Dict[str, Any]:
    return {
        "fila": None,
        "sku": "",
        "nombre_viejo": "",
        "proveedor": "",
        "medidas_sheet": "",
        "categoria": "",
        "modelo": "",
        "tipo_mueble": "",
        "nombre_nuevo": "",
        "bultos": "1 BULTO",
        "auto_m3": False,
        "sin_empaque": {
            "frente": "",
            "fondo": "",
            "alto": "",
            "diametro": "n/A",
            "piso_asiento": "",
            "peso_kg": "",
            "metro_3": "",
        },
        "con_empaque": {
            "frente": "",
            "fondo": "",
            "alto": "",
            "peso_kg": "",
            "metro_cubico": "",
        },
        "fotos": {
            "mueble_nombre": "",
            "mueble_link": "",
            "tela_nombre": "",
            "tela_link": "",
            "madera_nombre": "",
            "madera_link": "",
            "swatch_nombre": "",
            "swatch_link": "",
        },
    }


def _draft_from_product(product: Dict[str, Any]) -> Dict[str, Any]:
    se = product.get("sin_empaque") or {}
    ce = product.get("con_empaque") or {}
    fotos = product.get("fotos") or {}
    return {
        "fila": product.get("fila"),
        "sku": str(product.get("sku") or "").strip(),
        "nombre_viejo": str(product.get("nombre_viejo") or "").strip(),
        "proveedor": str(product.get("proveedor") or "").strip(),
        "medidas_sheet": str(product.get("medidas_sheet") or "").strip(),
        "categoria": str(product.get("categoria") or "").strip(),
        "modelo": str(product.get("modelo") or "").strip(),
        "tipo_mueble": str(product.get("tipo_mueble") or "").strip(),
        "nombre_nuevo": str(product.get("nombre_nuevo") or "").strip(),
        "bultos": str(product.get("bultos") or "").strip() or "1 BULTO",
        "auto_m3": False,
        "sin_empaque": {
            "frente": str(se.get("frente") or "").strip(),
            "fondo": str(se.get("fondo") or "").strip(),
            "alto": str(se.get("alto") or "").strip(),
            "diametro": str(se.get("diametro") or "").strip() or "n/A",
            "piso_asiento": str(se.get("piso_asiento") or "").strip(),
            "peso_kg": str(se.get("peso_kg") or "").strip(),
            "metro_3": str(se.get("metro_3") or "").strip(),
        },
        "con_empaque": {
            "frente": str(ce.get("frente") or "").strip(),
            "fondo": str(ce.get("fondo") or "").strip(),
            "alto": str(ce.get("alto") or "").strip(),
            "peso_kg": str(ce.get("peso_kg") or "").strip(),
            "metro_cubico": str(ce.get("metro_cubico") or "").strip(),
        },
        "fotos": {
            "mueble_nombre": str(fotos.get("mueble_nombre") or "").strip(),
            "mueble_link": str(fotos.get("mueble_link") or "").strip(),
            "tela_nombre": str(fotos.get("tela_nombre") or "").strip(),
            "tela_link": str(fotos.get("tela_link") or "").strip(),
            "madera_nombre": str(fotos.get("madera_nombre") or "").strip(),
            "madera_link": str(fotos.get("madera_link") or "").strip(),
            "swatch_nombre": str(fotos.get("swatch_nombre") or "").strip(),
            "swatch_link": str(fotos.get("swatch_link") or "").strip(),
        },
    }


def _clear_odoo_form(tick_key: str = "odoo_cat_clear_tick") -> None:
    """
    Limpia el borrador, archivos cargados, selecciones de foto y vista previa del extractor IA
    SIN cambiar ni reiniciar el modo activo (`unified_active_app`, `odoo_cat_mode`),
    el filtro (`odoo_cat_filter`) ni la opción de redimensionado (`odoo_cat_resize_px`).
    """
    preserved_keys = {
        "unified_active_app",
        "odoo_cat_filter",
        "odoo_cat_mode",
        "odoo_cat_resize_px",
        "odoo_cat_products",
        "odoo_cat_staging_id",
        tick_key,
    }
    to_remove = [
        k for k in list(st.session_state.keys())
        if k.startswith("odoo_cat_") and k not in preserved_keys
    ]
    for k in to_remove:
        st.session_state.pop(k, None)
    st.session_state[tick_key] = int(st.session_state.get(tick_key, 0)) + 1
    if hasattr(st, "rerun"):
        st.rerun()


def _merge_extracted_into_draft(base_draft: Dict[str, Any], extracted: Dict[str, Any], *, is_create: bool) -> Dict[str, Any]:
    merged = {
        **base_draft,
        "sin_empaque": dict(base_draft.get("sin_empaque") or {}),
        "con_empaque": dict(base_draft.get("con_empaque") or {}),
        "fotos": dict(base_draft.get("fotos") or {}),
        "auto_m3": True,
    }
    if is_create and str(extracted.get("sku") or "").strip():
        merged["sku"] = str(extracted["sku"]).strip()
    for fld in ("categoria", "tipo_mueble", "modelo", "nombre_nuevo", "bultos"):
        val = str(extracted.get(fld) or "").strip()
        if val:
            merged[fld] = val
    ext_se = extracted.get("sin_empaque") or {}
    for fld in ("frente", "fondo", "alto", "diametro", "piso_asiento", "peso_kg", "metro_3"):
        val = str(ext_se.get(fld) or "").strip()
        if val:
            merged["sin_empaque"][fld] = val
    ext_ce = extracted.get("con_empaque") or {}
    for fld in ("frente", "fondo", "alto", "peso_kg", "metro_cubico"):
        val = str(ext_ce.get(fld) or "").strip()
        if val:
            merged["con_empaque"][fld] = val

    auto_se = calc_m3(
        merged["sin_empaque"].get("frente"),
        merged["sin_empaque"].get("fondo"),
        merged["sin_empaque"].get("alto"),
    )
    if auto_se:
        merged["sin_empaque"]["metro_3"] = auto_se
    auto_ce = calc_m3(
        merged["con_empaque"].get("frente"),
        merged["con_empaque"].get("fondo"),
        merged["con_empaque"].get("alto"),
    )
    if auto_ce:
        merged["con_empaque"]["metro_cubico"] = auto_ce
    return merged


def _pool_options_for_slot(slot_key: str, staging_id: str) -> Dict[str, Tuple[str, bool]]:
    """Devuelve {etiqueta_pool: (folder_id, already_in_final)} para cada slot de foto."""
    if slot_key == "mueble":
        staging_lbl = "📥 Buzón / Staging" if staging_id != RENDER_DRIVE_ID else "📥 Buzón (usa RENDER)"
        return {
            "📁 fotos odoo (Final)": (FOTOS_FINAL_DRIVE_ID, True),
            "📁 FOTOS BASE": (FOTOS_BASE_DRIVE_ID, False),
            staging_lbl: (staging_id, False),
            "📁 RENDER": (RENDER_DRIVE_ID, False),
        }
    if slot_key == "tela":
        return {"🧵 TELAS": (TELAS_DRIVE_ID, False)}
    if slot_key == "madera":
        return {"🪵 MADERAS": (MADERAS_DRIVE_ID, False)}
    return {"🎨 FOTOS TELAS (Swatch)": (FOTOS_ODOO_TELAS_ID, False)}


def _list_drive_pool_images(folder_id: str) -> List[Dict[str, Any]]:
    cache_key = f"odoo_cat_pool_files_{folder_id}"
    cached = st.session_state.get(cache_key)
    if isinstance(cached, list):
        return cached
    try:
        catalog_map = sheets_service.get_multiple_drive_folders_files(
            {"pool": folder_id}, recursive=True, max_depth=3, ttl=900
        )
        raw_items = catalog_map.get("pool") or []
    except Exception:
        raw_items = []
    if not raw_items:
        try:
            raw_items = [
                it for it in sheets_service.list_shared_staging_files(folder_id=folder_id, max_files=120)
                if it.get("kind") == "image"
            ]
        except Exception:
            raw_items = []
    st.session_state[cache_key] = raw_items
    return raw_items


def _product_option_label(item: Dict[str, Any]) -> str:
    fila = item.get("fila", "")
    sku = str(item.get("sku") or "").strip()
    nom = str(item.get("nombre_viejo") or item.get("nombre_nuevo") or "").strip()
    return f"Fila {fila} | {sku} | {nom}"


def render_odoo_catalog() -> None:
    """Interfaz nativa compacta de Alta de Odoo (DATOS GENERAL + Nuevo SKU + 4 Fotos + Extractor IA)."""
    if "odoo_cat_clear_tick" not in st.session_state:
        st.session_state["odoo_cat_clear_tick"] = 0
    tk = int(st.session_state["odoo_cat_clear_tick"])

    if st.session_state.get("odoo_cat_mode") not in ODOO_MODES:
        st.session_state["odoo_cat_mode"] = MODE_EDIT
    if st.session_state.get("odoo_cat_filter") not in ODOO_FILTERS:
        st.session_state["odoo_cat_filter"] = "Pendientes"
    if st.session_state.get("odoo_cat_resize_px") not in RESIZE_OPTIONS:
        st.session_state["odoo_cat_resize_px"] = 2054

    if "odoo_cat_staging_id" not in st.session_state:
        st.session_state["odoo_cat_staging_id"] = sheets_service.resolve_active_staging_folder_id()
    staging_id = str(st.session_state["odoo_cat_staging_id"] or RENDER_DRIVE_ID)

    # Cargar catálogo (con refresh bajo demanda)
    force_load = bool(st.session_state.pop("odoo_cat_force_refresh", False))
    if force_load or "odoo_cat_products" not in st.session_state:
        products = sheets_service.get_pending_products(force_refresh=force_load)
        st.session_state["odoo_cat_products"] = products
    else:
        products = st.session_state.get("odoo_cat_products") or []

    kpis = compute_catalog_kpis(products)

    # 1. Barra compacta de KPIs + Actualizar
    with st.container(border=True):
        k1, k2, k3, k4, k_ref = st.columns([1.0, 1.1, 1.0, 1.1, 0.85], gap="small", vertical_alignment="center")
        with k1:
            st.markdown(f"**📦 Total:** `{kpis['total']}`")
        with k2:
            st.markdown(f"**🔴 Pendientes:** `{kpis['pendientes']}`")
        with k3:
            st.markdown(f"**🟢 Con Fotos:** `{kpis['con_fotos']}`")
        with k4:
            st.markdown(f"**📐 Sin Medidas:** `{kpis['sin_medidas']}`")
        with k_ref:
            if st.button("🔄 Actualizar", use_container_width=True, key=f"odoo_cat_refresh_{tk}"):
                st.session_state["odoo_cat_staging_id"] = sheets_service.resolve_active_staging_folder_id()
                st.session_state["odoo_cat_force_refresh"] = True
                st.session_state.pop("odoo_cat_draft_sig", None)
                for pk in [k for k in list(st.session_state.keys()) if k.startswith("odoo_cat_pool_files_")]:
                    st.session_state.pop(pk, None)
                st.rerun()

    # 2. Barra de Modo, Filtro y Búsqueda
    with st.container(border=True):
        c_mode, c_flt, c_q = st.columns([1.15, 0.95, 1.9], gap="small", vertical_alignment="center")
        with c_mode:
            active_mode = st.selectbox(
                "Modo Alta Odoo",
                ODOO_MODES,
                key="odoo_cat_mode",
                label_visibility="collapsed",
            )
        with c_flt:
            active_filter = st.selectbox(
                "Filtro",
                ODOO_FILTERS,
                key="odoo_cat_filter",
                label_visibility="collapsed",
            )
        with c_q:
            search_query = st.text_input(
                "Buscar producto",
                placeholder="Buscar SKU, nombre, modelo, proveedor o fila...",
                key=f"odoo_cat_search_{tk}",
                label_visibility="collapsed",
            )

        is_create = active_mode == MODE_CREATE
        selected_product: Optional[Dict[str, Any]] = None
        if not is_create:
            filtered = filter_catalog_products(products, filter_mode=active_filter, query=search_query)
            if not filtered:
                st.info("No hay productos que coincidan con el filtro/búsqueda actual.")
            else:
                labels = [_product_option_label(p) for p in filtered]
                sel_idx = st.selectbox(
                    "Producto",
                    range(len(filtered)),
                    format_func=lambda idx: labels[idx],
                    key=f"odoo_cat_sel_idx_{tk}",
                    label_visibility="collapsed",
                )
                if sel_idx is not None and 0 <= int(sel_idx) < len(filtered):
                    selected_product = filtered[int(sel_idx)]

    # Determinar identificador del contexto actual para poblar el borrador sin mutar widgets activos
    context_sig = "CREATE" if is_create else f"FILA_{selected_product.get('fila') if selected_product else 'NONE'}"
    pending_draft = st.session_state.pop("odoo_cat_pending_draft", None)
    if isinstance(pending_draft, dict):
        st.session_state["odoo_cat_draft"] = pending_draft
        st.session_state["odoo_cat_draft_sig"] = context_sig
        st.session_state["odoo_cat_form_rev"] = int(st.session_state.get("odoo_cat_form_rev", 0)) + 1
    elif force_load or st.session_state.get("odoo_cat_draft_sig") != context_sig or "odoo_cat_draft" not in st.session_state:
        st.session_state["odoo_cat_draft"] = (
            _empty_draft() if (is_create or selected_product is None) else _draft_from_product(selected_product)
        )
        st.session_state["odoo_cat_draft_sig"] = context_sig
        st.session_state["odoo_cat_form_rev"] = int(st.session_state.get("odoo_cat_form_rev", 0)) + 1

    draft: Dict[str, Any] = st.session_state["odoo_cat_draft"]
    rev = int(st.session_state.get("odoo_cat_form_rev", 0))
    fk = f"{tk}_{rev}"

    # 3. Extractor IA de Ficha Técnica (Gemini 2.5 Flash)
    with st.expander("🤖 Extractor IA de Ficha Técnica (PDF / Imagen → Medidas, Peso, Categoría)", expanded=False):
        ec1, ec2, ec3 = st.columns([1.4, 1.4, 0.9], gap="small", vertical_alignment="center")
        with ec1:
            spec_file = st.file_uploader(
                "Ficha técnica PDF o imagen",
                type=SPEC_UPLOAD_TYPES,
                accept_multiple_files=False,
                key=f"odoo_cat_spec_file_{tk}",
                label_visibility="collapsed",
            )
        with ec2:
            spec_notes = st.text_input(
                "Notas para extracción IA",
                placeholder="Notas opcionales (ej. 'usar versión 3 plazas')...",
                key=f"odoo_cat_spec_notes_{tk}",
                label_visibility="collapsed",
            )
        with ec3:
            run_extract = st.button(
                "🤖 Extraer Ficha IA",
                use_container_width=True,
                key=f"odoo_cat_spec_btn_{tk}",
                disabled=(spec_file is None),
            )

        if run_extract and spec_file is not None:
            raw_spec_bytes = spec_file.getvalue()
            spec_mime = getattr(spec_file, "type", "") or ""
            with st.spinner("Analizando ficha técnica con Gemini..."):
                ext_res = sheets_service.extract_document_specs_ia(
                    file_bytes=raw_spec_bytes,
                    mime_type=spec_mime,
                    filename=getattr(spec_file, "name", ""),
                    extra_notes=spec_notes,
                )
            st.session_state["odoo_cat_last_extract"] = ext_res
            st.session_state["odoo_cat_extract_applied"] = False
            if not ext_res.get("ok"):
                st.error(f"⚠️ {ext_res.get('error', 'No se pudo extraer la ficha técnica.')}")

        last_ext = st.session_state.get("odoo_cat_last_extract")
        if isinstance(last_ext, dict) and last_ext.get("ok"):
            ext_data = last_ext.get("data") or {}
            ext_se = ext_data.get("sin_empaque") or {}
            ext_ce = ext_data.get("con_empaque") or {}
            notas_mat = str(last_ext.get("materiales_notas") or "").strip()
            used_m = str(last_ext.get("model") or "gemini-2.5-flash")

            preview_parts: List[str] = []
            for lbl, val in (
                ("SKU", ext_data.get("sku")),
                ("Cat", ext_data.get("categoria")),
                ("Tipo", ext_data.get("tipo_mueble")),
                ("Modelo", ext_data.get("modelo")),
                ("Nombre", ext_data.get("nombre_nuevo")),
                ("Bultos", ext_data.get("bultos")),
            ):
                if str(val or "").strip():
                    preview_parts.append(f"**{lbl}:** `{val}`")
            se_str = format_medidas_concat(
                ext_se.get("frente"), ext_se.get("fondo"), ext_se.get("alto"), ext_se.get("diametro")
            )
            if se_str:
                preview_parts.append(f"**Sin Emp:** `{se_str}`" + (f" (`{ext_se.get('metro_3')} m³`)" if ext_se.get("metro_3") else ""))
            ce_str = format_medidas_concat(
                ext_ce.get("frente"), ext_ce.get("fondo"), ext_ce.get("alto"), ""
            )
            if ce_str:
                preview_parts.append(f"**Con Emp:** `{ce_str}`" + (f" (`{ext_ce.get('metro_cubico')} m³`)" if ext_ce.get("metro_cubico") else ""))

            st.caption(f"Vista previa extraída ({used_m}): " + (" · ".join(preview_parts) if preview_parts else "Sin campos detectados"))
            if notas_mat:
                st.caption(f"📝 Notas de materiales detectadas: {notas_mat}")

            if st.button("✅ Aplicar al formulario", type="primary", use_container_width=True, key=f"odoo_cat_spec_apply_{tk}"):
                updated_draft = _merge_extracted_into_draft(
                    draft, ext_data, is_create=is_create
                )
                st.session_state["odoo_cat_pending_draft"] = updated_draft
                st.session_state["odoo_cat_extract_applied"] = True
                st.rerun()

            if st.session_state.get("odoo_cat_extract_applied"):
                st.success(f"✅ Ficha aplicada al formulario ({used_m}). Auto m³ activado.")

    if not is_create and selected_product is None:
        return

    # 4. Editor Completo DATOS GENERAL
    se_d = draft.get("sin_empaque") or {}
    ce_d = draft.get("con_empaque") or {}
    fotos_d = draft.get("fotos") or {}

    with st.container(border=True):
        # Encabezado de metadatos de solo lectura + SKU
        m1, m2, m3 = st.columns([1.0, 1.35, 1.35], gap="small", vertical_alignment="center")
        with m1:
            if is_create:
                sku_input = st.text_input(
                    "SKU Nuevo (Col A)",
                    value=str(draft.get("sku") or ""),
                    placeholder="Ej. SOF-2026-001",
                    key=f"odoo_cat_sku_{fk}",
                )
            else:
                sku_input = str(draft.get("sku") or "")
                st.markdown(f"**Fila `{draft.get('fila')}` · SKU:** `{sku_input or '—'}`")
        with m2:
            if not is_create:
                st.caption(f"Nombre viejo (Col B): {draft.get('nombre_viejo') or '—'}")
            else:
                st.caption("Se asignará automáticamente la primera fila libre ≥ 4 (Fila 3 protegida).")
        with m3:
            if not is_create:
                st.caption(f"Proveedor (Col O): {draft.get('proveedor') or '—'}")
            else:
                st.caption("Columnas con fórmulas (B, O, Q:W, AB, AE, AH, AK, AN:AZ) bloqueadas.")

        # Sin Empaque (Cols C:I)
        st.markdown("**📐 Sin Empaque (`C:I`)**")
        s1, s2, s3, s4, s5, s6 = st.columns(6, gap="small")
        with s1:
            se_frente = st.text_input("Frente (cm)", value=str(se_d.get("frente") or ""), key=f"odoo_cat_se_fr_{fk}")
        with s2:
            se_fondo = st.text_input("Fondo (cm)", value=str(se_d.get("fondo") or ""), key=f"odoo_cat_se_fo_{fk}")
        with s3:
            se_alto = st.text_input("Alto (cm)", value=str(se_d.get("alto") or ""), key=f"odoo_cat_se_al_{fk}")
        with s4:
            se_diam = st.text_input("Diámetro (cm)", value=str(se_d.get("diametro") or "n/A"), key=f"odoo_cat_se_di_{fk}")
        with s5:
            se_piso = st.text_input("Piso-Asiento", value=str(se_d.get("piso_asiento") or ""), key=f"odoo_cat_se_pa_{fk}")
        with s6:
            se_peso = st.text_input("Peso (kg)", value=str(se_d.get("peso_kg") or ""), key=f"odoo_cat_se_pe_{fk}")

        se_m3_val = calc_m3(se_frente, se_fondo, se_alto) or str(se_d.get("metro_3") or "")
        medidas_live = format_medidas_concat(
            se_frente, se_fondo, se_alto, se_diam, fallback=str(draft.get("medidas_sheet") or "")
        )
        st.caption(f"Volumen Sin Empaque (`I`): **{se_m3_val or '0'} m³** · Medidas en vivo: **{medidas_live or '—'}**")

        # Con Empaque (Cols J:N)
        ce_hdr, ce_chk = st.columns([2.2, 1.0], gap="small", vertical_alignment="center")
        with ce_hdr:
            st.markdown("**📦 Con Empaque (`J:N`)**")
        with ce_chk:
            auto_m3 = st.checkbox(
                "Auto calcular m³ empaque",
                value=bool(draft.get("auto_m3", False)),
                key=f"odoo_cat_auto_m3_{fk}",
            )
        e1, e2, e3, e4, e5 = st.columns(5, gap="small")
        with e1:
            ce_frente = st.text_input("Emp. Frente", value=str(ce_d.get("frente") or ""), key=f"odoo_cat_ce_fr_{fk}")
        with e2:
            ce_fondo = st.text_input("Emp. Fondo", value=str(ce_d.get("fondo") or ""), key=f"odoo_cat_ce_fo_{fk}")
        with e3:
            ce_alto = st.text_input("Emp. Alto", value=str(ce_d.get("alto") or ""), key=f"odoo_cat_ce_al_{fk}")
        with e4:
            ce_peso = st.text_input("Emp. Peso (kg)", value=str(ce_d.get("peso_kg") or ""), key=f"odoo_cat_ce_pe_{fk}")
        with e5:
            calc_ce_m3 = calc_m3(ce_frente, ce_fondo, ce_alto)
            ce_m3_default = calc_ce_m3 if auto_m3 else (str(ce_d.get("metro_cubico") or "") or calc_ce_m3)
            ce_m3_input = st.text_input("Emp. m³ (N)", value=ce_m3_default, key=f"odoo_cat_ce_m3_{fk}")
            ce_m3_final = calc_ce_m3 if (auto_m3 and calc_ce_m3) else ce_m3_input

        # Clasificación (Cols P, X:Z, AM)
        st.markdown("**🏷️ Clasificación (`P, X:Z, AM`)**")
        cl1, cl2, cl3, cl4, cl5 = st.columns([1.15, 1.0, 1.0, 1.35, 0.85], gap="small")
        with cl1:
            categoria_val = st.text_input("Categoría (P)", value=str(draft.get("categoria") or ""), key=f"odoo_cat_cat_{fk}")
        with cl2:
            modelo_val = st.text_input("Modelo (X)", value=str(draft.get("modelo") or ""), key=f"odoo_cat_mod_{fk}")
        with cl3:
            tipo_mueble_val = st.text_input("Tipo Mueble (Y)", value=str(draft.get("tipo_mueble") or ""), key=f"odoo_cat_tipo_{fk}")
        with cl4:
            nombre_nuevo_val = st.text_input("Nombre Nuevo (Z)", value=str(draft.get("nombre_nuevo") or ""), key=f"odoo_cat_nom_{fk}")
        with cl5:
            bultos_val = st.text_input("Bultos (AM)", value=str(draft.get("bultos") or "1 BULTO"), key=f"odoo_cat_bul_{fk}")

    # 5. Gestor de 4 Slots de Fotos (Mueble, Tela, Madera, Swatch)
    with st.container(border=True):
        p_head, p_res = st.columns([1.8, 1.4], gap="small", vertical_alignment="center")
        with p_head:
            dest_preview = determinar_subcarpeta_destino_mueble(categoria_val, tipo_mueble_val, modelo_val)
            st.markdown(f"**🖼️ Fotos Odoo (4 Slots)** · Destino mueble: `{dest_preview}`")
        with p_res:
            resize_px = st.selectbox(
                "Formato foto",
                RESIZE_OPTIONS,
                format_func=lambda px: RESIZE_LABELS.get(px, str(px)),
                key="odoo_cat_resize_px",
                label_visibility="collapsed",
            )

        slot_inputs: Dict[str, Dict[str, Any]] = {}
        row_pairs = [(_SLOT_SPECS[0], _SLOT_SPECS[1]), (_SLOT_SPECS[2], _SLOT_SPECS[3])]
        for pair in row_pairs:
            cols_pair = st.columns(2, gap="small")
            for col_box, (slot_key, slot_tipo, slot_label) in zip(cols_pair, pair):
                with col_box:
                    with st.container(border=True):
                        cur_name = str(fotos_d.get(f"{slot_key}_nombre") or "").strip()
                        cur_link = str(fotos_d.get(f"{slot_key}_link") or "").strip()

                        sh1, sh2 = st.columns([1.8, 1.0], gap="small", vertical_alignment="center")
                        with sh1:
                            st.markdown(f"**{slot_label}**")
                        with sh2:
                            clear_slot = st.checkbox(
                                "🗑️ Desvincular",
                                value=False,
                                key=f"odoo_cat_clr_{slot_key}_{fk}",
                            )

                        if cur_link:
                            st.caption(f"Actual: `{cur_name or 'Sin nombre'}` · [Ver foto ↗]({cur_link})")
                        elif cur_name:
                            st.caption(f"Actual: `{cur_name}` (sin enlace)")
                        else:
                            st.caption("Sin foto asignada")

                        pools = _pool_options_for_slot(slot_key, staging_id)
                        pool_keys = list(pools.keys())
                        chosen_pool = st.selectbox(
                            f"Carpeta {slot_key}",
                            pool_keys,
                            key=f"odoo_cat_pool_{slot_key}_{fk}",
                            label_visibility="collapsed",
                            disabled=clear_slot,
                        )
                        pool_folder_id, pool_in_final = pools[chosen_pool]

                        load_pool = st.checkbox(
                            "Cargar lista Drive",
                            value=False,
                            key=f"odoo_cat_loadpool_{slot_key}_{fk}",
                            disabled=clear_slot,
                        )
                        picked_drive_item: Optional[Dict[str, Any]] = None
                        if load_pool and not clear_slot:
                            pool_items = _list_drive_pool_images(pool_folder_id)
                            if pool_items:
                                drive_opts = ["— Ninguna —"] + [
                                    str(it.get("name") or it.get("id") or "") for it in pool_items[:250]
                                ]
                                picked_idx = st.selectbox(
                                    f"Elegir de Drive ({slot_key})",
                                    range(len(drive_opts)),
                                    format_func=lambda idx: drive_opts[idx],
                                    key=f"odoo_cat_pick_{slot_key}_{fk}",
                                    label_visibility="collapsed",
                                )
                                if picked_idx and picked_idx > 0:
                                    picked_drive_item = pool_items[picked_idx - 1]
                            else:
                                st.caption("Sin fotos listadas en esta carpeta.")

                        up_photo = st.file_uploader(
                            f"Subir foto {slot_key}",
                            type=PHOTO_UPLOAD_TYPES,
                            accept_multiple_files=False,
                            key=f"odoo_cat_up_{slot_key}_{fk}",
                            label_visibility="collapsed",
                            disabled=clear_slot,
                        )

                        slot_preview_uri = ""
                        slot_preview_fid = ""
                        slot_preview_alt = cur_name or slot_tipo
                        slot_preview_source = ""
                        if not clear_slot:
                            if up_photo is not None:
                                try:
                                    up_raw = up_photo.getvalue()
                                    tb = make_thumbnail_bytes(up_raw, max_dim=180) or up_raw
                                    if tb:
                                        slot_preview_uri = f"data:image/jpeg;base64,{base64.b64encode(tb).decode('ascii')}"
                                        slot_preview_alt = getattr(up_photo, "name", cur_name or slot_tipo)
                                        slot_preview_source = "Archivo nuevo"
                                except Exception:
                                    pass
                            elif picked_drive_item is not None:
                                slot_preview_fid = str(picked_drive_item.get("id") or "").strip()
                                slot_preview_alt = str(picked_drive_item.get("name") or cur_name or slot_tipo)
                                slot_preview_source = "Drive seleccionado"
                                if slot_preview_fid:
                                    try:
                                        tb_raw = sheets_service.get_drive_thumbnail_bytes(
                                            slot_preview_fid,
                                            str(picked_drive_item.get("thumbnailLink") or ""),
                                            allow_full_fallback=True,
                                        )
                                        if tb_raw:
                                            tb = make_thumbnail_bytes(tb_raw, max_dim=180) or tb_raw
                                            slot_preview_uri = f"data:image/jpeg;base64,{base64.b64encode(tb).decode('ascii')}"
                                    except Exception:
                                        pass
                            elif cur_link:
                                slot_preview_fid = sheets_service.extract_drive_file_id_from_url(cur_link)
                                slot_preview_source = "Foto actual"
                                if slot_preview_fid:
                                    try:
                                        tb_raw = sheets_service.get_drive_thumbnail_bytes(
                                            slot_preview_fid, "", allow_full_fallback=True
                                        )
                                        if tb_raw:
                                            tb = make_thumbnail_bytes(tb_raw, max_dim=180) or tb_raw
                                            slot_preview_uri = f"data:image/jpeg;base64,{base64.b64encode(tb).decode('ascii')}"
                                    except Exception:
                                        pass

                        preview_img_html = build_resilient_photo_img_html(
                            data_uri=slot_preview_uri,
                            drive_id=slot_preview_fid,
                            alt=slot_preview_alt,
                            size_px=76,
                            extra_class="selected-photo-thumb",
                            border_color="#38BDF8" if slot_preview_source != "Foto actual" else "#334155",
                        )
                        if preview_img_html:
                            safe_alt_txt = (
                                str(slot_preview_alt or slot_tipo)[:34]
                                .replace("&", "&amp;")
                                .replace("<", "&lt;")
                                .replace(">", "&gt;")
                            )
                            st.markdown(
                                f'<div style="display:flex;align-items:center;gap:8px;margin:4px 0 6px 0;'
                                f'padding:5px;background:#0F172A;border:1px solid #1E293B;border-radius:8px;">'
                                f'{preview_img_html}'
                                f'<div style="font-size:10.5px;line-height:1.3;overflow:hidden;">'
                                f'<div style="color:#38BDF8;font-weight:700;">🖼️ {slot_preview_source}</div>'
                                f'<div style="color:#F8FAFC;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">'
                                f'{safe_alt_txt}</div></div></div>',
                                unsafe_allow_html=True,
                            )

                        suggested_name = cur_name
                        if not suggested_name:
                            if up_photo is not None:
                                suggested_name = os.path.splitext(getattr(up_photo, "name", ""))[0].strip().upper()
                            elif picked_drive_item is not None:
                                suggested_name = os.path.splitext(str(picked_drive_item.get("name") or ""))[0].strip().upper()

                        official_name = st.text_input(
                            f"Nombre oficial {slot_key}",
                            value=suggested_name,
                            placeholder=suggested_name or f"Nombre oficial sin extensión ({slot_tipo})",
                            key=f"odoo_cat_fname_{slot_key}_{fk}",
                            label_visibility="collapsed",
                            disabled=clear_slot,
                        )

                        slot_inputs[slot_key] = {
                            "tipo": slot_tipo,
                            "clear": bool(clear_slot),
                            "cur_name": cur_name,
                            "cur_link": cur_link,
                            "official_name": str(official_name or "").strip(),
                            "up_photo": up_photo,
                            "drive_item": picked_drive_item,
                            "already_in_final": bool(pool_in_final),
                        }

    # 6. Fila de Acciones (Guardar / Crear + Limpiar preservando modo/filtro/resize)
    b_save, b_clear = st.columns([1.8, 1.0], gap="small")
    with b_save:
        save_label = "➕ Crear SKU en Odoo" if is_create else "💾 Guardar en Odoo"
        do_save = st.button(
            save_label,
            type="primary",
            use_container_width=True,
            key=f"odoo_cat_save_{fk}",
        )
    with b_clear:
        if st.button("🗑️ Limpiar Formulario", use_container_width=True, key=f"odoo_cat_clear_{fk}"):
            _clear_odoo_form()

    if do_save:
        if is_create and not str(sku_input or "").strip():
            st.error("⚠️ Ingresa un SKU válido antes de crear el producto.")
            return

        has_drive_photo_ops = any(
            (not sdata["clear"]) and (sdata["up_photo"] is not None or sdata["drive_item"] is not None)
            for sdata in slot_inputs.values()
        )
        if has_drive_photo_ops:
            sheets_service.ensure_connected()
            can_use_sheets = getattr(sheets_service, "_can_use_sheets_service", None)
            if callable(can_use_sheets) and not can_use_sheets():
                st.error("⚠️ No se pudo guardar en DATOS GENERAL: Google Sheets no está conectado.")
                return

        fotos_payload: Dict[str, Any] = {}
        clear_flags: Dict[str, bool] = {}
        to_register: List[Dict[str, Any]] = []
        photo_errors: List[str] = []

        with st.spinner("Procesando fotos en Drive y guardando en DATOS GENERAL..."):
            for slot_key, sdata in slot_inputs.items():
                if sdata["clear"]:
                    clear_flags[f"clear_{slot_key}"] = True
                    continue

                up_photo = sdata["up_photo"]
                drive_item = sdata["drive_item"]
                off_name = sdata["official_name"]

                if up_photo is not None:
                    raw_b = up_photo.getvalue()
                    fname = getattr(up_photo, "name", f"{slot_key}.png")
                    res_p = sheets_service.copy_or_upload_photo_to_final(
                        slot=slot_key,
                        nombre=off_name or fname,
                        file_bytes=raw_b,
                        filename=fname,
                        categoria=categoria_val,
                        tipo_mueble=tipo_mueble_val,
                        modelo=modelo_val or sku_input,
                        resize_px=int(resize_px),
                    )
                    if not res_p.get("ok"):
                        photo_errors.append(f"{slot_key.upper()}: {res_p.get('error', 'Error subiendo foto')}")
                        continue
                    fotos_payload[f"{slot_key}_nombre"] = res_p["nombre"]
                    fotos_payload[f"{slot_key}_link"] = res_p["link"]
                    to_register.append({
                        "tipo": sdata["tipo"],
                        "nombre": res_p["nombre"],
                        "link": res_p["link"],
                    })
                elif drive_item is not None:
                    fid = str(drive_item.get("id") or "").strip()
                    fname = str(drive_item.get("name") or f"{slot_key}.jpg").strip()
                    res_p = sheets_service.copy_or_upload_photo_to_final(
                        slot=slot_key,
                        nombre=off_name or fname,
                        file_id=fid,
                        filename=fname,
                        categoria=categoria_val,
                        tipo_mueble=tipo_mueble_val,
                        modelo=modelo_val or sku_input,
                        resize_px=int(resize_px),
                        already_in_final=bool(sdata["already_in_final"]),
                    )
                    if not res_p.get("ok"):
                        photo_errors.append(f"{slot_key.upper()}: {res_p.get('error', 'Error copiando foto')}")
                        continue
                    fotos_payload[f"{slot_key}_nombre"] = res_p["nombre"]
                    fotos_payload[f"{slot_key}_link"] = res_p["link"]
                    to_register.append({
                        "tipo": sdata["tipo"],
                        "nombre": res_p["nombre"],
                        "link": res_p["link"],
                    })
                elif off_name and (off_name != sdata["cur_name"] or sdata["cur_link"]):
                    fotos_payload[f"{slot_key}_nombre"] = off_name
                    if sdata["cur_link"]:
                        fotos_payload[f"{slot_key}_link"] = sdata["cur_link"]

            if photo_errors:
                st.error("⚠️ No se guardó en Odoo porque falló el procesamiento de foto(s): " + " | ".join(photo_errors))
                return

            row_payload: Dict[str, Any] = {
                "sin_empaque": {
                    "frente": se_frente,
                    "fondo": se_fondo,
                    "alto": se_alto,
                    "diametro": se_diam or "n/A",
                    "piso_asiento": se_piso,
                    "peso_kg": se_peso,
                    "metro_3": se_m3_val,
                },
                "con_empaque": {
                    "frente": ce_frente,
                    "fondo": ce_fondo,
                    "alto": ce_alto,
                    "peso_kg": ce_peso,
                    "metro_cubico": ce_m3_final,
                },
                "categoria": categoria_val,
                "modelo": modelo_val,
                "tipo_mueble": tipo_mueble_val,
                "nombre_nuevo": nombre_nuevo_val,
                "bultos": bultos_val or "1 BULTO",
                "fotos": fotos_payload,
                **clear_flags,
            }

            if is_create:
                save_res = sheets_service.append_new_product_row_safe(sku_input, row_payload)
            else:
                target_fila = int(draft.get("fila") or 0)
                save_res = sheets_service.update_product_row_safe(target_fila, row_payload)

            if not isinstance(save_res, dict) or not save_res.get("ok"):
                err_msg = save_res.get("error") if isinstance(save_res, dict) else "Error desconocido"
                st.error(f"⚠️ No se pudo guardar en DATOS GENERAL: {err_msg}")
                return

            reg_err_msg = ""
            if to_register:
                reg_res = sheets_service.register_many_in_fotos_normalizadas(to_register)
                if not isinstance(reg_res, dict) or not reg_res.get("ok"):
                    reg_err_msg = str(
                        reg_res.get("error") if isinstance(reg_res, dict) else "No se pudo registrar en FOTOS NORMALIZADAS"
                    )

        st.session_state["odoo_cat_force_refresh"] = True
        st.session_state.pop("odoo_cat_draft_sig", None)
        saved_fila = save_res.get("fila", draft.get("fila"))
        if reg_err_msg:
            st.warning(f"✅ Guardado en DATOS GENERAL (Fila {saved_fila}), pero falló FOTOS NORMALIZADAS: {reg_err_msg}")
        else:
            st.success(f"✅ {'Producto creado' if is_create else 'Cambios guardados'} en DATOS GENERAL (Fila {saved_fila}).")
