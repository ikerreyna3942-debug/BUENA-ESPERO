"""
Interfaz del Botón 🌐 Web — Paquete completo para `creatamuebles.com` (1080 × 1080 px).

Incluye:
  * Barra de 1 sola línea con SKU / Mueble / Medidas (autocompletado desde Google Sheets).
  * Subida múltiple de fotos del mueble en cualquier orden (clic o arrastrar/soltar) +
    a un lado selector opcional de cambio de tela y/o madera (subida local o catálogo Drive diferido).
  * Los 8 prompts de fotos exactos en 1 solo golpe anti-alucinación (1080 × 1080 px) + descripción web:
      1. Frontal (#FFFFFF 1080×1080)
      2. Lateral (#FFFFFF 1080×1080)
      3. Posición 3/4 mirando a la derecha (#FFFFFF 1080×1080)
      4. Posición posterior 3/4 mirando a la derecha (#FFFFFF 1080×1080)
      5. Trasera (#FFFFFF 1080×1080)
      6. Desde arriba (#FFFFFF 1080×1080)
      7. Isométrico técnico CAD blanco y negro con cotas (analizando todas las fotos)
      8. Ambiente lifestyle estilo creatamuebles.com (1080×1080)
      + Descripción del mueble lista para publicar en creatamuebles.com
  * Bajo consumo de RAM para Render Free (512 MB), celular y PC escritorio.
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
from services.web_prompt_service import web_prompt_service


def _clear_web_form_state() -> None:
    """Limpia fotos, tela/madera, SKU, medidas, notas y resultado sin reiniciar la carpeta."""
    old_ck = int(st.session_state.get("clear_key_web", 0))
    st.session_state["clear_key_web"] = old_ck + 1
    st.session_state.pop("web_result", None)
    st.session_state.pop(f"web_gen_id_{old_ck}", None)
    st.session_state.pop(f"web_notas_{old_ck}", None)
    st.session_state.pop(f"web_use_drive_{old_ck}", None)
    st.session_state.pop(f"web_drive_q_{old_ck}", None)
    st.session_state.pop(f"web_drive_sel_{old_ck}", None)
    st.session_state.pop(f"web_drive_fabric_{old_ck}", None)
    st.session_state.pop(f"web_drive_wood_{old_ck}", None)
    st.session_state.pop("sku_loaded_data_web", None)
    st.session_state.pop("sku_last_searched_web", None)
    st.session_state["_web_reset_sku_widgets"] = True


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


def render_prompt_studio_web() -> None:
    if "clear_key_web" not in st.session_state:
        st.session_state["clear_key_web"] = 0
    ck = int(st.session_state["clear_key_web"])

    if st.session_state.pop("_web_reset_sku_widgets", False):
        st.session_state["sku_input_web"] = ""
        st.session_state["field_tipo_web"] = ""
        st.session_state["field_medidas_web"] = ""
        st.session_state["field_sku_col_aa_web"] = ""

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
        c_web_app, c_web_sku = st.columns([0.48, 3.52], vertical_alignment="center")
        with c_web_app:
            app_photo_web = st.checkbox(
                APP_PHOTO_BUTTON_LABEL,
                value=bool(st.session_state.get("web_keep_app_photo", False)),
                key="web_keep_app_photo",
                help=APP_PHOTO_HELP_ES,
            )
        with c_web_sku:
            sku = render_sku_autofill_bar("web", inline_header=True)
        sku_code = (sku.get("sku") or "").strip().upper()
        tipo_mueble = (sku.get("tipo_mueble") or "").strip()
        medidas_final = (sku.get("medidas") or "").strip()

    col_work, col_out = st.columns([1.2, 1.3], gap="small")

    with col_work:
        with st.container(border=True):
            # Fila principal lado a lado: Fotos del mueble | Cambio opcional de Tela / Madera
            c_furn, c_mat = st.columns([1.25, 1.0], gap="small")
            with c_furn:
                st.caption("🛋️ Fotos del mueble (1080×1080)")
                up_photos = st.file_uploader(
                    "Fotos del mueble",
                    type=IMG_TYPES,
                    accept_multiple_files=True,
                    key=f"web_up_{ck}",
                    label_visibility="collapsed",
                )
            with c_mat:
                mat_opts = ["Original (sin cambio)", "🧵 Cambio de tela", "🪵 Cambio de madera", "🧵+🪵 Tela y madera"]
                if st.session_state.get("web_keep_mat_mode") not in mat_opts:
                    st.session_state["web_keep_mat_mode"] = mat_opts[0]
                mat_sel = st.selectbox(
                    "Material",
                    mat_opts,
                    key="web_keep_mat_mode",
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
                        key=f"web_up_fabric_{ck}",
                        label_visibility="collapsed",
                    )
                if want_wood:
                    up_wood = st.file_uploader(
                        "Madera",
                        type=IMG_TYPES,
                        accept_multiple_files=False,
                        key=f"web_up_wood_{ck}",
                        label_visibility="collapsed",
                    )

            # Catálogo Drive diferido (muebles + telas + maderas solo si se activa)
            use_drive = st.checkbox(
                "📂 Buscar en Drive (Muebles / Telas / Maderas)",
                value=False,
                key=f"web_use_drive_{ck}",
            )
            label_to_item: Dict[str, Dict[str, str]] = {}
            sel_drive_labels: List[str] = []
            drive_fabric_item: Optional[Dict[str, str]] = None
            drive_wood_item: Optional[Dict[str, str]] = None

            if use_drive:
                tick = int(st.session_state.get("v9_render_tick", 0))
                all_muebles_cat, all_telas_cat, all_maderas_cat = cargar_todo_catalogo_v9(tick)

                folder_labels = list(FURNITURE_FOLDER_CHOICES.keys())
                if st.session_state.get("web_keep_folder") not in folder_labels:
                    st.session_state["web_keep_folder"] = folder_labels[0]

                c_dir, c_q = st.columns([1.0, 1.35], gap="small", vertical_alignment="center")
                with c_dir:
                    folder_label = st.selectbox(
                        "Carpeta",
                        folder_labels,
                        key="web_keep_folder",
                        label_visibility="collapsed",
                    )
                    folder_key = FURNITURE_FOLDER_CHOICES[folder_label]
                with c_q:
                    drive_q = st.text_input(
                        "Buscar en Drive",
                        key=f"web_drive_q_{ck}",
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

                prev_sel = list(st.session_state.get(f"web_drive_sel_{ck}", []) or [])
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
                        key=f"web_drive_sel_{ck}",
                        placeholder="📂 Elegir fotos de mueble de Drive",
                        label_visibility="collapsed",
                    )

                if want_fabric and all_telas_cat:
                    t_map = {str(t.get("name") or "").strip(): t for t in all_telas_cat if str(t.get("name") or "").strip()}
                    t_sel = st.selectbox(
                        "Tela Drive",
                        ["(Elegir tela de Drive)"] + list(t_map.keys()),
                        key=f"web_drive_fabric_{ck}",
                        label_visibility="collapsed",
                    )
                    drive_fabric_item = t_map.get(t_sel)

                if want_wood and all_maderas_cat:
                    w_map = {str(w.get("name") or "").strip(): w for w in all_maderas_cat if str(w.get("name") or "").strip()}
                    w_sel = st.selectbox(
                        "Madera Drive",
                        ["(Elegir madera de Drive)"] + list(w_map.keys()),
                        key=f"web_drive_wood_{ck}",
                        label_visibility="collapsed",
                    )
                    drive_wood_item = w_map.get(w_sel)

            # Resolver fotos de mueble + muestras opcionales de tela/madera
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
                render_v9_photos_strip_76(strip_items, key_prefix=f"web_{ck}")

            notas = st.text_input(
                "Notas",
                key=f"web_notas_{ck}",
                placeholder="📝 Notas opcionales",
                label_visibility="collapsed",
            )

            b_gen, b_clr = st.columns([1.65, 0.75], gap="small")
            with b_gen:
                go_clicked = st.button(
                    "📄 Generar Página (8 fotos)",
                    type="primary",
                    use_container_width=True,
                    key=f"web_btn_go_{ck}",
                )
            with b_clr:
                st.button(
                    "🗑️ Borrar",
                    use_container_width=True,
                    key="web_btn_clear",
                    on_click=_clear_web_form_state,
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
                    with st.spinner(f"Analizando {len(photos_pairs)} foto(s) para Página 1080×1080..."):
                        res = web_prompt_service.build_web_pack(
                            photos_pairs,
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
                            app_photo_mode=bool(app_photo_web),
                        )
                    gen_id = int(st.session_state.get(f"web_gen_id_{ck}", 0)) + 1
                    st.session_state[f"web_gen_id_{ck}"] = gen_id
                    st.session_state["web_result"] = res
                    gc.collect()

    with col_out:
        res = st.session_state.get("web_result")
        gen_id = int(st.session_state.get(f"web_gen_id_{ck}", 0))
        with st.container(border=True):
            if not res:
                st.text_area(
                    "Paquete Web",
                    "",
                    height=280,
                    key=f"web_empty_{ck}",
                    label_visibility="collapsed",
                    disabled=True,
                )
            else:
                analyses = res.get("photo_analyses") or []
                meta_bits = [f"📐 {res.get('target_size', '1080 x 1080 px')}"]
                if analyses:
                    meta_bits.append(f"📸 {len(analyses)} foto(s)")
                if res.get("has_fabric_change"):
                    meta_bits.append("🧵 Tela")
                if res.get("has_wood_change"):
                    meta_bits.append("🪵 Madera")
                if res.get("sku_code"):
                    meta_bits.append(f"SKU {res['sku_code']}")
                if res.get("medidas_texto"):
                    meta_bits.append(f"📏 {res['medidas_texto']}")
                st.caption(" · ".join(meta_bits))

                items = res.get("items") or []
                photo_items = [it for it in items if it.get("kind") == "image"]

                t_all, t_iso, t_desc, t_one = st.tabs(["📦 Todo (8 fotos)", "📐 Isométrico", "📝 Descripción", "🔢 Fotos (1–8)"])

                with t_all:
                    m_txt = res.get("master_prompt", "")
                    render_copy_button(
                        m_txt,
                        label="📋 Copiar todo (8 fotos)",
                        key=f"web_cp_all_{ck}_{gen_id}",
                        extra_link_url="https://accounts.google.com/AccountChooser?continue=https://gemini.google.com/app",
                        extra_link_label="♊ Gemini",
                    )
                    st.text_area(
                        "Paquete Completo",
                        m_txt,
                        height=280,
                        key=f"web_out_all_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )

                with t_iso:
                    iso_txt = res.get("isometric_prompt", "")
                    render_copy_button(
                        iso_txt,
                        label="📋 Copiar Isométrico",
                        key=f"web_cp_iso_{ck}_{gen_id}",
                        extra_link_url="https://accounts.google.com/AccountChooser?continue=https://gemini.google.com/app",
                        extra_link_label="♊ Gemini",
                    )
                    st.text_area(
                        "Prompt Isométrico",
                        iso_txt,
                        height=280,
                        key=f"web_out_iso_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )

                with t_desc:
                    d_txt = res.get("description_web", "")
                    render_copy_button(
                        d_txt,
                        label="📋 Copiar descripción",
                        key=f"web_cp_desc_{ck}_{gen_id}",
                        extra_link_url="https://creatamuebles.com/",
                        extra_link_label="🌐 creatamuebles.com",
                    )
                    st.text_area(
                        "Descripción Web",
                        d_txt,
                        height=220,
                        key=f"web_out_desc_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )

                with t_one:
                    if photo_items:
                        titles = [it["title"] for it in photo_items]
                        sel_title = st.selectbox(
                            "Vista",
                            titles,
                            key=f"web_sel_view_{ck}_{gen_id}",
                            label_visibility="collapsed",
                        )
                        cur_item = next((it for it in photo_items if it["title"] == sel_title), photo_items[0])
                        cur_txt = cur_item.get("prompt", "")
                        render_copy_button(
                            cur_txt,
                            label=f"📋 Copiar ({cur_item['num']}/8)",
                            key=f"web_cp_one_{cur_item['id']}_{ck}_{gen_id}",
                            extra_link_url="https://accounts.google.com/AccountChooser?continue=https://aistudio.google.com/",
                            extra_link_label="⚡ AI Studio",
                        )
                        st.text_area(
                            "Prompt Vista",
                            cur_txt,
                            height=260,
                            key=f"web_out_one_{cur_item['id']}_{ck}_{gen_id}",
                            label_visibility="collapsed",
                        )
