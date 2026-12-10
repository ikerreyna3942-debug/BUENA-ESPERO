"""
Motor de Prompts e Imagen Multimodal V9 · Estudio IA V9 · Gemini Nano Banana 3.

Misma arquitectura que V8 (que extiende V7) sin modificar V1–V7, pero con Nano Banana 3
(`gemini-nano-banana-3`) como modelo principal:
  * Salidas nativas 1K/2K/4K/8K (por defecto 2K -> se reencuadra a 2054x2054 con el formateador V8).
  * Fondo blanco puro #FFFFFF con `background="opaque"` (no PNG transparente) y 0% sombras.
  * Nivel de razonamiento configurable (`minimal` | `medium` | `high`, por defecto `high` para tapicería).
  * Bloque de directivas Nano Banana 3 inyectado en cada prompt de Google AI Studio.
  * Fallback automático a los modelos de imagen de V8 si Nano Banana 3 no está disponible en la cuenta.
Cero llaves en código: la API key se lee de argumento, entorno, .env o st.secrets (igual que V8).
"""

from __future__ import annotations

import os
from typing import Any, Dict, List

from services.ai_prompt_service_v8 import DEFAULT_V8_IMAGE_MODELS, AIPromptServiceV8

NANO_BANANA_3_MODEL = "gemini-nano-banana-3"

DEFAULT_V9_IMAGE_MODELS: List[str] = [NANO_BANANA_3_MODEL] + [
    m for m in DEFAULT_V8_IMAGE_MODELS if m != NANO_BANANA_3_MODEL
]

NB3_RESOLUTIONS = ("1K", "2K", "4K", "8K")
NB3_THINKING_LEVELS = ("minimal", "medium", "high")
_NB3_MARKER = "[GEMINI NANO BANANA 3"


def _env_choice(name: str, allowed: tuple, default: str) -> str:
    val = (os.environ.get(name) or "").strip()
    if val.upper() in {a.upper() for a in allowed}:
        return next(a for a in allowed if a.upper() == val.upper())
    return default


def build_nb3_directives(image_size: str = "2K", thinking_level: str = "high") -> str:
    """Bloque de ajustes recomendados para Nano Banana 3 (se antepone a prompts de AI Studio)."""
    return (
        f"{_NB3_MARKER} · MODEL gemini-nano-banana-3]\n"
        f"SETTINGS: output resolution {image_size}, aspect ratio 1:1, thinking level {thinking_level}, "
        "background=\"opaque\" (NEVER transparent/RGBA: solid white #FFFFFF, RGB 255,255,255, 0% shadows).\n"
        "- Edit the attached photos as an image-to-image edit: preserve every unmasked pixel of geometry, "
        "stitching, legs and proportions of Image 1 exactly.\n"
        "- Use the model's native 2K+ detail for fabric micro-texture; do not add layers, alpha, "
        "cutout halos, or extra objects.\n"
        "- Deliver a single flattened opaque image; final delivery is re-framed to 2054 x 2054 px.\n\n"
    )


class AIPromptServiceV9(AIPromptServiceV8):
    """Servicio V9: V8 + Gemini Nano Banana 3."""

    model_name = NANO_BANANA_3_MODEL

    def __init__(self) -> None:
        super().__init__()
        self.image_size = _env_choice("NB3_IMAGE_SIZE", NB3_RESOLUTIONS, "2K")
        self.thinking_level = _env_choice("NB3_THINKING_LEVEL", NB3_THINKING_LEVELS, "high")

    # ---- Generación de imagen (hooks de V8) ---------------------------------
    def _image_model_chain(self, preferred_image_model: str) -> List[str]:
        first = preferred_image_model or NANO_BANANA_3_MODEL
        if first == "gemini-2.5-flash-image":  # default heredado de V8 -> usar NB3
            first = NANO_BANANA_3_MODEL
        return [first] + [m for m in DEFAULT_V9_IMAGE_MODELS if m != first]

    def _image_generation_config(self, types: Any, model: str) -> Any:
        kwargs: Dict[str, Any] = {"response_modalities": ["IMAGE", "TEXT"]}
        if model == NANO_BANANA_3_MODEL:
            img_cfg = None
            for extra in ({"background": "opaque"}, {}):
                try:
                    img_cfg = types.ImageConfig(aspect_ratio="1:1", image_size=self.image_size, **extra)
                    break
                except Exception:  # SDK antiguo sin `background`
                    continue
            if img_cfg is not None:
                kwargs["image_config"] = img_cfg
            try:
                kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=self.thinking_level)
            except Exception:
                pass
        try:
            return types.GenerateContentConfig(**kwargs)
        except Exception:
            return types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"])

    # ---- Prompts ----------------------------------------------------------------
    def _inject_nb3(self, res: Any) -> Any:
        if not isinstance(res, dict):
            return res
        header = build_nb3_directives(self.image_size, self.thinking_level)

        def _prefix(txt: Any) -> Any:
            if isinstance(txt, str) and txt and _NB3_MARKER not in txt:
                return header + txt
            return txt

        for it in res.get("items") or []:
            if isinstance(it, dict) and "google_ai_studio" in it:
                it["google_ai_studio"] = _prefix(it["google_ai_studio"])
        if "google_ai_studio" in res:
            res["google_ai_studio"] = _prefix(res["google_ai_studio"])
        res["model"] = NANO_BANANA_3_MODEL
        return res

    def build_prompts(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        return self._inject_nb3(super().build_prompts(*args, **kwargs))

    def build_34_derecha_2054_prompts(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        return self._inject_nb3(super().build_34_derecha_2054_prompts(*args, **kwargs))


ai_prompt_service_v9 = AIPromptServiceV9()
