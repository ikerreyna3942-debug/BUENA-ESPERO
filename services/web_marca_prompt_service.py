"""
Servicio de Prompts Maestros Web por Marca para CREATA Muebles (`creatamuebles.com` — tema Broadcast - IT).

Diseñado sobre el catálogo real de `creatamuebles.com` y las 19 marcas principales (98.1% del catálogo Shopify),
compatible al 100% con el motor automático de fotos V2 del cargador:
  * Formato cuadrado 1:1 (`2048×2048 px` o `1080×1080 px`).
  * Fondo estándar Creata Living: piedra cálida mate `#F2EFEA` (`RGB 242, 239, 234`), o `#D8D6D2` en
    línea arquitectónica Casa Creata (Prompt 4), o `#FFFFFF` únicamente en follaje/plantas artificiales.
  * Encuadre seguro Broadcast: mueble centrado ocupando 65%–72% del ancho (~68%), ~20% de aire libre arriba
    para la etiqueta roja `20% OFF`, márgenes laterales amplios (sin cortes en recorte `1.1`) y sombra de
    contacto natural y suave en la base/patas.
  * Fidelidad 100% al producto real (salvo cambio opcional de tela y/o madera solicitado por el usuario).
  * Prompts 1–6 (Portada / Foto 1), Prompts 7–8 (Ambiente Editorial / Hover Foto 2 — nunca muestra de tela),
    Versión Rápida en Inglés (máxima fidelidad HEX/geometría en Nano Banana / ChatGPT Image / Flux) y
    Lote Combinado Foto 1 + Foto 2 con re-anclaje anti-alucinación.
"""

from __future__ import annotations

import gc
import re
from typing import Any, Dict, List, Optional, Tuple

from services.video_prompt_service import (
    _CANONICAL_ROLE_PRIORITY,
    video_prompt_service,
)
from services.web_prompt_service import build_isometric_prompt_v1


WEB_MARCA_STORE_LINES: Dict[str, str] = {
    "🏡 CREATA Living (#F2EFEA)": "creata_living",
    "🛋️ CREATA Muebles (#FFFFFF)": "creata_muebles",
}

WEB_MARCA_SIZES: Dict[str, str] = {
    "2048×2048 px (1:1 Shopify HD)": "2048x2048 px (cuadrado 1:1)",
    "1080×1080 px (1:1 Web)": "1080x1080 px (cuadrado 1:1)",
}

WEB_MARCA_PORTADA_MODES: Dict[str, str] = {
    "auto": "Auto (Recomendado por marca)",
    "prompt_1": "Prompt 1 — Universal Creata Living (#F2EFEA)",
    "prompt_2": "Prompt 2 — Maderas Mexicanas (Parota/Rosa Morada/Encino)",
    "prompt_3": "Prompt 3 — Tapicería Premium (Salas/Sofás/Sillones/Camas)",
    "prompt_4": "Prompt 4 — Casa Creata (Concreto Suave #D8D6D2)",
    "prompt_5": "Prompt 5 — Exterior y Terraza (Teca/Aluminio/Cuerda)",
    "prompt_6": "Prompt 6 — Cristal, Mármol, Metal, Espejos y Decoración",
    "prompt_6_plant": "Prompt 6B — Follaje / Planta Artificial (#FFFFFF)",
}

# Catálogo oficial de las 19+ marcas principales de creatamuebles.com
# Cada entrada define: default_portada, alt_portadas, default_ambiente ('prompt_7' interior | 'prompt_8' terraza),
# material_hint y keywords de autodetección por SKU / nombre de producto.
CREATA_BRAND_CATALOG: List[Dict[str, Any]] = [
    {
        "label": "Auto / Genérico (Creata Living #F2EFEA)",
        "brand": "CREATA Muebles",
        "default_portada": "prompt_1",
        "alt_portadas": ["prompt_2", "prompt_3", "prompt_4", "prompt_5", "prompt_6"],
        "default_ambiente": "prompt_7",
        "material_hint": "material y acabado exactos de la referencia",
        "keywords": (),
        "sku_prefixes": (),
    },
    {
        "label": "Skanor / Skanor Industrias",
        "brand": "Skanor",
        "default_portada": "prompt_1",
        "alt_portadas": ["prompt_3"],
        "default_ambiente": "prompt_7",
        "material_hint": "tapiz y estructura exactos de la referencia",
        "keywords": ("skanor",),
        "sku_prefixes": ("SK",),
    },
    {
        "label": "Barsa",
        "brand": "Barsa",
        "default_portada": "prompt_2",
        "alt_portadas": ["prompt_3", "prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "madera de parota natural / rosa morada y tapiz real de la referencia",
        "keywords": ("barsa",),
        "sku_prefixes": ("BAR",),
    },
    {
        "label": "Mobel Inn",
        "brand": "Mobel Inn",
        "default_portada": "prompt_2",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "madera mexicana artesanal (parota / encino / detalle de bejuco o tira LED según referencia)",
        "keywords": ("mobel inn", "mobelinn"),
        "sku_prefixes": ("MOB",),
    },
    {
        "label": "Bloqueart / Bloquear",
        "brand": "Bloqueart",
        "default_portada": "prompt_2",
        "alt_portadas": ["prompt_4", "prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "madera mexicana natural, piel o cristal filtrasol según referencia",
        "keywords": ("bloqueart", "bloquear"),
        "sku_prefixes": ("BLQ", "BLO"),
    },
    {
        "label": "Artex",
        "brand": "Artex",
        "default_portada": "prompt_2",
        "alt_portadas": ["prompt_4"],
        "default_ambiente": "prompt_7",
        "material_hint": "encino / pino / laca bellota o tacuba según referencia",
        "keywords": ("artex",),
        "sku_prefixes": ("ART",),
    },
    {
        "label": "Armony",
        "brand": "Armony",
        "default_portada": "prompt_3",
        "alt_portadas": ["prompt_4"],
        "default_ambiente": "prompt_7",
        "material_hint": "tapiz bouclé / lino / velvet exacto de la referencia",
        "keywords": ("armony",),
        "sku_prefixes": ("ARM",),
    },
    {
        "label": "Casa V&V",
        "brand": "Casa V&V",
        "default_portada": "prompt_3",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "tapicería modular o sofá cama exacta de la referencia",
        "keywords": ("casa v&v", "casa vyv", "vyv"),
        "sku_prefixes": ("CVV",),
    },
    {
        "label": "Kudu",
        "brand": "Kudu",
        "default_portada": "prompt_3",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "tapicería modular y estructura exacta de la referencia",
        "keywords": ("kudu",),
        "sku_prefixes": ("KUD",),
    },
    {
        "label": "Dyfasa",
        "brand": "Dyfasa",
        "default_portada": "prompt_3",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "tapiz o piel de diseño exactos de la referencia",
        "keywords": ("dyfasa",),
        "sku_prefixes": ("DYF",),
    },
    {
        "label": "Yoi",
        "brand": "Yoi",
        "default_portada": "prompt_3",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "tapicería contemporánea exacta de la referencia",
        "keywords": ("yoi",),
        "sku_prefixes": ("YOI",),
    },
    {
        "label": "Keu",
        "brand": "Keu",
        "default_portada": "prompt_3",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "tapicería de diseño y patas exactas de la referencia",
        "keywords": ("keu",),
        "sku_prefixes": ("KEU",),
    },
    {
        "label": "Tekapiel",
        "brand": "Tekapiel",
        "default_portada": "prompt_3",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "piel natural y estructura exacta de la referencia",
        "keywords": ("tekapiel",),
        "sku_prefixes": ("TEK",),
    },
    {
        "label": "Mr Furniture",
        "brand": "Mr Furniture",
        "default_portada": "prompt_2",
        "alt_portadas": ["prompt_4", "prompt_3"],
        "default_ambiente": "prompt_7",
        "material_hint": "madera rosa morada y tapizado real de la referencia",
        "keywords": ("mr furniture", "mrfurniture"),
        "sku_prefixes": ("MRF",),
    },
    {
        "label": "Lux Factory",
        "brand": "Lux Factory",
        "default_portada": "prompt_2",
        "alt_portadas": ["prompt_4"],
        "default_ambiente": "prompt_7",
        "material_hint": "madera rosa morada / parota y acabado exacto de la referencia",
        "keywords": ("lux factory", "luxfactory"),
        "sku_prefixes": ("LUX",),
    },
    {
        "label": "Chavoya",
        "brand": "Chavoya",
        "default_portada": "prompt_2",
        "alt_portadas": ["prompt_4"],
        "default_ambiente": "prompt_7",
        "material_hint": "madera mexicana artesanal (parota / rosa morada) de la referencia",
        "keywords": ("chavoya",),
        "sku_prefixes": ("CHA",),
    },
    {
        "label": "Luis Pedro",
        "brand": "Luis Pedro Muebles",
        "default_portada": "prompt_2",
        "alt_portadas": ["prompt_4"],
        "default_ambiente": "prompt_7",
        "material_hint": "madera mexicana rosa morada / parota artesanal de la referencia",
        "keywords": ("luis pedro",),
        "sku_prefixes": ("LPM",),
    },
    {
        "label": "Piccola",
        "brand": "Piccola",
        "default_portada": "prompt_6",
        "alt_portadas": ["prompt_4"],
        "default_ambiente": "prompt_7",
        "material_hint": "cristal templado, mármol, metal o parota exactos de la referencia",
        "keywords": ("piccola",),
        "sku_prefixes": ("PIC",),
    },
    {
        "label": "Revica",
        "brand": "Revica",
        "default_portada": "prompt_6",
        "alt_portadas": ["prompt_4"],
        "default_ambiente": "prompt_7",
        "material_hint": "cristal templado, mármol y metal exactos de la referencia",
        "keywords": ("revica",),
        "sku_prefixes": ("REV",),
    },
    {
        "label": "Vangardi",
        "brand": "Vangardi",
        "default_portada": "prompt_6",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "cristal, mármol, metal o acabado decorativo exacto de la referencia",
        "keywords": ("vangardi",),
        "sku_prefixes": ("VAN",),
    },
    {
        "label": "Santa Sofía",
        "brand": "Santa Sofía",
        "default_portada": "prompt_6",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "espejo, metal, mármol o pieza decorativa exacta de la referencia",
        "keywords": ("santa sofia", "santa sofía"),
        "sku_prefixes": ("SSO",),
    },
    {
        "label": "Casa Aura",
        "brand": "Casa Aura",
        "default_portada": "prompt_6",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "metal, cerámica, espejo o decoración exacta de la referencia",
        "keywords": ("casa aura",),
        "sku_prefixes": ("CAU",),
    },
    {
        "label": "Hangkai (Exterior)",
        "brand": "Hangkai",
        "default_portada": "prompt_5",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_8",
        "material_hint": "madera de teca natural/blanqueada, aluminio, cuerda exterior o piedra sinterizada según referencia",
        "keywords": ("hangkai",),
        "sku_prefixes": ("HAN",),
    },
    {
        "label": "G&C (Exterior)",
        "brand": "G&C",
        "default_portada": "prompt_5",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_8",
        "material_hint": "madera de teca, aluminio con pintura en polvo, cuerda tejida o piedra sinterizada según referencia",
        "keywords": ("g&c", "g & c"),
        "sku_prefixes": ("GYC",),
    },
    {
        "label": "CREATA Exterior",
        "brand": "CREATA Exterior",
        "default_portada": "prompt_5",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_8",
        "material_hint": "teca natural, aluminio exterior, cuerda tejida y cojines de exterior exactos de la referencia",
        "keywords": ("creata exterior", "exterior", "terraza"),
        "sku_prefixes": ("EXT",),
    },
    {
        "label": "CREATA / CREATA muebles (Accesorios)",
        "brand": "CREATA muebles",
        "default_portada": "prompt_6",
        "alt_portadas": ["prompt_6_plant", "prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "accesorio, planta, cerámica o elemento decorativo exacto de la referencia",
        "keywords": ("creata muebles", "creata accesorios"),
        "sku_prefixes": ("CRE",),
    },
    {
        "label": "Tapetes Dicsa",
        "brand": "Tapetes Dicsa",
        "default_portada": "prompt_6",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "tapete tejido / fibra natural y patrón exacto de la referencia",
        "keywords": ("dicsa", "tapetes dicsa"),
        "sku_prefixes": ("DIC",),
    },
    {
        "label": "Alux / Brite Lite (Iluminación)",
        "brand": "Alux",
        "default_portada": "prompt_6",
        "alt_portadas": ["prompt_1"],
        "default_ambiente": "prompt_7",
        "material_hint": "lámpara, metal, cristal y acabado lumínico exactos de la referencia",
        "keywords": ("alux", "brite lite", "britelite"),
        "sku_prefixes": ("ALU", "BRI"),
    },
]

_BRAND_BY_LABEL: Dict[str, Dict[str, Any]] = {entry["label"]: entry for entry in CREATA_BRAND_CATALOG}


def list_brand_labels() -> List[str]:
    return [entry["label"] for entry in CREATA_BRAND_CATALOG]


def detect_brand_entry(
    brand_label: str = "",
    *,
    sku_code: str = "",
    tipo_mueble: str = "",
    custom_notes: str = "",
) -> Dict[str, Any]:
    """Resuelve la configuración de marca seleccionada o intenta autodetectarla desde SKU / nombre."""
    clean_lbl = (brand_label or "").strip()
    if clean_lbl and clean_lbl in _BRAND_BY_LABEL and not clean_lbl.startswith("Auto /"):
        return _BRAND_BY_LABEL[clean_lbl]

    haystack = f"{tipo_mueble or ''} {custom_notes or ''}".lower()
    sku_upper = (sku_code or "").strip().upper()

    for entry in CREATA_BRAND_CATALOG[1:]:
        for kw in entry.get("keywords", ()):
            if kw and kw in haystack:
                return entry
    if sku_upper:
        for entry in CREATA_BRAND_CATALOG[1:]:
            for pref in entry.get("sku_prefixes", ()):
                if pref and sku_upper.startswith(pref):
                    return entry
    return CREATA_BRAND_CATALOG[0]


def _infer_camera_angle_es(subject_name: str, portada_mode: str) -> str:
    s = (subject_name or "").lower()
    if portada_mode == "prompt_2":
        if any(k in s for k in ("buro", "buró", "credenza", "bufetera", "comoda", "cómoda", "tv", "consola", "librero", "cajonera")):
            return "frontal limpia y recta"
        return "3/4 suave natural"
    if portada_mode == "prompt_3":
        if any(k in s for k in ("cama", "cabecera", "base de cama", "recamara", "recámara")):
            return "frontal ligeramente elevada"
        return "3/4 limpio y natural"
    if portada_mode == "prompt_5":
        return "3/4 natural"
    return "natural a la altura del mueble"


def _infer_interior_room_es(subject_name: str) -> str:
    s = (subject_name or "").lower()
    if any(k in s for k in ("cama", "cabecera", "buro", "buró", "recamara", "recámara", "comoda", "cómoda", "tocador")):
        return "recámara serena contemporánea"
    if any(k in s for k in ("comedor", "silla", "bufetera", "trinchador", "credenza", "banca")):
        return "comedor contemporáneo luminoso"
    return "sala luminosa contemporánea"


def _is_artificial_plant(subject_name: str, custom_notes: str = "") -> bool:
    s = f"{subject_name or ''} {custom_notes or ''}".lower()
    return any(k in s for k in ("planta", "follaje", "árbol artificial", "arbol artificial", "maceta con planta"))


class WebMarcaPromptService:
    """Generador de Prompts Maestros Web por Marca de CREATA Muebles (Shopify Broadcast - IT)."""

    def get_api_key(self, custom_key: Optional[str] = None) -> str:
        from services.ai_prompt_service_v8 import ai_prompt_service_v8

        return ai_prompt_service_v8.get_api_key(custom_key=custom_key)

    def build_brand_web_prompts(
        self,
        photos: List[Tuple[str, bytes]],
        *,
        brand_label: str = "",
        store_line: str = "creata_living",
        portada_mode: str = "auto",
        size_label: str = "2048×2048 px (1:1 Shopify HD)",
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
        Analiza todas las fotos subidas (en cualquier orden, 1 sola llamada Vision por lote de bajo consumo RAM)
        y construye los prompts oficiales de CREATA Muebles (Shopify Broadcast - IT) para la marca elegida:
          - Foto 1: Portada de Estudio (Prompt 1–6 / 6B según marca)
          - Foto 2: Ambiente Editorial Hover (Prompt 7 Interior o Prompt 8 Terraza Riviera Maya)
          - Versión Rápida en Inglés (máxima fidelidad HEX #F2EFEA y bloqueo geométrico)
          - Paquete combinado Foto 1 + Foto 2 (anti-deriva)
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
            subject_name = detected_types[0] if detected_types else "mueble"

        brand_entry = detect_brand_entry(
            brand_label,
            sku_code=clean_sku,
            tipo_mueble=subject_name,
            custom_notes=clean_notes,
        )
        brand_name = brand_entry["brand"]

        # Resolver modo de portada efectivo (Prompt 1..6 / 6B)
        req_mode = (portada_mode or "auto").strip().lower()
        if req_mode == "auto" or req_mode not in WEB_MARCA_PORTADA_MODES:
            resolved_portada = brand_entry["default_portada"]
            if resolved_portada == "prompt_6" and _is_artificial_plant(subject_name, clean_notes):
                resolved_portada = "prompt_6_plant"
        else:
            resolved_portada = req_mode

        resolved_ambiente = (
            "prompt_8"
            if (brand_entry["default_ambiente"] == "prompt_8" or resolved_portada == "prompt_5")
            else "prompt_7"
        )

        size_spec = WEB_MARCA_SIZES.get(size_label, "2048x2048 px (cuadrado 1:1)")
        size_px = "1080x1080" if "1080" in size_spec else "2048x2048"

        # Orden canónico de fotos analizadas
        priority_map = {role: pos for pos, role in enumerate(_CANONICAL_ROLE_PRIORITY)}
        canonical_sorted = sorted(
            analyses,
            key=lambda a: (priority_map.get(a.get("detected_view", "vista_general"), 99), int(a.get("index", 0))),
        )
        photo_count = len(analyses)

        ref_lines_es: List[str] = []
        ref_lines_en: List[str] = []
        detected_materials: List[str] = []
        for a in canonical_sorted:
            idx = a.get("index", 1)
            fname = a.get("filename", f"foto_{idx}")
            role_en = a.get("view_label_en", "Furniture view")
            geom = (a.get("geometry_summary") or "").strip()
            tex = (a.get("texture_and_material") or "").strip()
            col = (a.get("exact_colors") or "").strip()
            if tex and "exact original" not in tex.lower():
                detected_materials.append(tex)
            ref_lines_es.append(f"  - Foto #{idx} ({fname}) [{role_en}]: {geom} | Material: {tex} | Color: {col}")
            ref_lines_en.append(f"  - Photo #{idx} ({fname}) [{role_en}]: Geometry: {geom} | Material: {tex} | Color: {col}")

        materials_desc = "; ".join(dict.fromkeys(detected_materials[:2])) if detected_materials else brand_entry["material_hint"]
        if has_fabric and has_wood:
            materials_desc = f"tela {clean_fabric or fabric_filename} y madera {clean_wood or wood_filename}"
        elif has_fabric:
            materials_desc = f"tela {clean_fabric or fabric_filename} (manteniendo el resto de materiales reales)"
        elif has_wood:
            materials_desc = f"madera {clean_wood or wood_filename} (manteniendo el resto de materiales reales)"

        # Bloque opcional de cambio de tela / madera (regla estricta de casco completo de GEMINI.md)
        mat_override_es_parts: List[str] = []
        mat_override_en_parts: List[str] = []
        attach_slots: List[str] = [f"Fotos del mueble ({photo_count} foto(s) en cualquier orden)"]
        if has_fabric:
            from services.swatch_fidelity import (
                analyze_swatch_exact,
                format_fabric_fidelity_en,
                format_fabric_fidelity_es,
            )

            f_ref = fabric_filename or clean_fabric or "Muestra de tela"
            attach_slots.append(f"Muestra de TELA: {f_ref}")
            f_exact = analyze_swatch_exact(fabric_bytes, material_type="fabric", sample_name=clean_fabric or f_ref)
            mat_override_es_parts.append(format_fabric_fidelity_es(f_ref, f_exact, clean_fabric or f_ref))
            mat_override_en_parts.append(
                f"OPTIONAL FABRIC REPLACEMENT ACTIVE ({clean_fabric or f_ref}): "
                + format_fabric_fidelity_en(f'attached fabric swatch "{f_ref}"', f_exact, clean_fabric or f_ref)
            )
        else:
            mat_override_es_parts.append("Sin muestra de tela adjunta: conserva la tapicería original intacta.")
            mat_override_en_parts.append("NO fabric swatch attached — keep original upholstery untouched.")
        if has_wood:
            from services.swatch_fidelity import (
                analyze_swatch_exact,
                format_wood_fidelity_en,
                format_wood_fidelity_es,
            )

            w_ref = wood_filename or clean_wood or "Muestra de madera"
            attach_slots.append(f"Muestra de MADERA: {w_ref}")
            w_exact = analyze_swatch_exact(wood_bytes, material_type="wood", sample_name=clean_wood or w_ref)
            mat_override_es_parts.append(format_wood_fidelity_es(w_ref, w_exact, clean_wood or w_ref))
            mat_override_en_parts.append(
                f"OPTIONAL WOOD REPLACEMENT ACTIVE ({clean_wood or w_ref}): "
                + format_wood_fidelity_en(f'attached wood swatch "{w_ref}"', w_exact, clean_wood or w_ref)
            )
        else:
            mat_override_es_parts.append("Sin muestra de madera adjunta: conserva madera/base original intacta.")
            mat_override_en_parts.append("NO wood swatch attached — keep original wood/base untouched.")

        mat_override_es = ("\n- " + "\n- ".join(mat_override_es_parts)) if mat_override_es_parts else ""
        mat_override_en = ("\n- " + "\n- ".join(mat_override_en_parts)) if mat_override_en_parts else ""

        # Bloque SKU y medidas (solo si el usuario los proporcionó)
        dims_es = ""
        dims_en = ""
        if clean_medidas:
            sku_str = f" (SKU: {clean_sku})" if clean_sku else ""
            dims_es = (
                f"\n- Proporciones físicas exactas 1:1 según medidas reales: {clean_medidas}{sku_str} "
                "(respeta la relación real frente/fondo/alto sin imprimir números ni texto sobre la imagen)."
            )
            dims_en = (
                f"\n- Exact 1:1 physical proportions matching real dimensions: {clean_medidas}{sku_str} "
                "(do NOT print numbers, dimensions, or SKU text on the image)."
            )
        elif clean_sku:
            dims_es = f"\n- Referencia SKU: {clean_sku} (mantener proporciones reales de la foto; cero texto sobre la imagen)."
            dims_en = f"\n- Product SKU: {clean_sku} (preserve exact photo proportions; zero text on image)."

        notes_es = f"\n- Indicaciones extra: {clean_notes}" if clean_notes else ""
        notes_en = f"\n- Extra notes: {clean_notes}" if clean_notes else ""

        multi_photo_es = (
            f"\n- Referencia visual ({photo_count} foto(s) en cualquier orden — analiza todas antes de generar):\n"
            + "\n".join(ref_lines_es)
            if photo_count > 1
            else ""
        )

        angle_es = _infer_camera_angle_es(subject_name, resolved_portada)
        room_es = _infer_interior_room_es(subject_name)

        raw_line = (store_line or "creata_living").strip().lower()
        is_creata_muebles = ("mueble" in raw_line) and ("living" not in raw_line)
        store_line_key = "creata_muebles" if is_creata_muebles else "creata_living"
        store_line_name = "CREATA Muebles" if is_creata_muebles else "CREATA Living"

        # Fondo y sombra estándar según tienda elegida (CREATA Living = #F2EFEA con sombra suave | CREATA Muebles = #FFFFFF puro 0% sombras)
        if is_creata_muebles:
            std_bg_hex = "#FFFFFF"
            std_bg_desc_es = "blanco puro digital #FFFFFF (RGB 255, 255, 255), sin juntas visibles, sin textura y sin objetos alrededor"
            std_shadow_es = "0% sombras (sin sombra de piso, sin sombra de contacto y sin reflejo sobre el fondo #FFFFFF)"
            std_shadow_en = "STRICTLY 0% shadows (zero ground shadow, zero contact shadow, zero floor reflection on the pure #FFFFFF backdrop)"
        else:
            std_bg_hex = "#F2EFEA"
            std_bg_desc_es = "piedra cálida mate #F2EFEA (RGB 242, 239, 234), sin juntas visibles, sin textura de concreto y sin objetos alrededor"
            std_shadow_es = "Sombra de contacto natural, suave y realista únicamente debajo de las patas o base sobre el piso #F2EFEA"
            std_shadow_en = "subtle natural contact shadow directly beneath the base/legs on the #F2EFEA floor"

        # ---------------- FOTO 1: PORTADA (PROMPTS 1 A 6 / 6B) ----------------
        if resolved_portada == "prompt_2":
            bg_hex = std_bg_hex
            portada_title = f"Prompt 2 — Maderas Mexicanas Artesanales ({store_line_name} · {bg_hex})"
            portada_prompt = (
                f"Toma como referencia estricta el mueble de madera ({subject_name}, marca {brand_name}) de la(s) imagen(es) adjunta(s) "
                f"y mantén exactamente su silueta, ensambles, herrajes, grosor de cubierta, dirección de la veta y tono real de la madera "
                f"({materials_desc}).{mat_override_es}{multi_photo_es}{dims_es}{notes_es}\n\n"
                f"Genera una fotografía de estudio de catálogo web de alta gama para {store_line_name} (Shopify Broadcast - IT):\n"
                f"- Fondo sinfín completamente limpio y uniforme color {std_bg_desc_es}.\n"
                f"- Iluminación lateral suave de estudio que revele la veta orgánica natural de la madera con acabado mate/satinado auténtico "
                f"(evita reflejos plásticos o tonos anaranjados artificiales). Si el mueble tiene repisa abierta o espacio entre patas, "
                f"el fondo {bg_hex} debe pasar limpiamente a través de todos los huecos sin dejar manchas.\n"
                f"- {std_shadow_es}.\n"
                f"- Formato cuadrado 1:1 ({size_px}), toma {angle_es}, mueble centrado ocupando ~68% del ancho (65%–72%), "
                f"con ~20% de aire superior libre para la etiqueta roja de descuento y márgenes laterales amplios para no recortarse en cuadrícula web.\n"
                f"- Fotografía hiperrealista de catálogo editorial, sin decoración, sin texto, sin marcas de agua y sin halo en los contornos."
            )
        elif resolved_portada == "prompt_3":
            bg_hex = std_bg_hex
            portada_title = f"Prompt 3 — Tapicería Premium ({store_line_name} · {bg_hex})"
            portada_prompt = (
                f"Conserva con fidelidad absoluta el mueble tapizado ({subject_name}, marca {brand_name}) de la(s) fotografía(s) de referencia: "
                f"forma exacta de respaldos, brazos, volumen de cojines, costuras/vivos, patas y textura real del tapiz ({materials_desc}). "
                f"No agregues cojines decorativos que no estén en la referencia ni deformes el ancho real.{mat_override_es}{multi_photo_es}{dims_es}{notes_es}\n\n"
                f"Crea una fotografía profesional de estudio e-commerce para {store_line_name} (Shopify Broadcast - IT):\n"
                f"- Fondo sinfín liso y uniforme en {std_bg_desc_es}.\n"
                f"- Luz suave envolvente de softbox grande que muestre el tejido fino, caída natural de la tela o grano de la piel sin quemar telas blancas o ivory "
                f"(si el tapiz es blanco/ivory/hueso, mantenlo nítido y fiel a su tono real separado limpiamente del fondo {bg_hex}).\n"
                f"- {std_shadow_es}.\n"
                f"- Encuadre cuadrado 1:1 ({size_px}), ángulo {angle_es}, mueble centrado ocupando 65%–72% del ancho (~68%), "
                f"20% de espacio superior libre para insignia de descuento y márgenes laterales amplios.\n"
                f"- Limpieza total: cero fondos de bodega, cero personas, cero texto, cero logotipos y cero bordes recortados."
            )
        elif resolved_portada == "prompt_4":
            portada_title = f"Prompt 4 — Casa Creata (Concreto Suave #D8D6D2 · {store_line_name})"
            bg_hex = "#D8D6D2"
            portada_prompt = (
                f"Usa el mueble exacto ({subject_name}, marca {brand_name}) de la(s) foto(s) adjunta(s) sin alterar sus dimensiones, materiales, "
                f"tapiz ni acabado ({materials_desc}).{mat_override_es}{multi_photo_es}{dims_es}{notes_es}\n\n"
                f"Fotografía arquitectónica de estudio de galería minimalista estilo \"Casa Creata\" (Riviera Maya) para {store_line_name}:\n"
                f"- Pared de fondo en microcemento/yeso mate gris cálido muy suave (#D8D6D2) con textura sutil y limpia, "
                f"y piso continuo en madera roble claro natural mate o piedra caliza neutra.\n"
                f"- Luz natural arquitectónica difusa entrando lateralmente desde un gran ventanal fuera de cuadro, generando sombras suaves y elegantes sin contrastes duros.\n"
                f"- Composición minimalista 1:1 cuadrada ({size_px}), mueble protagonista centrado ocupando ~68% del ancho (65%–72%), "
                f"20% de espacio libre arriba para etiqueta de descuento y márgenes laterales amplios; cero accesorios distractores, cero plantas invasivas, cero texto ni marcas de agua."
            )
        elif resolved_portada == "prompt_5":
            bg_hex = std_bg_hex
            portada_title = f"Prompt 5 — Exterior y Terraza ({store_line_name} · {bg_hex})"
            portada_prompt = (
                f"Usa el mueble de exterior ({subject_name}, marca {brand_name}) de la(s) foto(s) de referencia respetando al 100% "
                f"su estructura y materiales reales ({materials_desc}) y los cojines exactos de la referencia.{mat_override_es}{multi_photo_es}{dims_es}{notes_es}\n\n"
                f"Genera la foto principal (Portada) de catálogo web para {store_line_name} (Shopify Broadcast - IT):\n"
                f"- Fondo sinfín uniforme {std_bg_desc_es} para mantener uniformidad total en la cuadrícula de la tienda.\n"
                f"- Iluminación natural limpia de estudio tipo luz de día neutra que resalte la veta seca de la teca, el tejido de cuerda exterior "
                f"y el blanco limpio de la piedra sinterizada sin reflejos quemados.\n"
                f"- El fondo {bg_hex} debe verse limpiamente a través de todos los espacios abiertos entre patas, descansabrazos y tejidos.\n"
                f"- {std_shadow_es}.\n"
                f"- Encuadre cuadrado 1:1 ({size_px}), vista 3/4 natural, mueble centrado ocupando ~68% del ancho (65%–72%), "
                f"20% de aire libre arriba para insignia de descuento. Cero texto, cero marcas de agua y cero halos."
            )
        elif resolved_portada in ("prompt_6", "prompt_6_plant"):
            is_plant = resolved_portada == "prompt_6_plant"
            bg_hex = "#FFFFFF" if (is_plant or is_creata_muebles) else "#F2EFEA"
            if is_plant:
                bg_line = "- Fondo sinfín liso y uniforme en blanco puro #FFFFFF (RGB 255, 255, 255) exclusivo para follaje/planta artificial de la línea CREATA Accesorios."
            else:
                bg_line = f"- Fondo sinfín liso y uniforme en {std_bg_desc_es}."
            portada_title = (
                f"Prompt 6B — Follaje / Planta Artificial (#FFFFFF · {store_line_name})"
                if is_plant
                else f"Prompt 6 — Cristal, Mármol, Metal, Espejos y Decoración ({store_line_name} · {bg_hex})"
            )
            portada_prompt = (
                f"Usa el artículo exacto ({subject_name}, marca {brand_name}) de la(s) foto(s) de referencia manteniendo fielmente sus proporciones, "
                f"vetas de mármol/travertino, tono metálico, transparencia del cristal templado o filtrasol y acabado real ({materials_desc})."
                f"{mat_override_es}{multi_photo_es}{dims_es}{notes_es}\n\n"
                f"Fotografía profesional de producto e-commerce de lujo para {store_line_name} (Shopify Broadcast - IT):\n"
                f"{bg_line}\n"
                f"- Manejo fotográfico profesional de transparencias y reflejos: a través de las cubiertas de cristal templado o bases abiertas debe verse "
                f"con naturalidad el tono {bg_hex} del fondo, con reflejos suaves y controlados en bordes de cristal, espejos y metales.\n"
                f"- Iluminación de estudio de precisión con softboxes largos para gradientes limpios en metal/cerámica. {std_shadow_es}.\n"
                f"- Encuadre cuadrado 1:1 ({size_px}), centrado, ocupando 65%–70% del ancho con 20% de aire superior libre, cero distorsión, cero texto y cero marcas de agua."
            )
        else:
            bg_hex = std_bg_hex
            portada_title = f"Prompt 1 — Maestro Universal Portada Web ({store_line_name} · {bg_hex})"
            portada_prompt = (
                f"Usa el mueble de la(s) foto(s) de referencia adjunta(s) conservando al 100% su diseño real, proporciones, geometría, número de piezas, "
                f"costuras, veta de madera, acabado y color exacto de tapiz/estructura (NO agregues cojines extra, NO inventes patas ni cambies el tono real)."
                f"{mat_override_es}{multi_photo_es}{dims_es}{notes_es}\n\n"
                f"Coloca únicamente el {subject_name} de la marca {brand_name} en una fotografía profesional de estudio de catálogo e-commerce de lujo estilo \"{store_line_name}\":\n"
                f"- Fondo sinfín uniforme y completamente liso en color {std_bg_desc_es}.\n"
                f"- Iluminación de estudio suave y difusa desde 45° superior izquierdo que resalte la textura real de {materials_desc} sin quemar blancos ni saturar naranjas.\n"
                f"- {std_shadow_es}.\n"
                f"- Composición cuadrada 1:1 ({size_px}), cámara a la altura natural del mueble con perspectiva limpia sin distorsión angular; "
                f"el mueble ocupa ~68% del ancho (65%–72%) centrado horizontalmente, dejando margen amplio arriba (20% libre para etiqueta roja de descuento) y márgenes laterales generosos para no recortarse en cuadrícula web.\n"
                f"- Cero texto, cero logotipos, cero marcas de agua, cero halos en los bordes."
            )

        # ---------------- FOTO 2: AMBIENTE EDITORIAL / HOVER (PROMPT 7 O PROMPT 8) ----------------
        if resolved_ambiente == "prompt_8":
            ambiente_title = "Prompt 8 — Foto 2 Ambiente Terraza Riviera Maya (Hover / Exterior)"
            ambiente_prompt = (
                f"Toma el mueble de exterior ({subject_name}, marca {brand_name}) exacto de la(s) foto(s) de referencia respetando al 100% "
                f"su estructura real ({materials_desc}) y cojines exactos (NUNCA hagas acercamiento de tela ni alteres el diseño real)."
                f"{mat_override_es}{dims_es}{notes_es}\n\n"
                f"Colócalo como protagonista (Foto 2 hover/galería de {store_line_name}) en una terraza residencial contemporánea de lujo estilo Riviera Maya / Tulum:\n"
                f"- Piso de piedra caliza/travertino claro mate, muro en chukum o estuco arena suave, vegetación tropical sutil desenfocada al fondo "
                f"y luz solar suave de media tarde (sombras suaves, nunca sol quemado de mediodía).\n"
                f"- Escala realista y estilismo minimalista sin tapar el producto.\n"
                f"- Fotografía editorial tomada con lente 50mm (cero gran angular deformado), relación 1:1 cuadrada ({size_px}), tonos naturales, cero texto, cero personas y cero marcas de agua."
            )
        else:
            ambiente_title = "Prompt 7 — Foto 2 Ambiente Editorial Interior (Hover / Galería)"
            ambiente_prompt = (
                f"Toma el {subject_name} (marca {brand_name}) exacto de la(s) foto(s) de referencia sin modificar su diseño, color, tela, madera ni tamaño real "
                f"(NUNCA generes acercamiento de muestra de tela como Foto 2).{mat_override_es}{dims_es}{notes_es}\n\n"
                f"Colócalo como protagonista (Foto 2 hover/galería de {store_line_name}) en una fotografía editorial de interiorismo contemporáneo estilo lujo tropical-minimalista (Cancún / Riviera Maya / Casa Creata):\n"
                f"- Espacio: {room_es} con muros en tono hueso/arena mate, piso de madera natural o piedra travertino mate y luz natural cálida filtrada por cortinas de lino ligero.\n"
                f"- Estilismo sobrio y real que ayude a percibir la escala real del mueble (ej. 1 libro de arte, 1 jarrón de cerámica orgánica neutra o alfombra de lana natural, sin tapar el mueble ni saturar la escena).\n"
                f"- Fotografía tomada con lente 50mm (cero gran angular deformado), profundidad de campo natural, colores fieles y cálidos, relación 1:1 cuadrada ({size_px}), sin texto, sin personas y sin logotipos."
            )

        # ---------------- FOTO 3: ISOMÉTRICO (PROMPT ISOMÉTRICO 1 CON MEDIDAS DEL SKU) ----------------
        isometric_prompt = build_isometric_prompt_v1(
            medidas_texto=clean_medidas,
            ancho=ancho,
            fondo=fondo,
            alto=alto,
            diametro=diametro,
        )

        # ---------------- VERSIÓN RÁPIDA EN INGLÉS (MÁXIMA FIDELIDAD HEX / NANO BANANA / FLUX) ----------------
        bg_en_desc = (
            "seamless, completely flat matte warm-stone studio backdrop in exact hex #F2EFEA (RGB 242, 239, 234)"
            if bg_hex == "#F2EFEA"
            else (
                "minimalist architectural gallery backdrop with soft matte warm-gray microcement wall #D8D6D2 and pale matte natural oak or limestone floor"
                if bg_hex == "#D8D6D2"
                else "seamless pure digital white studio backdrop in exact hex #FFFFFF (RGB 255, 255, 255)"
            )
        )
        en_shadow_clause = (
            "subtle natural contact shadow directly beneath the base/legs on the floor"
            if bg_hex in ("#F2EFEA", "#D8D6D2")
            else std_shadow_en
        )
        english_prompt = (
            f"Product photography for {store_line_name} e-commerce catalog (creatamuebles.com — Shopify Broadcast theme). "
            f"Strictly preserve 100% of the exact furniture piece from the attached reference image(s): identical silhouette, proportions, "
            f"upholstery fabric/color, wood grain/finish, legs, stitching, and hardware—do NOT add extra pillows, props, or alter design details."
            f"{mat_override_en}{dims_en}{notes_en}\n\n"
            f"Place ONLY the {subject_name} ({brand_name}, {materials_desc}) centered on a {bg_en_desc}. "
            f"Soft diffused studio key light from upper-left 45°, {en_shadow_clause}. "
            f"Any glass tabletops, open shelves, or spaces between legs must cleanly show the {bg_hex} background through them. "
            f"Square 1:1 aspect ratio ({size_px}), clean eye-level perspective with no wide-angle distortion, furniture occupies ~68% width (65%–72%) "
            f"centered horizontally with generous top headroom (~20% empty space reserved for the red '20% OFF' discount badge) and wide left/right margins. "
            f"Zero text, zero logos, zero watermarks, zero white cutout halos."
        )

        # ---------------- LOTE COMPLETO DE GOLPE: TODAS LAS FOTOS (1 PORTADA + 2 AMBIENTE + 3 ISOMÉTRICO) ----------------
        combo_prompt = (
            f"{store_line_name.upper()} WEB SHOPIFY (BROADCAST - IT) — TODAS LAS FOTOS DE GOLPE (3 IMÁGENES INDEPENDIENTES · MARCA: {brand_name.upper()})\n"
            f"Adjuntos: {' · '.join(attach_slots)}\n\n"
            f"EJECUCIÓN EN 1 SOLO TURNO (SIN COLLAGE, SIN CUADRÍCULA — 3 IMÁGENES INDEPENDIENTES):\n"
            f"- Genera las 3 fotos independientes en ESTA MISMA RESPUESTA en orden exacto (Foto 1 → Foto 2 → Foto 3).\n"
            f"- REGLA ANTI-DERIVA: Antes de generar Foto 2 y Foto 3, vuelve a leer DIRECTAMENTE las fotos originales subidas por el usuario (NUNCA copies tu imagen anterior).\n"
            f"- SOLO si tu plataforma limita estrictamente a 1 imagen por mensaje, entrega Foto 1 ahora y continúa en orden cada vez que el usuario responda \"foto\".\n\n"
            f"=== FOTO 1 · PORTADA ({portada_title}) ===\n"
            f"{portada_prompt}\n\n"
            f"=== FOTO 2 · AMBIENTE HOVER ({ambiente_title}) [RE-ANCLAR A FOTOS ORIGINALES — 0% DERIVA] ===\n"
            f"{ambiente_prompt}\n\n"
            f"=== FOTO 3 · ISOMÉTRICO CON MEDIDAS (PROMPT ISOMÉTRICO 1 · 2080x2080) [RE-ANCLAR A FOTOS ORIGINALES — 0% DERIVA] ===\n"
            f"{isometric_prompt}"
        )

        if app_photo_mode:
            from services.app_photo_preset import append_app_photo_directive

            portada_prompt = append_app_photo_directive(portada_prompt, lang="es")
            english_prompt = append_app_photo_directive(english_prompt, lang="en")
            combo_prompt = append_app_photo_directive(combo_prompt, lang="es")

        gc.collect()

        used_ai_any = any(bool(a.get("used_ai")) for a in analyses)
        return {
            "store_line": store_line_key,
            "store_line_name": store_line_name,
            "brand_label": brand_entry["label"],
            "brand_name": brand_name,
            "portada_mode": resolved_portada,
            "portada_title": portada_title,
            "ambiente_mode": resolved_ambiente,
            "ambiente_title": ambiente_title,
            "bg_hex": bg_hex,
            "size_px": size_px,
            "size_spec": size_spec,
            "portada_prompt": portada_prompt,
            "ambiente_prompt": ambiente_prompt,
            "isometric_prompt": isometric_prompt,
            "english_prompt": english_prompt,
            "combo_prompt": combo_prompt,
            "photo_analyses": analyses,
            "photo_count": photo_count,
            "subject_name": subject_name,
            "sku_code": clean_sku,
            "medidas_texto": clean_medidas,
            "has_fabric_change": has_fabric,
            "has_wood_change": has_wood,
            "attach_slots": attach_slots,
            "used_ai": used_ai_any,
        }


web_marca_prompt_service = WebMarcaPromptService()
