"""
Interfaz de Generación de Prompts para Video 360° de Muebles (Gemini / Google AI Studio / Gema / Veo).

Cumple estrictamente las reglas del proyecto y optimización de memoria para Render Free (512 MB) y celular:
  * Encabezado compacto de 1 sola línea con barra opcional de SKU / Mueble / Medidas.
  * Subida libre de múltiples fotos por clic o arrastrar/soltar en cualquier orden.
  * Carga diferida (lazy) del catálogo de Drive únicamente cuando el usuario decide buscar en Drive.
  * Tira de vistas previas de 76x76 px con zoom al pasar el cursor y botón 🖼️ Copiar foto.
  * Cero duplicación de bytes pesados en session_state ni iframes base64 gigantes al copiar texto.
  * Cero credenciales en interfaz y cero elementos o textos extra no solicitados.
"""

from __future__ import annotations

import gc
import hashlib
import unicodedata
from typing import Any, Dict, List, Tuple

import streamlit as st

from modules.prompt_studio_v9 import (
    FURNITURE_FOLDER_CHOICES,
    IMG_TYPES,
    _load_catalog_item_bytes,
    cargar_todo_catalogo_v9,
    render_v9_photos_strip_76 as render_v8_photos_strip_76,
)
from modules.sku_banner import render_sku_autofill_bar
from modules.ui_helpers import (
    release_drag_only_uploader_guard,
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
    st.session_state.pop(f"video360_drive_q_{old_ck}", None)
    st.session_state.pop(f"video360_drive_sel_{old_ck}", None)
    st.session_state.pop(f"video360_use_drive_{old_ck}", None)
    st.session_state.pop("sku_loaded_data_video360", None)
    st.session_state.pop("sku_last_searched_video360", None)
    st.session_state["_video360_reset_sku_widgets"] = True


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


def _safe_read_uploaded_files(files: Any) -> Tuple[List[bytes], List[str], List[str]]:
    """Lee archivos subidos de forma defensiva sin romper el lote si 1 archivo falla."""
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


def _collect_all_video360_photos(
    uploaded_files: Any,
    selected_labels: List[str],
    label_to_item: Dict[str, Dict[str, str]],
) -> Tuple[List[Tuple[str, bytes, str]], List[str]]:
    """Reúne TODAS las fotos (subidas + catálogo Drive/local) sin importar el orden."""
    collected: List[Tuple[str, bytes, str]] = []
    seen_hashes = set()

    u_bytes, u_names, failed = _safe_read_uploaded_files(uploaded_files)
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


def render_prompt_studio_video_360() -> None:
    if "clear_key_video360" not in st.session_state:
        st.session_state["clear_key_video360"] = 0
    ck = int(st.session_state["clear_key_video360"])

    if st.session_state.pop("_video360_reset_sku_widgets", False):
        st.session_state["sku_input_video360"] = ""
        st.session_state["field_tipo_video360"] = ""
        st.session_state["field_medidas_video360"] = ""
        st.session_state["field_sku_col_aa_video360"] = ""

    # Permitir clic normal + arrastrar/soltar múltiples fotos sin bloqueo drag-only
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
    padding: 8px 10px !important;
    min-height: 58px !important;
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

    # Encabezado de 1 sola línea: app | SKU / Mueble / Medidas (opcionales)
    from services.app_photo_preset import APP_PHOTO_BUTTON_LABEL, APP_PHOTO_HELP_ES

    with st.container(border=True):
        c_vid_app, c_vid_sku = st.columns([0.48, 3.52], vertical_alignment="center")
        with c_vid_app:
            app_photo_vid = st.checkbox(
                APP_PHOTO_BUTTON_LABEL,
                value=bool(st.session_state.get("video360_keep_app_photo", False)),
                key="video360_keep_app_photo",
                help=APP_PHOTO_HELP_ES,
            )
        with c_vid_sku:
            sku = render_sku_autofill_bar("video360", inline_header=True)
        sku_code = (sku.get("sku") or "").strip().upper()
        tipo_mueble = (sku.get("tipo_mueble") or "").strip()
        medidas_final = (sku.get("medidas") or "").strip()

    col_work, col_out = st.columns([1.15, 1.35], gap="small")

    with col_work:
        with st.container(border=True):
            # Subida principal por clic o arrastrar/soltar (múltiples fotos en cualquier orden)
            up_photos = st.file_uploader(
                "Elegir o arrastrar fotos del mueble (en cualquier orden)",
                type=IMG_TYPES,
                accept_multiple_files=True,
                key=f"video360_up_{ck}",
                label_visibility="collapsed",
            )

            # Catálogo Drive diferido (se carga solo si el usuario activa Drive para ahorrar RAM en Render/móvil)
            use_drive = st.checkbox(
                "📂 Buscar fotos en Drive",
                value=False,
                key=f"video360_use_drive_{ck}",
            )
            label_to_item: Dict[str, Dict[str, str]] = {}
            sel_drive_labels: List[str] = []
            if use_drive:
                tick = int(st.session_state.get("v9_render_tick", 0))
                all_muebles_cat, _, _ = cargar_todo_catalogo_v9(tick)
                folder_labels = list(FURNITURE_FOLDER_CHOICES.keys())
                if st.session_state.get("video360_keep_folder") not in folder_labels:
                    st.session_state["video360_keep_folder"] = folder_labels[0]

                c_dir, c_q = st.columns([1.0, 1.35], gap="small", vertical_alignment="center")
                with c_dir:
                    folder_label = st.selectbox(
                        "Carpeta",
                        folder_labels,
                        key="video360_keep_folder",
                        label_visibility="collapsed",
                    )
                    folder_key = FURNITURE_FOLDER_CHOICES[folder_label]
                with c_q:
                    drive_q = st.text_input(
                        "Buscar en Drive",
                        key=f"video360_drive_q_{ck}",
                        placeholder="🔍 Buscar en Drive",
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

                prev_sel = list(st.session_state.get(f"video360_drive_sel_{ck}", []) or [])
                q_norm = _norm_search(drive_q)
                if q_norm:
                    tokens = [t for t in q_norm.split() if t]
                    matched = [
                        lbl for lbl in all_labels
                        if all(tok in _norm_search(lbl) for tok in tokens)
                    ][:60]
                else:
                    matched = all_labels[:60]

                visible_options = list(dict.fromkeys(prev_sel + matched))
                if visible_options:
                    sel_drive_labels = st.multiselect(
                        "Drive",
                        options=visible_options,
                        key=f"video360_drive_sel_{ck}",
                        placeholder="📂 Elegir fotos de Drive",
                        label_visibility="collapsed",
                    )

            all_photos_triples, failed_files = _collect_all_video360_photos(
                up_photos,
                sel_drive_labels,
                label_to_item,
            )
            if failed_files:
                st.warning(f"No se pudieron leer: {', '.join(failed_files[:4])}")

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
                    eff_tipo = tipo_mueble
                    eff_medidas = medidas_final
                    if sku_code and not eff_medidas:
                        from services.sheets_service import sheets_service
                        sku_info = sheets_service.get_furniture_by_sku(sku_code, force_refresh=True)
                        if sku_info:
                            eff_medidas = (sku_info.get("medidas") or "").strip()
                            if not eff_tipo:
                                eff_tipo = (sku_info.get("tipo_mueble") or sku_info.get("nombre") or "").strip()
                    photos_pairs = [(nm, raw) for nm, raw, _badge in all_photos_triples]
                    with st.spinner(f"Analizando {len(photos_pairs)} foto(s)..."):
                        res = video_prompt_service.build_video_360_prompts(
                            photos_pairs,
                            sku_code=sku_code,
                            tipo_mueble=eff_tipo,
                            medidas_texto=eff_medidas,
                            custom_notes=notas,
                            app_photo_mode=bool(app_photo_vid),
                        )
                    # Nunca guardar copias crudas pesadas de fotos en session_state (evita OOM en Render 512MB)
                    res.pop("copy_photos", None)
                    gen_id = int(st.session_state.get(f"video360_gen_id_{ck}", 0)) + 1
                    st.session_state[f"video360_gen_id_{ck}"] = gen_id
                    st.session_state["video360_result"] = res
                    gc.collect()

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

                t_vid, t_gem = st.tabs(["🎬 Prompt Video 360°", "💎 Instrucciones Gema"])
                with t_vid:
                    v_txt = res.get("video_prompt", "")
                    render_copy_button(
                        v_txt,
                        label="📋 Copiar",
                        key=f"video360_cp_main_{ck}_{gen_id}",
                        extra_link_url="https://accounts.google.com/AccountChooser?continue=https://gemini.google.com/app",
                        extra_link_label="♊ Gemini",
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
