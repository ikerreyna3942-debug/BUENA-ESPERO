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
    "vistas_360": "🔄 7 Vistas",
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
    "FORMAT & BACKGROUND (2048 x 2048 px, 1:1): Center the furniture (~74% frame, even margins) on pure solid white #FFFFFF (RGB 255,255,255).\n"
    "ZERO SHADOWS & ZERO SET LIGHTING: Remove ALL shadows (0% floor, contact, drop, and any shadows already cast ON the furniture by set lights). "
    "Remove all harsh set/studio lighting, glare, hotspots, and reflections on wood and fabric; use flat, even, neutral diffused lighting."
)

_NO_MODIFY_MATERIAL_LOCK = (
    "STRICT LOCK: DO NOT modify the fabric color, fabric texture, or geometry. "
    "Keep exact original color, weave, wood grain, folds, proportions, and 3D shape identical to the source."
)

_NO_PINK_FILTER_RULE = (
    "COLOR BALANCE (ZERO PINK FILTER): Strict neutral D65 white balance. "
    "NEVER apply any pink, magenta, or rosy filter/tint/cast on the furniture or white background."
)

_NO_PINK_NEG = "pink filter, pink tint, pink cast, magenta cast, rosy hue, color cast"

_STUDIO_WHITE_NEG = (
    "shadows, ground shadow, contact shadow, drop shadow, cast shadows on furniture, "
    "harsh studio lighting, glare, reflections, grey background, dark background, room, props, text, watermark, collage"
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


def _prepare_fast_vision_bytes(image_bytes: bytes, max_side: int = 768, quality: int = 80) -> bytes:
    """Comprime la copia de análisis visual a JPEG ligero (~70 KB) para subir 50x más rápido en internet lento."""
    if not image_bytes or len(image_bytes) <= 95_000:
        return image_bytes
    try:
        import io
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(image_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            elif img.mode == "L":
                img = img.convert("RGB")
            img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=quality, optimize=True)
            compressed = out.getvalue()
            return compressed if compressed and len(compressed) < len(image_bytes) else image_bytes
    except Exception:
        return image_bytes


class AIPromptServiceV1_2:
    """Motor V1.2 sobre la simplicidad de V1 con 2048×2048, cero filtro rosa, limpieza de luces/sombras y comentarios integrados."""

    def __init__(self) -> None:
        import tempfile
        import threading
        from pathlib import Path

        self._vision_cache_lock = threading.Lock()
        self._vision_cache: Dict[str, Dict[str, Any]] = {}
        self._vision_cache_path = Path(tempfile.gettempdir()) / "buena_espero_v12_vision_cache_v1.json"
        self._load_vision_cache()

    def _load_vision_cache(self) -> None:
        try:
            import json

            if self._vision_cache_path.is_file():
                data = json.loads(self._vision_cache_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._vision_cache = {
                        str(k): v for k, v in list(data.items())[-200:] if isinstance(v, dict)
                    }
        except Exception:
            pass

    def _save_vision_cache(self) -> None:
        try:
            import json

            with self._vision_cache_lock:
                payload = dict(list(self._vision_cache.items())[-200:])
            tmp = self._vision_cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._vision_cache_path)
        except Exception:
            pass

    @staticmethod
    def _vision_cache_key(kind: str, image_bytes: bytes, label: str) -> str:
        import hashlib

        h = hashlib.sha256(image_bytes or b"").hexdigest()[:24]
        return f"{kind}:{h}:{str(label or '').strip().upper()[:40]}"

    def _get_cached_or_analyze(
        self,
        kind: str,
        image_bytes: bytes,
        label: str,
        fn: Any,
        fallback: Dict[str, Any],
    ) -> Dict[str, Any]:
        ckey = self._vision_cache_key(kind, image_bytes, label)
        with self._vision_cache_lock:
            cached = self._vision_cache.get(ckey)
        if isinstance(cached, dict) and cached:
            return dict(cached)
        try:
            fast_bytes = _prepare_fast_vision_bytes(image_bytes)
            res = fn(fast_bytes, label)
            if isinstance(res, dict) and res:
                with self._vision_cache_lock:
                    self._vision_cache[ckey] = dict(res)
                self._save_vision_cache()
                return res
        except Exception:
            pass
        return fallback

    def analyze_furniture_image(self, image_bytes: bytes, furniture_name: str = "") -> Dict[str, Any]:
        return self._get_cached_or_analyze(
            "furn",
            image_bytes,
            furniture_name,
            lambda raw_b, _lbl: _v1_service.analyze_furniture_for_enhancement([raw_b]),
            {
                "furniture_item": furniture_name or "furniture piece",
                "camera_angle": "the exact same camera angle as the original photo",
                "geometric_structure": "the exact same geometry and structural shape",
                "exact_color_palette": "exact original color",
                "existing_materials": "exact original fabric and wood materials",
            },
        )

    def analyze_fabric_swatch(self, image_bytes: bytes, fabric_name: str = "") -> Dict[str, Any]:
        return self._get_cached_or_analyze(
            "fab",
            image_bytes,
            fabric_name,
            lambda raw_b, _lbl: _v1_service.analyze_material(raw_b, material_type="fabric swatch"),
            {
                "name": fabric_name or "selected fabric",
                "color_description": "exact true-to-life color from the fabric sample",
                "texture_detail": "exact micro-weave yarn texture from the fabric sample",
            },
        )

    def analyze_wood_swatch(self, image_bytes: bytes, wood_name: str = "") -> Dict[str, Any]:
        return self._get_cached_or_analyze(
            "wood",
            image_bytes,
            wood_name,
            lambda raw_b, _lbl: _v1_service.analyze_material(raw_b, material_type="wood swatch"),
            {
                "name": wood_name or "selected wood",
                "color_description": "exact natural wood tone from the wood sample",
                "texture_detail": "natural anatomical wood grain flow",
                "finish_type": "clean satin-matte natural finish",
            },
        )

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
                f"GENERATE: Extract ONLY '{furniture_name}' ({furn_item}) from {furn_refs} at 2048 x 2048 px.{dim_note}\n"
                f"{_NO_MODIFY_MATERIAL_LOCK} ({orig_color}; {orig_mats}).\n"
                f"{_WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK}\n"
                f"{cb_rule}\n"
                f"Negative Prompt: modified fabric color, modified fabric texture, changed geometry, {pink_neg}, {_STUDIO_WHITE_NEG}"
            )
            prompt_mj = (
                f"Commercial cutout of exact {furn_item}, centered on pure white #FFFFFF, 2048x2048, "
                f"0% shadows, 0% set glare, neutral D65, preserve original color texture and geometry "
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
            dims_cfg = medidas_texto.strip() or "1:1 exact physical proportions from source"
            cfg_specs = (
                f"CONFIGURATION & DIMENSIONS (follow strictly, NEVER print text/numbers inside the image): "
                f"Item={furn_item} ('{furniture_name}') | Dimensions (1:1 scale)={dims_cfg} | "
                f"Setup=8K ultra-HD restoration, 2048 x 2048 px (1:1), pure solid white #FFFFFF, 0% shadows, 0% set glare, neutral D65, f/11 focus stacking"
                + (f" | Notes={notas_usuario.strip()}" if notas_usuario.strip() else "")
                + "."
            )
            prompt_ais = (
                f"GENERATE: Faithful 8K restoration & upscale ONLY of '{furniture_name}' ({furn_item}) from {furn_refs} on pure solid white #FFFFFF at 2048 x 2048 px.{dim_note}\n"
                f"{cfg_specs}\n"
                f"{_NO_MODIFY_MATERIAL_LOCK} Sharpen real weave/grain ({orig_color}; {orig_mats}) with zero color drift or invented patterns.\n"
                f"{_WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK}\n"
                f"{cb_rule}\n"
                f"Negative Prompt: modified fabric color, modified fabric texture, changed geometry, blur, melted texture, rendered text/dimensions, {pink_neg}, {_STUDIO_WHITE_NEG}"
            )
            prompt_mj = (
                f"Crisp 8K commercial restoration of exact {furn_item}, centered on pure white #FFFFFF, 2048x2048, "
                f"0% shadows, 0% set glare, neutral D65, preserve original color texture and geometry "
                f"--iw 2.0 --ar 1:1 --style raw --stylize 0 --v 6.1 --no shadow, glare, pink cast, magenta tint, altered color, text"
            )
            items = [
                self._pack_single_item(
                    item_id="hd",
                    label="✨ Aumento HD 8K · Fondo Blanco · 2048×2048",
                    short_name="Aumento HD 8K",
                    icon="✨",
                    prompt_ais=prompt_ais,
                    prompt_mj=prompt_mj,
                    guide=guide,
                    checklist=[
                        "¿Fondo blanco puro #FFFFFF sin sombras ni luces del set sobre el mueble?",
                        "¿Nitidez 8K en 2048 × 2048 px respetando medidas 1:1 e indicaciones de configuración SIN texto dibujado en la foto?",
                        "¿Cero alteración de color, textura ni geometría y cero tinte/filtro rosa o magenta?",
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
            f_color = fa.get("color_description", "exact fabric sample tone")
            f_tex = fa.get("texture_detail", "exact fabric sample weave")
            w_name = wa.get("name", wood_name or "selected wood")
            w_color = wa.get("color_description", "exact wood sample tone")
            w_tex = wa.get("texture_detail", "natural wood grain")
            w_fin = wa.get("finish_type", "satin-matte finish")

            if mode == "tela_madera":
                target_imgs = _img_refs_str(3, num_furn)
                head = (
                    f"GENERATE: Reupholster 100% of '{furn_item}' in {target_imgs} (entire shell/casco + all cushions) with Image 1 fabric "
                    f"({f_name}: {f_color}, {f_tex}; ~97% macro-to-real scale, 0% hue shift) AND replace all wood parts with Image 2 wood "
                    f"({w_name}: {w_color}, {w_tex}, {w_fin}) at 2048 x 2048 px.{dim_note}"
                )
                mat_block = f"LOCK: Keep exact 3D geometry ({geom_struct}), seams, folds, and camera ({cam_angle})."
                extra_neg = "partial upholstery, old fabric on shell/casco, generic fabric, oversized weave, flat wood, changed geometry"
                lbl, sname, ico = "🎨 Tela + Madera · 2048×2048", "Tela + Madera", "🎨"
            elif mode == "solo_tela":
                target_imgs = _img_refs_str(2, num_furn)
                head = (
                    f"GENERATE: Reupholster 100% of '{furn_item}' in {target_imgs} (entire shell/casco + all cushions) with Image 1 fabric "
                    f"({f_name}: {f_color}, {f_tex}; ~97% macro-to-real scale, 0% hue shift) at 2048 x 2048 px.{dim_note}"
                )
                mat_block = f"LOCK: Keep wooden/metal legs, bases, 3D geometry ({geom_struct}), seams, folds, and camera ({cam_angle}) 100% untouched."
                extra_neg = "partial upholstery, old fabric on shell/casco, altered legs, generic fabric, oversized weave, changed geometry"
                lbl, sname, ico = "🧵 Solo Tela · 2048×2048", "Solo Tela", "🧵"
            else:
                target_imgs = _img_refs_str(2, num_furn)
                head = (
                    f"GENERATE: Replace ONLY wooden parts (legs, frame, base) of '{furn_item}' in {target_imgs} with Image 1 wood "
                    f"({w_name}: {w_color}, {w_tex}, {w_fin}; natural grain direction) at 2048 x 2048 px.{dim_note}"
                )
                mat_block = f"{_NO_MODIFY_MATERIAL_LOCK} Lock camera ({cam_angle})."
                extra_neg = "modified fabric color, modified fabric texture, altered upholstery, changed geometry, flat wood"
                lbl, sname, ico = "🪵 Solo Madera · 2048×2048", "Solo Madera", "🪵"

            prompt_ais = (
                f"{head}\n"
                f"{mat_block}\n"
                f"{_WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK}\n"
                f"{cb_rule}\n"
                f"Negative Prompt: {extra_neg}, {pink_neg}, {_STUDIO_WHITE_NEG}"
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
                f"GENERATE: Place exact '{furniture_name}' ({furn_item}, {geom_struct}) from {furn_refs} inside a photorealistic {lugar_casa} at 2048 x 2048 px.{dim_note}\n"
                f"{mat_line}\n"
                "SCENE: Natural daylight, realistic floor contact shadows, tasteful neutral decor with the furniture as hero.\n"
                f"{cb_rule}\n"
                f"Negative Prompt: {mat_neg}, {pink_neg}, white studio backdrop, floating furniture, text, watermark, collage"
            )
            prompt_mj = (
                f"Architectural interior photo of exact {furn_item} in {lugar_casa}, natural daylight, neutral D65, "
                f"2048x2048 --ar 1:1 --v 6.1 --style raw --no pink filter, magenta cast, altered geometry, text"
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

        else:  # vistas_360 -> 7 Vistas en 1 solo prompt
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
                mat_line = "Apply ONLY the provided material sample(s) consistently (~97% micro-scale weave, 0% hue shift) across all 7 views; keep exact 3D geometry and unedited parts untouched."
                mat_neg = "inconsistent material, generic fabric, changed geometry"
            else:
                mat_line = f"{_NO_MODIFY_MATERIAL_LOCK} ({orig_color}; {orig_mats}). Only rotate the camera cleanly for each requested view."
                mat_neg = "modified fabric color, modified fabric texture, changed geometry"

            dims_bp_txt = medidas_texto.strip() or "exact 1:1 proportions from source"
            p_ais = (
                f"GENERATE: ALL 7 SEPARATE, STANDALONE 2048 x 2048 px commercial studio photos (NEVER a collage or grid) of exact '{furniture_name}' ({furn_item}, {geom_struct}) from {furn_refs} on pure solid white #FFFFFF.{dim_note}\n"
                f"{mat_line}\n"
                f"{_WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK}\n"
                "DELIVERY (7 SEPARATE STANDALONE FILES — NO COLLAGE / NO GRID):\n"
                "If your platform supports emitting multiple separate standalone images in one turn, output ALL 7 standalone views right now (Vista 1 to Vista 7). "
                "Otherwise output ONLY Vista 1 immediately and conclude with: \"📸 Vista 1 generada. Escribe 'foto' para generar la Vista 2 (3/4 Izquierda 45°).\" "
                "— then emit each remaining standalone view one per turn when the user replies 'foto':\n"
                "1. Vista 1 · Frontal 0°: Straight-on 0° front view on pure white #FFFFFF (0% shadows).\n"
                "2. Vista 2 · 3/4 Izquierda 45°: 45° 3/4 view FACING TOWARD THE LEFT on pure white #FFFFFF (0% shadows).\n"
                "3. Vista 3 · Lateral 90°: Strict 90° side profile elevation on pure white #FFFFFF (0% shadows).\n"
                "4. Vista 4 · Picada Alta 65°: Elevated high-angle 3/4 view (~60°–65°) on pure white #FFFFFF (0% shadows).\n"
                "5. Vista 5 · Superior Cenital 90°: Strict 90° top-down overhead plan view on pure white #FFFFFF (0% shadows).\n"
                f"6. Vista 6 · Plano Técnico Isométrico: Pure black (#000000) CAD line art only on pure white #FFFFFF (0% color/shading), exact dimensions: {dims_bp_txt}.\n"
                "7. Vista 7 · 3/4 Posterior / Trasera: Clean rear 3/4 view showing back & side depth on pure white #FFFFFF (0% shadows).\n"
                f"{cb_rule}\n"
                f"Negative Prompt: collage, grid, multiple views in one image, {mat_neg}, {pink_neg}, {_STUDIO_WHITE_NEG}"
            )
            p_mj = (
                f"Commercial catalog photo of exact {furn_item}, centered on pure white #FFFFFF, 2048x2048, "
                f"0% shadows, 0% set glare, neutral D65, preserve original color texture and geometry --ar 1:1 --v 6.1 --style raw --no shadow, glare, pink filter, magenta cast, collage, text"
            )
            items = [
                self._pack_single_item(
                    item_id="vistas_7_master",
                    label="🔄 7 Vistas · 1 Prompt · Fondo Blanco · 2048×2048",
                    short_name="7 Vistas",
                    icon="🔄",
                    prompt_ais=p_ais,
                    prompt_mj=p_mj,
                    guide=guide,
                    checklist=[
                        "¿Entregó las 7 vistas por separado (sin collage) todas en fondo blanco puro #FFFFFF y 2048 × 2048 px?",
                        "¿0% sombras (ni sobre el mueble) y sin iluminación/brillos del set?",
                        "¿Color de tela, textura y geometría 100% intactos sin filtro rosa?",
                    ],
                    notas_usuario=notas_usuario,
                    out_name=f"{safe_base}_7VISTAS_2048.png",
                )
            ]

        return {
            "mode": mode,
            "mueble_name": furniture_name or "Mueble",
            "items": items,
            "target_px": V1_2_TARGET_PX,
        }

    def build_34_izquierda_2048_prompts(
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
        active_mode: str = "",
        lugar_casa: str = "",
        main_prompt_context: str = "",
    ) -> Dict[str, Any]:
        """Botón directo ↙️ 3/4 Izquierda · Contemplando prompt principal · Fondo Blanco #FFFFFF · 0% Sombras/Luces · Sin Filtro Rosa · 2048×2048 px."""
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
        dim_note = f" Exact dimensions: {medidas_texto.strip()}." if medidas_texto.strip() else ""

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
                f"MATERIALS: Reupholster 100% shell/casco + cushions with Image 1 fabric ({fa.get('name', fabric_name)}; ~97% micro-scale, 0% hue shift) "
                f"AND replace wood parts with Image 2 wood ({wa.get('name', wood_name)})."
            )
            mat_neg = "partial upholstery, old fabric on shell/casco, generic fabric, changed geometry"
        elif has_fab:
            mat_block = (
                f"MATERIALS: Reupholster 100% shell/casco + cushions with Image 1 fabric ({fa.get('name', fabric_name)}; ~97% micro-scale, 0% hue shift). "
                "Keep wooden/metal legs untouched."
            )
            mat_neg = "partial upholstery, old fabric on shell/casco, altered legs, generic fabric, changed geometry"
        elif has_wood:
            mat_block = (
                f"MATERIALS: Replace ONLY wood parts with Image 1 wood ({wa.get('name', wood_name)}).\n"
                f"{_NO_MODIFY_MATERIAL_LOCK}"
            )
            mat_neg = "modified fabric color, modified fabric texture, altered upholstery, changed geometry"
        else:
            mat_block = f"{_NO_MODIFY_MATERIAL_LOCK} ({orig_color}; {orig_mats})."
            mat_neg = "modified fabric color, modified fabric texture, changed geometry"

        mode_key = (active_mode or "").strip().lower()
        main_clause = AIPromptServiceV7._format_active_mode_34_clause(
            active_mode=mode_key,
            material_mode=mode_key if mode_key in ("solo_tela", "solo_madera", "tela_madera") else "",
            lugar_casa=lugar_casa,
            medidas_texto=medidas_texto,
            main_prompt_context=main_prompt_context,
        )
        main_line = (
            f"MAIN PROMPT CONTEXT (ALWAYS CONTEMPLATE — OVERRIDE CAMERA ONLY TO 3/4 FACING LEFT): {main_clause}\n"
            if main_clause
            else ""
        )

        is_entorno = mode_key == "entorno"
        if is_entorno:
            room = (lugar_casa or "").strip() or "Sala moderna luminosa"
            bg_block = f"SCENE ({room}): Natural daylight, realistic floor contact shadows, tasteful neutral decor with the furniture as hero at 2048 x 2048 px."
            bg_neg = "white studio backdrop, floating furniture, text, watermark, collage"
        else:
            bg_block = _WHITE_NO_SHADOW_NO_SET_LIGHT_BLOCK
            bg_neg = _STUDIO_WHITE_NEG

        cb_rule = _color_balance_clause(notas_usuario)
        pink_neg = _pink_neg_clause(notas_usuario)
        safe_base = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (furniture_name or "MUEBLE").upper()).strip("_") or "MUEBLE"

        prompt_ais = (
            f"GENERATE: Single standalone 2048 x 2048 px commercial photo of exact '{furniture_name}' ({furn_item}, {geom_struct}) from {furn_refs} "
            f"at a 45° 3/4 angle FACING TOWARD THE LEFT (never right, never flat front).{dim_note}\n"
            f"{main_line}"
            f"{mat_block}\n"
            f"{bg_block}\n"
            f"{cb_rule}\n"
            f"Negative Prompt: facing right, right-facing, frontal flat angle, {mat_neg}, {pink_neg}, {bg_neg}"
        )
        prompt_mj = (
            f"Commercial photo of exact {furn_item}, 3/4 angle facing left, centered on pure white #FFFFFF, 2048x2048, "
            f"0% shadows, 0% set glare, neutral D65 --ar 1:1 --v 6.1 --style raw --no facing right, shadow, glare, pink filter, magenta cast, text"
        )

        item = self._pack_single_item(
            item_id="vista_34_izq_2048",
            label="↙️ 3/4 Izquierda · Blanco Sin Sombra · 2048×2048",
            short_name="3/4 Izq · 2048×2048",
            icon="↙️",
            prompt_ais=prompt_ais,
            prompt_mj=prompt_mj,
            guide=guide,
            checklist=[
                "¿Orientado en 3/4 mirando hacia la izquierda (nunca a la derecha) en exactamente 2048 × 2048 px?",
                "¿Contempló el modo y prompt principal activo (materiales, medidas y notas)?",
                "¿Fondo blanco puro #FFFFFF, 0% sombras (ni sobre el mueble) y sin iluminación/brillos del set?",
                "¿Color de tela, textura y geometría exactos sin filtro rosa?",
            ],
            notas_usuario=notas_usuario,
            out_name=f"{safe_base}_34_IZQ_2048.png",
        )
        return {
            "mode": "vista_34_izq_2048",
            "mueble_name": furniture_name or "Mueble",
            "items": [item],
            "target_px": V1_2_TARGET_PX,
        }

    def build_34_derecha_2048_prompts(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        """Alias retrocompatible redirigido a toma maestra 3/4 Izquierda."""
        return self.build_34_izquierda_2048_prompts(*args, **kwargs)


ai_prompt_service_v1_2 = AIPromptServiceV1_2()
