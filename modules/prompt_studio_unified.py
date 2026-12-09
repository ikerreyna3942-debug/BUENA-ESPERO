"""Interfaz visual V6 · Unificado — Diseño ultra-limpio idéntico a V8 conservando modos, botones y motor V6."""

from __future__ import annotations

import io
import zipfile
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from modules.prompt_studio_v8 import (
    FURNITURE_FOLDER_CHOICES,
    IMG_TYPES,
    _load_catalog_item_bytes,
    _read_files,
    cargar_todo_catalogo_v8,
    invalidate_v8_catalog_caches,
    render_v8_photos_strip_76,
)
from modules.sku_banner import render_sku_autofill_bar
from modules.ui_helpers import (
    apply_integrated_prompt_fields,
    fetch_alta_fotos_images,
    inject_drag_only_uploader_guard,
    integrate_user_comment_into_prompt,
    render_copy_button,
)
from services import unified_prompt_service as ups
from services.sheets_service import sheets_service

MATERIAL_MODES = {
    "Solo madera": "wood_only",
    "Solo tela": "fabric_only",
    "Madera + tela": "dual",
}
VIEW_LABELS = {
    "vista_frontal": "Vista 1 · Frontal 0°",
    "vista_perspectiva_3_4": "Vista 2 · 3/4 Perspectiva 45°",
    "vista_lateral": "Vista 3 · Lateral 90°",
    "vista_picada_alta": "Vista 4 · Picada alta 65°",
    "vista_superior_cenital": "Vista 5 · Superior cenital 90°",
    "vista_plano_tecnico": "Vista 6 · Plano técnico con medidas",
    "vista_entorno_cliente": "Vista 7 · Entorno casa de cliente",
}


def _clear_v6_form() -> None:
    """Limpia fotos, SKU, notas y resultados SIN reiniciar el modo ni sub-opciones elegidas."""
    prefixes = (
        "uni_sb_",
        "uni_up_",
        "uni_notas_",
        "uni_picked_",
        "uni_apply_pick_",
        "uni_ign_up_",
        "uni_cur_up_sig_",
        "uni_pop_",
        "uni_txt_",
        "uni_cp_",
        "uni_m_",
        "uni_cpm_",
        "uni_dl_",
        "uni_refs_",
        "sku_last_uni",
        "sku_data_uni",
        "sku_err_uni",
        "sku_last_loaded_uni",
        "sku_loaded_data_uni",
        "sku_last_searched_uni",
    )
    for k in list(st.session_state.keys()):
        if k.startswith(prefixes) or k in ("uni_result", "last_studio_result"):
            st.session_state.pop(k, None)
    st.session_state["_uni_reset_sku_widgets"] = True
    st.session_state["clear_key_uni"] = int(st.session_state.get("clear_key_uni", 0)) + 1


def _select_catalog_item_v6(
    kind: str,
    ck: int,
    label_icon: str,
    items: List[Dict[str, str]],
    accept_multiple: bool = False,
) -> Tuple[List[bytes], List[str], str]:
    sel_key = f"uni_sb_{kind}_{ck}"
    up_key = f"uni_up_{kind}_{ck}"
    items_eff: List[Dict[str, Any]] = list(items)
    picked_item = st.session_state.get(f"uni_picked_item_{kind}_{ck}")
    if isinstance(picked_item, dict) and str(picked_item.get("name") or "").strip():
        p_nm = str(picked_item.get("name") or "").strip()
        if not any(str(it.get("name") or "").strip() == p_nm for it in items_eff):
            items_eff = [picked_item] + items_eff

    names = [str(it.get("name") or "").strip() for it in items_eff if str(it.get("name") or "").strip()]
    placeholder_opt = f"{label_icon} ({len(names)})"
    options = [placeholder_opt] + names

    apply_flag = f"uni_apply_pick_{kind}_{ck}"
    picked = st.session_state.pop(apply_flag, None)
    if picked and picked in options:
        st.session_state[sel_key] = picked
    elif st.session_state.get(sel_key) not in options:
        st.session_state[sel_key] = placeholder_opt

    c_sel, c_up = st.columns([1.85, 1.15], gap="small", vertical_alignment="center")
    with c_sel:
        chosen = st.selectbox(label_icon, options, key=sel_key, label_visibility="collapsed")
    with c_up:
        uploaded = st.file_uploader(
            f"Subir {label_icon}",
            type=IMG_TYPES,
            accept_multiple_files=accept_multiple,
            key=up_key,
            label_visibility="collapsed",
        )

    up_bytes, up_names = _read_files(uploaded)
    if up_bytes:
        up_sig = "|".join(f"{n}:{len(b)}" for n, b in zip(up_names, up_bytes))
        st.session_state[f"uni_cur_up_sig_{kind}_{ck}"] = up_sig
        if up_sig != st.session_state.get(f"uni_ign_up_{kind}_{ck}"):
            return up_bytes, up_names, "Upload"
    else:
        st.session_state[f"uni_cur_up_sig_{kind}_{ck}"] = ""

    if chosen and chosen != placeholder_opt:
        match = next((it for it in items_eff if str(it.get("name") or "").strip() == chosen), None)
        if match:
            raw = _load_catalog_item_bytes(match)
            if raw:
                fname = str(match.get("filename") or match.get("name") or chosen)
                src = str(match.get("source") or "Drive")
                return [raw], [fname], src
    return [], [], ""


def _render_item(item, idx, ck, gen_id=0, show_anchor_tip=True, copy_photos=None):
    if item.get("needs_anchor") and show_anchor_tip:
        st.caption("📌 Adjunta la **Vista 1** aprobada como **Imagen 2** junto con la foto original.")
    t_ais, t_dal = st.tabs(["AI Studio", "ChatGPT"])
    with t_ais:
        txt = item.get("google_ai_studio", "")
        render_copy_button(
            txt,
            label="📋 Copiar",
            key=f"uni_cp_ais_{idx}_{ck}_{gen_id}",
            extra_link_url="https://accounts.google.com/AccountChooser?continue=https://aistudio.google.com/",
            extra_link_label="⚡ AI Studio",
            photos=copy_photos,
        )
        st.text_area("Prompt", txt, height=175, key=f"uni_txt_ais_{idx}_{ck}_{gen_id}", label_visibility="collapsed")
    with t_dal:
        txt = item.get("chatgpt_dalle3", "")
        render_copy_button(
            txt,
            label="📋 Copiar",
            key=f"uni_cp_dal_{idx}_{ck}_{gen_id}",
            extra_link_url="https://chatgpt.com/",
            extra_link_label="🤖 ChatGPT",
            photos=copy_photos,
        )
        st.text_area("Prompt", txt, height=175, key=f"uni_txt_dal_{idx}_{ck}_{gen_id}", label_visibility="collapsed")
    if item.get("checklist"):
        with st.expander("✅ Checklist", expanded=False):
            for c in item.get("checklist", []):
                st.markdown(f"- {c}")


def _build_zip(res, mueble_name):
    _ = mueble_name
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, it in enumerate(res["items"], start=1):
            body = (
                f"--- GOOGLE AI STUDIO / GEMINI ---\n{it['google_ai_studio']}\n\n"
                f"--- CHATGPT / DALL-E 3 ---\n{it['chatgpt_dalle3']}\n\n"
                "--- CHECKLIST ---\n" + "\n".join(f"- {c}" for c in it.get("checklist", []))
            )
            z.writestr(f"{i:02d}_{it['id']}.txt", body)
        if res.get("master_ais"):
            z.writestr("00_prompt_maestro_secuencial.txt", res["master_ais"] + "\n\n=====\n\n" + res.get("master_dal", ""))
    return buf.getvalue()


_V6_POP_CAT_OPTIONS = ("🛋️ Muebles", "🚀 Alta de Fotos", "🧵 Telas", "🪵 Maderas", "🔄 Actualizar Drive")
_V6_POP_PICK_PLACEHOLDER = "➕ Seleccionar resultado…"


def _on_pop_cat_change_v6(ck: int) -> None:
    """Callback on_change para actualizar Drive y reiniciar selector antes de instanciar widgets."""
    cat_key = f"uni_pop_cat_{ck}"
    if st.session_state.get(cat_key) == "🔄 Actualizar Drive":
        st.session_state[cat_key] = "🛋️ Muebles"
        sheets_service._invalidate_drive_catalog_caches()
        sheets_service._resolved_folder_ids.clear()
        invalidate_v8_catalog_caches()
        st.session_state["v8_render_tick"] = int(st.session_state.get("v8_render_tick", 0)) + 1


def _on_pop_pick_change_v6(ck: int, target_kind: str) -> None:
    """Callback on_change para aplicar resultado elegido y reiniciar el selector."""
    pick_key = f"uni_pop_pick_{ck}"
    chosen = st.session_state.get(pick_key)
    if chosen and chosen != _V6_POP_PICK_PLACEHOLDER:
        st.session_state[f"uni_apply_pick_{target_kind}_{ck}"] = chosen
        pop_map = st.session_state.get(f"uni_pop_item_map_{ck}") or {}
        if chosen in pop_map:
            st.session_state[f"uni_picked_item_{target_kind}_{ck}"] = dict(pop_map[chosen])
        cur_sig = st.session_state.get(f"uni_cur_up_sig_{target_kind}_{ck}")
        if cur_sig:
            st.session_state[f"uni_ign_up_{target_kind}_{ck}"] = cur_sig
        st.session_state[pick_key] = _V6_POP_PICK_PLACEHOLDER


def render_prompt_studio_unified():
    if "clear_key_uni" not in st.session_state:
        st.session_state.clear_key_uni = 0
    ck = int(st.session_state.clear_key_uni)
    pending_photo = st.session_state.pop("_pending_prompt_photo", None)
    if isinstance(pending_photo, dict) and (pending_photo.get("id") or pending_photo.get("bytes")):
        p_kind = pending_photo.get("kind") if pending_photo.get("kind") in ("mueble", "fabric", "wood") else "mueble"
        p_name = str(pending_photo.get("name") or pending_photo.get("filename") or "Foto").strip()
        st.session_state[f"uni_picked_item_{p_kind}_{ck}"] = dict(pending_photo)
        st.session_state[f"uni_apply_pick_{p_kind}_{ck}"] = p_name
        cur_sig = st.session_state.get(f"uni_cur_up_sig_{p_kind}_{ck}")
        if cur_sig:
            st.session_state[f"uni_ign_up_{p_kind}_{ck}"] = cur_sig
    if st.session_state.pop("_uni_reset_sku_widgets", False):
        st.session_state["sku_input_uni"] = ""
        st.session_state["field_tipo_uni"] = ""
        st.session_state["field_medidas_uni"] = ""

    # Estilo micro-compacto idéntico a V8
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
section[data-testid="stFileUploaderDropzone"] svg,
section[data-testid="stFileUploaderDropzone"] small,
section[data-testid="stFileUploaderDropzone"] span[data-testid="stMarkdownContainer"],
div[data-testid="stFileUploaderDropzoneInstructions"] {
    display: none !important;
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
    # ENCABEZADO DE 1 SOLA LÍNEA (IDÉNTICO A V8): MODO + SUB-OPCIÓN + SKU
    # =====================================================================
    with st.container(border=True):
        mode_labels = list(ups.MODES.values())
        if st.session_state.get("uni_keep_mode") not in mode_labels:
            st.session_state["uni_keep_mode"] = mode_labels[0]

        cur_mode_preview = next(
            (k for k, v in ups.MODES.items() if v == st.session_state["uni_keep_mode"]),
            "catalogo",
        )
        needs_sub = cur_mode_preview in ("vista_suelta", "material")

        if needs_sub:
            h_mode, h_sub, h_sku = st.columns([1.0, 1.0, 3.0], vertical_alignment="center")
        else:
            h_mode, h_sku = st.columns([1.15, 3.85], vertical_alignment="center")
            h_sub = None

        with h_mode:
            mode_label = st.selectbox(
                "Modo",
                mode_labels,
                key="uni_keep_mode",
                label_visibility="collapsed",
            )
            mode = next(k for k, v in ups.MODES.items() if v == mode_label)

        vista_id = "vista_frontal"
        material_mode = "wood_only"
        if h_sub is not None:
            with h_sub:
                if mode == "vista_suelta":
                    view_labels = list(VIEW_LABELS.values())
                    if st.session_state.get("uni_keep_vista") not in view_labels:
                        st.session_state["uni_keep_vista"] = view_labels[0]
                    vsel = st.selectbox("Vista", view_labels, key="uni_keep_vista", label_visibility="collapsed")
                    vista_id = next(k for k, v in VIEW_LABELS.items() if v == vsel)
                elif mode == "material":
                    mat_labels = list(MATERIAL_MODES.keys())
                    if st.session_state.get("uni_keep_matmode") not in mat_labels:
                        st.session_state["uni_keep_matmode"] = mat_labels[0]
                    msel = st.selectbox("Material", mat_labels, key="uni_keep_matmode", label_visibility="collapsed")
                    material_mode = MATERIAL_MODES[msel]

        with h_sku:
            sku = render_sku_autofill_bar("uni", inline_header=True)
            tipo = sku["tipo_mueble"]
            medidas_final = sku["medidas"]

    # =====================================================================
    # ÁREA PRINCIPAL (2 COLUMNAS IDÉNTICO A V8): INSUMOS | PROMPTS V6
    # =====================================================================
    tick = int(st.session_state.get("v8_render_tick", 0))
    all_muebles_cat, all_telas_cat, all_maderas_cat = cargar_todo_catalogo_v8(tick)

    col_work, col_out = st.columns([1.2, 1.3], gap="small")

    with col_work:
        with st.container(border=True):
            folder_labels = list(FURNITURE_FOLDER_CHOICES.keys())
            if st.session_state.get("uni_keep_folder") not in folder_labels:
                st.session_state["uni_keep_folder"] = folder_labels[0]

            c_dir, c_pop = st.columns([1.85, 1.95], gap="small", vertical_alignment="center")
            with c_dir:
                folder_label = st.selectbox(
                    "Carpeta de fotos",
                    folder_labels,
                    key="uni_keep_folder",
                    label_visibility="collapsed",
                )
                folder_key = FURNITURE_FOLDER_CHOICES[folder_label]

            if folder_key == "ALL":
                filtered_muebles = all_muebles_cat
            else:
                src_map = {
                    "RENDER": "RENDER",
                    "SUBIR": "SUBIR",
                    "COTIZACION": "Cotización",
                    "SM_MUEBLERIA": "SM S Mueblería",
                }
                want_src = src_map.get(folder_key, folder_key)
                filtered_muebles = [
                    m for m in all_muebles_cat if str(m.get("source") or "").upper() == want_src.upper()
                ]

            total_catalog = len(all_muebles_cat) + len(all_telas_cat) + len(all_maderas_cat)
            with c_pop:
                with st.popover(f"🔍 Buscar ({total_catalog})", use_container_width=True):
                    cat_key = f"uni_pop_cat_{ck}"
                    if st.session_state.get(cat_key) == "🔄 Actualizar Drive":
                        _on_pop_cat_change_v6(ck)
                        st.rerun()
                    elif st.session_state.get(cat_key) not in _V6_POP_CAT_OPTIONS:
                        st.session_state[cat_key] = "🛋️ Muebles"
                    p_cat = st.selectbox(
                        "Categoría",
                        list(_V6_POP_CAT_OPTIONS),
                        key=cat_key,
                        on_change=_on_pop_cat_change_v6,
                        args=(ck,),
                        label_visibility="collapsed",
                    )
                    q_txt = st.text_input(
                        "Buscar",
                        key=f"uni_pop_q_{ck}",
                        placeholder="🔍 Nombre de mueble, tela o madera…",
                        label_visibility="collapsed",
                    ).strip().upper()
                    if p_cat == "🧵 Telas":
                        pool, target_kind = all_telas_cat, "fabric"
                    elif p_cat == "🪵 Maderas":
                        pool, target_kind = all_maderas_cat, "wood"
                    elif p_cat == "🚀 Alta de Fotos":
                        pool, target_kind = fetch_alta_fotos_images(), "mueble"
                    else:
                        pool, target_kind = all_muebles_cat, "mueble"
                    item_map_v6: Dict[str, Dict[str, Any]] = {}
                    matches: List[str] = []
                    for x in pool:
                        nm_x = str(x.get("name") or "").strip()
                        if nm_x and (not q_txt or q_txt in nm_x.upper()) and nm_x not in item_map_v6:
                            item_map_v6[nm_x] = x
                            matches.append(nm_x)
                            if len(matches) >= 60:
                                break
                    st.session_state[f"uni_pop_item_map_{ck}"] = item_map_v6
                    pick_opts = [_V6_POP_PICK_PLACEHOLDER] + matches
                    pick_key = f"uni_pop_pick_{ck}"
                    if st.session_state.get(pick_key) not in pick_opts:
                        st.session_state[pick_key] = _V6_POP_PICK_PLACEHOLDER
                    st.selectbox(
                        "Resultados",
                        pick_opts,
                        key=pick_key,
                        on_change=_on_pop_pick_change_v6,
                        args=(ck, target_kind),
                        label_visibility="collapsed",
                    )

            m_bytes, m_names, m_source = _select_catalog_item_v6(
                "mueble", ck, "🛋️ Mueble", filtered_muebles, accept_multiple=True
            )

            needs_fabric = mode in ("catalogo", "vista_suelta") or (mode == "material" and material_mode in ("fabric_only", "dual"))
            needs_wood = mode in ("catalogo", "vista_suelta") or (mode == "material" and material_mode in ("wood_only", "dual"))

            t_bytes: List[bytes] = []
            t_names: List[str] = []
            t_source = ""
            if needs_fabric:
                t_bytes, t_names, t_source = _select_catalog_item_v6("fabric", ck, "🧵 Tela", all_telas_cat, accept_multiple=False)

            w_bytes: List[bytes] = []
            w_names: List[str] = []
            w_source = ""
            if needs_wood:
                w_bytes, w_names, w_source = _select_catalog_item_v6("wood", ck, "🪵 Madera", all_maderas_cat, accept_multiple=False)

            c_rlbl, c_rup = st.columns([1.85, 1.15], gap="small", vertical_alignment="center")
            with c_rlbl:
                st.caption("🖼️ Referencias (ejemplos)")
            with c_rup:
                ref_up_v6 = st.file_uploader(
                    "Referencias",
                    type=IMG_TYPES,
                    accept_multiple_files=True,
                    key=f"uni_refs_{ck}",
                    label_visibility="collapsed",
                )
            ref_bytes_v6, ref_names_v6 = _read_files(ref_up_v6)

            notas = st.text_input(
                "Notas",
                key=f"uni_notas_{ck}",
                placeholder="📝 Notas opcionales (se integran directo al prompt)",
                label_visibility="collapsed",
            )

            b_go, b_clr = st.columns([2.2, 1.0], gap="small")
            with b_go:
                go = st.button(f"🚀 {mode_label}", type="primary", use_container_width=True, key=f"uni_btn_go_{ck}")
            with b_clr:
                clr_clicked = st.button("🗑️ Borrar", use_container_width=True, key="uni_btn_clear")

            if clr_clicked:
                _clear_v6_form()
                st.rerun()

            status = st.empty()

            thumbs: List[Tuple[str, bytes, str]] = []
            for nm, raw in zip(m_names, m_bytes):
                thumbs.append((nm, raw, f"🛋️ {m_source or 'Mueble'}"))
            for wn, wb in zip(w_names, w_bytes):
                thumbs.append((wn, wb, f"🪵 {w_source or 'Madera'}"))
            for tn, tb in zip(t_names, t_bytes):
                thumbs.append((tn, tb, f"🧵 {t_source or 'Tela'}"))
            for rn, rb in zip(ref_names_v6, ref_bytes_v6):
                thumbs.append((rn, rb, "🖼️ Ejemplo"))
            if thumbs:
                render_v8_photos_strip_76(thumbs, key_prefix=f"uni_{ck}")

        if go:
            err = None
            if not m_bytes:
                err = "⚠️ Sube o selecciona al menos la foto del mueble."
            elif mode == "material" and material_mode in ("wood_only", "dual") and not w_bytes:
                err = "⚠️ Para cambiar madera selecciona o sube la muestra de madera."
            elif mode == "material" and material_mode in ("fabric_only", "dual") and not t_bytes:
                err = "⚠️ Para cambiar tela selecciona o sube la muestra de tela."
            if err:
                status.error(err)
            else:
                try:
                    from services.ai_prompt_service_v5 import ai_prompt_service_v5 as v5

                    name = m_names[0].rsplit(".", 1)[0] if m_names else "Mueble"
                    notas_ia = "\n".join(
                        p for p in [
                            f"Tipo de mueble: {tipo}" if tipo else "",
                            f"Medidas exactas y proporciones 3D reales: {medidas_final} (respetar al 100%)" if medidas_final else "",
                            notas.strip(),
                        ] if p
                    )

                    status.info("⏳ Analizando fotos y construyendo prompts V6...")
                    f_ana = v5.analyze_furniture_for_enhancement(
                        furniture_bytes=m_bytes or ref_bytes_v6 or w_bytes,
                        reference_bytes=ref_bytes_v6,
                        wood_bytes=w_bytes,
                        notas_usuario=notas_ia,
                    )
                    w_ana = v5.analyze_material(w_bytes[0], material_type="wood") if w_bytes else None
                    t_ana = v5.analyze_material(t_bytes[0], material_type="fabric") if t_bytes else None

                    res = ups.build_prompts(
                        mode=mode,
                        furniture_name=name,
                        furniture_analysis=f_ana,
                        wood_analysis=w_ana,
                        fabric_analysis=t_ana,
                        notas_usuario=notas_ia,
                        tipo_mueble=tipo,
                        medidas_texto=medidas_final,
                        furniture_filenames=m_names,
                        wood_filenames=w_names,
                        fabric_filenames=t_names,
                        reference_filenames=ref_names_v6,
                        foto_refs={
                            "mueble": ", ".join(m_names),
                            "madera": ", ".join(w_names),
                            "tela": ", ".join(t_names),
                            "referencia": ", ".join(ref_names_v6),
                        },
                        vista_id=vista_id,
                        material_mode=material_mode,
                    )
                    gen_key = f"uni_gen_id_{ck}"
                    gen_id = int(st.session_state.get(gen_key, 0)) + 1
                    st.session_state[gen_key] = gen_id
                    res["gen_id"] = gen_id
                    res["mueble_name"] = name
                    res["analysis"] = f_ana
                    st.session_state["uni_result"] = res
                    status.success("✅ Prompts listos.")
                except Exception as e:  # noqa: BLE001
                    status.error(f"❌ Error al procesar: {e}")

    # =====================================================================
    # COLUMNA DERECHA: PROMPTS V6 CON FORMATO LIMPIO V8
    # =====================================================================
    with col_out:
        res = st.session_state.get("uni_result")
        with st.container(border=True):
            if not res:
                st.caption("V6 lista · Selecciona foto, elige un modo arriba y pulsa Generar.")
            else:
                gen_id = int(res.get("gen_id", 0))
                h_name, h_zip, h_alta = st.columns([1.8, 0.9, 0.9], gap="small", vertical_alignment="center")
                with h_name:
                    st.markdown(f"**{res.get('mueble_name', 'Mueble')}** · `V6`")
                with h_zip:
                    st.download_button(
                        "📦 ZIP",
                        data=_build_zip(res, res.get("mueble_name", "mueble")),
                        file_name=f"kit_{res.get('mode')}_{res.get('mueble_name', 'mueble')}.zip",
                        mime="application/zip",
                        use_container_width=True,
                        key=f"uni_dl_{ck}_{gen_id}",
                    )
                with h_alta:
                    if st.button("🚀 Subir", use_container_width=True, key=f"uni_goto_alta_{ck}_{gen_id}"):
                        st.session_state["v7_last_photo_stem"] = str(res.get("mueble_name") or "").strip()
                        st.session_state["_pending_active_app"] = "🚀 Alta de Fotos"
                        st.rerun()

                for msg in res.get("warnings", []):
                    st.warning(msg)

                copy_photos_v6: List[Tuple[str, bytes]] = [(n, b) for n, b, _ in thumbs]
                items = res["items"]
                for _it in items:
                    apply_integrated_prompt_fields(
                        _it,
                        ("google_ai_studio", "chatgpt_dalle3"),
                        user_comment=notas.strip(),
                        reference_names=ref_names_v6,
                    )
                apply_integrated_prompt_fields(
                    res,
                    ("master_ais", "master_dal"),
                    user_comment=notas.strip(),
                    reference_names=ref_names_v6,
                )

                if len(items) > 1:
                    tabs = st.tabs([f"{i['icon']} {i['short_name']}" for i in items])
                    for idx, (tab, item) in enumerate(zip(tabs, items)):
                        with tab:
                            _render_item(item, idx, ck, gen_id=gen_id, copy_photos=copy_photos_v6)
                else:
                    _render_item(items[0], 0, ck, gen_id=gen_id, copy_photos=copy_photos_v6)
