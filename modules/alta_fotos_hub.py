import concurrent.futures
import os
from typing import Dict, List, Optional, Tuple

import streamlit as st

from modules.ui_helpers import render_loaded_photos_strip
from services.ai_prompt_service_v9 import ai_prompt_service_v9
from services.sheets_service import BUZON_DRIVE_ID, RENDER_DRIVE_ID, sheets_service

IMG_TYPES = ["png", "jpg", "jpeg", "webp", "bmp", "heic", "tiff", "jfif", "avif"]
DOC_TYPES = ["pdf", "doc", "docx", "xls", "xlsx", "csv", "txt", "ppt", "pptx", "zip"]
IMG_AND_DOC_TYPES = IMG_TYPES + DOC_TYPES
_IMG_EXT_SET = {f".{ext.lower()}" for ext in IMG_TYPES}

ODOO_DEST_FOLDERS: Dict[str, Tuple[str, str]] = {
    "🛋️ FOTOS MUEBLES": ("10UIhDWLKL0ySmzdcMemA5K5831YozuBa", "MUEBLE"),
    "🪞 FOTOS ACCESORIOS": ("1z-Ne0hBzXIi1dTfJOxtz1kUUPYQQNpTR", "MUEBLE"),
    "🧵 FOTOS TELAS": ("12gsKZVs6rFonOO8CIxokuE73bxhq8tS9", "TELA"),
    "📦 OTROS": ("13inkyy1ZfGn7yD0ceSr6RSMquaA3OBO1", "MUEBLE"),
    "📥 Buzón Odoo": (BUZON_DRIVE_ID, "MUEBLE"),
}

SHEET_TIPOS = ["MUEBLE", "TELA", "MADERA", "SWATCH"]


def is_image_filename(filename: str) -> bool:
    """Retorna True si el nombre de archivo corresponde a una imagen soportada."""
    ext = os.path.splitext(str(filename or "").strip())[1].lower()
    return ext in _IMG_EXT_SET


def _format_file_size(size_bytes: int) -> str:
    try:
        sz = int(size_bytes or 0)
    except Exception:
        return ""
    if sz <= 0:
        return ""
    if sz < 1024:
        return f"{sz} B"
    if sz < 1024 * 1024:
        return f"{sz / 1024:.0f} KB"
    return f"{sz / (1024 * 1024):.1f} MB"


def build_dest_folder_options(buzon_active: bool) -> Dict[str, Tuple[str, str]]:
    """Construye destinos de subida evitando usar un Buzón Odoo en papelera."""
    dests: Dict[str, Tuple[str, str]] = {}
    for lbl, (fid, tipo) in ODOO_DEST_FOLDERS.items():
        if fid == BUZON_DRIVE_ID and not buzon_active:
            dests["📥 Buzón Odoo (⚠️ en papelera · usa RENDER)"] = (RENDER_DRIVE_ID, tipo)
        else:
            dests[lbl] = (fid, tipo)
    return dests


def resolve_upload_filename(
    original_file_name: str,
    target_stem: str,
    index: int,
    total_files: int,
    as_2054_png: bool,
) -> Tuple[str, str]:
    """Calcula el nombre exacto de archivo y el nombre base para Sheet conservando el nombre original."""
    orig_base = os.path.basename(str(original_file_name or "foto.png").strip())
    orig_stem, orig_ext = os.path.splitext(orig_base)
    is_img = is_image_filename(orig_base) or not orig_ext
    ext = ".png" if (as_2054_png and is_img) else (orig_ext.lower() or ".png")

    clean_target = os.path.splitext(str(target_stem or "").strip())[0].strip()
    if clean_target and total_files == 1:
        stem = clean_target
    elif clean_target and total_files > 1:
        stem = clean_target if index == 1 else f"{clean_target}_{index}"
    else:
        stem = orig_stem.strip() or f"foto_{index}"

    return f"{stem}{ext}", stem


def _sync_tipo_from_dest() -> None:
    dest_lbl = st.session_state.get("alta_dest_folder", "🛋️ FOTOS MUEBLES")
    _, default_tipo = ODOO_DEST_FOLDERS.get(dest_lbl, ("", "MUEBLE"))
    st.session_state["alta_sheet_tipo"] = default_tipo


def _rerun_app_safe() -> None:
    """Fuerza rerun a nivel de aplicación (necesario al navegar desde un @st.fragment)."""
    try:
        st.rerun(scope="app")
    except TypeError:
        st.rerun()


def _sheet_tipo_to_prompt_kind(sheet_tipo: str) -> str:
    t = str(sheet_tipo or "").strip().upper()
    if t == "TELA":
        return "fabric"
    if t == "MADERA":
        return "wood"
    return "mueble"


def _invalidate_all_studio_caches_safe() -> None:
    try:
        from modules.prompt_studio_v9 import invalidate_v9_catalog_caches
        invalidate_v9_catalog_caches()
    except Exception:
        pass
    try:
        st.session_state["v9_render_tick"] = int(st.session_state.get("v9_render_tick", 0)) + 1
    except Exception:
        pass


def _clear_alta_form(ak: int) -> None:
    """Limpia archivos, cámara y nombre exacto SIN reiniciar las casillas 2054px / Registrar en Sheet / Cámara ni el destino."""
    st.session_state.pop("v7_last_photo_stem", None)
    st.session_state.pop(f"alta_perm_rep_{ak}", None)
    st.session_state.pop(f"alta_name_{ak}", None)
    st.session_state["alta_clear_tick"] = ak + 1
    st.rerun()


def _render_shared_staging_queue(staging_folder_id: str, staging_label: str) -> None:
    """Sección compacta sincronizada en la nube (Drive) para ver, descargar, copiar y enviar a Prompts fotos/documentos en todos los dispositivos."""
    def _body() -> None:
        from modules.ui_helpers import (
            build_resilient_photo_img_html,
            make_thumbnail_bytes,
            stage_photo_for_prompts,
        )

        browse_folders: Dict[str, Tuple[str, str]] = {
            f"☁️ Cola compartida ({staging_label})": (staging_folder_id, "MUEBLE"),
            "🛋️ FOTOS MUEBLES": ODOO_DEST_FOLDERS["🛋️ FOTOS MUEBLES"],
            "🪞 FOTOS ACCESORIOS": ODOO_DEST_FOLDERS["🪞 FOTOS ACCESORIOS"],
            "🧵 FOTOS TELAS": ODOO_DEST_FOLDERS["🧵 FOTOS TELAS"],
            "📦 OTROS": ODOO_DEST_FOLDERS["📦 OTROS"],
        }
        browse_keys = list(browse_folders.keys())
        if st.session_state.get("alta_queue_browse") not in browse_folders:
            st.session_state["alta_queue_browse"] = browse_keys[0]

        with st.container(border=True):
            q_head, q_dir, q_ref = st.columns([1.45, 1.45, 0.72], gap="small", vertical_alignment="center")
            with q_head:
                st.markdown("**☁️ Fotos subidas / Cola compartida**")
            with q_dir:
                browse_lbl = st.selectbox(
                    "Carpeta nube",
                    browse_keys,
                    key="alta_queue_browse",
                    label_visibility="collapsed",
                )
            with q_ref:
                if st.button("🔄 Actualizar", use_container_width=True, key="alta_queue_refresh"):
                    sheets_service._invalidate_drive_catalog_caches()
                    _invalidate_all_studio_caches_safe()

            active_browse_id, browse_tipo = browse_folders[browse_lbl]
            staged_items = sheets_service.list_shared_staging_files(
                folder_id=active_browse_id,
                max_files=120,
            )
            if not staged_items:
                st.caption("Sin fotos ni documentos en esta carpeta todavía.")
                return

            n_imgs = sum(1 for it in staged_items if it.get("kind") == "image")
            n_docs = sum(1 for it in staged_items if it.get("kind") == "document")
            st.caption(
                f"☁️ {len(staged_items)} archivo{'s' if len(staged_items) != 1 else ''} "
                f"({n_imgs} 🖼️ · {n_docs} 📄) · Usa 🤖 Prompts o ⬇️ para sacar cualquier foto"
            )

            list_h = min(340, max(130, len(staged_items) * 60 + 16))
            with st.container(height=list_h, border=True):
                import base64 as _b64

                # Prefetch paralelo (solo thumbnailLink/bytes de Drive, sin tocar st.session_state en hilos)
                _missing_thumbs = []
                for idx_q, item in enumerate(staged_items[:8]):
                    fid_p = item.get("id", "")
                    if item.get("kind") == "image" and fid_p:
                        if not (
                            sheets_service._drive_file_bytes_cache.get(f"thumb:{fid_p}")
                            or sheets_service._drive_file_bytes_cache.get(fid_p)
                        ):
                            _missing_thumbs.append((fid_p, str(item.get("thumbnailLink") or "")))
                _prefetched_thumbs: Dict[str, bytes] = {}
                _url_thumbs = [(fid_p, t_url) for fid_p, t_url in _missing_thumbs if t_url.strip()]
                if _url_thumbs:
                    try:
                        sheets_service.ensure_connected()
                    except Exception:
                        pass

                    def _fetch_one_thumb_url(pair: Tuple[str, str]) -> Tuple[str, Optional[bytes]]:
                        f_id, t_link = pair
                        try:
                            return f_id, sheets_service._download_thumbnail_url(t_link)
                        except Exception:
                            return f_id, None

                    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(_url_thumbs))) as pool:
                        for f_id, t_bytes in pool.map(_fetch_one_thumb_url, _url_thumbs):
                            if t_bytes:
                                sheets_service._drive_file_bytes_cache[f"thumb:{f_id}"] = t_bytes
                                _prefetched_thumbs[f_id] = t_bytes

                for idx_q, item in enumerate(staged_items):
                    fid = item.get("id", "")
                    fname = item.get("name", "archivo")
                    kind = item.get("kind", "document")
                    icon = "🖼️" if kind == "image" else "📄"
                    size_lbl = _format_file_size(item.get("size", 0))
                    web_link = item.get("webViewLink") or f"https://drive.google.com/file/d/{fid}/view"
                    safe_nm = fname.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    meta_txt = f" · {size_lbl}" if size_lbl else ""
                    thumb_html = ""
                    if kind == "image" and fid:
                        data_uri = ""
                        try:
                            cached_b = (
                                _prefetched_thumbs.get(fid)
                                or sheets_service._drive_file_bytes_cache.get(f"thumb:{fid}")
                                or sheets_service._drive_file_bytes_cache.get(fid)
                            )
                            if cached_b:
                                tb = make_thumbnail_bytes(cached_b, max_dim=120) or cached_b
                                data_uri = f"data:image/jpeg;base64,{_b64.b64encode(tb).decode('ascii')}"
                        except Exception:
                            data_uri = ""
                        thumb_html = build_resilient_photo_img_html(
                            data_uri=data_uri,
                            drive_id=fid,
                            alt=fname,
                            size_px=44,
                            border_color="#334155",
                            radius_px=6,
                        )

                    if kind == "image" and fid:
                        c_info, c_use, c_get, c_open, c_del = st.columns(
                            [1.85, 0.78, 0.52, 0.58, 0.42], gap="small", vertical_alignment="center"
                        )
                    else:
                        c_info, c_open, c_del = st.columns([2.35, 0.72, 0.48], gap="small", vertical_alignment="center")
                        c_use = None
                        c_get = None

                    with c_info:
                        st.markdown(
                            f'<div style="display:flex;align-items:center;gap:8px;overflow:hidden;" title="{safe_nm}">'
                            f'{thumb_html}'
                            f'<div style="font-size:11.5px;line-height:1.25;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">'
                            f'{icon} <b>{safe_nm}</b>'
                            f'<span style="color:#94A3B8;font-size:10px;">{meta_txt}</span></div></div>',
                            unsafe_allow_html=True,
                        )
                    if c_use is not None:
                        with c_use:
                            if st.button(
                                "🤖 Prompts",
                                key=f"alta_q_use_{fid}_{idx_q}",
                                help=f"Sacar {fname} y cargarla directo en Prompts + IA",
                                use_container_width=True,
                            ):
                                stage_photo_for_prompts(
                                    name=os.path.splitext(fname)[0] or fname,
                                    filename=fname,
                                    file_id=fid,
                                    kind=_sheet_tipo_to_prompt_kind(browse_tipo),
                                    source="Alta de Fotos",
                                    thumbnail_link=str(item.get("thumbnailLink") or ""),
                                )
                                _rerun_app_safe()
                    if c_get is not None:
                        with c_get:
                            with st.popover("⬇️", use_container_width=True):
                                dl_bytes = sheets_service._drive_file_bytes_cache.get(fid)
                                load_req_key = f"alta_q_loaded_{fid}"
                                if not dl_bytes and st.session_state.get(load_req_key):
                                    dl_bytes = sheets_service.get_drive_file_bytes(fid)
                                if not dl_bytes:
                                    if st.button(
                                        "📥 Cargar foto para copiar / descargar",
                                        use_container_width=True,
                                        key=f"alta_q_load_{fid}_{idx_q}",
                                    ):
                                        dl_bytes = sheets_service.get_drive_file_bytes(fid)
                                        if dl_bytes:
                                            st.session_state[load_req_key] = True
                                        else:
                                            st.warning("No se pudo descargar esta foto desde Drive.")
                                if dl_bytes:
                                    render_loaded_photos_strip(
                                        [(fname, dl_bytes, "Alta de Fotos")],
                                        key_prefix=f"alta_q_cp_{fid}_{idx_q}",
                                        thumb_px=104,
                                    )
                                    st.download_button(
                                        f"💾 Descargar {fname[:22]}",
                                        data=dl_bytes,
                                        file_name=fname,
                                        mime="image/png" if fname.lower().endswith(".png") else "image/jpeg",
                                        use_container_width=True,
                                        key=f"alta_q_dl_{fid}_{idx_q}",
                                    )
                    with c_open:
                        st.markdown(
                            f'<a href="{web_link}" target="_blank" rel="noopener" '
                            f'style="display:inline-block;width:100%;text-align:center;background:#1E293B;'
                            f'border:1px solid #334155;color:#7DD3FC;text-decoration:none;'
                            f'font-size:10.5px;font-weight:600;padding:3px 6px;border-radius:6px;">Abrir ↗</a>',
                            unsafe_allow_html=True,
                        )
                    with c_del:
                        if st.button(
                            "🗑️",
                            key=f"alta_q_del_{fid}_{idx_q}",
                            help=f"Quitar {fname} de la cola",
                            use_container_width=True,
                        ):
                            if sheets_service.trash_drive_file(fid):
                                _invalidate_all_studio_caches_safe()
                                st.toast(f"🗑️ Quitada de la cola: {fname}")
                                st.rerun()
                            else:
                                st.error(f"No se pudo quitar {fname}")

    if hasattr(st, "fragment"):
        @st.fragment(run_every=60)
        def _frag() -> None:
            _body()

        _frag()
    else:
        _body()


def render_alta_fotos_hub() -> None:
    """Módulo unificado y compacto de Alta de Fotos y Documentos (Cámara + Drive + Cola Compartida + Sheet + puente a Prompts)."""
    from modules.ui_helpers import stage_photo_for_prompts

    if "alta_clear_tick" not in st.session_state:
        st.session_state["alta_clear_tick"] = 0
    ak = st.session_state["alta_clear_tick"]

    if "alta_staging_folder_id" not in st.session_state:
        st.session_state["alta_staging_folder_id"] = sheets_service.resolve_active_staging_folder_id()
    staging_folder_id = str(st.session_state["alta_staging_folder_id"] or RENDER_DRIVE_ID)
    buzon_active = (staging_folder_id == BUZON_DRIVE_ID)
    dest_folders = build_dest_folder_options(buzon_active)
    dest_keys = list(dest_folders.keys())

    staging_label = "📥 Buzón Odoo" if buzon_active else "📁 RENDER (Buzón en papelera)"

    if st.session_state.get("alta_dest_folder") not in dest_folders:
        st.session_state["alta_dest_folder"] = dest_keys[0]
    if st.session_state.get("alta_sheet_tipo") not in SHEET_TIPOS:
        st.session_state["alta_sheet_tipo"] = "MUEBLE"
    if "alta_2054" not in st.session_state:
        st.session_state["alta_2054"] = False
    if "alta_reg" not in st.session_state:
        st.session_state["alta_reg"] = False
    if "alta_use_cam" not in st.session_state:
        st.session_state["alta_use_cam"] = False

    default_stem = str(st.session_state.get("v7_last_photo_stem") or "").strip()

    h_title, h_odoo = st.columns([2.4, 0.95], gap="small", vertical_alignment="center")
    with h_title:
        st.markdown("**🚀 Subida Rápida (Cámara · Drive + Sheet)**")
    with h_odoo:
        if st.button("📦 Abrir Alta de Odoo", use_container_width=True, key=f"alta_goto_odoo_{ak}"):
            st.session_state["_pending_active_app"] = "📦 Alta de Odoo"
            st.rerun()

    with st.container(border=True):
        c_dest, c_tipo, c_nom = st.columns([1.25, 0.85, 1.55], gap="small", vertical_alignment="center")
        with c_dest:
            dest_lbl = st.selectbox(
                "Destino",
                dest_keys,
                key="alta_dest_folder",
                on_change=_sync_tipo_from_dest,
                label_visibility="collapsed",
            )
        with c_tipo:
            sheet_tipo = st.selectbox(
                "Tipo",
                SHEET_TIPOS,
                key="alta_sheet_tipo",
                label_visibility="collapsed",
            )
        with c_nom:
            target_stem = st.text_input(
                "Nombre exacto",
                value=default_stem,
                placeholder="Nombre exacto (vacío = nombre del archivo)",
                key=f"alta_name_{ak}",
                label_visibility="collapsed",
            )

        o1, o2, o3, o4 = st.columns([1.05, 1.05, 0.85, 0.72], gap="small", vertical_alignment="center")
        with o1:
            auto_2054 = st.checkbox("📐 2054×2054 #FFFFFF", key="alta_2054")
        with o2:
            reg_sheet = st.checkbox("📊 Registrar en Sheet", key="alta_reg")
        with o3:
            use_cam = st.checkbox("📷 Tomar foto", key="alta_use_cam")
        with o4:
            if st.button("🗑️ Limpiar", use_container_width=True, key=f"alta_clr_{ak}"):
                _clear_alta_form(ak)

        up_files = st.file_uploader(
            "Elegir foto(s) o documento(s)",
            type=IMG_AND_DOC_TYPES,
            accept_multiple_files=True,
            key=f"alta_files_{ak}",
            label_visibility="collapsed",
        )

        cam_file = None
        if use_cam and hasattr(st, "camera_input"):
            cam_file = st.camera_input(
                "📷 Sacar foto con cámara",
                key=f"alta_cam_{ak}",
                label_visibility="collapsed",
            )

        selected_files: List[Tuple[str, bytes]] = []
        if cam_file is not None:
            cam_name = getattr(cam_file, "name", "") or "foto_camara.jpg"
            if not os.path.splitext(cam_name)[1]:
                cam_name = f"{cam_name}.jpg"
            selected_files.append((cam_name, cam_file.getvalue()))
        for uf in (up_files or []):
            selected_files.append((getattr(uf, "name", "foto.png"), uf.getvalue()))

        if selected_files:
            thumbs: List[Tuple[str, bytes, str]] = []
            doc_badges: List[str] = []
            first_img_entry: Tuple[str, bytes] | None = None
            for idx_f, (orig_name, raw_preview) in enumerate(selected_files, start=1):
                out_fname, _ = resolve_upload_filename(
                    orig_name, target_stem, idx_f, len(selected_files), auto_2054
                )
                if is_image_filename(orig_name):
                    thumbs.append((out_fname, raw_preview, f"{sheet_tipo}"))
                    if first_img_entry is None:
                        first_img_entry = (out_fname, raw_preview)
                else:
                    sz_txt = _format_file_size(len(raw_preview))
                    doc_badges.append(f"📄 **{out_fname}**" + (f" ({sz_txt})" if sz_txt else ""))
            if thumbs:
                render_loaded_photos_strip(thumbs[:6], key_prefix=f"alta_{ak}")
            if doc_badges:
                st.markdown(" · ".join(doc_badges))

            n_files = len(selected_files)
            plural = "s" if n_files != 1 else ""
            if first_img_entry is not None:
                b_drive, b_queue, b_prompts = st.columns([1.15, 0.95, 0.9], gap="small")
            else:
                b_drive, b_queue = st.columns([1.15, 1.0], gap="small")
                b_prompts = None

            with b_drive:
                go_drive = st.button(
                    f"🚀 Subir {n_files} archivo{plural} a Drive + Sheet",
                    type="primary",
                    use_container_width=True,
                    key=f"alta_go_{ak}",
                )
            with b_queue:
                go_queue = st.button(
                    "☁️ Enviar a cola compartida",
                    use_container_width=True,
                    key=f"alta_queue_send_{ak}",
                    help="Sube a la nube para ver exactamente los mismos archivos en celular, iPad y PC",
                )
            go_prompts = False
            if b_prompts is not None:
                with b_prompts:
                    go_prompts = st.button(
                        "🤖 Usar en Prompts",
                        use_container_width=True,
                        key=f"alta_use_prompts_{ak}",
                        help="Lleva esta foto directo a Prompts + IA sin tener que volver a subirla",
                    )

            if go_prompts and first_img_entry is not None:
                p_fname, p_raw = first_img_entry
                p_bytes = p_raw
                if auto_2054:
                    try:
                        p_bytes = ai_prompt_service_v9.format_image_2054_white(p_raw, target_px=2054)["png"]
                    except Exception:
                        p_bytes = p_raw
                stage_photo_for_prompts(
                    name=os.path.splitext(p_fname)[0] or p_fname,
                    filename=p_fname,
                    raw_bytes=p_bytes,
                    kind=_sheet_tipo_to_prompt_kind(sheet_tipo),
                    source="Alta de Fotos",
                )
                st.rerun()

            if go_drive:
                folder_id, _ = dest_folders[dest_lbl]
                ok_links: List[Tuple[str, str, bool, str]] = []
                errs: List[str] = []
                with st.spinner("Subiendo a Drive (con permiso público por enlace) y registrando en Sheet..."):
                    for idx_f, (orig_name, raw_bytes) in enumerate(selected_files, start=1):
                        file_is_img = is_image_filename(orig_name)
                        out_fname, out_stem = resolve_upload_filename(
                            orig_name, target_stem, idx_f, len(selected_files), auto_2054 and file_is_img
                        )
                        try:
                            payload_bytes = raw_bytes
                            if auto_2054 and file_is_img:
                                fmt = ai_prompt_service_v9.format_image_2054_white(raw_bytes, target_px=2054)
                                payload_bytes = fmt["png"]
                            if file_is_img:
                                link = sheets_service.upload_image_bytes_to_drive(
                                    payload_bytes, out_fname, folder_id
                                )
                            else:
                                link = sheets_service.upload_file_bytes_to_drive(
                                    payload_bytes, out_fname, folder_id
                                )
                            if not link:
                                errs.append(f"{out_fname}: no se pudo subir a Drive")
                                continue
                            fid = sheets_service.extract_drive_id(link)
                            is_pub, perm_msg = sheets_service._last_permission_status.get(
                                fid, (False, "Permiso no verificado")
                            )
                            if reg_sheet and file_is_img and sheets_service.spreadsheet_id:
                                sheets_service.register_in_fotos_normalizadas(sheet_tipo, out_stem, link)
                            ok_links.append((out_fname, link, is_pub, perm_msg))
                        except Exception as exc:  # noqa: BLE001
                            errs.append(f"{out_fname}: {exc}")

                if ok_links:
                    _invalidate_all_studio_caches_safe()
                    st.success(f"✅ {len(ok_links)} archivo(s) subido(s) con nombre exacto.")
                    for nm, lnk, is_pub, p_msg in ok_links:
                        badge_perm = "🌐 Cualquiera con el enlace" if is_pub else f"⚠️ {p_msg}"
                        st.markdown(f"- **{nm}** · {badge_perm} · [Abrir en Drive ↗]({lnk})")
                if errs:
                    st.error("⚠️ " + " | ".join(errs))

            if go_queue:
                q_ok: List[Tuple[str, str]] = []
                q_err: List[str] = []
                with st.spinner("Enviando a la cola compartida en Drive..."):
                    for idx_f, (orig_name, raw_bytes) in enumerate(selected_files, start=1):
                        file_is_img = is_image_filename(orig_name)
                        out_fname, _ = resolve_upload_filename(
                            orig_name, target_stem, idx_f, len(selected_files), auto_2054 and file_is_img
                        )
                        try:
                            payload_bytes = raw_bytes
                            if auto_2054 and file_is_img:
                                fmt = ai_prompt_service_v9.format_image_2054_white(raw_bytes, target_px=2054)
                                payload_bytes = fmt["png"]
                            link = sheets_service.upload_file_bytes_to_drive(
                                payload_bytes, out_fname, staging_folder_id
                            )
                            if not link:
                                q_err.append(f"{out_fname}: no se pudo subir")
                            else:
                                q_ok.append((out_fname, link))
                        except Exception as exc:  # noqa: BLE001
                            q_err.append(f"{out_fname}: {exc}")

                if q_ok:
                    _invalidate_all_studio_caches_safe()
                    st.success(f"☁️ {len(q_ok)} archivo(s) disponibles ahora en todos tus dispositivos.")
                    for nm, lnk in q_ok:
                        st.markdown(f"- **{nm}** · [Abrir en Drive ↗]({lnk})")
                if q_err:
                    st.error("⚠️ " + " | ".join(q_err))

        with st.expander("🔓 Revisar / hacer públicas carpetas de subida (Cualquiera con el enlace)", expanded=False):
            pa, pb = st.columns(2, gap="small")
            with pa:
                if st.button("🔍 Revisar permisos Odoo", use_container_width=True, key=f"alta_perm_chk_{ak}"):
                    st.session_state["alta_staging_folder_id"] = sheets_service.resolve_active_staging_folder_id()
                    lines = []
                    for lbl_d, (fid_d, _) in dest_folders.items():
                        info = sheets_service.inspect_drive_item_permissions(fid_d)
                        lines.append(f"- **{lbl_d}**: {info.get('summary', '⚠️')}")
                    st.session_state[f"alta_perm_rep_{ak}"] = "\n".join(lines)
            with pb:
                if st.button("🌐 Hacer públicas todas", use_container_width=True, type="primary", key=f"alta_perm_fix_{ak}"):
                    lines = []
                    for lbl_d, (fid_d, _) in dest_folders.items():
                        res_f = sheets_service.repair_folder_public_permissions(fid_d)
                        lines.append(
                            f"- **{lbl_d}**: {'🌐 Pública' if res_f.get('folder_public') else '⚠️ ' + str(res_f.get('folder_msg', ''))} "
                            f"({res_f.get('updated', 0)} fotos actualizadas)"
                        )
                    st.session_state[f"alta_perm_rep_{ak}"] = "\n".join(lines)
            if st.session_state.get(f"alta_perm_rep_{ak}"):
                st.markdown(st.session_state[f"alta_perm_rep_{ak}"])

    _render_shared_staging_queue(staging_folder_id, staging_label)
