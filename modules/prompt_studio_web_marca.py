"""
Interfaz del Botón 🌐 Web — Prompts Maestros Web por Marca (`creatamuebles.com` — Shopify Broadcast - IT).

Incluye:
  * Barra compacta de 1 sola línea con SKU / Mueble / Medidas (autocompletado desde Google Sheets + respaldo al generar).
  * Selector de Marca / Proveedor (19+ marcas reales de creatamuebles.com con autodetección opcional),
    Estilo Portada (Prompts 1–6 / 6B) y Tamaño (`2048×2048 px` o `1080×1080 px`).
  * Subida múltiple de fotos del mueble + a un lado cambio opcional de Tela y/o Madera + catálogo Drive diferido.
  * Salida limpia en 4 pestañas:
      1. 🖼️ Foto 1 · Portada (`#F2EFEA` / `#D8D6D2` / `#FFFFFF`)
      2. 🏡 Foto 2 · Ambiente (Prompt 7 Interior o Prompt 8 Terraza Riviera Maya — Hover)
      3. 🇺🇸 English (máxima fidelidad HEX / Nano Banana / ChatGPT Image / Flux)
      4. 📦 Portada + Ambiente (lote de 2 fotos en 1 turno con re-anclaje anti-deriva)
  * Regla de botón Borrar: limpia fotos, SKU, medidas, notas y resultados SIN reiniciar marca, estilo ni tamaño.
"""

from __future__ import annotations

import gc
import hashlib
import os
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from modules.prompt_studio_v9 import (
    FURNITURE_FOLDER_CHOICES,
    IMG_TYPES,
    _load_catalog_item_bytes,
    cargar_todo_catalogo_v9,
    render_v9_photos_strip_76,
)
from modules.sku_banner import render_sku_autofill_bar
from modules.ui_helpers import (
    release_drag_only_uploader_guard,
    render_copy_button,
)
from services.web_marca_prompt_service import (
    WEB_MARCA_PORTADA_MODES,
    WEB_MARCA_SIZES,
    WEB_MARCA_STORE_LINES,
    list_brand_labels,
    web_marca_prompt_service,
)


def _clear_web_marca_form_state() -> None:
    """Limpia fotos, tela/madera, SKU, medidas, notas y resultado SIN reiniciar marca, estilo ni tamaño."""
    old_ck = int(st.session_state.get("clear_key_web_marca", 0))
    st.session_state["clear_key_web_marca"] = old_ck + 1
    st.session_state.pop("web_marca_result", None)
    st.session_state.pop(f"wm_gen_id_{old_ck}", None)
    st.session_state.pop(f"wm_notas_{old_ck}", None)
    st.session_state.pop(f"wm_use_drive_{old_ck}", None)
    st.session_state.pop(f"wm_drive_q_{old_ck}", None)
    st.session_state.pop(f"wm_drive_sel_{old_ck}", None)
    st.session_state.pop(f"wm_drive_fabric_{old_ck}", None)
    st.session_state.pop(f"wm_drive_wood_{old_ck}", None)
    st.session_state.pop("sku_loaded_data_web_marca", None)
    st.session_state.pop("sku_last_searched_web_marca", None)
    st.session_state["_wm_reset_sku_widgets"] = True


def _norm_search(text: str) -> str:
    raw = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in raw if not unicodedata.combining(ch)).lower().strip()


def _filter_catalog_by_folder(
    all_muebles: List[Dict[str, str]],
    folder_key: str,
) -> List[Dict[str, str]]:
    if folder_key == "ALL":
        return list(all_muebles)
    src_map = {
        "RENDER": "RENDER",
        "SUBIR": "SUBIR",
        "COTIZACION": "Cotización",
        "SM_MUEBLERIA": "SM S Mueblería",
    }
    target = src_map.get(folder_key, "")
    return [it for it in all_muebles if it.get("source") == target]


def _safe_read_files(files: Any) -> Tuple[List[bytes], List[str], List[str]]:
    if not files:
        return [], [], []
    lst = files if isinstance(files, list) else [files]
    data: List[bytes] = []
    names: List[str] = []
    failed: List[str] = []
    for f in lst:
        fname = str(getattr(f, "name", "foto.jpg") or "foto.jpg")
        try:
            raw = f.getvalue() if hasattr(f, "getvalue") else f.read()
            if raw:
                data.append(bytes(raw))
                names.append(fname)
            else:
                failed.append(fname)
        except Exception:
            failed.append(fname)
    return data, names, failed


def _collect_furniture_photos(
    uploaded_files: Any,
    selected_labels: List[str],
    label_to_item: Dict[str, Dict[str, str]],
) -> Tuple[List[Tuple[str, bytes, str]], List[str]]:
    collected: List[Tuple[str, bytes, str]] = []
    seen_hashes = set()

    u_bytes, u_names, failed = _safe_read_files(uploaded_files)
    for nm, raw in zip(u_names, u_bytes):
        if not raw:
            continue
        sig = hashlib.sha1(raw[:8192] + raw[-8192:] + str(len(raw)).encode("ascii")).hexdigest()
        if sig in seen_hashes:
            continue
        seen_hashes.add(sig)
        collected.append((nm, raw, "Upload"))

    for lbl in selected_labels or []:
        item = label_to_item.get(lbl)
        if not item:
            continue
        raw = _load_catalog_item_bytes(item)
        if not raw:
            failed.append(lbl)
            continue
        sig = hashlib.sha1(raw[:8192] + raw[-8192:] + str(len(raw)).encode("ascii")).hexdigest()
        if sig in seen_hashes:
            continue
        seen_hashes.add(sig)
        fname = str(item.get("filename") or item.get("name") or "mueble.jpg")
        badge = str(item.get("source") or "Drive")
        collected.append((fname, raw, badge))

    return collected, failed


def render_prompt_studio_web_marca() -> None:
    if "clear_key_web_marca" not in st.session_state:
        st.session_state["clear_key_web_marca"] = 0
    ck = int(st.session_state["clear_key_web_marca"])

    if st.session_state.pop("_wm_reset_sku_widgets", False):
        st.session_state["sku_input_web_marca"] = ""
        st.session_state["field_tipo_web_marca"] = ""
        st.session_state["field_medidas_web_marca"] = ""
        st.session_state["field_sku_col_aa_web_marca"] = ""

    release_drag_only_uploader_guard()

    st.markdown(
        """
<style>
.stButton > button,
.stDownloadButton > button {
    font-size: 11px !important;
    font-weight: 600 !important;
    min-height: 30px !important;
    height: auto !important;
    padding: 4px 6px !important;
    border-radius: 6px !important;
    white-space: normal !important;
    line-height: 1.2 !important;
}
div[data-baseweb="select"] > div,
div[data-baseweb="input"] > div {
    min-height: 28px !important;
    font-size: 11px !important;
}
section[data-testid="stFileUploaderDropzone"] {
    padding: 6px 8px !important;
    min-height: 52px !important;
}
@media (max-width: 640px) {
    .stButton > button {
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

    # Encabezado de 1 sola línea: app | SKU / Mueble / Medidas (autocompletado)
    from services.app_photo_preset import APP_PHOTO_BUTTON_LABEL, APP_PHOTO_HELP_ES

    with st.container(border=True):
        c_wm_app, c_wm_sku = st.columns([0.48, 3.52], vertical_alignment="center")
        with c_wm_app:
            app_photo_wm = st.checkbox(
                APP_PHOTO_BUTTON_LABEL,
                value=bool(st.session_state.get("wm_keep_app_photo", False)),
                key="wm_keep_app_photo",
                help=APP_PHOTO_HELP_ES,
            )
        with c_wm_sku:
            sku = render_sku_autofill_bar("web_marca", inline_header=True)
        sku_code = (sku.get("sku") or "").strip().upper()
        tipo_mueble = (sku.get("tipo_mueble") or "").strip()
        medidas_final = (sku.get("medidas") or "").strip()

    col_work, col_out = st.columns([1.2, 1.3], gap="small")

    with col_work:
        with st.container(border=True):
            # Fila compacta de configuración Web (se conservan al presionar Borrar): Tienda | Marca | Estilo | Tamaño
            store_line_options = list(WEB_MARCA_STORE_LINES.keys())
            if st.session_state.get("wm_keep_store_line") not in store_line_options:
                st.session_state["wm_keep_store_line"] = store_line_options[0]

            brand_options = list_brand_labels()
            if st.session_state.get("wm_keep_brand") not in brand_options:
                st.session_state["wm_keep_brand"] = brand_options[0]

            portada_keys = list(WEB_MARCA_PORTADA_MODES.keys())
            portada_labels = [WEB_MARCA_PORTADA_MODES[k] for k in portada_keys]
            label_to_portada_key = {WEB_MARCA_PORTADA_MODES[k]: k for k in portada_keys}
            if st.session_state.get("wm_keep_portada") not in portada_labels:
                st.session_state["wm_keep_portada"] = portada_labels[0]

            size_options = list(WEB_MARCA_SIZES.keys())
            if st.session_state.get("wm_keep_size") not in size_options:
                st.session_state["wm_keep_size"] = size_options[0]

            c_ln, c_br = st.columns([1.0, 1.2], gap="small", vertical_alignment="center")
            with c_ln:
                store_line_sel = st.selectbox(
                    "Línea Web",
                    store_line_options,
                    key="wm_keep_store_line",
                    label_visibility="collapsed",
                )
                store_line_key = WEB_MARCA_STORE_LINES[store_line_sel]
            with c_br:
                brand_sel = st.selectbox(
                    "Marca",
                    brand_options,
                    key="wm_keep_brand",
                    label_visibility="collapsed",
                )

            c_st, c_sz = st.columns([1.3, 0.9], gap="small", vertical_alignment="center")
            with c_st:
                portada_sel_label = st.selectbox(
                    "Estilo Portada",
                    portada_labels,
                    key="wm_keep_portada",
                    label_visibility="collapsed",
                )
                portada_key = label_to_portada_key[portada_sel_label]
            with c_sz:
                size_sel = st.selectbox(
                    "Tamaño",
                    size_options,
                    key="wm_keep_size",
                    label_visibility="collapsed",
                )

            # Fila fotos del mueble + cambio opcional de Tela / Madera
            c_furn, c_mat = st.columns([1.25, 1.0], gap="small")
            with c_furn:
                up_photos = st.file_uploader(
                    "Fotos del mueble",
                    type=IMG_TYPES,
                    accept_multiple_files=True,
                    key=f"wm_up_{ck}",
                    label_visibility="collapsed",
                )
            with c_mat:
                mat_opts = ["Original (sin cambio)", "🧵 Cambio de tela", "🪵 Cambio de madera", "🧵+🪵 Tela y madera"]
                if st.session_state.get("wm_keep_mat_mode") not in mat_opts:
                    st.session_state["wm_keep_mat_mode"] = mat_opts[0]
                mat_sel = st.selectbox(
                    "Material",
                    mat_opts,
                    key="wm_keep_mat_mode",
                    label_visibility="collapsed",
                )
                want_fabric = mat_sel in ("🧵 Cambio de tela", "🧵+🪵 Tela y madera")
                want_wood = mat_sel in ("🪵 Cambio de madera", "🧵+🪵 Tela y madera")

                up_fabric = None
                up_wood = None
                if want_fabric:
                    up_fabric = st.file_uploader(
                        "Tela",
                        type=IMG_TYPES,
                        accept_multiple_files=False,
                        key=f"wm_up_fabric_{ck}",
                        label_visibility="collapsed",
                    )
                if want_wood:
                    up_wood = st.file_uploader(
                        "Madera",
                        type=IMG_TYPES,
                        accept_multiple_files=False,
                        key=f"wm_up_wood_{ck}",
                        label_visibility="collapsed",
                    )

            # Catálogo Drive diferido (bajo consumo RAM en Render 512MB)
            use_drive = st.checkbox(
                "📂 Buscar en Drive (Muebles / Telas / Maderas)",
                value=False,
                key=f"wm_use_drive_{ck}",
            )
            label_to_item: Dict[str, Dict[str, str]] = {}
            sel_drive_labels: List[str] = []
            drive_fabric_item: Optional[Dict[str, str]] = None
            drive_wood_item: Optional[Dict[str, str]] = None

            if use_drive:
                tick = int(st.session_state.get("v9_render_tick", 0))
                all_muebles_cat, all_telas_cat, all_maderas_cat = cargar_todo_catalogo_v9(tick)

                folder_labels = list(FURNITURE_FOLDER_CHOICES.keys())
                if st.session_state.get("wm_keep_folder") not in folder_labels:
                    st.session_state["wm_keep_folder"] = folder_labels[0]

                c_dir, c_q = st.columns([1.0, 1.35], gap="small", vertical_alignment="center")
                with c_dir:
                    folder_label = st.selectbox(
                        "Carpeta",
                        folder_labels,
                        key="wm_keep_folder",
                        label_visibility="collapsed",
                    )
                    folder_key = FURNITURE_FOLDER_CHOICES[folder_label]
                with c_q:
                    drive_q = st.text_input(
                        "Buscar en Drive",
                        key=f"wm_drive_q_{ck}",
                        placeholder="🔍 Buscar mueble en Drive",
                        label_visibility="collapsed",
                    )

                filtered_cat = _filter_catalog_by_folder(all_muebles_cat, folder_key)
                all_labels: List[str] = []
                for it in filtered_cat:
                    nm = str(it.get("name") or "").strip()
                    src = str(it.get("source") or "").strip()
                    if not nm:
                        continue
                    lbl = f"[{src}] {nm}" if (folder_key == "ALL" and src) else nm
                    if lbl in label_to_item:
                        continue
                    label_to_item[lbl] = it
                    all_labels.append(lbl)

                prev_sel = list(st.session_state.get(f"wm_drive_sel_{ck}", []) or [])
                q_norm = _norm_search(drive_q)
                if q_norm:
                    tokens = [t for t in q_norm.split() if t]
                    matched = [lbl for lbl in all_labels if all(tok in _norm_search(lbl) for tok in tokens)][:60]
                else:
                    matched = all_labels[:60]
                visible_opts = list(dict.fromkeys(prev_sel + matched))
                if visible_opts:
                    sel_drive_labels = st.multiselect(
                        "Muebles Drive",
                        options=visible_opts,
                        key=f"wm_drive_sel_{ck}",
                        placeholder="📂 Elegir fotos de mueble de Drive",
                        label_visibility="collapsed",
                    )

                if want_fabric and all_telas_cat:
                    t_map = {str(t.get("name") or "").strip(): t for t in all_telas_cat if str(t.get("name") or "").strip()}
                    t_sel = st.selectbox(
                        "Tela Drive",
                        ["(Elegir tela de Drive)"] + list(t_map.keys()),
                        key=f"wm_drive_fabric_{ck}",
                        label_visibility="collapsed",
                    )
                    drive_fabric_item = t_map.get(t_sel)

                if want_wood and all_maderas_cat:
                    w_map = {str(w.get("name") or "").strip(): w for w in all_maderas_cat if str(w.get("name") or "").strip()}
                    w_sel = st.selectbox(
                        "Madera Drive",
                        ["(Elegir madera de Drive)"] + list(w_map.keys()),
                        key=f"wm_drive_wood_{ck}",
                        label_visibility="collapsed",
                    )
                    drive_wood_item = w_map.get(w_sel)

            all_photos_triples, failed_files = _collect_furniture_photos(up_photos, sel_drive_labels, label_to_item)

            fabric_bytes: Optional[bytes] = None
            fabric_name = ""
            fabric_label = ""
            if want_fabric:
                fb_list, fn_list, f_fail = _safe_read_files(up_fabric)
                failed_files.extend(f_fail)
                if fb_list:
                    fabric_bytes = fb_list[0]
                    fabric_name = fn_list[0]
                    fabric_label = os.path.splitext(fabric_name)[0].replace("_", " ").strip()
                elif drive_fabric_item:
                    fabric_bytes = _load_catalog_item_bytes(drive_fabric_item)
                    fabric_name = str(drive_fabric_item.get("filename") or drive_fabric_item.get("name") or "tela.jpg")
                    fabric_label = str(drive_fabric_item.get("name") or "").strip()

            wood_bytes: Optional[bytes] = None
            wood_name = ""
            wood_label = ""
            if want_wood:
                wb_list, wn_list, w_fail = _safe_read_files(up_wood)
                failed_files.extend(w_fail)
                if wb_list:
                    wood_bytes = wb_list[0]
                    wood_name = wn_list[0]
                    wood_label = os.path.splitext(wood_name)[0].replace("_", " ").strip()
                elif drive_wood_item:
                    wood_bytes = _load_catalog_item_bytes(drive_wood_item)
                    wood_name = str(drive_wood_item.get("filename") or drive_wood_item.get("name") or "madera.jpg")
                    wood_label = str(drive_wood_item.get("name") or "").strip()

            if failed_files:
                st.warning(f"No se pudieron leer: {', '.join(failed_files[:4])}")

            strip_items: List[Tuple[str, bytes, str]] = [
                (nm, raw, f"Foto {i} · {badge}")
                for i, (nm, raw, badge) in enumerate(all_photos_triples, start=1)
            ]
            if fabric_bytes:
                strip_items.append((fabric_name or "tela.jpg", fabric_bytes, f"🧵 {fabric_label or 'Tela'}"))
            if wood_bytes:
                strip_items.append((wood_name or "madera.jpg", wood_bytes, f"🪵 {wood_label or 'Madera'}"))
            if strip_items:
                render_v9_photos_strip_76(strip_items, key_prefix=f"wm_{ck}")

            notas = st.text_input(
                "Notas",
                key=f"wm_notas_{ck}",
                placeholder="📝 Notas opcionales (ej. parota natural, bouclé ivory, detalle bejuco)",
                label_visibility="collapsed",
            )

            b_gen, b_clr = st.columns([1.65, 0.75], gap="small")
            with b_gen:
                go_clicked = st.button(
                    "🌐 Generar Prompts Web",
                    type="primary",
                    use_container_width=True,
                    key=f"wm_btn_go_{ck}",
                )
            with b_clr:
                st.button(
                    "🗑️ Borrar",
                    use_container_width=True,
                    key="wm_btn_clear",
                    on_click=_clear_web_marca_form_state,
                )

            if go_clicked:
                if not all_photos_triples:
                    st.error("Sube o selecciona al menos 1 foto del mueble.")
                else:
                    from services.swatch_fidelity import validate_material_slot

                    _furn_names = [nm for nm, _raw, _b in all_photos_triples]
                    _furn_bytes = [raw for _nm, raw, _b in all_photos_triples]
                    _slot_err = (
                        validate_material_slot(wood_bytes, wood_name or wood_label, "wood", _furn_names, _furn_bytes)
                        or validate_material_slot(fabric_bytes, fabric_name or fabric_label, "fabric", _furn_names, _furn_bytes)
                    )
                    if _slot_err:
                        st.error(_slot_err)
                if all_photos_triples and not _slot_err:
                    eff_tipo = tipo_mueble
                    eff_medidas = medidas_final
                    sku_info = sku.get("data_loaded") if isinstance(sku.get("data_loaded"), dict) else None
                    if sku_code and (not eff_medidas or not sku_info):
                        from services.sheets_service import sheets_service

                        fetched = sheets_service.get_furniture_by_sku(sku_code, force_refresh=True)
                        if fetched:
                            sku_info = fetched
                            if not eff_medidas:
                                eff_medidas = (fetched.get("medidas") or "").strip()
                            if not eff_tipo:
                                eff_tipo = (fetched.get("tipo_mueble") or fetched.get("nombre") or "").strip()

                    sku_frente = (sku_info.get("frente") or "").strip() if sku_info else ""
                    sku_fondo = (sku_info.get("fondo") or "").strip() if sku_info else ""
                    sku_alto = (sku_info.get("alto") or "").strip() if sku_info else ""
                    sku_diam = (sku_info.get("diametro") or "").strip() if sku_info else ""

                    photos_pairs = [(nm, raw) for nm, raw, _badge in all_photos_triples]
                    with st.spinner(f"Generando prompts web ({store_line_sel} · {brand_sel})..."):
                        res = web_marca_prompt_service.build_brand_web_prompts(
                            photos_pairs,
                            brand_label=brand_sel,
                            store_line=store_line_key,
                            portada_mode=portada_key,
                            size_label=size_sel,
                            sku_code=sku_code,
                            tipo_mueble=eff_tipo,
                            medidas_texto=eff_medidas,
                            ancho=sku_frente,
                            fondo=sku_fondo,
                            alto=sku_alto,
                            diametro=sku_diam,
                            fabric_label=fabric_label,
                            fabric_filename=fabric_name,
                            fabric_bytes=fabric_bytes,
                            wood_label=wood_label,
                            wood_filename=wood_name,
                            wood_bytes=wood_bytes,
                            custom_notes=notas,
                            app_photo_mode=bool(app_photo_wm),
                        )
                    gen_id = int(st.session_state.get(f"wm_gen_id_{ck}", 0)) + 1
                    st.session_state[f"wm_gen_id_{ck}"] = gen_id
                    st.session_state["web_marca_result"] = res
                    gc.collect()

    with col_out:
        res = st.session_state.get("web_marca_result")
        gen_id = int(st.session_state.get(f"wm_gen_id_{ck}", 0))
        with st.container(border=True):
            if not res:
                st.text_area(
                    "Prompts Web CREATA",
                    "",
                    height=280,
                    key=f"wm_empty_{ck}",
                    label_visibility="collapsed",
                    disabled=True,
                )
            else:
                meta_bits = [
                    f"🏪 {res.get('store_line_name', 'CREATA Living')}",
                    f"🏷️ {res.get('brand_name', 'CREATA')}",
                    f"🎨 {res.get('bg_hex', '#F2EFEA')}",
                    f"📐 {res.get('size_px', '2048x2048')}",
                ]
                if res.get("sku_code"):
                    meta_bits.append(f"SKU {res['sku_code']}")
                if res.get("medidas_texto"):
                    meta_bits.append(f"📏 {res['medidas_texto']}")
                st.caption(" · ".join(meta_bits))

                t_combo, t_p1, t_p2, t_iso, t_en = st.tabs(
                    ["📦 Todo (3 fotos)", "🖼️ Portada", "🏡 Ambiente", "📐 Isométrico", "🇺🇸 English"]
                )

                with t_combo:
                    cb_txt = res.get("combo_prompt", "")
                    render_copy_button(
                        cb_txt,
                        label="📋 Copiar todo (3 fotos de golpe)",
                        key=f"wm_cp_cb_{ck}_{gen_id}",
                        extra_link_url="https://accounts.google.com/AccountChooser?continue=https://gemini.google.com/app",
                        extra_link_label="♊ Gemini",
                    )
                    st.text_area(
                        "Todo de golpe (Portada + Ambiente + Isométrico)",
                        cb_txt,
                        height=265,
                        key=f"wm_out_cb_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )

                with t_p1:
                    p1_txt = res.get("portada_prompt", "")
                    render_copy_button(
                        p1_txt,
                        label="📋 Copiar Portada (Foto 1)",
                        key=f"wm_cp_p1_{ck}_{gen_id}",
                        extra_link_url="https://accounts.google.com/AccountChooser?continue=https://gemini.google.com/app",
                        extra_link_label="♊ Gemini",
                    )
                    st.text_area(
                        "Prompt Portada",
                        p1_txt,
                        height=265,
                        key=f"wm_out_p1_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )

                with t_p2:
                    p2_txt = res.get("ambiente_prompt", "")
                    render_copy_button(
                        p2_txt,
                        label="📋 Copiar Ambiente (Foto 2)",
                        key=f"wm_cp_p2_{ck}_{gen_id}",
                        extra_link_url="https://accounts.google.com/AccountChooser?continue=https://gemini.google.com/app",
                        extra_link_label="♊ Gemini",
                    )
                    st.text_area(
                        "Prompt Ambiente",
                        p2_txt,
                        height=265,
                        key=f"wm_out_p2_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )

                with t_iso:
                    iso_txt = res.get("isometric_prompt", "")
                    render_copy_button(
                        iso_txt,
                        label="📋 Copiar Isométrico",
                        key=f"wm_cp_iso_{ck}_{gen_id}",
                        extra_link_url="https://accounts.google.com/AccountChooser?continue=https://gemini.google.com/app",
                        extra_link_label="♊ Gemini",
                    )
                    st.text_area(
                        "Prompt Isométrico",
                        iso_txt,
                        height=265,
                        key=f"wm_out_iso_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )

                with t_en:
                    en_txt = res.get("english_prompt", "")
                    render_copy_button(
                        en_txt,
                        label=f"📋 Copy English ({res.get('bg_hex', '#F2EFEA')})",
                        key=f"wm_cp_en_{ck}_{gen_id}",
                        extra_link_url="https://accounts.google.com/AccountChooser?continue=https://aistudio.google.com/",
                        extra_link_label="⚡ AI Studio",
                    )
                    st.text_area(
                        "English Prompt",
                        en_txt,
                        height=265,
                        key=f"wm_out_en_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )
