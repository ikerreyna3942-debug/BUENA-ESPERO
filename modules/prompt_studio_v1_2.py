"""Interfaz visual V1.2 — Diseño ultra-limpio idéntico a V8 sobre el motor limpio V1.2 (2048×2048 px)."""

from __future__ import annotations

import concurrent.futures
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
    fetch_alta_fotos_images,
    inject_drag_only_uploader_guard,
    render_copy_button,
)
from services.ai_prompt_service_v1_2 import (
    V1_2_ENTORNO_ROOMS,
    V1_2_MODES,
    V1_2_TARGET_PX,
    ai_prompt_service_v1_2,
)
from services.sheets_service import sheets_service


def _clear_v12_form() -> None:
    """Limpia fotos, SKU, notas y resultados SIN cambiar el modo, espacio ni carpeta elegidos."""
    prefixes = (
        "v12_sb_",
        "v12_up_",
        "v12_notas_",
        "v12_ext2048_",
        "v12_picked_",
        "v12_apply_pick_",
        "v12_ign_up_",
        "v12_cur_up_sig_",
        "v12_pop_",
        "sku_last_v12",
        "sku_data_v12",
        "sku_err_v12",
        "sku_last_loaded_v12",
        "sku_loaded_data_v12",
        "sku_last_searched_v12",
    )
    for k in list(st.session_state.keys()):
        if k.startswith(prefixes) or k in ("v12_result", "v12_last_main_prompt"):
            st.session_state.pop(k, None)
    st.session_state["_v12_reset_sku_widgets"] = True
    st.session_state["clear_key_v12"] = int(st.session_state.get("clear_key_v12", 0)) + 1


def _build_v12_zip(res: Dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx, it in enumerate(res.get("items") or [], start=1):
            sname = str(it.get("short_name") or f"prompt_{idx}").replace(" ", "_").replace("/", "_")
            zf.writestr(f"{idx:02d}_{sname}_AI_Studio_ChatGPT.txt", str(it.get("google_ai_studio") or ""))
            if it.get("midjourney_v6"):
                zf.writestr(f"{idx:02d}_{sname}_Midjourney.txt", str(it.get("midjourney_v6") or ""))
    return buf.getvalue()


def _select_catalog_item_v12(
    kind: str,
    ck: int,
    label_icon: str,
    items: List[Dict[str, str]],
    accept_multiple: bool = False,
) -> Tuple[List[bytes], List[str], str]:
    sel_key = f"v12_sb_{kind}_{ck}"
    up_key = f"v12_up_{kind}_{ck}"
    items_eff: List[Dict[str, Any]] = list(items)
    picked_item = st.session_state.get(f"v12_picked_item_{kind}_{ck}")
    if isinstance(picked_item, dict) and str(picked_item.get("name") or "").strip():
        p_nm = str(picked_item.get("name") or "").strip()
        if not any(str(it.get("name") or "").strip() == p_nm for it in items_eff):
            items_eff = [picked_item] + items_eff

    names = [str(it.get("name") or "").strip() for it in items_eff if str(it.get("name") or "").strip()]
    placeholder_opt = f"{label_icon} ({len(names)})"
    options = [placeholder_opt] + names

    apply_flag = f"v12_apply_pick_{kind}_{ck}"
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
        st.session_state[f"v12_cur_up_sig_{kind}_{ck}"] = up_sig
        if up_sig != st.session_state.get(f"v12_ign_up_{kind}_{ck}"):
            return up_bytes, up_names, "Upload"
    else:
        st.session_state[f"v12_cur_up_sig_{kind}_{ck}"] = ""

    if chosen and chosen != placeholder_opt:
        match = next((it for it in items_eff if str(it.get("name") or "").strip() == chosen), None)
        if match:
            raw = _load_catalog_item_bytes(match)
            if raw:
                fname = str(match.get("filename") or match.get("name") or chosen)
                src = str(match.get("source") or "Drive")
                return [raw], [fname], src
    return [], [], ""


_V12_POP_CAT_OPTIONS = ("🛋️ Muebles", "🚀 Alta de Fotos", "🧵 Telas", "🪵 Maderas", "🔄 Actualizar Drive")
_V12_POP_PICK_PLACEHOLDER = "➕ Seleccionar resultado…"


def _on_pop_cat_change_v12(ck: int) -> None:
    """Callback on_change para actualizar Drive y reiniciar selector antes de instanciar widgets."""
    cat_key = f"v12_pop_cat_{ck}"
    if st.session_state.get(cat_key) == "🔄 Actualizar Drive":
        st.session_state[cat_key] = "🛋️ Muebles"
        sheets_service._invalidate_drive_catalog_caches()
        sheets_service._resolved_folder_ids.clear()
        invalidate_v8_catalog_caches()
        st.session_state["v8_render_tick"] = int(st.session_state.get("v8_render_tick", 0)) + 1


def _on_pop_pick_change_v12(ck: int, target_kind: str) -> None:
    """Callback on_change para aplicar resultado elegido y reiniciar el selector."""
    pick_key = f"v12_pop_pick_{ck}"
    chosen = st.session_state.get(pick_key)
    if chosen and chosen != _V12_POP_PICK_PLACEHOLDER:
        st.session_state[f"v12_apply_pick_{target_kind}_{ck}"] = chosen
        pop_map = st.session_state.get(f"v12_pop_item_map_{ck}") or {}
        if chosen in pop_map:
            st.session_state[f"v12_picked_item_{target_kind}_{ck}"] = dict(pop_map[chosen])
        cur_sig = st.session_state.get(f"v12_cur_up_sig_{target_kind}_{ck}")
        if cur_sig:
            st.session_state[f"v12_ign_up_{target_kind}_{ck}"] = cur_sig
        st.session_state[pick_key] = _V12_POP_PICK_PLACEHOLDER


def render_prompt_studio_v1_2() -> None:
    if "clear_key_v12" not in st.session_state:
        st.session_state.clear_key_v12 = 0
    ck = int(st.session_state.clear_key_v12)
    pending_photo = st.session_state.pop("_pending_prompt_photo", None)
    if isinstance(pending_photo, dict) and (pending_photo.get("id") or pending_photo.get("bytes")):
        p_kind = pending_photo.get("kind") if pending_photo.get("kind") in ("mueble", "fabric", "wood") else "mueble"
        p_name = str(pending_photo.get("name") or pending_photo.get("filename") or "Foto").strip()
        st.session_state[f"v12_picked_item_{p_kind}_{ck}"] = dict(pending_photo)
        st.session_state[f"v12_apply_pick_{p_kind}_{ck}"] = p_name
        cur_sig = st.session_state.get(f"v12_cur_up_sig_{p_kind}_{ck}")
        if cur_sig:
            st.session_state[f"v12_ign_up_{p_kind}_{ck}"] = cur_sig
    if st.session_state.pop("_v12_reset_sku_widgets", False):
        st.session_state["sku_input_v12"] = ""
        st.session_state["field_tipo_v12"] = ""
        st.session_state["field_medidas_v12"] = ""

    # Mismo estilo micro-compacto idéntico a V8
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
    # ENCABEZADO 1 SOLA LÍNEA (IDÉNTICO A V8): MODO + ESPACIO (SI ENTORNO) + SKU
    # =====================================================================
    with st.container(border=True):
        mode_labels = list(V1_2_MODES.values())
        if st.session_state.get("v12_keep_mode") not in mode_labels:
            st.session_state["v12_keep_mode"] = mode_labels[0]

        cur_mode_preview = next(
            (k for k, v in V1_2_MODES.items() if v == st.session_state["v12_keep_mode"]),
            "extraer",
        )
        needs_sub = cur_mode_preview == "entorno"

        if needs_sub:
            h_mode, h_sub, h_sku = st.columns([1.05, 1.05, 2.9], vertical_alignment="center")
        else:
            h_mode, h_sku = st.columns([1.15, 3.85], vertical_alignment="center")
            h_sub = None

        with h_mode:
            mode_label = st.selectbox(
                "Modo",
                mode_labels,
                key="v12_keep_mode",
                label_visibility="collapsed",
            )
            mode = next(k for k, v in V1_2_MODES.items() if v == mode_label)

        lugar_casa = V1_2_ENTORNO_ROOMS[0]
        if h_sub is not None:
            with h_sub:
                if st.session_state.get("v12_keep_room") not in V1_2_ENTORNO_ROOMS:
                    st.session_state["v12_keep_room"] = V1_2_ENTORNO_ROOMS[0]
                lugar_casa = st.selectbox(
                    "Espacio",
                    list(V1_2_ENTORNO_ROOMS),
                    key="v12_keep_room",
                    label_visibility="collapsed",
                )

        with h_sku:
            sku = render_sku_autofill_bar("v12", inline_header=True)
            sku_code = (sku.get("sku") or "").strip().upper()
            tipo = sku["tipo_mueble"]
            medidas_final = sku["medidas"]

    # =====================================================================
    # CATÁLOGO UNIFICADO (200 TELAS + 36 MADERAS + RENDER/SUBIR/COTIZACIÓN/SM)
    # =====================================================================
    tick = int(st.session_state.get("v8_render_tick", 0))
    all_muebles_cat, all_telas_cat, all_maderas_cat = cargar_todo_catalogo_v8(tick)

    col_work, col_out = st.columns([1.2, 1.3], gap="small")

    with col_work:
        with st.container(border=True):
            folder_labels = list(FURNITURE_FOLDER_CHOICES.keys())
            if st.session_state.get("v12_keep_folder") not in folder_labels:
                st.session_state["v12_keep_folder"] = folder_labels[0]

            c_dir, c_pop = st.columns([1.85, 1.95], gap="small", vertical_alignment="center")
            with c_dir:
                folder_label = st.selectbox(
                    "Carpeta de fotos",
                    folder_labels,
                    key="v12_keep_folder",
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
                    cat_key = f"v12_pop_cat_{ck}"
                    if st.session_state.get(cat_key) == "🔄 Actualizar Drive":
                        _on_pop_cat_change_v12(ck)
                        st.rerun()
                    elif st.session_state.get(cat_key) not in _V12_POP_CAT_OPTIONS:
                        st.session_state[cat_key] = "🛋️ Muebles"
                    p_cat = st.selectbox(
                        "Categoría",
                        list(_V12_POP_CAT_OPTIONS),
                        key=cat_key,
                        on_change=_on_pop_cat_change_v12,
                        args=(ck,),
                        label_visibility="collapsed",
                    )
                    q_txt = st.text_input(
                        "Buscar",
                        key=f"v12_pop_q_{ck}",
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
                    item_map_v12: Dict[str, Dict[str, Any]] = {}
                    matches: List[str] = []
                    for x in pool:
                        nm_x = str(x.get("name") or "").strip()
                        if nm_x and (not q_txt or q_txt in nm_x.upper()) and nm_x not in item_map_v12:
                            item_map_v12[nm_x] = x
                            matches.append(nm_x)
                            if len(matches) >= 60:
                                break
                    st.session_state[f"v12_pop_item_map_{ck}"] = item_map_v12
                    pick_opts = [_V12_POP_PICK_PLACEHOLDER] + matches
                    pick_key = f"v12_pop_pick_{ck}"
                    if st.session_state.get(pick_key) not in pick_opts:
                        st.session_state[pick_key] = _V12_POP_PICK_PLACEHOLDER
                    st.selectbox(
                        "Resultados",
                        pick_opts,
                        key=pick_key,
                        on_change=_on_pop_pick_change_v12,
                        args=(ck, target_kind),
                        label_visibility="collapsed",
                    )

            m_bytes, m_names, m_source = _select_catalog_item_v12(
                "mueble", ck, "🛋️ Mueble", filtered_muebles, accept_multiple=True
            )

            needs_fabric = mode in ("solo_tela", "tela_madera", "vistas_360", "entorno")
            needs_wood = mode in ("solo_madera", "tela_madera", "vistas_360", "entorno")

            fab_bytes_list: List[bytes] = []
            fab_names: List[str] = []
            fab_source = ""
            if needs_fabric:
                fab_bytes_list, fab_names, fab_source = _select_catalog_item_v12(
                    "fabric", ck, "🧵 Tela", all_telas_cat, accept_multiple=False
                )

            wood_bytes_list: List[bytes] = []
            wood_names: List[str] = []
            wood_source = ""
            if needs_wood:
                wood_bytes_list, wood_names, wood_source = _select_catalog_item_v12(
                    "wood", ck, "🪵 Madera", all_maderas_cat, accept_multiple=False
                )

            c_rlbl, c_rup = st.columns([1.85, 1.15], gap="small", vertical_alignment="center")
            with c_rlbl:
                st.caption("🖼️ Referencias (ejemplos)")
            with c_rup:
                up_refs = st.file_uploader(
                    "Referencias",
                    type=IMG_TYPES,
                    accept_multiple_files=True,
                    key=f"v12_up_refs_{ck}",
                    label_visibility="collapsed",
                )
            ref_bytes, ref_names = _read_files(up_refs)

            notas = st.text_input(
                "Notas",
                key=f"v12_notas_{ck}",
                placeholder="📝 Comentarios (se analizan e integran directo dentro del prompt)",
                label_visibility="collapsed",
            )

            # Vista previa 76×76 px con zoom al pasar el cursor + botón Copiar foto
            thumbs: List[Tuple[str, bytes, str]] = []
            if mode in ("solo_tela", "solo_madera", "tela_madera"):
                if fab_bytes_list:
                    thumbs.append((fab_names[0], fab_bytes_list[0], f"🧵 {fab_source or 'Tela'}"))
                if wood_bytes_list:
                    thumbs.append((wood_names[0], wood_bytes_list[0], f"🪵 {wood_source or 'Madera'}"))
                for nm, raw in zip(m_names, m_bytes):
                    thumbs.append((nm, raw, f"🛋️ {m_source or 'Mueble'}"))
            else:
                for nm, raw in zip(m_names, m_bytes):
                    thumbs.append((nm, raw, f"🛋️ {m_source or 'Mueble'}"))
                if fab_bytes_list:
                    thumbs.append((fab_names[0], fab_bytes_list[0], f"🧵 {fab_source or 'Tela'}"))
                if wood_bytes_list:
                    thumbs.append((wood_names[0], wood_bytes_list[0], f"🪵 {wood_source or 'Madera'}"))
            for rn, rb in zip(ref_names, ref_bytes):
                thumbs.append((rn, rb, "🖼️ Ejemplo"))

            if thumbs:
                render_v8_photos_strip_76(thumbs, key_prefix=f"v12_{ck}")

            # 3 BOTONES DIRECTOS (REGLA 1 & REGLA 2)
            b_go, b_34, b_clr = st.columns([1.25, 1.15, 0.85], gap="small")
            with b_go:
                go_clicked = st.button(
                    f"🚀 {mode_label}",
                    type="primary",
                    use_container_width=True,
                    key=f"v12_btn_go_{ck}",
                )
            with b_34:
                btn_34_clicked = st.button(
                    "↙️ 3/4 Izquierda",
                    use_container_width=True,
                    key=f"v12_btn_34_{ck}",
                )
            with b_clr:
                clr_clicked = st.button(
                    "🗑️ Borrar",
                    use_container_width=True,
                    key=f"v12_btn_clear_{ck}",
                )

            if clr_clicked:
                _clear_v12_form()
                st.rerun()

            if go_clicked or btn_34_clicked:
                if not m_bytes:
                    st.warning("Selecciona o arrastra una foto de mueble primero.")
                elif go_clicked and mode in ("solo_tela", "tela_madera") and not fab_bytes_list:
                    st.warning("Selecciona o arrastra la foto de la tela.")
                elif go_clicked and mode in ("solo_madera", "tela_madera") and not wood_bytes_list:
                    st.warning("Selecciona o arrastra la foto de la madera.")
                else:
                    furn_display = sku_code or (m_names[0].rsplit(".", 1)[0] if m_names else "Mueble")
                    with st.spinner("🧪 Generando prompts V1.2 (2048×2048)…"):
                        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
                            fut_ma = ex.submit(ai_prompt_service_v1_2.analyze_furniture_image, m_bytes[0], furn_display)
                            fut_fa = (
                                ex.submit(ai_prompt_service_v1_2.analyze_fabric_swatch, fab_bytes_list[0], fab_names[0])
                                if fab_bytes_list
                                else None
                            )
                            fut_wa = (
                                ex.submit(ai_prompt_service_v1_2.analyze_wood_swatch, wood_bytes_list[0], wood_names[0])
                                if wood_bytes_list
                                else None
                            )
                            ma = fut_ma.result()
                            fa = fut_fa.result() if fut_fa is not None else None
                            wa = fut_wa.result() if fut_wa is not None else None
                        if btn_34_clicked:
                            prev_main = st.session_state.get("v12_last_main_prompt") or {}
                            prev_main_txt = str(prev_main.get("prompt") or "") if isinstance(prev_main, dict) else ""
                            res = ai_prompt_service_v1_2.build_34_izquierda_2048_prompts(
                                furniture_name=furn_display,
                                furniture_analysis=ma,
                                fabric_name=fab_names[0] if fab_names else "",
                                fabric_analysis=fa,
                                wood_name=wood_names[0] if wood_names else "",
                                wood_analysis=wa,
                                furniture_filenames=m_names,
                                fabric_filename=fab_names[0] if fab_names else "",
                                wood_filename=wood_names[0] if wood_names else "",
                                ref_filenames=ref_names,
                                medidas_texto=medidas_final,
                                tipo_mueble=tipo,
                                notas_usuario=notas.strip(),
                                active_mode=mode,
                                lugar_casa=lugar_casa,
                                main_prompt_context=prev_main_txt,
                            )
                        else:
                            res = ai_prompt_service_v1_2.generate_mode_prompts(
                                mode=mode,
                                furniture_name=furn_display,
                                furniture_analysis=ma,
                                fabric_name=fab_names[0] if fab_names else "",
                                fabric_analysis=fa,
                                wood_name=wood_names[0] if wood_names else "",
                                wood_analysis=wa,
                                furniture_filenames=m_names,
                                fabric_filename=fab_names[0] if fab_names else "",
                                wood_filename=wood_names[0] if wood_names else "",
                                ref_filenames=ref_names,
                                medidas_texto=medidas_final,
                                tipo_mueble=tipo,
                                lugar_casa=lugar_casa,
                                notas_usuario=notas.strip(),
                            )
                            first_main_p = (res.get("items") or [{}])[0].get("google_ai_studio") or ""
                            st.session_state["v12_last_main_prompt"] = {
                                "mode": mode,
                                "furniture_name": furn_display,
                                "prompt": first_main_p,
                            }
                        res["gen_id"] = int(st.session_state.get("v12_gen_seq", 0)) + 1
                        st.session_state["v12_gen_seq"] = res["gen_id"]
                        st.session_state["v12_result"] = res

    # =====================================================================
    # COLUMNA DERECHA: PROMPTS V1.2 + FORMATEADOR 2048×2048 + ZIP + SUBIR
    # =====================================================================
    with col_out:
        res = st.session_state.get("v12_result")
        with st.container(border=True):
            if not res:
                st.caption("🧪 V1.2 lista · 2048×2048 px · #FFFFFF sin sombras/luces en el mueble · 0% filtro rosa")
            else:
                gen_id = res.get("gen_id", 1)
                items = res.get("items") or []
                h_name, h_2048, h_zip, h_alta = st.columns([1.35, 0.85, 0.72, 0.78], gap="small", vertical_alignment="center")
                with h_name:
                    st.markdown(f"**{res.get('mueble_name', 'Mueble')}** · `2048×2048`")
                with h_2048:
                    with st.popover("📐 2048px", use_container_width=True):
                        ext_up = st.file_uploader(
                            "Ajustar a 2048×2048 #FFFFFF",
                            type=IMG_TYPES,
                            accept_multiple_files=False,
                            key=f"v12_ext2048_{ck}_{gen_id}",
                            label_visibility="collapsed",
                        )
                        if ext_up is not None:
                            try:
                                fmt_img = ai_prompt_service_v1_2.format_image_2048_white(
                                    ext_up.getvalue(), target_px=V1_2_TARGET_PX
                                )
                                st.download_button(
                                    "⬇️ PNG 2048×2048",
                                    data=fmt_img,
                                    file_name=f"{res.get('mueble_name', 'MUEBLE')}_2048.png",
                                    mime="image/png",
                                    use_container_width=True,
                                    key=f"v12_dl2048_{ck}_{gen_id}",
                                )
                            except Exception as exc:  # noqa: BLE001
                                st.error(f"❌ No se pudo convertir la imagen a 2048×2048: {exc}")
                with h_zip:
                    st.download_button(
                        "📦 ZIP",
                        data=_build_v12_zip(res),
                        file_name=f"V1_2_{res.get('mueble_name', 'MUEBLE')}_2048.zip",
                        mime="application/zip",
                        use_container_width=True,
                        key=f"v12_zip_{ck}_{gen_id}",
                    )
                with h_alta:
                    if st.button("🚀 Subir", use_container_width=True, key=f"v12_goto_alta_{ck}_{gen_id}"):
                        st.session_state["v7_last_photo_stem"] = str(res.get("mueble_name") or "").strip()
                        st.session_state["_pending_active_app"] = "🚀 Alta de Fotos"
                        st.rerun()

                copy_photos = [(n, b) for n, b, _ in thumbs]

                def _render_v12_card(it_obj: Dict[str, Any], card_idx: int) -> None:
                    guide = it_obj.get("attachment_guide") or []
                    if guide:
                        st.caption("📎 " + " · ".join(guide))
                    t_ais, t_dal, t_mj = st.tabs(["AI Studio", "ChatGPT", "Midjourney"])
                    with t_ais:
                        txt_ais = it_obj.get("google_ai_studio", "")
                        render_copy_button(
                            txt_ais,
                            label="📋 Copiar",
                            key=f"v12_cp_ais_{card_idx}_{ck}_{gen_id}",
                            extra_link_url="https://accounts.google.com/AccountChooser?continue=https://aistudio.google.com/",
                            extra_link_label="⚡ AI Studio",
                            photos=copy_photos,
                        )
                        st.text_area("Prompt", txt_ais, height=180, key=f"v12_ais_{card_idx}_{ck}_{gen_id}", label_visibility="collapsed")
                    with t_dal:
                        txt_dal = it_obj.get("chatgpt_dalle3") or it_obj.get("google_ai_studio", "")
                        render_copy_button(
                            txt_dal,
                            label="📋 Copiar",
                            key=f"v12_cp_dal_{card_idx}_{ck}_{gen_id}",
                            extra_link_url="https://chatgpt.com/",
                            extra_link_label="🤖 ChatGPT",
                            photos=copy_photos,
                        )
                        st.text_area("Prompt", txt_dal, height=180, key=f"v12_dal_{card_idx}_{ck}_{gen_id}", label_visibility="collapsed")
                    with t_mj:
                        txt_mj = it_obj.get("midjourney_v6", "")
                        render_copy_button(
                            txt_mj,
                            label="📋 Copiar",
                            key=f"v12_cp_mj_{card_idx}_{ck}_{gen_id}",
                            photos=copy_photos,
                        )
                        st.text_area("Prompt", txt_mj, height=115, key=f"v12_mj_{card_idx}_{ck}_{gen_id}", label_visibility="collapsed")

                if len(items) == 1:
                    _render_v12_card(items[0], 0)
                elif len(items) > 1:
                    tabs = st.tabs([f"{it.get('icon', '')} {it.get('short_name', '')}" for it in items])
                    for card_i, (tab, it) in enumerate(zip(tabs, items)):
                        with tab:
                            _render_v12_card(it, card_i)
