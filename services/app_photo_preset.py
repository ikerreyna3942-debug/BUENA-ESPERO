"""Shared CREATA App Catalog Photo preset ("app") used across ALL Estudio IA versions
(V9, V8, V7, V1, Video 360°, Página, and Web).
"""

from __future__ import annotations

from typing import Any, Dict

APP_PHOTO_BUTTON_LABEL = "app"
APP_PHOTO_SHORT_BADGE = "📱 app"
APP_PHOTO_HELP_ES = (
    "Aplica las características de foto para la app CREATA: fondo blanco puro #FFFFFF, "
    "formato 2054×2054 px con mueble centrado y margen limpio de 10–12%, luz de estudio neutra con 0% sombras "
    "(sin sombra de piso, contacto ni reflejo), 100% fiel en geometría/tela/madera/color y cero texto, logos o props."
)

APP_PHOTO_MARKER_EN = "CREATA APP CATALOG PHOTO STANDARD"
APP_PHOTO_MARKER_ES = "ESTÁNDAR FOTO APP CREATA"

APP_PHOTO_DIRECTIVE_EN = (
    "CREATA APP CATALOG PHOTO STANDARD (MANDATORY FOR inventario.html & fotos-productos.html):\n"
    "- Background: Pure seamless solid digital white studio background #FFFFFF (RGB 255,255,255); "
    "zero grey cast, zero cutout halos, clean #FFFFFF pass-through between legs, armrests, slats, and glass tops.\n"
    "- Framing & Margins: Square 1:1 composition (2054x2054 px), furniture perfectly centered and level (0° roll) "
    "showing the complete product with balanced ~10–12% clean white margins on all 4 sides (zero cropped edges or legs).\n"
    "- Studio Lighting & Shadow: Crisp neutral daylight studio lighting (5400K high-CRI diffused softboxes) with strictly "
    "0% shadows (ZERO ground shadow, ZERO contact shadow, ZERO floor reflection — pure #FFFFFF under and around legs/base).\n"
    "- 100% Product Fidelity: Preserve exact original furniture geometry, silhouette, proportions, fabric weave, wood grain, "
    "stitching, hardware, and true color tone with zero redesign, zero plastic smoothing, and zero hue/brightness drift.\n"
    "- Clean E-Commerce Finish: High-clarity catalog sharpness; strictly ZERO text, ZERO logos, ZERO watermarks, "
    "ZERO floating dimensions, and ZERO extra props or room decorations."
)

APP_PHOTO_DIRECTIVE_ES = (
    "ESTÁNDAR FOTO APP CREATA (OBLIGATORIO PARA inventario.html y fotos-productos.html):\n"
    "- Fondo: Blanco puro digital sinfín #FFFFFF (RGB 255,255,255) completamente limpio y uniforme; "
    "cero tonos grises, cero halos de recorte y paso limpio de #FFFFFF entre patas, descansabrazos, listones y cristales.\n"
    "- Encuadre y márgenes: Composición cuadrada 1:1 (2054x2054 px), mueble perfectamente centrado y nivelado (0° inclinación), "
    "mostrando el producto completo con márgenes blancos equilibrados de ~10–12% en los 4 lados (cero patas o bordes recortados).\n"
    "- Iluminación y sombras: Luz de estudio diurna neutra y nítida (5400K difusa) con estrictamente 0% sombras "
    "(sin sombra de piso, sin sombra de contacto ni reflejos; blanco puro #FFFFFF bajo la base y patas).\n"
    "- Fidelidad 100% al producto: Respeta exactamente la geometría, silueta, proporciones, tejido de tela, veta de madera, "
    "costuras, herrajes y color real del mueble original; cero rediseño, cero suavizado plástico y cero cambio de tono.\n"
    "- Acabado catálogo e-commerce: Máxima nitidez comercial; estrictamente CERO texto, CERO logotipos, CERO marcas de agua, "
    "CERO cotas visibles y CERO props o decoraciones adicionales."
)


def append_app_photo_directive(prompt_text: str, *, lang: str = "en") -> str:
    """Appends the CREATA App catalog photo standard idempotently to a prompt string."""
    txt = str(prompt_text or "").strip()
    if not txt:
        return APP_PHOTO_DIRECTIVE_ES if lang == "es" else APP_PHOTO_DIRECTIVE_EN
    if APP_PHOTO_MARKER_EN in txt or APP_PHOTO_MARKER_ES in txt:
        return txt
    block = APP_PHOTO_DIRECTIVE_ES if lang == "es" else APP_PHOTO_DIRECTIVE_EN
    return f"{txt}\n\n{block}"


def apply_app_photo_preset_to_result(result: Dict[str, Any], *, lang: str = "en") -> Dict[str, Any]:
    """Applies the CREATA App preset across items/master prompt dicts returned by V7/V8/V9 services."""
    if not isinstance(result, dict):
        return result
    items = result.get("items")
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            lbl = str(item.get("label") or "")
            if lbl and APP_PHOTO_SHORT_BADGE not in lbl:
                item["label"] = f"{lbl} · {APP_PHOTO_SHORT_BADGE}"
            for key in ("google_ai_studio", "chatgpt_dalle3", "midjourney_v6"):
                val = item.get(key)
                if isinstance(val, str) and val.strip():
                    item[key] = append_app_photo_directive(val, lang=lang)
    for top_key in ("master_ais", "master_dal", "midjourney"):
        val = result.get(top_key)
        if isinstance(val, str) and val.strip():
            result[top_key] = append_app_photo_directive(val, lang=lang)
    result["app_photo_mode"] = True
    return result
