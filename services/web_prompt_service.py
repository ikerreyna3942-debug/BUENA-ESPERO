"""
Servicio de Generación de Paquete Web CREATA (`creatamuebles.com`) — Botón 🌐 Web.

Estándar técnico verificado directamente en `creatamuebles.com` (ej. Portofino silla parota gloss cotton):
  * Tamaño oficial web: 1080 × 1080 px (cuadrado 1:1), fondo blanco puro #FFFFFF (RGB 255,255,255),
    0% sombras (sin sombra de piso, contacto ni reflejo) en vistas de estudio 1–6.
  * Bloqueo estricto de geometría, textura y color original (salvo cuando el usuario selecciona
    opcionalmente un cambio de tela y/o madera).
  * Analiza TODAS las fotos del mueble subidas en cualquier orden en 1 sola llamada Vision por lote
    (bajo consumo de RAM, compatible con Render Free 512 MB y celular).
  * Considera SKU y medidas (desde Google Sheets o manuales) en proporciones 1:1, Isométrico (#7)
    y Descripción Web.
  * Prompt maestro compacto anti-alucinación (sin repetición de bloques + re-anclaje directo a las
    fotos originales en cada toma 4–8 para evitar deriva visual a partir de la 4ª foto) generando las
    8 fotos de golpe en orden exacto a 1080 × 1080 px:
      1. Foto frontal (1080x1080 #FFFFFF)
      2. Foto lateral (1080x1080 #FFFFFF)
      3. Posición 3/4 mirando a la derecha (1080x1080 #FFFFFF)
      4. Posición posterior 3/4 mirando a la derecha (1080x1080 #FFFFFF)
      5. Foto trasera (1080x1080 #FFFFFF)
      6. Foto desde arriba / cenital (1080x1080 #FFFFFF)
      7. Isométrico técnico blanco y negro estilo CAD con cotas (analizando todas las fotos)
      8. Ambiente lifestyle estilo creatamuebles.com (1080x1080)
  * Más la Descripción web lista para publicar en `creatamuebles.com` en su pestaña dedicada.
"""

from __future__ import annotations

import gc
import re
from typing import Any, Dict, List, Optional, Tuple

from services.video_prompt_service import (
    _CANONICAL_ROLE_PRIORITY,
    video_prompt_service,
)


WEB_TARGET_PX = 1080
WEB_SIZE_LABEL = f"{WEB_TARGET_PX} x {WEB_TARGET_PX} px (1:1 square)"

WEB_ITEMS_SPEC: List[Tuple[int, str, str]] = [
    (1, "frontal", "1. Foto frontal"),
    (2, "lateral", "2. Foto lateral"),
    (3, "tres_cuartos_derecha", "3. Posición 3/4 mirando a la derecha"),
    (4, "tres_cuartos_posterior_derecha", "4. Posición posterior 3/4 mirando a la derecha"),
    (5, "trasera", "5. Foto trasera"),
    (6, "superior", "6. Foto desde arriba"),
    (7, "isometrico", "7. Isométrico con medidas"),
    (8, "ambiente_web", "8. Ambiente"),
    (9, "descripcion_web", "Descripción web CREATA"),
]


def _clean_dim_value(val: Any) -> str:
    raw = str(val or "").strip()
    if not raw or raw.upper() in {"N/A", "NA", "NONE", "N/D", "-", "0"}:
        return ""
    m = re.search(r"\d+(?:[.,]\d+)?", raw)
    return m.group(0).replace(",", ".") if m else ""


def _parse_dimensions_cm(
    medidas_texto: str,
    *,
    ancho: str = "",
    fondo: str = "",
    alto: str = "",
    diametro: str = "",
) -> Dict[str, str]:
    """Extrae ancho/frente, fondo/profundidad y alto en cm desde campos de Sheets o texto libre (máximo 3 medidas)."""
    out: Dict[str, str] = {}
    c_ancho = _clean_dim_value(ancho)
    c_fondo = _clean_dim_value(fondo)
    c_alto = _clean_dim_value(alto)
    c_diam = _clean_dim_value(diametro)
    if c_diam and not c_ancho:
        c_ancho = c_diam
    if c_diam and not c_fondo:
        c_fondo = c_diam
    if c_ancho:
        out["ancho"] = c_ancho
    if c_fondo:
        out["fondo"] = c_fondo
    if c_alto:
        out["alto"] = c_alto

    txt = (medidas_texto or "").strip()
    if not txt:
        return out

    # Remover "piso al asiento" para no confundir ni exceder las 3 medidas oficiales
    txt_clean = re.sub(
        r"(?:x\s*)?\d+(?:[.,]\d+)?\s*(?:cm|mm|m)?\s*piso\s+al\s+asiento",
        "",
        txt,
        flags=re.IGNORECASE,
    )

    # 1) Patrón etiqueta-antes-del-número (ej. "Ancho: 400", "Fondo: 40.8", "Altura: 55")
    label_first = {
        "ancho": r"(?:ancho|frente|largo|width)\s*[:=]?\s*(\d+(?:[.,]\d+)?)",
        "fondo": r"(?:fondo|profundidad|prof|depth)\s*[:=]?\s*(\d+(?:[.,]\d+)?)",
        "alto": r"(?:altura|alto|height)\s*[:=]?\s*(\d+(?:[.,]\d+)?)",
    }
    for key, pat in label_first.items():
        if key not in out:
            m = re.search(pat, txt_clean, flags=re.IGNORECASE)
            if m:
                out[key] = m.group(1).replace(",", ".")

    # 2) Patrón número-antes-de-la-etiqueta (ej. "73 cm frente x 79 cm fondo x 80 cm alto")
    num_first = {
        "ancho": r"(\d+(?:[.,]\d+)?)\s*(?:cm|mm|m)?\s*(?:de\s+)?(?:frente|ancho|largo|width)\b",
        "fondo": r"(\d+(?:[.,]\d+)?)\s*(?:cm|mm|m)?\s*(?:de\s+)?(?:fondo|profundidad|prof|depth)\b",
        "alto": r"(\d+(?:[.,]\d+)?)\s*(?:cm|mm|m)?\s*(?:de\s+)?(?:altura|alto|height)\b",
    }
    for key, pat in num_first.items():
        if key not in out:
            m = re.search(pat, txt_clean, flags=re.IGNORECASE)
            if m:
                out[key] = m.group(1).replace(",", ".")

    # 3) Diámetro (ej. "D. 120 cm" o "Diámetro: 120")
    if "ancho" not in out or "fondo" not in out:
        m_diam = re.search(r"(?:di[aá]metro|diam|d\.)\s*[:=]?\s*(\d+(?:[.,]\d+)?)", txt_clean, flags=re.IGNORECASE)
        if m_diam:
            dv = m_diam.group(1).replace(",", ".")
            out.setdefault("ancho", dv)
            out.setdefault("fondo", dv)

    # 4) Fallback posicional únicamente si no hubo ninguna etiqueta explícita (ej. "59x53x90 cm")
    if not out:
        nums = re.findall(r"\d+(?:[.,]\d+)?", txt_clean)
        if len(nums) >= 3:
            out["ancho"] = nums[0].replace(",", ".")
            out["fondo"] = nums[1].replace(",", ".")
            out["alto"] = nums[2].replace(",", ".")
        elif len(nums) == 2:
            out["ancho"] = nums[0].replace(",", ".")
            out["alto"] = nums[1].replace(",", ".")
        elif len(nums) == 1:
            out["ancho"] = nums[0].replace(",", ".")

    return out


def build_isometric_prompt_v1(
    *,
    medidas_texto: str = "",
    ancho: str = "",
    fondo: str = "",
    alto: str = "",
    diametro: str = "",
) -> str:
    """Genera el PROMPT ISOMÉTRICO 1 exacto con medidas automáticas (Ancho, Fondo, Altura — máximo 3 medidas)."""
    dims = _parse_dimensions_cm(
        medidas_texto,
        ancho=ancho,
        fondo=fondo,
        alto=alto,
        diametro=diametro,
    )
    medidas_lines: List[str] = []
    if dims.get("ancho"):
        medidas_lines.append(f"Ancho: {dims['ancho']}")
    if dims.get("fondo"):
        medidas_lines.append(f"Fondo: {dims['fondo']}")
    if dims.get("alto"):
        medidas_lines.append(f"Altura: {dims['alto']}")

    medidas_block = (
        "\n".join(medidas_lines)
        if medidas_lines
        else "(Sin medidas capturadas — no inventar números ni flechas)"
    )

    return (
        "Imagen cargada (fotos del producto):\n"
        "*Categoría de muebles para interior y exterior\n"
        "*Son productos autorizados por proveedores\n\n"
        "Creaciones de la Imagen:\n"
        "*Tamaño: 2080x2080\n"
        "*Fondo: Blanco\n\n"
        "Instrucciones para crear del dibujo:\n"
        "*Imágenes ilustrativas de técnicas isométricas, puramente lineales y minimalistas (sin sombras ni texturas)\n"
        "*Posición:\n"
        "*Vista:\n"
        "*Perspectiva: la toma debe de ser desde arriba debe de ser 25% hacia arriba\n"
        "*No generar o crear: No color\n"
        "*Posición: Centrado y con un espacio a cada lado de 30%\n\n"
        "Instrucciones de las medidas:\n"
        "*Altura: Al costado del mueble (siempre al lado izquierdo)\n"
        "*Fondo: Al costado (por la parte de abajo izquierda)\n"
        "*Ancho: Al enfrente del mueble (siempre por la parte de abajo)\n"
        "*No generes o coloques: No colocar más de 3 medidas (únicamente las que te pido)\n\n"
        "Instrucciones de los números:\n"
        "*Tamaño: -90% Menor al tamaño total del dibujo\n"
        "*Posición en las flechas: centrados en las flechas a un costado, arriba o abajo según sea la medida\n"
        "*Posición general: que empiece desde la izquierda a derecha (horizontal)\n"
        "*Color: Negro 1% más negro\n"
        "*Separación: 10 puntos de separación a las flechas\n"
        "*No generes o coloques: Números en medio de las líneas, Texto, Letras\n\n"
        "Instrucciones de las flechas:\n"
        "*Tamaño: desde donde inicia hasta donde acaba el dibujo\n"
        "*Color: Negro\n"
        "*Diseño: de 2 puntas, en el inicio y final (Flecha) sin líneas, mismo grosor que el dibujo\n"
        "*Posición: 5 puntos de separación al dibujo\n"
        "*Dirección: Paralelo al dibujo según sea la medida\n\n"
        "Medidas a colocar:\n"
        f"{medidas_block}"
    )


def _infer_ambient_scene_for_furniture(subject_name: str) -> str:
    """Devuelve un ambiente arquitectónico editorial de alta gama estilo creatamuebles.com acorde al tipo de mueble."""
    s = (subject_name or "").lower()
    if any(k in s for k in ("silla", "chair", "comedor", "dining", "banco", "stool")):
        return (
            "Sunlit coastal-contemporary dining room matching creatamuebles.com aesthetic: warm architectural "
            "microcement/plaster walls in soft warm ivory-greige, natural travertine or oak dining table edge, "
            "pale oak floor with a woven natural sand rug, sheer beige linen curtains casting soft morning daylight, "
            "and minimalist matte ceramic decor."
        )
    if any(k in s for k in ("cama", "cabecera", "buro", "buró", "recamara", "recámara", "bed", "nightstand")):
        return (
            "Serene coastal-contemporary luxury master bedroom matching creatamuebles.com aesthetic: warm sand-greige "
            "textured plaster wall, layered organic ivory and warm taupe linen bedding, natural stone/oak floor with a "
            "cream wool rug, flowing beige linen drapes with soft natural morning sunlight, and understated ceramic lamp."
        )
    if any(k in s for k in ("mesa", "table", "credenza", "bufetera", "tv", "entretenimiento", "escritorio", "desk")):
        return (
            "Refined coastal-contemporary living-dining space matching creatamuebles.com aesthetic: warm light-greige "
            "architectural microcement wall, pale oak flooring with a flat-woven cream rug, curated neutral ceramic vessel "
            "and subtle greenery, illuminated by soft directional natural daylight through sheer linen curtains."
        )
    # Default: sofá, sillón, loveseat, etc.
    return (
        "Bright coastal-contemporary living room matching creatamuebles.com aesthetic: warm light-greige architectural "
        "microcement walls, pale oak floor topped with a textured natural sand/cream woven rug, sheer floor-length beige "
        "linen curtains casting soft natural daylight, low travertine coffee table with minimal art book, and subtle indoor greenery."
    )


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
    """Motor de generación del paquete 🌐 Web para creatamuebles.com (8 fotos anti-alucinación + descripción)."""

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
        """Redacta la descripción web con el tono exacto de creatamuebles.com usando Gemini (con fallback local)."""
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
        ancho: str = "",
        fondo: str = "",
        alto: str = "",
        diametro: str = "",
        fabric_label: str = "",
        fabric_filename: str = "",
        fabric_bytes: Optional[bytes] = None,
        wood_label: str = "",
        wood_filename: str = "",
        wood_bytes: Optional[bytes] = None,
        custom_notes: str = "",
        api_key: Optional[str] = None,
        precomputed_analyses: Optional[List[Dict[str, Any]]] = None,
        app_photo_mode: bool = False,
    ) -> Dict[str, Any]:
        """
        Analiza todas las fotos del mueble (sin importar el orden) + opcional cambio de tela/madera + SKU/medidas
        y genera el paquete exacto de 8 fotos anti-alucinación para `creatamuebles.com` (1080 × 1080 px) + descripción web.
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
            from services.swatch_fidelity import analyze_swatch_exact, format_fabric_fidelity_en

            f_ref = fabric_filename or clean_fabric or "Muestra de tela"
            attach_slots.append(f"Muestra de TELA: {f_ref}")
            f_exact = analyze_swatch_exact(fabric_bytes, material_type="fabric", sample_name=clean_fabric or f_ref)
            f_detail = format_fabric_fidelity_en(f'attached fabric swatch "{f_ref}"', f_exact, clean_fabric or f_ref)
            material_clauses.append(
                f"OPTIONAL FABRIC REPLACEMENT ACTIVE ({clean_fabric or f_ref}): Re-upholster 100% UNIFORMLY across "
                "THE ENTIRE UPHOLSTERED SHELL (EL CASCO COMPLETO: outer/inner backrest, armrests, side panels, base/apron) "
                f"AND ALL cushions. {f_detail} STRICTLY PROTECT all wood/metal legs, frames, and exposed bases "
                "(NEVER tint wood/metal with fabric). NEVER leave tiled fabric swatch in the background."
            )
        else:
            material_clauses.append("NO fabric swatch attached — keep original upholstery fabric & color untouched.")
        if has_wood:
            from services.swatch_fidelity import analyze_swatch_exact, format_wood_fidelity_en

            w_ref = wood_filename or clean_wood or "Muestra de madera"
            attach_slots.append(f"Muestra de MADERA: {w_ref}")
            w_exact = analyze_swatch_exact(wood_bytes, material_type="wood", sample_name=clean_wood or w_ref)
            w_detail = format_wood_fidelity_en(f'attached wood swatch "{w_ref}"', w_exact, clean_wood or w_ref)
            material_clauses.append(
                f"OPTIONAL WOOD REPLACEMENT ACTIVE ({clean_wood or w_ref}): {w_detail} "
                "STRICTLY PROTECT all upholstered fabric/leather parts with zero color bleed."
            )
        else:
            material_clauses.append("NO wood swatch attached — keep original wood/metal legs & base untouched.")
        if not has_fabric and not has_wood:
            material_clauses.append(
                "STRICT ORIGINAL PRESERVATION (ZERO MODIFICATIONS): Keep 100% of the original furniture geometry, "
                "silhouette, cushion count, seams, stitching, legs/frame, upholstery fabric weave, wood grain, and exact color "
                "from ALL uploaded photos. ZERO texture alteration, ZERO color shift, ZERO structural redesign."
            )
        material_lock_block = "\n- ".join(material_clauses)

        # Cláusula de SKU y medidas (solo si se proporcionaron)
        parsed_dims = _parse_dimensions_cm(
            clean_medidas,
            ancho=ancho,
            fondo=fondo,
            alto=alto,
            diametro=diametro,
        )
        isometric_prompt = build_isometric_prompt_v1(
            medidas_texto=clean_medidas,
            ancho=ancho,
            fondo=fondo,
            alto=alto,
            diametro=diametro,
        )
        iso_measures_inline_parts: List[str] = []
        if parsed_dims.get("ancho"):
            iso_measures_inline_parts.append(f"Ancho: {parsed_dims['ancho']}")
        if parsed_dims.get("fondo"):
            iso_measures_inline_parts.append(f"Fondo: {parsed_dims['fondo']}")
        if parsed_dims.get("alto"):
            iso_measures_inline_parts.append(f"Altura: {parsed_dims['alto']}")
        iso_measures_inline = (
            " | ".join(iso_measures_inline_parts)
            if iso_measures_inline_parts
            else "Sin medidas capturadas — no inventar números ni flechas"
        )

        if clean_medidas or iso_measures_inline_parts:
            dims_display = clean_medidas or " x ".join(iso_measures_inline_parts)
            sku_tag = f" | SKU: {clean_sku}" if clean_sku else ""
            dims_clause_studio = (
                f"EXACT 1:1 PHYSICAL PROPORTIONS ({dims_display}{sku_tag}): Enforce exact width-to-depth-to-height proportions "
                "matching these measurements. Do NOT print floating numbers, text, or watermarks on Photos 1–6 or Photo 8."
            )
        elif clean_sku:
            dims_clause_studio = (
                f"PRODUCT SKU: {clean_sku} (preserve exact visual proportions from the reference photos; do NOT display SKU text on photos)."
            )
        else:
            dims_clause_studio = (
                "Preserve 100% of the exact visual proportions from the reference photos (no custom measurements specified; do NOT invent numbers)."
            )

        notes_line = f"\n- EXTRA USER NOTES: {clean_notes}" if clean_notes else ""

        anti_drift_rule = (
            "ANTI-HALLUCINATION & ZERO-DRIFT PROTOCOL (CRITICAL — ESPECIALLY FOR PHOTOS 4, 5, 6, 7, 8):\n"
            "- ALWAYS RE-ANCHOR DIRECTLY TO THE ORIGINAL UPLOADED PHOTOS before generating EACH image. "
            "NEVER copy, chain, or drift from your own previously generated images.\n"
            "- FIXED 3D RIGID OBJECT LAW: Treat the furniture as ONE single immutable physical piece on a calibrated turntable. "
            "Exact count and shape of legs, armrests, cushions, backrest curve, seams, piping, wood grain, fabric weave, and color MUST remain 100% identical from Photo 1 through Photo 8.\n"
            "- ZERO BACK/TOP INVENTION: On rear, rear-3/4, and top views (#4, #5, #6), NEVER invent buttons, tufting, extra struts, frames, or mismatched materials not present in the uploaded photos; keep the back and top cleanly continuous with the real shell."
        )

        common_header = (
            f"CREATA MUEBLES WEB STANDARD (creatamuebles.com) — {subject_name.upper()}\n"
            f"- OUTPUT SIZE (ALL PHOTOS): Exact {WEB_SIZE_LABEL} (official creatamuebles.com web square).\n"
            f"- MULTI-PHOTO SYNTHESIS ({photo_count} photo(s), ANY upload order — never assume Photo #1 is the front):\n"
            f"{ref_map_text}\n"
            f"- {material_lock_block}\n"
            f"- {dims_clause_studio}{notes_line}"
        )

        white_bg_rule = (
            f"PURE WHITE WEB STUDIO BACKGROUND: Solid pure digital white #FFFFFF (RGB 255,255,255) across 100% of the background, "
            f"0% ground shadow, 0% contact shadow, 0% floor reflection, clean centered framing occupying ~82-88% of the {WEB_SIZE_LABEL} canvas with balanced white margins."
        )

        ambient_scene_desc = _infer_ambient_scene_for_furniture(subject_name)

        # Orden exacto solicitado por el usuario (8 fotos a 1080×1080 px + Isométrico PROMPT ISOMÉTRICO 1):
        # 1. Frontal | 2. Lateral | 3. 3/4 derecha | 4. Posterior 3/4 derecha | 5. Trasera | 6. Desde arriba | 7. Isométrico | 8. Ambiente
        prompts_by_id: List[Dict[str, Any]] = [
            {
                "num": 1,
                "id": "frontal",
                "title": "1. Foto frontal",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"PHOTO 1 — STRAIGHT-ON FRONT VIEW (0°):\n"
                    f"- Camera: Locked 0° straight-on front elevation at natural furniture mid-height, 85mm undistorted studio lens.\n"
                    f"- Subject: Furniture centered symmetrically facing directly forward toward the camera.\n"
                    f"- {white_bg_rule}"
                ),
            },
            {
                "num": 2,
                "id": "lateral",
                "title": "2. Foto lateral",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"PHOTO 2 — TRUE SIDE PROFILE VIEW (90°):\n"
                    f"- Camera: Pure 90° orthographic side profile at furniture mid-height, 85mm undistorted studio lens.\n"
                    f"- Show exact side silhouette, backrest angle, armrest profile, seat depth, and leg stance faithfully.\n"
                    f"- {white_bg_rule}"
                ),
            },
            {
                "num": 3,
                "id": "tres_cuartos_derecha",
                "title": "3. Posición 3/4 mirando a la derecha",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"PHOTO 3 — HERO 3/4 FRONT VIEW FACING RIGHT (VIEWING THE FURNITURE FROM THE FRONT, 35°–42°):\n"
                    f"- Exact orientation: Looking at the furniture from the front, rotate the piece 35°–42° so its front face and seat clearly point toward the RIGHT side of the image frame (viewer's right — matching creatamuebles.com hero shots). NEVER face left and NEVER flat front.\n"
                    f"- Camera: Natural commercial hero height (~10° slight downward perspective), 85mm undistorted lens.\n"
                    f"- {white_bg_rule}"
                ),
            },
            {
                "num": 4,
                "id": "tres_cuartos_posterior_derecha",
                "title": "4. Posición posterior 3/4 mirando a la derecha",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"PHOTO 4 — REAR 3/4 VIEW FACING TOWARD THE RIGHT (135°) [RE-ANCHOR TO ORIGINAL UPLOADED PHOTOS — ZERO DRIFT]:\n"
                    f"- Exact orientation: Rear three-quarter perspective showing the full back/espalda AND one side profile of the furniture, angled so the piece points toward the RIGHT side of the frame (viewer's right).\n"
                    f"- Consistency lock: Keep the EXACT same backrest height, cushion/shell seams, wood legs, fabric weave, and color from the original uploads — ZERO invented tufting, buttons, or extra frames.\n"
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
                    f"PHOTO 5 — STRAIGHT-ON REAR / BACK VIEW (180°) [RE-ANCHOR TO ORIGINAL UPLOADED PHOTOS — ZERO DRIFT]:\n"
                    f"- Camera: Straight-on 180° rear elevation at natural furniture mid-height, 85mm undistorted lens.\n"
                    f"- Show the complete back face symmetrically with 100% consistent upholstery/wood joinery, seams, and leg alignment matching the original photos — ZERO invented details.\n"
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
                    f"PHOTO 6 — TOP-DOWN / OVERHEAD VIEW (90° ZENITH) [RE-ANCHOR TO ORIGINAL UPLOADED PHOTOS — ZERO DRIFT]:\n"
                    f"- Camera: Direct 90° overhead top-down view centered squarely above the furniture piece, zero keystone distortion.\n"
                    f"- Show the exact top footprint, seat/surface shape, armrest thickness, and symmetry matching the original photos.\n"
                    f"- {white_bg_rule}"
                ),
            },
            {
                "num": 7,
                "id": "isometrico",
                "title": "7. Isométrico con medidas",
                "kind": "image",
                "prompt": isometric_prompt,
            },
            {
                "num": 8,
                "id": "ambiente_web",
                "title": "8. Ambiente",
                "kind": "image",
                "prompt": (
                    f"{common_header}\n\n"
                    f"PHOTO 8 — CREATAMUEBLES.COM EDITORIAL LIFESTYLE AMBIENT ({WEB_SIZE_LABEL}) [RE-ANCHOR TO ORIGINAL UPLOADED PHOTOS — ZERO DRIFT]:\n"
                    f"- Place the EXACT locked furniture piece as the clear hero subject inside this refined architectural environment:\n"
                    f"  {ambient_scene_desc}\n"
                    f"- Lighting & realism: Soft natural coastal daylight, realistic contact shadows and ambient occlusion grounding the piece naturally on the floor/rug, true 1:1 physical scale relative to surrounding architecture.\n"
                    f"- STRICT FIDELITY: Zero alteration to the furniture's silhouette, cushion count, fabric weave, wood finish, or color. Clean editorial photograph with ZERO watermarks or distorted props."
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
                "num": 9,
                "id": "descripcion_web",
                "title": "Descripción web CREATA",
                "kind": "text",
                "prompt": description_text,
            }
        )

        # Prompt maestro COMPACTO y ANTI-ALUCINACIÓN (1 solo bloque de ADN bloqueado + shotlist concisa 1→8)
        # Evita repetir encabezados 8 veces (reduce ~65% el ruido de contexto) y fuerza re-anclaje directo a
        # las fotos originales antes de cada toma 4–8 para eliminar la alucinación a partir de la 4ª foto.
        master_lines = [
            f"CREATA MUEBLES WEB BATCH — EXACTLY 8 STANDALONE PHOTOS ({WEB_SIZE_LABEL}) — {subject_name.upper()}",
            f"Attached inputs: {' · '.join(attach_slots)}",
            "",
            "EXECUTION MODE (ALL 8 PHOTOS IN ONE SHOT):",
            f"- Generate ALL 8 separate, standalone, full-resolution {WEB_SIZE_LABEL} images (Photos 1 through 8 in exact order below) in THIS SINGLE RESPONSE.",
            "- STRICTLY NO COLLAGE, NO GRID, NO CONTACT SHEET — every photo MUST be its own clean 1080 x 1080 px image (except Photo 7 Isometric 2080x2080 if requested standalone).",
            "- ONLY if your platform enforces a hard limit of 1 image per reply, output Photo 1 now and continue sequentially when the user replies \"foto\" until Photo 8 is finished.",
            "",
            "1) LOCKED 3D PRODUCT DNA (SINGLE SOURCE OF TRUTH — DO NOT ALTER):",
            f"- Multi-photo reference map ({photo_count} photo(s), ANY upload order — never assume Photo #1 is the front):",
            f"{ref_map_text}",
            f"- {material_lock_block}",
            f"- {dims_clause_studio}{notes_line}",
            "",
            f"2) {anti_drift_rule}",
            "",
            "3) SHARED STUDIO RULE FOR PHOTOS 1–6:",
            f"- Exact {WEB_SIZE_LABEL}, solid pure digital white background #FFFFFF (RGB 255,255,255), 0% ground shadow, 0% contact shadow, 0% reflection, 85mm undistorted lens, centered occupying ~82–88% of canvas.",
            "",
            "4) EXACT 8-PHOTO SHOTLIST (GENERATE IN THIS EXACT ORDER 1 → 8):",
            "PHOTO 1 — FRONTAL (0°): Straight-on 0° front elevation, centered symmetrically facing camera. Pure #FFFFFF, 0% shadows, 1080 x 1080 px.",
            "PHOTO 2 — LATERAL (90°): Pure 90° orthographic side profile showing exact backrest angle, armrest depth, seat depth, and leg stance. Pure #FFFFFF, 0% shadows, 1080 x 1080 px.",
            "PHOTO 3 — POSICIÓN 3/4 MIRANDO A LA DERECHA (35°–42°): Looking from the front, rotate piece 35°–42° so front face points toward viewer's RIGHT (never left, never flat front), ~10° slight downward hero angle. Pure #FFFFFF, 0% shadows, 1080 x 1080 px.",
            "PHOTO 4 — POSICIÓN POSTERIOR 3/4 MIRANDO A LA DERECHA (135°) [RE-ANCHOR TO ORIGINAL UPLOADED PHOTOS — 0% DRIFT]: Rear 3/4 view showing full back + side profile angled toward viewer's RIGHT. Keep exact original shell/back/legs/seams with ZERO invented tufting or extra parts. Pure #FFFFFF, 0% shadows, 1080 x 1080 px.",
            "PHOTO 5 — TRASERA (180°) [RE-ANCHOR TO ORIGINAL UPLOADED PHOTOS — 0% DRIFT]: Straight-on 180° symmetrical back view with 100% consistent continuous back finish, seams, and leg alignment. Pure #FFFFFF, 0% shadows, 1080 x 1080 px.",
            "PHOTO 6 — DESDE ARRIBA (90° ZENITH) [RE-ANCHOR TO ORIGINAL UPLOADED PHOTOS — 0% DRIFT]: Direct 90° overhead top-down view centered squarely above the piece, zero keystone distortion, exact top footprint. Pure #FFFFFF, 0% shadows, 1080 x 1080 px.",
            f"PHOTO 7 — ISOMÉTRICO (PROMPT ISOMÉTRICO 1) [RE-ANCHOR TO ALL {photo_count} ORIGINAL PHOTOS — 0% DRIFT]: Tamaño 2080x2080, fondo blanco puro. Dibujo técnico isométrico puramente lineal y minimalista (sin sombras, sin texturas, NO color), perspectiva 25% desde arriba, centrado con 30% de espacio a cada lado. Flechas negras de 2 puntas (mismo grosor que el dibujo, sin líneas extra, a 5 puntos de separación paralelas al dibujo, desde inicio hasta final del dibujo). Medidas (MÁXIMO 3, únicamente las pedidas): Altura siempre al costado izquierdo, Fondo abajo izquierda, Ancho abajo enfrente. Números horizontales de izquierda a derecha, tamaño -90% menor al dibujo, color negro 1% más negro, centrados en las flechas a 10 puntos de separación (NO números en medio de líneas, NO texto, NO letras). Medidas a colocar: {iso_measures_inline}.",
            f"PHOTO 8 — AMBIENTE EDITORIAL CREATAMUEBLES.COM ({WEB_SIZE_LABEL}) [RE-ANCHOR TO ORIGINAL UPLOADED PHOTOS — 0% DRIFT]: Place the EXACT locked furniture piece (0% geometry/material/color change) as hero subject in: {ambient_scene_desc} Realistic natural coastal daylight and floor contact shadows, true 1:1 scale, ZERO watermarks.",
        ]
        master_prompt = "\n".join(master_lines).strip()
        if app_photo_mode:
            from services.app_photo_preset import append_app_photo_directive

            master_prompt = append_app_photo_directive(master_prompt, lang="en")
            for _it in prompts_by_id:
                if _it.get("kind") == "image" and _it.get("id") != "isometrico":
                    _it["prompt"] = append_app_photo_directive(str(_it.get("prompt") or ""), lang="en")

        gc.collect()

        used_ai_any = any(bool(a.get("used_ai")) for a in analyses)
        return {
            "items": prompts_by_id,
            "master_prompt": master_prompt,
            "isometric_prompt": isometric_prompt,
            "description_web": description_text,
            "photo_analyses": analyses,
            "photo_count": photo_count,
            "subject_name": subject_name,
            "sku_code": clean_sku,
            "medidas_texto": clean_medidas,
            "has_measurements": bool(clean_medidas or iso_measures_inline_parts),
            "has_fabric_change": has_fabric,
            "has_wood_change": has_wood,
            "target_size": WEB_SIZE_LABEL,
            "attach_slots": attach_slots,
            "used_ai": used_ai_any,
        }


web_prompt_service = WebPromptService()
