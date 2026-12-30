"""
Análisis determinista de píxeles reales (boost = 0.0, 0% cambio de tono) para muestras de
TELA y MADERA — sin requerir GEMINI_API_KEY.

Extrae directamente de los píxeles de la foto original:
  1. Paleta cromática exacta en HEX y RGB (tono dominante + hilos/vetas secundarias + luces/valles)
     sin aclarar artificialmente ni alterar el balance de color.
  2. Detección geométrica de líneas, rayas, cuadros, espigas, figuras 3D/jacquard y dirección de
     vetas de madera (anisotropía horizontal/vertical, varianza de perfiles 1D y contraste local).
  3. Regla inteligente de escala:
       - Tela de micro-tejido liso/jaspeado -> reducción ~97% de macro a distancia real.
       - Tela con líneas, rayas o figuras visibles -> conserva intacto el dibujo, dirección,
         ritmo y contraste multitono a escala real del mueble (sin borrar ni aplanar figuras).
       - Madera -> conserva vetas, líneas, figuras/catedrales, poros, brillo y tono HEX exacto
         (0% desplazamiento hacia naranja/amarillo/gris).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageOps


_FABRIC_PATTERN_KEYWORDS = (
    "raya", "rayas", "stripe", "striped", "linea", "lineas", "línea", "líneas",
    "cuadro", "cuadros", "plaid", "check", "tartan", "espiga", "herringbone",
    "chevron", "zigzag", "rombo", "rombos", "diamond", "jacquard", "brocado",
    "damasco", "damask", "flor", "floral", "geom", "canal", "corduroy", "pana",
    "acanalado", "ribbed", "pata de gallo", "houndstooth",
)

_FABRIC_STRIPE_KEYWORDS = (
    "raya", "rayas", "stripe", "striped", "linea", "lineas", "línea", "líneas",
    "canal", "corduroy", "pana", "acanalado", "ribbed",
)

_FABRIC_GEOM_KEYWORDS = (
    "cuadro", "cuadros", "plaid", "check", "tartan", "espiga", "herringbone",
    "chevron", "zigzag", "rombo", "rombos", "diamond", "jacquard", "brocado",
    "damasco", "damask", "flor", "floral", "geom", "pata de gallo", "houndstooth",
)

_WOOD_CATHEDRAL_KEYWORDS = (
    "parota", "nogal", "walnut", "rosa morada", "tzalam", "encino", "oak",
    "teca", "teak", "fresno", "ash", "cedro", "caoba", "huanacaxtle", "olmo",
    "marmol", "mármol", "travertino", "bejuco", "ratan", "ratán",
)


def _rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _describe_rgb_name(rgb: Tuple[int, int, int], *, is_wood: bool = False) -> str:
    r, g, b = (int(round(c)) for c in rgb)
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    mx, mn = max(r, g, b), min(r, g, b)
    sat = (mx - mn) / max(1.0, float(mx))

    if is_wood:
        if luma < 52:
            return "deep dark espresso brown"
        if luma < 85:
            return "dark walnut brown" if r >= b + 8 else "dark charcoal-stained wood"
        if luma < 125:
            if r - b > 30 and g > b + 12:
                return "medium warm chestnut-walnut brown"
            if r - b > 15:
                return "medium natural walnut-taupe wood"
            return "smoky grey-brown wood"
        if luma < 170:
            if r - b > 35:
                return "warm honey-amber parota wood"
            if r - b > 16:
                return "warm natural oak-beige wood"
            return "weathered greige-ash wood"
        if r - b > 18:
            return "pale natural blond oak"
        return "bleached pale ivory-ash wood"

    if sat < 0.10:
        if luma > 228:
            return "pure bright ivory-white"
        if luma > 195:
            return "soft warm off-white" if r >= b + 3 else "cool light alabaster"
        if luma > 150:
            return "light neutral grey" if abs(r - b) <= 6 else ("warm stone greige" if r > b else "cool silver grey")
        if luma > 100:
            return "medium neutral grey" if abs(r - b) <= 6 else ("warm taupe-grey" if r > b else "cool slate grey")
        if luma > 55:
            return "deep charcoal grey"
        return "jet charcoal-black"

    if r >= g >= b:
        if luma > 205:
            return "warm cream ivory"
        if luma > 165:
            return "warm oatmeal sand beige" if sat < 0.28 else "warm honey apricot"
        if luma > 115:
            return "warm camel-taupe" if g - b > 12 else "warm terracotta-rose"
        if luma > 68:
            return "rich cognac-terracotta" if sat > 0.38 else "warm cocoa brown"
        return "deep espresso brown"
    if r >= b and r >= g:
        if luma > 165:
            return "soft blush-mauve"
        if luma > 95:
            return "muted rose-burgundy"
        return "deep wine-burgundy"
    if g >= r and g >= b:
        if luma > 175:
            return "pale sage mist"
        if luma > 110:
            return "muted olive-sage green"
        return "deep forest-emerald green"
    # Blue-dominant
    if luma > 175:
        return "pale powder sky blue"
    if luma > 110:
        return "muted denim-slate blue"
    return "deep navy-indigo blue"


def _patch_flatness_penalty(im: Image.Image) -> Tuple[float, float]:
    """Evalúa (score_menor_es_mejor, macro_std) penalizando dobleces, sombras inclinadas y brillos quemados."""
    small = im.resize((96, 96), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.float32)
    gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    # macro_std mide bloques/sombras grandes (dobleces, pliegues, rampas de luz)
    m24 = np.asarray(
        Image.fromarray(np.clip(gray, 0, 255).astype(np.uint8), mode="L").resize((24, 24), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )
    macro_std = float(np.std(m24))
    # Diferencia entre los 4 cuadrantes (los dobleces triangulares crean fuertes gradientes)
    q_means = [
        float(np.mean(gray[:48, :48])),
        float(np.mean(gray[:48, 48:])),
        float(np.mean(gray[48:, :48])),
        float(np.mean(gray[48:, 48:])),
    ]
    quad_spread = max(q_means) - min(q_means)
    # Penaliza píxeles quemados (RGB >= 248) típicos de solapas levantadas con luz rasante
    clip_frac = float(np.mean(np.max(arr, axis=2) >= 248.0))
    # Penaliza también zonas casi lisas sin nada de señal (p. ej. fondo blanco sólido)
    local_std = float(np.std(gray))
    blank_pen = 40.0 if local_std < 1.0 else 0.0
    score = macro_std * 2.2 + quad_spread * 1.4 + clip_frac * 80.0 + blank_pen
    return score, macro_std


def _crop_swatch_rgb(sample_bytes: bytes) -> Optional[Image.Image]:
    """Recorta una zona plana y representativa de la muestra (evita marcos de captura, solapas/dobleces triangulares y marcas de agua)."""
    if not sample_bytes or len(sample_bytes) < 32:
        return None
    try:
        im = Image.open(io.BytesIO(bytes(sample_bytes)))
        im = ImageOps.exif_transpose(im).convert("RGB")
    except Exception:
        return None

    # 0. Quitar marcos oscuros/scrollbars/bordes quemados de capturas antes de medir color y patrón
    roi_source = bytes(sample_bytes)
    try:
        from services.fabric_scale_sheet_v9 import strip_non_fabric_borders

        stripped = strip_non_fabric_borders(im)
        if stripped.size != im.size:
            im = stripped
            buf = io.BytesIO()
            im.save(buf, format="PNG", compress_level=1)
            roi_source = buf.getvalue()
    except Exception:
        pass

    w, h = im.size
    if w < 48 or h < 48:
        return im

    candidates: List[Image.Image] = []

    # 1. Candidatos desde extract_clean_swatch_roi_v8 (sin modificar V8)
    try:
        from services.fabric_composer_v8 import extract_clean_swatch_roi_v8

        roi = extract_clean_swatch_roi_v8(roi_source)
        if roi is not None:
            if getattr(roi, "crop", None) is not None:
                candidates.append(roi.crop.convert("RGB"))
            if getattr(roi, "secondary_crop", None) is not None:
                candidates.append(roi.secondary_crop.convert("RGB"))
    except Exception:
        pass

    # 2. Cuadrícula interior evitando bordes extremos y la esquina inferior derecha (marcas/etiquetas)
    side = max(48, int(min(w, h) * 0.28))
    xs = (int(w * 0.06), int((w - side) * 0.5), int(w * 0.94 - side))
    ys = (int(h * 0.06), int((h - side) * 0.5), int(h * 0.90 - side))
    for yi, y0 in enumerate(ys):
        for xi, x0 in enumerate(xs):
            # Saltar esquina inferior derecha (suelen traer parche/logo/etiqueta)
            if yi == 2 and xi == 2:
                continue
            x1, y1 = min(w, x0 + side), min(h, y0 + side)
            x0, y0 = max(0, x1 - side), max(0, y1 - side)
            if x1 - x0 >= 40 and y1 - y0 >= 40:
                candidates.append(im.crop((x0, y0, x1, y1)))

    if not candidates:
        mx, my = int(w * 0.08), int(h * 0.08)
        return im.crop((mx, my, w - mx, h - my))

    # Elegir el recorte más plano, uniforme y sin brillos quemados
    scored = [(_patch_flatness_penalty(c)[0], idx, c) for idx, c in enumerate(candidates)]
    scored.sort(key=lambda t: (t[0], t[1]))
    return scored[0][2]


def _extract_palette_bands(arr_rgb: np.ndarray, *, is_wood: bool, max_bands: int = 4) -> List[Dict[str, Any]]:
    """Extrae hasta 4 bandas cromáticas exactas (HEX + RGB + %) directamente de píxeles reales sin alterar color."""
    flat = arr_rgb.reshape(-1, 3).astype(np.float32)
    if flat.size == 0:
        return []

    luma = 0.299 * flat[:, 0] + 0.587 * flat[:, 1] + 0.114 * flat[:, 2]
    # Cuantizar en percentiles de luminancia + agrupación simple por distancia RGB para preservar tonos contrastantes reales
    pil_small = Image.fromarray(arr_rgb.astype(np.uint8), mode="RGB").resize(
        (min(140, arr_rgb.shape[1]), min(140, arr_rgb.shape[0])),
        Image.Resampling.BILINEAR,
    )
    quant = pil_small.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
    pal = quant.getpalette() or []
    counts = quant.getcolors() or []
    total_px = float(sum(c for c, _ in counts)) or 1.0

    raw_clusters: List[Dict[str, Any]] = []
    for cnt, idx in sorted(counts, key=lambda x: x[0], reverse=True):
        base = idx * 3
        if base + 2 >= len(pal):
            continue
        rgb = (int(pal[base]), int(pal[base + 1]), int(pal[base + 2]))
        pct = round((cnt / total_px) * 100.0, 1)
        if pct < 2.5 and raw_clusters:
            continue
        # Fusionar bandas casi idénticas (distancia euclidiana RGB < 16) para dejar colores realmente distintos
        merged_flag = False
        for existing in raw_clusters:
            er, eg, eb = existing["rgb"]
            dist = ((rgb[0] - er) ** 2 + (rgb[1] - eg) ** 2 + (rgb[2] - eb) ** 2) ** 0.5
            if dist < 16.0:
                existing["share_pct"] = round(existing["share_pct"] + pct, 1)
                merged_flag = True
                break
        if not merged_flag:
            raw_clusters.append({
                "rgb": rgb,
                "hex": _rgb_to_hex(rgb),
                "share_pct": pct,
                "name": _describe_rgb_name(rgb, is_wood=is_wood),
                "luma": round(0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2], 1),
            })

    if not raw_clusters:
        med = tuple(int(round(v)) for v in np.median(flat, axis=0))
        raw_clusters.append({
            "rgb": med,
            "hex": _rgb_to_hex(med),
            "share_pct": 100.0,
            "name": _describe_rgb_name(med, is_wood=is_wood),
            "luma": float(np.median(luma)),
        })

    # Re-ordenar por área y conservar los 4 tonos principales (más el tono extremo más oscuro/claro si aporta líneas/vetas)
    raw_clusters.sort(key=lambda b: b["share_pct"], reverse=True)
    selected = raw_clusters[:max_bands]
    # Normalizar suma aproximada a 100%
    tot_sel = sum(b["share_pct"] for b in selected) or 100.0
    for b in selected:
        b["share_pct"] = round((b["share_pct"] / tot_sel) * 100.0, 1)
    return selected


def _analyze_structure_metrics(arr_rgb: np.ndarray) -> Dict[str, float]:
    """Mide direccionalidad de líneas/vetas (H vs V), contraste de figuras y micro-relieve sobre luminancia real."""
    gray = (
        0.299 * arr_rgb[:, :, 0].astype(np.float32)
        + 0.587 * arr_rgb[:, :, 1].astype(np.float32)
        + 0.114 * arr_rgb[:, :, 2].astype(np.float32)
    )
    h, w = gray.shape
    if h < 8 or w < 8:
        return {
            "gx": 0.0,
            "gy": 0.0,
            "anisotropy": 1.0,
            "row_std": 0.0,
            "col_std": 0.0,
            "global_std": 0.0,
            "p95_p05": 0.0,
            "local_energy": 0.0,
            "mid_band_std": 0.0,
        }

    dx = np.abs(np.diff(gray, axis=1))
    dy = np.abs(np.diff(gray, axis=0))
    gx = float(np.mean(dx))
    gy = float(np.mean(dy))
    row_profile = np.mean(gray, axis=1)
    col_profile = np.mean(gray, axis=0)
    row_std = float(np.std(row_profile))
    col_std = float(np.std(col_profile))
    global_std = float(np.std(gray))
    p95_p05 = float(np.percentile(gray, 95) - np.percentile(gray, 5))
    anisotropy = (max(gx, gy) + 0.5) / (min(gx, gy) + 0.5)

    # Mide si el patrón tiene bloques/figuras macro (comparando downscale 16x16 vs varianza total)
    small = np.array(
        Image.fromarray(np.clip(gray, 0, 255).astype(np.uint8), mode="L").resize((24, 24), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )
    macro_std = float(np.std(small))

    # Energía pasa-banda media (blur σ2 - blur σ8): relieve orgánico/jacquard real vs. micro-trama lisa
    try:
        from services.fabric_scale_sheet_v9 import gaussian_blur_float

        mid_band_std = float(np.std(gaussian_blur_float(gray, 2.0) - gaussian_blur_float(gray, 8.0)))
    except Exception:
        mid_band_std = 0.0

    return {
        "gx": round(gx, 2),
        "gy": round(gy, 2),
        "anisotropy": round(anisotropy, 2),
        "row_std": round(row_std, 2),
        "col_std": round(col_std, 2),
        "global_std": round(global_std, 2),
        "macro_std": round(macro_std, 2),
        "p95_p05": round(p95_p05, 2),
        "local_energy": round(gx + gy, 2),
        "mid_band_std": round(mid_band_std, 3),
    }


def analyze_swatch_exact(
    sample_bytes: Optional[bytes],
    *,
    material_type: str = "fabric",
    sample_name: str = "",
) -> Dict[str, Any]:
    """
    Analiza exactamente los píxeles de una muestra de TELA o MADERA con boost=0.0 (0% cambio de tono).
    Funciona 100% offline/local (sin GEMINI_API_KEY) y nunca aplana líneas, figuras ni vetas.
    """
    mtype_norm = "wood" if any(k in (material_type or "").lower() for k in ("wood", "madera", "acabad", "timber")) else "fabric"
    clean_name = os.path.splitext(str(sample_name or "").strip())[0].replace("_", " ").strip()
    if not clean_name:
        clean_name = "Muestra de madera" if mtype_norm == "wood" else "Muestra de tela"
    name_low = clean_name.lower()

    crop = _crop_swatch_rgb(sample_bytes) if sample_bytes else None
    if crop is None:
        if mtype_norm == "wood":
            return {
                "name": clean_name,
                "material_type": "wood",
                "mean_hex": "",
                "mean_rgb": None,
                "palette_hex": [],
                "palette_bands": [],
                "palette_summary": "",
                "color_description": "exact original stain tone & dark veins (0% shift)",
                "texture_detail": "natural continuous wood grain lines, figures & pores",
                "pattern_and_figures": "exact wood grain lines, dark streaks, cathedral figures & pores",
                "has_visible_pattern": True,
                "pattern_kind": "wood_cathedral_grain",
                "finish_type": "Natural satin-matte",
            }
        return {
            "name": clean_name,
            "material_type": "fabric",
            "mean_hex": "",
            "mean_rgb": None,
            "palette_hex": [],
            "palette_bands": [],
            "palette_summary": "",
            "color_description": "exact original hue & multi-tone threads (0% shift)",
            "texture_detail": "exact woven fiber texture & relief from swatch",
            "pattern_and_figures": "exact lines, stripes, motifs & thread weave from swatch",
            "has_visible_pattern": any(k in name_low for k in _FABRIC_PATTERN_KEYWORDS),
            "pattern_kind": "micro_weave",
            "finish_type": "Natural matte textile",
        }

    # Redimensionar a máximo 256px para análisis determinista en <15ms sin perder líneas ni micro-textura
    w0, h0 = crop.size
    if max(w0, h0) > 256:
        ratio = 256.0 / float(max(w0, h0))
        work = crop.resize((max(16, int(w0 * ratio)), max(16, int(h0 * ratio))), Image.Resampling.LANCZOS)
    else:
        work = crop

    arr = np.asarray(work, dtype=np.uint8)
    is_wood = mtype_norm == "wood"
    bands = _extract_palette_bands(arr, is_wood=is_wood, max_bands=4)
    metrics = _analyze_structure_metrics(arr)

    mean_rgb = tuple(int(round(v)) for v in np.mean(arr.reshape(-1, 3), axis=0))
    mean_hex = _rgb_to_hex(mean_rgb)
    palette_hex = [b["hex"] for b in bands]
    palette_parts = [
        f"{b['hex']} ({b['name']}, {int(round(b['share_pct']))}%)"
        for b in bands
    ]
    palette_summary = ", ".join(palette_parts)

    # Detección cromática multitono real: separar croma/tono real de simples sombras de luz en un tejido liso
    max_band_dist = 0.0
    max_chroma_dist = 0.0
    for i in range(len(bands)):
        for j in range(i + 1, len(bands)):
            r1, g1, b1 = bands[i]["rgb"]
            r2, g2, b2 = bands[j]["rgb"]
            d = ((r1 - r2) ** 2 + (g1 - g2) ** 2 + (b1 - b2) ** 2) ** 0.5
            if d > max_band_dist:
                max_band_dist = d
            l1 = 0.299 * r1 + 0.587 * g1 + 0.114 * b1
            l2 = 0.299 * r2 + 0.587 * g2 + 0.114 * b2
            cd = (((r1 - l1) - (r2 - l2)) ** 2 + ((g1 - l1) - (g2 - l2)) ** 2 + ((b1 - l1) - (b2 - l2)) ** 2) ** 0.5
            if cd > max_chroma_dist:
                max_chroma_dist = cd

    if is_wood:
        # Clasificación de vetas y figuras en madera
        gx, gy = metrics["gx"], metrics["gy"]
        row_std, col_std = metrics["row_std"], metrics["col_std"]
        p_span = metrics["p95_p05"]
        macro_std = metrics["macro_std"]

        if p_span >= 45 or max_band_dist >= 48:
            grain_intensity = "bold, high-contrast organic dark grain veins and tonal streaks"
        elif p_span >= 22 or max_band_dist >= 26:
            grain_intensity = "clearly visible natural wood grain lines and tonal banding"
        else:
            grain_intensity = "fine subtle wood grain lines and delicate natural pores"

        if (col_std > row_std * 1.45 and col_std >= 7.0) or (gx > gy * 1.38):
            pattern_kind = "wood_linear_grain"
            grain_fig = (
                f"distinct longitudinal vertical grain lines and parallel fiber veins ({grain_intensity}); "
                "reproduce EVERY dark grain line, tonal streak, and pore flow faithfully (vertical on legs, horizontal on rails/aprons)"
            )
        elif (row_std > col_std * 1.45 and row_std >= 7.0) or (gy > gx * 1.38):
            pattern_kind = "wood_linear_grain"
            grain_fig = (
                f"distinct linear parallel grain striations and fiber bands ({grain_intensity}); "
                "reproduce EVERY grain line, tonal streak, and pore structure faithfully aligned anatomically to each wooden part"
            )
        elif macro_std >= 14.0 or any(k in name_low for k in _WOOD_CATHEDRAL_KEYWORDS):
            pattern_kind = "wood_cathedral_grain"
            grain_fig = (
                f"rich organic cathedral arches, wavy curved grain figures, natural knots, and multi-tone vein bands ({grain_intensity}); "
                "NEVER smooth or flatten into uniform solid brown paint"
            )
        else:
            pattern_kind = "wood_fine_grain"
            grain_fig = (
                f"authentic fine wood grain flow, micro-pores, and subtle natural tonal variation ({grain_intensity}); "
                "NEVER flatten into plastic or solid painted color"
            )

        # Estimación de brillo/acabado
        high_spec = float(np.mean(arr > 238))
        if any(k in name_low for k in ("brill", "gloss", "laca brillo")):
            finish = "Glossy lacquer finish"
        elif any(k in name_low for k in ("mate", "matte", "natural", "crudo", "raw")):
            finish = "Natural dead-matte / low-sheen wood finish"
        elif high_spec > 0.08:
            finish = "Semi-gloss satin wood lacquer"
        else:
            finish = "Natural satin-matte wood finish"

        darkest = min(bands, key=lambda b: b["luma"])
        lightest = max(bands, key=lambda b: b["luma"])
        color_desc = (
            f"exact real wood palette centered at {mean_hex} ({_describe_rgb_name(mean_rgb, is_wood=True)}): "
            f"{palette_summary}; grain veins at {darkest['hex']} and warm wood highlights at {lightest['hex']} "
            "(0% yellowing, 0% orange shift, 0% darkening)"
        )
        return {
            "name": clean_name,
            "material_type": "wood",
            "mean_hex": mean_hex,
            "mean_rgb": mean_rgb,
            "palette_hex": palette_hex,
            "palette_bands": bands,
            "palette_summary": palette_summary,
            "color_description": color_desc,
            "texture_detail": f"{grain_fig}; {finish}",
            "pattern_and_figures": grain_fig,
            "has_visible_pattern": True,
            "pattern_kind": pattern_kind,
            "finish_type": finish,
            "metrics": metrics,
        }

    # --- TELA / TAPICERÍA ---
    gx, gy = metrics["gx"], metrics["gy"]
    row_std, col_std = metrics["row_std"], metrics["col_std"]
    global_std = metrics["global_std"]
    macro_std = metrics["macro_std"]
    p_span = metrics["p95_p05"]
    local_e = metrics["local_energy"]
    mid_band_std = float(metrics.get("mid_band_std", 0.0))

    kw_stripe = any(k in name_low for k in _FABRIC_STRIPE_KEYWORDS)
    kw_geom = any(k in name_low for k in _FABRIC_GEOM_KEYWORDS)
    has_chroma_contrast = max_chroma_dist >= 14.0

    # Clasificar líneas/rayas vs figuras geométricas/jacquard vs relieve multitono real vs trama orgánica vs micro-tejido liso
    if (col_std >= 11.0 and col_std > row_std * 1.55) or (kw_stripe and col_std >= row_std):
        pattern_kind = "stripes_vertical"
        has_visible_pattern = True
        pat_desc = (
            "VISIBLE VERTICAL STRIPES / PARALLEL RIBBED LINES — preserve 100% of every vertical stripe, "
            "line spacing, width rhythm, and exact alternating thread colors across backrest, seat, arms, and base; "
            "NEVER blur, erase, or compress stripes into a flat solid color"
        )
        tex_desc = (
            "crisp directional vertical ribbed/striped woven upholstery with visible linear channels and multi-tone yarn threads"
        )
    elif (row_std >= 11.0 and row_std > col_std * 1.55) or (kw_stripe and row_std > col_std):
        pattern_kind = "stripes_horizontal"
        has_visible_pattern = True
        pat_desc = (
            "VISIBLE HORIZONTAL STRIPES / PARALLEL LINEAR BANDS — preserve 100% of every horizontal line, "
            "stripe spacing, and exact alternating thread colors continuously across all cushions and shell; "
            "NEVER blur, erase, or compress stripes into a flat solid color"
        )
        tex_desc = (
            "crisp directional horizontal striped/banded woven upholstery with visible linear motif and yarn depth"
        )
    elif (
        (row_std >= 9.0 and col_std >= 9.0 and macro_std >= 13.0)
        or (macro_std >= 18.0 and max_band_dist >= 36.0)
        or kw_geom
    ):
        pattern_kind = "geometric_figures"
        has_visible_pattern = True
        pat_desc = (
            "VISIBLE GEOMETRIC / JACQUARD FIGURES & WOVEN MOTIFS — preserve 100% of the exact figure shapes, "
            "lines, symmetry, repeat rhythm, and multi-tone thread contrast from the swatch; "
            "NEVER flatten, wash out, or turn the patterned figures into a plain solid color"
        )
        tex_desc = (
            "woven geometric/jacquard pattern matching the exact swatch motif and thread contrast"
        )
    elif (has_chroma_contrast and max_band_dist >= 34.0 and p_span >= 40.0) or (local_e >= 24.0 and macro_std >= 12.0):
        pattern_kind = "jacquard_relief"
        has_visible_pattern = True
        pat_desc = (
            "multi-tone heathered/textured woven upholstery — preserve the exact yarn speckles, fine weave structure, "
            "and multi-tone thread contrast from the swatch without inventing extra shapes or smoothing into flat paint"
        )
        tex_desc = (
            "multi-tone woven upholstery matching the exact yarn color mix and weave scale of the swatch"
        )
    elif mid_band_std >= 2.2 and p_span >= 18.0 and global_std >= 5.5:
        pattern_kind = "organic_textured_weave"
        has_visible_pattern = True
        pat_desc = "organic interlaced weave relief & tonal variation at true furniture scale (never flat paint)"
        tex_desc = "organic jacquard/bouclé upholstery weave with soft sculpted relief"
    else:
        pattern_kind = "micro_weave"
        has_visible_pattern = False
        pat_desc = ""
        tex_desc = "fine uniform plain-weave upholstery micro-threads"

    # Para telas lisas / monocromáticas (croma bajo), colapsar sombras del macro a UN solo tono exacto
    # evitando inventar una paleta moteada de 4 colores falsos (#9B968E..#CCCAC6).
    mean_name = _describe_rgb_name(mean_rgb, is_wood=False)
    if pattern_kind == "micro_weave" and max_chroma_dist < 10.0:
        palette_summary = f"{mean_hex} ({mean_name}, uniform)"
        palette_hex = [mean_hex]
        color_desc = (
            f"uniform exact color {mean_hex} ({mean_name}) — STRICT 0% color/hue/brightness shift, no mottling"
        )
    elif pattern_kind == "organic_textured_weave" and max_chroma_dist < 10.0:
        if p_span >= 22.0 and len(bands) >= 2:
            lightest = max(bands, key=lambda b: b["luma"])
            darkest = min(bands, key=lambda b: b["luma"])
            compact_hex: List[str] = []
            for hx in (mean_hex, lightest["hex"], darkest["hex"]):
                if hx and hx not in compact_hex:
                    compact_hex.append(hx)
            palette_hex = compact_hex
            if len(compact_hex) >= 2:
                palette_summary = (
                    f"{mean_hex} ({mean_name}; woven highs {lightest['hex']} / valleys {darkest['hex']})"
                )
            else:
                palette_summary = f"{mean_hex} ({mean_name})"
        else:
            palette_hex = [mean_hex]
            palette_summary = f"{mean_hex} ({mean_name})"
        color_desc = (
            f"exact real fabric color palette centered at {mean_hex} ({mean_name}): "
            f"{palette_summary} (STRICT 0% color/hue/brightness shift — match exact swatch RGB/HEX)"
        )
    else:
        color_desc = (
            f"exact real fabric color palette centered at {mean_hex} ({mean_name}): "
            f"{palette_summary} (STRICT 0% color/hue/brightness shift — match exact swatch RGB/HEX)"
        )

    return {
        "name": clean_name,
        "material_type": "fabric",
        "mean_hex": mean_hex,
        "mean_rgb": mean_rgb,
        "palette_hex": palette_hex,
        "palette_bands": bands,
        "palette_summary": palette_summary,
        "color_description": color_desc,
        "texture_detail": tex_desc,
        "pattern_and_figures": pat_desc,
        "has_visible_pattern": has_visible_pattern,
        "pattern_kind": pattern_kind,
        "finish_type": "Natural matte woven textile",
        "metrics": metrics,
    }


def format_fabric_fidelity_en(
    slot_ref: str,
    fa: Dict[str, Any],
    label: str = "",
    scale_sheet_ref: str = "",
) -> str:
    """Construye el bloque compacto de tapicería en inglés estilo V1 mejorado: color real + escala física real (con hoja mosaico opcional) + física DSLR real."""
    f_name = str(fa.get("name") or label or "fabric swatch").strip()
    pal = str(fa.get("palette_summary") or "").strip()
    vis_col = str(fa.get("vision_color_description") or "").strip()
    f_col = str(fa.get("color_description") or "").strip()
    f_tex = str(fa.get("vision_texture_detail") or fa.get("texture_detail") or "").strip()
    f_pat = str(fa.get("pattern_and_figures") or "").strip()
    has_pat = bool(fa.get("has_visible_pattern"))
    pat_kind = str(fa.get("pattern_kind") or "micro_weave")
    scale_ref = str(scale_sheet_ref or "").strip()

    if pal and vis_col:
        color_clause = f"COLOR: {pal} ({vis_col})"
    elif pal:
        color_clause = f"COLOR: {pal}"
    else:
        color_clause = f"COLOR: {vis_col or f_col or '0% shift'}"

    if has_pat and f_pat:
        pattern_clause = (
            f" | LINES/FIGURES: {f_pat}"
            + (f" | TEXTURE: {f_tex}" if f_tex and f_tex != f_pat else "")
        )
    elif f_tex:
        pattern_clause = f" | TEXTURE: {f_tex}"
    else:
        pattern_clause = ""

    if scale_ref:
        # Extraer etiqueta corta ("Image 3") para evitar repetir el nombre completo 3 veces
        short_sref = re.split(r'["(]', scale_ref, maxsplit=1)[0].strip() or "scale sheet"
        if has_pat and pat_kind in ("stripes_vertical", "stripes_horizontal", "geometric_figures"):
            scale_clause = (
                f"SCALE ({short_sref}): real-furniture repeat (NEVER background); "
                "DO NOT crush or erase the lines/stripes/figures; wrap crisply along 3D contours."
            )
        elif pat_kind == "organic_textured_weave":
            scale_clause = (
                f"SCALE ({short_sref}): ~97% macro reduction (NEVER background), "
                "preserve organic weave relief, never flat paint."
            )
        elif has_pat:
            scale_clause = (
                f"SCALE ({short_sref}): ~97% macro reduction (NEVER background), crisp weave, no embossed shapes."
            )
        else:
            scale_clause = (
                f"SCALE ({short_sref}): ~97% macro reduction (NEVER background; no oversized weave, no invented relief/squiggles, no flat paint)."
            )
        header_ref = f"{slot_ref} + {scale_ref} — {f_name}"
    else:
        if has_pat and pat_kind in ("stripes_vertical", "stripes_horizontal", "geometric_figures"):
            scale_clause = "DO NOT crush or erase the lines/stripes/figures; wrap crisply along 3D contours."
        elif pat_kind == "organic_textured_weave":
            scale_clause = "Scale ~95%–97% to furniture distance, preserve interlaced weave relief (never giant macro, never flat paint)."
        elif has_pat:
            scale_clause = "Scale ~90%–94%, crisp weave, no embossed shapes."
        else:
            scale_clause = "Scale ~97% (no oversized weave, no invented relief/squiggles, no flat paint)."
        header_ref = f"{slot_ref} — {f_name}"

    dyn_parts: List[str] = []
    up_zones = [str(z).strip() for z in (fa.get("upholstered_zones") or []) if str(z or "").strip()]
    prot_zones = [str(z).strip() for z in (fa.get("protected_zones") or []) if str(z or "").strip()]
    if up_zones:
        dyn_parts.append("ZONES: " + ", ".join(up_zones[:5])[:80])
    if prot_zones:
        dyn_parts.append("KEEP: " + ", ".join(prot_zones[:4])[:70])
    dyn_dir = str(fa.get("dynamic_pair_directive") or "").strip()
    if dyn_dir:
        dyn_parts.append(dyn_dir[:200])
    dyn_clause = (" " + " | ".join(dyn_parts) + ".") if dyn_parts else ""

    return (
        f"UPHOLSTERY ({header_ref}): 100% EL CASCO COMPLETO "
        f"(backrest, armrests, sides, base) & ALL cushions. {color_clause}{pattern_clause}. {scale_clause}"
        f"{dyn_clause} "
        "DSLR REALISM: 3D weave wrap, seams, real folds (no CGI). "
        "Ignore folded corners, triangular flaps & shadows; 0% shift; legs untouched."
    )


def format_fabric_fidelity_es(ref_name: str, fa: Dict[str, Any], label: str = "") -> str:
    """Construye el bloque de tapicería en español fiel a V1: color exacto, escala ~97% en telas lisas e ignora dobleces."""
    f_name = str(fa.get("name") or label or ref_name or "Muestra de tela").strip()
    pal = str(fa.get("palette_summary") or "").strip()
    mean_hex = str(fa.get("mean_hex") or "").strip()
    f_tex = str(fa.get("vision_texture_detail") or fa.get("texture_detail") or "").strip()
    f_pat = str(fa.get("pattern_and_figures") or "").strip()
    has_pat = bool(fa.get("has_visible_pattern"))
    pat_kind = str(fa.get("pattern_kind") or "micro_weave")

    pal_txt = f" Tono exacto de la muestra (0% cambio de color/tono): {pal}." if pal else (
        f" Tono exacto {mean_hex} (0% cambio de color)." if mean_hex else " 0% cambio de tono respecto a la muestra."
    )
    if has_pat and pat_kind in ("stripes_vertical", "stripes_horizontal", "geometric_figures"):
        scale_es = (
            f" LÍNEAS Y FIGURAS VISIBLES OBLIGATORIAS: conserva 100% visibles y nítidas todas las rayas, líneas, figuras, "
            f"y contraste multitono de la muestra ({f_pat}) a escala real del mueble — PROHIBIDO borrar, difuminar o aplanar las líneas/figuras a un color liso."
        )
    elif has_pat:
        scale_es = (
            f" TEXTURA MULTITONO: conserva el tejido y matices reales de la muestra ({f_pat}) "
            "a escala realista del mueble (~90%–95% reducción de macro) sin inventar figuras ni relieves falsos."
        )
    else:
        tex_hint = f" ({f_tex})" if f_tex else ""
        scale_es = (
            f" MICRO-ESCALA REAL (~97% reducción de macro a distancia real){tex_hint}: tejido fino y uniforme, "
            "PROHIBIDO inventar relieves, ondas, manchas o figuras que no estén en la tela, y sin aplanar a color liso."
        )

    return (
        f"CAMBIO DE TELA ACTIVO ({f_name}): Retapiza 100% UNIFORMEMENTE TODO EL CASCO TAPIZADO "
        "(respaldo exterior e interior, descansabrazos, laterales, faldón/base) y TODOS los cojines con la muestra de tela adjunta."
        f"{pal_txt}{scale_es} Ignora dobleces, esquinas dobladas, pliegues, sombras inclinadas o etiquetas de la foto de muestra. "
        "Protege estrictamente patas/bases de madera o metal (cero tinte sobre madera/metal) y nunca dejes tela en el fondo."
    )


def format_wood_fidelity_en(slot_ref: str, wa: Dict[str, Any], label: str = "") -> str:
    """Construye el bloque compacto de madera en inglés con paleta HEX/RGB exacta, líneas/vetas/catedrales y acabado."""
    w_name = str(wa.get("name") or label or "wood swatch").strip()
    pal = str(wa.get("palette_summary") or "").strip()
    w_col = str(wa.get("color_description") or "").strip()
    w_pat = str(wa.get("pattern_and_figures") or wa.get("texture_detail") or "").strip()
    w_fin = str(wa.get("finish_type") or "").strip()

    color_clause = f"COLOR: {pal}" if pal else f"COLOR: {w_col or '0% tone/orange shift'}"
    grain_clause = f" | GRAIN LINES, FIGURES & TEXTURE: {w_pat}" if w_pat else ""
    fin_clause = f" | FINISH: {w_fin}" if w_fin else ""

    return (
        f"WOOD ({slot_ref} — {w_name}): Wooden legs/frame/base ONLY (vertical on legs, horizontal on rails). "
        f"{color_clause}{grain_clause}{fin_clause}. No glare; 0% tone shift; never flat brown; upholstery untouched."
    )


def format_wood_fidelity_es(ref_name: str, wa: Dict[str, Any], label: str = "") -> str:
    """Construye el bloque de madera en español con paleta HEX/RGB exacta, líneas/vetas/figuras y acabado."""
    w_name = str(wa.get("name") or label or ref_name or "Muestra de madera").strip()
    pal = str(wa.get("palette_summary") or "").strip()
    w_pat = str(wa.get("pattern_and_figures") or wa.get("texture_detail") or "").strip()
    w_fin = str(wa.get("finish_type") or "acabado mate/satinado natural").strip()

    pal_txt = f" Paleta real exacta de la madera (0% cambio de tono ni amarillamiento/naranja): {pal}." if pal else " 0% cambio de tono respecto a la muestra."
    grain_txt = f" VETAS, LÍNEAS Y FIGURAS OBLIGATORIAS: reproduce fielmente las vetas oscuras, líneas, figuras/catedrales y poros reales ({w_pat}) con {w_fin} — PROHIBIDO suavizar o aplanar a café liso." if w_pat else ""

    return (
        f"CAMBIO DE MADERA ACTIVO ({w_name}): Aplica fielmente el tono exacto, dirección anatómica de veta (vertical en patas, horizontal en travesaños/cubiertas) "
        f"y textura de la muestra de madera adjunta en todas las piezas de madera.{pal_txt}{grain_txt} "
        "Protege 100% las áreas tapizadas."
    )


_GENERIC_STEMS = frozenset({
    "foto", "mueble", "img", "image", "tela", "madera", "muestra", "swatch",
    "vista", "front", "frontal", "lateral", "trasera", "rear", "back", "side",
})

_COMMON_MATERIAL_WORDS = frozenset({
    "NOGAL", "PAROTA", "ENCINO", "ROBLE", "TECA", "FRESNO", "TZALAM", "CEDRO",
    "CAOBA", "OLMO", "BEJUCO", "RATAN", "MARMOL", "MADERA", "TELA", "LINO",
    "BOUCLE", "VELVET", "TERCIOPELO", "PIEL", "CUERO", "NATURAL", "BLANCO",
    "NEGRO", "GRIS", "BEIGE", "ARENA", "CREMA", "IVORY", "HUESO", "TAUPE",
    "CAFE", "NUEZ", "MIEL", "TABACO", "AVENA", "PERLA", "OXFORD",
})

_SWATCH_CATALOG_PREFIXES = ("TELA", "MADERA", "MUESTRA", "SWATCH", "TAPIZ")


def _norm_alnum_upper(text: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "", str(text or "").upper())


def _extract_candidate_sku_tokens(filename: str) -> List[str]:
    stem = os.path.splitext(os.path.basename(str(filename or "").strip()))[0].strip()
    if not stem:
        return []
    tokens: List[str] = []
    full_norm = _norm_alnum_upper(stem)
    if len(full_norm) >= 5 and full_norm not in _COMMON_MATERIAL_WORDS:
        tokens.append(full_norm)
    parts = [p for p in re.split(r"[\s_\-\.]+", stem) if p]
    if parts:
        head = _norm_alnum_upper(parts[0])
        if len(head) >= 5 and head not in _COMMON_MATERIAL_WORDS and head not in tokens:
            tokens.append(head)
    return tokens


def _default_cached_sku_lookup(sku_token: str) -> Optional[Dict[str, Any]]:
    """Busca un SKU únicamente en cachés locales en memoria/disco (CERO llamadas de red)."""
    key = str(sku_token or "").strip().upper()
    if not key:
        return None
    try:
        from services.sheets_service import sheets_service

        for attr in ("_sku_catalog_cache", "_sku_dims_ro_cache"):
            cache_obj = getattr(sheets_service, attr, None)
            if isinstance(cache_obj, dict) and cache_obj:
                hit = cache_obj.get(key)
                if isinstance(hit, dict):
                    return hit
        # Revisar cachés locales en disco si ya existen (sin red)
        repo_static = Path(__file__).resolve().parent.parent / "static" / "sku_dimensions.json"
        disk_paths = [
            getattr(sheets_service, "_sku_disk_cache_path", None),
            repo_static,
        ]
        for dp in disk_paths:
            if not dp:
                continue
            p = Path(dp)
            if not p.is_file():
                continue
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                pool = raw.get("items") if isinstance(raw.get("items"), dict) else raw
                hit = pool.get(key)
                if isinstance(hit, dict):
                    return hit
    except Exception:
        return None
    return None


def _is_furniture_catalog_entry(entry: Dict[str, Any]) -> Tuple[bool, str]:
    tipo = str(entry.get("tipo_mueble") or entry.get("categoria") or "").strip()
    nombre = str(entry.get("nombre") or entry.get("descripcion") or "").strip()
    label = (tipo or nombre or "MUEBLE").upper()
    for pfx in _SWATCH_CATALOG_PREFIXES:
        if tipo.upper().startswith(pfx) or nombre.upper().startswith(pfx):
            return False, label
    if not tipo and not nombre:
        return False, ""
    return True, label


def validate_material_slot(
    slot_bytes: Optional[bytes],
    slot_filename: str,
    slot_kind: str,
    furniture_filenames: Sequence[str] = (),
    furniture_bytes_list: Sequence[bytes] = (),
    sku_lookup_fn: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
) -> Optional[str]:
    """
    Valida que el archivo cargado en 🪵 Madera o 🧵 Tela NO sea un mueble del catálogo
    (p. ej. GMMBANGIOPER -> BANCA) ni una copia exacta del archivo cargado en 🛋️ Mueble.
    Devuelve un mensaje de error claro en español o None si es válido.
    """
    if not slot_bytes and not str(slot_filename or "").strip():
        return None

    is_wood = "wood" in (slot_kind or "").lower() or "madera" in (slot_kind or "").lower()
    slot_label = "🪵 Madera" if is_wood else "🧵 Tela"
    mat_word = "madera" if is_wood else "tela"
    display_name = os.path.basename(str(slot_filename or "").strip()) or (
        "madera.png" if is_wood else "tela.png"
    )
    stem_display = os.path.splitext(display_name)[0].strip() or display_name

    # 1. Evitar exactamente la misma imagen cargada en Mueble (bytes idénticos)
    if slot_bytes:
        slot_hash = hashlib.sha256(bytes(slot_bytes)).hexdigest()
        for f_raw in furniture_bytes_list or ():
            if f_raw and len(f_raw) == len(slot_bytes):
                if hashlib.sha256(bytes(f_raw)).hexdigest() == slot_hash:
                    return (
                        f'⚠️ La foto "{display_name}" en {slot_label} es idéntica a la foto del mueble. '
                        f'Quítala de {slot_label} o sube únicamente la muestra real de {mat_word}.'
                    )

    # 2. Evitar mismo nombre de archivo que alguna foto cargada en Mueble
    slot_stem_norm = _norm_alnum_upper(stem_display)
    if len(slot_stem_norm) >= 4 and slot_stem_norm.lower() not in _GENERIC_STEMS:
        for fn in furniture_filenames or ():
            f_stem = os.path.splitext(os.path.basename(str(fn or "").strip()))[0]
            f_norm = _norm_alnum_upper(f_stem)
            if f_norm and f_norm == slot_stem_norm:
                return (
                    f'⚠️ "{display_name}" ya está cargado en 🛋️ Mueble y no debe ir en {slot_label}. '
                    f'Deja {slot_label} vacío o sube la muestra real de {mat_word}.'
                )

    # 3. Detectar SKUs de muebles en el catálogo local/caché (cero red)
    lookup = sku_lookup_fn if callable(sku_lookup_fn) else _default_cached_sku_lookup
    for tok in _extract_candidate_sku_tokens(display_name):
        try:
            entry = lookup(tok)
        except Exception:
            entry = None
        if isinstance(entry, dict):
            is_furn, tipo_lbl = _is_furniture_catalog_entry(entry)
            if is_furn:
                return (
                    f'⚠️ "{tok}" es un mueble ({tipo_lbl}), no una muestra de {mat_word}. '
                    f'Colócalo en 🛋️ Mueble y deja {slot_label} vacío (o sube la muestra real de {mat_word}).'
                )

    return None
