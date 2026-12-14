"""
Servicio de Generación de Prompts para Video 360° de Muebles (Gemini / Google AI Studio / Gema / Veo).

Características principales:
  * Analiza TODAS las fotos cargadas por el usuario en paralelo (ThreadPoolExecutor + Gemini Vision,
    con respaldo local resiliente basado en PIL si no hay conexión o cuota), sin límite fijo de orden.
  * Independencia total del orden de las fotos: detecta automáticamente qué ángulo o detalle aporta
    cada imagen (frontal, 3/4 izq/der, lateral izq/der, posterior, superior, detalle de tela/textura,
    detalle de madera/base) y construye un mapa de referencia 3D unificado.
  * Estándar visual estricto para video 360° comercial de alta calidad:
      - Giro completo suave de 360° del mueble entero.
      - Base / plataforma giratoria blanca minimalista (#FFFFFF) sobre fondo blanco puro infinito (#FFFFFF).
      - Bloqueo estricto de geometría, costuras, patas, proporciones, textura y color en todo el giro.
  * SKU y medidas estrictamente opcionales: si el usuario proporciona SKU y/o medidas, se integran con
    escala física 1:1; si NO proporciona medidas, NO se agregan ni se inventan dimensiones.
"""

from __future__ import annotations

import concurrent.futures
import io
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageOps


VIEW_ROLE_LABELS_ES: Dict[str, str] = {
    "frontal": "Vista frontal",
    "3_4_izquierda": "Vista 3/4 izquierda",
    "3_4_derecha": "Vista 3/4 derecha",
    "lateral_izquierdo": "Lateral izquierdo",
    "lateral_derecho": "Lateral derecho",
    "posterior_trasera": "Vista trasera / espalda",
    "superior_cenital": "Vista superior",
    "detalle_textura": "Detalle de tela / textura",
    "detalle_base_patas": "Detalle de base / patas / madera",
    "vista_general": "Vista general del mueble",
}

VIEW_ROLE_LABELS_EN: Dict[str, str] = {
    "frontal": "Front view",
    "3_4_izquierda": "3/4 front-left angle",
    "3_4_derecha": "3/4 front-right angle",
    "lateral_izquierdo": "Left side profile",
    "lateral_derecho": "Right side profile",
    "posterior_trasera": "Rear / back view",
    "superior_cenital": "Top / overhead view",
    "detalle_textura": "Close-up fabric / surface texture reference",
    "detalle_base_patas": "Close-up base / legs / wood finish reference",
    "vista_general": "General furniture view",
}

_CANONICAL_ROLE_PRIORITY: Tuple[str, ...] = (
    "frontal",
    "3_4_izquierda",
    "3_4_derecha",
    "lateral_izquierdo",
    "lateral_derecho",
    "posterior_trasera",
    "superior_cenital",
    "vista_general",
    "detalle_textura",
    "detalle_base_patas",
)


def _normalize_view_role(raw_role: str) -> str:
    txt = (raw_role or "").strip().lower()
    if txt in VIEW_ROLE_LABELS_ES:
        return txt
    if any(k in txt for k in ("trasera", "posterior", "back", "rear", "espalda")):
        return "posterior_trasera"
    if any(k in txt for k in ("superior", "cenital", "top", "overhead", "arriba")):
        return "superior_cenital"
    if any(k in txt for k in ("tela", "textura", "fabric", "swatch", "macro", "closeup", "close-up", "close_up")):
        return "detalle_textura"
    if any(k in txt for k in ("pata", "base", "madera", "wood", "leg", "plinth")):
        return "detalle_base_patas"
    if "3/4" in txt or "3_4" in txt or "three" in txt or "tres cuartos" in txt:
        if any(k in txt for k in ("der", "right")):
            return "3_4_derecha"
        return "3_4_izquierda"
    if any(k in txt for k in ("lateral", "side", "perfil", "profile", "costado")):
        if any(k in txt for k in ("der", "right")):
            return "lateral_derecho"
        return "lateral_izquierdo"
    if any(k in txt for k in ("front", "frente", "frontal")):
        return "frontal"
    return "vista_general"


def _infer_view_from_filename(filename: str) -> str:
    stem = os.path.splitext(os.path.basename(filename or ""))[0].lower()
    stem = re.sub(r"[^a-z0-9]+", " ", stem)
    tokens = set(stem.split())
    if tokens & {"trasera", "posterior", "back", "rear", "espalda", "atras"}:
        return "posterior_trasera"
    if tokens & {"superior", "cenital", "top", "arriba", "planta"}:
        return "superior_cenital"
    if tokens & {"tela", "textura", "fabric", "swatch", "macro", "zoom", "detalle"}:
        return "detalle_textura"
    if tokens & {"madera", "pata", "patas", "base", "wood", "legs"}:
        return "detalle_base_patas"
    if ("3" in tokens and "4" in tokens) or "34" in tokens or "trescuartos" in tokens:
        if tokens & {"der", "derecha", "right"}:
            return "3_4_derecha"
        return "3_4_izquierda"
    if tokens & {"lateral", "perfil", "side", "costado"}:
        if tokens & {"der", "derecha", "right"}:
            return "lateral_derecho"
        return "lateral_izquierdo"
    if tokens & {"frontal", "frente", "front"}:
        return "frontal"
    return "vista_general"


def _prepare_vision_jpeg(img_bytes: bytes, max_dim: int = 1024) -> Tuple[bytes, int, int, str]:
    """Prepara una imagen RGB segura para Gemini Vision y extrae color dominante aproximado."""
    with Image.open(io.BytesIO(img_bytes)) as raw_im:
        im = ImageOps.exif_transpose(raw_im)
        if im.mode in ("RGBA", "LA", "P"):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        w, h = im.size

        # Muestreo central para color aproximado en fallback local
        cw0, ch0 = int(w * 0.25), int(h * 0.25)
        cw1, ch1 = max(cw0 + 1, int(w * 0.75)), max(ch0 + 1, int(h * 0.75))
        crop = im.crop((cw0, ch0, cw1, ch1)).resize((24, 24))
        pxs = list(crop.getdata())
        non_white = [p for p in pxs if not (p[0] > 240 and p[1] > 240 and p[2] > 240)]
        sample = non_white if len(non_white) >= 12 else pxs
        r_avg = int(round(sum(p[0] for p in sample) / max(1, len(sample))))
        g_avg = int(round(sum(p[1] for p in sample) / max(1, len(sample))))
        b_avg = int(round(sum(p[2] for p in sample) / max(1, len(sample))))
        approx_hex = f"#{r_avg:02X}{g_avg:02X}{b_avg:02X}"

        if max(w, h) > max_dim:
            im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        im.save(out, format="JPEG", quality=88, optimize=True)
        return out.getvalue(), w, h, approx_hex


def _local_fallback_analysis(
    index: int,
    filename: str,
    img_bytes: bytes,
    tipo_mueble: str = "",
) -> Dict[str, Any]:
    try:
        _, w, h, approx_hex = _prepare_vision_jpeg(img_bytes, max_dim=512)
    except Exception:
        w, h, approx_hex = 0, 0, ""

    role = _infer_view_from_filename(filename)
    is_closeup = role in ("detalle_textura", "detalle_base_patas")
    furniture = (tipo_mueble or "").strip() or "furniture piece"
    color_desc = f"dominant surface tone around {approx_hex} (match exact photographic hue and value)" if approx_hex else "exact original photographic color"
    return {
        "index": index,
        "filename": filename,
        "detected_view": role,
        "view_label_es": VIEW_ROLE_LABELS_ES[role],
        "view_label_en": VIEW_ROLE_LABELS_EN[role],
        "furniture_type": furniture,
        "geometry_summary": f"Exact geometry, silhouette, seams, and structural proportions visible in {filename} ({w}x{h}px)." if w else f"Exact geometry visible in {filename}.",
        "texture_and_material": "Exact original upholstery weave, leather/fabric texture, wood grain, and surface finish visible in this photo.",
        "exact_colors": color_desc,
        "is_closeup_detail": is_closeup,
        "used_ai": False,
        "vision_model": "",
    }


def _extract_json_dict(raw_text: str) -> Optional[Dict[str, Any]]:
    txt = (raw_text or "").strip()
    if not txt:
        return None
    txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s*```$", "", txt)
    try:
        data = json.loads(txt)
        return data if isinstance(data, dict) else None
    except Exception:
        pass
    m = re.search(r"\{.*\}", txt, flags=re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(0))
            return data if isinstance(data, dict) else None
        except Exception:
            return None
    return None


class VideoPromptService:
    """Analiza múltiples fotos en cualquier orden y construye prompts de Video 360°."""

    def get_api_key(self, custom_key: Optional[str] = None) -> str:
        from services.ai_prompt_service_v8 import ai_prompt_service_v8

        return ai_prompt_service_v8.get_api_key(custom_key=custom_key)

    def analyze_single_photo(
        self,
        index: int,
        filename: str,
        img_bytes: bytes,
        *,
        tipo_mueble: str = "",
        api_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Analiza una foto individual con Gemini Vision para detectar su ángulo, geometría y textura."""
        fallback = _local_fallback_analysis(index, filename, img_bytes, tipo_mueble=tipo_mueble)
        active_key = (api_key or "").strip() or self.get_api_key()
        if not active_key or not img_bytes:
            return fallback

        try:
            from google.genai import types
            from services.gemini_runtime import (
                build_genai_client,
                call_gemini_fast,
                get_last_vision_meta,
            )

            jpeg_bytes, _w, _h, _hex = _prepare_vision_jpeg(img_bytes, max_dim=1024)
            client = build_genai_client(active_key)
            if client is None:
                return fallback

            vision_prompt = (
                "You are a 3D furniture photogrammetry and materials analyst. "
                "Inspect this single furniture photo carefully and return ONLY a compact valid JSON object "
                "with these exact keys:\n"
                '- "detected_view": one of ["frontal", "3_4_izquierda", "3_4_derecha", '
                '"lateral_izquierdo", "lateral_derecho", "posterior_trasera", "superior_cenital", '
                '"detalle_textura", "detalle_base_patas", "vista_general"]\n'
                '- "furniture_type": concise furniture category in English (e.g. "3-seater upholstered sofa", '
                '"accent armchair", "dining chair", "wooden credenza", "bed frame")\n'
                '- "geometry_summary": 1-2 concise sentences describing exact silhouette, cushion/seat count, '
                'backrest/armrest profile, tufting/seams/stitching, and leg/base shape visible in THIS photo\n'
                '- "texture_and_material": concise exact description of fabric weave, leather/bouclé/linen/velvet '
                'grain, wood grain/finish, or metal finish visible in THIS photo\n'
                '- "exact_colors": exact color tones of upholstery, wood, and legs/base\n'
                '- "is_closeup_detail": boolean (true if macro/close-up of fabric/material/base, false otherwise)\n'
                "Be 100% faithful only to what is physically visible. Do not invent measurements or unseen parts."
            )
            if tipo_mueble:
                vision_prompt += f"\nUser hint for furniture type: {tipo_mueble.strip()}"

            part_img = types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg")
            cfg = types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json",
            )
            resp = call_gemini_fast(
                client=client,
                contents=[part_img, vision_prompt],
                config=cfg,
                api_key=active_key,
                max_wall_seconds=16.0,
            )
            raw_text = getattr(resp, "text", "") or ""
            parsed = _extract_json_dict(raw_text)
            meta = get_last_vision_meta()
            if not parsed:
                return fallback

            role = _normalize_view_role(str(parsed.get("detected_view") or fallback["detected_view"]))
            return {
                "index": index,
                "filename": filename,
                "detected_view": role,
                "view_label_es": VIEW_ROLE_LABELS_ES[role],
                "view_label_en": VIEW_ROLE_LABELS_EN[role],
                "furniture_type": str(parsed.get("furniture_type") or fallback["furniture_type"]).strip(),
                "geometry_summary": str(parsed.get("geometry_summary") or fallback["geometry_summary"]).strip(),
                "texture_and_material": str(parsed.get("texture_and_material") or fallback["texture_and_material"]).strip(),
                "exact_colors": str(parsed.get("exact_colors") or fallback["exact_colors"]).strip(),
                "is_closeup_detail": bool(parsed.get("is_closeup_detail", role in ("detalle_textura", "detalle_base_patas"))),
                "used_ai": bool(meta.get("used_ai", True)),
                "vision_model": str(meta.get("model") or ""),
            }
        except Exception:
            return fallback

    def analyze_all_photos_parallel(
        self,
        photos: List[Tuple[str, bytes]],
        *,
        tipo_mueble: str = "",
        api_key: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Analiza TODAS las fotos en paralelo preservando el índice de carga (Image 1..N)."""
        valid: List[Tuple[int, str, bytes]] = [
            (idx, str(fname or f"foto_{idx}.png"), raw)
            for idx, (fname, raw) in enumerate(photos or [], start=1)
            if raw
        ]
        if not valid:
            return []

        active_key = (api_key or "").strip() or self.get_api_key()
        if len(valid) == 1:
            idx, fname, raw = valid[0]
            return [self.analyze_single_photo(idx, fname, raw, tipo_mueble=tipo_mueble, api_key=active_key)]

        results_by_idx: Dict[int, Dict[str, Any]] = {}
        max_workers = min(6, len(valid))
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
            future_map = {
                ex.submit(
                    self.analyze_single_photo,
                    idx,
                    fname,
                    raw,
                    tipo_mueble=tipo_mueble,
                    api_key=active_key,
                ): idx
                for idx, fname, raw in valid
            }
            for fut in concurrent.futures.as_completed(future_map):
                idx = future_map[fut]
                try:
                    results_by_idx[idx] = fut.result()
                except Exception:
                    orig = next(v for v in valid if v[0] == idx)
                    results_by_idx[idx] = _local_fallback_analysis(idx, orig[1], orig[2], tipo_mueble=tipo_mueble)

        return [results_by_idx[idx] for idx, _fname, _raw in valid]

    def build_video_360_prompts(
        self,
        photos: List[Tuple[str, bytes]],
        *,
        sku_code: str = "",
        tipo_mueble: str = "",
        medidas_texto: str = "",
        custom_notes: str = "",
        api_key: Optional[str] = None,
        precomputed_analyses: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Construye el prompt maestro de Video 360° (para Gemini / Google AI Studio / Gema / Veo)
        y las instrucciones de Gema reutilizables, analizando TODAS las fotos en cualquier orden.
        """
        analyses = (
            list(precomputed_analyses)
            if precomputed_analyses is not None
            else self.analyze_all_photos_parallel(photos, tipo_mueble=tipo_mueble, api_key=api_key)
        )

        clean_sku = (sku_code or "").strip().upper()
        clean_tipo = (tipo_mueble or "").strip()
        clean_medidas = (medidas_texto or "").strip()
        clean_notes = (custom_notes or "").strip()

        # Consenso de tipo de mueble independiente del orden
        if clean_tipo:
            subject_name = clean_tipo
        else:
            detected_types = [
                a.get("furniture_type", "").strip()
                for a in analyses
                if a.get("furniture_type", "").strip()
                and a.get("furniture_type", "").strip().lower() != "furniture piece"
            ]
            subject_name = detected_types[0] if detected_types else "furniture piece"

        # Orden canónico lógico por rol visual (para síntesis 3D determinista sin importar el orden de carga)
        priority_map = {role: pos for pos, role in enumerate(_CANONICAL_ROLE_PRIORITY)}
        canonical_sorted = sorted(
            analyses,
            key=lambda a: (priority_map.get(a.get("detected_view", "vista_general"), 99), int(a.get("index", 0))),
        )

        # Mapa completo de TODAS las fotos (sin importar el orden en que el usuario las adjunte)
        ref_map_lines: List[str] = []
        for a in canonical_sorted:
            idx = a.get("index", 1)
            fname = a.get("filename", f"foto_{idx}")
            role_en = a.get("view_label_en", "Furniture reference")
            geom = a.get("geometry_summary", "").strip()
            tex = a.get("texture_and_material", "").strip()
            col = a.get("exact_colors", "").strip()
            ref_map_lines.append(
                f"  - Photo #{idx} ({fname}) -> Detected role: {role_en}. "
                f"Geometry: {geom} | Material & texture: {tex} | Color: {col}"
            )
        ref_map_block = "\n".join(ref_map_lines) if ref_map_lines else "  - Analyze all attached reference photos."

        # Síntesis unificada de geometría, textura y color a partir de TODAS las fotos
        geom_notes = []
        tex_notes = []
        color_notes = []
        seen_g, seen_t, seen_c = set(), set(), set()
        for a in canonical_sorted:
            g = (a.get("geometry_summary") or "").strip()
            t = (a.get("texture_and_material") or "").strip()
            c = (a.get("exact_colors") or "").strip()
            if g and g.lower() not in seen_g:
                seen_g.add(g.lower())
                geom_notes.append(g)
            if t and t.lower() not in seen_t:
                seen_t.add(t.lower())
                tex_notes.append(t)
            if c and c.lower() not in seen_c:
                seen_c.add(c.lower())
                color_notes.append(c)

        detected_roles = {a.get("detected_view") for a in analyses}
        missing_rear = "posterior_trasera" not in detected_roles
        rear_continuity_note = (
            "If the rear/back panel is not shown directly in the photos, continue the exact same upholstery/wood "
            "finish cleanly and symmetrically across the back with zero invented decorations or mismatched materials."
            if missing_rear
            else "Match the exact rear/back panel structure and upholstery/wood finish shown in the rear reference photo."
        )

        # Bloque OPCIONAL de SKU y Medidas: SOLO se incluye si el usuario proporcionó medidas (o SKU)
        dimensions_block = ""
        if clean_medidas:
            sku_tag = f" (SKU: {clean_sku})" if clean_sku else ""
            dimensions_block = (
                f"\nEXACT PHYSICAL DIMENSIONS & 1:1 PROPORTIONS{sku_tag}:\n"
                f"- Real physical dimensions: {clean_medidas}.\n"
                f"- Enforce these exact 1:1 width-to-depth-to-height proportions throughout all 360 degrees of rotation.\n"
                f"- Do NOT display floating numbers, arrows, labels, or watermarks on screen; use these dimensions strictly to preserve accurate 3D scale and proportions.\n"
            )
        elif clean_sku:
            dimensions_block = (
                f"\nPRODUCT REFERENCE:\n"
                f"- Product SKU: {clean_sku} (do NOT display SKU text or watermarks in the video; no physical dimensions were specified — preserve the exact visual proportions from the reference photos).\n"
            )

        notes_block = f"\nADDITIONAL USER SPECIFICATIONS:\n- {clean_notes}\n" if clean_notes else ""

        photo_count = len(analyses)
        video_prompt = (
            f"ULTRA-HIGH-QUALITY 360° COMMERCIAL PRODUCT TURNTABLE VIDEO — {subject_name.upper()}\n"
            f"(Compatible with Gemini / Google AI Studio / Gem / Veo)\n\n"
            f"ORDER-INDEPENDENT MULTI-PHOTO 3D RECONSTRUCTION ({photo_count} REFERENCE PHOTO(S)):\n"
            f"- ALL {photo_count} attached photos belong to the EXACT SAME single {subject_name}.\n"
            f"- ORDER DOES NOT MATTER: The photos may be uploaded in ANY arbitrary order. NEVER assume the first image is the front view. Visually inspect EVERY attached photo, identify each photo's actual angle or close-up detail role, and fuse ALL {photo_count} photos into ONE 100% physically consistent 3D furniture model before generating motion.\n"
            f"{ref_map_block}\n\n"
            f"UNIFIED 3D GEOMETRY & MATERIAL LOCK (ZERO MORPHING / ZERO DRIFT):\n"
            f"- Geometry synthesis: {' '.join(geom_notes[:4])}\n"
            f"- Texture & materials synthesis: {' '.join(tex_notes[:4])}\n"
            f"- Exact color lock: {' '.join(color_notes[:3])}\n"
            f"- {rear_continuity_note}\n"
            f"- STRICT GEOMETRY PRESERVATION: Keep the exact silhouette, cushion count, seams, stitching, piping, tufting, armrest curvature, backrest profile, and exact leg/base shape locked 100% identically across every single frame of the 360° rotation. Zero warping, zero morphing, zero melting, zero vanishing or extra legs/cushions.\n"
            f"- STRICT TEXTURE & COLOR PRESERVATION: Maintain the exact real-world fabric weave, thread scale, leather/wood grain, sheen, and true color tone from ALL reference photos with zero texture swimming, zero flickering, and zero color shift.\n"
            f"{dimensions_block}"
            f"{notes_block}\n"
            f"STUDIO STAGE — WHITE TURNTABLE BASE ON PURE WHITE BACKGROUND:\n"
            f"- Rotating Base: Place the entire {subject_name} squarely centered on a sleek, minimalist pure white circular studio turntable base / white pedestal plinth (#FFFFFF matte-satin architectural white finish with a subtle crisp bevel edge) that rotates smoothly together with the furniture.\n"
            f"- Background: Infinite seamless pure solid white studio cyclorama background (#FFFFFF, RGB 255,255,255) behind and around the white turntable base. Zero walls, zero floor seams, zero props, zero clutter, zero studio equipment visible.\n"
            f"- Lighting: Soft, even, high-CRI diffused commercial studio lighting from overhead softboxes and balanced fill lights that reveal true fabric texture and wood grain cleanly without harsh dark shadows or color cast.\n\n"
            f"CAMERA, MOTION & QUALITY:\n"
            f"- Motion: One complete, continuous, ultra-smooth 360-degree clockwise rotation (0° -> 90° -> 180° -> 270° -> 360°) at a steady, slow luxury showroom pace showing the front, left side, rear/back, right side, and returning smoothly to the opening hero angle.\n"
            f"- Camera: Fixed locked-off tripod camera at natural eye-level commercial height (~10-15° slight downward hero angle), 50mm-85mm undistorted architectural lens, furniture fully centered in frame with generous pure white breathing margin on all sides so NO part of the furniture or white base is ever cropped during the full 360° turn.\n"
            f"- Quality: Crisp 4K ultra-high-definition commercial product video, 24-30 fps fluid motion, razor-sharp focus across the entire piece, zero motion blur, zero flicker, zero text, zero watermarks, zero cuts or transitions."
        ).strip()

        gem_instructions = (
            "ROL: Director de Video Comercial 360° de Muebles de Alta Calidad (Gemini / Google AI Studio / Veo).\n\n"
            "REGLAS OBLIGATORIAS EN CADA GENERACIÓN:\n"
            "1. ANÁLISIS TOTAL E INDEPENDIENTE DEL ORDEN: Analiza SIEMPRE TODAS las fotos que adjunte el usuario, "
            "sin importar cuántas suba ni en qué orden las coloque. NUNCA asumas que la primera foto es la frontal; "
            "identifica visualmente el ángulo o detalle de cada foto (frontal, 3/4, laterales, espalda, superior, "
            "acercamiento de tela/madera) y sintetiza un solo mueble 3D 100% coherente.\n"
            "2. GIRO 360° COMPLETO EN ALTA CALIDAD: Genera un video de estudio comercial 4K de una rotación continua, "
            "lenta y totalmente fluida de 360° completos del mueble entero, con cámara fija en tripié sin cortes ni recortes.\n"
            "3. BASE BLANCA + FONDO BLANCO PURO: El mueble debe girar centrado sobre una base/plataforma giratoria "
            "circular blanca minimalista (#FFFFFF) dentro de un estudio ciclorama infinito de fondo blanco puro (#FFFFFF, "
            "RGB 255,255,255), iluminación de estudio suave y uniforme, sin objetos extra ni distracciones.\n"
            "4. BLOQUEO ESTRICTO DE GEOMETRÍA, TEXTURA Y COLOR: Respeta al 100% la silueta exacta, cantidad de cojines, "
            "costuras, brazos, respaldo, patas/base, veta de madera, tejido de tela y color real de las fotos durante todo "
            "el giro 360°. Cero deformaciones, cero morphing, cero cambios de textura o tono.\n"
            "5. SKU Y MEDIDAS OPCIONALES: Si el usuario entrega medidas o SKU, respeta exactamente esas proporciones "
            "físicas 1:1 (sin imprimir texto flotante en el video). Si el usuario NO entrega medidas, NO las agregues "
            "ni inventes dimensiones."
        )

        used_ai_any = any(bool(a.get("used_ai")) for a in analyses)
        vision_model = next((str(a.get("vision_model") or "") for a in analyses if a.get("vision_model")), "")

        return {
            "video_prompt": video_prompt,
            "gem_instructions": gem_instructions,
            "photo_analyses": analyses,
            "photo_count": photo_count,
            "subject_name": subject_name,
            "sku_code": clean_sku,
            "medidas_texto": clean_medidas,
            "has_measurements": bool(clean_medidas),
            "used_ai": used_ai_any,
            "vision_model": vision_model,
        }


video_prompt_service = VideoPromptService()
