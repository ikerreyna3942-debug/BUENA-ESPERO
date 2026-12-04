"""Estudio IA V1.2 — Prompts limpios sobre base V1 + estándar 2048×2048 px.

Conserva la claridad directa y efectiva de los prompts de V1 (sin tocar V1),
sumando las reglas obligatorias de V1.2:
  1. Salida exacta 2048 × 2048 px (1:1 cuadrado).
  2. En todos los modos de estudio/catálogo (todos menos Entorno):
     fondo blanco puro #FFFFFF (RGB 255,255,255), 0% sombras (ni en piso ni
     sombras proyectadas sobre el propio mueble por las luces del set) y
     eliminación total de iluminación/brillos/reflejos duros del set sobre el mueble.
  3. En los modos/botones que NO cambian textura ni color: bloqueo literal
     "DO NOT modify the fabric color, fabric texture, or geometry".
  4. Prohibición obligatoria de filtro/tinte ROSA o MAGENTA (balance neutro D65).
  5. Integración semántica real de comentarios dentro del cuerpo del prompt
     (nunca pegados como "nota del usuario").
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from services.ai_prompt_service_v1 import ai_prompt_service as _v1_service
from services.ai_prompt_service_v7 import AIPromptServiceV7
from services.comment_integrator import comment_requests_pink, integrate_comment_semantically

V1_2_TARGET_PX = 2048

V1_2_MODES: Dict[str, str] = {
    "extraer": "⬜ Extraer Mueble",
    "solo_tela": "🧵 Solo Tela",
    "solo_madera": "🪵 Solo Madera",
    "tela_madera": "🎨 Tela + Madera",
    "hd": "✨ Aumento HD",
    "vistas_360": "🔄 Vistas (360)",
    "entorno": "🏠 Entorno",
}

V1_2_ENTORNO_ROOMS: Tuple[str, ...] = (
    "Sala moderna luminosa",
    "Comedor residencial minimalista",
    "Recámara contemporánea",
    "Estudio / oficina moderna",
    "Terraza techada residencial",
)

_WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK = (
    "OUTPUT FORMAT & PURE WHITE #FFFFFF (2048 x 2048 PX): "
    "Output an exact 2048 x 2048 px (1:1 square) commercial catalog photograph with the furniture perfectly CENTERED "
    "(~74% of canvas, clean balanced white margins on all 4 sides) on a 100% pure seamless solid white background "
    "(#FFFFFF, RGB 255,255,255).\n"
    "ZERO SHADOWS & ZERO SET LIGHTING ON FURNITURE: Completely eliminate ALL shadows — 0% ground/floor shadow, "
    "0% contact shadow under legs, 0% drop shadow, AND completely remove any shadows already cast ON the furniture "
    "itself by original set/studio lights. Also REMOVE all harsh set/studio lighting, directional light falloff, "
    "blown highlights, hotspots, and specular glare/reflections already present on the furniture surfaces "
    "(fabric, wood, and frame); illuminate the entire piece with clean, flat, even, neutral diffused lighting."
)

_NO_MODIFY_MATERIAL_LOCK = (
    "MATERIAL & GEOMETRY LOCK (MANDATORY): DO NOT modify the fabric color, fabric texture, or geometry. "
    "Preserve the exact original fabric color, weave texture, wood tone/grain, seams, folds, cushions, legs, "
    "proportions, and 3D structural geometry identically to the source photo."
)

_NO_PINK_FILTER_RULE = (
    "COLOR BALANCE (MANDATORY — ZERO PINK FILTER): Use strict neutral D65 daylight white balance. "
    "NEVER apply any pink, magenta, or warm-rosy filter, tint, or color cast anywhere on the furniture or white background."
)

_NO_PINK_NEG = (
    "pink filter, pink tint, pink cast, magenta cast, magenta tint, rosy hue, warm rosy color shift, color cast"
)

_STUDIO_WHITE_NEG = (
    "shadows, ground shadow, contact shadow, drop shadow, cast shadows on furniture, set lighting shadows on furniture, "
    "harsh studio lighting, lighting glare, specular highlights, floor reflections, grey background, off-white background, "
    "dark background, room environment, props, text, typography, numbers, watermark, collage"
)


def _img_refs_str(start_idx: int, count: int) -> str:
    if count <= 1:
        return f"Image {start_idx}"
    if count == 2:
        return f"Images {start_idx} and {start_idx + 1}"
    nums = list(range(start_idx, start_idx + count))
    return "Images " + ", ".join(map(str, nums[:-1])) + f", and {nums[-1]}"


def _color_balance_clause(notas_usuario: str) -> str:
    if comment_requests_pink(notas_usuario):
        return (
            "COLOR BALANCE (MANDATORY): Keep the pure white background (#FFFFFF) strictly neutral D65 with 0% color cast, "
            "applying the requested tone cleanly only where specified."
        )
    return _NO_PINK_FILTER_RULE


def _pink_neg_clause(notas_usuario: str) -> str:
    if comment_requests_pink(notas_usuario):
        return "background color cast, off-white tint"
    return _NO_PINK_NEG


def _finalize_prompt(prompt_text: str, notas_usuario: str) -> str:
    clean_notes = str(notas_usuario or "").strip()
    if not clean_notes:
        return prompt_text.strip()
    return integrate_comment_semantically(prompt_text, clean_notes, allow_ai=True)


class AIPromptServiceV1_2:
    """Motor V1.2 sobre la simplicidad de V1 con 2048×2048, cero filtro rosa, limpieza de luces/sombras y comentarios integrados."""

    def analyze_furniture_image(self, image_bytes: bytes, furniture_name: str = "") -> Dict[str, Any]:
        try:
            res = _v1_service.analyze_furniture_image(image_bytes, furniture_name)
            if isinstance(res, dict) and res:
                return res
        except Exception:
            pass
        return {
            "furniture_item": furniture_name or "furniture piece",
            "camera_angle": "the exact same camera angle as the original photo",
            "geometric_structure": "the exact same geometry and structural shape",
            "exact_color_palette": "exact original color",
            "existing_materials": "exact original fabric and wood materials",
        }

    def analyze_fabric_swatch(self, image_bytes: bytes, fabric_name: str = "") -> Dict[str, Any]:
        try:
            res = _v1_service.analyze_fabric_swatch(image_bytes, fabric_name)
            if isinstance(res, dict) and res:
                return res
        except Exception:
            pass
        return {
            "name": fabric_name or "selected fabric",
            "color_description": "exact true-to-life color from the fabric sample",
            "texture_detail": "exact micro-weave yarn texture from the fabric sample",
        }

    def analyze_wood_swatch(self, image_bytes: bytes, wood_name: str = "") -> Dict[str, Any]:
        try:
            res = _v1_service.analyze_wood_swatch(image_bytes, wood_name)
            if isinstance(res, dict) and res:
                return res
        except Exception:
            pass
        return {
            "name": wood_name or "selected wood",
            "color_description": "exact natural wood tone from the wood sample",
            "texture_detail": "natural anatomical wood grain flow",
            "finish_type": "clean satin-matte natural finish",
        }

    @staticmethod
    def format_image_2048_white(image_bytes: bytes, target_px: int = V1_2_TARGET_PX) -> bytes:
        """Formatea cualquier foto a lienzo exacto 2048 × 2048 px sobre fondo blanco puro #FFFFFF (PNG bytes)."""
        res = AIPromptServiceV7.format_image_2054_white(image_bytes, target_px=target_px)
        if isinstance(res, dict):
            return bytes(res.get("png") or res.get("jpeg") or image_bytes)
        return bytes(res)

    def _build_guide(
        self,
        furniture_filenames: List[str],
        fabric_filename: str = "",
        wood_filename: str = "",
        ref_filenames: Optional[List[str]] = None,
        material_first: bool = False,
    ) -> List[str]:
        guide: List[str] = []
        idx = 1
        if material_first:
            if fabric_filename:
                guide.append(f"Imagen {idx}: 🧵 Tela — {fabric_filename}")
                idx += 1
            if wood_filename:
                guide.append(f"Imagen {idx}: 🪵 Madera — {wood_filename}")
                idx += 1
            for fn in furniture_filenames or ["Mueble principal"]:
                guide.append(f"Imagen {idx}: 🛋️ Mueble — {fn}")
                idx += 1
        else:
            for fn in furniture_filenames or ["Mueble principal"]:
                guide.append(f"Imagen {idx}: 🛋️ Mueble — {fn}")
                idx += 1
            if fabric_filename:
                guide.append(f"Imagen {idx}: 🧵 Tela — {fabric_filename}")
                idx += 1
            if wood_filename:
                guide.append(f"Imagen {idx}: 🪵 Madera — {wood_filename}")
                idx += 1
        for rfn in ref_filenames or []:
            guide.append(f"Imagen {idx}: 🖼️ Referencia visual (solo ejemplo) — {rfn}")
            idx += 1
        return guide

    def _pack_single_item(
        self,
        *,
        item_id: str,
        label: str,
        short_name: str,
        icon: str,
        prompt_ais: str,
        prompt_mj: str,
        guide: List[str],
        checklist: List[str],
        notas_usuario: str,
        out_name: str,
    ) -> Dict[str, Any]:
        final_ais = _finalize_prompt(prompt_ais, notas_usuario)
        final_mj = _finalize_prompt(prompt_mj, notas_usuario)
        return {
            "id": item_id,
            "label": label,
            "short_name": short_name,
            "icon": icon,
            "google_ai_studio": final_ais,
            "chatgpt_dalle3": final_ais,
            "midjourney_v6": final_mj,
            "attachment_guide": guide,
            "checklist": checklist,
            "output_filename": out_name,
        }

    def generate_mode_prompts(
        self,
        *,
        mode: str,
        furniture_name: str,
        furniture_analysis: Optional[Dict[str, Any]] = None,
        fabric_name: str = "",
        fabric_analysis: Optional[Dict[str, Any]] = None,
        wood_name: str = "",
        wood_analysis: Optional[Dict[str, Any]] = None,
        furniture_filenames: Optional[List[str]] = None,
        fabric_filename: str = "",
        wood_filename: str = "",
        ref_filenames: Optional[List[str]] = None,
        medidas_texto: str = "",
        tipo_mueble: str = "",
        lugar_casa: str = "Sala moderna luminosa",
        notas_usuario: str = "",
    ) -> Dict[str, Any]:
        f_files = [str(x).strip() for x in (furniture_filenames or []) if str(x).strip()] or [furniture_name or "mueble.jpg"]
        num_furn = len(f_files)
        ma = furniture_analysis or {}
        fa = fabric_analysis or {}
        wa = wood_analysis or {}

        furn_item = tipo_mueble.strip() or ma.get("furniture_item") or furniture_name or "furniture piece"
        geom_struct = ma.get("geometric_structure", "the exact same geometry and structural shape")
        cam_angle = ma.get("camera_angle", "the exact same camera angle as the original photo")
        orig_color = ma.get("exact_color_palette", "exact original color")
        orig_mats = ma.get("existing_materials", "exact original fabric and wood materials")
        dim_note = f" Exact real-world dimensions/proportions: {medidas_texto.strip()}." if medidas_texto.strip() else ""

        cb_rule = _color_balance_clause(notas_usuario)
        pink_neg = _pink_neg_clause(notas_usuario)

        safe_base = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (furniture_name or "MUEBLE").upper()).strip("_") or "MUEBLE"

        if mode == "extraer":
            guide = self._build_guide(f_files, ref_filenames=ref_filenames)
            furn_refs = _img_refs_str(1, num_furn)
            prompt_ais = (
                f"INSTRUCTION: Use {furn_refs} of '{furniture_name}' ({furn_item}) as the absolute single truth reference.\n\n"
                f"GENERATE: Cleanly extract and isolate ONLY this exact furniture piece ({geom_struct}) at exact 2048 x 2048 px.{dim_note}\n\n"
                f"{_NO_MODIFY_MATERIAL_LOCK} Keep the exact original color ({orig_color}) and original materials ({orig_mats}) 100% untouched.\n\n"
                f"{_WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK}\n\n"
                f"{cb_rule}\n"
                "CRITICAL: DO NOT include any text, numbers, color names, or color palettes in the image.\n\n"
                f"Negative Prompt:\n"
                f"modified fabric color, modified fabric texture, changed geometry, redesigned furniture, {pink_neg}, {_STUDIO_WHITE_NEG}"
            )
            prompt_mj = (
                f"Commercial product cutout of exact {furn_item}, centered on pure solid white #FFFFFF, 2048x2048, "
                f"zero shadows, zero set lighting glare on furniture, neutral D65 white balance, do not modify fabric color texture or geometry "
                f"--ar 1:1 --v 6.1 --style raw --no shadow, glare, pink filter, magenta cast, grey background, text"
            )
            items = [
                self._pack_single_item(
                    item_id="extraer",
                    label="⬜ Extraer Mueble · 2048×2048",
                    short_name="Extraer Mueble",
                    icon="⬜",
                    prompt_ais=prompt_ais,
                    prompt_mj=prompt_mj,
                    guide=guide,
                    checklist=[
                        "¿Fondo blanco puro #FFFFFF y exactamente 2048 × 2048 px?",
                        "¿0% sombras (ni en piso ni proyectadas sobre el mueble) y sin brillos/luces del set?",
                        "¿Color de tela, textura y geometría 100% idénticos sin ningún filtro rosa?",
                    ],
                    notas_usuario=notas_usuario,
                    out_name=f"{safe_base}_EXTRAER_2048.png",
                )
            ]

        elif mode == "hd":
            guide = self._build_guide(f_files, ref_filenames=ref_filenames)
            furn_refs = _img_refs_str(1, num_furn)
            prompt_ais = (
                f"INSTRUCTION: Use {furn_refs} of '{furniture_name}' ({furn_item}) as the absolute single truth reference. "
                "This is a faithful image restoration, cleanup, and 2048 x 2048 px super-resolution upscale task ONLY.\n\n"
                f"GENERATE: Restore crisp 8K detail and realistic micro-fiber/wood-grain clarity on the exact furniture ({geom_struct}) at exact 2048 x 2048 px.{dim_note}\n\n"
                f"{_NO_MODIFY_MATERIAL_LOCK} Keep the exact original color palette ({orig_color}) and original textures ({orig_mats}) with zero color drift, no warming, no cooling, and no invented patterns.\n\n"
                f"{_WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK}\n\n"
                f"{cb_rule}\n\n"
                f"Negative Prompt:\n"
                f"modified fabric color, modified fabric texture, changed geometry, redesigned furniture, fake pattern, oversmoothing, blur, melted texture, {pink_neg}, {_STUDIO_WHITE_NEG}"
            )
            prompt_mj = (
                f"Ultra-crisp 8K commercial restoration of exact {furn_item}, centered on pure solid white #FFFFFF, 2048x2048, "
                f"zero shadows, zero set glare, neutral D65 white balance, preserve original color texture and geometry "
                f"--iw 2.0 --ar 1:1 --style raw --stylize 0 --v 6.1 --no shadow, glare, pink cast, magenta tint, altered color"
            )
            items = [
                self._pack_single_item(
                    item_id="hd",
                    label="✨ Aumento HD · 2048×2048",
                    short_name="Aumento HD",
                    icon="✨",
                    prompt_ais=prompt_ais,
                    prompt_mj=prompt_mj,
                    guide=guide,
                    checklist=[
                        "¿Nitidez mejorada en 2048 × 2048 px sin alterar color, textura ni geometría?",
                        "¿Fondo blanco puro #FFFFFF sin sombras ni luces del set sobre el mueble?",
                        "¿Cero tinte/filtro rosa o magenta?",
                    ],
                    notas_usuario=notas_usuario,
                    out_name=f"{safe_base}_HD_2048.png",
                )
            ]

        elif mode in ("solo_tela", "solo_madera", "tela_madera"):
            use_fab = mode in ("solo_tela", "tela_madera")
            use_wood = mode in ("solo_madera", "tela_madera")
            guide = self._build_guide(
                f_files,
                fabric_filename=fabric_filename if use_fab else "",
                wood_filename=wood_filename if use_wood else "",
                ref_filenames=ref_filenames,
                material_first=True,
            )
            f_name = fa.get("name", fabric_name or "selected fabric")
            f_color = fa.get("color_description", "exact chromatic profile from fabric sample")
            f_tex = fa.get("texture_detail", "dense micro-woven thread pattern from fabric sample")
            w_name = wa.get("name", wood_name or "selected wood")
            w_color = wa.get("color_description", "exact natural wood tone from sample")
            w_tex = wa.get("texture_detail", "natural anatomical wood grain flow")
            w_fin = wa.get("finish_type", "clean satin-matte finish")

            if mode == "tela_madera":
                target_imgs = _img_refs_str(3, num_furn)
                head = (
                    f"INSTRUCTION: Meticulously analyze the source fabric macro texture in Image 1 ({f_name}: {f_color}, {f_tex}), "
                    f"the source wood macro texture in Image 2 ({w_name}: {w_color}, {w_tex}, {w_fin}), and the target furniture in {target_imgs} ('{furn_item}').\n\n"
                    f"GENERATE: Accurately replace BOTH 100% of the fabric upholstery (entire upholstered shell/casco: outer/inner backrest, armrests, apron/base, sides, AND all cushions) "
                    f"AND all wooden components (legs, frame, base) of the furniture in {target_imgs} using the exact textures from Image 1 and Image 2 at exact 2048 x 2048 px.{dim_note}"
                )
                mat_block = (
                    f"FABRIC CONSTRAINT: Apply the exact weave ({f_tex}) and thread color ({f_color}) from Image 1 uniformly across 100% of the upholstered shell/casco and cushions with 0% hue shift. "
                    "CRITICAL: Scale down this macro texture dramatically (~97% reduction) to realistic viewing distance while preserving crisp micro-weave detail.\n"
                    f"WOOD CONSTRAINT: Apply the exact wood grain ({w_tex}), tone ({w_color}), and finish ({w_fin}) from Image 2 to all wooden legs, frames, and bases following natural anatomical grain direction.\n"
                    f"GEOMETRY & CAMERA LOCK: Strictly preserve the exact 3D structural geometry ({geom_struct}), seams, piping, folds, and lock camera to {cam_angle}."
                )
                extra_neg = "partial upholstery, old fabric remaining on shell/casco, generic fabric, solid flat color, oversized macro weave, flat wood, changed geometry"
                lbl, sname, ico = "🎨 Tela + Madera · 2048×2048", "Tela + Madera", "🎨"
            elif mode == "solo_tela":
                target_imgs = _img_refs_str(2, num_furn)
                head = (
                    f"INSTRUCTION: Meticulously analyze the source fabric macro texture in Image 1 ({f_name}: {f_color}, {f_tex}) "
                    f"and the target furniture in {target_imgs} ('{furn_item}').\n\n"
                    f"GENERATE: Accurately replace 100% of the fabric upholstery (entire upholstered shell/casco: outer/inner backrest, armrests, base/apron, sides, AND all cushions) "
                    f"of the furniture in {target_imgs} using the exact fabric from Image 1 at exact 2048 x 2048 px.{dim_note}"
                )
                mat_block = (
                    f"FABRIC CONSTRAINT: Apply the exact weave pattern ({f_tex}) and thread colors ({f_color}) from Image 1 uniformly over 100% of the upholstered shell/casco and cushions with 0% hue shift. "
                    "CRITICAL: Scale down this macro texture dramatically (~97% reduction) so it looks like realistic finely woven fabric at real viewing distance.\n"
                    f"PROTECT UNMODIFIED PARTS & GEOMETRY: Keep all wooden/metal legs, bases, and exposed frames 100% identical to {target_imgs}. "
                    f"Strictly preserve the exact 3D structural geometry ({geom_struct}), seams, piping, folds, and lock camera to {cam_angle}."
                )
                extra_neg = "partial upholstery, old fabric remaining on shell/casco, altered wooden legs, generic fabric, flat solid color, oversized weave, changed geometry"
                lbl, sname, ico = "🧵 Solo Tela · 2048×2048", "Solo Tela", "🧵"
            else:
                target_imgs = _img_refs_str(2, num_furn)
                head = (
                    f"INSTRUCTION: Meticulously analyze the source wood macro texture in Image 1 ({w_name}: {w_color}, {w_tex}, {w_fin}) "
                    f"and the target furniture in {target_imgs} ('{furn_item}').\n\n"
                    f"GENERATE: Accurately replace ONLY the wooden components (legs, frame, base) of the furniture in {target_imgs} using the exact wood grain, finish, and tone from Image 1 at exact 2048 x 2048 px.{dim_note}"
                )
                mat_block = (
                    f"WOOD CONSTRAINT: Apply the exact wood grain flow ({w_tex}), pores, finish ({w_fin}), and color ({w_color}) from Image 1 to all wooden parts (vertical grain on legs, horizontal on rails).\n"
                    f"UPHOLSTERY & GEOMETRY LOCK (MANDATORY): DO NOT modify the fabric color, fabric texture, or geometry of {target_imgs}. "
                    f"Keep all fabric upholstery, seams, folds, and 3D structure ({geom_struct}) 100% identical to {target_imgs} and lock camera to {cam_angle}."
                )
                extra_neg = "modified fabric color, modified fabric texture, altered upholstery, changed geometry, flat wood color"
                lbl, sname, ico = "🪵 Solo Madera · 2048×2048", "Solo Madera", "🪵"

            prompt_ais = (
                f"{head}\n\n"
                f"{mat_block}\n\n"
                f"{_WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK}\n\n"
                f"{cb_rule}\n"
                "CRITICAL: DO NOT include any text, numbers, color names, or color palettes in the image.\n\n"
                f"Negative Prompt:\n"
                f"{extra_neg}, {pink_neg}, {_STUDIO_WHITE_NEG}"
            )
            prompt_mj = (
                f"Commercial catalog photo of exact {furn_item} with exact sample material applied, centered on pure solid white #FFFFFF, "
                f"2048x2048, zero shadows, zero set glare on furniture, neutral D65 white balance "
                f"--ar 1:1 --v 6.1 --style raw --no shadow, glare, pink filter, magenta cast, altered geometry, text"
            )
            items = [
                self._pack_single_item(
                    item_id=mode,
                    label=lbl,
                    short_name=sname,
                    icon=ico,
                    prompt_ais=prompt_ais,
                    prompt_mj=prompt_mj,
                    guide=guide,
                    checklist=[
                        "¿Fondo blanco puro #FFFFFF, 2048 × 2048 px y 0% sombras/luces del set sobre el mueble?",
                        "¿Material aplicado al 100% (todo el casco + cojines si es tela) respetando micro-escala y piezas no editadas?",
                        "¿Sin filtro/tinte rosa o magenta?",
                    ],
                    notas_usuario=notas_usuario,
                    out_name=f"{safe_base}_{mode.upper()}_2048.png",
                )
            ]

        elif mode == "entorno":
            has_fab = bool(fabric_name or fabric_filename)
            has_wood = bool(wood_name or wood_filename)
            guide = self._build_guide(
                f_files,
                fabric_filename=fabric_filename if has_fab else "",
                wood_filename=wood_filename if has_wood else "",
                ref_filenames=ref_filenames,
                material_first=False,
            )
            furn_refs = _img_refs_str(1, num_furn)
            if has_fab or has_wood:
                mat_line = "Apply the exact provided material sample(s) accurately to the furniture while strictly preserving its 3D geometry and proportions."
                mat_neg = "altered geometry, generic material"
            else:
                mat_line = f"{_NO_MODIFY_MATERIAL_LOCK} Keep original color ({orig_color}) and original materials ({orig_mats}) 100% identical."
                mat_neg = "modified fabric color, modified fabric texture, changed geometry"
            prompt_ais = (
                f"INSTRUCTION: Use {furn_refs} of '{furniture_name}' ({furn_item}) as the single truth reference for the furniture.\n\n"
                f"GENERATE: Place this exact furniture piece ({geom_struct}) naturally inside a photorealistic, high-end architectural interior ({lugar_casa}) "
                f"at exact 2048 x 2048 px (1:1 square).{dim_note}\n\n"
                f"{mat_line}\n\n"
                "ENVIRONMENT & LIGHTING: Realistic client-home interior photography with natural daylight, soft realistic contact shadows grounding the furniture on the floor, "
                "balanced neutral architectural styling, and tasteful non-distracting decor where the furniture remains the clear hero subject.\n\n"
                f"{cb_rule}\n"
                "CRITICAL: DO NOT include any text, logos, watermarks, or collage splits.\n\n"
                f"Negative Prompt:\n"
                f"{mat_neg}, {pink_neg}, white studio backdrop, floating furniture, distorted proportions, text, watermark, collage"
            )
            prompt_mj = (
                f"Editorial architectural interior photo of exact {furn_item} in {lugar_casa}, natural daylight, neutral D65 color balance, "
                f"2048x2048, photorealistic --ar 1:1 --v 6.1 --style raw --no pink filter, magenta cast, altered geometry, text, watermark"
            )
            items = [
                self._pack_single_item(
                    item_id="entorno",
                    label=f"🏠 Entorno ({lugar_casa}) · 2048×2048",
                    short_name="Entorno",
                    icon="🏠",
                    prompt_ais=prompt_ais,
                    prompt_mj=prompt_mj,
                    guide=guide,
                    checklist=[
                        "¿Ambiente real de casa con luz natural (sin fondo blanco) en 2048 × 2048 px?",
                        "¿Mueble idéntico en geometría, color y textura?",
                        "¿Balance neutro sin filtro rosa/magenta?",
                    ],
                    notas_usuario=notas_usuario,
                    out_name=f"{safe_base}_ENTORNO_2048.png",
                )
            ]

        else:  # vistas_360
            has_fab = bool(fabric_name or fabric_filename)
            has_wood = bool(wood_name or wood_filename)
            guide = self._build_guide(
                f_files,
                fabric_filename=fabric_filename if has_fab else "",
                wood_filename=wood_filename if has_wood else "",
                ref_filenames=ref_filenames,
                material_first=False,
            )
            furn_refs = _img_refs_str(1, num_furn)
            if has_fab or has_wood:
                mat_line = "Apply the exact provided material sample(s) consistently across every angle with ~97% realistic micro-scale weave and 0% hue shift."
                mat_neg = "inconsistent material across views, generic fabric, changed geometry"
            else:
                mat_line = f"{_NO_MODIFY_MATERIAL_LOCK} Keep original color ({orig_color}) and original materials ({orig_mats}) 100% identical across all views."
                mat_neg = "modified fabric color, modified fabric texture, changed geometry"

            views_spec = [
                ("frontal", "🖼️ Frontal 0°", "Frontal 0°", "🖼️", "a straight-on eye-level 0-degree front elevation view"),
                ("34_der", "📐 3/4 Derecha (45°)", "3/4 Derecha", "📐", "a 45-degree three-quarter studio view facing toward the right side of the frame"),
                ("lateral", "↔️ Lateral 90°", "Lateral 90°", "↔️", "a straight-on 90-degree side profile view facing right"),
                ("picada", "🔭 Picada Alta", "Picada Alta", "🔭", "an elevated 35-degree high-angle three-quarter studio view"),
                ("cenital", "⬇️ Superior Cenital", "Cenital 90°", "⬇️", "a strict 90-degree top-down flat overhead plan photograph"),
            ]
            items = []
            for vid, vlbl, vsname, vico, vdesc in views_spec:
                p_ais = (
                    f"INSTRUCTION: Analyze {furn_refs} of '{furniture_name}' ({furn_item}) as the absolute single truth reference.\n\n"
                    f"GENERATE: A standalone photorealistic commercial catalog photograph showing {vdesc} of this exact furniture piece ({geom_struct}) at exact 2048 x 2048 px.{dim_note}\n\n"
                    f"{mat_line}\n\n"
                    f"{_WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK}\n\n"
                    f"{cb_rule}\n"
                    "CRITICAL: Single standalone image only — NO collage, NO split views, NO text or watermarks.\n\n"
                    f"Negative Prompt:\n"
                    f"{mat_neg}, {pink_neg}, {_STUDIO_WHITE_NEG}"
                )
                p_mj = (
                    f"Commercial catalog photo of exact {furn_item}, {vdesc}, centered on pure solid white #FFFFFF, 2048x2048, "
                    f"zero shadows, zero set lighting glare on furniture, neutral D65 white balance "
                    f"--ar 1:1 --v 6.1 --style raw --no shadow, glare, pink filter, magenta cast, collage, text"
                )
                items.append(
                    self._pack_single_item(
                        item_id=f"v360_{vid}",
                        label=f"{vlbl} · 2048×2048",
                        short_name=vsname,
                        icon=vico,
                        prompt_ais=p_ais,
                        prompt_mj=p_mj,
                        guide=guide,
                        checklist=[
                            f"¿Ángulo {vsname} exacto en 2048 × 2048 px?",
                            "¿Fondo blanco puro #FFFFFF sin sombras (ni sobre el mueble) y sin luces/brillos del set?",
                            "¿Color de tela, textura y geometría exactos sin filtro rosa?",
                        ],
                        notas_usuario=notas_usuario,
                        out_name=f"{safe_base}_{vid.upper()}_2048.png",
                    )
                )

        return {
            "mode": mode,
            "mueble_name": furniture_name or "Mueble",
            "items": items,
            "target_px": V1_2_TARGET_PX,
        }

    def build_34_derecha_2048_prompts(
        self,
        *,
        furniture_name: str,
        furniture_analysis: Optional[Dict[str, Any]] = None,
        fabric_name: str = "",
        fabric_analysis: Optional[Dict[str, Any]] = None,
        wood_name: str = "",
        wood_analysis: Optional[Dict[str, Any]] = None,
        furniture_filenames: Optional[List[str]] = None,
        fabric_filename: str = "",
        wood_filename: str = "",
        ref_filenames: Optional[List[str]] = None,
        medidas_texto: str = "",
        tipo_mueble: str = "",
        notas_usuario: str = "",
    ) -> Dict[str, Any]:
        """Botón directo ↘️ 3/4 Derecha · Fondo Blanco #FFFFFF · 0% Sombras/Luces · Sin Filtro Rosa · 2048×2048 px."""
        f_files = [str(x).strip() for x in (furniture_filenames or []) if str(x).strip()] or [furniture_name or "mueble.jpg"]
        num_furn = len(f_files)
        ma = furniture_analysis or {}
        fa = fabric_analysis or {}
        wa = wood_analysis or {}
        has_fab = bool(fabric_name or fabric_filename)
        has_wood = bool(wood_name or wood_filename)

        furn_item = tipo_mueble.strip() or ma.get("furniture_item") or furniture_name or "furniture piece"
        geom_struct = ma.get("geometric_structure", "the exact same geometry and structural shape")
        orig_color = ma.get("exact_color_palette", "exact original color")
        orig_mats = ma.get("existing_materials", "exact original fabric and wood materials")
        dim_note = f" Exact real-world dimensions/proportions: {medidas_texto.strip()}." if medidas_texto.strip() else ""

        guide = self._build_guide(
            f_files,
            fabric_filename=fabric_filename if has_fab else "",
            wood_filename=wood_filename if has_wood else "",
            ref_filenames=ref_filenames,
            material_first=(has_fab or has_wood),
        )
        start_furn = 1 + (1 if has_fab else 0) + (1 if has_wood else 0)
        furn_refs = _img_refs_str(start_furn if (has_fab or has_wood) else 1, num_furn)

        if has_fab and has_wood:
            mat_block = (
                f"FABRIC CONSTRAINT: Apply 100% uniform coverage of Image 1 ({fa.get('name', fabric_name)}: {fa.get('color_description', 'exact tone')}, {fa.get('texture_detail', 'exact weave')}) "
                "across the entire upholstered shell/casco AND all cushions (~97% macro-to-real reduction, 0% hue shift).\n"
                f"WOOD CONSTRAINT: Apply Image 2 ({wa.get('name', wood_name)}: {wa.get('color_description', 'exact tone')}, {wa.get('texture_detail', 'exact grain')}) to all wooden legs, frames, and bases."
            )
            mat_neg = "partial upholstery, old fabric on shell/casco, generic fabric, changed geometry"
        elif has_fab:
            mat_block = (
                f"FABRIC CONSTRAINT: Apply 100% uniform coverage of Image 1 ({fa.get('name', fabric_name)}: {fa.get('color_description', 'exact tone')}, {fa.get('texture_detail', 'exact weave')}) "
                "across the entire upholstered shell/casco AND all cushions (~97% macro-to-real reduction, 0% hue shift). Keep wooden/metal legs and bases untouched."
            )
            mat_neg = "partial upholstery, old fabric on shell/casco, altered legs, generic fabric, changed geometry"
        elif has_wood:
            mat_block = (
                f"WOOD CONSTRAINT: Apply Image 1 ({wa.get('name', wood_name)}: {wa.get('color_description', 'exact tone')}, {wa.get('texture_detail', 'exact grain')}) ONLY to wooden legs, frames, and bases.\n"
                f"UPHOLSTERY & GEOMETRY LOCK (MANDATORY): DO NOT modify the fabric color, fabric texture, or geometry of {furn_refs}."
            )
            mat_neg = "modified fabric color, modified fabric texture, altered upholstery, changed geometry"
        else:
            mat_block = f"{_NO_MODIFY_MATERIAL_LOCK} Keep the exact original color ({orig_color}) and original materials ({orig_mats}) 100% identical."
            mat_neg = "modified fabric color, modified fabric texture, changed geometry"

        cb_rule = _color_balance_clause(notas_usuario)
        pink_neg = _pink_neg_clause(notas_usuario)
        safe_base = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (furniture_name or "MUEBLE").upper()).strip("_") or "MUEBLE"

        prompt_ais = (
            f"INSTRUCTION: Use {furn_refs} of '{furniture_name}' ({furn_item}) as the absolute single truth reference.\n\n"
            f"GENERATE: A single standalone 2048 x 2048 px commercial catalog photograph of this exact furniture piece ({geom_struct}) "
            f"in a clean 45-degree 3/4 perspective angle FACING TOWARD THE RIGHT side of the frame.{dim_note}\n\n"
            f"{mat_block}\n\n"
            f"{_WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK}\n\n"
            f"{cb_rule}\n"
            "CRITICAL: Facing RIGHT (never left, never flat 0-degree front). Zero text, numbers, watermarks, or collage.\n\n"
            f"Negative Prompt:\n"
            f"facing left, frontal flat angle, {mat_neg}, {pink_neg}, {_STUDIO_WHITE_NEG}"
        )
        prompt_mj = (
            f"Commercial catalog photograph of exact {furn_item}, 3/4 angle facing right, centered on pure solid white #FFFFFF, 2048x2048, "
            f"zero shadows, zero set lighting glare on furniture, neutral D65 white balance "
            f"--ar 1:1 --v 6.1 --style raw --no facing left, shadow, glare, pink filter, magenta cast, text"
        )

        item = self._pack_single_item(
            item_id="vista_34_der_2048",
            label="↘️ 3/4 Derecha · Blanco Sin Sombra · 2048×2048",
            short_name="3/4 Der · 2048×2048",
            icon="↘️",
            prompt_ais=prompt_ais,
            prompt_mj=prompt_mj,
            guide=guide,
            checklist=[
                "¿Orientado en 3/4 mirando hacia la derecha en exactamente 2048 × 2048 px?",
                "¿Fondo blanco puro #FFFFFF, 0% sombras (ni sobre el mueble) y sin iluminación/brillos del set?",
                "¿Color de tela, textura y geometría exactos sin filtro rosa?",
            ],
            notas_usuario=notas_usuario,
            out_name=f"{safe_base}_34_DER_2048.png",
        )
        return {
            "mode": "vista_34_der_2048",
            "mueble_name": furniture_name or "Mueble",
            "items": [item],
            "target_px": V1_2_TARGET_PX,
        }


ai_prompt_service_v1_2 = AIPromptServiceV1_2()
