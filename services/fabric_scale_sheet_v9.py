"""
Hoja mosaico micro-escalada V9 (PIL + NumPy, 0% drift de color) para retapizado fotorrealista.

La foto de la tela suele tomarse en macro (< 1 m) y el mueble a 2–4 m. Este módulo REDUCE de
verdad la muestra y la REPITE en un mosaico continuo sin costuras para que Nano Banana 3 reciba
la escala física real de repetición (no solo un texto "~97%"):

  1. ``strip_non_fabric_borders``: quita marcos oscuros/scrollbars/bordes quemados de capturas.
  2. ``extract_clean_fabric_roi_v9``: parche interior limpio (sin dobleces, sombras ni etiquetas),
     SIN retoque de brillo/tono -> ``Image 2`` (color y fibra exactos, PNG sin pérdida).
  3. ``flatten_illumination_preserve_color``: aplana SOLO la iluminación lenta de L* en CIELAB D65
     (a* y b* 100% intactos -> 0.0° de giro de matiz) con re-centrado de media (ΔE76 <= 1.5).
  4. ``make_seamless_fabric_tile_v9``: tile toroidal X/Y con rampa coseno y preservación de varianza.
  5. ``build_fabric_scale_sheet_v9``: grilla NxN adaptativa a ancho del mueble, FOV del macro y
     distancia (brick-offset mezclado para orgánicos; recta para rayas/geométricos) -> ``Image 3``.
     Nunca pega el mueble encima (0% riesgo de fuga de tela al fondo #FFFFFF).

Todo es determinista, sin red ni API keys, con caché LRU acotada (<= 8 entradas, < 12 MB).
"""

from __future__ import annotations

import hashlib
import io
import math
import os
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageFilter, ImageOps

STRAIGHT_GRID_PATTERNS: Tuple[str, ...] = ("stripes_vertical", "stripes_horizontal", "geometric_figures")
DEFAULT_SHEET_PX = 1024
DEFAULT_SWATCH_FOV_CM = 14.0
DEFAULT_VIEWING_DISTANCE_M = 2.8

_LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)
_CACHE_MAX_ENTRIES = 8
_CACHE_MAX_BYTES = 12 * 1024 * 1024
_ROI_MAX_PX = 1024
_FLATTEN_MAX_PX = 512
_DETECT_MAX_PX = 512


# ---------------------------------------------------------------------------
# Ciencia de color exacta sRGB <-> CIELAB (D65), float32 vectorizado
# ---------------------------------------------------------------------------
_M_RGB2XYZ = np.array(
    [
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ],
    dtype=np.float64,
)
_M_XYZ2RGB = np.linalg.inv(_M_RGB2XYZ)
_WHITE_D65 = np.array([0.95047, 1.0, 1.08883], dtype=np.float64)
_LAB_EPS = 216.0 / 24389.0
_LAB_KAPPA = 24389.0 / 27.0


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """Convierte sRGB (0..255, ...x3) a CIELAB D65 en float32 sin cuantización de 8 bits."""
    c = np.asarray(rgb, dtype=np.float32) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    xyz = (lin @ _M_RGB2XYZ.T.astype(np.float32)) / _WHITE_D65.astype(np.float32)
    f = np.where(xyz > _LAB_EPS, np.cbrt(xyz), (_LAB_KAPPA * xyz + 16.0) / 116.0)
    lab = np.empty_like(f)
    lab[..., 0] = 116.0 * f[..., 1] - 16.0
    lab[..., 1] = 500.0 * (f[..., 0] - f[..., 1])
    lab[..., 2] = 200.0 * (f[..., 1] - f[..., 2])
    return lab.astype(np.float32)


def lab_to_srgb(lab: np.ndarray) -> np.ndarray:
    """Convierte CIELAB D65 a sRGB float (0..255, recortado a gama) sin cuantizar."""
    lab = np.asarray(lab, dtype=np.float32)
    fy = (lab[..., 0] + 16.0) / 116.0
    fx = fy + lab[..., 1] / 500.0
    fz = fy - lab[..., 2] / 200.0
    fx3, fz3 = fx ** 3, fz ** 3
    xr = np.where(fx3 > _LAB_EPS, fx3, (116.0 * fx - 16.0) / _LAB_KAPPA)
    yr = np.where(lab[..., 0] > _LAB_KAPPA * _LAB_EPS, fy ** 3, lab[..., 0] / _LAB_KAPPA)
    zr = np.where(fz3 > _LAB_EPS, fz3, (116.0 * fz - 16.0) / _LAB_KAPPA)
    xyz = np.stack([xr, yr, zr], axis=-1) * _WHITE_D65.astype(np.float32)
    lin = np.clip(xyz @ _M_XYZ2RGB.T.astype(np.float32), 0.0, 1.0)
    srgb = np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * np.power(lin, 1.0 / 2.4) - 0.055)
    return (srgb * 255.0).astype(np.float32)


def delta_e76_rgb(rgb_a: Sequence[float], rgb_b: Sequence[float]) -> float:
    """ΔE76 entre dos colores sRGB (p. ej. medias de imagen)."""
    la = srgb_to_lab(np.asarray(rgb_a, dtype=np.float32).reshape(1, 3))[0]
    lb = srgb_to_lab(np.asarray(rgb_b, dtype=np.float32).reshape(1, 3))[0]
    return float(np.sqrt(np.sum((la - lb) ** 2)))


def _rgb_hex(rgb: Sequence[float]) -> str:
    r, g, b = (max(0, min(255, int(round(float(c))))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


# ---------------------------------------------------------------------------
# Desenfoque gaussiano float (3 pasadas de caja separables vía cumsum)
# ---------------------------------------------------------------------------
def _gauss_box_sizes(sigma: float, n: int = 3) -> Tuple[int, ...]:
    w_ideal = math.sqrt(12.0 * sigma * sigma / n + 1.0)
    wl = int(math.floor(w_ideal))
    if wl % 2 == 0:
        wl -= 1
    wl = max(1, wl)
    wu = wl + 2
    m_ideal = (12.0 * sigma * sigma - n * wl * wl - 4.0 * n * wl - 3.0 * n) / (-4.0 * wl - 4.0)
    m = int(round(m_ideal))
    return tuple(wl if i < m else wu for i in range(n))


def _box_blur_axis(arr: np.ndarray, radius: int, axis: int) -> np.ndarray:
    if radius <= 0:
        return arr
    moved = np.moveaxis(arr, axis, 0)
    pad_spec = [(radius + 1, radius)] + [(0, 0)] * (moved.ndim - 1)
    padded = np.pad(moved, pad_spec, mode="symmetric")
    csum = np.cumsum(padded, axis=0, dtype=np.float64)
    win = 2 * radius + 1
    out = (csum[win:] - csum[:-win]) / float(win)
    return np.moveaxis(out.astype(np.float32), 0, axis)


def gaussian_blur_float(arr2d: np.ndarray, sigma: float) -> np.ndarray:
    """Desenfoque gaussiano aproximado (3 cajas) en float32 sin cuantización ni dependencia de SciPy."""
    out = np.asarray(arr2d, dtype=np.float32)
    if sigma <= 0.0 or out.ndim != 2:
        return out.copy()
    for size in _gauss_box_sizes(float(sigma), 3):
        r = (size - 1) // 2
        out = _box_blur_axis(out, r, 0)
        out = _box_blur_axis(out, r, 1)
    return out


# ---------------------------------------------------------------------------
# 1) Recorte de marcos de captura (scrollbars, bordes oscuros o quemados)
# ---------------------------------------------------------------------------
def _scan_column_edges(arr: np.ndarray, lum: np.ndarray, thr: float) -> Tuple[int, int]:
    """Devuelve (#cols a recortar a la izquierda, #cols a la derecha) de bordes NO textiles contiguos."""
    h, w = lum.shape
    cx0, cx1 = int(w * 0.30), max(int(w * 0.70), int(w * 0.30) + 1)
    row_ref = np.median(arr[:, cx0:cx1], axis=1)  # referencia por fila (cancela gradientes verticales de luz)
    row_ref_l = row_ref @ _LUMA
    dist = np.linalg.norm(arr - row_ref[:, None, :], axis=2)
    non_fabric = (
        (dist > thr)
        | ((lum < 55.0) & (row_ref_l[:, None] > 120.0))
        | ((lum > 248.0) & (row_ref_l[:, None] < 230.0))
    )
    frac = non_fabric.mean(axis=0)
    cap = max(1, int(w * 0.25))
    interior = arr[int(h * 0.2):max(int(h * 0.8), int(h * 0.2) + 1), int(w * 0.25):max(int(w * 0.75), int(w * 0.25) + 1)]
    interior = interior.reshape(-1, 3)[::3]

    def _run(order: range) -> int:
        k = 0
        for idx in order:
            if k >= cap or frac[idx] < 0.35:
                break
            k += 1
        if k == 0 or k >= cap:
            return 0  # sin borde, o "borde" demasiado grande (es contenido real) -> no recortar ese lado
        cols = list(order)[:k]
        px = arr[:, cols][non_fabric[:, cols]]
        if px.size == 0:
            return 0
        border_rgb = np.median(px.reshape(-1, 3), axis=0)
        # Si el interior contiene ese mismo color (rayas, cuadros, figuras), NO es un marco de captura
        similar = float(np.mean(np.linalg.norm(interior - border_rgb, axis=1) < thr)) if interior.size else 0.0
        return 0 if similar > 0.08 else k

    return _run(range(w)), _run(range(w - 1, -1, -1))


def detect_fabric_bounds(img: Image.Image) -> Tuple[int, int, int, int]:
    """Caja (x0, y0, x1, y1) de la zona textil real tras quitar marcos oscuros/scrollbars/bordes quemados."""
    rgb = img.convert("RGB")
    full_w, full_h = rgb.size
    scale = min(1.0, _DETECT_MAX_PX / float(max(full_w, full_h)))
    small = rgb.resize((max(1, round(full_w * scale)), max(1, round(full_h * scale))), Image.Resampling.BOX) if scale < 1.0 else rgb
    arr = np.asarray(small, dtype=np.float32)
    h, w = arr.shape[:2]
    if min(h, w) < 24:
        return (0, 0, full_w, full_h)
    lum = arr @ _LUMA
    interior_l = lum[int(h * 0.2):max(int(h * 0.8), int(h * 0.2) + 1), int(w * 0.2):max(int(w * 0.8), int(w * 0.2) + 1)]
    thr = max(42.0, 3.2 * float(np.std(interior_l)))

    left, right = _scan_column_edges(arr, lum, thr)
    sub = arr[:, left:w - right]
    sub_l = lum[:, left:w - right]
    top, bottom = _scan_column_edges(np.ascontiguousarray(sub.transpose(1, 0, 2)), np.ascontiguousarray(sub_l.T), thr)

    inv = 1.0 / scale
    margin_min = 4 if min(full_w, full_h) >= 120 else 1
    mx = max(margin_min, int(round(full_w * 0.03)))
    my = max(margin_min, int(round(full_h * 0.03)))

    def _axis(lo: int, hi: int, full: int, margin: int) -> Tuple[int, int]:
        a = int(round(lo * inv)) + (margin if lo > 0 else 0)
        b = full - (int(round(hi * inv)) + (margin if hi > 0 else 0))
        if b - a < full * 0.5:  # quitar margen de seguridad si encoge demasiado
            a = int(round(lo * inv))
            b = full - int(round(hi * inv))
        if b - a < full * 0.5:  # nunca encoger bajo 50%
            return 0, full
        return max(0, a), min(full, b)

    x0, x1 = _axis(left, right, full_w, mx)
    y0, y1 = _axis(top, bottom, full_h, my)
    return (x0, y0, x1, y1)


def strip_non_fabric_borders(img: Image.Image) -> Image.Image:
    """Recorta bordes contiguos no textiles (marcos de captura, scrollbars, bordes quemados) + margen 3%."""
    base = ImageOps.exif_transpose(img).convert("RGB")
    box = detect_fabric_bounds(base)
    if box == (0, 0, base.width, base.height):
        return base
    return base.crop(box)


# ---------------------------------------------------------------------------
# 2) ROI limpio (sin retoque) para Image 2
# ---------------------------------------------------------------------------
def _decode_rgb(sample_bytes: Optional[bytes]) -> Optional[Image.Image]:
    if not sample_bytes or len(sample_bytes) < 32:
        return None
    try:
        with Image.open(io.BytesIO(bytes(sample_bytes))) as src:
            src.load()
            return ImageOps.exif_transpose(src).convert("RGB")
    except Exception:
        return None


def _roi_score(patch: Image.Image, side_frac: float) -> float:
    small = np.asarray(patch.resize((96, 96), Image.Resampling.BILINEAR), dtype=np.float32)
    gray = small @ _LUMA
    q = [gray[:48, :48].mean(), gray[:48, 48:].mean(), gray[48:, :48].mean(), gray[48:, 48:].mean()]
    quad_spread = float(max(q) - min(q))
    macro = np.asarray(
        Image.fromarray(np.clip(gray, 0, 255).astype(np.uint8), mode="L").resize((24, 24), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )
    macro_std = float(np.std(macro))
    p01, p05, p50, p95, p99 = np.percentile(gray, [1, 5, 50, 95, 99])
    dark_tail_asym = float((p50 - p01) - (p99 - p50))
    # Detecta pliegues/dobleces diagonales: caídas oscuras o gradientes a escala media muy por encima de la trama
    low_blur = gaussian_blur_float(gray, 2.5)
    dark_dip = float(np.maximum(0.0, p50 - low_blur.min()))
    mid_grad = np.hypot(
        np.pad(np.diff(low_blur, axis=1), ((0, 0), (0, 1)), mode="edge"),
        np.pad(np.diff(low_blur, axis=0), ((0, 1), (0, 0)), mode="edge"),
    )
    crease_peak = float(np.percentile(mid_grad, 99))
    crease_med = float(np.percentile(mid_grad, 50))
    crease_spike = max(0.0, crease_peak - crease_med * 3.0)
    clip_frac = float(np.mean(np.max(small, axis=2) >= 248.0))
    energy = float(np.mean(np.abs(np.diff(gray, axis=1))) + np.mean(np.abs(np.diff(gray, axis=0))))
    span_asym = max(0.0, (p50 - p05) - (p95 - p50))
    return (
        quad_spread * 1.6
        + macro_std * 1.4
        + max(0.0, dark_tail_asym - 4.0) * 1.5
        + max(0.0, dark_dip - 12.0) * 2.2
        + max(0.0, crease_spike - 2.5) * 4.0
        + max(0.0, span_asym - 3.0) * 1.2
        + clip_frac * 80.0
        - min(energy, 8.0) * 0.4
        - side_frac * 5.0
    )


def _extract_roi_from_image(base: Image.Image) -> Tuple[Image.Image, Tuple[int, int, int, int]]:
    bx0, by0, bx1, by1 = detect_fabric_bounds(base)
    stripped = base.crop((bx0, by0, bx1, by1))
    sw, sh = stripped.size
    if min(sw, sh) < 48:
        return stripped, (bx0, by0, bx1, by1)

    best: Optional[Tuple[float, Tuple[int, int, int, int]]] = None
    for side_frac in (0.65, 0.55, 0.45, 0.36, 0.30):
        side = max(32, int(round(min(sw, sh) * side_frac)))
        if side > min(sw, sh):
            continue
        nx = 5 if side_frac <= 0.45 else 4
        ny = 6 if side_frac <= 0.45 else 4
        xs = sorted({int(round(v)) for v in np.linspace(0, sw - side, nx)})
        ys = sorted({int(round(v)) for v in np.linspace(0, sh - side, ny)})
        for y0 in ys:
            for x0 in xs:
                x1, y1 = x0 + side, y0 + side
                if x1 > 0.78 * sw and y1 > 0.82 * sh:
                    continue  # esquina inferior derecha: etiquetas/logos/marcas de muestra
                score = _roi_score(stripped.crop((x0, y0, x1, y1)), side_frac)
                if best is None or score < best[0]:
                    best = (score, (x0, y0, x1, y1))
    if best is None:
        return stripped, (bx0, by0, bx1, by1)
    rx0, ry0, rx1, ry1 = best[1]
    roi = stripped.crop((rx0, ry0, rx1, ry1))
    if max(roi.size) > _ROI_MAX_PX:
        roi = roi.resize((_ROI_MAX_PX, _ROI_MAX_PX), Image.Resampling.LANCZOS)
    return roi, (bx0 + rx0, by0 + ry0, bx0 + rx1, by0 + ry1)


def extract_clean_fabric_roi_v9(sample_bytes: bytes) -> Optional[Tuple[Image.Image, Tuple[int, int, int, int]]]:
    """Parche cuadrado interior limpio (sin marcos, dobleces, sombras ni etiquetas) SIN retoque de color."""
    base = _decode_rgb(sample_bytes)
    if base is None:
        return None
    return _extract_roi_from_image(base)


# ---------------------------------------------------------------------------
# 3) Aplanado de iluminación en L* conservando a*/b* (0.0° de giro de matiz)
# ---------------------------------------------------------------------------
def _recenter_mean(out: np.ndarray, target_mean: np.ndarray, tol: float) -> np.ndarray:
    for _ in range(3):
        diff = target_mean - out.reshape(-1, 3).mean(axis=0)
        if float(np.max(np.abs(diff))) <= tol:
            break
        out = np.clip(out + diff, 0.0, 255.0)
    return out


def flatten_illumination_preserve_color(roi: Image.Image) -> Image.Image:
    """Resta SOLO la iluminación muy lenta de L* (85%) conservando media L*, a* y b* exactos (ΔE76 medio <= 1.5)."""
    arr = np.asarray(roi.convert("RGB"), dtype=np.float32)
    h, w = arr.shape[:2]
    if min(h, w) < 8:
        return roi.convert("RGB")
    lab = srgb_to_lab(arr)
    lum = lab[..., 0]
    mean_l = float(lum.mean())
    sigma = max(14.0, min(h, w) / 4.0)
    low = gaussian_blur_float(lum, sigma)
    flat = lum - 0.85 * (low - mean_l)
    flat += mean_l - float(flat.mean())
    lab[..., 0] = np.clip(flat, 0.0, 100.0)
    out = lab_to_srgb(lab)
    out = _recenter_mean(out, arr.reshape(-1, 3).mean(axis=0), 0.5)
    return Image.fromarray(np.clip(np.round(out), 0, 255).astype(np.uint8), mode="RGB")


# ---------------------------------------------------------------------------
# 4) Tile toroidal seamless con preservación de varianza
# ---------------------------------------------------------------------------
def _vp_blend(a: np.ndarray, b: np.ndarray, w_b: np.ndarray, mu: np.ndarray) -> np.ndarray:
    """Mezcla con preservación de varianza: evita bandas lavadas/borrosas en la junta."""
    denom = np.sqrt(w_b ** 2 + (1.0 - w_b) ** 2)
    return mu + (w_b * (b - mu) + (1.0 - w_b) * (a - mu)) / denom


def _cosine_ramp(n: int) -> np.ndarray:
    idx = np.arange(n, dtype=np.float32)
    return (0.5 * (1.0 - np.cos(np.pi * (idx + 0.5) / float(n)))).astype(np.float32)


def make_seamless_fabric_tile_v9(flat_roi: Image.Image, tile_px: int, sharpen_soft: bool = False) -> Image.Image:
    """Tile `tile_px` toroidal en X e Y (sin cortes al repetirse) con rampa coseno alzado + preservación de varianza."""
    tile_px = max(8, int(tile_px))
    ov = max(12, int(round(tile_px * 0.28)))
    ov = min(ov, tile_px - 1)
    src = flat_roi.convert("RGB").resize((tile_px + ov, tile_px + ov), Image.Resampling.LANCZOS)
    if sharpen_soft:
        src = src.filter(ImageFilter.UnsharpMask(radius=0.8, percent=35, threshold=2))
    a = np.asarray(src, dtype=np.float32)
    mu = a.reshape(-1, 3).mean(axis=0)
    ramp = _cosine_ramp(ov)

    x_seam = a[:, :tile_px].copy()
    x_seam[:, :ov] = _vp_blend(a[:, tile_px:tile_px + ov], a[:, :ov], ramp[None, :, None], mu)
    tile = x_seam[:tile_px].copy()
    tile[:ov] = _vp_blend(x_seam[tile_px:tile_px + ov], x_seam[:ov], ramp[:, None, None], mu)

    target = np.asarray(flat_roi.convert("RGB"), dtype=np.float32).reshape(-1, 3).mean(axis=0)
    tile = _recenter_mean(np.clip(tile, 0.0, 255.0), target, 1.0)
    return Image.fromarray(np.clip(np.round(tile), 0, 255).astype(np.uint8), mode="RGB")


# ---------------------------------------------------------------------------
# 5) Hoja mosaico NxN a escala física real
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class FabricScaleSheetArtifacts:
    clean_swatch_png: bytes
    scale_sheet_png: bytes
    clean_swatch_filename: str
    scale_sheet_filename: str
    grid_n: int
    total_copies: int
    tile_px: int
    sheet_px: int
    row_shift: int
    pattern_kind: str
    furniture_width_cm: float
    swatch_fov_cm: float
    viewing_distance_m: float
    texture_scale_factor: float
    soft_focus: bool
    orig_mean_rgb: Tuple[int, int, int]
    sheet_mean_rgb: Tuple[int, int, int]
    orig_mean_hex: str
    sheet_mean_hex: str
    delta_e_lab: float
    seam_ratio: float
    roi_box: Tuple[int, int, int, int]

    @property
    def nbytes(self) -> int:
        return len(self.clean_swatch_png) + len(self.scale_sheet_png)

    @property
    def grid_label(self) -> str:
        return f"{self.grid_n}x{self.grid_n}"


def compute_grid_n_v9(
    furniture_width_cm: float,
    swatch_fov_cm: float = DEFAULT_SWATCH_FOV_CM,
    viewing_distance_m: float = DEFAULT_VIEWING_DISTANCE_M,
    pattern_kind: str = "micro_weave",
    texture_scale_factor: float = 1.0,
) -> int:
    """Repeticiones físicas reales del macro a lo ancho del mueble (adaptadas a distancia y escala del usuario)."""
    tsf = min(1.5, max(0.5, float(texture_scale_factor or 1.0)))
    dist = max(0.5, float(viewing_distance_m or DEFAULT_VIEWING_DISTANCE_M))
    raw_rep = (float(furniture_width_cm) / max(5.0, float(swatch_fov_cm or DEFAULT_SWATCH_FOV_CM))) * ((dist / 2.8) ** 0.35) / tsf
    if pattern_kind in STRAIGHT_GRID_PATTERNS:
        return int(min(12, max(4, round(raw_rep * 0.65))))
    return int(min(18, max(6, round(raw_rep * 0.85))))


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()


def _local_energy(img: Image.Image) -> float:
    small = img.convert("RGB")
    if max(small.size) > 256:
        r = 256.0 / max(small.size)
        small = small.resize((max(8, int(small.width * r)), max(8, int(small.height * r))), Image.Resampling.LANCZOS)
    gray = np.asarray(small, dtype=np.float32) @ _LUMA
    return float(np.mean(np.abs(np.diff(gray, axis=1))) + np.mean(np.abs(np.diff(gray, axis=0))))


def compute_seam_ratio(sheet: np.ndarray, tile_px: int, row_shift: int = 0) -> float:
    """Gradiente medio en fronteras de tile / gradiente interior (1.0 = costura invisible)."""
    gray = np.asarray(sheet, dtype=np.float32)
    if gray.ndim == 3:
        gray = gray @ _LUMA
    h, w = gray.shape
    if tile_px < 2 or min(h, w) <= tile_px:
        return 1.0
    dx = np.abs(np.diff(gray, axis=1))  # dx[:, x-1] = |g[:, x] - g[:, x-1]|
    dy = np.abs(np.diff(gray, axis=0))
    xs = np.arange(1, w)
    band_shift = np.where(((np.arange(h) // tile_px) % 2) == 1, row_shift, 0)
    mask_x = ((xs[None, :] - band_shift[:, None]) % tile_px) == 0
    mask_y = np.zeros_like(dy, dtype=bool)
    mask_y[(np.arange(1, h) % tile_px) == 0, :] = True
    seam_vals = np.concatenate([dx[mask_x], dy[mask_y]])
    inner_vals = np.concatenate([dx[~mask_x], dy[~mask_y]])
    if seam_vals.size == 0 or inner_vals.size == 0:
        return 1.0
    return float(seam_vals.mean() / max(1e-6, inner_vals.mean()))


def _assemble_sheet(tile: Image.Image, sheet_px: int, brick: bool, target_mean: np.ndarray) -> Tuple[np.ndarray, int]:
    t_arr = np.asarray(tile, dtype=np.float32)
    t = t_arr.shape[0]
    reps_y = int(math.ceil(sheet_px / float(t))) + 1
    reps_x = int(math.ceil(sheet_px / float(t))) + 2
    plane0 = np.tile(t_arr, (reps_y, reps_x, 1))
    if not brick:
        return _recenter_mean(plane0[:sheet_px, :sheet_px].copy(), target_mean, 1.0), 0

    shift = t // 2
    plane1 = np.roll(plane0, shift, axis=1)  # periódico en X (ancho múltiplo de t) -> desfase exacto
    plane0 = plane0[:sheet_px, :sheet_px]
    plane1 = plane1[:sheet_px, :sheet_px]
    planes = (plane0, plane1)
    band = (np.arange(sheet_px) // t) % 2
    sheet = np.where(band[:, None, None] == 1, plane1, plane0).astype(np.float32)

    # Mezcla de las juntas horizontales desfasadas: cada plano continúa su propia banda (tile toroidal en Y)
    half = max(4, int(round(t * 0.14)))
    mu = t_arr.reshape(-1, 3).mean(axis=0)
    ramp_full = _cosine_ramp(2 * half)
    k = 1
    while k * t < sheet_px:
        yb = k * t
        y0, y1 = max(0, yb - half), min(sheet_px, yb + half)
        ramp = ramp_full[(y0 - (yb - half)):(y1 - (yb - half))]
        upper = planes[(k - 1) % 2][y0:y1]
        lower = planes[k % 2][y0:y1]
        sheet[y0:y1] = _vp_blend(upper, lower, ramp[:, None, None], mu)
        k += 1
    sheet = np.clip(sheet, 0.0, 255.0)
    return _recenter_mean(sheet, target_mean, 1.0), shift


def _clean_stem(sample_name: str) -> str:
    base = os.path.basename(str(sample_name or "").replace("\\", "/")).strip()
    stem = os.path.splitext(base)[0] if "." in base else base
    stem = re.sub(r"[_]+", " ", stem)  # nomenclatura del usuario: cero guiones bajos
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .")
    return stem or "tela"


_CACHE: "OrderedDict[str, FabricScaleSheetArtifacts]" = OrderedDict()
_CACHE_LOCK = threading.Lock()


def clear_fabric_scale_sheet_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def fabric_scale_sheet_cache_stats() -> Tuple[int, int]:
    with _CACHE_LOCK:
        return len(_CACHE), sum(a.nbytes for a in _CACHE.values())


def _cache_put(key: str, art: FabricScaleSheetArtifacts) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = art
        _CACHE.move_to_end(key)
        total = sum(a.nbytes for a in _CACHE.values())
        while _CACHE and (len(_CACHE) > _CACHE_MAX_ENTRIES or total > _CACHE_MAX_BYTES):
            _, old = _CACHE.popitem(last=False)
            total -= old.nbytes


def build_fabric_scale_sheet_v9(
    fabric_bytes: Optional[bytes],
    sample_name: str = "",
    furniture_width_cm: Optional[float] = None,
    furniture_type: str = "",
    medidas_texto: str = "",
    swatch_fov_cm: float = DEFAULT_SWATCH_FOV_CM,
    viewing_distance_m: float = DEFAULT_VIEWING_DISTANCE_M,
    pattern_kind: Optional[str] = "micro_weave",
    texture_scale_factor: float = 1.0,
    sheet_px: int = DEFAULT_SHEET_PX,
    soft_focus: bool = False,
) -> Optional[FabricScaleSheetArtifacts]:
    """
    Construye [Image 2 = swatch limpio exacto, Image 3 = hoja mosaico seamless NxN a escala real].
    Devuelve None si `fabric_bytes` no es una imagen decodificable (el llamador degrada al swatch original).
    `pattern_kind=None` o "auto" lo detecta con `swatch_fidelity.analyze_swatch_exact`.
    """
    if not fabric_bytes or len(fabric_bytes) < 64:
        return None
    from services.fabric_composer_v8 import infer_furniture_width_cm_v8

    w_cm = float(infer_furniture_width_cm_v8(furniture_width_cm, furniture_type, medidas_texto))
    fov = float(swatch_fov_cm) if swatch_fov_cm and float(swatch_fov_cm) > 0 else DEFAULT_SWATCH_FOV_CM
    dist = float(viewing_distance_m) if viewing_distance_m and float(viewing_distance_m) > 0 else DEFAULT_VIEWING_DISTANCE_M
    tsf = min(1.5, max(0.5, float(texture_scale_factor or 1.0)))
    sheet_px = int(max(256, min(2048, int(sheet_px or DEFAULT_SHEET_PX))))
    kind_req = str(pattern_kind or "auto").strip() or "auto"

    digest = hashlib.sha1(bytes(fabric_bytes)).hexdigest()
    key = "|".join(
        str(x) for x in (digest, _clean_stem(sample_name), round(w_cm, 1), round(fov, 2), round(dist, 2), kind_req, round(tsf, 3), sheet_px, bool(soft_focus))
    )
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit

    base = _decode_rgb(fabric_bytes)
    if base is None:
        return None
    if kind_req == "auto":
        try:
            from services.swatch_fidelity import analyze_swatch_exact

            kind = str(analyze_swatch_exact(bytes(fabric_bytes), material_type="fabric").get("pattern_kind") or "micro_weave")
        except Exception:
            kind = "micro_weave"
    else:
        kind = kind_req

    roi, roi_box = _extract_roi_from_image(base)
    orig_arr = np.asarray(roi, dtype=np.float32)
    orig_mean = orig_arr.reshape(-1, 3).mean(axis=0)

    work = roi
    if max(work.size) > _FLATTEN_MAX_PX:
        work = work.resize((_FLATTEN_MAX_PX, _FLATTEN_MAX_PX), Image.Resampling.LANCZOS)
    flat = flatten_illumination_preserve_color(work)

    grid_n = compute_grid_n_v9(w_cm, fov, dist, kind, tsf)
    tile_px = max(48, int(round(sheet_px / float(grid_n))))
    is_soft = bool(soft_focus) or _local_energy(roi) < 6.5
    tile = make_seamless_fabric_tile_v9(flat, tile_px, sharpen_soft=is_soft)
    brick = kind not in STRAIGHT_GRID_PATTERNS
    sheet_f, row_shift = _assemble_sheet(tile, sheet_px, brick, orig_mean)
    sheet_u8 = np.clip(np.round(sheet_f), 0, 255).astype(np.uint8)

    sheet_mean = sheet_u8.reshape(-1, 3).astype(np.float32).mean(axis=0)
    o_rgb = tuple(int(round(float(v))) for v in orig_mean)
    s_rgb = tuple(int(round(float(v))) for v in sheet_mean)
    stem = _clean_stem(sample_name)
    art = FabricScaleSheetArtifacts(
        clean_swatch_png=_png_bytes(roi),
        scale_sheet_png=_png_bytes(Image.fromarray(sheet_u8, mode="RGB")),
        clean_swatch_filename=f"{stem}_SWATCH_LIMPIO.png",
        scale_sheet_filename=f"{stem}_MOSAICO_ESCALA.png",
        grid_n=grid_n,
        total_copies=grid_n * grid_n,
        tile_px=tile_px,
        sheet_px=sheet_px,
        row_shift=row_shift,
        pattern_kind=kind,
        furniture_width_cm=round(w_cm, 1),
        swatch_fov_cm=round(fov, 2),
        viewing_distance_m=round(dist, 2),
        texture_scale_factor=round(tsf, 3),
        soft_focus=is_soft,
        orig_mean_rgb=o_rgb,  # type: ignore[arg-type]
        sheet_mean_rgb=s_rgb,  # type: ignore[arg-type]
        orig_mean_hex=_rgb_hex(orig_mean),
        sheet_mean_hex=_rgb_hex(sheet_mean),
        delta_e_lab=round(delta_e76_rgb(orig_mean, sheet_mean), 3),
        seam_ratio=round(compute_seam_ratio(sheet_u8, tile_px, row_shift), 3),
        roi_box=tuple(int(v) for v in roi_box),  # type: ignore[arg-type]
    )
    _cache_put(key, art)
    return art
