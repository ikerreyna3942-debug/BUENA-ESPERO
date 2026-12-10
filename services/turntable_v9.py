"""
Giro 360° V9 · Nano Banana 3.

Genera N cuadros (12 por defecto, cada 30°) del MISMO mueble sobre blanco puro #FFFFFF, 0% sombras,
2054x2054 px, y los entrega como: tira horizontal (para el Zoetrope Museum), GIF animado y ZIP.

Consistencia: el cuadro 0° se genera primero y se usa como ancla (anchor_bytes) para los demás.
Cero llaves en código: la API key la resuelve el servicio (entorno / .env / st.secrets).
"""

from __future__ import annotations

import concurrent.futures
import io
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image

DEFAULT_FRAMES = 12
STRIP_FRAME_PX = 512
GIF_FRAME_PX = 640
GIF_MS = 110


def frame_angles(frames: int = DEFAULT_FRAMES) -> List[int]:
    n = max(2, int(frames))
    return [round(i * 360 / n) for i in range(n)]


def build_turntable_prompt(
    angle: int,
    index: int,
    total: int,
    furniture_name: str,
    furniture_type: str = "",
    notes: str = "",
) -> str:
    item = furniture_type or "furniture piece"
    extra = f"\nUser notes: {notes.strip()}" if notes and notes.strip() else ""
    ref = (
        "Image 1 is the exact furniture. "
        + ("" if index == 0 else "Image 2 (if present) is the approved 0° frame: keep IDENTICAL model, fabric, color, wood, scale and framing. ")
    )
    return (
        f"[TURNTABLE FRAME {index + 1}/{total} · {angle}° · PURE WHITE #FFFFFF · 0% SHADOWS · 2054x2054 PX]\n"
        f"{ref}\n"
        f"TASK: photograph the exact same {item} ('{furniture_name}') on an invisible turntable rotated to {angle}° "
        f"(0° = front view facing the camera; the piece rotates clockwise seen from above, "
        f"{angle}° of 360°).\n"
        "- Same furniture, same fabric/wood/colors, same stitching, legs and proportions in every frame. No redesign.\n"
        "- FIXED CAMERA: same distance, same height (slightly above eye level), same focal length; only the object rotates.\n"
        "- Center the piece, ~74% of a 1:1 square canvas, identical size and position in all frames so the loop is smooth.\n"
        "- Background: seamless pure white #FFFFFF (RGB 255,255,255), 0% shadows (no floor, contact or drop shadow, no reflection).\n"
        "- Single flattened opaque image, no text, no collage, no props, no extra objects."
        f"{extra}"
    )


def _frame_png(img_dict: Dict[str, Any]) -> bytes:
    return img_dict["png"]


def build_outputs(frames: List[Tuple[int, bytes]], name: str) -> Dict[str, Any]:
    """Arma tira, GIF y ZIP a partir de [(angulo, png2054)] ya ordenados."""
    ims: List[Image.Image] = []
    for _, raw in frames:
        with Image.open(io.BytesIO(raw)) as im:
            ims.append(im.convert("RGB").copy())

    s = STRIP_FRAME_PX
    strip = Image.new("RGB", (s * len(ims), s), (255, 255, 255))
    for i, im in enumerate(ims):
        strip.paste(im.resize((s, s), Image.LANCZOS), (i * s, 0))
    sb = io.BytesIO()
    strip.save(sb, format="PNG", optimize=True)

    g = GIF_FRAME_PX
    gif_frames = [im.resize((g, g), Image.LANCZOS) for im in ims]
    gb = io.BytesIO()
    gif_frames[0].save(
        gb, format="GIF", save_all=True, append_images=gif_frames[1:], duration=GIF_MS, loop=0, optimize=True
    )

    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w", zipfile.ZIP_DEFLATED) as zf:
        for ang, raw in frames:
            zf.writestr(f"{name}_giro_{ang:03d}.png", raw)
        zf.writestr(f"{name}_giro_tira_{len(ims)}x1.png", sb.getvalue())
        zf.writestr(f"{name}_giro.gif", gb.getvalue())

    return {
        "name": name,
        "angles": [a for a, _ in frames],
        "frames": frames,
        "strip_png": sb.getvalue(),
        "gif": gb.getvalue(),
        "zip": zb.getvalue(),
    }


def generate_turntable(
    service: Any,
    furniture_bytes: bytes,
    name: str,
    *,
    fabric_bytes: Optional[bytes] = None,
    wood_bytes: Optional[bytes] = None,
    furniture_type: str = "",
    notes: str = "",
    frames: int = DEFAULT_FRAMES,
    api_key: Optional[str] = None,
    progress: Optional[Callable[[int, int], None]] = None,
    max_workers: int = 4,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Genera el giro completo con Nano Banana 3. Devuelve (resultado, error)."""
    angles = frame_angles(frames)
    total = len(angles)

    def _one(i: int, anchor: Optional[bytes]) -> Tuple[int, Optional[bytes], Optional[str]]:
        prompt = build_turntable_prompt(angles[i], i, total, name, furniture_type, notes)
        last_err = None
        for _ in range(2):  # 1 reintento por cuadro
            img, err = service.generate_catalog_photo(
                prompt_text=prompt,
                primary_bytes=furniture_bytes,
                wood_bytes=wood_bytes,
                fabric_bytes=fabric_bytes,
                anchor_bytes=anchor,
                pure_white_border=True,
                preferred_image_model="gemini-nano-banana-3",
                api_key=api_key,
                furniture_type=furniture_type,
                custom_notes=notes,
            )
            if img and img.get("png"):
                return i, _frame_png(img), None
            last_err = err
        return i, None, last_err

    done = 0
    results: Dict[int, bytes] = {}

    i0, png0, err0 = _one(0, None)
    if not png0:
        return None, err0 or "No se pudo generar el cuadro 0°."
    results[i0] = png0
    done += 1
    if progress:
        progress(done, total)

    try:
        from services.observability import copy_context_for_thread
    except Exception:  # pragma: no cover
        copy_context_for_thread = lambda f: f  # noqa: E731

    errors: List[str] = []

    def _rest(i: int) -> Tuple[int, Optional[bytes], Optional[str]]:
        return _one(i, png0)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
        for i, png, err in ex.map(copy_context_for_thread(_rest), range(1, total)):
            done += 1
            if png:
                results[i] = png
            else:
                errors.append(f"{angles[i]}°: {err or 'sin imagen'}")
            if progress:
                progress(done, total)

    if len(results) < total:
        return None, f"Faltaron {total - len(results)} cuadros ({'; '.join(errors[:3])})."

    ordered = [(angles[i], results[i]) for i in range(total)]
    return build_outputs(ordered, name), None
