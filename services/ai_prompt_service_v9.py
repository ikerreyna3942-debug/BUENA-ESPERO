"""
Motor de Prompts e Imagen Multimodal V9 · Estudio IA V9 · Gemini Nano Banana 3.

Diseñado específicamente para Gemini Nano Banana 3 (`gemini-nano-banana-3`):
  * Arquitectura limpia de 3 roles para telas (PIL + NumPy, 0% drift de color):
      - Image 1: Mueble original (geometría, postura, costuras y zonas no tapizadas).
      - Image 2: Swatch macro limpio sin marcos/bordes (color HEX y fibra exactos, PNG lossless).
      - Image 3: Hoja mosaico micro-escalada seamless NxN (escala física real a distancia del mueble,
                 sin boost que aclare el color y sin pegar el mueble encima).
  * Análisis conjunto iterativo con Gemini Vision (`PairUpholsteryPlanV9`) sobre AMBAS fotos
    (mueble + tela) para estimar escala/distancia/FOV, zonas tapizadas/protegidas y directiva dinámica.
  * Conexión oficial Nano Banana 3 (`v1beta`, `timeout=300_000` ms, `thinking_level` en
    `minimal|medium|high`, sin `max_output_tokens`, `interactions.create` + fallback `generate_content`)
    con auditoría visual post-render opcional (máx. 1 refinamiento).
  * Cero llaves en código (se lee de argumento, entorno, .env o st.secrets).
"""

from __future__ import annotations

import base64
import io
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image
from pydantic import BaseModel, Field

from services.ai_prompt_service_v7 import ALL_SINGLE_VIEWS, CHECKLISTS, MODES
from services.ai_prompt_service_v8 import (
    AIPromptServiceV8,
    clean_v8_ai_furniture_item,
    resolve_v8_furniture_type_hint,
)

NANO_BANANA_3_MODEL = "gemini-nano-banana-3"

DEFAULT_V9_IMAGE_MODELS: List[str] = [
    NANO_BANANA_3_MODEL,
    "gemini-nano-banana-2.1",
    "gemini-3-pro-image",
    "gemini-3.1-flash-lite-image",
]

NB3_RESOLUTIONS = ("1K", "2K", "4K", "8K")
NB3_THINKING_LEVELS = ("minimal", "medium", "high")
_NB3_MARKER = "[GEMINI NANO BANANA 3"


class PairUpholsteryPlanV9(BaseModel):
    furniture_item: str = Field(default="", description="Specific furniture piece type and style")
    camera_angle: str = Field(default="", description="Exact camera angle and elevation of the furniture photo")
    estimated_width_cm: float = Field(default=0.0, description="Estimated real-world physical width of the furniture in cm")
    estimated_distance_m: float = Field(default=2.8, description="Estimated camera distance to furniture in meters")
    swatch_fov_cm: float = Field(default=14.0, description="Estimated physical width in cm captured across the macro fabric swatch")
    swatch_is_soft_focus: bool = Field(default=False, description="True if the macro fabric swatch is slightly soft-focus or blurry")
    fabric_commercial_name: str = Field(default="", description="Concise upholstery textile classification")
    fabric_color_nuance: str = Field(default="", description="Exact color nuance & undertone observed in the fabric swatch")
    fabric_weave_structure: str = Field(default="", description="Exact physical weave structure (e.g. bouclé, jacquard, plain linen)")
    upholstered_zones: List[str] = Field(default_factory=list, description="Exact upholstered zones of THIS furniture piece to cover 100%")
    protected_zones: List[str] = Field(default_factory=list, description="Exact non-upholstered wood/metal/glass parts to keep 100% untouched")
    tailoring_cues: str = Field(default="", description="Exact seams, piping, pleats, buttoning, or cushion folds to preserve")
    dynamic_nb3_upholstery_directive: str = Field(
        default="",
        description="Single concise actionable directive (<=220 chars) tailored specifically to this furniture+fabric pair",
    )


class ReupholsteryAuditV9(BaseModel):
    scale_accurate: bool = Field(default=True, description="True if fabric weave/motif scale matches furniture distance and scale sheet")
    color_accurate: bool = Field(default=True, description="True if upholstery color matches macro swatch with no bleaching or hue shift")
    full_casco_covered: bool = Field(default=True, description="True if 100% of upholstered shell and cushions were reupholstered uniformly")
    protected_parts_intact: bool = Field(default=True, description="True if wood/metal legs, frame, and #FFFFFF background stayed clean")
    photorealism_ok: bool = Field(default=True, description="True if result looks like real DSLR studio photography, not CGI/flat paint")
    correction_instruction: str = Field(
        default="",
        description="If any check is False, concrete one-sentence correction instruction for Nano Banana 3",
    )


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
    eff_think = thinking_level if thinking_level in NB3_THINKING_LEVELS else "medium"
    return (
        f"{_NB3_MARKER} · MODEL {NANO_BANANA_3_MODEL}]\n"
        f"SETTINGS: {image_size}, 1:1 (2054x2054 px), thinking={eff_think}, "
        'background="opaque" (#FFFFFF, 0% shadows), fill ~90% centered (~5% white margin), level 0° horizon.\n\n'
    )


class AIPromptServiceV9(AIPromptServiceV8):
    """Servicio V9: Hoja mosaico micro-escalada seamless + Visión conjunta mueble+tela + Nano Banana 3."""

    model_name = NANO_BANANA_3_MODEL
    _use_v8_fabric_conditioning_canvas = False
    _use_v9_fabric_scale_sheet = True

    def __init__(self) -> None:
        super().__init__()
        self.image_size = _env_choice("NB3_IMAGE_SIZE", NB3_RESOLUTIONS, "2K")
        self.thinking_level = _env_choice("NB3_THINKING_LEVEL", NB3_THINKING_LEVELS, "high")

    def _valid_thinking_level(self) -> str:
        val = str(getattr(self, "thinking_level", "high") or "high").strip().lower()
        return val if val in NB3_THINKING_LEVELS else "medium"

    def get_nb3_client(self, api_key: Optional[str] = None) -> Any:
        """Cliente google-genai en v1beta con timeout 300s (requerido para campos NB3 2K/4K/8K, PNG y background)."""
        from services.gemini_runtime import IMAGE_GEN_TIMEOUT_MS, build_genai_client

        key = self.get_api_key(api_key)
        if not key:
            return None
        try:
            return build_genai_client(key, timeout_ms=IMAGE_GEN_TIMEOUT_MS, api_version="v1beta")
        except Exception:
            return self.get_client(key)

    # ---- Generación de imagen (especificaciones oficiales NB3) --------------
    def _image_model_chain(self, preferred_image_model: str) -> List[str]:
        first = preferred_image_model or NANO_BANANA_3_MODEL
        if first == "gemini-2.5-flash-image":  # default heredado de V8 -> usar NB3
            first = NANO_BANANA_3_MODEL
        return [first] + [m for m in DEFAULT_V9_IMAGE_MODELS if m != first]

    def _image_generation_config(
        self,
        types: Any,
        model: str,
        pure_white_border: bool = True,
    ) -> Any:
        """Construye GenerateContentConfig para NB3 SIN max_output_tokens y con thinking_level válido."""
        kwargs: Dict[str, Any] = {"response_modalities": ["IMAGE", "TEXT"]}
        if model == NANO_BANANA_3_MODEL:
            bg_val = "opaque" if pure_white_border else "auto"
            img_cfg = None
            for extra in (
                {"background": bg_val, "output_mime_type": "image/png"},
                {"background": bg_val},
                {},
            ):
                try:
                    img_cfg = types.ImageConfig(aspect_ratio="1:1", image_size=self.image_size, **extra)
                    break
                except Exception:  # SDK antiguo sin campos v1beta
                    continue
            if img_cfg is not None:
                kwargs["image_config"] = img_cfg
            try:
                kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=self._valid_thinking_level())
            except Exception:
                pass
        try:
            return types.GenerateContentConfig(**kwargs)
        except Exception:
            return types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"])

    # ---- Hoja mosaico micro-escalada V9 (0% drift de color) -----------------
    def build_calibrated_swatch_preview_bytes(
        self,
        fabric_bytes: Optional[bytes],
        boost: Optional[float] = None,
        custom_notes: str = "",
        **kwargs: Any,
    ) -> bytes:
        """Devuelve el swatch limpio sin marcos (PNG lossless, 0% cambio de color) o bytes originales si no decodifica."""
        _ = boost, custom_notes, kwargs
        if not fabric_bytes:
            return b""
        try:
            from services.fabric_scale_sheet_v9 import extract_clean_fabric_roi_v9

            res = extract_clean_fabric_roi_v9(bytes(fabric_bytes))
            if res is not None:
                roi_img, _ = res
                buf = io.BytesIO()
                roi_img.save(buf, format="PNG", compress_level=4)
                return buf.getvalue()
        except Exception:
            pass
        return bytes(fabric_bytes)

    def _build_v9_scale_sheet(
        self,
        fabric_bytes: Optional[bytes],
        *,
        sample_name: str = "",
        tipo_mueble: str = "",
        medidas_texto: str = "",
        custom_notes: str = "",
        texture_scale_factor: Optional[float] = None,
        fabric_analysis: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """Genera FabricScaleSheetArtifacts (swatch limpio + hoja mosaico seamless NxN) sin alterar color."""
        if not getattr(self, "_use_v9_fabric_scale_sheet", True) or not fabric_bytes or len(fabric_bytes) < 64:
            return None
        try:
            from services.fabric_composer_v8 import parse_v8_user_fabric_directives
            from services.fabric_scale_sheet_v9 import (
                DEFAULT_SWATCH_FOV_CM,
                DEFAULT_VIEWING_DISTANCE_M,
                build_fabric_scale_sheet_v9,
            )

            fa = fabric_analysis or {}
            directives = parse_v8_user_fabric_directives(custom_notes or "")
            eff_tsf = float(texture_scale_factor) if texture_scale_factor is not None else float(directives.texture_scale_factor)
            est_w = fa.get("estimated_width_cm")
            furn_w = float(est_w) if est_w and float(est_w) > 5.0 and not (medidas_texto or "").strip() else None
            fov = float(fa.get("swatch_fov_cm") or DEFAULT_SWATCH_FOV_CM)
            dist = float(fa.get("estimated_distance_m") or DEFAULT_VIEWING_DISTANCE_M)
            pat_kind = str(fa.get("pattern_kind") or "").strip() or "auto"
            soft_focus = bool(fa.get("swatch_is_soft_focus", False))

            return build_fabric_scale_sheet_v9(
                fabric_bytes=bytes(fabric_bytes),
                sample_name=sample_name,
                furniture_width_cm=furn_w,
                furniture_type=tipo_mueble,
                medidas_texto=medidas_texto,
                swatch_fov_cm=fov,
                viewing_distance_m=dist,
                pattern_kind=pat_kind,
                texture_scale_factor=eff_tsf,
                soft_focus=soft_focus,
            )
        except Exception:
            return None

    def analyze_fabric_v1_style(
        self,
        fabric_bytes: Optional[bytes],
        sample_name: str = "",
        api_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Analiza píxeles reales (boost=0.0, HEX/RGB exacto + líneas/figuras/trama orgánica) y enriquece opcionalmente con visión IA."""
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

    def analyze_furniture_fabric_pair_v9(
        self,
        furniture_bytes: Any,
        fabric_bytes: Optional[bytes],
        fabric_name: str = "",
        medidas_texto: str = "",
        tipo_mueble: str = "",
        notas_ia: str = "",
        api_key: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Análisis conjunto iterativo Gemini Vision sobre AMBAS fotos (mueble + muestra macro de tela):
          1. Local (<50 ms): `analyze_swatch_exact` + `extract_clean_fabric_roi_v9` (HEX reales, patrón, ROI limpio).
          2. Gemini Vision conjunto (`PairUpholsteryPlanV9` JSON): estima ancho físico, distancia de cámara,
             FOV real del macro, zonas exactas de retapizado y partes protegidas de ESE mueble, y redacta
             `dynamic_nb3_upholstery_directive` específica. Fallback limpio offline sin crashear.
        """
        from services.fabric_scale_sheet_v9 import extract_clean_fabric_roi_v9
        from services.swatch_fidelity import analyze_swatch_exact

        clean_fab_name = os.path.splitext(str(fabric_name or "").strip())[0].replace("_", " ").strip()
        fallback_fab_name = clean_fab_name or "Muestra de tela"
        t_ana: Dict[str, Any] = analyze_swatch_exact(
            fabric_bytes,
            material_type="fabric",
            sample_name=fallback_fab_name,
        )
        t_ana["used_pair_vision"] = False

        furn_list: List[bytes] = []
        if furniture_bytes:
            furn_list = [bytes(furniture_bytes)] if isinstance(furniture_bytes, (bytes, bytearray)) else [bytes(x) for x in furniture_bytes if x]

        f_ana: Dict[str, Any] = {
            "furniture_item": (tipo_mueble or "").strip() or "furniture piece",
            "camera_angle": "",
            "geometric_structure": "",
            "is_material_swatch": False,
            "has_fabric_sample": bool(fabric_bytes),
        }

        if not furn_list or not fabric_bytes:
            return f_ana, t_ana

        key = self.get_api_key(api_key)
        client = self.get_client(key) if key else None
        if client is None:
            return f_ana, t_ana

        try:
            from google.genai import types

            furn_pil = self._prepare_image(furn_list[0], max_dim=1024)
            roi_pair = extract_clean_fabric_roi_v9(bytes(fabric_bytes))
            if roi_pair is not None:
                swatch_pil = roi_pair[0]
                if max(swatch_pil.size) > 1024:
                    swatch_pil = swatch_pil.copy()
                    swatch_pil.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            else:
                swatch_pil = self._prepare_image(bytes(fabric_bytes), max_dim=1024, lossless=True)

            ctx_lines: List[str] = []
            if (tipo_mueble or "").strip():
                ctx_lines.append(f"Furniture type hint: {tipo_mueble.strip()}")
            if (medidas_texto or "").strip():
                ctx_lines.append(f"Exact physical dimensions: {medidas_texto.strip()}")
            if (notas_ia or "").strip():
                ctx_lines.append(f"User notes: {notas_ia.strip()[:300]}")
            ctx_txt = ("\n" + "\n".join(ctx_lines)) if ctx_lines else ""

            joint_prompt = (
                "You are a senior furniture catalog photographer and upholstery materials specialist. "
                "Analyze BOTH attached images JOINTLY:\n"
                "  - Image 1: Target 3D furniture piece photographed at studio distance (~2–4 m).\n"
                "  - Image 2: Close-up macro fabric swatch (<1 m) to reupholster Image 1.\n"
                f"Measured ground-truth swatch pixels (0% shift): mean={t_ana.get('mean_hex') or 'n/a'}, "
                f"palette={t_ana.get('palette_summary') or 'n/a'}, pattern_kind={t_ana.get('pattern_kind') or 'micro_weave'}.{ctx_txt}\n\n"
                "Return strict JSON matching PairUpholsteryPlanV9:\n"
                "- Estimate realistic furniture physical width in cm (estimated_width_cm), studio camera distance in meters "
                "(estimated_distance_m), and the physical width in cm covered by the macro swatch photo (swatch_fov_cm, typically 6–28 cm).\n"
                "- Set swatch_is_soft_focus=true if Image 2 is slightly blurry/soft-focus.\n"
                "- List EVERY specific upholstered zone on THIS exact furniture piece (upholstered_zones: full casco + cushions) "
                "and EVERY non-upholstered part to protect untouched (protected_zones: wood/metal legs, rails, trim).\n"
                "- Describe exact tailoring_cues (piping, seams, pleats, buttoning) visible on Image 1.\n"
                "- Write ONE ultra-specific, non-generic dynamic_nb3_upholstery_directive (<=220 chars) tailored to THIS furniture+fabric pair."
            )

            res = self._call_gemini(
                client=client,
                contents=[joint_prompt, furn_pil, swatch_pil],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=PairUpholsteryPlanV9,
                    temperature=0.1,
                ),
                api_key=key,
            )
            parsed = getattr(res, "parsed", None)
            if isinstance(parsed, BaseModel):
                data = parsed.model_dump()
            elif isinstance(parsed, dict):
                data = dict(parsed)
            else:
                raw_txt = str(getattr(res, "text", "") or "").strip()
                data = json.loads(raw_txt) if raw_txt else {}

            if isinstance(data, dict) and data:
                f_item = str(data.get("furniture_item") or "").strip()
                if f_item:
                    f_ana["furniture_item"] = f_item
                cam = str(data.get("camera_angle") or "").strip()
                if cam:
                    f_ana["camera_angle"] = cam
                tailor = str(data.get("tailoring_cues") or "").strip()
                if tailor:
                    f_ana["geometric_structure"] = tailor
                    t_ana["tailoring_cues"] = tailor

                try:
                    w_est = float(data.get("estimated_width_cm") or 0.0)
                    if 25.0 <= w_est <= 600.0:
                        f_ana["estimated_width_cm"] = round(w_est, 1)
                        t_ana["estimated_width_cm"] = round(w_est, 1)
                except Exception:
                    pass
                try:
                    d_est = float(data.get("estimated_distance_m") or 0.0)
                    if 0.6 <= d_est <= 10.0:
                        f_ana["estimated_distance_m"] = round(d_est, 2)
                        t_ana["estimated_distance_m"] = round(d_est, 2)
                except Exception:
                    pass
                try:
                    fov_est = float(data.get("swatch_fov_cm") or 0.0)
                    if 4.0 <= fov_est <= 60.0:
                        t_ana["swatch_fov_cm"] = round(fov_est, 2)
                except Exception:
                    pass

                t_ana["swatch_is_soft_focus"] = bool(data.get("swatch_is_soft_focus", False))

                fab_comm = str(data.get("fabric_commercial_name") or "").strip()
                if fab_comm and not clean_fab_name:
                    t_ana["name"] = fab_comm
                col_n = str(data.get("fabric_color_nuance") or "").strip()
                if col_n:
                    t_ana["vision_color_description"] = col_n
                w_str = str(data.get("fabric_weave_structure") or "").strip()
                if w_str:
                    t_ana["vision_texture_detail"] = w_str
                    t_ana["texture_detail"] = w_str

                up_z = [str(z).strip() for z in (data.get("upholstered_zones") or []) if str(z or "").strip()]
                pr_z = [str(z).strip() for z in (data.get("protected_zones") or []) if str(z or "").strip()]
                if up_z:
                    t_ana["upholstered_zones"] = up_z[:8]
                if pr_z:
                    t_ana["protected_zones"] = pr_z[:6]

                dyn = str(data.get("dynamic_nb3_upholstery_directive") or "").strip()
                if dyn:
                    t_ana["dynamic_pair_directive"] = dyn[:240]
                t_ana["used_pair_vision"] = True
        except Exception as exc:
            print(f"[AIPromptServiceV9] Aviso en análisis conjunto mueble+tela: {exc}")

        return f_ana, t_ana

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
        tipo_mueble: str = "",
        medidas_texto: str = "",
        **kwargs: Any,
    ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """Análisis paralelo V9: cuando hay mueble+tela usa análisis conjunto Gemini Vision (en paralelo con madera)."""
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

        use_joint_pair = bool(furn_list and fabric_bytes and not skip_furniture)

        with ThreadPoolExecutor(max_workers=3) as ex:
            if use_joint_pair:
                fut_pair = ex.submit(
                    copy_context_for_thread(
                        self.analyze_furniture_fabric_pair_v9,
                        furn_list,
                        fabric_bytes,
                        fabric_name,
                        medidas_texto,
                        tipo_mueble,
                        notas_ia,
                        api_key,
                    )
                )
                fut_f = None
                fut_t = None
            else:
                fut_pair = None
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

            if fut_pair is not None:
                try:
                    f_ana, t_ana = fut_pair.result()
                except Exception as exc:
                    print(f"[AIPromptServiceV9] Aviso en análisis conjunto paralelo: {exc}")
                    f_ana = {}
                    t_ana = self.analyze_fabric_v1_style(fabric_bytes, sample_name=fabric_name, api_key=None)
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
        fabric_analysis: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Pack de referencias V9 de 3 roles para telas reales (sin Lienzo V8 ni aclarado artificial):
          - Image 1 (`primary_furniture` / `target_view`): Mueble original (geometría).
          - Image 2 (`fabric_swatch`): Swatch macro limpio sin marcos (`<stem>_SWATCH_LIMPIO.png`, color y fibra exactos).
          - Image 3 (`fabric_scale_sheet`): Hoja mosaico micro-escalada seamless NxN (`<stem>_MOSAICO_ESCALA.png`, escala real).
          - Image 4 (`wood_swatch`): Madera (si aplica).
        Degrada limpiamente a 2 slots si `fabric_bytes` está vacío o no es una imagen decodificable.
        """
        _ = has_ref, include_anchor, boost, total_tiles_override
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

        def _append_fabric_slots(slot_start: int, f_file_raw: str, f_bytes_raw: Optional[bytes]) -> int:
            fab_file = self._canonical_photo_filename(f_file_raw, "tela.png")
            art = self._build_v9_scale_sheet(
                f_bytes_raw,
                sample_name=f_file_raw or fab_file,
                tipo_mueble=tipo_mueble,
                medidas_texto=medidas_texto,
                custom_notes=custom_notes,
                texture_scale_factor=texture_scale_factor,
                fabric_analysis=fabric_analysis,
            )
            if art is not None:
                pack.append({
                    "slot_index": slot_start,
                    "filename": art.clean_swatch_filename,
                    "label": f"Image {slot_start} · Tela (macro)",
                    "bytes": art.clean_swatch_png,
                    "role": "fabric_swatch",
                    "guide_line": f'Image {slot_start}: Swatch macro limpio — color y fibra exactos ("{art.clean_swatch_filename}")',
                    "orig_mean_hex": art.orig_mean_hex,
                })
                pack.append({
                    "slot_index": slot_start + 1,
                    "filename": art.scale_sheet_filename,
                    "label": f"Image {slot_start + 1} · Escala {art.grid_label}",
                    "bytes": art.scale_sheet_png,
                    "role": "fabric_scale_sheet",
                    "guide_line": (
                        f'Image {slot_start + 1}: Hoja mosaico seamless {art.grid_label} — escala física real '
                        f'("{art.scale_sheet_filename}", ΔE={art.delta_e_lab})'
                    ),
                    "grid_n": art.grid_n,
                    "grid_label": art.grid_label,
                    "total_copies": art.total_copies,
                    "tile_px": art.tile_px,
                    "delta_e_lab": art.delta_e_lab,
                    "seam_ratio": art.seam_ratio,
                })
                return slot_start + 2
            pack.append({
                "slot_index": slot_start,
                "filename": fab_file,
                "label": f"Image {slot_start} · Tela",
                "bytes": f_bytes_raw or b"",
                "role": "fabric_swatch",
                "guide_line": f'Image {slot_start}: Muestra de tela original ("{fab_file}")',
            })
            return slot_start + 1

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

        # 4) Lote Tela (por vista: Image 1 = target_view, Image 2 = fabric_swatch limpio, Image 3 = fabric_scale_sheet)
        if mode == "vistas_tela":
            fab_name_raw = fabric_filename or batch_ref_filename or fabric_label
            fab_b = fabric_bytes or batch_ref_bytes or b""
            views_seq = [target_view] if target_view is not None else list(batch_views or [])
            slot_i = 1
            for offset, (vn, vb) in enumerate(views_seq):
                v_file = self._canonical_photo_filename(vn, f"vista_{offset + 1}.png")
                pack.append({
                    "slot_index": slot_i,
                    "filename": v_file,
                    "label": f"Image {slot_i} · Vista {offset + 1}",
                    "bytes": vb,
                    "role": "target_view",
                    "guide_line": f'Image {slot_i}: Vista objetivo del mueble ("{v_file}")',
                })
                slot_i += 1
            if fab_b or fabric_label or fabric_filename or batch_ref_filename:
                _append_fabric_slots(slot_i, fab_name_raw, fab_b)
            return pack

        # 5) Flujo estándar (Image 1 = Mueble, Image 2 = Swatch limpio, Image 3 = Hoja mosaico NxN, Image 4 = Madera)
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
            slot = _append_fabric_slots(slot, fabric_filename or fabric_label, fabric_bytes)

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
        header = build_nb3_directives(self.image_size, self._valid_thinking_level())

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
        parts: List[str] = []
        for p in pack:
            role = str(p.get("role") or "")
            if role in ("primary_furniture", "target_view"):
                desc = "furniture geometry"
            elif role == "fabric_swatch":
                desc = "macro color & fiber"
            elif role == "fabric_scale_sheet":
                grid_lbl = str(p.get("grid_label") or f"{p.get('grid_n', '')}x{p.get('grid_n', '')}").strip("x")
                grid_tag = p.get("grid_label") or (f"{grid_lbl}x{grid_lbl}" if grid_lbl else "NxN")
                desc = f"{grid_tag} seamless scale sheet — NOT background"
            elif role == "wood_swatch":
                desc = "wood"
            else:
                desc = role.replace("_", " ")
            parts.append(f'Image {p["slot_index"]}="{p["filename"]}" ({desc})')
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
        scale_slot: Optional[Dict[str, Any]] = None,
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
        scale_ref = ""
        if scale_slot:
            grid_tag = str(scale_slot.get("grid_label") or "NxN")
            scale_ref = f'Image {scale_slot["slot_index"]} ({grid_tag} sheet)'
        return format_fabric_fidelity_en(
            slot_ref,
            eff_fa,
            fabric_label or f_slot.get("filename") or "",
            scale_sheet_ref=scale_ref,
        )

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
        header = build_nb3_directives(image_size_override or self.image_size, self._valid_thinking_level())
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
        s_slot = self._find_slot(pack, "fabric_scale_sheet")
        w_slot = self._find_slot(pack, "wood_swatch")
        fab_line = self._short_fabric_block(f_slot, fa, fabric_label, scale_slot=s_slot) if f_slot else ""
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
            tipo_mueble=type_hint or furn_item,
            medidas_texto=medidas_texto,
            custom_notes=notas_clean,
            is_hd_swatch=is_swatch_hd,
            fabric_analysis=fa,
        )

        items: List[Dict[str, Any]] = []

        if mode == "catalogo":
            f_slot = self._find_slot(pack, "fabric_swatch")
            s_slot = self._find_slot(pack, "fabric_scale_sheet")
            w_slot = self._find_slot(pack, "wood_swatch")
            fab_line = self._short_fabric_block(f_slot, fa, fabric_label, scale_slot=s_slot) if f_slot else ""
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
            s_slot = self._find_slot(pack, "fabric_scale_sheet")
            w_slot = self._find_slot(pack, "wood_swatch")
            fab_line = self._short_fabric_block(f_slot, fa, fabric_label, scale_slot=s_slot) if f_slot else ""
            wood_line = self._short_wood_block(w_slot, wa, wood_label) if w_slot else ""
            cam_lock = str(ma.get("camera_angle") or "").strip() or "the exact same camera angle and framing as Image 1"
            scale_ref_clause = (
                f" + Image {s_slot['slot_index']} (scale)"
                if (f_slot and s_slot)
                else ""
            )
            if f_slot and w_slot:
                task_txt = (
                    f"Reupholster 100% of Image 1 ({furn_item}) using Image {f_slot['slot_index']}{scale_ref_clause} "
                    f"AND refinish 100% of wooden parts using Image {w_slot['slot_index']}."
                )
                lock_mat = (
                    f"Preserve exact 3D shape, contours, seams, piping, cushion folds, natural light falloff, proportions & camera ({cam_lock}) of Image 1. "
                    "Authentic DSLR photo only (never CGI/3D render); zero text or color palettes."
                )
                avoid_mat = "CGI, 3d render, plastic sheen, flat digital fill, generic fabric, solid flat color, loss of weave, suede, velvet, leather, flat wood, fabric tiles on background, tilted horizon, Dutch angle, oversized weave, color shift, altered geometry, shadows, reflections, text, watermarks."
            elif f_slot:
                task_txt = (
                    f"Reupholster ONLY the fabric upholstery of Image 1 ({furn_item}) using Image {f_slot['slot_index']}{scale_ref_clause}."
                )
                lock_mat = (
                    f"Preserve exact 3D shape, contours, seams, piping, cushion folds, natural light falloff, proportions, camera ({cam_lock}) "
                    "& ALL original wooden/metal legs/bases of Image 1 (100% untouched). "
                    "Authentic DSLR photo only (never CGI/3D render); zero text or color palettes."
                )
                avoid_mat = "CGI, 3d render, plastic sheen, flat digital fill, generic fabric, solid flat color, loss of weave, suede, velvet, leather, altered wood/metal legs, fabric tiles on background, tilted horizon, Dutch angle, oversized weave, color shift, altered geometry, shadows, reflections, text, watermarks."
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
            s_slot = self._find_slot(pack, "fabric_scale_sheet")
            w_slot = self._find_slot(pack, "wood_swatch")
            fab_line = self._short_fabric_block(f_slot, fa, fabric_label, scale_slot=s_slot) if f_slot else ""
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
                    tipo_mueble=type_hint or furn_item,
                    medidas_texto=medidas_texto,
                    custom_notes=notas_clean,
                    fabric_analysis=fa,
                )
                if mode == "vistas_tela":
                    t_slot = self._find_slot(v_pack, "target_view") or v_pack[0]
                    f_slot = self._find_slot(v_pack, "fabric_swatch") or v_pack[-1]
                    s_slot = self._find_slot(v_pack, "fabric_scale_sheet")
                    fab_line = self._short_fabric_block(f_slot, fa, fabric_label, scale_slot=s_slot)
                    t_idx = t_slot["slot_index"]
                    f_idx = f_slot["slot_index"]
                    s_clause = f' and scale sheet Image {s_slot["slot_index"]}' if s_slot else ""
                    body = self._compose_nb3_prompt(
                        pack=v_pack,
                        task_line=f'Edit Image {t_idx} ("{v_file}"): replace 100% of its upholstery using fabric Image {f_idx} ("{f_slot["filename"]}"){s_clause}.',
                        lock_line=f'Keep the exact camera angle, silhouette, seams, piping, natural cushion folds, studio light falloff, and wood/metal legs of Image {t_idx} (authentic DSLR photo, NEVER 3D render/CGI).',
                        camera_line=CAMERA_LEVEL_LINE,
                        fabric_line=fab_line,
                        bg_line=self._short_white_bg_line(True),
                        medidas_texto=medidas_texto,
                        notas_usuario=notas_clean,
                        avoid_line="3d render look, CGI look, plastic sheen, flat digital fill, fabric tiles on background, tilted horizon, Dutch angle, oversized weave, flat solid color, color shift, altered geometry, wrong angle, shadows, reflections, text, watermarks.",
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
            tipo_mueble=type_hint or furn_item,
            medidas_texto=medidas_texto,
            custom_notes=notas_clean,
            fabric_analysis=fa,
        )

        f_slot = self._find_slot(pack, "fabric_swatch")
        s_slot = self._find_slot(pack, "fabric_scale_sheet")
        w_slot = self._find_slot(pack, "wood_swatch")
        fab_line = self._short_fabric_block(f_slot, fa, fabric_label, scale_slot=s_slot) if f_slot else ""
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
            tipo_mueble=tipo_mueble,
            medidas_texto=medidas_texto,
            custom_notes=notas_usuario,
            fabric_analysis=fabric_analysis,
        )
        f_slot = self._find_slot(pack, "fabric_swatch")
        s_slot = self._find_slot(pack, "fabric_scale_sheet")
        w_slot = self._find_slot(pack, "wood_swatch")
        fab_line = self._short_fabric_block(f_slot, fabric_analysis or {}, fabric_label, scale_slot=s_slot) if f_slot else ""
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

    # ------------------------------------------------------------------
    # GENERACIÓN OFICIAL NANO BANANA 3 (v1beta + 3 ROLES + AUDITORÍA VISUAL)
    # ------------------------------------------------------------------
    @staticmethod
    def _pil_to_png_bytes(img: Image.Image) -> bytes:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="PNG", compress_level=4)
        return buf.getvalue()

    @staticmethod
    def _extract_interaction_image_bytes(interaction: Any) -> Optional[bytes]:
        out_img = getattr(interaction, "output_image", None)
        data = getattr(out_img, "data", None) if out_img is not None else None
        if data:
            return base64.b64decode(data) if isinstance(data, str) else bytes(data)
        for step in getattr(interaction, "steps", None) or []:
            if getattr(step, "type", None) != "model_output":
                continue
            for item in getattr(step, "content", None) or []:
                if getattr(item, "type", None) == "image" and getattr(item, "data", None):
                    d = item.data
                    return base64.b64decode(d) if isinstance(d, str) else bytes(d)
        return None

    @staticmethod
    def _extract_generate_content_image_bytes(resp: Any) -> Optional[bytes]:
        for cand in getattr(resp, "candidates", None) or []:
            content_obj = getattr(cand, "content", None)
            for part in getattr(content_obj, "parts", None) or []:
                inl = getattr(part, "inline_data", None)
                data_val = getattr(inl, "data", None) if inl is not None else None
                if data_val:
                    return base64.b64decode(data_val) if isinstance(data_val, str) else bytes(data_val)
        return None

    def audit_reupholstered_result_v9(
        self,
        furniture_bytes: bytes,
        clean_swatch_bytes: bytes,
        scale_sheet_bytes: bytes,
        generated_bytes: bytes,
        api_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Crítica visual Gemini Vision post-render (escala, color, casco 100%, partes protegidas, fotorrealismo)."""
        default_ok: Dict[str, Any] = {
            "audited": False,
            "passed": True,
            "scale_accurate": True,
            "color_accurate": True,
            "full_casco_covered": True,
            "protected_parts_intact": True,
            "photorealism_ok": True,
            "correction_instruction": "",
        }
        key = self.get_api_key(api_key)
        client = self.get_client(key) if key else None
        if client is None or not generated_bytes:
            return default_ok

        try:
            from google.genai import types

            furn_pil = self._prepare_image(furniture_bytes, max_dim=768)
            swatch_pil = self._prepare_image(clean_swatch_bytes, max_dim=768, lossless=True)
            sheet_pil = self._prepare_image(scale_sheet_bytes, max_dim=768, lossless=True)
            gen_pil = self._prepare_image(generated_bytes, max_dim=1024)

            audit_prompt = (
                "You are a strict furniture catalog QA visual auditor. Compare these 4 images:\n"
                "  - Image 1: Original furniture geometry & non-upholstered legs/base.\n"
                "  - Image 2: Ground-truth macro fabric swatch (exact color & fiber).\n"
                "  - Image 3: Seamless real-scale fabric sheet (target weave repeat density).\n"
                "  - Image 4: Newly generated reupholstered catalog image to audit.\n"
                "Return strict JSON matching ReupholsteryAuditV9 checking:\n"
                "  1) scale_accurate: weave/pattern density matches Image 3 (not giant macro, not blurred to solid paint).\n"
                "  2) color_accurate: exact color/tone of Image 2 with 0% bleaching or hue shift.\n"
                "  3) full_casco_covered: 100% of upholstered shell (backrest, arms, sides, base) + cushions covered uniformly.\n"
                "  4) protected_parts_intact: wood/metal legs untouched & #FFFFFF background clean with zero fabric tiles.\n"
                "  5) photorealism_ok: authentic DSLR catalog photo, not CGI/plastic.\n"
                "If any flag is false, write a concise single-sentence correction_instruction."
            )

            res = self._call_gemini(
                client=client,
                contents=[audit_prompt, furn_pil, swatch_pil, sheet_pil, gen_pil],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ReupholsteryAuditV9,
                    temperature=0.0,
                ),
                api_key=key,
            )
            parsed = getattr(res, "parsed", None)
            if isinstance(parsed, BaseModel):
                data = parsed.model_dump()
            elif isinstance(parsed, dict):
                data = dict(parsed)
            else:
                raw_txt = str(getattr(res, "text", "") or "").strip()
                data = json.loads(raw_txt) if raw_txt else {}

            if isinstance(data, dict) and data:
                flags = (
                    bool(data.get("scale_accurate", True)),
                    bool(data.get("color_accurate", True)),
                    bool(data.get("full_casco_covered", True)),
                    bool(data.get("protected_parts_intact", True)),
                    bool(data.get("photorealism_ok", True)),
                )
                return {
                    "audited": True,
                    "passed": all(flags),
                    "scale_accurate": flags[0],
                    "color_accurate": flags[1],
                    "full_casco_covered": flags[2],
                    "protected_parts_intact": flags[3],
                    "photorealism_ok": flags[4],
                    "correction_instruction": str(data.get("correction_instruction") or "").strip()[:300],
                }
        except Exception:
            pass
        return default_ok

    def _call_nb3_image_model(
        self,
        client: Any,
        types: Any,
        model: str,
        prompt_str: str,
        pil_images: List[Image.Image],
        pure_white_border: bool,
    ) -> Optional[bytes]:
        """
        Invoca generación de imagen en `v1beta`:
          - Para `gemini-nano-banana-3`: intenta primero `client.interactions.create(...)` (sin `max_output_tokens`,
            `thinking_level` en `minimal|medium|high`, `response_format` con `mime_type="image/png"`, `background`, `image_size`).
          - Si `interactions` no existe o falla (sin ser error 401/403/429), cae a `client.models.generate_content(...)`
            con `_image_generation_config(types, model, pure_white_border=pure_white_border)` (también sin `max_output_tokens`).
        """
        if model == NANO_BANANA_3_MODEL:
            interactions_api = getattr(client, "interactions", None)
            if interactions_api is not None and hasattr(interactions_api, "create"):
                try:
                    input_blocks: List[Dict[str, Any]] = []
                    for im in pil_images:
                        b64 = base64.b64encode(self._pil_to_png_bytes(im)).decode("ascii")
                        input_blocks.append({"type": "image", "mime_type": "image/png", "data": b64})
                    input_blocks.append({"type": "text", "text": prompt_str})

                    interaction = interactions_api.create(
                        model=NANO_BANANA_3_MODEL,
                        input=input_blocks,
                        response_modalities=["text", "image"],
                        generation_config={"thinking_level": self._valid_thinking_level()},
                        response_format={
                            "type": "image",
                            "background": "opaque" if pure_white_border else "auto",
                            "mime_type": "image/png",
                            "aspect_ratio": "1:1",
                            "image_size": self.image_size,
                        },
                    )
                    raw_i = self._extract_interaction_image_bytes(interaction)
                    if raw_i:
                        return raw_i
                except Exception as exc_int:
                    err_up = str(exc_int).upper()
                    if any(tok in err_up for tok in ("LEAKED", "API_KEY_INVALID", "API KEY NOT VALID", "401", "403", "429", "RESOURCE_EXHAUSTED", "QUOTA")):
                        raise

        resp = client.models.generate_content(
            model=model,
            contents=[prompt_str] + list(pil_images),
            config=self._image_generation_config(types, model, pure_white_border=pure_white_border),
        )
        return self._extract_generate_content_image_bytes(resp)

    def generate_catalog_photo(
        self,
        prompt_text: str,
        primary_bytes: bytes,
        wood_bytes: Optional[bytes] = None,
        fabric_bytes: Optional[bytes] = None,
        ref_bytes: Optional[List[bytes]] = None,
        anchor_bytes: Optional[bytes] = None,
        pure_white_border: bool = True,
        preferred_image_model: str = NANO_BANANA_3_MODEL,
        api_key: Optional[str] = None,
        flux_fallback_prompt: str = "",
        allow_flux_fallback: bool = False,
        furniture_width_cm: Optional[float] = None,
        furniture_type: str = "",
        custom_notes: str = "",
        boost: Optional[float] = None,
        texture_scale_factor: Optional[float] = None,
        fabric_analysis: Optional[Dict[str, Any]] = None,
        verify_and_refine: bool = True,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Generación multimodal V9 (`gemini-nano-banana-3` en `v1beta`, timeout 300s):
          - Ensambla 3 roles limpios cuando hay tela válida:
              [Image 1: Mueble HD, Image 2: Swatch macro limpio, Image 3: Hoja mosaico seamless NxN] (+ madera/ancla).
          - Usa `interactions.create` (sin `max_output_tokens`, `thinking_level` válido) con fallback a `generate_content`.
          - Crítica visual post-render opcional (`verify_and_refine=True`): máx. 1 turno de refinamiento si falla.
          - Verifica pureza >= 95% en borde exterior #FFFFFF y formatea a 2054x2054 px.
        """
        _ = boost
        from services.observability import classify_error, log_event, observe_call, safe_error_text

        if not primary_bytes:
            return None, "Falta la imagen base para generar la fotografía."

        key = self.get_api_key(api_key)
        client = self.get_nb3_client(key) if key else None
        last_err_msg = ""

        if client and time.time() < self._img_quota_exhausted_until:
            log_event(
                "v9.image_gen.quota_cooldown_skip",
                service="ai_prompt_service_v9",
                operation="generate_catalog_photo",
                level="warning",
                status="cooldown_skip",
                error_class="quota_429",
                meta={"cooldown_remaining_s": round(self._img_quota_exhausted_until - time.time(), 1)},
            )

        if client and time.time() >= self._img_quota_exhausted_until:
            try:
                from google.genai import types

                orig_furn_pil = self._prepare_image(primary_bytes, max_dim=1024)
                eff_fa = dict(fabric_analysis or {})
                if furniture_width_cm and float(furniture_width_cm) > 5.0 and not eff_fa.get("estimated_width_cm"):
                    eff_fa["estimated_width_cm"] = float(furniture_width_cm)

                sheet_art = self._build_v9_scale_sheet(
                    fabric_bytes,
                    sample_name=str(eff_fa.get("name") or "tela"),
                    tipo_mueble=furniture_type,
                    custom_notes=custom_notes,
                    texture_scale_factor=texture_scale_factor,
                    fabric_analysis=eff_fa,
                )

                pil_refs: List[Image.Image] = [orig_furn_pil]
                if sheet_art is not None:
                    pil_refs.append(self._prepare_image(sheet_art.clean_swatch_png, max_dim=1024, lossless=True))
                    pil_refs.append(self._prepare_image(sheet_art.scale_sheet_png, max_dim=1024, lossless=True))
                elif fabric_bytes:
                    pil_refs.append(self._prepare_image(fabric_bytes, max_dim=1024, lossless=True))
                if wood_bytes:
                    pil_refs.append(self._prepare_image(wood_bytes, max_dim=1024, lossless=True))
                for rb in (ref_bytes or [])[:1]:
                    if rb:
                        pil_refs.append(self._prepare_image(rb, max_dim=768))
                if anchor_bytes:
                    pil_refs.append(self._prepare_image(anchor_bytes, max_dim=1024))

                img_models = self._image_model_chain(preferred_image_model)
                best_formatted: Optional[Dict[str, Any]] = None
                best_purity: float = -1.0
                attempted_models = 0
                quota_errors = 0

                for m in img_models:
                    attempted_models += 1
                    try:
                        for retry_idx in (0, 1):
                            p_txt = prompt_text
                            if retry_idx == 1:
                                p_txt = (
                                    prompt_text
                                    + "\n\nSTRICT WHITE BACKGROUND OVERRIDE: Output ONLY the reupholstered furniture isolated on 100% pure solid #FFFFFF (RGB 255,255,255) with 0% background tiles and 0% shadows."
                                )
                            with observe_call(
                                "ai_prompt_service_v9",
                                "generate_catalog_photo",
                                model=m,
                                attempt=retry_idx + 1,
                                meta={"border_retry_pass": retry_idx == 1, "pure_white_border": pure_white_border},
                            ) as obs:
                                raw_out = self._call_nb3_image_model(
                                    client=client,
                                    types=types,
                                    model=m,
                                    prompt_str=p_txt,
                                    pil_images=pil_refs,
                                    pure_white_border=pure_white_border,
                                )
                                if not raw_out:
                                    obs["status"] = "degraded"
                                    obs["meta"]["empty_image"] = True
                                    break

                                audit_meta: Optional[Dict[str, Any]] = None
                                did_refine = False
                                if retry_idx == 0 and verify_and_refine and sheet_art is not None:
                                    audit_meta = self.audit_reupholstered_result_v9(
                                        furniture_bytes=primary_bytes,
                                        clean_swatch_bytes=sheet_art.clean_swatch_png,
                                        scale_sheet_bytes=sheet_art.scale_sheet_png,
                                        generated_bytes=raw_out,
                                        api_key=key,
                                    )
                                    if audit_meta.get("audited") and not audit_meta.get("passed") and audit_meta.get("correction_instruction"):
                                        refine_prompt = (
                                            p_txt
                                            + "\n\nTARGETED VISUAL CORRECTION (FIX ON THIS RETRY): "
                                            + audit_meta["correction_instruction"]
                                        )
                                        try:
                                            refined_out = self._call_nb3_image_model(
                                                client=client,
                                                types=types,
                                                model=m,
                                                prompt_str=refine_prompt,
                                                pil_images=pil_refs,
                                                pure_white_border=pure_white_border,
                                            )
                                            if refined_out:
                                                raw_out = refined_out
                                                did_refine = True
                                        except Exception:
                                            pass

                                formatted = self.format_image_2054_white(
                                    raw_out,
                                    target_px=2054,
                                    pure_white_border=pure_white_border,
                                )
                                purity = (
                                    self._compute_white_border_purity(formatted["png"], border_frac=0.05)
                                    if pure_white_border
                                    else 1.0
                                )
                                formatted["model"] = m
                                formatted["is_fallback"] = False
                                formatted["border_white_purity"] = round(purity, 4)
                                formatted["refined"] = did_refine
                                if audit_meta is not None:
                                    formatted["visual_audit"] = audit_meta
                                obs["meta"]["border_white_purity"] = formatted["border_white_purity"]
                                if purity > best_purity:
                                    best_formatted = formatted
                                    best_purity = purity
                                if (not pure_white_border) or purity >= 0.95 or sheet_art is None:
                                    return formatted, None
                                if retry_idx == 1 and best_formatted is not None:
                                    return best_formatted, None
                                obs["status"] = "retry"
                        if best_formatted is not None:
                            return best_formatted, None
                    except Exception as e:
                        err_up = str(e).upper()
                        err_cls = classify_error(e)
                        last_err_msg = self.format_gemini_error(e)
                        if any(tok in err_up for tok in ("LEAKED", "API_KEY_INVALID", "API KEY NOT VALID", "401", "403")):
                            try:
                                from services.gemini_runtime import mark_key_rejected

                                mark_key_rejected(key)
                            except Exception:
                                pass
                            break
                        if best_formatted is not None:
                            return best_formatted, None
                        if any(tok in err_up for tok in ("429", "RESOURCE_EXHAUSTED", "QUOTA")):
                            quota_errors += 1
                            continue
                        log_event(
                            "v9.image_gen.model_failed",
                            service="ai_prompt_service_v9",
                            operation="generate_catalog_photo",
                            level="warning",
                            status="degraded",
                            model=m,
                            error_class=err_cls,
                            meta={"error": safe_error_text(e, 220)},
                        )
                        continue

                if best_formatted is not None:
                    return best_formatted, None
                if attempted_models > 0 and quota_errors == attempted_models:
                    self._img_quota_exhausted_until = time.time() + 300.0
            except Exception as e_outer:
                last_err_msg = self.format_gemini_error(e_outer)

        if allow_flux_fallback:
            return super().generate_catalog_photo(
                prompt_text=prompt_text,
                primary_bytes=primary_bytes,
                wood_bytes=wood_bytes,
                fabric_bytes=fabric_bytes,
                ref_bytes=ref_bytes,
                anchor_bytes=anchor_bytes,
                pure_white_border=pure_white_border,
                preferred_image_model=preferred_image_model,
                api_key=api_key,
                flux_fallback_prompt=flux_fallback_prompt,
                allow_flux_fallback=True,
            )

        return None, (last_err_msg or "No se recibió imagen de Gemini Nano Banana 3 (verifica GEMINI_API_KEY activa).")


ai_prompt_service_v9 = AIPromptServiceV9()
