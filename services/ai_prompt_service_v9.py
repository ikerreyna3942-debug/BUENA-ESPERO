"""
Motor de Prompts e Imagen Multimodal V9 · Estudio IA V9 · Gemini Nano Banana 3.

Diseñado específicamente para Gemini Nano Banana 3 (`gemini-nano-banana-3`):
  * Telas estilo Aplicación 1 (V1): adjunta la foto ORIGINAL de la muestra de tela
    directamente (sin mosaico artificial ni Lienzo Maestro V8 de 196 tiles ni
    aclarado CIELAB), con análisis de color/tejido real y reducción macro ~97%
    cubriendo 100% casco tapizado + cojines con 0% cambio de tono.
  * Prompts cortos, directos y accionables optimizados para Nano Banana 3.
  * Salidas nativas 1K/2K/4K/8K (por defecto 2K -> 2054x2054), fondo blanco puro
    #FFFFFF con `background="opaque"` y 0% sombras.
  * Fallback automático a modelos de imagen V8 si Nano Banana 3 no está disponible.
  * Cero llaves en código (se lee de argumento, entorno, .env o st.secrets).
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from services.ai_prompt_service_v7 import ALL_SINGLE_VIEWS, CHECKLISTS, MODES
from services.ai_prompt_service_v8 import (
    DEFAULT_V8_IMAGE_MODELS,
    AIPromptServiceV8,
    clean_v8_ai_furniture_item,
    resolve_v8_furniture_type_hint,
)

NANO_BANANA_3_MODEL = "gemini-nano-banana-3"

DEFAULT_V9_IMAGE_MODELS: List[str] = [NANO_BANANA_3_MODEL] + [
    m for m in DEFAULT_V8_IMAGE_MODELS if m != NANO_BANANA_3_MODEL
]

NB3_RESOLUTIONS = ("1K", "2K", "4K", "8K")
NB3_THINKING_LEVELS = ("minimal", "medium", "high")
_NB3_MARKER = "[GEMINI NANO BANANA 3"

CAMERA_LEVEL_LINE = (
    "Camera strictly level (0° roll/tilt, zero Dutch angle, perfectly horizontal ground plane, "
    "straight vertical edges/legs with zero crooked or skewed perspective)."
)
ORIENTATION_34_RIGHT_LINE = (
    "Commercial 3/4 perspective (~35°–45°) with the furniture FACING TOWARD THE RIGHT "
    "(front face and seat oriented toward the RIGHT edge of the IMAGE, while the side panel that appears on the LEFT side of the IMAGE "
    "— the furniture's own right side — recedes cleanly in 3D depth; NEVER facing left, NEVER flat 0° front)."
)
WHITE_BG_FRAME_QUALITY_BLOCK = (
    "Pure seamless solid white #FFFFFF (RGB 255,255,255), 0% ground/contact/drop shadows, "
    "0% floor reflections, centered on 2054x2054 px 1:1 canvas filling ~90% of the frame "
    "(tight ~5% pure white margin around the full piece, never clipped), razor-sharp catalog focus "
    "(80mm f/11 commercial studio lighting, crisp fabric weave & wood grain), no text or watermarks."
)

_VIEW_CAMERA_BRIEF: Dict[str, str] = {
    "vista_frontal": f"Straight-on front elevation (0°), eye-level, perfectly centered and symmetrical. {CAMERA_LEVEL_LINE}",
    "vista_perspectiva_3_4": f"{ORIENTATION_34_RIGHT_LINE} {CAMERA_LEVEL_LINE}",
    "vista_3_4_derecha": f"{ORIENTATION_34_RIGHT_LINE} {CAMERA_LEVEL_LINE}",
    "vista_3_4_izquierda": f"Clean 3/4 catalog view angled and facing toward the LEFT (~35°–45°), showing front and right side depth. {CAMERA_LEVEL_LINE}",
    "vista_lateral": f"Strict 90° right side profile elevation (zero 3/4 rotation). {CAMERA_LEVEL_LINE}",
    "vista_lateral_izquierda": f"Strict 90° left side profile elevation (zero 3/4 rotation). {CAMERA_LEVEL_LINE}",
    "vista_3_4_posterior": f"Rear 3/4 perspective showing back upholstery/structure and side depth cleanly. {CAMERA_LEVEL_LINE}",
    "vista_picada_alta": f"Elevated high-angle 3/4 shot (~60°–65° looking down) showing seat/top surface and front depth. {CAMERA_LEVEL_LINE}",
    "vista_superior_cenital": "Strict 90° top-down orthographic overhead view (flat plan perspective, zero roll/tilt).",
}


def _env_choice(name: str, allowed: tuple, default: str) -> str:
    val = (os.environ.get(name) or "").strip()
    if val.upper() in {a.upper() for a in allowed}:
        return next(a for a in allowed if a.upper() == val.upper())
    return default


def build_nb3_directives(image_size: str = "2K", thinking_level: str = "high") -> str:
    """Cabecera compacta de ajustes Nano Banana 3."""
    return (
        f"{_NB3_MARKER} · MODEL {NANO_BANANA_3_MODEL}]\n"
        f"SETTINGS: {image_size}, 1:1 (2054x2054 px), thinking={thinking_level}, "
        'background="opaque" (#FFFFFF, 0% shadows), fill ~90% centered (~5% white margin), level 0° horizon.\n\n'
    )


class AIPromptServiceV9(AIPromptServiceV8):
    """Servicio V9: Telas directas estilo V1 + prompts cortos optimizados para Nano Banana 3."""

    model_name = NANO_BANANA_3_MODEL
    _use_v8_fabric_conditioning_canvas = False

    def __init__(self) -> None:
        super().__init__()
        self.image_size = _env_choice("NB3_IMAGE_SIZE", NB3_RESOLUTIONS, "2K")
        self.thinking_level = _env_choice("NB3_THINKING_LEVEL", NB3_THINKING_LEVELS, "high")

    # ---- Generación de imagen (hooks de V8) ---------------------------------
    def _image_model_chain(self, preferred_image_model: str) -> List[str]:
        first = preferred_image_model or NANO_BANANA_3_MODEL
        if first == "gemini-2.5-flash-image":  # default heredado de V8 -> usar NB3
            first = NANO_BANANA_3_MODEL
        return [first] + [m for m in DEFAULT_V9_IMAGE_MODELS if m != first]

    def _image_generation_config(self, types: Any, model: str) -> Any:
        kwargs: Dict[str, Any] = {"response_modalities": ["IMAGE", "TEXT"]}
        if model == NANO_BANANA_3_MODEL:
            img_cfg = None
            for extra in ({"background": "opaque"}, {}):
                try:
                    img_cfg = types.ImageConfig(aspect_ratio="1:1", image_size=self.image_size, **extra)
                    break
                except Exception:  # SDK antiguo sin `background`
                    continue
            if img_cfg is not None:
                kwargs["image_config"] = img_cfg
            try:
                kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=self.thinking_level)
            except Exception:
                pass
        try:
            return types.GenerateContentConfig(**kwargs)
        except Exception:
            return types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"])

    # ---- Telas estilo Aplicación 1 (sin mosaico ni aclarado artificial V8) --
    def build_calibrated_swatch_preview_bytes(
        self,
        fabric_bytes: Optional[bytes],
        boost: Optional[float] = None,
        custom_notes: str = "",
        **kwargs: Any,
    ) -> bytes:
        """En V9 (estilo App 1) la muestra de tela se conserva 100% original, sin retoque ni mosaico."""
        _ = boost, custom_notes, kwargs
        return bytes(fabric_bytes) if fabric_bytes else b""

    def analyze_fabric_v1_style(
        self,
        fabric_bytes: Optional[bytes],
        sample_name: str = "",
        api_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Analiza píxeles reales (boost=0.0, HEX/RGB exacto + líneas/figuras/textura) y enriquece opcionalmente con visión IA."""
        from services.swatch_fidelity import analyze_swatch_exact

        clean_name = os.path.splitext(str(sample_name or "").strip())[0].replace("_", " ").strip()
        fallback_name = clean_name or "Muestra de tela"
        exact = analyze_swatch_exact(fabric_bytes, material_type="fabric", sample_name=fallback_name)
        if not fabric_bytes:
            return exact
        try:
            from services.ai_prompt_service_v1 import ai_prompt_service

            res = ai_prompt_service.analyze_material(fabric_bytes, api_key=api_key, material_type="fabric")
            if isinstance(res, dict) and res:
                merged = dict(exact)
                vis_name = str(res.get("name") or "").strip()
                if vis_name and not vis_name.startswith("Muestra ("):
                    merged["name"] = clean_name or vis_name
                vis_tex = str(res.get("texture_detail") or "").strip()
                if vis_tex and "micro-weave texture with authentic depth" not in vis_tex.lower():
                    merged["vision_texture_detail"] = vis_tex
                    merged["texture_detail"] = vis_tex
                vis_col = str(res.get("color_description") or "").strip()
                if vis_col and "tono y matiz" not in vis_col.lower():
                    merged["vision_color_description"] = vis_col
                if res.get("finish_type"):
                    merged["finish_type"] = str(res["finish_type"]).strip()
                return merged
        except Exception:
            pass
        return exact

    def analyze_material(
        self,
        sample_bytes: bytes,
        api_key: Optional[str] = None,
        material_type: str = "auto",
        sample_name: str = "",
        boost: Optional[float] = None,
        custom_notes: str = "",
    ) -> Dict[str, Any]:
        """En V9 tela y madera siempre miden píxeles reales (boost=0.0, HEX/RGB exacto + líneas/figuras/vetas) y enriquecen opcionalmente con visión."""
        mtype = (material_type or "auto").strip().lower()
        if any(k in mtype for k in ("fabric", "tela", "textil", "upholstery", "tapiz")):
            return self.analyze_fabric_v1_style(sample_bytes, sample_name=sample_name, api_key=api_key)

        from services.swatch_fidelity import analyze_swatch_exact

        clean_name = os.path.splitext(str(sample_name or "Muestra de madera").strip())[0].replace("_", " ").strip() or "Muestra de madera"
        exact_wood = analyze_swatch_exact(sample_bytes, material_type="wood", sample_name=clean_name)
        try:
            vis = super().analyze_material(
                sample_bytes,
                api_key=api_key,
                material_type=material_type,
                sample_name=sample_name,
                boost=boost,
                custom_notes=custom_notes,
            )
            if isinstance(vis, dict) and vis:
                merged = dict(exact_wood)
                vis_tex = str(vis.get("texture_detail") or "").strip()
                if vis_tex and "fallback" not in vis_tex.lower():
                    merged["texture_detail"] = f"{exact_wood['texture_detail']} | {vis_tex}"
                vis_pat = str(vis.get("pattern_and_figures") or "").strip()
                if vis_pat and "unpatterned" not in vis_pat.lower() and "fallback" not in vis_pat.lower():
                    merged["pattern_and_figures"] = f"{exact_wood['pattern_and_figures']} | {vis_pat}"
                vis_col = str(vis.get("color_description") or "").strip()
                if vis_col and "tono y matiz" not in vis_col.lower() and "fallback" not in vis_col.lower():
                    merged["color_description"] = f"{exact_wood['color_description']} ({vis_col})"
                if vis.get("finish_type"):
                    merged["finish_type"] = str(vis["finish_type"]).strip()
                return merged
        except Exception:
            pass
        return exact_wood

    def analyze_all_parallel(
        self,
        furniture_bytes: Any = None,
        wood_bytes: Optional[bytes] = None,
        wood_name: str = "",
        fabric_bytes: Optional[bytes] = None,
        fabric_name: str = "",
        notas_ia: str = "",
        api_key: Optional[str] = None,
        skip_furniture: bool = False,
        custom_notes: str = "",
        **kwargs: Any,
    ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """Análisis paralelo V9: mueble y madera (V7/V8) + tela directa estilo App 1 (sin CIELAB boost)."""
        _ = custom_notes, kwargs
        try:
            from services.observability import copy_context_for_thread
        except Exception:
            copy_context_for_thread = lambda fn, *a, **kw: (lambda: fn(*a, **kw))  # noqa: E731

        furn_list: Optional[List[bytes]] = None
        if furniture_bytes:
            furn_list = [furniture_bytes] if isinstance(furniture_bytes, (bytes, bytearray)) else list(furniture_bytes)

        f_ana: Dict[str, Any] = {}
        w_ana: Optional[Dict[str, Any]] = None
        t_ana: Optional[Dict[str, Any]] = None

        with ThreadPoolExecutor(max_workers=3) as ex:
            fut_f = (
                ex.submit(
                    copy_context_for_thread(
                        self.analyze_furniture_for_enhancement,
                        furn_list,
                        api_key,
                        None,
                        None,
                        notas_ia,
                    )
                )
                if (furn_list and not skip_furniture)
                else None
            )
            fut_w = (
                ex.submit(
                    copy_context_for_thread(
                        self.analyze_material,
                        wood_bytes,
                        api_key,
                        "wood",
                        wood_name,
                    )
                )
                if wood_bytes
                else None
            )
            fut_t = (
                ex.submit(
                    copy_context_for_thread(
                        self.analyze_fabric_v1_style,
                        fabric_bytes,
                        fabric_name,
                        api_key,
                    )
                )
                if fabric_bytes
                else None
            )
            if fut_f is not None:
                try:
                    f_ana = fut_f.result() or {}
                except Exception as exc:
                    print(f"[AIPromptServiceV9] Aviso en análisis paralelo de mueble: {exc}")
                    f_ana = {}
            if fut_w is not None:
                try:
                    w_ana = fut_w.result()
                except Exception as exc:
                    print(f"[AIPromptServiceV9] Aviso en análisis paralelo de madera: {exc}")
                    w_ana = None
            if fut_t is not None:
                try:
                    t_ana = fut_t.result()
                except Exception as exc:
                    print(f"[AIPromptServiceV9] Aviso en análisis paralelo de tela: {exc}")
                    t_ana = self.analyze_fabric_v1_style(None, sample_name=fabric_name, api_key=None)

        return f_ana, w_ana, t_ana

    def build_v8_reference_pack(
        self,
        mode: str = "catalogo",
        material_mode: str = "fabric_only",
        furniture_name: str = "Mueble",
        furniture_filenames: Optional[List[str]] = None,
        furniture_bytes_list: Optional[List[bytes]] = None,
        furniture_source: str = "",
        fabric_label: str = "",
        fabric_filename: str = "",
        fabric_bytes: Optional[bytes] = None,
        wood_label: str = "",
        wood_filename: str = "",
        wood_bytes: Optional[bytes] = None,
        batch_views: Optional[List[Tuple[str, bytes]]] = None,
        batch_ref_filename: str = "",
        batch_ref_bytes: Optional[bytes] = None,
        target_view: Optional[Tuple[str, bytes]] = None,
        tipo_mueble: str = "",
        medidas_texto: str = "",
        has_ref: bool = False,
        include_anchor: bool = False,
        is_hd_swatch: bool = False,
        boost: Optional[float] = None,
        vista_id: str = "",
        custom_notes: str = "",
        texture_scale_factor: Optional[float] = None,
        total_tiles_override: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Pack de referencias limpio V9 (estilo App 1 para telas):
          - Envía SIEMPRE la foto ORIGINAL de la tela (sin mosaico ni Lienzo Maestro V8).
          - Mismo orden 1-a-1 para miniaturas 76x76, ZIP y prompts Nano Banana 3.
        """
        _ = tipo_mueble, medidas_texto, has_ref, include_anchor, boost, custom_notes, texture_scale_factor, total_tiles_override
        pack: List[Dict[str, Any]] = []
        furn_src_badge = f"Mueble · {furniture_source}" if furniture_source else "Mueble"

        raw_fnames = [str(x).strip() for x in (furniture_filenames or []) if str(x or "").strip()]
        f_bytes_seq = list(furniture_bytes_list or [])
        if not raw_fnames and f_bytes_seq:
            raw_fnames = [f"mueble_{i + 1}.png" for i in range(len(f_bytes_seq))]
        if not raw_fnames:
            raw_fnames = [furniture_name or "mueble.png"]
        canon_furn = [self._canonical_photo_filename(fn, f"mueble_{i + 1}.png") for i, fn in enumerate(raw_fnames)]
        primary_furn_file = canon_furn[0]
        primary_furn_bytes = f_bytes_seq[0] if f_bytes_seq else b""

        # 1) Muestra plana HD 8K
        if mode == "hd" and is_hd_swatch:
            sw_b = primary_furn_bytes or fabric_bytes or wood_bytes or b""
            sw_badge = "Tela" if fabric_bytes else ("Madera" if wood_bytes else "Muestra")
            pack.append({
                "slot_index": 1,
                "filename": primary_furn_file,
                "label": f"Image 1 · {sw_badge}",
                "bytes": sw_b,
                "role": "swatch_hd",
                "guide_line": f'Image 1: Muestra original ("{primary_furn_file}")',
            })
            return pack

        # 2) Plano Técnico CAD: solo mueble
        if mode == "plano" or (mode == "vista_suelta" and vista_id == "vista_plano_tecnico"):
            pack.append({
                "slot_index": 1,
                "filename": primary_furn_file,
                "label": f"Image 1 · {furn_src_badge}",
                "bytes": primary_furn_bytes,
                "role": "primary_furniture",
                "guide_line": f'Image 1: Mueble original ("{primary_furn_file}")',
            })
            return pack

        # 3) Lote Clonar Color
        if mode == "clonar_color":
            base_file = self._canonical_photo_filename(batch_ref_filename or primary_furn_file, "color_base.png")
            base_b = batch_ref_bytes or primary_furn_bytes
            pack.append({
                "slot_index": 1,
                "filename": base_file,
                "label": "Image 1 · Color base",
                "bytes": base_b,
                "role": "color_master",
                "guide_line": f'Image 1: Color y acabado base ("{base_file}")',
            })
            views_seq = [target_view] if target_view is not None else list(batch_views or [])
            for idx, (vn, vb) in enumerate(views_seq, start=2):
                v_file = self._canonical_photo_filename(vn, f"vista_{idx - 1}.png")
                pack.append({
                    "slot_index": idx,
                    "filename": v_file,
                    "label": f"Image {idx} · Vista {idx - 1}",
                    "bytes": vb,
                    "role": "target_view",
                    "guide_line": f'Image {idx}: Vista del mueble ("{v_file}")',
                })
            return pack

        # 4) Lote Tela (estilo V1: Image 1 = tela original limpia, Image 2..N = vistas)
        if mode == "vistas_tela":
            fab_file = self._canonical_photo_filename(fabric_filename or batch_ref_filename or fabric_label, "tela.png")
            fab_b = fabric_bytes or batch_ref_bytes or b""
            if fab_b or fabric_label or fabric_filename:
                pack.append({
                    "slot_index": 1,
                    "filename": fab_file,
                    "label": "Image 1 · Tela",
                    "bytes": fab_b,
                    "role": "fabric_swatch",
                    "guide_line": f'Image 1: Muestra de tela original ("{fab_file}")',
                })
            views_seq = [target_view] if target_view is not None else list(batch_views or [])
            start_i = len(pack) + 1
            for offset, (vn, vb) in enumerate(views_seq):
                slot_i = start_i + offset
                v_file = self._canonical_photo_filename(vn, f"vista_{offset + 1}.png")
                pack.append({
                    "slot_index": slot_i,
                    "filename": v_file,
                    "label": f"Image {slot_i} · Vista {offset + 1}",
                    "bytes": vb,
                    "role": "target_view",
                    "guide_line": f'Image {slot_i}: Vista del mueble ("{v_file}")',
                })
            return pack

        # 5) Flujo estándar (Mueble + Tela original directa + Madera original)
        pack.append({
            "slot_index": 1,
            "filename": primary_furn_file,
            "label": f"Image 1 · {furn_src_badge}",
            "bytes": primary_furn_bytes,
            "role": "primary_furniture",
            "guide_line": f'Image 1: Mueble original ("{primary_furn_file}")',
        })
        slot = 2

        wants_fabric = bool(fabric_bytes or fabric_label or fabric_filename) and (
            mode != "material" or material_mode in ("fabric_only", "dual")
        )
        wants_wood = bool(wood_bytes or wood_label or wood_filename) and (
            mode != "material" or material_mode in ("wood_only", "dual")
        )

        if wants_fabric:
            fab_file = self._canonical_photo_filename(fabric_filename or fabric_label, "tela.png")
            pack.append({
                "slot_index": slot,
                "filename": fab_file,
                "label": f"Image {slot} · Tela",
                "bytes": fabric_bytes or b"",
                "role": "fabric_swatch",
                "guide_line": f'Image {slot}: Muestra de tela original ("{fab_file}")',
            })
            slot += 1

        if wants_wood:
            wood_file = self._canonical_photo_filename(wood_filename or wood_label, "madera.png")
            pack.append({
                "slot_index": slot,
                "filename": wood_file,
                "label": f"Image {slot} · Madera",
                "bytes": wood_bytes or b"",
                "role": "wood_swatch",
                "guide_line": f'Image {slot}: Muestra de madera ("{wood_file}")',
            })
            slot += 1

        # Fotos extra de referencia del mismo mueble (si el usuario cargó más de 1)
        for extra_i in range(1, len(canon_furn)):
            ex_fn = canon_furn[extra_i]
            ex_b = f_bytes_seq[extra_i] if extra_i < len(f_bytes_seq) else b""
            pack.append({
                "slot_index": slot,
                "filename": ex_fn,
                "label": f"Image {slot} · Ref {extra_i + 1}",
                "bytes": ex_b,
                "role": "aux_furniture",
                "guide_line": f'Image {slot}: Ángulo auxiliar del mueble ("{ex_fn}")',
            })
            slot += 1

        return pack

    # ---- Utilidades de prompts cortos para Nano Banana 3 --------------------
    def _inject_nb3(self, res: Any) -> Any:
        if not isinstance(res, dict):
            return res
        header = build_nb3_directives(self.image_size, self.thinking_level)

        def _prefix(txt: Any) -> Any:
            if isinstance(txt, str) and txt and _NB3_MARKER not in txt:
                return header + txt
            return txt

        for it in res.get("items") or []:
            if isinstance(it, dict) and "google_ai_studio" in it:
                it["google_ai_studio"] = _prefix(it["google_ai_studio"])
        if "google_ai_studio" in res:
            res["google_ai_studio"] = _prefix(res["google_ai_studio"])
        res["model"] = NANO_BANANA_3_MODEL
        return res

    @staticmethod
    def _pack_image_map_line(pack: List[Dict[str, Any]]) -> str:
        parts = [f'Image {p["slot_index"]}="{p["filename"]}" ({p["role"].replace("_", " ")})' for p in pack]
        return "IMAGES: " + " | ".join(parts)

    @staticmethod
    def _find_slot(pack: List[Dict[str, Any]], role: str) -> Optional[Dict[str, Any]]:
        for p in pack:
            if p.get("role") == role:
                return p
        return None

    @staticmethod
    def _short_fabric_block(
        f_slot: Dict[str, Any],
        fa: Dict[str, Any],
        fabric_label: str,
    ) -> str:
        from services.swatch_fidelity import analyze_swatch_exact, format_fabric_fidelity_en

        eff_fa = dict(fa or {})
        if not eff_fa.get("palette_summary") and f_slot.get("bytes"):
            exact = analyze_swatch_exact(
                f_slot.get("bytes"),
                material_type="fabric",
                sample_name=str(eff_fa.get("name") or fabric_label or f_slot.get("filename") or ""),
            )
            for k, v in exact.items():
                if k not in eff_fa or not eff_fa.get(k):
                    eff_fa[k] = v
                elif k in ("palette_summary", "mean_hex", "mean_rgb", "palette_hex", "pattern_kind", "has_visible_pattern"):
                    eff_fa[k] = v
            if exact.get("pattern_and_figures") and exact["pattern_and_figures"] not in str(eff_fa.get("pattern_and_figures") or ""):
                eff_fa["pattern_and_figures"] = exact["pattern_and_figures"]
            if exact.get("color_description") and exact.get("mean_hex") and exact["mean_hex"] not in str(eff_fa.get("color_description") or ""):
                eff_fa["color_description"] = exact["color_description"]

        slot_ref = f'Image {f_slot["slot_index"]} "{f_slot["filename"]}"'
        return format_fabric_fidelity_en(slot_ref, eff_fa, fabric_label or f_slot.get("filename") or "")

    @staticmethod
    def _short_wood_block(
        w_slot: Dict[str, Any],
        wa: Dict[str, Any],
        wood_label: str,
    ) -> str:
        from services.swatch_fidelity import analyze_swatch_exact, format_wood_fidelity_en

        eff_wa = dict(wa or {})
        if not eff_wa.get("palette_summary") and w_slot.get("bytes"):
            exact = analyze_swatch_exact(
                w_slot.get("bytes"),
                material_type="wood",
                sample_name=str(eff_wa.get("name") or wood_label or w_slot.get("filename") or ""),
            )
            for k, v in exact.items():
                if k not in eff_wa or not eff_wa.get(k):
                    eff_wa[k] = v
                elif k in ("palette_summary", "mean_hex", "mean_rgb", "palette_hex", "pattern_kind", "has_visible_pattern"):
                    eff_wa[k] = v
            if exact.get("pattern_and_figures") and exact["pattern_and_figures"] not in str(eff_wa.get("pattern_and_figures") or ""):
                eff_wa["pattern_and_figures"] = exact["pattern_and_figures"]
            if exact.get("color_description") and exact.get("mean_hex") and exact["mean_hex"] not in str(eff_wa.get("color_description") or ""):
                eff_wa["color_description"] = exact["color_description"]

        slot_ref = f'Image {w_slot["slot_index"]} "{w_slot["filename"]}"'
        return format_wood_fidelity_en(slot_ref, eff_wa, wood_label or w_slot.get("filename") or "")

    @staticmethod
    def _short_white_bg_line(is_white: bool) -> str:
        if is_white:
            return f"BACKGROUND & FRAMING: {WHITE_BG_FRAME_QUALITY_BLOCK}"
        return "BACKGROUND: Preserve the exact original background, scene lighting, and framing of Image 1."

    def _compose_nb3_prompt(
        self,
        pack: List[Dict[str, Any]],
        task_line: str,
        lock_line: str,
        fabric_line: str = "",
        wood_line: str = "",
        bg_line: str = "",
        medidas_texto: str = "",
        notas_usuario: str = "",
        avoid_line: str = "",
        out_fname: str = "",
        camera_line: str = "",
        emit_no_swatch_lock: bool = True,
    ) -> str:
        _ = out_fname
        lines: List[str] = [
            self._pack_image_map_line(pack),
            f"TASK: {task_line}",
            f"LOCK: {lock_line}",
        ]
        if camera_line:
            lines.append(f"CAMERA & HORIZON: {camera_line}")
        if medidas_texto and medidas_texto.strip():
            lines.append(
                f"DIMENSIONS (1:1 exact real-world scale — MUST respect these exact physical proportions): {medidas_texto.strip()}."
            )
        if fabric_line:
            lines.append(fabric_line)
        if wood_line:
            lines.append(wood_line)
        if emit_no_swatch_lock:
            has_f = bool(fabric_line or self._find_slot(pack, "fabric_swatch"))
            has_w = bool(wood_line or self._find_slot(pack, "wood_swatch"))
            if not has_f and not has_w:
                lines.append("NO wood/fabric swatch attached: keep original wood & upholstery untouched.")
            elif not has_w:
                lines.append("NO wood swatch attached: keep original wood/base untouched.")
            elif not has_f:
                lines.append("NO fabric swatch attached: keep original upholstery untouched.")
        if bg_line:
            lines.append(bg_line)
        if notas_usuario and notas_usuario.strip():
            lines.append(f"NOTES: {notas_usuario.strip()}")
        if avoid_line:
            lines.append(f"AVOID: {avoid_line}")
        return "\n".join(lines)

    def _build_nb3_item_dict(
        self,
        item_id: str,
        label: str,
        short_name: str,
        icon: str,
        prompt_body: str,
        pack: List[Dict[str, Any]],
        checklist: List[str],
        out_fname: str,
        needs_anchor: bool = False,
        preview_bytes: Optional[bytes] = None,
        image_size_override: str = "",
    ) -> Dict[str, Any]:
        header = build_nb3_directives(image_size_override or self.image_size, self.thinking_level)
        ais_full = header + prompt_body
        it: Dict[str, Any] = {
            "id": item_id,
            "label": label,
            "short_name": short_name,
            "icon": icon,
            "google_ai_studio": ais_full,
            "chatgpt_dalle3": prompt_body,
            "midjourney_v6": prompt_body,
            "checklist": checklist,
            "needs_anchor": needs_anchor,
            "attachment_guide": [p["guide_line"] for p in pack],
            "output_filename": out_fname,
        }
        if preview_bytes is not None:
            it["preview_bytes"] = preview_bytes
        return it

    def _build_single_nb3_view(
        self,
        view_id: str,
        furn_item: str,
        pack: List[Dict[str, Any]],
        fa: Dict[str, Any],
        wa: Dict[str, Any],
        fabric_label: str,
        wood_label: str,
        medidas_texto: str,
        notas_usuario: str,
        lugar_casa: str,
        out_fname: str,
        white_bg_enabled: bool = True,
    ) -> Dict[str, Any]:
        meta = ALL_SINGLE_VIEWS.get(view_id, {"label": view_id, "short": view_id, "icon": "🖼️"})
        f_slot = self._find_slot(pack, "fabric_swatch")
        w_slot = self._find_slot(pack, "wood_swatch")
        fab_line = self._short_fabric_block(f_slot, fa, fabric_label) if f_slot else ""
        wood_line = self._short_wood_block(w_slot, wa, wood_label) if w_slot else ""

        if view_id == "vista_plano_tecnico":
            dim_req = f" Label ONLY these exact dimensions in cm: {medidas_texto.strip()}." if medidas_texto.strip() else " Include clean width, depth, and height dimension arrows."
            body = self._compose_nb3_prompt(
                pack=pack,
                task_line=f"Create a clean 2D technical CAD line drawing (front, side, top orthographic views) of the {furn_item} in Image 1.{dim_req}",
                lock_line="Match exact silhouette, proportions, leg geometry, and cushion divisions of Image 1.",
                bg_line="STYLE: Crisp pure black (#000000) CAD lines on pure solid white #FFFFFF background. Zero color, zero shading, zero textures.",
                medidas_texto=medidas_texto,
                notas_usuario=notas_usuario,
                avoid_line="3D shading, colors, textures, gradients, perspective distortion, messy lines, watermarks.",
                out_fname=out_fname,
                emit_no_swatch_lock=False,
            )
            return self._build_nb3_item_dict(
                item_id=view_id,
                label=meta["label"],
                short_name=meta["short"],
                icon=meta["icon"],
                prompt_body=body,
                pack=pack,
                checklist=CHECKLISTS.get(view_id, CHECKLISTS["vista_plano_tecnico"]),
                out_fname=out_fname,
            )

        if view_id == "vista_entorno_cliente":
            room = (lugar_casa or "").strip() or "modern luxury living space"
            body = self._compose_nb3_prompt(
                pack=pack,
                task_line=(
                    f"Place the exact, unmodified {furn_item} from Image 1 as the central focal point in a wide architectural photo of a {room}, "
                    "using contrasting room tones and varied, non-generic decor/layout."
                ),
                lock_line="Keep exact geometry, proportions, legs, seams, and true real-world 1:1 scale of Image 1 with zero redesign.",
                camera_line=CAMERA_LEVEL_LINE,
                fabric_line=fab_line,
                wood_line=wood_line,
                bg_line=(
                    "LIGHTING & LENS: Natural editorial interior daylight, foreground furniture macro-sharp and crisply defined, "
                    "background room softly out of focus (~60% smooth bokeh depth-of-field), strictly ZERO text, logos, or watermarks."
                ),
                medidas_texto=medidas_texto,
                notas_usuario=notas_usuario,
                avoid_line="tilted horizon, Dutch angle, crooked legs, altered furniture shape, oversized/undersized scale, color shift, washed-out fabric, clutter, text, watermarks.",
                out_fname=out_fname,
            )
            return self._build_nb3_item_dict(
                item_id=view_id,
                label=meta["label"],
                short_name=meta["short"],
                icon=meta["icon"],
                prompt_body=body,
                pack=pack,
                checklist=CHECKLISTS.get(view_id, CHECKLISTS["vista_entorno_cliente"]),
                out_fname=out_fname,
            )

        cam_txt = _VIEW_CAMERA_BRIEF.get(view_id, _VIEW_CAMERA_BRIEF["vista_3_4_derecha"])
        avoid_dir = (
            "facing left, left-facing, flat frontal 0-degree angle, "
            if view_id in ("vista_3_4_derecha", "vista_perspectiva_3_4")
            else ""
        )
        body = self._compose_nb3_prompt(
            pack=pack,
            task_line=f"Render the exact {furn_item} from Image 1 in this camera angle: {cam_txt}",
            lock_line="Preserve every structural detail, silhouette, seams, cushion count, folds, and legs from Image 1 with zero redesign.",
            camera_line=CAMERA_LEVEL_LINE,
            fabric_line=fab_line,
            wood_line=wood_line,
            bg_line=self._short_white_bg_line(white_bg_enabled),
            medidas_texto=medidas_texto,
            notas_usuario=notas_usuario,
            avoid_line=(
                f"{avoid_dir}tilted horizon, Dutch angle, crooked legs, tiny distant furniture, clipped edges, "
                "shadows, contact shadows, reflections, altered geometry, wrong camera angle, oversized fabric weave, flat solid paint, color shift, text, watermarks."
            ),
            out_fname=out_fname,
        )
        return self._build_nb3_item_dict(
            item_id=view_id,
            label=meta["label"],
            short_name=meta["short"],
            icon=meta["icon"],
            prompt_body=body,
            pack=pack,
            checklist=CHECKLISTS.get(view_id, CHECKLISTS["vista_3_4_derecha"]),
            out_fname=out_fname,
        )

    def build_prompts(
        self,
        mode: str,
        furniture_name: str,
        furniture_analysis: Optional[Dict[str, Any]] = None,
        wood_analysis: Optional[Dict[str, Any]] = None,
        fabric_analysis: Optional[Dict[str, Any]] = None,
        notas_usuario: str = "",
        tipo_mueble: str = "",
        medidas_texto: str = "",
        lugar_casa: str = "",
        vista_id: str = "vista_frontal",
        material_mode: str = "fabric_only",
        wood_label: str = "",
        fabric_label: str = "",
        has_reference_imgs: bool = False,
        white_bg_enabled: bool = True,
        classic_numbering: bool = False,
        batch_ref_bytes: Optional[bytes] = None,
        batch_views: Optional[List[Tuple[str, bytes]]] = None,
        api_key: Optional[str] = None,
        furniture_filenames: Optional[List[str]] = None,
        wood_filename: str = "",
        fabric_filename: str = "",
        batch_ref_filename: str = "",
        furniture_bytes_list: Optional[List[bytes]] = None,
        fabric_bytes: Optional[bytes] = None,
        wood_bytes: Optional[bytes] = None,
        precomputed_pack: Optional[List[Dict[str, Any]]] = None,
        rotate_to_34_right: bool = False,
        app_photo_mode: bool = False,
    ) -> Dict[str, Any]:
        _ = classic_numbering, has_reference_imgs, api_key
        if mode not in MODES:
            raise ValueError(f"Modo V9 desconocido: {mode}")

        ma = furniture_analysis or {}
        wa = wood_analysis or {}
        fa = dict(fabric_analysis or {})
        notas_clean = (notas_usuario or "").strip()
        clean_base_name = os.path.splitext(str(furniture_name or "Mueble").strip())[0].strip() or "Mueble"

        primary_fn_hint = (
            (furniture_filenames[0] if furniture_filenames else "")
            or (batch_views[0][0] if batch_views else "")
        )
        ai_item_raw = str(ma.get("furniture_item") or "").strip()
        is_swatch_hd = bool(ma.get("is_material_swatch"))
        ai_item_eff = ai_item_raw if is_swatch_hd else clean_v8_ai_furniture_item(ai_item_raw)
        type_hint = resolve_v8_furniture_type_hint(
            tipo_mueble=tipo_mueble,
            ai_furniture_item=ai_item_eff,
            furniture_name=furniture_name,
            primary_filename=primary_fn_hint,
        )
        furn_item = (tipo_mueble or "").strip() or ai_item_eff or type_hint or furniture_name or "furniture piece"
        profile_search = f"{furn_item} {type_hint} {furniture_name} {primary_fn_hint} {medidas_texto} {notas_clean}"
        profile = self.detect_furniture_profile(type_hint or furn_item, profile_search, ma.get("geometric_structure") or "")

        pack = precomputed_pack or self.build_v8_reference_pack(
            mode=mode,
            vista_id=vista_id,
            material_mode=material_mode,
            furniture_name=furniture_name,
            furniture_filenames=furniture_filenames,
            furniture_bytes_list=furniture_bytes_list,
            fabric_label=fabric_label,
            fabric_filename=fabric_filename,
            fabric_bytes=fabric_bytes,
            wood_label=wood_label,
            wood_filename=wood_filename,
            wood_bytes=wood_bytes,
            batch_views=batch_views,
            batch_ref_filename=batch_ref_filename,
            batch_ref_bytes=batch_ref_bytes,
            is_hd_swatch=is_swatch_hd,
        )

        items: List[Dict[str, Any]] = []

        if mode == "catalogo":
            f_slot = self._find_slot(pack, "fabric_swatch")
            w_slot = self._find_slot(pack, "wood_swatch")
            fab_line = self._short_fabric_block(f_slot, fa, fabric_label) if f_slot else ""
            wood_line = self._short_wood_block(w_slot, wa, wood_label) if w_slot else ""
            dims_bp: List[str] = []
            if profile.get("diam_cm"):
                dims_bp.append(f"Diámetro Ø: {self._fmt_num(profile['diam_cm'])} cm")
            if profile.get("height_cm"):
                dims_bp.append(f"Alto: {self._fmt_num(profile['height_cm'])} cm")
            if profile.get("width_cm"):
                dims_bp.append(f"Ancho: {self._fmt_num(profile['width_cm'])} cm")
            if profile.get("depth_cm"):
                dims_bp.append(f"{'Grosor' if profile['category'] == 'mirror' else 'Fondo'}: {self._fmt_num(profile['depth_cm'])} cm")
            dims_summary_txt = ", ".join(dims_bp) if dims_bp else (medidas_texto.strip() or "exact proportions from Image 1")

            if f_slot or w_slot:
                lock_7 = (
                    "STRICT GEOMETRY & IDENTITY LOCK: Keep 100% identical 3D geometry, silhouette, cushion count, seams, proportions, "
                    "and unedited parts from Image 1 across ALL 7 views. Apply ONLY the attached sample(s) consistently — change ONLY the camera angle for each view."
                )
            else:
                lock_7 = (
                    "STRICT IDENTITY LOCK: DO NOT modify the furniture's texture, fabric/wood color, weave, grain, finish, or 3D geometry in any view. "
                    "Only orbit the camera cleanly to generate each of the 7 requested views."
                )

            views_block = (
                "DELIVERY (7 SEPARATE STANDALONE FILES — NO COLLAGE / NO GRID):\n"
                "Generate 7 separate standalone 1:1 images (2054x2054 px each, filling ~90% of frame with ~5% pure white margin). NEVER merge views into a collage or grid.\n"
                "If your platform supports emitting multiple separate images in one turn, output ALL 7 standalone views right now (Vista 1 to Vista 7). "
                "Otherwise output Vista 1 immediately and conclude with: \"📸 Vista 1 generada. Escribe 'foto' para generar la Vista 2 (3/4 Derecha 45°).\" "
                "— then emit each next standalone view one per turn when the user replies 'foto':\n"
                "1. Vista 1 · Frontal 0°: Straight-on front elevation (0°), eye-level, centered on pure white #FFFFFF (0% shadows).\n"
                "2. Vista 2 · 3/4 Derecha 45°: Classic 3/4 perspective (~45°) FACING TOWARD THE RIGHT (front oriented right, left side receding cleanly) on pure white #FFFFFF (0% shadows).\n"
                "3. Vista 3 · Lateral 90°: Strict 90° side profile elevation on pure white #FFFFFF (0% shadows).\n"
                "4. Vista 4 · Picada Alta 65°: Elevated high-angle 3/4 view (~60°–65° looking down) on pure white #FFFFFF (0% shadows).\n"
                "5. Vista 5 · Superior Cenital 90°: Strict 90° top-down overhead plan view on pure white #FFFFFF (0% shadows).\n"
                f"6. Vista 6 · Plano Técnico Isométrico: Pure black (#000000) CAD line art only on pure white #FFFFFF (0% color/shading), exact dimensions: {dims_summary_txt}.\n"
                "7. Vista 7 · 3/4 Posterior / Trasera: Clean rear 3/4 commercial view showing back & side depth on pure white #FFFFFF (0% shadows)."
            )

            body = self._compose_nb3_prompt(
                pack=pack,
                task_line=(
                    f"Generate ALL 7 separate standalone high-quality studio catalog views of the exact {furn_item} ('{clean_base_name}') "
                    "from Image 1 on pure solid white background #FFFFFF (RGB 255,255,255) with 0% shadows."
                ),
                lock_line=lock_7,
                camera_line=CAMERA_LEVEL_LINE,
                fabric_line=fab_line,
                wood_line=wood_line,
                bg_line=(
                    f"BACKGROUND & FRAMING (ALL 7 VIEWS): {WHITE_BG_FRAME_QUALITY_BLOCK}\n"
                    f"{views_block}"
                ),
                medidas_texto=medidas_texto,
                notas_usuario=notas_clean,
                avoid_line="collage, grid, split screen, multiple views in one image, tilted horizon, Dutch angle, crooked legs, tiny distant furniture, shadows, contact shadows, reflections, room/colored background, modified texture, modified color, altered geometry, text, watermarks.",
                out_fname=f"{clean_base_name}.png",
            )
            items.append(
                self._build_nb3_item_dict(
                    item_id="catalogo_7_vistas",
                    label="📸 7 Vistas · 1 Prompt · Fondo Blanco · NB3",
                    short_name="7 Vistas",
                    icon="📸",
                    prompt_body=body,
                    pack=pack,
                    checklist=[
                        "¿Entregó las 7 vistas por separado (sin collage ni cuadrícula), todas derechas en fondo blanco puro #FFFFFF, llenando ~90% y 0% sombras?",
                        "¿Conservó 100% intacta la textura, color y geometría del mueble cambiando únicamente el ángulo pedido en cada vista?",
                        "¿La Vista 6 (Plano Técnico) muestra solo líneas negras sobre #FFFFFF con las medidas exactas?",
                    ],
                    out_fname=f"{clean_base_name}.png",
                )
            )

        elif mode == "vista_suelta":
            items.append(
                self._build_single_nb3_view(
                    view_id=vista_id,
                    furn_item=furn_item,
                    pack=pack,
                    fa=fa,
                    wa=wa,
                    fabric_label=fabric_label,
                    wood_label=wood_label,
                    medidas_texto=medidas_texto,
                    notas_usuario=notas_clean,
                    lugar_casa=lugar_casa,
                    out_fname=f"{clean_base_name}.png",
                    white_bg_enabled=white_bg_enabled,
                )
            )

        elif mode == "material":
            f_slot = self._find_slot(pack, "fabric_swatch")
            w_slot = self._find_slot(pack, "wood_swatch")
            fab_line = self._short_fabric_block(f_slot, fa, fabric_label) if f_slot else ""
            wood_line = self._short_wood_block(w_slot, wa, wood_label) if w_slot else ""
            cam_lock = str(ma.get("camera_angle") or "").strip() or "the exact same camera angle and framing as Image 1"
            if f_slot and w_slot:
                task_txt = (
                    f"Meticulously analyze Image 1 ({furn_item}), fabric swatch Image {f_slot['slot_index']}, and wood swatch Image {w_slot['slot_index']}. "
                    f"Accurately replace BOTH 100% of the fabric upholstery using Image {f_slot['slot_index']} AND 100% of the wooden components using Image {w_slot['slot_index']}."
                )
                lock_mat = (
                    f"Preserve exact 3D shape, contours, seams, piping, cushion folds, natural light falloff, proportions & camera ({cam_lock}) of Image 1. "
                    "Authentic DSLR photo only (never CGI/3D render); zero text or color palettes."
                )
                avoid_mat = "CGI, 3d render, plastic sheen, flat digital fill, generic fabric, solid flat color, loss of weave, suede, velvet, leather, flat wood, tilted horizon, Dutch angle, oversized weave, color shift, altered geometry, shadows, reflections, text, watermarks."
            elif f_slot:
                task_txt = (
                    f"Meticulously analyze fabric swatch Image {f_slot['slot_index']} and target furniture Image 1 ({furn_item}). "
                    f"Accurately replace ONLY the fabric upholstery of Image 1 using Image {f_slot['slot_index']}."
                )
                lock_mat = (
                    f"Preserve exact 3D shape, contours, seams, piping, cushion folds, natural light falloff, proportions, camera ({cam_lock}) "
                    "& ALL original wooden/metal legs/bases of Image 1 (100% untouched). "
                    "Authentic DSLR photo only (never CGI/3D render); zero text or color palettes."
                )
                avoid_mat = "CGI, 3d render, plastic sheen, flat digital fill, generic fabric, solid flat color, loss of weave, suede, velvet, leather, altered wood/metal legs, tilted horizon, Dutch angle, oversized weave, color shift, altered geometry, shadows, reflections, text, watermarks."
            elif w_slot:
                task_txt = (
                    f"Meticulously analyze wood swatch Image {w_slot['slot_index']} and target furniture Image 1 ({furn_item}). "
                    f"Accurately replace ONLY the wooden components (legs, frame, base) of Image 1 using Image {w_slot['slot_index']}."
                )
                lock_mat = (
                    f"Strictly preserve exact 3D shape, contours, proportions, camera angle ({cam_lock}), "
                    "and 100% of the original fabric upholstery and cushions of Image 1 (completely untouched). "
                    "Remove studio lighting glare/reflections; DO NOT include any text, numbers, color names, or color palettes."
                )
                avoid_mat = "altered fabric, changed upholstery, flat solid wood color, orange/yellow shift, tilted horizon, Dutch angle, color shift, altered geometry, shadows, reflections, text, watermarks."
            else:
                task_txt = f"Edit Image 1 ({furn_item}) preserving exact materials, colors, and geometry."
                lock_mat = f"Keep exact 3D shape, seams, folds, proportions, and camera angle ({cam_lock}) of Image 1."
                avoid_mat = "tilted horizon, Dutch angle, crooked legs, tiny distant furniture, color shift, altered geometry, shadows, reflections, text, watermarks."
            body = self._compose_nb3_prompt(
                pack=pack,
                task_line=task_txt,
                lock_line=lock_mat,
                camera_line=CAMERA_LEVEL_LINE,
                fabric_line=fab_line,
                wood_line=wood_line,
                bg_line=self._short_white_bg_line(white_bg_enabled),
                medidas_texto=medidas_texto,
                notas_usuario=notas_clean,
                avoid_line=avoid_mat,
                out_fname=f"{clean_base_name}.png",
            )
            items.append(
                self._build_nb3_item_dict(
                    item_id="material",
                    label="🎨 Cambio de Material · NB3",
                    short_name="Material",
                    icon="🎨",
                    prompt_body=body,
                    pack=pack,
                    checklist=CHECKLISTS["material"],
                    out_fname=f"{clean_base_name}.png",
                )
            )

        elif mode == "extraer":
            cam_ext = str(ma.get("camera_angle") or "").strip()
            optics_ext = (
                "8K ultra-HD medium-format studio optics (80mm f/11 focus stacking, neutral 5400K diffused lighting, "
                "razor-sharp micro-weave, stitching, and organic wood grain; ZERO plastic smoothing, ZERO artificial sharpening halos)."
            )
            bg_ext = (
                f"{self._short_white_bg_line(True)} "
                "Remove all harsh studio lighting reflections/glare from wood and fabric. "
                "Pure #FFFFFF MUST pass cleanly through all open spaces between legs, armrests, slats, woven frames, "
                "and tempered glass tops (zero trapped grey/room residue, zero white cutout halos along edges). "
                "CRITICAL: DO NOT include any text, numbers, color names, or color palettes."
            )
            if rotate_to_34_right:
                task_ext = (
                    f"Extract ONLY the {furn_item} ('{clean_base_name}') from Image 1 onto a pure solid white #FFFFFF catalog background, "
                    f"restoring crisp commercial sharpness with {optics_ext} Re-orient cleanly to {ORIENTATION_34_RIGHT_LINE}"
                )
                lock_ext = (
                    "0% geometry change, 0% color shift, 0% brightness/hue drift, 0% plastic smoothing. "
                    "Keep exact silhouette, legs, cushions, seams, folds, and original fabric/wood color and texture of Image 1 with zero redesign; "
                    "rotate ONLY camera orientation to 3/4 facing RIGHT."
                )
                avoid_ext = (
                    "facing left, left-facing, flat frontal 0-degree angle, tilted horizon, Dutch angle, crooked legs, "
                    "tiny distant furniture, shadows, drop shadows, contact shadows, reflections, blur, plastic smoothing, "
                    "white cutout halos, fringe edges, trapped grey background between legs/glass, color shift, brightness/hue drift, "
                    "altered color, altered texture, altered geometry, room background, text, watermarks."
                )
                ext_label = "⬜ Fondo Blanco · ↘️ 3/4 Derecha · NB3"
            else:
                cam_keep_note = f" ({cam_ext})" if cam_ext else ""
                task_ext = (
                    f"Extract ONLY the {furn_item} ('{clean_base_name}') from Image 1 onto a pure solid white #FFFFFF catalog background, "
                    f"straightening any tilted horizon and restoring crisp commercial sharpness with {optics_ext} "
                    "Preserve exact color, texture, geometry, and original camera angle."
                )
                lock_ext = (
                    "0% geometry change, 0% color shift, 0% brightness/hue drift, 0% plastic smoothing. "
                    f"Keep exact silhouette, legs, cushions, seams, folds, original fabric/wood color and texture, "
                    f"and exact original camera angle{cam_keep_note} of Image 1 (straighten horizon roll only)."
                )
                avoid_ext = (
                    "tilted horizon, Dutch angle, crooked legs, tiny distant furniture, shadows, drop shadows, contact shadows, "
                    "reflections, blur, plastic smoothing, white cutout halos, fringe edges, trapped grey background between legs/glass, "
                    "color shift, brightness/hue drift, altered color, altered texture, altered geometry, room background, text, watermarks."
                )
                ext_label = "⬜ Fondo Blanco · NB3"
            body = self._compose_nb3_prompt(
                pack=pack,
                task_line=task_ext,
                lock_line=lock_ext,
                camera_line=CAMERA_LEVEL_LINE,
                bg_line=bg_ext,
                medidas_texto=medidas_texto,
                notas_usuario=notas_clean,
                avoid_line=avoid_ext,
                out_fname=f"{clean_base_name}.png",
            )
            items.append(
                self._build_nb3_item_dict(
                    item_id="extraer",
                    label=ext_label,
                    short_name="Fondo Blanco",
                    icon="⬜",
                    prompt_body=body,
                    pack=pack,
                    checklist=CHECKLISTS["extraer"],
                    out_fname=f"{clean_base_name}.png",
                    image_size_override="4K",
                )
            )

        elif mode == "hd":
            f_slot = self._find_slot(pack, "fabric_swatch")
            w_slot = self._find_slot(pack, "wood_swatch")
            fab_line = self._short_fabric_block(f_slot, fa, fabric_label) if f_slot else ""
            wood_line = self._short_wood_block(w_slot, wa, wood_label) if w_slot else ""
            if is_swatch_hd:
                task_txt = "Faithful 8K super-resolution restoration ONLY (NOT a re-creation or redesign) of the flat material swatch in Image 1. Sharpen real fibers/grain without inventing patterns."
                lock_hd = "0% geometry change, 0% color shift, 0% brightness/hue drift, 0% new patterns. Keep exact full-bleed swatch framing of Image 1."
                bg_hd = ""
                cam_line_hd = ""
                avoid_hd = "furniture, chair, sofa, redesign, new texture, color shift, plastic smoothing, blur, fake details, text, watermarks."
            else:
                use_white_hd = True if white_bg_enabled else False
                dims_cfg = medidas_texto.strip() or (profile.get("dimensions_rule") or "1:1 exact physical proportions from Image 1")
                cam_hd = str(ma.get("camera_angle") or "").strip() or "exact camera angle and orientation of Image 1"
                cfg_parts = [
                    f"Item: {furn_item} ({clean_base_name})",
                    f"Dimensions (1:1 scale, do NOT render text on image): {dims_cfg}",
                    f"Camera & framing: {cam_hd}, centered filling ~90% (~5% white margin) of 1:1 2054x2054 px square canvas",
                    "Optics & studio setup: 8K ultra-HD medium-format 80mm f/11 focus stacking, neutral 5400K diffused lighting, crisp micro-weave & wood grain",
                ]
                if notas_clean:
                    cfg_parts.append(f"Configuration directives: {notas_clean}")
                task_txt = (
                    f"Faithful 8K ultra-HD restoration & super-resolution upscale ONLY (NOT a re-creation or redesign) of the {furn_item} ('{clean_base_name}') in Image 1 "
                    + ("on pure solid white background #FFFFFF (RGB 255,255,255, 0% shadows)." if use_white_hd else "preserving exact original framing.")
                )
                lock_hd = (
                    "0% geometry change, 0% color shift, 0% brightness/hue drift, 0% new patterns. "
                    "CONFIGURATION & SPECS (follow strictly, NEVER print labels/text inside the image): "
                    + " | ".join(cfg_parts) + "."
                )
                bg_hd = self._short_white_bg_line(use_white_hd)
                cam_line_hd = CAMERA_LEVEL_LINE
                avoid_hd = (
                    "tilted horizon, Dutch angle, crooked legs, tiny distant furniture, shadows, contact shadows, drop shadows, reflections, grey background, room background, "
                    if use_white_hd
                    else "changed background, "
                ) + "redesign, new texture, color shift, plastic smoothing, blur, fake details, rendered text/dimensions, watermarks."
            body = self._compose_nb3_prompt(
                pack=pack,
                task_line=task_txt,
                lock_line=lock_hd,
                camera_line=cam_line_hd,
                fabric_line=fab_line,
                wood_line=wood_line,
                bg_line=bg_hd,
                medidas_texto=medidas_texto,
                notas_usuario=notas_clean,
                avoid_line=avoid_hd,
                out_fname=f"{clean_base_name}.png",
                emit_no_swatch_lock=not is_swatch_hd,
            )
            items.append(
                self._build_nb3_item_dict(
                    item_id="hd",
                    label="✨ HD 8K · Fondo Blanco · NB3",
                    short_name="HD 8K",
                    icon="✨",
                    prompt_body=body,
                    pack=pack,
                    checklist=[
                        "¿Fondo blanco puro #FFFFFF (RGB 255,255,255), horizonte nivelado, ~90% de relleno y 0% sombras?",
                        "¿Nitidez 8K respetando medidas 1:1 e indicaciones de configuración SIN texto dibujado en la foto?",
                        "¿0% cambio de color, textura ni geometría del mueble?",
                    ],
                    out_fname=f"{clean_base_name}.png",
                )
            )

        elif mode == "entorno":
            items.append(
                self._build_single_nb3_view(
                    view_id="vista_entorno_cliente",
                    furn_item=furn_item,
                    pack=pack,
                    fa=fa,
                    wa=wa,
                    fabric_label=fabric_label,
                    wood_label=wood_label,
                    medidas_texto=medidas_texto,
                    notas_usuario=notas_clean,
                    lugar_casa=lugar_casa,
                    out_fname=f"{clean_base_name}.png",
                    white_bg_enabled=False,
                )
            )

        elif mode == "plano":
            items.append(
                self._build_single_nb3_view(
                    view_id="vista_plano_tecnico",
                    furn_item=furn_item,
                    pack=pack,
                    fa=fa,
                    wa=wa,
                    fabric_label=fabric_label,
                    wood_label=wood_label,
                    medidas_texto=medidas_texto,
                    notas_usuario=notas_clean,
                    lugar_casa=lugar_casa,
                    out_fname=f"{clean_base_name}.png",
                    white_bg_enabled=True,
                )
            )

        elif mode in ("vistas_tela", "clonar_color"):
            views = list(batch_views or [])
            for idx_b, (vname, vbytes) in enumerate(views, start=1):
                v_file = self._canonical_photo_filename(vname, f"vista_{idx_b}.png")
                v_stem = os.path.splitext(v_file)[0].strip() or clean_base_name
                out_fn = f"{v_stem}.png"
                v_pack = self.build_v8_reference_pack(
                    mode=mode,
                    furniture_name=furniture_name,
                    furniture_filenames=furniture_filenames,
                    furniture_bytes_list=furniture_bytes_list,
                    fabric_label=fabric_label,
                    fabric_filename=fabric_filename or batch_ref_filename,
                    fabric_bytes=fabric_bytes or batch_ref_bytes,
                    batch_ref_filename=batch_ref_filename,
                    batch_ref_bytes=batch_ref_bytes,
                    target_view=(v_file, vbytes),
                )
                if mode == "vistas_tela":
                    f_slot = self._find_slot(v_pack, "fabric_swatch") or v_pack[0]
                    fab_line = self._short_fabric_block(f_slot, fa, fabric_label)
                    body = self._compose_nb3_prompt(
                        pack=v_pack,
                        task_line=f'Edit Image 2 ("{v_file}"): replace 100% of its upholstery using the fabric in Image 1 ("{f_slot["filename"]}").',
                        lock_line='Keep the exact camera angle, silhouette, seams, piping, natural cushion folds, studio light falloff, and wood/metal legs of Image 2 (authentic DSLR photo, NEVER 3D render/CGI).',
                        camera_line=CAMERA_LEVEL_LINE,
                        fabric_line=fab_line,
                        bg_line=self._short_white_bg_line(True),
                        medidas_texto=medidas_texto,
                        notas_usuario=notas_clean,
                        avoid_line="3d render look, CGI look, plastic sheen, flat digital fill, tilted horizon, Dutch angle, oversized weave, flat solid color, color shift, altered geometry, wrong angle, shadows, reflections, text, watermarks.",
                        out_fname=out_fn,
                    )
                else:
                    ref_slot = v_pack[0]
                    body = self._compose_nb3_prompt(
                        pack=v_pack,
                        task_line=f'Edit Image 2 ("{v_file}"): match the exact color palette, material finish, and sheen of Image 1 ("{ref_slot["filename"]}").',
                        lock_line='Keep the exact camera angle, geometry, proportions, and details of Image 2 with 0% hue drift from Image 1.',
                        camera_line=CAMERA_LEVEL_LINE,
                        bg_line=self._short_white_bg_line(True),
                        medidas_texto=medidas_texto,
                        notas_usuario=notas_clean,
                        avoid_line="tilted horizon, Dutch angle, color shift, altered geometry, wrong camera angle, shadows, reflections, text, watermarks.",
                        out_fname=out_fn,
                        emit_no_swatch_lock=False,
                    )
                items.append(
                    self._build_nb3_item_dict(
                        item_id=f"{mode}_{idx_b}",
                        label=f"Vista {idx_b}: {v_file}",
                        short_name=f"Vista {idx_b}",
                        icon="🧵" if mode == "vistas_tela" else "🧬",
                        prompt_body=body,
                        pack=v_pack,
                        checklist=CHECKLISTS[mode],
                        out_fname=out_fn,
                        preview_bytes=vbytes,
                    )
                )

        master_ais = items[0]["google_ai_studio"] if len(items) == 1 else "\n\n".join(
            f"=== {it['label'].upper()} ===\n{it['google_ai_studio']}" for it in items
        )
        master_dal = items[0]["chatgpt_dalle3"] if len(items) == 1 else "\n\n".join(
            f"=== {it['label'].upper()} ===\n{it['chatgpt_dalle3']}" for it in items
        )
        midjourney = items[0]["midjourney_v6"] if items else ""

        dims_summary = {
            "category": profile["category"],
            "sub_category": profile["sub_category"],
            "width_cm": profile.get("width_cm"),
            "depth_cm": profile.get("depth_cm"),
            "height_cm": profile.get("height_cm"),
            "diam_cm": profile.get("diam_cm"),
        }
        warnings = self.sanity_warnings(
            profile["category"],
            profile.get("width_cm") or 0,
            profile.get("depth_cm") or 0,
            profile.get("height_cm") or 0,
            profile.get("diam_cm") or 0,
        )

        result = {
            "mode": mode,
            "model": NANO_BANANA_3_MODEL,
            "items": items,
            "master_ais": master_ais,
            "master_dal": master_dal,
            "midjourney": midjourney,
            "dims": dims_summary,
            "warnings": warnings,
        }
        if app_photo_mode:
            from services.app_photo_preset import apply_app_photo_preset_to_result

            apply_app_photo_preset_to_result(result, lang="en")
        return result

    def build_34_derecha_2054_prompts(
        self,
        furniture_name: str,
        furniture_analysis: Optional[Dict[str, Any]] = None,
        wood_analysis: Optional[Dict[str, Any]] = None,
        fabric_analysis: Optional[Dict[str, Any]] = None,
        notas_usuario: str = "",
        tipo_mueble: str = "",
        medidas_texto: str = "",
        wood_label: str = "",
        fabric_label: str = "",
        has_reference_imgs: bool = False,
        classic_numbering: bool = False,
        furniture_filenames: Optional[List[str]] = None,
        wood_filename: str = "",
        fabric_filename: str = "",
        furniture_bytes_list: Optional[List[bytes]] = None,
        fabric_bytes: Optional[bytes] = None,
        precomputed_pack: Optional[List[Dict[str, Any]]] = None,
        active_mode: str = "",
        material_mode: str = "",
        lugar_casa: str = "",
        main_prompt_context: str = "",
        app_photo_mode: bool = False,
    ) -> Dict[str, Any]:
        """Toma maestra 3/4 Derecha · 2054x2054 px (~90% relleno, 0% sombras, horizonte nivelado, NB3)."""
        _ = has_reference_imgs, classic_numbering
        ma = furniture_analysis or {}
        wa = wood_analysis or {}
        fa = dict(fabric_analysis or {})
        notas_clean = (notas_usuario or "").strip()
        clean_base_name = os.path.splitext(str(furniture_name or "Mueble").strip())[0].strip() or "Mueble"
        primary_fn_hint = furniture_filenames[0] if furniture_filenames else ""
        ai_item_eff = clean_v8_ai_furniture_item(str(ma.get("furniture_item") or "").strip())
        type_hint = resolve_v8_furniture_type_hint(
            tipo_mueble=tipo_mueble,
            ai_furniture_item=ai_item_eff,
            furniture_name=furniture_name,
            primary_filename=primary_fn_hint,
        )
        furn_item = (tipo_mueble or "").strip() or ai_item_eff or type_hint or furniture_name or "furniture piece"
        profile_search = f"{furn_item} {type_hint} {furniture_name} {primary_fn_hint} {medidas_texto} {notas_clean}"
        profile = self.detect_furniture_profile(type_hint or furn_item, profile_search, ma.get("geometric_structure") or "")

        pack = precomputed_pack or self.build_v8_reference_pack(
            mode="vista_34_der_2054",
            material_mode=material_mode or "dual",
            furniture_name=furniture_name,
            furniture_filenames=furniture_filenames,
            furniture_bytes_list=furniture_bytes_list,
            fabric_label=fabric_label,
            fabric_filename=fabric_filename,
            fabric_bytes=fabric_bytes,
            wood_label=wood_label,
            wood_filename=wood_filename,
        )

        f_slot = self._find_slot(pack, "fabric_swatch")
        w_slot = self._find_slot(pack, "wood_swatch")
        fab_line = self._short_fabric_block(f_slot, fa, fabric_label) if f_slot else ""
        wood_line = self._short_wood_block(w_slot, wa, wood_label) if w_slot else ""

        mode_key = (active_mode or "").strip().lower()
        mode_hint = self._format_active_mode_34_clause(
            active_mode=mode_key,
            material_mode=material_mode,
            lugar_casa=lugar_casa,
            medidas_texto=medidas_texto,
            main_prompt_context=main_prompt_context,
        )

        is_entorno = mode_key == "entorno"
        is_plano = mode_key == "plano"

        if is_plano:
            dim_req = f" Label ONLY these exact dimensions in cm: {medidas_texto.strip()}." if medidas_texto.strip() else ""
            task_34 = f"Create a 2D isometric CAD technical line drawing of '{furn_item}' ('{clean_base_name}') from Image 1 at {ORIENTATION_34_RIGHT_LINE}{dim_req}"
            bg_34 = "STYLE: Crisp pure black (#000000) CAD lines on pure solid white #FFFFFF background (2054x2054 px). Zero color, zero shading."
            avoid_34 = "facing left, left-facing, tilted horizon, 3D shading, colors, textures, gradients, watermarks."
        elif is_entorno:
            room = (lugar_casa or "").strip() or "modern luxury living space"
            task_34 = f"Place the exact {furn_item} ('{clean_base_name}') from Image 1 in a wide architectural photo of a {room}, oriented at {ORIENTATION_34_RIGHT_LINE}"
            bg_34 = "LIGHTING & LENS: Natural editorial interior lighting, furniture razor-sharp in focus, contrasting room palette, 2054x2054 px."
            avoid_34 = "facing left, left-facing, flat front 0-degree angle, tilted horizon, Dutch angle, crooked legs, altered furniture shape, color shift, clutter, text, watermarks."
        else:
            hd_tag = "ultra-sharp 8K restored " if mode_key == "hd" else ""
            task_34 = f"Render ONE standalone {hd_tag}commercial catalog photo of the exact {furn_item} ('{clean_base_name}') from Image 1 at {ORIENTATION_34_RIGHT_LINE}"
            bg_34 = self._short_white_bg_line(True)
            avoid_34 = "facing left, left-facing, frontal 0-degree flat angle, tilted horizon, Dutch angle, crooked legs, tiny distant furniture, clipped edges, shadows, contact shadows, drop shadows, reflections, altered geometry, oversized fabric weave, flat solid paint, color shift, text, watermarks."

        lock_34 = (
            "Preserve every structural detail, silhouette, seams, cushion count, folds, and legs from Image 1 with zero redesign."
            + (f"\nMAIN PROMPT CONTEXT (ALWAYS CONTEMPLATE — OVERRIDE CAMERA ONLY TO 3/4 FACING RIGHT): {mode_hint}" if mode_hint else "")
        )

        body = self._compose_nb3_prompt(
            pack=pack,
            task_line=task_34,
            lock_line=lock_34,
            camera_line=CAMERA_LEVEL_LINE,
            fabric_line="" if is_plano else fab_line,
            wood_line="" if is_plano else wood_line,
            bg_line=bg_34,
            medidas_texto=medidas_texto,
            notas_usuario=notas_clean,
            avoid_line=avoid_34,
            out_fname=f"{clean_base_name}.png",
            emit_no_swatch_lock=not is_plano,
        )
        item = self._build_nb3_item_dict(
            item_id="vista_3_4_derecha_2054",
            label="↘️ 3/4 Derecha · 2054×2054 · NB3",
            short_name="3/4 Derecha",
            icon="↘️",
            prompt_body=body,
            pack=pack,
            checklist=[
                "¿Está en posición 3/4 mirando hacia la derecha (nunca a la izquierda) y perfectamente nivelado (0° inclinación)?",
                "¿Contempló el modo y prompt principal activo (materiales, medidas, notas y configuración)?",
                "¿Fondo blanco puro #FFFFFF, llenando ~90% del cuadro y 0% sombras (o entorno/plano si ese es el modo principal) en 2054 × 2054 px?",
            ],
            out_fname=f"{clean_base_name}.png",
        )

        dims_summary = {
            "category": profile["category"],
            "sub_category": profile["sub_category"],
            "width_cm": profile.get("width_cm"),
            "depth_cm": profile.get("depth_cm"),
            "height_cm": profile.get("height_cm"),
            "diam_cm": profile.get("diam_cm"),
        }
        warnings = self.sanity_warnings(
            profile["category"],
            profile.get("width_cm") or 0,
            profile.get("depth_cm") or 0,
            profile.get("height_cm") or 0,
            profile.get("diam_cm") or 0,
        )
        result = {
            "mode": "vista_34_der_2054",
            "model": NANO_BANANA_3_MODEL,
            "items": [item],
            "master_ais": item["google_ai_studio"],
            "master_dal": item["chatgpt_dalle3"],
            "midjourney": item["midjourney_v6"],
            "dims": dims_summary,
            "warnings": warnings,
        }
        if app_photo_mode:
            from services.app_photo_preset import apply_app_photo_preset_to_result

            apply_app_photo_preset_to_result(result, lang="en")
        return result

    def build_turntable_prompt_pack(
        self,
        furniture_name: str,
        *,
        furniture_filenames: Optional[List[str]] = None,
        furniture_bytes_list: Optional[List[bytes]] = None,
        fabric_label: str = "",
        fabric_filename: str = "",
        fabric_bytes: Optional[bytes] = None,
        fabric_analysis: Optional[Dict[str, Any]] = None,
        wood_label: str = "",
        wood_filename: str = "",
        wood_bytes: Optional[bytes] = None,
        wood_analysis: Optional[Dict[str, Any]] = None,
        tipo_mueble: str = "",
        medidas_texto: str = "",
        notas_usuario: str = "",
        frames: int = 12,
        app_photo_mode: bool = False,
    ) -> Dict[str, Any]:
        """Genera un paquete listo para copiar de Giro 360° (12 ángulos) cuando no hay API key o falla el render en vivo."""
        from services.turntable_v9 import build_turntable_prompt, frame_angles

        clean_base_name = os.path.splitext(str(furniture_name or "Mueble").strip())[0].strip() or "Mueble"
        furn_item = (tipo_mueble or "").strip() or clean_base_name
        pack = self.build_v8_reference_pack(
            mode="catalogo",
            material_mode="dual",
            furniture_name=clean_base_name,
            furniture_filenames=furniture_filenames,
            furniture_bytes_list=furniture_bytes_list,
            fabric_label=fabric_label,
            fabric_filename=fabric_filename,
            fabric_bytes=fabric_bytes,
            wood_label=wood_label,
            wood_filename=wood_filename,
            wood_bytes=wood_bytes,
        )
        f_slot = self._find_slot(pack, "fabric_swatch")
        w_slot = self._find_slot(pack, "wood_swatch")
        fab_line = self._short_fabric_block(f_slot, fabric_analysis or {}, fabric_label) if f_slot else ""
        wood_line = self._short_wood_block(w_slot, wood_analysis or {}, wood_label) if w_slot else ""

        angles = frame_angles(frames)
        angles_csv = ", ".join(f"{a}°" for a in angles)
        frame_zero = build_turntable_prompt(0, 0, len(angles), clean_base_name, furn_item, notas_usuario)
        body = self._compose_nb3_prompt(
            pack=pack,
            task_line=(
                f"Generate a complete 360° turntable sequence ({len(angles)} separate standalone 1:1 frames at {angles_csv}, "
                f"clockwise every {round(360 / len(angles))}°) of the exact {furn_item} ('{clean_base_name}') from Image 1."
            ),
            lock_line=(
                "FIXED CAMERA & IDENTITY LOCK: Same distance, eye-level height, focal length, scale (~90% centered), "
                "geometry, and materials in every angle — ONLY the furniture rotates on an invisible turntable. "
                "NEVER merge into a collage/grid; output Frame 1 (0°) first and each next angle when prompted."
            ),
            camera_line=CAMERA_LEVEL_LINE,
            fabric_line=fab_line,
            wood_line=wood_line,
            bg_line=f"BACKGROUND & FRAMING: {WHITE_BG_FRAME_QUALITY_BLOCK}\nFRAME 1 (0°) BASE SPEC:\n{frame_zero}",
            medidas_texto=medidas_texto,
            notas_usuario=notas_usuario,
            avoid_line="collage, grid, contact shadows, drop shadows, reflections, camera zoom drift, geometry drift, color shift, text, watermarks.",
            out_fname=f"{clean_base_name}_giro_360.png",
        )
        item = self._build_nb3_item_dict(
            item_id="giro_360_prompts",
            label=f"🔄 Giro 360° ({len(angles)} cuadros) · NB3",
            short_name="Giro 360°",
            icon="🔄",
            prompt_body=body,
            pack=pack,
            checklist=[
                "¿Mantiene cámara, distancia, tamaño y geometría idénticos en los 12 ángulos (0°–330°)?",
                "¿Fondo blanco puro #FFFFFF y 0% sombras en cada cuadro por separado?",
            ],
            out_fname=f"{clean_base_name}_giro_360.png",
        )
        result: Dict[str, Any] = {
            "mode": "giro_360",
            "model": NANO_BANANA_3_MODEL,
            "items": [item],
            "master_ais": item["google_ai_studio"],
            "master_dal": item["chatgpt_dalle3"],
            "midjourney": item["midjourney_v6"],
            "dims": {},
            "warnings": [],
        }
        if app_photo_mode:
            from services.app_photo_preset import apply_app_photo_preset_to_result

            apply_app_photo_preset_to_result(result, lang="en")
        return result

    def build_34_izquierda_2054_prompts(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        """Alias retrocompatible redirigido a toma maestra 3/4 Derecha."""
        return self.build_34_derecha_2054_prompts(*args, **kwargs)


ai_prompt_service_v9 = AIPromptServiceV9()
