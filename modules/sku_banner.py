import streamlit as st
from services.sheets_service import sheets_service


def build_sku_col_z_concat(sku: str, info: dict | None) -> str:
    """Concatena SKU + espacio + Columna Z (TIPO DE MUEBLE) de DATOS GENERAL."""
    sku_clean = str(sku or "").strip().upper()
    if not sku_clean:
        return ""
    col_z = ""
    if isinstance(info, dict):
        col_z = str(info.get("col_z") or info.get("tipo_mueble") or "").strip()
    return f"{sku_clean} {col_z}".strip() if col_z else ""


def render_sku_autofill_bar(version_key: str, inline_header: bool = False):
    """Barra compacta de 1 línea para SKU, Mueble, Medidas y concatenado SKU + Columna Z (solo lectura de DATOS GENERAL)."""
    k_sku = f"sku_input_{version_key}"
    k_tipo = f"field_tipo_{version_key}"
    k_medidas = f"field_medidas_{version_key}"
    k_sku_col_z = f"field_sku_col_z_{version_key}"
    k_loaded = f"sku_loaded_data_{version_key}"
    k_last_searched = f"sku_last_searched_{version_key}"

    if k_tipo not in st.session_state:
        st.session_state[k_tipo] = ""
    if k_medidas not in st.session_state:
        st.session_state[k_medidas] = ""
    if k_sku_col_z not in st.session_state:
        st.session_state[k_sku_col_z] = ""

    c_sku, c_tipo, c_med, c_sku_z = st.columns([0.85, 0.95, 1.25, 1.35], vertical_alignment="center")
    with c_sku:
        sku_val = st.text_input(
            "SKU",
            placeholder="🔍 SKU",
            key=k_sku,
            label_visibility="collapsed",
        )

    sku_clean = (sku_val or "").strip().upper()
    last_searched = st.session_state.get(k_last_searched, "")
    had_loaded = st.session_state.get(k_loaded) is not None

    sku_error_hint = ""
    if not sku_clean:
        if had_loaded or st.session_state.get(k_sku_col_z):
            st.session_state[k_tipo] = ""
            st.session_state[k_medidas] = ""
            st.session_state[k_sku_col_z] = ""
        st.session_state[k_loaded] = None
        st.session_state[k_last_searched] = ""
    elif len(sku_clean) >= 3 and sku_clean != last_searched:
        info = sheets_service.get_furniture_by_sku(sku_clean, force_refresh=False)
        if not info:
            info = sheets_service.get_furniture_by_sku(sku_clean, force_refresh=True)
        if info:
            st.session_state[k_last_searched] = sku_clean
            st.session_state[k_loaded] = info
            st.session_state[k_tipo] = info.get("tipo_mueble", "")
            st.session_state[k_medidas] = info.get("medidas", "")
            st.session_state[k_sku_col_z] = build_sku_col_z_concat(sku_clean, info)
        else:
            has_sku_catalog = bool(
                getattr(sheets_service, "_sku_catalog_cache", None)
                or getattr(sheets_service, "_sku_dims_ro_cache", None)
            )
            if has_sku_catalog:
                st.session_state[k_last_searched] = sku_clean
            else:
                sku_error_hint = "⚠️ Sin conexión temporal para leer medidas de DATOS GENERAL (verifica internet o reintenta)."
            if had_loaded:
                st.session_state[k_tipo] = ""
                st.session_state[k_medidas] = ""
                st.session_state[k_sku_col_z] = ""
            st.session_state[k_loaded] = None
    elif (
        len(sku_clean) >= 3
        and not had_loaded
        and not bool(
            getattr(sheets_service, "_sku_catalog_cache", None)
            or getattr(sheets_service, "_sku_dims_ro_cache", None)
        )
    ):
        sku_error_hint = "⚠️ Sin conexión temporal para leer medidas de DATOS GENERAL (verifica internet o reintenta)."

    with c_tipo:
        tipo_in = st.text_input(
            "Mueble",
            placeholder="🛋️ Mueble",
            key=k_tipo,
            label_visibility="collapsed",
        )
    with c_med:
        med_in = st.text_input(
            "Medidas",
            placeholder="📐 Medidas (ej. 180x90x78)",
            key=k_medidas,
            label_visibility="collapsed",
        )
    with c_sku_z:
        sku_col_z_in = st.text_input(
            "SKU + Col Z",
            placeholder="🏷️ SKU + Col Z",
            key=k_sku_col_z,
            label_visibility="collapsed",
        )

    if sku_error_hint and not (med_in or "").strip():
        st.caption(sku_error_hint)

    return {
        "sku": sku_val.strip() if sku_val else "",
        "tipo_mueble": tipo_in.strip() if tipo_in else "",
        "medidas": med_in.strip() if med_in else "",
        "sku_col_z": sku_col_z_in.strip() if sku_col_z_in else "",
        "data_loaded": st.session_state.get(k_loaded),
    }
