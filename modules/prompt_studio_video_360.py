"""
Interfaz de Generación de Prompts para Video 360° de Muebles (Gemini / Google AI Studio / Gema / Veo).

Cumple estrictamente las reglas del proyecto:
  * Encabezado compacto de 1 sola línea con barra opcional de SKU / Mueble / Medidas.
  * Selección de múltiples fotos desde Drive/local (RENDER, SUBIR, Cotización, SM S Mueblería)
    o arrastrando/subiendo cualquier cantidad de fotos en cualquier orden.
  * Tira de vistas previas de 76x76 px con zoom al pasar el cursor y botón 🖼️ Copiar foto.
  * Cero credenciales en interfaz y cero elementos o textos extra no solicitados.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Tuple

import streamlit as st

from modules.prompt_studio_v8 import render_v8_photos_strip_76
from modules.prompt_studio_v9 import (
    FURNITURE_FOLDER_CHOICES,
    IMG_TYPES,
    _load_catalog_item_bytes,
    _read_files,
    cargar_todo_catalogo_v9,
)
from modules.sku_banner import render_sku_autofill_bar
from modules.ui_helpers import (
    inject_drag_only_uploader_guard,
    render_copy_button,
)
from services.video_prompt_service import video_prompt_service


def _clear_video360_form_state() -> None:
    """Limpia fotos, SKU, medidas, notas y resultado sin reiniciar la carpeta elegida."""
    old_ck = int(st.session_state.get("clear_key_video360", 0))
    st.session_state["clear_key_video360"] = old_ck + 1
    st.session_state.pop("video360_result", None)
    st.session_state.pop(f"video360_gen_id_{old_ck}", None)
    st.session_state.pop(f"video360_notas_{old_ck}", None)
    st.session_state.pop(f"video360_drive_sel_{old_ck}", None)
    st.session_state.pop("sku_loaded_data_video360", None)
    st.session_state.pop("sku_last_searched_video360", None)
    st.session_state["_video360_reset_sku_widgets"] = True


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


def _collect_all_video360_photos(
    uploaded_files: Any,
    selected_labels: List[str],
    label_to_item: Dict[str, Dict[str, str]],
) -> List[Tuple[str, bytes, str]]:
    """Reúne TODAS las fotos (subidas + catálogo Drive/local) sin importar el orden."""
    collected: List[Tuple[str, bytes, str]] = []
    seen_hashes = set()

    u_bytes, u_names = _read_files(uploaded_files)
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
            continue
        sig = hashlib.sha1(raw[:8192] + raw[-8192:] + str(len(raw)).encode("ascii")).hexdigest()
        if sig in seen_hashes:
            continue
        seen_hashes.add(sig)
        fname = str(item.get("filename") or item.get("name") or "mueble.jpg")
        badge = str(item.get("source") or "Drive")
        collected.append((fname, raw, badge))

    return collected


def render_prompt_studio_video_360() -> None:
    if "clear_key_video360" not in st.session_state:
        st.session_state["clear_key_video360"] = 0
    ck = int(st.session_state["clear_key_video360"])

    if st.session_state.pop("_video360_reset_sku_widgets", False):
        st.session_state["sku_input_video360"] = ""
        st.session_state["field_tipo_video360"] = ""
        st.session_state["field_medidas_video360"] = ""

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
    padding: 2px 3px !important;
    min-height: 30px !important;
    overflow: hidden !important;
}
section[data-testid="stFileUploaderDropzone"] svg,
section[data-testid="stFileUploaderDropzone"] small,
section[data-testid="stFileUploaderDropzone"] span[data-testid="stMarkdownContainer"],
div[data-testid="stFileUploaderDropzoneInstructions"] {
    display: none !important;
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
    inject_drag_only_uploader_guard()

    # Encabezado de 1 sola línea: SKU / Mueble / Medidas (opcionales)
    with st.container(border=True):
        sku = render_sku_autofill_bar("video360", inline_header=True)
        sku_code = (sku.get("sku") or "").strip().upper()
        tipo_mueble = (sku.get("tipo_mueble") or "").strip()
        medidas_final = (sku.get("medidas") or "").strip()

    tick = int(st.session_state.get("v9_render_tick", 0))
    all_muebles_cat, _, _ = cargar_todo_catalogo_v9(tick)

    col_work, col_out = st.columns([1.15, 1.35], gap="small")

    with col_work:
        with st.container(border=True):
            folder_labels = list(FURNITURE_FOLDER_CHOICES.keys())
            if st.session_state.get("video360_keep_folder") not in folder_labels:
                st.session_state["video360_keep_folder"] = folder_labels[0]

            c_dir, c_up = st.columns([1.0, 1.2], gap="small", vertical_alignment="center")
            with c_dir:
                folder_label = st.selectbox(
                    "Carpeta",
                    folder_labels,
                    key="video360_keep_folder",
                    label_visibility="collapsed",
                )
                folder_key = FURNITURE_FOLDER_CHOICES[folder_label]
            with c_up:
                up_photos = st.file_uploader(
                    "Fotos del mueble",
                    type=IMG_TYPES,
                    accept_multiple_files=True,
                    key=f"video360_up_{ck}",
                    label_visibility="collapsed",
                )

            filtered_cat = _filter_catalog_by_folder(all_muebles_cat, folder_key)
            label_to_item: Dict[str, Dict[str, str]] = {}
            cat_options: List[str] = []
            for it in filtered_cat:
                nm = str(it.get("name") or "").strip()
                src = str(it.get("source") or "").strip()
                if not nm:
                    continue
                lbl = f"[{src}] {nm}" if (folder_key == "ALL" and src) else nm
                if lbl in label_to_item:
                    continue
                label_to_item[lbl] = it
                cat_options.append(lbl)

            sel_drive_labels = st.multiselect(
                "Drive",
                options=cat_options,
                key=f"video360_drive_sel_{ck}",
                placeholder="📂 Buscar y elegir fotos de Drive (en cualquier orden)",
                label_visibility="collapsed",
            )

            all_photos_triples = _collect_all_video360_photos(up_photos, sel_drive_labels, label_to_item)
            if all_photos_triples:
                render_v8_photos_strip_76(
                    [(nm, raw, f"Foto {i} · {badge}") for i, (nm, raw, badge) in enumerate(all_photos_triples, start=1)],
                    key_prefix=f"video360_{ck}",
                )

            notas = st.text_input(
                "Notas",
                key=f"video360_notas_{ck}",
                placeholder="📝 Notas opcionales",
                label_visibility="collapsed",
            )

            b_gen, b_clr = st.columns([1.65, 0.75], gap="small")
            with b_gen:
                go_clicked = st.button(
                    "🎬 Generar Prompt Video 360°",
                    type="primary",
                    use_container_width=True,
                    key=f"video360_btn_go_{ck}",
                )
            with b_clr:
                st.button(
                    "🗑️ Borrar",
                    use_container_width=True,
                    key="video360_btn_clear",
                    on_click=_clear_video360_form_state,
                )

            if go_clicked:
                if not all_photos_triples:
                    st.error("Sube o selecciona al menos 1 foto del mueble.")
                else:
                    photos_pairs = [(nm, raw) for nm, raw, _badge in all_photos_triples]
                    with st.spinner(f"Analizando {len(photos_pairs)} foto(s)..."):
                        res = video_prompt_service.build_video_360_prompts(
                            photos_pairs,
                            sku_code=sku_code,
                            tipo_mueble=tipo_mueble,
                            medidas_texto=medidas_final,
                            custom_notes=notas,
                        )
                    res["copy_photos"] = photos_pairs
                    gen_id = int(st.session_state.get(f"video360_gen_id_{ck}", 0)) + 1
                    st.session_state[f"video360_gen_id_{ck}"] = gen_id
                    st.session_state["video360_result"] = res

    with col_out:
        res = st.session_state.get("video360_result")
        gen_id = int(st.session_state.get(f"video360_gen_id_{ck}", 0))
        with st.container(border=True):
            if not res:
                st.text_area(
                    "Prompt Video 360°",
                    "",
                    height=260,
                    key=f"video360_empty_{ck}",
                    label_visibility="collapsed",
                    disabled=True,
                )
            else:
                analyses = res.get("photo_analyses") or []
                if analyses:
                    roles_str = " · ".join(
                        f"#{a.get('index')} {a.get('view_label_es', '')}"
                        for a in analyses
                    )
                    st.caption(f"📸 {len(analyses)} foto(s): {roles_str}")

                copy_photos = res.get("copy_photos") or []
                t_vid, t_gem = st.tabs(["🎬 Prompt Video 360°", "💎 Instrucciones Gema"])
                with t_vid:
                    v_txt = res.get("video_prompt", "")
                    render_copy_button(
                        v_txt,
                        label="📋 Copiar",
                        key=f"video360_cp_main_{ck}_{gen_id}",
                        extra_link_url="https://accounts.google.com/AccountChooser?continue=https://gemini.google.com/app",
                        extra_link_label="♊ Gemini",
                        photos=copy_photos,
                    )
                    st.text_area(
                        "Prompt Video 360°",
                        v_txt,
                        height=280,
                        key=f"video360_out_main_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )
                with t_gem:
                    g_txt = res.get("gem_instructions", "")
                    render_copy_button(
                        g_txt,
                        label="📋 Copiar Gema",
                        key=f"video360_cp_gem_{ck}_{gen_id}",
                        extra_link_url="https://accounts.google.com/AccountChooser?continue=https://aistudio.google.com/",
                        extra_link_label="⚡ AI Studio",
                    )
                    st.text_area(
                        "Instrucciones Gema",
                        g_txt,
                        height=250,
                        key=f"video360_out_gem_{ck}_{gen_id}",
                        label_visibility="collapsed",
                    )
