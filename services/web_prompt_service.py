"""
Servicio de Generación de Paquete Web CREATA (`creatamuebles.com`) — Botón 🌐 Web.

Estándar técnico verificado directamente en `creatamuebles.com` (ej. Portofino silla parota gloss cotton):
  * Tamaño oficial web: 1080 × 1080 px (cuadrado 1:1), fondo blanco puro #FFFFFF (RGB 255,255,255),
    0% sombras (sin sombra de piso, contacto ni reflejo).
  * Bloqueo estricto de geometría, textura y color original (salvo cuando el usuario selecciona
    opcionalmente un cambio de tela y/o madera).
  * Analiza TODAS las fotos del mueble subidas en cualquier orden en 1 sola llamada Vision por lote
    (bajo consumo de RAM, compatible con Render Free 512 MB y celular).
  * Considera SKU y medidas (desde Google Sheets o manuales) en proporciones 1:1, Isométrico (#7)
    y Descripción Web (#10).
  * Genera exactamente los 10 entregables web:
      1. Foto frontal (1080x1080 #FFFFFF)
      2. Foto 3/4 mirando a la derecha viendo el mueble de frente (1080x1080 #FFFFFF)
      3. Foto lateral (1080x1080 #FFFFFF)
      4. Foto 3/4 posterior mirando a la derecha (1080x1080 #FFFFFF)
      5. Foto trasera (1080x1080 #FFFFFF)
      6. Foto desde arriba / cenital (1080x1080 #FFFFFF)
      7. Foto isométrico estilo creatamuebles.com con cotas exactas (analizando todas las fotos)
      8. Foto en un ambiente bonito editorial (1080x1080)
      9. Foto del ambiente estilo página web creatamuebles.com (sin repetir el ambiente #8)
     10. Descripción del mueble lista para publicar con el estilo exacto de creatamuebles.com
"""

from __future__ import annotations

import gc
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from services.video_prompt_service import (
    _CANONICAL_ROLE_PRIORITY,
    _VISION_MAX_DIM,
    _extract_json_dict,
    _local_fallback_analysis,
    _prepare_vision_jpeg,
    video_prompt_service,
)


WEB_TARGET_PX = 1080
WEB_SIZE_LABEL = f"{WEB_TARGET_PX} x {WEB_TARGET_PX} px (1:1 square)"

WEB_ITEMS_SPEC: List[Tuple[int, str, str]] = [
    (1, "frontal", "1. Foto frontal"),
    (2, "tres_cuartos_derecha", "2. Foto 3/4 derecha (visto de frente)"),
    (3, "lateral", "3. Foto lateral"),
    (4, "tres_cuartos_posterior_derecha", "4. 3/4 posterior derecha"),
    (5, "trasera", "5. Foto trasera"),
    (6, "superior", "6. Foto desde arriba"),
    (7, "isometrico", "7. Isométrico con medidas"),
    (8, "ambiente_editorial", "8. Ambiente bonito (editorial)"),
    (9, "ambiente_web_creata", "9. Ambiente estilo web CREATA (distinto al #8)"),
    (10, "descripcion_web", "10. Descripción web CREATA"),
]


def _parse_dimensions_cm(medidas_texto: str) -> Dict[str, str]:
    """Extrae ancho/frente, fondo/profundidad y alto en cm desde texto libre (ej. '59x53x90', '59 cm frente x 53 cm fondo x 90 cm alto')."""
    txt = (medidas_texto or "").strip()
    if not txt:
        return {}
    out: Dict[str, str] = {}

    patterns = {
        "ancho": r"(?:ancho|frente|largo|width)\s*[:=]?\s*(\d+(?:[.,]\d+)?)",
        "fondo": r"(?:fondo|profundidad|prof|depth)\s*[:=]?\s*(\d+(?:[.,]\d+)?)",
        "alto": r"(?:alto|altura|height)\s*[:=]?\s*(\d+(?:[.,]\d+)?)",
    }
    for key, pat in patterns.items():
        m = re.search(pat, txt, flags=re.IGNORECASE)
        if m:
            out[key] = m.group(1).replace(",", ".")

    if len(out) < 3:
        nums = re.findall(r"\d+(?:[.,]\d+)?", txt)
        if len(nums) >= 3:
            out.setdefault("ancho", nums[0].replace(",", "."))
            out.setdefault("fondo", nums[1].replace(",", "."))
            out.setdefault("alto", nums[2].replace(",", "."))
        elif len(nums) == 2:
            out.setdefault("ancho", nums[0].replace(",", "."))
            out.setdefault("alto", nums[1].replace(",", "."))

    return out


def _infer_room_pair_for_furniture(subject_name: str) -> Tuple[str, str]:
    """Devuelve 2 ambientes arquitectónicos COMPLETAMENTE DISTINTOS para foto #8 y foto #9 (nunca repetidos)."""
    s = (subject_name or "").lower()
    if any(k in s for k in ("silla", "chair", "comedor", "dining", "banco", "stool")):
        env_8 = (
            "Sunlit architectural dining room in warm Mediterranean-contemporary style: honed travertine dining table edge, "
            "warm plaster ivory walls, pale oak wide-plank floor, sculptural ceramic vessel with olive branches, "
            "soft morning sunlight streaming from side floor-to-ceiling windows, calm high-end editorial magazine composition."
        )
        env_9 = (
            "Signature CREATA Muebles coastal-contemporary showroom corner (Cancún / Riviera Maya aesthetic — COMPLETELY DIFFERENT room from Photo #8): "
            "warm textured architectural concrete/microcement wall in soft greige, polished microcement floor with a flat-woven natural sand/cream jute-wool rug, "
            "sheer floor-length beige linen curtains casting diagonal afternoon window light bars on the floor, minimalist abstract textured beige canvas on the wall, "
            "and a subtle side console with a matte ceramic lamp and small tropical green plant."
        )
        return env_8, env_9
    if any(k in s for k in ("cama", "cabecera", "buro", "buró", "recamara", "recámara", "bed", "nightstand")):
        env_8 = (
            "Serene luxury contemporary master bedroom with layered crisp ivory and warm taupe organic linen bedding, "
            "fluted warm oak accent wall, travertine bedside lamp, soft diffused morning daylight and calm resort elegance."
        )
        env_9 = (
            "Signature CREATA Muebles coastal-modern bedroom vignette (COMPLETELY DIFFERENT room from Photo #8): "
            "smooth warm sand-colored stucco/microcement wall, natural stone-tile floor with a textured cream wool rug, "
            "flowing beige linen drapes with crisp sunlit window shadows, minimalist monochrome beige artwork, and understated ceramic decor."
        )
        return env_8, env_9
    if any(k in s for k in ("mesa", "table", "credenza", "bufetera", "tv", "entretenimiento", "escritorio", "desk")):
        env_8 = (
            "Refined modern architectural living-dining gallery with warm limestone flooring, subtle timber ceiling slats, "
            "curated art book and travertine sculptural bowl, soft directional natural daylight from a courtyard window."
        )
        env_9 = (
            "Signature CREATA Muebles coastal-contemporary living vignette (COMPLETELY DIFFERENT room from Photo #8): "
            "warm light-greige architectural microcement wall, pale oak floor with a plush cream bouclé/wool rug, "
            "tall indoor bird-of-paradise plant in a stone planter, minimalist ceramic vase with dried pampas on a warm neutral surface, "
            "and soft balanced showroom daylight."
        )
        return env_8, env_9
    # Default: sofá, sillón, loveseat, etc.
    env_8 = (
        "Bright editorial contemporary living room with warm white limewash walls, pale European oak herringbone floor, "
        "low travertine coffee table with minimal art books, tall olive tree in a terracotta-beige planter, "
        "and crisp morning natural light through architectural windows."
    )
    env_9 = (
        "Signature CREATA Muebles coastal-contemporary lounge scene (COMPLETELY DIFFERENT room from Photo #8): "
        "warm architectural microcement wall in light greige, smooth concrete floor topped with a woven beige-sand area rug, "
        "soft beige linen curtains on the left casting gentle angled sunlight across the rug, minimalist textured beige wall art, "
        "and a low dark-wood side console with a warm-glow matte ceramic table lamp and compact green foliage."
    )
    return env_8, env_9


def _build_creata_web_description_local(
    *,
    subject_name: str,
    fabric_label: str = "",
    wood_label: str = "",
    materials_summary: str = "",
    sku_code: str = "",
    medidas_texto: str = "",
) -> str:
    """Genera una descripción editorial en español 100% fiel al tono real de creatamuebles.com."""
    name = (subject_name or "Mueble CREATA").strip()
    s_lower = name.lower()
    if any(s_lower.startswith(p) for p in ("silla", "mesa", "cama", "cabecera", "credenza", "bufetera", "sala", "banca")):
        article = "La"
    else:
        article = "El"

    mat_parts: List[str] = []
    if fabric_label:
        mat_parts.append(f"su tapizado en tela {fabric_label} aporta suavidad visual y calidez al tacto")
    if wood_label:
        mat_parts.append(f"su estructura en madera {wood_label} resalta la veta natural y una elegancia artesanal duradera")

    if mat_parts:
        first_cap = mat_parts[0][:1].upper() + mat_parts[0][1:]
        materials_sentence = (
            f"{first_cap}, mientras {mat_parts[1]}." if len(mat_parts) == 2 else f"{first_cap}."
        )
    elif materials_summary and "exact original" not in materials_summary.lower():
        materials_sentence = (
            "Sus acabados cuidadosamente seleccionados y materiales de alta calidad aportan calidez, "
            "textura natural y una presencia sólida pensada para el uso diario."
        )
    else:
        materials_sentence = (
            "Su combinación de materiales nobles y acabados cuidados aporta calidez, resistencia y un carácter "
            "artesanal que eleva la estética de cualquier ambiente."
        )

    desc = (
        f"{article} {name} fusiona diseño contemporáneo, líneas limpias y confort orgánico. "
        f"{materials_sentence} "
        f"Inspirado en el estilo costero moderno y el interiorismo atemporal, es una pieza versátil ideal para crear "
        f"espacios sofisticados, armónicos y llenos de personalidad."
    )

    extra_lines: List[str] = []
    if medidas_texto:
        extra_lines.append(f"Medidas: {medidas_texto}.")
    if sku_code:
        extra_lines.append(f"SKU: {sku_code}.")
    if extra_lines:
        desc += "\n\n" + " ".join(extra_lines)
    return desc


class WebPromptService:
    """Motor de generación de los 10 entregables del botón 🌐 Web para creatamuebles.com."""

    def get_api_key(self, custom_key: Optional[str] = None) -> str:
        from services.ai_prompt_service_v8 import ai_prompt_service_v8

        return ai_prompt_service_v8.get_api_key(custom_key=custom_key)

    def _generate_creata_web_description_ai(
        self,
        *,
        subject_name: str,
        analyses: List[Dict[str, Any]],
        fabric_label: str = "",
        wood_label: str = "",
        sku_code: str = "",
        medidas_texto: str = "",
        custom_notes: str = "",
        api_key: str = "",
    ) -> str:
        """Redacta la descripción #10 con el tono exacto de creatamuebles.com usando Gemini (con fallback local)."""
        materials_summary = " ".join(
            a.get("texture_and_material", "") for a in analyses if a.get("texture_and_material")
        ).strip()
        fallback = _build_creata_web_description_local(
            subject_name=subject_name,
            fabric_label=fabric_label,
            wood_label=wood_label,
            materials_summary=materials_summary,
            sku_code=sku_code,
            medidas_texto=medidas_texto,
        )
        if not api_key:
            return fallback

        try:
            from google.genai import types
            from services.gemini_runtime import build_genai_client, call_gemini_fast

            client = build_genai_client(api_key)
            if client is None:
                return fallback

            geom_ctx = "; ".join(a.get("geometry_summary", "") for a in analyses[:4] if a.get("geometry_summary"))
            tex_ctx = "; ".join(a.get("texture_and_material", "") for a in analyses[:4] if a.get("texture_and_material"))
            col_ctx = "; ".join(a.get("exact_colors", "") for a in analyses[:3] if a.get("exact_colors"))

            prompt = (
                "Eres el redactor oficial de fichas de producto de creatamuebles.com (CREATA Muebles, Cancún / Riviera Maya).\n"
                "Redacta UNA descripción editorial en español que coincida EXACTAMENTE con el estilo real de creatamuebles.com.\n\n"
                "EJEMPLOS REALES DE CREATAMUEBLES.COM (imita exactamente este tono, ritmo y longitud de 3 a 4 oraciones, ~45-65 palabras):\n"
                '1) "El sillón ocasional Portofino fusiona diseño contemporáneo y confort orgánico. Su tapizado en tela texturizada aporta calidez, mientras su base en madera de rosa morada natural evoca elegancia artesanal. Inspirado en el estilo costero moderno, es ideal para crear espacios sofisticados y atemporales."\n'
                '2) "La silla Giara es una pieza que equilibra suavidad visual y diseño contemporáneo, pensada para elevar la estética de cualquier espacio. Su silueta envolvente y proporciones armónicas crean una sensación de confort inmediato, convirtiéndola en un elemento clave dentro de ambientes sofisticados."\n\n'
                f"DATOS DEL PRODUCTO:\n"
                f"- Nombre / Tipo: {subject_name}\n"
                f"- Geometría observada: {geom_ctx or 'según fotos'}\n"
                f"- Materiales / Texturas observadas: {tex_ctx or 'según fotos'}\n"
                f"- Colores observados: {col_ctx or 'según fotos'}\n"
                + (f"- Cambio de tela solicitado: {fabric_label}\n" if fabric_label else "")
                + (f"- Cambio de madera solicitado: {wood_label}\n" if wood_label else "")
                + (f"- Medidas reales: {medidas_texto}\n" if medidas_texto else "")
                + (f"- SKU: {sku_code}\n" if sku_code else "")
                + (f"- Notas del usuario: {custom_notes}\n" if custom_notes else "")
                + "\nREGLAS:\n"
                "- Devuelve SOLO el párrafo editorial en español (3 a 4 oraciones, sin encabezados, sin viñetas, sin emojis, sin comillas).\n"
                "- NO inventes medidas, materiales ni maderas que no correspondan a los datos.\n"
                "- Si se proporcionaron medidas o SKU, agrega al final en una línea aparte: 'Medidas: ...' y/o 'SKU: ...'. Si NO se proporcionaron, NO los menciones."
            )
            cfg = types.GenerateContentConfig(temperature=0.35)
            resp = call_gemini_fast(
                client=client,
                contents=[prompt],
                config=cfg,
                api_key=api_key,
                max_wall_seconds=12.0,
            )
            txt = (getattr(resp, "text", "") or "").strip().strip('"').strip("'")
            return txt if len(txt) >= 40 else fallback
        except Exception:
            return fallback

    def build_web_pack(
        self,
        photos: List[Tuple[str, bytes]],
        *,
        sku_code: str = "",
        tipo_mueble: str = "",
        medidas_texto: str = "",
        fabric_label: str = "",
        fabric_filename: str = "",
        fabric_bytes: Optional[bytes] = None,
        wood_label: str = "",
        wood_filename: str = "",
        wood_bytes: Optional[bytes] = None,
        custom_notes: str = "",
        api_key: Optional[str] = None,
        precomputed_analyses: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Analiza todas las fotos del mueble (sin importar el orden) + opcional cambio de tela/madera + SKU/medidas
        y genera los 10 entregables exactos para `creatamuebles.com` (1080 × 1080 px).
        """
        active_key = (api_key or "").strip() or ("" if api_key == "" else self.get_api_key())
        analyses = (
            list(precomputed_analyses)
            if precomputed_analyses is not None
            else video_prompt_service.analyze_all_photos_parallel(
                photos,
                tipo_mueble=tipo_mueble,
                api_key=active_key,
            )
        )

        clean_sku = (sku_code or "").strip().upper()
        clean_tipo = (tipo_mueble or "").strip()
        clean_medidas = (medidas_texto or "").strip()
        clean_fabric = (fabric_label or "").strip()
        clean_wood = (wood_label or "").strip()
        clean_notes = (custom_notes or "").strip()
        has_fabric = bool(clean_fabric or fabric_bytes)
        has_wood = bool(clean_wood or wood_bytes)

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

        priority_map = {role: pos for pos, role in enumerate(_CANONICAL_ROLE_PRIORITY)}
        canonical_sorted = sorted(
            analyses,
            key=lambda a: (priority_map.get(a.get("detected_view", "vista_general"), 99), int(a.get("index", 0))),
        )

        photo_count = len(analyses)
        ref_lines: List[str] = []
        for a in canonical_sorted:
            idx = a.get("index", 1)
            fname = a.get("filename", f"foto_{idx}")
            role_en = a.get("view_label_en", "Furniture view")
            geom = (a.get("geometry_summary") or "").strip()
            tex = (a.get("texture_and_material") or "").strip()
            col = (a.get("exact_colors") or "").strip()
            ref_lines.append(
                f"  - Photo #{idx} ({fname}) [{role_en}]: Geometry: {geom} | Material: {tex} | Color: {col}"
            )
        ref_map_text = "\n".join(ref_lines) if ref_lines else "  - Use all attached furniture photos."

        # Cláusula de materiales: bloqueo 100% original vs cambio opcional de tela/madera
        material_clauses: List[str] = []
        attach_slots: List[str] = [f"Fotos del mueble ({photo_count} foto(s) en cualquier orden)"]
        if has_fabric:
            f_ref = fabric_filename or clean_fabric or "Muestra de tela"
            attach_slots.append(f"Muestra de TELA: {f_ref}")
            material_clauses.append(
                f"OPTIONAL FABRIC REPLACEMENT ACTIVE ({clean_fabric or f_ref}): Re-upholster 100% UNIFORMLY across "
                "THE ENTIRE UPHOLSTERED SHELL (EL CASCO COMPLETO: outer/inner backrest, armrests, side panels, base/apron) "
                "AND ALL cushions using the attached fabric swatch. Apply true 1:1 physical micro-scale (~97% reduction "
                "from macro swatch to real furniture distance) with 0% tone shift. STRICTLY PROTECT all wood/metal legs, "
                "frames, and exposed bases (NEVER tint wood/metal with fabric). NEVER leave tiled fabric swatch in the background."
            )
        if has_wood:
            w_ref = wood_filename or clean_wood or "Muestra de madera"
            attach_slots.append(f"Muestra de MADERA: {w_ref}")
            material_clauses.append(
                f"OPTIONAL WOOD REPLACEMENT ACTIVE ({clean_wood or w_ref}): Apply the exact wood species, natural grain "
                "direction, tone, and satin/matte finish from the attached wood swatch uniformly to ALL wooden parts "
                "(legs, frame, arms, base, surfaces). STRICTLY PROTECT all upholstered fabric/leather parts with zero color bleed."
            )
        if not has_fabric and not has_wood:
            material_clauses.append(
                "STRICT ORIGINAL PRESERVATION (ZERO MODIFICATIONS): Keep 100% of the original furniture geometry, "
                "silhouette, cushion count, seams, stitching, legs/frame, upholstery fabric weave, wood grain, and exact color "
                "from ALL uploaded photos. ZERO texture alteration, ZERO color shift, ZERO structural redesign."
            )
        material_lock_block = "\n- ".join(material_clauses)

        # Cláusula de SKU y medidas (solo si se proporcionaron)
        parsed_dims = _parse_dimensions_cm(clean_medidas)
        if clean_medidas:
            sku_tag = f" | SKU: {clean_sku}" if clean_sku else ""
            dims_clause_studio = (
                f"EXACT 1:1 PHYSICAL PROPORTIONS ({clean_medidas}{sku_tag}): Enforce exact width-to-depth-to-height proportions "
                "matching these measurements. Do NOT print floating numbers, text, or watermarks on studio or ambient photos."
            )
            dim_parts_iso = []
            if parsed_dims.get("alto"):
                dim_parts_iso.append(f"Left vertical double-headed arrow labeled ONLY \"{parsed_dims['alto']}\"")
            if parsed_dims.get("fondo"):
                dim_parts_iso.append(f"Bottom-left diagonal depth double-headed arrow labeled ONLY \"{parsed_dims['fondo']}\"")
            if parsed_dims.get("ancho"):
                dim_parts_iso.append(f"Bottom-right diagonal width/length double-headed arrow labeled ONLY \"{parsed_dims['ancho']}\"")
            iso_dims_text = (
                "; ".join(dim_parts_iso)
                if dim_parts_iso
                else f"3 thin double-headed black arrows labeled with plain numeric-only values from ({clean_medidas})"
            )
        elif clean_sku:
            dims_clause_studio = (
                f"PRODUCT SKU: {clean_sku} (preserve exact visual proportions from the reference photos; do NOT display SKU text on photos)."
            )
            iso_dims_text = (
                f"No numerical dimensions were provided for SKU {clean_sku} — draw ONLY the clean black-and-white isometric line art with ZERO invented numbers or dimension arrows."
            )
        else:
            dims_clause_studio = (
                "Preserve 100% of the exact visual proportions from the reference photos (no custom measurements specified; do NOT invent numbers)."
            )
            iso_dims_text = (
                "No numerical dimensions were provided — draw ONLY the clean black-and-white isometric line art with ZERO invented numbers or dimension arrows."
            )

        notes_line = f"\n- EXTRA USER NOTES: {clean_notes}" if clean_notes else ""

        common_header = (
            f"CREATA MUEBLES WEB STANDARD (creatamuebles.com) — {subject_name.upper()}\n"
            f"- OUTPUT FORMAT: Exact {WEB_SIZE_LABEL}, crisp high-resolution commercial e-commerce photography.\n"
            f"- MULTI-PHOTO SYNTHESIS ({photo_count} photo(s), ANY upload order — never assume Photo #1 is the front):\n"
            f"{ref_map_text}\n"
            f"- {material_lock_block}\n"
            f"- {dims_clause_studio}{notes_line}"
        )

        white_bg_rule = (
            f"PURE WHITE WEB STUDIO BACKGROUND: Solid pure digital white #FFFFFF (RGB 255,255,255) across 100% of the background, "
            f"0% ground shadow, 0% contact shadow, 0% floor reflection, clean centered framing occupying ~82-88% of the {WEB_SIZE_LABEL} canvas with balanced white margins."
        )

        env_8_desc, env_9_desc = _infer_room_pair_for_furniture(subject_name)

        prompts_by_id: List[Dict[str, Any]] = [
            {
                "num": 1,
                "id": "frontal",
                "title": "1. Foto frontal",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"VIEW 1 — STRAIGHT-ON FRONT VIEW (0°):\n"
                    f"- Camera: Locked straight-on front elevation (0° horizontal rotation), natural eye-level furniture height, 85mm architectural studio lens with zero distortion.\n"
                    f"- Subject orientation: Furniture centered symmetrically facing directly forward toward the camera.\n"
                    f"- {white_bg_rule}"
                ),
            },
            {
                "num": 2,
                "id": "tres_cuartos_derecha",
                "title": "2. Foto 3/4 derecha (visto de frente)",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"VIEW 2 — HERO 3/4 FRONT VIEW FACING RIGHT (VIEWING THE FURNITURE FROM THE FRONT):\n"
                    f"- Exact orientation: Looking at the furniture from the front, rotate the piece 35°–42° so its front face and seat/front facade clearly point toward the RIGHT side of the image frame (viewer's right — matching creatamuebles.com hero product shots like Portofino silla). NEVER face left and NEVER flat front.\n"
                    f"- Camera: Natural commercial hero height (~10° slight downward perspective), 85mm undistorted lens.\n"
                    f"- {white_bg_rule}"
                ),
            },
            {
                "num": 3,
                "id": "lateral",
                "title": "3. Foto lateral",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"VIEW 3 — TRUE SIDE PROFILE VIEW (90°):\n"
                    f"- Camera: Pure 90-degree orthographic side profile at furniture mid-height, 85mm undistorted studio lens.\n"
                    f"- Show exact side silhouette, backrest angle, armrest geometry, seat depth, and leg stance faithfully.\n"
                    f"- {white_bg_rule}"
                ),
            },
            {
                "num": 4,
                "id": "tres_cuartos_posterior_derecha",
                "title": "4. 3/4 posterior derecha",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"VIEW 4 — REAR 3/4 VIEW FACING TOWARD THE RIGHT (135°):\n"
                    f"- Exact orientation: Rear three-quarter perspective showing the full back/espalda AND one side profile of the furniture, angled so the piece points/orients toward the RIGHT side of the frame (viewer's right).\n"
                    f"- Show seamless, clean rear craftsmanship, backrest joinery/upholstery seams, and exact rear leg alignment matching all reference photos.\n"
                    f"- {white_bg_rule}"
                ),
            },
            {
                "num": 5,
                "id": "trasera",
                "title": "5. Foto trasera",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"VIEW 5 — STRAIGHT-ON REAR / BACK VIEW (180°):\n"
                    f"- Camera: Straight-on 180-degree rear elevation at natural furniture mid-height, 85mm undistorted lens.\n"
                    f"- Show the complete back face of the furniture symmetrically with 100% consistent upholstery/wood joinery, seams, and leg structure.\n"
                    f"- {white_bg_rule}"
                ),
            },
            {
                "num": 6,
                "id": "superior",
                "title": "6. Foto desde arriba",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"VIEW 6 — TOP-DOWN / OVERHEAD VIEW (90° ZENITH):\n"
                    f"- Camera: Direct 90-degree overhead top-down view centered squarely above the furniture piece, zero keystone distortion.\n"
                    f"- Clearly show the true top footprint, seat/surface shape, armrest width, and structural symmetry.\n"
                    f"- {white_bg_rule}"
                ),
            },
            {
                "num": 7,
                "id": "isometrico",
                "title": "7. Isométrico con medidas",
                "kind": "image",
                "prompt": (
                    f"CREATA MUEBLES TECHNICAL ISOMETRIC LINE DRAWING — {subject_name.upper()} ({WEB_SIZE_LABEL})\n"
                    f"- MULTI-PHOTO 3D GEOMETRY SYNTHESIS ({photo_count} photo(s), ANY upload order — analyze ALL uploaded photos to reconstruct EVERY structural edge, cushion, seam, slat, armrest, backrest, shelf, and leg with 100% precision):\n"
                    f"{ref_map_text}\n"
                    f"- EXACT VISUAL STYLE (PURE BLACK-AND-WHITE VECTOR CAD ISOMETRIC ILLUSTRATION):\n"
                    f"  * 100% pure solid digital white background #FFFFFF (RGB 255,255,255).\n"
                    f"  * Crisp, clean, uniform thin solid black ink outlines (clean technical vector CAD line art, solid pure white fill inside every surface, hidden back edges removed).\n"
                    f"  * STRICTLY ZERO color, ZERO photorealistic wood/fabric textures, ZERO gray shading, ZERO gradients, ZERO hatching, ZERO floor shadows.\n"
                    f"  * Classic 30-degree isometric 3D projection (elevated 3/4 view showing front, left side, and top simultaneously) centered cleanly with balanced white margins.\n"
                    f"- DIMENSION ARROWS & LABELS (EXACT CREATA TECHNICAL FORMAT):\n"
                    f"  * {iso_dims_text}.\n"
                    f"  * Use thin solid black straight lines with crisp solid black triangular arrowheads at both ends (double-headed arrows) placed neatly parallel to the left vertical edge, bottom-left depth edge, and bottom-right front/width edge.\n"
                    f"  * Write ONLY plain clean black sans-serif numerals next to each arrow (NO 'cm' unit suffix, NO words like 'Alto/Ancho/Fondo', NO title header, NO divider lines, NO thumbnails, NO footer text, NO watermarks).{notes_line}"
                ),
            },
            {
                "num": 8,
                "id": "ambiente_editorial",
                "title": "8. Ambiente bonito (editorial)",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"VIEW 8 — BEAUTIFUL EDITORIAL LIFESTYLE AMBIENT PHOTO ({WEB_SIZE_LABEL}):\n"
                    f"- Place the EXACT furniture piece as the clear hero subject inside this refined architectural environment:\n"
                    f"  {env_8_desc}\n"
                    f"- Lighting & realism: Natural daylight, realistic soft contact shadows and ambient occlusion grounding the furniture naturally on the floor/rug, true-to-life 1:1 physical scale relative to surrounding architecture and decor.\n"
                    f"- STRICT FIDELITY: Zero alteration to the furniture's geometry, upholstery, wood finish, or color. Clean editorial photograph with ZERO text overlays or watermarks."
                ),
            },
            {
                "num": 9,
                "id": "ambiente_web_creata",
                "title": "9. Ambiente estilo web CREATA (distinto al #8)",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"VIEW 9 — CREATAMUEBLES.COM SIGNATURE WEB AMBIENT PHOTO ({WEB_SIZE_LABEL} — DO NOT REPEAT VIEW #8!):\n"
                    f"- ANTI-DUPLICATION MANDATE: This scene MUST be a 100% DIFFERENT room, different wall material, different flooring, different lighting direction, different decor props, and different camera angle from View #8. NEVER reuse View #8's room or framing.\n"
                    f"- SIGNATURE CREATAMUEBLES.COM VISUAL STYLE:\n"
                    f"  {env_9_desc}\n"
                    f"- Lighting & realism: Soft natural coastal sunlight casting clean realistic shadows across the woven rug and floor, faithful 1:1 scale, 100% preservation of the furniture's exact silhouette, fabric weave, wood grain, and color.\n"
                    f"- CREATA WEB FOOTER DETAIL (matching creatamuebles.com product gallery): Subtle semi-transparent neutral pill at bottom-left reading \"IMAGEN DE CARACTER ILUSTRATIVO\" and fine legible disclaimer at bottom-right reading \"*Los colores en las fotografías pueden variar, dependiendo de la iluminación, dispositivo, y ajustes visuales de la pantalla.\""
                ),
            },
        ]

        description_text = self._generate_creata_web_description_ai(
            subject_name=subject_name,
            analyses=analyses,
            fabric_label=clean_fabric,
            wood_label=clean_wood,
            sku_code=clean_sku,
            medidas_texto=clean_medidas,
            custom_notes=clean_notes,
            api_key=active_key,
        )

        prompts_by_id.append(
            {
                "num": 10,
                "id": "descripcion_web",
                "title": "10. Descripción web CREATA",
                "kind": "text",
                "prompt": description_text,
            }
        )

        # Prompt maestro unificado (intenta generar las 9 fotos independientes en 1 solo golpe + descripción lista)
        master_image_lines = [
            f"CREATA MUEBLES — PAQUETE WEB COMPLETO ({WEB_SIZE_LABEL}) — {subject_name.upper()}",
            f"Adjuntos: {' · '.join(attach_slots)}",
            "MANDATORY BATCH-FIRST EXECUTION (ALL 9 PHOTOS IN ONE SHOT): Attempt to generate ALL 9 separate, standalone, full-resolution "
            f"{WEB_SIZE_LABEL} images (Photos 1 through 9 below) in THIS SINGLE RESPONSE right now, PLUS include Description #10. "
            "STRICTLY NO COLLAGE, NO GRID, NO COMPOSITE SHEET — each photo MUST be an independent 1080x1080 image. "
            "ONLY if your platform strictly caps output to 1 image per message, generate Photo 1 right now and automatically deliver "
            "the next sequential photo each time the user replies \"foto\" until all 9 photos are completed.",
            "================================================================",
        ]
        for item in prompts_by_id[:9]:
            master_image_lines.append(f"\n### {item['title'].upper()}\n{item['prompt']}\n")
        master_image_lines.append(
            "================================================================\n"
            "### 10. DESCRIPCIÓN WEB LISTA PARA CREATAMUEBLES.COM:\n"
            f"{description_text}"
        )
        master_prompt = "\n".join(master_image_lines).strip()

        gc.collect()

        used_ai_any = any(bool(a.get("used_ai")) for a in analyses)
        return {
            "items": prompts_by_id,
            "master_prompt": master_prompt,
            "description_web": description_text,
            "photo_analyses": analyses,
            "photo_count": photo_count,
            "subject_name": subject_name,
            "sku_code": clean_sku,
            "medidas_texto": clean_medidas,
            "has_measurements": bool(clean_medidas),
            "has_fabric_change": has_fabric,
            "has_wood_change": has_wood,
            "target_size": WEB_SIZE_LABEL,
            "attach_slots": attach_slots,
            "used_ai": used_ai_any,
        }


web_prompt_service = WebPromptService()
